/*
 * top_tang20k.v — Top-Level 4x4 MXFP4 Systolic Tensor SoC for Sipeed Tang Nano 20K
 * Target Device: GW2AR-LV18QN88C8/I7
 *
 * Clock Tree (Single Gowin rPLL + CLKDIV):
 *   clk_27m (Pin 4) -> rPLL (IDIV=2, FBDIV=13, ODIV=4, SDIV=2):
 *       CLKOUT  = 126.0 MHz (clk_serial for OSER10 10:1 TMDS)
 *       CLKOUTD =  63.0 MHz (clk_sys for 4x4 MXFP4 tensor core, UART, UI, WS2812B)
 *   CLKDIV("5") on clk_serial -> clk_pix = 25.2 MHz (exact 640x480 @ 60.000 Hz DVI/HDMI)
 *
 * Set SIM_MODE=1 for pure Icarus Verilog / cocotb simulation (bypasses Gowin rPLL/CLKDIV/OSER10).
 */

`default_nettype none

module top_tang20k #(
    parameter integer SIM_MODE          = 0,
    parameter integer DEBOUNCE_CYCLES   = 20'd630000,
    parameter integer BAUD_DIV          = 16'd547,
    parameter integer SLOW_DIV          = 24'd10500000,
    parameter integer OLED_I2C_DIV      = 42,
    parameter integer OLED_REFRESH_WAIT = 1500000
) (
    // Onboard clock & buttons
    input  wire       clk_27m,      // Pin 4  (27 MHz XTAL)
    input  wire       rst_btn,      // Pin 88 (S1, active-high when pressed)
    input  wire       key_s2,       // Pin 87 (S2, active-high when pressed)
    // Onboard BL616 USB-C UART
    input  wire       uart_rx,      // Pin 70
    output wire       uart_tx,      // Pin 69
    // Onboard HDMI differential outputs (Bank 5)
    output wire       tmds_clk_p,   // Pin 33
    output wire       tmds_clk_n,   // Pin 34
    output wire [2:0] tmds_d_p,     // Pins 35, 37, 39
    output wire [2:0] tmds_d_n,     // Pins 36, 38, 40
    // Onboard 6 diagnostic LEDs (active-low)
    output wire [5:0] led_n,        // Pins 20, 19, 18, 17, 16, 15
    // Carrier PCB external physical UI (zero onboard conflicts!)
    input  wire       enc_a,        // Pin 73 (J5-1)
    input  wire       enc_b,        // Pin 74 (J5-2)
    input  wire       enc_sw_n,     // Pin 75 (J5-3, active-low)
    input  wire       btn_mode_n,   // Pin 27 (J5-8, active-low)
    input  wire       btn_step_n,   // Pin 28 (J5-9, active-low)
    output wire       led_data,     // Pin 76 (J6-3, 4x4 WS2812B RGB matrix)
    output wire       oled_scl,     // Pin 72 (J6-17, 0.96" SSD1306 I2C OLED, hw OPEN_DRAIN=ON)
    output wire       oled_sda      // Pin 71 (J6-18, 0.96" SSD1306 I2C OLED, hw OPEN_DRAIN=ON)
);

    // -------------------------------------------------------------------------
    // 1. Clock Generation (rPLL: 27 -> 126 MHz & 63 MHz; CLKDIV/5 -> 25.2 MHz)
    // -------------------------------------------------------------------------
    wire clk_serial;
    wire clk_sys;
    wire clk_pix;
    wire pll_lock;

    generate
        if (SIM_MODE == 0) begin : gen_gowin_clocks
            wire clkoutp_nc, clkoutd3_nc;

            rPLL #(
                .FCLKIN         ("27"),
                .DYN_IDIV_SEL   ("false"),
                .IDIV_SEL       (2),         // 27 / 3 = 9 MHz PFD
                .DYN_FBDIV_SEL  ("false"),
                .FBDIV_SEL      (13),        // 9 * 14 = 126.0 MHz CLKOUT
                .DYN_ODIV_SEL   ("false"),
                .ODIV_SEL       (4),         // VCO = 504.0 MHz
                .PSDA_SEL       ("0000"),
                .DYN_DA_EN      ("true"),
                .DUTYDA_SEL     ("1000"),
                .CLKOUT_FT_DIR  (1'b1),
                .CLKOUTP_FT_DIR (1'b1),
                .CLKOUT_DLY_STEP(0),
                .CLKOUTP_DLY_STEP(0),
                .CLKFB_SEL      ("internal"),
                .CLKOUT_BYPASS  ("false"),
                .CLKOUTP_BYPASS ("false"),
                .CLKOUTD_BYPASS ("false"),
                .DYN_SDIV_SEL   (2),         // CLKOUTD = 126 / 2 = 63.0 MHz
                .CLKOUTD_SRC    ("CLKOUT"),
                .CLKOUTD3_SRC   ("CLKOUT"),
                .DEVICE         ("GW2AR-18C")
            ) u_pll_main (
                .CLKOUT  (clk_serial),
                .LOCK    (pll_lock),
                .CLKOUTP (clkoutp_nc),
                .CLKOUTD (clk_sys),
                .CLKOUTD3(clkoutd3_nc),
                .RESET   (1'b0),
                .RESET_P (1'b0),
                .CLKIN   (clk_27m),
                .CLKFB   (1'b0),
                .FBDSEL  (6'b0),
                .IDSEL   (6'b0),
                .ODSEL   (6'b0),
                .PSDA    (4'b0),
                .DUTYDA  (4'b0),
                .FDLY    (4'b0)
            );

            CLKDIV #(
                .DIV_MODE("5")
            ) u_clkdiv_pix (
                .CLKOUT (clk_pix),
                .HCLKIN (clk_serial),
                .RESETN (pll_lock),
                .CALIB  (1'b0)
            );
        end else begin : gen_sim_clocks
            assign clk_serial = clk_27m;
            assign clk_sys    = clk_27m;
            assign clk_pix    = clk_27m;
            assign pll_lock   = 1'b1;
        end
    endgenerate

    // -------------------------------------------------------------------------
    // 2. Clean Synchronous Resets for clk_sys and clk_pix
    // -------------------------------------------------------------------------
    reg [3:0] por_cnt = 4'd15;
    always @(posedge clk_sys) begin
        if (rst_btn || !pll_lock)
            por_cnt <= 4'd15;
        else if (por_cnt != 4'd0)
            por_cnt <= por_cnt - 4'd1;
    end
    wire rst_sys_n = (por_cnt == 4'd0);

    reg [1:0] rst_pix_sync;
    always @(posedge clk_pix) begin
        rst_pix_sync <= {rst_pix_sync[0], ~rst_sys_n};
    end
    wire rst_pix = rst_pix_sync[1];

    // -------------------------------------------------------------------------
    // 3. USB-C UART Bridge (clk_sys)
    // -------------------------------------------------------------------------
    wire        u_mode_we;
    wire [2:0]  u_mode_val;
    wire        u_step_mode_val;
    wire        u_relu_val;
    wire [3:0]  u_digit_val;
    wire        u_step_pulse;
    wire        u_restore_img;
    wire        u_fb_we;
    wire [11:0] u_fb_addr;
    wire [7:0]  u_fb_data;
    wire        u_dig_we;
    wire [5:0]  u_dig_addr;
    wire [3:0]  u_dig_e2m1;
    wire        u_rx_seen;

    uart_bridge #(.BAUD_DIV(BAUD_DIV)) u_uart (
        .clk            (clk_sys),
        .rst_n          (rst_sys_n),
        .uart_rx_i      (uart_rx),
        .uart_tx_o      (uart_tx),
        .mode_we_o      (u_mode_we),
        .mode_val_o     (u_mode_val),
        .step_mode_val_o(u_step_mode_val),
        .relu_val_o     (u_relu_val),
        .digit_val_o    (u_digit_val),
        .step_pulse_o   (u_step_pulse),
        .restore_img_o  (u_restore_img),
        .fb_wr_en_o     (u_fb_we),
        .fb_wr_addr_o   (u_fb_addr),
        .fb_wr_data_o   (u_fb_data),
        .dig_wr_en_o    (u_dig_we),
        .dig_wr_addr_o  (u_dig_addr),
        .dig_wr_e2m1_o  (u_dig_e2m1),
        .rx_seen_o      (u_rx_seen)
    );

    // -------------------------------------------------------------------------
    // 4. Physical UI Controller & 4x4 WS2812B Matrix Driver (clk_sys)
    // -------------------------------------------------------------------------
    wire [2:0]  ui_mode;
    wire        ui_step_mode;
    wire        ui_step_pulse;
    wire        ui_relu_en;
    wire [3:0]  ui_digit_sel;
    wire [3:0]  ui_enc_pos;
    wire [63:0] pe_act_flat;

    ui_ctrl #(
        .DEBOUNCE_CYCLES(DEBOUNCE_CYCLES)
    ) u_ui (
        .clk               (clk_sys),
        .rst_n             (rst_sys_n),
        .enc_a_i           (enc_a),
        .enc_b_i           (enc_b),
        .enc_sw_n_i        (enc_sw_n),
        .btn_mode_n_i      (btn_mode_n),
        .btn_step_n_i      (btn_step_n),
        .key_s2_i          (key_s2),
        .uart_mode_we      (u_mode_we),
        .uart_mode_val     (u_mode_val),
        .uart_step_mode_val(u_step_mode_val),
        .uart_relu_val     (u_relu_val),
        .uart_digit_val    (u_digit_val),
        .uart_step_pulse   (u_step_pulse),
        .pe_act_flat       (pe_act_flat),
        .mode_o            (ui_mode),
        .step_mode_o       (ui_step_mode),
        .step_pulse_o      (ui_step_pulse),
        .relu_en_o         (ui_relu_en),
        .digit_sel_o       (ui_digit_sel),
        .enc_pos_o         (ui_enc_pos),
        .led_data_o        (led_data)
    );

    // -------------------------------------------------------------------------
    // 5. 4x4 MXFP4 Tensor Engine & Dual-Clock BSRAM Framebuffers
    // -------------------------------------------------------------------------
    wire [11:0] vid_in_addr;
    wire [7:0]  vid_in_data;
    wire [11:0] vid_out_addr;
    wire [7:0]  vid_out_data;
    wire        ready_out_bank;
    wire [23:0] frame_cycles;
    wire [7:0]  scale_a_cur;
    wire [7:0]  scale_w_cur;
    wire        sat_latch;
    wire        nan_latch;
    wire [3:0]  mlp_pred;
    wire [79:0] mlp_scores_flat;
    wire        frame_done;

    reg         vid_bank_latched;

    tensor_engine #(.SLOW_DIV(SLOW_DIV)) u_tensor (
        .clk_sys          (clk_sys),
        .rst_n            (rst_sys_n),
        .mode_i           (ui_mode),
        .step_mode_i      (ui_step_mode),
        .step_pulse_i     (ui_step_pulse),
        .relu_en_i        (ui_relu_en),
        .digit_sel_i      (ui_digit_sel),
        .uart_fb_we       (u_fb_we),
        .uart_fb_addr     (u_fb_addr),
        .uart_fb_data     (u_fb_data),
        .uart_restore_img (u_restore_img),
        .uart_dig_we      (u_dig_we),
        .uart_dig_addr    (u_dig_addr),
        .uart_dig_e2m1    (u_dig_e2m1),
        .clk_pix          (clk_pix),
        .vid_in_addr      (vid_in_addr),
        .vid_in_data      (vid_in_data),
        .vid_out_addr     (vid_out_addr),
        .vid_out_bank     (vid_bank_latched),
        .vid_out_data     (vid_out_data),
        .ready_out_bank_o (ready_out_bank),
        .frame_cycles_o   (frame_cycles),
        .scale_a_o        (scale_a_cur),
        .scale_w_o        (scale_w_cur),
        .sat_latch_o      (sat_latch),
        .nan_latch_o      (nan_latch),
        .pe_act_flat_o    (pe_act_flat),
        .mlp_pred_o       (mlp_pred),
        .mlp_scores_flat_o(mlp_scores_flat),
        .frame_done_o     (frame_done)
    );

    // -------------------------------------------------------------------------
    // 6. Clock-Domain Crossing (clk_sys -> clk_pix) & VSYNC Bank Swap
    // -------------------------------------------------------------------------
    wire [9:0] px_x, px_y;
    wire       de_w;
    wire       vsync_pulse;
    wire [7:0] hud_r, hud_g, hud_b;

    reg [1:0]  cdc_bank, cdc_uart, cdc_step, cdc_relu, cdc_sat, cdc_nan;
    reg [2:0]  cdc_mode_s1, cdc_mode_s2;
    reg [3:0]  cdc_dig_s1, cdc_dig_s2;
    reg [3:0]  cdc_enc_s1, cdc_enc_s2;
    reg [3:0]  cdc_pred_s1, cdc_pred_s2;
    reg [7:0]  cdc_sa_s1, cdc_sa_s2;
    reg [7:0]  cdc_sw_s1, cdc_sw_s2;
    reg [23:0] cdc_cyc_s1, cdc_cyc_s2;
    reg [63:0] cdc_pe_s1, cdc_pe_s2;
    reg [79:0] cdc_scr_s1, cdc_scr_s2;

    always @(posedge clk_pix) begin
        if (rst_pix) begin
            cdc_bank         <= 2'b00;
            cdc_uart         <= 2'b00;
            cdc_step         <= 2'b00;
            cdc_relu         <= 2'b11;
            cdc_sat          <= 2'b00;
            cdc_nan          <= 2'b00;
            cdc_mode_s1      <= 3'd0;  cdc_mode_s2 <= 3'd0;
            cdc_dig_s1       <= 4'd0;  cdc_dig_s2  <= 4'd0;
            cdc_enc_s1       <= 4'd0;  cdc_enc_s2  <= 4'd0;
            cdc_pred_s1      <= 4'd0;  cdc_pred_s2 <= 4'd0;
            cdc_sa_s1        <= 8'd133; cdc_sa_s2  <= 8'd133;
            cdc_sw_s1        <= 8'd125; cdc_sw_s2  <= 8'd125;
            cdc_cyc_s1       <= 24'd0; cdc_cyc_s2  <= 24'd0;
            cdc_pe_s1        <= 64'd0; cdc_pe_s2   <= 64'd0;
            cdc_scr_s1       <= 80'd0; cdc_scr_s2  <= 80'd0;
            vid_bank_latched <= 1'b0;
        end else begin
            cdc_bank    <= {cdc_bank[0], ready_out_bank};
            cdc_uart    <= {cdc_uart[0], u_rx_seen};
            cdc_step    <= {cdc_step[0], ui_step_mode};
            cdc_relu    <= {cdc_relu[0], ui_relu_en};
            cdc_sat     <= {cdc_sat[0],  sat_latch};
            cdc_nan     <= {cdc_nan[0],  nan_latch};
            cdc_mode_s1 <= ui_mode;         cdc_mode_s2 <= cdc_mode_s1;
            cdc_dig_s1  <= ui_digit_sel;    cdc_dig_s2  <= cdc_dig_s1;
            cdc_enc_s1  <= ui_enc_pos;      cdc_enc_s2  <= cdc_enc_s1;
            cdc_pred_s1 <= mlp_pred;        cdc_pred_s2 <= cdc_pred_s1;
            cdc_sa_s1   <= scale_a_cur;     cdc_sa_s2   <= cdc_sa_s1;
            cdc_sw_s1   <= scale_w_cur;     cdc_sw_s2   <= cdc_sw_s1;
            cdc_cyc_s1  <= frame_cycles;    cdc_cyc_s2  <= cdc_cyc_s1;
            cdc_pe_s1   <= pe_act_flat;
            cdc_scr_s1  <= mlp_scores_flat; cdc_scr_s2  <= cdc_scr_s1;

            if (vsync_pulse) begin
                vid_bank_latched <= cdc_bank[1];
                cdc_pe_s2        <= cdc_pe_s1;
            end
        end
    end

    // -------------------------------------------------------------------------
    // 7. 640x480 HUD Renderer + DVI/HDMI Transmitter
    // -------------------------------------------------------------------------
    hud_renderer u_hud (
        .clk_pix          (clk_pix),
        .rst              (rst_pix),
        .px_x             (px_x),
        .px_y             (px_y),
        .vid_in_addr      (vid_in_addr),
        .vid_in_data      (vid_in_data),
        .vid_out_addr     (vid_out_addr),
        .vid_out_data     (vid_out_data),
        .pll_locked       (pll_lock),
        .uart_rx_seen     (cdc_uart[1]),
        .mode_i           (cdc_mode_s2),
        .step_mode_i      (cdc_step[1]),
        .relu_en_i        (cdc_relu[1]),
        .digit_sel_i      (cdc_dig_s2),
        .enc_pos_i        (cdc_enc_s2),
        .frame_cycles_i   (cdc_cyc_s2),
        .scale_a_i        (cdc_sa_s2),
        .scale_w_i        (cdc_sw_s2),
        .sat_flag_i       (cdc_sat[1]),
        .nan_flag_i       (cdc_nan[1]),
        .pe_act_flat_i    (cdc_pe_s2),
        .mlp_pred_i       (cdc_pred_s2),
        .mlp_scores_flat_i(cdc_scr_s2),
        .r_o              (hud_r),
        .g_o              (hud_g),
        .b_o              (hud_b)
    );

    hdmi_dvi_tx #(.SIM_BYPASS_SERDES(SIM_MODE)) u_hdmi (
        .clk_pix      (clk_pix),
        .clk_serial   (clk_serial),
        .rst          (rst_pix),
        .r_i          (hud_r),
        .g_i          (hud_g),
        .b_i          (hud_b),
        .px_x_o       (px_x),
        .px_y_o       (px_y),
        .de_o         (de_w),
        .vsync_pulse_o(vsync_pulse),
        .tmds_clk_p   (tmds_clk_p),
        .tmds_clk_n   (tmds_clk_n),
        .tmds_d_p     (tmds_d_p),
        .tmds_d_n     (tmds_d_n)
    );

    // -------------------------------------------------------------------------
    // 8. Standalone 0.96" SSD1306 128x64 I2C OLED Status Driver (clk_sys)
    // -------------------------------------------------------------------------
    wire oled_scl_oe;
    wire oled_sda_oe;
    wire oled_frame_sent;

    oled_ssd1306 #(
        .I2C_QUARTER_DIV(OLED_I2C_DIV),
        .REFRESH_WAIT   (OLED_REFRESH_WAIT)
    ) u_oled (
        .clk              (clk_sys),
        .rst_n            (rst_sys_n),
        .mode_i           (ui_mode),
        .step_mode_i      (ui_step_mode),
        .relu_en_i        (ui_relu_en),
        .digit_sel_i      (ui_digit_sel),
        .mlp_pred_i       (mlp_pred),
        .frame_cycles_i   (frame_cycles),
        .scale_a_i        (scale_a_cur),
        .scale_w_i        (scale_w_cur),
        .sat_flag_i       (sat_latch),
        .nan_flag_i       (nan_latch),
        .uart_rx_seen_i   (u_rx_seen),
        .pe_act_flat_i    (pe_act_flat),
        .mlp_scores_flat_i(mlp_scores_flat),
        .scl_oe_o         (oled_scl_oe),
        .sda_oe_o         (oled_sda_oe),
        .frame_sent_o     (oled_frame_sent)
    );

    // True hardware open-drain I2C outputs:
    //   - On Gowin silicon: OBUF configured with OPEN_DRAIN=ON in tangnano20k.cst
    //     (logic 0 pulls LOW via N-FET; logic 1 disables P-FET -> external 4.7k pull-ups pull HIGH).
    //   - In SIM_MODE=1: explicit 1'b0 / 1'bz open-drain for testbench pullup() verification.
    assign oled_scl = (SIM_MODE != 0) ? (oled_scl_oe ? 1'b0 : 1'bz) : ~oled_scl_oe;
    assign oled_sda = (SIM_MODE != 0) ? (oled_sda_oe ? 1'b0 : 1'bz) : ~oled_sda_oe;

    // -------------------------------------------------------------------------
    // 9. Onboard Diagnostic LEDs
    // -------------------------------------------------------------------------
    reg [24:0] hb_cnt;
    always @(posedge clk_sys) begin
        if (!rst_sys_n) hb_cnt <= 25'd0;
        else            hb_cnt <= hb_cnt + 25'd1;
    end

    // Active-low onboard LEDs: [0]=heartbeat, [1]=UART RX, [2]=SAT, [5:3]=mode[2:0]
    assign led_n[0]   = ~hb_cnt[24];
    assign led_n[1]   = ~u_rx_seen;
    assign led_n[2]   = ~sat_latch;
    assign led_n[5:3] = ~ui_mode;

    wire _unused_top = &{de_w, frame_done, oled_frame_sent, 1'b0};

endmodule
