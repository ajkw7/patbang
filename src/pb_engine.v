/*
 * Copyright (c) 2026 PATBANG authors
 * SPDX-License-Identifier: Apache-2.0
 *
 * One PATBANG engine: state machine, symbols, actions and datapath
 * (shift registers, SAMPLE_DLY pipeline, timer, counters, FIFOs).
 * Behaviour matches tools/patbang/sim.py (patsim) cycle for cycle.
 */
`default_nettype none

module pb_engine #(parameter N_STATES = 32) (
    input  wire          clk,
    input  wire          rst_n,
    input  wire          running,
    input  wire [7:0]    lvl,
    input  wire [7:0]    rise,
    input  wire [7:0]    fall,
    // config
    input  wire [16*15-1:0] syms,
    input  wire [27:0]   edges,
    input  wire [16*24-1:0] actions,
    input  wire [63:0]   periods,
    input  wire [15:0]   cntw,
    input  wire [15:0]   shiftw,
    // host
    input  wire          tx_we,
    input  wire [15:0]   tx_data,
    input  wire          rx_re,
    input  wire          flag_we,
    input  wire          flag_val,
    input  wire          clr,           // clear sticky flags
    output reg  [15:0]   cap,
    // state
    output reg  [4:0]    state,
    output wire [4:0]    nxt_state,     // state after this edge (SRAM read address in build B)
    // lane drive request (valid only while running)
    output wire          drv_en,
    output wire [2:0]    drv_pin,
    output wire [1:0]    drv_val,
    output wire          outbit,        // TX shift output bit (MSB or LSB end)
    output wire          irq,
    // FIFO status
    output wire [15:0]   rx_head,
    output reg  [2:0]    rx_cnt,
    output reg  [2:0]    tx_cnt,
    output reg           badstate,
    output reg           underflow,
    output reg           overflow
);
  // ---- config fields ------------------------------------------------------
  wire [3:0]  tx_w1  = shiftw[3:0];
  wire        tx_msb = shiftw[4];
  wire [3:0]  rx_w1  = shiftw[11:8];
  wire        rx_msb = shiftw[12];
  wire [1:0]  sdly   = shiftw[15:14];
  wire [15:0] tmask  = 16'hffff >> (4'd15 - tx_w1);
  wire [15:0] rmask  = 16'hffff >> (4'd15 - rx_w1);

  // ---- registers ----------------------------------------------------------
  reg [15:0] tmr, txs, rxs;
  reg [7:0]  cnt, cnt1;
  reg        host_flag;
  reg [3:1]  sv, pv;                 // SAMPLE_DLY pipeline: sample / push due in k cycles
  reg [2:0]  sl1, sl2, sl3;          // sample lanes
  reg [2:0]  inflight;
  reg [15:0] rxm [0:3];
  reg [15:0] txm [0:3];
  reg [1:0]  rx_rd, tx_rd;

  assign outbit  = tx_msb ? txs[tx_w1] : txs[0];
  assign rx_head = rxm[rx_rd];

  // ---- sources and symbols ------------------------------------------------
  wire [33:0] srcv = {host_flag, outbit, 1'b1, (tx_cnt == 3'd0), ({1'b0, rx_cnt} + {1'b0, inflight} >= 4'd4),
                      (cnt1 == 8'd1), (cnt1 == 8'd0), (cnt == 8'd1), (cnt == 8'd0), (tmr == 16'd0),
                      fall, rise, lvl};

  // symbol: [5:0] srcA [6] invA [12:7] srcB [13] invB [14] OR. Sources 34-63 read 0.
  // Everything the function reads is an argument, so simulators re-evaluate it.
  function automatic symv(input [14:0] w, input [33:0] v);
    reg va, vb;
    begin
      va = ((w[5:0]  < 6'd34) ? v[w[5:0]]  : 1'b0) ^ w[6];
      vb = ((w[12:7] < 6'd34) ? v[w[12:7]] : 1'b0) ^ w[13];
      symv = w[14] ? (va | vb) : (va & vb);
    end
  endfunction

  // ---- edge choice --------------------------------------------------------
  wire [13:0] e0 = edges[13:0];
  wire [13:0] e1 = edges[27:14];
  wire [14:0] w0 = syms[e0[4:1]*15 +: 15];
  wire [14:0] w1 = syms[e1[4:1]*15 +: 15];
  wire take0 = e0[0] && symv(w0, srcv);
  wire take1 = !take0 && e1[0] && symv(w1, srcv);
  wire taken = take0 || take1;
  wire [4:0] next_raw = take0 ? e0[9:5] : take1 ? e1[9:5] : state;
  wire [3:0] aidx = take0 ? e0[13:10] : e1[13:10];
  wire [23:0] act = (running && taken) ? actions[aidx*24 +: 24] : 24'd0;
  localparam [5:0] NS = N_STATES;
  wire bad = ({1'b0, next_raw} >= NS);
  wire [4:0] next_st = bad ? 5'd0 : next_raw;
  assign nxt_state = running ? next_st : 5'd0;

  // ---- action fields --------------------------------------------------------
  wire       a_drv  = act[0];
  wire       a_sin  = act[6];
  wire [2:0] a_sinl = act[9:7];
  wire       a_sout = act[10];
  wire       a_push = act[11];
  wire       a_pop  = act[12];
  wire       a_tld  = act[13];
  wire [1:0] a_tsel = act[15:14];
  wire [1:0] a_cop  = act[17:16];
  wire [1:0] a_c1op = act[19:18];
  wire       a_capt = act[20];
  assign irq     = act[21];
  wire _unused = &{act[23:22], shiftw[13], shiftw[7:5], 1'b0};  // CRC fields (frozen), spare bits
  assign drv_en  = a_drv;
  assign drv_pin = act[3:1];
  assign drv_val = act[5:4];

  // ---- SAMPLE_DLY pipeline landing -----------------------------------------
  // Requests still in the pipeline when the engine stops are dropped.
  wire       land_s  = running && ((sdly == 2'd0) ? a_sin  : sv[1]);
  wire [2:0] land_sl = (sdly == 2'd0) ? a_sinl : sl1;
  wire       land_p  = running && ((sdly == 2'd0) ? a_push : pv[1]);
  wire       bit_in  = lvl[land_sl];
  wire [15:0] rxs_shift = rx_msb ? (((rxs << 1) | {15'd0, bit_in}) & rmask)
                                 : ((rxs >> 1) | ({15'd0, bit_in} << rx_w1));
  wire [15:0] rxs_n = land_s ? rxs_shift : rxs;
  wire push_ok = land_p && (rx_cnt < 3'd4);
  wire rx_pop  = rx_re && (rx_cnt != 3'd0);
  wire tx_push = tx_we && (tx_cnt < 3'd4);
  wire tx_pop  = a_pop && (tx_cnt != 3'd0);

  always @(posedge clk) begin
    if (!rst_n) begin
      state <= 5'd0; tmr <= 16'd0; cnt <= 8'd0; cnt1 <= 8'd0;
      txs <= 16'hffff; rxs <= 16'd0; cap <= 16'd0;
      sv <= 3'd0; pv <= 3'd0; sl1 <= 3'd0; sl2 <= 3'd0; sl3 <= 3'd0; inflight <= 3'd0;
      rx_rd <= 2'd0; rx_cnt <= 3'd0; tx_rd <= 2'd0; tx_cnt <= 3'd0;
      host_flag <= 1'b0; badstate <= 1'b0; underflow <= 1'b0; overflow <= 1'b0;
    end else begin
      // host flag and FIFOs work whether or not the engine runs
      if (flag_we) host_flag <= flag_val;
      if (clr) begin badstate <= 1'b0; underflow <= 1'b0; overflow <= 1'b0; end
      if (push_ok) rxm[rx_rd + rx_cnt[1:0]] <= rxs_n;
      if (rx_pop) rx_rd <= rx_rd + 2'd1;
      rx_cnt <= rx_cnt + {2'd0, push_ok} - {2'd0, rx_pop};
      if (land_p && !push_ok) overflow <= 1'b1;
      if (tx_push) txm[tx_rd + tx_cnt[1:0]] <= tx_data;
      if (tx_pop) tx_rd <= tx_rd + 2'd1;
      tx_cnt <= tx_cnt + {2'd0, tx_push} - {2'd0, tx_pop};

      if (!running) begin
        state <= 5'd0; tmr <= 16'd0; cnt <= 8'd0; cnt1 <= 8'd0;
        txs <= tmask; rxs <= 16'd0;
        sv <= 3'd0; pv <= 3'd0; inflight <= 3'd0;
      end else begin
        state <= next_st;
        if (bad) badstate <= 1'b1;

        // pipeline: shift down, then issue at slot SAMPLE_DLY
        sv <= {1'b0, sv[3:2]}; pv <= {1'b0, pv[3:2]};
        sl1 <= sl2; sl2 <= sl3;
        if (sdly != 2'd0) begin
          if (a_sin) begin
            case (sdly)
              2'd1: begin sv[1] <= 1'b1; sl1 <= a_sinl; end
              2'd2: begin sv[2] <= 1'b1; sl2 <= a_sinl; end
              default: begin sv[3] <= 1'b1; sl3 <= a_sinl; end
            endcase
          end
          if (a_push) begin
            case (sdly)
              2'd1: pv[1] <= 1'b1;
              2'd2: pv[2] <= 1'b1;
              default: pv[3] <= 1'b1;
            endcase
          end
        end
        inflight <= inflight + {2'd0, a_push} - {2'd0, land_p};
        rxs <= rxs_n;

        // timer and counters
        tmr <= a_tld ? periods[a_tsel*16 +: 16] : (tmr != 16'd0 ? tmr - 16'd1 : 16'd0);
        case (a_cop)
          2'd1: cnt <= cntw[7:0];
          2'd2: if (cnt != 8'd0) cnt <= cnt - 8'd1;
          default: ;
        endcase
        case (a_c1op)
          2'd1: cnt1 <= cntw[15:8];
          2'd2: if (cnt1 != 8'd0) cnt1 <= cnt1 - 8'd1;
          default: ;
        endcase

        // TX shift
        if (a_pop) begin
          if (tx_cnt != 3'd0) txs <= txm[tx_rd] & tmask;
          else begin txs <= tmask; underflow <= 1'b1; end
        end else if (a_sout) begin
          txs <= tx_msb ? (((txs << 1) | 16'd1) & tmask) : ((txs >> 1) | (16'd1 << tx_w1));
        end

        if (a_capt) cap <= tmr;
      end
    end
  end
`ifdef FORMAL
  // checked by formal/run.sh (Yosys SAT, k-induction)
  always @* begin
    if (rst_n) begin
      assert (rx_cnt <= 3'd4);
      assert (tx_cnt <= 3'd4);
      assert (inflight <= 3'd3);
      // strengthening for induction: pushes in flight are exactly the pipeline's push
      // bits, and nothing sits beyond slot SAMPLE_DLY
      assert ({1'b0, inflight} == {3'd0, pv[1]} + {3'd0, pv[2]} + {3'd0, pv[3]});
      assert (sdly >= 2'd1 || (pv == 3'd0 && sv == 3'd0));
      assert (sdly >= 2'd2 || (pv[3:2] == 2'd0 && sv[3:2] == 2'd0));
      assert (sdly >= 2'd3 || (pv[3] == 1'b0 && sv[3] == 1'b0));
      assert ({1'b0, state} < N_STATES);
    end
  end
`endif
endmodule
