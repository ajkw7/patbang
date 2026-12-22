; PS/2 RX (device to host): sample DATA on each CLK fall, 11 bits per frame.
; RX word, LSB first: [0] start, [8:1] data, [9] odd parity, [10] stop.
; A clock gap over 1.5 ms mid-frame resynchronises and raises IRQ.
.engine 3
.lane   CLK = P0 input filter=2
.lane   DAT = P1 input
.period T_TO = 1.5ms
.rxshift width=11 lsb_first

IDLE: on fall(CLK) -> BIT  do sample DAT, cnt=10, tmr=T_TO     ; start bit
BIT:  on fall(CLK) -> CHK  do sample DAT, cnt--, tmr=T_TO
      on tmr0      -> IDLE do irq                              ; lost clock
CHK:  on cnt0      -> IDLE do push_rx
      on always    -> BIT
