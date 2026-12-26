# Mini MXFP4 Tensor SoC — Tang Nano 20K FPGA Architecture (`Phase 5A`)

**Target Board:** Sipeed Tang Nano 20K (`GW2AR-LV18QN88C8/I7`, 20,736 LUT4s, 15,552 FFs, 46×18Kb BSRAMs, 48 DSPs, 2 PLLs)  
**Verified Local Toolchain (`C:\oss-cad-suite`):**
- `yosys` **0.72+120** (`synth_gowin`, BSRAM inference, Gowin primitive support)
- `nextpnr-himbaechel` **0.11.1-230-g8ea7f133** (OSS CAD Suite `2026-12-25`, `--device GW2AR-LV18QN88C8/I7 --vopt family=GW2A-18C`; `build_fpga.py` guards against the upstream `de88e260` GW2A-18C regression)
- `gowin_pack` + `gowin_pll` (Apicula bitstream packer & PLL calculator)
- `openFPGALoader` **v1.2.0** (USB-C BL616 JTAG/Flash programmer)
- `iverilog` **14.0** + `cocotb` **2.1.0** (local RTL & full-frame HDMI simulation)

**Tiny Tapeout Isolation Guarantee:** All FPGA SoC RTL lives exclusively under `fpga/`. The Tiny Tapeout ASIC in `src/`, `info.yaml`, and `.github/workflows/` remains untouched; the FPGA reuses `src/mxfp4_mac.v` and `src/scale_unit.v` directly as read-only arithmetic building blocks.

---

## 1. Plain-English System Overview

Think of this FPGA design as a self-contained **mini AI GPU on a board** that plugs straight into a standard HDMI monitor and your PC's USB-C port:
1. **4×4 MXFP4 Systolic Tensor Core (`systolic_4x4.v`):** Scales our verified 2×2 ASIC up 4× to **16 Processing Elements** (reusing the exact `src/mxfp4_mac.v` PE). Activations pulse West → East while weights pulse North → South through built-in diagonal skew registers (0, 1, 2, 3 cycles). Each output column optionally adds a programmable **signed bias** and passes through a hardware **ReLU** (`max(0, x)`) unit.
2. **Autonomous BSRAM Tensor Engine (`tensor_engine.v`):** Streams `64×64` image tiles out of Block RAM through the 4×4 systolic array and shared `src/scale_unit.v` (OCP `E8M0` scaling + RNE rounding + saturation), writing results into a **double-buffered output framebuffer** so the HDMI display never tears.
   - Supports **5 live hardware modes**:
     - `0: SOBEL EDGE` — Simultaneous `Sobel Gx` & `Sobel Gy` 3×3 convolution (`|Gx| + |Gy|` via hardware ReLU).
     - `1: SHARPEN` — 3×3 sharpening kernel with exact `E2M1 + E8M0` coefficients.
     - `2: EMBOSS` — Directional 3×3 emboss filter with hardware bias (`+128`) + ReLU.
     - `3: GAUSS BLUR` — Exact normalized 3×3 weighted Gaussian blur (`sum = 8 × 2^-3 = 1.0`).
     - `4: MLP DIGIT` — Real **2-layer quantized neural network (`64 → 16 ReLU → 10`)** running live on the 4×4 MXFP4 systolic array using BSRAM-stored E2M1 weights (`K=64` tiled across two OCP `K=32` blocks), classifying `8×8` digits (`0–9`) live on screen.
3. **Real-Time 640×480 @ 60 Hz HDMI / DVI Pipeline (`hdmi_dvi_tx.v` + `hud_renderer.v`):**
   - Uses a single Gowin **`rPLL`** (`27.0 MHz → 126.0 MHz` `CLKOUT` + `63.0 MHz` `CLKOUTD`) plus a **`CLKDIV("5")`** (`126.0 / 5 = 25.200 MHz` pixel clock = exact **60.000 Hz** on `800×525` VGA timing).
   - 3× TMDS 8b/10b encoders feed Gowin **`OSER10`** 10:1 DDR serializers and **`TLVDS_OBUF`** True LVDS differential buffers (`IO_TYPE=LVDS25`) directly onto the Tang Nano 20K HDMI connector (Bank 5).
