; 1-Wire master, standard speed. One TX word per byte: (byte << 1) | reset, sent
; LSB first; reset = 1 sends a reset pulse and samples presence first. Every slot
; also samples the line, so writing 0xFF reads a byte. RX word: [0] presence
; (0 = device answered; 1 if no reset), [8:1] the byte read (meaningful when writing 0xFF).
.engine 3
.lane   DQ = P1 open_drain action
.period A = 6us, B = 9us, C = 55us, D = 480us
.txshift width=9 lsb_first fill=1
.rxshift width=9 lsb_first

IDLE: on !txf_empty & !rxf_full -> CHK do pop_tx, cnt=8
CHK:  on txs_msb   -> RST  do drive DQ=0, tmr=D            ; reset: 480 us low
      on always    -> SLOT do sample DQ, sout              ; no reset: presence bit reads 1
RST:  on tmr0      -> PW1  do drive DQ=release, tmr=C
PW1:  on tmr0      -> PW2  do tmr=B
PW2:  on tmr0      -> PS   do tmr=A
PS:   on tmr0      -> PR   do sample DQ, tmr=D             ; presence at 70 us
PR:   on tmr0      -> SLOT do sout                         ; recovery, then bit 0
SLOT: on always    -> S1   do drive DQ=0, tmr=A            ; slot starts: 6 us low
S1:   on tmr0 & txs_msb -> S2 do drive DQ=release, tmr=B   ; write 1 or read
      on tmr0      -> Z1   do tmr=C                        ; write 0: stay low 61 us
Z1:   on tmr0      -> S2   do drive DQ=release, tmr=B
S2:   on tmr0      -> S3   do sample DQ, tmr=C             ; 15 us after slot start (write 1, read)
S3:   on tmr0 & cnt_last -> DONE do sout, cnt--
      on tmr0      -> SLOT do sout, cnt--
DONE: on always    -> IDLE do push_rx
