/*
 * Copyright (c) 2026 PATBANG authors
 * SPDX-License-Identifier: Apache-2.0
 *
 * PATBANG top level (docs/spec.md). Define PB_BUILD_B for the SRAM + flops
 * config store; the default is build A (latches).
 */
`default_nettype none

module tt_um_patbang (
    input  wire [7:0] ui_in,    // HOST_SCK, HOST_CS_N, RUN, DBG_SEL, HOST_DI[3:0]
    output wire [7:0] uo_out,   // IRQ, RXF_NE, TXF_E, DBG, HOST_DO[3:0]
    input  wire [7:0] uio_in,   // Protocol lanes P0-P7, input path
    output wire [7:0] uio_out,  // Protocol lanes, output path
    output wire [7:0] uio_oe,   // Protocol lanes, enable (1 = drive)
    input  wire       ena,
    input  wire       clk,
    input  wire       rst_n
);
`ifdef PB_BUILD_B
  localparam CFG_STORE = 1;
`else
  localparam CFG_STORE = 0;
`endif

  wire        cfg_we, tx_we, rx_re, flag_we, flag_val;
  wire [10:0] cfg_addr, rd_addr;
  wire [15:0] cfg_wdata, rd_data, tx_data, rx_data, cap_data;
  wire [1:0]  eng;
  wire [2:0]  rx_count;
  wire [3:0]  host_do, badstate, underflow, overflow;
  wire [11:0] rx_counts, tx_counts;
  wire [6:0]  irq_src;
  wire        irq, lane_err, cfg_err, rxf_ne, txf_e, dbg;
  wire        cfg_busy, tx_ready, rx_valid;
  wire [19:0] dbg_state;

  pb_host host (
      .clk(clk), .rst_n(rst_n),
      .sck(ui_in[0]), .cs_n(ui_in[1]), .di(ui_in[7:4]), .do_q(host_do),
      .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_wdata(cfg_wdata),
      .rd_addr(rd_addr), .rd_data(rd_data), .eng(eng),
      .tx_we(tx_we), .tx_data(tx_data), .rx_re(rx_re), .rx_data(rx_data), .rx_count(rx_count),
      .flag_we(flag_we), .flag_val(flag_val),
      .st0({1'b0, irq, cfg_err, lane_err, overflow, underflow, badstate}),
      .st1({9'd0, irq_src}),
      .st2({1'b0, rx_counts[11:9], 1'b0, rx_counts[8:6], 1'b0, rx_counts[5:3], 1'b0, rx_counts[2:0]}),
      .st3({1'b0, tx_counts[11:9], 1'b0, tx_counts[8:6], 1'b0, tx_counts[5:3], 1'b0, tx_counts[2:0]}),
      .cap_data(cap_data));

  pb_core #(.N_ENG(4), .CFG_STORE(CFG_STORE)) core (
      .clk(clk), .rst_n(rst_n), .run(ui_in[2]),
      .lane_in(uio_in), .lane_out(uio_out), .lane_oe(uio_oe),
      .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_wdata(cfg_wdata), .cfg_busy(cfg_busy),
      .rd_addr(rd_addr), .rd_data(rd_data),
      .tx_we(tx_we), .tx_eng(eng), .tx_data(tx_data), .tx_ready(tx_ready),
      .rx_re(rx_re), .rx_eng(eng), .rx_data(rx_data), .rx_valid(rx_valid), .rx_count(rx_count), .cap_data(cap_data),
      .flag_we(flag_we), .flag_eng(eng), .flag_val(flag_val),
      .irq(irq), .irq_src(irq_src), .lane_err(lane_err), .cfg_err(cfg_err),
      .badstate(badstate), .underflow(underflow), .overflow(overflow),
      .rxf_ne(rxf_ne), .txf_e(txf_e), .rx_counts(rx_counts), .tx_counts(tx_counts),
      .dbg(dbg), .dbg_state(dbg_state));

  assign uo_out = {host_do, ui_in[3] ? dbg : irq, txf_e, rxf_ne, irq};

  wire _unused = &{ena, cfg_busy, tx_ready, rx_valid, dbg_state, 1'b0};
endmodule
