; I2C master, 100 kHz (400 kHz: T_SS = 1.5us, T_HQ = 0.5us, T_HD = 400ns, T_LO = 1.1us)
; TX word {START, D7..D0, A, STOP}; RX word {D7..D0, A}
.engine 2
.lane   SCL = P2 open_drain action
.lane   SDA = P3 open_drain tx_shift_msb
.period T_SS = 6us, T_HQ = 2.5us, T_HD = 400ns, T_LO = 4.6us
.txshift width=11 msb_first fill=1
.rxshift width=9  msb_first

IDLE: on !txf_empty & !rxf_full -> CHK do pop_tx
CHK:  on txs_msb   -> RS0  do tmr=T_LO                      ; START: full low time, SDA rises
      on always    -> LO   do sout, cnt=9, tmr=T_LO
RS0:  on tmr0      -> RS1  do drive SCL=release, tmr=T_SS
RS1:  on tmr0      -> RS2  do drive SDA=0, tmr=T_SS          ; START
RS2:  on tmr0      -> RS3  do drive SCL=0, sout, tmr=T_HD
RS3:  on tmr0      -> LO   do drive SDA=1, cnt=9, tmr=T_LO
LO:   on tmr0      -> HI   do drive SCL=release, tmr=T_HQ
HI:   on tmr0      -> HI2  do sample SDA, tmr=T_HQ
HI2:  on tmr0      -> HOLD do drive SCL=0, cnt--, tmr=T_HD
HOLD: on tmr0 & cnt0 -> END do sout, tmr=T_LO
      on tmr0      -> LO   do sout, tmr=T_LO
END:  on txs_msb   -> SP1  do push_rx, drive SDA=0, tmr=T_LO ; STOP requested
      on always    -> IDLE do push_rx                        ; SCL held low
SP1:  on tmr0      -> SP2  do drive SCL=release, tmr=T_SS
SP2:  on tmr0      -> IDLE do drive SDA=1                    ; STOP
