#!/usr/bin/env python3
"""Compile v2 Segment 2 (Pure US 7310M Order: THI 7/7 -> US THI->SL (342f!) -> SL V083..V086 -> LIVE V081):
  v2_seg1_to_v077.json (105,244f, 86*, thi=0x47, exit 0x8143)
  -> THI 7/7 (fastest of V078->V079->V080 vs V078->V080->V079, 89*, thi=0x7f)
  -> US THI->SL (342f, -640f vs v1 Bridge 2!)
  -> V083 (c83, 386f, 90*) -> V084 (756f, 91*) -> V085 (567f, 92*)
  -> V086@536 (150 t/f pre-box snow-dial, 93*, sl=0x0f)
  -> LIVE #334 V081 (SL:100c+S5, ~1,680f, 95*, sl=0x5f, exit L6A2 SL act=0x1926 at=2)!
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
post77 = json.loads((OUT / "post_v077_to_v092_from_0xa71d.json").read_text())
sl_walks = json.loads((OUT / "sl_cheap_dust_walks.json").read_text())
v081_slots = json.loads((OUT / "v081_sl_wide_slots.json").read_text())["slots"]
v081_slots.sort(key=lambda x: x["extra_frames"])
pkg75 = load75()

_, anchor = jc.load_m64(seg1["anchor_path"])
_, mp = jc.load_m64(str(ROOT / "runs/pass2_compile/master_pass2_bowser3_jp.m64"))
_, p79 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v079.m64"))
_, s3_80 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v080_thi_s6_wiggler_opt.m64"))
_, p82 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v082.m64"))
_, p83 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v083.m64"))
_, p84 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v084.m64"))
_, p85 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v085.m64"))
_, p86 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v086.m64"))

seq78_t = [tuple(p) for p in post77["seq78_pads"]]
seq79_t = [tuple(p) for p in post77["seq79_pads"]]  # 1191f direct!
c79_t = seq79_t[329:]
s3_80_t = to_tuples(s3_80[len(p79):])               # 1635f
mp_80_t = to_tuples(mp[102259:103884])              # 1625f
thi_to_sl_t = to_tuples(mp[103884:104226])          # 342f!
c83_t = to_tuples(p83[len(p82)+251:])               # 386f
v84_t = to_tuples(p84[len(p83):])                   # 756f
v85_t = to_tuples(p85[len(p84):])                   # 567f
c86 = p86[len(p85)+250:]
cut_c86 = 536 - 250  # 286

g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor: g.step_game(p)
for p in seg1["pads"]: g.step_game(GamePad(*p))
snap77 = jc.dump_mutable(gen, g)

# Fastest 0-GP THI 7/7 closure: mp_80 (1625f) -> V079 (ng=0, ns=1, hf=2, ~1210f) -> V078 (910f) = ~3745f (-95f vs 3840f)!
thi_all_pads = list(mp_80_t)
for p in mp_80_t: g.step_game(GamePad(*p))
assert s.level == 6 and (s.course_stars[12] & 0x20)
v79_p = [(0,0,0)]
g.step_game(GamePad(0,0,0))
pre79 = pkg75["_hub"][:pkg75["hub_dial_cut"]] + pkg75["_stand"]
for p in pre79: g.step_game(p)
v79_p.extend(to_tuples(pre79))
cam = jc.read_i16(s.base, jc.JP["gLakituState"] + jc.LAKITU_yaw)
ps = _pad_toward_world(cam, 16384, 0, 127)
for pp in (ps, ps, GamePad(0,0,0), GamePad(0,0,0), GamePad(0,0,0)):
    g.step_game(pp); v79_p.append((pp.button, pp.stick_x, pp.stick_y))
for _ in range(25):
    if s.action == 0xc400201: break
    g.step_game(GamePad(0,0,0)); v79_p.append((0,0,0))
ok_bf, bf_out = _backflip_into_huge_thi(g, s)
assert ok_bf
v79_p.extend(to_tuples(bf_out))
for p in c79_t: g.step_game(GamePad(*p))
v79_p.extend(c79_t)
assert s.level == 6 and (s.course_stars[12] & 0x10)
thi_all_pads.extend(v79_p)
for p in seq78_t: g.step_game(GamePad(*p))
assert s.level == 6 and s.course_stars[12] == 0x7f
thi_all_pads.extend(seq78_t)
thi_tag = "mp80_V079_0gp1s_V078"
l80 = len(mp_80_t); l79 = len(v79_p)
print(f"Chosen THI 7/7: {thi_tag} (V080={l80}f + V079={l79}f + V078={len(seq78_t)}f = {len(thi_all_pads)}f) exit_IDX={IDX[s.rng]}", flush=True)

# Advance through US THI->SL (342f!) -> c83 -> v84 -> v85!
align_sl = []
snap_a80 = jc.dump_mutable(gen, g)
for tr in (0, 1):
    jc.restore_mutable(gen, g, snap_a80)
    if tr:
        g.step_game(GamePad(0,0,0))
    for p in thi_to_sl_t: g.step_game(GamePad(*p))
    if s.level == 10:
        if tr: align_sl = [(0,0,0)]
        break
assert s.level == 10, "US THI->SL failed!"
for p in c83_t: g.step_game(GamePad(*p))
for p in v84_t: g.step_game(GamePad(*p))
for p in v85_t: g.step_game(GamePad(*p))
print(f"Post-V085: lv={s.level}A{s.area} act={s.action:#x} at={s.action_timer} stars={s.stars} sl={s.course_stars[9]:#04x} rng={s.rng:#06x} IDX={IDX[s.rng]}", flush=True)
snap_post85 = jc.dump_mutable(gen, g)

# Calibrate V086@536 snow-dial -> exit IDX relative to V081 target 0x3f3e (IDX=47375)!
w0 = [tuple(p) for p in sl_walks[0]["pads"]]
jc.restore_mutable(gen, g, snap_post85)
for p in w0: g.step_game(GamePad(*p))
for p in c86[:cut_c86]: g.step_game(p)
snap_c86 = jc.dump_mutable(gen, g)
for tw in (80, 120, 150, 180, 210):
    jc.restore_mutable(gen, g, snap_c86)
    for _ in range(25):
        sx, sy = steer_to(s, -4600.0, 5800.0, 127.0)
        g.step_game(GamePad(0, sx, sy))
    for _ in range(tw): g.step_game(GamePad(0,0,0))
    got = False
    for f in range(250):
        sx, sy = steer_to(s, -4757.6, 5951.7, 127.0)
        d = math.hypot(s.pos[0]+4757.6, s.pos[2]-5951.7)
        btn = jc.A_BTN if (d < 140.0 and (f%18 in (2,3,4,5,6))) else 0
        g.step_game(GamePad(btn, sx, sy))
        if s.course_stars[9] & 0x08: got = True; break
    if got:
        for _ in range(200):
            g.step_game(GamePad(0,0,0))
            if s.level == 6 and s.action == 0x1926 and s.action_timer == 2: break
        print(f"  Calib V086@536 wait={tw:3d}f: sl={s.course_stars[9]:#04x} exit_IDX={IDX[s.rng]} rem_to_3f3e={(IDX[0x3f3e]-IDX[s.rng])%65114}", flush=True)

# Search sl_walks[0..7] x wait_f x mag to hit v081_sl_wide_slots LIVE -> SL=0x5f (95*)!
best = None
hits = []
for wi, wk in enumerate(sl_walks[:8]):
    jc.restore_mutable(gen, g, snap_post85)
    wk_pads = [tuple(p) for p in wk["pads"]]
    for p in wk_pads: g.step_game(GamePad(*p))
    for p in c86[:cut_c86]: g.step_game(p)
    if s.level != 10 or s.area != 1 or s.pos[2] < 4500.0:
        continue
    aside_pads = []
    for _ in range(25):
        sx, sy = steer_to(s, -4600.0, 5800.0, 127.0)
        pad = (0, sx, sy)
        g.step_game(GamePad(*pad))
        aside_pads.append(pad)
    for _ in range(70): g.step_game(GamePad(0,0,0))
    for wait_f in range(70, 260):
        # Quick pre-filter: V086 tail adds ~12000..22000t; check rem_from_here in [6000..28000]
        fwd_w = (IDX[0x3f3e] - IDX[s.rng]) % 65114
        if 6000 <= fwd_w <= 28000:
            snap_w = jc.dump_mutable(gen, g)
            for mag, j0 in ((127.0, 2), (120.0, 2), (112.0, 2), (127.0, 6), (127.0, 10)):
                jc.restore_mutable(gen, g, snap_w)
                tail86 = []
                got = False
                for f in range(250):
                    sx, sy = steer_to(s, -4757.6, 5951.7, mag)
                    d = math.hypot(s.pos[0]+4757.6, s.pos[2]-5951.7)
                    btn = jc.A_BTN if (d < 140.0 and ((f + j0) % 18 in (2,3,4,5,6))) else 0
                    pad = (btn, sx, sy)
                    g.step_game(GamePad(*pad))
                    tail86.append(pad)
                    if s.course_stars[9] & 0x08: got = True; break
                if not got: continue
                for _ in range(200):
                    pad = (0,0,0)
                    g.step_game(GamePad(*pad))
                    tail86.append(pad)
                    if s.level == 6 and s.action == 0x1926 and s.action_timer == 2: break
                if not (s.level == 6 and s.action == 0x1926 and s.action_timer == 2 and s.course_stars[9] == 0x0f):
                    continue
                rem = (IDX[0x3f3e] - IDX[s.rng]) % 65114
                if not (100 <= rem <= 380): continue
                cand_slots = [sl for sl in v081_slots if abs(sl["ticks"] - rem) <= 8]
                if not cand_slots: continue
                snap_e86 = jc.dump_mutable(gen, g)
                for sl in cand_slots:
                    jc.restore_mutable(gen, g, snap_e86)
                    h81 = [tuple(p) for p in sl["hub_pads"]]
                    for p in h81: g.step_game(GamePad(*p))
                    if s.level == 10 and s.area == 2 and s.rng == 0x3f3e:
                        snap_l10 = jc.dump_mutable(gen, g)
                        for extra64 in (0, 64):
                            jc.restore_mutable(gen, g, snap_l10)
                            v81_c, gt_w, _ = build_v081_from_l10a2(s.gt, extra64=extra64)
                            for p in v81_c: g.step_game(GamePad(*p))
                            if s.level == 6 and s.area == 2 and s.course_stars[9] == 0x5f and s.action == 0x1926:
                                pad_end = []
                                while s.action_timer < 2:
                                    g.step_game(GamePad(0,0,0)); pad_end.append((0,0,0))
                                v86_pads = wk_pads + to_tuples(c86[:cut_c86]) + aside_pads + [(0,0,0)]*wait_f + tail86
                                v81_pads = h81 + v81_c + pad_end
                                seg2_len = len(thi_all_pads) + len(align_sl) + len(thi_to_sl_t) + len(c83_t) + len(v84_t) + len(v85_t) + len(v86_pads) + len(v81_pads)
                                rec = (seg2_len, wi, wait_f, mag, j0, sl["req_l6a2_rng"], sl["extra_frames"], gt_w, s.rng, s.stars, v86_pads, v81_pads)
                                hits.append(rec[:10])
                                print(f"  HIT! seg2={seg2_len}f (wk={wi} wait={wait_f} v86={len(v86_pads)}f v81={len(v81_pads)}f[+{sl['extra_frames']}f gtw={gt_w}f]) -> exit={s.rng:#06x} IDX={IDX[s.rng]} {s.stars}*!", flush=True)
                                if best is None or seg2_len < best[0]:
                                    best = rec
                                break
            jc.restore_mutable(gen, g, snap_w)
        g.step_game(GamePad(0,0,0))
        if best is not None and len(hits) >= 12: break
    if best is not None and len(hits) >= 12: break

print(f"\nv2 Segment 2 done in {time.time()-t0:.1f}s: {len(hits)} live-verified hits!", flush=True)
if best is None:
    sys.exit(1)

seg2_len, wi, wait_f, mag, j0, req81, ef81, gt_w, ex_rng, stars_end, v86_pads, v81_pads = best
seg2_pads = thi_all_pads + align_sl + thi_to_sl_t + c83_t + v84_t + v85_t + v86_pads + v81_pads
out_data = {
    "seg2_len": len(seg2_pads),
    "total_frames_after_seg2": seg1["total_frames_after_seg1"] + len(seg2_pads),
    "exit_rng": f"{ex_rng:#06x}",
    "exit_idx": IDX[ex_rng],
    "stars": stars_end,
    "thi_mask": "0x7f",
    "sl_mask": "0x5f",
    "thi_order": thi_tag,
    "splits": {
        "V078": len(seq78_t),
        "V079": l79,
        "V080": l80,
        "US_THI_to_SL": len(align_sl) + len(thi_to_sl_t),
        "V083_c83": len(c83_t),
        "V084": len(v84_t),
        "V085": len(v85_t),
        "V086_snowdial": len(v86_pads),
        "V081_exact": len(v81_pads),
    },
    "v086_meta": {"walk_idx": wi, "wait_f": wait_f, "mag": mag, "j0": j0},
    "v081_meta": {"req_rng": req81, "slot_extra_f": ef81, "gt_wait_f": gt_w},
    "pads": [list(p) for p in seg2_pads],
}
(OUT / "v2_seg2_to_v081.json").write_text(json.dumps(out_data))
print(f"SAVED v2_seg2_to_v081.json: seg2={len(seg2_pads)}f total={out_data['total_frames_after_seg2']}f stars={stars_end} exit={ex_rng:#06x} (IDX={IDX[ex_rng]}) splits={out_data['splits']}", flush=True)
