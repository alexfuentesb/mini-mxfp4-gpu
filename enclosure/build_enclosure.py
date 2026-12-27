"""
build_enclosure.py — Parametric Desktop Console Enclosure for Mini MXFP4 Tensor SoC (Rev 1.2)

Executes inside FreeCAD (OpenCASCADE B-Rep kernel) via `freecad_execute_python` or `freecadcmd`.

Architecture: Two-Tier Architectural Desktop Console ("Split-Terrace Compute Bay")
  - Coordinate Frame: 1:1 with `pcb/export/mxfp4_carrier.step`
      * X = [0.0 .. 98.0] mm  (Carrier PCB width)
      * Y = [-94.0 .. 0.0] mm (Y = -94.0 Front edge, Y = 0.0 Rear edge)
      * Z = 0.0 mm            (Carrier PCB bottom face; top face = +1.60 mm)
  - Front Console Deck (Y = -97.5 .. -33.6, Z_top = +19.8 mm):
      * 4x4 Opaque Optical Light-Baffle Grid (Z = 1.65/3.50 .. 16.75 mm) + Fitted-Cap Frosted Diffuser
      * Framed 0.96" SSD1306 OLED Bezel Window aligned to exact 21.74 x 10.86 mm Active Area
        (+1.11 mm ceiling clearance over foam tape + glass, +1.16 mm over top-side header solder tails)
      * EC11E18244A5 Non-Threaded Bushing Aperture (Ø8.4 mm) + Ø19.4-21.0 mm Dial Halo + Printable 17.5 mm Knob
      * 6.80 mm Deep Guided Squircle Tactile Chimneys for MODE and STEP (< 4.2 deg tilt, captive flange)
      * Crisp FDM-tuned geometric recessed legends (MXFP4, MODE, STEP, A >, W v — 0.50 mm uniform stroke)
  - Rear Showcased Compute Bay (Y = -33.6 .. +3.5):
      * Low left/right port saddle walls (Z = 8.2 mm) with sculpted 45-deg chamfer ramps giving 100%
        unobstructed straight-in access for both bulky USB-C and full-size HDMI cable boots
      * Protective rear backstop spine (Z = 14.5 mm) + 45-deg rear snap-catch detent retention
  - Zero-Support FDM DFM (0.4 mm nozzle, 0.20 mm layer height) + Automated OpenCASCADE Interference Audit
"""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
import xml.etree.ElementTree as ET
import zipfile

import FreeCAD
import Import
import Mesh
import MeshPart
import Part
from FreeCAD import Vector

# =============================================================================
# 1. Ground-Truth Mechanical Parameters (Derived from mxfp4_carrier.step & Datasheets)
# =============================================================================
SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parent
PCB_STEP_PATH = REPO_ROOT / "pcb" / "export" / "mxfp4_carrier.step"
EXPORT_DIR = SCRIPT_DIR / "export"
RENDER_DIR = Path(
    os.environ.get(
        "MXFP4_RENDER_MESH_DIR",
        str(SCRIPT_DIR / "_render_meshes"),
    )
)

# Carrier PCB Rev 1.1 exact outline (STEP coordinates: Y_step = -Y_kicad)
PCB_W = 98.0
PCB_H = 94.0
PCB_THK = 1.60
PCB_CORNER_R = 2.0

# Outer Enclosure Footprint
PCB_GAP_XY = 0.35        # Radial clearance around PCB for clean drop-in fit
WALL_THK = 3.15          # 3.15 mm walls (~8 perimeters @ 0.4 mm nozzle — rock solid!)
OUT_X0 = -(PCB_GAP_XY + WALL_THK)         # -3.50 mm
OUT_X1 = PCB_W + PCB_GAP_XY + WALL_THK    # 101.50 mm  (Total W = 105.0 mm)
OUT_Y0 = -PCB_H - (PCB_GAP_XY + WALL_THK) # -97.50 mm
OUT_Y1 = PCB_GAP_XY + WALL_THK            # +3.50 mm   (Total D = 101.0 mm)
OUT_R = 5.0
IN_R = 2.35              # Clears PCB R=2.0 mm cleanly

# Z-Stack Milestones (Z = 0.0 = bottom of Carrier PCB)
Z_BASE_BOT = -7.00       # Flat print-bed floor bottom
Z_BASE_CAVITY = -4.50    # 2.50 mm base floor; 4.50 mm clear under PCB (pins reach -1.91 mm -> +2.59 mm clear)
Z_PCB_BOT = 0.00
Z_PCB_TOP = 1.60
Z_SADDLE_TOP = 8.20      # Left/Right port saddle walls (clears USB-C/HDMI boots by >= 2.2 mm!)
Z_RABBET_BOT = 8.60      # Stepped interlocking rabbet lower seat on base_tray
Z_TOP_SKIRT_BOT = 8.75   # +0.15 mm Z clearance above base_tray rabbet seat (0.00 mm³ overlap!)
Z_BASE_FRONT_TOP = 10.20 # Base rim height around front console deck
Z_REAR_SPINE_TOP = 14.50 # Rear protective spine behind Tang Nano 20K (Y = +0.35..+3.50)
Z_BAFFLE_TOP = 16.75     # Top of 4x4 opaque optical baffle grid (+1.40 mm deck raise for real OLED foam & solder tails)
Z_DIFFUSER_BOT = 16.80   # Bottom of 0.75 mm frosted diffuser plate (wraps around led_baffle with 1.2 mm skirt)
Z_DIFFUSER_TOP = 17.60   # Top of diffuser / underside of front console top deck (+1.11 mm clear above real OLED foam+glass!)
Z_DECK_TOP = 19.80       # 2.20 mm structural front console deck (total shell height = 26.8 mm)

# Front Console / Rear Compute Bay Split Plane (clear of J5 [-32.71], C_BULK [-32.90, Z=7.0], OLED [-36.50])
Y_BULKHEAD_BACK = -33.60  # +0.89 mm clear of J5 (-32.71) and +1.05 mm clear of Tang Nano PCB (-32.55)
Y_BULKHEAD_FRONT = -35.80 # 2.20 mm bulkhead wall; +0.70 mm clear of OLED PCB top edge (-36.50)

# M3 Corner Holes H1..H4 (exact PCB coordinates)
M3_REAR = [(5.0, -5.0), (93.0, -5.0)]
M3_FRONT = [(5.0, -89.0), (93.0, -89.0)]
M3_ALL = M3_REAR + M3_FRONT

# M2 OLED Standoff Holes H5, H6
M2_OLED = [(61.91, -61.80), (85.71, -61.80)]

# 4x4 WS2812B Matrix (D1..D16 exact centers in STEP coords)
LED_COLS = [13.5, 23.5, 33.5, 43.5]
LED_ROWS = [-49.0, -59.0, -69.0, -79.0]
LED_CX = 28.50
LED_CY = -64.00

# 0.96" SSD1306 OLED (27.3 x 27.8 mm PCB: X=60.16..87.46, Y=-64.30..-36.50)
# Active pixel matrix: 21.74 x 10.86 mm, 6.37 mm below top edge -> Y=[-53.73..-42.87], center (73.81, -48.30)
OLED_CX = 73.81
OLED_AA_CX = 73.81
OLED_AA_CY = -48.30
OLED_WIN_W = 23.00       # +0.63 mm per side around 21.74 mm active area
OLED_WIN_H = 12.60       # +0.87 mm per side around 10.86 mm active area

# Alps EC11E18244A5 Rotary Encoder (non-threaded Ø7 mm bushing, 6 mm D-shaft up to Z=28.1 mm)
ENC_X = 61.00
ENC_Y = -76.50
ENC_APERTURE_D = 8.40    # Clears Ø7.0 mm non-threaded bushing & Ø6.0 mm shaft with zero rub
ENC_RING_ID = 19.40      # Crisp 0.80 mm engraved dial ring (Ø19.4..21.0) — inner surface sits 100% flat on bed!
ENC_RING_OD = 21.00

# Tactile Switches TS-1102-5016 (6x6x5 mm -> Z_stem_top = 1.60 + 5.00 = 6.60 mm ± 0.20 mm)
SW_MODE_XY = (78.50, -75.00)
SW_STEP_XY = (89.00, -75.00)
BTN_CAP_W = 7.20
BTN_CAP_R = 1.50
BTN_HOLE_W = 7.70        # +0.25 mm per side FDM sliding clearance inside 6.8 mm deep guide chimney (< 4.2 deg tilt!)
BTN_HOLE_R = 1.75
BTN_GUIDE_Z0 = 13.00     # 6.80 mm continuous guide sleeve (Z = 13.00..19.80 mm -> eliminates plunger cocking!)
BTN_FLANGE_W = 8.60      # Captive underneath Z = 13.00 mm guide chimney (cannot fall out!)
BTN_STEM_Z0 = 7.00       # +0.40 mm nominal clearance above Z=6.60 mm stem (absorbs ±0.20 switch + 0.20 FDM layer tol!)
BTN_CAP_Z1 = 21.40       # +1.60 mm nominal (+1.20 mm seated on stem) proud above Z = 19.80 mm deck


