#!/usr/bin/env python3
"""1T (nice -n 10) L26A1 Courtyard Dust-Dialer for V027 on fast_30star_v026_v2.m64!
Target: Enter L4A1 Act 2 with EXACT rng=0xf534 (STEP +288 from 0xcca4, mod4=0 -> 63/68c on bbh_1405!)
at <= +35f vs base_court (487f), ideally <= +15f!

Mechanism:
  - At L26A1 k=241 (ACT_IDLE, pos=(0,0,-172), rng=0x7bcd):
    base_court advances +40 LFSR steps before Cage32 touch (act=0x00001535) and +80 inside Cage -> 0xcca4.
  - To enter L4A1 with 0xf534 (+288 extra steps), we need +328 LFSR steps between k=241 and Cage32 touch!
  - In L26A1, ACT_DIVE_SLIDE advances +4 LFSR steps EVERY frame while moving Mario at ~30-45 u/f!
  - Every extra dust frame = +4 LFSR steps. We replace the aerial long-jumps in k=241..340 with
    dive-slides toward Boo30/Cage32, hit Boo30, fine-dial exact remaining (328 - step) steps via
    dive-slide/crouch-slide frames right next to Cage32, then touch Cage32 -> L4A1 rng=0xf534!!
"""
from __future__ import annotations

import ctypes
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/v027_bbh_100c")
OBJ_POOL = C.JP["gObjectPool"]
OBJ_SIZE = 0x260
A, B, Z, START = 0x8000, 0x4000, 0x2000, 0x1000


def sm64_rng(s: int) -> int:
    if s == 0x560A:
        s = 0
    s0 = (s << 8) & 0xFFFF
    s0 ^= s
    s = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ s
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        s = 0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else:
        s = s1 ^ 0x8180
    return s & 0xFFFF


def build_step_map(r0: int, n: int = 2000) -> dict[int, int]:
    m = {}
    r = r0
    for i in range(n):
        if r not in m:
            m[r] = i
        r = sm64_rng(r)
    return m


def stick_toward(sj, tx: float, tz: float, mag: int = 127) -> tuple[int, int]:
    dx = tx - sj.pos[0]
    dz = tz - sj.pos[2]
    world_ang = math.atan2(dx, dz)  # SM64: atan2s(dz, dx) -> +z is 0, +x is +pi/2
    cam_yaw = C.read_i16(sj.base, C.JP["gLakituState"] + C.LAKITU_yaw) * math.pi / 32768.0
    # SM64: intendedYaw = atan2s(-stickY, stickX) + camYaw
    rel = world_ang - cam_yaw
    sx = int(round(math.sin(rel) * mag))
    sy = int(round(-math.cos(rel) * mag))
    sx = max(-128, min(127, sx))
    sy = max(-128, min(127, sy))
    return sx, sy


def read_obj_pos_act(sj, idx: int):
    addr = sj.base + OBJ_POOL + idx * OBJ_SIZE
    ox = ctypes.c_float.from_address(addr + 0xA0).value
    oy = ctypes.c_float.from_address(addr + 0xA4).value
    oz = ctypes.c_float.from_address(addr + 0xA8).value
    oact = ctypes.c_int32.from_address(addr + 0x14C).value
    return (ox, oy, oz), oact


