`default_nettype none
`timescale 1ns / 1ps

/*
 * tb_hdmi_capture.v — Simulation-only wrapper around top_tang20k (SIM_MODE=1)
 * Captures one complete 640x480 RGB888 frame directly from u_hud.r_o/g_o/b_o
 * when capture_en is asserted, writing raw RGB pixels to hdmi_raw.ppm at native
 * simulator speed so cocotb can verify and convert to fpga/sim/hdmi_preview.png.
 */
module tb_hdmi_capture ();

    reg       clk_27m;
    reg       rst_btn;
    reg       key_s2;
    reg       uart_rx;
    wire      uart_tx;
    wire      tmds_clk_p;
    wire      tmds_clk_n;
    wire [2:0] tmds_d_p;
    wire [2:0] tmds_d_n;
    wire [5:0] led_n;
    reg       enc_a;
    reg       enc_b;
    reg       enc_sw_n;
    reg       btn_mode_n;
    reg       btn_step_n;
    wire      led_data;
    wire      oled_scl;
    wire      oled_sda;
    pullup (oled_scl);
    pullup (oled_sda);

    // Simulation capture control (driven by cocotb)
    reg       capture_arm;
    reg       capture_active;
    reg       capture_done;
    integer   fd;
    integer   pix_cnt;

    top_tang20k #(
        .SIM_MODE          (1),
        .DEBOUNCE_CYCLES   (8),
        .BAUD_DIV          (8),
        .UART_TIMEOUT_CYC  (200),
        .SLOW_DIV          (16),
        .OLED_I2C_DIV      (2),
        .OLED_REFRESH_WAIT (64),
        .OLED_PWRUP_WAIT   (16),
        .OLED_REINIT_FRAMES(2)
    ) dut (
        .clk_27m   (clk_27m),
        .rst_btn   (rst_btn),
        .key_s2    (key_s2),
        .uart_rx   (uart_rx),
        .uart_tx   (uart_tx),
        .tmds_clk_p(tmds_clk_p),
        .tmds_clk_n(tmds_clk_n),
        .tmds_d_p  (tmds_d_p),
        .tmds_d_n  (tmds_d_n),
        .led_n     (led_n),
        .enc_a     (enc_a),
        .enc_b     (enc_b),
        .enc_sw_n  (enc_sw_n),
        .btn_mode_n(btn_mode_n),
        .btn_step_n(btn_step_n),
        .led_data  (led_data),
        .oled_scl  (oled_scl),
        .oled_sda  (oled_sda)
    );

    initial begin
        capture_arm    = 1'b0;
        capture_active = 1'b0;
        capture_done   = 1'b0;
        fd             = 0;
        pix_cnt        = 0;
    end

    // Start capturing cleanly on vsync_pulse once armed; write every visible DE pixel
    always @(posedge clk_27m) begin
        if (capture_arm && !capture_active && !capture_done && dut.vsync_pulse) begin
            fd = $fopen("hdmi_raw.ppm", "wb");
            $fwrite(fd, "P6\n640 480\n255\n");
            capture_active <= 1'b1;
            pix_cnt        <= 0;
        end else if (capture_active) begin
            if (dut.de_w) begin
                $fwrite(fd, "%c%c%c", dut.hud_r, dut.hud_g, dut.hud_b);
                if (pix_cnt == 640 * 480 - 1) begin
                    $fclose(fd);
                    capture_active <= 1'b0;
                    capture_done   <= 1'b1;
                end else begin
                    pix_cnt <= pix_cnt + 1;
                end
            end
        end
    end

endmodule
