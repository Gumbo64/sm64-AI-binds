#!/usr/bin/env python3
"""Compile Segment 2 of 2F directly atop seg1_to_v081.json (102,777f, 86*, sl=0x53):
  -> V082 (SL:S6, 87*, sl=0x73)
  -> V085 (SL:S3, 88*, sl=0x77)
  -> V086 (SL:S4 Whirlpool, 89*, sl=0x7f 7/7!, with dust walk + pre-star snow-wait @ ~90 t/f!)
  -> Bridge 2 (sl_to_tiny_thi, 982f)
  -> V076 (THI:S1, c76 + 1f align, 90*, thi=0x01)
  -> LIVE #356 V075 (THI:S2, apply_v075_fast.py ~852..900f, 91*, thi=0x03)
  -> LIVE #348 V077 (THI:100c+S3, apply_v077_exact.py 3,633f base, 93*, thi=0x47, exit L6A2 THI 0x8143 IDX=16655)!
"""
import sys, json, math, time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/scout-1/v094_exact_and_subzero"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/tas120-explorer/2f_exact_rng"))
import jp_core as jc
from apply_v075_fast import dial_v075_from_thi_exit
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
    sx = int(max(-127, min(127, round(-mag * math.sin(rel)))))
    sy = int(max(-127, min(127, round(mag * math.cos(rel)))))
    return sx, sy

t0 = time.time()
gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
seg1 = json.loads((OUT / "seg1_to_v081.json").read_text())
bridges = json.loads((OUT / "hub_bridges_2f.json").read_text())
sl_walks = json.loads((OUT / "sl_cheap_dust_walks.json").read_text())

# Combine #348's 33 All-4-Mod-4 V077 slots + our 25 v077_l6a2_slots!
v077_pkg = load_v077_pkg()
v077_slots = []
seen_tags = set()
for sl in v077_pkg["micro_dial_slots"]:
    v077_slots.append({"ticks": int(sl["ticks"]), "extra_frames": int(sl["extra_frames"]), "req": sl["req_l6a2_rng"], "hub_pads": [tuple(p) for p in sl["hub_pads"]], "src": "348"})
for sl in json.loads((OUT / "v077_l6a2_slots.json").read_text())["slots"]:
    v077_slots.append({"ticks": int(sl["ticks"]), "extra_frames": int(sl["extra_frames"]), "req": sl["req_l6a2_rng"], "hub_pads": [tuple(p) for p in sl["hub_pads"]], "src": "s6"})
v077_slots.sort(key=lambda x: x["extra_frames"])
min_t77 = min(sl["ticks"] for sl in v077_slots)
max_t77 = max(sl["ticks"] for sl in v077_slots)
print(f"Loaded {len(v077_slots)} combined V077 slots, ticks=[{min_t77}..{max_t77}] -> L13A2 0x8a22 (IDX={IDX[0x8a22]})", flush=True)

_, anchor = jc.load_m64(seg1["anchor_path"])
_, p81 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v081.m64"))
_, p82 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v082.m64"))
_, p84 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v084.m64"))
_, p85 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v085.m64"))
_, p86 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v086.m64"))
_, p76 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v076.m64"))

w0 = [tuple(p) for p in sl_walks[0]["pads"]]
v82_pads = w0 + [(0, 0, 0)] + [(p.button, p.stick_x, p.stick_y) for p in p82[len(p81):]]
v85_pads = [(p.button, p.stick_x, p.stick_y) for p in p85[len(p84):]]
c86 = p86[len(p85) + 250:]
cut_c86 = 536 - 250  # 286 (right before hitting !-box!)
b2_pads = [tuple(p) for p in bridges["sl_to_tiny_thi"]["pads"]]
c76_pads = [(p.button, p.stick_x, p.stick_y) for p in p76[130976:]] + [(0, 0, 0)]

# Advance to post-V085 L6A2 SL exit!
g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor: g.step_game(p)
for p in seg1["pads"]: g.step_game(jc.GamePad(*p))
for p in v82_pads: g.step_game(jc.GamePad(*p))
for p in v85_pads: g.step_game(jc.GamePad(*p))
print(f"Post-V085: lv={s.level}A{s.area} act={s.action:#x} at={s.action_timer} stars={s.stars} sl={s.course_stars[9]:#04x} rng={s.rng:#06x} IDX={IDX[s.rng]}", flush=True)
snap_post85 = jc.dump_mutable(gen, g)

