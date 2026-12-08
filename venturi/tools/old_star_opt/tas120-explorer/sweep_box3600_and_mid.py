#!/usr/bin/env python3
"""Sweep Box 3600 (15c -> 25c), drop to Box 2920 + Coin 2400 (25c -> 33c),
then drop straight onto Blue Coin Switch (-1203, -19, -170) (and optionally Coin 300 -> 38c)!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import math
import os
import pickle
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")


def steer(s, tx, tz, btn=0, mag=127):
    diff = math.atan2(tx - s.pos[0], tz - s.pos[2]) - s.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def list_nearby_coins(s, y_min, y_max, max_d=1400.0):
    """Return list of active yellow/moving coins near Mario."""
    pool = jc.JP["gObjectPool"]
    mx, my, mz = s.pos
    out = []
    # Yellow coin behaviors in JP: check oInteractType (0x130) == 0x0010 (INTERACT_COIN)!
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value:
            continue
        itype = ctypes.c_uint32.from_address(a + 0x130).value
        if (itype & 0x0010) == 0:
            continue
        x = ctypes.c_float.from_address(a + 0xA0).value
        y = ctypes.c_float.from_address(a + 0xA4).value
        z = ctypes.c_float.from_address(a + 0xA8).value
        if y_min <= y <= y_max:
            d = math.hypot(x - mx, z - mz)
            if d <= max_d:
                out.append((d, x, y, z))
    out.sort()
    return out


def greedy_sweep_coins(g, s, pads, y_min, y_max, max_frames=220, target_coins=None, stay_x=None, stay_z=None, max_r=600.0):
    """Greedily steer Mario to collect nearby INTERACT_COIN objects without falling off platform."""
    last_gain_k = 0
    for k in range(max_frames):
        if target_coins is not None and s.coins >= target_coins:
            break
        coins = list_nearby_coins(s, y_min, y_max, max_d=max_r)
        if not coins:
            if k - last_gain_k > 25:
                break
            p = steer(s, stay_x if stay_x is not None else s.pos[0], stay_z if stay_z is not None else s.pos[2], 0, 50)
        else:
            # Prefer coins still within safe platform radius
            chosen = coins[0]
            if stay_x is not None:
                safe = [c for c in coins if math.hypot(c[1] - stay_x, c[3] - stay_z) <= max_r]
                if safe:
                    chosen = safe[0]
            d, cx, cy, cz = chosen
            btn = 0x8000 if (cy > s.pos[1] + 95 and (s.action & 0x800) == 0 and k % 8 == 0) else 0
            mag = 127 if d > 90 else 80
            p = steer(s, cx, cz, btn, mag)
        c_before = s.coins
        g.step_game(p)
        pads.append(p)
        if s.coins > c_before:
            last_gain_k = k
        if s.pos[1] < y_min - 150:
            break
    return pads


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    snap = pickle.load(open(os.path.join(OUT_DIR, "_snap_fast1.pkl"), "rb"))
    hdr_jp, p0 = jc.load_m64(os.path.join(OUT_DIR, "_v101_on_box3600.m64"))
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    jc.restore_mutable(jp_gen, g, snap)
    s.refresh_base()
    for p in p0[146284:]:
        g.step_game(p)
    sn0 = jc.dump_mutable(jp_gen, g)

    # Step 1: Break Box 3600 + collect as many of its 10 coins as possible on the y=3318 deck!
    best_b36 = None
    for j_hold in (4, 6, 8, 12):
        for stay_r in (420.0, 550.0, 750.0):
            jc.restore_mutable(jp_gen, g, sn0)
            s.refresh_base()
            pads = []
            # Jump up to smash box
            for k in range(j_hold):
                p = steer(s, -400.0, 1880.0, 0x8000, 100)
                g.step_game(p); pads.append(p)
            # Wait to land on y=3318 deck
            for k in range(30):
                p = steer(s, -400.0, 1880.0, 0, 70)
                g.step_game(p); pads.append(p)
                if (s.action & 0x800) == 0 and s.pos[1] >= 3250:
                    break
            greedy_sweep_coins(g, s, pads, 3200.0, 3800.0, max_frames=220, target_coins=25, stay_x=-400.0, stay_z=1880.0, max_r=stay_r)
            if s.pos[1] >= 3250:
                cand = (-s.coins, len(pads), s.coins, tuple(round(v, 1) for v in s.pos), list(pads))
                if best_b36 is None or cand[:2] < best_b36[:2]:
                    best_b36 = cand
    assert best_b36 is not None
    print(f"STEP 1 BOX_3600: coins={best_b36[2]} (+{best_b36[1]}f) pos={best_b36[3]}", flush=True)
    p_after_b36 = list(p0) + best_b36[4]
    jc.save_m64(os.path.join(OUT_DIR, "_v101_post_box3600.m64"), hdr_jp, p_after_b36)

    # Restore post-box3600 state
    jc.restore_mutable(jp_gen, g, snap)
    s.refresh_base()
    for p in p_after_b36[146284:]:
        g.step_game(p)
    sn1 = jc.dump_mutable(jp_gen, g)

    # Step 2: Drop from (-400, 3318, 1880) toward Box 2920 (-1160, 2920, -840) / Coin 2400 (-1050, 2400, -790)
    # Note: y=3318 -> y=2400 is 918u drop, horizontal dist is ~2800u! Let's check if we can land on y=2626 deck OR go via y=300 (-1850, 300, -950) / (520, 300, 1500) / (1240, 300, 840) -> Blue Switch (-1203, -19, -170)!
    targets = [
        ("BOX_2920_DECK (-1100,2626,-815)", -1100.0, -815.0, 2300.0, 3000.0),
        ("BOX_300_SOUTH (520,300,1500)", 520.0, 1500.0, -50.0, 600.0),
        ("BOX_300_EAST (1240,300,840)", 1240.0, 840.0, -50.0, 600.0),
        ("COIN_300_WEST (-1850,300,-950)", -1850.0, -950.0, -50.0, 600.0),
        ("BLUE_SWITCH (-1203,-19,-170)", -1203.0, -170.0, -120.0, 300.0),
    ]
    for name, tx, tz, ymin, ymax in targets:
        best = None
        for jtype in ("run_jump", "longjump", "dive"):
            for wait_f in (0, 10, 20, 30):
                jc.restore_mutable(jp_gen, g, sn1)
                s.refresh_base()
                pads = []
                for k in range(280):
                    btn = 0
                    if jtype == "run_jump" and k in (wait_f, wait_f + 1, wait_f + 2):
                        btn = 0x8000
                    elif jtype == "longjump":
                        if k == wait_f: btn = 0x2000
                        elif k in (wait_f + 1, wait_f + 2): btn = 0xA000
                    elif jtype == "dive" and k == wait_f:
                        btn = 0x4000
                    d_xz = math.hypot(s.pos[0] - tx, s.pos[2] - tz)
                    if (s.action & 0x800) != 0 and ymin <= s.pos[1] <= ymax + 250 and d_xz < 250:
                        btn = 0x2000
                    p = steer(s, tx, tz, btn, 127 if d_xz > 60 else 50)
                    g.step_game(p); pads.append(p)
                    if s.pos[1] < ymin - 250:
                        break
                    if (s.action & 0x800) == 0 and ymin <= s.pos[1] <= ymax and d_xz < 550:
                        cand = (d_xz, len(pads), s.coins, tuple(round(v, 1) for v in s.pos), jtype, wait_f, list(pads))
                        if best is None or cand[0] < best[0]:
                            best = cand
                        break
        print(f"  HOP -> {name}: {best[:6] if best else 'MISS'}", flush=True)


if __name__ == "__main__":
    main()
