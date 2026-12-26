/*
 * Copyright (c) 2026 Alex Fuentes
 * SPDX-License-Identifier: Apache-2.0
 *
 * stream_ctrl.v — Tiny Tapeout 8-Bit Command & Streaming Controller
 *
 * Maps Tiny Tapeout's 8-bit pin interface onto the MXFP4 systolic array and
 * shared 2-stage pipelined E8M0 scale unit.
 *
 * Commands (cmd_in = uio_in[2:0]):
 *   3'b000 NOP          : Hold state (stall-safe)
 *   3'b001 CLEAR        : Reset accumulators, skew/pipeline regs, flags (keeps scales)
 *   3'b010 LOAD_SCALE_A : scale_a <= data_in
 *   3'b011 LOAD_SCALE_W : scale_w <= data_in
 *   3'b100 LOAD_A       : a_stage <= data_in ({a1, a0})
 *   3'b101 STEP_W       : Advance systolic array with staged A and incoming W ({w1, w0})
 *   3'b110 FLUSH        : Advance systolic array with zeros (2 cycles drain 2x2 mesh)
 *   3'b111 READ_OUT     : Pipeline scaled output byte (pe_idx=data_in[2:1], byte_hi=data_in[0])
 */

`default_nettype none

module stream_ctrl (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [7:0]  data_in,
    input  wire [2:0]  cmd_in,
    input  wire        out_mode,
    output wire [7:0]  data_out,
    output wire        busy_out,
    output wire        valid_out,
    output wire        sat_out,
    output wire        nan_out
);

    localparam [2:0] CMD_NOP          = 3'b000;
    localparam [2:0] CMD_CLEAR        = 3'b001;
    localparam [2:0] CMD_LOAD_SCALE_A = 3'b010;
    localparam [2:0] CMD_LOAD_SCALE_W = 3'b011;
    localparam [2:0] CMD_LOAD_A       = 3'b100;
    localparam [2:0] CMD_STEP_W       = 3'b101;
    localparam [2:0] CMD_FLUSH        = 3'b110;
    localparam [2:0] CMD_READ_OUT     = 3'b111;

    reg [7:0] scale_a_reg;
    reg [7:0] scale_w_reg;
    reg [7:0] a_stage_reg;
    reg [1:0] flush_rem;
    reg       has_stepped;
    reg       result_valid;

    wire is_clear   = (cmd_in == CMD_CLEAR);
    wire is_step_w  = (cmd_in == CMD_STEP_W);
    wire is_flush   = (cmd_in == CMD_FLUSH);
    wire is_read    = (cmd_in == CMD_READ_OUT);

    wire array_step = is_step_w || is_flush;

    // Inject staged activations & incoming weights on STEP_W, or zeros on FLUSH
    wire [3:0] a0_feed = is_step_w ? a_stage_reg[3:0] : 4'd0;
    wire [3:0] a1_feed = is_step_w ? a_stage_reg[7:4] : 4'd0;
    wire [3:0] w0_feed = is_step_w ? data_in[3:0]     : 4'd0;
    wire [3:0] w1_feed = is_step_w ? data_in[7:4]     : 4'd0;

    wire [15:0] acc00;
    wire [15:0] acc01;
    wire [15:0] acc10;
    wire [15:0] acc11;

    systolic_array u_array (
        .clk    (clk),
        .rst_n  (rst_n),
        .clr    (is_clear),
        .step_en(array_step),
        .a0_in  (a0_feed),
        .a1_in  (a1_feed),
        .w0_in  (w0_feed),
        .w1_in  (w1_feed),
        .acc00  (acc00),
        .acc01  (acc01),
        .acc10  (acc10),
        .acc11  (acc11)
    );

    // Row-major PE selection for READ_OUT: 00=C[0,0], 01=C[0,1], 10=C[1,0], 11=C[1,1]
    reg [15:0] selected_acc;
    always @(*) begin
        case (data_in[2:1])
            2'b00: selected_acc = acc00;
            2'b01: selected_acc = acc01;
            2'b10: selected_acc = acc10;
            2'b11: selected_acc = acc11;
        endcase
    end

    scale_unit u_scale (
        .clk     (clk),
        .rst_n   (rst_n),
        .clr     (is_clear),
        .in_valid(is_read),
        .acc_in  (selected_acc),
        .scale_a (scale_a_reg),
        .scale_w (scale_w_reg),
        .out_mode(out_mode),
        .byte_hi (data_in[0]),
        .data_out(data_out),
        .sat_out (sat_out),
        .nan_out (nan_out)
    );

    // Control registers
    always @(posedge clk) begin
        if (!rst_n) begin
            scale_a_reg  <= 8'h7F; // E8M0 2^0 = 1.0
            scale_w_reg  <= 8'h7F; // E8M0 2^0 = 1.0
            a_stage_reg  <= 8'd0;
            flush_rem    <= 2'd0;
            has_stepped  <= 1'b0;
            result_valid <= 1'b0;
        end else begin
            case (cmd_in)
                CMD_CLEAR: begin
                    a_stage_reg  <= 8'd0;
                    flush_rem    <= 2'd0;
                    has_stepped  <= 1'b0;
                    result_valid <= 1'b0;
                end

                CMD_LOAD_SCALE_A: begin
                    scale_a_reg <= data_in;
                end

                CMD_LOAD_SCALE_W: begin
                    scale_w_reg <= data_in;
                end

                CMD_LOAD_A: begin
                    a_stage_reg <= data_in;
                end

                CMD_STEP_W: begin
                    flush_rem    <= 2'd2;
                    has_stepped  <= 1'b1;
                    result_valid <= 1'b0;
                end

                CMD_FLUSH: begin
                    if (flush_rem == 2'd2) begin
                        flush_rem <= 2'd1;
                    end else if (flush_rem == 2'd1) begin
                        flush_rem    <= 2'd0;
                        result_valid <= has_stepped;
                    end
                end

                CMD_NOP,
                CMD_READ_OUT: begin
                    // Hold control state
                end
            endcase
        end
    end

    assign busy_out  = (flush_rem != 2'd0);
    assign valid_out = result_valid;

endmodule
