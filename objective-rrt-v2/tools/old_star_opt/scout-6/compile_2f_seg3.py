#!/usr/bin/env python3
"""Compile Segment 3 of 2F directly atop seg1 + seg2 (111,372f, 93*, SL=0x7f, thi=0x47, 0x8143):
  -> V078 (THI:S4, 910f, 94*, thi=0x4f)
  -> V079 (THI:S5, Huge-THI micro-dial ng=2 + c79, 95*, thi=0x5f)
  -> V080 (THI:S6, seq80[:-1], 1,700f, 96*, thi=0x7f 7/7!)
  -> Bridge 3 (thi_to_wdw low-water py=1352.6)
  -> V087 (WDW:S3, #356 c87 919f on wdw=0x00, 97*, wdw=0x04)
  -> V088 (WDW:S1, #356 camera-compensated p88 micro-dial, 98*, wdw=0x05)
  -> V089 (623f, 99*, wdw=0x0d) -> V090 (801f, 100*, wdw=0x2d) -> V092 (770f, 101*, wdw=0x2f)
  -> LIVE V091 (WDW:100c+S5, v091_wide_slots + v091_exact_rng_package, 103*, wdw=0x7f 7/7!, exit L6A2 WDW 0x4be9 IDX=47177)!
"""
import sys, json, math, time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/scout-1/v094_exact_and_subzero"))
import jp_core as jc
from sm64_binds import GamePad
from apply_v075_fast import _load_pkg as load75, _backflip_into_huge_thi
from apply_v087_v088_fast import _pad_toward_world, _load_pkg as load_8788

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

def rot_pad(p, ref_c, cur_c):
    if p.stick_x == 0 and p.stick_y == 0:
        return p
    m = math.hypot(p.stick_x, p.stick_y)
    d = math.atan2(p.stick_x, -p.stick_y) + (ref_c - cur_c) * (2.0 * math.pi / 65536.0)
    return GamePad(p.button, max(-128, min(127, int(round(m * math.sin(d))))),
                             max(-128, min(127, int(round(-m * math.cos(d))))))

t0 = time.time()
gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
seg1 = json.loads((OUT / "seg1_to_v081.json").read_text())
seg2 = json.loads((OUT / "seg2_to_v077.json").read_text())
post77 = json.loads((OUT / "post_v077_to_v092_from_0xa71d.json").read_text())
bridges = json.loads((OUT / "hub_bridges_2f.json").read_text())
v091_slots = json.loads((OUT / "v091_wide_slots.json").read_text())["slots"]
v091_slots.sort(key=lambda x: x["extra_frames"])
v091_pkg = json.loads((ROOT / "runs/old_star_opt/scout-6/v091_exact_rng/v091_exact_rng_package.json").read_text())
v091_course = [tuple(p) for p in v091_pkg["course_pads"]]
min_t91 = min(sl["ticks"] for sl in v091_slots)
max_t91 = max(sl["ticks"] for sl in v091_slots)
print(f"Loaded {len(v091_slots)} V091 slots, ticks=[{min_t91}..{max_t91}] -> L11A1 0x9568 (IDX={IDX[0x9568]})", flush=True)

pkg75 = load75(); pkg87 = load_8788()
_, anchor = jc.load_m64(seg1["anchor_path"])
_, p88_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v088.m64"))
_, p89_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v089.m64"))
_, p90_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
_, p91_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v091.m64"))
_, p92_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v092.m64"))

seq78_t = [tuple(p) for p in post77["seq78_pads"]]
c79_t = [tuple(p) for p in post77["seq79_pads"][329:]]
seq80_t = [tuple(p) for p in post77["seq80_pads"][:-1]]
v89_t = to_tuples(p89_ch[len(p88_ch):])
v90_t = to_tuples(p90_ch[len(p89_ch):])
v92_t = to_tuples(p92_ch[len(p91_ch):])
c87_gp = pkg87["_c87"]
p88_gp = pkg87["_p88"]
gp_seq = pkg87["_gp"]
idle_cut = pkg87["v088_hub_idle_cut"]  # 158
crs_off = 251

# Advance through V078 -> V079 -> V080 (THI=0x7f 7/7, 96*)!
g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor: g.step_game(p)
for p in seg1["pads"]: g.step_game(GamePad(*p))
for p in seg2["pads"]: g.step_game(GamePad(*p))

for p in seq78_t: g.step_game(GamePad(*p))
v79_t = [(0, 0, 0)]
g.step_game(NEUT)
pre79 = pkg75["_hub"][:pkg75["hub_dial_cut"]] + pkg75["_stand"] + pkg75["_gp"] * 2
for p in pre79: g.step_game(p)
v79_t.extend(to_tuples(pre79))
ok_bf, bf_out = _backflip_into_huge_thi(g, s)
assert ok_bf, "V079 backflip failed!"
v79_t.extend(to_tuples(bf_out))
for p in c79_t: g.step_game(GamePad(*p))
v79_t.extend(c79_t)
assert s.level == 6 and (s.course_stars[12] & 0x10)

