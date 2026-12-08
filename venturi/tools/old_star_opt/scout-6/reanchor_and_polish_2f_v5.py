#!/usr/bin/env python3
"""Re-anchor 2F v5 cleanly onto #387 scout-1 fast_v000_v073_81star_v2_0x8ecc_jp.m64 (97,685f, -830f!, exact 0x7703 exit!)
and tighten Seg 3 V091 (target gp<=2, saving ~-150..-240f -> sub-136,000f 120/120* live!!).
"""
import sys, json, time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/scout-1/v094_exact_and_subzero"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/tas120-explorer/2f_exact_rng"))
import jp_core as jc
from sm64_binds import GamePad
from apply_v077_exact import build_v077_from_l13a2
from apply_v081_exact import build_v081_from_l10a2
from apply_v087_v088_fast import _load_pkg as load_8788
from apply_v075_fast import _load_pkg as load75

NEUT = GamePad(0, 0, 0)
def rstep(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x; s1 = (s0 >> 1) ^ 0xFF80
    return ((0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)) & 0xFFFF
IDX = {}; _x = 0
for _i in range(65114): IDX[_x] = _i; _x = rstep(_x)
def to_tuples(seq): return [(p.button, p.stick_x, p.stick_y) for p in seq]

t0 = time.time()
gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)

NEW_ANCHOR = ROOT / "runs/old_star_opt/scout-1/v066_v073_bridge/fast_v000_v073_81star_v2_0x8ecc_jp.m64"
_, anchor = jc.load_m64(str(NEW_ANCHOR))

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

pkg87 = load_8788()
h87_gp = pkg87["_h87"]; c87_gp = pkg87["_c87"]; p88_gp = pkg87["_p88"]
gp46_t = to_tuples(load75()["_gp"])

# 1. Re-anchor Seg 1 onto #387 97,685f (exact 0x7703 exit -> rebuild V077 v2 for new s.gt!)
g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor: g.step_game(p)
assert s.stars == 81 and s.rng == 0x7703 and s.level == 6 and s.area == 2
sp1 = seg1["splits"]
n_pre77 = sp1["V074_toad_blj_thi"] + sp1["V075_course_subzero"] + sp1["V076_piranha"] + sp1["V080_before_v077"]
pre77_pads = [tuple(p) for p in seg1["pads"][:n_pre77]]
old_v77_pads = [tuple(p) for p in seg1["pads"][n_pre77:]]
for p in pre77_pads: g.step_game(GamePad(*p))
assert s.level == 6 and s.area == 2 and s.course_stars[12] == 0x23
# Find exact L13A2 0x8a22 hub_pads boundary inside old_v77_pads:
hub77_pads = []
for p in old_v77_pads:
    g.step_game(GamePad(*p)); hub77_pads.append(p)
    if s.level == 13 and s.area == 2 and s.rng == 0x8a22:
        break
assert s.level == 13 and s.area == 2 and s.rng == 0x8a22, f"Missed 0x8a22: L{s.level}A{s.area} rng={s.rng:#x}"
v77_c, gt_w77, _ = build_v077_from_l13a2(s.gt, version=2)
for p in v77_c: g.step_game(GamePad(*p))
assert s.level == 6 and s.area == 2 and s.course_stars[12] == 0x67 and s.rng == 0xf2eb and s.action == 0x192d
v77_new = hub77_pads + v77_c
seg1_new_pads = pre77_pads + v77_new
seg1_new = dict(seg1)
seg1_new["anchor_path"] = str(NEW_ANCHOR)
seg1_new["anchor_len"] = len(anchor)
seg1_new["seg1_len"] = len(seg1_new_pads)
seg1_new["total_frames_after_seg1"] = len(anchor) + len(seg1_new_pads)
seg1_new["splits"] = dict(sp1)
seg1_new["splits"]["V077_v2_exact"] = len(v77_new)
seg1_new["meta"] = dict(seg1["meta"]); seg1_new["meta"]["gt_wait"] = gt_w77
seg1_new["pads"] = [list(p) for p in seg1_new_pads]
print(f"Re-anchored Seg 1 PASS! tot1={seg1_new['total_frames_after_seg1']}f (seg1={len(seg1_new_pads)}f, v77_gtw={gt_w77}f) exit={s.rng:#06x} {s.stars}*", flush=True)

