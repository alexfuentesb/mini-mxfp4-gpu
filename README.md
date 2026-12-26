![](../../workflows/gds/badge.svg) ![](../../workflows/docs/badge.svg) ![](../../workflows/test/badge.svg) ![](../../workflows/fpga/badge.svg)

# Mini MXFP4 Systolic Tensor Core

A synthesizable **OCP Microscaling FP4 (`MXFP4`)** 2×2 output-stationary systolic tensor core built for **Tiny Tapeout IHP (`ihp-sg13cmos5l`, 130 nm CMOS, `2x2` tiles @ 50 MHz)**.

- [Architecture Specification](docs/ARCHITECTURE.md)
- [Tiny Tapeout Datasheet](docs/info.md)
- [Interactive Real-RTL Visual Demo](demo/README.md) (`demo/index.html`)
- [Interactive 3D GDSII Silicon Viewer](https://alexfuentesb.github.io/mini-mxfp4-gpu/)

## Architecture Highlights
- **Top module:** `tt_um_alexfuentesb_mxfp4_gpu` (strict Verilog-2005, zero latches, Verilator lint-clean)
- **Arithmetic:** Exact `E2M1` (`±0..±6`) × `E2M1` → saturating 16-bit signed `Q2` accumulation inside each PE (`mxfp4_mac.v`) with zero intermediate rounding error across arbitrary `K = 1..32+` blocks
- **Systolic Dataflow:** 2×2 output-stationary mesh (`systolic_array.v`) with built-in Row-1 & Column-1 1-cycle hardware skew registers
- **Shared Block Scaling:** 2-stage pipelined OCP `E8M0` exponent scaler (`scale_unit.v`) with IEEE-754 Round-to-Nearest-Even (RNE), signed saturation, `0xFF` NaN propagation, and selectable **Q12.4 (16-bit little-endian)** or **INT8** readout
- **FPGA Ready:** Clean separation between core arithmetic (`mxfp4_mac.v`, `systolic_array.v`, `scale_unit.v`) and the Tiny Tapeout pin streaming controller (`stream_ctrl.v`, `project.v`)

## Verification & Real-RTL Workloads
- **Unit & Pin-Level Tests:** 256/256 exhaustive `E2M1` MAC products, accumulator saturation, 2,558 pipelined `scale_unit` corner vectors, directed edge cases, OCP `K=32` & tiled `K=64` GEMMs, and 120 randomized matmuls verified bit-for-bit against `test/golden_mxfp4.py`.
- **Real-RTL Visual Demo (`demo/index.html`):** Runs 2D Sobel Edge Detection (98 tiles, 27.59 dB PSNR, 0.9984 cosine similarity vs FP32) and a 2-layer `64→16→10` quantized MLP digit classifier (105 tiles, 10/10 = 100% accuracy matching FP32) strictly through simulated Verilog RTL via `cocotb`.