for p in seq80_t: g.step_game(GamePad(*p))
assert s.level == 6 and s.course_stars[12] == 0x7f
print(f"Post-V080 (THI 7/7): stars={s.stars} thi={s.course_stars[12]:#04x} rng={s.rng:#06x} IDX={IDX[s.rng]}", flush=True)

# Bridge 3 low-water (jz=60.0, ha=2 -> py=1352.6) -> V087 (c87, wdw=0x04, 97*)!
b3_t = [tuple(p) for p in bridges["thi_to_wdw"]["pads"][:569]]
for p in b3_t: g.step_game(GamePad(*p))
jumped = 0
for _ in range(200):
    if s.level == 11: break
    sx, sy = steer_to(s, -600.0, -250.0, 127.0)
    btn = 0
    if jumped == 0 and s.pos[2] <= 60.0 and s.pos[1] <= 1204.0:
        btn = jc.A_BTN; jumped = 1
    elif 0 < jumped < 2:
        btn = jc.A_BTN; jumped += 1
    pad = (btn, sx, sy)
    g.step_game(GamePad(*pad))
    b3_t.append(pad)
assert s.level == 11, "Bridge 3 low-water failed!"

# Run V087 c87 stopping at exact first_hit(L6A2) (at=1, matching apply_v087_v088_fast!)
v87_t = []
for p in list(c87_gp) + [NEUT] * 8:
    g.step_game(p)
    v87_t.append((p.button, p.stick_x, p.stick_y))
    if s.level == 6 and s.area == 2 and s.course_stars[10] == 0x04 and s.action in (0x1926, 0x1928, 0x192b, 0x192d):
        break
assert s.level == 6 and s.course_stars[10] == 0x04, f"V087 failed! lv={s.level} wdw={s.course_stars[10]:#x}"
print(f"Post-V087 (first_hit): len(b3)={len(b3_t)} len(v87)={len(v87_t)} act={s.action:#x} at={s.action_timer} stars={s.stars} wdw={s.course_stars[10]:#04x} rng={s.rng:#06x} IDX={IDX[s.rng]}", flush=True)
snap_post87 = jc.dump_mutable(gen, g)

# Record ref_cams for p88[idle_cut:crs_off] & reach ACT_IDLE at idle_cut!
ref_cams = []
for k, p in enumerate(p88_gp[:crs_off]):
    if k >= idle_cut:
        ref_cams.append(jc.read_i16(s.base, jc.JP["gLakituState"] + jc.LAKITU_yaw))
    g.step_game(p)
    if k + 1 == idle_cut:
        snap_cut0 = jc.dump_mutable(gen, g)

jc.restore_mutable(gen, g, snap_cut0)
pre_idle = []
while s.action != 0xc400201 and len(pre_idle) < 12:
    g.step_game(NEUT); pre_idle.append(NEUT)
snap_idle = jc.dump_mutable(gen, g)
print(f"V088 idle ready (pre_idle={len(pre_idle)}f): act={s.action:#x} pos={[round(x,1) for x in s.pos]} rng={s.rng:#06x} IDX={IDX[s.rng]}", flush=True)

c88_gp = list(p88_gp[crs_off:])

