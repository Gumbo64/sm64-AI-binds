#!/usr/bin/env python3
"""Compile v2 Segment 1 (Pure US 7310M Order: TTM -> 2F Toad+BLJ -> THI V075 -> V076 -> LIVE V077 0x8143):
  unified_v000_v073_81star_jp.m64 (98,789f, 81*)
  -> V074 (743f, 2F Toad + BLJ -> Huge THI, 82*)
  -> V075 (520f, -1f SUB-ZERO course-only!, 83*, thi=0x02)
  -> V076 (264f Tiny THI hub + c76 with post-5th-Piranha dive-roll dial, 84*, thi=0x03)
  -> LIVE #348 V077 (THI:100c+S3, 3,633f base, 86*, thi=0x47, exit L6A2 THI 0x8143 IDX=16655)!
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
from apply_v075_fast import _load_pkg as load75
from apply_v077_exact import build_v077_from_l13a2, _load as load_v077_pkg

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
v077_pkg = load_v077_pkg()

# Combine #348's 33 All-4-Mod-4 slots + our 25 v077_l6a2_slots!
v077_slots = []
for sl in v077_pkg["micro_dial_slots"]:
    v077_slots.append({"ticks": int(sl["ticks"]), "extra_frames": int(sl["extra_frames"]), "req": sl["req_l6a2_rng"], "hub_pads": [tuple(p) for p in sl["hub_pads"]], "src": "348"})
for sl in json.loads((OUT / "v077_l6a2_slots.json").read_text())["slots"]:
    v077_slots.append({"ticks": int(sl["ticks"]), "extra_frames": int(sl["extra_frames"]), "req": sl["req_l6a2_rng"], "hub_pads": [tuple(p) for p in sl["hub_pads"]], "src": "s6"})
v077_slots = [sl for sl in v077_slots if sl["extra_frames"] <= 84]
v077_slots.sort(key=lambda x: x["extra_frames"])
min_t77 = min(sl["ticks"] for sl in v077_slots)
max_t77 = max(sl["ticks"] for sl in v077_slots)
print(f"Loaded {len(v077_slots)} combined V077 slots, ticks=[{min_t77}..{max_t77}] -> L13A2 0x8a22 (IDX={IDX[0x8a22]})", flush=True)

ANCHOR_PATH = ROOT / "runs/pass2_compile/unified_v000_v073_81star_jp.m64"
_, anchor = jc.load_m64(str(ANCHOR_PATH))
_, p73 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v073.m64"))
_, p74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))
_, mp = jc.load_m64(str(ROOT / "runs/pass2_compile/master_pass2_bowser3_jp.m64"))

v74_t = to_tuples(p74[len(p73):])           # 743f
p75_t = to_tuples(pkg75["_p75"])            # 520f
tiny_hub_t = to_tuples(mp[100468:100732])   # 264f
c76_pre_t = to_tuples(mp[99613:99613+615])  # 615f

g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor: g.step_game(p)
st_anchor = s.stars
for p in v74_t: g.step_game(GamePad(*p))
for p in p75_t: g.step_game(GamePad(*p))
for p in tiny_hub_t: g.step_game(GamePad(*p))
for p in c76_pre_t: g.step_game(GamePad(*p))
print(f"V076@615 ready: lv={s.level}A{s.area} act={s.action:#x} pos={[round(x,1) for x in s.pos]} thi={s.course_stars[12]:#04x} rng={s.rng:#06x} IDX={IDX[s.rng]}", flush=True)
snap615 = jc.dump_mutable(gen, g)

# Search dive-roll burn_f in [340..470] x small phase/radius tweaks to land on V077 slots (preferably <= +40f slot)!
best = None
hits = []
for rad, om, div_per in ((220.0, 0.16, 14), (240.0, 0.15, 13), (200.0, 0.17, 15), (230.0, 0.16, 12)):
    jc.restore_mutable(gen, g, snap615)
    burn_pads = []
    for f in range(420):
        ang = f * om
        tx, tz = -5950.0 + rad * math.cos(ang), -6050.0 + rad * math.sin(ang)
        sx, sy = steer_to(s, tx, tz, 127.0)
        btn = jc.B_BTN if (f % div_per == 4) else (jc.A_BTN if (f % div_per in (8, 9)) else 0)
        pad = (btn, sx, sy)
        g.step_game(GamePad(*pad))
        burn_pads.append(pad)
    for f in range(420, 580):
        rem_here = (IDX[0x8a22] - IDX[s.rng]) % 65114
        if 200 <= rem_here <= 1200:
            snap_b = jc.dump_mutable(gen, g)
            for mag, jph in ((127.0, 8), (118.0, 8), (108.0, 8), (127.0, 4), (127.0, 12)):
                jc.restore_mutable(gen, g, snap_b)
                tail76 = []
                got = False
                for wf in range(95):
                    sx, sy = steer_to(s, -6260.0, -6344.3, mag)
                    btn = jc.A_BTN if (wf % 20 == jph) else 0
                    pad = (btn, sx, sy)
                    g.step_game(GamePad(*pad))
                    tail76.append(pad)
                    if s.course_stars[12] & 0x01:
                        got = True; break
                if not got:
                    continue
                for _ in range(180):
                    pad = (0, 0, 0)
                    g.step_game(GamePad(*pad))
                    tail76.append(pad)
                    if s.level == 6 and s.area == 2 and s.action == 0x192d:
                        break
                if not (s.level == 6 and s.area == 2 and s.action == 0x192d and s.course_stars[12] == 0x03):
                    continue
                rem = (IDX[0x8a22] - IDX[s.rng]) % 65114
                if not (min_t77 - 12 <= rem <= max_t77 + 12):
                    continue
                cand_slots = [sl for sl in v077_slots if abs(sl["ticks"] - rem) <= 10]
                if not cand_slots:
                    continue
                snap_ex = jc.dump_mutable(gen, g)
                for sl in cand_slots:
                    jc.restore_mutable(gen, g, snap_ex)
                    for p in sl["hub_pads"]: g.step_game(GamePad(*p))
                    if s.level == 13 and s.area == 2 and s.rng == 0x8a22:
                        v77_c, gt_w, _ = build_v077_from_l13a2(s.gt)
                        for p in v77_c: g.step_game(GamePad(*p))
                        if s.level == 6 and s.area == 2 and (s.course_stars[12] & 0x47) == 0x47 and s.action == 0x192d:
                            v76_pads = tiny_hub_t + c76_pre_t + burn_pads + tail76
                            v77_pads = sl["hub_pads"] + v77_c
                            seg1_len = len(v74_t) + len(p75_t) + len(v76_pads) + len(v77_pads)
                            rec = (seg1_len, f, rad, div_per, mag, jph, sl["src"], sl["extra_frames"], gt_w, s.rng, s.stars, v76_pads, v77_pads)
                            hits.append(rec[:11])
                            print(f"  HIT! seg1={seg1_len}f (burn={f}f rad={rad} dp={div_per} v76={len(v76_pads)}f v77={len(v77_pads)}f[{sl['src']}+{sl['extra_frames']}f gtw={gt_w}f]) -> exit={s.rng:#06x} IDX={IDX[s.rng]} {s.stars}*!", flush=True)
                            if best is None or seg1_len < best[0]:
                                best = rec
                            break
            jc.restore_mutable(gen, g, snap_b)
        ang = f * om
        tx, tz = -5950.0 + rad * math.cos(ang), -6050.0 + rad * math.sin(ang)
        sx, sy = steer_to(s, tx, tz, 127.0)
        btn = jc.B_BTN if (f % div_per == 4) else (jc.A_BTN if (f % div_per in (8, 9)) else 0)
        pad = (btn, sx, sy)
        g.step_game(GamePad(*pad))
        burn_pads.append(pad)
        if best is not None and len(hits) >= 12:
            break
    if best is not None and len(hits) >= 12:
        break

print(f"\nv2 Segment 1 done in {time.time()-t0:.1f}s: {len(hits)} live-verified hits!", flush=True)
if best is None:
    sys.exit(1)

seg1_len, burn_f, rad, div_per, mag, jph, src77, ef77, gt_w, ex_rng, stars_end, v76_pads, v77_pads = best
seg1_pads = v74_t + p75_t + v76_pads + v77_pads
out_data = {
    "anchor_path": str(ANCHOR_PATH),
    "anchor_len": len(anchor),
    "anchor_stars": st_anchor,
    "seg1_len": len(seg1_pads),
    "total_frames_after_seg1": len(anchor) + len(seg1_pads),
    "exit_rng": f"{ex_rng:#06x}",
    "exit_idx": IDX[ex_rng],
    "stars": stars_end,
    "thi_mask": "0x47",
    "splits": {
        "V074_toad_blj_thi": len(v74_t),
        "V075_course_subzero": len(p75_t),
        "V076_piranha_dial": len(v76_pads),
        "V077_exact": len(v77_pads),
    },
    "v076_meta": {"burn_f": burn_f, "rad": rad, "div_per": div_per, "mag": mag, "jph": jph},
    "v077_meta": {"src": src77, "extra_frames": ef77, "gt_wait": gt_w},
    "pads": [list(p) for p in seg1_pads],
}
(OUT / "v2_seg1_to_v077.json").write_text(json.dumps(out_data))
print(f"SAVED v2_seg1_to_v077.json: seg1={len(seg1_pads)}f total={out_data['total_frames_after_seg1']}f stars={stars_end} exit={ex_rng:#06x} (IDX={IDX[ex_rng]}) splits={out_data['splits']}", flush=True)