# Calibrate V086@536 snow-wait -> B2 -> c76 exit IDX!
jc.restore_mutable(gen, g, snap_post85)
for p in w0: g.step_game(jc.GamePad(*p))
for p in c86[:cut_c86]: g.step_game(p)
snap_c86 = jc.dump_mutable(gen, g)
for test_w in (85, 95, 105, 115, 125):
    jc.restore_mutable(gen, g, snap_c86)
    for _ in range(25):
        sx, sy = steer_to(s, -4600.0, 5800.0, 127.0)
        g.step_game(jc.GamePad(0, sx, sy))
    for _ in range(test_w): g.step_game(jc.GamePad(0, 0, 0))
    got = False
    for f in range(250):
        sx, sy = steer_to(s, -4757.6, 5951.7, 127.0)
        d = math.hypot(s.pos[0] + 4757.6, s.pos[2] - 5951.7)
        btn = jc.A_BTN if (d < 140.0 and (f % 18 in (2, 3, 4, 5, 6))) else 0
        g.step_game(jc.GamePad(btn, sx, sy))
        if s.course_stars[9] & 0x08: got = True; break
    if got:
        for _ in range(200):
            g.step_game(jc.GamePad(0, 0, 0))
            if s.level == 6 and s.action == 0x1926 and s.action_timer == 2: break
        r86 = IDX[s.rng]
        for p in b2_pads: g.step_game(jc.GamePad(*p))
        for p in c76_pads: g.step_game(jc.GamePad(*p))
        r76 = IDX[s.rng]
        print(f"  Calib V086@536 wait={test_w:3d}f: sl={s.course_stars[9]:#04x} thi={s.course_stars[12]:#04x} post86_IDX={r86} post76_IDX={r76} (rem_to_8a22={(IDX[0x8a22]-r76)%65114})", flush=True)
    else:
        print(f"  Calib V086@536 wait={test_w:3d}f: got=False!", flush=True)

# Helper: test if a post-V075 state can run ANY V077 slot -> L13A2 0x8a22 -> LIVE V077 -> L6A2 THI 0x8143!
v077_cache = {}

def try_v077_live(g_in, s_in):
    """Returns (v077_pads, slot_meta, exit_rng, exit_stars) or None."""
    rem = (IDX[0x8a22] - IDX[s_in.rng]) % 65114
    if not (min_t77 - 12 <= rem <= max_t77 + 12):
        return None
    cands = [sl for sl in v077_slots if abs(sl["ticks"] - rem) <= 10]
    if not cands:
        return None
    snap = jc.dump_mutable(gen, g_in)
    for sl in cands:
        jc.restore_mutable(gen, g_in, snap)
        for p in sl["hub_pads"]: g_in.step_game(jc.GamePad(*p))
        if s_in.level == 13 and s_in.area == 2 and s_in.rng == 0x8a22:
            v77_c, gt_w, exp_ex = build_v077_from_l13a2(s_in.gt)
            for p in v77_c: g_in.step_game(jc.GamePad(*p))
            if s_in.level == 6 and s_in.area == 2 and (s_in.course_stars[12] & 0x47) == 0x47 and s_in.action in (0x1926, 0x192d):
                v77_pads = sl["hub_pads"] + v77_c
                ex_rng = s_in.rng
                ex_stars = s_in.stars
                ex_act = s_in.action
                ex_y = s_in.pos[1]
                jc.restore_mutable(gen, g_in, snap)
                return v77_pads, {"req": sl["req"], "ticks": sl["ticks"], "extra_frames": sl["extra_frames"], "gt_wait": gt_w, "src": sl["src"], "exit_act": hex(ex_act), "exit_y": round(ex_y, 1)}, ex_rng, ex_stars
    jc.restore_mutable(gen, g_in, snap)
    return None

