# Mini MXFP4 Desktop Console Enclosure — Design & Printing Guide (`Rev 1.2`)

A 7-part, **zero-support** FDM-printable desktop instrument console engineered around the frozen Rev 1.1 Tang Nano 20K Carrier PCB ([`pcb/export/mxfp4_carrier.step`](../pcb/export/mxfp4_carrier.step)), hardened in **Rev 1.2** against real-world OLED foam-tape/solder-tail stack-up, FDM boss walls, button alignment, and snap-retention tolerances.

- **Outer Console Footprint:** `105.0 × 101.0 × 26.8 mm` (`41.4 mm` overall height including the rotary knob)
- **Total Filament Usage:** `~76.7 cm³` (`~95 g` PLA across all 7 parts — under `$2.50` in filament)
- **Automated OpenCASCADE B-Rep + Direct STL Verification:** **`0` solid-to-solid collisions** across all 7 enclosure parts, all `58` imported Rev 1.1 KiCad PCB solids, Tang Nano 20K, realistic 0.96" OLED (PCB + `0.80 mm` foam tape + `1.45 mm` glass + FPC ribbon + `4× 2.20 mm` top-side header pin solder tails + M2 standoffs), Alps `EC11E18244A5`, `TS-1102-5016` switches, and bulky USB-C & full-size HDMI cable overmold boots (full audit in [`export/fitment_audit.json`](export/fitment_audit.json)).

---

## 1. Form-Factor & Mechanical Architecture Rationale

### Why a "Split-Terrace Compute Bay" Console (Instead of a Tall Flat Box)
Enclosing a socketed Tang Nano 20K (`Z_HDMI = 20.5 mm`, HDMI plug boot `Z = 24 mm`) inside a single uniform flat-topped box forces the front control deck up to `~26 mm` — burying the 0.96" OLED at the bottom of a dark tunnel, swallowing the Alps `EC11E` shaft, and trapping the USB-C plug inside a deep `44 mm` canyon.

Instead, the enclosure splits cleanly along the natural `3.79 mm` corridor (`Y = -35.8 .. -33.6 mm`) between the Tang Nano's `J5` header and the OLED's top edge:
1. **Front Instrument Deck (`Y = -97.5 .. -33.6 mm`, `Z_top = 19.8 mm`):**
   - Places the `0.96"` OLED glass (including realistic `0.80 mm` foam adhesive + `1.45 mm` glass → `Z = 16.49 mm`, plus `4× 2.20 mm` top-side soldered header tails → `Z = 16.44 mm`) cleanly **`+1.11 mm` to `+1.16 mm`** below the interior ceiling (`Z = 17.60 mm`), framed by a crisp 45°-beveled viewing window (`23.0 × 12.6 mm` aligned to the exact `21.74 × 10.86 mm` active pixel matrix — zero contact with glass edges, solder joints, or bottom FPC ribbon).
   - Leaves **`8.3 mm`** of exposed `6 mm` D-shaft above the deck (`6.8 mm` when clicked down `1.50 mm`). The printable `Ø 17.5 × 12.0 mm` fluted knob floats **`+2.60 mm`** above the deck (**`+1.10 mm` clearance even at full push-click bottoming**), with an internal shaft-tip depth stop (`Z = 28.15 mm` vs `28.10 mm` shaft tip) and tightened `Ø 6.16 / 4.64 mm` D-bore + 3 axial micro-crush ribs for a zero-wobble FDM fit.
   - Uses a non-threaded **`Ø 8.4 mm` clearance aperture** around the `EC11E18244A5` (`Ø 7.0 mm` non-threaded bushing) — the PCB carries all encoder loads with zero rub or panel-nut hacks — framed by a **`0.80 mm`-wide × `0.40 mm`-deep engraved dial ring (`Ø 19.4–21.0 mm`)** so the entire inner face around the encoder bore prints 100% flat on the build plate with zero circular overhang.
   - Houses a **`13.25 mm`-deep matte-black 4×4 optical baffle grid** (`1.6 mm` opaque walls = 4 perimeters → zero cross-bleed) whose outer left/right rails rest directly on bare PCB strips while interior walls hover `+0.30 mm` above the `WS2812B-5050` lenses (`+0.65 mm` above `C1–C16`), capped right-side-up by a **fitted-cap `led_diffuser`** (`0.75 mm` frosted plate + `1.20 mm` downward perimeter skirt wrapping `led_baffle` and registering `2.40 mm` deep inside `top_shell` — zero upside-down juggling during assembly!).
   - Captures guided squircle `MODE` and `STEP` plungers inside **`6.80 mm`-long continuous guide chimneys** (`0.25 mm/side` clearance → max tilt **`4.2°`**, stem swing `< ±0.44 mm` vs `1.75 mm` switch actuator radius, zero binding) with `45°` self-supporting captive flanges and **`+0.40 mm` nominal resting clearance** above the `TS-1102-5016` (`6×6×5 mm ± 0.20 mm`) switch stems.
