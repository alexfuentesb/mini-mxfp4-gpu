# Mini MXFP4 Tensor SoC — Tang Nano 20K Carrier PCB Specification (`Phase 5B — Rev 1.1`)

**Board Name:** `mxfp4_carrier` (**Rev 1.1 — Ergonomics, OLED Mount & JLCPCB CPL Polish**)  
**Target Module:** Sipeed Tang Nano 20K (`GW2AR-LV18QN88C8/I7`, board revision `v3921`)  
**Target Fab / Assembly:** 2-layer FR-4 (`1.6 mm`, 1 oz Cu, HASL lead-free / ENIG), **JLCPCB Economic / Standard PCBA** (all 52 SMT parts on **Top** side only; **`98.0 × 94.0 mm`** inside the lowest-cost `≤ 100 × 100 mm` fab tier).

---

## 1. Verified Tang Nano 20K Mechanical Reference (`v3921`)

All socket dimensions were extracted directly from Sipeed's official factory CAD drawings (`Tang_Nano_20K_3921_Demension.pdf` & `Tang_Nano_20K_3921-Demensions.dxf` from `dl.sipeed.com/TANG/Nano_20K/4_Dimensional_drawing/v3921/`) and cross-verified against two independently manufactured Tang Nano 20K carrier KiCad footprints (`lfantoniosi/WonderTANG` and `jabadiagm/MSXgoauld_tn20k`):

| Mechanical Parameter | Verified Value | Source |
| :--- | :---: | :--- |
| Tang Nano 20K PCB Dimensions (`L × W`) | **`54.04 mm × 22.55 mm`** | Official Sipeed `v3921` DXF/PDF |
| Corner Fillet Radius | `2.54 mm` | Official Sipeed `v3921` DXF |
| Pin Headers (`J5` & `J6`) | `2 × (1×20)` `2.54 mm` (`100 mil`) female sockets (`8.5 mm` height) | Official Sipeed `v3921` pinout |
| Row-to-Row Center Spacing (`J5` ↔ `J6`) | **`20.32 mm`** (`800 mil`, `8 × 2.54 mm`) | Official Sipeed `v3921` PDF + 2× KiCad refs |
| Header Row Inset from Long Edges | `1.12 mm` (`(22.55 - 20.32) / 2`) | Official Sipeed `v3921` DXF |
| Pin-1 to Pin-20 Center Span | **`48.26 mm`** (`19 × 2.54 mm`) | Official Sipeed `v3921` DXF |
| Pin-1 Inset from USB-C PCB Edge | **`2.61 mm`** (`2.608 mm`) | Official Sipeed `v3921` DXF |
| Pin-20 Inset from HDMI PCB Edge | **`3.17 mm`** (`3.174 mm`) | Official Sipeed `v3921` DXF |
| USB-C Receptacle Overhang (Pin-1 end) | `~2.0 mm` past PCB edge | Official `tang_nano_20k_pinlabel.png` |
| Full-Size HDMI Receptacle Overhang (Pin-20 end) | `~4.5 mm` past PCB edge | Official `tang_nano_20k_pinlabel.png` |

---

## 2. Top-Down Header Orientation Verification (Zero Mirroring)

Viewing the **Carrier PCB Top-Down (`F.Cu`)** with the Tang Nano 20K plugged in **component-side UP**, **USB-C on the Left**, and **HDMI flush with the Right edge** (`X = 43.96..98.00 mm`, `Y = 10.00..32.55 mm`):

- **Top / Rear Socket Row = `J6` (`Y = 11.12 mm`):**
  - Pin 1 (`X = 46.57 mm`, USB-C left end) → Pin 20 (`X = 94.83 mm`, HDMI right end)
  - Active pins: `J6-1 (+5V)`, `J6-2 (GND)`, `J6-3 (IO76 = LED_DATA_3V3)`, `J6-15 (GND)`, `J6-16 (+3V3)`, `J6-17 (IO72 = OLED_SCL)`, `J6-18 (IO71 = OLED_SDA)`
- **Bottom / Front Socket Row = `J5` (`Y = 31.44 mm`, exact `20.32 mm` below `J6`):**
  - Pin 1 (`X = 46.57 mm`, USB-C left end) → Pin 20 (`X = 94.83 mm`, HDMI right end)
  - Active pins: `J5-1 (IO73 = ENC_A)`, `J5-2 (IO74 = ENC_B)`, `J5-3 (IO75 = ENC_SW_N)`, `J5-8 (IO27 = BTN_MODE_N)`, `J5-9 (IO28 = BTN_STEP_N)`, `J5-19 (+3V3)`, `J5-20 (GND)`

---

## 3. Rev 1.1 Ergonomic & Mechanical Decisions (`98.0 × 94.0 mm`)

1. **Board Size (`98.0 × 94.0 mm`, `2.0 mm` corner fillets):**
   - Expanding from `92 × 86 mm` to `98 × 94 mm` stays comfortably inside JLCPCB's lowest-cost `≤ 100 × 100 mm` tier (\$0 extra fab cost) while opening comfortable finger clearance around the rotary knob, tactile switches, OLED, and M3 bosses.
2. **USB-C & HDMI Enclosure Ergonomics (Rectangular Deck vs. L-Notch):**
   - Keeping a **clean rectangular `98.0 × 94.0 mm` board** preserves all **4 symmetric corner M3 mounting holes (`H1–H4`)** at `(5, 5)`, `(93, 5)`, `(5, 89)`, `(93, 89)` (`6.0 mm` copper keepouts) and keeps `TP1–TP5` + `5V`/`3V3` LEDs accessible along the rear-left edge.
   - **HDMI** sits flush at `X = 98.0 mm` for a clean right-side enclosure cutout; **USB-C** exits across a `44 × 23 mm` 100% component-free left cable corridor (`<- USB-C CABLE LANE`), ideal for a **stepped/open-rear desktop console enclosure** where the Tang Nano 20K stays visible and both connectors + onboard `S1`/`S2` buttons remain unobstructed.
