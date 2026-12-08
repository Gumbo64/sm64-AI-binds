#!/usr/bin/env python3
"""Generate ultra-cheap (+0..+25f) L6A2 dust-run entries into WDW painting (y=1203.0)
for BOTH:
1. Expanding V091 (WDW:100c+S5) verified L6A2 -> L11A1 (0x9568) slots to 60+ slots in <= +40f!
2. Cheap (+0..+12f) distinct-drng entries for V089/V090/V092 to dial V091 in <20s!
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
OUT_PATH = ROOT / "runs/old_star_opt/scout-6/2f_onpace/v091_wide_slots.json"
AS_TMR_OFF = jc.JP["sActSelectorMenuTimer"]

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
    g = gen.create_game()
    sj = jc.FastState(g, jc.JP)
    for p in pads90:
        g.step_game(p)
    snap_0x1926 = jc.dump_mutable(gen, g)

    # Extract exact Act-5 selection tail from base_slots[0]["hub_pads"] starting at first L11 frame!
    base0 = [jc.GamePad(*p) for p in base_slots[0]["hub_pads"]]
    jc.restore_mutable(gen, g, snap_0x1926)
    sj.refresh_base()
    idle_f = None
    l11_f = None
    for k, p in enumerate(base0):
        g.step_game(p)
        if idle_f is None and sj.action == 0x0c400201:
            idle_f = k + 1
        if l11_f is None and sj.level == 11:
            l11_f = k + 1
            break
    act5_tail = base_slots[0]["hub_pads"][l11_f:]
    pre_idle = base_slots[0]["hub_pads"][:idle_f]
    base_hub_len = min(len(s["hub_pads"]) for s in base_slots)
    print(f"idle_f={idle_f} l11_f={l11_f} act5_tail={len(act5_tail)}f base_hub_len={base_hub_len}f", flush=True)

    # Snapshot at idle_f
    jc.restore_mutable(gen, g, snap_0x1926)
    sj.refresh_base()
    for p in pre_idle:
        g.step_game(jc.GamePad(*p))
    snap_idle = jc.dump_mutable(gen, g)
    r_idle = sj.rng

    # Seed slots_by_req from existing wide_slots (or base_slots)
    slots_by_req = {}
    if OUT_PATH.exists():
        prev = json.loads(OUT_PATH.read_text())
        for s in prev["slots"]:
            slots_by_req[int(s["req_l6a2_rng"], 16)] = s
    else:
        for s in base_slots:
            slots_by_req[int(s["req_l6a2_rng"], 16)] = {
                "req_l6a2_rng": s["req_l6a2_rng"],
                "ticks": int(s["ticks"]),
                "extra_frames": int(s["extra_frames"]),
                "total_dur": int(s["total_dur"]),
                "hub_pads": s["hub_pads"],
            }

    # Generate diverse dust-run/skid/dive/side-step trajectories from snap_idle -> WDW painting (z <= -400, y==1203.0)!
    # Strategy: run toward side/back waypoint (tx, tz) for `d1` frames (optional dive/skid/brake/GP), then run straight into (-659, -400)!
    # Also save fastest trajectories by `dt` (ticks from 0x1926 to L11 entry) for V089/V090/V092 too!
    wdw_entries_by_dt = {}  # dt_to_l11 -> (extra_f, hub_to_l11_pads)

    N = jc.GamePad(0, 0, 0)
    A = jc.GamePad(jc.A_BTN, 0, 0)
    Z = jc.GamePad(jc.Z_TRIG, 0, 0)
    gp_seq = [A, Z] + [N]*44  # 46f, +80t exact-pos!

    def try_walk(prefix_pads, wp_x, wp_z, d1, skid_f=0, dive_at=-1, mag1=127.0):
        jc.restore_mutable(gen, g, snap_idle)
        sj.refresh_base()
        seq = []
        for p in prefix_pads:
            g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
        for kf in range(d1):
            btn = jc.B_BTN if kf == dive_at else 0
            p = steer_to(sj, wp_x, wp_z, btn=btn, mag=mag1)
            g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
        for kf in range(skid_f):
            p = steer_to(sj, -659.0, 200.0, btn=0, mag=127.0)
            g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
        # Now run straight into WDW painting (-659, -92) with a low hop into the painting!
        entered = False
        for kf in range(135):
            if sj.level == 11:
                entered = True
                break
            if sj.action == 0x1300:
                p = N
            else:
                # Hop gently when close to z=-92 painting (at y=1203..1265 -> LOW water!)
                btn = jc.A_BTN if (sj.pos[2] < 35.0 and abs(sj.pos[0] + 659.0) < 120.0 and sj.pos[1] <= 1204.0 and (kf % 2 == 0)) else 0
                p = steer_to(sj, -659.0, -250.0, btn=btn, mag=127.0)
            g.step_game(p); seq.append((p.button, p.stick_x, p.stick_y))
        if not entered:
            return
        hub_to_l11 = pre_idle + seq
        full_hub = hub_to_l11 + act5_tail
        ef = len(full_hub) - base_hub_len
        if ef > 85:
            return
        # Step through act5_tail to verify exact L11A1 entry & total ticks!
        for p in act5_tail:
            g.step_game(jc.GamePad(*p))
        if sj.level == 11 and sj.area == 1:
            # Compute total ticks from snap_0x1926!
            # Wait: pre_idle itself consumes some ticks from snap_0x1926 to r_idle!
            # Measure exact total ticks from snap_0x1926 rng (0x7aad)!
            dt_tot = rng_dist(0x7aad, sj.rng)
            req = RNG_SEQ[(TARGET_L11_IDX - dt_tot) % len(RNG_SEQ)]
            if req not in slots_by_req or ef < slots_by_req[req]["extra_frames"]:
                slots_by_req[req] = {
                    "req_l6a2_rng": f"0x{req:04x}",
                    "ticks": dt_tot,
                    "extra_frames": ef,
                    "total_dur": len(full_hub) + len(course_pads),
                    "hub_pads": full_hub,
                }
            if dt_tot not in wdw_entries_by_dt or ef < wdw_entries_by_dt[dt_tot][0]:
                wdw_entries_by_dt[dt_tot] = (ef, hub_to_l11)

    # Sweep fast dust walks with 0 GP and 1 GP!
    for n_gp in (0, 1):
        pref = gp_seq * n_gp
        for wp_x, wp_z in [(-659, -450), (-500, 100), (-820, 100), (-550, 250), (-770, 250), (-659, 300), (-450, -100), (-870, -100)]:
            for d1 in range(0, 42, 2):
                try_walk(pref, wp_x, wp_z, d1, skid_f=0, dive_at=-1)
                if d1 in (8, 14, 20, 26, 32):
                    try_walk(pref, wp_x, wp_z, d1, skid_f=4, dive_at=-1)
                    try_walk(pref, wp_x, wp_z, d1, skid_f=8, dive_at=-1)
                    try_walk(pref, wp_x, wp_z, d1, skid_f=0, dive_at=d1-2)

    # Verify ALL newly discovered slots reach L11A1 with EXACT rng==0x9568 when starting at req_l6a2_rng!
    verified = {}
    for req, s in sorted(slots_by_req.items(), key=lambda kv: kv[1]["extra_frames"]):
        jc.restore_mutable(gen, g, snap_0x1926)
        sj.refresh_base()
        jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", req))
        for p in s["hub_pads"]:
            g.step_game(jc.GamePad(*p))
        if sj.level == 11 and sj.area == 1 and int(sj.rng) == TARGET_L11:
            verified[req] = s

    # Spot-check 5 lowest-extra new slots on FULL V091 course!
    base_set = {int(s["req_l6a2_rng"], 16) for s in base_slots}
    new_list = [s for r, s in sorted(verified.items(), key=lambda kv: kv[1]["extra_frames"]) if r not in base_set]
    spot_ok = 0
    for s in new_list[:5]:
        req = int(s["req_l6a2_rng"], 16)
        jc.restore_mutable(gen, g, snap_0x1926)
        sj.refresh_base()
        jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", req))
        for p in s["hub_pads"]:
            g.step_game(jc.GamePad(*p))
        for p in course_pads:
            g.step_game(p)
        ok = (sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[10] & 0x50) == 0x50 and int(sj.rng) == 0x4be9)
        if ok: spot_ok += 1
        print(f"  Spot-check req={req:#06x} (+{s['extra_frames']}f, {s['ticks']}t): ok={ok} wdw={sj.course_stars[10]:#x} rng={sj.rng:#06x}", flush=True)

    out_slots = sorted(verified.values(), key=lambda x: (x["extra_frames"], x["ticks"]))
    le30 = sum(1 for x in out_slots if x["extra_frames"] <= 30)
    le50 = sum(1 for x in out_slots if x["extra_frames"] <= 50)
    le85 = len(out_slots)
    OUT_PATH.write_text(json.dumps({
        "target_l11a1_rng": f"0x{TARGET_L11:04x}",
        "exit_l6a2_rng": "0x4be9",
        "count": len(out_slots),
        "le30_count": le30,
        "le50_count": le50,
        "spot_check_full_course": f"{spot_ok}/{min(5, len(new_list))}",
        "slots": out_slots,
    }, indent=2))
    # Also save top 50 cheapest WDW L6A2->L11A2 dust walks for V089/V090/V092 scrambling!
    cheap_walks = sorted(
        [{"dt": dt, "extra_f": ef, "pads": pads} for dt, (ef, pads) in wdw_entries_by_dt.items() if ef <= 25],
        key=lambda x: (x["extra_f"], x["dt"])
    )
    (ROOT / "runs/old_star_opt/scout-6/2f_onpace/wdw_cheap_dust_walks.json").write_text(json.dumps(cheap_walks, indent=2))
    print(f"DONE in {time.time()-t0:.1f}s: {le85} verified V091 slots (<=30f: {le30}, <=50f: {le50}), {len(cheap_walks)} cheap WDW dust walks (<=25f)!", flush=True)

if __name__ == "__main__":
    main()
