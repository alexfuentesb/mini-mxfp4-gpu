/*
 * bram_sdp.v — Synthesizable Dual-Clock Simple Dual-Port Block RAM
 * Infers native Gowin SDPB 18Kb BSRAM blocks in Yosys synth_gowin while
 * simulating identically in Icarus Verilog.
 */

`default_nettype none

module bram_sdp #(
    parameter ADDR_W = 12,
    parameter DATA_W = 8
) (
    input  wire              wr_clk,
    input  wire              wr_en,
    input  wire [ADDR_W-1:0] wr_addr,
    input  wire [DATA_W-1:0] wr_data,
    input  wire              rd_clk,
    input  wire [ADDR_W-1:0] rd_addr,
    output reg  [DATA_W-1:0] rd_data
);

    reg [DATA_W-1:0] mem [0:(1 << ADDR_W)-1];

    always @(posedge wr_clk) begin
        if (wr_en) begin
            mem[wr_addr] <= wr_data;
        end
    end

    always @(posedge rd_clk) begin
        rd_data <= mem[rd_addr];
    end

endmodule
