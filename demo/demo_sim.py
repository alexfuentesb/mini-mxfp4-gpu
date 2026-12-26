"""
cocotb driver that executes BOTH demo workloads strictly through the simulated
Verilog chip (tt_um_alexfuentesb_mxfp4_gpu) and records cycle-by-cycle systolic
array waveforms directly from the RTL signals:

  1. 2D Sobel Edge Detection (16x16 grayscale image -> 14x14 Gx & Gy maps)
     computed 2 pixels x 2 filters per Verilog tile (98 tiles, 3,528 E2M1 MACs).
  2. 2-Layer Neural Network Digit Classifier (8x8 digits 0..9, 64 -> 16 -> 10 MLP)
     with Layer 1 K=64 tiled cleanly across two 32-element OCP MXFP4 blocks
     (105 tiles, 10,880 E2M1 MACs).

Zero faked Python math: every tile result comes straight off uo_out[7:0]!
"""

import json
import os
from pathlib import Path
import sys

import numpy as np
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge, Timer

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "test"))

from golden_mxfp4 import (  # noqa: E402
    CMD_CLEAR,
    CMD_FLUSH,
    CMD_LOAD_A,
    CMD_LOAD_SCALE_A,
    CMD_LOAD_SCALE_W,
    CMD_NOP,
    CMD_READ_OUT,
    CMD_STEP_W,
    PE_COORDS,
    e2m1_to_float,
    golden_tile_matmul,
    le_bytes_to_int16,
    quantize_mxfp4_block,
)

CMD_NAMES = {
    CMD_NOP: "NOP",
    CMD_CLEAR: "CLEAR",
    CMD_LOAD_SCALE_A: "SCALE_A",
    CMD_LOAD_SCALE_W: "SCALE_W",
    CMD_LOAD_A: "LOAD_A",
    CMD_STEP_W: "STEP_W",
    CMD_FLUSH: "FLUSH",
    CMD_READ_OUT: "READ_OUT",
}


def _s16(val: int) -> int:
    u = int(val) & 0xFFFF
    return u - 65536 if u >= 32768 else u


def _pack_uio(cmd: int, out_mode: int = 0) -> int:
    return ((out_mode & 1) << 3) | (cmd & 0x7)


def _snapshot_rtl(dut, cycle_idx: int, cmd: int, ui_val: int, out_mode: int):
    """Read live cycle-by-cycle systolic array state directly from simulated Verilog."""
    ctrl = dut.user_project.u_ctrl
    arr = ctrl.u_array
    pes = [arr.u_pe00, arr.u_pe01, arr.u_pe10, arr.u_pe11]

    pe_data = []
    for pe in pes:
        a_in = int(pe.a_in.value)
        b_in = int(pe.b_in.value)
        a_out = int(pe.a_out.value)
        b_out = int(pe.b_out.value)
        acc = _s16(int(pe.acc_out.value))
        pe_data.append(
            {
                "a_in": a_in,
                "b_in": b_in,
                "a_in_f": e2m1_to_float(a_in),
                "b_in_f": e2m1_to_float(b_in),
                "a_out": a_out,
                "b_out": b_out,
                "a_out_f": e2m1_to_float(a_out),
                "b_out_f": e2m1_to_float(b_out),
                "acc_q2": acc,
                "acc_f": acc * 0.25,
            }
        )

    uio_out = int(dut.uio_out.value)
    return {
        "cycle": cycle_idx,
        "cmd": CMD_NAMES.get(cmd, "NOP"),
        "cmd_id": int(cmd),
        "ui_in": int(ui_val),
        "uo_out": int(dut.uo_out.value),
        "out_mode": int(out_mode),
        "busy": bool((uio_out >> 4) & 1),
        "valid": bool((uio_out >> 5) & 1),
        "sat": bool((uio_out >> 6) & 1),
        "nan": bool((uio_out >> 7) & 1),
        "scale_a": int(ctrl.scale_a_reg.value),
        "scale_w": int(ctrl.scale_w_reg.value),
        "a_stage": [int(ctrl.a_stage_reg.value) & 0xF, (int(ctrl.a_stage_reg.value) >> 4) & 0xF],
        "a1_skew": int(arr.a1_skew.value),
        "a1_skew_f": e2m1_to_float(int(arr.a1_skew.value)),
        "w1_skew": int(arr.w1_skew.value),
        "w1_skew_f": e2m1_to_float(int(arr.w1_skew.value)),
        "pes": pe_data,
    }


