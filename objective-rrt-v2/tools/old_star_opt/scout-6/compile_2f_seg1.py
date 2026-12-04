#!/usr/bin/env python3
"""Compile Segment 1 of 2F directly atop unified_v000_v073_81star_jp.m64 (98,789f, 81*):
unified_v000_v073 (98,789f, 81*, BoB..TTM all 8 7/7!)
  -> V074[:528] (2F Toad, 82*)
  -> Bridge 1 (toad_to_sl, 501f)
  -> V083 (SL:S1, c83, 83*, sl=0x01)
  -> V084 (SL:S2 Chill Bully, 84*, sl=0x03, with dust walk + pre-star snow-wait @ 91 t/f!)
  -> LIVE V081 (SL:100c+S5, 86*, sl=0x53, exit L6A2 SL act=0x1926 at=2)!
"""
import sys, json, math, time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/tas120-explorer/2f_exact_rng"))
import jp_core as jc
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
    sx = int(max(-127, min(127, round(-mag * math.sin(rel)))))
    sy = int(max(-127, min(127, round(mag * math.cos(rel)))))
    return sx, sy

t0 = time.time()
gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
bridges = json.loads((OUT / "hub_bridges_2f.json").read_text())
sl_walks = json.loads((OUT / "sl_cheap_dust_walks.json").read_text())
v081_slots = json.loads((OUT / "v081_sl_wide_slots.json").read_text())["slots"]
v081_slots.sort(key=lambda x: x["extra_frames"])

ANCHOR_PATH = ROOT / "runs/pass2_compile/unified_v000_v073_81star_jp.m64"
_, anchor = jc.load_m64(str(ANCHOR_PATH))
_, p73 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v073.m64"))
_, p74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))
_, p82 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v082.m64"))
_, p83 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v083.m64"))
_, p84 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v084.m64"))

c83 = p83[len(p82) + 251:]
c84 = p84[len(p83) + 250:]
cut_c84 = 262

g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor: g.step_game(p)
st_anchor = s.stars
toad_pads = [(p.button, p.stick_x, p.stick_y) for p in p74[len(p73):len(p73)+528]]
for p in toad_pads: g.step_game(jc.GamePad(*p))
b1_pads = [tuple(p) for p in bridges["toad_to_sl"]["pads"]]
for p in b1_pads: g.step_game(jc.GamePad(*p))
c83_pads = [(p.button, p.stick_x, p.stick_y) for p in c83]
for p in c83_pads: g.step_game(jc.GamePad(*p))
print(f"Post-V083: lv={s.level}A{s.area} act={s.action:#x} at={s.action_timer} sl={s.course_stars[9]:#04x} stars={s.stars} rng={s.rng:#06x} IDX={IDX[s.rng]} gt={s.gt}", flush=True)
snap_post83 = jc.dump_mutable(gen, g)

