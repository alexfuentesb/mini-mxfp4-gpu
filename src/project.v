/*
 * Copyright (c) 2026 Alex Fuentes
 * SPDX-License-Identifier: Apache-2.0
 *
 * project.v — Tiny Tapeout Top-Level Wrapper: MXFP4 Systolic Tensor Core
 */

`default_nettype none

module tt_um_alexfuentesb_mxfp4_gpu (
    input  wire [7:0] ui_in,    // Dedicated inputs: data / operands / scale / read selector
    output wire [7:0] uo_out,   // Dedicated outputs: 8-bit scaled result byte
    input  wire [7:0] uio_in,   // IOs: Input path ([2:0]=cmd, [3]=out_mode)
    output wire [7:0] uio_out,  // IOs: Output path ([4]=busy, [5]=valid, [6]=sat, [7]=nan)
    output wire [7:0] uio_oe,   // IOs: Enable path (constant 8'b1111_0000)
    input  wire       ena,      // always 1 when the design is powered
    input  wire       clk,      // clock (target 50 MHz)
    input  wire       rst_n     // reset_n - active low synchronous reset
);

    wire busy_w;
    wire valid_w;
    wire sat_w;
    wire nan_w;

    stream_ctrl u_ctrl (
        .clk      (clk),
        .rst_n    (rst_n),
        .data_in  (ui_in),
        .cmd_in   (uio_in[2:0]),
        .out_mode (uio_in[3]),
        .data_out (uo_out),
        .busy_out (busy_w),
        .valid_out(valid_w),
        .sat_out  (sat_w),
        .nan_out  (nan_w)
    );

    // Fixed pin directions: uio[7:4] = status outputs, uio[3:0] = control inputs
    assign uio_oe  = 8'b1111_0000;
    assign uio_out = {nan_w, sat_w, valid_w, busy_w, 4'b0000};

    // Explicitly consume unused inputs to satisfy strict linting
    wire _unused = &{ena, uio_in[7:4], 1'b0};

endmodule