3. **Human-Factors Front Control Spacing (`18 mm` Ø Knob Clearance):**
   - `SW_ENC` (`EC11E18244A5`) shaft center sits at `(61.0, 76.5)` with an `18.0 mm` Ø knob reference circle on `F.Fab`:
     - `+5.5 mm` clear of `SW_MODE` (`6×6 mm` cap centered at `(78.5, 75.0)` — over 2× the Rev 1.0 gap).
     - `+6.0 mm` clear of `D16` (`PE33`), `+3.2 mm` clear of the OLED bottom edge (`Y = 64.3`), and `+8.5 mm` clear of the bottom board edge (`Y = 94.0`) for a sturdy enclosure front wall.
   - `SW_MODE` `(78.5, 75.0)` and `SW_STEP` `(89.0, 75.0)` sit at `10.5 mm` center-to-center pitch (`4.5 mm` finger gap) and `+8.75 mm` clear of `H4` (`93.0, 89.0`).
4. **0.96" SSD1306 OLED Mechanical Stability (`J_OLED` + `H5`/`H6`):**
   - `J_OLED` (`1×4`, `GND / 3V3 / SCL / SDA` at `Y = 38.5 mm`, centerline `X = 73.81 mm`) anchors the top edge cleanly `3.95 mm` below `J5`.
   - Two bottom **`M2` standoff holes (`H5`, `H6`, `2.2 mm` NPTH + `4.6 mm` Cu keepouts)** at `(61.91, 61.8)` and `(85.71, 61.8)` match the standard `27.3 × 27.8 mm` SSD1306 module bottom hole pitch (`23.8 mm` X, `23.3 mm` below header row), eliminating cantilever wobble with two **`M2 × 10–11 mm`** nylon standoffs (`8.5 mm` socket + `2.5 mm` male header spacer = `11.0 mm` mated stack). The entire bottom OLED footprint strip also remains `F.Cu` component-free so off-pitch modules can rest on a 3D-printed enclosure cradle or foam pad.
5. **4×4 WS2812B-5050 Systolic Matrix (`D1–D16` + `C1–C16`):**
   - Uniform `10.0 mm` pitch at `X = [13.5, 23.5, 33.5, 43.5]`, `Y = [49.0, 59.0, 69.0, 79.0]`, strict **row-major** chaining (`D1..D16 = PE00..PE33`) matching `fpga/rtl/ui_ctrl.v`.
   - `MXFP4 4x4 SYSTOLIC ARRAY` and `W v` centered symmetrically at `X = 28.5`; `A ->` centered vertically on the left at `(5.2, 64.0)`.
   - `U2` (`SN74AHCT1G125DBVR`, `/OE = GND`) + `R1` (`330 Ω`) + `16× 100 nF` local caps + `100 µF / 16 V` bulk cap (`C_BULK`).

---

## 4. JLCPCB Design Rules & Verified CPL Rotation Audit

| Parameter | Applied Value | JLCPCB 2-Layer Limit |
| :--- | :---: | :---: |
| Signal / Power Traces | `0.25 mm` / `0.50–0.80 mm` | Min `0.15 mm` |
| Copper / Edge Clearance | `0.20 mm` / `0.50 mm` | Min `0.15 mm` / `0.30 mm` |
| Via Drill / Diameter | `0.30 mm / 0.60 mm` | Min `0.30 mm / 0.50 mm` |
| Top-Only SMT Assembly | 52 SMT parts on `F.Cu` only | Economic single-side PCBA |

### JLCPCB Pick-and-Place (`cpl.csv`) Rotation Audit
Audited against `JLCKicadTools`, `KiBot`, and `Fabrication-Toolkit` JLCPCB rotation tables plus KiCad 10 Pad-1 geometry:

| Package / Ref | LCSC Part # | KiCad PCB Rot | JLCPCB Offset | Final `cpl.csv` Rot | Verification Note |
| :--- | :---: | :---: | :---: | :---: | :--- |
| `CP_Elec_6.3x5.4` (`C_BULK`) | `C7469977` | `0.0°` | **`+180°`** | **`180.0°`** | KiCad `+` Left vs JLCPCB `-` stripe Left (unanimous across all 3 DBs) |
| `SOT-23-5` (`U2`) | `C7484` | `0.0°` | **`+270°`** (`-90°`) | **`270.0°`** | EasyEDA horizontal (3 bot / 2 top) → KiCad vertical (3 left / 2 right) |
| `LED_WS2812B_PLCC4` (`D1–D16`) | `C2761795` | `180.0°` | `0°` | **`180.0°`** | Current JLCPCB `C2761795` stock aligns to Worldsemi top view (Pin-3 chamfer Top-Left on PCB) |
| `LED_0805_2012Metric` (`D17–D18`) | `C2296`/`C2297` | `0.0°` | `0°` | **`0.0°`** | Cathode Left matches standard 0805 LED reel; verify green mark Left in JLC 3D preview |
| `R_0805` / `C_0805` | Basic parts | `0° / 90° / 180° / 270°` | `0°` | Native | Symmetric non-polarized passives |

*Always perform a quick visual check of `C_BULK`, `U2`, `D1–D16`, and `D17–D18` polarity marks in JLCPCB's free 3D assembly preview before checkout.*
