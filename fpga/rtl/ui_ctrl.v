/*
 * ui_ctrl.v — Physical Carrier Board UI Controller & 4x4 WS2812B RGB Matrix Driver
 *
 * Handles:
 *   1. Quadrature rotary encoder (enc_a, enc_b, enc_sw) with 2-FF sync + debounce + Gray decoder
 *   2. Tactile buttons (btn_mode, btn_step, onboard key_s2) with glitch-free debouncing
 *   3. Bit-accurate WS2812B-V5 (C2761795) 1-wire serial LED matrix driver for 16 chained RGB LEDs
 *      (63.0 MHz default timing: T0H=20 cyc [317ns], T1H=40 cyc [635ns], TBIT=80 cyc [1270ns ->
 *       T0L=952ns, T1L=635ns], TRESET=19000 cyc [301.6us > 280us V5 spec]; brightness capped <= 40/255)
 */

`default_nettype none

module ui_ctrl #(
    parameter integer DEBOUNCE_CYCLES = 20'd630000, // ~10 ms @ 63 MHz (override small in sim)
    parameter integer WS_T0H          = 7'd20,      // 317.5 ns @ 63 MHz (V5 spec: 220..380 ns)
    parameter integer WS_T1H          = 7'd40,      // 634.9 ns @ 63 MHz (V5 spec: 580..1000 ns)
    parameter integer WS_TBIT         = 7'd80,      // 1269.8 ns @ 63 MHz (T0L=952ns, T1L=635ns; V5: 580..1000ns)
    parameter integer WS_TRESET       = 15'd19000   // 301.6 us @ 63 MHz (V5 spec: > 280 us)
) (
    input  wire        clk,
    input  wire        rst_n,
    // Physical inputs (external inputs active-low with pull-up; key_s2 active-high on Tang Nano 20K)
    input  wire        enc_a_i,
    input  wire        enc_b_i,
    input  wire        enc_sw_n_i,
    input  wire        btn_mode_n_i,
    input  wire        btn_step_n_i,
    input  wire        key_s2_i,
    // Remote overrides from UART bridge
    input  wire        uart_mode_we,
    input  wire [2:0]  uart_mode_val,
    input  wire        uart_step_mode_val,
    input  wire        uart_relu_val,
    input  wire [3:0]  uart_digit_val,
    input  wire        uart_step_pulse,
    // Live 4x4 PE visual activity (16 x 4-bit: {neg, mag[2:0]})
    input  wire [63:0] pe_act_flat,
    // Control outputs to tensor_engine & HUD
    output reg  [2:0]  mode_o,
    output reg         step_mode_o,
    output reg         step_pulse_o,
    output reg         relu_en_o,
    output reg  [3:0]  digit_sel_o,
    output reg  [3:0]  enc_pos_o,
    // 1-wire WS2812B data output
    output reg         led_data_o
);

    // -------------------------------------------------------------------------
    // 1. 2-FF Synchronizers for all asynchronous mechanical inputs
    // -------------------------------------------------------------------------
    reg [1:0] sync_ea, sync_eb, sync_esw, sync_bm, sync_bs, sync_s2;

    always @(posedge clk) begin
        if (!rst_n) begin
            sync_ea  <= 2'b11;
            sync_eb  <= 2'b11;
            sync_esw <= 2'b11;
            sync_bm  <= 2'b11;
            sync_bs  <= 2'b11;
            sync_s2  <= 2'b00;
        end else begin
            sync_ea  <= {sync_ea[0],  enc_a_i};
            sync_eb  <= {sync_eb[0],  enc_b_i};
            sync_esw <= {sync_esw[0], enc_sw_n_i};
            sync_bm  <= {sync_bm[0],  btn_mode_n_i};
            sync_bs  <= {sync_bs[0],  btn_step_n_i};
            sync_s2  <= {sync_s2[0],  key_s2_i};
        end
    end

    // Debounce helper counters (sample tick every DEBOUNCE_CYCLES)
    reg [19:0] deb_cnt;
    wire       deb_tick = (deb_cnt == DEBOUNCE_CYCLES[19:0] - 20'd1);

    always @(posedge clk) begin
        if (!rst_n) begin
            deb_cnt <= 20'd0;
        end else if (deb_tick) begin
            deb_cnt <= 20'd0;
        end else begin
            deb_cnt <= deb_cnt + 20'd1;
        end
    end

    // Faster tick for rotary encoder (1/8 of button debounce period so fast spins track cleanly)
    wire [19:0] enc_div = (DEBOUNCE_CYCLES >= 16) ? (DEBOUNCE_CYCLES[19:0] >> 3) : 20'd1;
    reg  [19:0] enc_cnt;
    wire        enc_tick = (enc_cnt >= enc_div - 20'd1);

    always @(posedge clk) begin
        if (!rst_n) begin
            enc_cnt <= 20'd0;
        end else if (enc_tick) begin
            enc_cnt <= 20'd0;
        end else begin
            enc_cnt <= enc_cnt + 20'd1;
        end
    end

    // Debounced button edge detection
    reg bm_prev, bs_prev, esw_prev, s2_prev;
    reg bm_pulse, bs_pulse, esw_pulse, s2_pulse;

    always @(posedge clk) begin
        if (!rst_n) begin
            bm_prev   <= 1'b1;
            bs_prev   <= 1'b1;
            esw_prev  <= 1'b1;
            s2_prev   <= 1'b0;
            bm_pulse  <= 1'b0;
            bs_pulse  <= 1'b0;
            esw_pulse <= 1'b0;
            s2_pulse  <= 1'b0;
        end else begin
            bm_pulse  <= 1'b0;
            bs_pulse  <= 1'b0;
            esw_pulse <= 1'b0;
            s2_pulse  <= 1'b0;
            if (deb_tick) begin
                bm_prev   <= sync_bm[1];
                bs_prev   <= sync_bs[1];
                esw_prev  <= sync_esw[1];
                s2_prev   <= sync_s2[1];
                bm_pulse  <= (bm_prev == 1'b1) && (sync_bm[1] == 1'b0);
                bs_pulse  <= (bs_prev == 1'b1) && (sync_bs[1] == 1'b0);
                esw_pulse <= (esw_prev == 1'b1) && (sync_esw[1] == 1'b0);
                s2_pulse  <= (s2_prev == 1'b0) && (sync_s2[1] == 1'b1);
            end
        end
    end

    // Quadrature Rotary Encoder Gray-code transition decoder (Alps EC11E18244A5: 18 PPR / 36 detents
    // = 2 Gray transitions per physical detent click; divide by 2 with bounce cancellation so 1 detent = 1 mode!)
    reg [1:0]        enc_prev;
    reg signed [2:0] enc_step_acc;
    reg              enc_cw_pulse;
    reg              enc_ccw_pulse;

    always @(posedge clk) begin
        if (!rst_n) begin
            enc_prev      <= 2'b11;
            enc_step_acc  <= 3'sd0;
            enc_cw_pulse  <= 1'b0;
            enc_ccw_pulse <= 1'b0;
        end else begin
            enc_cw_pulse  <= 1'b0;
            enc_ccw_pulse <= 1'b0;
            if (enc_tick) begin
                enc_prev <= {sync_ea[1], sync_eb[1]};
                case ({enc_prev, sync_ea[1], sync_eb[1]})
                    // Standard 4-step quadrature CW transitions (2 edges = 1 physical detent)
                    4'b0001, 4'b0111, 4'b1110, 4'b1000: begin
                        if (enc_step_acc >= 3'sd1) begin
                            enc_cw_pulse <= 1'b1;
                            enc_step_acc <= 3'sd0;
                        end else begin
                            enc_step_acc <= enc_step_acc + 3'sd1;
                        end
                    end
                    // Standard 4-step quadrature CCW transitions (2 edges = 1 physical detent)
                    4'b0010, 4'b1011, 4'b1101, 4'b0100: begin
                        if (enc_step_acc <= -3'sd1) begin
                            enc_ccw_pulse <= 1'b1;
                            enc_step_acc  <= 3'sd0;
                        end else begin
                            enc_step_acc  <= enc_step_acc - 3'sd1;
                        end
                    end
                    default: ;
                endcase
            end
        end
    end

    // -------------------------------------------------------------------------
    // 2. Mode, Step-Mode, ReLU & Digit Selection FSM
    // -------------------------------------------------------------------------
    always @(posedge clk) begin
        if (!rst_n) begin
            mode_o       <= 3'd0;  // Default: 0 = SOBEL EDGE
            step_mode_o  <= 1'b0;  // Default: continuous real-time RUN
            step_pulse_o <= 1'b0;
            relu_en_o    <= 1'b1;  // Hardware ReLU enabled by default
            digit_sel_o  <= 4'd0;
            enc_pos_o    <= 4'd0;
        end else begin
            step_pulse_o <= uart_step_pulse;

            if (uart_mode_we) begin
                mode_o      <= (uart_mode_val <= 3'd4) ? uart_mode_val : 3'd0;
                step_mode_o <= uart_step_mode_val;
                relu_en_o   <= uart_relu_val;
                digit_sel_o <= (uart_digit_val < 4'd10) ? uart_digit_val : 4'd0;
            end else begin
                // Rotary encoder CW/CCW cycles modes 0..4 (or digits 0..9 when in MLP mode & enc_sw pressed)
                if (enc_cw_pulse) begin
                    enc_pos_o <= enc_pos_o + 4'd1;
                    mode_o    <= (mode_o == 3'd4) ? 3'd0 : (mode_o + 3'd1);
                end else if (enc_ccw_pulse) begin
                    enc_pos_o <= enc_pos_o - 4'd1;
                    mode_o    <= (mode_o == 3'd0) ? 3'd4 : (mode_o - 3'd1);
                end

                // BTN_MODE or onboard S2 advances mode
                if (bm_pulse || s2_pulse) begin
                    mode_o <= (mode_o == 3'd4) ? 3'd0 : (mode_o + 3'd1);
                end

                // Rotary push switch: in MLP mode cycles test digit 0..9; in conv modes toggles ReLU
                if (esw_pulse) begin
                    if (mode_o == 3'd4) begin
                        digit_sel_o <= (digit_sel_o == 4'd9) ? 4'd0 : (digit_sel_o + 4'd1);
                    end else begin
                        relu_en_o <= ~relu_en_o;
                    end
                end

                // BTN_STEP toggles slow-motion / single-step debug mode & emits step pulse
                if (bs_pulse) begin
                    step_mode_o  <= ~step_mode_o;
                    step_pulse_o <= 1'b1;
                end
            end
        end
    end

    // -------------------------------------------------------------------------
    // 3. 4x4 WS2812B-V5 RGB LED Matrix Driver (16 LEDs x 24-bit GRB, safe current)
    // -------------------------------------------------------------------------
    // Map 4-bit PE activity {neg, mag[2:0]} -> 24-bit GRB (max channel <= 40 for safe USB 5V power)
    reg [3:0]  ws_led_idx;
    reg [4:0]  ws_bit_idx;   // 0..23 (MSB first: G[7:0], R[7:0], B[7:0])
    reg [14:0] ws_cyc_cnt;   // 15-bit counter supports > 520 us reset latch @ 63 MHz
    reg        ws_in_reset;
    reg [23:0] ws_shift_reg;

    // Pre-index NEXT LED color so non-blocking shift-reg reload on bit 23 loads PE[ws_led_idx+1] (no off-by-one!)
    wire [3:0] lookup_led_idx = ws_in_reset ? 4'd0 : (ws_led_idx + 4'd1);
    wire [3:0] cur_pe_act     = pe_act_flat[lookup_led_idx * 4 +: 4];
    wire       cur_neg        = cur_pe_act[3];
    wire [2:0] cur_mag        = cur_pe_act[2:0];

    reg [23:0] grb_color;
    always @(*) begin
        if (cur_mag == 3'd0) begin
            // Dim navy grid baseline (G=2, R=1, B=5)
            grb_color = {8'd2, 8'd1, 8'd5};
        end else if (!cur_neg) begin
            // Positive: warm copper -> bright lime at peak (<= 40/255)
            case (cur_mag)
                3'd1: grb_color = {8'd4,  8'd8,  8'd1};
                3'd2: grb_color = {8'd8,  8'd14, 8'd2};
                3'd3: grb_color = {8'd12, 8'd20, 8'd2};
                3'd4: grb_color = {8'd18, 8'd26, 8'd3};
                3'd5: grb_color = {8'd24, 8'd32, 8'd4};
                3'd6: grb_color = {8'd32, 8'd30, 8'd5};
                3'd7: grb_color = {8'd40, 8'd20, 8'd6}; // Peak phosphor lime
                default: grb_color = {8'd2, 8'd1, 8'd5};
            endcase
        end else begin
            // Negative: deep teal -> electric cyan (<= 40/255)
            case (cur_mag)
                3'd1: grb_color = {8'd6,  8'd1,  8'd8};
                3'd2: grb_color = {8'd10, 8'd2,  8'd12};
                3'd3: grb_color = {8'd16, 8'd3,  8'd18};
                3'd4: grb_color = {8'd22, 8'd4,  8'd24};
                3'd5: grb_color = {8'd28, 8'd5,  8'd30};
                3'd6: grb_color = {8'd34, 8'd6,  8'd36};
                3'd7: grb_color = {8'd40, 8'd8,  8'd40}; // Peak cyan
                default: grb_color = {8'd2, 8'd1, 8'd5};
            endcase
        end
    end

    wire [6:0] high_thresh = ws_shift_reg[23] ? WS_T1H[6:0] : WS_T0H[6:0];

    always @(posedge clk) begin
        if (!rst_n) begin
            ws_in_reset  <= 1'b1;
            ws_led_idx   <= 4'd0;
            ws_bit_idx   <= 5'd0;
            ws_cyc_cnt   <= 15'd0;
            ws_shift_reg <= 24'd0;
            led_data_o   <= 1'b0;
        end else if (ws_in_reset) begin
            led_data_o <= 1'b0;
            if (ws_cyc_cnt >= WS_TRESET[14:0] - 15'd1) begin
                ws_in_reset  <= 1'b0;
                ws_cyc_cnt   <= 15'd0;
                ws_led_idx   <= 4'd0;
                ws_bit_idx   <= 5'd0;
                ws_shift_reg <= grb_color; // lookup_led_idx == 4'd0 -> loads PE00
            end else begin
                ws_cyc_cnt <= ws_cyc_cnt + 15'd1;
            end
        end else begin
            led_data_o <= (ws_cyc_cnt < {8'd0, high_thresh});
            if (ws_cyc_cnt >= {8'd0, WS_TBIT[6:0]} - 15'd1) begin
                ws_cyc_cnt <= 15'd0;
                if (ws_bit_idx == 5'd23) begin
                    ws_bit_idx <= 5'd0;
                    if (ws_led_idx == 4'd15) begin
                        ws_in_reset <= 1'b1;
                        ws_led_idx  <= 4'd0;
                    end else begin
                        ws_led_idx   <= ws_led_idx + 4'd1;
                        // lookup_led_idx == ws_led_idx + 1 -> loads exact next PE color cleanly!
                        ws_shift_reg <= grb_color;
                    end
                end else begin
                    ws_bit_idx   <= ws_bit_idx + 5'd1;
                    ws_shift_reg <= {ws_shift_reg[22:0], 1'b0};
                end
            end else begin
                ws_cyc_cnt <= ws_cyc_cnt + 15'd1;
            end
        end
    end

endmodule
