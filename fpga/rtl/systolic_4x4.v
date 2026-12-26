/*
 * systolic_4x4.v — 4x4 Output-Stationary OCP MXFP4 Systolic Array (16 PEs)
 *
 * Directly reuses our Tiny Tapeout verified src/mxfp4_mac.v processing element!
 * Features:
 *   - Built-in hardware skew registers (Row r delayed r cycles; Col c delayed c cycles)
 *   - Exact 16-bit signed Q2 accumulation per PE ([-32768, +32767] in 0.25 units)
 *   - Hardware per-column Bias Add (saturating signed 16-bit Q2) + optional ReLU
 *   - Live 16 x 4-bit PE activity telemetry (bit 3 = negative sign, [2:0] = intensity)
 *     for driving both the HDMI 4x4 PE HUD and the physical 4x4 WS2812B LED matrix.
 *
 * Flush latency: 6 FLUSH cycles after the final K step (total K + 6 steps).
 */

`default_nettype none

module systolic_4x4 (
    input  wire         clk,
    input  wire         rst_n,
    input  wire         clr,
    input  wire         step_en,
    input  wire [15:0]  a_in_flat,     // {a3, a2, a1, a0} (4 x 4-bit E2M1)
    input  wire [15:0]  w_in_flat,     // {w3, w2, w1, w0} (4 x 4-bit E2M1)
    input  wire         bias_en,
    input  wire         relu_en,
    input  wire [63:0]  bias_col_flat, // {bias3, bias2, bias1, bias0} (4 x signed 16-bit Q2)
    output wire [255:0] acc_flat,      // 16 x 16-bit raw Q2 accumulators (row-major PE00..PE33)
    output wire [255:0] post_flat,     // 16 x 16-bit post-bias/ReLU Q2 outputs
    output wire [63:0]  pe_act_flat    // 16 x 4-bit live PE visual activity levels
);

    // Unpack 4 activation rows and 4 weight columns
    wire [3:0] a_raw [0:3];
    wire [3:0] w_raw [0:3];
    assign a_raw[0] = a_in_flat[3:0];
    assign a_raw[1] = a_in_flat[7:4];
    assign a_raw[2] = a_in_flat[11:8];
    assign a_raw[3] = a_in_flat[15:12];

    assign w_raw[0] = w_in_flat[3:0];
    assign w_raw[1] = w_in_flat[7:4];
    assign w_raw[2] = w_in_flat[11:8];
    assign w_raw[3] = w_in_flat[15:12];

    // Built-in diagonal skew shift registers:
    //   Row 0: 0 cycles | Row 1: 1 cycle | Row 2: 2 cycles | Row 3: 3 cycles
    //   Col 0: 0 cycles | Col 1: 1 cycle | Col 2: 2 cycles | Col 3: 3 cycles
    reg [3:0] a1_d1;
    reg [3:0] a2_d1, a2_d2;
    reg [3:0] a3_d1, a3_d2, a3_d3;

    reg [3:0] w1_d1;
    reg [3:0] w2_d1, w2_d2;
    reg [3:0] w3_d1, w3_d2, w3_d3;

    always @(posedge clk) begin
        if (!rst_n || clr) begin
            a1_d1 <= 4'd0;
            a2_d1 <= 4'd0; a2_d2 <= 4'd0;
            a3_d1 <= 4'd0; a3_d2 <= 4'd0; a3_d3 <= 4'd0;
            w1_d1 <= 4'd0;
            w2_d1 <= 4'd0; w2_d2 <= 4'd0;
            w3_d1 <= 4'd0; w3_d2 <= 4'd0; w3_d3 <= 4'd0;
        end else if (step_en) begin
            a1_d1 <= a_raw[1];
            a2_d1 <= a_raw[2]; a2_d2 <= a2_d1;
            a3_d1 <= a_raw[3]; a3_d2 <= a3_d1; a3_d3 <= a3_d2;
            w1_d1 <= w_raw[1];
            w2_d1 <= w_raw[2]; w2_d2 <= w2_d1;
            w3_d1 <= w_raw[3]; w3_d2 <= w3_d1; w3_d3 <= w3_d2;
        end
    end

    // Mesh interconnects: a_bus[r][c] enters PE[r][c] from West (c=0..4)
    //                     w_bus[r][c] enters PE[r][c] from North (r=0..4)
    wire [3:0] a_bus [0:3][0:4];
    wire [3:0] w_bus [0:4][0:3];

    assign a_bus[0][0] = a_raw[0];
    assign a_bus[1][0] = a1_d1;
    assign a_bus[2][0] = a2_d2;
    assign a_bus[3][0] = a3_d3;

    assign w_bus[0][0] = w_raw[0];
    assign w_bus[0][1] = w1_d1;
    assign w_bus[0][2] = w2_d2;
    assign w_bus[0][3] = w3_d3;

    wire [15:0] bias_col [0:3];
    assign bias_col[0] = bias_col_flat[15:0];
    assign bias_col[1] = bias_col_flat[31:16];
    assign bias_col[2] = bias_col_flat[47:32];
    assign bias_col[3] = bias_col_flat[63:48];

    // Instantiate 4x4 grid of verified src/mxfp4_mac.v processing elements
    genvar r, c;
    generate
        for (r = 0; r < 4; r = r + 1) begin : gen_row
            for (c = 0; c < 4; c = c + 1) begin : gen_col
                localparam IDX = r * 4 + c;

                wire [15:0] pe_acc;

                mxfp4_mac u_pe (
                    .clk    (clk),
                    .rst_n  (rst_n),
                    .clr    (clr),
                    .step_en(step_en),
                    .a_in   (a_bus[r][c]),
                    .b_in   (w_bus[r][c]),
                    .a_out  (a_bus[r][c + 1]),
                    .b_out  (w_bus[r + 1][c]),
                    .acc_out(pe_acc)
                );

                assign acc_flat[IDX*16 +: 16] = pe_acc;

                // Optional saturating per-column signed Q2 bias add + hardware ReLU
                wire [15:0] col_b    = bias_en ? bias_col[c] : 16'd0;
                wire [16:0] b_sum    = {pe_acc[15], pe_acc} + {col_b[15], col_b};
                wire        b_ovf    = (b_sum[16] != b_sum[15]);
                wire [15:0] b_sat    = b_ovf ? (b_sum[16] ? 16'h8000 : 16'h7FFF) : b_sum[15:0];
                wire [15:0] pe_post  = (relu_en && b_sat[15]) ? 16'd0 : b_sat;

                assign post_flat[IDX*16 +: 16] = pe_post;

                // Live visual activity: zero-ALU log2 magnitude detector + live MAC pulse
                wire        pe_neg        = pe_acc[15];
                wire [14:0] pe_abs_approx = pe_neg ? ~pe_acc[14:0] : pe_acc[14:0];
                wire        live_hit      = (a_bus[r][c][2:0] != 3'd0) && (w_bus[r][c][2:0] != 3'd0);
                reg  [2:0]  mag_lvl;
                always @(*) begin
                    if (|pe_abs_approx[14:7])      mag_lvl = 3'd7;
                    else if (pe_abs_approx[6])     mag_lvl = 3'd6;
                    else if (pe_abs_approx[5])     mag_lvl = 3'd5;
                    else if (pe_abs_approx[4])     mag_lvl = 3'd4;
                    else if (pe_abs_approx[3])     mag_lvl = 3'd3;
                    else if (|pe_abs_approx[2:1])  mag_lvl = 3'd2;
                    else if (live_hit)             mag_lvl = 3'd3;
                    else                           mag_lvl = 3'd0;
                end
                // Boost slightly when actively executing a non-zero MAC pulse
                wire [2:0] act_mag = (live_hit && mag_lvl < 3'd7) ? (mag_lvl + 3'd1) : mag_lvl;
                assign pe_act_flat[IDX*4 +: 4] = {pe_neg, act_mag};
            end
        end
    endgenerate

    wire _unused = &{
        a_bus[0][4], a_bus[1][4], a_bus[2][4], a_bus[3][4],
        w_bus[4][0], w_bus[4][1], w_bus[4][2], w_bus[4][3],
        1'b0
    };

endmodule
