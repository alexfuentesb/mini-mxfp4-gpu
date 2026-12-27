"""
Local cocotb + Icarus Verilog runner for Phase 5A FPGA SoC verification:
  1. systolic_4x4 bit-exact + bias + ReLU suite
  2. ui_ctrl rotary encoder + buttons + exact 63 MHz WS2812B timing suite
  3. Full top_tang20k SoC + UART + 10/10 MLP + 640x480 HDMI preview PNG capture
"""

from pathlib import Path
import sys
import xml.etree.ElementTree as ET

from cocotb_tools.runner import get_runner

ROOT = Path(__file__).resolve().parent.parent.parent
SRC = ROOT / "src"
FPGA_RTL = ROOT / "fpga" / "rtl"
FPGA_SIM = ROOT / "fpga" / "sim"


def _check_xml(xml_path: Path, name: str):
    tree = ET.parse(xml_path)
    root = tree.getroot()
    fails = root.findall(".//failure") + root.findall(".//error")
    cases = root.findall(".//testcase")
    if not cases or fails:
        raise RuntimeError(f"{name} FAILED ({len(fails)} failure(s)) in {xml_path}")
    print(f"  -> {name}: {len(cases)}/{len(cases)} PASSED")


def run_suite(name: str, sources, toplevel: str, testcase: str, params=None):
    print(f"\n=== Running {name} ===")
    runner = get_runner("icarus")
    build_dir = FPGA_SIM / "sim_build" / name
    xml_path = build_dir / "results.xml"
    runner.build(
        sources=sources,
        hdl_toplevel=toplevel,
        parameters=params or {},
        build_args=["-g2005", "-Wall"],
        timescale=("1ns", "1ps"),
        build_dir=build_dir,
        always=True,
    )
    runner.test(
        hdl_toplevel=toplevel,
        test_module="test_fpga",
        testcase=testcase,
        test_dir=FPGA_SIM,
        results_xml=str(xml_path),
    )
    _check_xml(xml_path, name)


def main():
    run_suite(
        "sys4x4",
        [SRC / "mxfp4_mac.v", FPGA_RTL / "systolic_4x4.v"],
        "systolic_4x4",
        "test_systolic_4x4_bit_exact",
    )
    run_suite(
        "ui_ws2812",
        [FPGA_RTL / "ui_ctrl.v"],
        "ui_ctrl",
        "test_ui_rotary_and_ws2812b",
        # Keep real 63 MHz WS_TRESET=19000 (301.6 us > 280 us V5 spec) to prove exact latch timing!
        params={"DEBOUNCE_CYCLES": 8},
    )
    run_suite(
        "uart_wd",
        [FPGA_RTL / "uart_bridge.v"],
        "uart_bridge",
        "test_uart_watchdog_recovery",
        params={"BAUD_DIV": 8, "RX_TIMEOUT_CYC": 160},
    )
    run_suite(
        "oled_i2c",
        [FPGA_RTL / "oled_font_rom.v", FPGA_RTL / "oled_ssd1306.v"],
        "oled_ssd1306",
        "test_oled_ssd1306_i2c_and_preview",
        params={"I2C_QUARTER_DIV": 2, "REFRESH_WAIT": 16, "PWRUP_WAIT": 64, "REINIT_FRAMES": 2},
    )
    run_suite(
        "soc_hdmi",
        [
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
            FPGA_SIM / "tb_hdmi_capture.v",
        ],
        "tb_hdmi_capture",
        "test_soc_mlp_and_hdmi_frame",
    )
    print("\nALL FPGA SIMULATION SUITES (4x4, WS2812B, OLED I2C, SOC+HDMI) PASSED!")


if __name__ == "__main__":
    sys.exit(main())
