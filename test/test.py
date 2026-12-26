# SPDX-FileCopyrightText: © 2026 Alex Fuentes
# SPDX-License-Identifier: Apache-2.0
"""
Pin-level cocotb verification suite for tt_um_alexfuentesb_mxfp4_gpu.

Strictly interacts ONLY with the standard Tiny Tapeout top-level pins
(ui_in, uo_out, uio_in, uio_out, uio_oe, ena, clk, rst_n) so the exact same
test suite passes both RTL simulation and post-synthesis Gate-Level Simulation
(GATES=yes) in GitHub Actions.
"""

import numpy as np
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

from golden_mxfp4 import (
    CMD_CLEAR,
    CMD_FLUSH,
    CMD_LOAD_A,
    CMD_LOAD_SCALE_A,
    CMD_LOAD_SCALE_W,
    CMD_NOP,
    CMD_READ_OUT,
    CMD_STEP_W,
    PE_COORDS,
    dequantize_mxfp4_block,
    golden_tile_matmul,
    int16_to_le_bytes,
    le_bytes_to_int16,
    quantize_mxfp4_block,
    u8_to_int8,
)


def _pack_uio(cmd: int, out_mode: int = 0) -> int:
    return ((out_mode & 1) << 3) | (cmd & 0x7)


async def reset_dut(dut):
    """Apply clean synchronous active-low reset and verify zero X-states."""
    dut.ena.value = 1
    dut.ui_in.value = 0
    dut.uio_in.value = _pack_uio(CMD_NOP, 0)
    dut.rst_n.value = 0
    await ClockCycles(dut.clk, 6)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)


async def send_cmd(dut, cmd: int, data: int = 0, out_mode: int = 0):
    """Drive pins cleanly on FallingEdge and clock on RisingEdge (GL-sim race-free)."""
    await FallingEdge(dut.clk)
    dut.ui_in.value = int(data) & 0xFF
    dut.uio_in.value = _pack_uio(cmd, out_mode)
    await RisingEdge(dut.clk)


async def read_status(dut):
    """Sample status flags from uio_out[7:4] after settling on FallingEdge."""
    await FallingEdge(dut.clk)
    uio = int(dut.uio_out.value)
    return {
        "busy": bool((uio >> 4) & 1),
        "valid": bool((uio >> 5) & 1),
        "sat": bool((uio >> 6) & 1),
        "nan": bool((uio >> 7) & 1),
    }


