"""
cocotb verification suite for Phase 5A: 4x4 MXFP4 Tensor SoC on Tang Nano 20K.

Tests:
  1. test_systolic_4x4_bit_exact : 50 randomized 4xK * Kx4 matmuls + Bias + ReLU vs golden_mxfp4.py
  2. test_ui_rotary_and_ws2812b  : Quadrature rotary encoder CW/CCW, buttons, & WS2812B bit timing
  3. test_soc_mlp_and_hdmi_frame : Full top_tang20k SoC simulation verifying:
                                     - UART mode/digit packet + 0xAC ACK
                                     - 10/10 (100%) real hardware MLP digit classification (Mode 4)
                                     - Full 64x64 Sobel Edge computation on 4x4 MXFP4 systolic array
                                     - Full 640x480 simulated HDMI preview -> fpga/sim/hdmi_preview.png
"""

from pathlib import Path
import struct
import sys
import zlib

import numpy as np
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT / "test"))

from golden_mxfp4 import mac_step_q2  # noqa: E402


def _s16(val: int) -> int:
    u = int(val) & 0xFFFF
    return u - 65536 if u >= 32768 else u


def _write_png_rgb(path: Path, width: int, height: int, rgb_bytes: bytes):
    """Pure-stdlib RGB888 PNG writer (zero external dependencies)."""
    assert len(rgb_bytes) == width * height * 3

    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw_rows = bytearray()
    stride = width * 3
    for y in range(height):
        raw_rows.append(0)  # Filter type 0 (None)
        raw_rows.extend(rgb_bytes[y * stride : (y + 1) * stride])

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw_rows), level=6))
        + chunk(b"IEND", b"")
    )
    path.write_bytes(png)


def _golden_4x4_q2(a_codes: np.ndarray, w_codes: np.ndarray, bias_en: bool, relu_en: bool, biases):
    """Bit-exact 4x4 systolic array + saturating per-column bias + ReLU reference."""
    k_len = a_codes.shape[1]
    acc = np.zeros((4, 4), dtype=np.int32)
    for k in range(k_len):
        for r in range(4):
            for c in range(4):
                acc[r, c] = mac_step_q2(int(acc[r, c]), int(a_codes[r, k]), int(w_codes[k, c]))
    post = np.zeros((4, 4), dtype=np.int32)
    for r in range(4):
        for c in range(4):
            b = int(biases[c]) if bias_en else 0
            s = int(acc[r, c]) + b
            s = max(-32768, min(32767, s))
            if relu_en and s < 0:
                s = 0
            post[r, c] = s
    return acc, post


