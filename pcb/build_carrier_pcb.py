"""
build_carrier_pcb.py — Parametric KiCad 10 Carrier PCB Generator for Mini MXFP4 Tensor SoC

Generates:
  - pcb/mxfp4_carrier.kicad_pro  (JLCPCB 2-layer design rules & net classes)
  - pcb/mxfp4_carrier.kicad_sch  (Orthogonal-wired schematic, 0 ERC errors, PWR_FLAGs, no_connects)
  - pcb/mxfp4_carrier.kicad_pcb  (98.0 x 94.0 mm 2-layer routed PCB using official KiCad 10 footprints + 3D models)
  - pcb/export/bom.csv           (JLCPCB BOM with verified LCSC part numbers & cost estimate)
  - pcb/export/cpl.csv           (JLCPCB Pick-and-Place CPL for Top-only SMT components)

Mechanical & Electrical Guarantees:
  - Exact Sipeed Tang Nano 20K v3921 socket geometry (20.32 mm row pitch, 2.54 mm pin pitch, 54.04 x 22.55 mm)
  - Verified top-down orientation (component-side UP, USB-C Left, HDMI flush Right):
      J6 (top row, Y=11.12 mm): Pin 1=+5V, Pin 2=GND, Pin 3=IO76(LED), Pin 15=GND, Pin 16=+3V3, Pin 17=IO72(SCL), Pin 18=IO71(SDA)
      J5 (bot row, Y=31.44 mm): Pin 1=IO73(ENC_A), Pin 2=IO74(ENC_B), Pin 3=IO75(ENC_SW), Pin 8=IO27(MODE), Pin 9=IO28(STEP), Pin 19=+3V3, Pin 20=GND
  - 4x4 WS2812B-5050 matrix wired strictly row-major (D1..D16 = PE00..PE33) matching fpga/rtl/ui_ctrl.v
  - SN74AHCT1G125DBVR (SOT-23-5) 3.3V -> 5V level shifter with /OE (Pin 1) tied cleanly to GND
  - J_OLED unmistakably silkscreened GND / 3V3 / SCL / SDA with 4.7k I2C pull-ups
  - Zero tall components in USB-C or HDMI plug corridors; 4x M3 mounting holes clear of connectors & pads
"""

from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import re
import uuid

ROOT = Path(__file__).resolve().parent.parent
PCB_DIR = ROOT / "pcb"
EXPORT_DIR = PCB_DIR / "export"

KICAD_SHARE = Path(r"C:\Users\alfb0\AppData\Local\Programs\KiCad\10.0\share\kicad")
SYM_DIR = KICAD_SHARE / "symbols"
FP_DIR = KICAD_SHARE / "footprints"

BOARD_W = 98.0
BOARD_H = 94.0
CORNER_R = 2.0

# Verified JLCPCB/LCSC pick-and-place feeder rotation offsets (KiCad CCW -> JLCPCB CCW):
#   - CP_Elec_6.3x5.4 (C7469977): +180 deg (KiCad Pad 1 (+) Left vs JLCPCB cathode (-) Left)
#   - SOT-23-5 (C7484, SN74AHCT1G125DBVR): +270 deg (-90 deg; EasyEDA horizontal 3-bot/2-top -> KiCad vertical 3-left/2-right)
#   - LED_WS2812B_PLCC4_5.0x5.0mm_P3.2mm (C2761795): 0 deg (current JLCPCB stock matches Worldsemi top-view Pin-1 TL / Pin-3 chamfer BR)
#   - LED_0805_2012Metric (C2296/C2297): 0 deg (Cathode Left matches standard JLCPCB 0805 LED reel)
JLCPCB_ROT_OFFSET: dict[str, float] = {
    "CP_Elec_6.3x5.4": 180.0,
    "SOT-23-5": 270.0,
    "LED_WS2812B_PLCC4_5.0x5.0mm_P3.2mm": 0.0,
    "LED_0805_2012Metric": 0.0,
}

# Deterministic UUID generator so git diffs stay reproducible
_UUID_SEQ = 0


def uid(tag: str = "") -> str:
    global _UUID_SEQ
    _UUID_SEQ += 1
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f"mxfp4-carrier-v1:{_UUID_SEQ}:{tag}"))


def r4(v: float) -> str:
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return "0" if s == "-0" else s


