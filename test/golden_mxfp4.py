"""
Bit-accurate OCP MXFP4 (E2M1 + E8M0) golden reference model.

Matches the synthesizable Verilog-2005 RTL bit-for-bit across:
  - mxfp4_mac.v      : exact E2M1 -> Q2 signed MAC with 16-bit signed saturation
  - systolic_array.v : 2x2 output-stationary matmul for arbitrary inner dim K
  - scale_unit.v     : shared E8M0 block scaling, symmetric IEEE-754 RNE rounding,
                       signed saturation for Q12.4 (little-endian int16) & INT8,
                       zero invariance, and OCP 0xFF NaN propagation.
  - Multi-block tiling helpers for K > 32 (and M > 2, N > 2) layers using
    32-element OCP MXFP4 micro-blocks.
"""

from __future__ import annotations

import math
from typing import Tuple

import numpy as np

# Exact magnitudes of E2M1 [E1 E0 M0] in units of 0.5 (Q1 integer)
E2M1_MAG_Q1 = np.array([0, 1, 2, 3, 4, 6, 8, 12], dtype=np.int32)
# All 16 E2M1 codes (0..15) as exact floats
E2M1_LUT_FLOAT = np.array(
    [
        0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0,
        -0.0, -0.5, -1.0, -1.5, -2.0, -3.0, -4.0, -6.0,
    ],
    dtype=np.float64,
)
# Positive unique levels used during quantization
_E2M1_POS_LEVELS = np.array([0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0], dtype=np.float64)

# Tiny Tapeout command opcodes (uio_in[2:0])
CMD_NOP = 0b000
CMD_CLEAR = 0b001
CMD_LOAD_SCALE_A = 0b010
CMD_LOAD_SCALE_W = 0b011
CMD_LOAD_A = 0b100
CMD_STEP_W = 0b101
CMD_FLUSH = 0b110
CMD_READ_OUT = 0b111

# Row-major PE index mapping: 0=C[0,0], 1=C[0,1], 2=C[1,0], 3=C[1,1]
PE_COORDS = ((0, 0), (0, 1), (1, 0), (1, 1))


def e2m1_to_q1(code: int) -> int:
    """Decode 4-bit E2M1 code to exact signed integer in 0.5 units ([-12, +12])."""
    code &= 0xF
    mag = int(E2M1_MAG_Q1[code & 0x7])
    if mag == 0:
        return 0
    return -mag if (code & 0x8) else mag


def e2m1_to_float(code: int) -> float:
    """Decode 4-bit E2M1 code to exact floating-point value."""
    return e2m1_to_q1(code) * 0.5


def float_to_e2m1(val: float) -> int:
    """Quantize a single float (pre-scaled into [-6, +6]) to nearest E2M1 code (ties-to-even)."""
    sign = 1 if math.copysign(1.0, val) < 0.0 else 0
    mag = abs(float(val))
    if mag == 0.0:
        return 0  # canonical +0.0
    # Nearest among [0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0] with ties-to-even code
    best_idx = 0
    best_err = abs(mag - _E2M1_POS_LEVELS[0])
    for idx in range(1, 8):
        err = abs(mag - _E2M1_POS_LEVELS[idx])
        if err < best_err - 1e-12 or (abs(err - best_err) <= 1e-12 and (idx & 1) == 0):
            best_err = err
            best_idx = idx
    if best_idx == 0:
        return 0
    return (sign << 3) | best_idx


def quantize_mxfp4_block(arr: np.ndarray) -> Tuple[np.ndarray, int]:
    """
    Quantize a floating-point tensor block (up to 32 elements per OCP MXFP4 spec)
    into (codes_uint8, scale_e8m0).

    Chooses the power-of-two E8M0 scale so max(|arr|) / 2^(e-127) <= 6.0, maximizing
    dynamic range usage across E2M1 [0..6.0].
    """
    arr_f = np.asarray(arr, dtype=np.float64)
    amax = float(np.max(np.abs(arr_f))) if arr_f.size > 0 else 0.0
    if amax == 0.0:
        scale_e8m0 = 127  # 2^0 = 1.0
        codes = np.zeros(arr_f.shape, dtype=np.uint8)
        return codes, scale_e8m0

    # We want amax / 2^exp <= 6.0  =>  exp = ceil(log2(amax / 6.0))
    exp = int(math.ceil(math.log2(amax / 6.0)))
    scale_e8m0 = max(0, min(254, exp + 127))
    scale_val = math.ldexp(1.0, scale_e8m0 - 127)

    scaled = arr_f / scale_val
    flat_codes = np.array([float_to_e2m1(v) for v in scaled.ravel()], dtype=np.uint8)
    return flat_codes.reshape(arr_f.shape), scale_e8m0


