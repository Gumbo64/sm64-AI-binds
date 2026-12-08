#!/usr/bin/env python3
"""1T (nice -n 10) Pre-Boo30-Wakeup Dive-Slide Dialer -> EXACT L4A1 rng=0xf534 (63/68c!) at ef <= +45f!
Key discovery:
  - At base_court k=292 (pos=(-1060.9, 0.0, -1723.7)), Boo30 is STILL ASLEEP (oAction=0)!
  - Therefore, ANY trajectory from k=241 to near (-1061, 0, -1724) that keeps Boo30 asleep and hands
    over to LockstepSession(u_292 .. 35167) wakes Boo30 identically, kills Boo30, catches Cage32 midair,
    and enters L4A1 cleanly (+120 RNG steps)!
  - Target L4A1 rng = 0xf534 (step=412 from k=241 -> need step ~ 292 arriving at (-1061, 0, -1724)!).
  - By dive-sliding / move-punching along the 1,880u run from (0,0,-172) to (-1061,0,-1724), we generate
    +288 RNG steps WHILE MOVING (replacing 51f of aerial jumps -> net cost only ~+25..+45f vs US!).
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
A, B, Z = 0x8000, 0x4000, 0x2000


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
    u_at_292 = None
    snap_us_292 = None
    while sess.u_idx < 35167:
        if len(all_pads) == 292:
            u_at_292 = sess.u_idx
            snap_us_292 = C.dump_mutable(us_gen, g_us)
            pos_292 = tuple(sess.sj.pos)
        sess.step_once()
    base_court = list(all_pads)
    act2_tail = base_court[442:]
    ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = sess.su.rng
    while sess.u_idx < 36572: sess.step_once()
    ref_pos = tuple(sess.sj.pos)
    bbh_1405 = all_pads[len(base_court):]
    print(f"u_at_292={u_at_292} pos_292=({pos_292[0]:.1f},{pos_292[1]:.1f},{pos_292[2]:.1f})", flush=True)

    # Also pre-snapshot US at u_at_241 (for pure k=241 dust + lockstep baseline!) and u_at_292-12..u_at_292+4
    g_us = us_gen.create_game()
    for i in range(34920): g_us.step_game(us_all[i])
    us_snaps = {}
    for u in range(34920, 34985):
        us_snaps[u] = C.dump_mutable(us_gen, g_us)
        g_us.step_game(us_all[u])

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    gu = us_gen.create_game()
    C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
    for k in range(241): gj.step_game(base_court[k])
    snap_241 = C.dump_mutable(jp_gen, gj)
    smap = build_step_map(sj.rng, 3000)
    tgt_st = smap[0xF534]  # 412
    print(f"k=241 st=0, base_L4=0xcca4 st={smap[0xCCA4]}, target=0xf534 st={tgt_st}", flush=True)

    # TEST 1: Sanity check — do 1..3 move-punches at k=241 (staying at (-150,-350)), then LockstepSession(u_241..35167)!
    # Wait: u_at_241 = 34926 (approx). Let's find exact u_at_241:
    u_241 = u_at_292 - (292 - 241)
    print(f"Testing k=241 in-place move-punches -> LockstepSession(u={u_241}..35167)...", flush=True)
    for n_mp in (1, 2, 3):
        C.restore_mutable(jp_gen, gj, snap_241); sj.refresh_base()
        mod = []
        for _ in range(n_mp):
            for f in range(3):
                sx, sy = stick_toward(sj, -1061.0, -1724.0)
                p = GamePad(0, sx, sy); gj.step_game(p); mod.append(p)
            sx, sy = stick_toward(sj, -1061.0, -1724.0)
            p = GamePad(B, sx, sy); gj.step_game(p); mod.append(p)
            for f in range(16):
                sx, sy = stick_toward(sj, -1061.0, -1724.0)
                p = GamePad(0, sx, sy); gj.step_game(p); mod.append(p)
        st_pre = smap.get(sj.rng, -1)
        C.restore_mutable(us_gen, gu, us_snaps[u_241])
        ls_out = []
        s = C.LockstepSession(gu, u_241, gj, us_all, jp_pads_out=ls_out, prev_jp_btn=mod[-1].button, jp_gen=jp_gen)
        while s.u_idx < 35167 and len(ls_out) < 320:
            s.step_once()
        n_c = 241 + len(mod) + len(ls_out)
        print(f"  n_mp={n_mp}: pre_st={st_pre:3d} pos_pre=({sj.pos[0]:.0f},{sj.pos[2]:.0f}) -> L{sj.level}A{sj.area} n_court={n_c} (vsUS={n_c-482:+3d}f) end_st={smap.get(sj.rng,-1)} rng=0x{sj.rng:04x}", flush=True)

    # TEST 2: EVEN FASTER! Start from k=241 -> do n_mp move-punches (walking toward (-1061,-1724)),
    # PLUS fast dive-slides along (0,-172) -> (-1061,-1724), then hand over to LockstepSession(u_hand..35167)!
    # Note: at k=292 (pos=(-1061,0,-1724)), Boo30 is STILL ASLEEP!
    # Also test: start from k=292, slide s292 in [0..14] (Wait: at s292=14, pos=(-1300,-2000), Boo30 wakes up!).
    # So instead, do dust at k=241..292 BEFORE pos=(-1061,-1724)!
    print("\nTesting hybrid: walk+mp + Z+B slide-kick-slides + dive-slides toward (-1061,-1724) -> Lockstep(u_hand..35167)...", flush=True)
    best = None
    seen_rngs = {}

    def run_and_check(mod_pads, u_hand, tag):
        nonlocal best
        C.restore_mutable(us_gen, gu, us_snaps[u_hand])
        ls_out = []
        s = C.LockstepSession(gu, u_hand, gj, us_all, jp_pads_out=ls_out,
                              prev_jp_btn=mod_pads[-1].button if mod_pads else 0, jp_gen=jp_gen)
        while s.u_idx < 35167 and len(ls_out) < 310:
            s.step_once()
        if sj.level != 4 or sj.area != 1:
            return None
        n_c = 241 + len(mod_pads) + len(ls_out)
        r_l4 = sj.rng
        st_l4 = smap.get(r_l4, -1)
        if r_l4 not in seen_rngs:
            for p in bbh_1405: gj.step_game(p)
            d = math.dist(sj.pos, ref_pos)
            c = sj.coins if (sj.level == 4 and sj.area == 1 and d < 10.0) else 0
            seen_rngs[r_l4] = (c, d)
            if c >= 58 or abs(st_l4 - tgt_st) <= 20:
                print(f"  HIT {tag:24s} n={n_c} (vsUS={n_c-482:+3d}f) st={st_l4:3d} (diff={st_l4-tgt_st:+4d}) rng=0x{r_l4:04x} c={c}/68 d={d:.2f}u", flush=True)
        else:
            c, d = seen_rngs[r_l4]
        if c >= 63:
            cand = (-c, n_c, base_court[:241] + mod_pads + ls_out, r_l4, tag)
            if best is None or cand[:2] < best[:2]:
                best = cand
                print(f"  *** NEW BEST 63c+!! c={c}/68 vsUS={n_c-482:+3d}f rng=0x{r_l4:04x} {tag} ***", flush=True)
        return (n_c, st_l4, r_l4, c)

    # Sweep: run `w1` frames toward (-1061,-1724) -> `n_mp` move-punches (each ~19f, +76 steps) ->
    # optional Z+A long-jump -> B dive -> slide `s_dive` frames -> rollout -> LockstepSession(u_hand..35167)!
    for n_mp in (0, 1, 2, 3, 4):
        for w_pre in (2, 5, 8, 12, 16, 20):
            for do_lj_dive in (0, 10, 16, 22):
                C.restore_mutable(jp_gen, gj, snap_241); sj.refresh_base()
                mod = []
                # Walk w_pre frames
                for _ in range(w_pre):
                    sx, sy = stick_toward(sj, -1061.0, -1724.0)
                    p = GamePad(0, sx, sy); gj.step_game(p); mod.append(p)
                # n_mp move punches
                for _ in range(n_mp):
                    sx, sy = stick_toward(sj, -1061.0, -1724.0)
                    p = GamePad(B, sx, sy); gj.step_game(p); mod.append(p)
                    for _ in range(18):
                        sx, sy = stick_toward(sj, -1061.0, -1724.0)
                        p = GamePad(0, sx, sy); gj.step_game(p); mod.append(p)
                # Optional long-jump + dive-slide!
                if do_lj_dive > 0:
                    sx, sy = stick_toward(sj, -1061.0, -1724.0)
                    p = GamePad(Z, sx, sy); gj.step_game(p); mod.append(p)
                    p = GamePad(Z | A, sx, sy); gj.step_game(p); mod.append(p)
                    # Wait to land from LJ (~24f), then B dive -> slide do_lj_dive frames!
                    for _ in range(28):
                        if sj.action in (0x04000440, 0x04000470, 0x04000472, 0x04000473):
                            break
                        sx, sy = stick_toward(sj, -1061.0, -1724.0)
                        p = GamePad(0, sx, sy); gj.step_game(p); mod.append(p)
                    sx, sy = stick_toward(sj, -1061.0, -1724.0)
                    p = GamePad(B, sx, sy); gj.step_game(p); mod.append(p)
                    for _ in range(do_lj_dive + 10):
                        if sj.action == 0x00880456:
                            # slide do_lj_dive frames
                            for _ in range(do_lj_dive):
                                p = GamePad(0, 0, 0); gj.step_game(p); mod.append(p)
                            sx, sy = stick_toward(sj, -1061.0, -1724.0)
                            p = GamePad(A, sx, sy); gj.step_game(p); mod.append(p)
                            break
                        sx, sy = stick_toward(sj, -1061.0, -1724.0)
                        p = GamePad(0, sx, sy); gj.step_game(p); mod.append(p)

                # Pick closest US frame in [u_241 .. u_at_292] by pos!
                # Quick heuristic: u_hand based on progress along z from -172 to -1724!
                frac = max(0.0, min(1.0, (-sj.pos[2] - 172.0) / (1724.0 - 172.0)))
                u_est = int(round(u_241 + frac * (u_at_292 - u_241)))
                snap_post = C.dump_mutable(jp_gen, gj)
                for du in (0, -4, 4):
                    uh = max(34920, min(34980, u_est + du))
                    C.restore_mutable(jp_gen, gj, snap_post); sj.refresh_base()
                    r = run_and_check(mod, uh, f"mp{n_mp}_w{w_pre}_ld{do_lj_dive}_u{uh}")
                    if r is not None:
                        break
        if best and -best[0] >= 63 and best[1] - 482 <= 45:
            break

    print(f"\nDone ({time.time()-t0:.1f}s): distinct_rngs={len(seen_rngs)}, max_c={max((v[0] for v in seen_rngs.values()), default=0)}", flush=True)
    if best:
        neg_c, n_c, court_pads, r_l4, tag = best
        c_f = -neg_c
        full = p26 + court_pads + bbh_1405
        v27_1405 = len(court_pads) + len(bbh_1405)
        out_p = os.path.join(OUT_DIR, f"seed_v2_preboo_c{c_f}_ef{v27_1405-1887:+d}_r{r_l4:04x}.m64")
        C.save_m64(out_p, hdr_jp, full)
        print(f"\n=== JACKPOT SAVED: {out_p} ===")
        print(f"  coins={c_f}/68 len={len(full)} v27_to_1405={v27_1405}f (vs US 1887f: {v27_1405-1887:+d}f) rng=0x{r_l4:04x} tag={tag}", flush=True)


if __name__ == "__main__":
    main()
