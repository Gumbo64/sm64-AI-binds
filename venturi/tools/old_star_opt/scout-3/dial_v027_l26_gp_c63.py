#!/usr/bin/env python3
"""1T (nice -n 10) L26A1 GP-Kill Boo30 RNG Dialer -> EXACT 63/68c (or 68/68c!) on bbh_1405!
Proven: s292=16 + GP kill on Boo30 cleanly enters Cage32 -> L4A1 at vsUS=+64f!
Now we:
  1. Scan st=0..2500 (from k=241 rng=0x7bcd) with early-exit to collect ALL 63/68c and 68/68c target RNGs.
  2. Sweep fast L26A1 k=292 dive-slide + GP-kill / dive-kill Boo30 variants (both midair Cage32 catch AND floor Cage32)
     and fine-tune dust frames to nail an EXACT 63/68c or 68/68c L4A1 entry RNG!
  3. Immediately verify full bbh_1405 replay (d < 8u, ZERO RAM edits) and save the fastest c>=63 seed!
"""
from __future__ import annotations

import ctypes
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as C
from dial_v027_f534_ls import build_step_map, stick_toward, sm64_rng
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/v027_bbh_100c")
A, B, Z = 0x8000, 0x4000, 0x2000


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
    snap_l4 = C.dump_mutable(jp_gen, g_jp)
    ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = sess.su.rng
    while sess.u_idx < 36572: sess.step_once()
    ref_pos = tuple(sess.sj.pos)
    bbh_1405 = all_pads[len(base_court):]

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
    for k in range(241): gj.step_game(base_court[k])
    r241 = sj.rng
    smap = build_step_map(r241, 4000)
    for k in range(241, 292): gj.step_game(base_court[k])
    snap_292 = C.dump_mutable(jp_gen, gj)

    # 1. Early-exit scan of st=0..2500 (mod 4 == 0, plus all mod 4 in 800..1600) to find ALL 63/68c & 68/68c targets!
    r = r241
    rlist = []
    for i in range(2600):
        rlist.append(r); r = sm64_rng(r)
    good_rngs = {}  # rng -> (coins, st)
    scan_steps = sorted(set(list(range(0, 2500, 4)) + list(range(900, 1500))))
    for st in scan_steps:
        C.restore_mutable(jp_gen, gj, snap_l4); sj.refresh_base()
        ctypes.c_uint16.from_address(sj.base + C.JP["gRandomSeed16"]).value = rlist[st]
        for p in bbh_1405[:338]: gj.step_game(p)
        if sj.coins < 7: continue
        for p in bbh_1405[338:382]: gj.step_game(p)
        if sj.coins < 17: continue
        for p in bbh_1405[382:742]: gj.step_game(p)
        if sj.coins < 26: continue
        for p in bbh_1405[742:]: gj.step_game(p)
        if sj.level == 4 and sj.area == 1 and math.dist(sj.pos, ref_pos) < 8.0 and sj.coins >= 63:
            good_rngs[rlist[st]] = (sj.coins, st)
            print(f"  TARGET RNG: c={sj.coins}/68 st={st:4d} (mod4={st%4}) rng=0x{rlist[st]:04x} ({time.time()-t0:.1f}s)", flush=True)
    print(f"Found {len(good_rngs)} target RNGs >=63c ({time.time()-t0:.1f}s)", flush=True)

    def r30_32():
        a30 = sj.base + C.JP["gObjectPool"] + 30*0x260
        a32 = sj.base + C.JP["gObjectPool"] + 32*0x260
        b = (ctypes.c_float.from_address(a30+0xA0).value, ctypes.c_float.from_address(a30+0xA4).value, ctypes.c_float.from_address(a30+0xA8).value, ctypes.c_int32.from_address(a30+0x14C).value)
        c = (ctypes.c_float.from_address(a32+0xA0).value, ctypes.c_float.from_address(a32+0xA4).value, ctypes.c_float.from_address(a32+0xA8).value, ctypes.c_int32.from_address(a32+0x14C).value)
        return b, c

    # 2. Sweep L26A1 k=292 dive-slide + fine wait/dust before touching Cage32!
    # Notice: when s292=16 landed on st=1140, every +1 slide frame adds +4 st, and every +1 dust frame before Cage32 adds +4 st!
    best = None
    seen_end = set()
    for s292 in range(0, 22):
        for do_dive_appr in (0, 1):
            for w_pre in (0, 1, 2, 3, 4, 6, 8, 10):
                for gp_dist in (180, 210):
                    if time.time() - t0 > 35.0: break
                    C.restore_mutable(jp_gen, gj, snap_292); sj.refresh_base()
                    pads = []
                    for _ in range(s292):
                        p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p)
                    # Rollout!
                    sx, sy = stick_toward(sj, -2200.0, -2550.0)
                    p = GamePad(A, sx, sy); gj.step_game(p); pads.append(p)
                    if do_dive_appr:
                        for _ in range(11):
                            sx, sy = stick_toward(sj, -2200.0, -2550.0)
                            p = GamePad(0, sx, sy); gj.step_game(p); pads.append(p)
                        sx, sy = stick_toward(sj, -2200.0, -2550.0)
                        p = GamePad(B, sx, sy); gj.step_game(p); pads.append(p)
                    for _ in range(w_pre):
                        sx, sy = stick_toward(sj, -2200.0, -2550.0)
                        p = GamePad(0, sx, sy); gj.step_game(p); pads.append(p)
                    for f in range(175):
                        if sj.action == 0x00001535: break
                        b, c = r30_32()
                        hit = (b[3] >= 3 or c[3] >= 1)
                        tx, tz = (c[0], c[2]) if hit else (b[0], b[2])
                        d = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
                        sx, sy = stick_toward(sj, tx, tz)
                        btn = 0
                        if not hit:
                            if d < gp_dist and sj.pos[1] < -170 and sj.action in (0x04000440, 0x0c400201, 0x04000443):
                                btn = A
                            elif sj.pos[1] > -100 and d < 155 and (sj.action & 0x00000800):
                                btn = Z
                        elif sj.action == 0x00880456:
                            btn = A
                        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
                    if sj.action != 0x00001535: continue
                    for _ in range(130):
                        if sj.level == 4 and sj.area == 2: break
                        p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p)
                    if sj.level != 4 or sj.area != 2: continue
                    for p in act2_tail:
                        if sj.level == 4 and sj.area == 1: break
                        gj.step_game(p); pads.append(p)
                    if sj.level != 4 or sj.area != 1: continue
                    r_end = sj.rng
                    st_end = smap.get(r_end, -1)
                    n_court = 292 + len(pads)
                    ef_us = n_court - 482
                    if r_end in good_rngs:
                        c_tgt, _ = good_rngs[r_end]
                        # Verify full bbh_1405 live!
                        for p in bbh_1405: gj.step_game(p)
                        d_ver = math.dist(sj.pos, ref_pos)
                        if sj.level == 4 and sj.area == 1 and d_ver < 8.0 and sj.coins >= 63:
                            print(f"  >>> JACKPOT c={sj.coins}/68!! s292={s292} da={do_dive_appr} w={w_pre} gp={gp_dist} n_court={n_court} (vsUS={ef_us:+3d}f) st={st_end} rng=0x{r_end:04x} d={d_ver:.2f}u", flush=True)
                            cand = (-sj.coins, ef_us, base_court[:292] + pads, r_end, f"s{s292}_d{do_dive_appr}_w{w_pre}_g{gp_dist}")
                            if best is None or cand[:2] < best[:2]:
                                best = cand
                                full = p26 + cand[2] + bbh_1405
                                out_p = os.path.join(OUT_DIR, f"seed_v2_l26gp_c{sj.coins}_ef{ef_us:+d}_r{r_end:04x}.m64")
                                C.save_m64(out_p, hdr_jp, full)
                                print(f"  *** SAVED: {out_p} (c={sj.coins}/68, vsUS={ef_us:+d}f)!! ***", flush=True)
                    elif r_end not in seen_end:
                        seen_end.add(r_end)
                        # Check if it's ALSO a good RNG even outside st<=2500!
                        for p in bbh_1405: gj.step_game(p)
                        if sj.level == 4 and sj.area == 1 and math.dist(sj.pos, ref_pos) < 8.0 and sj.coins >= 63:
                            print(f"  >>> BONUS JACKPOT c={sj.coins}/68!! s292={s292} da={do_dive_appr} w={w_pre} vsUS={ef_us:+3d}f st={st_end} rng=0x{r_end:04x}", flush=True)
                            cand = (-sj.coins, ef_us, base_court[:292] + pads, r_end, f"s{s292}_d{do_dive_appr}_w{w_pre}_g{gp_dist}")
                            if best is None or cand[:2] < best[:2]:
                                best = cand
                                full = p26 + cand[2] + bbh_1405
                                out_p = os.path.join(OUT_DIR, f"seed_v2_l26gp_c{sj.coins}_ef{ef_us:+d}_r{r_end:04x}.m64")
                                C.save_m64(out_p, hdr_jp, full)
                                print(f"  *** SAVED: {out_p} ***", flush=True)

    print(f"Done ({time.time()-t0:.1f}s): distinct_L4_rngs={len(seen_end)}, best={(-best[0], best[1], hex(best[3]), best[4]) if best else None}", flush=True)


if __name__ == "__main__":
    main()
