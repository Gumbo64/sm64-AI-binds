#!/usr/bin/env python3
"""1T (nice -n 10) Fast 50k-f/s Verbatim rel=39 ACT_IDLE Dialer for c=63/68 or c=68/68 at East Tilter!
Uses dial_v027_v2_l4_idle.py's 100%-proven exact (666,-204,5303.5) ACT_IDLE return + pure bbh_1405 verbatim replay!
Any c>=63 seed plugs straight into our working +12c EastYard->MGR pipeline -> c=75 INSIDE MGR!
Any c==68 seed plugs straight into +7c (NO obj[80]!) -> c=75 INSIDE MGR!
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


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, _ = C.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, p26 = C.load_m64(os.path.join(BASE, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    _, us_all = C.load_m64(C.US_M64)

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
    ref_pos = tuple(sess.sj.pos)
    bbh_1405 = all_pads[len(base_court):]

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    C.restore_mutable(jp_gen, gj, snap_l4); sj.refresh_base()
    for p in bbh_1405[:39]: gj.step_game(p)
    snap_idle = C.dump_mutable(jp_gen, gj)
    idle_pos = tuple(sj.pos)

    def make_clean(raw: list[GamePad]):
        C.restore_mutable(jp_gen, gj, snap_idle); sj.refresh_base()
        seq = list(raw)
        for p in seq: gj.step_game(p)
        for _ in range(48):
            if sj.action == 0x0C400201: break
            p = GamePad(0, 0, 0); gj.step_game(p); seq.append(p)
        if sj.action != 0x0C400201 or math.dist(sj.pos, idle_pos) > 0.25:
            return None
        return seq

    # Build clean in-place primitives returning to EXACT ACT_IDLE at (666,-204,5303.5)!
    prims = []
    for h in (1, 3, 5):
        s = make_clean([GamePad(Z, 0, 0)] * h)
        if s: prims.append((f"z{h}", s))
    for h in (1, 3, 5):
        s = make_clean([GamePad(A, 0, 0)] * h)
        if s: prims.append((f"j{h}", s))
    for h in (1, 2, 4):
        for dz in (1, 3, 5):
            s = make_clean([GamePad(A, 0, 0)] * h + [GamePad(0, 0, 0)] * dz + [GamePad(Z, 0, 0)])
            if s: prims.append((f"gp{h}_{dz}", s))
    # Also C-camera + jump/crouch? No, camera breaks verbatim replay! Keep strictly in-place zero-camera moves!
    # Also crouch-kick (Z + B) if it stays in place!
    s_ck = make_clean([GamePad(Z, 0, 0), GamePad(Z | B, 0, 0)])
    if s_ck: prims.append(("ck", s_ck))
    print(f"Built {len(prims)} clean primitives ({time.time()-t0:.1f}s): " + ", ".join(f"{t}({len(s)}f)" for t, s in prims[:10]), flush=True)

    # Generate candidates ordered by frame cost (up to +145f!)
    cands = []
    for w in range(0, 145):
        cands.append((f"w{w}", [GamePad(0, 0, 0)] * w))
    for t1, s1 in prims:
        for w1 in range(0, 40, 2):
            for w2 in range(0, max(0, 145 - len(s1) - w1), 3):
                cands.append((f"w{w1}+{t1}+w{w2}", [GamePad(0,0,0)]*w1 + s1 + [GamePad(0,0,0)]*w2))
    # 2 primitives (z/j/gp/ck pairs) + waits!
    gp_list = [(t, s) for t, s in prims if t.startswith("gp")][:5]
    small_list = [(t, s) for t, s in prims if not t.startswith("gp")]
    for t1, s1 in prims[:10]:
        for t2, s2 in prims[:10]:
            if len(s1) + len(s2) <= 130:
                for w2 in range(0, min(35, 145 - len(s1) - len(s2)), 2):
                    cands.append((f"{t1}+{t2}+w{w2}", s1 + s2 + [GamePad(0,0,0)]*w2))
    # 3 GPs (up to 145f -> huge RNG reach!)
    for t1, s1 in gp_list[:3]:
        for t2, s2 in gp_list[:3]:
            for t3, s3 in (gp_list[:2] + small_list[:3]):
                if len(s1) + len(s2) + len(s3) <= 145:
                    for w2 in range(0, min(25, 150 - len(s1) - len(s2) - len(s3)), 2):
                        cands.append((f"{t1}+{t2}+{t3}+w{w2}", s1 + s2 + s3 + [GamePad(0,0,0)]*w2))

    cands.sort(key=lambda x: len(x[1]))
    seen_rng = set()
    best_63 = None
    best_68 = None
    tested = 0
    synced = 0
    for tag, seq in cands:
        if time.time() - t0 > 35.0:
            break
        C.restore_mutable(jp_gen, gj, snap_idle); sj.refresh_base()
        for p in seq: gj.step_game(p)
        if sj.action != 0x0C400201 or math.dist(sj.pos, idle_pos) > 0.25:
            continue
        key = (sj.rng, len(seq) % 4)
        if key in seen_rng:
            continue
        seen_rng.add(key)
        tested += 1
        for p in bbh_1405[39:]: gj.step_game(p)
        if sj.level != 4 or sj.area != 1:
            continue
        d = math.dist(sj.pos, ref_pos)
        if d < 8.0:
            synced += 1
            c = sj.coins
            ef_us = len(seq) + 5
            if c >= 63:
                print(f"  >>> JACKPOT c={c}/68!! {tag:26s} vsUS={ef_us:+4d}f d={d:.2f}u (tested={tested}, synced={synced}, {time.time()-t0:.1f}s)", flush=True)
                full = p26 + base_court + bbh_1405[:39] + seq + bbh_1405[39:]
                if c >= 68 and (best_68 is None or ef_us < best_68[0]):
                    best_68 = (ef_us, tag, full)
                    out_p = os.path.join(OUT_DIR, f"seed_v2_rel39_c68_ef{ef_us:+d}.m64")
                    C.save_m64(out_p, hdr_jp, full)
                    print(f"  *** SAVED 68/68c: {out_p} ***", flush=True)
                elif c >= 63 and (best_63 is None or ef_us < best_63[0]):
                    best_63 = (ef_us, tag, full)
                    out_p = os.path.join(OUT_DIR, f"seed_v2_rel39_c63_ef{ef_us:+d}.m64")
                    C.save_m64(out_p, hdr_jp, full)
                    print(f"  *** SAVED 63/68c: {out_p} ***", flush=True)
            if best_68 and best_68[0] <= 45:
                break

    print(f"\nDone ({time.time()-t0:.1f}s): tested={tested}, synced={synced}, best_63={best_63[:2] if best_63 else None}, best_68={best_68[:2] if best_68 else None}", flush=True)


if __name__ == "__main__":
    main()
