#!/usr/bin/env python3
"""1T (nice -n 10) Clean bbh_1405 (NO u35426 hack!) 2-Stage Door#1 + Foyer RNG Dialer -> 63/68c or 68/68c at ef <= +35f!"""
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


def stick_toward(sj, tx: float, tz: float, mag: int = 127) -> tuple[int, int]:
    dx = tx - sj.pos[0]; dz = tz - sj.pos[2]
    rel = math.atan2(dx, dz) - C.read_i16(sj.base, C.JP["gLakituState"] + C.LAKITU_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(math.sin(rel) * mag)))), max(-128, min(127, int(round(-math.cos(rel) * mag))))


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, _ = C.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, p26 = C.load_m64(os.path.join(BASE, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    _, us_all = C.load_m64(C.US_M64)

    # Build PURE base_court (487f, +5f vs US) + PURE US-locked bbh_1405 (NO u35426 hack!)
    g_jp = jp_gen.create_game()
    for p in p26: g_jp.step_game(p)
    g_us = us_gen.create_game()
    for i in range(34685): g_us.step_game(us_all[i])
    all_pads = []
    sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=all_pads, prev_jp_btn=p26[-1].button, jp_gen=jp_gen)
    while sess.u_idx < 35167: sess.step_once()
    base_court = list(all_pads)
    snap_l4 = C.dump_mutable(jp_gen, g_jp)
    ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = sess.su.rng
    while sess.u_idx < 36572: sess.step_once()
    ref_end = tuple(sess.sj.pos)
    bbh_1405 = all_pads[len(base_court):]
    assert len(bbh_1405) == 1405

    # Replay REAL (unmodified RNG) base_court + bbh_1405[:110] to get snap_110!
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    C.restore_mutable(jp_gen, gj, snap_l4); sj.refresh_base()
    for p in bbh_1405[:110]: gj.step_game(p)
    snap_110 = C.dump_mutable(jp_gen, gj)
    # Also record exact US snaps at Door#1 exit (rel=167), rel=433, rel=753!
    gu = us_gen.create_game(); su = C.FastState(gu, C.US)
    for i in range(35167): gu.step_game(us_all[i])
    us_snaps = {}
    pos_433 = None
    for rel in range(1406):
        if rel in (167, 433, 753):
            us_snaps[35167 + rel] = C.dump_mutable(us_gen, gu)
        if rel == 433: pos_433 = tuple(su.pos)
        if rel < 1405: gu.step_game(us_all[35167 + rel])
    print(f"Pure bbh_1405 ready ({time.time()-t0:.1f}s)", flush=True)

    # Generate porch moves at rel=110 (max extra <= 26f!)
    moves = []
    for w in range(0, 22):
        moves.append((f"w{w}", [GamePad(0, 0, 0)] * w))
    for zf in (1, 2, 4, 7):
        for w in range(0, 18, 2):
            if zf + w <= 22: moves.append((f"z{zf}_w{w}", [GamePad(Z, 0, 0)] * zf + [GamePad(0, 0, 0)] * w))
    for sx, sy, dn in [(115, 0, "R"), (-115, 0, "L"), (0, -115, "B"), (90, -90, "RB"), (-90, -90, "LB")]:
        for k1 in (2, 4, 6, 8):
            for k2 in (0, 2, 4, 6):
                for w in (0, 2, 5):
                    if k1 + k2 + w <= 22:
                        moves.append((f"{dn}{k1}_{k2}_w{w}", [GamePad(0, sx, sy)] * k1 + [GamePad(0, -sx, -sy)] * k2 + [GamePad(0, 0, 0)] * w))
            for sf in (3, 7, 11):
                if k1 + sf <= 22:
                    moves.append((f"dv{dn}{k1}_{sf}", [GamePad(0, sx, sy)] * k1 + [GamePad(B, sx, sy)] + [GamePad(0, 0, 0)] * sf))

    # NOTE: During Door#1 cutscene (50f), replay bbh_1405[117:167] (keeps EXACT camera C-buttons!!)!
    door1_pads = bbh_1405[117:167]
    seen_d1 = set()
    ok_433 = 0
    s1_19c = []
    best = None
    for tag, mp in moves:
        if len(s1_19c) >= 8 or time.time() - t0 > 24.0:
            break
        C.restore_mutable(jp_gen, gj, snap_110); sj.refresh_base()
        mod = list(mp)
        for p in mod: gj.step_game(p)
        for _ in range(36):
            if sj.action in (0x00001320, 0x00001321): break
            sx, sy = stick_toward(sj, 600.0, 2150.0)
            btn = A if sj.action == 0x00880456 else 0
            p = GamePad(btn, sx, sy); gj.step_game(p); mod.append(p)
        if sj.action != 0x00001321: continue
        # Replay exact Door#1 cutscene pads (preserves C-camera!) until exit!
        for k_d in range(60):
            if sj.action != 0x00001321: break
            p = door1_pads[k_d] if k_d < len(door1_pads) else GamePad(0, 0, 0)
            gj.step_game(p); mod.append(p)
        if sj.action == 0x00001321: continue
        ef_d1 = len(mod) - (167 - 110)
        if ef_d1 > 30: continue
        if sj.rng in seen_d1: continue
        seen_d1.add(sj.rng)

        # VERBATIM REPLAY bbh_1405[167:433] (100x faster than LockstepSession!)
        for p in bbh_1405[167:433]: gj.step_game(p)
        if sj.level != 4 or sj.area != 1 or math.dist(sj.pos, pos_433) > 10.0:
            continue
        ok_433 += 1
        c433 = sj.coins
        if c433 >= 19:
            snap_433 = C.dump_mutable(jp_gen, gj)
            for p in bbh_1405[433:]: gj.step_game(p)
            d1405 = math.dist(sj.pos, ref_end) if (sj.level == 4 and sj.area == 1) else 9999.0
            c1405 = sj.coins if d1405 < 10.0 else 0
            ef_us = ef_d1 + 5
            print(f"  >>> S1 19/19c!! {tag:14s} ef_us={ef_us:+3d}f -> direct1405 c={c1405}/68 d={d1405:.2f}u (ok={ok_433}/{len(seen_d1)}, {time.time()-t0:.1f}s)", flush=True)
            s1_19c.append((-c1405, ef_d1, mod + list(bbh_1405[167:433]), snap_433, tag))
            if c1405 >= 58:
                full_l4 = list(bbh_1405[:110]) + mod + list(bbh_1405[167:])
                cand = (-c1405, ef_us, full_l4, tag)
                if best is None or cand[:2] < best[:2]:
                    best = cand
                    full = p26 + base_court + full_l4
                    out_p = os.path.join(OUT_DIR, f"seed_v2_pured1_c{c1405}_ef{ef_us:+d}.m64")
                    C.save_m64(out_p, hdr_jp, full)
                    print(f"  *** SAVED {c1405}c SEED: {out_p} (vsUS={ef_us:+d}f) ***", flush=True)

    print(f"Stage 1 done ({time.time()-t0:.1f}s): distinct_d1={len(seen_d1)}, ok_433={ok_433}, 19c_hits={len(s1_19c)}", flush=True)

    # Stage 2: From fastest 19/19c hits, micro-move at rel=433 -> Lockstep(433..455) -> verbatim bbh_1405!
    if s1_19c and (best is None or -best[0] < 63):
        s1_19c.sort(key=lambda x: (x[1], x[0]))
        s2_moves = [(f"w{w}", [GamePad(0,0,0)]*w) for w in range(1, 15)]
        for sx, sy, dn in [(100,0,"R"), (-100,0,"L"), (0,100,"F"), (0,-100,"B")]:
            for k1 in (2, 4, 6):
                s2_moves.append((f"sk{dn}{k1}", [GamePad(0,sx,sy)]*k1 + [GamePad(0,-sx,-sy)]*k1))
                for w in (1, 3):
                    s2_moves.append((f"sk{dn}{k1}w{w}", [GamePad(0,sx,sy)]*k1 + [GamePad(0,-sx,-sy)]*k1 + [GamePad(0,0,0)]*w))
        for _, ef_d1, seg1, snap_433, tag1 in s1_19c[:4]:
            if best and -best[0] >= 63 and best[1] <= 30: break
            seen_s2 = set()
            for tag2, mp2 in s2_moves:
                if time.time() - t0 > 42.0: break
                C.restore_mutable(jp_gen, gj, snap_433); sj.refresh_base()
                for p in mp2: gj.step_game(p)
                if (sj.rng, len(mp2)) in seen_s2: continue
                seen_s2.add((sj.rng, len(mp2)))
                C.restore_mutable(us_gen, gu, us_snaps[35167 + 433])
                ls2 = []
                s2 = C.LockstepSession(gu, 35167 + 433, gj, us_all, jp_pads_out=ls2, prev_jp_btn=mp2[-1].button, jp_gen=jp_gen)
                while s2.u_idx < 35167 + 753 and len(ls2) < 345:
                    s2.step_once()
                    if sj.level != 4 or sj.area != 1: break
                if s2.u_idx < 35167 + 753 or sj.coins < 31: continue
                # Continue verbatim bbh_1405[753:]!
                ls3 = []
                s3 = C.LockstepSession(gu, 35167 + 753, gj, us_all, jp_pads_out=ls3, prev_jp_btn=ls2[-1].button, jp_gen=jp_gen)
                while s3.u_idx < 35167 + 1405 and len(ls3) < 675:
                    s3.step_once()
                    if sj.level != 4 or sj.area != 1: break
                if s3.u_idx == 35167 + 1405 and math.dist(sj.pos, ref_end) < 10.0:
                    full_l4 = list(bbh_1405[:110]) + seg1 + mp2 + ls2 + ls3
                    ef_us = (len(full_l4) - 1405) + 5
                    print(f"  >>> S2 31->FINAL c={sj.coins}/68!! {tag1}|{tag2} vsUS={ef_us:+3d}f d={math.dist(sj.pos,ref_end):.2f}u ({time.time()-t0:.1f}s)", flush=True)
                    if sj.coins >= 63:
                        cand = (-sj.coins, ef_us, full_l4, f"{tag1}|{tag2}")
                        if best is None or cand[:2] < best[:2]:
                            best = cand
                            full = p26 + base_court + full_l4
                            out_p = os.path.join(OUT_DIR, f"seed_v2_pured1s2_c{sj.coins}_ef{ef_us:+d}.m64")
                            C.save_m64(out_p, hdr_jp, full)
                            print(f"  *** 63c+ JACKPOT SAVED: {out_p} (vsUS={ef_us:+d}f)!! ***", flush=True)

    if best:
        print(f"\n=== OVERALL BEST: c={-best[0]}/68 vsUS={best[1]:+d}f tag={best[3]} ({time.time()-t0:.1f}s) ===", flush=True)


if __name__ == "__main__":
    main()
