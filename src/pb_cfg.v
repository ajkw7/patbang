/*
 * Copyright (c) 2026 PATBANG authors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Config store for one engine (word map in docs/spec.md, Config map).
 * Build A (CFG_STORE 0): latches. Build B (CFG_STORE 1): edge table in a
 * single-port SRAM read at nxt_state, everything else in flops.
 * Either way, edges_out holds the two edges of cur_state.
 */
`default_nettype none

module pb_cfg #(parameter CFG_STORE = 0) (
    input  wire          clk,
    input  wire          ws,          // write strobe (one cycle, from the write stage)
    input  wire [6:0]    wa,
    input  wire [15:0]   wd,
    input  wire [4:0]    cur_state,
    input  wire [4:0]    nxt_state,
    output wire [16*15-1:0] syms,
    output wire [27:0]   edges_out,
    output wire [16*24-1:0] actions,
    output wire [63:0]   periods,
    output wire [15:0]   cntw,
    output wire [15:0]   shiftw
);
  genvar i;

  // symbols 0x00-0x0F
  generate
    for (i = 0; i < 16; i = i + 1) begin : g_sym
      pb_cfgreg #(15, CFG_STORE) r (.clk(clk), .we(ws && wa == i), .d(wd[14:0]), .q(syms[i*15 +: 15]));
    end
  endgenerate

  // actions 0x50-0x6F: low word then high byte
  generate
    for (i = 0; i < 16; i = i + 1) begin : g_act
      pb_cfgreg #(16, CFG_STORE) lo (.clk(clk), .we(ws && wa == 7'h50 + 2*i), .d(wd), .q(actions[i*24 +: 16]));
      pb_cfgreg #(8, CFG_STORE)  hi (.clk(clk), .we(ws && wa == 7'h51 + 2*i), .d(wd[7:0]), .q(actions[i*24 + 16 +: 8]));
    end
  endgenerate

  // periods, counters, shift config
  generate
    for (i = 0; i < 4; i = i + 1) begin : g_per
      pb_cfgreg #(16, CFG_STORE) r (.clk(clk), .we(ws && wa == 7'h70 + i), .d(wd), .q(periods[i*16 +: 16]));
    end
  endgenerate
  pb_cfgreg #(16, CFG_STORE) r_cnt   (.clk(clk), .we(ws && wa == 7'h74), .d(wd), .q(cntw));
  pb_cfgreg #(16, CFG_STORE) r_shift (.clk(clk), .we(ws && wa == 7'h75), .d(wd), .q(shiftw));

  // edges 0x10-0x4F: word 0x10 + 2*state + edge
  wire edge_we = ws && wa >= 7'h10 && wa < 7'h50;
  wire [6:0] edge_off = wa - 7'h10;
  wire [5:0] edge_idx = edge_off[5:0];
  wire _unused = &{edge_off[6], nxt_state, cur_state, 1'b0};  // build A reads at cur_state, B at nxt_state

  generate
    if (CFG_STORE == 0) begin : g_edge_latch
      wire [13:0] e [0:63];
      for (i = 0; i < 64; i = i + 1) begin : g_e
        pb_cfgreg #(14, 0) r (.clk(clk), .we(edge_we && edge_idx == i), .d(wd[13:0]), .q(e[i]));
      end
      assign edges_out = {e[{cur_state, 1'b1}], e[{cur_state, 1'b0}]};
    end else begin : g_edge_sram
      pb_sram #(5, 28) ram (
          .clk  (clk),
          .we   (edge_we),
          .addr (edge_we ? edge_idx[5:1] : nxt_state),
          .din  ({wd[13:0], wd[13:0]}),
          .wmask(edge_idx[0] ? {14'h3fff, 14'h0} : {14'h0, 14'h3fff}),
          .dout (edges_out)
      );
    end
  endgenerate
endmodule
