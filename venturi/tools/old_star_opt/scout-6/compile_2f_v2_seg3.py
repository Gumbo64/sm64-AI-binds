#!/usr/bin/env python3
"""Compile v2 Segment 3 (Pure US 7310M Order: SL 7/7 V082 -> #356 V087 (-1f!) -> #356 V088 -> V089..V092 -> LIVE V091):
  v2_seg2_to_v081.json (113,785f, 95*, THI=0x7f, SL=0x5f, exit 0x79bb IDX=21963)
  -> V082 (sl_walks[wi] + 1f + c82, ~720f, 96*, SL=0x7f 7/7!)
  -> LIVE #356 V087 (US SL->WDW, 1,348f = -1f SUB-ZERO!, 97*, wdw=0x04)
  -> LIVE #356 V088 (755f direct or micro-dial, 98*, wdw=0x05)
  -> V089 (623f, 99*) -> V090 (801f, 100*) -> V092 (770f, 101*, wdw=0x2f)
  -> LIVE #331 V091 (WDW:100c+S5, ~2,100f, 103*, wdw=0x7f 7/7!, exit L6A2 WDW 0xca69)!
"""
import sys, json, math, time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/scout-1/v094_exact_and_subzero"))
import jp_core as jc
from sm64_binds import GamePad
from apply_v087_v088_fast import dial_v087_from_sl_exit, _pad_toward_world, _load_pkg as load_8788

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
seg1 = json.loads((OUT / "v2_seg1_to_v077.json").read_text())
seg2 = json.loads((OUT / "v2_seg2_to_v081.json").read_text())
sl_walks = json.loads((OUT / "sl_cheap_dust_walks.json").read_text())
v091_slots = json.loads((OUT / "v091_wide_slots.json").read_text())["slots"]
v091_slots.sort(key=lambda x: x["extra_frames"])
v091_pkg = json.loads((ROOT / "runs/old_star_opt/scout-6/v091_exact_rng/v091_exact_rng_package.json").read_text())
v091_course = [tuple(p) for p in v091_pkg["course_pads"]]
min_t91 = min(sl["ticks"] for sl in v091_slots)
max_t91 = max(sl["ticks"] for sl in v091_slots)

pkg87 = load_8788()
p88_gp = pkg87["_p88"]
gp_seq = pkg87["_gp"]
idle_cut = pkg87["v088_hub_idle_cut"]
crs_off = 251
c88_gp = list(p88_gp[crs_off:])

_, anchor = jc.load_m64(seg1["anchor_path"])
_, p81_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v081.m64"))
_, p82_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v082.m64"))
_, p88_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v088.m64"))
_, p89_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v089.m64"))
_, p90_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
_, p91_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v091.m64"))
_, p92_ch = jc.load_m64(str(ROOT / "tools/jp_port/chain/v092.m64"))

c82_t = to_tuples(p82_ch[len(p81_ch):])  # 469f
v89_t = to_tuples(p89_ch[len(p88_ch):])  # 623f
v90_t = to_tuples(p90_ch[len(p89_ch):])  # 801f
v92_t = to_tuples(p92_ch[len(p91_ch):])  # 770f

g = gen.create_game(); s = jc.FastState(g, jc.JP)
for p in anchor: g.step_game(p)
for p in seg1["pads"]: g.step_game(GamePad(*p))
for p in seg2["pads"]: g.step_game(GamePad(*p))
print(f"Start v2 Seg3: stars={s.stars} sl={s.course_stars[9]:#04x} thi={s.course_stars[12]:#04x} rng={s.rng:#06x} IDX={IDX[s.rng]}", flush=True)
snap_start = jc.dump_mutable(gen, g)

best = None
hits = []

