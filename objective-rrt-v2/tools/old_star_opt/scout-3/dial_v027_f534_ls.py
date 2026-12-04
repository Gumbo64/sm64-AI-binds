#!/usr/bin/env python3
"""1T (nice -n 10) L26A1 Dive-Slide + Lockstep Handover Dialer -> EXACT L4A1 rng=0xf534 (63/68c!) at ef <= +30f!
Strategy:
  1. Start from fast_30star_v026_v2.m64 (35,836f) + base_court[:241] (pos=(0,0,-172), rng=0x7bcd, step=0).
  2. Replace base_court[241:315] (74f aerial long-jumps, +4 RNG steps) with fast jump-dive-slide legs
     toward (-1755, -204, -2621) (~85-100f, +288 RNG steps -> step ~ 292!).
  3. Hand over at (-1755, -204, -2621) to LockstepSession(u_315 .. 35167) which automatically lures/kills
     Boo30, catches Cage32 midair (+120 RNG steps), and selects Act 2 -> L4A1 with EXACT rng=0xf534!
  4. Verify full replay from snap_26 through bbh_1405 -> 63/68c at d=0.00u, ZERO RAM edits!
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
    u_at_k = {}
    while sess.u_idx < 35167:
        k_cur = len(all_pads)
        if k_cur in (241, 300, 310, 315, 320):
            u_at_k[k_cur] = (sess.u_idx, C.dump_mutable(us_gen, g_us), tuple(sess.sj.pos))
        sess.step_once()
    base_court = list(all_pads)
    ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = sess.su.rng
    while sess.u_idx < 36572: sess.step_once()
    ref_pos = tuple(sess.sj.pos)
    bbh_1405 = all_pads[len(base_court):]

    u_hand, snap_us_hand, pos_hand = u_at_k[315]
    print(f"Handover k=315: u={u_hand} pos=({pos_hand[0]:.1f},{pos_hand[1]:.1f},{pos_hand[2]:.1f})", flush=True)

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    gu = us_gen.create_game()
    C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
    for k in range(241): gj.step_game(base_court[k])
    snap_241 = C.dump_mutable(jp_gen, gj)
    smap = build_step_map(sj.rng, 3000)
    tgt_st = smap[0xF534]  # 412
    print(f"k=241 rng=0x{sj.rng:04x}, base_L4=0xcca4 (st={smap[0xCCA4]}), target=0xf534 (st={tgt_st})", flush=True)

    def try_dive_handover(legs: list[tuple[int, int]], extra_walk: int = 0, run_to_hand: bool = True):
        """Dive-slide across upper courtyard from k=241 -> near pos_hand, then LockstepSession(u_hand..35167)."""
        C.restore_mutable(jp_gen, gj, snap_241); sj.refresh_base()
        pads = []
        def step(p: GamePad):
            gj.step_game(p); pads.append(p)

        tx, tz = pos_hand[0], pos_hand[2]
        # Walk a few frames first if requested (generates +4 RNG/f while accelerating!)
        for _ in range(extra_walk):
            sx, sy = stick_toward(sj, tx, tz)
            step(GamePad(0, sx, sy))

        for mode, dur in legs:
            if mode == "jdive":  # jump -> dive next frame -> slide `dur` frames -> rollout!
                sx, sy = stick_toward(sj, tx, tz)
                step(GamePad(A, sx, sy))
                sx, sy = stick_toward(sj, tx, tz)
                step(GamePad(B, sx, sy))
                # Wait to land into dive slide (usually 9-11f) + slide `dur` frames
                slid = 0
                for _ in range(dur + 18):
                    sx, sy = stick_toward(sj, tx, tz)
                    if sj.action == 0x00880456:  # ACT_DIVE_SLIDE
                        slid += 1
                        if slid >= dur:
                            step(GamePad(A, sx, sy))  # rollout
                            break
                    step(GamePad(0, sx, sy))
                # Finish rollout onto ground
                for _ in range(16):
                    if sj.action in (0x04000440, 0x0C400201, 0x04000443):
                        break
                    sx, sy = stick_toward(sj, tx, tz)
                    step(GamePad(0, sx, sy))
            elif mode == "run":
                for _ in range(dur):
                    sx, sy = stick_toward(sj, tx, tz)
                    step(GamePad(0, sx, sy))
            elif mode == "mp":  # move punch (19f, +76 RNG steps!)
                sx, sy = stick_toward(sj, tx, tz)
                step(GamePad(B, sx, sy))
                for _ in range(dur):
                    sx, sy = stick_toward(sj, tx, tz)
                    step(GamePad(0, sx, sy))

        # Finish approaching pos_hand until within 250u (and dropped into y < -150 if close)
        if run_to_hand:
            for _ in range(55):
                d = math.dist(sj.pos, pos_hand)
                if d < 160.0:
                    break
                sx, sy = stick_toward(sj, tx, tz)
                # If far, jump-dive or run; if close, just run!
                step(GamePad(0, sx, sy))

        st_arr = smap.get(sj.rng, -1)
        d_arr = math.dist(sj.pos, pos_hand)
        if d_arr > 450.0:
            return None

        # Hand over to LockstepSession(u_hand .. 35167)!
        C.restore_mutable(us_gen, gu, snap_us_hand)
        ls_out = []
        s = C.LockstepSession(gu, u_hand, gj, us_all, jp_pads_out=ls_out,
                              prev_jp_btn=pads[-1].button if pads else 0, jp_gen=jp_gen)
        while s.u_idx < 35167 and len(ls_out) < 250:
            s.step_once()
        if s.u_idx < 35167 or sj.level != 4 or sj.area != 1:
            return None
        end_rng = sj.rng
        end_st = smap.get(end_rng, -1)
        return (241 + len(pads) + len(ls_out), st_arr, end_st, end_rng, d_arr, pads + ls_out)

    # First test a grid of 2-3 jdive legs + extra_walk!
    hits = []
    tested = 0
    for ew in (2, 6, 10, 14):
        for d1 in (12, 18, 24, 30):
            for d2 in (12, 18, 24, 30):
                for d3 in (0, 10, 16, 22):
                    legs = [("jdive", d1), ("jdive", d2)]
                    if d3: legs.append(("jdive", d3))
                    tested += 1
                    res = try_dive_handover(legs, extra_walk=ew)
                    if res:
                        n_c, st_arr, end_st, end_rng, d_arr, pads = res
                        ef = n_c - 482  # vs US 482f!
                        diff = end_st - tgt_st
                        hits.append((abs(diff), ef, n_c, st_arr, end_st, end_rng, ew, legs, pads))
                        if len(hits) <= 12 or abs(diff) <= 24 or end_rng == 0xF534:
                            print(f"  OK ew={ew:2d} d=({d1},{d2},{d3}) n={n_c} (vsUS={ef:+3d}f) arr_st={st_arr:3d} end_st={end_st:3d} (diff={diff:+4d}) rng=0x{end_rng:04x}", flush=True)
    print(f"Grid done: {len(hits)}/{tested} reached L4A1 ({time.time()-t0:.1f}s)", flush=True)

    # Fine-tune exact 0xf534 around closest hits!
    hits.sort(key=lambda x: (x[0], x[1]))
    best_63 = None
    seen_rng = set()
    for _, ef, n_c, st_arr, end_st, end_rng, ew, legs, pads in hits[:20]:
        # Test fine tweaks on d1/d2/ew to nail EXACT 0xf534!
        if end_rng == 0xF534:
            cand = (n_c, pads, end_rng, f"ew={ew},{legs}")
            if best_63 is None or cand[0] < best_63[0]:
                best_63 = cand
            continue
        diff = tgt_st - end_st
        if abs(diff) <= 48 and best_63 is None:
            d_delta = diff // 4
            for dd1 in range(d_delta - 4, d_delta + 5):
                for dew in (0, 1, -1, 2):
                    if legs[0][1] + dd1 < 4 or ew + dew < 1: continue
                    legs2 = [(legs[0][0], legs[0][1] + dd1)] + legs[1:]
                    r2 = try_dive_handover(legs2, extra_walk=ew + dew)
                    if r2 and r2[3] == 0xF534:
                        print(f"  >>> EXACT 0xf534 HIT!! ew={ew+dew} legs={legs2} n={r2[0]} (vsUS={r2[0]-482:+d}f)!!", flush=True)
                        cand = (r2[0], r2[5], 0xF534, f"ew={ew+dew},{legs2}")
                        if best_63 is None or cand[0] < best_63[0]:
                            best_63 = cand
                        break
                if best_63: break

    # Also test ALL distinct end_rngs from hits on bbh_1405 (maybe we hit a 63c or 68c even faster!!)!
    best_any = None
    for _, ef, n_c, st_arr, end_st, end_rng, ew, legs, pads in sorted(hits, key=lambda x: x[1]):
        if end_rng in seen_rng: continue
        seen_rng.add(end_rng)
        court_pads = base_court[:241] + pads
        C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
        for p in court_pads + bbh_1405: gj.step_game(p)
        d_ver = math.dist(sj.pos, ref_pos)
        if sj.level == 4 and sj.area == 1 and d_ver < 10.0 and sj.coins >= 58:
            print(f"  BBH_1405 HIT: c={sj.coins}/68 n_court={n_c} (vsUS={n_c-482:+d}f) rng=0x{end_rng:04x} d={d_ver:.2f}u", flush=True)
            cand = (-sj.coins, n_c, court_pads, end_rng, f"ew={ew},{legs}")
            if best_any is None or cand[:2] < best_any[:2]:
                best_any = cand

    if best_63:
        n_c, pads, end_rng, tag = best_63
        court_pads = base_court[:241] + pads
        C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
        for p in court_pads + bbh_1405: gj.step_game(p)
        d_ver = math.dist(sj.pos, ref_pos)
        cand = (-sj.coins, n_c, court_pads, end_rng, tag)
        if best_any is None or cand[:2] < best_any[:2]:
            best_any = cand

    if best_any:
        neg_c, n_c, court_pads, end_rng, tag = best_any
        c_f = -neg_c
        full = p26 + court_pads + bbh_1405
        v27_1405 = len(court_pads) + len(bbh_1405)
        out_p = os.path.join(OUT_DIR, f"seed_v2_court_c{c_f}_ef{v27_1405-1887:+d}_r{end_rng:04x}.m64")
        C.save_m64(out_p, hdr_jp, full)
        print(f"\n=== JACKPOT SAVED: {out_p} ===")
        print(f"  coins={c_f}/68 len={len(full)} v27_to_1405={v27_1405}f (vs US 1887f: {v27_1405-1887:+d}f) rng=0x{end_rng:04x} tag={tag} ({time.time()-t0:.1f}s)", flush=True)


if __name__ == "__main__":
    main()
