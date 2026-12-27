/*
 * tensor_engine.v — Autonomous 4x4 MXFP4 BSRAM DMA & Compute Scheduler
 *
 * Directly reuses our Tiny Tapeout verified src/mxfp4_mac.v (via systolic_4x4.v)
 * and src/scale_unit.v!
 *
 * Modes (mode_i[2:0]):
 *   0: SOBEL EDGE  — 4 pixels x {Sobel X, Sobel Y, -Sobel X, -Sobel Y} + ReLU -> |Gx| + |Gy|
 *   1: SHARPEN     — 4 pixels x exact E2M1 unity-gain 3x3 sharpen kernel
 *   2: EMBOSS      — 4 pixels x 3x3 directional emboss + hardware bias (+128)
 *   3: GAUSS BLUR  — 4 pixels x exact E2M1/E8M0 normalized 3x3 Gaussian blur (1/8)
 *   4: MLP DIGIT   — Real 2-layer 64 -> 16 (ReLU) -> 10 quantized neural net on 4x4 array!
 *
 * Double-buffered 64x64 Output BSRAM ensures tear-free 60 Hz HDMI rendering.
 */

`default_nettype none

module tensor_engine #(
    parameter integer SLOW_DIV = 24'd10500000 // ~6 Hz auto-step heartbeat in slow-mo mode @ 63 MHz
) (
    input  wire        clk_sys,
    input  wire        rst_n,
    // Control from ui_ctrl
    input  wire [2:0]  mode_i,
    input  wire        step_mode_i,
    input  wire        step_pulse_i,
    input  wire        relu_en_i,
    input  wire [3:0]  digit_sel_i,
    // Live frame / digit write ports from uart_bridge
    input  wire        uart_fb_we,
    input  wire [11:0] uart_fb_addr,
    input  wire [7:0]  uart_fb_data,
    input  wire        uart_restore_img,
    input  wire        uart_dig_we,
    input  wire [5:0]  uart_dig_addr,
    input  wire [3:0]  uart_dig_e2m1,
    // Video read ports (clk_pix domain — true dual-clock BSRAM!)
    input  wire        clk_pix,
    input  wire [11:0] vid_in_addr,
    output wire [7:0]  vid_in_data,
    input  wire [11:0] vid_out_addr,
    input  wire        vid_out_bank,
    output wire [7:0]  vid_out_data,
    // Synchronized HDMI VSYNC bank-acknowledgment (clk_sys domain: currently displayed bank)
    input  wire        disp_bank_ack_i,
    // Live telemetry & status (clk_sys domain)
    output reg         ready_out_bank_o,
    output reg  [23:0] frame_cycles_o,
    output reg  [7:0]  scale_a_o,
    output reg  [7:0]  scale_w_o,
    output reg         sat_latch_o,
    output reg         nan_latch_o,
    output wire [63:0] pe_act_flat_o,
    output reg  [3:0]  mlp_pred_o,
    output reg  [79:0] mlp_scores_flat_o, // 10 x 8-bit unsigned bar heights (0..255)
    output reg         frame_done_o
);

    // -------------------------------------------------------------------------
    // 1. Procedural 64x64 Architectural Silicon-Die Boot Scene Generator
    // -------------------------------------------------------------------------
    reg        init_active;
    reg [11:0] init_addr;

    wire [5:0] init_x = init_addr[5:0];
    wire [5:0] init_y = init_addr[11:6];

    // Manhattan & Chebyshev distances from die center (31.5, 31.5)
    wire [6:0] dx_abs = (init_x >= 6'd32) ? ({1'b0, init_x} - 7'd32) : (7'd31 - {1'b0, init_x});
    wire [6:0] dy_abs = (init_y >= 6'd32) ? ({1'b0, init_y} - 7'd32) : (7'd31 - {1'b0, init_y});
    wire [7:0] l1_dist = {1'b0, dx_abs} + {1'b0, dy_abs};
    wire [6:0] linf_dist = (dx_abs > dy_abs) ? dx_abs : dy_abs;

    reg [7:0] boot_pixel;
    always @(*) begin
        // Base wafer dark substrate
        boot_pixel = 8'd20;
        // Outer silicon die seal-ring border (sharp H & V edges)
        if (linf_dist >= 7'd24 && linf_dist <= 7'd27)
            boot_pixel = 8'd196;
        else if (linf_dist >= 7'd20 && linf_dist <= 7'd23)
            boot_pixel = 8'd48;
        // Inner rotated diamond core (crisp 45-degree diagonal edges)
        if (l1_dist <= 8'd16)
            boot_pixel = 8'd236;
        else if (l1_dist <= 8'd20)
            boot_pixel = 8'd128;
        // Central dark tensor array cavity with 2x2 bright PE pads
        if (dx_abs <= 7'd7 && dy_abs <= 7'd7) begin
            boot_pixel = 8'd36;
            if ((dx_abs >= 7'd2 && dx_abs <= 7'd5) && (dy_abs >= 7'd2 && dy_abs <= 7'd5))
                boot_pixel = 8'd248;
        end
        // Corner alignment fiducials (crosshair markers)
        if ((init_x >= 6'd4 && init_x <= 6'd8 && init_y == 6'd6) ||
            (init_y >= 6'd4 && init_y <= 6'd8 && init_x == 6'd6) ||
            (init_x >= 6'd55 && init_x <= 6'd59 && init_y == 6'd6) ||
            (init_y >= 6'd4 && init_y <= 6'd8 && init_x == 6'd57) ||
            (init_x >= 6'd4 && init_x <= 6'd8 && init_y == 6'd57) ||
            (init_y >= 6'd55 && init_y <= 6'd59 && init_x == 6'd6) ||
            (init_x >= 6'd55 && init_x <= 6'd59 && init_y == 6'd57) ||
            (init_y >= 6'd55 && init_y <= 6'd59 && init_x == 6'd57))
            boot_pixel = 8'd240;
    end

    // Input Framebuffer BSRAMs (2 mirrored copies: 1 for sys engine, 1 for pixel video)
    wire        in_fb_we   = init_active || uart_fb_we;
    wire [11:0] in_fb_wa   = init_active ? init_addr : uart_fb_addr;
    wire [7:0]  in_fb_wd   = init_active ? boot_pixel : uart_fb_data;

    wire [11:0] eng_rd_addr;
    wire [7:0]  eng_rd_data;

    bram_sdp #(.ADDR_W(12), .DATA_W(8)) u_in_fb_sys (
        .wr_clk (clk_sys),
        .wr_en  (in_fb_we),
        .wr_addr(in_fb_wa),
        .wr_data(in_fb_wd),
        .rd_clk (clk_sys),
        .rd_addr(eng_rd_addr),
        .rd_data(eng_rd_data)
    );

    bram_sdp #(.ADDR_W(12), .DATA_W(8)) u_in_fb_vid (
        .wr_clk (clk_sys),
        .wr_en  (in_fb_we),
        .wr_addr(in_fb_wa),
        .wr_data(in_fb_wd),
        .rd_clk (clk_pix),
        .rd_addr(vid_in_addr),
        .rd_data(vid_in_data)
    );

    // Double-buffered 64x64 Output Framebuffer BSRAM (8192 x 8-bit)
    // write_bank is strictly the opposite of ready_out_bank_o, and ST_WAIT_VSYNC holds until
    // HDMI latches ready_out_bank_o at VSYNC (disp_bank_ack_i == ready_out_bank_o) so we NEVER
    // overwrite the actively scanned-out HDMI bank!
    reg         out_fb_we;
    reg  [11:0] out_fb_wa;
    reg  [7:0]  out_fb_wd;
    wire        write_bank = ~ready_out_bank_o;

    bram_sdp #(.ADDR_W(13), .DATA_W(8)) u_out_fb (
        .wr_clk (clk_sys),
        .wr_en  (out_fb_we),
        .wr_addr({write_bank, out_fb_wa}),
        .wr_data(out_fb_wd),
        .rd_clk (clk_pix),
        .rd_addr({vid_out_bank, vid_out_addr}),
        .rd_data(vid_out_data)
    );

    // -------------------------------------------------------------------------
    // 2. Trained MXFP4 MLP Weights ROM + Optional Custom UART Digit RAM
    // -------------------------------------------------------------------------
    wire [5:0]  mlp_px_addr;
    wire [3:0]  rom_px_e2m1;
    wire [7:0]  mlp_w1_addr;
    wire [15:0] rom_w1_quad;
    wire [5:0]  mlp_w2_addr;
    wire [15:0] rom_w2_quad;

    mlp_weights_rom u_mlp_rom (
        .clk      (clk_sys),
        .digit_sel(digit_sel_i),
        .px_addr  (mlp_px_addr),
        .px_e2m1  (rom_px_e2m1),
        .w1_addr  (mlp_w1_addr),
        .w1_quad  (rom_w1_quad),
        .w2_addr  (mlp_w2_addr),
        .w2_quad  (rom_w2_quad)
    );

    reg        use_custom_digit;
    reg [3:0]  custom_digit_mem [0:63];
    reg [3:0]  custom_px_q;

    always @(posedge clk_sys) begin
        if (!rst_n || uart_restore_img) begin
            use_custom_digit <= 1'b0;
        end else if (uart_dig_we) begin
            custom_digit_mem[uart_dig_addr] <= uart_dig_e2m1;
            if (uart_dig_addr == 6'd63) use_custom_digit <= 1'b1;
        end
        custom_px_q <= custom_digit_mem[mlp_px_addr];
    end

    wire [3:0] active_dig_px = use_custom_digit ? custom_px_q : rom_px_e2m1;

    // -------------------------------------------------------------------------
    // 3. 4x4 MXFP4 Systolic Array + Shared 2-Stage Pipelined Scale Unit
    // -------------------------------------------------------------------------
    reg         arr_clr;
    reg         arr_step;
    reg  [15:0] arr_a_flat;
    reg  [15:0] arr_w_flat;
    reg         arr_bias_en;
    reg         arr_relu_en;
    reg  [63:0] arr_bias_flat;

    wire [255:0] arr_acc_flat;
    wire [255:0] arr_post_flat;

    systolic_4x4 u_sys4x4 (
        .clk          (clk_sys),
        .rst_n        (rst_n),
        .clr          (arr_clr),
        .step_en      (arr_step),
        .a_in_flat    (arr_a_flat),
        .w_in_flat    (arr_w_flat),
        .bias_en      (arr_bias_en),
        .relu_en      (arr_relu_en),
        .bias_col_flat(arr_bias_flat),
        .acc_flat     (arr_acc_flat),
        .post_flat    (arr_post_flat),
        .pe_act_flat  (pe_act_flat_o)
    );

    // Reused Tiny Tapeout verified src/scale_unit.v (2-stage pipelined E8M0 + RNE)
    reg         sc_in_valid;
    reg  [15:0] sc_acc_in;
    reg  [7:0]  sc_scale_a;
    reg  [7:0]  sc_scale_w;
    reg         sc_out_mode;
    reg         sc_byte_hi;
    wire [7:0]  sc_data_out;
    wire        sc_sat_out;
    wire        sc_nan_out;

    scale_unit u_scale (
        .clk     (clk_sys),
        .rst_n   (rst_n),
        .clr     (1'b0),
        .in_valid(sc_in_valid),
        .acc_in  (sc_acc_in),
        .scale_a (sc_scale_a),
        .scale_w (sc_scale_w),
        .out_mode(sc_out_mode),
        .byte_hi (sc_byte_hi),
        .data_out(sc_data_out),
        .sat_out (sc_sat_out),
        .nan_out (sc_nan_out)
    );

    // -------------------------------------------------------------------------
    // 4. Combinational Quantizers & 3x3 E2M1 Convolution Kernel ROM
    // -------------------------------------------------------------------------
    // On-the-fly 8-bit grayscale [0..255] -> positive E2M1 [0..4.0] (scale_A = 133 = x64)
    reg [3:0] rd_pix_e2m1;
    always @(*) begin
        if (eng_rd_data < 8'd16)       rd_pix_e2m1 = 4'd0; // 0.0
        else if (eng_rd_data < 8'd48)  rd_pix_e2m1 = 4'd1; // 0.5
        else if (eng_rd_data < 8'd80)  rd_pix_e2m1 = 4'd2; // 1.0
        else if (eng_rd_data < 8'd112) rd_pix_e2m1 = 4'd3; // 1.5
        else if (eng_rd_data < 8'd160) rd_pix_e2m1 = 4'd4; // 2.0
        else if (eng_rd_data < 8'd224) rd_pix_e2m1 = 4'd5; // 3.0
        else                           rd_pix_e2m1 = 4'd6; // 4.0
    end

    // Quantize positive hidden Q12.4 activation (scale 2^1 = 2.0 -> 1.0 E2M1 = 32 in Q12.4)
    function [3:0] q12_4_pos_to_e2m1_s2;
        input [15:0] qval;
        begin
            if (qval[15] || qval < 16'd8)       q12_4_pos_to_e2m1_s2 = 4'd0; // 0.0
            else if (qval < 16'd24)             q12_4_pos_to_e2m1_s2 = 4'd1; // 0.5 (1.0)
            else if (qval < 16'd40)             q12_4_pos_to_e2m1_s2 = 4'd2; // 1.0 (2.0)
            else if (qval < 16'd56)             q12_4_pos_to_e2m1_s2 = 4'd3; // 1.5 (3.0)
            else if (qval < 16'd80)             q12_4_pos_to_e2m1_s2 = 4'd4; // 2.0 (4.0)
            else if (qval < 16'd112)            q12_4_pos_to_e2m1_s2 = 4'd5; // 3.0 (6.0)
            else if (qval < 16'd160)            q12_4_pos_to_e2m1_s2 = 4'd6; // 4.0 (8.0)
            else                                q12_4_pos_to_e2m1_s2 = 4'd7; // 6.0 (12.0)
        end
    endfunction

    // 3x3 E2M1 kernel weights for Modes 0..3 at inner index k = 0..8
    // E2M1 codes: 0=0.0, 1=0.5, 2=1.0, 4=2.0, 5=3.0, 9=-0.5, A=-1.0, C=-2.0
    reg [5:0]  k_idx;
    reg [2:0]  cur_mode;
    reg [15:0] conv_w_quad;
    always @(*) begin
        conv_w_quad = 16'h0000;
        case (cur_mode)
            3'd0: begin // SOBEL EDGE: { -Gy, -Gx, +Gy, +Gx } across 4 columns!
                case (k_idx[3:0])
                    4'd0: conv_w_quad = {4'h2, 4'h2, 4'hA, 4'hA}; // (-1,-1,+1,+1)
                    4'd1: conv_w_quad = {4'h4, 4'h0, 4'hC, 4'h0}; // ( 0,-2, 0,+2)
                    4'd2: conv_w_quad = {4'h2, 4'hA, 4'hA, 4'h2}; // (+1,-1,-1,+1)
                    4'd3: conv_w_quad = {4'h0, 4'h4, 4'h0, 4'hC}; // (-2, 0,+2, 0)
                    4'd4: conv_w_quad = {4'h0, 4'h0, 4'h0, 4'h0}; // ( 0, 0, 0, 0)
                    4'd5: conv_w_quad = {4'h0, 4'hC, 4'h0, 4'h4}; // (+2, 0,-2, 0)
                    4'd6: conv_w_quad = {4'hA, 4'h2, 4'h2, 4'hA}; // (-1,+1,+1,-1)
                    4'd7: conv_w_quad = {4'hC, 4'h0, 4'h4, 4'h0}; // ( 0,+2, 0,-2)
                    4'd8: conv_w_quad = {4'hA, 4'hA, 4'h2, 4'h2}; // (+1,+1,-1,-1)
                    default: conv_w_quad = 16'h0000;
                endcase
            end
            3'd1: begin // SHARPEN: [0,-0.5,0; -0.5,3.0,-0.5; 0,-0.5,0] (exact sum = 1.0)
                case (k_idx[3:0])
                    4'd1, 4'd3, 4'd5, 4'd7: conv_w_quad = {4'h9, 4'h9, 4'h9, 4'h9}; // -0.5
                    4'd4:                   conv_w_quad = {4'h5, 4'h5, 4'h5, 4'h5}; // +3.0
                    default:                conv_w_quad = 16'h0000;
                endcase
            end
            3'd2: begin // EMBOSS: [-2,-1,0; -1,1,1; 0,1,2]
                case (k_idx[3:0])
                    4'd0: conv_w_quad = {4'hC, 4'hC, 4'hC, 4'hC}; // -2.0
                    4'd1: conv_w_quad = {4'hA, 4'hA, 4'hA, 4'hA}; // -1.0
                    4'd3: conv_w_quad = {4'hA, 4'hA, 4'hA, 4'hA}; // -1.0
                    4'd4: conv_w_quad = {4'h2, 4'h2, 4'h2, 4'h2}; // +1.0
                    4'd5: conv_w_quad = {4'h2, 4'h2, 4'h2, 4'h2}; // +1.0
                    4'd7: conv_w_quad = {4'h2, 4'h2, 4'h2, 4'h2}; // +1.0
                    4'd8: conv_w_quad = {4'h4, 4'h4, 4'h4, 4'h4}; // +2.0
                    default: conv_w_quad = 16'h0000;
                endcase
            end
            3'd3: begin // GAUSS BLUR: [0.5,1,0.5; 1,2,1; 0.5,1,0.5] (sum = 8.0, E8M0 = 1/8)
                case (k_idx[3:0])
                    4'd0, 4'd2, 4'd6, 4'd8: conv_w_quad = {4'h1, 4'h1, 4'h1, 4'h1}; // 0.5
                    4'd1, 4'd3, 4'd5, 4'd7: conv_w_quad = {4'h2, 4'h2, 4'h2, 4'h2}; // 1.0
                    4'd4:                   conv_w_quad = {4'h4, 4'h4, 4'h4, 4'h4}; // 2.0
                    default:                conv_w_quad = 16'h0000;
                endcase
            end
            default: conv_w_quad = 16'h0000;
        endcase
    end

    // -------------------------------------------------------------------------
    // 5. Slow-Motion Step Heartbeat Generator
    // -------------------------------------------------------------------------
    reg [23:0] slow_cnt;
    reg        slow_tick;
    always @(posedge clk_sys) begin
        if (!rst_n || !step_mode_i) begin
            slow_cnt  <= 24'd0;
            slow_tick <= 1'b0;
        end else if (step_pulse_i) begin
            slow_cnt  <= 24'd0;
            slow_tick <= 1'b1;
        end else if (slow_cnt >= SLOW_DIV[23:0] - 24'd1) begin
            slow_cnt  <= 24'd0;
            slow_tick <= 1'b1;
        end else begin
            slow_cnt  <= slow_cnt + 24'd1;
            slow_tick <= 1'b0;
        end
    end

    wire allow_sys_step = (!step_mode_i) || slow_tick;

    // -------------------------------------------------------------------------
    // 6. Main Scheduler FSM (Conv2D 64x64 + MLP 64->16->10)
    // -------------------------------------------------------------------------
    localparam [4:0] ST_INIT_IMG    = 5'd0;
    localparam [4:0] ST_FRAME_START = 5'd1;
    localparam [4:0] ST_FETCH_PATCH = 5'd2;
    localparam [4:0] ST_CONV_STEP   = 5'd3;
    localparam [4:0] ST_CONV_FLUSH  = 5'd4;
    localparam [4:0] ST_CONV_SCALE  = 5'd5;
    localparam [4:0] ST_MLP_L1_PRE  = 5'd6;
    localparam [4:0] ST_MLP_L1_STEP = 5'd7;
    localparam [4:0] ST_MLP_L1_FL   = 5'd8;
    localparam [4:0] ST_MLP_L1_SC   = 5'd9;
    localparam [4:0] ST_MLP_L2_PRE  = 5'd10;
    localparam [4:0] ST_MLP_L2_STEP = 5'd11;
    localparam [4:0] ST_MLP_L2_FL   = 5'd12;
    localparam [4:0] ST_MLP_L2_SC   = 5'd13;
    localparam [4:0] ST_MLP_FINISH  = 5'd14;
    localparam [4:0] ST_FRAME_DONE  = 5'd15;
    localparam [4:0] ST_WAIT_VSYNC  = 5'd16;

    reg [4:0]  state;
    reg [5:0]  tile_y;         // 0..63
    reg [3:0]  tile_x4;        // 0..15 (4 pixels per tile: x = tile_x4*4 + 0..3)
    reg [4:0]  fetch_idx;      // 0..18 (18 reads + 1 cycle latency)
    reg [3:0]  patch_e2m1 [0:17];
    reg [3:0]  sub_cnt;
    reg [23:0] cyc_accum;

    // Scale writeback pipeline helpers
    reg [7:0]  lo_hold;
    reg [1:0]  mlp_cg;         // 0..3 column group
    reg [3:0]  h1_e2m1 [0:15];
    reg signed [7:0] mlp_raw_scores [0:9];

    // Clamped 3x6 patch address calculator for fetch_idx = 0..17 (exact 1-cycle BSRAM latency)
    wire [1:0] f_dr = (fetch_idx < 5'd6) ? 2'd0 : (fetch_idx < 5'd12) ? 2'd1 : 2'd2;
    wire [4:0] f_dc_clean = (fetch_idx < 5'd6)  ? fetch_idx :
                            (fetch_idx < 5'd12) ? (fetch_idx - 5'd6) : (fetch_idx - 5'd12);

    wire [7:0] py_raw = {2'd0, tile_y} + {6'd0, f_dr};
    wire [5:0] py_clamped = (py_raw == 8'd0) ? 6'd0 :
                            (py_raw > 8'd64) ? 6'd63 : (py_raw[5:0] - 6'd1);

    wire [7:0] px_raw = {2'd0, tile_x4, 2'b00} + {3'd0, f_dc_clean};
    wire [5:0] px_clamped = (px_raw == 8'd0) ? 6'd0 :
                            (px_raw > 8'd64) ? 6'd63 : (px_raw[5:0] - 6'd1);

    assign eng_rd_addr = {py_clamped, px_clamped};

    // Combinational 1-cycle lookahead addresses for registered MLP weights ROM
    wire [5:0] mlp_k_next = (state == ST_MLP_L1_STEP && allow_sys_step && k_idx < 6'd63)
                            ? (k_idx + 6'd1) : 6'd0;
    wire [3:0] mlp_k2_next = (state == ST_MLP_L2_STEP && allow_sys_step && k_idx[3:0] < 4'd15)
                             ? (k_idx[3:0] + 4'd1) : 4'd0;
    assign mlp_px_addr = mlp_k_next;
    assign mlp_w1_addr = {mlp_cg, mlp_k_next};
    assign mlp_w2_addr = {mlp_cg, mlp_k2_next};

    // Patch indexing for k_idx = 0..8: row = k/3, col = k%3
    wire [4:0] k_row_off = (k_idx[3:0] < 4'd3) ? 5'd0 :
                           (k_idx[3:0] < 4'd6) ? 5'd6 : 5'd12;
    wire [4:0] k_col_off = (k_idx[3:0] < 4'd3) ? {1'b0, k_idx[3:0]} :
                           (k_idx[3:0] < 4'd6) ? ({1'b0, k_idx[3:0]} - 5'd3) :
                                                 ({1'b0, k_idx[3:0]} - 5'd6);
    wire [4:0] p_base = k_row_off + k_col_off;

    // Select PE row result for conv writeback (row r = 0..3)
    function [15:0] get_post_pe;
        input [255:0] flat;
        input [1:0]   row;
        input [1:0]   col;
        reg [3:0] idx;
        begin
            idx = {row, col};
            get_post_pe = flat[idx*16 +: 16];
        end
    endfunction

    // Combine Sobel |Gx| + |Gy| for row r with a 1-cycle pipeline register before the 4-way sum
    // (splits systolic bias/ReLU from Sobel summation for clean >75 MHz clk_sys timing closure!)
    wire [1:0]  wb_row  = sub_cnt[2:1];
    wire [15:0] pe_r_c0 = get_post_pe(arr_post_flat, wb_row, 2'd0);
    wire [15:0] pe_r_c1 = get_post_pe(arr_post_flat, wb_row, 2'd1);
    wire [15:0] pe_r_c2 = get_post_pe(arr_post_flat, wb_row, 2'd2);
    wire [15:0] pe_r_c3 = get_post_pe(arr_post_flat, wb_row, 2'd3);

    reg  [15:0] row_c0_q, row_c1_q, row_c2_q, row_c3_q;
    wire [16:0] sobel_p01   = {1'b0, row_c0_q} + {1'b0, row_c1_q};
    wire [16:0] sobel_p23   = {1'b0, row_c2_q} + {1'b0, row_c3_q};
    wire [17:0] sobel_sum   = {1'b0, sobel_p01} + {1'b0, sobel_p23};
    wire [15:0] sobel_mag_q2 = (|sobel_sum[17:15]) ? 16'd32767 : sobel_sum[15:0];
    wire [15:0] conv_row_q2  = (cur_mode == 3'd0) ? sobel_mag_q2 : row_c0_q;

    // Explicit 4-bit writeback offsets (avoids Verilog expression width mismatch in concatenations)
    wire [3:0] sc_done_m4 = sub_cnt - 4'd4;
    wire [3:0] sc_done_m5 = sub_cnt - 4'd5;
    wire [3:0] l2_done_m3 = sub_cnt - 4'd3;

    // Sequential 10-cycle argmax state for MLP Layer 2 output (tiny area, high Fmax)
    reg [3:0]        best_cls_r;
    reg signed [7:0] best_val_r;
    reg signed [7:0] cur_mlp_score;
    always @(*) begin
        case (sub_cnt)
            4'd0: cur_mlp_score = mlp_raw_scores[0];
            4'd1: cur_mlp_score = mlp_raw_scores[1];
            4'd2: cur_mlp_score = mlp_raw_scores[2];
            4'd3: cur_mlp_score = mlp_raw_scores[3];
            4'd4: cur_mlp_score = mlp_raw_scores[4];
            4'd5: cur_mlp_score = mlp_raw_scores[5];
            4'd6: cur_mlp_score = mlp_raw_scores[6];
            4'd7: cur_mlp_score = mlp_raw_scores[7];
            4'd8: cur_mlp_score = mlp_raw_scores[8];
            4'd9: cur_mlp_score = mlp_raw_scores[9];
            default: cur_mlp_score = -8'sd128;
        endcase
    end
    wire [7:0] cur_mlp_bar = (cur_mlp_score <= 8'sd0)  ? 8'd8   :
                             (cur_mlp_score >= 8'sd63) ? 8'd252 :
                                                         {cur_mlp_score[5:0], 2'b00};

    integer k_rst;
    always @(posedge clk_sys) begin
        if (!rst_n) begin
            state             <= ST_INIT_IMG;
            init_active       <= 1'b1;
            init_addr         <= 12'd0;
            cur_mode          <= 3'd0;
            tile_y            <= 6'd0;
            tile_x4           <= 4'd0;
            fetch_idx         <= 5'd0;
            k_idx             <= 6'd0;
            sub_cnt           <= 4'd0;
            cyc_accum         <= 24'd0;
            frame_cycles_o    <= 24'd0;
            ready_out_bank_o  <= 1'b0;
            frame_done_o      <= 1'b0;
            arr_clr           <= 1'b1;
            arr_step          <= 1'b0;
            arr_a_flat        <= 16'd0;
            arr_w_flat        <= 16'd0;
            arr_bias_en       <= 1'b0;
            arr_relu_en       <= 1'b1;
            arr_bias_flat     <= 64'd0;
            sc_in_valid       <= 1'b0;
            sc_acc_in         <= 16'd0;
            sc_scale_a        <= 8'h7F;
            sc_scale_w        <= 8'h7F;
            sc_out_mode       <= 1'b0;
            sc_byte_hi        <= 1'b0;
            scale_a_o         <= 8'd133;
            scale_w_o         <= 8'd127;
            sat_latch_o       <= 1'b0;
            nan_latch_o       <= 1'b0;
            out_fb_we         <= 1'b0;
            out_fb_wa         <= 12'd0;
            out_fb_wd         <= 8'd0;
            lo_hold           <= 8'd0;
            row_c0_q          <= 16'd0;
            row_c1_q          <= 16'd0;
            row_c2_q          <= 16'd0;
            row_c3_q          <= 16'd0;
            mlp_cg            <= 2'd0;
            mlp_pred_o        <= 4'd0;
            mlp_scores_flat_o <= 80'd0;
            best_cls_r        <= 4'd0;
            best_val_r        <= -8'sd128;
            for (k_rst = 0; k_rst < 18; k_rst = k_rst + 1) patch_e2m1[k_rst] <= 4'd0;
            for (k_rst = 0; k_rst < 16; k_rst = k_rst + 1) h1_e2m1[k_rst] <= 4'd0;
            for (k_rst = 0; k_rst < 10; k_rst = k_rst + 1) mlp_raw_scores[k_rst] <= 8'sd0;
        end else begin
            // Defaults each cycle
            arr_clr      <= 1'b0;
            arr_step     <= 1'b0;
            sc_in_valid  <= 1'b0;
            out_fb_we    <= 1'b0;
            frame_done_o <= 1'b0;
            nan_latch_o  <= sc_nan_out;

            // Count compute cycles while actively running a frame
            if (state != ST_INIT_IMG && state != ST_FRAME_START &&
                state != ST_FRAME_DONE && state != ST_WAIT_VSYNC) begin
                cyc_accum <= cyc_accum + 24'd1;
            end

            // Restore procedural boot image on UART command 0x04
            if (uart_restore_img) begin
                init_active <= 1'b1;
                init_addr   <= 12'd0;
                state       <= ST_INIT_IMG;
            end else begin
                case (state)
                    ST_INIT_IMG: begin
                        if (init_addr == 12'd4095) begin
                            init_active <= 1'b0;
                            state       <= ST_FRAME_START;
                        end else begin
                            init_addr <= init_addr + 12'd1;
                        end
                    end

                    ST_FRAME_START: begin
                        cur_mode    <= mode_i;
                        tile_y      <= 6'd0;
                        tile_x4     <= 4'd0;
                        cyc_accum   <= 24'd0;
                        sat_latch_o <= 1'b0;
                        arr_clr     <= 1'b1;

                        if (mode_i == 3'd4) begin
                            // MLP DIGIT mode: Layer 1 (K=64 -> 16 hidden neurons, 4 cols x 4 groups)
                            mlp_cg        <= 2'd0;
                            k_idx         <= 6'd0;
                            arr_bias_en   <= 1'b0;
                            arr_relu_en   <= 1'b1;
                            arr_bias_flat <= 64'd0;
                            scale_a_o     <= 8'd125;
                            scale_w_o     <= 8'd125;
                            state         <= ST_MLP_L1_PRE;
                        end else begin
                            // 3x3 Convolution modes 0..3
                            fetch_idx     <= 5'd0;
                            arr_bias_en   <= (mode_i == 3'd2); // Emboss +128 offset
                            arr_relu_en   <= (mode_i == 3'd0) ? 1'b1 : relu_en_i;
                            arr_bias_flat <= {16'sd16, 16'sd16, 16'sd16, 16'sd16};
                            scale_a_o     <= 8'd133;
                            case (mode_i)
                                3'd0:    scale_w_o <= 8'd125; // Sobel
                                3'd1:    scale_w_o <= 8'd127; // Sharpen
                                3'd2:    scale_w_o <= 8'd126; // Emboss
                                default: scale_w_o <= 8'd124; // Gauss Blur (1/8)
                            endcase
                            state <= ST_FETCH_PATCH;
                        end
                    end

                    // ---------------------------------------------------------
                    // 3x3 Convolution Tile Pipeline (Modes 0..3)
                    // ---------------------------------------------------------
                    ST_FETCH_PATCH: begin
                        // eng_rd_addr is combinational from fetch_idx -> exact 1-cycle BSRAM latency
                        if (fetch_idx >= 5'd1) begin
                            patch_e2m1[fetch_idx - 5'd1] <= rd_pix_e2m1;
                        end
                        if (fetch_idx == 5'd18) begin
                            arr_clr <= 1'b1;
                            k_idx   <= 6'd0;
                            state   <= ST_CONV_STEP;
                        end else begin
                            fetch_idx <= fetch_idx + 5'd1;
                        end
                    end

                    ST_CONV_STEP: begin
                        if (allow_sys_step) begin
                            arr_step   <= 1'b1;
                            arr_a_flat <= {
                                patch_e2m1[p_base + 5'd3],
                                patch_e2m1[p_base + 5'd2],
                                patch_e2m1[p_base + 5'd1],
                                patch_e2m1[p_base]
                            };
                            arr_w_flat <= conv_w_quad;
                            if (k_idx == 6'd8) begin
                                sub_cnt <= 4'd0;
                                state   <= ST_CONV_FLUSH;
                            end else begin
                                k_idx <= k_idx + 6'd1;
                            end
                        end
                    end

                    ST_CONV_FLUSH: begin
                        if (allow_sys_step) begin
                            arr_step   <= 1'b1;
                            arr_a_flat <= 16'd0;
                            arr_w_flat <= 16'd0;
                            if (sub_cnt == 4'd5) begin
                                sub_cnt <= 4'd0;
                                state   <= ST_CONV_SCALE;
                            end else begin
                                sub_cnt <= sub_cnt + 4'd1;
                            end
                        end
                    end

                    ST_CONV_SCALE: begin
                        // 1-cycle pre-register (row_c0..3_q) + registered sc_* + 2-stage scale_unit (4-cycle total)
                        // sub_cnt 0..7 latches PE row; 1..8 issues scale req; 4..11 receives exact lo/hi pairs!
                        if (sub_cnt < 4'd8) begin
                            row_c0_q <= pe_r_c0;
                            row_c1_q <= pe_r_c1;
                            row_c2_q <= pe_r_c2;
                            row_c3_q <= pe_r_c3;
                        end
                        if (sub_cnt >= 4'd1 && sub_cnt <= 4'd8) begin
                            sc_in_valid <= 1'b1;
                            sc_acc_in   <= conv_row_q2;
                            sc_scale_a  <= 8'd129; // Effective Q12.4 pixel shift (133 - 4)
                            sc_scale_w  <= scale_w_o;
                            sc_out_mode <= 1'b0;   // Q12.4 16-bit
                            sc_byte_hi  <= ~sub_cnt[0];
                        end
                        if (sub_cnt >= 4'd4 && sub_cnt <= 4'd11) begin
                            if (sc_sat_out) sat_latch_o <= 1'b1;
                            if (sub_cnt[0] == 1'b0) begin
                                lo_hold <= sc_data_out;
                            end else begin
                                // Clamp signed 16-bit {sc_data_out, lo_hold} to [0..255]
                                out_fb_we <= 1'b1;
                                out_fb_wa <= {tile_y, tile_x4, sc_done_m5[2:1]};
                                if (sc_data_out[7])
                                    out_fb_wd <= 8'd0;
                                else if (sc_data_out != 8'd0)
                                    out_fb_wd <= 8'd255;
                                else
                                    out_fb_wd <= lo_hold;
                            end
                        end
                        if (sub_cnt == 4'd11) begin
                            // Advance to next 4-pixel tile
                            if (tile_x4 == 4'd15) begin
                                tile_x4 <= 4'd0;
                                if (tile_y == 6'd63) begin
                                    state <= ST_FRAME_DONE;
                                end else begin
                                    tile_y    <= tile_y + 6'd1;
                                    fetch_idx <= 5'd0;
                                    state     <= ST_FETCH_PATCH;
                                end
                            end else begin
                                tile_x4   <= tile_x4 + 4'd1;
                                fetch_idx <= 5'd0;
                                state     <= ST_FETCH_PATCH;
                            end
                        end else begin
                            sub_cnt <= sub_cnt + 4'd1;
                        end
                    end

                    // ---------------------------------------------------------
                    // Mode 4: Real 2-Layer Quantized MLP (64 -> 16 ReLU -> 10)
                    // ---------------------------------------------------------
                    ST_MLP_L1_PRE: begin
                        // Combinational mlp_px_addr/mlp_w1_addr=0 clocks k=0 into ROM outputs on this edge
                        arr_clr <= 1'b1;
                        k_idx   <= 6'd0;
                        state   <= ST_MLP_L1_STEP;
                    end

                    ST_MLP_L1_STEP: begin
                        // Feed current k_idx (already latched in ROM outputs) into systolic_4x4
                        if (allow_sys_step) begin
                            arr_step   <= 1'b1;
                            arr_a_flat <= {active_dig_px, active_dig_px, active_dig_px, active_dig_px};
                            arr_w_flat <= rom_w1_quad;
                            if (k_idx == 6'd63) begin
                                sub_cnt <= 4'd0;
                                state   <= ST_MLP_L1_FL;
                            end else begin
                                k_idx <= k_idx + 6'd1;
                            end
                        end
                    end

                    ST_MLP_L1_FL: begin
                        if (allow_sys_step) begin
                            arr_step   <= 1'b1;
                            arr_a_flat <= 16'd0;
                            arr_w_flat <= 16'd0;
                            if (sub_cnt == 4'd5) begin
                                sub_cnt <= 4'd0;
                                state   <= ST_MLP_L1_SC;
                            end else begin
                                sub_cnt <= sub_cnt + 4'd1;
                            end
                        end
                    end

                    ST_MLP_L1_SC: begin
                        // Scale PE[0, 0..3] via scale_unit (3-cycle registered+2-stage latency) -> h1_e2m1
                        if (sub_cnt < 4'd8) begin
                            sc_in_valid <= 1'b1;
                            sc_acc_in   <= get_post_pe(arr_post_flat, 2'd0, sub_cnt[2:1]);
                            sc_scale_a  <= 8'd125;
                            sc_scale_w  <= 8'd125;
                            sc_out_mode <= 1'b0;
                            sc_byte_hi  <= sub_cnt[0];
                        end
                        if (sub_cnt >= 4'd3 && sub_cnt <= 4'd10) begin
                            if (sub_cnt[0] == 1'b1) begin
                                lo_hold <= sc_data_out;
                            end else begin
                                h1_e2m1[{mlp_cg, sc_done_m4[2:1]}] <=
                                    q12_4_pos_to_e2m1_s2({sc_data_out, lo_hold});
                            end
                        end
                        if (sub_cnt == 4'd10) begin
                            if (mlp_cg == 2'd3) begin
                                mlp_cg      <= 2'd0;
                                arr_relu_en <= 1'b0; // Signed logits for Layer 2!
                                scale_a_o   <= 8'd128;
                                scale_w_o   <= 8'd125;
                                state       <= ST_MLP_L2_PRE;
                            end else begin
                                mlp_cg <= mlp_cg + 2'd1;
                                state  <= ST_MLP_L1_PRE;
                            end
                        end else begin
                            sub_cnt <= sub_cnt + 4'd1;
                        end
                    end

                    ST_MLP_L2_PRE: begin
                        arr_clr <= 1'b1;
                        k_idx   <= 6'd0;
                        state   <= ST_MLP_L2_STEP;
                    end

                    ST_MLP_L2_STEP: begin
                        if (allow_sys_step) begin
                            arr_step   <= 1'b1;
                            arr_a_flat <= {
                                h1_e2m1[k_idx[3:0]],
                                h1_e2m1[k_idx[3:0]],
                                h1_e2m1[k_idx[3:0]],
                                h1_e2m1[k_idx[3:0]]
                            };
                            arr_w_flat <= rom_w2_quad;
                            if (k_idx[3:0] == 4'd15) begin
                                sub_cnt <= 4'd0;
                                state   <= ST_MLP_L2_FL;
                            end else begin
                                k_idx <= k_idx + 6'd1;
                            end
                        end
                    end

                    ST_MLP_L2_FL: begin
                        if (allow_sys_step) begin
                            arr_step   <= 1'b1;
                            arr_a_flat <= 16'd0;
                            arr_w_flat <= 16'd0;
                            if (sub_cnt == 4'd5) begin
                                sub_cnt <= 4'd0;
                                state   <= ST_MLP_L2_SC;
                            end else begin
                                sub_cnt <= sub_cnt + 4'd1;
                            end
                        end
                    end

                    ST_MLP_L2_SC: begin
                        // Read 4 INT8 logits (3-cycle latency: req at 0..3, capture at 3..6)
                        if (sub_cnt < 4'd4) begin
                            sc_in_valid <= 1'b1;
                            sc_acc_in   <= get_post_pe(arr_post_flat, 2'd0, sub_cnt[1:0]);
                            sc_scale_a  <= 8'd130; // x4 gain so INT8 logits span nicely [-80..+80]
                            sc_scale_w  <= 8'd125;
                            sc_out_mode <= 1'b1;   // INT8
                            sc_byte_hi  <= 1'b0;
                        end
                        if (sub_cnt >= 4'd3 && sub_cnt <= 4'd6) begin
                            if (sc_sat_out) sat_latch_o <= 1'b1;
                            case ({mlp_cg, l2_done_m3[1:0]})
                                4'd0: mlp_raw_scores[0] <= sc_data_out;
                                4'd1: mlp_raw_scores[1] <= sc_data_out;
                                4'd2: mlp_raw_scores[2] <= sc_data_out;
                                4'd3: mlp_raw_scores[3] <= sc_data_out;
                                4'd4: mlp_raw_scores[4] <= sc_data_out;
                                4'd5: mlp_raw_scores[5] <= sc_data_out;
                                4'd6: mlp_raw_scores[6] <= sc_data_out;
                                4'd7: mlp_raw_scores[7] <= sc_data_out;
                                4'd8: mlp_raw_scores[8] <= sc_data_out;
                                4'd9: mlp_raw_scores[9] <= sc_data_out;
                                default: ;
                            endcase
                        end
                        if (sub_cnt == 4'd6) begin
                            if (mlp_cg == 2'd2) begin
                                sub_cnt <= 4'd0;
                                state   <= ST_MLP_FINISH;
                            end else begin
                                mlp_cg <= mlp_cg + 2'd1;
                                state  <= ST_MLP_L2_PRE;
                            end
                        end else begin
                            sub_cnt <= sub_cnt + 4'd1;
                        end
                    end

                    ST_MLP_FINISH: begin
                        // Sequential 10-cycle argmax + bar-height pack (1 comparator -> high Fmax)
                        case (sub_cnt)
                            4'd0: mlp_scores_flat_o[7:0]   <= cur_mlp_bar;
                            4'd1: mlp_scores_flat_o[15:8]  <= cur_mlp_bar;
                            4'd2: mlp_scores_flat_o[23:16] <= cur_mlp_bar;
                            4'd3: mlp_scores_flat_o[31:24] <= cur_mlp_bar;
                            4'd4: mlp_scores_flat_o[39:32] <= cur_mlp_bar;
                            4'd5: mlp_scores_flat_o[47:40] <= cur_mlp_bar;
                            4'd6: mlp_scores_flat_o[55:48] <= cur_mlp_bar;
                            4'd7: mlp_scores_flat_o[63:56] <= cur_mlp_bar;
                            4'd8: mlp_scores_flat_o[71:64] <= cur_mlp_bar;
                            4'd9: mlp_scores_flat_o[79:72] <= cur_mlp_bar;
                            default: ;
                        endcase

                        if (sub_cnt == 4'd0) begin
                            best_cls_r <= 4'd0;
                            best_val_r <= cur_mlp_score;
                            sub_cnt    <= 4'd1;
                        end else begin
                            if (cur_mlp_score > best_val_r) begin
                                best_cls_r <= sub_cnt;
                                best_val_r <= cur_mlp_score;
                            end
                            if (sub_cnt == 4'd9) begin
                                mlp_pred_o <= (cur_mlp_score > best_val_r) ? 4'd9 : best_cls_r;
                                state      <= ST_FRAME_DONE;
                            end else begin
                                sub_cnt <= sub_cnt + 4'd1;
                            end
                        end
                    end

                    ST_FRAME_DONE: begin
                        frame_cycles_o <= cyc_accum;
                        frame_done_o   <= 1'b1;
                        if (cur_mode == 3'd4) begin
                            // MLP mode does not touch out_fb -> run continuously without VSYNC wait
                            state <= ST_FRAME_START;
                        end else begin
                            ready_out_bank_o <= ~ready_out_bank_o;
                            state            <= ST_WAIT_VSYNC;
                        end
                    end

                    ST_WAIT_VSYNC: begin
                        // Wait until HDMI VSYNC swaps vid_bank_latched to ready_out_bank_o so the
                        // old bank is 100% idle before overwriting (wake immediately on MLP switch!)
                        if (disp_bank_ack_i == ready_out_bank_o || mode_i == 3'd4) begin
                            state <= ST_FRAME_START;
                        end
                    end

                    default: state <= ST_FRAME_START;
                endcase
            end
        end
    end

endmodule
