# tangnano20k.sdc — Multi-Clock Timing Constraints for Tang Nano 20K MXFP4 Tensor SoC
# Clock tree:
#   clk_27m    :  27.000 MHz (37.037 ns) — Onboard XTAL -> rPLL CLKIN
#   clk_serial : 126.000 MHz ( 7.937 ns) — rPLL CLKOUT  -> OSER10 FCLK + CLKDIV
#   clk_sys    :  63.000 MHz (15.873 ns) — rPLL CLKOUTD -> 4x4 MXFP4 Tensor Core, UART, UI
#   clk_pix    :  25.200 MHz (39.683 ns) — CLKDIV(/5)   -> 640x480@60Hz HUD & HDMI TMDS

create_clock -name clk_27m    -period 37.037 [get_nets clk_27m_IBUF_I_O]
create_clock -name clk_serial -period  7.937 [get_nets clk_serial]
create_clock -name clk_sys    -period 15.873 [get_nets clk_sys]
create_clock -name clk_pix    -period 39.683 [get_nets clk_pix]
