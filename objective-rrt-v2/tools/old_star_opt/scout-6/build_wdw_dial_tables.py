#!/usr/bin/env python3
"""Build 100% FULL-COURSE VERIFIED:
1. Wide V091 (WDW:100c+S5, +9f) L6A2 -> L11A1 (0x9568) -> L6A2 (0x4be9) micro-dial slot table (60-100+ slots!).
2. Cheap (<=25f) low-water WDW L6A2 -> L11A2 dust-walk scrambler table (verified on V089!).
"""
import json
import math
import struct
import sys
import time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools" / "jp_port"))
import jp_core as jc

PKG_PATH = ROOT / "runs/old_star_opt/scout-6/v091_exact_rng/v091_exact_rng_package.json"
OUT_V091 = ROOT / "runs/old_star_opt/scout-6/2f_onpace/v091_wide_slots.json"
OUT_WALKS = ROOT / "runs/old_star_opt/scout-6/2f_onpace/wdw_cheap_dust_walks.json"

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
TARGET_L11 = 0x9568
TARGET_L11_IDX = RNG_IDX[TARGET_L11]

def rng_dist(a, b):
    return (RNG_IDX[b & 0xFFFF] - RNG_IDX[a & 0xFFFF]) % len(RNG_SEQ)

def steer_to(sj, tx, tz, btn=0, mag=127.0):
    yaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    sx = int(max(-127, min(127, round(-mag * math.sin(rel)))))
    sy = int(max(-127, min(127, round(mag * math.cos(rel)))))
    return jc.GamePad(btn, sx, sy)

