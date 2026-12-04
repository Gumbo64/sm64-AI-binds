#!/usr/bin/env python3
"""Compile 2F v5 Segment 3 (#380 Option A) atop v5_seg2_to_v081.json (110,073f, sl=0x50, exit=0x557d IDX=21,956):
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
seg2 = json.loads((OUT / "v5_seg2_to_v081.json").read_text())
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
for seq in (v85_base, v83_base, v84_base):
    for p in seq: g.step_game(GamePad(*p))
snap_p84 = jc.dump_mutable(gen, g)

LAND_F = 157
best = None
hits = []

def test_post90(v82_seq, v86_seq, tag):
    global best
    if not (s.level == 6 and s.course_stars[9] == 0x7f and s.action == 0x1926 and s.action_timer == 2):
        return
    ok87 = False; v87_o = []
    for p in list(h87_gp) + list(c87_gp) + [NEUT]*5:
        g.step_game(p); v87_o.append(p)
        if s.level == 6 and s.area == 2 and s.course_stars[10] == 0x04 and s.action in (0x1926, 0x1928, 0x192b, 0x192d): ok87 = True; break
    if not ok87: return
    ok88 = False; v88_o = []
    for p in list(p88_gp) + [NEUT]*6:
        g.step_game(p); v88_o.append(p)
        if s.level == 6 and s.area == 2 and s.course_stars[10] == 0x05 and s.action in (0x1926, 0x1928, 0x192b, 0x192d): ok88 = True; break
    if not ok88: return
    while s.action_timer < 2: g.step_game(NEUT); v88_o.append(NEUT)
    for p in v89_t + v90_t: g.step_game(GamePad(*p))
    if not (s.level == 6 and s.course_stars[10] == 0x2d and s.action == 0x1926 and s.action_timer == 2):
        return
    rem = (IDX[0x9568] - IDX[s.rng]) % 65114
    if rem > 750:
        return
    snap_90 = jc.dump_mutable(gen, g)
    sl_len = len(v85_base) + len(v83_base) + len(v84_base) + len(v82_seq) + len(v86_seq)
    for ng in range(0, 6):
        need = rem - 80 * ng
        if need in slot_by_ticks:
            sl = slot_by_ticks[need]
            est = sl_len + len(v87_o) + len(v88_o) + len(v89_t) + len(v90_t) + 46*ng + len(sl["hub_pads"]) + len(v091_course) + len(v92_t)
            if best is not None and est >= best[0]: continue
            jc.restore_mutable(gen, g, snap_90)
            hp = [tuple(p) for p in sl["hub_pads"]]
            h91 = hp[:LAND_F] + gp46_t * ng + hp[LAND_F:]
            for p in h91: g.step_game(GamePad(*p))
            if s.level == 11 and s.area == 1 and s.rng == 0x9568:
                for p in v091_course: g.step_game(GamePad(*p))
                if s.level == 6 and s.course_stars[10] == 0x7d and s.action == 0x1926:
                    pad91 = []
                    while s.action_timer < 2: g.step_game(NEUT); pad91.append((0, 0, 0))
                    for p in v92_t: g.step_game(GamePad(*p))
                    if s.level == 6 and s.course_stars[10] == 0x7f and s.stars == 103 and s.action == 0x1926 and s.action_timer == 2 and s.rng == 0xd5f4:
                        v87_t = to_tuples(v87_o); v88_t = to_tuples(v88_o); v91_t = h91 + v091_course + pad91
                        seg3_len = sl_len + len(v87_t) + len(v88_t) + len(v89_t) + len(v90_t) + len(v91_t) + len(v92_t)
                        tot3 = seg2["total_frames_after_seg2"] + seg3_len
                        rec = (seg3_len, f"{tag}_gp{ng}_sl{sl['extra_frames']}", sl["extra_frames"], ng, s.rng, s.stars, v82_seq, v86_seq, v87_t, v88_t, v91_t)
                        hits.append(rec[:6])
                        if best is None or seg3_len < best[0]:
                            best = rec
                            print(f"  >>> NEW BEST 0xd5f4! tot={tot3}f seg3={seg3_len}f ({rec[1]} v91={len(v91_t)}f[gp={ng} ef={sl['extra_frames']}]) SAVED {120523-tot3}f vs v4!! <<<", flush=True)

# Sweep V082 sl_walks[0..25] x V086 sl_walks[0..50] (only testing valid passes -> super fast!)
for wi2 in range(0, min(25, len(sl_walks))):
    wk2 = [tuple(p) for p in sl_walks[wi2]["pads"]]
    jc.restore_mutable(gen, g, snap_p84)
    s82 = wk2 + c82_t
    for p in s82: g.step_game(GamePad(*p))
    if not (s.level == 6 and s.course_stars[9] == 0x77 and s.action == 0x1926 and s.action_timer == 2):
        continue
    snap_p82 = jc.dump_mutable(gen, g)
    # Base V086:
    for p in v86_base: g.step_game(GamePad(*p))
    test_post90(s82, v86_base, f"w82_{wi2}_v86base")
    # sl_walks on V086:
    for wi6 in range(0, min(55, len(sl_walks))):
        wk6 = [tuple(p) for p in sl_walks[wi6]["pads"]]
        if best is not None and (len(v85_base) + len(v83_base) + len(v84_base) + len(s82) + len(wk6) + len(c86) + 1348 + 755 + len(v89_t) + len(v90_t) + 2100 + len(v92_t)) >= best[0]:
            continue
        jc.restore_mutable(gen, g, snap_p82)
        for p in wk6: g.step_game(GamePad(*p))
        c86_o = []
        for p in c86:
            g.step_game(p); c86_o.append((p.button, p.stick_x, p.stick_y))
            if s.level == 6 and s.action == 0x1926 and s.action_timer == 2: break
        test_post90(s82, wk6 + c86_o, f"w82_{wi2}_w86_{wi6}")
    if best is not None and (best[0] <= 9890 or time.time() - t0 > 18):
        break

print(f"\nv5 Segment 3 done in {time.time()-t0:.1f}s: {len(hits)} live 0xd5f4 hits!", flush=True)
if best is None:
    sys.exit(1)

seg3_len, tag, ef91, ng_best, ex_rng, stars_end, v82_best, v86_best, v87_t, v88_t, v91_t = best
seg3_pads = v85_base + v83_base + v84_base + v82_best + v86_best + v87_t + v88_t + v89_t + v90_t + v91_t + v92_t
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
    "sl_order": "V085->V083->V084->V082->V086",
    "splits": {
        "V085": len(v85_base),
        "V083": len(v83_base),
        "V084": len(v84_base),
        "V082_from_l6a2": len(v82_best),
        "V086": len(v86_best),
        "V087_subzero": len(v87_t),
        "V088_direct_us": len(v88_t),
        "V089": len(v89_t),
        "V090": len(v90_t),
        "V091_exact": len(v91_t),
        "V092_to_0xd5f4": len(v92_t),
    },
    "meta": {"tag": tag, "v091_slot_ef": ef91, "gp46_count": ng_best},
    "pads": [list(p) for p in seg3_pads],
}
(OUT / "v5_seg3_to_v092.json").write_text(json.dumps(out_data))
print(f"SAVED v5_seg3_to_v092.json: seg3={len(seg3_pads)}f total={out_data['total_frames_after_seg3']}f (2F={out_data['v074_v092_total']}f, SAVED {120523 - out_data['total_frames_after_seg3']}f vs v4!!) exit={ex_rng:#06x} splits={out_data['splits']}", flush=True)