def run_act2_select(gj, sj, pads: list[GamePad]) -> bool:
    """From act=0x00001535 (entered Cage32) in L26A1, finish warp + select Act 2 -> L4A1."""
    for _ in range(140):
        if sj.level == 4 and sj.area == 1:
            return True
        if sj.level == 4 and sj.area == 2:
            # Wait a couple frames then right + A/START
            # Count how many L4A2 frames so far
            break
        p = GamePad(0, 0, 0)
        gj.step_game(p); pads.append(p)
    if sj.level != 4 or sj.area != 2:
        return False
    # Exact Act 2 select sequence from base_court (L4A2 lasts ~43f)
    for f in range(60):
        if sj.level == 4 and sj.area == 1:
            return True
        if 15 <= f <= 18:
            p = GamePad(0, 127, 0)
        elif f == 20:
            p = GamePad(A | START, 0, 0)
        elif f == 24:
            p = GamePad(A | START, 0, 0)
        else:
            p = GamePad(0, 0, 0)
        gj.step_game(p); pads.append(p)
    return sj.level == 4 and sj.area == 1


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, _ = C.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, p26 = C.load_m64(os.path.join(BASE, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    _, us_all = C.load_m64(C.US_M64)

    g_jp = jp_gen.create_game()
    for p in p26: g_jp.step_game(p)
    snap_26 = C.dump_mutable(jp_gen, g_jp)

    g_us = us_gen.create_game()
    for i in range(34685): g_us.step_game(us_all[i])
    all_pads = []
    sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=all_pads, prev_jp_btn=p26[-1].button, jp_gen=jp_gen)
    while sess.u_idx < 35167: sess.step_once()
    n_court = len(all_pads)
    base_court = all_pads[:n_court]
    ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = sess.su.rng
    while sess.u_idx < 36572: sess.step_once()
    ref_pos = tuple(sess.sj.pos)
    bbh_1405 = all_pads[n_court:]

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
    for k in range(241):
        gj.step_game(base_court[k])
    snap_241 = C.dump_mutable(jp_gen, gj)
    r_241 = sj.rng
    smap = build_step_map(r_241, 1200)
    target_l4_rng = 0xF534
    target_step = smap[target_l4_rng]
    print(f"k=241 rng=0x{r_241:04x}, base L4A1=0xcca4 (step={smap[0xCCA4]}), target=0x{target_l4_rng:04x} (step={target_step})", flush=True)

    # First check: test dive-slide chain from k=241 -> Boo30 (-2360,-100,-2712) / (-1668,0,-2120)
    # Wait: what if we just let Mario dive-slide from k=241 straight toward Boo30 (-2200, -2500),
    # hit Boo30 (so Cage32 drops), then fine-dial exact remaining steps via dive-slide/crouch-slide
    # before touching Cage32!
    def try_run(slide_len1: int, slide_len2: int, slide_len3: int, post_slides: int, wp1=(-900.0, -1400.0), wp2=(-1650.0, -2450.0)):
        C.restore_mutable(jp_gen, gj, snap_241); sj.refresh_base()
        pads = []
        def step(p: GamePad):
            gj.step_game(p); pads.append(p)

        # Helper: run toward (tx, tz) for n frames, then dive and slide for s_len frames
        def dive_leg(tx, tz, run_f, s_len):
            for _ in range(run_f):
                sx, sy = stick_toward(sj, tx, tz)
                step(GamePad(0, sx, sy))
            sx, sy = stick_toward(sj, tx, tz)
            step(GamePad(B, sx, sy))
            for i in range(s_len):
                sx, sy = stick_toward(sj, tx, tz)
                # Hold neutral or slight stick during slide so we don't roll out early!
                if i < s_len - 1:
                    step(GamePad(0, sx, sy))
                else:
                    # Roll out!
                    step(GamePad(A, sx, sy))
            # Finish rollout landing
            for _ in range(18):
                if sj.action in (0x04000440, 0x0C400201, 0x04000443):
                    break
                sx, sy = stick_toward(sj, tx, tz)
                step(GamePad(0, sx, sy))

        # Leg 1 & 2 & 3 across Courtyard toward Boo30!
        dive_leg(wp1[0], wp1[1], 4, slide_len1)
        if slide_len2 > 0:
            dive_leg(wp2[0], wp2[1], 3, slide_len2)
        if slide_len3 > 0:
            bp, _ = read_obj_pos_act(sj, 30)
            dive_leg(bp[0], bp[2], 3, slide_len3)

        # Now chase and hit Boo30 (wait: Boo30 is invulnerable when looking at Mario,
        # so approach or jump-kick/dive from behind, or check if Boo30 flees!)
        hit_boo = False
        for f in range(160):
            bp, bact = read_obj_pos_act(sj, 30)
            cp, cact = read_obj_pos_act(sj, 32)
            if sj.action == 0x00001535:
                break
            if bact >= 2 or cact >= 1:
                hit_boo = True
                break
            dist = math.hypot(bp[0] - sj.pos[0], bp[2] - sj.pos[2])
            sx, sy = stick_toward(sj, bp[0], bp[2])
            btn = 0
            if dist < 240 and sj.pos[1] < bp[1] + 50:
                btn = A if (f % 6 == 0) else (B if (f % 6 == 2) else 0)
            elif dist > 350 and sj.action == 0x04000440 and (f % 22 == 0):
                btn = B  # dive slide while chasing!
            step(GamePad(btn, sx, sy))

        if not hit_boo and sj.action != 0x00001535:
            return None

        # Once Boo30 is hit, Cage32 drops at cp. Fine-dial remaining steps BEFORE touching Cage32!
        # Wait: if already in 0x1535, finish.
        if sj.action != 0x00001535:
            for _ in range(post_slides):
                # Circle/slide AWAY from cage if close, then slide back
                cp, _ = read_obj_pos_act(sj, 32)
                st = smap.get(sj.rng, -1)
                rem = (target_step - 80) - st
                if rem <= 4:
                    break
                # Dive away from cage slightly or perpendicular
                dx, dz = sj.pos[0] - cp[0], sj.pos[2] - cp[2]
                d = max(1.0, math.hypot(dx, dz))
                tx = cp[0] + (dx / d) * 450.0
                tz = cp[2] + (dz / d) * 450.0
                sx, sy = stick_toward(sj, tx, tz)
                step(GamePad(B if sj.action == 0x04000440 else 0, sx, sy))
            # Now run straight into Cage32!
            for f in range(90):
                if sj.action == 0x00001535:
                    break
                cp, _ = read_obj_pos_act(sj, 32)
                sx, sy = stick_toward(sj, cp[0], cp[2])
                btn = A if (f % 15 == 10 and sj.pos[1] < cp[1] - 20) else 0
                step(GamePad(btn, sx, sy))

        if sj.action != 0x00001535:
            return None
        pre_step = smap.get(sj.rng, -1)
        if not run_act2_select(gj, sj, pads):
            return None
        end_rng = sj.rng
        end_step = smap.get(end_rng, -1)
        return (len(pads) + 241, pre_step, end_step, end_rng, pads)

    # Quick probe of dive-slide legs across Courtyard
    best = None
    ok_n = 0
    for s1 in (14, 18, 22, 26):
        for s2 in (14, 18, 22, 26):
            for s3 in (0, 12, 18):
                res = try_run(s1, s2, s3, 0)
                if res:
                    ok_n += 1
                    n_tot, pre_st, end_st, end_rng, pads = res
                    ef = n_tot - n_court
                    diff = end_st - target_step
                    if ok_n <= 15 or abs(diff) <= 48 or end_rng == target_l4_rng:
                        print(f"  s=({s1},{s2},{s3}) n={n_tot} (ef={ef:+3d}f) pre_st={pre_st} end_st={end_st} (diff={diff:+4d}) rng=0x{end_rng:04x}", flush=True)
                    if end_rng == target_l4_rng and (best is None or n_tot < best[0]):
                        best = res
    print(f"ok_n={ok_n}, best={best[0] if best else None}", flush=True)


if __name__ == "__main__":
    main()