# =============================================================================
# 2. Clean OpenCASCADE B-Rep Geometry Helpers
# =============================================================================
def rect_var_r_face(
    x0: float, y0: float, x1: float, y1: float,
    r_bl: float, r_br: float, r_tr: float, r_tl: float, z: float = 0.0
) -> Part.Face:
    """Planar rectangle with independent corner radii (BL, BR, TR, TL) — guaranteed valid B-Rep!"""
    max_r = min((x1 - x0) * 0.48, (y1 - y0) * 0.48)
    r_bl = min(max(r_bl, 0.0), max_r)
    r_br = min(max(r_br, 0.0), max_r)
    r_tr = min(max(r_tr, 0.0), max_r)
    r_tl = min(max(r_tl, 0.0), max_r)
    f = 1.0 - math.sqrt(0.5)
    edges = []

    def add_line(p1: Vector, p2: Vector):
        if p1.distanceToPoint(p2) > 1e-4:
            edges.append(Part.makeLine(p1, p2))

    # Bottom edge: (x0+r_bl, y0) -> (x1-r_br, y0)
    add_line(Vector(x0 + r_bl, y0, z), Vector(x1 - r_br, y0, z))
    if r_br > 1e-4:
        k = r_br * f
        edges.append(Part.Arc(Vector(x1 - r_br, y0, z), Vector(x1 - k, y0 + k, z), Vector(x1, y0 + r_br, z)).toShape())
    # Right edge
    add_line(Vector(x1, y0 + r_br, z), Vector(x1, y1 - r_tr, z))
    if r_tr > 1e-4:
        k = r_tr * f
        edges.append(Part.Arc(Vector(x1, y1 - r_tr, z), Vector(x1 - k, y1 - k, z), Vector(x1 - r_tr, y1, z)).toShape())
    # Top edge
    add_line(Vector(x1 - r_tr, y1, z), Vector(x0 + r_tl, y1, z))
    if r_tl > 1e-4:
        k = r_tl * f
        edges.append(Part.Arc(Vector(x0 + r_tl, y1, z), Vector(x0 + k, y1 - k, z), Vector(x0, y1 - r_tl, z)).toShape())
    # Left edge
    add_line(Vector(x0, y1 - r_tl, z), Vector(x0, y0 + r_bl, z))
    if r_bl > 1e-4:
        k = r_bl * f
        edges.append(Part.Arc(Vector(x0, y0 + r_bl, z), Vector(x0 + k, y0 + k, z), Vector(x0 + r_bl, y0, z)).toShape())

    return Part.Face(Part.Wire(edges))


def rounded_rect_face(x0: float, y0: float, x1: float, y1: float, r: float, z: float = 0.0) -> Part.Face:
    return rect_var_r_face(x0, y0, x1, y1, r, r, r, r, z)


def rounded_box(x0: float, y0: float, x1: float, y1: float, z0: float, z1: float, r: float) -> Part.Shape:
    return rounded_rect_face(x0, y0, x1, y1, r, z0).extrude(Vector(0, 0, z1 - z0))


def chamfered_var_r_prism(
    x0: float, y0: float, x1: float, y1: float, z0: float, z1: float,
    r_bl: float, r_br: float, r_tr: float, r_tl: float,
    ch_bot: float = 0.0, ch_top: float = 0.0
) -> Part.Shape:
    """Multi-section lofted prism with independent corner radii & exact 45-deg chamfers."""
    def inset_r(r: float, ch: float) -> float:
        return max(0.25, r - ch) if r > 1e-4 else 0.0

    sections = []
    if ch_bot > 1e-4:
        sections.append(rect_var_r_face(
            x0 + ch_bot, y0 + ch_bot, x1 - ch_bot, y1 - ch_bot,
            inset_r(r_bl, ch_bot), inset_r(r_br, ch_bot), inset_r(r_tr, ch_bot), inset_r(r_tl, ch_bot), z0
        ).OuterWire)
        sections.append(rect_var_r_face(x0, y0, x1, y1, r_bl, r_br, r_tr, r_tl, z0 + ch_bot).OuterWire)
    else:
        sections.append(rect_var_r_face(x0, y0, x1, y1, r_bl, r_br, r_tr, r_tl, z0).OuterWire)

    if ch_top > 1e-4:
        sections.append(rect_var_r_face(x0, y0, x1, y1, r_bl, r_br, r_tr, r_tl, z1 - ch_top).OuterWire)
        sections.append(rect_var_r_face(
            x0 + ch_top, y0 + ch_top, x1 - ch_top, y1 - ch_top,
            inset_r(r_bl, ch_top), inset_r(r_br, ch_top), inset_r(r_tr, ch_top), inset_r(r_tl, ch_top), z1
        ).OuterWire)
    else:
        sections.append(rect_var_r_face(x0, y0, x1, y1, r_bl, r_br, r_tr, r_tl, z1).OuterWire)

    return Part.makeLoft(sections, True, True)


def chamfered_rounded_prism(
    x0: float, y0: float, x1: float, y1: float, z0: float, z1: float,
    r: float, ch_bot: float = 0.0, ch_top: float = 0.0
) -> Part.Shape:
    return chamfered_var_r_prism(x0, y0, x1, y1, z0, z1, r, r, r, r, ch_bot, ch_top)


def hex_prism(cx: float, cy: float, z0: float, z1: float, across_flats: float) -> Part.Shape:
    rad = across_flats / math.sqrt(3.0)
    pts = [
        Vector(cx + rad * math.cos(math.radians(60 * i + 30)), cy + rad * math.sin(math.radians(60 * i + 30)), z0)
        for i in range(6)
    ]
    pts.append(pts[0])
    return Part.Face(Part.makePolygon(pts)).extrude(Vector(0, 0, z1 - z0))


def make_beveled_window_cutter(
    x0: float, y0: float, x1: float, y1: float,
    z_bot: float, z_top: float, r: float, bevel: float
) -> Part.Shape:
    w_bot = rounded_rect_face(x0, y0, x1, y1, r, z_bot).OuterWire
    w_mid = rounded_rect_face(x0, y0, x1, y1, r, z_top - bevel).OuterWire
    w_top = rounded_rect_face(x0 - bevel, y0 - bevel, x1 + bevel, y1 + bevel, r + bevel, z_top).OuterWire
    w_ext = rounded_rect_face(x0 - bevel, y0 - bevel, x1 + bevel, y1 + bevel, r + bevel, z_top + 1.0).OuterWire
    return Part.makeLoft([w_bot, w_mid, w_top, w_ext], True, True)


# Crisp FDM-engineered geometric stroke font (pure planar B-Rep bars -> 100% manifold, zero spline artifacts!)
# Normalized in [0..1] X by [0..1] Y cell; each segment = ((x0, y0), (x1, y1))
_STROKE_FONT: dict[str, list[tuple[tuple[float, float], tuple[float, float]]]] = {
    "M": [((0.0, 0.0), (0.0, 1.0)), ((0.0, 1.0), (0.5, 0.45)), ((0.5, 0.45), (1.0, 1.0)), ((1.0, 1.0), (1.0, 0.0))],
    "X": [((0.0, 0.0), (1.0, 1.0)), ((0.0, 1.0), (1.0, 0.0))],
    "F": [((0.0, 0.0), (0.0, 1.0)), ((0.0, 1.0), (0.95, 1.0)), ((0.0, 0.52), (0.78, 0.52))],
    "P": [((0.0, 0.0), (0.0, 1.0)), ((0.0, 1.0), (0.85, 1.0)), ((0.85, 1.0), (0.85, 0.50)), ((0.85, 0.50), (0.0, 0.50))],
    "4": [((0.75, 0.0), (0.75, 1.0)), ((0.75, 1.0), (0.05, 0.35)), ((0.05, 0.35), (1.0, 0.35))],
    "O": [((0.05, 0.0), (0.95, 0.0)), ((0.95, 0.0), (0.95, 1.0)), ((0.95, 1.0), (0.05, 1.0)), ((0.05, 1.0), (0.05, 0.0))],
    "D": [((0.0, 0.0), (0.0, 1.0)), ((0.0, 1.0), (0.70, 1.0)), ((0.70, 1.0), (0.95, 0.72)), ((0.95, 0.72), (0.95, 0.28)), ((0.95, 0.28), (0.70, 0.0)), ((0.70, 0.0), (0.0, 0.0))],
    "E": [((0.0, 0.0), (0.0, 1.0)), ((0.0, 1.0), (0.95, 1.0)), ((0.0, 0.50), (0.78, 0.50)), ((0.0, 0.0), (0.95, 0.0))],
    "S": [((0.95, 1.0), (0.05, 1.0)), ((0.05, 1.0), (0.05, 0.52)), ((0.05, 0.52), (0.95, 0.52)), ((0.95, 0.52), (0.95, 0.0)), ((0.95, 0.0), (0.05, 0.0))],
    "T": [((0.0, 1.0), (1.0, 1.0)), ((0.50, 1.0), (0.50, 0.0))],
    "W": [((0.0, 1.0), (0.20, 0.0)), ((0.20, 0.0), (0.50, 0.55)), ((0.50, 0.55), (0.80, 0.0)), ((0.80, 0.0), (1.0, 1.0))],
    "A": [((0.0, 0.0), (0.50, 1.0)), ((0.50, 1.0), (1.0, 0.0)), ((0.22, 0.36), (0.78, 0.36))],
    "v": [((0.15, 0.78), (0.50, 0.18)), ((0.50, 0.18), (0.85, 0.78))],
    ">": [((0.20, 0.82), (0.82, 0.50)), ((0.82, 0.50), (0.20, 0.18))],
    " ": [],
}


