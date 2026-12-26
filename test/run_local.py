"""
Local Windows/Linux test runner for Mini MXFP4 Systolic Tensor Core.
Runs:
  1. Standalone unit tests on mxfp4_mac.v (256/256 E2M1 products + saturation)
  2. Standalone unit tests on scale_unit.v (pipelined RNE/saturation/NaN sweep)
  3. Full pin-level top-level cocotb suite (test/test.py on test/tb.v)
"""

from pathlib import Path
import sys
import xml.etree.ElementTree as ET

from cocotb_tools.runner import get_runner

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TEST = ROOT / "test"

RTL_SOURCES = [
    SRC / "mxfp4_mac.v",
    SRC / "systolic_array.v",
    SRC / "scale_unit.v",
    SRC / "stream_ctrl.v",
    SRC / "project.v",
]


def _assert_results_passed(results_xml: Path, suite_name: str):
    tree = ET.parse(results_xml)
    root = tree.getroot()
    failures = root.findall(".//failure")
    errors = root.findall(".//error")
    testcases = root.findall(".//testcase")
    if not testcases:
        raise RuntimeError(f"{suite_name}: zero testcases executed in {results_xml}")
    if failures or errors:
        raise RuntimeError(
            f"{suite_name}: {len(failures)} failure(s), {len(errors)} error(s) in {results_xml}"
        )
    print(f"  -> {suite_name}: {len(testcases)}/{len(testcases)} tests PASSED")


def run_suite(name: str, sources, toplevel: str, test_module: str, testcase=None):
    print(f"\n=== Running {name} ===")
    runner = get_runner("icarus")
    build_dir = TEST / "sim_build" / name
    results_xml = build_dir / "results.xml"
    runner.build(
        sources=sources,
        hdl_toplevel=toplevel,
        includes=[SRC],
        build_args=["-g2005", "-Wall"],
        timescale=("1ns", "1ps"),
        build_dir=build_dir,
        always=True,
    )
    runner.test(
        hdl_toplevel=toplevel,
        test_module=test_module,
        testcase=testcase,
        test_dir=TEST,
        results_xml=str(results_xml),
    )
    _assert_results_passed(results_xml, name)


def main():
    run_suite(
        "unit_mac",
        [SRC / "mxfp4_mac.v"],
        "mxfp4_mac",
        "test_unit",
        testcase="test_mac_exhaustive_all_256_products,test_mac_accumulator_saturation",
    )
    run_suite(
        "unit_scale",
        [SRC / "scale_unit.v"],
        "scale_unit",
        "test_unit",
        testcase="test_scale_unit_corner_sweep",
    )
    run_suite(
        "top_pin_level",
        RTL_SOURCES + [TEST / "tb.v"],
        "tb",
        "test",
    )
    print("\nALL LOCAL VERIFICATION SUITES PASSED!")


if __name__ == "__main__":
    sys.exit(main())
