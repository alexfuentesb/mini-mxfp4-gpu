"""
Full OSS CAD Suite FPGA build flow for Sipeed Tang Nano 20K (GW2AR-LV18QN88C8/I7):
  1. yosys synth_gowin   -> fpga/build/mxfp4_tang20k.syn.json
  2. nextpnr-himbaechel  -> fpga/build/mxfp4_tang20k.pnr.json (with timing report)
  3. gowin_pack          -> fpga/build/mxfp4_tang20k.fs

Usage:
  python fpga/build/build_fpga.py                # Full synthesis, PnR, and bitstream pack
  python fpga/build/build_fpga.py --check-tools  # Fast toolchain & version sanity check only
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent.parent
SRC = ROOT / "src"
FPGA_RTL = ROOT / "fpga" / "rtl"
BUILD = ROOT / "fpga" / "build"

# Known upstream YosysHQ/nextpnr regression(s) on Gowin GW2A-18C:
# Commit de88e260 crashes in GowinImpl::postPlace() -> create_passthrough_luts()
# with `std::out_of_range: vector::_M_range_check: __n (18446744073709551615) >= 3080`
# on CFU rows that lack RAM16SDP4 (RAMW_Z). OSS CAD Suite 2026-12-25 (8ea7f133) is verified clean.
KNOWN_BROKEN_NEXTPNR_REVS = (
    "gde88e260",
)

VERILOG_SOURCES = [
    SRC / "mxfp4_mac.v",
    SRC / "scale_unit.v",
    FPGA_RTL / "bram_sdp.v",
    FPGA_RTL / "mlp_weights_rom.v",
    FPGA_RTL / "font_rom_8x8.v",
    FPGA_RTL / "systolic_4x4.v",
    FPGA_RTL / "tensor_engine.v",
    FPGA_RTL / "hud_renderer.v",
    FPGA_RTL / "hdmi_dvi_tx.v",
    FPGA_RTL / "ui_ctrl.v",
    FPGA_RTL / "uart_bridge.v",
    FPGA_RTL / "oled_font_rom.v",
    FPGA_RTL / "oled_ssd1306.v",
    FPGA_RTL / "top_tang20k.v",
]


def _probe_version(binary: str, env=None) -> str:
    """Return the first non-empty version line from `<binary> --version`."""
    try:
        proc = subprocess.run(
            [binary, "--version"],
            capture_output=True,
            text=True,
            env=env,
            timeout=10,
        )
    except FileNotFoundError as exc:
        raise RuntimeError(f"Required tool not found: {binary}") from exc
    combined = ((proc.stdout or "") + "\n" + (proc.stderr or "")).strip()
    for line in combined.splitlines():
        if line.strip():
            return line.strip()
    return "(unknown version)"


def _infer_oss_cad_pythonhome(yosys_bin: str | None) -> str | None:
    """If running a side-by-side nextpnr binary on Windows, locate OSS CAD Suite's PYTHONHOME."""
    if "NEXTPNR_PYTHONHOME" in os.environ:
        return os.environ["NEXTPNR_PYTHONHOME"]
    if not yosys_bin:
        return None
    root = Path(yosys_bin).resolve().parent.parent
    if (root / "lib" / "python3.11").is_dir() or (root / "lib" / "python3.12").is_dir():
        return str(root)
    return None


def _is_broken_nextpnr(version_str: str) -> str | None:
    for rev in KNOWN_BROKEN_NEXTPNR_REVS:
        if rev in version_str:
            return rev
    return None


