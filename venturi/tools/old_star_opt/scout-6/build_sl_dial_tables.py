#!/usr/bin/env python3
"""Build 100% FULL-COURSE VERIFIED:
1. Wide V081 (SL:100c+S5) SL-exit (L6A2 0x1926 [3538, 1766, -400]) -> L10A2 (0x3f3e) -> L10A1 (0x8ffb) -> L6A2 (0xfe4e) slots!
2. Cheap (<=28f) SL L6A2 -> L10A2 dust-walk scrambler table (verified on uncollected V083!).
"""
import json
import math
import struct
import sys
import time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools" / "jp_port"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/tas120-explorer/2f_exact_rng"))
import jp_core as jc
from apply_v081_exact import build_v081_from_l10a2

OUT_DIR = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
OUT_V081 = OUT_DIR / "v081_sl_wide_slots.json"
OUT_WALKS = OUT_DIR / "sl_cheap_dust_walks.json"

def build_rng_table():
    r = 0; idx = {}; seq = []
    while r not in idx:
        idx[r] = len(seq); seq.append(r)
        if r == 0x560A: r = 0
        s0 = ((r & 0xFF) << 8) ^ r
        r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = ((s0 & 0xFF) << 1) ^ r
        s1 = (s0 >> 1) ^ 0xFF80
        r = (0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
        r &= 0xFFFF
    return idx, seq

RNG_IDX, RNG_SEQ = build_rng_table()
TARGET_L10A2 = 0x3F3E
TARGET_L10A2_IDX = RNG_IDX[TARGET_L10A2]

def rng_dist(a, b): return (RNG_IDX[b & 0xFFFF] - RNG_IDX[a & 0xFFFF]) % len(RNG_SEQ)

def steer_to(sj, tx, tz, btn=0, mag=127.0):
    yaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    return jc.GamePad(
        btn,
        int(max(-127, min(127, round(-mag * math.sin(rel))))),
        int(max(-127, min(127, round(mag * math.cos(rel))))),
    )

def main():
    t0 = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    _, p82 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v082.m64"))
    _, p83 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v083.m64"))
    v83_base_hub = list(p83[135178 : 135178 + 250])
    v83_course = list(p83[135178 + 250 :])

    g = gen.create_game()
    sj = jc.FastState(g, jc.JP)
    for p in p82:
        g.step_game(p)
    assert sj.level == 6 and sj.area == 2 and sj.action == 0x1926
    snap_sl = jc.dump_mutable(gen, g)
    r_start = sj.rng

    # Find idle_f in v83_base_hub
    idle_f = None
    for k, p in enumerate(v83_base_hub):
        g.step_game(p)
        if idle_f is None and sj.action == 0x0c400201:
            idle_f = k + 1; break
    pre_idle = [(p.button, p.stick_x, p.stick_y) for p in v83_base_hub[:idle_f]]
    jc.restore_mutable(gen, g, snap_sl); sj.refresh_base()
    for pt in pre_idle: g.step_game(jc.GamePad(*pt))
    snap_idle = jc.dump_mutable(gen, g)

    N = jc.GamePad(0, 0, 0)
    A = jc.GamePad(jc.A_BTN, 0, 0)
    Z = jc.GamePad(jc.Z_TRIG, 0, 0)
    gp_seq = [A, Z] + [N]*44  # 46f, +80t

    # Candidate map: dt_to_l10a2 -> (ef, hub_to_l10a2)
    # Note: exact entry into L10A2 is the first frame with sj.level == 10!
    cand_by_dt = {}
    # Seed with base v83_base_hub + 0..2 GPs
    for n_gp in (0, 1, 2):
        jc.restore_mutable(gen, g, snap_sl); sj.refresh_base()
        seq = pre_idle + [(p.button, p.stick_x, p.stick_y) for p in gp_seq * n_gp] + [(p.button, p.stick_x, p.stick_y) for p in v83_base_hub[idle_f:]]
        for pt in seq: g.step_game(jc.GamePad(*pt))
        # Step 1 more frame to reach L10A2
        g.step_game(N)
        if sj.level == 10 and sj.area == 2:
            dt = rng_dist(r_start, sj.rng)
            ef = len(seq) + 1 - 251
            cand_by_dt[dt] = (ef, seq + [(0, 0, 0)])

    wps = [
        (3545, -350), (3440, 20), (3640, 20), (3360, -60), (3720, -60),
        (3440, 140), (3640, 140), (3538, 180), (3400, -140), (3680, -140),
        (3490, -20), (3590, -20),
    ]
    for n_gp in (0, 1, 2):
        pref = gp_seq * n_gp
        for wx, wz in wps:
            for d1 in range(0, 34, 2):
                for skid in (0, 4):
                    if d1 == 0 and skid > 0: continue
                    jc.restore_mutable(gen, g, snap_idle); sj.refresh_base()
                    seq = []
                    for p in pref:
                        g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
                    for _ in range(d1):
                        p = steer_to(sj, wx, wz); g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
                    for _ in range(skid):
                        p = steer_to(sj, 3538.0, 220.0); g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
                    entered = False
                    for kf in range(135):
                        if sj.level == 10 and sj.area == 2:
                            entered = True; break
                        if sj.action == 0x1300:
                            p = N
                        else:
                            # Jump into SL painting at z ~ -305, y ~ 1618 (needs high jump/double-jump or run+jump!)
                            btn = jc.A_BTN if (sj.pos[2] < -40.0 and abs(sj.pos[0] - 3544.0) < 160.0 and sj.pos[1] <= 1410.0) else (jc.A_BTN if (sj.pos[2] < -100.0 and sj.vel[1] > 0.0) else 0)
                            p = steer_to(sj, 3544.0, -450.0, btn=btn)
                        g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
                    if not entered:
                        continue
                    hub = pre_idle + seq
                    ef = len(hub) - 251
                    if ef > 110:
                        continue
                    dt = rng_dist(r_start, sj.rng)
                    if dt not in cand_by_dt or ef < cand_by_dt[dt][0]:
                        cand_by_dt[dt] = (ef, hub)

    print(f"Sweep done in {time.time()-t0:.1f}s: {len(cand_by_dt)} distinct-dt SL->L10A2 candidates!", flush=True)

    # Verify V081 slots (using build_v081_from_l10a2!) AND cheap V083 walks!
    verified_v081 = []
    for dt, (ef, hub) in sorted(cand_by_dt.items(), key=lambda kv: (kv[1][0], kv[0])):
        req = RNG_SEQ[(TARGET_L10A2_IDX - dt) % len(RNG_SEQ)]
        jc.restore_mutable(gen, g, snap_sl); sj.refresh_base()
        jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", req))
        for pt in hub: g.step_game(jc.GamePad(*pt))
        if not (sj.level == 10 and sj.area == 2 and int(sj.rng) == TARGET_L10A2):
            continue
        # Spot-check full V081 course on ALL slots with ef <= 110!
        as_course, gt_wait, exp_exit = build_v081_from_l10a2(int(sj.gt))
        for pt in as_course: g.step_game(jc.GamePad(*pt))
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[9] & 0x50) == 0x50:
            verified_v081.append({
                "req_l6a2_rng": f"0x{req:04x}",
                "ticks": dt,
                "extra_frames": ef,
                "hub_dur": len(hub),
                "exit_rng": f"0x{int(sj.rng):04x}",
                "hub_pads": hub,
            })

    # Verify cheap (<=28f) walks on uncollected V083 (chain/v082 has sl=0x20, so V083=0x01 is UNCOLLECTED!)
    verified_walks = []
    for dt, (ef, hub) in sorted(cand_by_dt.items(), key=lambda kv: (kv[1][0], kv[0])):
        if ef > 28: continue
        # hub ends ON first L10A2 frame (len=251 for base); v83_course starts at 250 (1f earlier) -> use hub[:-1]!
        jc.restore_mutable(gen, g, snap_sl); sj.refresh_base()
        for pt in hub[:-1]: g.step_game(jc.GamePad(*pt))
        for p in v83_course: g.step_game(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[9] & 0x01):
            verified_walks.append({"dt": dt, "extra_f": ef, "pads": hub[:-1]})

    le25 = sum(1 for x in verified_v081 if x["extra_frames"] <= 25)
    le50 = sum(1 for x in verified_v081 if x["extra_frames"] <= 50)
    OUT_V081.write_text(json.dumps({
        "target_l10a2_rng": f"0x{TARGET_L10A2:04x}",
        "exit_l6a2_rng": "0xfe4e",
        "all_full_course_verified": True,
        "count": len(verified_v081),
        "le25": le25, "le50": le50,
        "slots": verified_v081,
    }, indent=2))
    OUT_WALKS.write_text(json.dumps(verified_walks, indent=2))
    print(f"ALL-VERIFIED DONE in {time.time()-t0:.1f}s: {len(verified_v081)} V081 SL-exit full-course slots (<=25f:{le25}, <=50f:{le50}), {len(verified_walks)} V083-verified cheap SL walks!", flush=True)

if __name__ == "__main__":
    main()
