#!/usr/bin/env python3
"""Sweep the L10A2 entry rng (master gt phase kept) for the OLD V081 inputs; success = same coins at checkpoints and (L6A2, sl 0x50, 91 stars) at the end.
Usage: sweep_v081_entry_rng.py <lo_idx> <hi_idx> <out.tsv>   (idx = position in the 65114 rng cycle)"""
import sys, struct
sys.path.insert(0,"/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core as jc
R="/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/"
def rstep(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x; s1 = (s0 >> 1) ^ 0xFF80
    return ((0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)) & 0xFFFF
REV={};x=0
for i in range(65114): REV[i]=x;x=rstep(x)
lo,hi,outp=int(sys.argv[1]),int(sys.argv[2]),sys.argv[3]
gen=jc.SM64GameGenerator.from_file(jc.JP_ROM)
_,m=jc.load_m64(R+"runs/pass2_compile/master_pass2_120star_jp_2fv7.m64")
g=gen.create_game(); s=jc.FastState(g,jc.JP)
for p in m[:106633]: g.step_game(p)
snap=jc.dump_mutable(gen,g)
pads=m[106633:108100]
ref=[]
for p in pads:
    g.step_game(p); ref.append(s.coins)
    if s.level==6 and s.action==0x1926 and s.area==2: break
N=len(ref); CK=[i for i in (726,760,800,900,1000,1100,1200,1300) if i<N]
out=open(outp,"a")
for idx in range(lo,hi):
    jc.restore_mutable(gen,g,snap)
    jc.write_bytes(g,jc.JP["gRandomSeed16"],struct.pack("<H",REV[idx]))
    ok=True; fi=-1
    for i,p in enumerate(pads[:N]):
        g.step_game(p)
        if i in CK and s.coins!=ref[i]: ok=False; fi=i; break
    res=(s.level,s.area,s.course_stars[9],s.stars)
    full=ok and res==(6,2,0x50,91)
    out.write(f"{idx}\t{REV[idx]:04x}\t{int(full)}\t{fi}\t{res}\n"); out.flush()