async def run_tile_on_chip(
    dut,
    a_codes: np.ndarray,
    w_codes: np.ndarray,
    scale_a: int,
    scale_w: int,
    out_mode: int = 0,
    insert_nops: bool = False,
):
    """
    Stream a (2, K) x (K, 2) E2M1 tile with shared E8M0 scales through the chip's
    8-bit pins and read back all 4 outputs in row-major order via pipelined READ_OUT.

    Returns (out_2x2, sat_2x2, nan_flag, valid_after_flush).
    """
    k_len = a_codes.shape[1]

    await send_cmd(dut, CMD_CLEAR)
    await send_cmd(dut, CMD_LOAD_SCALE_A, scale_a)
    await send_cmd(dut, CMD_LOAD_SCALE_W, scale_w)

    for k in range(k_len):
        packed_a = (int(a_codes[1, k]) << 4) | int(a_codes[0, k])
        packed_w = (int(w_codes[k, 1]) << 4) | int(w_codes[k, 0])
        await send_cmd(dut, CMD_LOAD_A, packed_a)
        if insert_nops and (k % 2 == 0):
            await send_cmd(dut, CMD_NOP, 0xA5)
        await send_cmd(dut, CMD_STEP_W, packed_w)
        if insert_nops and (k % 2 == 1):
            await send_cmd(dut, CMD_NOP, 0x5A)

    # Flush 2 cycles to drain 2x2 systolic wavefront
    await send_cmd(dut, CMD_FLUSH)
    if insert_nops:
        await send_cmd(dut, CMD_NOP)
    await send_cmd(dut, CMD_FLUSH)

    status = await read_status(dut)
    valid_after_flush = status["valid"]
    nan_flag = status["nan"]
    assert not status["busy"], "Expected busy=0 after 2 FLUSH cycles"

    # Pipelined READ_OUT (2-cycle latency, 1 byte/cycle sustained throughput)
    if out_mode == 0:
        # 8 reads: (pe0 lo, pe0 hi, pe1 lo, pe1 hi, pe2 lo, pe2 hi, pe3 lo, pe3 hi)
        reqs = [(pe << 1) | bhi for pe in range(4) for bhi in (0, 1)]
    else:
        # 4 reads: pe0..pe3 (byte_hi = 0)
        reqs = [pe << 1 for pe in range(4)]

    raw_bytes = []
    raw_sats = []

    # Issue N read requests + 2 trailing NOPs to drain the 2-stage scale_unit pipeline
    total_cycles = len(reqs) + 2
    for idx in range(total_cycles):
        await FallingEdge(dut.clk)
        # Sample result from request issued 2 cycles ago (already settled at FallingEdge)
        if idx >= 2:
            raw_bytes.append(int(dut.uo_out.value))
            raw_sats.append(bool((int(dut.uio_out.value) >> 6) & 1))
        if idx < len(reqs):
            dut.ui_in.value = reqs[idx]
            dut.uio_in.value = _pack_uio(CMD_READ_OUT, out_mode)
        else:
            dut.ui_in.value = 0
            dut.uio_in.value = _pack_uio(CMD_NOP, out_mode)
        await RisingEdge(dut.clk)

    # Final sample after last RisingEdge
    await FallingEdge(dut.clk)
    if len(raw_bytes) < len(reqs):
        raw_bytes.append(int(dut.uo_out.value))
        raw_sats.append(bool((int(dut.uio_out.value) >> 6) & 1))

    assert len(raw_bytes) == len(reqs)

    out_2x2 = np.zeros((2, 2), dtype=np.int32)
    sat_2x2 = np.zeros((2, 2), dtype=bool)

    if out_mode == 0:
        for pe_idx, (r, c) in enumerate(PE_COORDS):
            lo = raw_bytes[2 * pe_idx]
            hi = raw_bytes[2 * pe_idx + 1]
            out_2x2[r, c] = le_bytes_to_int16(lo, hi)
            assert raw_sats[2 * pe_idx] == raw_sats[2 * pe_idx + 1], (
                f"sat_flag mismatch between lo/hi bytes for PE{pe_idx}"
            )
            sat_2x2[r, c] = raw_sats[2 * pe_idx]
    else:
        for pe_idx, (r, c) in enumerate(PE_COORDS):
            out_2x2[r, c] = u8_to_int8(raw_bytes[pe_idx])
            sat_2x2[r, c] = raw_sats[pe_idx]

    return out_2x2, sat_2x2, nan_flag, valid_after_flush


