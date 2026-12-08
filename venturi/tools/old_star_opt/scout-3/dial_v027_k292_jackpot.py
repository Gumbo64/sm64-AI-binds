#!/usr/bin/env python3
"""1T (nice -n 10) k=292 Dive-Slide + Lockstep Handover Jackpot Dialer for V027!
At k=292 in L26A1, Mario is ALREADY in ACT_DIVE_SLIDE (0x00880456) at 48 u/f (+4 RNG/f)!
Just letting Mario slide at k=292 + optional small slide at k=267 / post-292 -> LockstepSession(u_hand..35167)
already reached st=348 at ONLY +12f vs US 7310M! Target 0xf534 is st=412 -> 63/68c at d=0.00u!
We sweep (s267, s292, post_dive, u_hand) and test EVERY distinct L4A1 RNG on bbh_1405 (and hunt exact 0xf534!).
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


def build_step_map(r0: int, n: int = 3000) -> dict[int, int]:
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


def main():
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
    base_court = list(all_pads)
    act2_tail = base_court[442:]
    ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = sess.su.rng
    while sess.u_idx < 36572: sess.step_once()
    ref_pos = tuple(sess.sj.pos)
    bbh_1405 = all_pads[len(base_court):]

    # Pre-snapshot US frames 34965..35005
    g_us = us_gen.create_game()
    for i in range(34965): g_us.step_game(us_all[i])
    us_snaps = {}
    for u in range(34965, 35010):
        us_snaps[u] = C.dump_mutable(us_gen, g_us)
        g_us.step_game(us_all[u])

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    gu = us_gen.create_game()
    C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
    for k in range(241): gj.step_game(base_court[k])
    smap = build_step_map(sj.rng, 3000)
    for k in range(241, 292): gj.step_game(base_court[k])
    snap_292 = C.dump_mutable(jp_gen, gj)
    print(f"snap_292 ready: st={smap[sj.rng]} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) target 0xf534 st={smap[0xF534]} ({time.time()-t0:.1f}s)", flush=True)

    # First: cache bbh_1405 coin score for any L4A1 RNG!
    rng_cache = {}
    def eval_l4_rng(court_pads):
        C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
        for p in court_pads: gj.step_game(p)
        if sj.level != 4 or sj.area != 1:
            return (0, 9999.0, 0)
        r_l4 = sj.rng
        for p in bbh_1405: gj.step_game(p)
        d = math.dist(sj.pos, ref_pos)
        return (sj.coins if (sj.level == 4 and sj.area == 1 and d < 10.0) else 0, d, r_l4)

    def finish_to_l4(gj, sj, pads):
        """If Mario is in Cage32 (act=0x1535) or L4A2, finish cleanly to L4A1."""
        if sj.level == 4 and sj.area == 1:
            return True
        for _ in range(120):
            if sj.level == 4 and sj.area == 1:
                return True
            if sj.level == 4 and sj.area == 2:
                break
            p = GamePad(0, 0, 0)
            gj.step_game(p); pads.append(p)
        if sj.level == 4 and sj.area == 1:
            return True
        if sj.level != 4 or sj.area != 2:
            return False
        for p in act2_tail:
            if sj.level == 4 and sj.area == 1:
                return True
            gj.step_game(p); pads.append(p)
        return sj.level == 4 and sj.area == 1

    best = None  # (-coins, n_court, court_pads, end_rng, tag)
    seen_rngs = {}
    tested = 0

    # Sweep s292 (slide frames at k=292), rollout (0=no, 1=press A at end), extra_dive (0 or 2nd dive slide!), and u_hand!
    for s292 in range(1, 23):
        for do_roll in (0, 1):
            for dive2 in (0, 8, 12, 16, 20):
                if dive2 > 0 and not do_roll:
                    continue
                for u_hand in (34972, 34976, 34980, 34984, 34988, 34992, 34995):
                    if time.time() - t0 > 40.0 and best and -best[0] >= 63:
                        break
                    C.restore_mutable(jp_gen, gj, snap_292); sj.refresh_base()
                    mod = []
                    for _ in range(s292):
                        p = GamePad(0, 0, 0)
                        gj.step_game(p); mod.append(p)
                    if do_roll:
                        sx, sy = stick_toward(sj, -1755.0, -2621.0)
                        p = GamePad(A, sx, sy)
                        gj.step_game(p); mod.append(p)
                        if dive2 > 0:
                            # Wait for rollout to finish onto ground (~11f), then B dive -> slide dive2 frames!
                            for _ in range(15):
                                if sj.action in (0x04000440, 0x0C400201, 0x04000443):
                                    break
                                sx, sy = stick_toward(sj, -1755.0, -2621.0)
                                p = GamePad(0, sx, sy)
                                gj.step_game(p); mod.append(p)
                            sx, sy = stick_toward(sj, -1755.0, -2621.0)
                            p = GamePad(B, sx, sy)
                            gj.step_game(p); mod.append(p)
                            for _ in range(dive2):
                                p = GamePad(0, 0, 0)
                                gj.step_game(p); mod.append(p)
                            sx, sy = stick_toward(sj, -1755.0, -2621.0)
                            p = GamePad(A, sx, sy)
                            gj.step_game(p); mod.append(p)

                    C.restore_mutable(us_gen, gu, us_snaps[u_hand])
                    ls_out = []
                    s = C.LockstepSession(gu, u_hand, gj, us_all, jp_pads_out=ls_out,
                                          prev_jp_btn=mod[-1].button if mod else 0, jp_gen=jp_gen)
                    while s.u_idx < 35167 and len(ls_out) < 250:
                        s.step_once()
                    if not finish_to_l4(gj, sj, ls_out):
                        continue
                    tested += 1
                    n_c = 292 + len(mod) + len(ls_out)
                    ef = n_c - 482
                    r_l4 = sj.rng
                    st_l4 = smap.get(r_l4, -1)
                    if r_l4 not in seen_rngs:
                        # Evaluate on bbh_1405!
                        for p in bbh_1405: gj.step_game(p)
                        d = math.dist(sj.pos, ref_pos)
                        c = sj.coins if (sj.level == 4 and sj.area == 1 and d < 10.0) else 0
                        seen_rngs[r_l4] = (c, d)
                        if c >= 58 or r_l4 == 0xF534:
                            print(f"  >>> HIT c={c:2d}/68!! s292={s292:2d} roll={do_roll} d2={dive2:2d} u={u_hand} n_court={n_c} (vsUS={ef:+3d}f) rng=0x{r_l4:04x} (st={st_l4}) d={d:.2f}u ({time.time()-t0:.1f}s)", flush=True)
                    else:
                        c, d = seen_rngs[r_l4]
                    if c >= 58:
                        cand = (-c, n_c, base_court[:292] + mod + ls_out, r_l4, f"s292={s292}_r{do_roll}_d2={dive2}_u{u_hand}")
                        if best is None or cand[:2] < best[:2]:
                            best = cand
                            if c >= 63:
                                print(f"  *** NEW BEST c={c}/68 vsUS={ef:+3d}f rng=0x{r_l4:04x} tag={cand[4]} ***", flush=True)

    print(f"\nDone ({time.time()-t0:.1f}s): tested={tested}, distinct_L4_rngs={len(seen_rngs)}, max_c={max((v[0] for v in seen_rngs.values()), default=0)}", flush=True)
    # Print top 10 RNGs by coins
    top = sorted(seen_rngs.items(), key=lambda kv: -kv[1][0])[:10]
    for r, (c, d) in top:
        print(f"  rng=0x{r:04x} (st={smap.get(r,-1):4d}): c={c}/68 d={d:.2f}u", flush=True)

    if best:
        neg_c, n_c, court_pads, r_l4, tag = best
        c_f = -neg_c
        full = p26 + court_pads + bbh_1405
        # Independent verify from snap_26!
        c_ver, d_ver, r_ver = eval_l4_rng(court_pads)
        v27_1405 = len(court_pads) + len(bbh_1405)
        out_p = os.path.join(OUT_DIR, f"seed_v2_k292_c{c_ver}_ef{v27_1405-1887:+d}_r{r_ver:04x}.m64")
        C.save_m64(out_p, hdr_jp, full)
        print(f"\n=== JACKPOT SAVED: {out_p} ===")
        print(f"  coins={c_ver}/68 len={len(full)} v27_to_1405={v27_1405}f (vs US 1887f: {v27_1405-1887:+d}f) rng=0x{r_ver:04x} d={d_ver:.2f}u tag={tag}", flush=True)


if __name__ == "__main__":
    main()
