#!/usr/bin/env python3
"""Solve V014 WF:100c+S4 to -2f..+10f vs US 7310M via EXACT 0f-cost dust-suppression RNG dialing!
On k=72 (304f hub = +8f vs US, ALREADY past slot 84 pushing wall at 0.00u!):
1. Find all trajectory-safe dust-suppression frames in rel=160..826 (sc0.5/sc0.75/sc0.65 -> rc==8 at rel=1140, rng827 shifted!).
2. Find the exact RNG step delta of each safe frame!
3. Combine m1 safe frames in rel=160..826 so P2 auto-collects at rel=1130 (or BOTH auto-collect -> c=100!).
4. If c=95, find safe dust-suppression frames in rel=828..903 (and/or steer 10f for BC#1 if near path!) -> c=100 at rel=1130!
5. Splice US rel=1347..1538 after JP's -10f faster 100c star dance -> Frame-0 verified 17* L6A1!
"""
import ctypes
import math
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def rng_advance(seed, k):
    s = seed & 0xFFFF
    for _ in range(k):
        if s == 0x560A:
            s = 0
        s0 = ((s & 0xFF) << 8) ^ s
        s = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = (((s0 & 0xFF) << 1) ^ s) & 0xFFFF
        s1 = (s0 >> 1) ^ 0xFF80
        if (s0 & 1) == 0:
            s = 0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
        else:
            s = s1 ^ 0x8180
        s &= 0xFFFF
    return s


def build_rng_index():
    """Map every RNG state in the 65114 cycle to its index 0..65113."""
    idx = {}
    s = 0
    for i in range(65114):
        idx[s] = i
        s = rng_advance(s, 1)
    return idx


