#!/usr/bin/env python3
"""Compile 2F v5 Segment 2 (#380 Option A: V079(1231f) -> V078@790(tiny-island dust/GP dial!) -> US THI->SL(342f) -> V081 FIRST in SL!)
atop v5_seg1_to_v077.json (105,761f, thi=0x67, exit=0xf2eb IDX=39,085):
  - V079 (1,231f unmodified) -> thi=0x77
  - V078@790 (Mario lands at [10.4, -767.0, -4145.5], 276u from 5th Secret Star at [12.5, -767.0, -4421.6]!)
    -> fast short-GP / skid-turn / gp46 burn (~1,285t in ~160..270f!) + tiny fine-tune -> thi=0x7f
  - US THI->SL (342f unmodified) landing DIRECTLY on L10A2 rng == 0x3f3e (IDX=47,375)!
  - LIVE #334 V081 (build_v081_from_l10a2, cs_sl=0x00->0x50, ZERO 250f L6A2 walk!) -> L6A2 SL exit (IDX~21,956)!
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

n80 = old_seg2["splits"]["V080"]; n79 = old_seg2["splits"]["V079"]; n78 = old_seg2["splits"]["V078"]; nts = old_seg2["splits"]["US_THI_to_SL"]
c79_t = [tuple(p) for p in old_seg2["pads"][n80:n80+n79]][355:]
v78_t = [tuple(p) for p in old_seg2["pads"][n80+n79:n80+n79+n78]]
ts_t = [tuple(p) for p in old_seg2["pads"][n80+n79+n78:n80+n79+n78+nts]]
_, anchor = jc.load_m64(seg1["anchor_path"])

g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor: g.step_game(p)
for p in seg1["pads"]: g.step_game(GamePad(*p))

# Build V079 (1,231f -> thi=0x77, IDX=42,289)
hub75 = pkg75["_hub"]; stand75 = pkg75["_stand"]; cut75 = pkg75["hub_dial_cut"]
v79_gp = [NEUT] + list(hub75[:cut75]) + list(stand75)
for p in v79_gp: g.step_game(p)
for j in range(3):
    cam = jc.read_i16(s.base, jc.JP["gLakituState"] + jc.LAKITU_yaw)
    wy = 16384 if j % 2 == 0 else 49152
    for _ in range(3):
        p = _pad_toward_world(cam, wy, 0, 127); g.step_game(p); v79_gp.append(p)
    for _ in range(2):
        g.step_game(NEUT); v79_gp.append(NEUT)
while s.action != 0xc400201:
    g.step_game(NEUT); v79_gp.append(NEUT)
ok_ent, ent_out = _backflip_into_huge_thi(g, s)
assert ok_ent
v79_gp += ent_out
c79_seq = [GamePad(*p) for p in c79_t[1:]]
for p in c79_seq: g.step_game(p)
assert s.level == 6 and s.area == 2 and s.course_stars[12] == 0x77
v79_t_out = to_tuples(v79_gp + c79_seq)

# Advance V078 to frame 792 (directly over tiny island at z=-4145.5!) and ground-pound straight down onto [10.4, -767.0, -4145.5]!
for p in v78_t[:792]: g.step_game(GamePad(*p))
land_pads = [(jc.Z_TRIG, 0, 0)]
g.step_game(GamePad(jc.Z_TRIG, 0, 0))
for f in range(35):
    g.step_game(NEUT); land_pads.append((0, 0, 0))
    if s.action == 0xc400201:
        break
assert not (s.course_stars[12] & 0x08) and s.pos[1] > -800.0, f"Bad staging pos={s.pos}"
print(f"V078 island staging ({790+len(land_pads)}f): pos={[round(v,1) for v in s.pos]} act={s.action:#x} thi={s.course_stars[12]:#04x} IDX={IDX[s.rng]}", flush=True)
snap_isl = jc.dump_mutable(gen, g)

# Benchmark 3 clean island burners (staying safely near (10, -4130), away from star at (12.5, -4421.6)!)
def run_short_gp(g, s):
    """Short hop + ground pound in place (~26-30f, spawns 10 dust particles!)."""
    out = []
    # Wait until grounded if needed
    for _ in range(15):
        if (s.action & 0x800) == 0 and s.action not in (0x8008a9,): break
        g.step_game(NEUT); out.append((0, 0, 0))
    # Jump 1f, wait 2f, Z 1f, wait until grounded!
    for btn in (jc.A_BTN, 0, 0, jc.Z_TRIG):
        g.step_game(GamePad(btn, 0, 0)); out.append((btn, 0, 0))
    for _ in range(35):
        g.step_game(NEUT); out.append((0, 0, 0))
        if s.action == 0xc400201: break
    return out

jc.restore_mutable(gen, g, snap_isl)
i0 = IDX[s.rng]; gp_tot = 0
for _ in range(3): gp_tot += len(run_short_gp(g, s))
print(f"  short_gp x3 ({gp_tot}f): dt={(IDX[s.rng]-i0)%65114}t ({(IDX[s.rng]-i0)%65114/gp_tot:.2f} t/f) pos={[round(v,1) for v in s.pos]} thi={s.course_stars[12]:#04x}", flush=True)

for per in (4, 6):
    jc.restore_mutable(gen, g, snap_isl)
    i0 = IDX[s.rng]
    for f in range(80):
        side = 1 if (f // per) % 2 == 0 else -1
        sx, sy = steer_to(s, 10.0 + side * 120.0, -4120.0, 127.0)
        g.step_game(GamePad(0, sx, sy))
    dt = (IDX[s.rng] - i0) % 65114
    print(f"  island skid per={per} 80f: dt={dt}t ({dt/80:.2f} t/f) pos={[round(v,1) for v in s.pos]} thi={s.course_stars[12]:#04x}", flush=True)

TARGET_3F3E = IDX[0x3f3e]
best = None
hits = []

def try_v081(v78_pads, tag):
    global best
    if not (s.level == 10 and s.area == 2 and s.rng == 0x3f3e):
        return
    snap_l10 = jc.dump_mutable(gen, g)
    for extra64 in (0, 64):
        jc.restore_mutable(gen, g, snap_l10)
        v81_c, gt_w, _ = build_v081_from_l10a2(s.gt, extra64=extra64)
        for p in v81_c: g.step_game(GamePad(*p))
        if s.level == 6 and s.area == 2 and s.course_stars[9] == 0x50 and s.action == 0x1926:
            pad_end = []
            while s.action_timer < 2:
                g.step_game(NEUT); pad_end.append((0, 0, 0))
            v81_pads = v81_c + pad_end
            seg2_len = len(v79_t_out) + len(v78_pads) + len(ts_t) + len(v81_pads)
            tot2 = seg1["total_frames_after_seg1"] + seg2_len
            rec = (seg2_len, tag, gt_w, extra64, s.rng, s.stars, v78_pads, v81_pads)
            hits.append(rec[:6])
            if best is None or seg2_len < best[0]:
                best = rec
                print(f"  >>> NEW BEST OPT-A! tot2={tot2}f seg2={seg2_len}f ({tag} v78={len(v78_pads)}f v81={len(v81_pads)}f[gtw={gt_w}f e64={extra64}]) exit={s.rng:#06x} IDX={IDX[s.rng]} {s.stars}*! <<<", flush=True)
            break

# Helper: from current island state (pre-grab), try 10 grab variants to hit exact 0x3f3e!
def try_island_grabs(prefix_78_pads, base_tag):
    snap_g = jc.dump_mutable(gen, g)
    # Grab+exit+TS burns ~450..520t! Check window!
    est_rem = (TARGET_3F3E - (IDX[s.rng] + 490)) % 65114
    if not (est_rem <= 220 or est_rem >= 64900):
        return False
    found_any = False
    for mag, jm in ((127.0, 0), (118.0, 0), (108.0, 0), (96.0, 0), (127.0, 1), (114.0, 1), (127.0, 2)):
        jc.restore_mutable(gen, g, snap_g)
        tail78 = []; got78 = False
        for f8 in range(55):
            sx8, sy8 = steer_to(s, 12.5, -4421.6, mag)
            d8 = math.hypot(s.pos[0] - 12.5, s.pos[2] + 4421.6)
            if jm == 0:
                b8 = jc.A_BTN if (d8 < 160.0 and f8 % 4 == 0) else 0
            elif jm == 1:
                b8 = jc.B_BTN if (d8 < 220.0 and f8 == 2) else (jc.A_BTN if (d8 < 140.0 and f8 % 5 == 0) else 0)
            else:
                b8 = jc.A_BTN if (f8 == 1) else 0
            p8 = (b8, sx8, sy8); g.step_game(GamePad(*p8)); tail78.append(p8)
            if s.course_stars[12] & 0x08: got78 = True; break
        if not got78: continue
        for _ in range(140):
            g.step_game(NEUT); tail78.append((0, 0, 0))
            if s.level == 6 and s.area == 2 and s.action == 0x192d: break
        if not (s.level == 6 and s.area == 2 and s.course_stars[12] == 0x7f and s.action == 0x192d):
            continue
        for p in ts_t: g.step_game(GamePad(*p))
        if s.level == 10 and s.area == 2 and s.rng == 0x3f3e:
            try_v081(prefix_78_pads + tail78, f"{base_tag}_m{int(mag)}_j{jm}")
            found_any = True
            break
    jc.restore_mutable(gen, g, snap_g)
    return found_any

# Strategy 1: ng short_gp (fast ~5.5 t/f!) + skid/idle fine-tune (0..120f)!
base_pre = v78_t[:792] + land_pads
for ng in range(0, 18):
    jc.restore_mutable(gen, g, snap_isl)
    gp_pads = []
    for _ in range(ng):
        gp_pads += run_short_gp(g, s)
    est_rem_after_gp = (TARGET_3F3E - (IDX[s.rng] + 490)) % 65114
    if est_rem_after_gp > 700 and est_rem_after_gp < 64800:
        continue
    snap_gp = jc.dump_mutable(gen, g)
    for per in (4, 6, 0):
        jc.restore_mutable(gen, g, snap_gp)
        sk_pads = []
        for sf in range(0, 120):
            if best is not None and (len(v79_t_out) + len(base_pre) + len(gp_pads) + sf + 135 + len(ts_t) + 1310) >= best[0]:
                break
            try_island_grabs(base_pre + gp_pads + list(sk_pads), f"sgp{ng}_p{per}_s{sf}")
            if per == 0:
                pad = (0, 0, 0)
            else:
                side = 1 if (sf // per) % 2 == 0 else -1
                sx, sy = steer_to(s, 10.0 + side * 120.0, -4120.0, 127.0)
                pad = (0, sx, sy)
            g.step_game(GamePad(*pad)); sk_pads.append(pad)
            if s.course_stars[12] & 0x08 or s.pos[1] < -850.0:
                break
        if best is not None and time.time() - t0 > 20:
            break
    if best is not None and time.time() - t0 > 20:
        break

# Strategy 2: pure island skid (if faster than short_gp!)
if best is None or (len(v79_t_out) + len(base_pre) + 250 + len(ts_t) + 1310) < best[0]:
    for per in (4, 5, 6, 3):
        jc.restore_mutable(gen, g, snap_isl)
        sk_pads = []
        for sf in range(0, 320):
            if best is not None and (len(v79_t_out) + len(base_pre) + sf + 135 + len(ts_t) + 1310) >= best[0]:
                break
            try_island_grabs(base_pre + list(sk_pads), f"skid_p{per}_s{sf}")
            side = 1 if (sf // per) % 2 == 0 else -1
            sx, sy = steer_to(s, 10.0 + side * 120.0, -4120.0, 127.0)
            pad = (0, sx, sy); g.step_game(GamePad(*pad)); sk_pads.append(pad)
            if s.course_stars[12] & 0x08 or s.pos[1] < -850.0:
                break
        if best is not None and time.time() - t0 > 35:
            break

print(f"\nv5 Seg 2 (Opt A) done in {time.time()-t0:.1f}s: {len(hits)} live hits!", flush=True)
if best is None:
    sys.exit(1)

seg2_len, tag, gt_w, extra64, ex_rng, stars_end, v78_pads, v81_pads = best
seg2_pads = v79_t_out + v78_pads + ts_t + v81_pads
out_data = {
    "seg2_len": len(seg2_pads),
    "total_frames_after_seg2": seg1["total_frames_after_seg1"] + len(seg2_pads),
    "exit_rng": f"{ex_rng:#06x}",
    "exit_idx": IDX[ex_rng],
    "stars": stars_end,
    "thi_mask": "0x7f",
    "sl_mask": "0x50",
    "splits": {
        "V079": len(v79_t_out),
        "V078_island_dial": len(v78_pads),
        "US_THI_to_SL": len(ts_t),
        "V081_first_in_sl": len(v81_pads),
    },
    "meta": {"tag": tag, "gt_wait_f": gt_w, "extra64": extra64},
    "pads": [list(p) for p in seg2_pads],
}
(OUT / "v5_seg2_to_v081.json").write_text(json.dumps(out_data))
print(f"SAVED v5_seg2_to_v081.json: seg2={len(seg2_pads)}f total={out_data['total_frames_after_seg2']}f exit={ex_rng:#06x} IDX={IDX[ex_rng]} splits={out_data['splits']}", flush=True)
