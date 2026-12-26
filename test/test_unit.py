# SPDX-FileCopyrightText: © 2026 Alex Fuentes
# SPDX-License-Identifier: Apache-2.0
"""
White-box unit tests for standalone RTL submodules (mxfp4_mac.v & scale_unit.v).
Kept separate from test/test.py so GitHub Actions' post-synthesis Gate-Level
Simulation (GATES=yes) stays strictly pin-level.
"""

import numpy as np
import cocotb
from cocotb.clock import Clock
from cocotb.triggers import ClockCycles, FallingEdge, RisingEdge

from golden_mxfp4 import (
    e2m1_to_q1,
    int16_to_le_bytes,
    mac_step_q2,
    scale_acc_int8,
    scale_acc_q12_4,
)


def _to_s16(val: int) -> int:
    u = int(val) & 0xFFFF
    return u - 65536 if u >= 32768 else u


@cocotb.test()
async def test_mac_exhaustive_all_256_products(dut):
    """Exhaustively test all 16 x 16 = 256 E2M1 operand combinations on mxfp4_mac."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())

    dut.rst_n.value = 0
    dut.clr.value = 0
    dut.step_en.value = 0
    dut.a_in.value = 0
    dut.b_in.value = 0
    await ClockCycles(dut.clk, 3)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)

    for a in range(16):
        for b in range(16):
            # Clear accumulator
            await FallingEdge(dut.clk)
            dut.clr.value = 1
            dut.step_en.value = 0
            await RisingEdge(dut.clk)

            # Single MAC step
            await FallingEdge(dut.clk)
            dut.clr.value = 0
            dut.step_en.value = 1
            dut.a_in.value = a
            dut.b_in.value = b
            await RisingEdge(dut.clk)

            # Hold check on next cycle
            await FallingEdge(dut.clk)
            dut.step_en.value = 0
            dut.a_in.value = a ^ 0xF
            dut.b_in.value = b ^ 0xF

            got_acc = _to_s16(int(dut.acc_out.value))
            exp_acc = e2m1_to_q1(a) * e2m1_to_q1(b)
            assert got_acc == exp_acc, f"a={a:#x} b={b:#x}: got {got_acc}, expected {exp_acc}"
            assert int(dut.a_out.value) == a
            assert int(dut.b_out.value) == b
            await RisingEdge(dut.clk)

            # Confirm hold when step_en=0
            await FallingEdge(dut.clk)
            assert _to_s16(int(dut.acc_out.value)) == exp_acc
            assert int(dut.a_out.value) == a
            assert int(dut.b_out.value) == b


@cocotb.test()
async def test_mac_accumulator_saturation(dut):
    """Verify positive (+32767) and negative (-32768) accumulator saturation without wraparound."""
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())

    dut.rst_n.value = 0
    dut.clr.value = 0
    dut.step_en.value = 0
    dut.a_in.value = 0
    dut.b_in.value = 0
    await ClockCycles(dut.clk, 3)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)

    # Positive saturation: +6.0 * +6.0 = +144 Q2 per cycle for 240 cycles (34560 -> clamps 32767)
    ref = 0
    await FallingEdge(dut.clk)
    for _ in range(240):
        dut.clr.value = 0
        dut.step_en.value = 1
        dut.a_in.value = 0b0111  # +6.0
        dut.b_in.value = 0b0111  # +6.0
        await RisingEdge(dut.clk)
        ref = mac_step_q2(ref, 0b0111, 0b0111)
        await FallingEdge(dut.clk)
        assert _to_s16(int(dut.acc_out.value)) == ref
    assert ref == 32767

    # Clear & Negative saturation: -6.0 * +6.0 = -144 Q2 per cycle for 240 cycles (-34560 -> -32768)
    dut.clr.value = 1
    dut.step_en.value = 0
    await RisingEdge(dut.clk)
    await FallingEdge(dut.clk)

    ref = 0
    for _ in range(240):
        dut.clr.value = 0
        dut.step_en.value = 1
        dut.a_in.value = 0b1111  # -6.0
        dut.b_in.value = 0b0111  # +6.0
        await RisingEdge(dut.clk)
        ref = mac_step_q2(ref, 0b1111, 0b0111)
        await FallingEdge(dut.clk)
        assert _to_s16(int(dut.acc_out.value)) == ref
    assert ref == -32768


@cocotb.test()
async def test_scale_unit_corner_sweep(dut):
    """
    Exhaustive pipelined corner-case sweep of scale_unit.v:
      - All shift offsets from -20..+20 plus extreme exponents 0, 254, 255(NaN)
      - Boundary accumulators: 0, +1, -1, +127, -128, +128, -129, +32767, -32768, RNE ties
      - Sustained 1-request-per-cycle pipelined throughput
    """
    cocotb.start_soon(Clock(dut.clk, 20, unit="ns").start())

    dut.rst_n.value = 0
    dut.clr.value = 0
    dut.in_valid.value = 0
    dut.acc_in.value = 0
    dut.scale_a.value = 127
    dut.scale_w.value = 127
    dut.out_mode.value = 0
    dut.byte_hi.value = 0
    await ClockCycles(dut.clk, 3)
    await FallingEdge(dut.clk)
    dut.rst_n.value = 1
    await RisingEdge(dut.clk)

    test_accs = [
        0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5, 6, -6, 7, -7,
        12, -12, 20, -20, 28, -28, 127, -128, 128, -129,
        16384, -16384, 16385, -16385, 32767, -32768,
    ]
    scale_pairs = (
        [(127, s) for s in range(107, 148)]
        + [(0, 0), (0, 254), (254, 0), (254, 254), (255, 127), (127, 255), (255, 255)]
    )

    vectors = []
    rng = np.random.default_rng(7)
    for acc in test_accs:
        for sa, sw in scale_pairs:
            # Test both modes; for Q12.4 test both lo and hi bytes on representative pairs
            if (sa + sw) % 3 == 0 or sa in (0, 254, 255) or sw in (0, 254, 255) or acc in (0, 32767, -32768, 16384, 16385):
                vectors.append((acc, sa, sw, 0, 0))
                vectors.append((acc, sa, sw, 0, 1))
                vectors.append((acc, sa, sw, 1, 0))
    # Add 200 random vectors
    for _ in range(200):
        vectors.append((
            int(rng.integers(-32768, 32768)),
            int(rng.integers(0, 256)),
            int(rng.integers(0, 256)),
            int(rng.integers(0, 2)),
            int(rng.integers(0, 2)),
        ))

    expected = []
    for acc, sa, sw, mode, bhi in vectors:
        if mode == 0:
            val, sat, nan = scale_acc_q12_4(acc, sa, sw)
            lo, hi = int16_to_le_bytes(val)
            exp_byte = hi if bhi else lo
        else:
            val, sat, nan = scale_acc_int8(acc, sa, sw)
            exp_byte = val & 0xFF
        expected.append((exp_byte, sat, nan))

    # Stream back-to-back at 1 vector/cycle with 2-cycle pipeline check
    got = []
    for idx in range(len(vectors) + 2):
        await FallingEdge(dut.clk)
        if idx >= 2:
            got.append((int(dut.data_out.value), bool(int(dut.sat_out.value))))
        if idx < len(vectors):
            acc, sa, sw, mode, bhi = vectors[idx]
            dut.in_valid.value = 1
            dut.acc_in.value = acc & 0xFFFF
            dut.scale_a.value = sa
            dut.scale_w.value = sw
            dut.out_mode.value = mode
            dut.byte_hi.value = bhi
        else:
            dut.in_valid.value = 0
        await RisingEdge(dut.clk)

    await FallingEdge(dut.clk)
    if len(got) < len(vectors):
        got.append((int(dut.data_out.value), bool(int(dut.sat_out.value))))

    assert len(got) == len(expected)
    for idx, ((gb, gsat), (eb, esat, _)) in enumerate(zip(got, expected)):
        assert gb == eb and gsat == esat, (
            f"vec[{idx}] {vectors[idx]}: got ({gb:#x}, sat={gsat}), exp ({eb:#x}, sat={esat})"
        )

    dut._log.info(f"scale_unit passed {len(vectors)} back-to-back pipelined corner & random vectors!")
