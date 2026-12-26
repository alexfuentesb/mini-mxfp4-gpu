/*
 * Copyright (c) 2026 Alex Fuentes
 * SPDX-License-Identifier: Apache-2.0
 *
 * systolic_array.v — 2x2 Output-Stationary MXFP4 Systolic Array with Built-In Skew
 *
 * Accepts un-skewed activation column {a1_in, a0_in} and weight row {w1_in, w0_in}.
 * Internal 1-cycle skew registers on Row 1 (a1_skew) and Column 1 (w1_skew) create
 * the diagonal systolic wavefront automatically across the 2x2 PE mesh:
 *
 *          w0_in            w1_in -> [w1_skew]
 *            |                       |
 *   a0_in -> PE[0,0] --a00--> PE[0,1]
 *              |                |
 *             w00              w01
 *              v                v
 *   a1_in -> [a1_skew] -> PE[1,0] --a10--> PE[1,1]
 */

`default_nettype none

module systolic_array (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        clr,
    input  wire        step_en,
    input  wire [3:0]  a0_in,
    input  wire [3:0]  a1_in,
    input  wire [3:0]  w0_in,
    input  wire [3:0]  w1_in,
    output wire [15:0] acc00,
    output wire [15:0] acc01,
    output wire [15:0] acc10,
    output wire [15:0] acc11
);

    // 1-cycle hardware skew registers for Row 1 and Column 1
    reg [3:0] a1_skew;
    reg [3:0] w1_skew;

    always @(posedge clk) begin
        if (!rst_n) begin
            a1_skew <= 4'd0;
            w1_skew <= 4'd0;
        end else if (clr) begin
            a1_skew <= 4'd0;
            w1_skew <= 4'd0;
        end else if (step_en) begin
            a1_skew <= a1_in;
            w1_skew <= w1_in;
        end
    end

    // Inter-PE systolic interconnect wires
    wire [3:0] a_00_to_01;
    wire [3:0] w_00_to_10;
    wire [3:0] a_01_unused;
    wire [3:0] w_01_to_11;
    wire [3:0] a_10_to_11;
    wire [3:0] w_10_unused;
    wire [3:0] a_11_unused;
    wire [3:0] w_11_unused;

    mxfp4_mac u_pe00 (
        .clk    (clk),
        .rst_n  (rst_n),
        .clr    (clr),
        .step_en(step_en),
        .a_in   (a0_in),
        .b_in   (w0_in),
        .a_out  (a_00_to_01),
        .b_out  (w_00_to_10),
        .acc_out(acc00)
    );

    mxfp4_mac u_pe01 (
        .clk    (clk),
        .rst_n  (rst_n),
        .clr    (clr),
        .step_en(step_en),
        .a_in   (a_00_to_01),
        .b_in   (w1_skew),
        .a_out  (a_01_unused),
        .b_out  (w_01_to_11),
        .acc_out(acc01)
    );

    mxfp4_mac u_pe10 (
        .clk    (clk),
        .rst_n  (rst_n),
        .clr    (clr),
        .step_en(step_en),
        .a_in   (a1_skew),
        .b_in   (w_00_to_10),
        .a_out  (a_10_to_11),
        .b_out  (w_10_unused),
        .acc_out(acc10)
    );

    mxfp4_mac u_pe11 (
        .clk    (clk),
        .rst_n  (rst_n),
        .clr    (clr),
        .step_en(step_en),
        .a_in   (a_10_to_11),
        .b_in   (w_01_to_11),
        .a_out  (a_11_unused),
        .b_out  (w_11_unused),
        .acc_out(acc11)
    );

    wire _unused = &{a_01_unused, w_10_unused, a_11_unused, w_11_unused, 1'b0};

endmodule
