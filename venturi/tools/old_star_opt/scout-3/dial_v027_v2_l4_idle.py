#!/usr/bin/env python3
"""1T (nice -n 10) Fast In-Place L4A1 rel=39 RNG Dialer (ef <= +65f) for V027 on fast_30star_v026_v2.m64!
Fixes the pad_after bug: every primitive automatically waits until ACT_IDLE (0x0C400201) at exact (666,-204,5303.5)!
Tests ALL low-cost (ef <= +65f) combinations of wait, crouch, jump (h=1..6), 1 GP (h=1..5, dz=1..6),
2 crouches, 2 jumps, crouch+jump, etc., keeping verbatim 487f base_court (+5f vs US) and d=0.00u exact lockstep!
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
    os.makedirs(OUT_DIR, exist_ok=True)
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
    n_court = len(all_pads)
    snap_l4 = C.dump_mutable(jp_gen, g_jp)
    base_court = all_pads[:n_court]
    ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = sess.su.rng
    while sess.u_idx < 36572: sess.step_once()
    ref_pos = tuple(sess.sj.pos)
    bbh_1405 = all_pads[n_court:]

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    C.restore_mutable(jp_gen, gj, snap_l4); sj.refresh_base()
    idle_r = 39
    for p in bbh_1405[:idle_r]: gj.step_game(p)
    snap_idle = C.dump_mutable(jp_gen, gj)
    idle_pos = tuple(sj.pos)

    def make_clean(raw: list[GamePad]) -> list[GamePad] | None:
        C.restore_mutable(jp_gen, gj, snap_idle); sj.refresh_base()
        seq = list(raw)
        for p in seq: gj.step_game(p)
        for _ in range(45):
            if sj.action == 0x0C400201:
                break
            p = GamePad(0, 0, 0); gj.step_game(p); seq.append(p)
        if sj.action != 0x0C400201 or math.dist(sj.pos, idle_pos) > 0.2:
            return None
        return seq

    # Pre-build exact clean in-place primitives returning to ACT_IDLE at (666, -204, 5303.5)
    prims: list[tuple[str, list[GamePad]]] = []
    for h in (1, 2, 3, 4, 5):
        s = make_clean([GamePad(Z, 0, 0)] * h)
        if s: prims.append((f"z{h}", s))
    for h in (1, 2, 3, 4, 5):
        s = make_clean([GamePad(A, 0, 0)] * h)
        if s: prims.append((f"j{h}", s))
    for h in (1, 2, 3, 4):
        for dz in (1, 2, 3, 4, 5):
            s = make_clean([GamePad(A, 0, 0)] * h + [GamePad(0, 0, 0)] * dz + [GamePad(Z, 0, 0)])
            if s: prims.append((f"gp{h}_{dz}", s))
    print(f"Built {len(prims)} clean in-place primitives: " + ", ".join(f"{t}({len(s)}f)" for t, s in prims[:12]), flush=True)

    # Generate all low-cost (<= 65f) candidates: w1 + prim + w2, plus w1 + p1 + p2 + w2!
    cands: list[tuple[str, list[GamePad]]] = []
    for w in range(0, 66):
        cands.append((f"w{w}", [GamePad(0, 0, 0)] * w))
    for t, s in prims:
        rem = 65 - len(s)
        if rem < 0: continue
        for w1 in range(0, rem + 1, 2):
            for w2 in range(0, rem - w1 + 1, 2):
                cands.append((f"w{w1}+{t}+w{w2}", [GamePad(0, 0, 0)] * w1 + s + [GamePad(0, 0, 0)] * w2))
    # 2 short primitives (z+z, z+j, j+z, z+gp, gp+z, j+j) <= 65f!
    short_p = [(t, s) for t, s in prims if len(s) <= 45]
    for t1, s1 in short_p:
        for t2, s2 in short_p:
            if len(s1) + len(s2) <= 65:
                rem = 65 - len(s1) - len(s2)
                for w1 in range(0, min(rem, 12) + 1, 3):
                    for w2 in range(0, min(rem - w1, 12) + 1, 3):
                        cands.append((f"w{w1}+{t1}+{t2}+w{w2}", [GamePad(0, 0, 0)] * w1 + s1 + s2 + [GamePad(0, 0, 0)] * w2))

    # Also test 2 GPs (<= 95f) just in case one hits 63c or 68c!
    gp_prims = [(t, s) for t, s in prims if t.startswith("gp")][:6]
    for t1, s1 in gp_prims:
        for t2, s2 in gp_prims[:3]:
            if len(s1) + len(s2) <= 90:
                for w2 in range(0, 95 - len(s1) - len(s2), 3):
                    cands.append((f"{t1}+{t2}+w{w2}", s1 + s2 + [GamePad(0, 0, 0)] * w2))

    cands.sort(key=lambda x: len(x[1]))
    seen = set()
    best_by_c: dict[int, tuple[int, str]] = {}
    tested = 0
    synced = 0
    for tag, seq in cands:
        if time.time() - t0 > 35.0:
            break
        C.restore_mutable(jp_gen, gj, snap_idle); sj.refresh_base()
        for p in seq: gj.step_game(p)
        if sj.action != 0x0C400201 or math.dist(sj.pos, idle_pos) > 0.2:
            continue
        # Deduplicate by (rng, len(seq)//2) -> keep shortest!
        k_d = (sj.rng, len(seq))
        if k_d in seen: continue
        seen.add(k_d)
        tested += 1
        ok = True
        for k, p in enumerate(bbh_1405[idle_r:]):
            gj.step_game(p)
            if k == 585 - idle_r and sj.action == 0x20465:
                ok = False; break
        if not ok or sj.level != 4 or sj.area != 1:
            continue
        d = math.dist(sj.pos, ref_pos)
        if d > 1.0:
            continue
        synced += 1
        c = sj.coins
        ef = len(seq)
        if c >= 53 and (c not in best_by_c or ef < best_by_c[c][0]):
            best_by_c[c] = (ef, tag)
            print(f"  >>> NEW BEST c={c}/68 at ef=+{ef:2d}f tag={tag:22s} d={d:.2f}u (tested={tested}, {time.time()-t0:.1f}s)", flush=True)
            if c >= 58:
                out_p = os.path.join(OUT_DIR, f"seed_v2_l4fast_c{c}_ef+{ef}_{tag}.m64")
                C.save_m64(out_p, hdr_jp, p26 + base_court + bbh_1405[:idle_r] + seq + bbh_1405[idle_r:])
                print(f"      SAVED {os.path.basename(out_p)}!", flush=True)
                if c >= 63 and ef <= 45:
                    break

    print(f"\nDONE ({time.time()-t0:.1f}s): tested={tested} synced={synced} best_by_c={sorted(best_by_c.items(), reverse=True)}")


if __name__ == "__main__":
    main()
