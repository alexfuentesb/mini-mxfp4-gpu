/*
 * uart_bridge.v — USB-C BL616 UART 8N1 Frame & Command Bridge
 *
 * Binary framing protocol (resync-safe):
 *   Header: 0xA5, 0x5A, <opcode>
 *     0x01 <cfg_byte>  : [2:0]=mode, [3]=step_mode, [4]=relu_en, [7:5]=unused (or next byte digit)
 *                        Note: 2-byte payload for 0x01 -> <cfg0>, <digit_sel>
 *     0x02 <4096 B>    : Stream live 64x64 8-bit grayscale frame directly into Input BSRAM
 *     0x03             : Single-step systolic pulse
 *     0x04             : Restore built-in geometric test scene
 *     0x05 <64 B>      : Stream live 8x8 grayscale digit into MLP input buffer
 *
 * Replies with 0xAC (ACK) on uart_tx_o upon completing each command or frame.
 */

`default_nettype none

module uart_bridge #(
    parameter integer BAUD_DIV       = 16'd547,     // 63.0 MHz / 115200 = 546.875 (0.023% error)
    parameter integer RX_TIMEOUT_CYC = 24'd6300000  // ~100 ms inter-byte watchdog (resyncs on dropped bytes)
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        uart_rx_i,
    output reg         uart_tx_o,
    // Control outputs
    output reg         mode_we_o,
    output reg  [2:0]  mode_val_o,
    output reg         step_mode_val_o,
    output reg         relu_val_o,
    output reg  [3:0]  digit_val_o,
    output reg         step_pulse_o,
    output reg         restore_img_o,
    // Live 64x64 Input BSRAM write port
    output reg         fb_wr_en_o,
    output reg  [11:0] fb_wr_addr_o,
    output reg  [7:0]  fb_wr_data_o,
    // Live 8x8 MLP digit buffer write port
    output reg         dig_wr_en_o,
    output reg  [5:0]  dig_wr_addr_o,
    output reg  [3:0]  dig_wr_e2m1_o,
    // Telemetry
    output reg         rx_seen_o
);

    // -------------------------------------------------------------------------
    // 1. 8N1 UART Receiver (2-FF sync + center-bit sampling)
    // -------------------------------------------------------------------------
    reg [1:0] rx_sync;
    always @(posedge clk) begin
        if (!rst_n) rx_sync <= 2'b11;
        else        rx_sync <= {rx_sync[0], uart_rx_i};
    end

    localparam [1:0] RX_IDLE  = 2'd0;
    localparam [1:0] RX_START = 2'd1;
    localparam [1:0] RX_DATA  = 2'd2;
    localparam [1:0] RX_STOP  = 2'd3;

    reg [1:0]  rx_state;
    reg [15:0] rx_cnt;
    reg [2:0]  rx_bit;
    reg [7:0]  rx_shift;
    reg        rx_valid;
    reg [7:0]  rx_byte;

    wire [15:0] half_baud = BAUD_DIV[15:0] >> 1;

    always @(posedge clk) begin
        if (!rst_n) begin
            rx_state <= RX_IDLE;
            rx_cnt   <= 16'd0;
            rx_bit   <= 3'd0;
            rx_shift <= 8'd0;
            rx_valid <= 1'b0;
            rx_byte  <= 8'd0;
        end else begin
            rx_valid <= 1'b0;
            case (rx_state)
                RX_IDLE: begin
                    if (rx_sync[1] == 1'b0) begin
                        rx_state <= RX_START;
                        rx_cnt   <= half_baud;
                    end
                end
                RX_START: begin
                    if (rx_cnt == 16'd0) begin
                        if (rx_sync[1] == 1'b0) begin
                            rx_state <= RX_DATA;
                            rx_cnt   <= BAUD_DIV[15:0] - 16'd1;
                            rx_bit   <= 3'd0;
                        end else begin
                            rx_state <= RX_IDLE;
                        end
                    end else begin
                        rx_cnt <= rx_cnt - 16'd1;
                    end
                end
                RX_DATA: begin
                    if (rx_cnt == 16'd0) begin
                        rx_shift <= {rx_sync[1], rx_shift[7:1]};
                        rx_cnt   <= BAUD_DIV[15:0] - 16'd1;
                        if (rx_bit == 3'd7) begin
                            rx_state <= RX_STOP;
                        end else begin
                            rx_bit <= rx_bit + 3'd1;
                        end
                    end else begin
                        rx_cnt <= rx_cnt - 16'd1;
                    end
                end
                RX_STOP: begin
                    if (rx_cnt == 16'd0) begin
                        if (rx_sync[1] == 1'b1) begin
                            rx_byte  <= rx_shift;
                            rx_valid <= 1'b1;
                        end
                        rx_state <= RX_IDLE;
                    end else begin
                        rx_cnt <= rx_cnt - 16'd1;
                    end
                end
            endcase
        end
    end

    // -------------------------------------------------------------------------
    // 2. 8N1 UART ACK Transmitter (sends 0xAC after valid packets)
    // -------------------------------------------------------------------------
    reg        tx_start;
    reg        tx_busy;
    reg [15:0] tx_cnt;
    reg [3:0]  tx_idx;
    reg [9:0]  tx_frame;

    always @(posedge clk) begin
        if (!rst_n) begin
            uart_tx_o <= 1'b1;
            tx_busy   <= 1'b0;
            tx_cnt    <= 16'd0;
            tx_idx    <= 4'd0;
            tx_frame  <= 10'h3FF;
        end else if (!tx_busy) begin
            uart_tx_o <= 1'b1;
            if (tx_start) begin
                tx_busy  <= 1'b1;
                tx_frame <= {1'b1, 8'hAC, 1'b0}; // Stop=1, 0xAC, Start=0
                tx_idx   <= 4'd0;
                tx_cnt   <= BAUD_DIV[15:0] - 16'd1;
                uart_tx_o <= 1'b0;
            end
        end else begin
            if (tx_cnt == 16'd0) begin
                tx_cnt <= BAUD_DIV[15:0] - 16'd1;
                if (tx_idx == 4'd9) begin
                    tx_busy   <= 1'b0;
                    uart_tx_o <= 1'b1;
                end else begin
                    tx_idx    <= tx_idx + 4'd1;
                    uart_tx_o <= tx_frame[tx_idx + 4'd1];
                end
            end else begin
                tx_cnt <= tx_cnt - 16'd1;
            end
        end
    end

    // Quantize 8-bit grayscale digit byte [0..255] -> 4-bit positive E2M1 [0..4.0]
    reg [3:0] rx_e2m1;
    always @(*) begin
        if (rx_byte < 8'd16)       rx_e2m1 = 4'd0; // 0.0
        else if (rx_byte < 8'd48)  rx_e2m1 = 4'd1; // 0.5
        else if (rx_byte < 8'd80)  rx_e2m1 = 4'd2; // 1.0
        else if (rx_byte < 8'd112) rx_e2m1 = 4'd3; // 1.5
        else if (rx_byte < 8'd160) rx_e2m1 = 4'd4; // 2.0
        else if (rx_byte < 8'd224) rx_e2m1 = 4'd5; // 3.0
        else                       rx_e2m1 = 4'd6; // 4.0
    end

    // -------------------------------------------------------------------------
    // 3. Packet Parser FSM
    // -------------------------------------------------------------------------
    localparam [2:0] P_SYNC0   = 3'd0;
    localparam [2:0] P_SYNC1   = 3'd1;
    localparam [2:0] P_OPCODE  = 3'd2;
    localparam [2:0] P_CFG0    = 3'd3;
    localparam [2:0] P_CFG1    = 3'd4;
    localparam [2:0] P_FRAME   = 3'd5;
    localparam [2:0] P_DIGIT   = 3'd6;

    reg [2:0]  p_state;
    reg [11:0] p_idx;
    reg [7:0]  cfg0_hold;
    reg [23:0] wd_cnt;

    always @(posedge clk) begin
        if (!rst_n) begin
            p_state         <= P_SYNC0;
            p_idx           <= 12'd0;
            cfg0_hold       <= 8'd0;
            wd_cnt          <= 24'd0;
            mode_we_o       <= 1'b0;
            mode_val_o      <= 3'd0;
            step_mode_val_o <= 1'b0;
            relu_val_o      <= 1'b1;
            digit_val_o     <= 4'd0;
            step_pulse_o    <= 1'b0;
            restore_img_o   <= 1'b0;
            fb_wr_en_o      <= 1'b0;
            fb_wr_addr_o    <= 12'd0;
            fb_wr_data_o    <= 8'd0;
            dig_wr_en_o     <= 1'b0;
            dig_wr_addr_o   <= 6'd0;
            dig_wr_e2m1_o   <= 4'd0;
            tx_start        <= 1'b0;
            rx_seen_o       <= 1'b0;
        end else begin
            mode_we_o     <= 1'b0;
            step_pulse_o  <= 1'b0;
            restore_img_o <= 1'b0;
            fb_wr_en_o    <= 1'b0;
            dig_wr_en_o   <= 1'b0;
            tx_start      <= 1'b0;

            if (rx_valid) begin
                rx_seen_o <= 1'b1;
                wd_cnt    <= 24'd0;
                case (p_state)
                    P_SYNC0: begin
                        if (rx_byte == 8'hA5) p_state <= P_SYNC1;
                    end
                    P_SYNC1: begin
                        if (rx_byte == 8'h5A)      p_state <= P_OPCODE;
                        else if (rx_byte == 8'hA5) p_state <= P_SYNC1;
                        else                       p_state <= P_SYNC0;
                    end
                    P_OPCODE: begin
                        case (rx_byte)
                            8'h01: p_state <= P_CFG0;
                            8'h02: begin
                                p_state <= P_FRAME;
                                p_idx   <= 12'd0;
                            end
                            8'h03: begin
                                step_pulse_o <= 1'b1;
                                tx_start     <= 1'b1;
                                p_state      <= P_SYNC0;
                            end
                            8'h04: begin
                                restore_img_o <= 1'b1;
                                tx_start      <= 1'b1;
                                p_state       <= P_SYNC0;
                            end
                            8'h05: begin
                                p_state <= P_DIGIT;
                                p_idx   <= 12'd0;
                            end
                            default: p_state <= P_SYNC0;
                        endcase
                    end
                    P_CFG0: begin
                        cfg0_hold <= rx_byte;
                        p_state   <= P_CFG1;
                    end
                    P_CFG1: begin
                        mode_we_o       <= 1'b1;
                        mode_val_o      <= cfg0_hold[2:0];
                        step_mode_val_o <= cfg0_hold[3];
                        relu_val_o      <= cfg0_hold[4];
                        digit_val_o     <= rx_byte[3:0];
                        tx_start        <= 1'b1;
                        p_state         <= P_SYNC0;
                    end
                    P_FRAME: begin
                        fb_wr_en_o   <= 1'b1;
                        fb_wr_addr_o <= p_idx;
                        fb_wr_data_o <= rx_byte;
                        if (p_idx == 12'd4095) begin
                            tx_start <= 1'b1;
                            p_state  <= P_SYNC0;
                        end else begin
                            p_idx <= p_idx + 12'd1;
                        end
                    end
                    P_DIGIT: begin
                        dig_wr_en_o   <= 1'b1;
                        dig_wr_addr_o <= p_idx[5:0];
                        dig_wr_e2m1_o <= rx_e2m1;
                        if (p_idx[5:0] == 6'd63) begin
                            tx_start <= 1'b1;
                            p_state  <= P_SYNC0;
                        end else begin
                            p_idx <= p_idx + 12'd1;
                        end
                    end
                    default: p_state <= P_SYNC0;
                endcase
            end else if (p_state != P_SYNC0) begin
                // Inter-byte watchdog: recover cleanly to P_SYNC0 if host drops a byte mid-packet
                if (wd_cnt >= RX_TIMEOUT_CYC[23:0] - 24'd1) begin
                    p_state <= P_SYNC0;
                    p_idx   <= 12'd0;
                    wd_cnt  <= 24'd0;
                end else begin
                    wd_cnt <= wd_cnt + 24'd1;
                end
            end else begin
                wd_cnt <= 24'd0;
            end
        end
    end

endmodule