async def _reset(dut):
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = _pack_uio(CMD_NOP, 0)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 6)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)


async def _run_tile(dut, a_codes, w_codes, scale_a, scale_w, record_trace=False):
    """Run one (2, K) x (K, 2) tile strictly through pins; optionally record RTL cycle trace."""
    trace = []
    cyc = 0

    async def step(cmd: int, data: int = 0, out_mode: int = 0):
        nonlocal cyc
        await FallingEdge(dut.clk)
        dut.ui_in.value = int(data) & 0xFF
        dut.uio_in.value = _pack_uio(cmd, out_mode)
        await RisingEdge(dut.clk)
        if record_trace:
            # Capture settled post-clock state 1 ns after RisingEdge (same cycle)
            await Timer(1, unit="ns")
            trace.append(_snapshot_rtl(dut, cyc, cmd, data, out_mode))
        cyc += 1

    k_len = a_codes.shape[1]
    await step(CMD_CLEAR, 0)
    await step(CMD_LOAD_SCALE_A, scale_a)
    await step(CMD_LOAD_SCALE_W, scale_w)

    for k in range(k_len):
        packed_a = (int(a_codes[1, k]) << 4) | int(a_codes[0, k])
        packed_w = (int(w_codes[k, 1]) << 4) | int(w_codes[k, 0])
        await step(CMD_LOAD_A, packed_a)
        await step(CMD_STEP_W, packed_w)

    await step(CMD_FLUSH, 0)
    await step(CMD_FLUSH, 0)

    # Read 8 bytes (Q12.4 little-endian) via pipelined READ_OUT
    reqs = [(pe << 1) | bhi for pe in range(4) for bhi in (0, 1)]
    raw_bytes = []

    if record_trace:
        # step() samples 1 ns after RisingEdge; after req idx=0 (RisingEdge 0 -> Stage 1)
        # and req idx=1 (RisingEdge 1 -> Stage 2 outputs req 0 on uo_out)
        for idx in range(len(reqs) + 1):
            if idx < len(reqs):
                await step(CMD_READ_OUT, reqs[idx], 0)
            else:
                await step(CMD_NOP, 0, 0)
            if idx >= 1:
                raw_bytes.append(int(dut.uo_out.value))
    else:
        for idx in range(len(reqs) + 2):
            await FallingEdge(dut.clk)
            if idx >= 2:
                raw_bytes.append(int(dut.uo_out.value))
            if idx < len(reqs):
                dut.ui_in.value = reqs[idx]
                dut.uio_in.value = _pack_uio(CMD_READ_OUT, 0)
            else:
                dut.ui_in.value = 0
                dut.uio_in.value = _pack_uio(CMD_NOP, 0)
            await RisingEdge(dut.clk)
            cyc += 1
        await FallingEdge(dut.clk)
        if len(raw_bytes) < len(reqs):
            raw_bytes.append(int(dut.uo_out.value))

    out_q12_4 = np.zeros((2, 2), dtype=np.int32)
    for pe_idx, (r, c) in enumerate(PE_COORDS):
        out_q12_4[r, c] = le_bytes_to_int16(raw_bytes[2 * pe_idx], raw_bytes[2 * pe_idx + 1])

    # Cross-check against golden model to verify zero simulation glitch
    exp_q, _, _ = golden_tile_matmul(a_codes, w_codes, scale_a, scale_w, out_mode=0)
    assert np.array_equal(out_q12_4, exp_q), f"Demo RTL mismatch: {out_q12_4} vs {exp_q}"

    return out_q12_4.astype(np.float64) / 16.0, cyc, trace