def resolve_nextpnr(yosys_bin: str | None, allow_broken: bool = False) -> tuple[str, dict[str, str], str]:
    """
    Resolve a working `nextpnr-himbaechel` binary and environment.

    Resolution order:
      1. Explicit `NEXTPNR_HIMBAECHEL` environment variable.
      2. Local gitignored verified tool drop-in under `fpga/build/.tools/nextpnr-8ea7f133/bin/`.
      3. `nextpnr-himbaechel` on `PATH`.
    """
    exe_name = "nextpnr-himbaechel.exe" if os.name == "nt" else "nextpnr-himbaechel"
    pnr_env = os.environ.copy()
    inferred_pyhome = _infer_oss_cad_pythonhome(yosys_bin)

    candidates: list[tuple[str, str, bool]] = []
    explicit = os.environ.get("NEXTPNR_HIMBAECHEL")
    if explicit:
        candidates.append(("NEXTPNR_HIMBAECHEL env", explicit, True))
    else:
        local_verified = BUILD / ".tools" / "nextpnr-8ea7f133" / "bin" / exe_name
        if local_verified.is_file():
            candidates.append(("local verified drop-in", str(local_verified), True))
        on_path = shutil.which("nextpnr-himbaechel")
        if on_path:
            candidates.append(("PATH", on_path, False))

    if not candidates:
        raise RuntimeError(
            "Could not find `nextpnr-himbaechel` on PATH or in `NEXTPNR_HIMBAECHEL`.\n"
            "Install OSS CAD Suite (verified release: 2026-12-25 / nextpnr-0.11.1-230-g8ea7f133)\n"
            "and add its `bin/` directory to PATH."
        )

    last_broken: tuple[str, str, str] | None = None
    for source, candidate, needs_pyhome in candidates:
        cand_path = Path(candidate)
        if source != "PATH" and not cand_path.is_file():
            raise RuntimeError(f"{source} points to missing binary: {candidate}")
        cand_env = pnr_env.copy()
        if needs_pyhome and inferred_pyhome:
            cand_env["PYTHONHOME"] = inferred_pyhome
        version_str = _probe_version(candidate, env=cand_env)
        broken_rev = _is_broken_nextpnr(version_str)
        if broken_rev and not allow_broken:
            last_broken = (candidate, version_str, broken_rev)
            continue
        if broken_rev and allow_broken:
            print(f"WARNING: Proceeding with known-broken nextpnr ({broken_rev}) due to --allow-broken-nextpnr.")
        print(f"Using nextpnr-himbaechel ({source}): {candidate}")
        print(f"  Version: {version_str}")
        return candidate, cand_env, version_str

    assert last_broken is not None
    bad_bin, bad_ver, bad_rev = last_broken
    raise RuntimeError(
        "\n"
        "=============================================================================\n"
        f"ABORTED: Detected known-broken nextpnr-himbaechel build ({bad_rev})!\n"
        f"  Binary : {bad_bin}\n"
        f"  Version: {bad_ver}\n"
        "\n"
        "Why: Upstream YosysHQ/nextpnr commit `de88e260` (OSS CAD Suite 2026-12-26)\n"
        "crashes during Gowin GW2A-18C post-placement (`create_passthrough_luts`)\n"
        "with `std::out_of_range: vector::_M_range_check ... >= 3080`.\n"
        "\n"
        "How to fix:\n"
        "  1. Use OSS CAD Suite 2026-12-25 (`nextpnr-0.11.1-230-g8ea7f133`), or a\n"
        "     newer upstream build with the Gowin `postPlace()` fix.\n"
        "  2. Either place `bin/nextpnr-himbaechel` + `share/nextpnr/himbaechel/gowin`\n"
        f"     under `{BUILD / '.tools' / 'nextpnr-8ea7f133'}` (gitignored), OR set:\n"
        "       NEXTPNR_HIMBAECHEL=/path/to/verified/nextpnr-himbaechel\n"
        "       NEXTPNR_PYTHONHOME=/path/to/oss-cad-suite   # (Windows only)\n"
        "  (Pass `--allow-broken-nextpnr` only if testing a patched build.)\n"
        "============================================================================="
    )