# Search sl_walks x wait_f x mag for fastest LIVE V081 completion!
best = None
hits = []
for wi, wk in enumerate(sl_walks[:8]):
    jc.restore_mutable(gen, g, snap_post83)
    wk_pads = [tuple(p) for p in wk["pads"]]
    for p in wk_pads: g.step_game(jc.GamePad(*p))
    for p in c84[:cut_c84]: g.step_game(p)
    if s.level != 10 or s.area != 1 or s.pos[2] > -3000.0:
        continue
    aside_pads = []
    for _ in range(25):
        sx, sy = steer_to(s, 350.0, -4550.0, 127.0)
        pad = (0, sx, sy)
        g.step_game(jc.GamePad(*pad))
        aside_pads.append(pad)
    for _ in range(175):
        g.step_game(jc.GamePad(0, 0, 0))
    for wait_f in range(175, 225):
        cur_idx = IDX[s.rng]
        fwd = (IDX[0x3f3e] - cur_idx) % 65114
        if 10500 <= fwd <= 14500:
            snap_w = jc.dump_mutable(gen, g)
            for mag, jph in ((127.0, 8), (120.0, 8), (112.0, 8), (102.0, 8), (127.0, 5), (127.0, 11)):
                jc.restore_mutable(gen, g, snap_w)
                tail_pads = []
                got = False
                for f in range(80):
                    sx, sy = steer_to(s, 154.6, -4377.9, mag)
                    btn = jc.A_BTN if (f % 20 == jph and s.pos[1] < 1360) else 0
                    pad = (btn, sx, sy)
                    g.step_game(jc.GamePad(*pad))
                    tail_pads.append(pad)
                    if s.course_stars[9] & 0x02:
                        got = True
                        break
                if not got:
                    continue
                for _ in range(200):
                    pad = (0, 0, 0)
                    g.step_game(jc.GamePad(*pad))
                    tail_pads.append(pad)
                    if s.level == 6 and s.action == 0x1926 and s.action_timer == 2:
                        break
                if s.level != 6 or s.action != 0x1926 or s.action_timer != 2:
                    continue
                rem = (IDX[0x3f3e] - IDX[s.rng]) % 65114
                if not (100 <= rem <= 380):
                    continue
                cand_slots = [sl for sl in v081_slots if abs(sl["ticks"] - rem) <= 8]
                if not cand_slots:
                    continue
                snap_exit84 = jc.dump_mutable(gen, g)
                for sl in cand_slots:
                    jc.restore_mutable(gen, g, snap_exit84)
                    h81 = [tuple(p) for p in sl["hub_pads"]]
                    for p in h81: g.step_game(jc.GamePad(*p))
                    if s.level == 10 and s.area == 2 and s.rng == 0x3f3e:
                        snap_l10 = jc.dump_mutable(gen, g)
                        for extra64 in (0, 64):
                            jc.restore_mutable(gen, g, snap_l10)
                            v81_c, gt_w, _ = build_v081_from_l10a2(s.gt, extra64=extra64)
                            for p in v81_c: g.step_game(jc.GamePad(*p))
                            if s.level == 6 and s.area == 2 and s.course_stars[9] == 0x53 and s.action == 0x1926:
                                pad_end = []
                                while s.action_timer < 2:
                                    g.step_game(jc.GamePad(0, 0, 0))
                                    pad_end.append((0, 0, 0))
                                v84_pads = wk_pads + [(p.button, p.stick_x, p.stick_y) for p in c84[:cut_c84]] + aside_pads + [(0,0,0)] * wait_f + tail_pads
                                v81_pads = h81 + v81_c + pad_end
                                tot_len = len(toad_pads) + len(b1_pads) + len(c83_pads) + len(v84_pads) + len(v81_pads)
                                ex_rng = s.rng
                                rec = (tot_len, wi, wait_f, mag, jph, sl["req_l6a2_rng"], sl["extra_frames"], gt_w, ex_rng, s.stars, len(v84_pads), len(v81_pads), v84_pads, v81_pads)
                                hits.append(rec[:12])
                                print(f"  HIT! seg1={tot_len}f (wk={wi} wait={wait_f} mag={mag} slot={sl['req_l6a2_rng']} +{sl['extra_frames']}f gt_w={gt_w}f v84={len(v84_pads)}f v81={len(v81_pads)}f) -> exit={ex_rng:#06x} IDX={IDX[ex_rng]} {s.stars}*!", flush=True)
                                if best is None or tot_len < best[0]:
                                    best = rec
                                break
            jc.restore_mutable(gen, g, snap_w)
        g.step_game(jc.GamePad(0, 0, 0))
    if best is not None and len(hits) >= 10:
        break

print(f"\nSegment 1 done in {time.time()-t0:.1f}s: {len(hits)} live-verified hits!", flush=True)
if best is None:
    sys.exit(1)

tot_len, wi, wait_f, mag, jph, req_rng, sl_ef, gt_w, ex_rng, stars_end, l84, l81, v84_pads, v81_pads = best
seg1_pads = toad_pads + b1_pads + c83_pads + v84_pads + v81_pads
out_data = {
    "anchor_path": str(ANCHOR_PATH),
    "anchor_len": len(anchor),
    "anchor_stars": st_anchor,
    "seg1_len": len(seg1_pads),
    "total_frames_after_seg1": len(anchor) + len(seg1_pads),
    "exit_rng": f"{ex_rng:#06x}",
    "exit_idx": IDX[ex_rng],
    "stars": stars_end,
    "sl_mask": "0x53",
    "splits": {
        "V074_toad": len(toad_pads),
        "Bridge1_toad_to_sl": len(b1_pads),
        "V083_c83": len(c83_pads),
        "V084_snowdial": len(v84_pads),
        "V081_exact": len(v81_pads),
    },
    "v084_meta": {"walk_idx": wi, "wait_f": wait_f, "mag": mag, "jph": jph},
    "v081_meta": {"req_rng": req_rng, "slot_extra_f": sl_ef, "gt_wait_f": gt_w},
    "pads": [list(p) for p in seg1_pads],
}
(OUT / "seg1_to_v081.json").write_text(json.dumps(out_data))
print(f"SAVED seg1_to_v081.json: seg1={len(seg1_pads)}f total={len(anchor)+len(seg1_pads)}f stars={stars_end} exit={ex_rng:#06x} (IDX={IDX[ex_rng]}) splits={out_data['splits']}", flush=True)
