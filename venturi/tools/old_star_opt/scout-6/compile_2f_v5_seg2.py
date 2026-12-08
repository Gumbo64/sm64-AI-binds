#!/usr/bin/env python3
"""Compile 2F v5 Segment 2 atop v5_seg1_to_v077.json (104,257f, -607f vs v4!, exit 0xf2eb):
  - V080 (1,625f, PASS!) -> V078 (910f, PASS!)
  - Universal V079 micro-step dial at Huge THI painting (using pkg75 _hub/_stand/_backflip + v79 course!)
  - US THI->SL (342f) -> V082 -> V083 + LIVE #334 V081 -> TARGET 111,161f (-640f vs v4!!)!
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
from apply_v075_fast import _load_pkg as load75, _backflip_into_huge_thi, _pad_toward_world
from apply_v081_exact import build_v081_from_l10a2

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
pkg75 = load75()
seg1 = json.loads((OUT / "v5_seg1_to_v077.json").read_text())
old_seg2 = json.loads((OUT / "v2_d5f4_seg2_to_v081.json").read_text())
sl_walks = json.loads((OUT / "sl_cheap_dust_walks.json").read_text())
v081_slots = json.loads((OUT / "v081_sl_wide_slots.json").read_text())["slots"]
v081_slots.sort(key=lambda x: x["extra_frames"])
min_t81 = min(sl["ticks"] for sl in v081_slots)
max_t81 = max(sl["ticks"] for sl in v081_slots)

_, anchor = jc.load_m64(seg1["anchor_path"])
_, p81 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v081.m64"))
_, p82 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v082.m64"))
_, p83 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v083.m64"))

n80 = old_seg2["splits"]["V080"]; n79 = old_seg2["splits"]["V079"]; n78 = old_seg2["splits"]["V078"]; nts = old_seg2["splits"]["US_THI_to_SL"]
v80_t = [tuple(p) for p in old_seg2["pads"][:n80]]
v79_t = [tuple(p) for p in old_seg2["pads"][n80:n80+n79]]
c79_t = v79_t[355:]  # exact 863f V079 course from L13 entry!
v78_t = [tuple(p) for p in old_seg2["pads"][n80+n79:n80+n79+n78]]
ts_t = [tuple(p) for p in old_seg2["pads"][n80+n79+n78:n80+n79+n78+nts]]
c82_t = to_tuples(p82[len(p81):])
c83 = p83[len(p82) + 250:]

g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor: g.step_game(p)
for p in seg1["pads"]: g.step_game(GamePad(*p))
snap77 = jc.dump_mutable(gen, g)

# Step 1: Run V080 (1,625f -> sInitSelectedActNum=6!) -> V079 (exact Act 5!) -> V078 (910f) -> US THI->SL (342f)!
for p in v80_t: g.step_game(GamePad(*p))
assert s.level == 6 and s.area == 2 and (s.course_stars[12] & 0x20)
snap_pre79 = jc.dump_mutable(gen, g)

hub75 = pkg75["_hub"]; stand75 = pkg75["_stand"]; gp46 = pkg75["_gp"]; cut75 = pkg75["hub_dial_cut"]
v79_found = None

# 1a. Try +0f direct 328f hub first (align 0..2f on c79_t)!
for af in (1, 0):
    for sh in (0, 1, -1):
        jc.restore_mutable(gen, g, snap_pre79)
        h = [NEUT]*af + list(hub75)
        for p in h: g.step_game(p)
        if s.level == 13:
            c79_seq = ([NEUT]*sh + [GamePad(*p) for p in c79_t]) if sh >= 0 else [GamePad(*p) for p in c79_t[-sh:]]
            out79 = list(h) + c79_seq
            for p in c79_seq: g.step_game(p)
            if s.level == 6 and s.area == 2 and (s.course_stars[12] & 0x10):
                v79_found = to_tuples(out79)
                print(f"V079 DIRECT 0f HIT! af={af} sh={sh} len={len(v79_found)}f (SAVED {1218-len(v79_found)}f vs old V079!!)", flush=True)
                break
    if v79_found is not None: break

# 1b. If not direct, sweep (ng, ns, hf) micro-steps right in front of Huge THI painting!
if v79_found is None:
    jc.restore_mutable(gen, g, snap_pre79)
    g.step_game(NEUT)
    for p in hub75[:cut75] + stand75: g.step_game(p)
    snap_idle79 = jc.dump_mutable(gen, g)
    cands = [(ng*46 + ns*(hf+3), ng, ns, hf) for ng in range(3) for ns in range(8) for hf in ((1,) if ns==0 else (1,2,3))]
    cands.sort()
    for _, ng, ns, hf in cands:
        jc.restore_mutable(gen, g, snap_idle79)
        dial = []
        for p in gp46 * ng: g.step_game(p); dial.append(p)
        for j in range(ns):
            cam = jc.read_i16(s.base, jc.JP["gLakituState"] + jc.LAKITU_yaw)
            wy = 16384 if j % 2 == 0 else 49152
            for _ in range(hf):
                p = _pad_toward_world(cam, wy, 0, 127); g.step_game(p); dial.append(p)
            for _ in range(2):
                g.step_game(NEUT); dial.append(NEUT)
        if ns > 0:
            while s.action != 0xc400201 and len(dial) < 300:
                g.step_game(NEUT); dial.append(NEUT)
        ok_ent, ent_out = _backflip_into_huge_thi(g, s)
        if not ok_ent: continue
        snap_ent = jc.dump_mutable(gen, g)
        for sh in (0, 1, -1):
            jc.restore_mutable(gen, g, snap_ent)
            c79_seq = ([NEUT]*sh + [GamePad(*p) for p in c79_t]) if sh >= 0 else [GamePad(*p) for p in c79_t[-sh:]]
            for p in c79_seq: g.step_game(p)
            if s.level == 6 and s.area == 2 and (s.course_stars[12] & 0x10):
                out79 = [NEUT] + list(hub75[:cut75]) + list(stand75) + dial + ent_out + c79_seq
                # Verify V078 + US THI->SL!
                for p in v78_t: g.step_game(GamePad(*p))
                if s.level == 6 and s.area == 2 and s.course_stars[12] == 0x7f:
                    for p in ts_t: g.step_game(GamePad(*p))
                    if s.level == 10 and s.area == 2:
                        v79_found = to_tuples(out79)
                        print(f"V079 DIAL HIT! gp={ng} ns={ns} hf={hf} sh={sh} len={len(v79_found)}f -> V078 + US THI->SL PASS! gt={s.gt} rng={s.rng:#06x}", flush=True)
                        break
        if v79_found is not None: break

assert v79_found is not None, "Failed to dial V079 on 0xf2eb!"
jc.restore_mutable(gen, g, snap_pre79)
for p in v79_found: g.step_game(GamePad(*p))
for p in v78_t: g.step_game(GamePad(*p))
assert s.level == 6 and s.area == 2 and s.course_stars[12] == 0x7f
for p in ts_t: g.step_game(GamePad(*p))
assert s.level == 10 and s.area == 2
pre_pads = v80_t + v79_found + v78_t + ts_t
print(f"After THI 7/7 + US THI->SL (pre={len(pre_pads)}f): gt={s.gt} rng={s.rng:#06x}", flush=True)
snap_pre82 = jc.dump_mutable(gen, g)

# Step 2: Dial w82 + V083 + LIVE #334 V081 targeting 111,161f (-640f vs v4!!)!
best = None
hits = []
TARGET_TOT2 = 111161

def try_v081(v82_pads, v83_pads, wi, w82, mode_lbl):
    global best
    rem = (IDX[0x3f3e] - IDX[s.rng]) % 65114
    if not (min_t81 - 10 <= rem <= max_t81 + 10): return
    cand_slots = [sl for sl in v081_slots if abs(sl["ticks"] - rem) <= 10]
    if not cand_slots: return
    snap_e83 = jc.dump_mutable(gen, g)
    for sl in cand_slots:
        jc.restore_mutable(gen, g, snap_e83)
        h81 = [tuple(p) for p in sl["hub_pads"]]
        for p in h81: g.step_game(GamePad(*p))
        if s.level == 10 and s.area == 2 and s.rng == 0x3f3e:
            snap_l10 = jc.dump_mutable(gen, g)
            for extra64 in (0, 64):
                jc.restore_mutable(gen, g, snap_l10)
                v81_c, gt_w, _ = build_v081_from_l10a2(s.gt, extra64=extra64)
                for p in v81_c: g.step_game(GamePad(*p))
                if s.level == 6 and s.area == 2 and s.course_stars[9] == 0x71 and s.action == 0x1926:
                    pad_end = []
                    while s.action_timer < 2:
                        g.step_game(GamePad(0, 0, 0)); pad_end.append((0, 0, 0))
                    v81_pads = h81 + v81_c + pad_end
                    seg2_len = len(pre_pads) + len(v82_pads) + len(v83_pads) + len(v81_pads)
                    tot2 = seg1["total_frames_after_seg1"] + seg2_len
                    rec = (seg2_len, w82, wi, mode_lbl, sl["req_l6a2_rng"], sl["extra_frames"], gt_w, s.rng, s.stars, v82_pads, v83_pads, v81_pads)
                    hits.append(rec[:9])
                    if best is None or seg2_len < best[0]:
                        best = rec
                        print(f"  >>> NEW BEST! tot2={tot2}f seg2={seg2_len}f (SAVED {111801-tot2}f vs v4!!) w82={w82} wk={wi} {mode_lbl} v83={len(v83_pads)}f v81={len(v81_pads)}f[+{sl['extra_frames']}f gtw={gt_w}f] exit={s.rng:#06x}! <<<", flush=True)
                    break

for w82 in range(0, 12):
    jc.restore_mutable(gen, g, snap_pre82)
    v82_pads = [(0, 0, 0)] * w82 + c82_t
    for p in v82_pads: g.step_game(GamePad(*p))
    if not (s.level == 6 and s.course_stars[9] == 0x20 and s.action == 0x1926 and s.action_timer == 2):
        continue
    snap_post82 = jc.dump_mutable(gen, g)
    print(f"  w82={w82:2d} PASS (gt={s.gt}): testing direct + micro-delay V083...", flush=True)
    for wi, wk in enumerate(sl_walks):
        jc.restore_mutable(gen, g, snap_post82)
        wk_pads = [tuple(p) for p in wk["pads"]]
        for p in wk_pads: g.step_game(GamePad(*p))
        c83_out = []
        for p in c83:
            g.step_game(p); c83_out.append((p.button, p.stick_x, p.stick_y))
            if s.level == 6 and s.action == 0x1926 and s.action_timer == 2: break
        if s.level == 6 and s.action == 0x1926 and s.action_timer == 2 and s.course_stars[9] == 0x21:
            try_v081(v82_pads, wk_pads + c83_out, wi, w82, "direct")
    if best is not None and (seg1["total_frames_after_seg1"] + best[0]) <= TARGET_TOT2: break
    for wi, wk in enumerate(sl_walks[:11]):
        for cut in (269, 265, 260):
            jc.restore_mutable(gen, g, snap_post82)
            wk_pads = [tuple(p) for p in wk["pads"]]
            for p in wk_pads: g.step_game(GamePad(*p))
            for p in c83[:cut]: g.step_game(p)
            if s.level != 10 or s.area != 1 or s.pos[1] < 4000.0: continue
            brake_pads = []
            for bf in range(0, 18):
                snap_w = jc.dump_mutable(gen, g)
                if not (s.course_stars[9] & 0x01):
                    for mag in (127.0, 114.0, 100.0):
                        jc.restore_mutable(gen, g, snap_w)
                        tail83 = []
                        got = False
                        for f in range(42):
                            sx, sy = steer_to(s, 607.6, 761.1, mag)
                            btn = jc.A_BTN if (s.action in (0x386, 0x880456) and f % 4 == 0) else 0
                            pad = (btn, sx, sy)
                            g.step_game(GamePad(*pad)); tail83.append(pad)
                            if s.course_stars[9] & 0x01: got = True; break
                        if not got: continue
                        for _ in range(180):
                            g.step_game(GamePad(0, 0, 0)); tail83.append((0, 0, 0))
                            if s.level == 6 and s.action == 0x1926 and s.action_timer == 2: break
                        if s.level == 6 and s.action == 0x1926 and s.action_timer == 2 and s.course_stars[9] == 0x21:
                            try_v081(v82_pads, wk_pads + to_tuples(c83[:cut]) + list(brake_pads) + tail83, wi, w82, f"cut{cut}_bf{bf}_m{int(mag)}")
                            if best is not None and (seg1["total_frames_after_seg1"] + best[0]) <= TARGET_TOT2: break
                if best is not None and (seg1["total_frames_after_seg1"] + best[0]) <= TARGET_TOT2: break
                jc.restore_mutable(gen, g, snap_w)
                bp = (0, *steer_to(s, 280.0, 980.0, 127.0))
                g.step_game(GamePad(*bp)); brake_pads.append(bp)
            if best is not None and (seg1["total_frames_after_seg1"] + best[0]) <= TARGET_TOT2: break
        if best is not None and (seg1["total_frames_after_seg1"] + best[0]) <= TARGET_TOT2: break
    if best is not None and (seg1["total_frames_after_seg1"] + best[0]) <= TARGET_TOT2: break

print(f"\nv5 Segment 2 done in {time.time()-t0:.1f}s: {len(hits)} live hits!", flush=True)
if best is None:
    sys.exit(1)

seg2_len, w82, wi, mode_lbl, req81, ef81, gt_w, ex_rng, stars_end, v82_pads, v83_pads, v81_pads = best
seg2_pads = pre_pads + v82_pads + v83_pads + v81_pads
out_data = {
    "seg2_len": len(seg2_pads),
    "total_frames_after_seg2": seg1["total_frames_after_seg1"] + len(seg2_pads),
    "exit_rng": f"{ex_rng:#06x}",
    "exit_idx": IDX[ex_rng],
    "stars": stars_end,
    "thi_mask": "0x7f",
    "sl_mask": "0x71",
    "splits": {
        "V080": len(v80_t),
        "V078": len(v78_t),
        "V079_dialed": len(v79_found),
        "US_THI_to_SL": len(ts_t),
        "V082_c82": len(v82_pads),
        "V083_headwait": len(v83_pads),
        "V081_exact": len(v81_pads),
    },
    "v083_meta": {"w82": w82, "walk_idx": wi, "mode": mode_lbl},
    "v081_meta": {"req_rng": req81, "slot_extra_f": ef81, "gt_wait_f": gt_w},
    "pads": [list(p) for p in seg2_pads],
}
(OUT / "v5_seg2_to_v081.json").write_text(json.dumps(out_data))
print(f"SAVED v5_seg2_to_v081.json: seg2={len(seg2_pads)}f total={out_data['total_frames_after_seg2']}f (SAVED {111801 - out_data['total_frames_after_seg2']}f vs v4!!) exit={ex_rng:#06x} splits={out_data['splits']}", flush=True)