# =============================================================================
# 1. Official KiCad 10 Symbol & Footprint Loaders
# =============================================================================
def _extract_sexpr(text: str, start_idx: int) -> str:
    depth = 0
    in_str = False
    esc = False
    for i in range(start_idx, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return text[start_idx : i + 1]
    raise RuntimeError("Unclosed S-expression")


def load_kicad_symbol(lib_name: str, sym_name: str, alias_name: str | None = None) -> str:
    """Extract an official KiCad 10 symbol block ready for embedding in (lib_symbols ...)."""
    txt = (SYM_DIR / f"{lib_name}.kicad_sym").read_text(encoding="utf-8")
    needle = f'(symbol "{sym_name}"'
    idx = txt.find(needle)
    if idx < 0:
        raise KeyError(f"Symbol {lib_name}:{sym_name} not found")
    block = _extract_sexpr(txt, idx)

    # Resolve (extends "ParentSym") by cloning parent geometry under sym_name
    ext = re.search(r'\(extends\s+"([^"]+)"\)', block)
    if ext:
        parent_name = ext.group(1)
        p_idx = txt.find(f'(symbol "{parent_name}"')
        p_block = _extract_sexpr(txt, p_idx)
        # Rename parent symbol & subsymbols to sym_name
        p_block = p_block.replace(f'(symbol "{parent_name}"', f'(symbol "{sym_name}"', 1)
        p_block = p_block.replace(f'(symbol "{parent_name}_', f'(symbol "{sym_name}_')
        block = p_block

    full_id = f"{lib_name}:{alias_name or sym_name}"
    block = block.replace(f'(symbol "{sym_name}"', f'(symbol "{full_id}"', 1)
    # Strip (exclude_from_sim no) if needed? KiCad 10 accepts everything from its own library natively!
    return block


def load_kicad_footprint(
    lib_fp: str,
    ref: str,
    val: str,
    x: float,
    y: float,
    rot: float,
    pad_nets: dict[str, tuple[int, str]],
    ref_offset: tuple[float, float, float] | None = None,
    hide_ref: bool = False,
    hide_val: bool = True,
    sheet_path: str = "",
    lcsc: str = "",
    mpn: str = "",
) -> str:
    """Load an official KiCad 10 .kicad_mod and instantiate it at (x, y, rot) with assigned pad nets."""
    lib_name, fp_name = lib_fp.split(":")
    mod_path = FP_DIR / f"{lib_name}.pretty" / f"{fp_name}.kicad_mod"
    raw = mod_path.read_text(encoding="utf-8")

    # Replace top header (footprint "NAME" -> (footprint "LIB:NAME" + (at x y rot) + (uuid ...))
    raw = raw.replace(f'(footprint "{fp_name}"', f'(footprint "{lib_fp}"', 1)
    # Remove file-only header fields (version, generator, generator_version) inside embedded footprint
    raw = re.sub(r'\n\t\(version\s+\d+\)', "", raw, count=1)
    raw = re.sub(r'\n\t\(generator\s+"[^"]+"\)', "", raw, count=1)
    raw = re.sub(r'\n\t\(generator_version\s+"[^"]+"\)', "", raw, count=1)

    # Insert (uuid ...) and (at x y rot) right after (layer "F.Cu")
    at_str = f"(at {r4(x)} {r4(y)} {r4(rot)})" if rot != 0 else f"(at {r4(x)} {r4(y)})"
    path_block = f'\n\t(path "/{sheet_path}")' if sheet_path else ""
    extra_props = ""
    if lcsc:
        extra_props += (
            f'\n\t(property "LCSC" "{lcsc}" (at 0 0 0) (layer "F.Fab") (hide yes)'
            f' (effects (font (size 1 1) (thickness 0.15))))'
        )
    if mpn:
        extra_props += (
            f'\n\t(property "MPN" "{mpn}" (at 0 0 0) (layer "F.Fab") (hide yes)'
            f' (effects (font (size 1 1) (thickness 0.15))))'
        )

    raw = raw.replace(
        '(layer "F.Cu")',
        f'(layer "F.Cu")\n\t(uuid "{uid(ref)}")\n\t{at_str}{path_block}{extra_props}',
        1,
    )

    # Update Reference property
    def _patch_prop(src: str, prop_name: str, new_val: str, hide: bool, custom_at=None) -> str:
        needle = f'(property "{prop_name}"'
        idx = src.find(needle)
        if idx < 0:
            return src
        blk = _extract_sexpr(src, idx)
        # Replace value string
        new_blk = re.sub(rf'\(property "{prop_name}" "[^"]*"', f'(property "{prop_name}" "{new_val}"', blk, count=1)
        if custom_at is not None:
            rx, ry, rrot = custom_at
            new_blk = re.sub(r'\(at\s+[-\d.]+\s+[-\d.]+\s*[-\d.]*\)', f'(at {r4(rx)} {r4(ry)} {r4(rrot)})', new_blk, count=1)
        if hide:
            if "(hide yes)" not in new_blk:
                new_blk = new_blk.replace('(layer "', '(hide yes)\n\t\t(layer "', 1)
        else:
            new_blk = new_blk.replace("(hide yes)", "")
        # Refresh UUID if present
        new_blk = re.sub(r'\(uuid "[^"]+"\)', f'(uuid "{uid(ref + prop_name)}")', new_blk)
        return src[:idx] + new_blk + src[idx + len(blk) :]

    raw = _patch_prop(raw, "Reference", ref, hide_ref, ref_offset)
    raw = _patch_prop(raw, "Value", val, hide_val, None)

    # Remove any fp_text user "1" on WS2812B that might crowd silkscreen? Keep clean or scale nicely!
    if fp_name == "LED_WS2812B_PLCC4_5.0x5.0mm_P3.2mm":
        # Remove tiny outer "1" text that could collide with neighboring traces/caps; chamfered corner already marks pin 3
        m_txt = raw.find('(fp_text user "1"')
        if m_txt >= 0:
            blk = _extract_sexpr(raw, m_txt)
            raw = raw[:m_txt] + raw[m_txt + len(blk) :]

    # Attach (net N "NAME") to every pad matching pad_nets and assign unique pad UUIDs
    out = []
    pos = 0
    pad_idx = 0
    while True:
        p_idx = raw.find("(pad ", pos)
        if p_idx < 0:
            out.append(raw[pos:])
            break
        out.append(raw[pos:p_idx])
        p_blk = _extract_sexpr(raw, p_idx)
        orig_len = len(p_blk)
        pad_idx += 1
        m_num = re.match(r'\(pad\s+"([^"]*)"', p_blk)
        p_num = m_num.group(1) if m_num else ""
        # Refresh or insert uuid
        if "(uuid " in p_blk:
            p_blk = re.sub(r'\(uuid "[^"]+"\)', f'(uuid "{uid(f"{ref}:pad{p_num}:{pad_idx}")}")', p_blk)
        else:
            p_blk = p_blk[:-1] + f'\n\t\t(uuid "{uid(f"{ref}:pad{p_num}:{pad_idx}")}")\n\t)'
        if p_num and p_num in pad_nets:
            nid, nname = pad_nets[p_num]
            p_blk = p_blk[:-1] + f'\n\t\t(net {nid} "{nname}")\n\t)'
        out.append(p_blk)
        pos = p_idx + orig_len

    raw = "".join(out)
    # Refresh any remaining fp_line / fp_circle / fp_rect / fp_poly UUIDs
    raw = re.sub(r'\(uuid "[^"]+"\)', lambda _: f'(uuid "{uid(ref)}")', raw)
    # Clean embedded_fonts line (valid at board level, optional inside footprint)
    raw = raw.replace("\t(embedded_fonts no)\n", "")
    return raw


def fp_pad_world(fx: float, fy: float, frot_deg: float, lx: float, ly: float) -> tuple[float, float]:
    """Exact KiCad PCB footprint local -> world coordinate transform (+Y down, +rot CCW visually)."""
    rad = math.radians(frot_deg)
    c = math.cos(rad)
    s = math.sin(rad)
    wx = fx + lx * c + ly * s
    wy = fy - lx * s + ly * c
    return round(wx, 4), round(wy, 4)


# =============================================================================
# 2. Netlist & Component Specification (Single Source of Truth!)
# =============================================================================
NET_NAMES = [
    "",                  # 0 = unconnected
    "GND",               # 1
    "+5V",               # 2
    "+3V3",              # 3
    "/LED_DATA_3V3",     # 4  (J6-3 / FPGA Pin 76 -> U2.A)
    "/LED_DATA_5V_RAW",  # 5  (U2.Y -> R1)
    "/OLED_SCL",         # 6  (J6-17 / FPGA Pin 72 -> J_OLED-3 + R2)
    "/OLED_SDA",         # 7  (J6-18 / FPGA Pin 71 -> J_OLED-4 + R3)
    "/ENC_A",            # 8  (J5-1 / FPGA Pin 73 -> SW_ENC.A + R4 + C18)
    "/ENC_B",            # 9  (J5-2 / FPGA Pin 74 -> SW_ENC.B + R5 + C19)
    "/ENC_SW_N",         # 10 (J5-3 / FPGA Pin 75 -> SW_ENC.S2 + R6 + C20)
    "/BTN_MODE_N",       # 11 (J5-8 / FPGA Pin 27 -> SW_MODE.1 + R7 + C21)
    "/BTN_STEP_N",       # 12 (J5-9 / FPGA Pin 28 -> SW_STEP.1 + R8 + C22)
    "/LED_5V_A",         # 13 (R9 -> D17.2)
    "/LED_3V3_A",        # 14 (R10 -> D18.2)
] + [f"/LED_DIN_{i}" for i in range(16)]  # 15..30

# Append KiCad schematic-parity no_connect net names for unused J5/J6 pins & D16.DOUT
for _p in range(1, 21):
    if _p not in (1, 2, 3, 8, 9, 19, 20):
        NET_NAMES.append(f"unconnected-(J5-Pin_{_p}-Pad{_p})")
for _p in range(1, 21):
    if _p not in (1, 2, 3, 15, 16, 17, 18):
        NET_NAMES.append(f"unconnected-(J6-Pin_{_p}-Pad{_p})")
NET_NAMES.append("unconnected-(D16-DOUT-Pad2)")

NET_ID = {name: i for i, name in enumerate(NET_NAMES)}


def nt(name: str) -> tuple[int, str]:
    if name not in NET_ID and f"/{name}" in NET_ID:
        name = f"/{name}"
    return (NET_ID[name], name)


def nid(name: str) -> int:
    return nt(name)[0]


# Deterministic sheet instance UUIDs so Schematic <-> PCB parity matches 100%!
COMP_UUID: dict[str, str] = {}


def cid(ref: str) -> str:
    if ref not in COMP_UUID:
        COMP_UUID[ref] = uid(f"comp:{ref}")
    return COMP_UUID[ref]


# Tang Nano 20K exact verified active pins on J5 & J6
J5_PINS: dict[int, str] = {
    1: "ENC_A",       # FPGA Pin 73
    2: "ENC_B",       # FPGA Pin 74
    3: "ENC_SW_N",    # FPGA Pin 75
    8: "BTN_MODE_N",  # FPGA Pin 27
    9: "BTN_STEP_N",  # FPGA Pin 28
    19: "+3V3",       # 3.3V Rail
    20: "GND",        # Ground
}

J6_PINS: dict[int, str] = {
    1: "+5V",          # 5V USB-C VBUS Rail
    2: "GND",          # Ground
    3: "LED_DATA_3V3", # FPGA Pin 76
    15: "GND",         # Ground
    16: "+3V3",        # 3.3V Rail
    17: "OLED_SCL",    # FPGA Pin 72
    18: "OLED_SDA",    # FPGA Pin 71
}

# Physical placement coordinates (98.0 x 94.0 mm carrier PCB — <= 100x100 mm cheapest JLCPCB tier!)
# Tang Nano 20K v3921: X=[43.96..98.00], Y=[10.00..32.55], Pin 1 X = 43.96 + 2.61 = 46.57
J6_POS = (46.57, 11.12, 90.0)   # Top/Rear row (J6: 5V, GND, IO76 ... GND, 3V3, SCL, SDA)
J5_POS = (46.57, 31.44, 90.0)   # Bot/Front row (J5: ENC_A, B, SW ... MODE, STEP ... 3V3, GND)
JOLED_POS = (70.00, 38.50, 90.0)

# 4x4 LED matrix (10.0 x 10.0 mm uniform square grid, rot=180 -> DIN left, DOUT right!)
LED_COLS = [13.5, 23.5, 33.5, 43.5]
LED_ROWS = [49.0, 59.0, 69.0, 79.0]


def led_pos(idx0: int) -> tuple[float, float]:
    r, c = divmod(idx0, 4)
    return (LED_COLS[c], LED_ROWS[r])


# =============================================================================
# 3. Build Project File (pcb/mxfp4_carrier.kicad_pro)
# =============================================================================
def build_kicad_pro() -> dict:
    return {
        "board": {
            "3dviewports": [],
            "design_settings": {
                "defaults": {
                    "board_outline_line_width": 0.1,
                    "copper_line_width": 0.25,
                    "copper_text_italic": False,
                    "copper_text_size_h": 1.5,
                    "copper_text_size_v": 1.5,
                    "copper_text_thickness": 0.3,
                    "silk_line_width": 0.15,
                    "silk_text_italic": False,
                    "silk_text_size_h": 1.0,
                    "silk_text_size_v": 1.0,
                    "silk_text_thickness": 0.15,
                },
                "rules": {
                    "min_clearance": 0.15,
                    "min_copper_edge_clearance": 0.5,
                    "min_hole_clearance": 0.25,
                    "min_hole_to_hole": 0.25,
                    "min_silk_clearance": 0.15,
                    "min_text_height": 0.8,
                    "min_text_thickness": 0.12,
                    "min_through_hole_diameter": 0.3,
                    "min_track_width": 0.15,
                    "min_via_annular_width": 0.125,
                    "min_via_diameter": 0.5,
                    "solder_mask_clearance": 0.05,
                    "solder_mask_min_width": 0.1,
                },
                "track_widths": [0.0, 0.25, 0.5, 0.6, 0.8],
                "via_dimensions": [{"diameter": 0.6, "drill": 0.3}],
            },
            "layer_presets": [],
        },
        "meta": {"filename": "mxfp4_carrier.kicad_pro", "version": 3},
        "net_settings": {
            "classes": [
                {
                    "bus_width": 12,
                    "clearance": 0.2,
                    "diff_pair_gap": 0.25,
                    "diff_pair_via_gap": 0.25,
                    "diff_pair_width": 0.2,
                    "line_style": 0,
                    "microvia_diameter": 0.3,
                    "microvia_drill": 0.1,
                    "name": "Default",
                    "pcb_color": "rgba(0, 0, 0, 0.000)",
                    "schematic_color": "rgba(0, 0, 0, 0.000)",
                    "track_width": 0.25,
                    "via_diameter": 0.6,
                    "via_drill": 0.3,
                    "wire_width": 6,
                },
                {
                    "bus_width": 12,
                    "clearance": 0.2,
                    "diff_pair_gap": 0.25,
                    "diff_pair_via_gap": 0.25,
                    "diff_pair_width": 0.2,
                    "line_style": 0,
                    "microvia_diameter": 0.3,
                    "microvia_drill": 0.1,
                    "name": "Power",
                    "pcb_color": "rgba(0, 0, 0, 0.000)",
                    "schematic_color": "rgba(0, 0, 0, 0.000)",
                    "track_width": 0.6,
                    "via_diameter": 0.6,
                    "via_drill": 0.3,
                    "wire_width": 6,
                },
            ],
            "meta": {"version": 4},
            "net_colors": None,
            "netclass_assignments": {
                "+5V": ["Power"],
                "+3V3": ["Power"],
                "GND": ["Power"],
            },
            "netclass_patterns": [],
        },
        "schematic": {
            "legacy_lib_dir": "",
            "legacy_lib_list": [],
            "meta": {"version": 1},
        },
        "sheets": [["root", "mxfp4_carrier.kicad_sch"]],
    }


# =============================================================================
# 4. Build Schematic (pcb/mxfp4_carrier.kicad_sch) — Orthogonal Wired, 0 ERC!
# =============================================================================
def build_kicad_sch() -> str:
    root_uuid = uid("sch:root")
    syms_to_load = [
        ("Connector_Generic", "Conn_01x20", None),
        ("Connector_Generic", "Conn_01x04", None),
        ("LED", "WS2812B", None),
        ("74xGxx", "74AHCT1G125", None),
        ("Device", "R", None),
        ("Device", "C", None),
        ("Device", "C_Polarized", None),
        ("Device", "LED", None),
        ("Device", "RotaryEncoder_Switch_MP", None),
        ("Switch", "SW_Push", None),
        ("Connector", "TestPoint", None),
        ("Mechanical", "MountingHole", None),
        ("power", "+5V", None),
        ("power", "+3V3", None),
        ("power", "GND", None),
        ("power", "PWR_FLAG", None),
    ]
    lib_blocks = "\n".join(load_kicad_symbol(l, s, a) for l, s, a in syms_to_load)

    elems: list[str] = []
    pwr_seq = 0

    def wire(x1: float, y1: float, x2: float, y2: float):
        if abs(x1 - x2) < 1e-4 and abs(y1 - y2) < 1e-4:
            return
        elems.append(
            f'\t(wire (pts (xy {r4(x1)} {r4(y1)}) (xy {r4(x2)} {r4(y2)})) '
            f'(stroke (width 0) (type default)) (uuid "{uid("w")}"))'
        )

    def junc(x: float, y: float):
        elems.append(f'\t(junction (at {r4(x)} {r4(y)}) (diameter 0) (color 0 0 0 0) (uuid "{uid("j")}"))')

    def noconn(x: float, y: float):
        elems.append(f'\t(no_connect (at {r4(x)} {r4(y)}) (uuid "{uid("nc")}"))')

    def glabel(name: str, x: float, y: float, rot: float = 0.0, shape: str = "bidirectional"):
        just = "left" if rot == 0 else "right"
        elems.append(
            f'\t(label "{name}" (at {r4(x)} {r4(y)} {r4(rot)}) '
            f'(effects (font (size 1.27 1.27)) (justify {just} bottom)) (uuid "{uid("lbl")}"))'
        )

    def sch_box(x1: float, y1: float, x2: float, y2: float, title: str):
        elems.append(
            f'\t(rectangle (start {r4(x1)} {r4(y1)}) (end {r4(x2)} {r4(y2)}) '
            f'(stroke (width 0.25) (type dash) (color 80 110 150 1)) (fill (type none)) (uuid "{uid("box")}"))'
        )
        elems.append(
            f'\t(text "{title.replace(chr(34), chr(92) + chr(34))}" (exclude_from_sim no) (at {r4(x1 + 2.54)} {r4(y1 + 4.0)} 0) '
            f'(effects (font (size 2.0 2.0) (bold yes)) (justify left)) (uuid "{uid("txt")}"))'
        )

    def place_sym(
        lib_id: str,
        ref: str,
        val: str,
        x: float,
        y: float,
        rot: float = 0.0,
        mirror: str = "",
        fp: str = "",
        pins: list[str] = (),
        lcsc: str = "",
        mpn: str = "",
        in_bom: bool = True,
        on_board: bool = True,
        ref_pos: tuple[float, float] | None = None,
        val_pos: tuple[float, float] | None = None,
        hide_val: bool = False,
        is_power: bool = False,
    ):
        nonlocal pwr_seq
        u = cid(ref) if not is_power else uid(f"pwr:{ref}:{pwr_seq}")
        if is_power:
            pwr_seq += 1
            ref_txt = f"#PWR{pwr_seq:03d}" if not ref.startswith("#FLG") else f"#FLG{pwr_seq:03d}"
        else:
            ref_txt = ref
        rx, ry = ref_pos if ref_pos else (x + 2.54, y - 2.54)
        vx, vy = val_pos if val_pos else (x + 2.54, y + 2.54)
        mir_line = f"\n\t\t(mirror {mirror})" if mirror else ""
        pin_lines = "\n".join(f'\t\t(pin "{p}" (uuid "{uid(ref_txt + p)}"))' for p in pins)
        extra = ""
        if lcsc:
            extra += f'\n\t\t(property "LCSC" "{lcsc}" (at {r4(x)} {r4(y)} 0) (hide yes) (effects (font (size 1.27 1.27))))'
        if mpn:
            extra += f'\n\t\t(property "MPN" "{mpn}" (at {r4(x)} {r4(y)} 0) (hide yes) (effects (font (size 1.27 1.27))))'
        ref_hide = " (hide yes)" if is_power else ""
        val_hide = " (hide yes)" if hide_val else ""
        elems.append(
            f'\t(symbol (lib_id "{lib_id}") (at {r4(x)} {r4(y)} {r4(rot)}){mir_line} (unit 1)\n'
            f'\t\t(exclude_from_sim no) (in_bom {"yes" if in_bom else "no"}) (on_board {"yes" if on_board else "no"}) (dnp no)\n'
            f'\t\t(uuid "{u}")\n'
            f'\t\t(property "Reference" "{ref_txt}" (at {r4(rx)} {r4(ry)} 0){ref_hide} (effects (font (size 1.27 1.27))))\n'
            f'\t\t(property "Value" "{val}" (at {r4(vx)} {r4(vy)} 0){val_hide} (effects (font (size 1.27 1.27))))\n'
            f'\t\t(property "Footprint" "{fp}" (at {r4(x)} {r4(y)} 0) (hide yes) (effects (font (size 1.27 1.27))))\n'
            f'\t\t(property "Datasheet" "" (at {r4(x)} {r4(y)} 0) (hide yes) (effects (font (size 1.27 1.27)))){extra}\n'
            f'{pin_lines}\n'
            f'\t\t(instances (project "mxfp4_carrier" (path "/{root_uuid}" (reference "{ref_txt}") (unit 1))))\n'
            f'\t)'
        )

    def place_pwr(net: str, x: float, y: float):
        place_sym(f"power:{net}", "#PWR", net, x, y, 0, pins=["1"], in_bom=False, on_board=False, is_power=True, val_pos=(x, y - 3.81 if net != "GND" else y + 3.81))

    def place_pwr_flag(x: float, y: float):
        place_sym("power:PWR_FLAG", "#FLG", "PWR_FLAG", x, y, 0, pins=["1"], in_bom=False, on_board=False, is_power=True, val_pos=(x, y - 3.81))

    # -------------------------------------------------------------------------
    # SECTION 1 (Left): Tang Nano 20K Socket Headers J5 & J6
    # -------------------------------------------------------------------------
    sch_box(15.24, 15.24, 114.30, 182.88, "1. TANG NANO 20K SOCKET (J5 & J6, 20.32mm ROW SPACING)")

    # J5 placed at (45.72, 68.58), mirror y -> pins exit RIGHT at X = 45.72 + 5.08 = 50.80, Y = 68.58 - (22.86 - 2.54*(i-1))
    j5_x, j5_y = 45.72, 68.58
    place_sym(
        "Connector_Generic:Conn_01x20", "J5", "TangNano20K_J5", j5_x, j5_y, 0, mirror="y",
        fp="Connector_PinSocket_2.54mm:PinSocket_1x20_P2.54mm_Vertical",
        pins=[str(i) for i in range(1, 21)], lcsc="C2905423", mpn="KH-2.54FH-1X20P-H8.5",
        ref_pos=(j5_x, j5_y - 27.94), val_pos=(j5_x, j5_y + 29.21),
    )
    for pin_i in range(1, 21):
        px = j5_x + 5.08
        py = j5_y - (22.86 - 2.54 * (pin_i - 1))
        if pin_i in J5_PINS:
            net = J5_PINS[pin_i]
            wire(px, py, px + 10.16, py)
            if net in ("+5V", "+3V3", "GND"):
                place_pwr(net, px + 10.16, py)
            else:
                glabel(net, px + 10.16, py)
        else:
            noconn(px, py)

    # J6 placed at (88.90, 68.58), mirror y -> pins exit RIGHT at X = 93.98
    j6_x, j6_y = 88.90, 68.58
    place_sym(
        "Connector_Generic:Conn_01x20", "J6", "TangNano20K_J6", j6_x, j6_y, 0, mirror="y",
        fp="Connector_PinSocket_2.54mm:PinSocket_1x20_P2.54mm_Vertical",
        pins=[str(i) for i in range(1, 21)], lcsc="C2905423", mpn="KH-2.54FH-1X20P-H8.5",
        ref_pos=(j6_x, j6_y - 27.94), val_pos=(j6_x, j6_y + 29.21),
    )
    for pin_i in range(1, 21):
        px = j6_x + 5.08
        py = j6_y - (22.86 - 2.54 * (pin_i - 1))
        if pin_i in J6_PINS:
            net = J6_PINS[pin_i]
            if net in ("+5V", "+3V3", "GND"):
                wire(px, py, px + 7.62, py)
                place_pwr(net, px + 7.62, py)
            else:
                wire(px, py, px + 17.78, py)
                glabel(net, px + 17.78, py)
        else:
            noconn(px, py)

    # Mounting Holes H1..H4 inside bottom of Section 1
    for idx, (hx, hy) in enumerate([(27.94, 152.40), (48.26, 152.40), (68.58, 152.40), (88.90, 152.40)], start=1):
        place_sym(
            "Mechanical:MountingHole", f"H{idx}", "M3_3.2mm", hx, hy, 0,
            fp="MountingHole:MountingHole_3.2mm_M3", pins=[], in_bom=False,
            ref_pos=(hx, hy - 3.81), val_pos=(hx, hy + 3.81),
        )

    # -------------------------------------------------------------------------
    # SECTION 2 (Top-Center): Power Rails, PWR_FLAGs, Bulk Cap, LEDs & Test Points
    # -------------------------------------------------------------------------
    sch_box(119.38, 15.24, 274.32, 91.44, "2. POWER DISTRIBUTION (+5V / +3V3 / GND), BULK CAP & TEST POINTS")

    # Power flags on +5V, +3V3, GND (guarantees 0 ERC power_pin_not_driven!)
    for ix, pnet in enumerate(("+5V", "+3V3", "GND")):
        px = 132.08 + ix * 15.24
        py = 38.10
        if pnet == "GND":
            place_pwr_flag(px, py)
            wire(px, py, px, py + 7.62)
            place_pwr(pnet, px, py + 7.62)
        else:
            place_pwr(pnet, px, py)
            wire(px, py, px, py + 10.16)
            place_pwr_flag(px, py + 10.16)

    # C_BULK (100uF 16V on +5V)
    cbx, cby = 175.26, 45.72
    place_sym(
        "Device:C_Polarized", "C_BULK", "100uF 16V", cbx, cby, 0,
        fp="Capacitor_SMD:CP_Elec_6.3x5.4", pins=["1", "2"],
        lcsc="C7469977", mpn="FVH016ADA101M0654",
        ref_pos=(cbx + 3.81, cby - 2.54), val_pos=(cbx + 3.81, cby + 2.54),
    )
    wire(cbx, cby - 3.81, cbx, cby - 10.16)
    place_pwr("+5V", cbx, cby - 10.16)
    wire(cbx, cby + 3.81, cbx, cby + 10.16)
    place_pwr("GND", cbx, cby + 10.16)

    # 5V Power LED: +5V -> R9 (1k) -> D17 (Amber, Pin 2=A top, Pin 1=K bot via rot=270) -> GND
    # Check Device:LED pin coords: Pin 1 (K) at (-3.81, 0), Pin 2 (A) at (+3.81, 0).
    # Rotate Device:LED by 270° (symbol +Y up): (px,py)->(py,-px), sheet (sx+rx, sy-ry)=(sx+py, sy+px).
    # So at rot=270: Pin 2 (A, +3.81,0) -> (sx, sy+3.81) [BOTTOM!]; at rot=90: Pin 2 (A) -> (sx, sy-3.81) [TOP!], Pin 1 (K) -> (sx, sy+3.81) [BOTTOM!].
    for idx, (rx_pos, pnet, rref, dref, dval, dlcsc, dmpn, anet) in enumerate([
        (203.20, "+5V", "R9", "D17", "LED_5V_AMBER", "C2296", "KT-0805Y", "LED_5V_A"),
        (228.60, "+3V3", "R10", "D18", "LED_3V3_GREEN", "C2297", "KT-0805G", "LED_3V3_A"),
    ]):
        ry_r = 40.64
        ry_d = 58.42
        place_sym(
            "Device:R", rref, "1k", rx_pos, ry_r, 0,
            fp="Resistor_SMD:R_0805_2012Metric", pins=["1", "2"],
            lcsc="C17513", mpn="0805W8F1001T5E",
            ref_pos=(rx_pos + 2.54, ry_r - 1.27), val_pos=(rx_pos + 2.54, ry_r + 1.27),
        )
        place_sym(
            "Device:LED", dref, dval, rx_pos, ry_d, 90,
            fp="LED_SMD:LED_0805_2012Metric", pins=["1", "2"],
            lcsc=dlcsc, mpn=dmpn,
            ref_pos=(rx_pos + 3.81, ry_d - 1.27), val_pos=(rx_pos + 3.81, ry_d + 1.27),
        )
        wire(rx_pos, ry_r - 3.81, rx_pos, ry_r - 10.16)
        place_pwr(pnet, rx_pos, ry_r - 10.16)
        wire(rx_pos, ry_r + 3.81, rx_pos, ry_d - 3.81)  # R pin 2 -> LED pin 2 (A)
        glabel(anet, rx_pos, (ry_r + 3.81 + ry_d - 3.81) / 2.0)
        wire(rx_pos, ry_d + 3.81, rx_pos, ry_d + 10.16)  # LED pin 1 (K) -> GND
        place_pwr("GND", rx_pos, ry_d + 10.16)

    # 5 Test Points TP1..TP5
    tp_defs = [
        ("TP1", "TP_GND", "GND"),
        ("TP2", "TP_5V", "+5V"),
        ("TP3", "TP_3V3", "+3V3"),
        ("TP4", "TP_LD3", "LED_DATA_3V3"),
        ("TP5", "TP_LD5", "LED_DIN_0"),
    ]
    for i, (tref, tval, tnet) in enumerate(tp_defs):
        tx = 132.08 + i * 25.40
        ty = 73.66
        place_sym(
            "Connector:TestPoint", tref, tval, tx, ty, 0,
            fp="TestPoint:TestPoint_Pad_D1.5mm", pins=["1"], in_bom=False,
            ref_pos=(tx + 2.54, ty - 2.54), val_pos=(tx + 2.54, ty),
        )
        wire(tx, ty, tx, ty + 7.62)
        if tnet in ("+5V", "+3V3", "GND"):
            place_pwr(tnet, tx, ty + 7.62)
        else:
            wire(tx, ty + 7.62, tx + 7.62, ty + 7.62)
            glabel(tnet, tx + 7.62, ty + 7.62)

    # -------------------------------------------------------------------------
    # SECTION 3 (Top-Right): Optional 0.96" SSD1306 I2C OLED Socket + 4.7k Pull-ups
    # -------------------------------------------------------------------------
    sch_box(279.40, 15.24, 398.78, 91.44, "3. OPTIONAL 0.96in SSD1306 I2C OLED (GND-VCC-SCL-SDA) + 4.7k PULL-UPS")

    ox, oy = 355.60, 58.42
    place_sym(
        "Connector_Generic:Conn_01x04", "J_OLED", "OLED_0.96_I2C", ox, oy, 0,
        fp="Connector_PinSocket_2.54mm:PinSocket_1x04_P2.54mm_Vertical",
        pins=["1", "2", "3", "4"], lcsc="C2905415", mpn="KH-2.54FH-1X4P-H8.5",
        ref_pos=(ox + 5.08, oy - 7.62), val_pos=(ox + 5.08, oy + 7.62),
    )
    # Conn_01x04 pins at (ox-5.08, oy - {2.54, 0, -2.54, -5.08}) -> Y = 55.88, 58.42, 60.96, 63.50
    # Pin 1 = GND
    wire(ox - 5.08, oy - 2.54, ox - 15.24, oy - 2.54)
    wire(ox - 15.24, oy - 2.54, ox - 15.24, oy + 12.70)
    place_pwr("GND", ox - 15.24, oy + 12.70)
    # Pin 2 = +3V3
    wire(ox - 5.08, oy, ox - 10.16, oy)
    wire(ox - 10.16, oy, ox - 10.16, oy - 12.70)
    place_pwr("+3V3", ox - 10.16, oy - 12.70)
    # Pin 3 = OLED_SCL + R2 (4.7k to +3V3)
    scl_y = oy + 2.54
    wire(ox - 5.08, scl_y, 299.72, scl_y)
    glabel("OLED_SCL", 299.72, scl_y)
    r2x, r2y = 325.12, 43.18
    place_sym(
        "Device:R", "R2", "4.7k", r2x, r2y, 0,
        fp="Resistor_SMD:R_0805_2012Metric", pins=["1", "2"],
        lcsc="C17673", mpn="0805W8F4701T5E",
        ref_pos=(r2x + 2.54, r2y - 1.27), val_pos=(r2x + 2.54, r2y + 1.27),
    )
    wire(r2x, r2y - 3.81, r2x, r2y - 10.16)
    place_pwr("+3V3", r2x, r2y - 10.16)
    wire(r2x, r2y + 3.81, r2x, scl_y)
    junc(r2x, scl_y)
    # Pin 4 = OLED_SDA + R3 (4.7k to +3V3)
    sda_y = oy + 5.08
    wire(ox - 5.08, sda_y, 299.72, sda_y)
    glabel("OLED_SDA", 299.72, sda_y)
    r3x, r3y = 312.42, 43.18
    place_sym(
        "Device:R", "R3", "4.7k", r3x, r3y, 0,
        fp="Resistor_SMD:R_0805_2012Metric", pins=["1", "2"],
        lcsc="C17673", mpn="0805W8F4701T5E",
        ref_pos=(r3x + 2.54, r3y - 1.27), val_pos=(r3x + 2.54, r3y + 1.27),
    )
    wire(r3x, r3y - 3.81, r3x, r3y - 10.16)
    place_pwr("+3V3", r3x, r3y - 10.16)
    wire(r3x, r3y + 3.81, r3x, sda_y)
    junc(r3x, sda_y)

    # 2x M2 Bottom OLED Standoff Mounting Holes H5, H6 (23.8mm pitch, 23.3mm below J_OLED)
    for idx, (hx, hy) in enumerate([(304.80, 81.28), (330.20, 81.28)], start=5):
        place_sym(
            "Mechanical:MountingHole", f"H{idx}", "M2_OLED_2.2mm", hx, hy, 0,
            fp="MountingHole:MountingHole_2.2mm_M2", pins=[], in_bom=False,
            ref_pos=(hx, hy - 3.81), val_pos=(hx, hy + 3.81),
        )

    # -------------------------------------------------------------------------
    # SECTION 4 (Bottom-Center): Level Shifter (SN74AHCT1G125) + 4x4 WS2812B Matrix
    # -------------------------------------------------------------------------
    sch_box(119.38, 96.52, 274.32, 276.86, "4. 3.3V->5V LEVEL SHIFTER (/OE=GND) & 4x4 ROW-MAJOR WS2812B MATRIX")

    # U2: 74AHCT1G125 at (154.94, 127.00)
    # Pins: 1 (/OE) at (0,+10.16)->(154.94, 116.84), 2 (A) at (-15.24,0)->(139.70, 127.00),
    #       3 (GND) at (-5.08,-10.16)->(149.86, 137.16), 4 (Y) at (+12.70,0)->(167.64, 127.00),
    #       5 (VCC) at (-5.08,+10.16)->(149.86, 116.84)
    u2x, u2y = 154.94, 127.00
    place_sym(
        "74xGxx:74AHCT1G125", "U2", "SN74AHCT1G125", u2x, u2y, 0,
        fp="Package_TO_SOT_SMD:SOT-23-5", pins=["1", "2", "3", "4", "5"],
        lcsc="C7484", mpn="SN74AHCT1G125DBVR",
        ref_pos=(u2x + 5.08, u2y - 7.62), val_pos=(u2x + 5.08, u2y + 7.62),
    )
    # Pin 1 (/OE) -> GND (cleanly ABOVE U2, never crossing Pin 4 Y!)
    wire(u2x, u2y - 10.16, u2x, u2y - 15.24)
    wire(u2x, u2y - 15.24, u2x + 12.70, u2y - 15.24)
    wire(u2x + 12.70, u2y - 15.24, u2x + 12.70, u2y - 12.70)
    place_pwr("GND", u2x + 12.70, u2y - 12.70)
    # Pin 2 (A) <- LED_DATA_3V3
    wire(u2x - 15.24, u2y, u2x - 27.94, u2y)
    glabel("LED_DATA_3V3", u2x - 27.94, u2y)
    # Pin 3 (GND) -> GND
    wire(u2x - 5.08, u2y + 10.16, u2x - 5.08, u2y + 15.24)
    place_pwr("GND", u2x - 5.08, u2y + 15.24)
    # Pin 5 (VCC) -> +5V
    wire(u2x - 5.08, u2y - 10.16, u2x - 5.08, u2y - 15.24)
    place_pwr("+5V", u2x - 5.08, u2y - 15.24)
    # Pin 4 (Y) -> R1 (330R, rot=90 -> horizontal) -> LED_DIN_0 (zero component overlap!)
    r1x, r1y = 198.12, u2y
    place_sym(
        "Device:R", "R1", "330R", r1x, r1y, 90,
        fp="Resistor_SMD:R_0805_2012Metric", pins=["1", "2"],
        lcsc="C17630", mpn="0805W8F3300T5E",
        ref_pos=(r1x, r1y - 3.81), val_pos=(r1x, r1y + 3.81),
    )
    wire(u2x + 12.70, u2y, r1x - 3.81, r1y)
    glabel("LED_DATA_5V_RAW", u2x + 15.24, u2y)
    wire(r1x + 3.81, r1y, r1x + 22.86, r1y)
    glabel("LED_DIN_0", r1x + 22.86, r1y)
    # C17 (100nF U2 VCC bypass) cleanly to the right of LED_DIN_0
    c17x, c17y = 251.46, u2y
    place_sym(
        "Device:C", "C17", "100nF", c17x, c17y, 0,
        fp="Capacitor_SMD:C_0805_2012Metric", pins=["1", "2"],
        lcsc="C49678", mpn="CC0805KRX7R9BB104",
        ref_pos=(c17x + 2.54, c17y - 1.27), val_pos=(c17x + 2.54, c17y + 1.27),
    )
    wire(c17x, c17y - 3.81, c17x, c17y - 8.89)
    place_pwr("+5V", c17x, c17y - 8.89)
    wire(c17x, c17y + 3.81, c17x, c17y + 8.89)
    place_pwr("GND", c17x, c17y + 8.89)

    # 4x4 WS2812B Matrix D1..D16 + Local 100nF C1..C16 wired strictly row-major!
    # LED:WS2812B pins: 1(VDD)=(0,+7.62)->top (sy-7.62), 2(DOUT)=(+7.62,0)->right, 3(VSS)=(0,-7.62)->bot (sy+7.62), 4(DIN)=(-7.62,0)->left
    for r in range(4):
        row_y = 160.02 + r * 30.48
        for c in range(4):
            idx0 = r * 4 + c
            dx = 144.78 + c * 35.56
            dref = f"D{idx0 + 1}"
            cref = f"C{idx0 + 1}"
            place_sym(
                "LED:WS2812B", dref, "WS2812B", dx, row_y, 0,
                fp="LED_SMD:LED_WS2812B_PLCC4_5.0x5.0mm_P3.2mm", pins=["1", "2", "3", "4"],
                lcsc="C2761795", mpn="WS2812B-B/T",
                ref_pos=(dx + 5.08, row_y - 5.08), val_pos=(dx + 5.08, row_y + 5.08),
                hide_val=True,
            )
            # VDD & VSS
            wire(dx, row_y - 7.62, dx, row_y - 10.16)
            place_pwr("+5V", dx, row_y - 10.16)
            wire(dx, row_y + 7.62, dx, row_y + 10.16)
            place_pwr("GND", dx, row_y + 10.16)
            # Local decoupling cap C_n right next to LED
            cx = dx + 15.24
            place_sym(
                "Device:C", cref, "100nF", cx, row_y, 0,
                fp="Capacitor_SMD:C_0805_2012Metric", pins=["1", "2"],
                lcsc="C49678", mpn="CC0805KRX7R9BB104",
                ref_pos=(cx + 2.54, row_y - 2.54), val_pos=(cx + 2.54, row_y + 2.54),
                hide_val=True,
            )
            wire(cx, row_y - 3.81, cx, row_y - 10.16)
            wire(cx, row_y - 10.16, dx, row_y - 10.16)
            junc(dx, row_y - 10.16)
            wire(cx, row_y + 3.81, cx, row_y + 10.16)
            wire(cx, row_y + 10.16, dx, row_y + 10.16)
            junc(dx, row_y + 10.16)

            # Data chaining (row-major: direct wire within row, labeled hop row-end -> next row-start!)
            if c == 0:
                wire(dx - 7.62, row_y, dx - 17.78, row_y)
                glabel(f"LED_DIN_{idx0}", dx - 17.78, row_y)
            if c < 3:
                # Direct orthogonal wire DOUT -> next DIN (route cleanly around C_n at row_y - 5.08? No, C_n body is [-2..+2], route at row_y + 6.35? Wait: wire straight across at row_y - 6.35!)
                # Let's jog down slightly around C_n: (dx+7.62, row_y) -> (dx+10.16, row_y) -> (dx+10.16, row_y+6.35) -> (dx+25.40, row_y+6.35) -> (dx+25.40, row_y) -> (dx+27.94, row_y)
                wire(dx + 7.62, row_y, dx + 10.16, row_y)
                wire(dx + 10.16, row_y, dx + 10.16, row_y + 6.35)
                wire(dx + 10.16, row_y + 6.35, dx + 22.86, row_y + 6.35)
                wire(dx + 22.86, row_y + 6.35, dx + 22.86, row_y)
                wire(dx + 22.86, row_y, dx + 27.94, row_y)
                glabel(f"LED_DIN_{idx0 + 1}", dx + 11.43, row_y + 6.35)
            else:
                if idx0 < 15:
                    wire(dx + 7.62, row_y, dx + 12.70, row_y)
                    glabel(f"LED_DIN_{idx0 + 1}", dx + 12.70, row_y)
                else:
                    noconn(dx + 7.62, row_y)

    # -------------------------------------------------------------------------
    # SECTION 5 (Bottom-Right): EC11 Rotary Encoder + Tactile MODE/STEP + RC Debounce
    # (Stops cleanly at Y=248.92 mm — well above the A3 title block!)
    # -------------------------------------------------------------------------
    sch_box(279.40, 96.52, 398.78, 248.92, "5. FRONT-PANEL CONTROLS: EC11 + MODE/STEP + RC DEBOUNCE")

    # Helper: 10k pull-up + 100nF RC cap in distinct X columns so vertical strips never overlap!
    def attach_rc(sig_x: float, sig_y: float, r_ref: str, c_ref: str):
        rx = sig_x
        ry = sig_y - 8.89
        place_sym(
            "Device:R", r_ref, "10k", rx, ry, 0,
            fp="Resistor_SMD:R_0805_2012Metric", pins=["1", "2"],
            lcsc="C17414", mpn="0805W8F1002T5E",
            ref_pos=(rx + 2.54, ry - 1.27), val_pos=(rx + 2.54, ry + 1.27),
        )
        wire(rx, ry - 3.81, rx, ry - 6.35)
        place_pwr("+3V3", rx, ry - 6.35)
        wire(rx, ry + 3.81, rx, sig_y)
        junc(rx, sig_y)

        cx = sig_x + 12.70
        cy = sig_y + 8.89
        place_sym(
            "Device:C", c_ref, "100nF", cx, cy, 0,
            fp="Capacitor_SMD:C_0805_2012Metric", pins=["1", "2"],
            lcsc="C49678", mpn="CC0805KRX7R9BB104",
            ref_pos=(cx + 2.54, cy - 1.27), val_pos=(cx + 2.54, cy + 1.27),
        )
        wire(cx, cy - 3.81, cx, sig_y)
        junc(cx, sig_y)
        wire(cx, cy + 3.81, cx, cy + 6.35)
        place_pwr("GND", cx, cy + 6.35)

    # SW_ENC at (342.90, 134.62)
    ex, ey = 342.90, 134.62
    place_sym(
        "Device:RotaryEncoder_Switch_MP", "SW_ENC", "EC11E18244A5", ex, ey, 0,
        fp="Rotary_Encoder:RotaryEncoder_Alps_EC11E-Switch_Vertical_H20mm",
        pins=["A", "B", "C", "MP", "S1", "S2"], lcsc="C255515", mpn="EC11E18244A5",
        ref_pos=(ex, ey - 10.16), val_pos=(ex, ey + 15.24),
    )
    # C -> GND, MP -> GND, S1 -> GND
    wire(ex - 7.62, ey, ex - 12.70, ey)
    wire(ex - 12.70, ey, ex - 12.70, ey + 10.16)
    place_pwr("GND", ex - 12.70, ey + 10.16)
    wire(ex, ey + 7.62, ex, ey + 10.16)
    place_pwr("GND", ex, ey + 10.16)
    wire(ex + 7.62, ey - 2.54, ex + 12.70, ey - 2.54)
    wire(ex + 12.70, ey - 2.54, ex + 12.70, ey - 7.62)
    place_pwr("GND", ex + 12.70, ey - 7.62)

    # ENC_A: wire left & up cleanly to its own RC strip at Y=124.46
    wire(ex - 7.62, ey - 2.54, ex - 15.24, ey - 2.54)
    wire(ex - 15.24, ey - 2.54, ex - 15.24, 124.46)
    wire(ex - 15.24, 124.46, 289.56, 124.46)
    glabel("ENC_A", 289.56, 124.46)
    attach_rc(304.80, 124.46, "R4", "C18")

    # ENC_B: wire left & down cleanly to its own RC strip at Y=160.02
    wire(ex - 7.62, ey + 2.54, ex - 17.78, ey + 2.54)
    wire(ex - 17.78, ey + 2.54, ex - 17.78, 160.02)
    wire(ex - 17.78, 160.02, 289.56, 160.02)
    glabel("ENC_B", 289.56, 160.02)
    attach_rc(304.80, 160.02, "R5", "C19")

    # ENC_SW_N: wire right from S2 cleanly to its own RC strip
    wire(ex + 7.62, ey + 2.54, 391.16, ey + 2.54)
    glabel("ENC_SW_N", 391.16, ey + 2.54)
    attach_rc(363.22, ey + 2.54, "R6", "C20")

    # SW_MODE & SW_STEP tactile switches (cleanly ABOVE A3 title block!)
    for idx, (sref, sval, net, rref, cref, sy) in enumerate([
        ("SW_MODE", "BTN_MODE", "BTN_MODE_N", "R7", "C21", 193.04),
        ("SW_STEP", "BTN_STEP", "BTN_STEP_N", "R8", "C22", 226.06),
    ]):
        sx = 345.44
        place_sym(
            "Switch:SW_Push", sref, sval, sx, sy, 0,
            fp="Button_Switch_THT:SW_PUSH_6mm", pins=["1", "2"],
            lcsc="C111609", mpn="TS-1102-5016",
            ref_pos=(sx, sy - 5.08), val_pos=(sx, sy + 5.08),
        )
        # Pin 1 (left) -> net + RC debounce
        wire(sx - 5.08, sy, 289.56, sy)
        glabel(net, 289.56, sy)
        attach_rc(304.80, sy, rref, cref)
        # Pin 2 (right) -> GND
        wire(sx + 5.08, sy, sx + 12.70, sy)
        wire(sx + 12.70, sy, sx + 12.70, sy + 7.62)
        place_pwr("GND", sx + 12.70, sy + 7.62)

    body = "\n".join(elems)
    return (
        f'(kicad_sch\n'
        f'\t(version 20251024)\n'
        f'\t(generator "build_carrier_pcb")\n'
        f'\t(generator_version "1.0")\n'
        f'\t(uuid "{root_uuid}")\n'
        f'\t(paper "A3")\n'
        f'\t(title_block\n'
        f'\t\t(title "Mini MXFP4 Tensor SoC — Tang Nano 20K Carrier PCB")\n'
        f'\t\t(date "2026-12-26")\n'
        f'\t\t(rev "1.1")\n'
        f'\t\t(company "Mini MXFP4 GPU Project")\n'
        f'\t\t(comment 1 "Target: Sipeed Tang Nano 20K (GW2AR-LV18QN88C8/I7 v3921)")\n'
        f'\t\t(comment 2 "4x4 WS2812B Row-Major Matrix + SN74AHCT1G125 (/OE=GND) + EC11 + OLED")\n'
        f'\t)\n'
        f'\t(lib_symbols\n{lib_blocks}\n\t)\n'
        f'{body}\n'
        f'\t(sheet_instances\n'
        f'\t\t(path "/" (page "1"))\n'
        f'\t)\n'
        f')\n'
    )


# =============================================================================
# 5. Build Routed 2-Layer PCB (pcb/mxfp4_carrier.kicad_pcb) + BOM & CPL
# =============================================================================
def build_kicad_pcb_and_bom() -> tuple[str, list[dict], list[dict]]:
    footprints: list[str] = []
    graphics: list[str] = []
    tracks: list[str] = []
    vias: list[str] = []
    zones: list[str] = []
    bom_rows: list[dict] = []
    cpl_rows: list[dict] = []

    def add_fp(
        lib_fp: str, ref: str, val: str, x: float, y: float, rot: float,
        pad_nets: dict[str, tuple[int, str]],
        lcsc: str = "", mpn: str = "", comment: str = "",
        mount: str = "SMT", unit_usd: float = 0.0,
        ref_offset: tuple[float, float, float] | None = None,
        hide_ref: bool = False,
        include_bom: bool = True,
        include_cpl: bool = True,
    ):
        footprints.append(
            load_kicad_footprint(
                lib_fp, ref, val, x, y, rot, pad_nets,
                ref_offset=ref_offset, hide_ref=hide_ref, hide_val=True,
                sheet_path=cid(ref), lcsc=lcsc, mpn=mpn,
            )
        )
        if include_bom:
            bom_rows.append({
                "Designator": ref,
                "Comment": comment or val,
                "Footprint": lib_fp.split(":")[1],
                "LCSC Part #": lcsc,
                "MPN": mpn,
                "Mount": mount,
                "UnitUSD": unit_usd,
            })
        if include_cpl and mount == "SMT":
            # Apply verified JLCPCB feeder rotation offset so JLCPCB places polarized parts accurately!
            pkg_name = lib_fp.split(":")[1]
            jlc_rot = (rot + JLCPCB_ROT_OFFSET.get(pkg_name, 0.0)) % 360.0
            cpl_rows.append({
                "Designator": ref,
                "Val": val,
                "Package": pkg_name,
                "Mid X": f"{x:.4f}mm",
                "Mid Y": f"{-y:.4f}mm",
                "Rotation": f"{jlc_rot:.1f}",
                "Layer": "top",
            })

    def seg(x1: float, y1: float, x2: float, y2: float, net: str, w: float = 0.25, layer: str = "F.Cu"):
        if abs(x1 - x2) < 1e-4 and abs(y1 - y2) < 1e-4:
            return
        tracks.append(
            f'\t(segment (start {r4(x1)} {r4(y1)}) (end {r4(x2)} {r4(y2)}) '
            f'(width {r4(w)}) (layer "{layer}") (net {nid(net)}) (uuid "{uid("seg")}"))'
        )

    def poly_route(pts: list[tuple[float, float]], net: str, w: float = 0.25, layer: str = "F.Cu"):
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            seg(x1, y1, x2, y2, net, w, layer)

    def via(x: float, y: float, net: str, dia: float = 0.6, drill: float = 0.3):
        vias.append(
            f'\t(via (at {r4(x)} {r4(y)}) (size {r4(dia)}) (drill {r4(drill)}) '
            f'(layers "F.Cu" "B.Cu") (net {nid(net)}) (uuid "{uid("via")}"))'
        )

    def gnd_drop(px: float, py: float, vx: float, vy: float, w: float = 0.30):
        """Short F.Cu trace from SMD GND pad to a GND via stitched into B.Cu plane."""
        seg(px, py, vx, vy, "GND", w, "F.Cu")
        via(vx, vy, "GND")

    def gr_line(x1: float, y1: float, x2: float, y2: float, layer: str = "F.SilkS", w: float = 0.15, ltype: str = "solid"):
        graphics.append(
            f'\t(gr_line (start {r4(x1)} {r4(y1)}) (end {r4(x2)} {r4(y2)}) '
            f'(stroke (width {r4(w)}) (type {ltype})) (layer "{layer}") (uuid "{uid("gl")}"))'
        )

    def gr_arc(sx: float, sy: float, mx: float, my: float, ex: float, ey: float, layer: str = "Edge.Cuts", w: float = 0.1):
        graphics.append(
            f'\t(gr_arc (start {r4(sx)} {r4(sy)}) (mid {r4(mx)} {r4(my)}) (end {r4(ex)} {r4(ey)}) '
            f'(stroke (width {r4(w)}) (type solid)) (layer "{layer}") (uuid "{uid("ga")}"))'
        )

    def gr_circle(cx: float, cy: float, radius: float, layer: str = "F.Fab", w: float = 0.12, ltype: str = "dash"):
        graphics.append(
            f'\t(gr_circle (center {r4(cx)} {r4(cy)}) (end {r4(cx + radius)} {r4(cy)}) '
            f'(stroke (width {r4(w)}) (type {ltype})) (fill none) (layer "{layer}") (uuid "{uid("gc")}"))'
        )

    def gr_text(txt: str, x: float, y: float, size: float = 1.0, thick: float = 0.15, rot: float = 0.0, layer: str = "F.SilkS", justify: str = ""):
        just_s = f" (justify {justify})" if justify else ""
        safe = txt.replace("\\", "\\\\").replace('"', '\\"')
        graphics.append(
            f'\t(gr_text "{safe}" (at {r4(x)} {r4(y)} {r4(rot)}) (layer "{layer}") (uuid "{uid("gt")}") '
            f'(effects (font (size {r4(size)} {r4(size)}) (thickness {r4(thick)})){just_s}))'
        )

    # -------------------------------------------------------------------------
    # A. Rounded Board Outline (98.0 x 94.0 mm, R=2.0 mm) on Edge.Cuts
    # -------------------------------------------------------------------------
    R = CORNER_R
    k = R * (1.0 - math.sqrt(0.5))
    gr_line(R, 0, BOARD_W - R, 0, "Edge.Cuts", 0.1)
    gr_arc(BOARD_W - R, 0, BOARD_W - k, k, BOARD_W, R, "Edge.Cuts", 0.1)
    gr_line(BOARD_W, R, BOARD_W, BOARD_H - R, "Edge.Cuts", 0.1)
    gr_arc(BOARD_W, BOARD_H - R, BOARD_W - k, BOARD_H - k, BOARD_W - R, BOARD_H, "Edge.Cuts", 0.1)
    gr_line(BOARD_W - R, BOARD_H, R, BOARD_H, "Edge.Cuts", 0.1)
    gr_arc(R, BOARD_H, k, BOARD_H - k, 0, BOARD_H - R, "Edge.Cuts", 0.1)
    gr_line(0, BOARD_H - R, 0, R, "Edge.Cuts", 0.1)
    gr_arc(0, R, k, k, R, 0, "Edge.Cuts", 0.1)

    # -------------------------------------------------------------------------
    # B. Place ALL Footprints (Verified Zero Courtyard Overlaps!)
    # -------------------------------------------------------------------------
    # 1. 4x M3 Corner Mounting Holes + 6.0mm diameter copper keepout zones
    m3_coords = [(5.0, 5.0), (93.0, 5.0), (5.0, 89.0), (93.0, 89.0)]
    for i, (mx, my) in enumerate(m3_coords, start=1):
        add_fp(
            "MountingHole:MountingHole_3.2mm_M3", f"H{i}", "M3_3.2mm", mx, my, 0.0, {},
            hide_ref=True, include_bom=False, include_cpl=False,
        )
        pts_str = " ".join(
            f"(xy {r4(mx + 3.0 * math.cos(2 * math.pi * a / 16))} {r4(my + 3.0 * math.sin(2 * math.pi * a / 16))})"
            for a in range(16)
        )
        zones.append(
            f'\t(zone (net 0) (net_name "") (layers "F.Cu" "B.Cu") (uuid "{uid(f"ko_m3_{i}")}")\n'
            f'\t\t(hatch edge 0.5)\n'
            f'\t\t(connect_pads (clearance 0))\n'
            f'\t\t(min_thickness 0.25)\n'
            f'\t\t(keepout (tracks not_allowed) (vias not_allowed) (pads allowed) (copperpour not_allowed) (footprints allowed))\n'
            f'\t\t(polygon (pts {pts_str}))\n'
            f'\t)'
        )

    # 2. Tang Nano 20K Sockets J6 (Top/Rear) & J5 (Bottom/Front) — include schematic no_connect nets for 0 parity diffs!
    j6_pdict = {str(p): nt(J6_PINS[p]) if p in J6_PINS else nt(f"unconnected-(J6-Pin_{p}-Pad{p})") for p in range(1, 21)}
    j5_pdict = {str(p): nt(J5_PINS[p]) if p in J5_PINS else nt(f"unconnected-(J5-Pin_{p}-Pad{p})") for p in range(1, 21)}
    add_fp(
        "Connector_PinSocket_2.54mm:PinSocket_1x20_P2.54mm_Vertical",
        "J6", "TangNano20K_J6", *J6_POS, j6_pdict,
        lcsc="C2905423", mpn="KH-2.54FH-1X20P-H8.5", comment="1x20 2.54mm Female Header H8.5mm",
        mount="THT", unit_usd=0.22, ref_offset=(-2.4, 24.13, 0),
    )
    add_fp(
        "Connector_PinSocket_2.54mm:PinSocket_1x20_P2.54mm_Vertical",
        "J5", "TangNano20K_J5", *J5_POS, j5_pdict,
        lcsc="C2905423", mpn="KH-2.54FH-1X20P-H8.5", comment="1x20 2.54mm Female Header H8.5mm",
        mount="THT", unit_usd=0.22, ref_offset=(2.4, 24.13, 0),
    )

    # Tang Nano 20K silkscreen outline & unmistakable orientation markers (USB-C Left, HDMI flush Right)
    gr_line(43.96, 13.5, 43.96, 29.0, "F.SilkS", 0.15)      # Left PCB edge (USB-C side)
    gr_line(97.3, 13.5, 97.3, 29.0, "F.SilkS", 0.15)        # Right PCB edge (HDMI flush)
    gr_text("TANG NANO 20K (CHIP UP)", 70.7, 17.5, 1.3, 0.22)
    gr_text("<- USB-C          HDMI ->", 70.7, 21.5, 1.2, 0.20)
    gr_text("J6-1:+5V  J5-1:ENC_A", 70.7, 25.0, 0.95, 0.15)
    # USB-C plug lane keepout silkscreen (100% component-free 44x23mm corridor!)
    gr_line(1.5, 11.5, 42.0, 11.5, "F.SilkS", 0.12, "dash")
    gr_line(1.5, 31.0, 42.0, 31.0, "F.SilkS", 0.12, "dash")
    gr_text("<- USB-C CABLE LANE", 21.8, 19.8, 1.2, 0.20)
    gr_text("(KEEP CLEAR)", 21.8, 22.8, 1.0, 0.15)

    # 3. Top-Left Test Points & Power LEDs (Y=3.8..7.2 — cleanly ABOVE USB-C lane!)
    tp_specs = [
        ("TP1", "TP_GND", "GND", 13.0, 4.2, "GND"),
        ("TP2", "TP_5V", "+5V", 16.5, 4.2, "5V"),
        ("TP3", "TP_3V3", "+3V3", 20.0, 4.2, "3V3"),
        ("TP4", "TP_LD3", "LED_DATA_3V3", 23.5, 4.2, "LD3"),
        ("TP5", "TP_LD5", "LED_DIN_0", 27.0, 4.2, "LD5"),
    ]
    for tref, tval, tnet, tx, ty, lbl in tp_specs:
        add_fp(
            "TestPoint:TestPoint_Pad_D1.5mm", tref, tval, tx, ty, 0.0, {"1": nt(tnet)},
            hide_ref=True, include_bom=False, include_cpl=False,
        )
        gr_text(lbl, tx, ty + 2.5, 0.85, 0.14)

    # Power LEDs D17 (5V Amber) + R9 (1k) and D18 (3V3 Green) + R10 (1k)
    add_fp(
        "LED_SMD:LED_0805_2012Metric", "D17", "LED_5V_AMBER", 33.0, 3.8, 0.0,
        {"1": nt("GND"), "2": nt("LED_5V_A")},
        lcsc="C2296", mpn="KT-0805Y", comment="0805 Amber/Yellow Power LED (5V)",
        unit_usd=0.01, hide_ref=True,
    )
    gr_text("5V", 33.0, 2.0, 0.85, 0.15)
    add_fp(
        "Resistor_SMD:R_0805_2012Metric", "R9", "1k", 33.0, 6.8, 0.0,
        {"1": nt("+5V"), "2": nt("LED_5V_A")},
        lcsc="C17513", mpn="0805W8F1001T5E", comment="1k 1% 0805 Resistor (Basic)",
        unit_usd=0.005, hide_ref=True,
    )
    add_fp(
        "LED_SMD:LED_0805_2012Metric", "D18", "LED_3V3_GREEN", 38.0, 3.8, 0.0,
        {"1": nt("GND"), "2": nt("LED_3V3_A")},
        lcsc="C2297", mpn="KT-0805G", comment="0805 Emerald Green Power LED (3V3)",
        unit_usd=0.01, hide_ref=True,
    )
    gr_text("3V3", 38.0, 2.0, 0.85, 0.15)
    add_fp(
        "Resistor_SMD:R_0805_2012Metric", "R10", "1k", 38.0, 6.8, 0.0,
        {"1": nt("+3V3"), "2": nt("LED_3V3_A")},
        lcsc="C17513", mpn="0805W8F1001T5E", comment="1k 1% 0805 Resistor (Basic)",
        unit_usd=0.005, hide_ref=True,
    )

    # 4. Bulk Cap, Level Shifter U2 (SN74AHCT1G125), C17 Bypass, R1 Series Resistor
    cbulk_pos = (12.5, 37.2, 0.0)
    u2_pos = (24.5, 37.2, 0.0)
    c17_pos = (28.5, 37.2, 270.0)  # rot=270 -> Pad 1 (+5V) TOP (28.5, 36.25), Pad 2 (GND) BOT (28.5, 38.15)!
    r1_pos = (33.5, 37.2, 0.0)

    add_fp(
        "Capacitor_SMD:CP_Elec_6.3x5.4", "C_BULK", "100uF 16V", *cbulk_pos,
        {"1": nt("+5V"), "2": nt("GND")},
        lcsc="C7469977", mpn="FVH016ADA101M0654", comment="100uF 16V SMD Electrolytic 6.3x5.4mm",
        unit_usd=0.09, ref_offset=(-5.2, -3.5, 0), hide_ref=True,
    )
    gr_text("C_BULK 100uF", 12.5, 32.8, 0.85, 0.14)
    add_fp(
        "Package_TO_SOT_SMD:SOT-23-5", "U2", "SN74AHCT1G125", *u2_pos,
        {"1": nt("GND"), "2": nt("LED_DATA_3V3"), "3": nt("GND"), "4": nt("LED_DATA_5V_RAW"), "5": nt("+5V")},
        lcsc="C7484", mpn="SN74AHCT1G125DBVR", comment="3.3V->5V Single Buffer Level Shifter (/OE=GND)",
        unit_usd=0.14, ref_offset=(0, -3.1, 0),
    )
    add_fp(
        "Capacitor_SMD:C_0805_2012Metric", "C17", "100nF", *c17_pos,
        {"1": nt("+5V"), "2": nt("GND")},
        lcsc="C49678", mpn="CC0805KRX7R9BB104", comment="100nF 50V X7R 0805 Capacitor (Basic)",
        unit_usd=0.006, hide_ref=True,
    )
    add_fp(
        "Resistor_SMD:R_0805_2012Metric", "R1", "330R", *r1_pos,
        {"1": nt("LED_DATA_5V_RAW"), "2": nt("LED_DIN_0")},
        lcsc="C17630", mpn="0805W8F3300T5E", comment="330R 1% 0805 Series LED Data Resistor (Basic)",
        unit_usd=0.005, ref_offset=(0, -2.0, 0),
    )

    # 5. 4x4 Systolic Activity WS2812B-5050 LED Matrix (D1..D16, rot=180 -> DIN Left, DOUT Right)
    # Symmetrically centered header + "W v" directly over matrix center & "A ->" centered along left!
    gr_text("MXFP4 4x4 SYSTOLIC ARRAY", 28.5, 41.4, 1.10, 0.18)
    gr_text("W v", 28.5, 43.4, 0.95, 0.16)
    gr_text("A ->", 5.2, 64.0, 1.0, 0.16, rot=90)
    for r in range(4):
        for c in range(4):
            idx0 = r * 4 + c
            lx, ly = led_pos(idx0)
            p_nets = {
                "1": nt("+5V"),
                "3": nt("GND"),
                "4": nt(f"LED_DIN_{idx0}"),
            }
            if idx0 < 15:
                p_nets["2"] = nt(f"LED_DIN_{idx0 + 1}")
            else:
                p_nets["2"] = nt("unconnected-(D16-DOUT-Pad2)")
            add_fp(
                "LED_SMD:LED_WS2812B_PLCC4_5.0x5.0mm_P3.2mm", f"D{idx0 + 1}", "WS2812B",
                lx, ly, 180.0, p_nets,
                lcsc="C2761795", mpn="WS2812B-B/T", comment="WS2812B-B/T 5050 Addressable RGB LED",
                unit_usd=0.11, hide_ref=True,
            )
            # Crisp PE00..PE33 silkscreen centered cleanly above each LED (never overlaps pads!)
            gr_text(f"PE{r}{c}", lx, ly - 3.45, 0.80, 0.13)

            # Local 100nF 0805 decoupling cap at (lx, ly + 4.1), rot=180 -> Pad 1 (+5V) right, Pad 2 (GND) left!
            add_fp(
                "Capacitor_SMD:C_0805_2012Metric", f"C{idx0 + 1}", "100nF",
                lx, ly + 4.1, 180.0, {"1": nt("+5V"), "2": nt("GND")},
                lcsc="C49678", mpn="CC0805KRX7R9BB104", comment="100nF 50V X7R 0805 Capacitor (Basic)",
                unit_usd=0.006, hide_ref=True,
            )

    # 6. Mid-Right 0.96" SSD1306 I2C OLED Socket (J_OLED) + Bottom M2 Standoff Holes (H5, H6) + 4.7k Pull-ups (R2, R3)
    add_fp(
        "Connector_PinSocket_2.54mm:PinSocket_1x04_P2.54mm_Vertical",
        "J_OLED", "OLED_0.96_I2C", *JOLED_POS,
        {"1": nt("GND"), "2": nt("+3V3"), "3": nt("OLED_SCL"), "4": nt("OLED_SDA")},
        lcsc="C2905415", mpn="KH-2.54FH-1X4P-H8.5",
        comment="1x4 2.54mm Female Header H8.5mm Vertical (For GND-VCC-SCL-SDA 0.96in SSD1306 OLED)",
        mount="THT", unit_usd=0.08, ref_offset=(0, -3.5, 0), hide_ref=True,
    )
    # 2x Bottom M2 standoff holes for standard 27.3x27.8mm SSD1306 OLED (23.8mm X pitch, 23.3mm below J_OLED row)
    # Eliminates cantilever wobble while leaving bottom strip F.Cu component-free for universal foam/enclosure cradle!
    for idx, (ox, oy) in enumerate([(61.91, 61.8), (85.71, 61.8)], start=5):
        add_fp(
            "MountingHole:MountingHole_2.2mm_M2", f"H{idx}", "M2_OLED_2.2mm", ox, oy, 0.0, {},
            hide_ref=True, include_bom=False, include_cpl=False,
        )
        pts_m2 = " ".join(
            f"(xy {r4(ox + 2.3 * math.cos(2 * math.pi * a / 16))} {r4(oy + 2.3 * math.sin(2 * math.pi * a / 16))})"
            for a in range(16)
        )
        zones.append(
            f'\t(zone (net 0) (net_name "") (layers "F.Cu" "B.Cu") (uuid "{uid(f"ko_m2_{idx}")}")\n'
            f'\t\t(hatch edge 0.5)\n'
            f'\t\t(connect_pads (clearance 0))\n'
            f'\t\t(min_thickness 0.25)\n'
            f'\t\t(keepout (tracks not_allowed) (vias not_allowed) (pads allowed) (copperpour not_allowed) (footprints allowed))\n'
            f'\t\t(polygon (pts {pts_m2}))\n'
            f'\t)'
        )
    # Unmistakable OLED pinout silkscreen + 27.3 x 27.8 mm module outline (centered at X=73.81)!
    gr_text("GND", 70.00, 41.8, 0.85, 0.14, rot=90)
    gr_text("3V3", 72.54, 41.8, 0.85, 0.14, rot=90)
    gr_text("SCL", 75.08, 41.8, 0.85, 0.14, rot=90)
    gr_text("SDA", 77.62, 41.8, 0.85, 0.14, rot=90)
    gr_text("J_OLED: 0.96in SSD1306", 73.81, 48.0, 1.0, 0.16)
    gr_text("GND - 3V3 - SCL - SDA", 73.81, 51.2, 0.95, 0.15)
    gr_text("M2 STANDOFFS (23.8mm)", 73.81, 54.4, 0.82, 0.13)
    # Dashed OLED module outline (27.3 x 27.8 mm: X=60.16..87.46, Y=36.5..64.3)
    for (x1, y1, x2, y2) in [(60.16, 36.5, 87.46, 36.5), (87.46, 36.5, 87.46, 64.3), (87.46, 64.3, 60.16, 64.3), (60.16, 64.3, 60.16, 36.5)]:
        gr_line(x1, y1, x2, y2, "F.SilkS", 0.12, "dash")

    r2_pos = (94.0, 38.5, 90.0)
    r3_pos = (96.2, 38.5, 90.0)
    add_fp(
        "Resistor_SMD:R_0805_2012Metric", "R2", "4.7k", *r2_pos,
        {"1": nt("+3V3"), "2": nt("OLED_SCL")},
        lcsc="C17673", mpn="0805W8F4701T5E", comment="4.7k 1% 0805 I2C Pull-Up Resistor (Basic)",
        unit_usd=0.005, hide_ref=True,
    )
    add_fp(
        "Resistor_SMD:R_0805_2012Metric", "R3", "4.7k", *r3_pos,
        {"1": nt("+3V3"), "2": nt("OLED_SDA")},
        lcsc="C17673", mpn="0805W8F4701T5E", comment="4.7k 1% 0805 I2C Pull-Up Resistor (Basic)",
        unit_usd=0.005, hide_ref=True,
    )
    gr_text("R2/R3", 95.1, 41.8, 0.80, 0.13)

    # 7. Front-Right Ergonomic Controls: SW_ENC (18mm knob clearance!), SW_MODE, SW_STEP + 5x RC Debounce
    # SW_ENC shaft center at (61.0, 76.5) -> 18mm Ø knob (R=9.0) clears D16 (+6.0mm), OLED (+3.2mm), SW_MODE (+5.5mm), bottom edge (+8.5mm)!
    sw_enc_pos = (53.5, 74.0, 0.0)
    sw_mode_pos = (75.25, 72.75, 0.0)   # Switch center (78.5, 75.0)
    sw_step_pos = (85.75, 72.75, 0.0)   # Switch center (89.0, 75.0) — 10.5mm pitch, +8.75mm clear of H4 M3 keepout!

    add_fp(
        "Rotary_Encoder:RotaryEncoder_Alps_EC11E-Switch_Vertical_H20mm",
        "SW_ENC", "EC11E18244A5", *sw_enc_pos,
        {"A": nt("ENC_A"), "B": nt("ENC_B"), "C": nt("GND"), "S1": nt("GND"), "S2": nt("ENC_SW_N"), "MP": nt("GND")},
        lcsc="C255515", mpn="EC11E18244A5", comment="Alps EC11 Rotary Encoder w/ Push Switch (THT)",
        mount="THT", unit_usd=0.85, ref_offset=(7.5, -5.2, 0), hide_ref=True,
    )
    # 18.0mm diameter knob clearance envelope on F.Fab (for enclosure CAD & assembly review)
    gr_circle(61.0, 76.5, 9.0, "F.Fab", 0.15, "dash")
    gr_text("ENCODER / RELU", 61.0, 88.2, 1.0, 0.16)

    add_fp(
        "Button_Switch_THT:SW_PUSH_6mm", "SW_MODE", "BTN_MODE", *sw_mode_pos,
        {"1": nt("BTN_MODE_N"), "2": nt("GND")},
        lcsc="C111609", mpn="TS-1102-5016", comment="6x6x5mm Tactile Pushbutton Switch (THT)",
        mount="THT", unit_usd=0.05, hide_ref=True,
    )
    gr_text("MODE", 78.5, 69.8, 1.05, 0.17)

    add_fp(
        "Button_Switch_THT:SW_PUSH_6mm", "SW_STEP", "BTN_STEP", *sw_step_pos,
        {"1": nt("BTN_STEP_N"), "2": nt("GND")},
        lcsc="C111609", mpn="TS-1102-5016", comment="6x6x5mm Tactile Pushbutton Switch (THT)",
        mount="THT", unit_usd=0.05, hide_ref=True,
    )
    gr_text("STEP", 89.0, 69.8, 1.05, 0.17)

    # Pull-ups R4..R8 (10k) and debounce caps C18..C22 (100nF)
    rc_specs = [
        ("R4", "C18", "ENC_A",      52.0, 46.5, 52.0, 49.3),
        ("R5", "C19", "ENC_B",      52.0, 52.5, 52.0, 55.3),
        ("R6", "C20", "ENC_SW_N",   52.0, 58.5, 52.0, 61.3),
        ("R7", "C21", "BTN_MODE_N", 76.0, 81.8, 76.0, 84.6),
        ("R8", "C22", "BTN_STEP_N", 83.5, 81.8, 83.5, 84.6),
    ]
    for rref, cref, net, rx, ry, cx, cy in rc_specs:
        # R: Pad 1 (left)=+3V3, Pad 2 (right)=net; C (rot=180): Pad 1 (right)=net, Pad 2 (left)=GND (matches schematic!)
        add_fp(
            "Resistor_SMD:R_0805_2012Metric", rref, "10k", rx, ry, 0.0,
            {"1": nt("+3V3"), "2": nt(net)},
            lcsc="C17414", mpn="0805W8F1002T5E", comment="10k 1% 0805 Pull-Up Resistor (Basic)",
            unit_usd=0.005, hide_ref=True,
        )
        add_fp(
            "Capacitor_SMD:C_0805_2012Metric", cref, "100nF", cx, cy, 180.0,
            {"1": nt(net), "2": nt("GND")},
            lcsc="C49678", mpn="CC0805KRX7R9BB104", comment="100nF 50V X7R 0805 Capacitor (Basic)",
            unit_usd=0.006, hide_ref=True,
        )

    # Bottom silkscreen title & open-source metadata
    gr_text("MINI MXFP4 TENSOR SOC CARRIER REV 1.1", 49.0, 46.0, 1.6, 0.25, layer="B.SilkS", justify="mirror")
    gr_text("TANG NANO 20K (GW2AR-18C) | 4x4 SYSTOLIC CORE", 49.0, 50.0, 1.1, 0.18, layer="B.SilkS", justify="mirror")

    # -------------------------------------------------------------------------
    # C. Clean Octilinear Copper Routing (F.Cu Signals & Power, B.Cu Solid GND + Short Bridges)
    # -------------------------------------------------------------------------
    def j6_pin(p: int) -> tuple[float, float]:
        return fp_pad_world(*J6_POS, 0.0, (p - 1) * 2.54)

    def j5_pin(p: int) -> tuple[float, float]:
        return fp_pad_world(*J5_POS, 0.0, (p - 1) * 2.54)

    def joled_pin(p: int) -> tuple[float, float]:
        return fp_pad_world(*JOLED_POS, 0.0, (p - 1) * 2.54)

    # --- 1. +5V POWER DISTRIBUTION (0.50..0.80 mm wide!) ---
    j6_5v = j6_pin(1)
    r9_p1 = fp_pad_world(33.0, 6.8, 0.0, -0.9125, 0.0)
    r9_p2 = fp_pad_world(33.0, 6.8, 0.0, +0.9125, 0.0)
    d17_k = fp_pad_world(33.0, 3.8, 0.0, -0.9375, 0.0)
    d17_a = fp_pad_world(33.0, 3.8, 0.0, +0.9375, 0.0)
    cbulk_p = fp_pad_world(*cbulk_pos, -2.8, 0.0)
    cbulk_n = fp_pad_world(*cbulk_pos, +2.8, 0.0)
    u2_p1 = fp_pad_world(*u2_pos, -1.1375, -0.95)  # /OE -> GND
    u2_p2 = fp_pad_world(*u2_pos, -1.1375, 0.0)    # A -> LED_DATA_3V3
    u2_p3 = fp_pad_world(*u2_pos, -1.1375, +0.95)  # GND
    u2_p4 = fp_pad_world(*u2_pos, +1.1375, +0.95)  # Y -> LED_DATA_5V_RAW
    u2_p5 = fp_pad_world(*u2_pos, +1.1375, -0.95)  # VCC -> +5V
    c17_p1 = fp_pad_world(*c17_pos, -0.95, 0.0)    # rot=270: (28.5, 36.25) -> +5V (TOP!)
    c17_p2 = fp_pad_world(*c17_pos, +0.95, 0.0)    # rot=270: (28.5, 38.15) -> GND (BOT!)

    # Main +5V trunk along Y=9.5 (strictly orthogonal, clears J6 Y>=10.27 & +3V3 Y=8.2!)
    poly_route([j6_5v, (46.57, 9.5), (32.0875, 9.5), r9_p1], "+5V", 0.50, "F.Cu")
    poly_route([(32.0875, 9.5), (16.5, 9.5), (16.5, 4.2)], "+5V", 0.60, "F.Cu")  # to TP2 (+5V)
    # Main +5V vertical trunk down X=9.7 to C_BULK (+) at (9.7, 37.2)
    poly_route([(16.5, 9.5), (9.7, 9.5), cbulk_p], "+5V", 0.80, "F.Cu")
    # C_BULK (+) -> +5V rail ABOVE U2 at Y=33.8 -> U2.5 & C17.1
    poly_route([cbulk_p, (9.7, 33.8), (25.6375, 33.8), u2_p5], "+5V", 0.50, "F.Cu")
    poly_route([u2_p5, c17_p1], "+5V", 0.50, "F.Cu")

    # Feed all 4 LED rows straight down X=7.2 (100% uniform, clears H3 (5,89) keepout by +1.6mm!)
    poly_route([cbulk_p, (7.2, 37.2), (7.2, LED_ROWS[0] + 5.55)], "+5V", 0.80, "F.Cu")
    for r in range(4):
        ly = LED_ROWS[r]
        rail_y = ly + 5.55
        if r == 0:
            poly_route([(7.2, rail_y), (LED_COLS[3] + 2.45, rail_y)], "+5V", 0.60, "F.Cu")
        else:
            prev_ry = LED_ROWS[r - 1] + 5.55
            poly_route([(7.2, prev_ry), (7.2, rail_y), (LED_COLS[3] + 2.45, rail_y)], "+5V", 0.60, "F.Cu")
        for c in range(4):
            lx = LED_COLS[c]
            cap_5v = (lx + 0.95, ly + 4.1)
            led_5v = (lx + 2.45, ly + 1.65)
            poly_route([(lx + 0.95, rail_y), cap_5v], "+5V", 0.50, "F.Cu")
            poly_route([(lx + 2.45, rail_y), (lx + 2.45, ly + 4.1), led_5v], "+5V", 0.50, "F.Cu")
            # Local GND drops right into solid B.Cu GND plane
            gnd_drop(lx - 0.95, ly + 4.1, lx - 2.3, ly + 4.1, 0.30)
            gnd_drop(lx - 2.45, ly - 1.65, lx - 2.45, ly - 3.0, 0.30)

    # Power LED 5V (R9.2 -> D17.2, D17.1 -> GND)
    poly_route([r9_p2, (33.9375, 6.8), d17_a], "LED_5V_A", 0.25, "F.Cu")
    gnd_drop(*d17_k, 30.8, 3.8, 0.30)

    # C_BULK (-), U2.1 (/OE), U2.3 (GND), C17.2 (GND), TP1 (GND) -> GND vias!
    gnd_drop(*cbulk_n, 17.0, 37.2, 0.40)
    gnd_drop(*u2_p1, 23.3625, 35.1, 0.25)
    gnd_drop(*u2_p3, 23.3625, 39.3, 0.25)
    gnd_drop(*c17_p2, 28.5, 39.6, 0.30)
    gnd_drop(13.0, 4.2, 13.0, 2.5, 0.30)  # TP1 GND

    # --- 2. LED DATA CHAIN (3.3V -> U2 -> 330R -> D1..D16 ROW-MAJOR!) ---
    j6_ld = j6_pin(3)
    # Enter U2.2 (23.3625, 37.2) cleanly from LEFT at X=20.5, hopping under +5V (Y=33.8) via B.Cu!
    poly_route([j6_ld, (51.65, 14.5), (20.5, 14.5), (20.5, 32.0)], "LED_DATA_3V3", 0.25, "F.Cu")
    via(20.5, 32.0, "LED_DATA_3V3")
    seg(20.5, 32.0, 20.5, 37.2, "LED_DATA_3V3", 0.25, "B.Cu")
    via(20.5, 37.2, "LED_DATA_3V3")
    seg(20.5, 37.2, u2_p2[0], u2_p2[1], "LED_DATA_3V3", 0.25, "F.Cu")
    # Tap LED_DATA_3V3 up to TP4 (23.5, 4.2) via B.Cu under +5V(Y=9.5) and +3V3!
    poly_route([(23.5, 14.5), (23.5, 11.2)], "LED_DATA_3V3", 0.25, "F.Cu")
    via(23.5, 11.2, "LED_DATA_3V3")
    seg(23.5, 11.2, 23.5, 5.8, "LED_DATA_3V3", 0.25, "B.Cu")
    via(23.5, 5.8, "LED_DATA_3V3")
    seg(23.5, 5.8, 23.5, 4.2, "LED_DATA_3V3", 0.25, "F.Cu")

    # U2.4 (Y, 25.6375, 38.15) -> R1.1 (32.5875, 37.2) via B.Cu under C17.2!
    r1_p1 = fp_pad_world(*r1_pos, -0.9125, 0.0)
    r1_p2 = fp_pad_world(*r1_pos, +0.9125, 0.0)
    seg(u2_p4[0], u2_p4[1], 26.3, 38.15, "LED_DATA_5V_RAW", 0.25, "F.Cu")
    via(26.3, 38.15, "LED_DATA_5V_RAW")
    poly_route([(26.3, 38.15), (26.3, 40.8), (31.0, 40.8), (31.0, 37.2)], "LED_DATA_5V_RAW", 0.25, "B.Cu")
    via(31.0, 37.2, "LED_DATA_5V_RAW")
    seg(31.0, 37.2, r1_p1[0], r1_p1[1], "LED_DATA_5V_RAW", 0.25, "F.Cu")

    # R1.2 (34.41, 37.2) -> D1.DIN (11.05, 50.65) on F.Cu + clean B.Cu tap straight up to TP5 (27.0, 4.2)!
    poly_route([r1_p2, (36.0, 37.2), (36.0, 42.6), (9.0, 42.6), (9.0, 50.65), (11.05, 50.65)], "LED_DIN_0", 0.25, "F.Cu")
    via(36.0, 37.2, "LED_DIN_0")
    poly_route([(36.0, 37.2), (36.0, 16.5), (27.0, 16.5), (27.0, 5.8)], "LED_DIN_0", 0.25, "B.Cu")
    via(27.0, 5.8, "LED_DIN_0")
    seg(27.0, 5.8, 27.0, 4.2, "LED_DIN_0", 0.25, "F.Cu")

    # Within-row DOUT -> DIN hops (45-deg Z-step on F.Cu) + uniform row-to-row returns on B.Cu at Y = ly + 5.7!
    for r in range(4):
        ly = LED_ROWS[r]
        for c in range(3):
            idx0 = r * 4 + c
            x_out = LED_COLS[c] + 2.45
            y_out = ly - 1.65
            x_in = LED_COLS[c + 1] - 2.45
            y_in = ly + 1.65
            xm = (x_out + x_in) / 2.0
            poly_route([(x_out, y_out), (xm - 1.0, y_out), (xm + 1.0, y_in), (x_in, y_in)], f"LED_DIN_{idx0 + 1}", 0.25, "F.Cu")
        if r < 3:
            idx_next = (r + 1) * 4
            net_next = f"LED_DIN_{idx_next}"
            x_out, y_out = LED_COLS[3] + 2.45, ly - 1.65
            x_in, y_in = LED_COLS[0] - 2.45, LED_ROWS[r + 1] + 1.65
            ret_y = ly + 5.7  # 54.7, 64.7, 74.7 -> 1.3mm clear of next row GND vias (56.0, 66.0, 76.0)!
            seg(x_out, y_out, 47.5, y_out, net_next, 0.25, "F.Cu")
            via(47.5, y_out, net_next)
            poly_route([(47.5, y_out), (47.5, ret_y), (9.2, ret_y), (9.2, y_in)], net_next, 0.25, "B.Cu")
            via(9.2, y_in, net_next)
            seg(9.2, y_in, x_in, y_in, net_next, 0.25, "F.Cu")

    # --- 3. +3V3 POWER RAIL (0.50..0.60 mm!) ---
    j6_3v3 = j6_pin(16)      # (84.67, 11.12)
    j5_3v3 = j5_pin(19)      # (92.29, 31.44)
    joled_3v3 = joled_pin(2) # (72.54, 38.50)
    r2_p1 = fp_pad_world(*r2_pos, -0.9125, 0.0)  # (94.0, 39.4125)
    r2_p2 = fp_pad_world(*r2_pos, +0.9125, 0.0)  # (94.0, 37.5875)
    r3_p1 = fp_pad_world(*r3_pos, -0.9125, 0.0)  # (96.2, 39.4125)
    r3_p2 = fp_pad_world(*r3_pos, +0.9125, 0.0)  # (96.2, 37.5875)
    r10_p1 = fp_pad_world(38.0, 6.8, 0.0, -0.9125, 0.0)
    r10_p2 = fp_pad_world(38.0, 6.8, 0.0, +0.9125, 0.0)
    d18_k = fp_pad_world(38.0, 3.8, 0.0, -0.9375, 0.0)
    d18_a = fp_pad_world(38.0, 3.8, 0.0, +0.9375, 0.0)

    poly_route([j6_3v3, (84.67, 27.5), (92.29, 27.5), j5_3v3], "+3V3", 0.60, "F.Cu")
    poly_route([j5_3v3, (92.29, 40.6), (94.0, 40.6), r2_p1], "+3V3", 0.50, "F.Cu")
    poly_route([r2_p1, r3_p1], "+3V3", 0.50, "F.Cu")
    poly_route([(92.29, 34.5), (72.54, 34.5), joled_3v3], "+3V3", 0.60, "F.Cu")
    poly_route([(72.54, 34.5), (49.2, 34.5), (49.2, 58.5)], "+3V3", 0.60, "F.Cu")
    for rx, ry in [(52.0, 46.5), (52.0, 52.5), (52.0, 58.5)]:
        rp1 = fp_pad_world(rx, ry, 0.0, -0.9125, 0.0)
        seg(49.2, ry, rp1[0], rp1[1], "+3V3", 0.40, "F.Cu")
    # Route +3V3 cleanly below H5 (Y=64.1) & between SW_ENC S2 (68.0) and SW_MODE (75.25) -> R7.1!
    poly_route([(49.2, 58.5), (49.2, 66.0), (72.2, 66.0), (72.2, 81.8), (75.0875, 81.8)], "+3V3", 0.50, "F.Cu")
    # Bridge +3V3 from R7.1 (75.0875, 81.8) -> R8.1 (82.5875, 81.8) via B.Cu at Y=80.2
    poly_route([(75.0875, 81.8), (75.0875, 80.2)], "+3V3", 0.40, "F.Cu")
    via(75.0875, 80.2, "+3V3")
    seg(75.0875, 80.2, 82.5875, 80.2, "+3V3", 0.40, "B.Cu")
    via(82.5875, 80.2, "+3V3")
    seg(82.5875, 80.2, 82.5875, 81.8, "+3V3", 0.40, "F.Cu")

    # Top +3V3 to R10.1 & TP3 (20.0, 4.2)
    poly_route([j6_3v3, (84.67, 8.2), (37.0875, 8.2), r10_p1], "+3V3", 0.50, "F.Cu")
    via(37.0875, 8.2, "+3V3")
    poly_route([(37.0875, 8.2), (37.0875, 1.8), (20.0, 1.8), (20.0, 5.8)], "+3V3", 0.40, "B.Cu")
    via(20.0, 5.8, "+3V3")
    seg(20.0, 5.8, 20.0, 4.2, "+3V3", 0.40, "F.Cu")
    poly_route([r10_p2, (38.9375, 6.8), d18_a], "LED_3V3_A", 0.25, "F.Cu")
    gnd_drop(*d18_k, 35.6, 3.8, 0.30)

    # --- 4. OLED I2C SIGNALS (OLED_SCL, OLED_SDA) — Zero Pad Hits & Zero Crossings! ---
    j6_scl = j6_pin(17)      # (87.21, 11.12)
    j6_sda = j6_pin(18)      # (89.75, 11.12)
    joled_scl = joled_pin(3) # (75.08, 38.50)
    joled_sda = joled_pin(4) # (77.62, 38.50)

    poly_route([j6_scl, (87.21, 24.5), (85.94, 25.8)], "OLED_SCL", 0.25, "F.Cu")
    via(85.94, 25.8, "OLED_SCL")
    poly_route([(85.94, 25.8), (85.94, 36.2), (75.08, 36.2), joled_scl], "OLED_SCL", 0.25, "B.Cu")
    via(85.94, 36.2, "OLED_SCL")
    seg(85.94, 36.2, 90.4, 36.2, "OLED_SCL", 0.25, "F.Cu")
    via(90.4, 36.2, "OLED_SCL")
    seg(90.4, 36.2, 94.0, 36.2, "OLED_SCL", 0.25, "B.Cu")
    via(94.0, 36.2, "OLED_SCL")
    seg(94.0, 36.2, r2_p2[0], r2_p2[1], "OLED_SCL", 0.25, "F.Cu")

    poly_route([j6_sda, (89.75, 24.5), (88.48, 25.8)], "OLED_SDA", 0.25, "F.Cu")
    via(88.48, 25.8, "OLED_SDA")
    poly_route([(88.48, 25.8), (88.48, 37.3), (77.62, 37.3), joled_sda], "OLED_SDA", 0.25, "B.Cu")
    poly_route([(88.48, 37.3), (96.2, 37.3), (96.2, 35.8)], "OLED_SDA", 0.25, "B.Cu")
    via(96.2, 35.8, "OLED_SDA")
    seg(96.2, 35.8, r3_p2[0], r3_p2[1], "OLED_SDA", 0.25, "F.Cu")

    # --- 5. FRONT-PANEL CONTROLS (Cleanly clear of H5/H6 OLED M2 keepouts & H4 M3 keepout!) ---
    enc_a_pad  = fp_pad_world(*sw_enc_pos, 0.0, 0.0)    # (53.5, 74.0)
    enc_b_pad  = fp_pad_world(*sw_enc_pos, 0.0, 5.0)    # (53.5, 79.0)
    enc_s2_pad = fp_pad_world(*sw_enc_pos, 14.5, 0.0)   # (68.0, 74.0)

    poly_route([j5_pin(1), (46.57, 36.0), (54.5, 36.0), (54.5, 47.9), (54.5, 72.7), enc_a_pad], "ENC_A", 0.25, "B.Cu")
    via(54.5, 47.9, "ENC_A")
    poly_route([(54.5, 47.9), (52.9125, 47.9), (52.9125, 46.5)], "ENC_A", 0.25, "F.Cu")
    poly_route([(52.9125, 47.9), (52.95, 49.3)], "ENC_A", 0.25, "F.Cu")

    poly_route([j5_pin(2), (49.11, 35.2), (55.5, 35.2), (55.5, 53.9), (55.5, 77.7), enc_b_pad], "ENC_B", 0.25, "B.Cu")
    via(55.5, 53.9, "ENC_B")
    poly_route([(55.5, 53.9), (52.9125, 53.9), (52.9125, 52.5)], "ENC_B", 0.25, "F.Cu")
    poly_route([(52.9125, 53.9), (52.95, 55.3)], "ENC_B", 0.25, "F.Cu")

    poly_route([j5_pin(3), (51.65, 34.4), (56.5, 34.4), (56.5, 59.9), (56.5, 67.8), (68.0, 67.8), enc_s2_pad], "ENC_SW_N", 0.25, "B.Cu")
    via(56.5, 59.9, "ENC_SW_N")
    poly_route([(56.5, 59.9), (52.9125, 59.9), (52.9125, 58.5)], "ENC_SW_N", 0.25, "F.Cu")
    poly_route([(52.9125, 59.9), (52.95, 61.3)], "ENC_SW_N", 0.25, "F.Cu")

    gnd_drop(51.05, 49.3, 51.05, 50.8, 0.25)
    gnd_drop(51.05, 55.3, 51.05, 56.8, 0.25)
    gnd_drop(51.05, 61.3, 51.05, 62.8, 0.25)

    # BTN_MODE_N: THT J5-8 -> safely clears H5 right keepout (64.2) at X=67.0 -> SW_MODE -> center X=78.5 -> R7.2 & C21.1
    swm_1a, swm_1b = (75.25, 72.75), (81.75, 72.75)
    poly_route([j5_pin(8), (64.35, 45.0), (67.0, 47.65), (67.0, 66.8), (75.25, 66.8), swm_1a, swm_1b], "BTN_MODE_N", 0.25, "B.Cu")
    seg(*swm_1a, *swm_1b, "BTN_MODE_N", 0.25, "F.Cu")
    poly_route([swm_1a, (78.5, 72.75), (78.5, 81.8), (76.9125, 81.8), (76.95, 84.6)], "BTN_MODE_N", 0.25, "F.Cu")
    gnd_drop(75.05, 84.6, 73.7, 84.6, 0.25)

    # BTN_STEP_N: THT J5-9 -> cleanly clears H5 & H6 (Y=64.1) at X=68.5/Y=65.8 -> SW_STEP -> center X=89.0 -> R8.2 & C22.1
    sws_1a, sws_1b = (85.75, 72.75), (92.25, 72.75)
    poly_route([j5_pin(9), (66.89, 44.0), (68.5, 45.6), (68.5, 65.8), (85.75, 65.8), sws_1a, sws_1b], "BTN_STEP_N", 0.25, "B.Cu")
    seg(*sws_1a, *sws_1b, "BTN_STEP_N", 0.25, "F.Cu")
    poly_route([sws_1a, (89.0, 72.75), (89.0, 80.0), (85.8, 80.0), (85.8, 81.8), (84.4125, 81.8), (84.45, 84.6)], "BTN_STEP_N", 0.25, "F.Cu")
    gnd_drop(82.55, 84.6, 81.2, 84.6, 0.25)

    # -------------------------------------------------------------------------
    # D. Solid Bottom Copper GND Plane (B.Cu Pour with Thermal Reliefs)
    # -------------------------------------------------------------------------
    m = 0.55  # >= 0.50 mm edge clearance
    zones.append(
        f'\t(zone (net {NET_ID["GND"]}) (net_name "GND") (layer "B.Cu") (uuid "{uid("gnd_zone")}")\n'
        f'\t\t(hatch edge 0.5)\n'
        f'\t\t(connect_pads (clearance 0.25))\n'
        f'\t\t(min_thickness 0.25)\n'
        f'\t\t(filled_areas_thickness no)\n'
        f'\t\t(fill yes (thermal_gap 0.3) (thermal_bridge_width 0.4))\n'
        f'\t\t(polygon (pts (xy {r4(m)} {r4(m)}) (xy {r4(BOARD_W - m)} {r4(m)}) '
        f'(xy {r4(BOARD_W - m)} {r4(BOARD_H - m)}) (xy {r4(m)} {r4(BOARD_H - m)})))\n'
        f'\t)'
    )

    # Assemble full KiCad 10 .kicad_pcb file
    net_defs = "\n".join(f'\t(net {i} "{name}")' for i, name in enumerate(NET_NAMES))
    pcb_text = (
        f'(kicad_pcb\n'
        f'\t(version 20260206)\n'
        f'\t(generator "build_carrier_pcb")\n'
        f'\t(generator_version "1.0")\n'
        f'\t(general (thickness 1.6) (legacy_teardrops no))\n'
        f'\t(paper "A4")\n'
        f'\t(title_block\n'
        f'\t\t(title "Mini MXFP4 Tensor SoC — Tang Nano 20K Carrier PCB")\n'
        f'\t\t(date "2026-12-26")\n'
        f'\t\t(rev "1.1")\n'
        f'\t)\n'
        f'\t(layers\n'
        f'\t\t(0 "F.Cu" signal)\n'
        f'\t\t(2 "B.Cu" signal)\n'
        f'\t\t(9 "F.Adhes" user "F.Adhesive")\n'
        f'\t\t(11 "B.Adhes" user "B.Adhesive")\n'
        f'\t\t(13 "F.Paste" user)\n'
        f'\t\t(15 "B.Paste" user)\n'
        f'\t\t(5 "F.SilkS" user "F.Silkscreen")\n'
        f'\t\t(7 "B.SilkS" user "B.Silkscreen")\n'
        f'\t\t(1 "F.Mask" user)\n'
        f'\t\t(3 "B.Mask" user)\n'
        f'\t\t(17 "Dwgs.User" user "User.Drawings")\n'
        f'\t\t(19 "Cmts.User" user "User.Comments")\n'
        f'\t\t(21 "Eco1.User" user "User.Eco1")\n'
        f'\t\t(23 "Eco2.User" user "User.Eco2")\n'
        f'\t\t(25 "Edge.Cuts" user)\n'
        f'\t\t(27 "Margin" user)\n'
        f'\t\t(31 "F.CrtYd" user "F.Courtyard")\n'
        f'\t\t(29 "B.CrtYd" user "B.Courtyard")\n'
        f'\t\t(35 "F.Fab" user)\n'
        f'\t\t(33 "B.Fab" user)\n'
        f'\t)\n'
        f'\t(setup\n'
        f'\t\t(pad_to_mask_clearance 0.05)\n'
        f'\t\t(allow_soldermask_bridges_in_footprints no)\n'
        f'\t\t(pcbplotparams (layerselection 0x00010fc_ffffffff) (plot_on_all_layers_selection 0x0000000_00000000))\n'
        f'\t)\n'
        f'{net_defs}\n'
        + "\n".join(footprints) + "\n"
        + "\n".join(graphics) + "\n"
        + "\n".join(tracks) + "\n"
        + "\n".join(vias) + "\n"
        + "\n".join(zones) + "\n"
        + ")\n"
    )
    return pcb_text, bom_rows, cpl_rows


def write_bom_and_cpl(bom_rows: list[dict], cpl_rows: list[dict]):
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    # Group BOM by (LCSC, Footprint, Comment)
    grouped: dict[tuple[str, str, str, str, str, float], list[str]] = {}
    for row in bom_rows:
        key = (row["Comment"], row["Footprint"], row["LCSC Part #"], row["MPN"], row["Mount"], row["UnitUSD"])
        grouped.setdefault(key, []).append(row["Designator"])

    bom_path = EXPORT_DIR / "bom.csv"
    total_parts_usd = 0.0
    with bom_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Comment", "Designator", "Footprint", "LCSC Part Number", "MPN", "Qty", "Mount", "Est Unit USD", "Est Ext USD"])
        for (comment, fp, lcsc, mpn, mount, unit_usd), refs in grouped.items():
            ext_usd = unit_usd * len(refs)
            total_parts_usd += ext_usd
            w.writerow([comment, ",".join(refs), fp, lcsc, mpn, len(refs), mount, f"{unit_usd:.3f}", f"{ext_usd:.2f}"])
        # Optional plug-in module note row (DNP on PCB — buyer plugs into J_OLED)
        w.writerow([
            "Optional 0.96in SSD1306 I2C OLED Module (DNP — uncheck on JLCPCB BOM import; GND-VCC-SCL-SDA pin order! 27.3x27.8mm, M2 holes)",
            "MOD_OLED (plugs into J_OLED + H5/H6)", "0.96in_OLED_4Pin", "N/A (Amazon/AliExpress)",
            "SSD1306-0.96-GND-VCC-SCL-SDA", "1 (Optional)", "DNP / Socketed", "3.000", "3.00",
        ])

    cpl_path = EXPORT_DIR / "cpl.csv"
    with cpl_path.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["Designator", "Val", "Package", "Mid X", "Mid Y", "Rotation", "Layer"])
        for row in cpl_rows:
            w.writerow([row["Designator"], row["Val"], row["Package"], row["Mid X"], row["Mid Y"], row["Rotation"], row["Layer"]])

    print(f"Wrote {bom_path} ({len(bom_rows)} components, est parts cost ${total_parts_usd:.2f}/board) & {cpl_path} ({len(cpl_rows)} SMT placements)")


def main():
    import sys
    sch_only = "--sch-only" in sys.argv
    PCB_DIR.mkdir(parents=True, exist_ok=True)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)

    pro_path = PCB_DIR / "mxfp4_carrier.kicad_pro"
    sch_path = PCB_DIR / "mxfp4_carrier.kicad_sch"
    pcb_path = PCB_DIR / "mxfp4_carrier.kicad_pcb"

    sch_path.write_text(build_kicad_sch(), encoding="utf-8")
    if sch_only:
        print(f"Updated schematic only: {sch_path}")
        return

    pro_path.write_text(json.dumps(build_kicad_pro(), indent=2) + "\n", encoding="utf-8")
    pcb_text, bom_rows, cpl_rows = build_kicad_pcb_and_bom()
    pcb_path.write_text(pcb_text, encoding="utf-8")
    write_bom_and_cpl(bom_rows, cpl_rows)
    print(f"Generated:\n  {pro_path}\n  {sch_path}\n  {pcb_path}")


if __name__ == "__main__":
    main()
