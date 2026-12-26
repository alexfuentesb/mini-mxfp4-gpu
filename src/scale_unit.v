/*
 * Copyright (c) 2026 Alex Fuentes
 * SPDX-License-Identifier: Apache-2.0
 *
 * scale_unit.v — 2-Stage Pipelined OCP E8M0 Block Scaler, RNE Rounder & Saturator
 *
 * Pipeline stages (2 clock cycles from in_valid to registered data_out / sat_out):
 *   Stage 1 (Comb -> Reg): E8M0 exponent sum, NaN/zero detect, sign-magnitude convert,
 *                          clamped barrel shift with guard & sticky extraction.
 *   Stage 2 (Comb -> Reg): Symmetric IEEE-754 Round-to-Nearest-Even (RNE), signed
 *                          saturation (Q12.4 or INT8), little-endian byte selection.
 *
 * Exponent math:
 *   acc_in is signed 16-bit Q2 (LSB = 2^-2).
 *   True value = acc_in * 2^(scale_a + scale_w - 256).
 *   Mode 0 (Q12.4, LSB = 2^-4): shift = scale_a + scale_w - 252
 *   Mode 1 (INT8,  LSB = 2^0 ): shift = scale_a + scale_w - 256
 *   OCP E8M0 NaN: scale_a == 8'hFF || scale_w == 8'hFF -> sentinel 16'h8000 / 8'h80, nan_out = 1
 */