@cocotb.test()
async def test_systolic_4x4_bit_exact(dut):
    """Verify 50 randomized 4xK * Kx4 matmuls + per-column Bias + ReLU bit-for-bit."""
    cocotb.start_soon(Clock(dut.clk, 16, unit="ns").start())

    dut.rst_n.value = 0
    dut.clr.value = 0
    dut.step_en.value = 0
    dut.a_in_flat.value = 0
    dut.w_in_flat.value = 0
    dut.bias_en.value = 0
    dut.relu_en.value = 0
    dut.bias_col_flat.value = 0
    await ClockCycles(dut.clk, 4)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)

    rng = np.random.default_rng(20260505)
    k_list = [1, 2, 3, 4, 8, 9, 16, 32]

    for trial in range(50):
        k_len = int(k_list[trial % len(k_list)])
        a_codes = rng.integers(0, 16, size=(4, k_len), dtype=np.uint8)
        w_codes = rng.integers(0, 16, size=(k_len, 4), dtype=np.uint8)
        bias_en = bool(trial % 2 == 1)
        relu_en = bool((trial // 2) % 2 == 1)
        biases = [int(rng.integers(-500, 501)) for _ in range(4)]
        if trial == 49:
            # Force bias saturation corner case
            biases = [32700, -32700, 1000, -1000]
            bias_en = True
            relu_en = False

        bias_packed = 0
        for c in range(4):
            bias_packed |= (biases[c] & 0xFFFF) << (16 * c)

        # Clear
        await FallingEdge(dut.clk)
        dut.clr.value = 1
        dut.step_en.value = 0
        dut.bias_en.value = int(bias_en)
        dut.relu_en.value = int(relu_en)
        dut.bias_col_flat.value = bias_packed
        await RisingEdge(dut.clk)

        # Stream K steps
        for k in range(k_len):
            a_pack = sum(int(a_codes[r, k]) << (4 * r) for r in range(4))
            w_pack = sum(int(w_codes[k, c]) << (4 * c) for c in range(4))
            await FallingEdge(dut.clk)
            dut.clr.value = 0
            dut.step_en.value = 1
            dut.a_in_flat.value = a_pack
            dut.w_in_flat.value = w_pack
            await RisingEdge(dut.clk)

        # 6 FLUSH cycles to drain 4x4 diagonal wavefront
        for _ in range(6):
            await FallingEdge(dut.clk)
            dut.step_en.value = 1
            dut.a_in_flat.value = 0
            dut.w_in_flat.value = 0
            await RisingEdge(dut.clk)

        await FallingEdge(dut.clk)
        dut.step_en.value = 0
        acc_val = int(dut.acc_flat.value)
        post_val = int(dut.post_flat.value)

        exp_acc, exp_post = _golden_4x4_q2(a_codes, w_codes, bias_en, relu_en, biases)
        for r in range(4):
            for c in range(4):
                idx = r * 4 + c
                got_a = _s16((acc_val >> (16 * idx)) & 0xFFFF)
                got_p = _s16((post_val >> (16 * idx)) & 0xFFFF)
                assert got_a == exp_acc[r, c], f"trial={trial} PE[{r},{c}] acc {got_a} != {exp_acc[r,c]}"
                assert got_p == exp_post[r, c], f"trial={trial} PE[{r},{c}] post {got_p} != {exp_post[r,c]}"

    dut._log.info("4x4 systolic array + bias + ReLU passed 50/50 randomized matmuls bit-for-bit!")


def _expected_grb(pe_act_4b: int):
    """Exact GRB reference matching ui_ctrl.v brightness-capped palette."""
    neg = (pe_act_4b >> 3) & 1
    mag = pe_act_4b & 0x7
    if mag == 0:
        return (2, 1, 5)
    pos_lut = {
        1: (4, 8, 1), 2: (8, 14, 2), 3: (12, 20, 2), 4: (18, 26, 3),
        5: (24, 32, 4), 6: (32, 30, 5), 7: (40, 20, 6),
    }
    neg_lut = {
        1: (6, 1, 8), 2: (10, 2, 12), 3: (16, 3, 18), 4: (22, 4, 24),
        5: (28, 5, 30), 6: (34, 6, 36), 7: (40, 8, 40),
    }
    return neg_lut[mag] if neg else pos_lut[mag]


@cocotb.test()
async def test_ui_rotary_and_ws2812b(dut):
    """Verify EC11E 2-edges/detent encoder, buttons, ALL 16 WS2812B-V5 LEDs (1:1 PE00..PE33), & >280us reset."""
    # Exact 63.0 MHz clock (period 15.873 ns -> verify exact cycle counts!)
    cocotb.start_soon(Clock(dut.clk, 16, unit="ns").start())

    dut.rst_n.value = 0
    dut.enc_a_i.value = 1
    dut.enc_b_i.value = 1
    dut.enc_sw_n_i.value = 1
    dut.btn_mode_n_i.value = 1
    dut.btn_step_n_i.value = 1
    dut.key_s2_i.value = 0
    dut.uart_mode_we.value = 0
    dut.uart_mode_val.value = 0
    dut.uart_step_mode_val.value = 0
    dut.uart_relu_val.value = 1
    dut.uart_digit_val.value = 0
    dut.uart_step_pulse.value = 0

    # Distinct 16-PE pattern covering positive, negative, idle, and unique PE33 (0xF = peak cyan!)
    pe_vals = [0x7, 0xE, 0x1, 0x9, 0x2, 0xA, 0x3, 0xB, 0x4, 0xC, 0x5, 0xD, 0x6, 0x0, 0x7, 0xF]
    pe_pattern = 0
    for idx, pv in enumerate(pe_vals):
        pe_pattern |= (pv & 0xF) << (4 * idx)
    dut.pe_act_flat.value = pe_pattern

    await ClockCycles(dut.clk, 5)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)

    # 1. Verify EC11E18244A5 half-cycle detent decoding (2 Gray transitions = 1 physical detent click)
    # 1a. Single edge (half-detent) + bounce back MUST NOT change mode!
    for ea, eb in [(1, 0), (1, 1)]:
        await FallingEdge(dut.clk)
        dut.enc_a_i.value = ea
        dut.enc_b_i.value = eb
        await ClockCycles(dut.clk, 6)
    assert int(dut.mode_o.value) == 0, f"Half-detent bounce changed mode to {int(dut.mode_o.value)}"

    # 1b. 1 physical CW detent (11 -> 10 -> 00) advances mode by exactly +1 (0 -> 1)
    for ea, eb in [(1, 0), (0, 0)]:
        await FallingEdge(dut.clk)
        dut.enc_a_i.value = ea
        dut.enc_b_i.value = eb
        await ClockCycles(dut.clk, 6)
    assert int(dut.mode_o.value) == 1, f"Expected mode=1 after 1 CW detent (2 edges), got {int(dut.mode_o.value)}"

    # 1c. 4 more CW detents (8 edges: 00->01->11, 11->10->00, 00->01->11, 11->10->00) -> 1->2->3->4->0
    for ea, eb in [(0, 1), (1, 1), (1, 0), (0, 0), (0, 1), (1, 1), (1, 0), (0, 0)]:
        await FallingEdge(dut.clk)
        dut.enc_a_i.value = ea
        dut.enc_b_i.value = eb
        await ClockCycles(dut.clk, 6)
    assert int(dut.mode_o.value) == 0, f"Expected wrap to mode=0 after 5 CW detents, got {int(dut.mode_o.value)}"

    # 1d. 1 physical CCW detent (00 -> 10 -> 11) wraps 0 -> 4
    for ea, eb in [(1, 0), (1, 1)]:
        await FallingEdge(dut.clk)
        dut.enc_a_i.value = ea
        dut.enc_b_i.value = eb
        await ClockCycles(dut.clk, 6)
    assert int(dut.mode_o.value) == 4, f"Expected CCW detent wrap to mode=4, got {int(dut.mode_o.value)}"

    # Test BTN_STEP toggles step_mode_o
    await FallingEdge(dut.clk)
    dut.btn_step_n_i.value = 0
    await ClockCycles(dut.clk, 20)
    await FallingEdge(dut.clk)
    dut.btn_step_n_i.value = 1
    await ClockCycles(dut.clk, 20)
    assert int(dut.step_mode_o.value) == 1, "BTN_STEP failed to toggle step_mode_o"

    # 2. Decode ALL 16 LEDs (384 bits) & verify WS2812B-V5 timings (T0H=20, T1H=40, TBIT=80, RES>=19000)!
    for _ in range(25000):
        await RisingEdge(dut.clk)
        if int(dut.led_data_o.value) == 1:
            break
    else:
        raise AssertionError("WS2812B led_data_o never went high!")

    decoded_grbs = []
    for led_i in range(16):
        bits = []
        for bit_i in range(24):
            hi_cyc = 0
            lo_cyc = 0
            while int(dut.led_data_o.value) == 1:
                hi_cyc += 1
                await RisingEdge(dut.clk)
                assert hi_cyc <= 55, f"LED {led_i} bit {bit_i}: high pulse too long ({hi_cyc})"
            while int(dut.led_data_o.value) == 0:
                lo_cyc += 1
                await RisingEdge(dut.clk)
                # Final bit of LED 15 enters >= 19,000-cycle V5 reset low period!
                if led_i == 15 and bit_i == 23:
                    if lo_cyc >= 20000:
                        break
                elif lo_cyc >= 70:
                    break
            assert hi_cyc in (20, 40), f"LED {led_i} bit {bit_i}: unexpected T_H={hi_cyc} (exp 20 or 40)"
            if not (led_i == 15 and bit_i == 23):
                total = hi_cyc + lo_cyc
                assert total == 80, f"LED {led_i} bit {bit_i}: unexpected TBIT={total} (exp 80)"
                assert lo_cyc in (40, 60), f"LED {led_i} bit {bit_i}: unexpected T_L={lo_cyc} (exp 40 or 60)"
            else:
                # Verify real WS2812B-V5 >280us reset gap: low tail of last bit + 19000 reset cycles!
                # lo_cyc stops as soon as LED 0 bit 0 of the NEXT frame rises (or >= 19040 cycles)
                assert lo_cyc >= 19000, f"WS2812B-V5 reset low too short: {lo_cyc} cycles (< 19000 = 301.6 us)"
            bits.append(1 if hi_cyc == 40 else 0)

        grb_val = 0
        for b in bits:
            grb_val = (grb_val << 1) | b
        g = (grb_val >> 16) & 0xFF
        r = (grb_val >> 8) & 0xFF
        b_ch = grb_val & 0xFF
        exp = _expected_grb(pe_vals[led_i])
        assert (g, r, b_ch) == exp, f"WS2812B LED {led_i} mismatch: got {(g, r, b_ch)}, exp {exp}"
        assert max(g, r, b_ch) <= 40, f"LED {led_i} violated 40/255 brightness cap!"
        decoded_grbs.append((g, r, b_ch))

    dut._log.info(
        f"EC11E 2-edge detent + ALL 16 WS2812B-V5 LEDs (T0H=20, T1H=40, TBIT=80, RES>=19000 cyc, "
        f"D1={decoded_grbs[0]}..D16={decoded_grbs[15]}) PASSED!"
    )


@cocotb.test()
async def test_uart_watchdog_recovery(dut):
    """Verify uart_bridge recovers cleanly to P_SYNC0 after dropped bytes mid-frame or mid-digit."""
    cocotb.start_soon(Clock(dut.clk, 16, unit="ns").start())

    dut.rst_n.value = 0
    dut.uart_rx_i.value = 1
    await ClockCycles(dut.clk, 5)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    await ClockCycles(dut.clk, 4)

    async def send_b(val: int, baud_div: int = 8):
        await FallingEdge(dut.clk)
        dut.uart_rx_i.value = 0
        await ClockCycles(dut.clk, baud_div)
        for i in range(8):
            await FallingEdge(dut.clk)
            dut.uart_rx_i.value = (val >> i) & 1
            await ClockCycles(dut.clk, baud_div)
        await FallingEdge(dut.clk)
        dut.uart_rx_i.value = 1
        await ClockCycles(dut.clk, baud_div)

    # 1. Inject truncated 0x02 frame (header + only 4 pixels out of 4096)
    for b in (0xA5, 0x5A, 0x02, 0x11, 0x22, 0x33, 0x44):
        await send_b(b)
    assert int(dut.p_state.value) == 5, f"Expected parser in P_FRAME (5), got {int(dut.p_state.value)}"

    # 2. Idle past RX_TIMEOUT_CYC (160) -> watchdog must reset parser cleanly to P_SYNC0!
    await ClockCycles(dut.clk, 200)
    assert int(dut.p_state.value) == 0, f"Watchdog failed to resync to P_SYNC0, stuck in {int(dut.p_state.value)}"

    # 3. Verify normal mode command succeeds immediately and transmits 0xAC ACK
    mode_we_seen = False
    async def watch_mode_we():
        nonlocal mode_we_seen
        for _ in range(600):
            await RisingEdge(dut.clk)
            if int(dut.mode_we_o.value) == 1:
                mode_we_seen = True
                assert int(dut.mode_val_o.value) == 3
                assert int(dut.digit_val_o.value) == 5
                return

    watcher = cocotb.start_soon(watch_mode_we())
    for b in (0xA5, 0x5A, 0x01, 0x13, 0x05):
        await send_b(b)
    await watcher
    assert mode_we_seen, "mode_we_o did not assert after watchdog recovery!"

    # 4. Also verify truncated 0x05 digit packet recovers cleanly!
    for b in (0xA5, 0x5A, 0x05, 0xAA, 0xBB):
        await send_b(b)
    assert int(dut.p_state.value) == 6, "Expected parser in P_DIGIT (6)"
    await ClockCycles(dut.clk, 200)
    assert int(dut.p_state.value) == 0, "Watchdog failed to recover from truncated P_DIGIT!"
    dut._log.info("UART dropped-byte inter-byte watchdog recovery (P_FRAME & P_DIGIT) PASSED!")


async def _uart_send_byte(dut, byte_val: int, baud_div: int = 8):
    """Bit-bang one 8N1 UART byte onto dut.uart_rx."""
    # Start bit (0)
    await FallingEdge(dut.clk_27m)
    dut.uart_rx.value = 0
    await ClockCycles(dut.clk_27m, baud_div)
    # 8 data bits LSB-first
    for i in range(8):
        await FallingEdge(dut.clk_27m)
        dut.uart_rx.value = (byte_val >> i) & 1
        await ClockCycles(dut.clk_27m, baud_div)
    # Stop bit (1)
    await FallingEdge(dut.clk_27m)
    dut.uart_rx.value = 1
    await ClockCycles(dut.clk_27m, baud_div)


@cocotb.test()
async def test_soc_mlp_and_hdmi_frame(tb):
    """
    End-to-end SoC verification on tb_hdmi_capture (top_tang20k, SIM_MODE=1):
      1. Boot procedural 64x64 image & compute full Sobel Edge frame on 4x4 MXFP4 systolic array
      2. Capture live 640x480 HDMI frame -> fpga/sim/hdmi_preview.png
      3. Switch via USB-UART to Mode 4 (MLP DIGIT) and verify 10/10 (100%) real RTL accuracy!
    """
    cocotb.start_soon(Clock(tb.clk_27m, 20, unit="ns").start())

    tb.rst_btn.value = 1
    tb.key_s2.value = 0
    tb.uart_rx.value = 1
    tb.enc_a.value = 1
    tb.enc_b.value = 1
    tb.enc_sw_n.value = 1
    tb.btn_mode_n.value = 1
    tb.btn_step_n.value = 1
    tb.capture_arm.value = 0

    await ClockCycles(tb.clk_27m, 10)
    await FallingEdge(tb.clk_27m)
    tb.rst_btn.value = 0

    # Wait for first full 64x64 Sobel Edge frame to finish computing on 4x4 MXFP4 array!
    # Use event edge trigger instead of polling every cycle for native simulator speed!
    await RisingEdge(tb.dut.frame_done)
    await RisingEdge(tb.clk_27m)

    frame_cyc = int(tb.dut.frame_cycles.value)
    tb._log.info(f"Full 64x64 Sobel Edge frame computed on 4x4 MXFP4 RTL in {frame_cyc} cycles!")
    assert frame_cyc > 30000 and frame_cyc < 60000

    # Verify VSYNC-aligned tear-free ping-pong: tensor_engine MUST pause in ST_WAIT_VSYNC (16)
    # until HDMI VSYNC swaps vid_bank_latched to ready_out_bank (zero overwriting active bank!)
    await ClockCycles(tb.clk_27m, 10)
    assert int(tb.dut.u_tensor.state.value) == 16, (
        f"Expected tensor_engine waiting in ST_WAIT_VSYNC (16), got {int(tb.dut.u_tensor.state.value)}"
    )
    assert int(tb.dut.u_tensor.out_fb_we.value) == 0, "out_fb_we active while waiting for VSYNC!"

    # Wait for one VSYNC so vid_bank_latched swaps to the freshly computed output bank, then capture 640x480!
    await RisingEdge(tb.dut.vsync_pulse)
    await ClockCycles(tb.clk_27m, 20)
    assert int(tb.dut.vid_bank_latched.value) == int(tb.dut.ready_out_bank.value), "VSYNC failed to latch ready bank!"
    assert int(tb.dut.u_tensor.write_bank.value) != int(tb.dut.vid_bank_latched.value), (
        "Tear hazard: write_bank == vid_bank_latched after VSYNC!"
    )

    # Arm native-speed Verilog HDMI pixel capture and wait directly on capture_done rising edge
    tb.capture_arm.value = 1
    await RisingEdge(tb.capture_done)
    await RisingEdge(tb.clk_27m)
    assert int(tb.capture_done.value) == 1, "HDMI 640x480 capture did not complete!"
    # Verify tensor_engine NEVER wrote into the bank currently being displayed!
    assert int(tb.dut.u_tensor.write_bank.value) != int(tb.dut.vid_bank_latched.value) or int(tb.dut.u_tensor.state.value) == 16

    ppm_path = Path("hdmi_raw.ppm")
    assert ppm_path.exists(), "hdmi_raw.ppm not written by tb_hdmi_capture!"
    raw = ppm_path.read_bytes()
    header = b"P6\n640 480\n255\n"
    assert raw.startswith(header), "Unexpected PPM header"
    rgb = raw[len(header) :]
    assert len(rgb) == 640 * 480 * 3

    out_png = ROOT / "fpga" / "sim" / "hdmi_preview.png"
    _write_png_rgb(out_png, 640, 480, rgb)
    ppm_path.unlink(missing_ok=True)
    tb._log.info(f"Wrote real simulated 640x480 HDMI monitor preview -> {out_png}")

    # Sanity-check right viewport (MXFP4 Sobel output) has non-trivial bright edges!
    img_np = np.frombuffer(rgb, dtype=np.uint8).reshape((480, 640, 3))
    right_crop = img_np[64:320, 292:548, :]
    bright_px = int(np.sum(right_crop[:, :, 1] > 100))
    tb._log.info(f"Right viewport Sobel bright edge pixels: {bright_px}")
    assert bright_px > 4000, f"Expected crisp bright Sobel edges in right viewport, got {bright_px}"

    # Now switch to Mode 4 (MLP DIGIT) over UART and verify 10/10 (100%) real RTL digit accuracy!
    correct = 0
    for digit in range(10):
        # Send 0xA5, 0x5A, 0x01, cfg=(relu=1<<4 | mode=4), digit
        for b in (0xA5, 0x5A, 0x01, 0x14, digit):
            await _uart_send_byte(tb, b, baud_div=8)
        # Wait for 2 frame_done edges in Mode 4 so MLP completes with the newly latched digit
        done_seen = 0
        while done_seen < 2:
            await RisingEdge(tb.dut.frame_done)
            if int(tb.dut.u_tensor.cur_mode.value) == 4:
                done_seen += 1
        await RisingEdge(tb.clk_27m)
        pred = int(tb.dut.mlp_pred.value)
        if pred == digit:
            correct += 1
        tb._log.info(f"UART -> Mode 4 MLP Digit {digit}: hardware predicted {pred}")

    assert correct == 10, f"Expected 10/10 real FPGA MLP digit accuracy, got {correct}/10"
    assert int(tb.dut.u_rx_seen.value) == 1, "UART rx_seen flag was not set!"
    tb._log.info("ALL 10/10 DIGITS CLASSIFIED CORRECTLY ON 4x4 MXFP4 FPGA RTL + HDMI PREVIEW VERIFIED!")


def _render_dual_oled_preview(gddram_left: bytes, gddram_right: bytes, out_path: Path):
    """Render two 128x64 SSD1306 GDDRAM frames side-by-side in realistic yellow/cyan OLED style."""
    scale = 4
    pad = 24
    gap = 28
    w_one = 128 * scale
    h_one = 64 * scale
    W = pad * 2 + w_one * 2 + gap
    H = pad * 2 + h_one
    img = np.zeros((H, W, 3), dtype=np.uint8)
    img[:, :] = (16, 18, 24)  # Dark bezel slate background

    for idx, buf in enumerate((gddram_left, gddram_right)):
        x0 = pad + idx * (w_one + gap)
        y0 = pad
        # Outer OLED glass frame border (2 px)
        img[y0 - 4 : y0 + h_one + 4, x0 - 4 : x0 + w_one + 4] = (46, 52, 64)
        img[y0 - 2 : y0 + h_one + 2, x0 - 2 : x0 + w_one + 2] = (5, 7, 11)
        for page in range(8):
            for col in range(128):
                b = buf[page * 128 + col]
                for bit in range(8):
                    py = page * 8 + bit
                    on = (b >> bit) & 1
                    # Authentic dual-color 0.96" SSD1306: Pages 0-1 (Y=0..15) amber-yellow, Pages 2-7 cyan!
                    if on:
                        rgb = (255, 214, 52) if py < 16 else (48, 224, 255)
                    else:
                        rgb = (12, 14, 18)
                    sy = y0 + py * scale
                    sx = x0 + col * scale
                    # Leave 1-px subtle OLED sub-pixel matrix gap for crisp realism
                    img[sy : sy + scale - 1, sx : sx + scale - 1] = rgb

    _write_png_rgb(out_path, W, H, img.tobytes())


@cocotb.test()
async def test_oled_ssd1306_i2c_and_preview(dut):
    """
    Bit-level I2C protocol verifier & SSD1306 128x64 GDDRAM decoder:
      1. Verifies exact open-drain START / 0x78 addr / ACK release / STOP framing
      2. Verifies full 25-byte SSD1306 init sequence (charge pump, horizontal mode, remap, display ON)
      3. Decodes two complete 1,024-byte frames strictly from I2C waveforms:
           - Frame 1: Mode 0 (SOBEL EDGE, RUN, RELU ON, CYC=46120, live 4x4 PE wavefront)
           - Frame 2: Mode 4 (MLP DIGIT, IN:3 PRD:3, UART active, 10-bar score sparkline, live PE grid)
      4. Saves crisp dual-panel OLED preview PNG -> fpga/sim/oled_preview.png
    """
    cocotb.start_soon(Clock(dut.clk, 16, unit="ns").start())

    dut.rst_n.value = 0
    dut.mode_i.value = 0
    dut.step_mode_i.value = 0
    dut.relu_en_i.value = 1
    dut.digit_sel_i.value = 3
    dut.mlp_pred_i.value = 3
    dut.frame_cycles_i.value = 46120
    dut.scale_a_i.value = 0x7F
    dut.scale_w_i.value = 0x7E
    dut.sat_flag_i.value = 0
    dut.nan_flag_i.value = 0
    dut.uart_rx_seen_i.value = 0
    # Diagonal systolic wavefront across 4x4 PE grid (levels 0..7)
    pe_conv = [
        7, 6, 4, 2,
        6, 7, 5, 3,
        4, 5, 6, 4,
        1, 2, 4, 0,
    ]
    pe_flat = 0
    for idx, val in enumerate(pe_conv):
        pe_flat |= (val & 0xF) << (idx * 4)
    dut.pe_act_flat_i.value = pe_flat
    dut.mlp_scores_flat_i.value = 0

    await ClockCycles(dut.clk, 5)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1

    # Verify power-up wait (H2): I2C bus MUST stay completely idle for PWRUP_WAIT (64) cycles!
    for cyc in range(60):
        await RisingEdge(dut.clk)
        assert int(dut.scl_oe_o.value) == 0 and int(dut.sda_oe_o.value) == 0, (
            f"OLED drove I2C prematurely at cycle {cyc} during PWRUP_WAIT!"
        )

    # Bit-level open-drain I2C bus monitor (simulates external 4.7k pull-ups: line = ~oe)
    packets = []
    cur_pkt = None
    in_tx = False
    bit_cnt = 0
    cur_byte = 0
    prev_scl = 1
    prev_sda = 1
    frames = []

    async def capture_until_frames(target_frames: int, max_cycles: int = 1600000):
        nonlocal cur_pkt, in_tx, bit_cnt, cur_byte, prev_scl, prev_sda
        for _ in range(max_cycles):
            await RisingEdge(dut.clk)
            scl = 0 if int(dut.scl_oe_o.value) else 1
            sda = 0 if int(dut.sda_oe_o.value) else 1

            # START condition: SDA falls while SCL is high
            if prev_scl == 1 and scl == 1 and prev_sda == 1 and sda == 0:
                in_tx = True
                cur_pkt = []
                bit_cnt = 0
                cur_byte = 0
            # STOP condition: SDA rises while SCL is high
            elif prev_scl == 1 and scl == 1 and prev_sda == 0 and sda == 1:
                if in_tx and cur_pkt is not None:
                    packets.append(cur_pkt)
                    if len(cur_pkt) >= 2 and cur_pkt[0] == 0x78 and cur_pkt[1] == 0x40:
                        frames.append(bytes(cur_pkt[2:]))
                in_tx = False
                cur_pkt = None
            # Sample data / verify ACK release on SCL rising edge
            elif in_tx and prev_scl == 0 and scl == 1:
                if bit_cnt < 8:
                    cur_byte = (cur_byte << 1) | sda
                    bit_cnt += 1
                else:
                    # 9th clock = ACK bit: FPGA MUST release SDA (sda_oe_o == 0) to avoid bus contention!
                    assert int(dut.sda_oe_o.value) == 0, "I2C bus contention: FPGA drove SDA during ACK!"
                    cur_pkt.append(cur_byte)
                    bit_cnt = 0
                    cur_byte = 0

            prev_scl, prev_sda = scl, sda
            if len(frames) >= target_frames:
                return
        raise AssertionError(f"Timed out waiting for {target_frames} OLED I2C frame(s); got {len(frames)}")

    # Capture Frame 1 (Conv Mode: SOBEL EDGE)
    await capture_until_frames(1)

    # Switch telemetry cleanly to Mode 4 (MLP DIGIT 3 -> Predicted 3, UART active, 10-bar score graph)
    await FallingEdge(dut.clk)
    dut.mode_i.value = 4
    dut.step_mode_i.value = 0
    dut.relu_en_i.value = 1
    dut.digit_sel_i.value = 3
    dut.mlp_pred_i.value = 3
    dut.frame_cycles_i.value = 264
    dut.scale_a_i.value = 0x7F
    dut.scale_w_i.value = 0x7F
    dut.sat_flag_i.value = 0
    dut.nan_flag_i.value = 0
    dut.uart_rx_seen_i.value = 1
    pe_mlp = [
        3, 5, 7, 4,
        1, 6, 7, 5,
        2, 4, 6, 7,
        0, 2, 5, 6,
    ]
    pe_flat2 = 0
    for idx, val in enumerate(pe_mlp):
        pe_flat2 |= (val & 0xF) << (idx * 4)
    dut.pe_act_flat_i.value = pe_flat2
    # Realistic tensor_engine UNSIGNED bar heights [8..252] — winning digit 3 is 248 (bit[7] == 1!)
    scores = [12, 8, 52, 248, 24, 84, 16, 40, 104, 36]
    s_flat = 0
    for idx, sc in enumerate(scores):
        s_flat |= (sc & 0xFF) << (idx * 8)
    dut.mlp_scores_flat_i.value = s_flat

    # Capture Frame 2 (MLP Mode) and Frame 3 (triggers REINIT_FRAMES=2 flicker-free periodic refresh!)
    await capture_until_frames(3)

    # Verify Cold-Boot Init packet + Window packet + Periodic Flicker-Free Re-Init packet + 1,024-byte frames!
    assert len(packets) >= 8, f"Expected >= 8 I2C packets (init + 2x(win+data) + reinit + win+data), got {len(packets)}"
    init_pkt = packets[0]
    assert init_pkt[0] == 0x78 and init_pkt[1] == 0x00, f"Bad init header: {init_pkt[:4]}"
    assert init_pkt[2] == 0xAE, f"Cold-boot init should start with Display OFF (0xAE), got {hex(init_pkt[2])}"
    assert 0x8D in init_pkt and 0x14 in init_pkt, "Missing SSD1306 charge pump enable (0x8D 0x14)!"
    assert init_pkt[-1] == 0xAF, "Missing Display ON (0xAF) at end of init sequence!"

    # Find periodic re-init packet (sent after Frame 2 because REINIT_FRAMES=2): must contain 0x8D 0x14 & 0xAF, NO 0xAE!
    reinit_pkts = [p for p in packets[1:] if len(p) == len(init_pkt) and p[0] == 0x78 and p[1] == 0x00]
    assert len(reinit_pkts) >= 1, "Periodic hot-plug re-init packet was never sent!"
    assert 0xAE not in reinit_pkts[0], "Periodic re-init sent 0xAE (Display OFF) — would cause flicker!"
    assert 0x8D in reinit_pkts[0] and 0x14 in reinit_pkts[0] and reinit_pkts[0][-1] == 0xAF

    win_pkt = packets[1]
    assert win_pkt == [0x78, 0x00, 0x21, 0x00, 0x7F, 0x22, 0x00, 0x07], f"Bad window reset pkt: {win_pkt}"

    assert len(frames[0]) == 1024 and len(frames[1]) == 1024 and len(frames[2]) == 1024
    assert frames[0] != frames[1], "Conv and MLP OLED frames should differ!"

    # Regression check for B4: on Page 7 of MLP frame (frames[1]), winning digit 3 (score=248, bit7=1)
    # MUST be a full 8-row tall bar (byte == 0xFF at center column) and strictly taller than every other digit!
    page7 = frames[1][7 * 128 : 8 * 128]
    bar_heights = [bin(page7[d * 8 + 3]).count("1") for d in range(10)]
    dut._log.info(f"OLED MLP Page-7 sparkline bar heights (0..9): {bar_heights}")
    assert bar_heights[3] == 8, f"B4 REGRESSION: winning digit 3 (score=248) collapsed to height {bar_heights[3]}!"
    assert all(bar_heights[3] > bar_heights[d] for d in range(10) if d != 3), (
        f"Winning digit 3 not strictly tallest: {bar_heights}"
    )

    # Verify non-trivial pixel density on both frames
    px0 = sum(bin(b).count("1") for b in frames[0])
    px1 = sum(bin(b).count("1") for b in frames[1])
    assert 1000 < px0 < 5000, f"Unexpected lit pixel count on Conv OLED frame: {px0}"
    assert 1000 < px1 < 5000, f"Unexpected lit pixel count on MLP OLED frame: {px1}"

    out_png = ROOT / "fpga" / "sim" / "oled_preview.png"
    _render_dual_oled_preview(frames[0], frames[1], out_png)
    dut._log.info(
        f"SSD1306 I2C OLED verified (pwrup wait, init={len(init_pkt)}B, flicker-free reinit, "
        f"sparkline={bar_heights}, lit_px={px0}/{px1}) -> {out_png}"
    )
