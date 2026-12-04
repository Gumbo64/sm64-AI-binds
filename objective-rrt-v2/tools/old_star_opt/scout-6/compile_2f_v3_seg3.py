#!/usr/bin/env python3
"""Compile v3 Segment 3 (Optimized V086 snow-dial + tight V091 ef<=9 slot -> EXACT 0xd5f4!):
  v3_seg2_to_v081.json (112,057f = -128f vs v2!!, 93*, THI=0x7f, sl=0x71, exit 0x1cbc)
  -> V084 (756f) -> V085 (567f)
  -> Optimized V086@536 (minimal aside_f in (0, 8, 16) + tight return -> SL=0x7f)
  -> LIVE #356 V087 (1,348f) -> LIVE #356 V088 (755f) -> V089 (623f) -> V090 (801f)
  -> LIVE #331 V091 (target ef <= 9 -> 2,100..2,109f, -29..-38f vs v2!)
  -> V092 (770f, 103*, WDW=0x7f, EXACT EXIT 0xd5f4 -> 0 DIAL TICKS ON V094 0xf620)!
"""
import sys, json, math, time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/scout-1/v094_exact_and_subzero"))
import jp_core as jc
from sm64_binds import GamePad
from apply_v087_v088_fast import _load_pkg as load_8788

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

