/*
 * Copyright (c) 2026 PATBANG authors
 * SPDX-License-Identifier: Apache-2.0
 *
 * PATBANG core: input conditioners, N_ENG engines with their config stores,
 * shared lanes, config write stage and control registers. The host link
 * (quad SPI) sits in front of the cfg_* / tx_* / rx_* / flag_* ports.
 *
 * Config writes: addr (e << 8) | w for engine e, 0x400 | l for lane l,
 * 0x410 ENGINE_EN[3:0], 0x411 LANE_EN[7:0]. A write is registered, then
 * strobed into storage one cycle later. Writes to a running engine's words
 * (or to lane words while any engine runs) are dropped and set CFG_ERR.
 */
`default_nettype none

module pb_core #(
    parameter N_ENG = 4,
    parameter CFG_STORE = 0,      // 0 = build A (latches), 1 = build B (SRAM + flops)
    parameter N_STATES = 32       // 16 for reduced engines (fallback ladder)
) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        run,
    input  wire [7:0]  lane_in,
    output wire [7:0]  lane_out,
    output wire [7:0]  lane_oe,
    // config
    input  wire        cfg_we,
    input  wire [10:0] cfg_addr,
    input  wire [15:0] cfg_wdata,
    output wire        cfg_busy,
    input  wire [10:0] rd_addr,
    output reg  [15:0] rd_data,
    // host FIFO access and flags
    input  wire        tx_we,
    input  wire [1:0]  tx_eng,
    input  wire [15:0] tx_data,
    output wire        tx_ready,
    input  wire        rx_re,
    input  wire [1:0]  rx_eng,
    output wire [15:0] rx_data,
    output wire        rx_valid,
    output wire [2:0]  rx_count,
    output wire [15:0] cap_data,     // capture register of engine rx_eng
    input  wire        flag_we,
    input  wire [1:0]  flag_eng,
    input  wire        flag_val,
    // status
    output reg         irq,
    output reg  [6:0]  irq_src,   // {engine, state}
    output reg         lane_err,
    output reg         cfg_err,
    output wire [3:0]  badstate,
    output wire [3:0]  underflow,
    output wire [3:0]  overflow,
    output wire        rxf_ne,
    output wire        txf_e,
    output wire [11:0] rx_counts,    // 3 bits per engine
    output wire [11:0] tx_counts,
    output wire        dbg,          // state-changed pulse of engine DBG_ENG
    output wire [19:0] dbg_state
);
  genvar e, l;

  // ---- RUN synchronizer and control registers ---------------------------
  reg run_s1, run_s2;
  reg [3:0] eng_en;
  reg [7:0] lane_en;
  reg [1:0] dbg_eng;
  reg [15:0] crc;
  wire clr = ws && wa == 11'h414;

  function automatic [15:0] crc16_32(input [15:0] c, input [31:0] d);
    integer i;
    reg [15:0] x;
    begin
      x = c;
      for (i = 31; i >= 0; i = i - 1)
        x = {x[14:0], 1'b0} ^ ((x[15] ^ d[i]) ? 16'h1021 : 16'h0000);
      crc16_32 = x;
    end
  endfunction
  wire [3:0] running;

  // ---- write stage ------------------------------------------------------
  reg        wp, ws;   // write pending (address registered), write strobe
  reg [10:0] wa;
  reg [15:0] wd;
  reg        wok;      // pending write allowed
  assign cfg_busy = wp || ws;
  assign lane_wbusy = (wp || ws) && wa[10] && wa[9:4] == 6'h00;
  wire lane_wbusy;
  wire tgt_eng  = !cfg_addr[10];
  wire tgt_lane = cfg_addr[10] && cfg_addr[9:4] == 6'h00;
  wire allowed  = tgt_eng ? !running[cfg_addr[9:8]] : tgt_lane ? (running == 4'd0) : 1'b1;

  always @(posedge clk) begin
    if (!rst_n) begin
      wp <= 1'b0; ws <= 1'b0; wok <= 1'b0; wa <= 11'd0; wd <= 16'd0; cfg_err <= 1'b0;
      run_s1 <= 1'b0; run_s2 <= 1'b0; eng_en <= 4'd0; lane_en <= 8'd0;
      dbg_eng <= 2'd0; crc <= 16'hffff;
    end else begin
      wp <= cfg_we && !cfg_busy;
      ws <= wp && wok;
      if (cfg_we && !cfg_busy) begin wa <= cfg_addr; wd <= cfg_wdata; wok <= allowed; end
      if (cfg_we && (cfg_busy || !allowed)) cfg_err <= 1'b1;
      else if (clr) cfg_err <= 1'b0;
      if (ws && wa == 11'h413) dbg_eng <= wd[1:0];
      if (ws) crc <= (wa == 11'h415) ? 16'hffff : crc16_32(crc, {5'd0, wa, wd});
      if (ws && wa == 11'h410) eng_en <= wd[3:0];
      if (ws && wa == 11'h411) lane_en <= wd[7:0];
      run_s2 <= run_s1;
      run_s1 <= run;
    end
  end

  // ---- lane config words ------------------------------------------------
  wire [7:0] lcfg [0:7];
  generate
    for (l = 0; l < 8; l = l + 1) begin : g_lcfg
      pb_cfgreg #(8, CFG_STORE) r (.clk(clk), .we(ws && wa == (11'h400 | l)), .d(wd[7:0]), .q(lcfg[l]));
    end
  endgenerate

  // ---- input conditioners -----------------------------------------------
  wire [7:0] lvl, rise, fall;
  generate
    for (l = 0; l < 8; l = l + 1) begin : g_cond
      pb_cond c (.clk(clk), .rst_n(rst_n), .pin(lane_in[l]), .filt(lcfg[l][7:6]),
                 .level(lvl[l]), .rise(rise[l]), .fall(fall[l]));
    end
  endgenerate

  // ---- engines ----------------------------------------------------------
  wire [4:0]  st     [0:3];
  wire        drv_en [0:3];
  wire [2:0]  drv_pin[0:3];
  wire [1:0]  drv_val[0:3];
  wire        outb   [0:3];
  wire        eirq   [0:3];
  wire [15:0] rxh    [0:3];
  wire [2:0]  rxc    [0:3];
  wire [2:0]  txc    [0:3];
  wire [15:0] capv   [0:3];

  generate
    for (e = 0; e < 4; e = e + 1) begin : g_eng
      if (e < N_ENG) begin : g_on
        wire [16*15-1:0] syms;
        wire [27:0] edges;
        wire [16*24-1:0] actions;
        wire [63:0] periods;
        wire [15:0] cntw, shiftw;
        wire [4:0] nxt;
        // Per-engine copy of the write stage, same timing as ws/wa/wd: splits the
        // data and address fan-out (about 1.7k latches per engine) four ways.
        (* keep *) reg        ws_e;
        (* keep *) reg [6:0]  wa_e;
        (* keep *) reg [15:0] wd_e;
        always @(posedge clk) begin
          if (!rst_n) ws_e <= 1'b0;
          else ws_e <= wp && wok && !wa[10] && wa[9:8] == e;
          // loaded only for this engine's writes, which also keeps synthesis from merging the copies
          if (cfg_we && !cfg_busy && !cfg_addr[10] && cfg_addr[9:8] == e) begin
            wa_e <= cfg_addr[6:0]; wd_e <= cfg_wdata;
          end
        end
        // An engine stays stopped while a write to its config (or to any lane word) is in
        // flight, so a write accepted just before RUN rises never lands on a running engine.
        wire wbusy_e = (wp && wok && !wa[10] && wa[9:8] == e) || ws_e;
        assign running[e] = run_s2 && eng_en[e] && !(wbusy_e || lane_wbusy);
`ifdef FORMAL
        // config storage of a running engine is never written
        always @* if (rst_n) assert (!(ws_e && running[e]));