`default_nettype none

module scale_unit (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        clr,
    input  wire        in_valid,
    input  wire [15:0] acc_in,
    input  wire [7:0]  scale_a,
    input  wire [7:0]  scale_w,
    input  wire        out_mode,   // 0: Q12.4 (16-bit little-endian), 1: INT8 (8-bit)
    input  wire        byte_hi,    // 0: low byte [7:0], 1: high byte [15:8] (Mode 0 only)
    output reg  [7:0]  data_out,
    output reg         sat_out,
    output wire        nan_out
);

    // Live OCP E8M0 NaN status
    wire is_nan = (scale_a == 8'hFF) || (scale_w == 8'hFF);
    assign nan_out = is_nan;

    // -------------------------------------------------------------------------
    // Stage 1 (Combinational): Sign-magnitude, exponent sum & clamped barrel shift
    // -------------------------------------------------------------------------
    wire        is_zero = (acc_in == 16'd0);
    wire        neg_c   = acc_in[15];
    wire [15:0] mag_c   = neg_c ? (~acc_in + 16'd1) : acc_in;

    // 10-bit unsigned sum in [0..508]; subtracting 252 or 256 gives signed 10-bit [-256..+256]
    wire [9:0]  scale_sum = {2'b00, scale_a} + {2'b00, scale_w};
    wire [9:0]  bias_sub  = out_mode ? 10'd256 : 10'd252;
    wire [9:0]  shift_s   = scale_sum - bias_sub;
    wire        is_rshift = shift_s[9];
    wire [9:0]  rshift_u  = (~shift_s) + 10'd1;

    // Right-shift path (1 <= rshift <= 16 uses full 32-bit shift; >= 17 underflows to 0)
    wire        rshift_ge17 = (rshift_u >= 10'd17);
    wire [4:0]  rshift_amt  = rshift_ge17 ? 5'd16 : rshift_u[4:0];
    wire [31:0] r_ext       = {mag_c, 16'd0} >> rshift_amt;

    // Left-shift path (0 <= lshift <= 15 uses 31-bit shift; >= 16 overflows if non-zero)
    wire        lshift_ge16 = (shift_s >= 10'd16);
    wire [3:0]  lshift_amt  = lshift_ge16 ? 4'd0 : shift_s[3:0];
    wire [30:0] l_ext       = {15'd0, mag_c} << lshift_amt;
    wire        l_ovf_c     = (!is_zero) && (lshift_ge16 || (l_ext[30:16] != 15'd0));

    reg  [15:0] base_c;
    reg         guard_c;
    reg         sticky_c;
    reg         ovf_c;

    always @(*) begin
        if (is_nan || is_zero) begin
            base_c   = 16'd0;
            guard_c  = 1'b0;
            sticky_c = 1'b0;
            ovf_c    = 1'b0;
        end else if (is_rshift) begin
            ovf_c = 1'b0;
            if (rshift_ge17) begin
                base_c   = 16'd0;
                guard_c  = 1'b0;
                sticky_c = 1'b1;
            end else begin
                base_c   = r_ext[31:16];
                guard_c  = r_ext[15];
                sticky_c = (r_ext[14:0] != 15'd0);
            end
        end else begin
            base_c   = l_ext[15:0];
            guard_c  = 1'b0;
            sticky_c = 1'b0;
            ovf_c    = l_ovf_c;
        end
    end

    // -------------------------------------------------------------------------
    // Stage 1 -> Stage 2 Pipeline Register (for clean 50 MHz timing closure)
    // -------------------------------------------------------------------------
    reg        s1_valid;
    reg        s1_nan;
    reg        s1_zero;
    reg        s1_neg;
    reg        s1_ovf;
    reg [15:0] s1_base;
    reg        s1_guard;
    reg        s1_sticky;
    reg        s1_mode;
    reg        s1_byte_hi;

    always @(posedge clk) begin
        if (!rst_n || clr) begin
            s1_valid   <= 1'b0;
            s1_nan     <= 1'b0;
            s1_zero    <= 1'b1;
            s1_neg     <= 1'b0;
            s1_ovf     <= 1'b0;
            s1_base    <= 16'd0;
            s1_guard   <= 1'b0;
            s1_sticky  <= 1'b0;
            s1_mode    <= 1'b0;
            s1_byte_hi <= 1'b0;
        end else begin
            s1_valid <= in_valid;
            if (in_valid) begin
                s1_nan     <= is_nan;
                s1_zero    <= is_zero;
                s1_neg     <= neg_c;
                s1_ovf     <= ovf_c;
                s1_base    <= base_c;
                s1_guard   <= guard_c;
                s1_sticky  <= sticky_c;
                s1_mode    <= out_mode;
                s1_byte_hi <= byte_hi;
            end
        end
    end

    // -------------------------------------------------------------------------
    // Stage 2 (Combinational -> Output Reg): RNE Round, Saturate & Byte Mux
    // -------------------------------------------------------------------------
    wire        round_up    = s1_guard && (s1_base[0] || s1_sticky);
    wire [16:0] mag_rounded = {1'b0, s1_base} + {16'd0, round_up};

    reg [15:0] q12_4_val;
    reg        sat_q;
    reg [7:0]  i8_val;
    reg        sat_i8;

    always @(*) begin
        // Q12.4 signed 16-bit [-32768, +32767]
        if (s1_nan) begin
            q12_4_val = 16'h8000;
            sat_q     = 1'b0;
        end else if (s1_zero) begin
            q12_4_val = 16'h0000;
            sat_q     = 1'b0;
        end else if (!s1_neg) begin
            if (s1_ovf || (mag_rounded > 17'd32767)) begin
                q12_4_val = 16'h7FFF;
                sat_q     = 1'b1;
            end else begin
                q12_4_val = mag_rounded[15:0];
                sat_q     = 1'b0;
            end
        end else begin
            if (s1_ovf || (mag_rounded > 17'd32768)) begin
                q12_4_val = 16'h8000;
                sat_q     = 1'b1;
            end else begin
                q12_4_val = (~mag_rounded[15:0]) + 16'd1;
                sat_q     = 1'b0;
            end
        end

        // INT8 signed 8-bit [-128, +127]
        if (s1_nan) begin
            i8_val = 8'h80;
            sat_i8 = 1'b0;
        end else if (s1_zero) begin
            i8_val = 8'h00;
            sat_i8 = 1'b0;
        end else if (!s1_neg) begin
            if (s1_ovf || (mag_rounded > 17'd127)) begin
                i8_val = 8'h7F;
                sat_i8 = 1'b1;
            end else begin
                i8_val = mag_rounded[7:0];
                sat_i8 = 1'b0;
            end
        end else begin
            if (s1_ovf || (mag_rounded > 17'd128)) begin
                i8_val = 8'h80;
                sat_i8 = 1'b1;
            end else begin
                i8_val = (~mag_rounded[7:0]) + 8'd1;
                sat_i8 = 1'b0;
            end
        end
    end

    wire [7:0] next_byte = s1_mode ? i8_val : (s1_byte_hi ? q12_4_val[15:8] : q12_4_val[7:0]);
    wire       next_sat  = s1_mode ? sat_i8 : sat_q;

    always @(posedge clk) begin
        if (!rst_n || clr) begin
            data_out <= 8'd0;
            sat_out  <= 1'b0;
        end else if (s1_valid) begin
            data_out <= next_byte;
            sat_out  <= next_sat;
        end
    end

endmodule