2. **Rear Showcased Compute Bay (`Y = -33.6 .. +3.5 mm`):**
   - Low `Z = 8.2 mm` left and right port saddle walls clear realistic bulky **USB-C (`+3.42 mm`)** and **full-size HDMI (`+2.69 mm`)** plug overmolds completely from side and top — even thick braided or right-angle plugs connect effortlessly.
   - A sculpted `45°`-ramped rear backstop spine (`Z = 14.5 mm`) protects the rear edge while keeping the **Tang Nano 20K**, its `S1`/`S2` buttons, 6 diagnostic LEDs, carrier `5V`/`3V3` LEDs, and `TP1–TP5` test pads visible and accessible.
   - **Positive Rear Seam Retention:** Twin `45°` zero-support snap-catch detent ridges along `base_tray`'s side rails (`Y = -48..-36 mm`) click cleanly into mating V-grooves inside `top_shell`, locking the rear console seam tight without needing extra screws.
3. **Zero-Support Flat Print Orientation & Structural Fastening (`Rev 1.2` Hardened):**
   - Printing `base_tray` **bottom-down** (with 2-layer sequential straight bridges over all 4 underside M3 nut-traps / counterbores) and `top_shell` **cosmetic-face-down** yields a glass-smooth build-plate finish on the front deck with **zero supports anywhere in the kit**.
   - **Reinforced `base_tray` Bosses:** Front M3 standoff pedestals (`H3`, `H4`) are reinforced to **`Ø 10.2 mm`** (`>= 1.89 mm` solid radial wall around the `Ø 6.4 mm` M3 socket counterbore and `>= 1.47 mm` unbroken radial wall even at the sequential bridge corners — verified `36/36` unbroken angular bins via direct binary STL slicing!), tapering cleanly at `45°` to `Ø 6.2 mm` at the PCB seat. Rear pedestals (`H1`, `H2`) are reinforced to `Ø 8.8 mm`.
   - **Deep `top_shell` M3 Bosses (`H3`, `H4`):** Flare at `45°` from a `Ø 6.0 mm` PCB keepout foot to a beefy **`Ø 7.6 mm` barrel** (`2.38 mm` radial wall = **6 perimeters** around the `Ø 2.85 mm` self-tapping pilot, deepened to `Z_asm = 15.60 mm` giving **`+3.30 mm` bottoming clearance** for `M3 × 16 mm` screws; optionally drill/ream to `Ø 4.0 mm` for `M3 × 5 mm` brass heat-set inserts with `1.80 mm` wall remaining).

---

## 2. Print-Ready Files & Recommended FDM Settings

Every `.stl` and `.3mf` file in [`enclosure/export/`](export/) is **already oriented flat on the build plate (`Z = 0`)**, verified watertight (`isSolid = true`, zero non-manifolds, zero self-intersections).

**Universal Slicer Baseline:** `0.4 mm` brass/hardened nozzle · **`0.20 mm` layer height** (use `0.15 mm` on `led_diffuser` or `rotary_knob` for extra crispness) · **3 walls / perimeters** (`4` walls on `led_baffle` so every `1.6 mm` separator is 100% solid opaque) · **20% Gyroid infill** · **Supports: OFF (None)**.

