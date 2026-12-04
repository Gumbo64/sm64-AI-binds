#!/usr/bin/env python3
"""Compile v2 (0xd5f4 Edition) Segment 2:
  v2_seg1_to_v077.json (105,244f, 86*, thi=0x47, 0x8143)
  -> THI 7/7: mp_80 (1625f) -> V079 (0-GP 1-step, 1218f) -> V078 (910f) = 3753f (89*, thi=0x7f)
  -> US THI->SL (342f, -640f vs v1!)
  -> V082 (1f + c82 = 470f, 90*, sl=0x20)
  -> V083 (SL:S1 Snowman's Big Head with ~50f Snowman-head wait @ 45 t/f, 91*, sl=0x21)
  -> LIVE #334 V081 (SL:100c+S5, ~1,690f, 93*, sl=0x71, exit L6A2 SL act=0x1926 at=2)!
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
seg1 = json.loads((OUT / "v2_seg1_to_v077.json").read_text())
old_seg2 = json.loads((OUT / "v2_seg2_to_v081.json").read_text())
sl_walks = json.loads((OUT / "sl_cheap_dust_walks.json").read_text())
v081_slots = json.loads((OUT / "v081_sl_wide_slots.json").read_text())["slots"]
v081_slots.sort(key=lambda x: x["extra_frames"])

_, anchor = jc.load_m64(seg1["anchor_path"])
_, p81 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v081.m64"))
_, p82 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v082.m64"))
_, p83 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v083.m64"))

# Reuse exact verified THI 7/7 (3753f) + US THI->SL (342f) prefix from v2_seg2_to_v081.json!
n_pre = old_seg2["splits"]["V078"] + old_seg2["splits"]["V079"] + old_seg2["splits"]["V080"] + old_seg2["splits"]["US_THI_to_SL"]
pre_pads = [tuple(p) for p in old_seg2["pads"][:n_pre]]
v82_pads = [(0, 0, 0)] + to_tuples(p82[len(p81):])  # 470f!
c83 = p83[len(p82) + 250:]  # aligns 1:1 with sl_walks (250f) -> enters L10A2 at frame 250!
cut_c83 = 510 - 250  # 260 (steer onto side of Snowman's head, missing star!)

g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor: g.step_game(p)
for p in seg1["pads"]: g.step_game(GamePad(*p))
for p in pre_pads: g.step_game(GamePad(*p))
for p in v82_pads: g.step_game(GamePad(*p))
print(f"Post-V082: lv={s.level}A{s.area} act={s.action:#x} at={s.action_timer} stars={s.stars} sl={s.course_stars[9]:#04x} rng={s.rng:#06x} IDX={IDX[s.rng]}", flush=True)
snap_post82 = jc.dump_mutable(gen, g)

# Check V083 cut_c83 landing on Snowman's head!
w0 = [tuple(p) for p in sl_walks[0]["pads"]]
for p in w0: g.step_game(GamePad(*p))
for p in c83[:cut_c83]: g.step_game(p)
print(f"V083 @cut_c83 ({cut_c83}): lv={s.level}A{s.area} act={s.action:#x} pos={[round(x,1) for x in s.pos]} rng={s.rng:#06x} IDX={IDX[s.rng]}", flush=True)

# Search sl_walks[0..11] x brake_f in [2..26] (only ~+5..25f total!) to land dead-center on v081_sl_wide_slots!
best = None
hits = []
for wi, wk in enumerate(sl_walks[:12]):
    jc.restore_mutable(gen, g, snap_post82)
    wk_pads = [tuple(p) for p in wk["pads"]]
    for p in wk_pads: g.step_game(GamePad(*p))
    for p in c83[:cut_c83]: g.step_game(p)
    if s.level != 10 or s.area != 1 or s.pos[1] < 4000.0:
        continue
    brake_pads = []
    for brake_f in range(0, 28):
        snap_w = jc.dump_mutable(gen, g)
        if not (s.course_stars[9] & 0x01):
            for mag, j0 in ((127.0, 0), (118.0, 0), (108.0, 0), (96.0, 0), (127.0, 2), (112.0, 3)):
                jc.restore_mutable(gen, g, snap_w)
                tail83 = []
                got = False
                for f in range(55):
                    sx, sy = steer_to(s, 607.6, 761.1, mag)
                    btn = jc.A_BTN if (s.action in (0x386, 0x880456) and (f + j0) % 4 == 0) else 0
                    pad = (btn, sx, sy)
                    g.step_game(GamePad(*pad))
                    tail83.append(pad)
                    if s.course_stars[9] & 0x01:
                        got = True; break
                if not got: continue
                for _ in range(180):
                    pad = (0, 0, 0)
                    g.step_game(GamePad(*pad))
                    tail83.append(pad)
                    if s.level == 6 and s.action == 0x1926 and s.action_timer == 2:
                        break
                if not (s.level == 6 and s.action == 0x1926 and s.action_timer == 2 and s.course_stars[9] == 0x21):
                    continue
                rem = (IDX[0x3f3e] - IDX[s.rng]) % 65114
                if wi == 0 and mag == 127.0 and j0 == 0 and brake_f % 3 == 0:
                    print(f"    diag wk=0 bf={brake_f:2d}: exit_IDX={IDX[s.rng]} rem={rem}", flush=True)
                if not (100 <= rem <= 380): continue
                cand_slots = [sl for sl in v081_slots if abs(sl["ticks"] - rem) <= 8]
                if not cand_slots: continue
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
                                v83_pads = wk_pads + to_tuples(c83[:cut_c83]) + list(brake_pads) + tail83
                                v81_pads = h81 + v81_c + pad_end
                                seg2_len = len(pre_pads) + len(v82_pads) + len(v83_pads) + len(v81_pads)
                                rec = (seg2_len, wi, brake_f, mag, sl["req_l6a2_rng"], sl["extra_frames"], gt_w, s.rng, s.stars, v83_pads, v81_pads)
                                hits.append(rec[:9])
                                print(f"  HIT! seg2={seg2_len}f (wk={wi} bf={brake_f} mag={mag} v83={len(v83_pads)}f v81={len(v81_pads)}f[+{sl['extra_frames']}f gtw={gt_w}f]) -> exit={s.rng:#06x} IDX={IDX[s.rng]} {s.stars}*!", flush=True)
                                if best is None or seg2_len < best[0]:
                                    best = rec
                                break
        jc.restore_mutable(gen, g, snap_w)
        bp = (0, *steer_to(s, 280.0, 980.0, 127.0))
        g.step_game(GamePad(*bp))
        brake_pads.append(bp)
        if best is not None and len(hits) >= 12: break
    if best is not None and len(hits) >= 12: break

print(f"\nv2(0xd5f4) Segment 2 done in {time.time()-t0:.1f}s: {len(hits)} live-verified hits!", flush=True)
if best is None:
    sys.exit(1)

seg2_len, wi, wait_f, mag, req81, ef81, gt_w, ex_rng, stars_end, v83_pads, v81_pads = best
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
        "V080": old_seg2["splits"]["V080"],
        "V079": old_seg2["splits"]["V079"],
        "V078": old_seg2["splits"]["V078"],
        "US_THI_to_SL": old_seg2["splits"]["US_THI_to_SL"],
        "V082_c82": len(v82_pads),
        "V083_headwait": len(v83_pads),
        "V081_exact": len(v81_pads),
    },
    "v083_meta": {"walk_idx": wi, "wait_f": wait_f, "mag": mag},
    "v081_meta": {"req_rng": req81, "slot_extra_f": ef81, "gt_wait_f": gt_w},
    "pads": [list(p) for p in seg2_pads],
}
(OUT / "v2_d5f4_seg2_to_v081.json").write_text(json.dumps(out_data))
print(f"SAVED v2_d5f4_seg2_to_v081.json: seg2={len(seg2_pads)}f total={out_data['total_frames_after_seg2']}f stars={stars_end} exit={ex_rng:#06x} splits={out_data['splits']}", flush=True)
