; SPI master mode 2 (CPOL 1, CPHA 0), SCLK = f_clk/4: mode 0 with SCLK inverted
.engine 1
.lane   SCLK = P4 push_pull action       init=1
.lane   MOSI = P5 push_pull tx_shift_msb init=0
.lane   MISO = P6 input
.lane   CS_N = P7 push_pull action       init=1
.txshift width=8 msb_first fill=1
.rxshift width=8 msb_first
.sample_delay 2                           ; host-calibrated, 0-3

IDLE: on !txf_empty & !rxf_full -> L2   do pop_tx, cnt=8, drive CS_N=0   ; L2 gives CS_N setup
RISE: on always    -> H2   do drive SCLK=0, sample MISO
H2:   on always    -> FALL
FALL: on cnt_last  -> DONE do drive SCLK=1, sout, cnt--, push_rx
      on always    -> L2   do drive SCLK=1, sout, cnt--
L2:   on always    -> RISE
DONE: on !txf_empty & !rxf_full -> RISE do pop_tx, cnt=8   ; back-to-back
      on !host_flag -> IDLE do drive CS_N=1                ; flag set: hold CS_N low
