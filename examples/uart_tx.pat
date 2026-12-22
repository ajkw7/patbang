; UART TX 8N1, 115200 baud. The host pushes one word per byte: (byte << 1) | 0x200
; (start bit 0 at bit 0, stop bit 1 at bit 9); the shift register sends LSB first.
.engine 3
.lane   TX = P1 push_pull tx_shift_msb init=1
.period T_BIT = 1/115200
.txshift width=10 lsb_first fill=1

IDLE: on !txf_empty      -> BIT  do pop_tx, tmr=T_BIT, cnt=10   ; start bit goes out now
BIT:  on tmr0 & cnt_last -> IDLE do sout, cnt--                 ; stop bit done, line idles high
      on tmr0            -> BIT  do sout, tmr=T_BIT, cnt--