def steer_to(s, tx, tz, mag=127.0):
    yaw = math.atan2(tx - s.pos[0], tz - s.pos[2])
    cam_rad = (s.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    return int(max(-127, min(127, round(-mag * math.sin(rel))))), int(max(-127, min(127, round(mag * math.cos(rel)))))

def to_tuples(seq):
    return [(p.button, p.stick_x, p.stick_y) for p in seq]

t0 = time.time()
gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
seg1 = json.loads((OUT / "v3_seg1_to_v077.json").read_text())
seg2 = json.loads((OUT / "v3_seg2_to_v081.json").read_text())
sl_walks = json.loads((OUT / "sl_cheap_dust_walks.json").read_text())
v091_slots_all = json.loads((OUT / "v091_wide_slots.json").read_text())["slots"]
v091_slots = [sl for sl in v091_slots_all if sl["extra_frames"] <= 23]
v091_slots.sort(key=lambda x: x["extra_frames"])
v091_pkg = json.loads((ROOT / "runs/old_star_opt/scout-6/v091_exact_rng/v091_exact_rng_package.json").read_text())
v091_course = [tuple(p) for p in v091_pkg["course_pads"]]
min_t91 = min(sl["ticks"] for sl in v091_slots)
max_t91 = max(sl["ticks"] for sl in v091_slots)

pkg87 = load_8788()
h87_gp = pkg87["_h87"]
c87_gp = pkg87["_c87"]
p88_gp = pkg87["_p88"]

_, anchor = jc.load_m64(seg1["anchor_path"])
_, p83 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v083.m64"))
_, p84 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v084.m64"))
_, p85 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v085.m64"))
_, p86 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v086.m64"))
_, p88_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v088.m64"))
_, p89_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v089.m64"))
_, p90_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
_, p91_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v091.m64"))
_, p92_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v092.m64"))

v84_t = to_tuples(p84[len(p83):])
v85_t = to_tuples(p85[len(p84):])
c86 = p86[len(p85) + 250:]
cut_c86 = 536 - 250  # 286
v89_t = to_tuples(p89_ch[len(p88_ch):])
v90_t = to_tuples(p90_ch[len(p89_ch):])
v92_t = to_tuples(p92_ch[len(p91_ch):])

g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor: g.step_game(p)
for p in seg1["pads"]: g.step_game(GamePad(*p))
for p in seg2["pads"]: g.step_game(GamePad(*p))
for p in v84_t: g.step_game(GamePad(*p))
for p in v85_t: g.step_game(GamePad(*p))
print(f"Post-V085: lv={s.level}A{s.area} act={s.action:#x} at={s.action_timer} stars={s.stars} sl={s.course_stars[9]:#04x} rng={s.rng:#06x} IDX={IDX[s.rng]}", flush=True)
snap_post85 = jc.dump_mutable(gen, g)

# Search minimal aside_f in (6, 12, 20, 0) x sl_walks[:10] x wait_f x (mag, j0) -> V087..V092 = EXACT 0xd5f4!
# Target: seg3 <= 8,650f (v2 was 8,722f)!
best = None
hits = []
fixed_other = len(v84_t) + len(v85_t) + 1348 + 755 + len(v89_t) + len(v90_t) + 2100 + len(v92_t)

for aside_f in (8, 0, 14):
    for wi, wk in enumerate(sl_walks[:7]):
        jc.restore_mutable(gen, g, snap_post85)
        wk_pads = [tuple(p) for p in wk["pads"]]
        for p in wk_pads: g.step_game(GamePad(*p))
        for p in c86[:cut_c86]: g.step_game(p)
        if s.level != 10 or s.area != 1 or s.pos[2] < 4500.0:
            continue
        aside_pads = []
        for _ in range(aside_f):
            sx, sy = steer_to(s, -4600.0, 5800.0, 127.0)
            pad = (0, sx, sy)
            g.step_game(GamePad(*pad))
            aside_pads.append(pad)
        # Step to wait_f=170
        for _ in range(170): g.step_game(NEUT)
        for wait_f in range(170, 270):
            if best is not None and (fixed_other + len(wk_pads) + cut_c86 + aside_f + wait_f + 135) >= best[0]:
                break
            fwd_w = (30200 - IDX[s.rng]) % 65114
            if 7000 <= fwd_w <= 17500:
                snap_w = jc.dump_mutable(gen, g)
                for mag, j0 in ((127.0, 0), (127.0, 4), (118.0, 2)):
                    jc.restore_mutable(gen, g, snap_w)
                    tail86 = []
                    got = False
                    for f in range(110):
                        sx, sy = steer_to(s, -4757.6, 5951.7, mag)
                        d = math.hypot(s.pos[0] + 4757.6, s.pos[2] - 5951.7)
                        btn = jc.A_BTN if (d < 150.0 and ((f + j0) % 12 in (0, 1, 2, 3))) else 0
                        pad = (btn, sx, sy)
                        g.step_game(GamePad(*pad))
                        tail86.append(pad)
                        if s.course_stars[9] & 0x08: got = True; break
                    if not got: continue
                    for _ in range(160):
                        g.step_game(NEUT); tail86.append((0, 0, 0))
                        if s.level == 6 and s.action == 0x1926 and s.action_timer == 2: break
                    if not (s.level == 6 and s.course_stars[9] == 0x7f and s.action == 0x1926 and s.action_timer == 2):
                        continue
                    r86 = IDX[s.rng]
                    if not (28800 <= r86 <= 31000):
                        continue
                    v87_out = []; ok87 = False
                    for p in list(h87_gp) + list(c87_gp) + [NEUT]*5:
                        g.step_game(p); v87_out.append(p)
                        if s.level == 6 and s.area == 2 and s.course_stars[10] == 0x04 and s.action in (0x1926, 0x1928, 0x192b, 0x192d):
                            ok87 = True; break
                    if not ok87: continue
                    v88_out = []; ok88 = False
                    for p in list(p88_gp) + [NEUT]*6:
                        g.step_game(p); v88_out.append(p)
                        if s.level == 6 and s.area == 2 and s.course_stars[10] == 0x05 and s.action in (0x1926, 0x1928, 0x192b, 0x192d):
                            ok88 = True; break
                    if not ok88: continue
                    while s.action_timer < 2:
                        g.step_game(NEUT); v88_out.append(NEUT)
                    for p in v89_t: g.step_game(GamePad(*p))
                    for p in v90_t: g.step_game(GamePad(*p))
                    if not (s.level == 6 and s.course_stars[10] == 0x2d and s.action == 0x1926 and s.action_timer == 2):
                        continue
                    rem = (IDX[0x9568] - IDX[s.rng]) % 65114
                    if not (min_t91 - 10 <= rem <= max_t91 + 10):
                        continue
                    snap_p90 = jc.dump_mutable(gen, g)
                    for sl in v091_slots:
                        if abs(sl["ticks"] - rem) > 10: continue
                        v86_len_est = len(wk_pads) + cut_c86 + aside_f + wait_f + len(tail86)
                        if best is not None and (fixed_other + v86_len_est + sl["extra_frames"]) >= best[0]:
                            continue
                        jc.restore_mutable(gen, g, snap_p90)
                        h91 = [tuple(p) for p in sl["hub_pads"]]
                        for p in h91: g.step_game(GamePad(*p))
                        if s.level == 11 and s.area == 1 and s.rng == 0x9568:
                            for p in v091_course: g.step_game(GamePad(*p))
                            if s.level == 6 and s.course_stars[10] == 0x7d and s.action == 0x1926:
                                pad91 = []
                                while s.action_timer < 2:
                                    g.step_game(NEUT); pad91.append((0, 0, 0))
                                for p in v92_t: g.step_game(GamePad(*p))
                                if s.level == 6 and s.course_stars[10] == 0x7f and s.stars == 103 and s.action == 0x1926 and s.action_timer == 2 and s.rng == 0xd5f4:
                                    v86_pads = wk_pads + to_tuples(c86[:cut_c86]) + aside_pads + [(0,0,0)]*wait_f + tail86
                                    v87_t = to_tuples(v87_out)
                                    v88_t = to_tuples(v88_out)
                                    v91_t = h91 + v091_course + pad91
                                    seg3_len = len(v84_t) + len(v85_t) + len(v86_pads) + len(v87_t) + len(v88_t) + len(v89_t) + len(v90_t) + len(v91_t) + len(v92_t)
                                    tot3 = seg2["total_frames_after_seg2"] + seg3_len
                                    rec = (seg3_len, aside_f, wi, wait_f, mag, j0, sl["extra_frames"], s.rng, s.stars, v86_pads, v87_t, v88_t, v91_t)
                                    hits.append(rec[:9])
                                    if best is None or seg3_len < best[0]:
                                        best = rec
                                        print(f"  >>> NEW BEST 0xd5f4! tot={tot3}f seg3={seg3_len}f (aside={aside_f} wk={wi} wait={wait_f} v86={len(v86_pads)}f v91={len(v91_t)}f[+{sl['extra_frames']}f]) SAVED {120907-tot3}f vs v2! <<<", flush=True)
                                    break
                jc.restore_mutable(gen, g, snap_w)
            g.step_game(NEUT)
        if best is not None and time.time() - t0 > 35:
            break
    if best is not None and time.time() - t0 > 35:
        break

print(f"\nv3 Segment 3 done in {time.time()-t0:.1f}s: {len(hits)} live-verified 0xd5f4 hits!", flush=True)
if best is None:
    sys.exit(1)

seg3_len, aside_f, wi, wait_f, mag, j0, ef91, ex_rng, stars_end, v86_pads, v87_t, v88_t, v91_t = best
seg3_pads = v84_t + v85_t + v86_pads + v87_t + v88_t + v89_t + v90_t + v91_t + v92_t
out_data = {
    "seg3_len": len(seg3_pads),
    "total_frames_after_seg3": seg2["total_frames_after_seg2"] + len(seg3_pads),
    "v074_v092_total": seg1["seg1_len"] + seg2["seg2_len"] + len(seg3_pads),
    "exit_rng": f"{ex_rng:#06x}",
    "exit_idx": IDX[ex_rng],
    "stars": stars_end,
    "sl_mask": "0x7f",
    "thi_mask": "0x7f",
    "wdw_mask": "0x7f",
    "splits": {
        "V084": len(v84_t),
        "V085": len(v85_t),
        "V086_snowdial": len(v86_pads),
        "V087_subzero": len(v87_t),
        "V088_direct_us": len(v88_t),
        "V089": len(v89_t),
        "V090": len(v90_t),
        "V091_exact": len(v91_t),
        "V092_to_0xd5f4": len(v92_t),
    },
    "meta": {"aside_f": aside_f, "v086_walk_idx": wi, "v086_wait_f": wait_f, "v086_mag": mag, "v086_j0": j0, "v091_slot_ef": ef91},
    "pads": [list(p) for p in seg3_pads],
}
(OUT / "v3_seg3_to_v092.json").write_text(json.dumps(out_data))
print(f"SAVED v3_seg3_to_v092.json: seg3={len(seg3_pads)}f total={out_data['total_frames_after_seg3']}f (2F={out_data['v074_v092_total']}f, SAVED {120907 - out_data['total_frames_after_seg3']}f vs v2!!) exit={ex_rng:#06x} splits={out_data['splits']}", flush=True)
