/*
 * hdmi_dvi_tx.v — 640x480 @ 60 Hz DVI/HDMI Transmitter for Gowin GW2AR-18C
 *
 * Includes:
 *   - Standard 640x480 @ 60 Hz VGA timing (800 x 525 total @ 25.2 MHz pixel clock)
 *   - 3x IEEE/DVI 1.0 DC-balanced TMDS 8b/10b encoders
 *   - 4x Gowin OSER10 (10:1 DDR serializers) + 4x ELVDS_OBUF differential drivers
 *     (cleanly bypassed when SIM_BYPASS_SERDES=1 for pure Icarus Verilog simulation)
 */

`default_nettype none

module tmds_encoder_8b10b (
    input  wire       clk,
    input  wire       rst,
    input  wire [7:0] data_i,
    input  wire [1:0] ctrl_i,
    input  wire       de_i,
    output reg  [9:0] tmds_o
);

    // Stage 1: Count 1s in input byte and construct transition-minimized 9-bit word q_m
    wire [3:0] n1_d = {3'd0, data_i[0]} + {3'd0, data_i[1]} + {3'd0, data_i[2]} + {3'd0, data_i[3]} +
                      {3'd0, data_i[4]} + {3'd0, data_i[5]} + {3'd0, data_i[6]} + {3'd0, data_i[7]};
    wire use_xnor = (n1_d > 4'd4) || ((n1_d == 4'd4) && (data_i[0] == 1'b0));

    wire [8:0] q_m;
    assign q_m[0] = data_i[0];
    assign q_m[1] = use_xnor ? ~(q_m[0] ^ data_i[1]) : (q_m[0] ^ data_i[1]);
    assign q_m[2] = use_xnor ? ~(q_m[1] ^ data_i[2]) : (q_m[1] ^ data_i[2]);
    assign q_m[3] = use_xnor ? ~(q_m[2] ^ data_i[3]) : (q_m[2] ^ data_i[3]);
    assign q_m[4] = use_xnor ? ~(q_m[3] ^ data_i[4]) : (q_m[3] ^ data_i[4]);
    assign q_m[5] = use_xnor ? ~(q_m[4] ^ data_i[5]) : (q_m[4] ^ data_i[5]);
    assign q_m[6] = use_xnor ? ~(q_m[5] ^ data_i[6]) : (q_m[5] ^ data_i[6]);
    assign q_m[7] = use_xnor ? ~(q_m[6] ^ data_i[7]) : (q_m[6] ^ data_i[7]);
    assign q_m[8] = ~use_xnor;

    // Count 1s and 0s in q_m[7:0]
    wire [3:0] n1_qm = {3'd0, q_m[0]} + {3'd0, q_m[1]} + {3'd0, q_m[2]} + {3'd0, q_m[3]} +
                       {3'd0, q_m[4]} + {3'd0, q_m[5]} + {3'd0, q_m[6]} + {3'd0, q_m[7]};
    wire [3:0] n0_qm = 4'd8 - n1_qm;

    // Signed 5-bit running DC disparity counter (cnt in [-8..+8])
    reg signed [4:0] disp;

    wire signed [4:0] n1_s = {1'b0, n1_qm};
    wire signed [4:0] n0_s = {1'b0, n0_qm};
    wire signed [4:0] diff_1_0 = n1_s - n0_s;
    wire signed [4:0] diff_0_1 = n0_s - n1_s;

    always @(posedge clk) begin
        if (rst) begin
            disp   <= 5'sd0;
            tmds_o <= 10'b1101010100;
        end else if (!de_i) begin
            disp <= 5'sd0;
            case (ctrl_i)
                2'b00: tmds_o <= 10'b1101010100;
                2'b01: tmds_o <= 10'b0010101011;
                2'b10: tmds_o <= 10'b0101010100;
                2'b11: tmds_o <= 10'b1010101011;
            endcase
        end else begin
            if ((disp == 5'sd0) || (n1_qm == 4'd4)) begin
                tmds_o <= {~q_m[8], q_m[8], q_m[8] ? q_m[7:0] : ~q_m[7:0]};
                if (q_m[8] == 1'b0)
                    disp <= disp + diff_0_1;
                else
                    disp <= disp + diff_1_0;
            end else if (((disp > 5'sd0) && (n1_qm > 4'd4)) ||
                         ((disp < 5'sd0) && (n1_qm < 4'd4))) begin
                tmds_o <= {1'b1, q_m[8], ~q_m[7:0]};
                disp   <= disp + (q_m[8] ? 5'sd2 : 5'sd0) + diff_0_1;
            end else begin
                tmds_o <= {1'b0, q_m[8], q_m[7:0]};
                disp   <= disp - (q_m[8] ? 5'sd0 : 5'sd2) + diff_1_0;
            end
        end
    end

endmodule

module hdmi_dvi_tx #(
    parameter integer SIM_BYPASS_SERDES = 0
) (
    input  wire       clk_pix,     // 25.2 MHz pixel clock
    input  wire       clk_serial,  // 126.0 MHz 5x TMDS serial clock
    input  wire       rst,         // Active-high reset synchronous to clk_pix
    input  wire [7:0] r_i,
    input  wire [7:0] g_i,
    input  wire [7:0] b_i,
    output reg  [9:0] px_x_o,
    output reg  [9:0] px_y_o,
    output wire       de_o,
    output wire       vsync_pulse_o,
    output wire       tmds_clk_p,
    output wire       tmds_clk_n,
    output wire [2:0] tmds_d_p,
    output wire [2:0] tmds_d_n
);

    // Standard 640x480 @ 60 Hz timings (800 x 525 total @ 25.2 MHz = exact 60.000 Hz)
    localparam [9:0] H_VIS  = 10'd640;
    localparam [9:0] H_FP   = 10'd16;
    localparam [9:0] H_SYNC = 10'd96;
    localparam [9:0] H_TOT  = 10'd800;

    localparam [9:0] V_VIS  = 10'd480;
    localparam [9:0] V_FP   = 10'd10;
    localparam [9:0] V_SYNC = 10'd2;
    localparam [9:0] V_TOT  = 10'd525;

    always @(posedge clk_pix) begin
        if (rst) begin
            px_x_o <= 10'd0;
            px_y_o <= 10'd0;
        end else begin
            if (px_x_o == H_TOT - 10'd1) begin
                px_x_o <= 10'd0;
                if (px_y_o == V_TOT - 10'd1)
                    px_y_o <= 10'd0;
                else
                    px_y_o <= px_y_o + 10'd1;
            end else begin
                px_x_o <= px_x_o + 10'd1;
            end
        end
    end

    // Delay sync/DE by 2 cycles to align with 2-cycle registered BSRAM + HUD pixel pipeline
    wire de_raw    = (px_x_o < H_VIS) && (px_y_o < V_VIS);
    wire hsync_raw = !((px_x_o >= H_VIS + H_FP) && (px_x_o < H_VIS + H_FP + H_SYNC));
    wire vsync_raw = !((px_y_o >= V_VIS + V_FP) && (px_y_o < V_VIS + V_FP + V_SYNC));

    reg [1:0] de_d, hsync_d, vsync_d;
    always @(posedge clk_pix) begin
        if (rst) begin
            de_d    <= 2'b00;
            hsync_d <= 2'b11;
            vsync_d <= 2'b11;
        end else begin
            de_d    <= {de_d[0], de_raw};
            hsync_d <= {hsync_d[0], hsync_raw};
            vsync_d <= {vsync_d[0], vsync_raw};
        end
    end

    assign de_o          = de_d[1];
    assign vsync_pulse_o = (px_x_o == 10'd0) && (px_y_o == V_VIS);

    wire [9:0] tmds_b, tmds_g, tmds_r;

    tmds_encoder_8b10b u_enc_b (
        .clk    (clk_pix),
        .rst    (rst),
        .data_i (b_i),
        .ctrl_i ({vsync_d[1], hsync_d[1]}),
        .de_i   (de_d[1]),
        .tmds_o (tmds_b)
    );

    tmds_encoder_8b10b u_enc_g (
        .clk    (clk_pix),
        .rst    (rst),
        .data_i (g_i),
        .ctrl_i (2'b00),
        .de_i   (de_d[1]),
        .tmds_o (tmds_g)
    );

    tmds_encoder_8b10b u_enc_r (
        .clk    (clk_pix),
        .rst    (rst),
        .data_i (r_i),
        .ctrl_i (2'b00),
        .de_i   (de_d[1]),
        .tmds_o (tmds_r)
    );

    generate
        if (SIM_BYPASS_SERDES == 0) begin : gen_gowin_serdes
            wire ser_b, ser_g, ser_r, ser_c;

            OSER10 u_oser_b (
                .Q(ser_b), .PCLK(clk_pix), .FCLK(clk_serial), .RESET(rst),
                .D0(tmds_b[0]), .D1(tmds_b[1]), .D2(tmds_b[2]), .D3(tmds_b[3]), .D4(tmds_b[4]),
                .D5(tmds_b[5]), .D6(tmds_b[6]), .D7(tmds_b[7]), .D8(tmds_b[8]), .D9(tmds_b[9])
            );

            OSER10 u_oser_g (
                .Q(ser_g), .PCLK(clk_pix), .FCLK(clk_serial), .RESET(rst),
                .D0(tmds_g[0]), .D1(tmds_g[1]), .D2(tmds_g[2]), .D3(tmds_g[3]), .D4(tmds_g[4]),
                .D5(tmds_g[5]), .D6(tmds_g[6]), .D7(tmds_g[7]), .D8(tmds_g[8]), .D9(tmds_g[9])
            );

            OSER10 u_oser_r (
                .Q(ser_r), .PCLK(clk_pix), .FCLK(clk_serial), .RESET(rst),
                .D0(tmds_r[0]), .D1(tmds_r[1]), .D2(tmds_r[2]), .D3(tmds_r[3]), .D4(tmds_r[4]),
                .D5(tmds_r[5]), .D6(tmds_r[6]), .D7(tmds_r[7]), .D8(tmds_r[8]), .D9(tmds_r[9])
            );

            OSER10 u_oser_clk (
                .Q(ser_c), .PCLK(clk_pix), .FCLK(clk_serial), .RESET(rst),
                .D0(1'b1), .D1(1'b1), .D2(1'b1), .D3(1'b1), .D4(1'b1),
                .D5(1'b0), .D6(1'b0), .D7(1'b0), .D8(1'b0), .D9(1'b0)
            );

            TLVDS_OBUF u_obuf_clk (.I(ser_c), .O(tmds_clk_p),  .OB(tmds_clk_n));
            TLVDS_OBUF u_obuf_d0  (.I(ser_b), .O(tmds_d_p[0]), .OB(tmds_d_n[0]));
            TLVDS_OBUF u_obuf_d1  (.I(ser_g), .O(tmds_d_p[1]), .OB(tmds_d_n[1]));
            TLVDS_OBUF u_obuf_d2  (.I(ser_r), .O(tmds_d_p[2]), .OB(tmds_d_n[2]));
        end else begin : gen_sim_bypass
            assign tmds_clk_p  = clk_pix;
            assign tmds_clk_n  = ~clk_pix;
            assign tmds_d_p[0] = ^tmds_b;
            assign tmds_d_n[0] = ~(^tmds_b);
            assign tmds_d_p[1] = ^tmds_g;
            assign tmds_d_n[1] = ~(^tmds_g);
            assign tmds_d_p[2] = ^tmds_r;
            assign tmds_d_n[2] = ~(^tmds_r);
            wire _unused_ser = clk_serial;
        end
    endgenerate

endmodule
