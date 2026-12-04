#!/usr/bin/env python3
"""Compile 2F v5 Segment 1 atop #382 fast_v000_v073_81star_0x8ecc_jp.m64 (98,515f, IDX=63,680):
  - V074 (~820..869f) + V075 (521f) -> V076 (tiny ~0..40f dial!) -> V080 (1,625f, cs_thi=0x23!)
  - -> LIVE #378 V077 v2 (3,026f base, cs_thi=0x23->0x67, exit 0xf2eb IDX=39,085)!
  (Saves ~-850f on Seg 1+V080 vs v4, AND unlocks #380 Option A zero-wrap SL!)
"""
import sys, json, math, time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/scout-1/v094_exact_and_subzero"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/tas120-explorer/2f_exact_rng"))
import jp_core as jc
from sm64_binds import GamePad
from apply_v075_fast import _load_pkg as load75, _backflip_into_huge_thi, _pad_toward_world, _run_v075_course
from apply_v077_exact import build_v077_from_l13a2, _load as load_v077_pkg

def rstep(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x; s1 = (s0 >> 1) ^ 0xFF80
    return ((0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)) & 0xFFFF
IDX = {}
_x = 0
for _i in range(65114): IDX[_x] = _i; _x = rstep(_x)

def steer_to(s, tx, tz, mag=127.0):
    yaw = math.atan2(tx - s.pos[0], tz - s.pos[2])
    cam_rad = (s.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    return int(max(-127, min(127, round(-mag * math.sin(rel))))), int(max(-127, min(127, round(mag * math.cos(rel)))))

def to_tuples(seq):
    return [(p.button, p.stick_x, p.stick_y) for p in seq]

t0 = time.time()
gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
pkg75 = load75()
v077_pkg = load_v077_pkg(version=2)

v077_slots = []
for sl in v077_pkg["micro_dial_slots"]:
    v077_slots.append({"ticks": int(sl["ticks"]), "extra_frames": int(sl["extra_frames"]), "req": sl["req_l6a2_rng"], "hub_pads": [tuple(p) for p in sl["hub_pads"]], "src": "378"})
for sl in json.loads((OUT / "v077_l6a2_slots.json").read_text())["slots"]:
    v077_slots.append({"ticks": int(sl["ticks"]), "extra_frames": int(sl["extra_frames"]), "req": sl["req_l6a2_rng"], "hub_pads": [tuple(p) for p in sl["hub_pads"]], "src": "s6"})
v077_slots.sort(key=lambda x: x["extra_frames"])
min_t77 = min(sl["ticks"] for sl in v077_slots)
max_t77 = max(sl["ticks"] for sl in v077_slots)

ANCHOR_PATH = ROOT / "runs/old_star_opt/scout-1/v066_v073_bridge/fast_v000_v073_81star_0x8ecc_jp.m64"
_, anchor = jc.load_m64(str(ANCHOR_PATH))
_, p73 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v073.m64"))
_, p74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))
_, mp = jc.load_m64(str(ROOT / "runs/pass2_compile/master_pass2_bowser3_jp.m64"))
old_seg2 = json.loads((OUT / "v2_d5f4_seg2_to_v081.json").read_text())
n80 = old_seg2["splits"]["V080"]
v80_t = [tuple(p) for p in old_seg2["pads"][:n80]]  # 1,625f! (~3,252t, cs_thi=0x03->0x23!)

v74_raw = list(p74[len(p73):])
p75 = pkg75["_p75"]
tiny_hub_t = to_tuples(mp[100468:100732])
c76_full = to_tuples(mp[99613:99613+860])
c76_pre_t = c76_full[:615]

g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor: g.step_game(p)
st_anchor = s.stars
for p in [GamePad(0, 0, 0)] + v74_raw[:664]: g.step_game(p)
snap664 = jc.dump_mutable(gen, g)