`endif
        pb_cfg #(CFG_STORE) cfg (
            .clk(clk), .ws(ws_e), .wa(wa_e), .wd(wd_e),
            .cur_state(st[e]), .nxt_state(nxt),
            .syms(syms), .edges_out(edges), .actions(actions), .periods(periods),
            .cntw(cntw), .shiftw(shiftw));
        pb_engine #(N_STATES) eng (
            .clk(clk), .rst_n(rst_n), .running(running[e]),
            .lvl(lvl), .rise(rise), .fall(fall),
            .syms(syms), .edges(edges), .actions(actions), .periods(periods),
            .cntw(cntw), .shiftw(shiftw),
            .tx_we(tx_we && tx_eng == e), .tx_data(tx_data),
            .rx_re(rx_re && rx_eng == e),
            .flag_we(flag_we && flag_eng == e), .flag_val(flag_val),
            .clr(clr), .cap(capv[e]),
            .state(st[e]), .nxt_state(nxt),
            .drv_en(drv_en[e]), .drv_pin(drv_pin[e]), .drv_val(drv_val[e]), .outbit(outb[e]),
            .irq(eirq[e]), .rx_head(rxh[e]), .rx_cnt(rxc[e]), .tx_cnt(txc[e]),
            .badstate(badstate[e]), .underflow(underflow[e]), .overflow(overflow[e]));
      end else begin : g_off
        assign running[e] = 1'b0;
        assign st[e] = 5'd0; assign drv_en[e] = 1'b0; assign drv_pin[e] = 3'd0; assign drv_val[e] = 2'd0;
        assign outb[e] = 1'b1; assign eirq[e] = 1'b0; assign rxh[e] = 16'd0;
        assign rxc[e] = 3'd0; assign txc[e] = 3'd0; assign capv[e] = 16'd0;
        assign badstate[e] = 1'b0; assign underflow[e] = 1'b0; assign overflow[e] = 1'b0;
      end
    end
  endgenerate

  assign dbg_state = {st[3], st[2], st[1], st[0]};
  assign rx_data   = rxh[rx_eng];
  assign rx_valid  = rxc[rx_eng] != 3'd0;
  assign rx_count  = rxc[rx_eng];
  assign cap_data  = capv[rx_eng];
  assign rx_counts = {rxc[3], rxc[2], rxc[1], rxc[0]};
  assign tx_counts = {txc[3], txc[2], txc[1], txc[0]};

  always @* begin
    case (rd_addr)
      11'h410: rd_data = {12'd0, eng_en};
      11'h411: rd_data = {8'd0, lane_en};
      11'h412: rd_data = crc;
      11'h413: rd_data = {14'd0, dbg_eng};
      default: rd_data = 16'd0;
    endcase
  end

  // state-changed pulse for the DBG pin
  reg [4:0] dbg_prev;
  always @(posedge clk) dbg_prev <= st[dbg_eng];
  assign dbg = st[dbg_eng] != dbg_prev;
  assign tx_ready  = txc[tx_eng] < 3'd4;
  assign rxf_ne    = (rxc[0] != 0) || (rxc[1] != 0) || (rxc[2] != 0) || (rxc[3] != 0);
  assign txf_e     = (eng_en[0] && txc[0] == 0) || (eng_en[1] && txc[1] == 0) ||
                     (eng_en[2] && txc[2] == 0) || (eng_en[3] && txc[3] == 0);

  // ---- IRQ (highest engine wins the source latch) and lane errors ---------
  integer k;
  always @(posedge clk) begin
    if (!rst_n) begin
      irq <= 1'b0; irq_src <= 7'd0; lane_err <= 1'b0;
    end else begin
      if (clr) begin irq <= 1'b0; lane_err <= 1'b0; end
      for (k = 0; k < 4; k = k + 1) begin
        if (eirq[k]) begin irq <= 1'b1; irq_src <= {k[1:0], st[k]}; end
        if (drv_en[k] && lcfg[drv_pin[k]][4:3] != k[1:0]) lane_err <= 1'b1;
      end
    end
  end

  // ---- lanes ------------------------------------------------------------
  // val: 0, 1 or 2 (released). dreg: drive_reg for lanes bound to TX_SHIFT_MSB.
  // Mode 1 is push-pull, modes 2 and 3 open-drain, mode 0 input.
  generate
    for (l = 0; l < 8; l = l + 1) begin : g_lane
      wire [1:0] mode = lcfg[l][1:0];
      wire       pp   = mode == 2'd1;
      wire       od   = mode[1];
      wire       srct = lcfg[l][2];
      wire [1:0] own  = lcfg[l][4:3];
      wire       init = lcfg[l][5];
      wire       hit  = drv_en[own] && drv_pin[own] == l;
      reg  [1:0] val;
      reg        dreg;

      always @(posedge clk) begin
        if (!rst_n) begin
          val <= 2'd2; dreg <= 1'b1;
        end else if (!running[own]) begin
          val <= pp ? {1'b0, init} : 2'd2;
          dreg <= 1'b1;
        end else if (hit) begin
          if (srct) dreg <= (drv_val[own] != 2'd0);
          else      val  <= (drv_val[own] == 2'd3) ? {1'b0, outb[own]} : drv_val[own];
        end
      end

      wire [1:0] v = !running[own] ? (pp ? {1'b0, init} : 2'd2)
                   : srct ? {1'b0, outb[own] & dreg} : val;
      assign lane_oe[l]  = lane_en[l] && ((pp && v != 2'd2) || (od && v == 2'd0));
`ifdef FORMAL
      // a lane whose owner is stopped shows its stopped value: INIT if push-pull, else released;
      // a disabled lane never drives
      always @* begin
        if (!running[own] && lane_en[l]) assert (lane_oe[l] == pp && (!pp || lane_out[l] == init));
        if (!lane_en[l]) assert (!lane_oe[l]);
      end
`endif
      assign lane_out[l] = lane_en[l] && pp && v == 2'd1;
    end
  endgenerate
endmodule
