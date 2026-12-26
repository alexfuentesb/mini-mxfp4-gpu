/*
 * Copyright (c) 2026 Alex Fuentes
 * SPDX-License-Identifier: Apache-2.0
 *
 * mxfp4_mac.v — Single OCP MXFP4 (E2M1) Multiply-Accumulate Processing Element
 *
 * Each E2M1 operand [S | E1 E0 | M0] represents an exact multiple of 0.5:
 *   mag[2:0]: 000->0, 001->1, 010->2, 011->3, 100->4, 101->6, 110->8, 111->12
 * Their product is an exact signed multiple of 0.25 (Q2 fixed-point), in [-144, +144].
 * Products accumulate into a saturating 16-bit signed Q2 register ([-32768, +32767]).
 * Activations pass left-to-right (a_in -> a_out) and weights top-to-bottom (b_in -> b_out)
 * on every step_en pulse.
 */

`default_nettype none

module mxfp4_mac (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        clr,
    input  wire        step_en,
    input  wire [3:0]  a_in,
    input  wire [3:0]  b_in,
    output reg  [3:0]  a_out,
    output reg  [3:0]  b_out,
    output reg  [15:0] acc_out
);

    // Decode 3-bit E2M1 magnitude to exact integer in units of 0.5 (range 0..12)
    reg [3:0] a_mag_int;
    reg [3:0] b_mag_int;

    always @(*) begin
        case (a_in[2:0])
            3'b000: a_mag_int = 4'd0;
            3'b001: a_mag_int = 4'd1;
            3'b010: a_mag_int = 4'd2;
            3'b011: a_mag_int = 4'd3;
            3'b100: a_mag_int = 4'd4;
            3'b101: a_mag_int = 4'd6;
            3'b110: a_mag_int = 4'd8;
            3'b111: a_mag_int = 4'd12;
        endcase
    end

    always @(*) begin
        case (b_in[2:0])
            3'b000: b_mag_int = 4'd0;
            3'b001: b_mag_int = 4'd1;
            3'b010: b_mag_int = 4'd2;
            3'b011: b_mag_int = 4'd3;
            3'b100: b_mag_int = 4'd4;
            3'b101: b_mag_int = 4'd6;
            3'b110: b_mag_int = 4'd8;
            3'b111: b_mag_int = 4'd12;
        endcase
    end

    // Exact unsigned product magnitude in Q2 (units of 0.25), range 0..144
    wire [7:0]  prod_mag    = a_mag_int * b_mag_int;
    wire        prod_sign   = a_in[3] ^ b_in[3];
    wire [15:0] prod_pos    = {8'd0, prod_mag};
    wire [15:0] prod_signed = prod_sign ? (~prod_pos + 16'd1) : prod_pos;

    // 17-bit signed sum with symmetric saturation to 16-bit signed [-32768, +32767]
    wire [16:0] sum_ext = {acc_out[15], acc_out} + {prod_signed[15], prod_signed};
    wire        sum_ovf = (sum_ext[16] != sum_ext[15]);
    wire [15:0] acc_next = sum_ovf ? (sum_ext[16] ? 16'h8000 : 16'h7FFF) : sum_ext[15:0];

    always @(posedge clk) begin
        if (!rst_n) begin
            a_out   <= 4'd0;
            b_out   <= 4'd0;
            acc_out <= 16'd0;
        end else if (clr) begin
            a_out   <= 4'd0;
            b_out   <= 4'd0;
            acc_out <= 16'd0;
        end else if (step_en) begin
            a_out   <= a_in;
            b_out   <= b_in;
            acc_out <= acc_next;
        end
    end

endmodule