4. **Physical UI, Standalone OLED & USB-C Live Streaming (`ui_ctrl.v` + `oled_ssd1306.v` + `uart_bridge.v`):**
   - **Rotary Encoder** + **2 Tactile Buttons** switch modes and toggle **Slow-Motion / Single-Step Mode** so you can watch the 4×4 systolic wavefront crawl diagonally in real time.
   - **4×4 WS2812B RGB LED Matrix** (`1` wire!) mirrors the 16 PE accumulators in color in real time.
   - **Standalone 0.96" SSD1306 `128×64` I2C OLED (`oled_ssd1306.v` + `oled_font_rom.v`):** Drives live compute telemetry (active mode, `RUN`/`STEP` + `RELU`, `LIVE`/`UART`, `1.01 GMAC/S` or MLP `IN/PRD` + 10-class sparkline, 5-digit cycle count, `E8M0` scales, `SAT`/`NAN` alerts, and live `4×4` PE wavefront grid) at `375 kHz` Fast-Mode I2C with native hardware `OPEN_DRAIN=ON` outputs—making the hardware demo self-contained even without an HDMI monitor.
   - **USB-C BL616 UART** streams live `64×64` grayscale frames (or webcam video) and remote mode commands from `fpga/host/streamer.py`.

---

## 2. Clock Tree & Throughput Budget

| Clock Domain | Source Primitive | Frequency | Period | Consumers |
| :--- | :--- | :---: | :---: | :--- |
| `clk_27m` | Onboard 27 MHz XTAL (Pin `4`) | `27.000 MHz` | `37.04 ns` | `rPLL` input only |
| `clk_serial` | `rPLL.CLKOUT` (`IDIV=2, FBDIV=13, ODIV=4`, VCO `504 MHz`) | `126.000 MHz` | `7.94 ns` | `OSER10` `FCLK` + `CLKDIV` |
| `clk_sys` | `rPLL.CLKOUTD` (`DYN_SDIV_SEL=2`, `126 / 2`) | `63.000 MHz` | `15.87 ns` | `systolic_4x4`, `tensor_engine`, `uart_bridge`, `ui_ctrl`, `oled_ssd1306` |
| `clk_pix` | `CLKDIV("5")` (`126 / 5`) | `25.200 MHz` | `39.68 ns` | `hud_renderer`, `hdmi_dvi_tx`, `OSER10` `PCLK` |

- **Peak Compute @ 63 MHz:** `16 PEs × 63 MHz = 1.008 GMACs/s` (**2.016 GFLOPS** peak MXFP4).
- **Full `64×64` 3×3 Conv Frame Latency:** `1,024` tiles × `46` cycles = `47,104` cycles = **`0.75 ms`** (>1,330 FPS internal compute rate, synced cleanly to 60 Hz double-buffered HDMI!).
- **Clock-Domain Crossing (CDC):** Framebuffers use true dual-clock Simple Dual-Port BSRAM (`clk_sys` write, `clk_pix` read); status flags and telemetry registers cross via 2-FF synchronizers; output buffer bank swaps cleanly on VSYNC.

---

## 3. Live 640×480 HDMI Screen Layout (`hud_renderer.v`)

```text
+------------------------------------------------------------------------+
| [MXFP4 TENSOR SOC 4x4]         [MODE: SOBEL EDGE]  [RUN]  [63 MHz]     |  y=0..43
+------------------------------------------------------------------------+
|  INPUT FRAME 64x64 (BSRAM)       MXFP4 4x4 OUTPUT (LIVE RTL)   STATUS  |  y=48..62
|  +-------------------------+    +-------------------------+   [LOCK]   |
|  |                         |    |                         |   [UART]   |
|  |   256x256 (4x scaled)   |    |   256x256 (4x scaled)   |   [SAT ]   |  y=64..319
|  |   Live Input / Digit    |    |   Live MXFP4 Result /   |   [NAN ]   |
|  |                         |    |   MLP 10-Class Bars     |   [RELU]   |
|  +-------------------------+    +-------------------------+            |
+------------------------------------------------------------------------+
|  4x4 SYSTOLIC PE ACTIVITY       HARDWARE TELEMETRY (LIVE)              |
|  +----+----+----+----+          CYCLES/FRAME : 0025600                 |  y=334..468
|  |PE00|PE01|PE02|PE03|          PEAK COMPUTE : 1.008 GMAC/S            |
|  |PE10|PE11|PE12|PE13|          E8M0 SCALES  : SA=7F  SW=7F            |
|  |PE20|PE21|PE22|PE23|          FLAGS        : SAT=0 NAN=0 RELU=1      |
|  |PE30|PE31|PE32|PE33|          CTRL         : MODE=0 STEP=0 ENC=0     |
|  +----+----+----+----+          FPGA: GW2AR-18C | 640x480@60Hz DVI     |
+------------------------------------------------------------------------+
```

---

## 4. Verified Tang Nano 20K Pin Map (Frozen for Phase 5B Carrier PCB)

