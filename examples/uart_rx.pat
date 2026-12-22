; UART RX 8N1, 115200 baud (periods in seconds; patasm converts for the clock)
.engine 0
.lane   RX = P0 input
.period T_BIT = 1/115200, T_HALF = 1/230400
.rxshift width=8 lsb_first

IDLE:  on fall(RX)        -> START do tmr=T_HALF
START: on tmr0 & !RX      -> BIT   do tmr=T_BIT, cnt=8
       on tmr0 &  RX      -> IDLE                      ; false start
BIT:   on tmr0 & cnt_last -> STOP  do sample RX, tmr=T_BIT, cnt--
       on tmr0            -> BIT   do sample RX, tmr=T_BIT, cnt--
STOP:  on tmr0 &  RX      -> IDLE  do push_rx
       on tmr0 & !RX      -> IDLE  do irq              ; framing error
