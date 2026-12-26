/*
 * font_rom_8x8.v — Compact 8x8 Monochrome Bitmap Font ROM (ASCII 32..95)
 * Synthesizes cleanly to minimal LUTs / 1 BSRAM on Gowin GW2AR-18C.
 * Returns 8-bit row slice (MSB = leftmost pixel x=0, LSB = rightmost pixel x=7).
 */

`default_nettype none

module font_rom_8x8 (
    input  wire [6:0] char_code,
    input  wire [2:0] row_idx,
    output reg  [7:0] row_bits
);

    // Normalize lowercase a-z to uppercase A-Z
    wire [6:0] ch = (char_code >= 7'd97 && char_code <= 7'd122) ? (char_code - 7'd32) : char_code;

    always @(*) begin
        row_bits = 8'h00;
        case (ch)
            // Space
            7'd32: row_bits = 8'h00;
            // '%'
            7'd37: case (row_idx)
                3'd0: row_bits = 8'h62; 3'd1: row_bits = 8'h64; 3'd2: row_bits = 8'h08; 3'd3: row_bits = 8'h10;
                3'd4: row_bits = 8'h26; 3'd5: row_bits = 8'h46; default: row_bits = 8'h00;
            endcase
            // '('
            7'd40: case (row_idx)
                3'd0: row_bits = 8'h18; 3'd1: row_bits = 8'h30; 3'd2: row_bits = 8'h60; 3'd3: row_bits = 8'h60;
                3'd4: row_bits = 8'h60; 3'd5: row_bits = 8'h30; 3'd6: row_bits = 8'h18; default: row_bits = 8'h00;
            endcase
            // ')'
            7'd41: case (row_idx)
                3'd0: row_bits = 8'h30; 3'd1: row_bits = 8'h18; 3'd2: row_bits = 8'h0C; 3'd3: row_bits = 8'h0C;
                3'd4: row_bits = 8'h0C; 3'd5: row_bits = 8'h18; 3'd6: row_bits = 8'h30; default: row_bits = 8'h00;
            endcase
            // '+'
            7'd43: case (row_idx)
                3'd1: row_bits = 8'h18; 3'd2: row_bits = 8'h18; 3'd3: row_bits = 8'h7E;
                3'd4: row_bits = 8'h18; 3'd5: row_bits = 8'h18; default: row_bits = 8'h00;
            endcase
            // '-'
            7'd45: case (row_idx)
                3'd3: row_bits = 8'h7E; default: row_bits = 8'h00;
            endcase
            // '.'
            7'd46: case (row_idx)
                3'd5: row_bits = 8'h18; 3'd6: row_bits = 8'h18; default: row_bits = 8'h00;
            endcase
            // '/'
            7'd47: case (row_idx)
                3'd0: row_bits = 8'h02; 3'd1: row_bits = 8'h04; 3'd2: row_bits = 8'h08; 3'd3: row_bits = 8'h10;
                3'd4: row_bits = 8'h20; 3'd5: row_bits = 8'h40; default: row_bits = 8'h00;
            endcase
            // '0'..'9'
            7'd48: case (row_idx)
                3'd0: row_bits = 8'h3C; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h6E; 3'd3: row_bits = 8'h76;
                3'd4: row_bits = 8'h66; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h3C; default: row_bits = 8'h00;
            endcase
            7'd49: case (row_idx)
                3'd0: row_bits = 8'h18; 3'd1: row_bits = 8'h38; 3'd2: row_bits = 8'h18; 3'd3: row_bits = 8'h18;
                3'd4: row_bits = 8'h18; 3'd5: row_bits = 8'h18; 3'd6: row_bits = 8'h7E; default: row_bits = 8'h00;
            endcase
            7'd50: case (row_idx)
                3'd0: row_bits = 8'h3C; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h06; 3'd3: row_bits = 8'h1C;
                3'd4: row_bits = 8'h30; 3'd5: row_bits = 8'h60; 3'd6: row_bits = 8'h7E; default: row_bits = 8'h00;
            endcase
            7'd51: case (row_idx)
                3'd0: row_bits = 8'h3C; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h06; 3'd3: row_bits = 8'h1C;
                3'd4: row_bits = 8'h06; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h3C; default: row_bits = 8'h00;
            endcase
            7'd52: case (row_idx)
                3'd0: row_bits = 8'h0C; 3'd1: row_bits = 8'h1C; 3'd2: row_bits = 8'h3C; 3'd3: row_bits = 8'h6C;
                3'd4: row_bits = 8'h7E; 3'd5: row_bits = 8'h0C; 3'd6: row_bits = 8'h0C; default: row_bits = 8'h00;
            endcase
            7'd53: case (row_idx)
                3'd0: row_bits = 8'h7E; 3'd1: row_bits = 8'h60; 3'd2: row_bits = 8'h7C; 3'd3: row_bits = 8'h06;
                3'd4: row_bits = 8'h06; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h3C; default: row_bits = 8'h00;
            endcase
            7'd54: case (row_idx)
                3'd0: row_bits = 8'h3C; 3'd1: row_bits = 8'h60; 3'd2: row_bits = 8'h7C; 3'd3: row_bits = 8'h66;
                3'd4: row_bits = 8'h66; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h3C; default: row_bits = 8'h00;
            endcase
            7'd55: case (row_idx)
                3'd0: row_bits = 8'h7E; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h0C; 3'd3: row_bits = 8'h18;
                3'd4: row_bits = 8'h18; 3'd5: row_bits = 8'h18; 3'd6: row_bits = 8'h18; default: row_bits = 8'h00;
            endcase
            7'd56: case (row_idx)
                3'd0: row_bits = 8'h3C; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h66; 3'd3: row_bits = 8'h3C;
                3'd4: row_bits = 8'h66; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h3C; default: row_bits = 8'h00;
            endcase
            7'd57: case (row_idx)
                3'd0: row_bits = 8'h3C; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h66; 3'd3: row_bits = 8'h3E;
                3'd4: row_bits = 8'h06; 3'd5: row_bits = 8'h0C; 3'd6: row_bits = 8'h38; default: row_bits = 8'h00;
            endcase
            // ':'
            7'd58: case (row_idx)
                3'd1: row_bits = 8'h18; 3'd2: row_bits = 8'h18; 3'd4: row_bits = 8'h18; 3'd5: row_bits = 8'h18;
                default: row_bits = 8'h00;
            endcase
            // '='
            7'd61: case (row_idx)
                3'd2: row_bits = 8'h7E; 3'd4: row_bits = 8'h7E; default: row_bits = 8'h00;
            endcase
            // '@'
            7'd64: case (row_idx)
                3'd0: row_bits = 8'h3C; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h6E; 3'd3: row_bits = 8'h6A;
                3'd4: row_bits = 8'h6E; 3'd5: row_bits = 8'h60; 3'd6: row_bits = 8'h3C; default: row_bits = 8'h00;
            endcase
            // 'A'..'Z'
            7'd65: case (row_idx)
                3'd0: row_bits = 8'h18; 3'd1: row_bits = 8'h3C; 3'd2: row_bits = 8'h66; 3'd3: row_bits = 8'h7E;
                3'd4: row_bits = 8'h66; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h66; default: row_bits = 8'h00;
            endcase
            7'd66: case (row_idx)
                3'd0: row_bits = 8'h7C; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h66; 3'd3: row_bits = 8'h7C;
                3'd4: row_bits = 8'h66; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h7C; default: row_bits = 8'h00;
            endcase
            7'd67: case (row_idx)
                3'd0: row_bits = 8'h3C; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h60; 3'd3: row_bits = 8'h60;
                3'd4: row_bits = 8'h60; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h3C; default: row_bits = 8'h00;
            endcase
            7'd68: case (row_idx)
                3'd0: row_bits = 8'h78; 3'd1: row_bits = 8'h6C; 3'd2: row_bits = 8'h66; 3'd3: row_bits = 8'h66;
                3'd4: row_bits = 8'h66; 3'd5: row_bits = 8'h6C; 3'd6: row_bits = 8'h78; default: row_bits = 8'h00;
            endcase
            7'd69: case (row_idx)
                3'd0: row_bits = 8'h7E; 3'd1: row_bits = 8'h60; 3'd2: row_bits = 8'h60; 3'd3: row_bits = 8'h7C;
                3'd4: row_bits = 8'h60; 3'd5: row_bits = 8'h60; 3'd6: row_bits = 8'h7E; default: row_bits = 8'h00;
            endcase
            7'd70: case (row_idx)
                3'd0: row_bits = 8'h7E; 3'd1: row_bits = 8'h60; 3'd2: row_bits = 8'h60; 3'd3: row_bits = 8'h7C;
                3'd4: row_bits = 8'h60; 3'd5: row_bits = 8'h60; 3'd6: row_bits = 8'h60; default: row_bits = 8'h00;
            endcase
            7'd71: case (row_idx)
                3'd0: row_bits = 8'h3C; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h60; 3'd3: row_bits = 8'h6E;
                3'd4: row_bits = 8'h66; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h3E; default: row_bits = 8'h00;
            endcase
            7'd72: case (row_idx)
                3'd0: row_bits = 8'h66; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h66; 3'd3: row_bits = 8'h7E;
                3'd4: row_bits = 8'h66; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h66; default: row_bits = 8'h00;
            endcase
            7'd73: case (row_idx)
                3'd0: row_bits = 8'h3C; 3'd1: row_bits = 8'h18; 3'd2: row_bits = 8'h18; 3'd3: row_bits = 8'h18;
                3'd4: row_bits = 8'h18; 3'd5: row_bits = 8'h18; 3'd6: row_bits = 8'h3C; default: row_bits = 8'h00;
            endcase
            7'd74: case (row_idx)
                3'd0: row_bits = 8'h1E; 3'd1: row_bits = 8'h0C; 3'd2: row_bits = 8'h0C; 3'd3: row_bits = 8'h0C;
                3'd4: row_bits = 8'h6C; 3'd5: row_bits = 8'h6C; 3'd6: row_bits = 8'h38; default: row_bits = 8'h00;
            endcase
            7'd75: case (row_idx)
                3'd0: row_bits = 8'h66; 3'd1: row_bits = 8'h6C; 3'd2: row_bits = 8'h78; 3'd3: row_bits = 8'h70;
                3'd4: row_bits = 8'h78; 3'd5: row_bits = 8'h6C; 3'd6: row_bits = 8'h66; default: row_bits = 8'h00;
            endcase
            7'd76: case (row_idx)
                3'd0: row_bits = 8'h60; 3'd1: row_bits = 8'h60; 3'd2: row_bits = 8'h60; 3'd3: row_bits = 8'h60;
                3'd4: row_bits = 8'h60; 3'd5: row_bits = 8'h60; 3'd6: row_bits = 8'h7E; default: row_bits = 8'h00;
            endcase
            7'd77: case (row_idx)
                3'd0: row_bits = 8'h63; 3'd1: row_bits = 8'h77; 3'd2: row_bits = 8'h7F; 3'd3: row_bits = 8'h6B;
                3'd4: row_bits = 8'h63; 3'd5: row_bits = 8'h63; 3'd6: row_bits = 8'h63; default: row_bits = 8'h00;
            endcase
            7'd78: case (row_idx)
                3'd0: row_bits = 8'h66; 3'd1: row_bits = 8'h76; 3'd2: row_bits = 8'h7E; 3'd3: row_bits = 8'h7E;
                3'd4: row_bits = 8'h6E; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h66; default: row_bits = 8'h00;
            endcase
            7'd79: case (row_idx)
                3'd0: row_bits = 8'h3C; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h66; 3'd3: row_bits = 8'h66;
                3'd4: row_bits = 8'h66; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h3C; default: row_bits = 8'h00;
            endcase
            7'd80: case (row_idx)
                3'd0: row_bits = 8'h7C; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h66; 3'd3: row_bits = 8'h7C;
                3'd4: row_bits = 8'h60; 3'd5: row_bits = 8'h60; 3'd6: row_bits = 8'h60; default: row_bits = 8'h00;
            endcase
            7'd81: case (row_idx)
                3'd0: row_bits = 8'h3C; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h66; 3'd3: row_bits = 8'h66;
                3'd4: row_bits = 8'h6A; 3'd5: row_bits = 8'h6C; 3'd6: row_bits = 8'h36; default: row_bits = 8'h00;
            endcase
            7'd82: case (row_idx)
                3'd0: row_bits = 8'h7C; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h66; 3'd3: row_bits = 8'h7C;
                3'd4: row_bits = 8'h6C; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h66; default: row_bits = 8'h00;
            endcase
            7'd83: case (row_idx)
                3'd0: row_bits = 8'h3C; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h60; 3'd3: row_bits = 8'h3C;
                3'd4: row_bits = 8'h06; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h3C; default: row_bits = 8'h00;
            endcase
            7'd84: case (row_idx)
                3'd0: row_bits = 8'h7E; 3'd1: row_bits = 8'h18; 3'd2: row_bits = 8'h18; 3'd3: row_bits = 8'h18;
                3'd4: row_bits = 8'h18; 3'd5: row_bits = 8'h18; 3'd6: row_bits = 8'h18; default: row_bits = 8'h00;
            endcase
            7'd85: case (row_idx)
                3'd0: row_bits = 8'h66; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h66; 3'd3: row_bits = 8'h66;
                3'd4: row_bits = 8'h66; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h3C; default: row_bits = 8'h00;
            endcase
            7'd86: case (row_idx)
                3'd0: row_bits = 8'h66; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h66; 3'd3: row_bits = 8'h66;
                3'd4: row_bits = 8'h66; 3'd5: row_bits = 8'h3C; 3'd6: row_bits = 8'h18; default: row_bits = 8'h00;
            endcase
            7'd87: case (row_idx)
                3'd0: row_bits = 8'h63; 3'd1: row_bits = 8'h63; 3'd2: row_bits = 8'h63; 3'd3: row_bits = 8'h6B;
                3'd4: row_bits = 8'h7F; 3'd5: row_bits = 8'h77; 3'd6: row_bits = 8'h63; default: row_bits = 8'h00;
            endcase
            7'd88: case (row_idx)
                3'd0: row_bits = 8'h66; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h3C; 3'd3: row_bits = 8'h18;
                3'd4: row_bits = 8'h3C; 3'd5: row_bits = 8'h66; 3'd6: row_bits = 8'h66; default: row_bits = 8'h00;
            endcase
            7'd89: case (row_idx)
                3'd0: row_bits = 8'h66; 3'd1: row_bits = 8'h66; 3'd2: row_bits = 8'h3C; 3'd3: row_bits = 8'h18;
                3'd4: row_bits = 8'h18; 3'd5: row_bits = 8'h18; 3'd6: row_bits = 8'h18; default: row_bits = 8'h00;
            endcase
            7'd90: case (row_idx)
                3'd0: row_bits = 8'h7E; 3'd1: row_bits = 8'h06; 3'd2: row_bits = 8'h0C; 3'd3: row_bits = 8'h18;
                3'd4: row_bits = 8'h30; 3'd5: row_bits = 8'h60; 3'd6: row_bits = 8'h7E; default: row_bits = 8'h00;
            endcase
            // '|'
            7'd124: row_bits = 8'h18;
            default: row_bits = 8'h00;
        endcase
    end

endmodule