All pin numbers were verified directly against the official Sipeed Tang Nano 20K factory pinout diagram (`tang_nano_20k_pinlabel.png`), `sipeed/TangNano-20K-example` `.cst` files, and `YosysHQ/apicula/examples/tangnano20k.cst`. All FPGA I/O banks operate at **3.3 V** (`+3V3`).

### 4.1 Onboard Fixed Peripherals (No Header Wiring Required)

| Signal | FPGA Pin | Bank | IO Standard | Onboard Function |
| :--- | :---: | :---: | :--- | :--- |
| `clk_27m` | **4** | Bank 1 | `LVCMOS33` | 27 MHz onboard crystal (`CLOCK_LOC BUFG`) |
| `rst_btn` (`S1`) | **88** | Bank 0 | `LVCMOS33 PULL_MODE=DOWN` | Onboard reset key `S1` (active-high when pressed) |
| `key_s2` (`S2`) | **87** | Bank 0 | `LVCMOS33 PULL_MODE=DOWN` | Onboard user key `S2` (mirrors `BTN_MODE`) |
| `uart_tx` | **69** | Bank 1 | `LVCMOS33` | BL616 USB-C UART TX (FPGA → PC) |
| `uart_rx` | **70** | Bank 1 | `LVCMOS33` | BL616 USB-C UART RX (PC → FPGA) |
| `tmds_clk_p/n` | **33 / 34** | Bank 5 | `LVDS25` (`TLVDS_OBUF`) | Onboard HDMI connector TMDS Clock |
| `tmds_d_p/n[0]` | **35 / 36** | Bank 5 | `LVDS25` (`TLVDS_OBUF`) | Onboard HDMI connector TMDS Data 0 (Blue) |
| `tmds_d_p/n[1]` | **37 / 38** | Bank 5 | `LVDS25` (`TLVDS_OBUF`) | Onboard HDMI connector TMDS Data 1 (Green) |
| `tmds_d_p/n[2]` | **39 / 40** | Bank 5 | `LVDS25` (`TLVDS_OBUF`) | Onboard HDMI connector TMDS Data 2 (Red) |
| `led_n[5:0]` | **20,19,18,17,16,15** | Bank 6 | `LVCMOS33` | 6 onboard active-low diagnostic LEDs |

### 4.2 External Carrier PCB Header Pin Map (Zero Onboard Conflicts!)

Every external pin was selected to avoid ALL shared onboard peripherals (`SDIO: 80,85`, `Audio MAX98357A: 51,54,55,56`, `LCD Backlight: 49`, `HDMI EDID: 52,53`, `Onboard WS2812: 79`, `JTAG/Flash/SDRAM`). Physical header clusters are grouped for zero-crossing PCB routing in Phase 5B:

| Signal Name | Direction | FPGA Pin | Header & Pos | Ball / Bank | Pull / IO Type | Carrier PCB Function |
| :--- | :---: | :---: | :---: | :---: | :--- | :--- |
| `enc_a` | Input | **73** | **J5 (Left) Pin 1** | `IOT40A` (B1) | `LVCMOS33 PULL_MODE=UP` | Quadrature rotary encoder Phase A |
| `enc_b` | Input | **74** | **J5 (Left) Pin 2** | `IOT34B` (B1) | `LVCMOS33 PULL_MODE=UP` | Quadrature rotary encoder Phase B |
| `enc_sw` | Input | **75** | **J5 (Left) Pin 3** | `IOT34A` (B1) | `LVCMOS33 PULL_MODE=UP` | Rotary encoder push switch (active-low: toggle ReLU/bias or next digit) |
| `btn_mode` | Input | **27** | **J5 (Left) Pin 8** | `IOB8A` (B5) | `LVCMOS33 PULL_MODE=UP` | Tactile button: cycle compute mode (`0..4`) |
| `btn_step` | Input | **28** | **J5 (Left) Pin 9** | `IOB8B` (B5) | `LVCMOS33 PULL_MODE=UP` | Tactile button: toggle/advance slow-motion systolic stepping |
| `led_data` | Output | **76** | **J6 (Right) Pin 3** | `IOT30B` (B1) | `LVCMOS33 DRIVE=8` | 1-wire data for **4×4 WS2812B RGB matrix** (adjacent to `R-1: 5V`, `R-2: GND`) |
| `oled_scl` | Output/OD | **72** | **J6 (Right) Pin 17** | `IOT40B` (B1) | `LVCMOS33 PULL_MODE=UP OPEN_DRAIN=ON` | Active 0.96" SSD1306 I2C OLED Clock (`375 kHz`, adjacent to `R-15: GND`, `R-16: 3V3`) |
| `oled_sda` | Output/OD | **71** | **J6 (Right) Pin 18** | `IOT44A` (B1) | `LVCMOS33 PULL_MODE=UP OPEN_DRAIN=ON` | Active 0.96" SSD1306 I2C OLED Data (exact `GND, 3V3, SCL, SDA` OLED pin order!) |

