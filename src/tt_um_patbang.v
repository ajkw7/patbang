/*
 * Copyright (c) 2026 PATBANG authors
 * SPDX-License-Identifier: Apache-2.0
 *
 * PATBANG top level. Stub: all lanes are inputs and all outputs are 0
 * until the engines, host link and cfg_store are added (see docs/spec.md).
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

  // Config storage build: 0 = A (latches), 1 = B (SRAM edge tables + flops)
  parameter CFG_STORE = 0;

  // LANE_EN: flops cleared by rst_n, so every lane powers up as an input
  reg [7:0] lane_en;
  always @(posedge clk) begin
    if (!rst_n) lane_en <= 8'h00;
  end

  assign uo_out  = 8'h00;
  assign uio_out = 8'h00;
  assign uio_oe  = lane_en & 8'h00;  // nothing drives yet

  wire _unused = &{ena, ui_in, uio_in, 1'b0};

endmodule
