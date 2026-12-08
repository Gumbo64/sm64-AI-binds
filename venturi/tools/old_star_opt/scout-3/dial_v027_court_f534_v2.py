#!/usr/bin/env python3
"""1T (nice -n 10) Fast L26A1 Dive-Slide Dialer -> L4A1 rng=0xf534 (63/68c on bbh_1405!) at ef <= +35f!
Exact L26A1 base_court geometry:
  k=241: (0, 0, -172) rng=0x7bcd (step=0)
  k=315: (-1755, -204, -2621) behind Boo30
  k=330: (-1414, -204, -2761) lures Boo30 -> (-1458, -98, -2366)
  k=360: (-1668, 0, -2120) on flat ledge facing Boo30!
  k=375..381: dive into Boo30 -> enter Cage32 (act=0x1535) -> L4A1 (+80 RNG steps inside Cage32!)
Target: L4A1 rng=0xf534 (step=412 from k=241 -> need step=332 on Cage32 touch, or step=328/332/336!).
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
    if s == 0x560A: s = 0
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


def build_step_map(r0: int, n: int = 2500) -> dict[int, int]:
    m = {}
    r = r0
    for i in range(n):
        if r not in m: m[r] = i
        r = sm64_rng(r)
    return m


def stick_toward(sj, tx: float, tz: float, mag: int = 127) -> tuple[int, int]:
    dx = tx - sj.pos[0]
    dz = tz - sj.pos[2]
    world_ang = math.atan2(dx, dz)
    cam_yaw = C.read_i16(sj.base, C.JP["gLakituState"] + C.LAKITU_yaw) * math.pi / 32768.0
    rel = world_ang - cam_yaw
    return max(-128, min(127, int(round(math.sin(rel) * mag)))), max(-128, min(127, int(round(-math.cos(rel) * mag))))


def read_obj(sj, idx: int):
    a = sj.base + OBJ_POOL + idx * OBJ_SIZE
    return (
        ctypes.c_float.from_address(a + 0xA0).value,
        ctypes.c_float.from_address(a + 0xA4).value,
        ctypes.c_float.from_address(a + 0xA8).value,
    ), ctypes.c_int32.from_address(a + 0x14C).value


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, _ = C.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, p26 = C.load_m64(os.path.join(BASE, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    _, us_all = C.load_m64(C.US_M64)

    # Get base_court + bbh_1405 (exact US-locked 1405f)
    g_jp = jp_gen.create_game()
    for p in p26: g_jp.step_game(p)
    snap_26 = C.dump_mutable(jp_gen, g_jp)

    g_us = us_gen.create_game()
    for i in range(34685): g_us.step_game(us_all[i])
    all_pads = []
    sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=all_pads, prev_jp_btn=p26[-1].button, jp_gen=jp_gen)
    while sess.u_idx < 35167: sess.step_once()
    base_court = list(all_pads)
    act2_tail = base_court[442:]  # exact L4A2 Act 2 select (45f)
    ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = sess.su.rng
    while sess.u_idx < 36572: sess.step_once()
    ref_pos = tuple(sess.sj.pos)
    bbh_1405 = all_pads[len(base_court):]

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
    for k in range(241): gj.step_game(base_court[k])
    snap_241 = C.dump_mutable(jp_gen, gj)
    smap = build_step_map(sj.rng, 3000)
    print(f"k=241 rng=0x{sj.rng:04x}, base_L4=0xcca4 (st={smap[0xCCA4]}), target 0xf534 (st={smap[0xF534]})", flush=True)

    # First: check how many RNG steps happen inside base_court[315:487] (from k=315 to L4A1)!
    for k in range(241, 315): gj.step_game(base_court[k])
    st_315 = smap[sj.rng]
    pos_315 = tuple(sj.pos)
    snap_315 = C.dump_mutable(jp_gen, gj)
    print(f"base k=315: pos=({pos_315[0]:.1f},{pos_315[1]:.1f},{pos_315[2]:.1f}) rng=0x{sj.rng:04x} st={st_315}", flush=True)

    # Also test: if we jump to (-1668, 0, -2120) or dive-slide along (-463,-887) -> (-1309,-2036) -> (-1755,-2621)
    # Wait: in L26A1, y=-204 is the sunken courtyard moat around the fountain!
    # Check Mario's y along straight line from (0,0,-172) to (-1755,-204,-2621):
    # At k=241..300 y stays at 0..128 (upper courtyard), then drops off a ledge at (-1400,-2200) down to y=-204!
    # So dive-sliding from (0,0,-172) toward (-1450,-2200) stays on FLAT y=0 upper courtyard generating +4 RNG/frame!!
    def run_dive_to_boo(legs: list[tuple[int, int]], extra_roll_wait: int = 0, pre_hit_slides: int = 0):
        """Run dive-slide legs from k=241 -> (-1755,-204,-2621) -> lure Boo30 -> kill Boo30 -> Cage32 -> L4A1!"""
        C.restore_mutable(jp_gen, gj, snap_241); sj.refresh_base()
        pads = []
        def step(p: GamePad):
            gj.step_game(p); pads.append(p)

        # Target straight toward (-1650, -2500) on upper courtyard, then drop to (-1755, -204, -2621)!
        tx, tz = -1755.0, -2621.0
        for run_f, slide_f in legs:
            for _ in range(run_f):
                sx, sy = stick_toward(sj, tx, tz)
                step(GamePad(0, sx, sy))
            sx, sy = stick_toward(sj, tx, tz)
            step(GamePad(B, sx, sy))
            for i in range(slide_f):
                sx, sy = stick_toward(sj, tx, tz)
                # Hold neutral or slight forward stick during slide
                step(GamePad(0, sx, sy))
            # Rollout!
            sx, sy = stick_toward(sj, tx, tz)
            step(GamePad(A, sx, sy))
            for _ in range(16):
                if sj.action in (0x04000440, 0x0C400201, 0x04000443):
                    break
                sx, sy = stick_toward(sj, tx, tz)
                step(GamePad(0, sx, sy))

        # Run/drop until we reach y <= -150 near (-1755, -204, -2621)
        for _ in range(60):
            if sj.pos[1] < -150 and math.hypot(sj.pos[0] + 1755, sj.pos[2] + 2621) < 280:
                break
            sx, sy = stick_toward(sj, -1755.0, -2621.0)
            step(GamePad(0, sx, sy))

        # Now walk to (-1414, -204, -2761) to lure Boo30 out to (-1460, -100, -2360), then hop onto (-1668, 0, -2120) ledge!
        for _ in range(40):
            if math.hypot(sj.pos[0] + 1414, sj.pos[2] + 2761) < 120:
                break
            sx, sy = stick_toward(sj, -1414.0, -2761.0)
            step(GamePad(0, sx, sy))

        # Wait/jump onto (-1668, 0, -2120) via (-1380, -101, -2550) step!
        for f in range(45):
            if sj.pos[1] >= -10 and math.hypot(sj.pos[0] + 1668, sj.pos[2] + 2120) < 220:
                break
            # Hop up step at (-1380, -101, -2550) then jump up to (-1668, 0, -2120)
            if sj.pos[1] < -130:
                sx, sy = stick_toward(sj, -1380.0, -2550.0)
                btn = A if (f % 10 == 0) else 0
            else:
                sx, sy = stick_toward(sj, -1668.0, -2120.0)
                btn = A if (sj.action in (0x04000440, 0x0C400201, 0x04000443, 0x00000479) and f % 6 == 0) else 0
            step(GamePad(btn, sx, sy))

        # Extra dust on flat y=0 ledge BEFORE diving into Boo30!
        if pre_hit_slides > 0:
            # Dive away from Boo30 and slide `pre_hit_slides` frames, then rollout!
            bp, _ = read_obj(sj, 30)
            ax, az = sj.pos[0] - (bp[0] - sj.pos[0]), sj.pos[2] - (bp[2] - sj.pos[2])
            for _ in range(3):
                sx, sy = stick_toward(sj, ax, az); step(GamePad(0, sx, sy))
            sx, sy = stick_toward(sj, ax, az); step(GamePad(B, sx, sy))
            for _ in range(pre_hit_slides):
                sx, sy = stick_toward(sj, ax, az); step(GamePad(0, sx, sy))
            sx, sy = stick_toward(sj, bp[0], bp[2]); step(GamePad(A, sx, sy))
            for _ in range(14):
                if sj.action in (0x04000440, 0x0C400201, 0x04000443): break
                sx, sy = stick_toward(sj, bp[0], bp[2]); step(GamePad(0, sx, sy))

        for _ in range(extra_roll_wait):
            step(GamePad(0, 0, 0))

        # Now hit Boo30 & touch Cage32!
        # Boo30 is invulnerable if facing Mario; ground-pound or dive from behind/above!
        for f in range(90):
            if sj.action == 0x00001535:
                break
            bp, bact = read_obj(sj, 30)
            cp, cact = read_obj(sj, 32)
            tx2, tz2 = (cp[0], cp[2]) if (bact >= 3 or cact >= 1) else (bp[0], bp[2])
            d2 = math.hypot(tx2 - sj.pos[0], tz2 - sj.pos[2])
            sx, sy = stick_toward(sj, tx2, tz2)
            btn = 0
            if bact < 3 and cact == 0:
                if d2 < 240 and sj.action in (0x04000440, 0x0C400201, 0x04000443):
                    btn = A
                elif d2 < 220 and (sj.action & 0x00000800):
                    btn = B  # dive/kick into Boo30!
            else:
                if d2 < 180 and sj.pos[1] < cp[1] - 10 and (f % 8 == 0):
                    btn = A
            step(GamePad(btn, sx, sy))

        if sj.action != 0x00001535:
            return None
        pre_st = smap.get(sj.rng, -1)
        # Wait for L4A2 then replay exact act2_tail!
        for _ in range(120):
            if sj.level == 4 and sj.area == 2:
                break
            step(GamePad(0, 0, 0))
        if sj.level != 4 or sj.area != 2:
            return None
        for p in act2_tail:
            if sj.level == 4 and sj.area == 1:
                break
            step(p)
        if sj.level != 4 or sj.area != 1:
            return None
        end_rng = sj.rng
        end_st = smap.get(end_rng, -1)
        return (241 + len(pads), pre_st, end_st, end_rng, pads)

    # Sweep dive-slide leg lengths!
    hits = []
    tested = 0
    for s1 in (12, 18, 24, 30, 36):
        for s2 in (0, 12, 18, 24, 30):
            for s3 in (0, 10, 16, 22):
                legs = [(4, s1)]
                if s2: legs.append((3, s2))
                if s3: legs.append((3, s3))
                tested += 1
                res = run_dive_to_boo(legs)
                if res:
                    n_c, pre_st, end_st, end_rng, pads = res
                    ef = n_c - len(base_court)
                    diff = end_st - smap[0xF534]
                    hits.append((abs(diff), ef, n_c, pre_st, end_st, end_rng, legs, pads))
                    if len(hits) <= 12 or abs(diff) <= 32 or end_rng == 0xF534:
                        print(f"  OK legs={legs} n={n_c} (ef={ef:+3d}f) pre_st={pre_st} end_st={end_st} (diff={diff:+4d}) rng=0x{end_rng:04x}", flush=True)
    print(f"Sweep done: {len(hits)}/{tested} reached L4A1 ({time.time()-t0:.1f}s)", flush=True)

    # For top hits close to 0xf534 (or with diff <= 0), fine-tune pre_hit_slides to nail EXACT 0xf534!
    hits.sort(key=lambda x: (x[0], x[1]))
    best_f534 = None
    for _, ef, n_c, pre_st, end_st, end_rng, legs, pads in hits[:15]:
        if end_rng == 0xF534:
            if best_f534 is None or n_c < best_f534[0]:
                best_f534 = (n_c, pads, legs, 0)
            continue
        diff = smap[0xF534] - end_st
        if 4 <= diff <= 160:
            approx_s = max(1, diff // 4 - 4)
            for ps in range(max(1, approx_s - 6), approx_s + 10):
                res = run_dive_to_boo(legs, pre_hit_slides=ps)
                if res and res[3] == 0xF534:
                    n2 = res[0]
                    print(f"  >>> EXACT 0xf534 HIT!! legs={legs} ps={ps} n_court={n2} (ef={n2-len(base_court):+d}f vs base, {n2-482:+d}f vs US)!!", flush=True)
                    if best_f534 is None or n2 < best_f534[0]:
                        best_f534 = (n2, res[4], legs, ps)
                    break

    if best_f534:
        n2, pads2, legs, ps = best_f534
        court_pads = base_court[:241] + pads2
        full = p26 + court_pads + bbh_1405
        # Verify full from snap_26!
        C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
        for p in court_pads + bbh_1405: gj.step_game(p)
        d_ver = math.dist(sj.pos, ref_pos)
        v27_1405 = len(court_pads) + len(bbh_1405)
        out_p = os.path.join(OUT_DIR, f"seed_v2_f534_c{sj.coins}_ef{v27_1405-1887:+d}.m64")
        C.save_m64(out_p, hdr_jp, full)
        print(f"\n=== JACKPOT SAVED: {out_p} ===")
        print(f"  coins={sj.coins}/68 len={len(full)} v27_to_1405={v27_1405}f (vs US 1887f: {v27_1405-1887:+d}f) d={d_ver:.2f}u", flush=True)
    else:
        # Also test all hits' distinct end_rngs on bbh_1405 just in case we hit another 63c or 68c!
        print("Checking top hits on bbh_1405...", flush=True)
        for _, ef, n_c, pre_st, end_st, end_rng, legs, pads in hits[:20]:
            court_pads = base_court[:241] + pads
            C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
            for p in court_pads + bbh_1405: gj.step_game(p)
            d_ver = math.dist(sj.pos, ref_pos)
            if sj.coins >= 58 and d_ver < 10.0:
                print(f"  ALT HIT: c={sj.coins}/68 ef={n_c-482:+d}f rng=0x{end_rng:04x} d={d_ver:.2f}u legs={legs}", flush=True)


if __name__ == "__main__":
    main()