def _run(cmd, log_path: Path, env=None):
    print(f"\n>>> {' '.join(str(c) for c in cmd)}")
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
    log_path.write_text(combined, encoding="utf-8")
    if proc.returncode != 0:
        print(combined[-4000:])
        raise RuntimeError(f"Command failed (rc={proc.returncode}): {cmd[0]}")
    return combined


def main():
    parser = argparse.ArgumentParser(description="Build Tang Nano 20K MXFP4 Tensor SoC bitstream.")
    parser.add_argument(
        "--check-tools",
        action="store_true",
        help="Verify yosys, nextpnr-himbaechel, and gowin_pack versions and exit.",
    )
    parser.add_argument(
        "--allow-broken-nextpnr",
        action="store_true",
        help="Bypass the known-broken nextpnr commit guard (for debugging upstream fixes).",
    )
    args = parser.parse_args()

    yosys_bin = shutil.which("yosys")
    if not yosys_bin:
        raise RuntimeError("`yosys` not found on PATH. Add OSS CAD Suite `bin/` to PATH.")
    gowin_pack_bin = shutil.which("gowin_pack")
    if not gowin_pack_bin:
        raise RuntimeError("`gowin_pack` not found on PATH. Add OSS CAD Suite `bin/` to PATH.")

    print(f"Using yosys     : {yosys_bin} ({_probe_version(yosys_bin)})")
    nextpnr_bin, pnr_env, _ = resolve_nextpnr(yosys_bin, allow_broken=args.allow_broken_nextpnr)
    print(f"Using gowin_pack: {gowin_pack_bin}")

    if args.check_tools:
        print("\nToolchain check PASSED.")
        return 0

    BUILD.mkdir(parents=True, exist_ok=True)
    syn_json = BUILD / "mxfp4_tang20k.syn.json"
    pnr_json = BUILD / "mxfp4_tang20k.pnr.json"
    fs_out = BUILD / "mxfp4_tang20k.fs"
    cst_file = BUILD / "tangnano20k.cst"
    sdc_file = BUILD / "tangnano20k.sdc"

    # 1. Yosys synthesis targeting Gowin GW2A/GW2AR
    read_cmd = " ".join(f'"{p.as_posix()}"' for p in VERILOG_SOURCES)
    yosys_script = (
        f"read_verilog {read_cmd}; "
        f"synth_gowin -top top_tang20k -family gw2a -json \"{syn_json.as_posix()}\""
    )
    _run([yosys_bin, "-p", yosys_script], BUILD / "yosys.log")
    print("Yosys synthesis succeeded ->", syn_json)

    # 2. Place & Route with nextpnr-himbaechel (with multi-clock SDC constraints)
    pnr_out = _run(
        [
            nextpnr_bin,
            "--json", str(syn_json),
            "--write", str(pnr_json),
            "--device", "GW2AR-LV18QN88C8/I7",
            "--vopt", "family=GW2A-18C",
            "--vopt", f"cst={cst_file}",
            "--sdc", str(sdc_file),
            "--report", str(BUILD / "pnr_report.json"),
        ],
        BUILD / "nextpnr.log",
        env=pnr_env,
    )
    print("nextpnr-himbaechel succeeded ->", pnr_json)

    # Print Device Utilisation & Timing Summary directly from nextpnr output
    in_summary = False
    for line in pnr_out.splitlines():
        if "Device utilisation:" in line or "Max frequency for clock" in line or "Max delay" in line:
            in_summary = True
        if in_summary:
            print(line)
        if in_summary and line.strip().startswith("Info: Program finished"):
            break

    # 3. Bitstream generation with gowin_pack
    _run(
        [
            gowin_pack_bin,
            "-c",
            "-d", "GW2A-18C",
            "-o", str(fs_out),
            str(pnr_json),
        ],
        BUILD / "gowin_pack.log",
    )
    size_kb = fs_out.stat().st_size / 1024.0
    print(f"\nSUCCESS: Built Tang Nano 20K bitstream -> {fs_out} ({size_kb:.1f} KB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
