# Adversarial Hardware Verification Audit Report — `mini-mxfp4-gpu`

**Auditor Role:** Independent Senior Hardware Verification Engineer (Red-Team Pre-Fabrication Signoff)  
**Scope:** Strictly read-only verification of committed RTL (`src/`, `test/`, `fpga/`), PCB & manufacturing outputs (`pcb/`), and 3D-printed enclosure CAD/meshes (`enclosure/`) directly against primary-source datasheets, OCP MX v1.0, DVI 1.0, Sipeed Tang Nano 20K `v3921` schematics, Project Apicula / Gowin silicon specs, and physical geometry. Repository documentation was treated as untrusted and audited only to catch dangerous doc-vs-source contradictions.  
**Audit Date:** 2026-12-27

---

## Executive Verdict: **GO (Rev 1.2 Hardened — Ready to Fabricate, 3D Print & Bring Up)**

> **Rev 1.2 Signoff Update (2026-12-27):** All **5 BLOCKERS (`B1–B5`)**, all **9 actionable HIGH-RISK items (`H1–H6`, `H8–H10`)**, and targeted high-leverage polish items (`M4`, `M6–M8`) identified in the Rev 1.1 audit below have been fixed, independently verified via expanded cocotb regression suites, fresh place-and-route STA + `pnr.json` BEL inspection, OpenCASCADE B-Rep clearance checks, and direct binary `.stl` mesh slicing. See **[Section 5: Rev 1.2 Resolution Table & Final Signoff](#5-rev-12-resolution-table--final-signoff)** at the bottom of this report.
> - **Guardrails Preserved:** Tiny Tapeout ASIC (`src/`, `info.yaml`, `test/`, `.github/workflows/`) and frozen Rev 1.1 PCB copper/Gerbers (`pcb/mxfp4_carrier.kicad_pcb`, `pcb/mxfp4_carrier.kicad_sch`, `pcb/export/mxfp4_carrier_gerbers.zip`, `pcb/export/cpl.csv`, `pcb/export/mxfp4_carrier.step`) remain **100% untouched** (`M1–M3`, `M5`, and `H7` hardware additions are intentionally deferred; `H7` is mitigated via explicit `>= 1.5 A` USB-C port & `GND-VCC-SCL-SDA` OLED verification warnings in `docs/BUILD_AND_ORDER.md`).

### Original Rev 1.1 Pre-Fix Verdict *(Historical Baseline — Preserved Verbatim)*: **NO-GO (DO NOT FABRICATE OR ORDER AS-IS)**

Do **not** submit the JLCPCB order, order THT parts from `bom.csv`, flash `mxfp4_tang20k.fs` as final firmware, or 3D-print `base_tray.stl` / `top_shell.stl` until the **5 confirmed BLOCKERS** below are fixed.

- **Good news:** The core **Tiny Tapeout MXFP4 silicon arithmetic** (`mxfp4_mac.v`, `scale_unit.v`), **Tang Nano 20K `J5`/`J6` pinout orientation & power rails**, **PCB electrical routing (0 disconnected nets, clean clearances)**, **button/encoder switch footprints**, **level shifter (`U2`) circuit**, **USB-UART direction/baud**, and **DVI 1.0 TMDS encoder + 640×480@60 Hz timing** are fundamentally sound.
- **Bad news:** Real-world hardware bring-up will immediately hit **5 hard failures** across the BOM, FPGA RTL, and 3D-printed base tray, plus **10 high-risk hardware traps** (OLED blank boot / push-pull I2C contention / foam-tape & solder-tail Z-collision, HDMI Bank-5 `LVDS25` voltage mismatch, rotary double-stepping, UART frame lock-up, and button-stem binding) that will turn Rev 1 bring-up into a painful debug marathon if not resolved before spending money.

| Severity | Count | Summary |
| :--- | :---: | :--- |
| **1. BLOCKERS** | **5** | Wrong LCSC part for `J_OLED` (`1×5` right-angle!), WS2812B-V5 reset/bit timing violation, WS2812B off-by-one LED shift dropping `PE33`, OLED MLP sparkline signed/unsigned inversion, front `base_tray.stl` M3 boss wall blowout (4 open holes) |
| **2. HIGH RISK** | **10** | Apicula `OPEN_DRAIN=ON` + `DRIVE=8` push-pull contention risk, zero OLED power-up delay (one-shot init), HDMI `TLVDS_OBUF`/`LVDS25` on 3.3 V Bank 5 + tight `rPLL` VCO margin, multi-bit CDC tearing + broken double-buffering, EC11E 2-edges/detent double-step, UART frame-drop wedge + broken `BUILD_AND_ORDER.md` CLI, 5 V USB fault current & OLED polarity trap, OLED foam-tape + solder-tail Z-collision, assembly gravity trap + unclamped rear bulkhead, button plunger 15.3° tilt + 0.30 mm M3×16 bottoming margin |
| **3. MINOR / POLISH** | **8** | `golden_mxfp4.py` quantizer vs OCP MX v1.0 §6.3, `scale_unit.v` combinational `nan_out` vs 2-cycle `data_out`, `rPLL` `DYN_DA_EN="true"`, `B.Cu` 7.6 mm² dead island & plane slots, BOM/MPN/doc drift, knob bore/skirt margin |
| **4. VERIFIED CLEAN** | **13** | Exhaustive MXFP4 math, Tang Nano button polarity, UART pins/baud, TMDS 8b/10b & VESA 640×480 timing, `CLKDIV`/`OSER10` sequencing, post-route STA, unplugged OLED safety, `J5`/`J6` zero-mirroring pinout, PCB connectivity/clearances, `TS-1102-5016` & `EC11E18244A5` pinouts, `U2` level shifter, Tang Nano mated Z-stack & port lanes |

---

## 1. BLOCKERS (Will Definitely Fail or Break in Real Hardware)

### B1. [PCB / BOM] `J_OLED` LCSC Part Number `C2897387` Is a **1×5-Pin Right-Angle** Header, Not a 1×4 Vertical Socket
- **Files:** `pcb/export/bom.csv:11`, `pcb/build_carrier_pcb.py` (`J_OLED`), `pcb/mxfp4_carrier.kicad_pcb`, `docs/BUILD_AND_ORDER.md:51`
- **Committed Claim:** `Comment: 1x4 2.54mm Female Header`, `Footprint: PinSocket_1x04_P2.54mm_Vertical`, `LCSC: C2897387`, `MPN: KH-2.54FH-1X4P-H8.5`.
- **Verified Reality (LCSC / JLCPCB Catalog):** LCSC **`C2897387`** is **HCTL `PM254-1-05-W-8.5`** — a **5-position, RIGHT-ANGLE** through-hole female header. It has 5 pins instead of 4 and mounts horizontally (`90°`) instead of vertically. It physically cannot fit the 4-pin vertical `PinSocket_1x04_P2.54mm_Vertical` footprint on the carrier PCB.
- **Required Fix:** Replace `C2897387` in `build_carrier_pcb.py`, `bom.csv`, `.kicad_pcb`, and `BUILD_AND_ORDER.md` with an actual verified LCSC `1×4` `2.54 mm` **vertical** `H=8.5 mm` female header (e.g., Kinghelm `KH-2.54FH-1X4P-H8.5` or equivalent in-stock LCSC part — verify exact pin count, vertical orientation, and `8.5 mm` plastic height on LCSC before ordering).

---

### B2. [FPGA RTL] WS2812B-V5 (`C2761795`) Protocol Timing Violations — Frame Reset Is 4.4× Too Short
- **Files:** `fpga/rtl/ui_ctrl.v:17-20`, `fpga/rtl/ui_ctrl.v:217`, `fpga/rtl/ui_ctrl.v:265-299`, `pcb/export/bom.csv:10`
- **Verified Datasheet Spec (`Worldsemi WS2812B-B/T` V5, LCSC `C2761795`):**
  - `T0H`: **`220 – 380 ns`**
  - `T1H`: **`580 – 1000 ns`**
  - `T0L`: **`580 – 1000 ns`**
  - `T1L`: **`580 – 1000 ns`**
  - **`RES` (Latch/Reset Low Time):** **`> 280 µs`** (legacy 2014 V1 was `> 50 µs`; modern V5 chips strictly require `> 280 µs`!)
- **Committed RTL @ `63.0 MHz` (`15.873 ns` / cycle):**
  - `WS_TRESET = 13'd4032` → **`64.0 µs`** (**4.4× shorter** than the required `> 280 µs`!). Worse, `ws_cyc_cnt` is only **13 bits wide** (`max = 8191 = 130.0 µs`), so it cannot even reach `280 µs` by changing the parameter alone! Without a `> 280 µs` reset gap, V5 LEDs never latch frames cleanly and stream garbage/flicker down the chain.
  - `WS_T0H = 7'd25` → **`396.8 ns`** (exceeds V5 max `380 ns`).
  - `WS_T1L = WS_TBIT - WS_T1H = 79 - 50 = 29` cycles → **`460.3 ns`** (**120 ns below** V5 minimum `580 ns`!).
- **Required Fix:** Widen `ws_cyc_cnt` to **15 bits** (`[14:0]`) and update parameters for `63.0 MHz`:
  - `WS_T0H = 19` (`301.6 ns`, dead-center of `220–380 ns`)
  - `WS_T1H = 44` (`698.4 ns`, dead-center of `580–1000 ns`)
  - `WS_TBIT = 88` (`1396.8 ns` → `T0L = 1095 ns` or `WS_TBIT = 82` → `1301.6 ns`: `T0L = 1000 ns`, `T1L = 603 ns`; best choice: `WS_T0H = 19` [`302 ns`], `WS_T1H = 44` [`698 ns`], `WS_TBIT = 82` [`1302 ns`, giving `T0L = 1000 ns` and `T1L = 603 ns`], or `WS_TBIT = 81` [`1286 ns`, `T0L = 984 ns`, `T1L = 587 ns`])
  - `WS_TRESET = 15'd19000` (`301.6 µs > 280 µs`). Rebuild bitstream!

---

### B3. [FPGA RTL] WS2812B Off-by-One Shift Register Bug Duplicates `PE00` on `D1` & `D2` and Drops `PE33` (`D16`) Forever
- **Files:** `fpga/rtl/ui_ctrl.v:221`, `fpga/rtl/ui_ctrl.v:283-295`, `fpga/sim/test_fpga.py:217-244`
- **Bug Proof:** When finishing bit 23 of LED `ws_led_idx < 15`, `ui_ctrl.v:290-292` executes:
  ```verilog
  ws_led_idx   <= ws_led_idx + 4'd1;
  // Next LED color latched on next cycle via combinational lookup
  ws_shift_reg <= grb_color;
  ```
  Because `grb_color` is combinationally derived from the **current** `ws_led_idx` (line 221), Verilog non-blocking assignment (`<=`) evaluates `grb_color` **before** `ws_led_idx` increments! Independent bit-exact simulation of lines 265–299 proves the 16 transmitted LED slots on `D1..D16` are:
  - **Actual RTL Output:** `['PE00', 'PE00', 'PE01', 'PE02', 'PE03', 'PE04', 'PE05', 'PE06', 'PE07', 'PE08', 'PE09', 'PE10', 'PE11', 'PE12', 'PE13', 'PE14']`
  - **Expected Output:** `['PE00', 'PE01', 'PE02', 'PE03', 'PE04', 'PE05', 'PE06', 'PE07', 'PE08', 'PE09', 'PE10', 'PE11', 'PE12', 'PE13', 'PE14', 'PE15']`
- **Why Simulation Missed It:** `fpga/sim/test_fpga.py:217-244` (`test_ui_rotary_and_ws2812b`) only decoded the first 24 bits (LED 0) and stopped!
- **Required Fix:** Look up `grb_color` using `(ws_led_idx + 4'd1)` when advancing to the next LED (or use a dedicated 1-cycle load state / next-index mux), and extend `test_fpga.py` to decode all 16 × 24 = 384 bits.

---

### B4. [FPGA RTL] OLED MLP Confidence Sparkline Inverts Every Winning Class to Minimum Height (Signed vs. Unsigned Mismatch)
- **Files:** `fpga/rtl/tensor_engine.v:465-467`, `fpga/rtl/oled_ssd1306.v:264-266`
- **Bug Proof:**
  - `tensor_engine.v:465-467` packs `mlp_scores_flat_o` as **unsigned 8-bit bar heights in `[8..252]`**:
    ```verilog
    wire [7:0] cur_mlp_bar = (cur_mlp_score <= 8'sd0)  ? 8'd8   :
                             (cur_mlp_score >= 8'sd63) ? 8'd252 :
                                                         {cur_mlp_score[5:0], 2'b00};
    ```
    Any confident winning digit (`cur_mlp_score >= 32`) produces `cur_mlp_bar` in **`128..252`**, so **`bit[7] == 1`**.
  - `oled_ssd1306.v:264-266` mistakenly treats `bar_raw_c` as **signed INT8** and clamps any value with `bar_raw_c[7] == 1` to the shortest possible bar (`3'd7` = 1 pixel high):
    ```verilog
    wire [2:0] bar_thresh_c = (bar_raw_c[7] || bar_raw_c == 8'd0) ? 3'd7 :
                              (bar_raw_c[6:4] == 3'd7)            ? 3'd0 :
                              (3'd7 - bar_raw_c[6:4]);
    ```
  - Result on real hardware in Mode 4 (`MLP DIGIT`): the winning digit's bar collapses to a flat 1-pixel stub on the OLED sparkline while weak losing classes (`bar_raw_c ∈ [64..124]`) draw as full-height bars.
- **Required Fix:** Use unsigned upper bits `bar_raw_c[7:5]` in `oled_ssd1306.v`: `wire [2:0] bar_thresh_c = 3'd7 - bar_raw_c[7:5];`.

---

### B5. [Mechanical / 3D Print] Front M3 Standoff Boss Wall Blowout — 4 Open Through-Holes in `base_tray.stl` (`H3`, `H4`)
- **Files:** `enclosure/build_enclosure.py:400-427`, verified directly by slicing binary mesh `enclosure/export/base_tray.stl`
- **Geometric Proof (Measured Directly on `base_tray.stl` at `H3 = (8.50, 8.50)` and `H4`):**
  - The front M3 PCB standoff boss cylinder has outer radius **`R = 3.10 mm`** (`Ø6.20 mm`), with a conical `fillet_foot` tapering from `R = 4.00 mm` at `Z_bed = 2.50 mm` (`Z_asm = -4.50`) down to `R = 3.10 mm` at `Z_bed = 4.00 mm` (`Z_asm = -3.00`).
  - The underside M3 socket-head counterbore `cbore` has radius **`R = 3.20 mm`** (`Ø6.40 mm` — **wider than the `Ø6.20 mm` boss itself!**) extending up to `Z_bed = 3.30 mm` (`Z_asm = -3.70`).
  - Direct horizontal slices of `enclosure/export/base_tray.stl` measure:
    - At `Z_bed = 3.20 mm`: `r_min = 3.200 mm`, `r_max = 3.580 mm` → radial wall = **`0.380 mm`** (less than a single `0.40 mm` nozzle extrusion width!). At the screw bearing seat `Z_bed = 3.29 mm`, radial wall is **`0.326 mm`**.
    - At `Z_bed = 3.40 mm` (`Z_asm = -3.60`), sequential bridge cutout `br1` (`6.40 × 3.40 mm`, corner radius `sqrt(3.20² + 1.70²) = 3.624 mm`) exceeds the outer cone radius (`3.460 mm`), **punching 4 literal open holes completely through the exterior wall of both front standoff bosses** (`n_pts` drops from 450 to 212 broken arc segments!).
- **Real-World Consequence:** Tightening the `M3 × 16 mm` front clamping screws pulls directly on a perforated `< 0.35 mm` single-wall ring and will immediately shear/rip both front bosses out of `base_tray`.
- **Required Fix:** Increase the lower standoff pedestal diameter at `H3`/`H4` to at least **`Ø9.2 mm`** (`R = 4.60 mm`, stepping down via a 45° chamfer above `Z_bed = 4.20 mm` to `Ø6.20 mm` at `Z_bed = 7.00 mm` to clear the `Ø6.0 mm` PCB keepout), leaving `>= 1.40 mm` solid perimeter wall around `cbore` and `br1`!

---

## 2. HIGH RISK (Likely Failure on Real Monitors, OLEDs, LEDs, or Assembly)

### H1. [FPGA / Apicula] OLED I2C Uses `OBUF` With `OPEN_DRAIN=ON` + `DRIVE=8` — Push-Pull Bus Contention Risk
- **Files:** `fpga/rtl/top_tang20k.v:413-414`, `fpga/build/tangnano20k.cst:81-84`, `fpga/build/mxfp4_tang20k.pnr.json` (`oled_scl_OBUF_O`, `oled_sda_OBUF_O`), `fpga/build/yosys.log`
- **Evidence:** In `mxfp4_tang20k.pnr.json`, both `oled_scl` (`X39Y0/IOBB`, Pin 72) and `oled_sda` (`X43Y0/IOBA`, Pin 71) are placed as **`OBUF`** (not `TBUF`/`IOBUF`) carrying **both** `&DRIVE=8` and `&OPEN_DRAIN=ON`.
  - Per Project Apicula's own documentation (`doc/longval-tables.md`), `OPEN_DRAIN` is *"perhaps the most difficult attribute at the moment"* because it **shares the exact same physical configuration fuses as `DRIVE`** (setting one while clearing others, determined empirically per family).
  - Combining `DRIVE=8` and `OPEN_DRAIN=ON` on an `OBUF` in `gowin_pack` risks either `DRIVE=8` overwriting the `OPEN_DRAIN` fuses or missing/unverified `GW2A-18C` open-drain fuse coverage. If `oled_sda` actually outputs push-pull `3.3 V` (`8 mA`) when `oled_sda_oe == 0`, the FPGA will hard-short `3.3 V` directly into the SSD1306's open-drain ACK N-FET during every 9th clock cycle (~1,060 shorts/frame × 20 FPS).
- **Recommended Fix:** Do not rely on `.cst` `OPEN_DRAIN=ON` on an `OBUF`. Instantiate explicit Gowin **`TBUF`** primitives (`TBUF u_scl (.I(1'b0), .OEN(~oled_scl_oe), .O(oled_scl));`, where `OEN` is active-low) — or use `assign oled_scl = oled_scl_oe ? 1'b0 : 1'bz;` with `TBUF` verified in `.pnr.json` — and drop `OPEN_DRAIN=ON` from `tangnano20k.cst`.

---

### H2. [FPGA RTL] OLED Has Zero Power-Up Delay and One-Shot Initialization — High Chance of Blank Screen on Cold Boot
- **Files:** `fpga/rtl/top_tang20k.v:123-130`, `fpga/rtl/oled_ssd1306.v:575-626`, `fpga/rtl/oled_ssd1306.v:739-742`
- **Evidence:** `por_cnt = 4'd15` releases `rst_sys_n` only **`238 ns`** after `pll_lock` asserts. On the very next clock cycle, `oled_ssd1306` immediately enters `ST_INIT_START` and transmits the 26-byte init sequence (including charge-pump enable `0x8D, 0x14` and display-on `0xAF`) at 375 kHz (`~0.7 ms` total).
  - Real 0.96" SSD1306 breakout boards have an onboard RC power-on-reset (`10 kΩ × 1 µF` ≈ `10–30 ms` reset hold, plus `3.3 V` regulator ramp time). Because `oled_ssd1306` **never re-sends the init sequence** (`ST_WAIT_NEXT` loops back to `ST_SNAP_BCD`, skipping `ST_INIT_*`), any init bytes sent while the OLED is still in RC reset are silently lost — leaving the OLED permanently black until the user manually presses `S1`!
- **Recommended Fix:** Add a `~100 ms` (`6,300,000` cycles @ 63 MHz) power-up wait state before `ST_INIT_START`, and/or periodically re-issue key display-on/charge-pump commands (`0x8D, 0x14, 0xAF`) once every ~32 frames so hot-plugged OLEDs also recover automatically.

---

### H3. [FPGA / HDMI] `TLVDS_OBUF` + `IO_TYPE=LVDS25` on 3.3 V Bank 5 & Tight `rPLL` VCO Margin (`504 MHz` vs `500 MHz` Min)
- **Files:** `fpga/rtl/hdmi_dvi_tx.v:7, 206-209`, `fpga/build/tangnano20k.cst:25-39`, `fpga/rtl/top_tang20k.v:69-89`, `fpga/build/mxfp4_tang20k.pnr.json`
- **Evidence:**
  1. **Bank 5 Voltage Mismatch:** On Tang Nano 20K `v3921`, HDMI Bank 5 (`VCCO_5`, Pins `33–40`) is hardwired to **`3.3 V`**, not `2.5 V`. `hdmi_dvi_tx.v:7` claims `ELVDS_OBUF`, but lines 206–209 instantiate **`TLVDS_OBUF`** with `IO_TYPE=LVDS25`. While Apicula supports `TLVDS_OBUF` on GW2A-18C (and vendor Gowin EDA uses `ELVDS_OBUF` + `LVCMOS33D` on 3.3 V Bank 5), driving true LVDS25 buffers on a 3.3 V bank produces off-nominal common-mode voltage (`V_OC`) and differential swing (`V_OD`) that can fail to lock on picky HDMI monitors (especially via long cables or capture cards) and has historically triggered Apicula bank-VCCIO bugs (Apicula PR #534 / #577 / Issue #169). Verify on multiple real monitors or test `ELVDS_OBUF` + `LVCMOS33D` as a fallback.
  2. **Razor-Thin `rPLL` VCO Margin:** `top_tang20k.v:72-78` configures `IDIV_SEL=2` (`/3` → `9 MHz` PFD), `FBDIV_SEL=13` (`×14` → `126 MHz`), `ODIV_SEL=4` → **`VCO = 504.0 MHz`**. Per Gowin **DS226 Table 4-18**, the GW2AR-18 **`C8/I7`** speed grade (fitted on Tang Nano 20K) specifies **`f_VCO = 500 MHz – 1250 MHz`**. `504 MHz` is only **`0.8%` (`4 MHz`)** above the silicon minimum VCO frequency, risking lock failure or elevated jitter across PVT/temperature corners!
- **Recommended Fix:** Change `ODIV_SEL` from `4` to **`8`** (setting **`VCO = 1008.0 MHz`**, dead-center inside `500–1250 MHz` with identical `126.0 MHz` `CLKOUT` and `63.0 MHz` `CLKOUTD`!), and set `DYN_DA_EN("false")`. Validate HDMI output on at least 2 real monitors before freezing bitstream.

---

### H4. [FPGA RTL] Multi-Bit CDC Without Handshake, Unsynchronized `rst_btn`/`pll_lock`, & Broken Double-Buffering Tearing
- **Files:** `fpga/rtl/top_tang20k.v:125`, `fpga/rtl/top_tang20k.v:250-303`, `fpga/rtl/top_tang20k.v:326`, `fpga/rtl/tensor_engine.v:834`
- **Evidence:**
  1. **Multi-Bit CDC Tearing:** Wide buses (`frame_cycles[23:0]`, `scale_a_cur[7:0]`, `scale_w_cur[7:0]`, `pe_act_flat[63:0]`, `mlp_scores_flat[79:0]`, `ui_mode[2:0]`, `mlp_pred[3:0]`, `ui_digit_sel[3:0]`, `ui_enc_pos[3:0]`) cross from `clk_sys` (`63 MHz`) to `clk_pix` (`25.2 MHz`) via plain 2-FF register chains (`s1 -> s2`) with no toggle-handshake or Gray coding. Bits transitioning near a `clk_pix` edge can split across two cycles, producing transient garbled HUD hex digits, bogus mode badges, or half-updated PE tiles. (Note: `63 MHz` and `25.2 MHz` come from the same rPLL with exact `5:2` ratio, so phases repeat deterministically, but `tangnano20k.sdc` treats them as asynchronous and does not constrain cross-domain paths!)
  2. **Unsynchronized `rst_btn` and `pll_lock`:** External mechanical button `rst_btn` enters `por_cnt` directly without a 2-FF synchronizer (`top_tang20k.v:125`), and `pll_lock` feeds directly into `hud_renderer` (`clk_pix` domain, `top_tang20k.v:326`) without synchronization.
  3. **Output Framebuffer Double-Buffering Is Defeated (11× Overwrites Per Display Frame):** In Conv2D modes (`0..3`), `tensor_engine` completes a `64×64` frame in ~`47,104` cycles = **`0.748 ms` (`1,337 FPS`)** and toggles `ready_out_bank_o <= ~ready_out_bank_o` unconditionally (`tensor_engine.v:834`). Because HDMI scans at `60 Hz` (`16.67 ms`) with **no VSYNC-ack handshake** back to `clk_sys`, `write_bank = ~ready_out_bank_o` flips back onto the actively displayed HDMI bank **~11 times during every single 60 Hz scanout**, causing horizontal tearing whenever streaming live UART video or switching modes!
- **Recommended Fix:** Add a 2-FF synchronizer on `rst_btn` and `pll_lock`; gate `tensor_engine`'s `ready_out_bank_o` swap (or use 3-bank/VSYNC-synced ping-pong) on a synchronized `vsync_toggle` from `clk_pix`; latch telemetry snapshots cleanly on a toggle handshake.

---

### H5. [FPGA RTL] Rotary Encoder `EC11E18244A5` Has 2 Gray Transitions Per Detent — 1 Click Skips 2 Modes
- **Files:** `fpga/rtl/ui_ctrl.v:134-156`, `pcb/export/bom.csv:13`
- **Verified Datasheet Spec (`Alps Alpine EC11E18244A5`, LCSC `C255515`):** **18 pulses / 36 detents** per revolution = **half a quadrature cycle (2 Gray-code state transitions) per physical detent click** (resting states alternate between `00` and `11`).
- **Committed RTL:** `ui_ctrl.v:148-152` fires `enc_cw_pulse`/`enc_ccw_pulse` on **all 4** quadrature edges (`00->01, 01->11, 11->10, 10->00`). Each single physical detent click fires **2 pulses**, jumping `mode_o` by `+2` (`0 → 2 → 4 → 1 → 3`) and making adjacent modes frustrating to select.
- **Recommended Fix:** Divide quadrature steps by 2 (emit 1 step per 2 consistent half-cycle transitions, or trigger only on arrival at detent rest states `00` and `11` after a valid half-cycle).

---

### H6. [FPGA RTL / Host Software] UART Frame Parser Permanently Wedges on a Single Dropped Byte, and `BUILD_AND_ORDER.md` CLI Crashes
- **Files:** `fpga/rtl/uart_bridge.v:217-284`, `fpga/host/streamer.py:114-129`, `docs/BUILD_AND_ORDER.md:87, 90`
- **Evidence:**
  1. `uart_bridge.v` has **no inter-byte timeout** in `P_FRAME` (`4096` bytes) or `P_DIGIT` (`64` bytes). If a single byte is dropped or fails stop-bit framing (`rx_sync[1] == 1'b1`) mid-frame, `uart_bridge` stays permanently stuck in `P_FRAME` waiting for the missing byte, silently consuming subsequent `0xA5 0x5A` command headers from `streamer.py` as grayscale pixel data while `streamer.py` prints `ACK=TIMEOUT` without ever resyncing.
  2. **Broken Documented Command:** `docs/BUILD_AND_ORDER.md:87, 90` tell the user to run `python fpga/host/streamer.py --port COM5 --webcam --mode 0`, which immediately crashes `argparse` because `streamer.py:129` only accepts string names (`sobel`, `sharpen`, `emboss`, `blur`, `mlp`), not integers!
- **Recommended Fix:** Add an inter-byte watchdog timer (~`100 ms` @ 63 MHz) in `uart_bridge.v` that resets `p_state <= P_SYNC0` on idle gaps during payload states; fix `BUILD_AND_ORDER.md` (or accept both names and `0..4` in `streamer.py`).

---

### H7. [PCB / Power & OLED Safety] 5 V USB Current Budget Has Zero Fault Margin on 500 mA Ports, and Swapped OLED Pinout Instantly Destroys Module
- **Files:** `pcb/build_carrier_pcb.py`, `pcb/mxfp4_carrier.kicad_pcb`, `pcb/export/bom.csv:16`
- **Evidence:**
  1. **5 V Current Budget:** Tang Nano 20K `v3921` routes USB-C VBUS through a `6 V / 2 A` resettable PTC fuse (`FU1`) to `J6-1 (+5V)`. Under normal capped firmware (`<=40/255` per RGB channel), worst-case load is `~250–350 mA` (Tang Nano 20K w/ HDMI active) + `~25 mA` (OLED) + `~95 mA` (16× WS2812B at peak lime/cyan) + `~5 mA` (`D17`/`D18`/`U2`) = **`~375–475 mA`** — safe on `FU1`, but **already at the `500 mA` USB 2.0 host port limit**. If an unprogrammed FPGA, firmware bug, or WS2812B timing glitch (see B2!) latches all 16 LEDs at full white (`16 × 60 mA = 960 mA` → `~1.3 A` total), standard 500 mA PC USB ports will brown out or shut down VBUS. (Adding a `500 mA` polyfuse or noting a `>= 1.5 A` USB-C port/hub is prudent.)
  2. **Commodity 0.96" SSD1306 Polarity Trap:** Roughly half of off-the-shelf 0.96" I2C OLED modules use **`VCC-GND-SCL-SDA`** instead of **`GND-VCC-SCL-SDA`**. `J_OLED` hardwires `1=GND, 2=3V3, 3=SCL, 4=SDA` with no solder-bridge swap jumper and no reverse-polarity protection — plugging in the wrong module instantly shorts `3V3` backward through the OLED module.

---

### H8. [Mechanical / Stack-Up] Real 0.96" OLED Foam Tape + Top-Side Soldered Header Tails Collide With `top_shell` Ceiling (`Z = 16.20 mm`)
- **Files:** `enclosure/build_enclosure.py:702-709`, `enclosure/build_enclosure.py:482-538`
- **Geometric Proof:** `build_enclosure.py` properly modeled the `2.50 mm` male header insulator on `J_OLED` (`1.60` PCB + `8.50` socket + `2.50–2.54` male spacer = `12.60–12.64 mm` OLED PCB bottom; `14.20–14.24 mm` OLED PCB top). However, `top_shell`'s interior ceiling sits at **`Z_DIFFUSER_TOP = 16.20 mm`**, leaving only **`1.96–2.00 mm`** above the OLED PCB top face, and `ref_oled_ssd1306` omitted two real physical features present on every commodity 0.96" module:
  1. **Double-Sided Foam Adhesive Under OLED Glass:** Real modules bond the `1.45 mm` glass panel onto the PCB using **`0.5–1.0 mm`** foam tape (total height above PCB top = `1.95–2.45 mm` → glass top at **`Z = 16.19–16.69 mm`**). With typical `0.8 mm` foam tape (`Z = 16.49 mm`), `top_shell`'s `16.20 mm` ceiling **interferes by `-0.29 mm` to `-0.49 mm`**, pressing directly onto the fragile glass edges around the bezel!
  2. **Top-Side Soldered Header Pin Tails:** Pre-soldered 0.96" modules have 4 male pin tips + solder fillets protruding **`1.5–2.5 mm`** above the top of the OLED PCB at `Y = -38.50 mm` (`X = 70.0..77.62 mm`) → reaching **`Z = 15.74–16.74 mm`** directly beneath the solid `MXFP4` engraved ceiling (`Z = 16.20 mm`, zero relief recess!). Even a `2.0 mm` solder joint collides with `top_shell` unless manually flush-trimmed with nippers.
  3. **Module Variant Sensitivity:** `H5`/`H6` on the PCB are fixed at `23.8 mm` pitch (`27.3 × 27.8 mm` PCB); common `27.0 × 27.0 mm` (`23.0 mm` pitch) modules will not align with `H5`/`H6` (though the carrier leaves the area clear for foam padding).
- **Recommended Fix:** Raise `Z_DIFFUSER_TOP` / `Z_DECK_TOP` by `+1.0 mm` (or recess a `1.2 mm`-deep relief pocket above the OLED PCB glass/header region inside `top_shell` ceiling, while keeping the `MXFP4` engraving safe — requires raising deck ~`1.0–1.5 mm` or moving `MXFP4` slightly), and verify `EC11E` exposed shaft remains `>= 8.2 mm`.

---

### H9. [Mechanical / Assembly] Gravity Trap During Assembly, Unretained `led_diffuser`/`led_baffle`, and Unclamped Rear Bulkhead Seam
- **Files:** `enclosure/build_enclosure.py:442-554`, `enclosure/build_enclosure.py:572-610`, `enclosure/ENCLOSURE_NOTES.md:72-76`
- **Physical Assembly Audit:**
  1. **Impossible Upside-Down Inversion (`ENCLOSURE_NOTES.md` Step 3–4):** `led_diffuser` (`41.8 × 41.8 × 0.75 mm`) has zero snap tabs or clips inside `top_shell`'s `1.20 mm`-deep recess pocket, and `btn_mode_cap`/`btn_step_cap` slide freely out of their holes. Flipping `top_shell` 180° over `base_tray` immediately drops `led_diffuser` out of its pocket while both buttons dangle/cock sideways as you try to thread the `28 mm`-tall `EC11E` shaft through `top_shell`. *(Workaround: tape button caps from outside and stack `led_diffuser` directly on top of `led_baffle` instead of inside `top_shell`.)*
  2. **Loose `led_baffle` Registration:** `led_baffle` rests smoothly on bare FR-4 with zero PCB locating pins and engages `top_shell`'s register rim by only **`0.35 mm`** (`Z = 15.00..15.35 mm`). Any slight shift during closing pinches the baffle wall against the register rim.
  3. **Unclamped Rear Bulkhead Seam (`Y = -33.6 mm`):** `top_shell` is fastened **only** by the two front `M3 × 16` screws at `Y = -89.0 mm`. The rear bulkhead (`55.4 mm` away!) uses two straight vertical slip pins (`1.2 × 1.6 × 1.4 mm`, zero snap hook / latch), so pressing the OLED bezel or lifting the console by `top_shell` can lift and gap the rear console seam off `base_tray`.
- **Recommended Fix:** Add positive snap-fit hooks or a rear dovetail lip along `Y = -33.6 mm`, deepen the diffuser/baffle register rim to `>= 1.5 mm` with small retention nubs, and add two small locating tabs on `led_baffle` referencing PCB edges or `C1–C16` keepouts.

---

### H10. [Mechanical / Controls & Fasteners] Button Plungers Can Tilt `15.3°` (`±2.51 mm` Stem Swing) and Front `M3 × 16` Has Only `0.30 mm` Bottoming Margin
- **Files:** `enclosure/build_enclosure.py:114-121, 515-520, 616-633`, verified on `enclosure/export/top_shell.stl`
- **Geometric Proof:**
  1. **Plunger Cocking/Binding:** The button guide well in `top_shell` is only **`2.20 mm`** deep (`Z = 16.20..18.40`) with `0.60 mm` total lateral clearance (`7.80 mm` hole vs `7.20 mm` cap). That allows **`atan(0.60 / 2.20) = 15.3°`** of tilt! Because the plunger stem extends **`9.20 mm`** unsupported below the guide well down to `Z = 7.00 mm`, the stem tip swings **`±2.51 mm`** laterally — exceeding the `1.75 mm` radius of the `TS-1102-5016` actuator (`Ø3.5 mm`). Off-center presses can wedge/bind the cap or slip off the switch center.
  2. **Tight `M3 × 16 mm` Blind-Hole Bottoming Margin:** Measured directly from `top_shell.stl`, the `H3`/`H4` blind pilot bore terminates at `Z_asm = 12.60 mm` (`Z_bed = 5.80 mm`). A standard `M3 × 16 mm` socket screw seated at `Z_asm = -3.70 mm` reaches **`Z_asm = +12.30 mm`**, leaving only **`0.30 mm`** clearance before bottoming out — smaller than typical FDM Z tolerances + trapped plastic self-tapping swarf!
- **Recommended Fix:** Extend `top_shell`'s button guide sleeves downward by `4–5 mm` (`6–7 mm` total guide length → tilt drops from `15.3°` to `< 5°`, stem swing `< 0.5 mm`), and deepen the `top_shell` M3 pilot bore by `+2.0 mm` (up to `Z_asm = 14.60 mm`, still leaving `3.80 mm` solid deck above it!).

---

## 3. MINOR / POLISH (Won't Kill Rev 1, Worth Tightening)

1. **`test/golden_mxfp4.py:90` Quantizer Differs From Normative OCP MX v1.0 Section 6.3:** `quantize_mxfp4_block()` computes `exp = ceil(log2(amax / 6.0))` (max-normal scaling) instead of the OCP MX v1.0 §6.3 formula `exp = floor(log2(amax)) - 2` (largest power-of-two `<= amax` divided by `2^2`). They diverge whenever `amax ∈ (6·2^k, 8·2^k)` (e.g., `amax = 7.0` → repo picks `E8M0 = 128`, OCP §6.3 picks `127`). Also `float_to_e2m1()` (`line 68`) canonicalizes `-0.0` to `+0.0` (`4'b0000`). This is host-side quantization only (does not affect Verilog silicon MAC/scaler compliance), but document it clearly or align to OCP §6.3.
2. **`src/scale_unit.v:39` Combinational `nan_out` vs. 2-Cycle Pipelined `data_out`/`sat_out`:** `assign nan_out = is_nan;` updates in 0 cycles whenever `scale_a`/`scale_w` change, whereas `data_out` and `sat_out` have 2 cycles of pipeline latency. If a Tiny Tapeout host pipelines `CMD_LOAD_SCALE_A/W` immediately after `CMD_READ_OUT` before the 2-cycle output drains, `nan_out` reflects the **new** tile while `data_out` (`16'h8000` / `8'h80` sentinel) still belongs to the **old** tile. Registering `nan_out` alongside `data_out`/`sat_out` (`s1_nan -> nan_out`) eliminates this hazard.
3. **`src/project.v:44` Ignores `ena`:** Standard for Tiny Tapeout muxed tiles (outputs are isolated externally when `ena=0`), though clocking with `ena=0` will still advance internal registers if a host toggles `clk`.
4. **`fpga/rtl/top_tang20k.v:77` Sets `rPLL` `.DYN_DA_EN("true")` With `.DUTYDA(4'b0)`:** Per Gowin UG286, `DUTYDA` only affects unused auxiliary output `CLKOUTP` (so `CLKOUT` and `CLKOUTD` remain 50% duty cycle), but setting `.DYN_DA_EN("false")` matches static `DUTYDA_SEL("1000")` cleanly.
5. **PCB `B.Cu` `7.6 mm²` Copper Island & Ground Return Slots:** `mxfp4_carrier.kicad_pcb` `B.Cu` GND pour contains a small `7.6 mm²` island (`poly[0]` at `X=53.69..55.12, Y=54.23..78.01`) pinched between `/ENC_A`, `/ENC_B`, and `SW_ENC` pads (verified `SW_ENC.C` IS still connected to main `poly[1]` `8130.2 mm²`, so no floating pin), and 58 `B.Cu` signal segments create return-path slots under `LED_DIN_*` and `OLED_SCL/SDA`. Fine at `<= 800 kHz`, but worth tidying in Rev 1.2.
6. **BOM / MPN / Doc Drift:**
   - `pcb/export/bom.csv:16` lists `MOD_OLED` with `LCSC = N/A` (uncheck during JLCPCB BOM import so it doesn't trigger a missing-part hold).
   - `R1` (`C17630`) lists MPN `0805W8F3300T5E` while LCSC lists `CQ05W8F3300T5E` (identical 330 Ω 1% 0805 UNI-ROYAL spec).
   - `pcb/PCB_SPEC.md:55` specifies stale **`M2 × 8 mm`** OLED standoffs (3 mm too short for the real `11.0 mm` mated stack; `ENCLOSURE_NOTES.md` & `BUILD_AND_ORDER.md` correctly say `10–11 mm`).
   - `pcb/build_carrier_pcb.py:7` docstring still says `92.0 x 86.0 mm` (actual PCB is `98.0 × 94.0 mm`).
   - `oled_ssd1306.v:183` & `BUILD_AND_ORDER.md:77` label Mode 3 `"BOX BLUR"` while `hud_renderer.v:169` & `tensor_engine.v:294` implement a 3×3 binomial **`GAUSS BLUR`** (`[0.5,1,0.5; 1,2,1; 0.5,1,0.5] / 8`).
7. **Rotary Knob D-Shaft Fit & Skirt Clearance (`enclosure/build_enclosure.py:640-675`):** `rotary_knob` D-bore is `Ø6.24 mm` (`4.74 mm` across flat vs Alps `Ø6.00 mm` / `4.50 mm` = `+0.24 mm` clearance), which may feel loose on tuned FDM printers without a relief slit or M3 set screw. Also its skirt (`Z = 20.20 mm`) sits `1.80 mm` above `Z_DECK_TOP = 18.40 mm` — only `0.30 mm` clearance after the `1.50 mm` push-switch stroke if pressed fully onto the shaft.
8. **I2C 375 kHz Rise-Time Margin (`oled_ssd1306.v:19`):** At `I2C_QUARTER_DIV = 42` (`375 kHz`), if an OLED module lacks onboard parallel pull-ups and bus capacitance exceeds `~75 pF`, `4.7 kΩ` pull-ups (`R2`/`R3`) yield `t_r ≈ 300 ns` (right at the Fast-Mode limit, though `t_HIGH = 1333 ns` provides plenty of setup margin). Dropping I2C clock to `~100–200 kHz` (`I2C_QUARTER_DIV = 80..158`) improves noise immunity for negligible frame-rate cost.

---

## 4. VERIFIED CLEAN (Concrete Audit Evidence)

1. **OCP MXFP4 Arithmetic (`src/mxfp4_mac.v`, `src/scale_unit.v`, `src/systolic_array.v`):** Independent exact-rational (`fractions.Fraction`) Python verification achieved **0 mismatches** across all 16 `E2M1` codes (including `-0.0`), all 256 product pairs, 16-bit signed saturating Q2 accumulation, signed 10-bit E8M0 shift arithmetic across `[-256..+256]` (Q12.4 bias `252`, INT8 bias `256`), `-32768` negation, symmetric IEEE-754 RNE tie-to-even rounding, saturation clamping (`[-32768,+32767]` / `[-128,+127]`), and `0xFF` NaN sentinel propagation. `stream_ctrl.v` cleanly gates `result_valid` with `has_stepped` on spurious `CMD_FLUSH` and clears flags on `CMD_CLEAR`/`rst_n`.
2. **Tang Nano 20K Button Polarity (`S1` Pin 88, `S2` Pin 87):** Verified against Tang Nano 20K `v3921` schematic (`1 kΩ` pull-downs `R6`/`R7` to GND, momentary buttons connect to `+3.3 V` → **active-HIGH**). Matches `top_tang20k.v:125` (`if (rst_btn || !pll_lock)`), `ui_ctrl.v:127` (rising-edge on `key_s2`), and `tangnano20k.cst:13-16` (`PULL_MODE=DOWN`). Board will **not** boot held in reset.
3. **USB-UART Pin Direction & Baud Rate (`Pins 69/70`):** Verified against Tang Nano 20K `v3921` schematic: Pin 69 = `SYS_TX` (FPGA TX → BL616 RX), Pin 70 = `SYS_RX` (BL616 TX → FPGA RX). `BAUD_DIV = 547` @ `63.0 MHz` = `115,173.7` baud (**`-0.023%` error**, vs ±2% UART tolerance). `uart_bridge.v` uses 2-FF sync + center-bit sampling cleanly.
4. **DVI 1.0 TMDS 8b/10b Encoder & 640×480 @ 60 Hz Timing (`fpga/rtl/hdmi_dvi_tx.v`):** Exhaustive verification of `tmds_encoder_8b10b` across all 9 reachable disparity states (`[-8..+8]`, fits 5-bit signed `[-16..+15]`) × all 256 byte values = **0 mismatches** vs DVI 1.0 Figure 3-5; all 4 control tokens match Table 3-1. Timing (`25.200 MHz` vs `25.175 MHz` = `+0.099%`, within VESA ±0.5%; `800 × 525` total = exact `60.000 Hz`; active-LOW HSYNC/VSYNC; 2-cycle sync delay matches `hud_renderer` 2-cycle BSRAM+RGB pipeline). `CLKDIV` resets on `pll_lock` before `OSER10` releases synchronous `rst_pix`; `OSER10` shifts `D0` first (LSB-first TMDS) with `10'b00000_11111` 50%-duty clock.
5. **Post-Route FPGA Timing (`fpga/build/nextpnr.log`, `pnr_report.json`):** Zero nextpnr errors/warnings; `clk_sys` achieved **`71.21 MHz`** (target `63.00 MHz`, PASS) and `clk_pix` achieved **`50.45 MHz`** (target `25.20 MHz`, PASS).
6. **Unplugged OLED Behavior (`fpga/rtl/oled_ssd1306.v`):** Master I2C FSM releases SDA on bit 9 (`I2C_ACK`) without gating on slave ACK, so running with no OLED plugged in never locks up the FSM or SoC.
7. **Tang Nano 20K `J5`/`J6` Zero-Mirroring Top-Down Orientation (`pcb/mxfp4_carrier.kicad_pcb`):** Cross-checked against Tang Nano 20K `v3921` header pinout (component-side UP, USB-C Left, HDMI Right):
   - `J6` (top row, `Y = 11.12 mm`, Left→Right `1..20`): `1=+5V`, `2=GND`, `3=IO76 (/LED_DATA_3V3)`, `15=GND`, `16=+3V3`, `17=IO72 (/OLED_SCL)`, `18=IO71 (/OLED_SDA)`.
   - `J5` (bottom row, `Y = 31.44 mm`, `20.32 mm` pitch, Left→Right `1..20`): `1=IO73 (/ENC_A)`, `2=IO74 (/ENC_B)`, `3=IO75 (/ENC_SW_N)`, `8=IO27 (/BTN_MODE_N)`, `9=IO28 (/BTN_STEP_N)`, `19=+3V3`, `20=GND`.
   - Pins `71–76` are free header IOs on `v3921` (even if early-batch `C51 = 100 nF` is populated on Pin 75, it sits on slow manual pushbutton `ENC_SW_N` which already has `100 nF` debounce cap `C20` → `2 ms` RC, harmless); Pins `27–28` are conflict-free when no RGB LCD FPC is attached.
8. **PCB Electrical Connectivity, Clearances & Gerbers (`pcb/mxfp4_carrier.kicad_pcb`, `mxfp4_carrier_gerbers.zip`):** Full KiCad 10 S-expression parse + T-junction graph check confirms **0 disconnected nets** across all 69 footprints, 282 copper segments, and 71 vias; all 44 SMD GND pads connect to `B.Cu` GND plane (`8130.2 mm²`); minimum inter-net trace clearance is **`0.550 mm`** (JLCPCB min `0.15 mm`), minimum board-edge clearance is **`1.550 mm`** (min `0.30 mm`), 0 real acid traps; Gerber zip contains all 9 layers + plated/NPTH drills including `SW_ENC` oval mounting slots (`G85`) and `F_Mask`/`B_Mask`/`F_Paste` openings.
9. **Tactile Switch & Rotary Encoder Pin Pairing:** `SW_MODE`/`SW_STEP` use `SW_PUSH_6mm` (`pad 1` at `(0,0) & (6.5,0)` = signal; `pad 2` at `(0,4.5) & (6.5,4.5)` = GND), matching `TS-1102-5016` (`C111609`) internal 6.5 mm shorted pairs and 4.5 mm switched gap — neither button is shorted or open-wired. `SW_ENC` (`A=(0,0), C=(0,2.5)=GND, B=(0,5.0)`, `S1=(14.5,5.0)=GND, S2=(14.5,0)=/ENC_SW_N`, `MP` oval slots to GND) matches Alps `EC11E18244A5` (`C255515`) datasheet.
10. **Level Shifter `U2` (`SN74AHCT1G125DBVR`, `C7484`):** Verified pinout (`1=/OE->GND`, `2=A->/LED_DATA_3V3`, `3=GND`, `4=Y->R1(330Ω)->D1.4`, `5=VCC->+5V` + local `C17` 100 nF); AHCT TTL threshold `V_IH = 2.0 V` at `V_CC = 5 V` cleanly shifts 3.3 V FPGA logic to 5.0 V WS2812B DIN (`V_IH = 0.7 × 5 V = 3.5 V`).
11. **JLCPCB CPL Polarity Offsets (Except Mandatory Preview Verification):** `C_BULK` (`C7469977`, `+180°`), `U2` (`C7484`, `+270°`), `D1–D16` (`C2761795`, `0°` offset → `180°`), and `D17`/`D18` (`C2296`/`C2297`, `0°`, cathode pad 1 on Left) match standard JLCPCB feeder conventions (still visually verify all 4 in JLCPCB's 3D preview!). All non-`J_OLED` LCSC parts verified accurate.
12. **Tang Nano 20K Real Mated Z-Stack & Rear Port Lanes (`enclosure/build_enclosure.py`):** Properly accounted for the `2.54 mm` male header plastic insulator (`1.60 + 8.50 + 2.54 = 12.64 mm` Tang Nano PCB bottom; `13.84–14.24 mm` PCB top), clearing the `Z = 8.20 mm` left/right port saddle walls by `+4.44 mm` (100% clear for bulky USB-C & full-size HDMI boots and underside MicroSD/LCD FPC), with a component-free USB-C cable corridor on the carrier PCB.
13. **Alps `EC11E18244A5` Bushing, Rear `M3 × 8` Engagement, & STL Mesh Integrity:** Verified from Alps/DigiKey datasheet that `EC11E18244A5` has a **non-threaded** PCB-mount collar (clears `Ø8.4 mm` deck aperture cleanly). Rear `M3 × 8 mm` screws at `H1`/`H2` span the `6.10 mm` PCB+boss stack and engage `1.90 mm` (`~3.8` threads) into standard `2.4 mm` DIN 934 M3 hex nuts. All 7 committed `.stl`/`.3mf` files are watertight manifold meshes (`isSolid=true`, 0 non-manifolds, 0 self-intersections).

---

## Minimum Fix Checklist Before Ordering Hardware

1. **Before Ordering PCB/BOM (2 min fix — bare PCB copper is actually clean!):**
   - **Fix B1:** Replace `C2897387` with a verified `1×4` **vertical** `2.54 mm` `H=8.5 mm` female header in `bom.csv`, `build_carrier_pcb.py`, and `BUILD_AND_ORDER.md`. (Note: the bare PCB copper/Gerbers do **not** have a blocking copper error — you *could* order the bare PCB + SMT PCBA after checking JLCPCB's 3D preview and fixing `C2897387` on your THT order, though adding OLED pin-swap solder jumpers or a 500 mA USB polyfuse would be a nice Rev 1.2 improvement.)
2. **Before 3D Printing Enclosure (Must fix before printing!):**
   - **Fix B5:** Thicken `base_tray` front M3 standoff pedestals (`H3`/`H4`) to `>= Ø9.2 mm` around the `Ø6.4 mm` counterbore & `br1` bridge slot so there are zero through-holes and `>= 1.4 mm` wall thickness.
   - **Fix H8, H9, H10:** Add `+1.0–1.5 mm` ceiling relief above OLED glass/header solder tails, deepen button guide sleeves to `>= 6 mm`, deepen `top_shell` M3 pilot bore by `+2 mm`, and add rear seam retention clips/dovetail + deeper diffuser/baffle register rim.
3. **Before Flashing Tang Nano 20K (Software/Bitstream only — zero hardware cost!):**
   - **Fix B2, B3, B4:** Widen `ws_cyc_cnt` to 15 bits & update WS2812B-V5 timings (`RES > 280 µs`, `T0H ≈ 302 ns`, `T1H ≈ 698 ns`, `TBIT ≈ 1302 ns`); fix `ui_ctrl.v` WS2812B off-by-one shift bug; fix `oled_ssd1306.v` unsigned MLP sparkline threshold.
   - **Fix H1, H2, H3, H4, H5, H6:** Switch OLED I2C to explicit `TBUF` tristate + add `100 ms` power-up wait; bump `rPLL` `ODIV_SEL` from `4` to `8` (`1008 MHz` VCO, `DYN_DA_EN="false"`); fix EC11E 2-edges/detent divider; add UART payload timeout & fix `BUILD_AND_ORDER.md` `--mode sobel`; add VSYNC bank-swap backpressure and synchronizers on `rst_btn`/`pll_lock`.

---

## 5. Rev 1.2 Resolution Table & Final Signoff

**Signoff Date:** 2026-12-27  
**Final Verdict:** **GO — Ready for Rev 1.2 PCB Fabrication (with updated `bom.csv`), 3D Printing (`enclosure/export/*.3mf`), and Tang Nano 20K Flashing (`fpga/build/mxfp4_tang20k.fs`).**

### 5.1 Blocker Resolutions (`B1–B5`: 5 / 5 CLOSED)

| ID | Domain | Status | Root Fix Applied | Independent Verification Proof |
| :--- | :--- | :---: | :--- | :--- |
| **B1** | PCB BOM | **CLOSED** | Replaced erroneous `1×5` right-angle `C2897387` (`J_OLED`) with verified in-stock LCSC **`C2905415`** (Kinghelm `KH-2.54FH-1X4P-H8.5`, `1×4` `2.54 mm` vertical `H=8.5 mm` female socket, matching `J5`/`J6` family `C2905423`) in `pcb/export/bom.csv`, `pcb/build_carrier_pcb.py`, and `docs/BUILD_AND_ORDER.md`. Frozen Rev 1.1 copper/Gerbers untouched. | Confirmed active/in-stock LCSC part spec (`1×4`, `2.54 mm`, vertical, `8.5 mm` height); `git diff` confirms zero copper/Gerber changes. |
| **B2** | FPGA RTL | **CLOSED** | Widened `ws_cyc_cnt` from 13 to **15 bits** in `fpga/rtl/ui_ctrl.v`; tuned timings @ `63.0 MHz` to `WS_T0H=20` (`317.5 ns`, spec `220–380 ns`), `WS_T1H=40` (`634.9 ns`, spec `580–1000 ns`), `WS_TBIT=80` (`1269.8 ns` → `T0L=952.4 ns`, `T1L=634.9 ns`, both inside `580–1000 ns`), `WS_TRESET=19000` (`301.6 µs > 280 µs`). | `cocotb` regression (`ui_ws2812` in `fpga/sim/test_fpga.py`) measures exact bit pulse widths and asserts `>= 19000` cycle (`> 300 µs`) reset gap before frame start — **PASS**. |
| **B3** | FPGA RTL | **CLOSED** | Fixed off-by-one shift-register pre-load in `fpga/rtl/ui_ctrl.v` via lookahead index `lookup_led_idx = ws_in_reset ? 4'd0 : (ws_led_idx + 4'd1)`, mapping `PE00..PE33` 1:1 to `D1..D16`. | Expanded `ui_ws2812` cocotb test decodes all **16 LEDs (384 bits)** end-to-end with unique per-PE activities and asserts exact 1:1 `PE00..PE33` → `D1..D16` mapping — **PASS**. |
| **B4** | FPGA RTL | **CLOSED** | Fixed unsigned MLP sparkline bit-slice in `fpga/rtl/oled_ssd1306.v` to `bar_thresh_c = (bar_raw_c == 8'd0) ? 3'd7 : (3'd7 - bar_raw_c[7:5])` so high-confidence scores (`128..252`) map to full 8-px bars. | `oled_i2c` cocotb regression asserts Page 7 winning Digit 3 bar is strictly taller than losing digits; visually verified full 8-px Digit 3 bar in refreshed `fpga/sim/oled_preview.png` — **PASS**. |
| **B5** | Enclosure CAD | **CLOSED** | Reinforced `base_tray` front M3 pedestals (`H3`/`H4`) to **`Ø 10.20 mm`** (`R = 5.10 mm` up to `Z_bed = 4.50 mm`, 45° taper to `Ø 6.20 mm` PCB seat) and rear `H1`/`H2` pedestals to `Ø 8.80 mm` in `enclosure/build_enclosure.py`; regenerated all STLs/3MFs/STEPs. | Direct binary STL slicing of `enclosure/export/base_tray.stl` at both `H3` & `H4` measures **`1.894 mm`** radial wall around `cbore`, **`1.470 mm`** radial wall even at `br1` bridge corners, and **`36/36` unbroken 10° angular bins** across every Z slice (zero holes). |

### 5.2 High-Risk Resolutions (`H1–H10`: 9 / 9 Actionable CLOSED; `H7` Mitigated per Frozen-PCB Guardrail)

| ID | Domain | Status | Root Fix Applied | Independent Verification Proof |
| :--- | :--- | :---: | :--- | :--- |
| **H1** | FPGA / Apicula | **CLOSED** | Replaced `OBUF` + `OPEN_DRAIN=ON` with explicit Gowin **`TBUF`** primitives (`I = 1'b0`, `OEN = ~oled_scl_oe / ~oled_sda_oe`) in `fpga/rtl/top_tang20k.v` (synth) and dropped `OPEN_DRAIN=ON` from `fpga/build/tangnano20k.cst`. | Verified directly in `fpga/build/mxfp4_tang20k.pnr.json`: `gen_oled_tbuf.u_oled_scl_tbuf` (`X39Y0/IOBB`) and `u_oled_sda_tbuf` (`X43Y0/IOBA`) packed as true **`TBUF`** cells with zero `OPEN_DRAIN` attributes. |
| **H2** | FPGA RTL | **CLOSED** | Added `ST_PWRUP_WAIT` (`PWRUP_WAIT = 6,300,000` cycles ≈ `100 ms` @ `63 MHz`, parameterizable for fast sim) before I2C init plus periodic flicker-free hot-plug recovery (`REINIT_FRAMES = 32`, sending `0xA4` instead of `0xAE` during refresh so display never blinks) in `fpga/rtl/oled_ssd1306.v`. | `oled_i2c` cocotb regression verifies delayed power-up wait before first I2C START, full cold-boot init (`0xAE .. 0x8D 0x14 .. 0xAF`), and flicker-free re-init pass — **PASS**. |
| **H3** | FPGA / HDMI | **CLOSED** | Bumped `rPLL` `ODIV_SEL` from `4` to **`8`** (`VCO = 1008.0 MHz`, dead-center in GW2AR-18 `C8/I7` `500–1250 MHz` spec; identical `126 MHz` `CLKOUT` / `63 MHz` `CLKOUTD`) in `fpga/rtl/top_tang20k.v`. Empirically tested `ELVDS_OBUF` + `LVCMOS33D` vs `TLVDS_OBUF` + `LVDS25` on Bank 5 pins `33–40` in Apicula (`gowin_pack.py:1980` explicitly rejects `ELVDS_OBUF` with `"cannot be placed - location is a True LVDS pin"`), confirming `TLVDS_OBUF` + `LVDS25` is mandatory on Tang Nano 20K's direct-wired True-LVDS pins; synced `hdmi_dvi_tx.v:7` comment. | Verified `ODIV_SEL=8` (`1008 MHz` VCO) in `mxfp4_tang20k.pnr.json`; `gowin_pack` empirical test logged; post-route STA **PASS** (`clk_pix = 50.49 MHz` vs `25.20 MHz`, `clk_sys = 72.99 MHz` vs `63.00 MHz`, min slack `+2.172 ns`). |
| **H4** | FPGA RTL | **CLOSED** | Added 2-FF synchronizers on `rst_btn` and `pll_lock` (both `clk_sys` & `clk_pix`), 2-phase req/ack toggle-handshake telemetry snapshot CDC (`snap_*` → `pix_*`) in `top_tang20k.v`, and VSYNC-aligned ping-pong bank backpressure (`ST_WAIT_VSYNC` + `disp_bank_ack_i` / `vid_bank_latched`) in `tensor_engine.v` & `top_tang20k.v` (MLP mode wakes immediately without stalling). | `soc_hdmi` cocotb regression verifies `ST_WAIT_VSYNC` prevents mid-scanout bank overwrite until HDMI VSYNC latches the new bank; refreshed `fpga/sim/hdmi_preview.png` renders cleanly — **PASS**. |
| **H5** | FPGA RTL | **CLOSED** | Added signed 2-edge/detent quadrature divider with bounce cancellation in `fpga/rtl/ui_ctrl.v` for Alps `EC11E18244A5` (2 Gray transitions per physical detent click). | `ui_ws2812` cocotb regression asserts 1 physical detent (2 Gray steps) advances `mode_o` by exactly `+1` and 1-edge contact bounce produces `0` step — **PASS**. |
| **H6** | FPGA RTL / Host CLI | **CLOSED** | Added `RX_TIMEOUT_CYC = 24'd6300000` (`~100 ms`) inter-byte payload watchdog to `fpga/rtl/uart_bridge.v` resetting `p_state -> P_SYNC0` on truncated frames; updated `fpga/host/streamer.py` (`parse_mode_arg`) to accept both names and `0..4`, and fixed `docs/BUILD_AND_ORDER.md` CLI examples (`--mode sobel`). | New `uart_wd` cocotb regression drops bytes mid-`P_FRAME`, waits for watchdog expiry, transmits a fresh valid command, and asserts clean `0xAC` ACK recovery — **PASS**; verified `streamer.py --mock --mode 0` and `--mode sobel` exit 0. |
| **H7** | PCB / Safety | **MITIGATED (Doc)** | Per frozen Rev 1.1 PCB guardrail, no copper polyfuse/jumper changes were made; added prominent **`>= 1.5 A` USB-C port/hub** requirement and **verify `GND-VCC-SCL-SDA` pin order before plugging in `MOD_OLED`** warnings to `docs/BUILD_AND_ORDER.md`, and eliminated the B2 WS2812B full-white latch-up fault vector. | Verified clear callouts in `docs/BUILD_AND_ORDER.md` and confirmed Rev 1.1 Gerbers untouched. |
| **H8** | Enclosure Stack-Up | **CLOSED** | Raised `Z_DIFFUSER_TOP` (`16.20 → 17.60 mm`) & `Z_DECK_TOP` (`18.40 → 19.80 mm`, `+1.40 mm`), and expanded `ref_oled_ssd1306` in `enclosure/build_enclosure.py` to model `0.80 mm` foam adhesive + `1.45 mm` glass (`Z = 16.49 mm`) + `4× 2.20 mm` top-side header pin solder tails (`Z = 16.44 mm`). | OpenCASCADE B-Rep audit (`fitment_audit.json`) confirms **0 collisions** across all 7 parts + 58 PCB solids + realistic OLED (`+0.70 mm` min 3D / **`+1.11 mm`** Z clearance over foam+glass & **`+1.16 mm`** over solder tails), visually confirmed in refreshed `render_section_xz.png` & `render_section_yz.png`. |
| **H9** | Enclosure Assembly | **CLOSED** | Added zero-support `45°` rear snap-catch detent ridges on `base_tray` (`Y = -48..-36 mm`) + mating V-grooves in `top_shell`; redesigned `led_diffuser` as a flat-face-down printable fitted cap (`1.20 mm` downward skirt wrapping `led_baffle` right-side-up) + deepened `top_shell` register shroud to `2.40 mm`; updated `ENCLOSURE_NOTES.md` right-side-up assembly guide. | Watertight STL/3MF audit (`is_solid_watertight: true` on all 7 parts); `0` collisions (`base_tray <-> top_shell = 0.106 mm`); fitted diffuser skirt visibly confirmed in `render_section_xz.png`. |
| **H10** | Enclosure Controls | **CLOSED** | Added **`6.80 mm`** continuous twin button guide chimneys (`Z = 13.00..19.80 mm`, `0.25 mm/side` clearance) in `top_shell` (cutting max tilt `15.3° → 4.21°`, stem swing `±2.51 → ±0.44 mm`); deepened `H3`/`H4` blind M3 pilot bores to `Z_asm = 15.60 mm`. | Direct binary STL verification on `top_shell.stl` confirms **`6.80 mm`** guide length (`4.21°` tilt) and **`+3.30 mm`** `M3 × 16 mm` bottoming clearance (`15.60 mm` bore vs `12.30 mm` screw tip), visibly confirmed in `render_section_yz.png`. |

### 5.3 Polish Items (`M1–M8`)

| ID | Status | Disposition |
| :--- | :---: | :--- |
| **M1–M3** | **DEFERRED (ASIC v2)** | Intentionally untouched per guardrail keeping Tiny Tapeout ASIC (`src/`, `info.yaml`, `test/`, `.github/workflows/`) 100% frozen so TT CI (`test`, `docs`, `gds`) remains unchanged and green. |
| **M4** | **CLOSED** | Set `rPLL` `.DYN_DA_EN("false")` in `fpga/rtl/top_tang20k.v` (verified `"false"` in `mxfp4_tang20k.pnr.json`). |
| **M5** | **DEFERRED (PCB Rev 1.2+)** | Intentionally untouched per frozen Rev 1.1 PCB copper/Gerber guardrail (`B.Cu` minor `7.6 mm²` island is benign at `<= 800 kHz`). |
| **M6** | **CLOSED** | Updated `oled_ssd1306.v` Mode 3 label & `docs/BUILD_AND_ORDER.md` to `"GAUSS BLUR"`, fixed stale `M2 × 8 mm` → `M2 × 10–11 mm` in `pcb/PCB_SPEC.md`, fixed `92 × 86 mm` → `98 × 94 mm` in `pcb/build_carrier_pcb.py`, and labeled `MOD_OLED` row `DNP / Socketed` with explicit JLCPCB BOM uncheck guidance. |
| **M7** | **CLOSED** | Raised `rotary_knob` skirt to `Z = 22.40 mm` (**`+2.60 mm`** above `Z_DECK_TOP = 19.80 mm` → **`+1.10 mm` margin remaining at full `1.50 mm` push-click**), added positive shaft-tip depth stop (`Z = 28.15 mm`), and tightened FDM D-bore (`Ø 6.16 mm` / `4.64 mm` flat + 3 axial micro-crush grip ribs). |
| **M8** | **CLOSED** | Reduced OLED I2C clock to **`175 kHz`** (`I2C_QUARTER_DIV = 90` @ `63 MHz`) in `fpga/rtl/oled_ssd1306.v` for generous `4.7 kΩ` bus rise-time margin (`oled_i2c` regression PASS). |

### 5.4 Summary of Rev 1.2 Build & Regression Artifacts Verified
- **FPGA Cocotb Regressions (`fpga/sim/run_fpga_sim.py`):** **5 / 5 suites PASS** (`sys4x4`, `ui_ws2812`, `uart_wd`, `oled_i2c`, `soc_hdmi`), with visually verified `fpga/sim/oled_preview.png` and `fpga/sim/hdmi_preview.png`.
- **FPGA Bitstream (`fpga/build/mxfp4_tang20k.fs`, `7093.4 KB`):** Clean `yosys` → `nextpnr-himbaechel` → `gowin_pack` build; **positive timing slack on all domains** (`clk_pix`: `50.49 MHz / 25.20 MHz`, `clk_sys`: `72.99 MHz / 63.00 MHz`, worst-case slack `+2.172 ns`; `LUT4`: `10,000/20,736 [48%]`, `DFF`: `2,407/15,552 [15%]`, `BSRAM`: `9/46 [19%]`, `MULT9X9`: `16/96 [16%]`).
- **Enclosure CAD & Print Kit (`enclosure/export/`):** All 7 `.3mf`/`.stl` meshes watertight (`is_solid_watertight: true`, `0` non-manifolds, `0` self-intersections), `0` OpenCASCADE collisions against 58 PCB solids + realistic OLED/cable envelopes, outer dimensions `105.0 × 101.0 × 26.8 mm` (`41.4 mm` with knob, `~76.7 cm³` / `~95 g` PLA), and all 5 studio/cutaway renders (`render_hero.png`, `render_rear_ports.png`, `render_exploded.png`, `render_section_xz.png`, `render_section_yz.png`) regenerated and visually inspected.