for wi, wk in enumerate(sl_walks):
    jc.restore_mutable(gen, g, snap_start)
    v82_pads = [tuple(p) for p in wk["pads"]] + [(0,0,0)] + c82_t
    for p in v82_pads: g.step_game(GamePad(*p))
    if not (s.level == 6 and s.area == 2 and s.course_stars[9] == 0x7f and s.action == 0x1926):
        continue
    mem82 = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))
    ok87, p87_gp, meta87 = dial_v087_from_sl_exit(gen, mem82, max_gp=2, max_step=4)
    if not ok87:
        continue
    # Prefer direct 1348f V087!
    v87_pads = to_tuples(p87_gp)
    for p in p87_gp: g.step_game(p)
    snap_post87 = jc.dump_mutable(gen, g)

    # 1. Try direct V088 (754f -> 755f at=2!) first!
    v88_direct = []
    ok88_d = False
    for p in list(p88_gp) + [NEUT]*6:
        g.step_game(p); v88_direct.append(p)
        if s.level == 6 and s.area == 2 and (s.course_stars[10] & 0x05) == 0x05 and s.action in (0x1926, 0x1928, 0x192b, 0x192d):
            ok88_d = True; break
    if ok88_d:
        while s.action_timer < 2:
            g.step_game(NEUT); v88_direct.append(NEUT)
        for p in v89_t: g.step_game(GamePad(*p))
        for p in v90_t: g.step_game(GamePad(*p))
        for p in v92_t: g.step_game(GamePad(*p))
        if s.level == 6 and s.course_stars[10] == 0x2f and s.action == 0x1926 and s.action_timer == 2:
            rem_d = (IDX[0x9568] - IDX[s.rng]) % 65114
            print(f"  wk={wi:2d} V087={len(v87_pads)}f[{meta87['mode']}] V088=direct({len(v88_direct)}f) -> post-V092 IDX={IDX[s.rng]} rem_to_9568={rem_d}", flush=True)
            if min_t91 - 12 <= rem_d <= max_t91 + 12:
                snap_p92 = jc.dump_mutable(gen, g)
                for sl in v091_slots:
                    if abs(sl["ticks"] - rem_d) > 10: continue
                    jc.restore_mutable(gen, g, snap_p92)
                    h91 = [tuple(p) for p in sl["hub_pads"]]
                    for p in h91: g.step_game(GamePad(*p))
                    if s.level == 11 and s.area == 1 and s.rng == 0x9568:
                        for p in v091_course: g.step_game(GamePad(*p))
                        if s.level == 6 and s.course_stars[10] == 0x7f and s.stars == 103 and s.action == 0x1926:
                            pad91 = []
                            while s.action_timer < 2:
                                g.step_game(NEUT); pad91.append((0,0,0))
                            v88_t = to_tuples(v88_direct)
                            v91_t = h91 + v091_course + pad91
                            seg3_len = len(v82_pads) + len(v87_pads) + len(v88_t) + len(v89_t) + len(v90_t) + len(v92_t) + len(v91_t)
                            rec = (seg3_len, wi, meta87["mode"], "direct", sl["extra_frames"], s.rng, s.stars, v82_pads, v87_pads, v88_t, v91_t)
                            hits.append(rec[:7])
                            print(f"  >>> DIRECT HIT! seg3={seg3_len}f (wk={wi} v87={len(v87_pads)}f v88={len(v88_t)}f v91={len(v91_t)}f[+{sl['extra_frames']}f]) -> exit={s.rng:#06x} {s.stars}*! <<<", flush=True)
                            if best is None or seg3_len < best[0]:
                                best = rec
                            break

    # 2. Try fast V088 micro-dial (ng=0..8, ns=0..7) if we still want shorter seg3!
    if best is not None and best[0] <= 7130:
        break
    jc.restore_mutable(gen, g, snap_post87)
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

    cands = sorted([(ng*46 + ns*6, ng, ns) for ng in range(9) for ns in range(8) if ng + ns > 0])
    for _, ng, ns in cands:
        if best is not None and len(v82_pads) + len(v87_pads) + 755 + ng*46 + ns*6 + 2194 + 2100 >= best[0]:
            break
        jc.restore_mutable(gen, g, snap_idle)
        dial_out = []
        for _ in range(ng):
            for p in gp_seq: g.step_game(p); dial_out.append(p)
        for j in range(ns):
            cam = jc.read_i16(s.base, jc.JP["gLakituState"] + jc.LAKITU_yaw)
            for p in (_pad_toward_world(cam, 16384 if j%2==0 else 49152, 0, 127), NEUT, NEUT):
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
        if s.level != 11: continue
        crs_out = []
        ok88 = False
        for p in c88_gp + [NEUT]*8:
            g.step_game(p); crs_out.append(p)
            if s.level == 6 and s.area == 2 and (s.course_stars[10] & 0x05) == 0x05 and s.action in (0x1926, 0x1928, 0x192b, 0x192d):
                ok88 = True; break
        if not ok88: continue
        while s.action_timer < 2:
            g.step_game(NEUT); crs_out.append(NEUT)
        for p in v89_t: g.step_game(GamePad(*p))
        for p in v90_t: g.step_game(GamePad(*p))
        for p in v92_t: g.step_game(GamePad(*p))
        if not (s.level == 6 and s.course_stars[10] == 0x2f and s.action == 0x1926 and s.action_timer == 2):
            continue
        rem = (IDX[0x9568] - IDX[s.rng]) % 65114
        if not (min_t91 - 12 <= rem <= max_t91 + 12):
            continue
        snap_p92 = jc.dump_mutable(gen, g)
        for sl in v091_slots:
            if abs(sl["ticks"] - rem) > 10: continue
            jc.restore_mutable(gen, g, snap_p92)
            h91 = [tuple(p) for p in sl["hub_pads"]]
            for p in h91: g.step_game(GamePad(*p))
            if s.level == 11 and s.area == 1 and s.rng == 0x9568:
                for p in v091_course: g.step_game(GamePad(*p))
                if s.level == 6 and s.course_stars[10] == 0x7f and s.stars == 103 and s.action == 0x1926:
                    pad91 = []
                    while s.action_timer < 2:
                        g.step_game(NEUT); pad91.append((0,0,0))
                    v88_t = to_tuples(list(p88_gp[:idle_cut]) + pre_idle + dial_out + ent_out + crs_out)
                    v91_t = h91 + v091_course + pad91
                    seg3_len = len(v82_pads) + len(v87_pads) + len(v88_t) + len(v89_t) + len(v90_t) + len(v92_t) + len(v91_t)
                    rec = (seg3_len, wi, meta87["mode"], f"gp{ng}_s{ns}", sl["extra_frames"], s.rng, s.stars, v82_pads, v87_pads, v88_t, v91_t)
                    hits.append(rec[:7])
                    print(f"  HIT! seg3={seg3_len}f (wk={wi} v87={len(v87_pads)}f[{meta87['mode']}] v88={len(v88_t)}f[gp{ng}_s{ns}] v91={len(v91_t)}f[+{sl['extra_frames']}f]) -> exit={s.rng:#06x} {s.stars}*!", flush=True)
                    if best is None or seg3_len < best[0]:
                        best = rec
                    break

