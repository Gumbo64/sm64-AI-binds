#!/usr/bin/env python3
import sys, json, time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc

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

bridges = json.loads((OUT / "hub_bridges_2f.json").read_text())
_, m2 = jc.load_m64(str(ROOT / "runs/pass2_compile/milestone2_v000_v073_78star_jp.m64"))
_, p73 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v073.m64"))
_, p74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))
_, p76 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v076.m64"))
_, p82 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v082.m64"))
_, p83 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v083.m64"))
_, p84 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v084.m64"))
_, p85 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v085.m64"))
_, p86 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v086.m64"))
_, s1_88 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-1/v088_opt.m64"))

gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)

def find_course_start(prev_pads, cur_pads, target_lv):
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in prev_pads: g.step_game(p)
    seg = cur_pads[len(prev_pads):]
    for k, p in enumerate(seg):
        g.step_game(p)
        if s.level == target_lv:
            return k + 1, seg[k+1:]
    return None, None

k83, c83 = find_course_start(p82, p83, 10)
k84, c84 = find_course_start(p83, p84, 10)
k85, c85 = find_course_start(p84, p85, 10)
k86, c86 = find_course_start(p85, p86, 10)
k88, c88 = find_course_start(p86, s1_88, 11)
c76 = p76[130976:]
print(f"Course lens: c83={len(c83)} c84={len(c84)} c85={len(c85)} c86={len(c86)} c76={len(c76)} c88={len(c88)}", flush=True)

# 1. Test Bridge 2 (SL -> Tiny THI) + c76 on p86 (no RAM hack first, see what happens!)
# Note: on p86, thi=0x7f, so Act Select in L13A2 selects Act 1 if we just press A (same as thi=0x00!).
# Wait: does c76 press right/left or just A? Let's inspect c76[:50]!
print("c76[:45] non-zero:", [(i, p.button, p.stick_x, p.stick_y) for i, p in enumerate(c76[:45]) if p.button or p.stick_x or p.stick_y], flush=True)
g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in p86: g.step_game(p)
for p in bridges["sl_to_tiny_thi"]["pads"]: g.step_game(jc.GamePad(*p))
print(f"After Bridge 2 (from p86): lv={s.level}A{s.area} thi={s.course_stars[12]:#04x} rng={s.rng:#06x} IDX={IDX[s.rng]}", flush=True)
for i, p in enumerate(c76):
    g.step_game(p)
    if i in (40, 100, 300, 600, len(c76)-1):
        print(f"  c76[{i}]: lv={s.level}A{s.area} act={s.action:#x} pos={[round(x,1) for x in s.pos]} thi={s.course_stars[12]:#04x}", flush=True)

# 2. Test Bridge 3 (THI -> WDW) + c88 on p76 (where wdw==0x00 naturally!)
print("c88[:45] non-zero:", [(i, p.button, p.stick_x, p.stick_y) for i, p in enumerate(c88[:45]) if p.button or p.stick_x or p.stick_y], flush=True)
g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in p76: g.step_game(p)
for p in bridges["thi_to_wdw"]["pads"]: g.step_game(jc.GamePad(*p))
print(f"After Bridge 3 (from p76): lv={s.level}A{s.area} wdw={s.course_stars[10]:#04x} rng={s.rng:#06x} IDX={IDX[s.rng]}", flush=True)
for i, p in enumerate(c88):
    g.step_game(p)
    if i in (40, 100, 300, len(c88)-1):
        print(f"  c88[{i}]: lv={s.level}A{s.area} act={s.action:#x} pos={[round(x,1) for x in s.pos]} wdw={s.course_stars[10]:#04x}", flush=True)

# 3. Inspect V084 (SL:S2) & V086 (SL:S4) & V085 (SL:S3) pre-star frames for high-t/f snow-dial wait spots!
for name, base, cur in [("V084", p83, p84), ("V085", p84, p85), ("V086", p85, p86)]:
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in base: g.step_game(p)
    seg = cur[len(base):]
    # Find when star is collected (sl mask changes) and trace the 150 frames before it
    sl0 = s.course_stars[9]
    star_k = None
    trace = []
    for k, p in enumerate(seg):
        r0 = s.rng
        g.step_game(p)
        dt = (IDX[s.rng] - IDX[r0]) % 65114
        trace.append((k, s.level, s.area, s.action, tuple(round(x, 1) for x in s.pos), dt, s.course_stars[9]))
        if s.course_stars[9] != sl0 and star_k is None:
            star_k = k
    print(f"\n=== {name} (len={len(seg)}, star_k={star_k}, sl {sl0:#04x}->{s.course_stars[9]:#04x}) ===", flush=True)
    if star_k:
        for row in trace[max(0, star_k - 140):star_k + 5:10]:
            k, lv, ar, act, pos, dt, slm = row
            print(f"  k={k:4d} L{lv}A{ar} act={act:#010x} pos={pos} dt={dt:3d}", flush=True)
