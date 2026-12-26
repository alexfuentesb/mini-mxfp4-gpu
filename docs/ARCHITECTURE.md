# Mini MXFP4 Systolic Tensor Core — Architecture Specification

**Top Module:** `tt_um_alexfuentesb_mxfp4_gpu`  
**Target Silicon:** Tiny Tapeout IHP (`ihp-sg13cmos5l`, 130 nm CMOS, 5 metal layers)  
**Target Footprint:** `2x2` tiles (~334 × 216 µm active area; fallback to `4x2` only if LibreLane utilization or routing forces it)  
**Target Clock:** 50 MHz (`CLOCK_PERIOD = 20 ns`)  
**HDL Standard:** Strict synthesizable Verilog-2005 (`.v`), zero latches, zero `real` types, synchronous reset, Verilator lint-clean.

---

## 1. Plain-English Overview: What Are We Building?

Modern AI accelerators (like NVIDIA Blackwell Tensor Cores) run models faster by compressing weights and activations down to **4-bit floating-point numbers (`MXFP4`)** while keeping accuracy high using a **shared power-of-two scale factor** for each block of numbers.

Our chip implements a real, working **2×2 Output-Stationary MXFP4 Systolic Tensor Core**:
- **4 Processing Elements (PEs)** wired in a 2×2 grid (`PE[0,0]`, `PE[0,1]`, `PE[1,0]`, `PE[1,1]`).
- **Systolic ("heartbeat") dataflow:** Activations pulse from **left to right** across the grid while weights pulse from **top to bottom**, one hop per step. Each PE multiplies its incoming 4-bit numbers and adds the result into its own wide internal accumulator.
- **Built-in Microscaling (`E8M0`):** After a block finishes accumulating (anywhere from `K = 1` up to full OCP `K = 32` elements and beyond), a shared scaling unit applies the block's power-of-two exponent scales, rounds cleanly, and outputs either high-precision **16-bit fixed-point (`Q12.4`)** or compact **8-bit integer (`INT8`)**.

### Why a 2×2 Systolic Array Instead of 4×4?

| Trade-off | **2×2 Systolic Array (4 PEs) — Chosen** | 4×4 Systolic Array (16 PEs) |
|---|---|---|
| **Silicon area (`ihp-sg13cmos5l`)** | **~1,500 cells → ~45–60% of `2x2` tiles** (clean routing, easy 50 MHz timing) | ~4,600+ cells → overflows `2x2`, forces `4x2` or `6x2` tiles |
| **Tiny Tapeout 8-bit pin match** | **Exact fit:** 2 × 4-bit numbers pack into `ui_in[7:0]` in 1 cycle | I/O-starved: needs 4 cycles just to feed one wavefront |
| **Max dot-product depth (`K`)** | **Arbitrary `K` (`1..32+`)** via output-stationary accumulation — supports full OCP `k=32` MXFP4 blocks | Same, but 4× larger output mux & skew logic |
| **Future FPGA scalability** | Clean modular PE & array — scales to 4×4 or 8×8 on an FPGA without rewriting PE math | Higher risk on initial tapeout |

---

## 2. Numeric Format & Precision (OCP Microscaling FP4 v1.0)

### 2.1 Element Format: `FP4 (E2M1)`
Each 4-bit element `[S | E1 E0 | M0]` has 1 sign bit, 2 exponent bits (bias = 1), and 1 mantissa bit (no NaN or Infinity codes):

| `E1 E0 M0` | Category | Exact Decimal Value | Exact `×2` Integer (`0.5` units) |
| :---: | :--- | :---: | :---: |
| `000` | Zero (`±0.0`) | `0.0` | `0` |
| `001` | Subnormal | `±0.5` | `±1` |
| `010` | Min normal | `±1.0` | `±2` |
| `011` | Normal | `±1.5` | `±3` |
| `100` | Normal | `±2.0` | `±4` |
| `101` | Normal | `±3.0` | `±6` |
| `110` | Normal | `±4.0` | `±8` |
| `111` | Max normal | `±6.0` | `±12` |