def make_stroke_engraving(
    text: str, cx: float, cy: float, z_surface: float,
    char_h: float = 2.6, stroke_w: float = 0.52, depth: float = 0.40, rot_deg: float = 0.0
) -> Part.Shape:
    """
    Build a 100% manifold, FDM-crisp recessed geometric stroke legend (zero TrueType spline defects!).
    Each stroke is a fused stadium-capsule bar of uniform width `stroke_w` (>= 0.48 mm for 0.4 mm nozzle).
    """
    char_w = char_h * 0.72
    advance = char_w + char_h * 0.34
    r = stroke_w * 0.5
    bars = []

    cursor_x = 0.0
    for ch in text:
        segs = _STROKE_FONT.get(ch, [])
        for (ax, ay), (bx, by) in segs:
            p0 = Vector(cursor_x + ax * char_w, ay * char_h, z_surface - depth)
            p1 = Vector(cursor_x + bx * char_w, by * char_h, z_surface - depth)
            dx, dy = p1.x - p0.x, p1.y - p0.y
            L = math.hypot(dx, dy)
            if L < 1e-4:
                continue
            # Clean rectangular bar with rounded endcaps (pure watertight solid!)
            ux, uy = dx / L, dy / L
            nx, ny = -uy * r, ux * r
            quad = [
                Vector(p0.x + nx, p0.y + ny, p0.z),
                Vector(p1.x + nx, p1.y + ny, p0.z),
                Vector(p1.x - nx, p1.y - ny, p0.z),
                Vector(p0.x - nx, p0.y - ny, p0.z),
                Vector(p0.x + nx, p0.y + ny, p0.z),
            ]
            bar = Part.Face(Part.makePolygon(quad)).extrude(Vector(0, 0, depth + 0.5))
            c0 = Part.makeCylinder(r, depth + 0.5, p0)
            c1 = Part.makeCylinder(r, depth + 0.5, p1)
            bars.append(bar.fuse(c0).fuse(c1))
        cursor_x += advance

    merged = bars[0]
    for b in bars[1:]:
        merged = merged.fuse(b)
    try:
        merged = merged.removeSplitter()
    except Exception:
        pass

    bb = merged.BoundBox
    merged.translate(Vector(-(bb.XMin + bb.XMax) * 0.5, -(bb.YMin + bb.YMax) * 0.5, 0.0))
    if abs(rot_deg) > 1e-3:
        merged.rotate(Vector(0, 0, z_surface), Vector(0, 0, 1), rot_deg)
    merged.translate(Vector(cx, cy, 0.0))
    return merged


