/*
 * oled_ssd1306.v — Compact Pipelined 128x64 SSD1306 I2C OLED Driver (Verilog-2005)
 *
 * Drives a standard 0.96" SSD1306 I2C OLED (7-bit address 0x3C, write byte 0x78)
 * on Tang Nano 20K pins 72 (SCL) and 71 (SDA) using true hardware open-drain outputs
 * (pulls LOW via *_oe_o; releases to high-Z so PCB 4.7k pull-ups pull HIGH).
 *
 * Resource & Timing Architecture:
 *   - Runs in clk_sys (63.0 MHz), conservative I2C (~175 kHz at I2C_QUARTER_DIV=90,
 *     t_LOW = t_HIGH = t_BUF = 2.86 us for generous 4.7k pull-up rise-time margin).
 *   - Waits ~100 ms (PWRUP_WAIT) after reset before initial SSD1306 config so module RC
 *     power-on-reset settles, and periodically re-issues flicker-free init (skipping 0xAE
 *     Display OFF) every REINIT_FRAMES frames so hot-plugged OLEDs recover automatically.
 *   - Uses 1 synchronous BSRAM font ROM (oled_font_rom.v) + 2-stage column/row
 *     pipeline (ST_DATA_PREP -> ST_DATA_RD -> ST_DATA_CAP) so combinational depth
 *     stays <= 4 LUT levels (> 100 MHz timing margin, < 500 LUTs total!).
 *   - Respects dual-color OLED split (Pages 0-1 = Yellow header; Pages 2-7 = Cyan body).
 */