# Step 1: Find fastest V074@664 + V075 pass on 0x8ecc anchor!
gp46 = pkg75["_gp"]
best_7475 = None
for stop_f in (2, 3):
    for tx in (-5343.0, -5380.0):
        jc.restore_mutable(gen, g, snap664)
        out = [GamePad(0, 0, 0)]*stop_f
        for p in out: g.step_game(p)
        for f in range(45):
            ux, uy = steer_to(s, tx, -3230.0)
            p = GamePad(0, ux, uy); g.step_game(p); out.append(p)
            if math.hypot(s.pos[0]-tx, s.pos[2]+3230.0) < 55.0: break
        for _ in range(5):
            ux, uy = steer_to(s, s.pos[0], s.pos[2] + 500.0, 90.0)
            p = GamePad(0, ux, uy); g.step_game(p); out.append(p)
        for _ in range(10):
            p = GamePad(0, 0, 0); g.step_game(p); out.append(p)
            if s.action == 0xc400201: break
        snap_st = jc.dump_mutable(gen, g)
        cands = [(ng*46 + ns*(hf+3), ng, ns, hf) for ng in (0, 1, 2, 3) for ns in range(0, 8) for hf in ((1,) if ns==0 else (1, 2, 3))]
        cands.sort()
        for _, ng, ns, hf in cands:
            jc.restore_mutable(gen, g, snap_st)
            dial = []
            for p in gp46 * ng: g.step_game(p); dial.append(p)
            for j in range(ns):
                cam = jc.read_i16(s.base, jc.JP["gLakituState"] + jc.LAKITU_yaw)
                wy = 16384 if j % 2 == 0 else 49152
                for _ in range(hf):
                    p = _pad_toward_world(cam, wy, 0, 127); g.step_game(p); dial.append(p)
                for _ in range(2): g.step_game(GamePad(0,0,0)); dial.append(GamePad(0,0,0))
            if ns > 0:
                while s.action != 0xc400201 and len(dial) < 160:
                    g.step_game(GamePad(0,0,0)); dial.append(GamePad(0,0,0))
            ok_ent, ent_out = _backflip_into_huge_thi(g, s)
            if not ok_ent: continue
            ok75, c75_out = _run_v075_course(g, s, 82, p75, pkg75["pads75_l13a1_cut"], pkg75["pads75_l13a1_resume"], force_act1=False)
            if ok75 and s.level == 6 and s.course_stars[12] == 0x02 and s.action == 0x192d:
                v74_gp = [GamePad(0, 0, 0)] + v74_raw[:664] + out + dial + ent_out
                tot = len(v74_gp) + len(c75_out)
                if best_7475 is None or tot < best_7475[0]:
                    best_7475 = (tot, v74_gp, c75_out, s.rng)
                    print(f"  V074+V075 PASS (gp={ng} ns={ns} hf={hf}): v74={len(v74_gp)}f v75={len(c75_out)}f tot={tot}f exit={s.rng:#06x} IDX={IDX[s.rng]}", flush=True)
                break
        if best_7475 is not None and best_7475[0] <= 1345: break
    if best_7475 is not None and best_7475[0] <= 1345: break
assert best_7475 is not None
_, v74_gp, c75_out, _ = best_7475
v74_t = to_tuples(v74_gp); p75_t = to_tuples(c75_out)

# Check base V076 + V078 exact rem_to_8a22 FIRST!
g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor: g.step_game(p)
for p in v74_t: g.step_game(GamePad(*p))
for p in p75_t: g.step_game(GamePad(*p))
snap75 = jc.dump_mutable(gen, g)
for p in tiny_hub_t: g.step_game(GamePad(*p))
v76_base = list(tiny_hub_t)
for p in c76_full:
    g.step_game(GamePad(*p)); v76_base.append(p)
    if s.level == 6 and s.area == 2 and s.action == 0x192d and s.course_stars[12] == 0x03: break
print(f"After base V076 ({len(v76_base)}f): IDX={IDX[s.rng]}", flush=True)
for p in v80_t: g.step_game(GamePad(*p))
rem_base = (IDX[0x8a22] - IDX[s.rng]) % 65114
print(f"After base V076 + V080 ({len(v80_t)}f): lv={s.level}A{s.area} thi={s.course_stars[12]:#04x} IDX={IDX[s.rng]} rem_8a22={rem_base} (slots [{min_t77}..{max_t77}])!", flush=True)

best = None
hits = []

def check_v077_v2(v76_pads, tag):
    global best
    for p in v80_t: g.step_game(GamePad(*p))
    if not (s.level == 6 and s.area == 2 and s.action == 0x192d and s.course_stars[12] == 0x23):
        return
    rem = (IDX[0x8a22] - IDX[s.rng]) % 65114
    if not (min_t77 - 12 <= rem <= max_t77 + 12):
        return
    cand_slots = [sl for sl in v077_slots if abs(sl["ticks"] - rem) <= 10]
    if not cand_slots:
        return
    snap_ex = jc.dump_mutable(gen, g)
    for sl in cand_slots:
        if best is not None and (len(v74_t) + len(p75_t) + len(v76_pads) + len(v80_t) + 3026 + sl["extra_frames"]) >= best[0]:
            continue
        jc.restore_mutable(gen, g, snap_ex)
        for p in sl["hub_pads"]: g.step_game(GamePad(*p))
        if s.level == 13 and s.area == 2 and s.rng == 0x8a22:
            v77_c, gt_w, _ = build_v077_from_l13a2(s.gt, version=2)
            for p in v77_c: g.step_game(GamePad(*p))
            if s.level == 6 and s.area == 2 and (s.course_stars[12] & 0x67) == 0x67 and s.action == 0x192d:
                v77_pads = sl["hub_pads"] + v77_c
                seg1_len = len(v74_t) + len(p75_t) + len(v76_pads) + len(v80_t) + len(v77_pads)
                rec = (seg1_len, tag, sl["src"], sl["extra_frames"], gt_w, s.rng, s.stars, v76_pads, v77_pads)
                hits.append(rec[:7])
                if best is None or seg1_len < best[0]:
                    best = rec
                    print(f"  >>> NEW BEST! seg1(+V080)={seg1_len}f (tot={len(anchor)+seg1_len}f {tag} v76={len(v76_pads)}f v77v2={len(v77_pads)}f[{sl['src']}+{sl['extra_frames']}f gtw={gt_w}f]) exit={s.rng:#06x} {s.stars}*! <<<", flush=True)
                break