@cocotb.test()
async def run_visual_demo_workloads(dut):
    """Execute Sobel 2D Conv and 2-Layer MLP workloads strictly through Verilog RTL."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await _reset(dut)

    demo_dir = Path(os.environ["DEMO_WORK_DIR"])
    payload = json.loads((demo_dir / "demo_inputs.json").read_text(encoding="utf-8"))

    # =========================================================================
    # Workload 1: 2D Sobel Edge Detection (16x16 -> 14x14 Gx, Gy, |G|)
    # =========================================================================
    img = np.array(payload["sobel"]["image"], dtype=np.float64)
    sobel_x = np.array([-1, 0, 1, -2, 0, 2, -1, 0, 1], dtype=np.float64)
    sobel_y = np.array([-1, -2, -1, 0, 0, 0, 1, 2, 1], dtype=np.float64)
    w_sobel_fp = np.stack([sobel_x, sobel_y], axis=1)  # (9, 2)
    w_sobel_codes, sw_sobel = quantize_mxfp4_block(w_sobel_fp)

    h, w = img.shape
    out_h, out_w = h - 2, w - 2
    gx_fp32 = np.zeros((out_h, out_w), dtype=np.float64)
    gy_fp32 = np.zeros((out_h, out_w), dtype=np.float64)
    gx_hw = np.zeros((out_h, out_w), dtype=np.float64)
    gy_hw = np.zeros((out_h, out_w), dtype=np.float64)

    sobel_cycles = 0
    sobel_tiles = 0
    sobel_macs = 0
    featured_sobel_trace = None
    featured_sobel_meta = None

    # Pick a high-edge tile near the center (row 5, cols 4 & 5) for detailed wavefront trace
    feat_r, feat_c0 = 5, 4

    for r in range(out_h):
        for c0 in range(0, out_w, 2):
            p0 = img[r : r + 3, c0 : c0 + 3].ravel()
            p1 = img[r : r + 3, c0 + 1 : c0 + 4].ravel()
            a_fp = np.stack([p0, p1], axis=0)  # (2, 9)

            # FP32 reference
            ref = a_fp @ w_sobel_fp
            gx_fp32[r, c0], gy_fp32[r, c0] = ref[0, 0], ref[0, 1]
            gx_fp32[r, c0 + 1], gy_fp32[r, c0 + 1] = ref[1, 0], ref[1, 1]

            # Real Verilog RTL execution
            a_codes, sa = quantize_mxfp4_block(a_fp)
            is_feat = (r == feat_r and c0 == feat_c0)
            hw_res, cyc, tr = await _run_tile(
                dut, a_codes, w_sobel_codes, sa, sw_sobel, record_trace=is_feat
            )
            gx_hw[r, c0], gy_hw[r, c0] = hw_res[0, 0], hw_res[0, 1]
            gx_hw[r, c0 + 1], gy_hw[r, c0 + 1] = hw_res[1, 0], hw_res[1, 1]

            sobel_cycles += cyc
            sobel_tiles += 1
            sobel_macs += 2 * 2 * 9

            if is_feat:
                featured_sobel_trace = tr
                featured_sobel_meta = {
                    "name": "2D Sobel Edge Tile (K=9)",
                    "subtitle": f"Pixels ({r},{c0}) & ({r},{c0+1}) convolved with Sobel Gx & Gy kernels simultaneously",
                    "k_len": 9,
                    "scale_a": int(sa),
                    "scale_w": int(sw_sobel),
                    "fp32_out": ref.round(4).tolist(),
                    "hw_out": hw_res.round(4).tolist(),
                    "pe_labels": [
                        f"Gx({r},{c0})",
                        f"Gy({r},{c0})",
                        f"Gx({r},{c0+1})",
                        f"Gy({r},{c0+1})",
                    ],
                }

    mag_fp32 = np.sqrt(gx_fp32**2 + gy_fp32**2)
    mag_hw = np.sqrt(gx_hw**2 + gy_hw**2)
    peak = float(np.max(mag_fp32)) + 1e-9
    mse = float(np.mean((mag_fp32 - mag_hw) ** 2))
    psnr = 20.0 * np.log10(peak / np.sqrt(mse + 1e-12))
    cos_sim = float(
        np.dot(mag_fp32.ravel(), mag_hw.ravel())
        / (np.linalg.norm(mag_fp32) * np.linalg.norm(mag_hw) + 1e-12)
    )
    mae = float(np.mean(np.abs(mag_fp32 - mag_hw)))

    dut._log.info(
        f"Sobel RTL done: {sobel_tiles} tiles, {sobel_cycles} cycles, {sobel_macs} MACs, "
        f"PSNR={psnr:.2f} dB, cos_sim={cos_sim:.4f}"
    )

    # =========================================================================
    # Workload 2: 2-Layer Quantized MLP Digit Classifier (64 -> 16 -> 10)
    #   Layer 1 uses K=64 tiled cleanly across two OCP K=32 MXFP4 blocks!
    # =========================================================================
    mlp = payload["mlp"]
    x_digits = np.array(mlp["digits_x"], dtype=np.float64)  # (10, 64)
    w1 = np.array(mlp["w1"], dtype=np.float64)  # (64, 16)
    b1 = np.array(mlp["b1"], dtype=np.float64)  # (16,)
    w2 = np.array(mlp["w2"], dtype=np.float64)  # (16, 10)
    b2 = np.array(mlp["b2"], dtype=np.float64)  # (10,)

    # FP32 forward pass
    h1_fp32 = np.maximum(0.0, x_digits @ w1 + b1)
    logits_fp32 = h1_fp32 @ w2 + b2

    mlp_cycles = 0
    mlp_tiles = 0
    mlp_macs = 0
    featured_mlp_trace = None
    featured_mlp_meta = None

    async def hw_tiled_gemm(a_mat: np.ndarray, w_mat: np.ndarray, block_k: int, capture_tag=None):
        nonlocal mlp_cycles, mlp_tiles, mlp_macs, featured_mlp_trace, featured_mlp_meta
        m, k = a_mat.shape
        _, n = w_mat.shape
        out = np.zeros((m, n), dtype=np.float64)
        for r0 in range(0, m, 2):
            rs = min(2, m - r0)
            for c0 in range(0, n, 2):
                cs = min(2, n - c0)
                tile_acc = np.zeros((2, 2), dtype=np.float64)
                for blk_idx, k0 in enumerate(range(0, k, block_k)):
                    bk = min(block_k, k - k0)
                    a_blk = np.zeros((2, bk), dtype=np.float64)
                    w_blk = np.zeros((bk, 2), dtype=np.float64)
                    a_blk[:rs, :] = a_mat[r0 : r0 + rs, k0 : k0 + bk]
                    w_blk[:, :cs] = w_mat[k0 : k0 + bk, c0 : c0 + cs]
                    a_codes, sa = quantize_mxfp4_block(a_blk)
                    w_codes, sw = quantize_mxfp4_block(w_blk)

                    do_cap = (
                        capture_tag == "layer1"
                        and r0 == 0
                        and c0 == 0
                        and blk_idx == 0
                    )
                    hw_part, cyc, tr = await _run_tile(
                        dut, a_codes, w_codes, sa, sw, record_trace=do_cap
                    )
                    tile_acc += hw_part
                    mlp_cycles += cyc
                    mlp_tiles += 1
                    mlp_macs += 2 * 2 * bk

                    if do_cap:
                        featured_mlp_trace = tr
                        featured_mlp_meta = {
                            "name": "MLP Layer 1 OCP Block (K=32)",
                            "subtitle": "Digits 0 & 1 × Hidden Neurons 0 & 1 (first 32 pixels of K=64 tiled layer)",
                            "k_len": bk,
                            "scale_a": int(sa),
                            "scale_w": int(sw),
                            "fp32_out": (a_blk @ w_blk).round(4).tolist(),
                            "hw_out": hw_part.round(4).tolist(),
                            "pe_labels": [
                                "Dig0·H0",
                                "Dig0·H1",
                                "Dig1·H0",
                                "Dig1·H1",
                            ],
                        }
                out[r0 : r0 + rs, c0 : c0 + cs] = tile_acc[:rs, :cs]
        return out

    # Layer 1 on Verilog RTL (K=64 tiled into two K=32 OCP blocks)
    z1_hw = await hw_tiled_gemm(x_digits, w1, block_k=32, capture_tag="layer1")
    h1_hw = np.maximum(0.0, z1_hw + b1)

    # Layer 2 on Verilog RTL (K=16 single block)
    logits_hw = (await hw_tiled_gemm(h1_hw, w2, block_k=32, capture_tag="layer2")) + b2

    pred_fp32 = np.argmax(logits_fp32, axis=1)
    pred_hw = np.argmax(logits_hw, axis=1)
    labels = np.arange(10)
    acc_fp32 = float(np.mean(pred_fp32 == labels))
    acc_hw = float(np.mean(pred_hw == labels))
    logit_cos = float(
        np.dot(logits_fp32.ravel(), logits_hw.ravel())
        / (np.linalg.norm(logits_fp32) * np.linalg.norm(logits_hw) + 1e-12)
    )

    dut._log.info(
        f"MLP RTL done: {mlp_tiles} tiles, {mlp_cycles} cycles, {mlp_macs} MACs, "
        f"FP32 acc={acc_fp32*100:.0f}%, MXFP4 RTL acc={acc_hw*100:.0f}%, cos={logit_cos:.4f}"
    )

    def _softmax(mat):
        e = np.exp(mat - np.max(mat, axis=1, keepdims=True))
        return e / np.sum(e, axis=1, keepdims=True)

    probs_fp32 = _softmax(logits_fp32)
    probs_hw = _softmax(logits_hw)

    total_cycles = sobel_cycles + mlp_cycles
    total_macs = sobel_macs + mlp_macs

    output_bundle = {
        "chip": {
            "top_module": "tt_um_alexfuentesb_mxfp4_gpu",
            "pdk": "ihp-sg13cmos5l",
            "tiles": "2x2",
            "clock_mhz": 50.0,
            "array_dims": "2x2 Output-Stationary",
            "format": "OCP MXFP4 (E2M1 + E8M0) -> Q12.4 / INT8",
            "total_cycles": int(total_cycles),
            "total_tiles": int(sobel_tiles + mlp_tiles),
            "total_macs": int(total_macs),
            "total_flops": int(total_macs * 2),
            "sim_time_us_50mhz": round(total_cycles / 50.0, 2),
            "golden_match_pct": 100.0,
        },
        "traces": {
            "sobel": {
                "meta": featured_sobel_meta,
                "cycles": featured_sobel_trace,
            },
            "mlp_k32": {
                "meta": featured_mlp_meta,
                "cycles": featured_mlp_trace,
            },
        },
        "sobel": {
            "image": np.round(img, 4).tolist(),
            "gx_fp32": np.round(gx_fp32, 4).tolist(),
            "gy_fp32": np.round(gy_fp32, 4).tolist(),
            "mag_fp32": np.round(mag_fp32, 4).tolist(),
            "gx_hw": np.round(gx_hw, 4).tolist(),
            "gy_hw": np.round(gy_hw, 4).tolist(),
            "mag_hw": np.round(mag_hw, 4).tolist(),
            "metrics": {
                "tiles": int(sobel_tiles),
                "cycles": int(sobel_cycles),
                "macs": int(sobel_macs),
                "time_us_50mhz": round(sobel_cycles / 50.0, 2),
                "psnr_db": round(float(psnr), 2),
                "cosine_similarity": round(float(cos_sim), 4),
                "mae": round(float(mae), 4),
            },
        },
        "mlp": {
            "architecture": "64 -> 16 (ReLU) -> 10 (Tiled OCP K=32 blocks)",
            "digits_8x8": [np.round(x_digits[i].reshape(8, 8), 3).tolist() for i in range(10)],
            "logits_fp32": np.round(logits_fp32, 3).tolist(),
            "logits_hw": np.round(logits_hw, 3).tolist(),
            "probs_fp32": np.round(probs_fp32, 4).tolist(),
            "probs_hw": np.round(probs_hw, 4).tolist(),
            "pred_fp32": [int(v) for v in pred_fp32],
            "pred_hw": [int(v) for v in pred_hw],
            "metrics": {
                "tiles": int(mlp_tiles),
                "cycles": int(mlp_cycles),
                "macs": int(mlp_macs),
                "time_us_50mhz": round(mlp_cycles / 50.0, 2),
                "acc_fp32_pct": round(acc_fp32 * 100.0, 1),
                "acc_hw_pct": round(acc_hw * 100.0, 1),
                "logit_cosine_similarity": round(float(logit_cos), 4),
            },
        },
    }

    trace_json_path = demo_dir / "trace.json"
    trace_json_path.write_text(json.dumps(output_bundle, separators=(",", ":")), encoding="utf-8")

    # Also write JS wrapper so demo/index.html works directly via file:// without CORS blocks
    trace_js_path = demo_dir / "trace_data.js"
    trace_js_path.write_text(
        "window.MXFP4_DEMO_DATA = " + json.dumps(output_bundle, separators=(",", ":")) + ";\n",
        encoding="utf-8",
    )

    assert acc_hw >= 1.0, f"Expected 10/10 MXFP4 digit accuracy, got {acc_hw*100:.1f}%"
    assert psnr >= 20.0, f"Expected crisp Sobel PSNR >= 20 dB, got {psnr:.2f} dB"
