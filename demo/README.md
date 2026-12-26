# Mini MXFP4 Systolic Tensor Core — Real-RTL Visual Demo

This self-contained demo executes **two real quantized workloads strictly through our simulated Verilog chip** (`tt_um_alexfuentesb_mxfp4_gpu` via `cocotb` + Icarus Verilog) and visualizes the live systolic wavefront and FP32 accuracy comparison.

## Workloads Executed on Verilog RTL
1. **2D Sobel Edge Detection (`16×16` → `14×14`):** Streams 98 `2×9 × 9×2` tiles (3,528 E2M1 MACs across 3,233 clock cycles), computing `Gx` and `Gy` for two adjacent pixels simultaneously. Achieves **27.59 dB PSNR** and **0.9984 cosine similarity** vs FP32.
2. **2-Layer Quantized MLP Digit Classifier (`64 → 16 → 10`):** Classifies 10 noisy `8×8` handwritten digits (`0–9`), tiling Layer 1's `K=64` inner dimension cleanly across two 32-element OCP MXFP4 blocks (105 tiles, 11,840 E2M1 MACs across 7,494 clock cycles). Achieves **10/10 (100%) accuracy** matching FP32 (**0.9867** logit cosine similarity).

## How to View
Open `demo/index.html` directly in any modern browser (no server required — `demo/trace_data.js` bundles the simulation output so `file://` works with zero CORS issues), or run:

```powershell
python -m http.server 8765 --directory demo
# then open http://localhost:8765/
```

## How to Re-Run the Verilog Simulation & Regenerate `trace.json`
From the repository root (with OSS CAD Suite / `iverilog` on `PATH` and `.venv` activated):

```powershell
$env:PATH = "C:\oss-cad-suite\bin;C:\oss-cad-suite\lib;" + $env:PATH
.\.venv\Scripts\python.exe demo/generate_demo.py
```