# 2. Re-anchor Seg 2 onto new Seg 1 (rebuild V081 for new s.gt at exact L10A2 0x3f3e!)
sp2 = seg2["splits"]
n_pre81 = sp2["V079"] + sp2["V078_island_dial"] + sp2["US_THI_to_SL"]
pre81_pads = [tuple(p) for p in seg2["pads"][:n_pre81]]
for p in pre81_pads: g.step_game(GamePad(*p))
assert s.level == 10 and s.area == 2 and s.rng == 0x3f3e, f"Missed 0x3f3e: L{s.level}A{s.area} rng={s.rng:#x}"
snap_l10 = jc.dump_mutable(gen, g)
v81_new = None
for extra64 in (0, 64):
    jc.restore_mutable(gen, g, snap_l10)
    v81_c, gt_w81, _ = build_v081_from_l10a2(s.gt, extra64=extra64)
    for p in v81_c: g.step_game(GamePad(*p))
    if s.level == 6 and s.area == 2 and s.course_stars[9] == 0x50 and s.action == 0x1926:
        pad_end = []
        while s.action_timer < 2: g.step_game(NEUT); pad_end.append((0, 0, 0))
        v81_new = (v81_c + pad_end, gt_w81, extra64, s.rng, s.stars)
        break
assert v81_new is not None, "V081 rebuild failed on new anchor!"
v81_pads, gt_w81, e64_81, ex81, st81 = v81_new
seg2_new_pads = pre81_pads + v81_pads
seg2_new = dict(seg2)
seg2_new["seg2_len"] = len(seg2_new_pads)
seg2_new["total_frames_after_seg2"] = seg1_new["total_frames_after_seg1"] + len(seg2_new_pads)
seg2_new["exit_rng"] = f"{ex81:#06x}"; seg2_new["exit_idx"] = IDX[ex81]; seg2_new["stars"] = st81
seg2_new["splits"] = dict(sp2); seg2_new["splits"]["V081_first_in_sl"] = len(v81_pads)
seg2_new["meta"] = dict(seg2["meta"]); seg2_new["meta"]["gt_wait_f"] = gt_w81; seg2_new["meta"]["extra64"] = e64_81
seg2_new["pads"] = [list(p) for p in seg2_new_pads]
print(f"Re-anchored Seg 2 PASS! tot2={seg2_new['total_frames_after_seg2']}f (seg2={len(seg2_new_pads)}f, v81={len(v81_pads)}f gtw={gt_w81}f) exit={ex81:#06x} {st81}*", flush=True)
snap81 = jc.dump_mutable(gen, g)

# 3. Tighten Seg 3! Check 1-walk swaps on ALL 5 SL stars (V085, V083, V084, V082, V086) + 2-walk swaps (V082 x V086) x ng in 0..5!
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
c83_t = to_tuples(p83[len(p82)+250:])
c84_t = to_tuples(p84[len(p83)+250:])
c85_t = to_tuples(p85[len(p84)+250:])
c86_t = to_tuples(p86[len(p85)+250:])

v82_base = wk0 + c82_t
v83_base = to_tuples(p83[len(p82):])
v84_base = to_tuples(p84[len(p83):])
v85_base = to_tuples(p85[len(p84):])
v86_base = to_tuples(p86[len(p85):])
v89_t = to_tuples(p89_ch[len(p88_ch):])
v90_t = to_tuples(p90_ch[len(p89_ch):])
v92_t = to_tuples(p92_ch[len(p91_ch):])

LAND_F = 157
best = None
hits = []

def run_sl_star(wk_pads, course_t, bit):
    out = list(wk_pads)
    for p in wk_pads: g.step_game(GamePad(*p))
    for p in course_t:
        g.step_game(GamePad(*p)); out.append(p)
        if s.level == 6 and s.action == 0x1926 and s.action_timer == 2: break
    if s.level == 6 and s.action == 0x1926 and s.action_timer == 2 and (s.course_stars[9] & bit):
        return out
    return None

def eval_post_sl(sl_list, tag):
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
    if rem > 800: return
    snap_90 = jc.dump_mutable(gen, g)
    sl_len = sum(len(x) for x in sl_list)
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
                        tot3 = seg2_new["total_frames_after_seg2"] + seg3_len
                        rec = (seg3_len, f"{tag}_gp{ng}_sl{sl['extra_frames']}", sl["extra_frames"], ng, s.rng, s.stars, sl_list, v87_t, v88_t, v91_t)
                        hits.append(rec[:6])
                        if best is None or seg3_len < best[0]:
                            best = rec
                            print(f"  >>> NEW BEST v5-v2_0x8ecc! tot={tot3}f seg3={seg3_len}f ({rec[1]} v91={len(v91_t)}f[gp={ng} ef={sl['extra_frames']}]) SAVED {120523-tot3}f vs v4 (proj 120*={tot3+2884+13878}f)!! <<<", flush=True)