# =============================================================================
# 3. Build All 7 Printable Enclosure Parts (Exact Assembled Coordinates)
# =============================================================================
def build_base_tray() -> Part.Shape:
    """
    Part 1: Full-perimeter Base Tray (105.0 x 101.0 mm, Z = -7.0 .. 10.2 / 8.2 / 14.5 mm).
    Prints flat bottom-down (Z = -7.0 on print bed) with ZERO supports!
    """
    # 1a. Outer tray monolith up to front console rim height (Z = -7.0 .. 10.2 mm) with 1.2 mm bottom bevel
    base = chamfered_rounded_prism(
        OUT_X0, OUT_Y0, OUT_X1, OUT_Y1,
        Z_BASE_BOT, Z_BASE_FRONT_TOP,
        r=OUT_R, ch_bot=1.2, ch_top=0.0,
    )

    # 1b. Elevated protective rear backstop spine (Y = +0.35 .. +3.50, Z = 8.2 .. 14.5 mm)
    #     Sculpted with sleek 45-deg trapezoidal end ramps transitioning cleanly from Z=14.5 down to Z=8.2!
    ramp_h = Z_REAR_SPINE_TOP - Z_SADDLE_TOP  # 6.30 mm
    # Profile in XZ plane extruded along Y = +0.35 .. +3.50 (pure 45-deg slopes -> zero supports!)
    sx0_bot = OUT_X0 + 4.50
    sx1_bot = OUT_X1 - 4.50
    sx0_top = sx0_bot + ramp_h
    sx1_top = sx1_bot - ramp_h
    spine_pts = [
        Vector(sx0_bot, 0.35, Z_SADDLE_TOP - 0.5),
        Vector(sx1_bot, 0.35, Z_SADDLE_TOP - 0.5),
        Vector(sx1_bot, 0.35, Z_SADDLE_TOP),
        Vector(sx1_top, 0.35, Z_REAR_SPINE_TOP),
        Vector(sx0_top, 0.35, Z_REAR_SPINE_TOP),
        Vector(sx0_bot, 0.35, Z_SADDLE_TOP),
        Vector(sx0_bot, 0.35, Z_SADDLE_TOP - 0.5),
    ]
    rear_spine = Part.Face(Part.makePolygon(spine_pts)).extrude(Vector(0, OUT_Y1 - 0.35, 0))
    # Subtle 1.0 mm 45-deg top-front & top-rear bevel on the rear spine
    bev_f = Part.Face(Part.makePolygon([
        Vector(OUT_X0, 0.35, Z_REAR_SPINE_TOP - 0.9),
        Vector(OUT_X0, 1.25, Z_REAR_SPINE_TOP + 0.2),
        Vector(OUT_X0, 0.0,  Z_REAR_SPINE_TOP + 0.2),
        Vector(OUT_X0, 0.35, Z_REAR_SPINE_TOP - 0.9),
    ])).extrude(Vector(OUT_X1 - OUT_X0 + 2.0, 0, 0))
    bev_b = Part.Face(Part.makePolygon([
        Vector(OUT_X0, OUT_Y1, Z_REAR_SPINE_TOP - 0.9),
        Vector(OUT_X0, OUT_Y1 - 0.9, Z_REAR_SPINE_TOP + 0.2),
        Vector(OUT_X0, OUT_Y1 + 0.5, Z_REAR_SPINE_TOP + 0.2),
        Vector(OUT_X0, OUT_Y1, Z_REAR_SPINE_TOP - 0.9),
    ])).extrude(Vector(OUT_X1 - OUT_X0 + 2.0, 0, 0))
    rear_spine = rear_spine.cut(bev_f).cut(bev_b)

    # 1c. Carve main interior PCB & under-board cavity (X = -0.35 .. 98.35, Y = -94.35 .. +0.35, Z = -4.5 .. 25.0)
    cavity = rounded_box(
        -PCB_GAP_XY, -PCB_H - PCB_GAP_XY,
        PCB_W + PCB_GAP_XY, PCB_GAP_XY,
        Z_BASE_CAVITY, 25.0,
        r=IN_R,
    )
    base = base.cut(cavity)

    # 1d. Lower the Left & Right port saddle walls behind Y_BULKHEAD_BACK (-33.60 mm) down to Z_SADDLE_TOP (8.2 mm)
    #     so both USB-C (-X) and full-size HDMI (+X) cable boots enter completely unobstructed!
    saddle_cut_all = Part.makeBox(
        OUT_X1 - OUT_X0 + 4.0, OUT_Y1 - Y_BULKHEAD_BACK + 2.0, 15.0,
        Vector(OUT_X0 - 2.0, Y_BULKHEAD_BACK, Z_SADDLE_TOP),
    )
    base = base.cut(saddle_cut_all)

    # Fuse the sculpted 45-deg rear spine cleanly on top of the Z = 8.2 mm rear wall!
    base = base.fuse(rear_spine)

    # 1e. Carve outer stepped rabbet shelf around the Front Console perimeter (Y = -97.5 .. -33.6, Z = 8.6 .. 10.2)
    #     Extend cutter cleanly PAST Y_BULKHEAD_BACK so ZERO corner-fillet slivers remain at Y = -33.6!
    rabbet_outer = Part.makeBox(
        OUT_X1 - OUT_X0 + 4.0, (Y_BULKHEAD_BACK + 2.0) - (OUT_Y0 - 2.0), 10.0,
        Vector(OUT_X0 - 2.0, OUT_Y0 - 2.0, Z_RABBET_BOT),
    )
    rabbet_inner_keep = rect_var_r_face(
        -PCB_GAP_XY - 1.40, -PCB_H - PCB_GAP_XY - 1.40,
        PCB_W + PCB_GAP_XY + 1.40, Y_BULKHEAD_BACK,
        IN_R + 1.40, IN_R + 1.40, 0.4, 0.4, Z_RABBET_BOT - 0.5
    ).extrude(Vector(0, 0, 11.0))
    base = base.cut(rabbet_outer.cut(rabbet_inner_keep))

    # 1f. Add 4x reinforced M3 PCB Standoff Bosses at H1..H4 (Z = -4.5 .. 0.0 mm, Ø6.2 mm PCB seat)
    #     - Rear H1, H2: Ø8.8 mm lower pedestal around hex nut trap -> 45-deg taper to Ø6.2 mm PCB seat
    for (mx, my) in M3_REAR:
        ped = Part.makeCylinder(4.40, 1.00, Vector(mx, my, Z_BASE_CAVITY))
        taper = Part.makeCone(4.40, 3.10, 1.30, Vector(mx, my, Z_BASE_CAVITY + 1.00))
        seat = Part.makeCylinder(3.10, Z_PCB_BOT - (Z_BASE_CAVITY + 2.30), Vector(mx, my, Z_BASE_CAVITY + 2.30))
        base = base.fuse(ped).fuse(taper).fuse(seat)

    #     - Front H3, H4 (Rev 1.2 B5 fix): beefy Ø10.20 mm (R=5.10 mm) pedestal up to Z=-2.50 (Z_bed=4.50)
    #       guarantees >= 1.90 mm radial wall around Ø6.40 counterbore and >= 1.47 mm solid wall even at
    #       br1's sharpest corners — zero blowout, zero holes! Self-supporting 45-deg taper to Ø6.2 mm PCB seat.
    for (mx, my) in M3_FRONT:
        ped = Part.makeCylinder(5.10, 2.00, Vector(mx, my, Z_BASE_CAVITY))
        taper = Part.makeCone(5.10, 3.10, 2.00, Vector(mx, my, Z_BASE_CAVITY + 2.00))
        seat = Part.makeCylinder(3.10, Z_PCB_BOT - (Z_BASE_CAVITY + 4.00), Vector(mx, my, Z_BASE_CAVITY + 4.00))
        base = base.fuse(ped).fuse(taper).fuse(seat)

    # Mid-span PCB support pads (Z = -4.5 .. 0.0 mm, clear of all THT solder tails!)
    for (sx, sy) in [(49.0, -4.0), (49.0, -90.0), (3.0, -47.0), (95.0, -47.0)]:
        pad = Part.makeCylinder(2.2, Z_PCB_BOT - Z_BASE_CAVITY, Vector(sx, sy, Z_BASE_CAVITY))
        base = base.fuse(pad)

    # 1g. Cut M3 fastener bores & underside pockets with 2-layer sequential FDM bridge steps
    #     (Eliminates circular mid-air overhangs while keeping all 4 holes 100% open & support-free!)
    #     - Rear H1, H2: top-entry M3x8 screw -> underside M3 hex nut trap (5.75 mm AF, 2.5 mm deep)
    for (mx, my) in M3_REAR:
        bore = Part.makeCylinder(1.65, 10.0, Vector(mx, my, Z_BASE_BOT - 1.0))
        nut_trap = hex_prism(mx, my, Z_BASE_BOT - 0.5, Z_BASE_BOT + 2.50, across_flats=5.75)
        br1 = Part.makeBox(5.75, 3.30, 0.22, Vector(mx - 2.875, my - 1.65, Z_BASE_BOT + 2.48))
        br2 = Part.makeBox(3.30, 3.30, 0.22, Vector(mx - 1.65, my - 1.65, Z_BASE_BOT + 2.68))
        base = base.cut(bore).cut(nut_trap).cut(br1).cut(br2)

    #     - Front H3, H4: bottom-entry M3x16 socket-head cap screw -> Ø6.4 mm counterbore + Ø3.4 mm clearance
    for (mx, my) in M3_FRONT:
        cbore = Part.makeCylinder(3.20, 3.80, Vector(mx, my, Z_BASE_BOT - 0.5))
        br1 = Part.makeBox(6.40, 3.40, 0.22, Vector(mx - 3.20, my - 1.70, Z_BASE_BOT + 3.28))
        br2 = Part.makeBox(3.40, 3.40, 0.22, Vector(mx - 1.70, my - 1.70, Z_BASE_BOT + 3.48))
        bore = Part.makeCylinder(1.70, 10.0, Vector(mx, my, Z_BASE_BOT - 1.0))
        base = base.cut(cbore).cut(br1).cut(br2).cut(bore)

    # 1h. 4x recessed silicone bumpon foot pockets on underside (Ø8.6 x 0.8 mm)
    for (fx, fy) in [(14.0, -14.0), (84.0, -14.0), (14.0, -80.0), (84.0, -80.0)]:
        foot_rec = Part.makeCylinder(4.30, 0.90, Vector(fx, fy, Z_BASE_BOT - 0.1))
        base = base.cut(foot_rec)

    # 1i. Subtle underside thermal/airflow slots under Tang Nano 20K
    for i in range(6):
        vx = 28.0 + i * 7.5
        slot = rounded_box(vx - 1.2, -30.0, vx + 1.2, -12.0, Z_BASE_BOT - 1.0, Z_BASE_CAVITY + 1.0, r=1.1)
        base = base.cut(slot)

    # 1j. 2x Rear interlocking alignment pins on Base Tray left/right inner lip
    #     (X = -1.65..-0.45 and 98.45..99.65, Y = -35.40..-33.80, Z = 10.2..11.6 mm -> +0.25 mm clear in Top Shell!)
    for tx0 in (-1.65, 98.45):
        tab = Part.makeBox(1.20, 1.60, 1.50, Vector(tx0, -35.40, Z_BASE_FRONT_TOP - 0.1))
        base = base.fuse(tab)

    # 1k. 2x Rear Positive Snap-Catch Detent Ridges along left/right rabbet walls (Y = -48.0..-36.0, Z = 9.1..10.0)
    #     Pure 45-deg diamond profile (zero supports!) locks Top Shell's rear bulkhead positively against vertical lift!
    snap_l = Part.Face(Part.makePolygon([
        Vector(-1.70, -48.0, 9.10),
        Vector(-2.30, -48.0, 9.55),
        Vector(-1.70, -48.0, 10.00),
        Vector(-1.70, -48.0, 9.10),
    ])).extrude(Vector(0, 12.0, 0))
    snap_r = Part.Face(Part.makePolygon([
        Vector(99.70, -48.0, 9.10),
        Vector(100.30, -48.0, 9.55),
        Vector(99.70, -48.0, 10.00),
        Vector(99.70, -48.0, 9.10),
    ])).extrude(Vector(0, 12.0, 0))
    base = base.fuse(snap_l).fuse(snap_r)

    try:
        base = base.removeSplitter()
    except Exception:
        pass
    return base