### 2.2 Zero-Loss Exact Inner-Block Accumulation
Because every `E2M1` value is an exact integer multiple of `0.5`, the product of any two `E2M1` values `a × w` is an **exact signed integer multiple of `0.25` (`Q2`)**, ranging from `-144` (`-36.0`) to `+144` (`+36.0`).

Inside each PE, products accumulate into a **16-bit signed `Q2` accumulator** (`-32,768 .. +32,767` in `0.25` steps, i.e., `-8,192.0 .. +8,191.75`):
- **Zero intermediate rounding error** across an entire dot product.
- **Zero overflow risk** for full OCP `k = 32` blocks (max magnitude is `32 × 144 = 4,608`, using less than 15% of the 16-bit signed range; supports up to `227` consecutive max-value `6.0 × 6.0` MACs).

### 2.3 Shared Block Scale: `E8M0` & Output Precision Modes
Two 8-bit unsigned block scales are latched per tile:
- `scale_A` (`0..254`): $S_A = 2^{\text{scale\_A} - 127}$; `8'hFF` = **NaN**
- `scale_W` (`0..254`): $S_W = 2^{\text{scale\_W} - 127}$; `8'hFF` = **NaN**

The mathematically exact tile result is:
$$\text{Value}[r][c] = \text{acc\_q2}[r][c] \times 2^{(\text{scale\_A} + \text{scale\_W} - 256)}$$

