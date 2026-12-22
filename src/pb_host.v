/*
 * Copyright (c) 2026 PATBANG authors
 * SPDX-License-Identifier: Apache-2.0
 *
 * Host link: split quad SPI, mode 0, sampled with the core clock.
 *
 * A transaction is CS_N low ... high. The first 8 SCK rising edges carry the
 * command byte on DI0, MSB first:
 *   [7] Q (1 = rest of the transaction 4 bits per clock on DI[3:0]/DO[3:0])
 *   [6:4] op  [1:0] engine
 * ops: 0 WRITE_REG  addr16, then data16 words (address increments)
 *      1 READ_REG   addr16, 1 dummy unit, then words (address increments)
 *      2 WRITE_TX   data16 words to engine's TX FIFO
 *      3 READ_RX    1 dummy unit, a count word (0-4), then that many FIFO words
 *      4 STATUS     1 dummy unit, 4 words (flags, IRQ source, RX counts, TX counts)
 *      5 READ_CAP   1 dummy unit, the engine's capture register
 *      6 WRITE_FLAG data16 word, bit 0 sets HOST_FLAG
 * Words are MSB first (1-bit) or most significant nibble first (4-bit).
 * DO changes after each detected SCK rise; the host samples it at the next
 * rise. After a read header the host clocks 1 dummy unit, then samples data
 * unit i at the (i+2)-th rise after the header.
 */
