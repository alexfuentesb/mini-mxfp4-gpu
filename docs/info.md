<!---
This file is used to generate the Tiny Tapeout project datasheet.
-->

## How it works

**Mini MXFP4 Systolic Tensor Core** (`tt_um_alexfuentesb_mxfp4_gpu`) is a synthesizable 2×2 output-stationary AI matrix-multiply accelerator implementing the **OCP Microscaling FP4 (`MXFP4`)** format:

- **4-bit `E2M1` operands** (`1` sign, `2` exponent, `1` mantissa bit; bias `1`) encoding `{±0.0, ±0.5, ±1.0, ±1.5, ±2.0, ±3.0, ±4.0, ±6.0}`.
- **Zero-loss exact inner-block accumulation:** Because every `E2M1` value is an exact multiple of `0.5`, every product `a × w` is an exact signed multiple of `0.25` (`Q2`). Each Processing Element (`mxfp4_mac.v`) accumulates into a saturating **16-bit signed `Q2` accumulator** (`[-8192.0, +8191.75]`), supporting arbitrary dot-product depths `K = 1..32+` (including full OCP `K=32` blocks) with zero intermediate rounding error.
- **2×2 Systolic Mesh with Built-In Skew (`systolic_array.v`):** Activations pulse left-to-right and weights pulse top-to-bottom across 4 PEs (`PE[0,0]`, `PE[0,1]`, `PE[1,0]`, `PE[1,1]`). Internal 1-cycle skew registers on Row 1 and Column 1 automatically generate the diagonal wavefront from un-skewed input streams.
- **2-Stage Pipelined Shared `E8M0` Scale Unit (`scale_unit.v`):** Applies shared 8-bit power-of-two block exponents `scale_A` and `scale_W` (`2^(e-127)`, with `0xFF` propagating OCP NaN), performs symmetric IEEE-754 **Round-to-Nearest-Even (RNE)** on right shifts, clamps cleanly on overflow, and outputs either **16-bit signed little-endian `Q12.4`** (`out_mode=0`) or **8-bit signed `INT8`** (`out_mode=1`).

### Pin Protocol (`uio_oe = 8'b1111_0000`)

- **`ui_in[7:0]`:** Data payload (`{A1, A0}`, `{W1, W0}`, `scale_A`, `scale_W`, or readout selector `{5'b0, pe_idx[1:0], byte_hi}`).
- **`uio_in[2:0]` (`cmd`):**
  - `3'b000` `NOP` — Hold state (stall-safe)
  - `3'b001` `CLEAR` — Clear PE accumulators, skew pipeline, and flags (retains scales)
  - `3'b010` `LOAD_SCALE_A` — Latch activation block `E8M0` scale (reset default `0x7F` = `1.0`)
  - `3'b011` `LOAD_SCALE_W` — Latch weight block `E8M0` scale (reset default `0x7F` = `1.0`)
  - `3'b100` `LOAD_A` — Stage `{A_row1[3:0], A_row0[3:0]}`
  - `3'b101` `STEP_W` — Inject staged `A` and incoming `{W_col1[3:0], W_col0[3:0]}` and advance systolic wavefront
  - `3'b110` `FLUSH` — Inject zeros and advance systolic wavefront (2 cycles drain the 2×2 mesh)
  - `3'b111` `READ_OUT` — Pipeline scaled byte onto `uo_out` (2-cycle latency; row-major `pe_idx` `0..3` = `C[0,0], C[0,1], C[1,0], C[1,1]`; little-endian `byte_hi`: `0=LSB`, `1=MSB`)
- **`uio_in[3]` (`out_mode`):** `0` = `Q12.4` (16-bit signed), `1` = `INT8` (8-bit signed).
- **`uio_out[7:4]`:** Live status flags: `[4]=BUSY`, `[5]=RESULT_VALID`, `[6]=SAT_FLAG`, `[7]=NAN_FLAG`.
- **`uo_out[7:0]`:** Registered 8-bit scaled output byte.

## How to test

1. Hold `rst_n` low for at least 2 clock cycles with `cmd = 3'b000` (`NOP`), then release `rst_n = 1`.
2. Send `CLEAR` (`3'b001`), optionally `LOAD_SCALE_A` (`3'b010`) and `LOAD_SCALE_W` (`3'b011`) with your block `E8M0` exponents.
3. For each inner slice `k = 0 .. K-1`, send `LOAD_A` (`3'b100`) with `{A[1,k], A[0,k]}` on `ui_in`, followed by `STEP_W` (`3'b101`) with `{W[k,1], W[k,0]}` on `ui_in`.
4. Send `FLUSH` (`3'b110`) twice; verify `RESULT_VALID` (`uio_out[5]`) asserts high and `BUSY` (`uio_out[4]`) returns low.
5. Stream `READ_OUT` (`3'b111`) with `ui_in[2:0] = {pe_idx, byte_hi}` and `uio_in[3] = out_mode` to read back all 4 scaled matrix outputs (2-cycle pipelined latency, 1 byte/cycle sustained throughput). For layers with `K > 32`, tile into 32-element OCP MXFP4 blocks and accumulate the `Q12.4` partial tiles across blocks.

## External hardware

No external hardware is required. The chip runs directly from the standard Tiny Tapeout demo board RP2040 GPIO interface or an external FPGA wrapper.