def build_top_shell() -> Part.Shape:
    """
    Part 2: Front Instrument Console Top Shell (105.0 x 63.9 mm, Y = -97.5 .. -33.6, Z = 8.75 .. 18.4 mm).
    - Front corners use R = 5.0 mm (matching Base Tray); rear corners at Y = -33.6 use crisp R = 1.2 mm
      so outer left/right side walls sit 100% FLUSH with Base Tray!
    - Prints UPSIDE-DOWN (Z = 18.4 mm cosmetic face flat on build plate!) with ZERO supports!
    """
    # 2a. Outer stepped console shell with 2.0 mm 45-deg top perimeter bevel
    top = chamfered_var_r_prism(
        OUT_X0, OUT_Y0, OUT_X1, Y_BULKHEAD_BACK,
        Z_TOP_SKIRT_BOT, Z_DECK_TOP,
        r_bl=OUT_R, r_br=OUT_R, r_tr=1.2, r_tl=1.2,
        ch_bot=0.0, ch_top=2.0,
    )

    # 2b. Hollow out underside below Z_DIFFUSER_TOP (16.20 mm):
    #     - Lower rabbet pocket (Z = 8.75 .. 10.45) clears Base Tray's inner alignment lip by +0.20 mm radial & +0.25 mm Z!
    #     - Main interior cavity (Z = 8.75 .. 16.20) leaves full 3.15 mm perimeter walls & 2.20 mm rear bulkhead!
    inner_rabbet_void = rect_var_r_face(
        -PCB_GAP_XY - 1.60, -PCB_H - PCB_GAP_XY - 1.60,
        PCB_W + PCB_GAP_XY + 1.60, Y_BULKHEAD_FRONT,
        IN_R + 1.60, IN_R + 1.60, 0.4, 0.4, Z_TOP_SKIRT_BOT - 1.0
    ).extrude(Vector(0, 0, (Z_BASE_FRONT_TOP + 0.25) - (Z_TOP_SKIRT_BOT - 1.0)))

    inner_main_void = rect_var_r_face(
        -PCB_GAP_XY, -PCB_H - PCB_GAP_XY,
        PCB_W + PCB_GAP_XY, Y_BULKHEAD_FRONT,
        IN_R, IN_R, 0.4, 0.4, Z_TOP_SKIRT_BOT - 1.0
    ).extrude(Vector(0, 0, Z_DIFFUSER_TOP - (Z_TOP_SKIRT_BOT - 1.0)))

    # Relieve rear bulkhead underside across X = -1.60 .. 99.60 below Z = 10.45 mm -> +0.25 mm clear of Base Tray
    # alignment lip AND +3.45 mm above C_BULK (Z=7.0)! Outer left/right ears drop cleanly to Z = 8.75 mm!
    rear_bulkhead_relief = Part.makeBox(
        (PCB_W + PCB_GAP_XY + 1.60) - (-PCB_GAP_XY - 1.60),
        (Y_BULKHEAD_BACK + 1.0) - (Y_BULKHEAD_FRONT - 0.5),
        (Z_BASE_FRONT_TOP + 0.25) - (Z_TOP_SKIRT_BOT - 1.0),
        Vector(-PCB_GAP_XY - 1.60, Y_BULKHEAD_FRONT - 0.5, Z_TOP_SKIRT_BOT - 1.0),
    )
    top = top.cut(inner_rabbet_void).cut(inner_main_void).cut(rear_bulkhead_relief)

    # Cut mating alignment slots for Base Tray's 2x rear interlocking pins (+0.25 mm clearance all around!)
    for tx0 in (-1.90, 98.20):
        slot = Part.makeBox(1.70, 2.10, 2.00, Vector(tx0, -35.65, Z_BASE_FRONT_TOP))
        top = top.cut(slot)

    # Cut mating 45-deg V-grooves for Base Tray's rear snap-catch detent ridges (+0.10 mm seated clearance, zero supports!)
    groove_l = Part.Face(Part.makePolygon([
        Vector(-1.90, -48.2, 9.00),
        Vector(-2.45, -48.2, 9.55),
        Vector(-1.90, -48.2, 10.10),
        Vector(-1.90, -48.2, 9.00),
    ])).extrude(Vector(0, 12.4, 0))
    groove_r = Part.Face(Part.makePolygon([
        Vector(99.90, -48.2, 9.00),
        Vector(100.45, -48.2, 9.55),
        Vector(99.90, -48.2, 10.10),
        Vector(99.90, -48.2, 9.00),
    ])).extrude(Vector(0, 12.4, 0))
    top = top.cut(groove_l).cut(groove_r)

    # 2c. Reinforced Front 2x M3 Clamping Bosses at H3 (5, -89) & H4 (93, -89)
    #     - Bottom 1.0 mm seating foot = Ø6.0 mm (100% inside PCB keepout ring!)
    #     - 45-deg self-supporting flare -> beefy Ø7.6 mm upper barrel (2.38 mm radial wall for M3 self-tap,
    #       or 1.80 mm wall if reamed to Ø4.0 mm for optional M3x5 brass heat-set inserts!)
    #     - Deepened pilot bore (+2.0 mm -> Z_asm=15.60 mm) gives +3.30 mm bottoming margin for M3x16 screw!
    for (mx, my) in M3_FRONT:
        foot = Part.makeCylinder(3.00, 1.05, Vector(mx, my, Z_PCB_TOP + 0.05))
        flare = Part.makeCone(3.00, 3.80, 0.80, Vector(mx, my, Z_PCB_TOP + 1.05))
        barrel = Part.makeCylinder(3.80, Z_DIFFUSER_TOP - (Z_PCB_TOP + 1.80) + 0.5, Vector(mx, my, Z_PCB_TOP + 1.80))
        top = top.fuse(foot).fuse(flare).fuse(barrel)
        # Ø2.85 mm self-tapping pilot bore (14.5 mm deep from Z=1.10 -> Z=15.60 mm; 4.20 mm solid deck above!)
        pilot = Part.makeCylinder(1.425, 14.5, Vector(mx, my, Z_PCB_TOP - 0.5))
        lead_in = Part.makeCone(2.00, 1.425, 0.65, Vector(mx, my, Z_PCB_TOP + 0.02))
        top = top.cut(pilot).cut(lead_in)

    # 2d. 4x4 Systolic LED Matrix Beveled Window + Deep 2.40 mm Self-Centering Diffuser/Baffle Register Shroud
    #     Outer shroud wraps around the 43.2 x 43.2 mm capped led_diffuser + led_baffle sub-assembly (zero juggling!)
    diff_outer = rounded_box(
        LED_CX - 23.0, LED_CY - 23.0, LED_CX + 23.0, LED_CY + 23.0,
        Z_DIFFUSER_TOP - 2.40, Z_DIFFUSER_TOP + 0.2, r=1.8,
    )
    diff_pocket = rounded_box(
        LED_CX - 21.85, LED_CY - 21.85, LED_CX + 21.85, LED_CY + 21.85,
        Z_DIFFUSER_TOP - 2.80, Z_DIFFUSER_TOP + 0.5, r=1.2,
    )
    top = top.fuse(diff_outer.cut(diff_pocket))
    led_win = make_beveled_window_cutter(
        LED_CX - 20.0, LED_CY - 20.0, LED_CX + 20.0, LED_CY + 20.0,
        Z_DIFFUSER_TOP - 0.5, Z_DECK_TOP, r=1.0, bevel=0.80,
    )
    top = top.cut(led_win)

    # 2e. 0.96" SSD1306 OLED Beveled Viewing Window (exact 23.0 x 12.6 mm aligned to active area, 1.0 mm bevel!)
    oled_win = make_beveled_window_cutter(
        OLED_AA_CX - OLED_WIN_W * 0.5, OLED_AA_CY - OLED_WIN_H * 0.5,
        OLED_AA_CX + OLED_WIN_W * 0.5, OLED_AA_CY + OLED_WIN_H * 0.5,
        Z_DIFFUSER_TOP - 0.5, Z_DECK_TOP, r=0.8, bevel=1.00,
    )
    top = top.cut(oled_win)

    # 2f. EC11 Rotary Encoder Aperture (Ø8.4 mm) + Zero-Overhang Engraved Dial Ring Groove (Ø19.4..21.0 x 0.4 mm)
    enc_bore = Part.makeCylinder(ENC_APERTURE_D * 0.5, 10.0, Vector(ENC_X, ENC_Y, Z_DIFFUSER_TOP - 2.0))
    ring_outer = Part.makeCylinder(ENC_RING_OD * 0.5, 1.0, Vector(ENC_X, ENC_Y, Z_DECK_TOP - 0.40))
    ring_inner = Part.makeCylinder(ENC_RING_ID * 0.5, 1.2, Vector(ENC_X, ENC_Y, Z_DECK_TOP - 0.50))
    enc_ring_groove = ring_outer.cut(ring_inner)
    top = top.cut(enc_bore).cut(enc_ring_groove)

    # 2g. MODE & STEP Extended 6.80 mm Guided Tactile Button Chimney Block (H10 fix: tilt < 4.2 deg, zero binding!)
    #     Prints straight upward from upside-down deck -> 100% zero supports!
    btn_chimney = rounded_box(
        SW_MODE_XY[0] - 5.30, SW_MODE_XY[1] - 5.30,
        SW_STEP_XY[0] + 5.30, SW_STEP_XY[1] + 5.30,
        BTN_GUIDE_Z0, Z_DIFFUSER_TOP + 0.2, r=2.0,
    )
    top = top.fuse(btn_chimney)
    for (bx, by) in (SW_MODE_XY, SW_STEP_XY):
        btn_cut = make_beveled_window_cutter(
            bx - BTN_HOLE_W * 0.5, by - BTN_HOLE_W * 0.5,
            bx + BTN_HOLE_W * 0.5, by + BTN_HOLE_W * 0.5,
            BTN_GUIDE_Z0 - 0.5, Z_DECK_TOP, r=BTN_HOLE_R, bevel=0.40,
        )
        top = top.cut(btn_cut)

    # 2h. Crisp 100%-Manifold Geometric Stroke Legends (0.40 mm deep, 0.52 mm uniform stroke!)
    legends = [
        ("MXFP4", OLED_AA_CX,    -38.75, 2.8, 0.54, 0.0),
        ("W v",   LED_CX,        -40.30, 2.2, 0.48, 0.0),
        ("A >",   4.50,          LED_CY, 2.2, 0.48, 90.0),
        ("MODE",  SW_MODE_XY[0], -67.50, 2.0, 0.46, 0.0),
        ("STEP",  SW_STEP_XY[0], -67.50, 2.0, 0.46, 0.0),
    ]
    for txt, lx, ly, ch, sw, rot in legends:
        engr = make_stroke_engraving(txt, lx, ly, Z_DECK_TOP, char_h=ch, stroke_w=sw, depth=0.40, rot_deg=rot)
        top = top.cut(engr)

    try:
        top = top.removeSplitter()
    except Exception:
        pass
    return top


