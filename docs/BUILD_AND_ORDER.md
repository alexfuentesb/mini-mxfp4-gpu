# Build, Order & Bring-Up Cheat-Sheet (Rev 1.1 Carrier PCB + Tang Nano 20K FPGA)

Everything you need to order the **Rev 1.1 MXFP4 Carrier PCB**, assemble the off-the-shelf hardware, flash the **4×4 MXFP4 Tensor SoC** bitstream, and stream live video/digits from your PC.

---

## 1. Ordering the PCB & SMT Assembly from JLCPCB

### Exact Files to Upload
All manufacturing files are pre-generated, DRC/ERC-verified (`0` errors), and stored in [`pcb/export/`](../pcb/export/):

1. **PCB Gerber + Drill Archive:** [`pcb/export/mxfp4_carrier_gerbers.zip`](../pcb/export/mxfp4_carrier_gerbers.zip)
2. **Bill of Materials (BOM):** [`pcb/export/bom.csv`](../pcb/export/bom.csv)
3. **Pick-and-Place (CPL):** [`pcb/export/cpl.csv`](../pcb/export/cpl.csv)

*(For 3D-printed enclosure design, use [`pcb/export/mxfp4_carrier.step`](../pcb/export/mxfp4_carrier.step) and [`pcb/export/mxfp4_carrier_outline.dxf`](../pcb/export/mxfp4_carrier_outline.dxf).)*

### Recommended JLCPCB Settings
| Setting | Value | Why |
| :--- | :--- | :--- |
| **Layers / Dimensions** | **2 Layers · `98.0 × 94.0 mm`** | Fits JLCPCB's lowest-cost `≤ 100 × 100 mm` tier (`~$2` for 5 bare PCBs) |
| **Thickness / Copper** | `1.6 mm` FR-4 · `1 oz` Cu | Standard rigidity for socketed Tang Nano 20K & EC11 encoder |
| **Surface Finish** | **LeadFree HASL** (cheapest) or **ENIG** (flattest) | Both work cleanly with `0805` passives and `WS2812B-5050` |
| **PCB Color** | **Matte Black** (best LED contrast) or **Green** (fastest) | White silkscreen pops against Matte Black |
| **PCBA Assembly** | **Economic PCBA · Top Side Only** | All **52 SMT parts** sit on the Top (`F.Cu`) side; Bottom is solid GND |
| **Through-Hole Parts & DNP Row** | **Do NOT enable THT assembly** (uncheck `J5`, `J6`, `J_OLED`, `SW_ENC`, `SW_MODE`, `SW_STEP`, and **always uncheck `MOD_OLED`** which is marked `N/A` / `DNP / Socketed`) | Hand-soldering 6 big THT parts takes ~10 minutes and avoids JLCPCB Standard PCBA hand-soldering fees. Unchecking `MOD_OLED` avoids a missing-part hold on JLCPCB's BOM importer. *(Or enable Standard PCBA if you want JLCPCB to solder the headers/buttons for you.)* |

### Mandatory Visual Check in JLCPCB's Free 3D Assembly Preview
Before clicking **Checkout**, zoom into these **4 polarized / keyed SMT components** in JLCPCB's interactive 3D preview (`cpl.csv` already includes verified JLCPCB feeder offsets):

1. **`C_BULK` (`100 µF / 16 V` electrolytic, `C7469977`, `180.0°`):** Verify the **black/colored negative (`−`) stripe** on the aluminum can faces **Right** (away from the `+` silkscreen mark on the Left).
2. **`U2` (`SN74AHCT1G125DBVR` level shifter, `SOT-23-5`, `C7484`, `270.0°`):** Verify the **Pin-1 dot / bevel** sits on the **3-pin left side, top pin** (matching the Pin-1 silkscreen dot next to `U2`).
3. **`D1–D16` (`WS2812B-5050` 4×4 RGB matrix, `C2761795`, `180.0°`):** Verify the **notched/chamfered corner (Pin 3 / `VSS`)** on all 16 LEDs points **Top-Left** (uniformly aligned across the whole 4×4 grid).
4. **`D17` & `D18` (`0805` power LEDs `5V`/`3V3`, `C2296`/`C2297`, `0.0°`):** Verify the **green cathode bar/arrow** points **Left** (toward the `-`/cathode pad).

