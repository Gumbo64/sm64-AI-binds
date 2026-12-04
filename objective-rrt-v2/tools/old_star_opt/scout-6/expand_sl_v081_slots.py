#!/usr/bin/env python3
"""Fast 15s expander: push v081_sl_wide_slots.json from 23 -> 120-200+ FULL-COURSE VERIFIED
SL-exit (L6A2 0x1926 [3538, 1766, -400]) -> L10A2 (0x3f3e) -> L10A1 (0x8ffb) -> L6A2 slots!

Key optimization: first verify L6A2 -> L10A2 (rng==0x3f3e) in 10ms (fast filter!),
then full-course verify ALL passing slots with build_v081_from_l10a2!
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
    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    _, p82 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v082.m64"))
    _, p83 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v083.m64"))
    v83_base_hub = list(p83[135178 : 135178 + 250])

    g = gen.create_game(); sj = jc.FastState(g, jc.JP)
    for p in p82: g.step_game(p)
    snap_sl = jc.dump_mutable(gen, g)
    r_start = sj.rng

    idle_f = None
    for k, p in enumerate(v83_base_hub):
        g.step_game(p)
        if idle_f is None and sj.action == 0x0c400201: idle_f = k + 1; break
    pre_idle = [(p.button, p.stick_x, p.stick_y) for p in v83_base_hub[:idle_f]]
    jc.restore_mutable(gen, g, snap_sl); sj.refresh_base()
    for pt in pre_idle: g.step_game(jc.GamePad(*pt))
    snap_idle = jc.dump_mutable(gen, g)

    N = jc.GamePad(0, 0, 0)
    A = jc.GamePad(jc.A_BTN, 0, 0)
    Z = jc.GamePad(jc.Z_TRIG, 0, 0)
    gp_seq = [A, Z] + [N]*44  # 46f, +80t

    # Load existing verified slots
    slots_by_req = {}
    if OUT_V081.exists():
        for s in json.loads(OUT_V081.read_text())["slots"]:
            slots_by_req[int(s["req_l6a2_rng"], 16)] = s
    print(f"Starting with {len(slots_by_req)} verified V081 SL-exit slots...", flush=True)

    # Generate rich diverse SL->L10A2 trajectories (0..2 GP, 20 waypoints, skid/dive/turn!)
    # Note: WHY did some walks shift dt when rng changed? Because L6A2 snow/painting? No, dust at landing!
    # So we test `req = RNG_SEQ[(TARGET_L10A2_IDX - dt) % 65114]` directly; if it lands at `r_actual != 0x3f3e`,
    # we also try 1-step fixed-point correction `req2 = RNG_SEQ[(IDX[req] + (TARGET - r_actual)) % 65114]`!!
    cand = {}  # dt -> (ef, hub)
    wps = [
        (3545, -350), (3440, 20), (3640, 20), (3360, -60), (3720, -60),
        (3440, 140), (3640, 140), (3538, 180), (3400, -140), (3680, -140),
        (3490, -20), (3590, -20), (3320, 40), (3760, 40), (3460, 220),
        (3620, 220), (3380, 100), (3700, 100), (3500, 120), (3580, 120),
    ]
    for n_gp in (1, 2):
        pref = gp_seq * n_gp
        for wx, wz in wps[:12]:
            for d1 in range(0, 26, 4):
                for skid, dive in [(0, -1), (4, -1)]:
                    if d1 == 0 and (skid > 0 or dive >= 0): continue
                    jc.restore_mutable(gen, g, snap_idle); sj.refresh_base()
                    seq = []
                    for p in pref: g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
                    for k0 in range(d1):
                        b0 = jc.B_BTN if k0 == dive else 0
                        p = steer_to(sj, wx, wz, btn=b0); g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
                    for _ in range(skid):
                        p = steer_to(sj, 3538.0, 240.0); g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
                    entered = False
                    for kf in range(140):
                        if sj.level == 10 and sj.area == 2: entered = True; break
                        if sj.action == 0x1300: p = N
                        else:
                            btn = jc.A_BTN if (sj.pos[2] < -40.0 and abs(sj.pos[0] - 3544.0) < 160.0 and sj.pos[1] <= 1410.0) else (jc.A_BTN if (sj.pos[2] < -100.0 and sj.vel[1] > 0.0) else 0)
                            p = steer_to(sj, 3544.0, -450.0, btn=btn)
                        g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
                    if not entered: continue
                    hub = pre_idle + seq
                    ef = len(hub) - 251
                    if ef > 125: continue
                    dt = rng_dist(r_start, sj.rng)
                    if dt not in cand or ef < cand[dt][0]:
                        cand[dt] = (ef, hub)
        if time.time() - t0 > 22.0:
            break

    print(f"Sweep done in {time.time()-t0:.1f}s: {len(cand)} distinct-dt SL->L10A2 walks!", flush=True)

    # Fast L6A2->L10A2 exact check (with 2-step fixed-point correction!)
    hit_hubs = {}  # req -> (ef, dt, hub)
    for dt, (ef, hub) in sorted(cand.items(), key=lambda kv: (kv[1][0], kv[0])):
        req = RNG_SEQ[(TARGET_L10A2_IDX - dt) % len(RNG_SEQ)]
        for _attempt in range(3):
            if req in slots_by_req and slots_by_req[req]["extra_frames"] <= ef:
                break
            jc.restore_mutable(gen, g, snap_sl); sj.refresh_base()
            jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", req))
            for pt in hub: g.step_game(jc.GamePad(*pt))
            if not (sj.level == 10 and sj.area == 2):
                break
            r_got = int(sj.rng)
            if r_got == TARGET_L10A2:
                real_dt = rng_dist(req, TARGET_L10A2)
                if req not in hit_hubs or ef < hit_hubs[req][0]:
                    hit_hubs[req] = (ef, real_dt, hub)
                break
            # 1-step fixed-point correction!
            diff = (TARGET_L10A2_IDX - RNG_IDX[r_got]) % len(RNG_SEQ)
            if diff > len(RNG_SEQ) // 2:
                diff -= len(RNG_SEQ)
            if abs(diff) > 200:
                break
            req = RNG_SEQ[(RNG_IDX[req] + diff) % len(RNG_SEQ)]

    print(f"Fast-filtered {len(hit_hubs)} NEW exact L10A2==0x3f3e hits in {time.time()-t0:.1f}s! Full-course verifying...", flush=True)

    new_ok = 0
    for req, (ef, dt, hub) in sorted(hit_hubs.items(), key=lambda kv: kv[1][0]):
        jc.restore_mutable(gen, g, snap_sl); sj.refresh_base()
        jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", req))
        for pt in hub: g.step_game(jc.GamePad(*pt))
        if not (sj.level == 10 and sj.area == 2 and int(sj.rng) == TARGET_L10A2):
            continue
        as_course, gt_wait, _ = build_v081_from_l10a2(int(sj.gt))
        for pt in as_course: g.step_game(jc.GamePad(*pt))
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[9] & 0x50) == 0x50:
            slots_by_req[req] = {
                "req_l6a2_rng": f"0x{req:04x}",
                "ticks": dt,
                "extra_frames": ef,
                "hub_dur": len(hub),
                "exit_rng": f"0x{int(sj.rng):04x}",
                "hub_pads": hub,
            }
            new_ok += 1

    out_slots = sorted(slots_by_req.values(), key=lambda x: (x["extra_frames"], x["ticks"]))
    le30 = sum(1 for x in out_slots if x["extra_frames"] <= 30)
    le60 = sum(1 for x in out_slots if x["extra_frames"] <= 60)
    OUT_V081.write_text(json.dumps({
        "target_l10a2_rng": f"0x{TARGET_L10A2:04x}",
        "all_full_course_verified": True,
        "count": len(out_slots),
        "le30": le30, "le60": le60,
        "slots": out_slots,
    }, indent=2))
    print(f"DONE in {time.time()-t0:.1f}s: {len(out_slots)} FULL-COURSE VERIFIED V081 SL-exit slots (+{new_ok} new, <=30f:{le30}, <=60f:{le60})!", flush=True)

if __name__ == "__main__":
    main()