def build_led_baffle() -> Part.Shape:
    """
    Part 3: Opaque 4x4 Systolic Optical Light-Baffle Grid (41.6 x 41.6 mm, Z = 1.65/3.50 .. 15.35 mm).
    Prints upside-down (Z = 15.35 on bed) with ZERO supports!
    """
    bx0 = LED_CX - 20.80
    bx1 = LED_CX + 20.80
    by0 = LED_CY - 20.80
    by1 = LED_CY + 20.80

    baffle = rounded_box(bx0, by0, bx1, by1, 3.50, Z_BAFFLE_TOP, r=0.8)

    # Left & Right PCB seating feet resting squarely on component-free bare PCB strips!
    left_foot = Part.makeBox(1.60, 38.0, 3.50 - (Z_PCB_TOP + 0.05) + 0.2, Vector(bx0, LED_CY - 19.0, Z_PCB_TOP + 0.05))
    right_foot = Part.makeBox(1.60, 38.0, 3.50 - (Z_PCB_TOP + 0.05) + 0.2, Vector(bx1 - 1.60, LED_CY - 19.0, Z_PCB_TOP + 0.05))
    baffle = baffle.fuse(left_foot).fuse(right_foot)

    # Cut 16 precision 8.4 x 8.4 mm square optical chimneys centered exactly over D1..D16
    cell_half = 4.20
    for lx in LED_COLS:
        for ly in LED_ROWS:
            well = rounded_box(lx - cell_half, ly - cell_half, lx + cell_half, ly + cell_half, 2.50, Z_BAFFLE_TOP + 1.0, r=0.5)
            baffle = baffle.cut(well)

    try:
        baffle = baffle.removeSplitter()
    except Exception:
        pass
    return baffle


def build_led_diffuser() -> Part.Shape:
    """
    Part 4: Fitted-Cap Translucent/White Frosted Diffuser (43.2 x 43.2 mm outer cap, 0.75 mm optical plate).
    - Prints FLAT-FACE-DOWN (Z = 17.55 on print bed) with its 1.20 mm perimeter skirt extruding straight UP -> ZERO supports!
    - Drops right-side-up like a fitted lid directly onto `led_baffle` (41.6 x 41.6 mm -> +0.15 mm/side fit),
      eliminating upside-down gravity juggling during assembly!
    """
    plate = rounded_box(
        LED_CX - 21.60, LED_CY - 21.60,
        LED_CX + 21.60, LED_CY + 21.60,
        Z_DIFFUSER_BOT, Z_DIFFUSER_TOP - 0.05,
        r=1.0,
    )
    skirt_outer = rounded_box(
        LED_CX - 21.60, LED_CY - 21.60,
        LED_CX + 21.60, LED_CY + 21.60,
        Z_DIFFUSER_BOT - 1.20, Z_DIFFUSER_BOT + 0.05,
        r=1.0,
    )
    skirt_inner = rounded_box(
        LED_CX - 20.95, LED_CY - 20.95,
        LED_CX + 20.95, LED_CY + 20.95,
        Z_DIFFUSER_BOT - 1.50, Z_DIFFUSER_BOT + 0.10,
        r=0.85,
    )
    part = plate.fuse(skirt_outer.cut(skirt_inner))
    try:
        part = part.removeSplitter()
    except Exception:
        pass
    return part


def build_button_cap(cx: float, cy: float) -> Part.Shape:
    """
    Parts 5 & 6: Guided Tactile Button Plunger Cap for TS-1102-5016 (6x6x5 mm tactile switch).
    - Captive flange sits below Z = 13.00 mm (6.80 mm deep guide chimney -> < 4.2 deg tilt, zero bind!)
    - Prints face-down (Z = 21.4 on print bed) with 100% 45-deg self-supporting transitions (ZERO supports!).
    """
    flange = chamfered_rounded_prism(
        cx - BTN_FLANGE_W * 0.5, cy - BTN_FLANGE_W * 0.5,
        cx + BTN_FLANGE_W * 0.5, cy + BTN_FLANGE_W * 0.5,
        11.20, BTN_GUIDE_Z0 - 0.15, r=1.75, ch_bot=0.0, ch_top=0.70,
    )
    cap = chamfered_rounded_prism(
        cx - BTN_CAP_W * 0.5, cy - BTN_CAP_W * 0.5,
        cx + BTN_CAP_W * 0.5, cy + BTN_CAP_W * 0.5,
        12.00, BTN_CAP_Z1, r=BTN_CAP_R, ch_bot=0.0, ch_top=0.50,
    )
    stem = Part.makeCylinder(2.30, 11.40 - BTN_STEM_Z0, Vector(cx, cy, BTN_STEM_Z0))
    gusset = Part.makeCone(2.30, 3.10, 1.20, Vector(cx, cy, 10.10))
    part = flange.fuse(cap).fuse(stem).fuse(gusset)
    try:
        part = part.removeSplitter()
    except Exception:
        pass
    return part


def build_rotary_knob() -> Part.Shape:
    """
    Part 7: Optional Printable Ø17.5 x 12.0 mm Tactile Fluted 6 mm D-Shaft Knob for Alps EC11E18244A5.
    - Bottom skirt sits at Z = 22.40 mm (+2.60 mm above Z_DECK_TOP = 19.80 mm -> +1.10 mm clearance even
      at full 1.50 mm push-switch click travel!).
    - Internal bore depth (5.75 mm -> ceiling at Z = 28.15 mm) acts as a positive depth stop against the
      28.10 mm EC11E shaft tip so the knob cannot be over-seated onto the deck.
    - Tightened FDM D-bore (Ø6.16 mm, 4.64 mm flat) + 3 axial 0.10 mm grip ribs eliminate wobble.
    - Prints top-face-down (Z = 34.4 on bed) with ZERO supports!
    """
    z0 = 22.40
    z1 = 34.40
    r_outer = 8.75

    body_bot = Part.makeCone(r_outer - 0.6, r_outer, 0.6, Vector(ENC_X, ENC_Y, z0))
    body_mid = Part.makeCylinder(r_outer, (z1 - 1.2) - (z0 + 0.6), Vector(ENC_X, ENC_Y, z0 + 0.6))
    body_top = Part.makeCone(r_outer, r_outer - 1.2, 1.2, Vector(ENC_X, ENC_Y, z1 - 1.2))
    knob = body_bot.fuse(body_mid).fuse(body_top)

    for i in range(24):
        ang = 2.0 * math.pi * i / 24.0
        fx = ENC_X + (r_outer + 0.25) * math.cos(ang)
        fy = ENC_Y + (r_outer + 0.25) * math.sin(ang)
        flute = Part.makeCylinder(0.65, (z1 - 1.6) - (z0 + 1.0), Vector(fx, fy, z0 + 1.0))
        knob = knob.cut(flute)

    idx_notch = rounded_box(ENC_X - 0.65, ENC_Y + 2.5, ENC_X + 0.65, ENC_Y + r_outer - 1.0, z1 - 0.55, z1 + 0.5, r=0.5)
    knob = knob.cut(idx_notch)

    bore_r = 3.08   # Ø6.16 mm (+0.08 mm/side FDM fit on Ø6.00 mm metal D-shaft)
    bore_h = 5.75   # Positive shaft-tip depth stop at Z = 28.15 mm (+0.05 mm clear of 28.10 mm shaft!)
    bore_cyl = Part.makeCylinder(bore_r, bore_h + 0.5, Vector(ENC_X, ENC_Y, z0 - 0.5))
    d_keep_box = Part.makeBox(8.0, 4.0, bore_h + 1.0, Vector(ENC_X - 4.0, ENC_Y + 1.56, z0 - 0.6))
    bore_solid = bore_cyl.cut(d_keep_box)
    # 3 micro-crush grip ribs (0.06 mm proud along circular arc opposite the flat) for snug wobble-free FDM grip
    for deg in (-35.0, -90.0, -145.0):
        rx = ENC_X + (bore_r + 0.14) * math.cos(math.radians(deg))
        ry = ENC_Y + (bore_r + 0.14) * math.sin(math.radians(deg))
        rib = Part.makeCylinder(0.20, bore_h - 0.8, Vector(rx, ry, z0 + 0.8))
        bore_solid = bore_solid.cut(rib)
    knob = knob.cut(bore_solid)
    knob = knob.cut(Part.makeCone(bore_r + 0.5, bore_r, 0.8, Vector(ENC_X, ENC_Y, z0 - 0.1)))

    try:
        knob = knob.removeSplitter()
    except Exception:
        pass
    return knob


