; WS2812 (NeoPixel) TX, 800 kHz. The host pushes one byte per word, GRB order,
; MSB first; an empty FIFO after a byte ends the frame with a 60 us latch.
.engine 3
.lane   DOUT = P1 push_pull action init=0
.period T0H = 400ns, T0L = 850ns, T1L = 450ns, T_RES = 60us
.txshift width=8 msb_first fill=1

IDLE:  on !txf_empty      -> HI    do pop_tx, cnt=8, drive DOUT=1, tmr=T0H
HI:    on tmr0 & txs_msb  -> H1    do tmr=T0H                     ; a 1 stays high 800 ns
       on tmr0            -> LO    do drive DOUT=0, tmr=T0L
H1:    on tmr0            -> LO    do drive DOUT=0, tmr=T1L
LO:    on tmr0 & cnt_last -> NEXT  do sout, cnt--
       on tmr0            -> HI    do sout, cnt--, drive DOUT=1, tmr=T0H
NEXT:  on !txf_empty      -> HI    do pop_tx, cnt=8, drive DOUT=1, tmr=T0H
       on always          -> LATCH do tmr=T_RES
LATCH: on tmr0            -> IDLE