| Part File (`.3mf` / `.stl`) | Print Bed Footprint (`mm`) | Orientation (Pre-Applied) | Recommended Filament & Finish | Print Notes |
| :--- | :---: | :--- | :--- | :--- |
| **`base_tray`** | `105.0 × 101.0 × 21.5` | Bottom-down | Matte Charcoal / Black PLA or PETG | 4× underside silicone-foot pockets, reinforced `Ø 10.2 mm` front M3 pedestals, sequential-bridged wells & `45°` snap ridges print cleanly with zero supports. |
| **`top_shell`** | `105.0 × 63.9 × 18.15` | **Cosmetic face-down** | Matte Graphite / Dark Gray PLA or PETG | Textured PEI sheet gives a subtle bead-blasted instrument finish; `6.8 mm` button chimneys, recessed legends (`MXFP4`, `MODE`, `STEP`, `W v`, `A >`), and dial ring print razor-sharp. |
| **`led_baffle`** | `41.6 × 41.6 × 15.1` | **Top-down** (legs up) | **Opaque Matte Black PLA** | **Must be opaque black** (avoid translucent filaments) so neighboring PE cells have zero light cross-bleed. |
| **`led_diffuser`** | `43.2 × 43.2 × 1.95` | **Flat face-down** (skirt up) | **Natural / Matte White PLA** | Fitted-cap diffuser (`0.75 mm` window + `1.20 mm` perimeter skirt). Print at `0.15 mm` layer height (`100%` concentric/rectilinear, zero gaps) for silky uniform glow! |
| **`btn_mode_cap`** | `8.6 × 8.6 × 14.4` | Cap face-down | **Signal Orange / Terracotta PLA** | Prints with zero supports (`45°` flange chamfer). Add a tiny `3 mm` brim if your bed adhesion is light. |
| **`btn_step_cap`** | `8.6 × 8.6 × 14.4` | Cap face-down | **Cool Slate / Light Gray PLA** | Identical geometry to `btn_mode_cap` in contrasting accent color. |
| **`rotary_knob`** *(optional)* | `17.5 × 17.5 × 12.0` | Top face-down | Dark Metallic / Charcoal PLA (or swap for an `18 mm` Ø `6 mm` D-shaft aluminum knob) | `0.16 mm` layer height recommended for crisp 24-flute grip, internal shaft stop, & snug `6.16 / 4.64 mm` D-bore with grip ribs. |

> **CAD Source & Full Assembly:** Open [`export/mxfp4_console_assembly.step`](export/mxfp4_console_assembly.step) (enclosure + real Rev 1.1 PCB + Tang Nano 20K + realistic OLED + EC11E) or [`export/mxfp4_enclosure_parts.step`](export/mxfp4_enclosure_parts.step) in Fusion, FreeCAD, SolidWorks, or Onshape, or regenerate everything parametrically via [`build_enclosure.py`](build_enclosure.py).

---

## 3. Fastener & Hardware Kit

No brass heat-set inserts or special tooling required — just an ordinary `2.5 mm` hex key:

| Hardware Item | Qty | Where Used |
| :--- | :---: | :--- |
| **`M3 × 8 mm` Socket-Head Cap Screws** (black oxide looks best) | **2** | Rear PCB lockdown (`H1`, `H2`) from top into underside hex nut traps in `base_tray` |
| **`M3` Standard Hex Nuts** (`5.5 mm` across flats) | **2** | Press into the two hexagonal nut traps on the underside of `base_tray` (`H1`, `H2`) |
| **`M3 × 16 mm` Socket-Head Cap Screws** | **2** | Bottom-entry through `base_tray` (`H3`, `H4`) → Carrier PCB → self-taps into deep reinforced `Ø 7.6 mm` bosses (`Ø 2.85 mm` pilot, **`+3.30 mm`** bottoming clearance) inside `top_shell` *(optionally drill to `Ø 4.0 mm` for `M3 × 5 mm` brass heat-set inserts)* |
| **`M2 × 10–11 mm` Nylon Standoffs + M2 × 4 mm Nylon Screws** | **2** | Supports the bottom two OLED mounting holes (`H5`, `H6`) to match the `8.5 mm` socket + `2.5 mm` header height |
| **`Ø 8 mm × 2 mm` Adhesive Silicone Bumpon Feet** *(optional)* | **4** | Drop cleanly into the 4 recessed `Ø 8.6 × 0.8 mm` underside foot pockets on `base_tray` |

---

## 4. 5-Minute Right-Side-Up Assembly Sequence (Zero Gravity Juggling)