# =============================================================================
# 4. Ground-Truth Populated Hardware & Cable-Boot Reference Envelopes
# =============================================================================
def build_hardware_envelopes() -> dict[str, Part.Shape]:
    envs: dict[str, Part.Shape] = {}

    # 1. Tang Nano 20K v3921 plugged into J5 & J6
    tn_pcb = rounded_box(43.96, -32.55, 98.00, -10.00, 12.64, 14.24, r=2.54)
    tn_hdr_j6 = Part.makeBox(50.8, 2.54, 2.54, Vector(45.30, -12.39, 10.10))
    tn_hdr_j5 = Part.makeBox(50.8, 2.54, 2.54, Vector(45.30, -32.71, 10.10))
    tn_usbc = Part.makeBox(9.0, 9.0, 3.26, Vector(42.0, -25.78, 14.24))
    tn_hdmi = Part.makeBox(13.0, 15.0, 6.30, Vector(88.5, -28.78, 14.24))
    tn_fpga = Part.makeBox(10.0, 10.0, 1.1, Vector(67.0, -26.28, 14.24))
    tn_s1 = Part.makeBox(3.5, 2.8, 1.8, Vector(55.5, -16.0, 14.24))
    tn_s2 = Part.makeBox(3.5, 2.8, 1.8, Vector(55.5, -29.0, 14.24))
    envs["ref_tang_nano_20k"] = Part.makeCompound([tn_pcb, tn_hdr_j6, tn_hdr_j5, tn_usbc, tn_hdmi, tn_fpga, tn_s1, tn_s2])

    # 2. 0.96" SSD1306 I2C OLED Module + 0.80 mm foam adhesive + glass + 2.20 mm top-side soldered header pin tails + M2 standoffs
    oled_pcb = Part.makeBox(27.30, 27.80, 1.60, Vector(60.16, -64.30, 12.64))
    oled_hdr_sp = Part.makeBox(10.16, 2.54, 2.54, Vector(68.73, -39.77, 10.10))
    oled_foam = Part.makeBox(25.00, 17.50, 0.80, Vector(61.31, -59.15, 14.24))
    oled_glass = Part.makeBox(26.70, 19.26, 1.45, Vector(60.46, -60.03, 15.04))
    oled_fpc = Part.makeBox(12.0, 4.0, 0.85, Vector(OLED_CX - 6.0, -63.50, 14.24))
    # Real top-side soldered 1x4 header pin tails + fillets (+2.20 mm above OLED PCB top -> Z = 16.44 mm!)
    oled_tails = [
        Part.makeCylinder(0.75, 2.20, Vector(70.00 + i * 2.54, -38.50, 14.24))
        for i in range(4)
    ]
    m2_s1 = Part.makeCylinder(2.2, 11.0, Vector(M2_OLED[0][0], M2_OLED[0][1], Z_PCB_TOP))
    m2_s2 = Part.makeCylinder(2.2, 11.0, Vector(M2_OLED[1][0], M2_OLED[1][1], Z_PCB_TOP))
    envs["ref_oled_ssd1306"] = Part.makeCompound([oled_pcb, oled_hdr_sp, oled_foam, oled_glass, oled_fpc, m2_s1, m2_s2] + oled_tails)

    # 3. Alps EC11E18244A5 Rotary Encoder
    enc_body = Part.makeBox(11.70, 12.00, 6.50, Vector(ENC_X - 5.85, ENC_Y - 6.00, Z_PCB_TOP))
    enc_bush = Part.makeCylinder(3.50, 7.00, Vector(ENC_X, ENC_Y, Z_PCB_TOP + 6.50))
    enc_shaft_full = Part.makeCylinder(3.00, 20.00, Vector(ENC_X, ENC_Y, Z_PCB_TOP + 6.50))
    enc_flat_cut = Part.makeBox(8.0, 3.0, 12.5, Vector(ENC_X - 4.0, ENC_Y + 1.50, Z_PCB_TOP + 6.50 + 8.0))
    envs["ref_ec11e_encoder"] = Part.makeCompound([enc_body, enc_bush, enc_shaft_full.cut(enc_flat_cut)])

    # 4. TS-1102-5016 (6x6x5 mm) Tactile Switches
    sw_solids = []
    for (sx, sy) in (SW_MODE_XY, SW_STEP_XY):
        sw_solids.append(Part.makeBox(6.0, 6.0, 3.5, Vector(sx - 3.0, sy - 3.0, Z_PCB_TOP)))
        sw_solids.append(Part.makeCylinder(1.75, 1.5, Vector(sx, sy, Z_PCB_TOP + 3.5)))
    envs["ref_tactile_switches"] = Part.makeCompound(sw_solids)

    # 5. Realistic Bulky USB-C & Full-Size HDMI Plug Overmold Boots
    envs["ref_usbc_plug_boot"] = rounded_box(-3.0, -28.03, 42.0, -14.53, 11.62, 20.12, r=2.0)
    envs["ref_hdmi_plug_boot"] = rounded_box(101.5, -32.03, 136.5, -10.53, 10.89, 23.89, r=2.0)

    return envs


# =============================================================================
# 5. Print-Bed Orientation + Valid 3MF & STL Export
# =============================================================================
def orient_for_print_bed(name: str, shape: Part.Shape) -> Part.Shape:
    s = shape.copy()
    if name in ("top_shell", "led_baffle", "led_diffuser", "btn_mode_cap", "btn_step_cap", "rotary_knob"):
        bb = s.BoundBox
        s.rotate(Vector((bb.XMin + bb.XMax) * 0.5, (bb.YMin + bb.YMax) * 0.5, (bb.ZMin + bb.ZMax) * 0.5), Vector(1, 0, 0), 180.0)
    bb = s.BoundBox
    s.translate(Vector(-bb.XMin, -bb.YMin, -bb.ZMin))
    return s