def main():
    t0 = time.time()
    ridx = build_rng_index()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed1075 = jc.load_m64(os.path.join(WORK, "seed_v014_rel1075.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_entry = 18160 + 296
    jp_entry = len(v13) + 304  # 18800 (304f = +8f hub)
    base_course = list(seed1075[jp_entry:]) + [us_pads[us_entry + r] for r in range(1075, 1600)]

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for i in range(jp_entry):
        g.step_game(seed1075[i])
    snap_rel0 = jc.dump_mutable(jp_gen, g)

    # Record baseline pos/act/rng and snapshots every 10f for rel=160..904
    snaps = {}
    acts = []
    base_rng827 = None
    base_rng904 = None
    base_pos827 = None
    base_pos1140 = None
    path_pts = []
    for r in range(1145):
        if 160 <= r <= 905 and r % 10 == 0:
            snaps[r] = jc.dump_mutable(jp_gen, g)
        acts.append(s.action)
        if r == 827:
            base_rng827 = s.rng
            base_pos827 = s.pos
        if r == 904:
            base_rng904 = s.rng
        g.step_game(base_course[r])
        if 1075 <= r <= 1130:
            path_pts.append((s.pos[0], s.pos[2]))
        if r == 1140:
            base_pos1140 = s.pos

    print(f"Base: rng827=0x{base_rng827:04x} (idx={ridx[base_rng827]}), rng904=0x{base_rng904:04x} (idx={ridx[base_rng904]}), pos1140={tuple(round(v,1) for v in base_pos1140)}", flush=True)

    # 1) Find ALL walking/sliding frames in rel=160..825 where sc0.5/sc0.65/sc0.75/sc0.35 shifts rng827 while keeping dm827 < 2.0u!
    safe_s1 = []  # (r0, sc, pad_mod, dk, dm827)
    for r0 in range(160, 826):
        if acts[r0] not in (0x04000440, 0x04000443, 0x04000471, 0x04000470, 0x04000472, 0x04808459, 0x00880456, 0x04000445):
            continue
        p0 = base_course[r0]
        if p0.stick_x == 0 and p0.stick_y == 0:
            continue
        g0 = (r0 // 10) * 10
        jc.restore_mutable(jp_gen, g, snaps[g0])
        for r in range(g0, r0):
            g.step_game(base_course[r])
        sn_r0 = jc.dump_mutable(jp_gen, g)
        for sc in (0.5, 0.75, 0.35, 0.88):
            pm = GamePad(p0.button, int(p0.stick_x * sc), int(p0.stick_y * sc))
            if pm.stick_x == p0.stick_x and pm.stick_y == p0.stick_y:
                continue
            jc.restore_mutable(jp_gen, g, sn_r0)
            g.step_game(pm)
            for r in range(r0 + 1, 827):
                g.step_game(base_course[r])
            dm = math.dist(s.pos, base_pos827)
            if dm < 3.0 and s.rng != base_rng827:
                dk = (ridx[s.rng] - ridx[base_rng827]) % 65114
                if dk > 32557:
                    dk -= 65114
                safe_s1.append((r0, sc, pm, dk, round(dm, 3)))
                break  # 1 clean tweak per frame!
    print(f"Found {len(safe_s1)} trajectory-safe (dm827 < 3u) dust-dial frames in rel=160..825 ({time.time()-t0:.1f}s)!", flush=True)
    for item in safe_s1[:25]:
        print(f"  r={item[0]} sc={item[1]} dk={item[3]:+d} dm={item[4]}", flush=True)
    if len(safe_s1) > 25:
        print(f"  ... ({len(safe_s1)-25} more)", flush=True)

    # Check distribution of dk values!
    from collections import Counter
    print("  dk distribution:", Counter(x[3] for x in safe_s1).most_common(10), flush=True)

    # 2) Also check rel=828..903 for Stage 2 dust-dial frames!
    safe_s2 = []
    for r0 in range(828, 903):
        p0 = base_course[r0]
        if p0.stick_x == 0 and p0.stick_y == 0:
            continue
        g0 = (r0 // 10) * 10
        jc.restore_mutable(jp_gen, g, snaps[g0])
        for r in range(g0, r0):
            g.step_game(base_course[r])
        sn_r0 = jc.dump_mutable(jp_gen, g)
        for sc in (0.5, 0.75, 0.35, 0.88):
            pm = GamePad(p0.button, int(p0.stick_x * sc), int(p0.stick_y * sc))
            if pm.stick_x == p0.stick_x and pm.stick_y == p0.stick_y:
                continue
            jc.restore_mutable(jp_gen, g, sn_r0)
            g.step_game(pm)
            for r in range(r0 + 1, 904):
                g.step_game(base_course[r])
            if s.rng != base_rng904:
                dk = (ridx[s.rng] - ridx[base_rng904]) % 65114
                if dk > 32557:
                    dk -= 65114
                # Verify rc==8 at rel=1140!
                for r in range(904, 1140):
                    g.step_game(base_course[r])
                if s.level == 24 and s.red_coins == 8:
                    safe_s2.append((r0, sc, pm, dk, s.coins))
                    break
    print(f"Found {len(safe_s2)} trajectory-safe (rc==8) dust-dial frames in rel=828..903 ({time.time()-t0:.1f}s)!", flush=True)
    for item in safe_s2[:15]:
        print(f"  s2 r={item[0]} sc={item[1]} dk={item[3]:+d} c1140={item[4]}", flush=True)

    # 3) Fast scan of dk = -4*m (m=-40..+120) at rel=827 (only 313f per test = ~2s!) to find BEST reachable m1!
    jc.restore_mutable(jp_gen, g, snaps[820])
    for r in range(820, 827):
        g.step_game(base_course[r])
    snap_827 = jc.dump_mutable(jp_gen, g)
    rng_addr = jc.JP["gRandomSeed16"]
    print("\n3) Scanning dk = 4*m (m=-100..+60) at rel=827...", flush=True)
    best_c100 = []
    best_c95 = []
    for m in range(-100, 61):
        dk = 4 * m
        jc.restore_mutable(jp_gen, g, snap_827)
        nr = rng_advance(base_rng827, dk % 65114)
        ctypes.c_uint16.from_address(s.base + rng_addr).value = nr
        for r in range(827, 1140):
            g.step_game(base_course[r])
        if s.coins >= 100 and s.red_coins == 8:
            best_c100.append((abs(m), m, dk, hex(nr)))
            print(f"  *** C100 JACKPOT!! m={m} (dk={dk:+d}) rng827=0x{nr:04x} ***", flush=True)
        elif s.coins >= 95 and s.red_coins == 8:
            bcs = [(o["slot"], round(o["pos"][0]), round(o["pos"][1]), round(o["pos"][2]))
                   for o in jc.scan_jp_objects(s) if o["bhv"] == 0x7f5380]
            if bcs and bcs[0][2] > 2450:
                dp = min(math.hypot(bcs[0][1] - px, bcs[0][3] - pz) for px, pz in path_pts)
                best_c95.append((dp, m, dk, hex(nr), bcs[0]))
    best_c95.sort()
    print(f"Done in {time.time()-t0:.1f}s! c100={len(best_c100)}, c95_up={len(best_c95)}", flush=True)
    for row in best_c95[:12]:
        print("  c95_up:", row, flush=True)


if __name__ == "__main__":
    main()
