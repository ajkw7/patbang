/*
 * Copyright (c) 2026 PATBANG authors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Input conditioner for one lane: 2-flop synchronizer, glitch filter of
 * N stable samples (code 0..3 = N 0, 1, 2, 4), edge detect.
 */
`default_nettype none

module pb_cond (
    input  wire       clk,
    input  wire       rst_n,
    input  wire       pin,
    input  wire [1:0] filt,
    output wire       level,
    output wire       rise,
    output wire       fall
);
  reg s1, s2, f, prev;
  reg [3:0] h;
  wire [3:0] nh = {h[2:0], s2};
  wire _unused = &{h[3], 1'b0};
  wire stable = (filt == 2'd1) ? 1'b1 :
                (filt == 2'd2) ? (nh[1] == nh[0]) :
                (&nh) | ~(|nh);

  assign level = (filt != 2'd0) ? f : s2;
  assign rise  = level & ~prev;
  assign fall  = ~level & prev;

  always @(posedge clk) begin
    if (!rst_n) begin
      s1 <= 1'b1; s2 <= 1'b1; f <= 1'b1; prev <= 1'b1; h <= 4'hf;
    end else begin
      prev <= level;
      if (filt != 2'd0) begin
        h <= nh;
        if (stable) f <= s2;
      end
      s2 <= s1;
      s1 <= pin;
    end
  end
endmodule