@cocotb.test()
async def test_reset_and_pins(dut):
    """Verify clean reset, constant uio_oe = 0xF0, and zero X-states."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_dut(dut)

    assert int(dut.uio_oe.value) == 0xF0, f"Expected uio_oe=0xF0, got {dut.uio_oe.value}"
    assert int(dut.uo_out.value) == 0, f"Expected uo_out=0 after reset, got {dut.uo_out.value}"
    status = await read_status(dut)
    assert not status["busy"]
    assert not status["valid"]
    assert not status["sat"]
    assert not status["nan"]


@cocotb.test()
async def test_directed_edge_cases(dut):
    """
    Directed tests covering:
      1. Identity & asymmetric matrices verifying row-major C[0,0]..C[1,1] & little-endian Q12.4
      2. Zeros and -0.0 (4'b1000)
      3. Subnormals (+/-0.5) & max E2M1 (+/-6.0)
      4. IEEE-754 RNE ties-to-even (both positive & negative)
      5. Saturation / overflow + zero invariance with extreme scales
      6. OCP 0xFF NaN propagation (including NaN * 0)
      7. Mid-wavefront NOP stalls
    """
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_dut(dut)

    # 1. Distinct outputs across all 4 PEs to prove row-major & endianness
    # A = [[1.0, 2.0], [3.0, -4.0]], W = [[0.5, -1.5], [1.0, 6.0]]
    # Codes: 1.0=2, 2.0=4, 3.0=5, -4.0=14; 0.5=1, -1.5=11, 1.0=2, 6.0=7
    # C = [[2.5, 10.5], [-2.5, -28.5]]
    # In Q12.4 (*16): [[40, 168], [-40, -456]]
    a1 = np.array([[2, 4], [5, 14]], dtype=np.uint8)
    w1 = np.array([[1, 11], [2, 7]], dtype=np.uint8)
    for mode in (0, 1):
        out, sat, nan, valid = await run_tile_on_chip(dut, a1, w1, 127, 127, out_mode=mode)
        exp, exp_sat, exp_nan = golden_tile_matmul(a1, w1, 127, 127, out_mode=mode)
        assert valid
        assert nan == exp_nan
        assert np.array_equal(out, exp), f"mode={mode}: got {out}, expected {exp}"
        assert np.array_equal(sat, exp_sat), f"mode={mode}: sat got {sat}, expected {exp_sat}"

    # Verify exact little-endian bytes for C[1,1] = -28.5 -> Q12.4 = -456 = 0xFE38
    lo_exp, hi_exp = int16_to_le_bytes(-456)
    assert (lo_exp, hi_exp) == (0x38, 0xFE)

    # 2. Zeros and -0.0 (4'b1000 = 8)
    a_zero = np.array([[8, 0, 8], [0, 8, 0]], dtype=np.uint8)
    w_zero = np.array([[7, 15], [8, 1], [15, 7]], dtype=np.uint8)
    out, sat, nan, valid = await run_tile_on_chip(dut, a_zero, w_zero, 200, 200, out_mode=0)
    assert valid and not nan
    assert np.array_equal(out, np.zeros((2, 2), dtype=np.int32))
    assert not np.any(sat), "Zero * huge finite scale must NOT set sat_flag"

    # 3. Subnormals (0.5 * 0.5 = 0.25) and negative subnormals (-0.5 * 0.5 = -0.25)
    a_sub = np.array([[1], [9]], dtype=np.uint8)
    w_sub = np.array([[1, 9]], dtype=np.uint8)
    for sa, sw in [(127, 127), (126, 126), (125, 127), (124, 127)]:
        for mode in (0, 1):
            out, sat, nan, valid = await run_tile_on_chip(dut, a_sub, w_sub, sa, sw, out_mode=mode)
            exp, exp_sat, exp_nan = golden_tile_matmul(a_sub, w_sub, sa, sw, out_mode=mode)
            assert valid and nan == exp_nan
            assert np.array_equal(out, exp), f"subnormal sa={sa} sw={sw} m={mode}: {out} vs {exp}"
            assert np.array_equal(sat, exp_sat)

    # 4. RNE tie-to-even verification in INT8 (scale_a=127, scale_w=127 => shift=-2 on Q2):
    # Products of 0.5, 1.5, 2.5, 3.5 -> RNE must produce 0, 2, 2, 4 (and negatives 0, -2, -2, -4)
    # Build K=2 producing: C[0,0]=0.5, C[0,1]=1.5, C[1,0]=2.5, C[1,1]=-3.5
    # Using W=[[1.0, 1.0], [0.5, 1.5]] (codes [[2,2],[1,3]]) -> simpler: test via K=1 with scale shift!
    # With scale_a=126 (0.5), scale_w=127 (1.0), INT8 shifts Q2 by -3 (divide by 8):
    # Make Q2 = {+4 (0.5->0), +12 (1.5->2), -20 (-2.5->-2), -28 (-3.5->-4)}
    # A=[[1.0, 0.0], [-1.0, -4.0]], W=[[1.0, 3.0], [1.0, 1.0]]?
    # Even cleaner: K=2:
    # A = [[1.0, 0.0], [-2.0, -0.5]] (q1: [[2,0],[-4,-1]])
    # W = [[1.0, 3.0], [2.0, 4.0]]   (q1: [[2,6],[4,8]]) ->
    #   C00_q2 = 2*2 + 0 = +4   (/8 = +0.5 -> RNE 0)
    #   C01_q2 = 2*6 + 0 = +12  (/8 = +1.5 -> RNE +2)
    #   C10_q2 = -4*2 + -1*4 = -12 (/8 = -1.5 -> RNE -2)
    #   C11_q2 = -4*6 + -1*8 = -32 (/8 = -4.0 -> -4)
    a_rne = np.array([[2, 0], [12, 9]], dtype=np.uint8)
    w_rne = np.array([[2, 5], [4, 6]], dtype=np.uint8)
    out, sat, nan, valid = await run_tile_on_chip(dut, a_rne, w_rne, 126, 127, out_mode=1)
    assert np.array_equal(out, np.array([[0, 2], [-2, -4]], dtype=np.int32)), f"RNE mismatch: {out}"
    assert not np.any(sat) and not nan and valid

    # Also test +/-2.5 -> +/-2 and +/-3.5 -> +/-4 (Q2 = +20, -20, +28, -28 with /8)
    # A=[[2.0, 1.0], [-2.0, -1.0]] (q1: [[4,2],[-4,-2]]), W=[[2.0, 3.0], [2.0, 2.0]] (q1: [[4,6],[4,4]])
    # C00_q2 = 16+8=24 (3.0), try A=[[1.5, 2.0], [-1.5, -2.0]] (q1:[[3,4],[-3,-4]]), W=[[2.0, 4.0], [2.0, 2.0]] (q1:[[4,8],[4,4]])
    # C00_q2 = 12+16=28 (+3.5 -> +4), C01_q2 = 24+16=40 (+5.0)
    # Exact +/-2.5 & +/-3.5:
    # A=[[2.0, 1.0], [-2.0, -1.0]] (q1: [[4,2],[-4,-2]]), W=[[2.0, 3.0], [1.0, 1.0]] (q1: [[4,6],[2,2]])
    # C00_q2 = 16+4 = +20 (+2.5 -> +2), C01_q2 = 24+4 = +28 (+3.5 -> +4)
    # C10_q2 = -20 (-2.5 -> -2),        C11_q2 = -28 (-3.5 -> -4)
    a_rne2 = np.array([[4, 2], [12, 10]], dtype=np.uint8)
    w_rne2 = np.array([[4, 5], [2, 2]], dtype=np.uint8)
    out, sat, nan, valid = await run_tile_on_chip(dut, a_rne2, w_rne2, 126, 127, out_mode=1)
    assert np.array_equal(out, np.array([[2, 4], [-2, -4]], dtype=np.int32)), f"RNE2 mismatch: {out}"

    # 5. Saturation / overflow in Q12.4 and INT8
    a_max = np.array([[7, 7], [15, 15]], dtype=np.uint8)  # +6, -6
    w_max = np.array([[7, 15], [7, 15]], dtype=np.uint8)  # +6, -6
    for sa, sw in [(140, 140), (254, 254), (132, 127)]:
        for mode in (0, 1):
            out, sat, nan, valid = await run_tile_on_chip(dut, a_max, w_max, sa, sw, out_mode=mode)
            exp, exp_sat, exp_nan = golden_tile_matmul(a_max, w_max, sa, sw, out_mode=mode)
            assert valid and nan == exp_nan
            assert np.array_equal(out, exp), f"sat sa={sa} sw={sw} m={mode}: {out} vs {exp}"
            assert np.array_equal(sat, exp_sat)

    # 6. OCP E8M0 NaN propagation (including NaN * 0)
    for sa, sw in [(0xFF, 127), (127, 0xFF), (0xFF, 0xFF)]:
        for a_mat, w_mat in [(a1, w1), (a_zero, w_zero)]:
            for mode in (0, 1):
                out, sat, nan, valid = await run_tile_on_chip(dut, a_mat, w_mat, sa, sw, out_mode=mode)
                exp, exp_sat, exp_nan = golden_tile_matmul(a_mat, w_mat, sa, sw, out_mode=mode)
                assert valid and nan is True and exp_nan is True
                assert np.array_equal(out, exp)
                assert not np.any(sat)

    # 7. NOP stall safety mid-wavefront
    out, sat, nan, valid = await run_tile_on_chip(
        dut, a1, w1, 128, 126, out_mode=0, insert_nops=True
    )
    exp, exp_sat, exp_nan = golden_tile_matmul(a1, w1, 128, 126, out_mode=0)
    assert valid and nan == exp_nan
    assert np.array_equal(out, exp)
    assert np.array_equal(sat, exp_sat)


@cocotb.test()
async def test_full_ocp_k32_and_tiled_k64(dut):
    """
    Verify:
      - Full single-pass OCP MXFP4 k=32 block GEMM (2x32 * 32x2 = 128 MACs)
      - Multi-block tiled K=64 GEMM split across two 32-element OCP MXFP4 blocks
    """
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_dut(dut)

    rng = np.random.default_rng(42)

    # Single-pass full OCP k=32 block
    a32 = rng.integers(0, 16, size=(2, 32), dtype=np.uint8)
    w32 = rng.integers(0, 16, size=(32, 2), dtype=np.uint8)
    for mode in (0, 1):
        out, sat, nan, valid = await run_tile_on_chip(dut, a32, w32, 127, 126, out_mode=mode)
        exp, exp_sat, exp_nan = golden_tile_matmul(a32, w32, 127, 126, out_mode=mode)
        assert valid and nan == exp_nan
        assert np.array_equal(out, exp)
        assert np.array_equal(sat, exp_sat)

    # Tiled K=64 GEMM across two 32-element OCP MXFP4 blocks with different E8M0 scales
    a_fp = rng.uniform(0.2, 1.8, size=(2, 64))
    w_fp = rng.uniform(-0.5, 1.5, size=(64, 2))
    # Give block 1 a 4x larger dynamic range than block 0 to exercise per-block E8M0 scaling!
    a_fp[:, 32:] *= 4.0
    w_fp[32:, :] *= 0.25

    hw_accum = np.zeros((2, 2), dtype=np.float64)
    gold_accum = np.zeros((2, 2), dtype=np.float64)
    dequant_accum = np.zeros((2, 2), dtype=np.float64)
    for k0 in (0, 32):
        ac, sa = quantize_mxfp4_block(a_fp[:, k0 : k0 + 32])
        wc, sw = quantize_mxfp4_block(w_fp[k0 : k0 + 32, :])
        out_q, _, nan, valid = await run_tile_on_chip(dut, ac, wc, sa, sw, out_mode=0)
        exp_q, _, _ = golden_tile_matmul(ac, wc, sa, sw, out_mode=0)
        assert valid and not nan
        assert np.array_equal(out_q, exp_q)
        hw_accum += out_q.astype(np.float64) / 16.0
        gold_accum += exp_q.astype(np.float64) / 16.0
        dequant_accum += dequantize_mxfp4_block(ac, sa) @ dequantize_mxfp4_block(wc, sw)

    assert np.array_equal(hw_accum, gold_accum)
    # Q12.4 rounding error per block is <= 0.03125, so over 2 blocks <= 0.0625
    assert np.max(np.abs(hw_accum - dequant_accum)) <= 0.0625 + 1e-9
    fp32_ref = a_fp @ w_fp
    rel_err = np.linalg.norm(hw_accum - fp32_ref) / (np.linalg.norm(fp32_ref) + 1e-9)
    dut._log.info(f"Tiled K=64 MXFP4 vs FP32 relative L2 error: {rel_err:.4f}")
    assert rel_err < 0.15, f"Unexpectedly high MXFP4 quantization error: {rel_err}"


@cocotb.test()
async def test_randomized_120_matmuls(dut):
    """
    120 randomized matrix multiplications (varying K, E2M1 values, E8M0 scales,
    both Q12.4 and INT8 modes) checked bit-for-bit against golden_mxfp4.py.
    """
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())
    await reset_dut(dut)

    rng = np.random.default_rng(20260404)
    k_choices = [1, 2, 3, 4, 5, 8, 9, 12, 16, 32]

    for trial in range(120):
        k_len = int(k_choices[trial % len(k_choices)])
        a_codes = rng.integers(0, 16, size=(2, k_len), dtype=np.uint8)
        w_codes = rng.integers(0, 16, size=(k_len, 2), dtype=np.uint8)

        # Mix normal scales, small scales (right-shift RNE), large scales (saturation), and NaN
        bucket = trial % 6
        if bucket in (0, 1, 2):
            sa = int(rng.integers(123, 132))
            sw = int(rng.integers(123, 132))
        elif bucket == 3:
            sa = int(rng.integers(105, 125))
            sw = int(rng.integers(110, 128))
        elif bucket == 4:
            sa = int(rng.integers(130, 150))
            sw = int(rng.integers(128, 145))
        else:
            # Extreme corner scales including 0, 254, 255 (NaN)
            sa = int(rng.choice([0, 1, 110, 127, 145, 254, 255]))
            sw = int(rng.choice([0, 1, 110, 127, 145, 254, 255]))

        out_mode = trial % 2
        insert_nops = (trial % 15 == 0)

        out, sat, nan, valid = await run_tile_on_chip(
            dut, a_codes, w_codes, sa, sw, out_mode=out_mode, insert_nops=insert_nops
        )
        exp, exp_sat, exp_nan = golden_tile_matmul(a_codes, w_codes, sa, sw, out_mode=out_mode)

        assert valid, f"trial={trial}: result_valid not asserted"
        assert nan == exp_nan, f"trial={trial}: nan got {nan}, expected {exp_nan}"
        assert np.array_equal(out, exp), (
            f"trial={trial} K={k_len} sa={sa} sw={sw} mode={out_mode}: got {out}, expected {exp}"
        )
        assert np.array_equal(sat, exp_sat), (
            f"trial={trial} K={k_len} sa={sa} sw={sw} mode={out_mode}: sat got {sat}, expected {exp_sat}"
        )

    dut._log.info("All 120 randomized MXFP4 systolic matmuls matched golden model bit-for-bit!")
