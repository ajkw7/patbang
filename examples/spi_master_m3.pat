; SPI master mode 3 (CPOL 1, CPHA 1), SCLK = f_clk/4: mode 1 with SCLK inverted. MOSI and MISO change on the
; falling (leading) edge, both sides sample on the rising edge.
.engine 1
.lane   SCLK = P4 push_pull action       init=1
.lane   MOSI = P5 push_pull tx_shift_msb init=0
.lane   MISO = P6 input
.lane   CS_N = P7 push_pull action       init=1
.txshift width=8 msb_first fill=1
.rxshift width=8 msb_first
.sample_delay 2                           ; host-calibrated, 0-3

IDLE:  on !txf_empty & !rxf_full -> CSW   do pop_tx, cnt=8, drive CS_N=0
CSW:   on always    -> FIRST                              ; CS_N setup
FIRST: on always    -> LEAD  do drive SCLK=0              ; first leading edge: D7 already on MOSI
LEAD:  on always    -> TRAIL
TRAIL: on cnt_last  -> DONE  do drive SCLK=1, sample MISO, cnt--, push_rx
       on always    -> L2    do drive SCLK=1, sample MISO, cnt--
L2:    on always    -> NEXT
NEXT:  on always    -> LEAD  do drive SCLK=0, sout        ; later leading edges shift MOSI
DONE:  on !txf_empty & !rxf_full -> FIRST do pop_tx, cnt=8
       on !host_flag -> IDLE do drive CS_N=1
