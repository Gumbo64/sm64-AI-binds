#!/usr/bin/env python3
"""Build a large bank of REAL, 100%-legal L6A2 -> L14A1 RANDOM=2 entry seeds
from tools/jp_port/chain/v100.m64 (hub_dur <= 333f, i.e., -2f..+21f vs US 7310M!)
and scan them for:
  1. Direct verbatim star grabs on V101..V105
  2. Direct 1049 pendulum hyper-speed launches (y > -3000 at k <= 140)
  3. Pendulum angle alignment near 4066 at k=125!
"""
import ctypes
import json
import math
import os
import random
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/tas120-explorer"))
import build_ttc_seeds as bts

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_exact")
CHAIN_DIR = os.path.join(BASE, "tools/jp_port/chain")

A_BTN, B_BTN, Z_TRIG, R_TRIG = 0x8000, 0x4000, 0x2000, 0x0010
C_UP, C_DOWN, C_LEFT, C_RIGHT = 0x0008, 0x0004, 0x0002, 0x0001


def w2s_pad(sj, target_x, target_z, button=0, mag=127):
    dx = target_x - sj.pos[0]
    dz = target_z - sj.pos[2]
    d = math.hypot(dx, dz)
    if d < 1e-3:
        return GamePad(button, 0, 0)
    ux, uz = dx / d, dz / d
    rad = (sj.lakitu_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    c, s = math.cos(rad), math.sin(rad)
    # world_angle = atan2(dx, dz); stick rotates by cam_yaw
    sx = int(round(mag * (ux * c - uz * s)))
    sy = int(round(mag * (-ux * s - uz * c)))
    return GamePad(button, max(-127, min(127, sx)), max(-127, min(127, sy)))


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr_jp, _ = jc.load_m64(os.path.join(CHAIN_DIR, "v056.m64"))
    _, v100 = jc.load_m64(os.path.join(CHAIN_DIR, "v100.m64"))
    start_f = len(v100)

    us_seq = bts.extract_us_sideflip(us_gen, us_pads, u0=120201)

    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    pads_idle = list(v100)
    for p in pads_idle:
        g.step_game(p)
    for _ in range(190):
        if sj.action == 0x0C400201 and not sj.in_save_menu():
            break
        p = jc.save_menu_mash_pad(sj, pads_idle[-1].button) if sj.in_save_menu() else GamePad(0, 0, 0)
        g.step_game(p)
        pads_idle.append(p)
    snap_idle = jc.dump_mutable(jp_gen, g)
    idle_dt = len(pads_idle) - start_f
    print(f"L6A2 ACT_IDLE at dt={idle_dt}f pos={[round(x,1) for x in sj.pos]} rng=0x{sj.rng:04x}", flush=True)

    # Helper: run a modified sideflip-dive into TTC clock, returning (ok, hub_dur, spd, pre_rng, post_rng, pads)
    def run_variant(pre_pads, seq_mods):
        jc.restore_mutable(jp_gen, g, snap_idle)
        sj.refresh_base()
        pads = list(pads_idle)
        for p in pre_pads:
            g.step_game(p)
            pads.append(p)
        for idx, (p_us, us_cam) in enumerate(us_seq):
            if sj.level == 14:
                break
            if sj.action == 0x1300 and sj.level == 6:
                p = GamePad(0, 0, 0)
            else:
                if idx in seq_mods:
                    p = seq_mods[idx](p_us)
                else:
                    p = GamePad(p_us.button, p_us.stick_x, p_us.stick_y)
            g.step_game(p)
            pads.append(p)
        # If not yet in clock portal after us_seq, steer toward clock (-205, 7300) for up to 16f
        for _ in range(18):
            if sj.level == 14 or (sj.action == 0x1300 and sj.level == 6):
                break
            p = w2s_pad(sj, -205.0, 7350.0, button=A_BTN if (len(pads) % 6 == 0) else 0)
            g.step_game(p)
            pads.append(p)
        if sj.level != 14 and not (sj.action == 0x1300 and sj.level == 6):
            return False, 999, -1, 0, 0, None
        as_k = 0
        pre_rng = sj.rng
        for _ in range(140):
            if sj.level == 14 and sj.area == 1 and not sj.act_select:
                break
            prev_r = sj.rng
            if sj.level == 14 and sj.act_select:
                p = GamePad(A_BTN if (as_k % 2 == 0) else 0, 0, 0)
                as_k += 1
            else:
                p = GamePad(0, 0, 0)
            g.step_game(p)
            pads.append(p)
            if sj.level == 14 and sj.area == 1 and not sj.act_select:
                pre_rng = prev_r
                break
        ok = sj.level == 14 and sj.area == 1 and not sj.act_select
        if not ok:
            return False, 999, -1, 0, 0, None
        spd = int(ctypes.c_int16.from_address(sj.base + jc.JP["gTTCSpeedSetting"]).value)
        hd = len(pads) - start_f
        return (spd == 2 and hd <= 340), hd, spd, pre_rng, sj.rng, pads

    # Generate diverse dust-producing L6A2 entry variants!
    # Key: during us_seq (35 frames of running, sideflipping, diving into clock), small stick/button
    # variations on frames 0..30 generate different dust counts -> DIFFERENT pre_rngs at 0..20f cost!
    rng_py = random.Random(20261203)
    seen = {}  # pre_rng -> (hd, tag, pads, snap)

    def try_add(tag, pre_pads, seq_mods):
        ok, hd, spd, pre_r, post_r, pads = run_variant(pre_pads, seq_mods)
        if ok and (pre_r not in seen or hd < seen[pre_r][0]):
            seen[pre_r] = (hd, tag, pads, jc.dump_mutable(jp_gen, g))

    t0 = time.time()
    # 1. Systematic 0..21f idle + single/pair tweaks during us_seq (frames 0..29)
    try_add("base", [], {})
    for f1 in range(0, 30):
        for dx, dy, b_or in [
            (0, 0, B_BTN), (0, 0, Z_TRIG), (0, 0, C_LEFT), (0, 0, C_RIGHT),
            (25, 0, 0), (-25, 0, 0), (0, 25, 0), (0, -25, 0),
            (45, 20, 0), (-45, -20, 0),
        ]:
            def mk(dx=dx, dy=dy, b_or=b_or):
                return lambda p: GamePad(p.button | b_or, max(-127, min(127, p.stick_x + dx)), max(-127, min(127, p.stick_y + dy)))
            try_add(f"s1_f{f1}_{dx}_{dy}_{b_or}", [], {f1: mk()})

    print(f"After single-frame us_seq tweaks ({time.time()-t0:.1f}s): {len(seen)} distinct RANDOM=2 pre_rngs!", flush=True)

    # 2. Random multi-frame dust perturbations across pre_pads (0..18f) + us_seq (0..28)!
    for trial in range(1800):
        w = rng_py.randint(0, 18)
        pre_pads = []
        if w > 0:
            # Random micro-walk / punch / crouch / jump dust in place!
            mode = rng_py.randint(0, 4)
            if mode == 0:
                pre_pads = [GamePad(0, 0, 0)] * w
            elif mode == 1:
                # Forward then backward micro-skid
                k1 = rng_py.randint(1, max(1, w // 2))
                sx = rng_py.choice([-127, -80, 0, 80, 127])
                sy = rng_py.choice([-127, -80, 0, 80, 127])
                pre_pads = [GamePad(0, sx, sy)] * k1 + [GamePad(0, -sx, -sy)] * (w - k1)
            elif mode == 2:
                # Random stick dust bursts
                pre_pads = [GamePad(rng_py.choice([0, 0, 0, B_BTN, Z_TRIG]), rng_py.randint(-90, 90), rng_py.randint(-90, 90)) for _ in range(w)]
            elif mode == 3:
                # Jump/dive/crouch + settle
                pre_pads = [GamePad(rng_py.choice([B_BTN, Z_TRIG, A_BTN]), rng_py.randint(-40, 40), rng_py.randint(-40, 40))] + [GamePad(0, 0, 0)] * (w - 1)
            else:
                # 1-3 random stick pulses
                pre_pads = [GamePad(0, 0, 0)] * w
                for _ in range(rng_py.randint(1, 3)):
                    idx = rng_py.randrange(w)
                    pre_pads[idx] = GamePad(rng_py.choice([0, B_BTN, Z_TRIG]), rng_py.randint(-127, 127), rng_py.randint(-127, 127))
        # Also 1-3 random tweaks during us_seq
        seq_mods = {}
        for _ in range(rng_py.randint(0, 3)):
            f1 = rng_py.randint(0, 28)
            dx = rng_py.randint(-55, 55)
            dy = rng_py.randint(-55, 55)
            b_or = rng_py.choice([0, 0, 0, B_BTN, Z_TRIG])
            seq_mods[f1] = (lambda p, dx=dx, dy=dy, b_or=b_or: GamePad(
                p.button | b_or, max(-127, min(127, p.stick_x + dx)), max(-127, min(127, p.stick_y + dy))
            ))
        try_add(f"rnd_{trial}", pre_pads, seq_mods)

    print(f"TOTAL distinct REAL L6A2 RANDOM=2 pre_rngs (hub<=340f): {len(seen)} in {time.time()-t0:.1f}s!", flush=True)
    hds = sorted(v[0] for v in seen.values())
    if hds:
        print(f"  hub_dur range: min={hds[0]}f ({hds[0]-312:+d}f) median={hds[len(hds)//2]}f max={hds[-1]}f ({hds[-1]-312:+d}f)", flush=True)

    # Now test ALL seen REAL L6A2 RANDOM=2 seeds on V101..V105!
    VISITS = [
        ("v103_s1", 122801, 166, 1, 0x01, 589),
        ("v104_s2", 123390, 182, 1, 0x02, 602),
        ("v105_s5", 123992, 208, 1, 0x10, 631),
        ("v102_s4", 122088, 292, 1, 0x08, 713),
        ("v101_100c_s6", 120350, 1320, 2, 0x60, 1738),
    ]
    ob11 = jc.JP["gObjectPool"] + 11 * 0x260
    results = {}
    for vname, u0, n_f, req, bit, us_tot in VISITS:
        stars = []
        launches = []
        near_pend = []
        for pre_r, (hd, tag, pads, snap) in seen.items():
            jc.restore_mutable(jp_gen, g, snap)
            sj.refresh_base()
            max_y = -9999.0
            got_k = None
            p125 = None
            fv126 = 0.0
            launch_k = None
            for k in range(n_f):
                g.step_game(us_pads[u0 + k])
                if k == 125:
                    p125 = ctypes.c_float.from_address(sj.base + ob11 + 0xF8).value
                if k == 126:
                    fv126 = sj.fvel
                if sj.level == 14 and sj.pos[1] > max_y:
                    max_y = sj.pos[1]
                if launch_k is None and k >= 125 and k <= 145 and sj.level == 14 and sj.pos[1] > -3500 and sj.vel[1] > 50:
                    launch_k = k + 1
                if sj.stars >= 95 + req and (sj.course_stars[13] & bit) == bit:
                    got_k = k + 1
                    break
                if k == 140 and max_y < -4100:
                    break
            if got_k is not None:
                stars.append((hd + got_k, hd, got_k, hex(pre_r), tag))
            if launch_k is not None or max_y > -3000:
                launches.append((round(max_y, 1), hd, launch_k, hex(pre_r), tag, round(fv126, 1)))
            if p125 is not None and 3600 <= p125 <= 4500:
                near_pend.append((abs(p125 - 4066), round(p125, 0), hd, hex(pre_r), tag))
        stars.sort()
        launches.sort(reverse=True)
        near_pend.sort()
        print(f"\n[{vname}] INSTANT STARS={len(stars)} | LAUNCHES(y>-3000)={len(launches)} | pend@125 in [3600..4500]={len(near_pend)}", flush=True)
        for s in stars[:5]:
            print(f"  STAR!! tot_approx={s[0]}f hub={s[1]}f grab={s[2]}f pre_rng={s[3]} tag={s[4]}", flush=True)
        for l in launches[:5]:
            print(f"  LAUNCH! max_y={l[0]} hub={l[1]}f lk={l[2]} pre_rng={l[3]} tag={l[4]} fv126={l[5]}", flush=True)

        # Save best star or best launch seed!
        if stars:
            best_pre = int(stars[0][3], 16)
            hd, tag, pads, snap = seen[best_pre]
            # Replay to clean L6A2 exit!
            jc.restore_mutable(jp_gen, g, snap)
            sj.refresh_base()
            full_pads = list(pads)
            for k in range(n_f + 130):
                p = us_pads[u0 + k] if (u0 + k < len(us_pads)) else GamePad(0, 0, 0)
                if sj.in_save_menu():
                    p = jc.save_menu_mash_pad(sj, full_pads[-1].button)
                g.step_game(p)
                full_pads.append(p)
                if sj.level == 6 and sj.area == 2 and sj.stars >= 95 + req and not sj.in_save_menu():
                    break
            out_path = os.path.join(OUT_DIR, f"{vname}_random2_exact.m64")
            jc.save_m64(out_path, hdr_jp, full_pads)
            tot = len(full_pads) - start_f
            print(f"  >>> SAVED INSTANT STAR {out_path}: tot={tot}f (vs US {us_tot}f: {tot-us_tot:+d}f) st={sj.stars} cs_ttc={hex(sj.course_stars[13])}", flush=True)
        elif launches:
            # Save best launch seed at k=128 (airborne vy>100!) for immediate atlas_search!
            best_pre = int(launches[0][3], 16)
            hd, tag, pads, snap = seen[best_pre]
            # Save the L14A1 entry + launch prefix up to k=128 (or launch_k)
            lk = launches[0][2] or 130
            launch_pads = list(pads) + list(us_pads[u0 : u0 + lk])
            out_path = os.path.join(OUT_DIR, f"_launch_{vname}_r2.m64")
            jc.save_m64(out_path, hdr_jp, launch_pads)
            print(f"  >>> SAVED LAUNCH SEED {out_path}: hub={hd}f lk={lk} max_y={launches[0][0]} pre_rng={launches[0][3]}", flush=True)

        results[vname] = {
            "stars": stars[:5],
            "launches": launches[:10],
            "near_pend": len(near_pend),
        }

    with open(os.path.join(OUT_DIR, "_l6a2_r2_bank_summary.json"), "w") as f:
        json.dump({"n_distinct_pre_rng": len(seen), "results": results}, f, indent=2)


if __name__ == "__main__":
    main()