# Sweep (ng in 0..18, ns in 0..9) on V088 -> V089 -> V090 -> V092 -> v091_wide_slots -> LIVE V091 -> 0x4be9 (103*, wdw=0x7f)!
cands = sorted([(ng * 46 + ns * 6, ng, ns) for ng in range(19) for ns in range(10)])
best = None
hits = []
for _, ng, ns in cands:
    jc.restore_mutable(gen, g, snap_idle)
    dial_out = []
    for _ in range(ng):
        for p in gp_seq:
            g.step_game(p); dial_out.append(p)
    for j in range(ns):
        cam = jc.read_i16(s.base, jc.JP["gLakituState"] + jc.LAKITU_yaw)
        for p in (_pad_toward_world(cam, 16384 if j % 2 == 0 else 49152, 0, 127), NEUT, NEUT):
            g.step_game(p); dial_out.append(p)
    if ns > 0:
        for _ in range(25):
            if s.action == 0xc400201: break
            g.step_game(NEUT); dial_out.append(NEUT)
    ent_out = []
    for idx_r, p in enumerate(p88_gp[idle_cut:crs_off]):
        cur_c = jc.read_i16(s.base, jc.JP["gLakituState"] + jc.LAKITU_yaw)
        pr = rot_pad(p, ref_cams[idx_r], cur_c)
        g.step_game(pr); ent_out.append(pr)
        if s.level == 11: break
    while s.level != 11 and len(ent_out) < 120:
        g.step_game(NEUT); ent_out.append(NEUT)
    if s.level != 11:
        continue
    crs_out = []
    ok88 = False
    for p in c88_gp + [NEUT] * 8:
        g.step_game(p); crs_out.append(p)
        if s.level == 6 and s.area == 2 and (s.course_stars[10] & 0x05) == 0x05 and s.action in (0x1926, 0x1928, 0x192b, 0x192d):
            ok88 = True; break
    if not ok88:
        continue
    while s.action_timer < 2:
        g.step_game(NEUT); crs_out.append(NEUT)
    # Run V089 -> V090 -> V092!
    for p in v89_t: g.step_game(GamePad(*p))
    for p in v90_t: g.step_game(GamePad(*p))
    for p in v92_t: g.step_game(GamePad(*p))
    if not (s.level == 6 and s.area == 2 and s.course_stars[10] == 0x2f and s.stars == 101 and s.action == 0x1926 and s.action_timer == 2):
        continue
    rem = (IDX[0x9568] - IDX[s.rng]) % 65114
    if ns == 0 and ng % 2 == 0:
        print(f"  Calib V088(ng={ng:2d}, ns=0) -> post-V092: IDX={IDX[s.rng]} rem_to_9568={rem}", flush=True)
    if not (min_t91 - 12 <= rem <= max_t91 + 12):
        continue
    cand_slots = [sl for sl in v091_slots if abs(sl["ticks"] - rem) <= 10]
    if not cand_slots:
        continue
    snap_post92 = jc.dump_mutable(gen, g)
    for sl in cand_slots:
        jc.restore_mutable(gen, g, snap_post92)
        h91 = [tuple(p) for p in sl["hub_pads"]]
        for p in h91: g.step_game(GamePad(*p))
        if s.level == 11 and s.area == 1 and s.rng == 0x9568:
            for p in v091_course: g.step_game(GamePad(*p))
            if s.level == 6 and s.area == 2 and s.course_stars[10] == 0x7f and s.stars == 103 and s.action == 0x1926:
                pad91_end = []
                while s.action_timer < 2:
                    g.step_game(NEUT); pad91_end.append((0, 0, 0))
                ex_rng = s.rng
                v88_pads = to_tuples(list(p88_gp[:idle_cut]) + pre_idle + dial_out + ent_out + crs_out)
                v91_pads = h91 + v091_course + pad91_end
                seg3_len = len(seq78_t) + len(v79_t) + len(seq80_t) + len(b3_t) + len(v87_t) + len(v88_pads) + len(v89_t) + len(v90_t) + len(v92_t) + len(v91_pads)
                rec = (seg3_len, ng, ns, sl["req_l6a2_rng"], sl["extra_frames"], ex_rng, s.stars, v88_pads, v91_pads)
                hits.append(rec[:7])
                print(f"  HIT! seg3={seg3_len}f (ng={ng} ns={ns} v88={len(v88_pads)}f v91={len(v91_pads)}f[+{sl['extra_frames']}f]) -> exit={ex_rng:#06x} IDX={IDX[ex_rng]} {s.stars}* wdw=0x7f!", flush=True)
                if best is None or (ex_rng == 0x4be9 and best[5] != 0x4be9) or ((ex_rng == 0x4be9) == (best[5] == 0x4be9) and seg3_len < best[0]):
                    best = rec
                break
    if best is not None and best[5] == 0x4be9 and len(hits) >= 8:
        break

print(f"\nSegment 3 done in {time.time()-t0:.1f}s: {len(hits)} live-verified hits!", flush=True)
if best is None:
    sys.exit(1)

seg3_len, ng, ns, req91, ef91, ex_rng, stars_end, v88_pads, v91_pads = best
seg3_pads = seq78_t + v79_t + seq80_t + b3_t + v87_t + v88_pads + v89_t + v90_t + v92_t + v91_pads
out_data = {
    "seg3_len": len(seg3_pads),
    "total_frames_after_seg3": seg2["total_frames_after_seg2"] + len(seg3_pads),
    "exit_rng": f"{ex_rng:#06x}",
    "exit_idx": IDX[ex_rng],
    "stars": stars_end,
    "thi_mask": "0x7f",
    "sl_mask": "0x7f",
    "wdw_mask": "0x7f",
    "splits": {
        "V078": len(seq78_t),
        "V079_dial": len(v79_t),
        "V080": len(seq80_t),
        "Bridge3_thi_to_wdw": len(b3_t),
        "V087_c87": len(v87_t),
        "V088_dial": len(v88_pads),
        "V089": len(v89_t),
        "V090": len(v90_t),
        "V092": len(v92_t),
        "V091_exact": len(v91_pads),
    },
    "v088_meta": {"n_gp": ng, "n_step": ns},
    "v091_meta": {"req_rng": req91, "slot_extra_f": ef91},
    "pads": [list(p) for p in seg3_pads],
}
(OUT / "seg3_to_v091.json").write_text(json.dumps(out_data))
print(f"SAVED seg3_to_v091.json: seg3={len(seg3_pads)}f total={out_data['total_frames_after_seg3']}f stars={stars_end} exit={ex_rng:#06x} (IDX={IDX[ex_rng]}) splits={out_data['splits']}", flush=True)