# First check ZERO-dial base V076 + V080 directly!
jc.restore_mutable(gen, g, snap75)
for p in v76_base: g.step_game(GamePad(*p))
check_v077_v2(v76_base, "base_v76_0f")

# Then search tiny burn_f in 0..80 at c76@615!
if best is None or best[0] > 7165:
    jc.restore_mutable(gen, g, snap75)
    for p in tiny_hub_t + c76_pre_t: g.step_game(GamePad(*p))
    snap615 = jc.dump_mutable(gen, g)
    for per in (6, 4, 9, 16):
        jc.restore_mutable(gen, g, snap615)
        burn_pads = []
        for f in range(0, 80):
            if best is not None and (len(v74_t) + len(p75_t) + len(tiny_hub_t) + len(c76_pre_t) + f + 122 + len(v80_t) + 3026) >= best[0]:
                break
            snap_b = jc.dump_mutable(gen, g)
            for mag, jmode in ((127.0, 0), (118.0, 0), (127.0, 1)):
                jc.restore_mutable(gen, g, snap_b)
                tail76 = []; got = False
                for wf in range(55):
                    sx, sy = steer_to(s, -6260.0, -6344.3, mag)
                    d = math.hypot(s.pos[0] + 6260.0, s.pos[2] + 6344.3)
                    btn = (jc.A_BTN if (d < 160.0 and wf % 3 == 0) else 0) if jmode == 0 else (jc.B_BTN if (d < 200.0 and wf == 1) else (jc.A_BTN if (d < 150.0 and wf % 4 == 0) else 0))
                    pad = (btn, sx, sy); g.step_game(GamePad(*pad)); tail76.append(pad)
                    if s.course_stars[12] & 0x01: got = True; break
                if not got: continue
                for _ in range(150):
                    g.step_game(GamePad(0,0,0)); tail76.append((0,0,0))
                    if s.level == 6 and s.area == 2 and s.action == 0x192d: break
                if s.level == 6 and s.area == 2 and s.action == 0x192d and s.course_stars[12] == 0x03:
                    check_v077_v2(tiny_hub_t + c76_pre_t + list(burn_pads) + tail76, f"per{per}_b{f}_m{int(mag)}")
            jc.restore_mutable(gen, g, snap_b)
            side = 1 if (f // per) % 2 == 0 else -1
            sx, sy = steer_to(s, -6200 + side*300, -6150)
            pad = (0, sx, sy); g.step_game(GamePad(*pad)); burn_pads.append(pad)

print(f"\nv5 Seg 1 done in {time.time()-t0:.1f}s: {len(hits)} live hits!", flush=True)
if best is None:
    sys.exit(1)

seg1_len, tag, src77, ef77, gt_w, ex_rng, stars_end, v76_pads, v77_pads = best
seg1_pads = v74_t + p75_t + v76_pads + v80_t + v77_pads
out_data = {
    "anchor_path": str(ANCHOR_PATH),
    "anchor_len": len(anchor),
    "anchor_stars": st_anchor,
    "seg1_len": len(seg1_pads),
    "total_frames_after_seg1": len(anchor) + len(seg1_pads),
    "exit_rng": f"{ex_rng:#06x}",
    "exit_idx": IDX[ex_rng],
    "stars": stars_end,
    "thi_mask": "0x67",
    "splits": {
        "V074_toad_blj_thi": len(v74_t),
        "V075_course_subzero": len(p75_t),
        "V076_piranha": len(v76_pads),
        "V080_before_v077": len(v80_t),
        "V077_v2_exact": len(v77_pads),
    },
    "meta": {"tag": tag, "src77": src77, "ef77": ef77, "gt_wait": gt_w},
    "pads": [list(p) for p in seg1_pads],
}
(OUT / "v5_seg1_to_v077.json").write_text(json.dumps(out_data))
# Note v4 anchor(98425) + seg1(6439) + V080(1608) = 106,472f!
print(f"SAVED v5_seg1_to_v077.json: seg1={len(seg1_pads)}f total={out_data['total_frames_after_seg1']}f (vs v4+V080 106,472f: {out_data['total_frames_after_seg1']-106472:+d}f!!) exit={ex_rng:#06x} splits={out_data['splits']}", flush=True)
