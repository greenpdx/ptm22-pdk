* P0 check: a 22 nm PTM HP inverter chain, FO4 delay and leakage
.include 22nm_hp.pm
.param vdd=0.8 wn=90n wp=135n
.subckt inv a y vdd vss mult=1
mn y a vss vss nmos l=22n w='wn*mult'
mp y a vdd vdd pmos l=22n w='wp*mult'
.ends
vdd vdd 0 'vdd'
vin in 0 pulse(0 'vdd' 50p 10p 10p 300p 600p)
x1 in  a  vdd 0 inv mult=1
x2 a   b  vdd 0 inv mult=4
x3 b   c  vdd 0 inv mult=16
x4 c   d  vdd 0 inv mult=64
x5 d   e  vdd 0 inv mult=256
.tran 0.5p 1.2n
.control
run
meas tran tphl trig v(a) val=0.4 rise=1 targ v(b) val=0.4 fall=1
meas tran tplh trig v(a) val=0.4 fall=1 targ v(b) val=0.4 rise=1
let fo4=(tphl+tplh)/2
print fo4
op
print -i(vdd)
.endc
.end
