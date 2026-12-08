#!/usr/bin/env python3
"""Reroll solve of the pinned SL visit V081 (100c + S5) from the REAL entry state (no RNG dial).
Model = the working V081 (master_pass2_120star_jp_2fv7 from L10A1). Hill-climb on the length of the prefix that matches the
model's object events (coin count, Moneybag/coin object positions, Mario position); perturb inputs 10..150 frames before the
first mismatch (small stick changes / one-frame button toggles), keep any change that extends the match, repeat.
env: BASE (m64 giving the real entry up to L10A2), L10A2 (frame), SEED, TLIM, OUT (json), WAIT (optional extra64)"""
import sys, os, json, time, random, struct
sys.path.insert(0,"/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0,"/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/old_star_opt/tas120-explorer/2f_exact_rng")
import jp_core as jc
from sm64_binds import GamePad
from apply_v081_exact import build_v081_from_l10a2
R="/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/"
BASE=os.environ.get("BASE",R+"runs/juggle/inv/thi4_port/best_thi4us.m64"); L10A2=int(os.environ.get("L10A2","106336"))
SEED=int(os.environ.get("SEED","1")); TLIM=float(os.environ.get("TLIM","600")); OUT=os.environ["OUT"]
rnd=random.Random(SEED)
gen=jc.SM64GameGenerator.from_file(jc.JP_ROM)
_,m=jc.load_m64(R+"runs/pass2_compile/master_pass2_120star_jp_2fv7.m64")
_,b=jc.load_m64(BASE)

def pool_sig(s):
    out={}
    pool=s.A["gObjectPool"]
    for i in range(240):
        oa=pool+i*0x260
        if not (jc.read_u16(s.base,oa+0x74)&1): continue
        it=jc.read_u32(s.base,oa+0x130)
        if it in (0x8000,0x10,0x8):
            out[i]=(it,jc.read_f32(s.base,oa+0xA0),jc.read_f32(s.base,oa+0xA8))
    return sorted(out.values())
SIGEVERY=3
FREE_AFTER=int(os.environ.get('FREE_AFTER','640')); COIN_SLACK=int(os.environ.get('COIN_SLACK','0')); PATH_TOL=int(os.environ.get('PATH_TOL','60'))
def sig(s,f):
    return (s.coins,s.stars,s.level,tuple(round(v) for v in s.pos), pool_sig(s) if f%SIGEVERY==0 else None)
def same(a,c,f=0):
    if f>=FREE_AFTER:
        return a[0]>=c[0]-COIN_SLACK and a[1]>=c[1] and a[2]==c[2] and max(abs(a[3][k]-c[3][k]) for k in range(3))<=PATH_TOL
    if a[0]!=c[0] or a[1]!=c[1] or a[2]!=c[2]: return False
    if max(abs(a[3][k]-c[3][k]) for k in range(3))>25: return False
    if a[4] is not None and c[4] is not None:
        if len(a[4])!=len(c[4]): return False
        for v,w in zip(a[4],c[4]):
            if v[0]!=w[0] or abs(v[1]-w[1])>6 or abs(v[2]-w[2])>6: return False
    return True

# model: master from L10A1 entry
g=gen.create_game(); s=jc.FastState(g,jc.JP)
for p in m[:106633]: g.step_game(p)
i=106633
while not (s.level==10 and s.area==1): g.step_game(m[i]); i+=1
ML1=i
mpads=list(m[ML1:ML1+1400])
model=[]
for f,p in enumerate(mpads):
    g.step_game(p); model.append(sig(s,f))
    if s.level==6 and s.area==2 and s.action==0x1926: break
NM=len(model); mpads=mpads[:NM]
print("model course frames",NM,flush=True)

# real entry
g=gen.create_game(); s=jc.FastState(g,jc.JP)
for p in b[:L10A2]: g.step_game(p)
ap,gtw,_=build_v081_from_l10a2(s.gt, extra64=int(os.environ.get("WAIT","0")))
ap=ap[:len(ap)-1380]
for p in ap: g.step_game(GamePad(*p))
assert s.level==10 and s.area==1, (s.level,s.area)
print("entry L10A1 rng",hex(s.rng),"gt%64",s.gt%64,"wait",gtw,flush=True)
S0=jc.dump_mutable(gen,g)
cur=[tuple(p) for p in [(p.button,p.stick_x,p.stick_y) for p in mpads]]
if os.environ.get('INIT'):
    cur=[tuple(p) for p in json.load(open(os.environ['INIT']))['pads']]

SNAPK=10
def replay(pads,start_snap,start_f,upto):
    """replay pads from start_f using snapshot; return first mismatch frame (or None), snaps dict"""
    jc.restore_mutable(gen,g,start_snap)
    snaps={}
    for f in range(start_f,min(upto,len(pads))):
        if f%SNAPK==0: snaps[f]=jc.dump_mutable(gen,g)
        g.step_game(GamePad(*pads[f]))
        c=sig(s,f)
        if not same(c,model[f],f): return f,snaps
        if s.level==6 and s.area==2 and s.action==0x1926 and f>1000: return None,snaps
    return None,snaps

def mismatch_from(pads,snap,sf):
    f,sn=replay(pads,snap,sf,NM); return f,sn
fd,snaps=mismatch_from(cur,S0,0); snaps[0]=S0
print("initial first mismatch",fd,flush=True)
best_fd=fd if fd is not None else NM; tries=0; t0=time.time(); hist=[]
while best_fd<NM and time.time()-t0<TLIM:
    back=rnd.randint(8,150); j=max(0,best_fd-back)
    cand=list(cur); nch=rnd.choice((1,1,2,3))
    for _ in range(nch):
        jj=min(len(cand)-1,j+rnd.randint(0,min(back,25)))
        bt,sx,sy=cand[jj]
        r=rnd.random()
        if r<0.55: sx=max(-127,min(127,sx+rnd.randint(-12,12))); sy=max(-127,min(127,sy+rnd.randint(-12,12)))
        elif r<0.75: bt=bt^0x8000
        elif r<0.85: bt=bt^0x2000
        else: sx=max(-127,min(127,sx+rnd.choice((-3,-2,-1,1,2,3)))); sy=max(-127,min(127,sy+rnd.choice((-3,-2,-1,1,2,3))))
        cand[jj]=(bt,sx,sy)
    k=(j//SNAPK)*SNAPK
    if k not in snaps: k=max(x for x in snaps if x<=j)
    tries+=1
    f2,sn2=replay(cand,snaps[k],k,NM)
    nf=f2 if f2 is not None else NM
    if nf>best_fd:
        cur=cand; best_fd=nf
        for kk,v in sn2.items(): snaps[kk]=v
        for kk in [x for x in snaps if x>nf]: pass
        hist.append((best_fd,tries,round(time.time()-t0)))
        print(f"  match extended to {best_fd} after {tries} tries ({time.time()-t0:.0f}s)",flush=True)
        json.dump(dict(best_fd=best_fd,tries=tries,pads=cur,hist=hist),open(OUT,"w"))
print("DONE best_fd",best_fd,"of",NM,"tries",tries,flush=True)
json.dump(dict(best_fd=best_fd,tries=tries,pads=cur,hist=hist),open(OUT,"w"))