`default_nettype none

module oled_ssd1306 #(
    parameter integer I2C_QUARTER_DIV = 90,       // 63 MHz / (4*90) = 175 kHz I2C (generous 4.7k rise margin)
    parameter integer REFRESH_WAIT    = 1000000,  // ~15.9 ms pause between frames (~14.5 FPS)
    parameter integer PWRUP_WAIT      = 6300000,  // ~100 ms power-up settle before first init (override in sim)
    parameter integer REINIT_FRAMES   = 32        // Flicker-free periodic init refresh for hot-plug recovery
) (
    input  wire        clk,
    input  wire        rst_n,
    // Live SoC telemetry (all in clk_sys domain — zero CDC needed!)
    input  wire [2:0]  mode_i,
    input  wire        step_mode_i,
    input  wire        relu_en_i,
    input  wire [3:0]  digit_sel_i,
    input  wire [3:0]  mlp_pred_i,
    input  wire [23:0] frame_cycles_i,
    input  wire [7:0]  scale_a_i,
    input  wire [7:0]  scale_w_i,
    input  wire        sat_flag_i,
    input  wire        nan_flag_i,
    input  wire        uart_rx_seen_i,
    input  wire [63:0] pe_act_flat_i,
    input  wire [79:0] mlp_scores_flat_i,
    // Open-drain I2C output-enables (1 = pull bus LOW, 0 = release to high-Z)
    output reg         scl_oe_o,
    output reg         sda_oe_o,
    // Debug / verification pulse (1 cycle high after every complete 128x64 frame)
    output reg         frame_sent_o
);

    // -------------------------------------------------------------------------
    // 1. Frame Snapshot Registers (prevent mid-frame tearing) + 5-digit BCD
    // -------------------------------------------------------------------------
    reg [2:0]  s_mode;
    reg        s_step;
    reg        s_relu;
    reg [3:0]  s_dig;
    reg [3:0]  s_pred;
    reg [7:0]  s_sa;
    reg [7:0]  s_sw;
    reg        s_sat;
    reg        s_nan;
    reg        s_uart;
    reg [63:0] s_pe_act;
    reg [79:0] s_scores;

    // 5-digit decimal cycle count (0..99999, serial double-dabble using 4-bit LUTs — 0 ALUs!)
    reg [3:0]  bcd_d4, bcd_d3, bcd_d2, bcd_d1, bcd_d0;
    reg [16:0] bcd_shift;
    reg [4:0]  bcd_step;
    reg        bcd_busy;

    wire cyc_over = (frame_cycles_i[23:17] != 7'd0) || (frame_cycles_i[16:0] > 17'd99999);
    wire [16:0] cyc_clamped = cyc_over ? 17'd99999 : frame_cycles_i[16:0];

    function [3:0] bcd_add3;
        input [3:0] d;
        begin
            case (d)
                4'd5: bcd_add3 = 4'd8;
                4'd6: bcd_add3 = 4'd9;
                4'd7: bcd_add3 = 4'd10;
                4'd8: bcd_add3 = 4'd11;
                4'd9: bcd_add3 = 4'd12;
                default: bcd_add3 = d;
            endcase
        end
    endfunction

    wire [3:0] b0_p = bcd_add3(bcd_d0);
    wire [3:0] b1_p = bcd_add3(bcd_d1);
    wire [3:0] b2_p = bcd_add3(bcd_d2);
    wire [3:0] b3_p = bcd_add3(bcd_d3);
    wire [3:0] b4_p = bcd_add3(bcd_d4);

    // Helper: 4-bit nibble -> 6-bit font offset (ASCII - 32: '0'=16..25, 'A'=33..38)
    function [5:0] hex_off;
        input [3:0] n;
        begin
            case (n)
                4'h0: hex_off = 6'd16; 4'h1: hex_off = 6'd17; 4'h2: hex_off = 6'd18; 4'h3: hex_off = 6'd19;
                4'h4: hex_off = 6'd20; 4'h5: hex_off = 6'd21; 4'h6: hex_off = 6'd22; 4'h7: hex_off = 6'd23;
                4'h8: hex_off = 6'd24; 4'h9: hex_off = 6'd25; 4'hA: hex_off = 6'd33; 4'hB: hex_off = 6'd34;
                4'hC: hex_off = 6'd35; 4'hD: hex_off = 6'd36; 4'hE: hex_off = 6'd37; default: hex_off = 6'd38;
            endcase
        end
    endfunction

    // -------------------------------------------------------------------------
    // 2. Character & Bar Height Pre-Decode (Registered in ST_DATA_PREP!)
    // -------------------------------------------------------------------------
    reg  [2:0] cur_page;   // 0..7
    reg  [6:0] cur_col;    // 0..127
    reg  [2:0] rend_row;   // 0..7
    reg  [7:0] pixel_byte; // Vertical byte (bit 0 = top row of page, bit 7 = bottom)

    wire [3:0] char_idx = cur_col[6:3]; // 0..15
    wire [2:0] char_sub = cur_col[2:0]; // 0..7

    // ASCII -> 6-bit offset (ASCII - 32)
    reg [6:0] cur_ascii;
    reg       cur_inv;

    always @(*) begin
        cur_ascii = 7'd32; // space
        cur_inv   = 1'b0;
        case (cur_page)
            // Page 0 (Yellow top): "MXFP4 4X4 RUN RL"
            3'd0: begin
                case (char_idx)
                    4'd0:  cur_ascii = "M";
                    4'd1:  cur_ascii = "X";
                    4'd2:  cur_ascii = "F";
                    4'd3:  cur_ascii = "P";
                    4'd4:  cur_ascii = "4";
                    4'd5:  cur_ascii = " ";
                    4'd6:  cur_ascii = "4";
                    4'd7:  cur_ascii = "X";
                    4'd8:  cur_ascii = "4";
                    4'd9:  cur_ascii = " ";
                    4'd10: cur_ascii = s_step ? "S" : "R";
                    4'd11: cur_ascii = s_step ? "T" : "U";
                    4'd12: cur_ascii = s_step ? "P" : "N";
                    4'd13: cur_ascii = " ";
                    4'd14: cur_ascii = s_relu ? "R" : " ";
                    4'd15: cur_ascii = s_relu ? "L" : " ";
                    default: cur_ascii = " ";
                endcase
            end

            // Page 1 (Yellow bottom): Active mode banner (0..11) + UART/LIVE (12..15)
            3'd1: begin
                if (char_idx < 4'd12) begin
                    case (s_mode)
                        3'd0: case (char_idx)
                            4'd0: cur_ascii="S"; 4'd1: cur_ascii="O"; 4'd2: cur_ascii="B"; 4'd3: cur_ascii="E";
                            4'd4: cur_ascii="L"; 4'd5: cur_ascii=" "; 4'd6: cur_ascii="E"; 4'd7: cur_ascii="D";
                            4'd8: cur_ascii="G"; 4'd9: cur_ascii="E"; default: cur_ascii=" ";
                        endcase
                        3'd1: case (char_idx)
                            4'd0: cur_ascii="S"; 4'd1: cur_ascii="H"; 4'd2: cur_ascii="A"; 4'd3: cur_ascii="R";
                            4'd4: cur_ascii="P"; 4'd5: cur_ascii="E"; 4'd6: cur_ascii="N"; 4'd7: cur_ascii=" ";
                            4'd8: cur_ascii="3"; 4'd9: cur_ascii="X"; 4'd10: cur_ascii="3"; default: cur_ascii=" ";
                        endcase
                        3'd2: case (char_idx)
                            4'd0: cur_ascii="E"; 4'd1: cur_ascii="M"; 4'd2: cur_ascii="B"; 4'd3: cur_ascii="O";
                            4'd4: cur_ascii="S"; 4'd5: cur_ascii="S"; 4'd6: cur_ascii=" "; 4'd7: cur_ascii="3";
                            4'd8: cur_ascii="X"; 4'd9: cur_ascii="3"; default: cur_ascii=" ";
                        endcase
                        3'd3: case (char_idx)
                            4'd0: cur_ascii="G"; 4'd1: cur_ascii="A"; 4'd2: cur_ascii="U"; 4'd3: cur_ascii="S";
                            4'd4: cur_ascii="S"; 4'd5: cur_ascii=" "; 4'd6: cur_ascii="B"; 4'd7: cur_ascii="L";
                            4'd8: cur_ascii="U"; 4'd9: cur_ascii="R"; default: cur_ascii=" ";
                        endcase
                        default: case (char_idx)
                            4'd0: cur_ascii="M"; 4'd1: cur_ascii="L"; 4'd2: cur_ascii="P"; 4'd3: cur_ascii=" ";
                            4'd4: cur_ascii="D"; 4'd5: cur_ascii="I"; 4'd6: cur_ascii="G"; 4'd7: cur_ascii="I";
                            4'd8: cur_ascii="T"; default: cur_ascii=" ";
                        endcase
                    endcase
                end else begin
                    case (char_idx)
                        4'd12: cur_ascii = s_uart ? "U" : "L";
                        4'd13: cur_ascii = s_uart ? "A" : "I";
                        4'd14: cur_ascii = s_uart ? "R" : "V";
                        4'd15: cur_ascii = s_uart ? "T" : "E";
                        default: cur_ascii = " ";
                    endcase
                end
            end

            // Page 2 Left: "IN:X PRD:Y" (MLP) or "1.01GMAC/S" (Conv)
            3'd2: begin
                if (s_mode == 3'd4) begin
                    case (char_idx)
                        4'd0: cur_ascii="I"; 4'd1: cur_ascii="N"; 4'd2: cur_ascii=":"; 4'd3: cur_ascii={1'b0, hex_off(s_dig)} + 7'd32;
                        4'd4: cur_ascii=" "; 4'd5: cur_ascii="P"; 4'd6: cur_ascii="R"; 4'd7: cur_ascii="D";
                        4'd8: cur_ascii=":"; 4'd9: cur_ascii={1'b0, hex_off(s_pred)} + 7'd32;
                        default: cur_ascii=" ";
                    endcase
                end else begin
                    case (char_idx)
                        4'd0: cur_ascii="1"; 4'd1: cur_ascii="."; 4'd2: cur_ascii="0"; 4'd3: cur_ascii="1";
                        4'd4: cur_ascii="G"; 4'd5: cur_ascii="M"; 4'd6: cur_ascii="A"; 4'd7: cur_ascii="C";
                        4'd8: cur_ascii="/"; 4'd9: cur_ascii="S";
                        default: cur_ascii=" ";
                    endcase
                end
            end

            // Page 3 Left: "CYC: 46120" (5-digit decimal)
            3'd3: begin
                case (char_idx)
                    4'd0: cur_ascii="C"; 4'd1: cur_ascii="Y"; 4'd2: cur_ascii="C"; 4'd3: cur_ascii=":";
                    4'd4: cur_ascii=" ";
                    4'd5: cur_ascii = (bcd_d4 != 4'd0) ? (7'd48 + {3'd0, bcd_d4}) : " ";
                    4'd6: cur_ascii = (bcd_d4 != 4'd0 || bcd_d3 != 4'd0) ? (7'd48 + {3'd0, bcd_d3}) : " ";
                    4'd7: cur_ascii = (bcd_d4 != 4'd0 || bcd_d3 != 4'd0 || bcd_d2 != 4'd0) ? (7'd48 + {3'd0, bcd_d2}) : " ";
                    4'd8: cur_ascii = (bcd_d4 != 4'd0 || bcd_d3 != 4'd0 || bcd_d2 != 4'd0 || bcd_d1 != 4'd0) ? (7'd48 + {3'd0, bcd_d1}) : " ";
                    4'd9: cur_ascii = 7'd48 + {3'd0, bcd_d0};
                    default: cur_ascii=" ";
                endcase
            end

            // Page 4 Left: "A:XX  W:XX" (OCP E8M0 shared block exponents)
            3'd4: begin
                case (char_idx)
                    4'd0: cur_ascii="A"; 4'd1: cur_ascii=":"; 4'd2: cur_ascii={1'b0, hex_off(s_sa[7:4])} + 7'd32; 4'd3: cur_ascii={1'b0, hex_off(s_sa[3:0])} + 7'd32;
                    4'd4: cur_ascii=" "; 4'd5: cur_ascii=" ";
                    4'd6: cur_ascii="W"; 4'd7: cur_ascii=":"; 4'd8: cur_ascii={1'b0, hex_off(s_sw[7:4])} + 7'd32; 4'd9: cur_ascii={1'b0, hex_off(s_sw[3:0])} + 7'd32;
                    default: cur_ascii=" ";
                endcase
            end

            // Page 5 Left: "STAT:  OK " or inverted [SAT] / [NAN] emergency badges
            3'd5: begin
                if (!s_sat && !s_nan) begin
                    case (char_idx)
                        4'd0: cur_ascii="S"; 4'd1: cur_ascii="T"; 4'd2: cur_ascii="A"; 4'd3: cur_ascii="T";
                        4'd4: cur_ascii=":"; 4'd5: cur_ascii=" "; 4'd6: cur_ascii=" "; 4'd7: cur_ascii="O";
                        4'd8: cur_ascii="K"; default: cur_ascii=" ";
                    endcase
                end else begin
                    case (char_idx)
                        4'd0: begin cur_ascii = s_sat ? "S" : " "; cur_inv = s_sat; end
                        4'd1: begin cur_ascii = s_sat ? "A" : " "; cur_inv = s_sat; end
                        4'd2: begin cur_ascii = s_sat ? "T" : " "; cur_inv = s_sat; end
                        4'd3: cur_ascii = " ";
                        4'd4: begin cur_ascii = s_nan ? "N" : " "; cur_inv = s_nan; end
                        4'd5: begin cur_ascii = s_nan ? "A" : " "; cur_inv = s_nan; end
                        4'd6: begin cur_ascii = s_nan ? "N" : " "; cur_inv = s_nan; end
                        default: cur_ascii = " ";
                    endcase
                end
            end

            // Page 6 Left: "SCORE 0-9:" (MLP) or "RELU: ON/OFF" (Conv)
            3'd6: begin
                if (s_mode == 3'd4) begin
                    case (char_idx)
                        4'd0: cur_ascii="S"; 4'd1: cur_ascii="C"; 4'd2: cur_ascii="O"; 4'd3: cur_ascii="R";
                        4'd4: cur_ascii="E"; 4'd5: cur_ascii=" "; 4'd6: cur_ascii="0"; 4'd7: cur_ascii="-";
                        4'd8: cur_ascii="9"; 4'd9: cur_ascii=":"; default: cur_ascii=" ";
                    endcase
                end else begin
                    case (char_idx)
                        4'd0: cur_ascii="R"; 4'd1: cur_ascii="E"; 4'd2: cur_ascii="L"; 4'd3: cur_ascii="U";
                        4'd4: cur_ascii=":"; 4'd5: cur_ascii=" "; 4'd6: cur_ascii="O";
                        4'd7: cur_ascii = s_relu ? "N" : "F";
                        4'd8: cur_ascii = s_relu ? " " : "F";
                        default: cur_ascii=" ";
                    endcase
                end
            end

            // Page 7: Left="MXFP4 E2M1" (Conv), Right (chars 11..15)="4X4PE"
            3'd7: begin
                case (char_idx)
                    4'd0: cur_ascii="M"; 4'd1: cur_ascii="X"; 4'd2: cur_ascii="F"; 4'd3: cur_ascii="P";
                    4'd4: cur_ascii="4"; 4'd5: cur_ascii=" "; 4'd6: cur_ascii="E"; 4'd7: cur_ascii="2";
                    4'd8: cur_ascii="M"; 4'd9: cur_ascii="1";
                    4'd11: cur_ascii="4"; 4'd12: cur_ascii="X"; 4'd13: cur_ascii="4"; 4'd14: cur_ascii="P";
                    4'd15: cur_ascii="E";
                    default: cur_ascii=" ";
                endcase
            end
        endcase
    end

    // Explicit 10-way case for MLP sparkline bar height (zero wide shiftx muxes!)
    reg [7:0] bar_raw_c;
    always @(*) begin
        case (char_idx)
            4'd0: bar_raw_c = s_scores[ 7: 0];
            4'd1: bar_raw_c = s_scores[15: 8];
            4'd2: bar_raw_c = s_scores[23:16];
            4'd3: bar_raw_c = s_scores[31:24];
            4'd4: bar_raw_c = s_scores[39:32];
            4'd5: bar_raw_c = s_scores[47:40];
            4'd6: bar_raw_c = s_scores[55:48];
            4'd7: bar_raw_c = s_scores[63:56];
            4'd8: bar_raw_c = s_scores[71:64];
            4'd9: bar_raw_c = s_scores[79:72];
            default: bar_raw_c = 8'd0;
        endcase
    end
    // Unsigned 8-bit bar height [0..255] (tensor_engine outputs [8..252]) -> vertical threshold [7..0]
    wire [2:0] bar_thresh_c = (bar_raw_c == 8'd0) ? 3'd7 : (3'd7 - bar_raw_c[7:5]);

    // Explicit X column decode for Right 4x4 PE grid (X=91..124 -> col 0..3 & lx 0..6)
    reg       pe_x_in_c;
    reg [1:0] pe_c_c;
    reg [2:0] pe_lx_c;
    always @(*) begin
        pe_x_in_c = 1'b0;
        pe_c_c    = 2'd0;
        pe_lx_c   = 3'd0;
        if      (cur_col >= 7'd91  && cur_col <= 7'd97)  begin pe_x_in_c = 1'b1; pe_c_c = 2'd0; pe_lx_c = cur_col - 7'd91;  end
        else if (cur_col >= 7'd100 && cur_col <= 7'd106) begin pe_x_in_c = 1'b1; pe_c_c = 2'd1; pe_lx_c = cur_col - 7'd100; end
        else if (cur_col >= 7'd109 && cur_col <= 7'd115) begin pe_x_in_c = 1'b1; pe_c_c = 2'd2; pe_lx_c = cur_col - 7'd109; end
        else if (cur_col >= 7'd118 && cur_col <= 7'd124) begin pe_x_in_c = 1'b1; pe_c_c = 2'd3; pe_lx_c = cur_col - 7'd118; end
    end

    // Pipeline Stage 1 Registers (latched once per column in ST_DATA_PREP)
    reg [5:0] cur_char_off_r;
    reg       cur_inv_r;
    reg [2:0] bar_thresh_r;
    reg       pe_x_in_r;
    reg [1:0] pe_c_r;
    reg [2:0] pe_lx_r;

    // Synchronous 512x8 BSRAM Font ROM (1 cycle read latency -> 0 LUTs!)
    wire [7:0] font_row_bits;
    oled_font_rom u_oled_font (
        .clk      (clk),
        .char_off (cur_char_off_r),
        .row_idx  (rend_row),
        .row_bits (font_row_bits)
    );

    // Stage 2: Row graphics decode (tiny 2-LUT combinational logic evaluated in ST_DATA_CAP!)
    wire [5:0] abs_y = {cur_page, rend_row}; // 0..63
    wire in_pe_box_border = ((cur_col == 7'd89 || cur_col == 7'd126) && abs_y >= 6'd17 && abs_y <= 6'd54) ||
                            ((abs_y   == 6'd17 || abs_y   == 6'd54)  && cur_col >= 7'd89 && cur_col <= 7'd126);

    reg       pe_y_in;
    reg [1:0] pe_r;
    reg [2:0] pe_ly;
    always @(*) begin
        pe_y_in = 1'b0;
        pe_r    = 2'd0;
        pe_ly   = 3'd0;
        if      (abs_y >= 6'd19 && abs_y <= 6'd25) begin pe_y_in = 1'b1; pe_r = 2'd0; pe_ly = abs_y - 6'd19; end
        else if (abs_y >= 6'd28 && abs_y <= 6'd34) begin pe_y_in = 1'b1; pe_r = 2'd1; pe_ly = abs_y - 6'd28; end
        else if (abs_y >= 6'd37 && abs_y <= 6'd43) begin pe_y_in = 1'b1; pe_r = 2'd2; pe_ly = abs_y - 6'd37; end
        else if (abs_y >= 6'd46 && abs_y <= 6'd52) begin pe_y_in = 1'b1; pe_r = 2'd3; pe_ly = abs_y - 6'd46; end
    end

    // Explicit 16-way case for PE magnitude (row-major r*4 + c, matches ui_ctrl.v!)
    reg [2:0] pe_mag;
    always @(*) begin
        case ({pe_r, pe_c_r})
            4'd0:  pe_mag = s_pe_act[ 2: 0];
            4'd1:  pe_mag = s_pe_act[ 6: 4];
            4'd2:  pe_mag = s_pe_act[10: 8];
            4'd3:  pe_mag = s_pe_act[14:12];
            4'd4:  pe_mag = s_pe_act[18:16];
            4'd5:  pe_mag = s_pe_act[22:20];
            4'd6:  pe_mag = s_pe_act[26:24];
            4'd7:  pe_mag = s_pe_act[30:28];
            4'd8:  pe_mag = s_pe_act[34:32];
            4'd9:  pe_mag = s_pe_act[38:36];
            4'd10: pe_mag = s_pe_act[42:40];
            4'd11: pe_mag = s_pe_act[46:44];
            4'd12: pe_mag = s_pe_act[50:48];
            4'd13: pe_mag = s_pe_act[54:52];
            4'd14: pe_mag = s_pe_act[58:56];
            default: pe_mag = s_pe_act[62:60];
        endcase
    end

    wire pe_edge   = (pe_lx_r == 3'd0 || pe_lx_r == 3'd6 || pe_ly == 3'd0 || pe_ly == 3'd6);
    wire pe_mid3   = (pe_lx_r >= 3'd2 && pe_lx_r <= 3'd4 && pe_ly >= 3'd2 && pe_ly <= 3'd4);
    wire pe_dither = (pe_lx_r[0] ^ pe_ly[0]);

    reg pe_grid_px;
    always @(*) begin
        if (in_pe_box_border) begin
            pe_grid_px = 1'b1;
        end else if (pe_x_in_r && pe_y_in) begin
            if      (pe_mag == 3'd0) pe_grid_px = pe_edge;
            else if (pe_mag <= 3'd2) pe_grid_px = pe_edge | pe_mid3;
            else if (pe_mag <= 3'd5) pe_grid_px = pe_edge | pe_dither;
            else                     pe_grid_px = 1'b1;
        end else begin
            pe_grid_px = 1'b0;
        end
    end

    wire font_px = font_row_bits[3'd7 - char_sub] ^ (cur_inv_r && (rend_row < 3'd7));
    wire bar_px  = (char_sub >= 3'd1 && char_sub <= 3'd6) && (rend_row >= bar_thresh_r);

    reg final_px;
    always @(*) begin
        if (cur_page == 3'd1 && rend_row == 3'd7) begin
            final_px = 1'b1;
        end else if (cur_page >= 3'd2 && cur_page <= 3'd6 && cur_col == 7'd84) begin
            final_px = 1'b1;
        end else if (cur_page >= 3'd2 && cur_page <= 3'd6 && cur_col >= 7'd88) begin
            final_px = pe_grid_px;
        end else if (cur_page == 3'd7 && cur_col < 7'd80 && s_mode == 3'd4) begin
            final_px = bar_px;
        end else begin
            final_px = font_px;
        end
    end

    // -------------------------------------------------------------------------
    // 3. SSD1306 Init & Address-Reset Command ROMs
    // -------------------------------------------------------------------------
    localparam integer INIT_LEN = 26;
    reg [4:0] cmd_idx;
    reg [7:0] init_byte;

    always @(*) begin
        case (cmd_idx)
            5'd0:  init_byte = 8'h00; // Control byte: Command stream
            5'd1:  init_byte = 8'hAE; // Display OFF
            5'd2:  init_byte = 8'hD5; // Set Display Clock Divide
            5'd3:  init_byte = 8'h80;
            5'd4:  init_byte = 8'hA8; // Set Multiplex Ratio (64)
            5'd5:  init_byte = 8'h3F;
            5'd6:  init_byte = 8'hD3; // Set Display Offset (0)
            5'd7:  init_byte = 8'h00;
            5'd8:  init_byte = 8'h40; // Set Display Start Line (0)
            5'd9:  init_byte = 8'h8D; // Charge Pump Setting
            5'd10: init_byte = 8'h14; // Enable internal 3.3V->7.5V charge pump
            5'd11: init_byte = 8'h20; // Memory Addressing Mode
            5'd12: init_byte = 8'h00; // Horizontal Addressing Mode
            5'd13: init_byte = 8'hA1; // Segment Re-map (col 127 -> SEG0)
            5'd14: init_byte = 8'hC8; // COM Output Scan Dir (remapped, header UP)
            5'd15: init_byte = 8'hDA; // COM Pins Hardware Config
            5'd16: init_byte = 8'h12;
            5'd17: init_byte = 8'h81; // Contrast Control
            5'd18: init_byte = 8'hCF;
            5'd19: init_byte = 8'hD9; // Pre-charge Period
            5'd20: init_byte = 8'hF1;
            5'd21: init_byte = 8'hDB; // VCOMH Deselect Level
            5'd22: init_byte = 8'h40;
            5'd23: init_byte = 8'hA4; // Output follows GDDRAM
            5'd24: init_byte = 8'hA6; // Normal (non-inverted) display
            5'd25: init_byte = 8'hAF; // Display ON!
            default: init_byte = 8'hAF;
        endcase
    end

    localparam integer WIN_LEN = 7;
    reg [7:0] win_byte;
    always @(*) begin
        case (cmd_idx[2:0])
            3'd0: win_byte = 8'h00; // Control byte: Command stream
            3'd1: win_byte = 8'h21; // Set Column Address
            3'd2: win_byte = 8'h00; // Start Col = 0
            3'd3: win_byte = 8'h7F; // End Col   = 127
            3'd4: win_byte = 8'h22; // Set Page Address
            3'd5: win_byte = 8'h00; // Start Page = 0
            3'd6: win_byte = 8'h07; // End Page   = 7
            default: win_byte = 8'h00;
        endcase
    end

    // -------------------------------------------------------------------------
    // 4. Low-Level Open-Drain I2C Master Engine (START / TX_BYTE / STOP)
    // -------------------------------------------------------------------------
    localparam [2:0] I2C_IDLE  = 3'd0,
                     I2C_START = 3'd1,
                     I2C_BIT   = 3'd2,
                     I2C_ACK   = 3'd3,
                     I2C_STOP  = 3'd4;

    reg [2:0]  i2c_st;
    reg [1:0]  i2c_phase;
    reg [7:0]  i2c_div;
    reg [7:0]  i2c_shreg;
    reg [2:0]  i2c_bit_idx;
    reg        i2c_done;

    reg        i2c_do_start;
    reg        i2c_do_tx;
    reg        i2c_do_stop;
    reg [7:0]  i2c_tx_data;

    wire i2c_tick = (i2c_div == 8'd0);

    always @(posedge clk) begin
        if (!rst_n) begin
            i2c_st      <= I2C_IDLE;
            i2c_phase   <= 2'd0;
            i2c_div     <= 8'd0;
            i2c_shreg   <= 8'h00;
            i2c_bit_idx <= 3'd7;
            i2c_done    <= 1'b0;
            scl_oe_o    <= 1'b0;
            sda_oe_o    <= 1'b0;
        end else begin
            i2c_done <= 1'b0;
            if (i2c_st == I2C_IDLE) begin
                if (i2c_do_start) begin
                    i2c_st    <= I2C_START;
                    i2c_phase <= 2'd0;
                    i2c_div   <= I2C_QUARTER_DIV[7:0] - 8'd1;
                    scl_oe_o  <= 1'b0;
                    sda_oe_o  <= 1'b0;
                end else if (i2c_do_tx) begin
                    i2c_st      <= I2C_BIT;
                    i2c_phase   <= 2'd0;
                    i2c_div     <= I2C_QUARTER_DIV[7:0] - 8'd1;
                    i2c_shreg   <= i2c_tx_data;
                    i2c_bit_idx <= 3'd7;
                    scl_oe_o    <= 1'b1;
                    sda_oe_o    <= ~i2c_tx_data[7];
                end else if (i2c_do_stop) begin
                    i2c_st    <= I2C_STOP;
                    i2c_phase <= 2'd0;
                    i2c_div   <= I2C_QUARTER_DIV[7:0] - 8'd1;
                    scl_oe_o  <= 1'b1;
                    sda_oe_o  <= 1'b1;
                end
            end else if (!i2c_tick) begin
                i2c_div <= i2c_div - 8'd1;
            end else begin
                i2c_div <= I2C_QUARTER_DIV[7:0] - 8'd1;
                case (i2c_st)
                    I2C_START: begin
                        case (i2c_phase)
                            2'd0: begin scl_oe_o <= 1'b0; sda_oe_o <= 1'b1; i2c_phase <= 2'd1; end
                            2'd1: begin scl_oe_o <= 1'b1; sda_oe_o <= 1'b1; i2c_phase <= 2'd2; end
                            default: begin i2c_st <= I2C_IDLE; i2c_done <= 1'b1; end
                        endcase
                    end

                    I2C_BIT: begin
                        case (i2c_phase)
                            2'd0: begin scl_oe_o <= 1'b0; i2c_phase <= 2'd1; end
                            2'd1: begin scl_oe_o <= 1'b0; i2c_phase <= 2'd2; end
                            2'd2: begin scl_oe_o <= 1'b1; i2c_phase <= 2'd3; end
                            2'd3: begin
                                i2c_phase <= 2'd0;
                                if (i2c_bit_idx == 3'd0) begin
                                    i2c_st   <= I2C_ACK;
                                    sda_oe_o <= 1'b0; // Release SDA for slave ACK
                                end else begin
                                    i2c_bit_idx <= i2c_bit_idx - 3'd1;
                                    i2c_shreg   <= {i2c_shreg[6:0], 1'b0};
                                    sda_oe_o    <= ~i2c_shreg[6];
                                end
                            end
                        endcase
                    end

                    I2C_ACK: begin
                        case (i2c_phase)
                            2'd0: begin scl_oe_o <= 1'b0; sda_oe_o <= 1'b0; i2c_phase <= 2'd1; end
                            2'd1: begin scl_oe_o <= 1'b0; sda_oe_o <= 1'b0; i2c_phase <= 2'd2; end
                            2'd2: begin scl_oe_o <= 1'b1; sda_oe_o <= 1'b0; i2c_phase <= 2'd3; end
                            2'd3: begin i2c_st   <= I2C_IDLE; i2c_done <= 1'b1; end
                        endcase
                    end

                    I2C_STOP: begin
                        case (i2c_phase)
                            2'd0: begin scl_oe_o <= 1'b0; sda_oe_o <= 1'b1; i2c_phase <= 2'd1; end
                            2'd1: begin scl_oe_o <= 1'b0; sda_oe_o <= 1'b0; i2c_phase <= 2'd2; end
                            default: begin i2c_st <= I2C_IDLE; i2c_done <= 1'b1; end
                        endcase
                    end

                    default: i2c_st <= I2C_IDLE;
                endcase
            end
        end
    end

    // -------------------------------------------------------------------------
    // 5. High-Level Pipelined SSD1306 Sequencer FSM
    // -------------------------------------------------------------------------
    localparam [4:0] ST_PWRUP_WAIT  = 5'd0,
                     ST_INIT_START  = 5'd1,
                     ST_INIT_ADDR   = 5'd2,
                     ST_INIT_BYTE   = 5'd3,
                     ST_INIT_STOP   = 5'd4,
                     ST_SNAP_BCD    = 5'd5,
                     ST_WIN_START   = 5'd6,
                     ST_WIN_ADDR    = 5'd7,
                     ST_WIN_BYTE    = 5'd8,
                     ST_WIN_STOP    = 5'd9,
                     ST_DATA_START  = 5'd10,
                     ST_DATA_ADDR   = 5'd11,
                     ST_DATA_CTRL   = 5'd12,
                     ST_DATA_PREP   = 5'd13,
                     ST_DATA_RD     = 5'd14,
                     ST_DATA_CAP    = 5'd15,
                     ST_DATA_TX     = 5'd16,
                     ST_DATA_STOP   = 5'd17,
                     ST_WAIT_NEXT   = 5'd18;

    reg [4:0]  st;
    reg        op_issued;
    reg [23:0] wait_cnt;
    reg        reinit_mode;     // 0 = cold-boot init (sends 0xAE); 1 = flicker-free refresh (skips 0xAE)
    reg [5:0]  frame_reinit_cnt;

    wire [7:0] init_byte_eff = (reinit_mode && cmd_idx == 5'd1) ? 8'hA4 : init_byte;

    always @(posedge clk) begin
        if (!rst_n) begin
            st               <= ST_PWRUP_WAIT;
            op_issued        <= 1'b0;
            cmd_idx          <= 5'd0;
            cur_page         <= 3'd0;
            cur_col          <= 7'd0;
            rend_row         <= 3'd0;
            pixel_byte       <= 8'h00;
            wait_cnt         <= PWRUP_WAIT[23:0];
            reinit_mode      <= 1'b0;
            frame_reinit_cnt <= 6'd0;
            frame_sent_o     <= 1'b0;
            i2c_do_start     <= 1'b0;
            i2c_do_tx        <= 1'b0;
            i2c_do_stop      <= 1'b0;
            i2c_tx_data      <= 8'h00;
            cur_char_off_r   <= 6'd0;
            cur_inv_r        <= 1'b0;
            bar_thresh_r     <= 3'd7;
            pe_x_in_r        <= 1'b0;
            pe_c_r           <= 2'd0;
            pe_lx_r          <= 3'd0;

            s_mode   <= 3'd0; s_step <= 1'b0; s_relu <= 1'b0;
            s_dig    <= 4'd0; s_pred <= 4'd0;
            s_sa     <= 8'h7F; s_sw  <= 8'h7F;
            s_sat    <= 1'b0; s_nan  <= 1'b0; s_uart <= 1'b0;
            s_pe_act <= 64'd0; s_scores <= 80'd0;
            bcd_d4   <= 4'd0; bcd_d3 <= 4'd0; bcd_d2 <= 4'd0; bcd_d1 <= 4'd0; bcd_d0 <= 4'd0;
            bcd_shift <= 17'd0; bcd_step <= 5'd0; bcd_busy <= 1'b0;
        end else begin
            i2c_do_start <= 1'b0;
            i2c_do_tx    <= 1'b0;
            i2c_do_stop  <= 1'b0;
            frame_sent_o <= 1'b0;

            case (st)
                ST_PWRUP_WAIT: begin
                    if (wait_cnt == 24'd0) begin
                        op_issued <= 1'b0;
                        st        <= ST_INIT_START;
                    end else begin
                        wait_cnt <= wait_cnt - 24'd1;
                    end
                end

                ST_INIT_START: begin
                    if (!op_issued) begin i2c_do_start <= 1'b1; op_issued <= 1'b1; end
                    else if (i2c_done) begin op_issued <= 1'b0; st <= ST_INIT_ADDR; end
                end

                ST_INIT_ADDR: begin
                    if (!op_issued) begin i2c_do_tx <= 1'b1; i2c_tx_data <= 8'h78; op_issued <= 1'b1; end
                    else if (i2c_done) begin op_issued <= 1'b0; cmd_idx <= 5'd0; st <= ST_INIT_BYTE; end
                end

                ST_INIT_BYTE: begin
                    if (!op_issued) begin i2c_do_tx <= 1'b1; i2c_tx_data <= init_byte_eff; op_issued <= 1'b1; end
                    else if (i2c_done) begin
                        op_issued <= 1'b0;
                        if (cmd_idx == INIT_LEN - 1) st <= ST_INIT_STOP;
                        else                         cmd_idx <= cmd_idx + 5'd1;
                    end
                end

                ST_INIT_STOP: begin
                    if (!op_issued) begin i2c_do_stop <= 1'b1; op_issued <= 1'b1; end
                    else if (i2c_done) begin
                        op_issued   <= 1'b0;
                        reinit_mode <= 1'b1;
                        st          <= ST_SNAP_BCD;
                        bcd_busy    <= 1'b0;
                    end
                end

                ST_SNAP_BCD: begin
                    if (!bcd_busy) begin
                        s_mode    <= mode_i;
                        s_step    <= step_mode_i;
                        s_relu    <= relu_en_i;
                        s_dig     <= digit_sel_i;
                        s_pred    <= mlp_pred_i;
                        s_sa      <= scale_a_i;
                        s_sw      <= scale_w_i;
                        s_sat     <= sat_flag_i;
                        s_nan     <= nan_flag_i;
                        s_uart    <= uart_rx_seen_i;
                        s_pe_act  <= pe_act_flat_i;
                        s_scores  <= mlp_scores_flat_i;
                        bcd_shift <= cyc_clamped;
                        bcd_d4    <= 4'd0; bcd_d3 <= 4'd0; bcd_d2 <= 4'd0; bcd_d1 <= 4'd0; bcd_d0 <= 4'd0;
                        bcd_step  <= 5'd17;
                        bcd_busy  <= 1'b1;
                    end else if (bcd_step != 5'd0) begin
                        bcd_d4    <= {b4_p[2:0], b3_p[3]};
                        bcd_d3    <= {b3_p[2:0], b2_p[3]};
                        bcd_d2    <= {b2_p[2:0], b1_p[3]};
                        bcd_d1    <= {b1_p[2:0], b0_p[3]};
                        bcd_d0    <= {b0_p[2:0], bcd_shift[16]};
                        bcd_shift <= {bcd_shift[15:0], 1'b0};
                        bcd_step  <= bcd_step - 5'd1;
                    end else begin
                        bcd_busy  <= 1'b0;
                        op_issued <= 1'b0;
                        st        <= ST_WIN_START;
                    end
                end

                ST_WIN_START: begin
                    if (!op_issued) begin i2c_do_start <= 1'b1; op_issued <= 1'b1; end
                    else if (i2c_done) begin op_issued <= 1'b0; st <= ST_WIN_ADDR; end
                end

                ST_WIN_ADDR: begin
                    if (!op_issued) begin i2c_do_tx <= 1'b1; i2c_tx_data <= 8'h78; op_issued <= 1'b1; end
                    else if (i2c_done) begin op_issued <= 1'b0; cmd_idx <= 5'd0; st <= ST_WIN_BYTE; end
                end

                ST_WIN_BYTE: begin
                    if (!op_issued) begin i2c_do_tx <= 1'b1; i2c_tx_data <= win_byte; op_issued <= 1'b1; end
                    else if (i2c_done) begin
                        op_issued <= 1'b0;
                        if (cmd_idx == WIN_LEN - 1) st <= ST_WIN_STOP;
                        else                        cmd_idx <= cmd_idx + 5'd1;
                    end
                end

                ST_WIN_STOP: begin
                    if (!op_issued) begin i2c_do_stop <= 1'b1; op_issued <= 1'b1; end
                    else if (i2c_done) begin op_issued <= 1'b0; st <= ST_DATA_START; end
                end

                ST_DATA_START: begin
                    if (!op_issued) begin i2c_do_start <= 1'b1; op_issued <= 1'b1; end
                    else if (i2c_done) begin op_issued <= 1'b0; st <= ST_DATA_ADDR; end
                end

                ST_DATA_ADDR: begin
                    if (!op_issued) begin i2c_do_tx <= 1'b1; i2c_tx_data <= 8'h78; op_issued <= 1'b1; end
                    else if (i2c_done) begin op_issued <= 1'b0; st <= ST_DATA_CTRL; end
                end

                ST_DATA_CTRL: begin
                    if (!op_issued) begin i2c_do_tx <= 1'b1; i2c_tx_data <= 8'h40; op_issued <= 1'b1; end
                    else if (i2c_done) begin
                        op_issued  <= 1'b0;
                        cur_page   <= 3'd0;
                        cur_col    <= 7'd0;
                        rend_row   <= 3'd0;
                        pixel_byte <= 8'h00;
                        st         <= ST_DATA_PREP;
                    end
                end

                // Stage 1: Latch character offset, bar threshold, and PE column for current (cur_page, cur_col)
                ST_DATA_PREP: begin
                    cur_char_off_r <= cur_ascii[5:0] - 6'd32;
                    cur_inv_r      <= cur_inv;
                    bar_thresh_r   <= bar_thresh_c;
                    pe_x_in_r      <= pe_x_in_c;
                    pe_c_r         <= pe_c_c;
                    pe_lx_r        <= pe_lx_c;
                    rend_row       <= 3'd0;
                    pixel_byte     <= 8'h00;
                    st             <= ST_DATA_RD;
                end

                // Stage 2a: Synchronous 1-cycle BSRAM font ROM read for (cur_char_off_r, rend_row)
                ST_DATA_RD: begin
                    st <= ST_DATA_CAP;
                end

                // Stage 2b: Capture single pixel bit into pixel_byte[rend_row]
                ST_DATA_CAP: begin
                    pixel_byte[rend_row] <= final_px;
                    if (rend_row == 3'd7) begin
                        rend_row  <= 3'd0;
                        op_issued <= 1'b0;
                        st        <= ST_DATA_TX;
                    end else begin
                        rend_row <= rend_row + 3'd1;
                        st       <= ST_DATA_RD;
                    end
                end

                ST_DATA_TX: begin
                    if (!op_issued) begin i2c_do_tx <= 1'b1; i2c_tx_data <= pixel_byte; op_issued <= 1'b1; end
                    else if (i2c_done) begin
                        op_issued <= 1'b0;
                        if (cur_col == 7'd127) begin
                            cur_col <= 7'd0;
                            if (cur_page == 3'd7) begin
                                st <= ST_DATA_STOP;
                            end else begin
                                cur_page <= cur_page + 3'd1;
                                st       <= ST_DATA_PREP;
                            end
                        end else begin
                            cur_col <= cur_col + 7'd1;
                            st      <= ST_DATA_PREP;
                        end
                    end
                end

                ST_DATA_STOP: begin
                    if (!op_issued) begin i2c_do_stop <= 1'b1; op_issued <= 1'b1; end
                    else if (i2c_done) begin
                        op_issued    <= 1'b0;
                        frame_sent_o <= 1'b1;
                        wait_cnt     <= REFRESH_WAIT[23:0];
                        st           <= ST_WAIT_NEXT;
                    end
                end

                ST_WAIT_NEXT: begin
                    if (wait_cnt == 24'd0) begin
                        if (frame_reinit_cnt >= REINIT_FRAMES[5:0] - 6'd1) begin
                            frame_reinit_cnt <= 6'd0;
                            op_issued        <= 1'b0;
                            st               <= ST_INIT_START; // Periodic flicker-free refresh (hot-plug safe!)
                        end else begin
                            frame_reinit_cnt <= frame_reinit_cnt + 6'd1;
                            st               <= ST_SNAP_BCD;
                        end
                    end else begin
                        wait_cnt <= wait_cnt - 24'd1;
                    end
                end

                default: st <= ST_PWRUP_WAIT;
            endcase
        end
    end

endmodule