**Power Rails Broken Out on Carrier Headers:**
- **J6 Pins 1–2:** `+5V` (USB-C VBUS for 4×4 WS2812B LED matrix, current-limited in RTL to safe ~15% max brightness ≈ <150 mA total!) and `GND`.
- **J5 Pins 19–20 & J6 Pins 15–16:** `+3.3V` and `GND` for rotary encoder pull-ups, tactile buttons, and 0.96" OLED.

---

## 5. USB-C UART Streaming Protocol (`115,200` baud, 8N1)

Simple, resync-proof binary packet framing (`uart_bridge.v` + `fpga/host/streamer.py`):
- **Magic Header:** `0xA5`, `0x5A`, followed by `opcode` byte:
  - `0x01 <mode_byte>` — Set active mode (`0=Sobel, 1=Sharpen, 2=Emboss, 3=Blur, 4=MLP Digit`) & control bits (`bit 3=step_mode`, `bit 4=relu_en`, `bits[7:4]` = digit index `0..9` in MLP mode).
  - `0x02 <4096 bytes>` — Stream a live **`64×64` 8-bit grayscale frame** straight into Input BSRAM (`0..4095` row-major). Triggers immediate MXFP4 recomputation!
  - `0x03` — Single-step pulse (advances systolic wavefront by 1 step in slow-motion debug mode).
  - `0x04` — Restore built-in geometric test pattern.
  - `0x05 <64 bytes>` — Stream a custom `8×8` grayscale digit directly into the MLP classifier buffer!

---

## 6. Modular RTL Hierarchy (`fpga/`)

```text
fpga/
├── FPGA_ARCH.md               # This specification & frozen pin map
├── rtl/
│   ├── bram_sdp.v             # Dual-clock Simple Dual-Port BSRAM wrapper
│   ├── font_rom_8x8.v         # 8x8 bitmap font ROM for HDMI HUD
│   ├── mlp_weights_rom.v      # Trained MXFP4 (E2M1) weights & 10x 8x8 test digits
│   ├── systolic_4x4.v         # 4x4 OS MXFP4 array (16x src/mxfp4_mac.v) + skew + bias/ReLU
│   ├── tensor_engine.v        # BSRAM framebuffers, 3x3 conv + 64->16->10 MLP scheduler, src/scale_unit.v
│   ├── hud_renderer.v         # 640x480 dual viewport + 4x4 PE grid + 8x8 bitmap font telemetry HUD
│   ├── hdmi_dvi_tx.v          # 640x480@60Hz timing + 3x TMDS 8b/10b encoders + OSER10/TLVDS_OBUF
│   ├── ui_ctrl.v              # Debounced rotary encoder, tactile buttons, WS2812B 4x4 matrix driver
│   ├── oled_font_rom.v        # Synchronous 512x8 BSRAM font ROM for standalone OLED
│   ├── oled_ssd1306.v         # 375 kHz open-drain I2C 128x64 SSD1306 OLED status driver
│   ├── uart_bridge.v          # 8N1 UART RX/TX + binary frame/command parser
│   └── top_tang20k.v          # Tang Nano 20K top-level + rPLL + CLKDIV + CDC + onboard LEDs
├── build/
│   ├── tangnano20k.cst        # Exact verified physical pin constraints
│   ├── tangnano20k.sdc        # Multi-clock SDC timing constraints (27 / 126 / 63 / 25.2 MHz)
│   ├── build_fpga.py          # Automated yosys -> nextpnr-himbaechel -> gowin_pack build script
│   ├── pnr_report.json        # Post-PnR utilization and Fmax signoff report
│   └── mxfp4_tang20k.fs       # Compiled Gowin FPGA bitstream (verified positive slack)
├── sim/
│   ├── tb_hdmi_capture.v      # Full SoC simulation wrapper (SIM_MODE=1, HDMI + open-drain I2C)
│   ├── test_fpga.py           # cocotb suite: 4x4 bit-exact, WS2812B, OLED I2C, full SoC + HDMI
│   ├── run_fpga_sim.py        # Local Icarus + cocotb runner
│   ├── hdmi_preview.png       # Simulated 640x480 HDMI monitor preview (generated)
│   └── oled_preview.png       # Simulated 128x64 bit-level I2C OLED preview (generated)
└── host/
    └── streamer.py            # USB-C UART live image / webcam streamer (+ --mock mode)
```