To save ~700 standard cells, **one shared 2-stage pipelined `scale_unit`** (Stage 1: exponent math + barrel shift; Stage 2: IEEE-754 RNE rounding + saturation + byte select, separated by a pipeline register for generous 50 MHz timing margin) transforms whichever PE is being read out, supporting two output formats selected by `uio_in[3]` (`out_mode`):
1. **`out_mode = 0` — Scaled Signed `Q12.4` (16-bit signed two's complement, LSB = `0.0625`, range `-2048.0 .. +2047.9375`, little-endian 2 bytes/PE):**
   - Effective binary shift: `shift = scale_A + scale_W - 252`.
   - Read out little-endian: `byte_hi = 0` returns bits `[7:0]` (low byte), `byte_hi = 1` returns bits `[15:8]` (high byte). Real value = `int16((hi << 8) | lo) / 16.0`. Best for multi-layer neural networks and image filters where fractional precision matters.
2. **`out_mode = 1` — Scaled Signed `INT8` (8-bit signed two's complement, LSB = `1.0`, range `-128 .. +127`, 1 byte/PE):**
   - Effective binary shift: `shift = scale_A + scale_W - 256`.
   - Read out as 1 byte per PE (`byte_hi` ignored). Best for compact quantized activations.

**Rounding, Saturation & Edge-Case Rules (Bit-Exact with Python Golden Model):**
- **Right shift (`shift < 0`):** IEEE-754 **Round-to-Nearest-Even (RNE)**.
- **Left shift / out-of-range:** Signed clamping to `[-32768, +32767]` (`Q12.4`) or `[-128, +127]` (`INT8`) with `sat_flag = 1`.
- **Zero invariance:** If `acc_q2 == 0` and scales are finite, output is always `0` with `sat_flag = 0` (even for extreme exponents).
- **OCP NaN propagation:** If `scale_A == 8'hFF` OR `scale_W == 8'hFF`, output is canonical sentinel (`16'h8000` / `8'h80`) and `nan_flag = 1` (even if `acc_q2 == 0`).

---

## 3. Pinout & Streaming Protocol

Bidirectional pins are permanently partitioned (`uio_oe = 8'b1111_0000`) — lower 4 pins are always inputs, upper 4 pins are always status outputs. There is **never** a bus direction turnaround, eliminating tri-state glitches in both silicon and FPGA wrappers.

| Tiny Tapeout Pin | Direction | Signal Name | Function |
| :--- | :---: | :--- | :--- |
| `ui_in[7:0]` | Input | `data_in[7:0]` | Packed `{A1, A0}`, `{W1, W0}`, `scale_A`, `scale_W`, or read selector `{pe_idx[1:0], byte_hi}` |
| `uo_out[7:0]` | Output | `data_out[7:0]` | Registered 8-bit scaled output byte (2-cycle pipelined latency after `READ_OUT`, 1 byte/cycle throughput) |
| `uio_in[2:0]` | Input | `cmd[2:0]` | Explicit 3-bit command opcode (active every clock cycle) |
| `uio_in[3]` | Input | `out_mode` | Output format on `READ_OUT`: `0 = Q12.4 (16-bit)`, `1 = INT8 (8-bit)` |
| `uio_out[4]` | Output | `busy` | `1` while wavefront data is still in flight inside the systolic pipeline |
| `uio_out[5]` | Output | `result_valid` | `1` once the pipeline has flushed and all 4 PE accumulators are complete |
| `uio_out[6]` | Output | `sat_flag` | `1` if the last `READ_OUT` result clamped/saturated |
| `uio_out[7]` | Output | `nan_flag` | `1` if `scale_A == 8'hFF` or `scale_W == 8'hFF` |

### Command Set (`uio_in[2:0]`)

| Opcode | Name | `ui_in[7:0]` Payload | Action on Rising Clock Edge |
| :---: | :--- | :--- | :--- |
| `3'b000` | `NOP` | Ignored | Hold all registers and pipeline state cleanly (stall-safe) |
| `3'b001` | `CLEAR` | Ignored | Zero all 4 PE accumulators, skew/pipeline registers, `result_valid`, and `sat_flag` (keeps scales) |
| `3'b010` | `LOAD_SCALE_A` | `scale_A[7:0]` | Latch activation block `E8M0` scale (reset default: `8'h7F` = `1.0`) |
| `3'b011` | `LOAD_SCALE_W` | `scale_W[7:0]` | Latch weight block `E8M0` scale (reset default: `8'h7F` = `1.0`) |
| `3'b100` | `LOAD_A` | `{A_row1[3:0], A_row0[3:0]}` | Stage the next 2 activations (`A[0,k]`, `A[1,k]`) |
| `3'b101` | `STEP_W` | `{W_col1[3:0], W_col0[3:0]}` | Inject staged `A` + incoming `W` and advance systolic wavefront by 1 step (`flush_rem <= 2`) |
| `3'b110` | `FLUSH` | Ignored | Inject zeros and advance systolic wavefront by 1 step (2 `FLUSH` cycles drain the 2×2 grid) |
| `3'b111` | `READ_OUT` | `{5'b0, pe_idx[1:0], byte_hi}` | Pipeline scaled byte onto `uo_out` (valid 2 cycles later; row-major `pe_idx`: `00=C[0,0]`, `01=C[0,1]`, `10=C[1,0]`, `11=C[1,1]`; little-endian `byte_hi`: `0=LSB`, `1=MSB`) |

> **Built-in Hardware Skew:** `systolic_array.v` includes 1-cycle skew delay registers on Row 1 (`A_row1`) and Column 1 (`W_col1`). The host simply streams normal un-skewed `(A[0,k], A[1,k])` and `(W[k,0], W[k,1])` slices — the hardware automatically creates the diagonal systolic wavefront!

### Output Readout Order, Endianness & Multi-Block Tiling (`K > 32`)
- **Row-major PE readout order:** `pe_idx = 0` (`2'b00`) → `C[0,0]`, `pe_idx = 1` (`2'b01`) → `C[0,1]`, `pe_idx = 2` (`2'b10`) → `C[1,0]`, `pe_idx = 3` (`2'b11`) → `C[1,1]`.
- **16-bit `Q12.4` endianness:** Little-endian signed two's complement (`byte_hi = 0` → `bits[7:0]`, `byte_hi = 1` → `bits[15:8]`). Reconstructed float: `int16((hi << 8) | lo) / 16.0`.
- **Tiling larger layers (`M > 2`, `N > 2`, or `K > 32`):** Per the OCP MXFP4 standard, inner dimensions `K > 32` are split into 32-element micro-blocks (`k = 32`), each carrying its own shared `E8M0` scale pair `(scale_A_b, scale_W_b)`. The host streams each `2×32 × 32×2` block through the chip, reads back the scaled `Q12.4` partial 2×2 tile, and accumulates partial tiles across blocks in FP32/INT32. This preserves full per-32-element OCP dynamic range for arbitrarily deep layers while keeping every single MAC running on our silicon!

---

## 4. Cycle Latency per Matrix Tile

For multiplying a `2×K` activation block by a `K×2` weight block:
- **Setup:** `3` cycles (`CLEAR`, `LOAD_SCALE_A`, `LOAD_SCALE_W`) — or `1` cycle when reusing scales.
- **Systolic Compute:** `2 × K` cycles (`LOAD_A` + `STEP_W` per `k` slice).
- **Pipeline Flush:** `2` cycles (`FLUSH` × 2 to drain `PE[0,1]`, `PE[1,0]`, and `PE[1,1]`).
- **Readout (all 4 elements, 2-cycle pipelined `scale_unit`):** `6` cycles in `INT8` mode (4 back-to-back commands + 2-cycle pipeline latency) or `10` cycles in `Q12.4` mode (8 back-to-back commands + 2-cycle pipeline latency).

| Workload | `K` | MACs (FLOPs) | Compute Cycles | Total Cycles (incl. Readout) | Effective Throughput @ 50 MHz |
| :--- | :---: | :---: | :---: | :---: | :---: |
| `2×2 × 2×2` micro-tile | `2` | 8 (16) | 9 cycles | 15 (`INT8`) / 19 (`Q12.4`) | ~89 MFLOPS (compute) |
| `3×3` Conv2D kernel (`K=9`) | `9` | 36 (72) | 23 cycles | 29 (`INT8`) / 33 (`Q12.4`) | ~157 MFLOPS (compute) |
| Full OCP MXFP4 block (`K=32`) | `32` | 128 (256) | 69 cycles | 75 (`INT8`) / 79 (`Q12.4`) | ~186 MFLOPS (compute) |

---

## 5. Modular RTL & FPGA Reusability

```text
src/
├── mxfp4_mac.v        # Pure E2M1 × E2M1 → signed 16-bit Q2 MAC Processing Element
├── systolic_array.v   # 2×2 pipelined OS systolic mesh + Row-1 / Col-1 hardware skew registers
├── scale_unit.v       # Shared OCP E8M0 exponent scaler + RNE rounder + Q12.4/INT8 saturator
├── stream_ctrl.v      # Tiny Tapeout 8-bit command FSM & registered output stage
└── project.v          # Top-level Tiny Tapeout wrapper: tt_um_alexfuentesb_mxfp4_gpu
```

**FPGA + HDMI Upgrade Path:** The compute core (`mxfp4_mac.v`, `systolic_array.v`, `scale_unit.v`) has zero Tiny Tapeout dependencies. On an FPGA, you drop in the exact same core modules (or widen `systolic_array.v`) behind an AXI-Stream / BRAM controller and HDMI framebuffer without rewriting any arithmetic RTL.

---

## 6. Estimated Standard-Cell Count & Area Budget (`2x2` IHP Tiles)

| Module | Est. Flip-Flops | Est. Standard Cells | Notes |
| :--- | :---: | :---: | :--- |
| `mxfp4_mac.v` (×4 PEs) | 96 (`24 × 4`) | ~760–880 | Tiny LUT/shift E2M1 multiplier + 16-bit adder + `a/b/acc` regs |
| `systolic_array.v` (skew + wiring) | 8 (`2 × 4`) | ~40–60 | Row-1 and Col-1 4-bit skew registers |
| `scale_unit.v` (1× shared, 2-stage pipelined) | ~36 | ~300–380 | Stage 1: 9-bit scale sum + clamped shifter; Stage 2: RNE round + Q12.4/INT8 clamp + byte reg |
| `stream_ctrl.v` + `project.v` | ~28 | ~220–280 | Scale regs, `a_stage`, flush counter, 4:1 PE mux, status outputs |
| **Total Estimate** | **~168 FFs** | **~1,320–1,600 cells** | **~45–60% utilization on `2x2` IHP SG13CMOS5L tiles** |

**Risk & Fallback Plan:** Keeping utilization around 45–60% leaves generous routing channels on 5-metal-layer IHP SG13CMOS5L and ensures 50 MHz timing closure on the first pass. If LibreLane reports utilization > 70% or routing congestion, our clean fallback is switching `tiles: "4x2"` in `info.yaml` with zero RTL changes.