def export_stl_and_3mf(
    name: str, shape: Part.Shape, stl_path: Path, threemf_path: Path,
    linear_defl: float = 0.04, angular_defl: float = 0.20
) -> dict:
    mesh = MeshPart.meshFromShape(
        Shape=shape,
        LinearDeflection=linear_defl,
        AngularDeflection=angular_defl,
        Relative=False,
    )
    mesh.write(str(stl_path))

    pts, facets = mesh.Topology
    ns = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
    ET.register_namespace("", ns)
    model_el = ET.Element(f"{{{ns}}}model", {"unit": "millimeter", "xml:lang": "en-US"})
    meta = ET.SubElement(model_el, f"{{{ns}}}metadata", {"name": "Title"})
    meta.text = f"MXFP4 Console - {name}"
    resources = ET.SubElement(model_el, f"{{{ns}}}resources")
    obj_el = ET.SubElement(resources, f"{{{ns}}}object", {"id": "1", "type": "model", "name": name})
    mesh_el = ET.SubElement(obj_el, f"{{{ns}}}mesh")
    verts_el = ET.SubElement(mesh_el, f"{{{ns}}}vertices")
    for p in pts:
        ET.SubElement(verts_el, f"{{{ns}}}vertex", {
            "x": f"{p.x:.4f}", "y": f"{p.y:.4f}", "z": f"{p.z:.4f}"
        })
    tris_el = ET.SubElement(mesh_el, f"{{{ns}}}triangles")
    for (v1, v2, v3) in facets:
        ET.SubElement(tris_el, f"{{{ns}}}triangle", {
            "v1": str(v1), "v2": str(v2), "v3": str(v3)
        })
    build_el = ET.SubElement(model_el, f"{{{ns}}}build")
    ET.SubElement(build_el, f"{{{ns}}}item", {"objectid": "1"})

    model_xml = b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(model_el, encoding="utf-8")
    content_types = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">\n'
        b'  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>\n'
        b'  <Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/>\n'
        b'</Types>\n'
    )
    rels_xml = (
        b'<?xml version="1.0" encoding="UTF-8"?>\n'
        b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
        b'  <Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/>\n'
        b'</Relationships>\n'
    )
    with zipfile.ZipFile(threemf_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("3D/3dmodel.model", model_xml)

    bb = shape.BoundBox
    return {
        "name": name,
        "valid_brep": bool(shape.isValid()),
        "volume_mm3": round(shape.Volume, 2),
        "print_bed_size_mm": [round(bb.XLength, 2), round(bb.YLength, 2), round(bb.ZLength, 2)],
        "triangles": int(mesh.CountFacets),
        "is_solid_watertight": bool(mesh.isSolid()),
        "has_non_manifolds": bool(mesh.hasNonManifolds()),
        "self_intersections": bool(mesh.hasSelfIntersections()),
        "stl_bytes": stl_path.stat().st_size,
        "threemf_bytes": threemf_path.stat().st_size,
    }


# =============================================================================
# 6. Exact OpenCASCADE Interference & Clearance Audit
# =============================================================================
def run_interference_audit(
    enclosure_parts: dict[str, Part.Shape],
    hw_envs: dict[str, Part.Shape],
    pcb_shapes: list[tuple[str, Part.Shape]],
) -> dict:
    collisions = []
    pair_clearances = {}

    def check_pair(n1: str, s1: Part.Shape, n2: str, s2: Part.Shape, tol_vol: float = 0.05):
        bb1, bb2 = s1.BoundBox, s2.BoundBox
        if not bb1.intersect(bb2):
            dist = s1.distToShape(s2)[0]
            pair_clearances[f"{n1} <-> {n2}"] = round(dist, 3)
            return
        common = s1.common(s2)
        vol = common.Volume
        if vol > tol_vol:
            collisions.append({
                "part_a": n1,
                "part_b": n2,
                "overlap_mm3": round(vol, 3),
            })
        else:
            dist = s1.distToShape(s2)[0]
            pair_clearances[f"{n1} <-> {n2}"] = round(dist, 3)

    enc_names = list(enclosure_parts.keys())
    for i in range(len(enc_names)):
        for j in range(i + 1, len(enc_names)):
            check_pair(enc_names[i], enclosure_parts[enc_names[i]], enc_names[j], enclosure_parts[enc_names[j]])

    for ename, eshape in enclosure_parts.items():
        for hname, hshape in hw_envs.items():
            check_pair(ename, eshape, hname, hshape)

    pcb_hits = []
    for ename, eshape in enclosure_parts.items():
        ebb = eshape.BoundBox
        for pname, pshape in pcb_shapes:
            if not ebb.intersect(pshape.BoundBox):
                continue
            ov = eshape.common(pshape).Volume
            if ov > 0.05:
                pcb_hits.append({
                    "enclosure_part": ename,
                    "pcb_solid": pname,
                    "overlap_mm3": round(ov, 3),
                })

    return {
        "interference_free": (len(collisions) == 0 and len(pcb_hits) == 0),
        "enclosure_and_envelope_collisions": collisions,
        "real_pcb_step_collisions": pcb_hits,
        "key_clearances_mm": pair_clearances,
    }


# =============================================================================
# 7. Main Execution Entrypoint
# =============================================================================
def build_all():
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    RENDER_DIR.mkdir(parents=True, exist_ok=True)

    parts = {
        "base_tray": build_base_tray(),
        "top_shell": build_top_shell(),
        "led_baffle": build_led_baffle(),
        "led_diffuser": build_led_diffuser(),
        "btn_mode_cap": build_button_cap(*SW_MODE_XY),
        "btn_step_cap": build_button_cap(*SW_STEP_XY),
        "rotary_knob": build_rotary_knob(),
    }

    hw_envs = build_hardware_envelopes()

    tmp_pcb_doc = FreeCAD.newDocument("RealPCBImport")
    Import.insert(str(PCB_STEP_PATH), tmp_pcb_doc.Name)
    tmp_pcb_doc.recompute()
    pcb_shapes: list[tuple[str, Part.Shape]] = []
    pcb_solid_list: list[Part.Shape] = []
    for o in tmp_pcb_doc.Objects:
        if o.TypeId == "App::Part" and hasattr(o, "Shape") and not o.Shape.isNull():
            bb = o.Shape.BoundBox
            if bb.XLength < 1e5 and bb.YLength < 1e5 and bb.ZLength < 1e5 and o.Shape.Volume > 0.1:
                if o.Label.startswith("mxfp4_carrier_pcb"):
                    continue
                pcb_shapes.append((o.Label, o.Shape.copy()))
                pcb_solid_list.append(o.Shape.copy())
        elif o.TypeId == "Part::Feature" and "mxfp4_carrier_PCB" in o.Label:
            pcb_shapes.append((o.Label, o.Shape.copy()))
            pcb_solid_list.append(o.Shape.copy())
    FreeCAD.closeDocument(tmp_pcb_doc.Name)

    audit = run_interference_audit(parts, hw_envs, pcb_shapes)

    part_reports = []
    for name, shape in parts.items():
        oriented = orient_for_print_bed(name, shape)
        rep = export_stl_and_3mf(
            name,
            oriented,
            EXPORT_DIR / f"{name}.stl",
            EXPORT_DIR / f"{name}.3mf",
        )
        m_asm = MeshPart.meshFromShape(Shape=shape, LinearDeflection=0.04, AngularDeflection=0.20, Relative=False)
        m_asm.write(str(RENDER_DIR / f"{name}.stl"))
        part_reports.append(rep)

    for hname, hshape in hw_envs.items():
        m_hw = MeshPart.meshFromShape(Shape=hshape, LinearDeflection=0.08, AngularDeflection=0.30, Relative=False)
        m_hw.write(str(RENDER_DIR / f"{hname}.stl"))

    if pcb_solid_list:
        pcb_comp = Part.makeCompound(pcb_solid_list)
        m_pcb = MeshPart.meshFromShape(Shape=pcb_comp, LinearDeflection=0.08, AngularDeflection=0.35, Relative=False)
        m_pcb.write(str(RENDER_DIR / "real_carrier_pcb.stl"))

    # Export clean, named multi-part ISO-10303 .STEP files
    asm_doc = FreeCAD.newDocument("MXFP4_Console_Assembly")
    enc_objs = []
    all_objs = []
    for name, shape in parts.items():
        feat = asm_doc.addObject("Part::Feature", name)
        feat.Label = name
        feat.Shape = shape
        enc_objs.append(feat)
        all_objs.append(feat)

    if pcb_solid_list:
        pcb_feat = asm_doc.addObject("Part::Feature", "mxfp4_carrier_pcb")
        pcb_feat.Label = "mxfp4_carrier_pcb"
        pcb_feat.Shape = Part.makeCompound(pcb_solid_list)
        all_objs.append(pcb_feat)
    for hname in ("ref_tang_nano_20k", "ref_oled_ssd1306", "ref_ec11e_encoder"):
        hfeat = asm_doc.addObject("Part::Feature", hname)
        hfeat.Label = hname
        hfeat.Shape = hw_envs[hname]
        all_objs.append(hfeat)

    asm_doc.recompute()
    Import.export(enc_objs, str(EXPORT_DIR / "mxfp4_enclosure_parts.step"))
    Import.export(all_objs, str(EXPORT_DIR / "mxfp4_console_assembly.step"))
    FreeCAD.closeDocument(asm_doc.Name)

    summary = {
        "enclosure_outer_dims_mm": [
            round(OUT_X1 - OUT_X0, 2),
            round(OUT_Y1 - OUT_Y0, 2),
            round(Z_DECK_TOP - Z_BASE_BOT, 2),
        ],
        "overall_height_with_knob_mm": round(34.40 - Z_BASE_BOT, 2),
        "pcb_solids_audited": len(pcb_shapes),
        "printable_parts": part_reports,
        "interference_audit": audit,
    }
    (EXPORT_DIR / "fitment_audit.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return parts, summary


if __name__ == "__main__" or "doc" in globals():
    _parts, _summary = build_all()
    if "doc" in globals():
        for _n, _s in _parts.items():
            _f = doc.addObject("Part::Feature", _n)
            _f.Label = _n
            _f.Shape = _s
        doc.recompute()
