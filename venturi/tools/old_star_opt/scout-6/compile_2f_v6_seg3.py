#!/usr/bin/env python3
"""Compile 2F v5 Segment 3 (#380 Option A) atop v6_seg2_to_v081.json (110,073f, sl=0x50, exit=0x557d IDX=21,956):
  V085->V083->V084->V082->V086(sl_walks[0..50]) -> WDWx4 (#356 V087+V088+V089+V090)
  -> 0..3x in-place gp46 (-80t each, 0.000 drift!) at L6A2 landing f=157 -> v091_wide_slots[0..53]
  -> LIVE #331 V091 (0x9568) -> V092 (770f) -> EXACT 0xd5f4!
"""
import sys, json, time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/scout-1/v094_exact_and_subzero"))
import jp_core as jc
from sm64_binds import GamePad
from apply_v087_v088_fast import _load_pkg as load_8788
from apply_v075_fast import _load_pkg as load75

NEUT = GamePad(0, 0, 0)

def rstep(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x; s1 = (s0 >> 1) ^ 0xFF80
    return ((0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)) & 0xFFFF

IDX = {}
_x = 0
for _i in range(65114):
    IDX[_x] = _i
    _x = rstep(_x)

def to_tuples(seq):
    return [(p.button, p.stick_x, p.stick_y) for p in seq]

t0 = time.time()
gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
seg1 = json.loads((OUT / "v5_seg1_to_v077.json").read_text())
seg2 = json.loads((OUT / "v6_seg2_to_v081.json").read_text())
sl_walks = json.loads((OUT / "sl_cheap_dust_walks.json").read_text())
v091_slots_all = json.loads((OUT / "v091_wide_slots.json").read_text())["slots"]
v091_slots_all.sort(key=lambda x: x["extra_frames"])
v091_pkg = json.loads((ROOT / "runs/old_star_opt/scout-6/v091_exact_rng/v091_exact_rng_package.json").read_text())
v091_course = [tuple(p) for p in v091_pkg["course_pads"]]
slot_by_ticks = {}
for sl in v091_slots_all:
    t = int(sl["ticks"])
    if t not in slot_by_ticks or sl["extra_frames"] < slot_by_ticks[t]["extra_frames"]:
        slot_by_ticks[t] = sl
print(f"Unique v091 slot ticks ({len(slot_by_ticks)}): {sorted(slot_by_ticks.keys())[:15]} ... {sorted(slot_by_ticks.keys())[-10:]}", flush=True)

pkg87 = load_8788()
h87_gp = pkg87["_h87"]; c87_gp = pkg87["_c87"]; p88_gp = pkg87["_p88"]
gp46_t = to_tuples(load75()["_gp"])

_, anchor = jc.load_m64(seg1["anchor_path"])
_, p81 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v081.m64"))
_, p82 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v082.m64"))
_, p83 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v083.m64"))
_, p84 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v084.m64"))
_, p85 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v085.m64"))
_, p86 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v086.m64"))
_, p88_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v088.m64"))
_, p89_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v089.m64"))
_, p90_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
_, p91_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v091.m64"))
_, p92_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v092.m64"))

wk0 = [tuple(p) for p in sl_walks[0]["pads"]]
c82_t = [(0,0,0)] + to_tuples(p82[len(p81):])
v82_base = wk0 + c82_t
v83_base = to_tuples(p83[len(p82):])
v84_base = to_tuples(p84[len(p83):])
v85_base = to_tuples(p85[len(p84):])
v86_base = to_tuples(p86[len(p85):])
c86 = p86[len(p85) + 250:]
v89_t = to_tuples(p89_ch[len(p88_ch):])
v90_t = to_tuples(p90_ch[len(p89_ch):])
v92_t = to_tuples(p92_ch[len(p91_ch):])


g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor: g.step_game(p)
for p in seg1["pads"]: g.step_game(GamePad(*p))
for p in seg2["pads"]: g.step_game(GamePad(*p))
snap_seg2 = jc.dump_mutable(gen, g)
import itertools, os
LAND_F = 157
def popc(x): return bin(x).count("1")
def run_block(pads, need_new_bit=True):
    m0 = s.course_stars[9]
    for p in pads: g.step_game(p if isinstance(p, GamePad) else GamePad(*p))
    return (s.level == 6 and s.area==2 and s.action == 0x1926 and s.action_timer == 2 and popc(s.course_stars[9]) == popc(m0)+1)
def post90_info():
    """run V087..V090, return (v87_o, v88_o, rem) or None; state left at post-V090."""
    ok87 = False; v87_o = []
    for p in list(h87_gp) + list(c87_gp) + [NEUT]*5:
        g.step_game(p); v87_o.append(p)
        if s.level == 6 and s.area == 2 and s.course_stars[10] == 0x04 and s.action in (0x1926, 0x1928, 0x192b, 0x192d): ok87 = True; break
    if not ok87: return None
    ok88 = False; v88_o = []
    for p in list(p88_gp) + [NEUT]*6:
        g.step_game(p); v88_o.append(p)
        if s.level == 6 and s.area == 2 and s.course_stars[10] == 0x05 and s.action in (0x1926, 0x1928, 0x192b, 0x192d): ok88 = True; break
    if not ok88: return None
    while s.action_timer < 2: g.step_game(NEUT); v88_o.append(NEUT)
    for p in v89_t + v90_t: g.step_game(GamePad(*p))
    if not (s.level == 6 and s.course_stars[10] == 0x2d and s.action == 0x1926 and s.action_timer == 2): return None
    return v87_o, v88_o, (IDX[0x9568] - IDX[s.rng]) % 65114
import random
walks=[[tuple(p) for p in w["pads"]] for w in sl_walks]
nw=len(walks)
def blk82(wi): return (walks[wi] if wi>=0 else wk0)+c82_t
def blk86(wi):
    # returns pads (walk + c86 up to exit) executed live; base if wi<0
    if wi<0: return list(v86_base)
    out=list(walks[wi])
    for p in out: g.step_game(GamePad(*p))
    for p in c86:
        g.step_game(p); out.append((p.button,p.stick_x,p.stick_y))
        if s.level==6 and s.action==0x1926 and s.action_timer==2: break
    return out

import glob
cands=[]
for fn in glob.glob(os.environ["S3_GLOB"]): cands+=json.load(open(fn))
cands.sort(key=lambda c:c["est"])
best=None
for c in cands[:int(os.environ.get("NTRY","30"))]:
    perm=c["perm"]; wi2=c["wi2"]; wi6=c["wi6"]
    jc.restore_mutable(gen,g,snap_seg2); blks={}; ok=True
    for nm in perm:
        if nm=='82': b=blk82(wi2); ok=run_block(b)
        elif nm=='86':
            m0=s.course_stars[9]; b=blk86(wi6)
            if wi6<0:
                for p in b: g.step_game(GamePad(*p))
            ok=(s.level==6 and s.area==2 and s.action==0x1926 and s.action_timer==2 and popc(s.course_stars[9])==popc(m0)+1)
        else:
            b={'85':v85_base,'83':v83_base,'84':v84_base}[nm]; ok=run_block(b)
        if not ok: break
        blks[nm]=[tuple(p) for p in b]
    if not ok: continue
    r=post90_info()
    if r is None: continue
    v87_o,v88_o,rem=r
    sl=slot_by_ticks.get(rem-80*c["ng"])
    if sl is None: continue
    hp=[tuple(p) for p in sl["hub_pads"]]
    h91=hp[:LAND_F]+gp46_t*c["ng"]+hp[LAND_F:]
    for p in h91: g.step_game(GamePad(*p))
    if not (s.level==11 and s.area==1 and s.rng==0x9568): print("miss 9568"); continue
    for p in v091_course: g.step_game(GamePad(*p))
    if not (s.level==6 and s.course_stars[10]==0x7d and s.action==0x1926): print("v91 fail"); continue
    pad91=[]
    while s.action_timer<2: g.step_game(NEUT); pad91.append((0,0,0))
    for p in v92_t: g.step_game(GamePad(*p))
    if not (s.level==6 and s.course_stars[10]==0x7f and s.stars==103 and s.action==0x1926 and s.action_timer==2 and s.rng==0xd5f4): print("v92 fail"); continue
    v87_t=to_tuples(v87_o); v88_t=to_tuples(v88_o)
    pads=[]
    for nm in perm: pads+=blks[nm]
    sl_len=len(pads)
    pads+=v87_t+v88_t+list(v89_t)+list(v90_t)+h91+v091_course+pad91+list(v92_t)
    print("VERIFIED",perm,wi2,wi6,"ng",c["ng"],"seg3",len(pads),flush=True)
    if best is None or len(pads)<len(best[0]):
        best=(pads,perm,c,{nm:len(blks[nm]) for nm in perm},len(v87_t),len(v88_t),len(h91)+len(v091_course)+len(pad91))
    break
assert best
pads,perm,c,bl,l87,l88,l91=best
out={"seg3_len":len(pads),"total_frames_after_seg3":seg2["total_frames_after_seg2"]+len(pads),"v074_v092_total":seg1["seg1_len"]+seg2["seg2_len"]+len(pads),
 "exit_rng":"0xd5f4","exit_idx":IDX[0xd5f4],"stars":103,"sl_mask":"0x7f","thi_mask":"0x7f","wdw_mask":"0x7f","sl_order":"->".join("V0"+x for x in perm),
 "splits":{"sl_blocks":bl,"V087_subzero":l87,"V088_direct_us":l88,"V089":len(v89_t),"V090":len(v90_t),"V091_exact":l91,"V092_to_0xd5f4":len(v92_t)},
 "meta":{"perm":perm,"wi2":c["wi2"],"wi6":c["wi6"],"ng":c["ng"],"ef":c["ef"]},"pads":[list(p) for p in pads]}
(OUT/"v6_seg3_to_v092.json").write_text(json.dumps(out))
print("SAVED v6 seg3",len(pads),out["splits"],out["meta"])
