#!/usr/bin/env python3
"""Solve #3 V041 HMC:100c+S2 in ONE room (<78,600f, ~+450f delta, ~8,580f saved vs chain!):
1. Start from v041_human_rel2135.m64 (f=77,664, k=20 legal +16f shift, c=93, rc=7, pos=(6418.6, 2048.0, 5229.1)).
2. Jump & Ground-Pound directly onto the RC#8 box center (6260, 1024..1224, 4960) so Mario:
   - shatters the box -> c=95, rc=8, HMC:S2 SPAWNS at (4000, 300, 5000), AND
   - lands STANDING on the y=1024 catwalk at (6260, 1024, 4960)!
3. Run along the y=1024 catwalk to Mr. I (6700, 1020, 6820), octagon-circle to kill for +5 blue coin -> c=100 -> 45*!
4. Jump straight down from y=1024 onto HMC:S2 (4000, 300, 5000) -> 46* -> exit to L6A3!
"""
import math
import os
import sys

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2/v041_human")
os.makedirs(OUT_DIR, exist_ok=True)
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def pad_toward(s, tx, tz, btn=0, mag=127):
    dx = tx - s.pos[0]
    dz = tz - s.pos[2]
    if dx * dx + dz * dz < 1.0:
        return GamePad(btn, 0, 0)
    ang = math.atan2(dx, dz)
    cam = s.lakitu_yaw * (2.0 * math.pi / 65536.0)
    rel = ang - cam
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    return GamePad(btn, max(-128, min(127, sx)), max(-128, min(127, sy)))


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v040.m64"))
    hdr, pads0 = jc.load_m64(os.path.join(WORK, "v041_human_rel2135.m64"))

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in pads0:
        g.step_game(p)
    s.refresh_base()
    print(f"Start rel2135 ({len(pads0)}f): pos={tuple(round(v,1) for v in s.pos)} act={hex(s.action)} c={s.coins} rc={s.red_coins}", flush=True)

    # Check exact box & red coin coords
    for o in jc.scan_jp_objects(s):
        x, y, z = o["pos"]
        if 5800 < x < 7000 and 800 < y < 1600 and 4500 < z < 5500:
            print(f"  RC8-area obj: bhv={hex(o['bhv'])} it={hex(o['interact_type'])} pos=({x:.1f},{y:.1f},{z:.1f})", flush=True)

    # STEP 1: Walk toward (6260, 4960), step off ledge or jump, and Ground-Pound directly onto box center (6260, 1024..1224, 4960)!
    # Sweep target (gx, gz) and GP trigger distance so Mario lands ON y=1024 with c=95, rc=8!
    best_step1 = None
    for gx, gz in [(6260, 4960), (6280, 4960), (6300, 4960), (6240, 4960), (6260, 4980), (6280, 4980)]:
        for jump_at in [None, 4, 8, 12]:
            for gp_dist in [60, 90, 120, 150]:
                g1 = jp_gen.create_game()
                s1 = jc.FastState(g1, jc.JP)
                for p in pads0:
                    g1.step_game(p)
                extra = []
                gped = False
                landed_ok = False
                for t in range(260):
                    dx = gx - s1.pos[0]
                    dz = gz - s1.pos[2]
                    dist = math.hypot(dx, dz)
                    if not gped:
                        if s1.pos[1] < 2040.0 and dist < gp_dist:
                            p = GamePad(0x2000, 0, 0)  # Z = ground pound
                            gped = True
                        elif jump_at is not None and t in (jump_at, jump_at + 1):
                            p = pad_toward(s1, gx, gz, btn=0x8000)
                        elif dist < 35 and s1.pos[1] > 1800:
                            # Jump slightly then GP on next frame
                            p = GamePad(0x8000, 0, 0)
                        else:
                            p = pad_toward(s1, gx, gz, btn=0)
                    else:
                        # After GP triggered, hold neutral until cutscene ends & Mario stands on y=1024
                        p = GamePad(0, 0, 0)
                    g1.step_game(p)
                    extra.append(p)
                    if s1.red_coins == 8 and s1.time_stop == 0 and s1.pos[1] >= 1020.0 and s1.action in (0xC400201, 0xC000201, 0x0C400201, 0x4000440):
                        landed_ok = True
                        break
                    if s1.pos[1] < 950.0:
                        break
                if landed_ok:
                    print(f"  [STEP 1 HIT!!] target=({gx},{gz}) jump={jump_at} gp_dist={gp_dist} -> +{len(extra)}f (f={len(pads0)+len(extra)}) pos={tuple(round(v,1) for v in s1.pos)} c={s1.coins} rc={s1.red_coins} act={hex(s1.action)}", flush=True)
                    if best_step1 is None or len(extra) < len(best_step1[0]):
                        best_step1 = (extra, tuple(s1.pos), s1.coins, s1.red_coins)
                    break
            if best_step1 and len(best_step1[0]) < 195:
                break

    if not best_step1:
        print("Step 1 did not land on y=1024! Let's inspect one trace...", flush=True)
        g1 = jp_gen.create_game(); s1 = jc.FastState(g1, jc.JP)
        for p in pads0: g1.step_game(p)
        gped = False
        for t in range(120):
            dx = 6260 - s1.pos[0]; dz = 4960 - s1.pos[2]; dist = math.hypot(dx, dz)
            if not gped and s1.pos[1] < 2040 and dist < 120:
                p = GamePad(0x2000, 0, 0); gped = True
            else:
                p = pad_toward(s1, 6260, 4960) if not gped else GamePad(0, 0, 0)
            g1.step_game(p)
            if t % 5 == 0 or s1.red_coins == 8:
                print(f"    t={t} pos={tuple(round(v,1) for v in s1.pos)} act={hex(s1.action)} c={s1.coins} rc={s1.red_coins} ts={s1.time_stop}")
        return

    pads1 = list(pads0) + best_step1[0]
    p1_path = os.path.join(WORK, "v041_k20_on1024_rc8.m64")
    jc.save_m64(p1_path, hdr, pads1)
    print(f"Saved Step 1: {p1_path} ({len(pads1)}f) pos={best_step1[1]} c={best_step1[2]} rc={best_step1[3]}", flush=True)

    # STEP 2: Walk along y=1024 catwalk to Mr. I (6700, 1020, 6820), octagon-circle to kill for +5 blue coin -> 100c (45*)!
    g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
    for p in pads1: g2.step_game(p)
    extra2 = []

    # Approach waypoints along y=1024 catwalk: stay well inside x in [6280..6880]
    approach = [(6450, 5600), (6550, 6200), (6500, 6620)]
    wi = 0
    for t in range(160):
        tx, tz = approach[wi]
        if math.hypot(tx - s2.pos[0], tz - s2.pos[2]) < 140:
            wi += 1
            if wi >= len(approach):
                break
            tx, tz = approach[wi]
        p = pad_toward(s2, tx, tz)
        g2.step_game(p); extra2.append(p)
    print(f"  After approach (+{len(extra2)}f): pos={tuple(round(v,1) for v in s2.pos)} y={s2.pos[1]:.1f} act={hex(s2.action)}", flush=True)

    # Octagon around Mr. I (6700, 6820) with radius 240 (clamped x<=6880, z<=7060)
    mx, mz = 6700.0, 6820.0
    oct_pts = []
    for k in range(8):
        a = k * (2.0 * math.pi / 8.0) - math.pi * 0.75
        ox = min(6880.0, max(6350.0, mx + 240.0 * math.cos(a)))
        oz = min(7060.0, max(6520.0, mz + 240.0 * math.sin(a)))
        oct_pts.append((ox, oz))

    oi = 0
    got_100c = False
    for t in range(360):
        # Check if blue coin spawned!
        bcoin = None
        if s2.coins < 100:
            s2.refresh_base()
            for o in jc.scan_jp_objects(s2):
                if o["interact_type"] == 0x10 and abs(o["pos"][0] - 6700) < 400 and abs(o["pos"][2] - 6820) < 400 and o["pos"][1] > 900:
                    bcoin = o["pos"]; break
        if s2.stars == 45:
            # Mash A/B to clear 100c star dance until idle!
            p = GamePad(0x8000 if (t % 2 == 0) else 0, 0, 0)
            g2.step_game(p); extra2.append(p)
            if s2.action == 0xC400201 and s2.time_stop == 0:
                got_100c = True
                break
        elif s2.coins >= 100:
            # Collect 100c star (spawns right above Mario!)
            p = GamePad(0x8000 if (t % 12 == 0) else 0, 0, 0)
            g2.step_game(p); extra2.append(p)
        elif bcoin is not None:
            p = pad_toward(s2, bcoin[0], bcoin[2])
            g2.step_game(p); extra2.append(p)
        else:
            tx, tz = oct_pts[oi % 8]
            if math.hypot(tx - s2.pos[0], tz - s2.pos[2]) < 110:
                oi += 1
                tx, tz = oct_pts[oi % 8]
            p = pad_toward(s2, tx, tz)
            g2.step_game(p); extra2.append(p)

    print(f"  After Mr.I (+{len(extra2)}f, f={len(pads1)+len(extra2)}): got_100c={got_100c} st={s2.stars} c={s2.coins} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)}", flush=True)
    if not got_100c:
        return

    pads2 = list(pads1) + extra2
    p2_path = os.path.join(WORK, "v041_k20_mri_45s.m64")
    jc.save_m64(p2_path, hdr, pads2)
    print(f"Saved Step 2 (45* on y=1024!): {p2_path} ({len(pads2)}f)", flush=True)

    # STEP 3: Jump straight down from y=1024 onto HMC:S2 (4000, 300, 5000) -> 46* -> L6A3!
    extra3 = []
    # Walk/long-jump toward (4000, 5000); jump when close to (4000, 5000) if y < 260!
    for t in range(500):
        if s2.level == 6 and s2.area == 3 and s2.stars == 46:
            break
        if s2.stars == 46:
            # Save & Continue cutscene / dance: mash A/Start!
            p = GamePad(0x8000 if (t % 2 == 0) else 0, 0, 0)
        else:
            dist = math.hypot(4000.0 - s2.pos[0], 5000.0 - s2.pos[2])
            btn = 0
            if dist < 260 and s2.pos[1] < 240 and s2.action == 0x4000440:
                btn = 0x8000  # jump up to star at y=300!
            elif s2.pos[1] > 950 and dist > 1500 and s2.action == 0x4000440 and (t % 18 == 0):
                btn = 0x8000
            p = pad_toward(s2, 4000.0, 5000.0, btn=btn)
        g2.step_game(p); extra3.append(p)

    print(f"  After S2 (+{len(extra3)}f, total={len(pads2)+len(extra3)}f): L{s2.level}A{s2.area} st={s2.stars} c={s2.coins} pos={tuple(round(v,1) for v in s2.pos)} act={hex(s2.action)}", flush=True)
    if s2.level == 6 and s2.area == 3 and s2.stars == 46:
        raw_out = list(pads2) + extra3
        final_p = os.path.join(OUT_DIR, "v041_opt.m64")
        jc.save_m64(final_p, hdr, raw_out)
        # Full Frame-0 verify!
        vhdr, vpads = jc.load_m64(final_p)
        crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
        cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
        gv = jp_gen.create_game(); sv = jc.FastState(gv, jc.JP)
        for p in vpads: gv.step_game(p)
        sv.refresh_base()
        m2 = jc.read_u16(sv.base, jc.JP["gSaveBuffer"] + 0x0C + 5) & 0xFF
        st2 = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (m2 >> i) & 1]
        assert crc == 0x4EAA3D0E and cc == 0x004A
        assert all(vpads[i] == jp_prev[i] for i in range(len(jp_prev)))
        assert sv.stars == 46 and sv.level == 6 and sv.area == 3 and (m2 & 0x42) == 0x42
        us_dur = 57708 - 54773
        chain_dur = 87168 - 75203
        new_dur = len(vpads) - len(jp_prev)
        print(f"\n[BOOM!! VERIFIED #3 V041 ONE-ROOM HUMAN PATH!!] {final_p}", flush=True)
        print(f"  frames={len(vpads)} | delta={new_dur-us_dur:+d}f (chain +9030f -> SAVED {chain_dur-new_dur}f vs chain! {81780-len(vpads):+d}f faster than scout-5!)", flush=True)
        print(f"  end=L{sv.level}A{sv.area} st={sv.stars} hmc_mask={hex(m2)} {st2} pos={tuple(round(v,1) for v in sv.pos)} act={hex(sv.action)} rng={hex(sv.rng)}", flush=True)


if __name__ == "__main__":
    main()