def dequantize_mxfp4_block(codes: np.ndarray, scale_e8m0: int) -> np.ndarray:
    """Reconstruct exact float64 tensor from E2M1 codes and E8M0 shared scale."""
    codes_u8 = np.asarray(codes, dtype=np.uint8) & 0x0F
    if scale_e8m0 == 0xFF:
        return np.full(codes_u8.shape, np.nan, dtype=np.float64)
    scale_val = math.ldexp(1.0, int(scale_e8m0) - 127)
    return E2M1_LUT_FLOAT[codes_u8] * scale_val


def mac_step_q2(acc_q2: int, a_code: int, b_code: int) -> int:
    """
    Exact single-PE step matching mxfp4_mac.v:
      acc_next = clamp_int16(acc_q2 + e2m1_q1(a) * e2m1_q1(b))
    """
    prod = e2m1_to_q1(a_code) * e2m1_to_q1(b_code)
    total = int(acc_q2) + int(prod)
    if total > 32767:
        return 32767
    if total < -32768:
        return -32768
    return total


def systolic_matmul_q2(a_codes: np.ndarray, w_codes: np.ndarray) -> np.ndarray:
    """
    Exact 2x2 accumulator result in signed 16-bit Q2 matching systolic_array.v.
      a_codes: shape (2, K), values in 0..15 (E2M1)
      w_codes: shape (K, 2), values in 0..15 (E2M1)
      returns: shape (2, 2) int32 array in [-32768, +32767]
    """
    a = np.asarray(a_codes, dtype=np.uint8)
    w = np.asarray(w_codes, dtype=np.uint8)
    assert a.ndim == 2 and a.shape[0] == 2, f"Expected A shape (2, K), got {a.shape}"
    assert w.ndim == 2 and w.shape[1] == 2, f"Expected W shape (K, 2), got {w.shape}"
    assert a.shape[1] == w.shape[0], f"Inner dim mismatch: {a.shape} vs {w.shape}"

    k_len = a.shape[1]
    acc = np.zeros((2, 2), dtype=np.int32)
    for k in range(k_len):
        for r in range(2):
            for c in range(2):
                acc[r, c] = mac_step_q2(int(acc[r, c]), int(a[r, k]), int(w[k, c]))
    return acc


def _scale_core(acc_q2: int, scale_a: int, scale_w: int, out_mode: int) -> Tuple[int, bool, bool]:
    """
    Bit-exact mirror of scale_unit.v (both Stage 1 and Stage 2).
      out_mode = 0 -> Q12.4 signed int16 ([-32768, +32767])
      out_mode = 1 -> INT8  signed int8  ([-128, +127])
    Returns (signed_value, sat_flag, nan_flag).
    """
    scale_a &= 0xFF
    scale_w &= 0xFF
    is_nan = (scale_a == 0xFF) or (scale_w == 0xFF)
    if is_nan:
        sentinel = -128 if out_mode else -32768
        return sentinel, False, True

    # Normalize to signed 16-bit
    acc_s16 = ((int(acc_q2) + 32768) & 0xFFFF) - 32768
    if acc_s16 == 0:
        return 0, False, False

    neg = acc_s16 < 0
    mag = -acc_s16 if neg else acc_s16  # 1..32768

    shift = (scale_a + scale_w) - (256 if out_mode else 252)

    if shift < 0:
        rshift = -shift
        ovf = False
        if rshift >= 17:
            base = 0
            guard = 0
            sticky = 1
        else:
            r_ext = (mag << 16) >> rshift
            base = (r_ext >> 16) & 0xFFFF
            guard = (r_ext >> 15) & 1
            sticky = 1 if (r_ext & 0x7FFF) != 0 else 0
    else:
        guard = 0
        sticky = 0
        if shift >= 16:
            base = 0
            ovf = True
        else:
            l_ext = mag << shift
            ovf = (l_ext >> 16) != 0
            base = l_ext & 0xFFFF

    round_up = 1 if (guard and ((base & 1) or sticky)) else 0
    mag_rounded = base + round_up

    if out_mode == 0:
        # Q12.4 signed 16-bit
        if not neg:
            if ovf or mag_rounded > 32767:
                return 32767, True, False
            return mag_rounded, False, False
        else:
            if ovf or mag_rounded > 32768:
                return -32768, True, False
            return -mag_rounded, False, False
    else:
        # INT8 signed 8-bit
        if not neg:
            if ovf or mag_rounded > 127:
                return 127, True, False
            return mag_rounded, False, False
        else:
            if ovf or mag_rounded > 128:
                return -128, True, False
            return -mag_rounded, False, False


