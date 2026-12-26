/*
 * hud_renderer.v — Live 640x480 Silicon Lab HDMI HUD & Systolic Visualizer
 *
 * 2-cycle registered pixel pipeline matching hdmi_dvi_tx's 2-cycle sync delay:
 *   Cycle 0 (px_x, px_y): Drive Input/Output BSRAM addresses & precompute region flags
 *   Cycle 1 (d1):         BSRAM data arrives, look up 8x8 bitmap font pixel
 *   Cycle 2 (r_o,g_o,b_o): Register final crisp RGB888 pixel
 *
 * Screen Layout (640x480):
 *   y=  0.. 43 : Header bar — "MXFP4 TENSOR SOC 4X4", live mode badge, RUN/STEP, 63MHZ
 *   y= 50.. 61 : Viewport captions
 *   y= 64..319 : Left 256x256 Input Frame (x=16..271) | Right 256x256 MXFP4 Output (x=292..547)
 *                Far-right status pills (x=560..627): LOCK, UART, SAT, NAN, RELU
 *   y=334..468 : Bottom-left Live 4x4 Systolic PE Activity Grid (16 glowing PE tiles)
 *                Bottom-right Live Hardware Telemetry (cycles, 1.008 GMAC/S, E8M0, flags)
 */

`default_nettype none

module hud_renderer (
    input  wire        clk_pix,
    input  wire        rst,
    input  wire [9:0]  px_x,
    input  wire [9:0]  px_y,
    // BSRAM pixel read interfaces (1-cycle read latency)
    output wire [11:0] vid_in_addr,
    input  wire [7:0]  vid_in_data,
    output wire [11:0] vid_out_addr,
    input  wire [7:0]  vid_out_data,
    // Synchronized telemetry from clk_sys
    input  wire        pll_locked,
    input  wire        uart_rx_seen,
    input  wire [2:0]  mode_i,
    input  wire        step_mode_i,
    input  wire        relu_en_i,
    input  wire [3:0]  digit_sel_i,
    input  wire [3:0]  enc_pos_i,
    input  wire [23:0] frame_cycles_i,
    input  wire [7:0]  scale_a_i,
    input  wire [7:0]  scale_w_i,
    input  wire        sat_flag_i,
    input  wire        nan_flag_i,
    input  wire [63:0] pe_act_flat_i,
    input  wire [3:0]  mlp_pred_i,
    input  wire [79:0] mlp_scores_flat_i,
    // Registered RGB888 output (2 cycles after px_x, px_y)
    output reg  [7:0]  r_o,
    output reg  [7:0]  g_o,
    output reg  [7:0]  b_o
);

    // -------------------------------------------------------------------------
    // Palette Constants ("Silicon Lab Instrument": Obsidian, Copper, Cyan, Lime)
    // -------------------------------------------------------------------------
    localparam [23:0] COL_BG       = 24'h0B0E14;
    localparam [23:0] COL_PANEL    = 24'h131822;
    localparam [23:0] COL_HEADER   = 24'h101622;
    localparam [23:0] COL_BORDER   = 24'h2A3446;
    localparam [23:0] COL_COPPER   = 24'hEBA444;
    localparam [23:0] COL_CYAN     = 24'h36D8C5;
    localparam [23:0] COL_LIME     = 24'h8BE25C;
    localparam [23:0] COL_CRIMSON  = 24'hF25F5C;
    localparam [23:0] COL_INK      = 24'hF1EFE9;
    localparam [23:0] COL_MUTED    = 24'h8D99AE;

    // -------------------------------------------------------------------------
    // Stage 0: Drive BSRAM addresses directly from (px_x, px_y)
    // -------------------------------------------------------------------------
    // Left viewport:  x = 16..271  (256px = 64 x 4), y = 64..319 (256px = 64 x 4)
    // Right viewport: x = 292..547 (256px = 64 x 4), y = 64..319 (256px = 64 x 4)
    wire [9:0] lx_rel = px_x - 10'd16;
    wire [9:0] rx_rel = px_x - 10'd292;
    wire [9:0] vy_rel = px_y - 10'd64;

    assign vid_in_addr  = {vy_rel[7:2], lx_rel[7:2]};
    assign vid_out_addr = {vy_rel[7:2], rx_rel[7:2]};

    // Pipeline (px_x, px_y) by 1 cycle to align with BSRAM rd_data
    reg [9:0] x1, y1;
    always @(posedge clk_pix) begin
        if (rst) begin
            x1 <= 10'd0;
            y1 <= 10'd0;
        end else begin
            x1 <= px_x;
            y1 <= px_y;
        end
    end

    // -------------------------------------------------------------------------
    // Hex/Decimal Character Helpers
    // -------------------------------------------------------------------------
    function [6:0] hex_char;
        input [3:0] nib;
        begin
            hex_char = (nib < 4'd10) ? (7'd48 + {3'd0, nib}) : (7'd55 + {3'd0, nib});
        end
    endfunction

    // -------------------------------------------------------------------------
    // Stage 1: Determine Text Character & Color at (x1, y1)
    // -------------------------------------------------------------------------
    reg [6:0]  txt_ch;
    reg [2:0]  txt_row;
    reg [2:0]  txt_col;
    reg [23:0] txt_fg;
    reg        txt_active;

    wire [9:0] hx_2x = (x1 - 10'd16) >> 1; // 2x scaled header title (16x16 per char)
    wire [9:0] hy_2x = (y1 - 10'd14) >> 1;

    wire [9:0] tx_c  = x1[9:3]; // 8px character grid
    wire [2:0] tx_px = x1[2:0];

    // Telemetry lines at bottom-right (x1 = 304..615, y1 = 358..455, 16px row pitch)
    wire [9:0] tel_dx = x1 - 10'd304;
    wire [5:0] tel_ci = tel_dx[8:3];
    wire [9:0] tel_dy = y1 - 10'd356;
    wire [2:0] tel_ln = tel_dy[6:4]; // 0..5

    // Status pills on far-right (x1 = 564..623, y1 = 72..312, 5 pills spaced 48px)
    wire [9:0] st_dy  = y1 - 10'd72;
    wire [2:0] st_idx = st_dy[8:5]; // 32px pitch? Better explicit ranges below

    always @(*) begin
        txt_ch     = 7'd32;
        txt_row    = 3'd0;
        txt_col    = 3'd0;
        txt_fg     = COL_INK;
        txt_active = 1'b0;

        // 1. Header 2x Title: "MXFP4 TENSOR SOC 4X4" at x=16..335, y=14..29
        if (y1 >= 10'd14 && y1 < 10'd30 && x1 >= 10'd16 && x1 < 10'd336) begin
            txt_active = 1'b1;
            txt_row    = hy_2x[2:0];
            txt_col    = hx_2x[2:0];
            txt_fg     = (hx_2x[7:3] < 5'd5) ? COL_CYAN : COL_INK;
            case (hx_2x[7:3])
                5'd0:  txt_ch = "M"; 5'd1:  txt_ch = "X"; 5'd2:  txt_ch = "F"; 5'd3:  txt_ch = "P";
                5'd4:  txt_ch = "4"; 5'd5:  txt_ch = " "; 5'd6:  txt_ch = "T"; 5'd7:  txt_ch = "E";
                5'd8:  txt_ch = "N"; 5'd9:  txt_ch = "S"; 5'd10: txt_ch = "O"; 5'd11: txt_ch = "R";
                5'd12: txt_ch = " "; 5'd13: txt_ch = "S"; 5'd14: txt_ch = "O"; 5'd15: txt_ch = "C";
                5'd16: txt_ch = " "; 5'd17: txt_ch = "4"; 5'd18: txt_ch = "X"; 5'd19: txt_ch = "4";
                default: txt_ch = " ";
            endcase
        end
        // 2. Header Mode Badge at x=364..515, y=18..25
        else if (y1 >= 10'd18 && y1 < 10'd26 && x1 >= 10'd364 && x1 < 10'd516) begin
            txt_active = 1'b1;
            txt_row    = y1[2:0] - 3'd2;
            txt_col    = (x1 - 10'd364);
            txt_fg     = COL_COPPER;
            case ((x1 - 10'd364) >> 3)
                10'd0: txt_ch = "M"; 10'd1: txt_ch = "O"; 10'd2: txt_ch = "D"; 10'd3: txt_ch = "E";
                10'd4: txt_ch = ":"; 10'd5: txt_ch = " ";
                default: begin
                    case (mode_i)
                        3'd0: case ((x1 - 10'd412) >> 3)
                            10'd0: txt_ch="S"; 10'd1: txt_ch="O"; 10'd2: txt_ch="B"; 10'd3: txt_ch="E";
                            10'd4: txt_ch="L"; 10'd5: txt_ch=" "; 10'd6: txt_ch="E"; 10'd7: txt_ch="D";
                            10'd8: txt_ch="G"; 10'd9: txt_ch="E"; default: txt_ch=" ";
                        endcase
                        3'd1: case ((x1 - 10'd412) >> 3)
                            10'd0: txt_ch="S"; 10'd1: txt_ch="H"; 10'd2: txt_ch="A"; 10'd3: txt_ch="R";
                            10'd4: txt_ch="P"; 10'd5: txt_ch="E"; 10'd6: txt_ch="N"; default: txt_ch=" ";
                        endcase
                        3'd2: case ((x1 - 10'd412) >> 3)
                            10'd0: txt_ch="E"; 10'd1: txt_ch="M"; 10'd2: txt_ch="B"; 10'd3: txt_ch="O";
                            10'd4: txt_ch="S"; 10'd5: txt_ch="S"; default: txt_ch=" ";
                        endcase
                        3'd3: case ((x1 - 10'd412) >> 3)
                            10'd0: txt_ch="G"; 10'd1: txt_ch="A"; 10'd2: txt_ch="U"; 10'd3: txt_ch="S";
                            10'd4: txt_ch="S"; 10'd5: txt_ch=" "; 10'd6: txt_ch="B"; 10'd7: txt_ch="L";
                            10'd8: txt_ch="U"; 10'd9: txt_ch="R"; default: txt_ch=" ";
                        endcase
                        default: case ((x1 - 10'd412) >> 3)
                            10'd0: txt_ch="M"; 10'd1: txt_ch="L"; 10'd2: txt_ch="P"; 10'd3: txt_ch=" ";
                            10'd4: txt_ch="D"; 10'd5: txt_ch="I"; 10'd6: txt_ch="G"; 10'd7: txt_ch="I";
                            10'd8: txt_ch="T"; default: txt_ch=" ";
                        endcase
                    endcase
                end
            endcase
        end
        // 3. Header RUN / STEP + 63MHZ at x=536..623, y=18..25
        else if (y1 >= 10'd18 && y1 < 10'd26 && x1 >= 10'd536 && x1 < 10'd624) begin
            txt_active = 1'b1;
            txt_row    = y1[2:0] - 3'd2;
            txt_col    = (x1 - 10'd536);
            txt_fg     = step_mode_i ? COL_COPPER : COL_LIME;
            case ((x1 - 10'd536) >> 3)
                10'd0: txt_ch = step_mode_i ? "S" : "R";
                10'd1: txt_ch = step_mode_i ? "T" : "U";
                10'd2: txt_ch = step_mode_i ? "E" : "N";
                10'd3: txt_ch = step_mode_i ? "P" : " ";
                10'd4: txt_ch = " ";
                10'd5: txt_ch = "6"; 10'd6: txt_ch = "3"; 10'd7: txt_ch = "M";
                10'd8: txt_ch = "H"; 10'd9: txt_ch = "Z";
                default: txt_ch = " ";
            endcase
        end
        // 4. Viewport Captions (y = 51..58)
        else if (y1 >= 10'd51 && y1 < 10'd59 && x1 >= 10'd16 && x1 < 10'd256) begin
            txt_active = 1'b1;
            txt_row    = y1 - 10'd51;
            txt_col    = x1 - 10'd16;
            txt_fg     = COL_COPPER;
            case ((x1 - 10'd16) >> 3)
                10'd0: txt_ch="I"; 10'd1: txt_ch="N"; 10'd2: txt_ch="P"; 10'd3: txt_ch="U";
                10'd4: txt_ch="T"; 10'd5: txt_ch=" "; 10'd6: txt_ch="F"; 10'd7: txt_ch="R";
                10'd8: txt_ch="A"; 10'd9: txt_ch="M"; 10'd10: txt_ch="E"; 10'd11: txt_ch=" ";
                10'd12: txt_ch="6"; 10'd13: txt_ch="4"; 10'd14: txt_ch="X"; 10'd15: txt_ch="6";
                10'd16: txt_ch="4"; 10'd17: txt_ch=" "; 10'd18: txt_ch="("; 10'd19: txt_ch="B";
                10'd20: txt_ch="S"; 10'd21: txt_ch="R"; 10'd22: txt_ch="A"; 10'd23: txt_ch="M";
                10'd24: txt_ch=")"; default: txt_ch=" ";
            endcase
        end
        else if (y1 >= 10'd51 && y1 < 10'd59 && x1 >= 10'd292 && x1 < 10'd548) begin
            txt_active = 1'b1;
            txt_row    = y1 - 10'd51;
            txt_col    = x1 - 10'd292;
            txt_fg     = COL_CYAN;
            case ((x1 - 10'd292) >> 3)
                10'd0: txt_ch="M"; 10'd1: txt_ch="X"; 10'd2: txt_ch="F"; 10'd3: txt_ch="P";
                10'd4: txt_ch="4"; 10'd5: txt_ch=" "; 10'd6: txt_ch="4"; 10'd7: txt_ch="X";
                10'd8: txt_ch="4"; 10'd9: txt_ch=" "; 10'd10: txt_ch="O"; 10'd11: txt_ch="U";
                10'd12: txt_ch="T"; 10'd13: txt_ch="P"; 10'd14: txt_ch="U"; 10'd15: txt_ch="T";
                10'd16: txt_ch=" "; 10'd17: txt_ch="("; 10'd18: txt_ch="L"; 10'd19: txt_ch="I";
                10'd20: txt_ch="V"; 10'd21: txt_ch="E"; 10'd22: txt_ch=" "; 10'd23: txt_ch="R";
                10'd24: txt_ch="T"; 10'd25: txt_ch="L"; 10'd26: txt_ch=")"; default: txt_ch=" ";
            endcase
        end
        // 5. Right Status Column Labels (x=572..619)
        else if (x1 >= 10'd572 && x1 < 10'd620) begin
            if (y1 >= 10'd80 && y1 < 10'd88) begin
                txt_active = 1'b1; txt_row = y1 - 10'd80; txt_col = x1 - 10'd572;
                txt_fg = pll_locked ? COL_LIME : COL_MUTED;
                case ((x1 - 10'd572) >> 3)
                    10'd0: txt_ch="L"; 10'd1: txt_ch="O"; 10'd2: txt_ch="C"; 10'd3: txt_ch="K"; default: txt_ch=" ";
                endcase
            end else if (y1 >= 10'd128 && y1 < 10'd136) begin
                txt_active = 1'b1; txt_row = y1 - 10'd128; txt_col = x1 - 10'd572;
                txt_fg = uart_rx_seen ? COL_CYAN : COL_MUTED;
                case ((x1 - 10'd572) >> 3)
                    10'd0: txt_ch="U"; 10'd1: txt_ch="A"; 10'd2: txt_ch="R"; 10'd3: txt_ch="T"; default: txt_ch=" ";
                endcase
            end else if (y1 >= 10'd176 && y1 < 10'd184) begin
                txt_active = 1'b1; txt_row = y1 - 10'd176; txt_col = x1 - 10'd572;
                txt_fg = sat_flag_i ? COL_CRIMSON : COL_MUTED;
                case ((x1 - 10'd572) >> 3)
                    10'd0: txt_ch="S"; 10'd1: txt_ch="A"; 10'd2: txt_ch="T"; default: txt_ch=" ";
                endcase
            end else if (y1 >= 10'd224 && y1 < 10'd232) begin
                txt_active = 1'b1; txt_row = y1 - 10'd224; txt_col = x1 - 10'd572;
                txt_fg = nan_flag_i ? COL_CRIMSON : COL_MUTED;
                case ((x1 - 10'd572) >> 3)
                    10'd0: txt_ch="N"; 10'd1: txt_ch="A"; 10'd2: txt_ch="N"; default: txt_ch=" ";
                endcase
            end else if (y1 >= 10'd272 && y1 < 10'd280) begin
                txt_active = 1'b1; txt_row = y1 - 10'd272; txt_col = x1 - 10'd572;
                txt_fg = relu_en_i ? COL_COPPER : COL_MUTED;
                case ((x1 - 10'd572) >> 3)
                    10'd0: txt_ch="R"; 10'd1: txt_ch="E"; 10'd2: txt_ch="L"; 10'd3: txt_ch="U"; default: txt_ch=" ";
                endcase
            end
        end
        // 6. Bottom-Left Caption: "4X4 SYSTOLIC ARRAY (16 PES)" (y=338..345)
        else if (y1 >= 10'd338 && y1 < 10'd346 && x1 >= 10'd16 && x1 < 10'd256) begin
            txt_active = 1'b1;
            txt_row    = y1 - 10'd338;
            txt_col    = x1 - 10'd16;
            txt_fg     = COL_INK;
            case ((x1 - 10'd16) >> 3)
                10'd0: txt_ch="4"; 10'd1: txt_ch="X"; 10'd2: txt_ch="4"; 10'd3: txt_ch=" ";
                10'd4: txt_ch="S"; 10'd5: txt_ch="Y"; 10'd6: txt_ch="S"; 10'd7: txt_ch="T";
                10'd8: txt_ch="O"; 10'd9: txt_ch="L"; 10'd10: txt_ch="I"; 10'd11: txt_ch="C";
                10'd12: txt_ch=" "; 10'd13: txt_ch="P"; 10'd14: txt_ch="E"; 10'd15: txt_ch=" ";
                10'd16: txt_ch="G"; 10'd17: txt_ch="R"; 10'd18: txt_ch="I"; 10'd19: txt_ch="D";
                10'd20: txt_ch=" "; 10'd21: txt_ch="("; 10'd22: txt_ch="1"; 10'd23: txt_ch="6";
                10'd24: txt_ch=")"; default: txt_ch=" ";
            endcase
        end
        // 7. Bottom-Right Caption: "HARDWARE TELEMETRY" (y=338..345)
        else if (y1 >= 10'd338 && y1 < 10'd346 && x1 >= 10'd292 && x1 < 10'd540) begin
            txt_active = 1'b1;
            txt_row    = y1 - 10'd338;
            txt_col    = x1 - 10'd292;
            txt_fg     = COL_INK;
            case ((x1 - 10'd292) >> 3)
                10'd0: txt_ch="H"; 10'd1: txt_ch="A"; 10'd2: txt_ch="R"; 10'd3: txt_ch="D";
                10'd4: txt_ch="W"; 10'd5: txt_ch="A"; 10'd6: txt_ch="R"; 10'd7: txt_ch="E";
                10'd8: txt_ch=" "; 10'd9: txt_ch="T"; 10'd10: txt_ch="E"; 10'd11: txt_ch="L";
                10'd12: txt_ch="E"; 10'd13: txt_ch="M"; 10'd14: txt_ch="E"; 10'd15: txt_ch="T";
                10'd16: txt_ch="R"; 10'd17: txt_ch="Y"; default: txt_ch=" ";
            endcase
        end
        // 8. Bottom-Right Live Telemetry Lines (6 lines x 38 chars at x=304..607, y=356..451)
        else if (y1 >= 10'd356 && y1 < 10'd452 && tel_dy[3:0] < 4'd8 && x1 >= 10'd304 && x1 < 10'd608) begin
            txt_active = 1'b1;
            txt_row    = tel_dy[2:0];
            txt_col    = tel_dx[2:0];
            txt_fg     = (tel_ln == 3'd5) ? ((tel_ci >= 6'd12) ? COL_CYAN : COL_MUTED)
                                          : ((tel_ci >= 6'd15) ? COL_CYAN : COL_MUTED);
            case (tel_ln)
                3'd0: case (tel_ci) // "CYCLES/FRAME : 0Xxxxxxx"
                    6'd0: txt_ch="C"; 6'd1: txt_ch="Y"; 6'd2: txt_ch="C"; 6'd3: txt_ch="L";
                    6'd4: txt_ch="E"; 6'd5: txt_ch="S"; 6'd6: txt_ch="/"; 6'd7: txt_ch="F";
                    6'd8: txt_ch="R"; 6'd9: txt_ch="M"; 6'd10: txt_ch=" "; 6'd11: txt_ch=" ";
                    6'd12: txt_ch=":"; 6'd13: txt_ch=" "; 6'd14: txt_ch=" ";
                    6'd15: txt_ch="0"; 6'd16: txt_ch="X";
                    6'd17: txt_ch=hex_char(frame_cycles_i[23:20]);
                    6'd18: txt_ch=hex_char(frame_cycles_i[19:16]);
                    6'd19: txt_ch=hex_char(frame_cycles_i[15:12]);
                    6'd20: txt_ch=hex_char(frame_cycles_i[11:8]);
                    6'd21: txt_ch=hex_char(frame_cycles_i[7:4]);
                    6'd22: txt_ch=hex_char(frame_cycles_i[3:0]);
                    default: txt_ch=" ";
                endcase
                3'd1: case (tel_ci) // "PEAK COMPUTE : 1.008 GMAC/S"
                    6'd0: txt_ch="P"; 6'd1: txt_ch="E"; 6'd2: txt_ch="A"; 6'd3: txt_ch="K";
                    6'd4: txt_ch=" "; 6'd5: txt_ch="C"; 6'd6: txt_ch="O"; 6'd7: txt_ch="M";
                    6'd8: txt_ch="P"; 6'd9: txt_ch="U"; 6'd10: txt_ch="T"; 6'd11: txt_ch="E";
                    6'd12: txt_ch=":"; 6'd13: txt_ch=" "; 6'd14: txt_ch=" ";
                    6'd15: txt_ch="1"; 6'd16: txt_ch="."; 6'd17: txt_ch="0"; 6'd18: txt_ch="0";
                    6'd19: txt_ch="8"; 6'd20: txt_ch=" "; 6'd21: txt_ch="G"; 6'd22: txt_ch="M";
                    6'd23: txt_ch="A"; 6'd24: txt_ch="C"; 6'd25: txt_ch="/"; 6'd26: txt_ch="S";
                    default: txt_ch=" ";
                endcase
                3'd2: case (tel_ci) // "E8M0 SCALES  : SA=xx SW=xx"
                    6'd0: txt_ch="E"; 6'd1: txt_ch="8"; 6'd2: txt_ch="M"; 6'd3: txt_ch="0";
                    6'd4: txt_ch=" "; 6'd5: txt_ch="S"; 6'd6: txt_ch="C"; 6'd7: txt_ch="A";
                    6'd8: txt_ch="L"; 6'd9: txt_ch="E"; 6'd10: txt_ch="S"; 6'd11: txt_ch=" ";
                    6'd12: txt_ch=":"; 6'd13: txt_ch=" "; 6'd14: txt_ch=" ";
                    6'd15: txt_ch="S"; 6'd16: txt_ch="A"; 6'd17: txt_ch="=";
                    6'd18: txt_ch=hex_char(scale_a_i[7:4]);
                    6'd19: txt_ch=hex_char(scale_a_i[3:0]);
                    6'd20: txt_ch=" "; 6'd21: txt_ch="S"; 6'd22: txt_ch="W"; 6'd23: txt_ch="=";
                    6'd24: txt_ch=hex_char(scale_w_i[7:4]);
                    6'd25: txt_ch=hex_char(scale_w_i[3:0]);
                    default: txt_ch=" ";
                endcase
                3'd3: case (tel_ci) // "STATUS FLAGS : SAT=x NAN=x"
                    6'd0: txt_ch="S"; 6'd1: txt_ch="T"; 6'd2: txt_ch="A"; 6'd3: txt_ch="T";
                    6'd4: txt_ch="U"; 6'd5: txt_ch="S"; 6'd6: txt_ch=" "; 6'd7: txt_ch="F";
                    6'd8: txt_ch="L"; 6'd9: txt_ch="A"; 6'd10: txt_ch="G"; 6'd11: txt_ch="S";
                    6'd12: txt_ch=":"; 6'd13: txt_ch=" "; 6'd14: txt_ch=" ";
                    6'd15: txt_ch="S"; 6'd16: txt_ch="A"; 6'd17: txt_ch="T"; 6'd18: txt_ch="=";
                    6'd19: txt_ch=sat_flag_i ? "1" : "0";
                    6'd20: txt_ch=" "; 6'd21: txt_ch="N"; 6'd22: txt_ch="A"; 6'd23: txt_ch="N";
                    6'd24: txt_ch="="; 6'd25: txt_ch=nan_flag_i ? "1" : "0";
                    default: txt_ch=" ";
                endcase
                3'd4: case (tel_ci) // "USER INPUTS  : ENC=x DIG=x"
                    6'd0: txt_ch="U"; 6'd1: txt_ch="S"; 6'd2: txt_ch="E"; 6'd3: txt_ch="R";
                    6'd4: txt_ch=" "; 6'd5: txt_ch="I"; 6'd6: txt_ch="N"; 6'd7: txt_ch="P";
                    6'd8: txt_ch="U"; 6'd9: txt_ch="T"; 6'd10: txt_ch="S"; 6'd11: txt_ch=" ";
                    6'd12: txt_ch=":"; 6'd13: txt_ch=" "; 6'd14: txt_ch=" ";
                    6'd15: txt_ch="E"; 6'd16: txt_ch="N"; 6'd17: txt_ch="C"; 6'd18: txt_ch="=";
                    6'd19: txt_ch=hex_char(enc_pos_i);
                    6'd20: txt_ch=" "; 6'd21: txt_ch="P"; 6'd22: txt_ch="R"; 6'd23: txt_ch="D";
                    6'd24: txt_ch="="; 6'd25: txt_ch=hex_char(mlp_pred_i);
                    default: txt_ch=" ";
                endcase
                default: case (tel_ci) // "GW2AR-18C  |  640X480@60HZ DVI"
                    6'd0: txt_ch="G"; 6'd1: txt_ch="W"; 6'd2: txt_ch="2"; 6'd3: txt_ch="A";
                    6'd4: txt_ch="R"; 6'd5: txt_ch="-"; 6'd6: txt_ch="1"; 6'd7: txt_ch="8";
                    6'd8: txt_ch="C"; 6'd9: txt_ch=" "; 6'd10: txt_ch="|"; 6'd11: txt_ch=" ";
                    6'd12: txt_ch="6"; 6'd13: txt_ch="4"; 6'd14: txt_ch="0"; 6'd15: txt_ch="X";
                    6'd16: txt_ch="4"; 6'd17: txt_ch="8"; 6'd18: txt_ch="0"; 6'd19: txt_ch="@";
                    6'd20: txt_ch="6"; 6'd21: txt_ch="0"; 6'd22: txt_ch="H"; 6'd23: txt_ch="Z";
                    6'd24: txt_ch=" "; 6'd25: txt_ch="D"; 6'd26: txt_ch="V"; 6'd27: txt_ch="I";
                    default: txt_ch=" ";
                endcase
            endcase
        end
        // 9. Mode 4 MLP giant predicted numeral inside right viewport (x=472..535, y=80..143, 8x scale)
        else if (mode_i == 3'd4 && x1 >= 10'd472 && x1 < 10'd536 && y1 >= 10'd80 && y1 < 10'd144) begin
            txt_active = 1'b1;
            txt_row    = (y1 - 10'd80) >> 3;
            txt_col    = (x1 - 10'd472) >> 3;
            txt_fg     = COL_LIME;
            txt_ch     = hex_char(mlp_pred_i);
        end
    end

    wire [7:0] font_row_bits;
    font_rom_8x8 u_font (
        .char_code(txt_ch),
        .row_idx  (txt_row),
        .row_bits (font_row_bits)
    );
    wire font_px_on = txt_active && font_row_bits[3'd7 - txt_col];

    // -------------------------------------------------------------------------
    // Stage 1 -> Stage 2: Compose Final RGB888 Pixel
    // -------------------------------------------------------------------------
    // Live 4x4 Systolic PE Activity Grid at x=16..271, y=350..465 (4 cols x 64px, 4 rows x 29px)
    wire in_pe_grid = (x1 >= 10'd16 && x1 < 10'd272 && y1 >= 10'd350 && y1 < 10'd466);
    wire [9:0] pg_x = x1 - 10'd16;
    wire [9:0] pg_y = y1 - 10'd350;
    wire [1:0] pe_c = pg_x[7:6];
    wire [1:0] pe_r = (pg_y < 10'd29) ? 2'd0 :
                      (pg_y < 10'd58) ? 2'd1 :
                      (pg_y < 10'd87) ? 2'd2 : 2'd3;
    wire [4:0] pe_ly = (pg_y < 10'd29) ? pg_y[4:0] :
                       (pg_y < 10'd58) ? (pg_y - 10'd29) :
                       (pg_y < 10'd87) ? (pg_y - 10'd58) : (pg_y - 10'd87);
    wire       pe_cell_inner = (pg_x[5:0] >= 6'd3 && pg_x[5:0] < 6'd61 && pe_ly >= 5'd3 && pe_ly < 5'd26);
    wire [3:0] pe_idx4 = {pe_r, pe_c};
    wire [3:0] pe_act  = pe_act_flat_i[pe_idx4*4 +: 4];

    reg [23:0] pe_tile_col;
    always @(*) begin
        if (pe_act[2:0] == 3'd0) begin
            pe_tile_col = 24'h18202E;
        end else if (!pe_act[3]) begin
            // Positive: copper -> phosphor lime
            case (pe_act[2:0])
                3'd1: pe_tile_col = 24'h4A3218;
                3'd2: pe_tile_col = 24'h7A4F1E;
                3'd3: pe_tile_col = 24'hB0742B;
                3'd4: pe_tile_col = 24'hE0993A;
                3'd5: pe_tile_col = 24'hEBB844;
                3'd6: pe_tile_col = 24'hB6DF52;
                default: pe_tile_col = 24'h8BE25C;
            endcase
        end else begin
            // Negative: deep teal -> electric cyan
            case (pe_act[2:0])
                3'd1: pe_tile_col = 24'h12383D;
                3'd2: pe_tile_col = 24'h185860;
                3'd3: pe_tile_col = 24'h207E82;
                3'd4: pe_tile_col = 24'h28A6A4;
                3'd5: pe_tile_col = 24'h30C4B8;
                3'd6: pe_tile_col = 24'h36D8C5;
                default: pe_tile_col = 24'h62F2E2;
            endcase
        end
    end

    // False-color cyan/alabaster intensity ramp for Sobel Edge mode (mode 0)
    wire [7:0] out_v = vid_out_data;
    wire [23:0] sobel_rgb = {
        (out_v > 8'd192) ? out_v : ({2'b00, out_v[7:2]} + 8'd10),
        (out_v > 8'd16)  ? out_v : 8'd14,
        (out_v > 8'd16)  ? (out_v[7] ? 8'd235 : ({1'b0, out_v[7:1]} + 8'd96)) : 8'd22
    };

    // MLP 10-class bar graph inside Right Viewport (x=304..456, y=76..315, 10 bars x 24px pitch)
    wire [9:0] mlp_by = y1 - 10'd76;
    wire [3:0] mlp_cls = (mlp_by < 10'd24)  ? 4'd0 :
                         (mlp_by < 10'd48)  ? 4'd1 :
                         (mlp_by < 10'd72)  ? 4'd2 :
                         (mlp_by < 10'd96)  ? 4'd3 :
                         (mlp_by < 10'd120) ? 4'd4 :
                         (mlp_by < 10'd144) ? 4'd5 :
                         (mlp_by < 10'd168) ? 4'd6 :
                         (mlp_by < 10'd192) ? 4'd7 :
                         (mlp_by < 10'd216) ? 4'd8 : 4'd9;
    wire [9:0] mlp_cls_x24 = {2'd0, mlp_cls, 4'd0} + {3'd0, mlp_cls, 3'd0};
    wire [9:0] mlp_bar_ly  = mlp_by - mlp_cls_x24;
    wire [7:0] mlp_bar_val = (mlp_cls < 4'd10) ? mlp_scores_flat_i[mlp_cls*8 +: 8] : 8'd0;
    wire [9:0] mlp_bx = x1 - 10'd306;
    wire       mlp_in_bar = (mode_i == 3'd4) && (x1 >= 10'd306 && x1 < 10'd456) &&
                            (y1 >= 10'd76 && y1 < 10'd316) && (mlp_bar_ly < 10'd14);

    reg [23:0] pix_rgb;
    always @(*) begin
        pix_rgb = COL_BG;

        // Top Header Band
        if (y1 < 10'd43) begin
            pix_rgb = COL_HEADER;
        end else if (y1 == 10'd43) begin
            pix_rgb = COL_COPPER;
        end
        // Left Viewport Frame (14..273, 62..321)
        else if (x1 >= 10'd14 && x1 <= 10'd273 && y1 >= 10'd62 && y1 <= 10'd321) begin
            if (x1 < 10'd16 || x1 > 10'd271 || y1 < 10'd64 || y1 > 10'd319) begin
                pix_rgb = COL_COPPER;
            end else begin
                // Crisp warm-tinted grayscale input framebuffer
                pix_rgb = {vid_in_data, vid_in_data, (vid_in_data - {3'b000, vid_in_data[7:3]})};
            end
        end
        // Right Viewport Frame (290..549, 62..321)
        else if (x1 >= 10'd290 && x1 <= 10'd549 && y1 >= 10'd62 && y1 <= 10'd321) begin
            if (x1 < 10'd292 || x1 > 10'd547 || y1 < 10'd64 || y1 > 10'd319) begin
                pix_rgb = COL_CYAN;
            end else if (mode_i == 3'd4) begin
                // MLP 10-class bar graph background & bars
                pix_rgb = COL_PANEL;
                if (mlp_in_bar) begin
                    if (mlp_bx[7:0] < (mlp_bar_val >> 1) + 8'd10)
                        pix_rgb = (mlp_cls == mlp_pred_i) ? COL_LIME : COL_CYAN;
                    else
                        pix_rgb = 24'h1C2432;
                end
            end else if (mode_i == 3'd0) begin
                pix_rgb = sobel_rgb;
            end else begin
                pix_rgb = {out_v, out_v, out_v};
            end
        end
        // Right Status Pills Panel (x=560..627)
        else if (x1 >= 10'd560 && x1 <= 10'd627 && y1 >= 10'd68 && y1 <= 10'd296) begin
            if ((y1 >= 10'd72 && y1 <= 10'd95)   ||
                (y1 >= 10'd120 && y1 <= 10'd143) ||
                (y1 >= 10'd168 && y1 <= 10'd191) ||
                (y1 >= 10'd216 && y1 <= 10'd239) ||
                (y1 >= 10'd264 && y1 <= 10'd287)) begin
                pix_rgb = COL_PANEL;
                if (x1 == 10'd560 || x1 == 10'd627) pix_rgb = COL_BORDER;
            end
        end
        // Bottom-Left 4x4 Systolic PE Activity Grid
        else if (in_pe_grid) begin
            pix_rgb = pe_cell_inner ? pe_tile_col : COL_BORDER;
        end
        // Bottom-Right Telemetry Card (x=292..627, y=350..465)
        else if (x1 >= 10'd292 && x1 <= 10'd627 && y1 >= 10'd350 && y1 <= 10'd465) begin
            if (x1 == 10'd292 || x1 == 10'd627 || y1 == 10'd350 || y1 == 10'd465)
                pix_rgb = COL_BORDER;
            else
                pix_rgb = COL_PANEL;
        end

        // Overlay crisp bitmap font foreground pixels on top
        if (font_px_on) begin
            pix_rgb = txt_fg;
        end
    end

    always @(posedge clk_pix) begin
        if (rst) begin
            r_o <= 8'd0;
            g_o <= 8'd0;
            b_o <= 8'd0;
        end else begin
            r_o <= pix_rgb[23:16];
            g_o <= pix_rgb[15:8];
            b_o <= pix_rgb[7:0];
        end
    end

    wire _unused = &{digit_sel_i, tx_c, tx_px, st_dy, st_idx, 1'b0};

endmodule