print(f"\nv2 Segment 3 done in {time.time()-t0:.1f}s: {len(hits)} live-verified hits!", flush=True)
if best is None:
    sys.exit(1)

seg3_len, wi, m87, m88, ef91, ex_rng, stars_end, v82_pads, v87_pads, v88_t, v91_t = best
seg3_pads = v82_pads + v87_pads + v88_t + v89_t + v90_t + v92_t + v91_t
out_data = {
    "seg3_len": len(seg3_pads),
    "total_frames_after_seg3": seg2["total_frames_after_seg2"] + len(seg3_pads),
    "v074_v092_total": seg1["seg1_len"] + seg2["seg2_len"] + len(seg3_pads),
    "exit_rng": f"{ex_rng:#06x}",
    "exit_idx": IDX[ex_rng],
    "stars": stars_end,
    "sl_mask": "0x7f",
    "thi_mask": "0x7f",
    "wdw_mask": "0x7f",
    "splits": {
        "V082": len(v82_pads),
        "V087_subzero": len(v87_pads),
        "V088_fast": len(v88_t),
        "V089": len(v89_t),
        "V090": len(v90_t),
        "V092": len(v92_t),
        "V091_exact": len(v91_t),
    },
    "meta": {"v082_walk_idx": wi, "v087_mode": m87, "v088_mode": m88, "v091_slot_ef": ef91},
    "pads": [list(p) for p in seg3_pads],
}
(OUT / "v2_seg3_to_v091.json").write_text(json.dumps(out_data))
print(f"SAVED v2_seg3_to_v091.json: seg3={len(seg3_pads)}f total={out_data['total_frames_after_seg3']}f (2F={out_data['v074_v092_total']}f) stars={stars_end} exit={ex_rng:#06x} splits={out_data['splits']}", flush=True)