# Search sl_walks x wait_f in [80..125] on V086@536 where post-c76 IDX has rem_to_8a22 in [2400..4600]!
best = None
hits = []
for wi, wk in enumerate(sl_walks[:8]):
    jc.restore_mutable(gen, g, snap_post85)
    wk_pads = [tuple(p) for p in wk["pads"]]
    for p in wk_pads: g.step_game(jc.GamePad(*p))
    for p in c86[:cut_c86]: g.step_game(p)
    if s.level != 10 or s.area != 1 or s.pos[2] < 4500.0:
        continue
    aside_pads = []
    for _ in range(25):
        sx, sy = steer_to(s, -4600.0, 5800.0, 127.0)
        pad = (0, sx, sy)
        g.step_game(jc.GamePad(*pad))
        aside_pads.append(pad)
    for _ in range(75):
        g.step_game(jc.GamePad(0, 0, 0))
    for wait_f in range(75, 130):
        snap_w = jc.dump_mutable(gen, g)
        tail86 = []
        got = False
        for f in range(250):
            sx, sy = steer_to(s, -4757.6, 5951.7, 127.0)
            d = math.hypot(s.pos[0] + 4757.6, s.pos[2] - 5951.7)
            btn = jc.A_BTN if (d < 140.0 and (f % 18 in (2, 3, 4, 5, 6))) else 0
            pad = (btn, sx, sy)
            g.step_game(jc.GamePad(*pad))
            tail86.append(pad)
            if s.course_stars[9] & 0x08:
                got = True
                break
        if got:
            for _ in range(200):
                pad = (0, 0, 0)
                g.step_game(jc.GamePad(*pad))
                tail86.append(pad)
                if s.level == 6 and s.action == 0x1926 and s.action_timer == 2:
                    break
            if s.level == 6 and s.course_stars[9] == 0x7f:
                # Quick pre-filter before running B2+c76: B2+c76 takes ~5680t, V075 ~3200t -> target post86_IDX ~ 11197 - 8880 = 2317 (band [500..4500])!
                r86 = IDX[s.rng]
                rem86 = (IDX[0x8a22] - r86) % 65114
                if 7000 <= rem86 <= 11500:
                    for p in b2_pads: g.step_game(jc.GamePad(*p))
                    for p in c76_pads: g.step_game(jc.GamePad(*p))
                    rem76 = (IDX[0x8a22] - IDX[s.rng]) % 65114
                    if 2400 <= rem76 <= 4600:
                        mem76 = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))
                        found_v77 = {}
                        def _cb(gx, sx):
                            res = try_v077_live(gx, sx)
                            if res is not None:
                                found_v77["res"] = res
                                return True
                            return False
                        ok75, p75_gp, meta75 = dial_v075_from_thi_exit(gen, mem76, max_gp=4, max_step=7, downstream_ok=_cb)
                        if ok75 and "res" in found_v77:
                            v77_pads, meta77, ex_rng, ex_stars = found_v77["res"]
                            v86_pads = wk_pads + [(p.button, p.stick_x, p.stick_y) for p in c86[:cut_c86]] + aside_pads + [(0,0,0)] * wait_f + tail86
                            v75_pads = [(p.button, p.stick_x, p.stick_y) for p in p75_gp]
                            seg2_len = len(v82_pads) + len(v85_pads) + len(v86_pads) + len(b2_pads) + len(c76_pads) + len(v75_pads) + len(v77_pads)
                            rec = (seg2_len, wi, wait_f, rem76, meta75, meta77, ex_rng, ex_stars, v86_pads, v75_pads, v77_pads)
                            hits.append(rec[:8])
                            print(f"  HIT! seg2={seg2_len}f (wk={wi} wait={wait_f} rem76={rem76} v86={len(v86_pads)}f v75={len(v75_pads)}f[{meta75['mode']}] v77={len(v77_pads)}f[{meta77['src']}+{meta77['extra_frames']}f gtw={meta77['gt_wait']}f]) -> exit={ex_rng:#06x} IDX={IDX[ex_rng]} {ex_stars}*!", flush=True)
                            if best is None or seg2_len < best[0]:
                                best = rec
        jc.restore_mutable(gen, g, snap_w)
        g.step_game(jc.GamePad(0, 0, 0))
        if best is not None and len(hits) >= 6:
            break
    if best is not None and len(hits) >= 6:
        break

print(f"\nSegment 2 done in {time.time()-t0:.1f}s: {len(hits)} live-verified hits!", flush=True)
if best is None:
    sys.exit(1)

seg2_len, wi, wait_f, rem76, meta75, meta77, ex_rng, ex_stars, v86_pads, v75_pads, v77_pads = best
seg2_pads = v82_pads + v85_pads + v86_pads + b2_pads + c76_pads + v75_pads + v77_pads
out_data = {
    "seg2_len": len(seg2_pads),
    "total_frames_after_seg2": seg1["total_frames_after_seg1"] + len(seg2_pads),
    "exit_rng": f"{ex_rng:#06x}",
    "exit_idx": IDX[ex_rng],
    "stars": ex_stars,
    "sl_mask": "0x7f",
    "thi_mask": "0x47",
    "splits": {
        "V082": len(v82_pads),
        "V085": len(v85_pads),
        "V086_snowdial": len(v86_pads),
        "Bridge2_sl_to_thi": len(b2_pads),
        "V076_c76": len(c76_pads),
        "V075_fast": len(v75_pads),
        "V077_exact": len(v77_pads),
    },
    "v086_meta": {"walk_idx": wi, "wait_f": wait_f, "rem76": rem76},
    "v075_meta": meta75,
    "v077_meta": meta77,
    "pads": [list(p) for p in seg2_pads],
}
(OUT / "seg2_to_v077.json").write_text(json.dumps(out_data))
print(f"SAVED seg2_to_v077.json: seg2={len(seg2_pads)}f total={out_data['total_frames_after_seg2']}f stars={ex_stars} exit={ex_rng:#06x} (IDX={IDX[ex_rng]}) splits={out_data['splits']}", flush=True)