def main():
    t0 = time.time()
    pkg = json.loads(PKG_PATH.read_text())
    base_slots = pkg["micro_dial_slots"]
    course_pads = [jc.GamePad(*p) for p in pkg["course_pads"]]

    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    _, pads90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
    _, pads89 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v089.m64"))
    v89_course = pads89[139049 + 250:]

    g = gen.create_game()
    sj = jc.FastState(g, jc.JP)
    for p in pads90:
        g.step_game(p)
    snap_0x1926 = jc.dump_mutable(gen, g)
    r_start = sj.rng

    # Base hub split
    base0 = [jc.GamePad(*p) for p in base_slots[0]["hub_pads"]]
    jc.restore_mutable(gen, g, snap_0x1926)
    sj.refresh_base()
    idle_f = None; l11_f = None
    for k, p in enumerate(base0):
        g.step_game(p)
        if idle_f is None and sj.action == 0x0c400201: idle_f = k + 1
        if l11_f is None and sj.level == 11: l11_f = k + 1; break
    pre_idle = base_slots[0]["hub_pads"][:idle_f]
    act5_tail = base_slots[0]["hub_pads"][l11_f:]
    base_hub_len = min(len(s["hub_pads"]) for s in base_slots)

    jc.restore_mutable(gen, g, snap_0x1926)
    sj.refresh_base()
    for p in pre_idle: g.step_game(jc.GamePad(*p))
    snap_idle = jc.dump_mutable(gen, g)

    N = jc.GamePad(0, 0, 0)
    A = jc.GamePad(jc.A_BTN, 0, 0)
    Z = jc.GamePad(jc.Z_TRIG, 0, 0)
    gp_seq = [A, Z] + [N]*44  # 46f, +80t

    # Candidate map: req_l6 -> (ef, dt_tot, hub_to_l11, full_hub)
    cand_v091 = {}
    for s in base_slots:
        req = int(s["req_l6a2_rng"], 16)
        cand_v091[req] = (int(s["extra_frames"]), int(s["ticks"]), s["hub_pads"][:len(s["hub_pads"])-len(act5_tail)], s["hub_pads"])

    walks_by_dt = {}  # dt_to_l11 -> (ef, hub_to_l11)

    def try_walk(prefix_pads, wp_x, wp_z, d1, skid_f=0, dive_at=-1, z_lj=False, hop_z=25.0):
        jc.restore_mutable(gen, g, snap_idle)
        sj.refresh_base()
        seq = []
        for p in prefix_pads:
            g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
        for kf in range(d1):
            btn = jc.B_BTN if kf == dive_at else 0
            p = steer_to(sj, wp_x, wp_z, btn=btn)
            g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
        for kf in range(skid_f):
            p = steer_to(sj, -659.0, 250.0, btn=0)
            g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
        entered = False
        paint_y = None
        for kf in range(135):
            if sj.level == 11:
                entered = True; break
            if sj.action == 0x1300:
                if paint_y is None:
                    paint_y = float(sj.pos[1])
                p = N
            else:
                btn = 0
                if sj.pos[2] < hop_z and abs(sj.pos[0] + 659.0) < 120.0 and sj.pos[1] <= 1204.0:
                    btn = jc.A_BTN if (kf % 2 == 0) else 0
                p = steer_to(sj, -659.0, -250.0, btn=btn)
            g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
        if not entered:
            return
        hub_to_l11 = pre_idle + seq
        full_hub = hub_to_l11 + act5_tail
        ef = len(full_hub) - base_hub_len
        if ef > 110:
            return
        dt_l11 = rng_dist(r_start, sj.rng)
        if ef <= 30 and (dt_l11 not in walks_by_dt or ef < walks_by_dt[dt_l11][0]):
            walks_by_dt[dt_l11] = (ef, hub_to_l11)
        for p in act5_tail:
            g.step_game(jc.GamePad(*p))
        if sj.level == 11 and sj.area == 1:
            dt_tot = rng_dist(r_start, sj.rng)
            req = RNG_SEQ[(TARGET_L11_IDX - dt_tot) % len(RNG_SEQ)]
            if req not in cand_v091 or ef < cand_v091[req][0]:
                cand_v091[req] = (ef, dt_tot, hub_to_l11, full_hub)

    # Rich sweep of low-water dust walks (0 GP + 1 GP + 2 GP!)
    wps = [
        (-659, -250), (-600, 120), (-720, 120), (-520, 80), (-800, 80),
        (-560, 220), (-760, 220), (-659, 260), (-480, -40), (-840, -40),
        (-610, 40), (-710, 40),
    ]
    for n_gp in (0, 1, 2):
        pref = gp_seq * n_gp
        for wp_x, wp_z in wps:
            for d1 in range(0, 38, 2):
                try_walk(pref, wp_x, wp_z, d1, skid_f=0, hop_z=15.0)
                if d1 in (4, 10, 16, 22, 28, 34):
                    try_walk(pref, wp_x, wp_z, d1, skid_f=0, hop_z=30.0)
                    try_walk(pref, wp_x, wp_z, d1, skid_f=5, hop_z=15.0)
                    try_walk(pref, wp_x, wp_z, d1, skid_f=0, dive_at=max(0, d1-3), hop_z=15.0)

    print(f"Sweep done in {time.time()-t0:.1f}s: {len(cand_v091)} V091 candidates, {len(walks_by_dt)} cheap low-water WDW walks", flush=True)

    # FULL-COURSE VERIFY EVERY SINGLE V091 CANDIDATE!
    verified_v091 = []
    for req, (ef, dt_tot, _, full_hub) in sorted(cand_v091.items(), key=lambda kv: (kv[1][0], kv[1][1])):
        jc.restore_mutable(gen, g, snap_0x1926)
        sj.refresh_base()
        jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", req))
        for p in full_hub:
            g.step_game(jc.GamePad(*p))
        if not (sj.level == 11 and sj.area == 1 and int(sj.rng) == TARGET_L11):
            continue
        for p in course_pads:
            g.step_game(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[10] & 0x50) == 0x50 and int(sj.rng) == 0x4be9:
            verified_v091.append({
                "req_l6a2_rng": f"0x{req:04x}",
                "ticks": dt_tot,
                "extra_frames": ef,
                "total_dur": len(full_hub) + len(course_pads),
                "hub_pads": full_hub,
            })

    # FULL-COURSE VERIFY EVERY CHEAP WDW WALK ON V089 (623f)!
    verified_walks = []
    # Also include base V089 exact 250f walk (ef=0)
    verified_walks.append({"dt": 0, "extra_f": 0, "pads": [(p.button, p.stick_x, p.stick_y) for p in pads89[139049:139049+250]]})
    for dt_l11, (ef, hub_to_l11) in sorted(walks_by_dt.items(), key=lambda kv: (kv[1][0], kv[0])):
        jc.restore_mutable(gen, g, snap_0x1926)
        sj.refresh_base()
        for p in hub_to_l11:
            g.step_game(jc.GamePad(*p))
        for p in v89_course:
            g.step_game(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[10] & 0x08):
            verified_walks.append({"dt": dt_l11, "extra_f": ef, "pads": hub_to_l11})

    le20 = sum(1 for x in verified_v091 if x["extra_frames"] <= 20)
    le40 = sum(1 for x in verified_v091 if x["extra_frames"] <= 40)
    le60 = sum(1 for x in verified_v091 if x["extra_frames"] <= 60)
    OUT_V091.write_text(json.dumps({
        "target_l11a1_rng": f"0x{TARGET_L11:04x}",
        "exit_l6a2_rng": "0x4be9",
        "all_full_course_verified": True,
        "count": len(verified_v091),
        "le20": le20, "le40": le40, "le60": le60,
        "slots": verified_v091,
    }, indent=2))
    OUT_WALKS.write_text(json.dumps(verified_walks, indent=2))
    print(f"ALL-VERIFIED DONE in {time.time()-t0:.1f}s: {len(verified_v091)} V091 full-course slots (<=20f:{le20}, <=40f:{le40}, <=60f:{le60}), {len(verified_walks)} V089-verified cheap WDW walks!", flush=True)

if __name__ == "__main__":
    main()