---

## 2. Off-the-Shelf Hardware Shopping List

Order these parts separately (Amazon, AliExpress, LCSC, DigiKey, or Mouser):

| Item | Exact Spec to Match | Qty | Notes / Pitfall to Avoid |
| :--- | :--- | :---: | :--- |
| **FPGA Board** | **Sipeed Tang Nano 20K (`GW2AR-LV18QN88C8/I7`) — WITH soldered `2.54 mm` male pin headers** | 1 | If buying the unsoldered version, solder two `1×20` `2.54 mm` male headers pointing **down** on the bottom of the Tang Nano so it plugs in **component-side UP** (USB-C on Left, HDMI flush on Right). |
| **Standalone OLED** | **0.96" SSD1306 128×64 I2C OLED (`4-pin`, `GND-VCC-SCL-SDA` pin order!)** | 1 | **CRITICAL POLARITY CHECK:** `J_OLED` has **no reverse-polarity protection**. Inspect the actual module silkscreen before plugging in — Pin 1 MUST be **`GND`**, Pin 2 **`VCC`**, Pin 3 **`SCL`**, Pin 4 **`SDA`** (matching `J_OLED` silkscreen). Plugging a swapped `VCC-GND-SCL-SDA` module into `J_OLED` will instantly reverse-bias and damage the OLED! Dual-color **Yellow/Cyan** matches the firmware layout best (`27.3 × 27.8 mm` PCB, `23.8 mm` M2 bottom hole pitch). |
| **Rotary Knob** | **`16–18 mm` outer diameter knob for a `6 mm` D-shaft** (or `6 mm` set-screw aluminum knob) | 1 | Alps `EC11E18244A5` (`C255515`) has a **`6 mm` Ø flat D-shaft** (`20 mm` shaft length) — **not** a knurled/splined shaft! The PCB leaves `5.5 mm` clearance around an `18 mm` Ø knob. |
| **THT Parts** *(if not using JLCPCB THT)* | `2×` `1×20` `2.54 mm` female headers (`H8.5 mm` vertical, `C2905423`), `1×` `1×4` `2.54 mm` female header (`H8.5 mm` vertical, **`C2905415`** — Kinghelm `KH-2.54FH-1X4P-H8.5`), `1×` Alps `EC11E18244A5` (`C255515`), `2×` `6×6×5 mm` tactile buttons (`C111609`) | 1 set | Easy to add to an LCSC order alongside your JLCPCB shipment. *(Verify `J_OLED` is `C2905415` 1×4 vertical — do NOT use `C2897387` which is a 1×5 right-angle header.)* |
| **OLED Mounting (`H5`, `H6`)** | **M2 nylon standoffs (`10 mm` + `1 mm` washer, or M2 nylon spacer kit `8 / 10 / 11 mm`) + M2 × 4 mm nylon screws/nuts** | 2 | Standard `J_OLED` socket height is `8.5 mm` + `~2.5 mm` male header plastic spacer on the OLED = **`11.0 mm`** board-to-board stack height. Use **nylon** (non-conductive) hardware near the OLED glass. |
| **Board Feet / Enclosure (`H1–H4`)** | **M3 standoffs (`6–10 mm`, e.g., `8 mm`) + M3 × 6 mm screws** | 4 | Fits the 4 symmetric corner M3 holes (`3.2 mm` drill, `6.0 mm` copper keepouts at `(5,5)`, `(93,5)`, `(5,89)`, `(93,89)`). |
| **Cables & Power Supply** | **USB-C data cable** (not charge-only) connected to a **`≥ 1.5 A` USB-C port or powered USB 3.x hub** + **Standard full-size HDMI cable** | 1 ea | Normal capped draw (`~375–475 mA`: Tang Nano + HDMI + OLED + 16×WS2812B capped `≤40/255`) sits close to a legacy `500 mA` USB 2.0 host limit, and an unprogrammed/fault WS2812B white state can draw `~1.3 A` (protected by Tang Nano's `2 A` `FU1` PTC). Always power from a `≥ 1.5 A` USB-C port or powered hub during bring-up and flashing! |

---

## 3. First Power-Up & 1-Line FPGA Flashing

1. **Before plugging in the Tang Nano 20K:** Visually inspect your carrier solder joints (`J5`, `J6`, `J_OLED`, `SW_ENC`, `SW_MODE`, `SW_STEP`) and confirm no solder bridges between `5V` (`J6-1`) and `GND` (`J6-2`).
2. **Seat the Tang Nano 20K** component-side UP with **USB-C pointing Left** (over the `<- USB-C CABLE LANE` silkscreen) and **HDMI flush on the Right**.
3. **Seat the 0.96" OLED** into `J_OLED` confirming **`GND → GND`, `VCC → 3V3`, `SCL → SCL`, `SDA → SDA`**, and snug the two bottom M2 nylon standoffs (`H5`, `H6`).
4. **Connect USB-C** to your PC (both the amber `5V` and green `3V3` carrier power LEDs should light up immediately).
5. **Flash the pre-built bitstream (`fpga/build/mxfp4_tang20k.fs`) permanently to SPI Flash** with one command (requires [OSS CAD Suite](https://github.com/YosysHQ/oss-cad-suite-build/releases) on `PATH`):

```bash
openFPGALoader -b tangnano20k -f fpga/build/mxfp4_tang20k.fs
```

*(Want a temporary RAM-only test load that resets on power cycle? Drop the `-f` flag: `openFPGALoader -b tangnano20k fpga/build/mxfp4_tang20k.fs`.)*

Within 1 second after flashing:
- The **0.96" OLED** lights up standalone (`MXFP4 4X4 RUN RL` / `SOBEL EDGE LIVE` + live `4×4` PE grid).
- The **4×4 WS2812B RGB matrix** pulses with live systolic wavefront activity.
- Any **HDMI monitor** plugged into the right edge shows the `640×480 @ 60 Hz` dual-viewport HUD.
- Turn the **EC11 knob** (or press `MODE`) to cycle **Sobel Edge → Sharpen → Emboss → Gauss Blur → 2-Layer MLP Digit Classifier**; press the knob shaft to toggle **ReLU**; press `STEP` for slow-motion wavefront stepping.

---

## 4. Streaming Live Images / Webcam Over USB-C UART

Once flashed, stream live images or your PC webcam to the Tang Nano 20K over the same USB-C cable (`115200` baud):

```bash
# Stream a live webcam feed (replace COMx with your Tang Nano UART port, e.g. COM5 or /dev/ttyUSB1)
# --mode accepts names (sobel, sharpen, emboss, blur, mlp) or indices (0..4)
python fpga/host/streamer.py --port COM5 --webcam --mode sobel

# Stream a custom image file
python fpga/host/streamer.py --port COM5 --image path/to/photo.png --mode sobel
```

---

## 5. Rebuilding the FPGA Bitstream From Source (Optional)

The pre-built verified bitstream is already committed at [`fpga/build/mxfp4_tang20k.fs`](../fpga/build/mxfp4_tang20k.fs). If you edit RTL in `fpga/rtl/` and want to rebuild:

```bash
# 1. Run all 4 bit-accurate cocotb simulations (4x4 systolic, WS2812B, SSD1306 I2C, full SoC + HDMI)
python fpga/sim/run_fpga_sim.py

# 2. Check OSS CAD Suite tool versions (catches the known upstream nextpnr de88e260 GW2A-18C bug)
python fpga/build/build_fpga.py --check-tools

# 3. Synthesize, place-and-route, verify timing, and pack fpga/build/mxfp4_tang20k.fs
python fpga/build/build_fpga.py
```

> **Toolchain Note:** Upstream `nextpnr-himbaechel` commit `gde88e260` (OSS CAD Suite `2026-12-26`) has a Gowin `GW2A-18C` post-placement regression. `build_fpga.py` automatically detects this and aborts immediately with setup instructions; use OSS CAD Suite `2026-12-25` (`nextpnr-0.11.1-230-g8ea7f133`) or a newer upstream build with the fix, or set `NEXTPNR_HIMBAECHEL=/path/to/nextpnr-himbaechel`.