1. **Prep Base Tray:** Press the `2× M3` hex nuts into the rear underside pockets (`H1`, `H2`) of `base_tray`, and stick the `4× 8 mm` rubber feet into the corner dimples.
2. **Mount Carrier PCB:** Drop the assembled Rev 1.1 Carrier PCB (with `EC11E`, `SW_MODE`/`SW_STEP`, headers, Tang Nano 20K, and 0.96" OLED + M2 nylon standoffs installed) onto the 4 corner standoffs inside `base_tray`. Tighten the `2× M3 × 8 mm` rear screws (`H1`, `H2`) gently snug.
3. **Seat Optical Stack Right-Side-Up:** Place the matte-black `led_baffle` straight over `D1–D16` (its left and right outer feet sit flat on the bare PCB strips), then drop the fitted-cap `led_diffuser` **directly on top of `led_baffle`** — its `1.20 mm` downward perimeter skirt self-centers and stays locked right-side-up on the baffle!
4. **Load Guided Tactile Caps & Snap-Close Top Shell:** Drop `btn_mode_cap` (orange) and `btn_step_cap` (slate) into the `6.8 mm` guide chimneys inside `top_shell` (a tiny strip of painter's tape across the top of the two caps holds them flush during closing if desired). Lower `top_shell` straight down over the `EC11E` shaft and fitted `led_diffuser` until the rear `45°` snap-catch detents click gently home into `base_tray`. Confirm both buttons click crisply, then tighten the `2× M3 × 16 mm` front screws from underneath (`H3`, `H4`).
5. **Install Rotary Knob:** Align the flat on `rotary_knob` (or an off-the-shelf `16–18 mm` `6 mm` D-shaft aluminum knob) with the `EC11E` shaft and press straight down until it seats gently against the internal shaft-tip stop — the knob skirt automatically floats **`2.60 mm`** above the deck (`+1.10 mm` clear at full `1.50 mm` push-click)!

---

## 5. Verified Key Clearances (OpenCASCADE B-Rep + Direct STL Audit)

| Interface Checked | Exact Verified Clearance (`mm`) | Design Intent |
| :--- | :---: | :--- |
| `base_tray` ↔ `ref_usbc_plug_boot` | **`3.42 mm`** | Bulky USB-C cable overmold glides straight in |
| `base_tray` ↔ `ref_hdmi_plug_boot` | **`2.69 mm`** | Bulky full-size HDMI 2.1 plug clears saddle & rear spine |
| `top_shell` ↔ `ref_hdmi_plug_boot` | **`2.54 mm`** | Clean side clearance past front console bulkhead |
| `top_shell` ↔ `ref_tang_nano_20k` | **`0.89 mm`** | Bulkhead clears `J5` header & Tang Nano PCB |
| `top_shell` ↔ `ref_oled_ssd1306` *(3D min / ceiling Z)* | **`0.70 mm` / `+1.11 mm`** | Clears `0.80 mm` foam tape + `1.45 mm` OLED glass (`+1.11 mm` Z) and `4× 2.20 mm` top-side header pin solder tails (`+1.16 mm` Z)! |
| `top_shell` ↔ `ref_ec11e_encoder` | **`1.20 mm`** | Non-threaded `Ø 7.0 mm` bushing clears `Ø 8.4 mm` aperture |
| `btn_mode/step_cap` ↔ `TS-1102-5016` stem | **`0.40 mm`** | Absorbs `±0.20 mm` switch + `0.20 mm` FDM Z tolerance with zero preload; `6.80 mm` chimney limits tilt to `4.2°` |
| `top_shell` ↔ `rotary_knob` skirt | **`2.60 mm`** | **`+1.10 mm`** margin remaining even at full `1.50 mm` push-click bottoming |
| `base_tray` `H3`/`H4` boss radial wall *(STL slice)* | **`>= 1.47 mm`** | `1.894 mm` around `cbore`, `1.470 mm` at `br1` corners (`36/36` unbroken angular bins, zero blowout) |
| `top_shell` `H3`/`H4` M3×16 blind-bore margin *(STL)* | **`+3.30 mm`** | Pilot terminates at `Z = 15.60 mm` vs `12.30 mm` screw tip — zero bottoming risk |
| `base_tray` ↔ `top_shell` rabbet & rear snap seam | **`0.106 mm`** | Crisp interlocking seam with `45°` snap-catch rear retention |
| All 7 enclosure parts ↔ `58` real PCB STEP solids | **`0` collisions** | Verified via exact B-Rep boolean `common()` |
