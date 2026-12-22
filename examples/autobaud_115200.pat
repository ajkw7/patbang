; Auto-baud, 115200 baud candidate: load autobaud_9600/19200/57600/115200.pat together.
; All four engines listen to P0; the host sends 0x55 and keeps the engine that receives it.
.engine 3
.lane   RX = P0 shared                    ; engine 0 owns P0
.period T_BIT = 1/115200, T_HALF = 1/230400
.rxshift width=8 lsb_first

IDLE:  on fall(RX)        -> START do tmr=T_HALF
START: on tmr0 & !RX      -> BIT   do tmr=T_BIT, cnt=8
       on tmr0 &  RX      -> IDLE
BIT:   on tmr0 & cnt_last -> STOP  do sample RX, tmr=T_BIT, cnt--
       on tmr0            -> BIT   do sample RX, tmr=T_BIT, cnt--
STOP:  on tmr0 &  RX      -> IDLE  do push_rx
       on tmr0 & !RX      -> IDLE                       ; framing error: wrong rate