# Pre-snapshot V085 -> V083 -> V084 -> V082 -> V086:
order_info = [("V085", v85_base, c85_t, 0x04), ("V083", v83_base, c83_t, 0x01), ("V084", v84_base, c84_t, 0x02), ("V082", v82_base, c82_t, 0x20), ("V086", v86_base, c86_t, 0x08)]
jc.restore_mutable(gen, g, snap81)
snaps = [snap81]
bases = [x[1] for x in order_info]
for _, b, _, _ in order_info:
    for p in b: g.step_game(GamePad(*p))
    snaps.append(jc.dump_mutable(gen, g))

# Pass 1: 1-walk swaps on ANY of the 5 SL stars (super cheap +0..+20f, tests all 55 walks!)
for pos in range(5):
    nm, _, ct, bit = order_info[pos]
    for wi, wk in enumerate(sl_walks[:55]):
        wk_p = [tuple(p) for p in wk["pads"]]
        jc.restore_mutable(gen, g, snaps[pos])
        mod = run_sl_star(wk_p, ct, bit)
        if mod is None: continue
        ok = True; sl_l = list(bases[:pos]) + [mod]
        for p2 in range(pos+1, 5):
            for pp in bases[p2]: g.step_game(GamePad(*pp))
            if not (s.level == 6 and s.action == 0x1926 and s.action_timer == 2 and (s.course_stars[9] & order_info[p2][3])):
                ok = False; break
            sl_l.append(bases[p2])
        if ok:
            eval_post_sl(sl_l, f"1wk_{nm}_{wi}")

# Pass 2: 2-walk swaps on (V082 x V086) for wi in 0..25 (includes guaranteed w82_16_w86_21_gp4!)
if best is None or best[0] > 9930:
    for wi2 in range(0, min(25, len(sl_walks))):
        wk2 = [tuple(p) for p in sl_walks[wi2]["pads"]]
        jc.restore_mutable(gen, g, snaps[3])
        s82 = run_sl_star(wk2, c82_t, 0x20)
        if s82 is None: continue
        sn82 = jc.dump_mutable(gen, g)
        for wi6 in range(0, min(35, len(sl_walks))):
            wk6 = [tuple(p) for p in sl_walks[wi6]["pads"]]
            if best is not None and (sum(len(x) for x in bases[:3]) + len(s82) + len(wk6) + len(c86_t) + 1348 + 755 + len(v89_t) + len(v90_t) + 2100 + len(v92_t)) >= best[0]:
                continue
            jc.restore_mutable(gen, g, sn82)
            s86 = run_sl_star(wk6, c86_t, 0x08)
            if s86 is None: continue
            eval_post_sl(list(bases[:3]) + [s82, s86], f"2wk_82_{wi2}_86_{wi6}")
        if best is not None and (best[0] <= 9930 or time.time() - t0 > 28):
            break

print(f"\nRe-anchor + Seg 3 polish done in {time.time()-t0:.1f}s: {len(hits)} live 0xd5f4 hits!", flush=True)
assert best is not None, "No Seg 3 hit!"

seg3_len, tag, ef91, ng_best, ex_rng, stars_end, sl_list, v87_t, v88_t, v91_t = best
sl_pads = [p for seq in sl_list for p in seq]
seg3_pads = sl_pads + v87_t + v88_t + v89_t + v90_t + v91_t + v92_t
seg3_new = {
    "seg3_len": len(seg3_pads),
    "total_frames_after_seg3": seg2_new["total_frames_after_seg2"] + len(seg3_pads),
    "v074_v092_total": seg1_new["seg1_len"] + seg2_new["seg2_len"] + len(seg3_pads),
    "exit_rng": f"{ex_rng:#06x}",
    "exit_idx": IDX[ex_rng],
    "stars": stars_end,
    "sl_mask": "0x7f",
    "thi_mask": "0x7f",
    "wdw_mask": "0x7f",
    "sl_order": "V085->V083->V084->V082->V086",
    "splits": {
        "V085": len(sl_list[0]),
        "V083": len(sl_list[1]),
        "V084": len(sl_list[2]),
        "V082_from_l6a2": len(sl_list[3]),
        "V086": len(sl_list[4]),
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

(OUT / "v5_seg1_to_v077.json").write_text(json.dumps(seg1_new))
(OUT / "v5_seg2_to_v081.json").write_text(json.dumps(seg2_new))
(OUT / "v5_seg3_to_v092.json").write_text(json.dumps(seg3_new))
print(f"SAVED ALL 3 RE-ANCHORED v5 SEGMENTS! tot={seg3_new['total_frames_after_seg3']}f (anchor=97685f + 2F={seg3_new['v074_v092_total']}f, SAVED {120523-seg3_new['total_frames_after_seg3']}f vs v4!!)", flush=True)
