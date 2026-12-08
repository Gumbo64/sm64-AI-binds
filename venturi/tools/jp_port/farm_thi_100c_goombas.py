#!/usr/bin/env python3
"""Deterministic 10-second JP THI:100c solver via NW-Beach Pipe Huge-Goomba Respawn Loop!

Mechanic (100% legal SM64 gameplay):
  1. From 6.2 2F floor, enter THI Tiny Island (13.2, LEFT painting at z=+3241, Act 1).
  2. Hop into the NW green pipe (-1766, -613, -1766) -> warps straight to 13.1 NW Beach (-5888, -2048, -5888),
     which is a completely flat beach (y=-2047) surrounded by 5 Huge Goombas (bhv=0x7f9f50)!
  3. Ground-pound (A -> Z) each Huge Goomba -> drops a Blue Coin (+5c each = +25c per loop!).
  4. Hop back into the NW green pipe (-5888, -2048, -5888) -> 13.2 -> hop right back in -> 13.1:
     ALL 5 Huge Goombas respawn! Repeat until coins >= 100 -> grab the 100-Coin Star -> Exit Course!
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jp_core as C
import castle_nav as CN
import pass1_helpers as H
from clear_upstairs_2f import ensure_upstairs_2f

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CLEANUP = os.path.join(ROOT, "runs/jp120_cleanup")

BHV_WARP_PIPE = 0x7F51D0
BHV_HUGE_GOOMBA = 0x7F9F50


def enter_thi_tiny_2f(jp_gen, hdr, cur_m64, want_act=1):
    """From 6.2 2F floor, open THI door (-2846, 1203, 1810) -> jump into LEFT THI Tiny painting (z=+3241)!"""
    _, pads = C.load_m64(cur_m64)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    tr = list(pads)

    # Walk from 2F floor through THI door (-2846, 1203, 1810) -> (-3600, 1203, 1810)
    if sj.pos[0] > -3000.0:
        for _ in range(420):
            if sj.pos[0] < -3100.0:
                break
            sx, sy = CN.steer_stick(sj, -3500.0, 1810.0)
            p = C.GamePad(0, sx, sy)
            g.step_game(p); tr.append(p)
    # Walk to (-4698.9, 1306.0, 1810.0) first, then straight +Z into LEFT THI Tiny painting (-4698.9, 1306.0, +3059.8)!
    for i in range(420):
        if sj.level == 13 or sj.act_select:
            break
        if sj.pos[0] > -4600.0 and sj.pos[2] < 2100.0:
            sx, sy = CN.steer_stick(sj, -4700.0, 1810.0)
            btn = 0
        else:
            sx, sy = CN.steer_stick(sj, -4700.0, 3600.0)
            btn = C.A_BTN if (i % 28 < 14) else 0
        p = C.GamePad(btn, sx, sy)
        g.step_game(p); tr.append(p)
    if not (sj.level == 13 or sj.act_select):
        print(f"  [THI TINY ENTER MISS] pos={tuple(round(x,1) for x in sj.pos)} lv={sj.level}.{sj.area}", flush=True)
        return None, None, None
    ok = CN.finish_act_select_in_place(g, sj, tr, 13, want_act, goal_area=2, jp_gen=jp_gen)
    print(f"  [THI TINY ENTER OK={ok}] lv={sj.level}.{sj.area} act={sj.act} pos={tuple(round(x,1) for x in sj.pos)} f={len(tr)}", flush=True)
    if not ok:
        return None, None, None
    return g, sj, tr


def step_neutral(g, sj, tr, n):
    for _ in range(n):
        g.step_game(C.NEUTRAL_PAD); tr.append(C.NEUTRAL_PAD)


def walk_to_pipe(g, sj, tr, target_area, pipe_xy, max_f=500):
    """Walk/jump onto a green pipe until sj.area == target_area!"""
    px, pz = pipe_xy
    for i in range(max_f):
        if sj.level != 13:
            return False
        if sj.area == target_area:
            # Settle pipe pop-out animation until idle/moving
            for _ in range(90):
                g.step_game(C.NEUTRAL_PAD); tr.append(C.NEUTRAL_PAD)
                if (sj.action & 0x1C0) in (0x000, 0x040) and sj.action != 0x00001923:
                    break
            return True
        d = math.hypot(sj.pos[0] - px, sj.pos[2] - pz)
        sx, sy = CN.steer_stick(sj, px, pz)
        # If close to pipe, jump onto top of it!
        if d < 320.0:
            btn = C.A_BTN if (i % 24 < 12) else 0
            # Slow down right over the pipe so Mario drops in!
            if d < 75.0:
                sx, sy = 0, 0
                btn = 0
        else:
            btn = C.A_BTN if (i % 45 < 10) else 0
        p = C.GamePad(btn, sx, sy)
        g.step_game(p); tr.append(p)
    return False


def hunt_goombas_and_coins(g, sj, tr, st0):
    """Kill all reachable Huge Goombas near NW beach pipe (-5888, -2048, -5888) and grab their Blue Coins!"""
    for attempt in range(18):
        if sj.stars > st0 or sj.level != 13 or sj.area != 1:
            return
        if sj.coins >= 100:
            # Grab the spawned 100-coin star!
            for _ in range(260):
                if sj.stars > st0:
                    return
                objs = C.scan_jp_objects(sj)
                stars = [o for o in objs if o["interact_type"] == C.INTERACT_STAR_OR_KEY]
                if stars:
                    sx_t, sy_t, sz_t = stars[0]["pos"]
                    sx, sy = CN.steer_stick(sj, sx_t, sz_t)
                    btn = C.A_BTN if (len(tr) % 20 < 10) else 0
                    p = C.GamePad(btn, sx, sy)
                else:
                    p = C.NEUTRAL_PAD
                g.step_game(p); tr.append(p)
            return

        objs = C.scan_jp_objects(sj)
        # Priority 1: collect any loose coin within 1400u (especially the +5 Blue Coin!)
        coins = [
            o for o in objs
            if (o["interact_type"] & 0x10) != 0 and math.hypot(o["pos"][0] + 5888, o["pos"][2] + 5888) < 2800
        ]
        if coins:
            coins.sort(key=lambda o: math.dist(sj.pos, o["pos"]))
            cx, cy, cz = coins[0]["pos"]
            c_before = sj.coins
            for i in range(90):
                if sj.coins > c_before or sj.stars > st0 or sj.level != 13:
                    break
                sx, sy = CN.steer_stick(sj, cx, cz)
                btn = C.A_BTN if (cy > sj.pos[1] + 50 and i % 16 < 8) else 0
                p = C.GamePad(btn, sx, sy)
                g.step_game(p); tr.append(p)
            continue

        # Priority 2: find nearest alive Huge Goomba near NW beach!
        goombas = [
            o for o in objs
            if o["bhv"] == BHV_HUGE_GOOMBA and math.hypot(o["pos"][0] + 5888, o["pos"][2] + 5888) < 2700
        ]
        if not goombas:
            return
        goombas.sort(key=lambda o: math.dist(sj.pos, o["pos"]))
        slot = goombas[0]["slot"]

        # Approach the Goomba (avoid touching on ground — jump & ground pound when within ~280u!)
        for i in range(180):
            if sj.level != 13 or sj.area != 1 or sj.stars > st0:
                return
            cur_objs = {o["slot"]: o for o in C.scan_jp_objects(sj)}
            if slot not in cur_objs or cur_objs[slot]["bhv"] != BHV_HUGE_GOOMBA:
                break
            gx, gy, gz = cur_objs[slot]["pos"]
            d = math.hypot(sj.pos[0] - gx, sj.pos[2] - gz)
            if d < 240.0 and (sj.action & 0x1C0) in (0x000, 0x040):
                # Jump up high toward the Goomba, then Ground Pound (Z_TRIG) right on top of it!
                for jf in range(16):
                    cur_objs = {o["slot"]: o for o in C.scan_jp_objects(sj)}
                    if slot in cur_objs:
                        gx, gy, gz = cur_objs[slot]["pos"]
                    sx, sy = CN.steer_stick(sj, gx, gz)
                    p = C.GamePad(C.A_BTN if jf < 12 else 0, sx, sy)
                    g.step_game(p); tr.append(p)
                    if math.hypot(sj.pos[0] - gx, sj.pos[2] - gz) < 95.0 and sj.pos[1] > gy + 120.0:
                        break
                # Ground pound (Z_TRIG)!
                for zf in range(32):
                    p = C.GamePad(C.Z_TRIG if zf < 4 else 0, 0, 0)
                    g.step_game(p); tr.append(p)
                    if (sj.action & 0x1C0) in (0x000, 0x040) and zf > 6:
                        break
                break
            sx, sy = CN.steer_stick(sj, gx, gz)
            p = C.GamePad(0, sx, sy)
            g.step_game(p); tr.append(p)


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(CLEANUP, "ckpt_116star_2f_floor.m64")
    hdr, _ = C.load_m64(cur)
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, _, st0, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
    print(f"START GOOMBA 100c FARMER: {cur} -> {st0}★ at {lvl}, missing={miss}", flush=True)

    g, sj, tr = enter_thi_tiny_2f(jp_gen, hdr, cur, want_act=1)
    assert g is not None, "Failed to enter 13.2 Tiny Island!"

    # Find exact NW pipe coords in 13.2!
    objs13_2 = C.scan_jp_objects(sj)
    pipes_2 = [o for o in objs13_2 if o["bhv"] == BHV_WARP_PIPE]
    print("  13.2 pipes:", [(round(o["pos"][0], 1), round(o["pos"][1], 1), round(o["pos"][2], 1), hex(o["beh_params"])) for o in pipes_2], flush=True)
    # Pick pipe closest to (-1766, -613, -1766)
    pipes_2.sort(key=lambda o: math.hypot(o["pos"][0] + 1766, o["pos"][2] + 1766))
    nw_pipe_2 = (pipes_2[0]["pos"][0], pipes_2[0]["pos"][2])
    nw_pipe_1 = (-5888.0, -5888.0)

    for loop in range(1, 10):
        # 13.2 -> 13.1 NW beach
        ok = walk_to_pipe(g, sj, tr, 1, nw_pipe_2, max_f=500)
        print(f"  [LOOP {loop} -> 13.1 ok={ok}] c={sj.coins} hp={sj.health} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
        if not ok:
            break
        # Hunt all 5 Huge Goombas (+25c)!
        hunt_goombas_and_coins(g, sj, tr, st0)
        print(f"  [LOOP {loop} AFTER HUNT] st={sj.stars} c={sj.coins} hp={sj.health} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
        if sj.stars > st0:
            win_raw = os.path.join(CLEANUP, "thi_100c_goomba_raw.m64")
            C.save_m64(win_raw, hdr, tr)
            out, st1, lvl1 = H.settle_state(jp_gen, hdr, win_raw, want_exit_course=True)
            ckpt = os.path.join(CLEANUP, f"ckpt_{st1}star_thi_100c.m64")
            C.save_m64(ckpt, hdr, out)
            ckpt = ensure_upstairs_2f(jp_gen, hdr, ckpt)
            _, _, st_f, lvl_f, *_, miss_f = H.inspect_m64(jp_gen, ckpt)
            print(f"[WIN!! 10-SEC GOOMBA FARMER!!] {st_f}★ THI:100c at {lvl_f} missing={miss_f} -> {ckpt}", flush=True)
            return
        # Hop back into NW pipe (13.1 -> 13.2) to respawn all 5 Huge Goombas!
        ok2 = walk_to_pipe(g, sj, tr, 2, nw_pipe_1, max_f=500)
        print(f"  [LOOP {loop} -> 13.2 respawn ok={ok2}] c={sj.coins} hp={sj.health} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
        if not ok2:
            break

    print(f"FARMER ENDED: st={sj.stars} c={sj.coins} lv={sj.level}.{sj.area} hp={sj.health}", flush=True)


if __name__ == "__main__":
    main()
