/*
 * Copyright (c) 2026 PATBANG authors
 * SPDX-License-Identifier: Apache-2.0
 *
 * One config word. STORE 0 (build A): latch, transparent while we is high.
 * STORE 1 (build B): flop, written at the clock edge.
 * we comes from pb_core's write stage: address and data are already
 * registered when we rises, so the latch enable is glitch-free.
 */
`default_nettype none

module pb_cfgreg #(parameter W = 16, parameter STORE = 0) (
    input  wire         clk,
    input  wire         we,
    input  wire [W-1:0] d,
    output reg  [W-1:0] q
);
  generate
    if (STORE == 0) begin : g_latch
      wire _unused = &{clk, 1'b0};
      /* verilator lint_off LATCH */
      always @* if (we) q = d;
      /* verilator lint_on LATCH */
    end else begin : g_flop
      always @(posedge clk) if (we) q <= d;
    end
  endgenerate
endmodule
