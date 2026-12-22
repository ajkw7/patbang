; SWD PHY (flexibility test: written on the frozen RTL). Clocks SWCLK at 1 MHz and
; moves 16 bits per FIFO word on SWDIO, LSB first, both ways at once: each TX bit
; is driven while SWCLK is low (1 = released, so the target can drive), and SWDIO
; is sampled at every falling edge into RX. The host builds requests, turnarounds,
; ACK and parity in software (tools/patbang/swd.py). SWDIO needs a pull-up.
.engine 2
.lane   SWCLK = P2 push_pull action init=0
.lane   SWDIO = P3 open_drain tx_shift_msb
.period T_HALF = 500ns
.txshift width=16 lsb_first fill=1
.rxshift width=16 lsb_first

IDLE: on !txf_empty & !rxf_full -> LOW  do pop_tx, cnt=16, tmr=T_HALF   ; bit 0 already on SWDIO
LOW:  on tmr0            -> HIGH do drive SWCLK=1, tmr=T_HALF           ; target samples and drives here
HIGH: on tmr0 & cnt_last -> END  do drive SWCLK=0, sample SWDIO, sout, cnt--
      on tmr0            -> LOW  do drive SWCLK=0, sample SWDIO, sout, cnt--, tmr=T_HALF
END:  on !txf_empty & !rxf_full -> LOW do push_rx, pop_tx, cnt=16, tmr=T_HALF
      on always          -> IDLE do push_rx                             ; clock stops low
