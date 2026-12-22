/*
 * Copyright (c) 2026 PATBANG authors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Behavioural single-port RAM with bit mask and registered read, standing in
 * for a CMOS5L SRAM macro in build B. Read happens on every cycle with no write.
 */
`default_nettype none

module pb_sram #(parameter AW = 5, parameter W = 28) (
    input  wire          clk,
    input  wire          we,
    input  wire [AW-1:0] addr,
    input  wire [W-1:0]  din,
    input  wire [W-1:0]  wmask,
    output reg  [W-1:0]  dout
);
  reg [W-1:0] mem [0:(1<<AW)-1];
  always @(posedge clk) begin
    if (we) mem[addr] <= (mem[addr] & ~wmask) | (din & wmask);
    else    dout <= mem[addr];
  end
endmodule
