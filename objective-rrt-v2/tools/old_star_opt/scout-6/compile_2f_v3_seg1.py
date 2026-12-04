#!/usr/bin/env python3
"""Compile v3 Segment 1 (v2-tuned: star-adjacent V076 skid-flip + immediate star-grab -> seg1 <= 6,355f to unlock -64f V081 cycle!):
  Target: seg1 <= 6,360f (currently 6,379f) so Post-V082 gt <= 109,715 -> V081 snaps onto 112,057f (-128f vs v2)!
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

v077_slots = []
for sl in v077_pkg["micro_dial_slots"]:
    v077_slots.append({"ticks": int(sl["ticks"]), "extra_frames": int(sl["extra_frames"]), "req": sl["req_l6a2_rng"], "hub_pads": [tuple(p) for p in sl["hub_pads"]], "src": "348"})
for sl in json.loads((OUT / "v077_l6a2_slots.json").read_text())["slots"]:
    v077_slots.append({"ticks": int(sl["ticks"]), "extra_frames": int(sl["extra_frames"]), "req": sl["req_l6a2_rng"], "hub_pads": [tuple(p) for p in sl["hub_pads"]], "src": "s6"})
v077_slots = [sl for sl in v077_slots if sl["extra_frames"] <= 35]
v077_slots.sort(key=lambda x: x["extra_frames"])
min_t77 = min(sl["ticks"] for sl in v077_slots)
max_t77 = max(sl["ticks"] for sl in v077_slots)
print(f"Loaded {len(v077_slots)} fast V077 slots (ef<=35), ticks=[{min_t77}..{max_t77}]", flush=True)

ANCHOR_PATH = ROOT / "runs/pass2_compile/unified_v000_v073_81star_jp.m64"
_, anchor = jc.load_m64(str(ANCHOR_PATH))
_, p73 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v073.m64"))
_, p74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))
_, mp = jc.load_m64(str(ROOT / "runs/pass2_compile/master_pass2_bowser3_jp.m64"))

v74_t = to_tuples(p74[len(p73):])
p75_t = to_tuples(pkg75["_p75"])
tiny_hub_t = to_tuples(mp[100468:100732])
c76_pre_t = to_tuples(mp[99613:99613+615])

g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor: g.step_game(p)
st_anchor = s.stars
for p in v74_t: g.step_game(GamePad(*p))
for p in p75_t: g.step_game(GamePad(*p))
for p in tiny_hub_t: g.step_game(GamePad(*p))
for p in c76_pre_t: g.step_game(GamePad(*p))
snap615 = jc.dump_mutable(gen, g)

best = None
hits = []
# Star-adjacent & diagonal skid configs (and keep our known 6379f baseline!)
configs = [
    (4, -6200, -6100, 350, 0),
    (4, -6200, -6180, 260, 0),
    (4, -6150, -6150, 300, 300),
    (6, -6200, -6150, 300, 0),
    (6, -6150, -6150, 280, 280),
    (8, -6200, -6150, 320, 0),
    (9, -6200, -6100, 350, 0),
    (9, -6200, -6180, 260, 0),
    (9, -6150, -6150, 300, 300),
    (15, -6200, -6180, 280, 0),
    (16, -6200, -6180, 280, 0),
    (7, -6200, -6150, 320, 0),
]

for per, cx, cz, ampx, ampz in configs:
    jc.restore_mutable(gen, g, snap615)
    burn_pads = []
    for f in range(360):
        side = 1 if (f // per) % 2 == 0 else -1
        sx, sy = steer_to(s, cx + side*ampx, cz + side*ampz)
        pad = (0, sx, sy)
        g.step_game(GamePad(*pad))
        burn_pads.append(pad)
    for f in range(360, 455):
        if best is not None and (len(v74_t) + len(p75_t) + len(tiny_hub_t) + len(c76_pre_t) + f + 122 + 3633) >= best[0]:
            break
        rem_here = (IDX[0x8a22] - IDX[s.rng]) % 65114
        if 350 <= rem_here <= 1250:
            snap_b = jc.dump_mutable(gen, g)
            for mag, jmode in ((127.0, 0), (127.0, 1), (118.0, 0), (108.0, 0)):
                jc.restore_mutable(gen, g, snap_b)
                tail76 = []
                got = False
                for wf in range(42):
                    sx, sy = steer_to(s, -6260.0, -6344.3, mag)
                    d = math.hypot(s.pos[0] + 6260.0, s.pos[2] + 6344.3)
                    if jmode == 0:
                        btn = jc.A_BTN if (d < 160.0 and wf % 3 == 0) else 0
                    else:
                        btn = jc.B_BTN if (d < 200.0 and wf == 1) else (jc.A_BTN if (d < 150.0 and wf % 4 == 0) else 0)
                    pad = (btn, sx, sy)
                    g.step_game(GamePad(*pad))
                    tail76.append(pad)
                    if s.course_stars[12] & 0x01:
                        got = True; break
                if not got:
                    continue
                for _ in range(150):
                    pad = (0, 0, 0)
                    g.step_game(GamePad(*pad))
                    tail76.append(pad)
                    if s.level == 6 and s.area == 2 and s.action == 0x192d:
                        break
                if not (s.level == 6 and s.area == 2 and s.action == 0x192d and s.course_stars[12] == 0x03):
                    continue
                rem = (IDX[0x8a22] - IDX[s.rng]) % 65114
                if not (min_t77 - 10 <= rem <= max_t77 + 10):
                    continue
                cand_slots = [sl for sl in v077_slots if abs(sl["ticks"] - rem) <= 10]
                if not cand_slots:
                    continue
                snap_ex = jc.dump_mutable(gen, g)
                for sl in cand_slots:
                    if best is not None and (len(v74_t) + len(p75_t) + len(tiny_hub_t) + len(c76_pre_t) + f + len(tail76) + 3633 + sl["extra_frames"]) >= best[0]:
                        continue
                    jc.restore_mutable(gen, g, snap_ex)
                    for p in sl["hub_pads"]: g.step_game(GamePad(*p))
                    if s.level == 13 and s.area == 2 and s.rng == 0x8a22:
                        v77_c, gt_w, _ = build_v077_from_l13a2(s.gt)
                        for p in v77_c: g.step_game(GamePad(*p))
                        if s.level == 6 and s.area == 2 and (s.course_stars[12] & 0x47) == 0x47 and s.action == 0x192d:
                            v76_pads = tiny_hub_t + c76_pre_t + burn_pads + tail76
                            v77_pads = sl["hub_pads"] + v77_c
                            seg1_len = len(v74_t) + len(p75_t) + len(v76_pads) + len(v77_pads)
                            rec = (seg1_len, f, per, cx, cz, mag, jmode, sl["src"], sl["extra_frames"], gt_w, s.rng, s.stars, v76_pads, v77_pads)
                            hits.append(rec[:12])
                            if best is None or seg1_len < best[0]:
                                best = rec
                                print(f"  NEW BEST! seg1={seg1_len}f (burn={f}f per={per} tail={len(tail76)}f v76={len(v76_pads)}f v77={len(v77_pads)}f[{sl['src']}+{sl['extra_frames']}f gtw={gt_w}f]) -> exit={s.rng:#06x}!", flush=True)
                            break
            jc.restore_mutable(gen, g, snap_b)
        side = 1 if (f // per) % 2 == 0 else -1
        sx, sy = steer_to(s, cx + side*ampx, cz + side*ampz)
        pad = (0, sx, sy)
        g.step_game(GamePad(*pad))
        burn_pads.append(pad)

print(f"\nv3 Seg 1 tuned done in {time.time()-t0:.1f}s: {len(hits)} hits!", flush=True)
if best is None:
    sys.exit(0)

# Only overwrite if strictly better than existing v3_seg1_to_v077.json!
prev_path = OUT / "v3_seg1_to_v077.json"
if prev_path.exists() and json.loads(prev_path.read_text())["seg1_len"] <= best[0]:
    print(f"Existing v3_seg1_to_v077.json ({json.loads(prev_path.read_text())['seg1_len']}f) <= new best ({best[0]}f); keeping existing!", flush=True)
    sys.exit(0)

seg1_len, burn_f, per, cx, cz, mag, jmode, src77, ef77, gt_w, ex_rng, stars_end, v76_pads, v77_pads = best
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
        "V076_piranha_skid_dial": len(v76_pads),
        "V077_exact": len(v77_pads),
    },
    "v076_meta": {"burn_f": burn_f, "per": per, "cx": cx, "cz": cz, "mag": mag, "jmode": jmode},
    "v077_meta": {"src": src77, "extra_frames": ef77, "gt_wait": gt_w},
    "pads": [list(p) for p in seg1_pads],
}
prev_path.write_text(json.dumps(out_data))
print(f"UPDATED v3_seg1_to_v077.json: seg1={len(seg1_pads)}f (saved {6455 - len(seg1_pads)}f vs v2!) total={out_data['total_frames_after_seg1']}f exit={ex_rng:#06x} splits={out_data['splits']}", flush=True)