def scale_acc_q12_4(acc_q2: int, scale_a: int, scale_w: int) -> Tuple[int, bool, bool]:
    """Scale one 16-bit Q2 accumulator to Q12.4 signed int16. Returns (int16, sat, nan)."""
    return _scale_core(acc_q2, scale_a, scale_w, out_mode=0)


def scale_acc_int8(acc_q2: int, scale_a: int, scale_w: int) -> Tuple[int, bool, bool]:
    """Scale one 16-bit Q2 accumulator to signed INT8. Returns (int8, sat, nan)."""
    return _scale_core(acc_q2, scale_a, scale_w, out_mode=1)


def int16_to_le_bytes(val: int) -> Tuple[int, int]:
    """Pack signed int16 to little-endian (lo_byte, hi_byte) matching Q12.4 readout."""
    u16 = int(val) & 0xFFFF
    return u16 & 0xFF, (u16 >> 8) & 0xFF


def le_bytes_to_int16(lo: int, hi: int) -> int:
    """Unpack little-endian (lo_byte, hi_byte) to signed int16."""
    u16 = ((hi & 0xFF) << 8) | (lo & 0xFF)
    return u16 - 65536 if u16 >= 32768 else u16


def u8_to_int8(byte: int) -> int:
    """Convert raw 8-bit unsigned bus value to signed int8."""
    b = byte & 0xFF
    return b - 256 if b >= 128 else b


def golden_tile_matmul(
    a_codes: np.ndarray,
    w_codes: np.ndarray,
    scale_a: int,
    scale_w: int,
    out_mode: int = 0,
) -> Tuple[np.ndarray, np.ndarray, bool]:
    """
    Full chip-level golden model for one 2xK * Kx2 tile.
    Returns (out_2x2, sat_2x2, nan_flag) in row-major order:
      out_2x2[0,0]=C[0,0], out_2x2[0,1]=C[0,1], out_2x2[1,0]=C[1,0], out_2x2[1,1]=C[1,1].
    """
    acc = systolic_matmul_q2(a_codes, w_codes)
    out = np.zeros((2, 2), dtype=np.int32)
    sat = np.zeros((2, 2), dtype=bool)
    nan_flag = (scale_a & 0xFF) == 0xFF or (scale_w & 0xFF) == 0xFF
    for r, c in PE_COORDS:
        val, s_flag, _ = _scale_core(int(acc[r, c]), scale_a, scale_w, out_mode)
        out[r, c] = val
        sat[r, c] = s_flag
    return out, sat, nan_flag


def tiled_mxfp4_matmul(
    a_fp32: np.ndarray,
    w_fp32: np.ndarray,
    block_k: int = 32,
) -> np.ndarray:
    """
    Reference host tiling for arbitrary M x K * K x N layers (including K > 32).
    Partitions K into OCP MXFP4 blocks of length <= block_k (default 32), quantizes
    each (2, bk) and (bk, 2) micro-tile with its own E8M0 scale, evaluates via the
    exact chip Q12.4 model, and accumulates partial tiles in float64.
    """
    a_f = np.asarray(a_fp32, dtype=np.float64)
    w_f = np.asarray(w_fp32, dtype=np.float64)
    m, k = a_f.shape
    k2, n = w_f.shape
    assert k == k2

    out = np.zeros((m, n), dtype=np.float64)
    for r0 in range(0, m, 2):
        r_slice = min(2, m - r0)
        for c0 in range(0, n, 2):
            c_slice = min(2, n - c0)
            tile_acc = np.zeros((2, 2), dtype=np.float64)
            for k0 in range(0, k, block_k):
                bk = min(block_k, k - k0)
                a_blk = np.zeros((2, bk), dtype=np.float64)
                w_blk = np.zeros((bk, 2), dtype=np.float64)
                a_blk[:r_slice, :] = a_f[r0 : r0 + r_slice, k0 : k0 + bk]
                w_blk[:, :c_slice] = w_f[k0 : k0 + bk, c0 : c0 + c_slice]

                a_codes, sa = quantize_mxfp4_block(a_blk)
                w_codes, sw = quantize_mxfp4_block(w_blk)
                q12_4, _, _ = golden_tile_matmul(a_codes, w_codes, sa, sw, out_mode=0)
                tile_acc += q12_4.astype(np.float64) / 16.0
            out[r0 : r0 + r_slice, c0 : c0 + c_slice] = tile_acc[:r_slice, :c_slice]
    return out