`default_nettype none

module pb_host (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        sck,
    input  wire        cs_n,
    input  wire [3:0]  di,
    output reg  [3:0]  do_q,
    // core access
    output reg         cfg_we,
    output reg  [10:0] cfg_addr,
    output reg  [15:0] cfg_wdata,
    output reg  [10:0] rd_addr,
    input  wire [15:0] rd_data,
    output reg  [1:0]  eng,
    output reg         tx_we,
    output reg  [15:0] tx_data,
    output reg         rx_re,
    input  wire [15:0] rx_data,
    input  wire [2:0]  rx_count,
    output reg         flag_we,
    output reg         flag_val,
    input  wire [15:0] st0,
    input  wire [15:0] st1,
    input  wire [15:0] st2,
    input  wire [15:0] st3,
    input  wire [15:0] cap_data
);
  localparam OP_WREG = 3'd0, OP_RREG = 3'd1, OP_WTX = 3'd2, OP_RRX = 3'd3,
             OP_STAT = 3'd4, OP_RCAP = 3'd5, OP_FLAG = 3'd6;
  localparam PH_CMD = 3'd0, PH_ADDR = 3'd1, PH_DATA = 3'd2, PH_DUMMY = 3'd3, PH_OUT = 3'd4, PH_IDLE = 3'd5;

  // synchronizers (SCK, CS_N and DI see the same delay)
  reg sck1, sck2, sck3, cs1, cs2;
  reg [3:0] di1, di2;
  wire rise = sck2 && !sck3;
  wire active = !cs2;

  reg [2:0]  phase, op;
  reg        q;
  reg [3:0]  nbits;       // command bits received
  reg [4:0]  fbits;       // field bits received (0-16)
  reg [15:0] sr_in, sr_out, addr;
  reg [4:0]  obits;       // bits left in sr_out
  reg [2:0]  nwords;      // words served after the first (STATUS / READ_RX)
  reg [2:0]  rx_left;

  wire [4:0]  w      = q ? 5'd4 : 5'd1;
  wire [15:0] field  = q ? {sr_in[11:0], di2} : {sr_in[14:0], di2[0]};
  wire        fdone  = (fbits + w) == 5'd16;
  wire [7:0]  cmd    = {sr_in[6:0], di2[0]};
  wire        _unused = &{sr_in[15], cmd[3:2], 1'b0};

  // next output word after the current one
  reg [15:0] next_word;
  reg        next_pop;
  always @* begin
    next_word = 16'd0;
    next_pop  = 1'b0;
    case (op)
      OP_RREG: next_word = rd_data;
      OP_RRX:  if (rx_left != 3'd0) begin next_word = rx_data; next_pop = 1'b1; end
      OP_STAT: case (nwords)
                 3'd0: next_word = st1;
                 3'd1: next_word = st2;
                 3'd2: next_word = st3;
                 default: next_word = 16'd0;
               endcase
      default: next_word = 16'd0;
    endcase
  end

  task automatic load_word(input [15:0] wv);
    begin
      sr_out <= q ? {wv[11:0], 4'd0} : {wv[14:0], 1'b0};
      do_q   <= q ? wv[15:12] : {3'd0, wv[15]};
      obits  <= 5'd16 - w;
    end
  endtask

  always @(posedge clk) begin
    if (!rst_n) begin
      sck1 <= 1'b0; sck2 <= 1'b0; sck3 <= 1'b0; cs1 <= 1'b1; cs2 <= 1'b1; di1 <= 4'd0; di2 <= 4'd0;
      phase <= PH_CMD; op <= 3'd0; q <= 1'b0; nbits <= 4'd0; fbits <= 5'd0;
      sr_in <= 16'd0; sr_out <= 16'd0; addr <= 16'd0; obits <= 5'd0; nwords <= 3'd0; rx_left <= 3'd0;
      do_q <= 4'd0; eng <= 2'd0; rd_addr <= 11'd0;
      cfg_we <= 1'b0; cfg_addr <= 11'd0; cfg_wdata <= 16'd0;
      tx_we <= 1'b0; tx_data <= 16'd0; rx_re <= 1'b0; flag_we <= 1'b0; flag_val <= 1'b0;
    end else begin
      sck1 <= sck; sck2 <= sck1; sck3 <= sck2;
      cs1 <= cs_n; cs2 <= cs1;
      di1 <= di; di2 <= di1;
      cfg_we <= 1'b0; tx_we <= 1'b0; rx_re <= 1'b0; flag_we <= 1'b0;

      if (!active) begin
        phase <= PH_CMD; q <= 1'b0; nbits <= 4'd0; fbits <= 5'd0; do_q <= 4'd0;
      end else if (rise) begin
        case (phase)
          PH_CMD: begin
            sr_in <= {sr_in[14:0], di2[0]};
            nbits <= nbits + 4'd1;
            if (nbits == 4'd7) begin
              q <= cmd[7];
              op <= cmd[6:4];
              eng <= cmd[1:0];
              fbits <= 5'd0;
              nwords <= 3'd0;
              case (cmd[6:4])
                OP_WREG, OP_RREG: phase <= PH_ADDR;
                OP_WTX, OP_FLAG:  phase <= PH_DATA;
                OP_RRX, OP_STAT, OP_RCAP: phase <= PH_DUMMY;
                default: phase <= PH_IDLE;
              endcase
            end
          end
          PH_ADDR: begin
            sr_in <= field;
            fbits <= fdone ? 5'd0 : fbits + w;
            if (fdone) begin
              addr <= field;
              rd_addr <= field[10:0];
              phase <= (op == OP_WREG) ? PH_DATA : PH_DUMMY;
            end
          end
          PH_DATA: begin
            sr_in <= field;
            fbits <= fdone ? 5'd0 : fbits + w;
            if (fdone) begin
              case (op)
                OP_WREG: begin
                  cfg_we <= 1'b1; cfg_addr <= addr[10:0]; cfg_wdata <= field;
                  addr <= addr + 16'd1;
                end
                OP_WTX:  begin tx_we <= 1'b1; tx_data <= field; end
                OP_FLAG: begin flag_we <= 1'b1; flag_val <= field[0]; end
                default: ;
              endcase
            end
          end
          PH_DUMMY: begin
            phase <= PH_OUT;
            case (op)
              OP_RREG: begin load_word(rd_data); addr <= addr + 16'd1; rd_addr <= addr[10:0] + 11'd1; end
              OP_RRX:  begin load_word({13'd0, rx_count}); rx_left <= rx_count; end
              OP_STAT: load_word(st0);
              OP_RCAP: load_word(cap_data);
              default: load_word(16'd0);
            endcase
          end
          PH_OUT: begin
            if (obits != 5'd0) begin
              sr_out <= q ? {sr_out[11:0], 4'd0} : {sr_out[14:0], 1'b0};
              do_q   <= q ? sr_out[15:12] : {3'd0, sr_out[15]};
              obits  <= obits - w;
            end else begin
              load_word(next_word);
              nwords <= nwords + 3'd1;
              if (op == OP_RREG) begin addr <= addr + 16'd1; rd_addr <= addr[10:0] + 11'd1; end
              if (next_pop) begin rx_re <= 1'b1; rx_left <= rx_left - 3'd1; end
            end
          end
          default: ;
        endcase
      end
    end
  end
endmodule
