#!/usr/bin/env python3
"""Compile Milestone-1 (33★ @ L26A1) using a21 + V019 w8 tail + #346 V027_exact (0xBA8D)."""
from __future__ import annotations

import itertools
import os
import sys

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "runs/old_star_opt/scout-2/v023_exact_rng"))
sys.path.insert(0, os.path.join(ROOT, "runs/old_star_opt/scout-3/v027_exact_rng"))

from gpu_matrix import ensure_paths
ensure_paths()

import jp_core
from gpu_matrix.pass2_compiler import read_save_stars_bytes
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import load_snapshot, save_snapshot
from apply_v027_exact import dial_v027_exact, get_v027_req_rngs, rng_dist
import apply_v023_exact


def extract_bbh_slices(gen, m1_pads):
    """Extract clean L26A1 0x192b -> L26A1 0x192b slices for V024(0x8), V025(0x4), V026(0x20), V028(0x10)."""
    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    out = {}
    in_bbh = False
    l26_start = None
    bbh0 = 0
    for i, p in enumerate(m1_pads):
        g.step_game(p)
        if i < 30500:
            continue
        if s.level == 26 and s.action == 0x192B and not in_bbh and l26_start is None:
            l26_start = i + 1
            bbh0 = read_save_stars_bytes(s)[5]
        elif s.level == 4 and not in_bbh and l26_start is not None:
            in_bbh = True
        elif s.level == 26 and in_bbh and s.action == 0x192B:
            in_bbh = False
            bbh1 = read_save_stars_bytes(s)[5]
            bit = bbh1 ^ bbh0
            out[bit] = m1_pads[l26_start : i + 1]
            l26_start = i + 1
            bbh0 = bbh1
    return out


def main():
    apply_v023_exact._ensure_loaded()
    reqs = sorted(get_v027_req_rngs(max_extra_f=210), key=lambda r: r["total_ticks"])
    print("V027_exact slots <= 650:")
    for r in reqs:
        if r["total_ticks"] <= 650:
            print(f"  ticks={r['total_ticks']:4d} mod4={r['mod4']} ex={r['extra_frames']:3d} tot={r['total_visit_frames']} tag={r['tag']}")

    hdr, f30 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/fast_30star_v026_us26.m64"))
    _, tail = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/v019_w8_23star_tail.m64"))
    _, m1 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_m1_star33.m64"))

    gen = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    bbh_sl = extract_bbh_slices(gen, m1)
    print("Extracted BBH slices:", {hex(k): len(v) for k, v in bbh_sl.items()})

    # Extract f30 V023
    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    for p in f30[:30095]:
        g.step_game(p)
    f30_v23 = None
    for i in range(30095, 32350):
        g.step_game(f30[i])
        if s.stars == 27 and s.level == 26 and s.action == 0x192B:
            f30_v23 = f30[30095 : i + 1]
            break
    print("f30_v23 len:", len(f30_v23))

    # Replay tail to L6A1 0x1926
    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    f23 = None
    for i, p in enumerate(tail):
        g.step_game(p)
        if s.stars == 23 and s.level == 6 and s.action == 0x1926:
            f23 = i + 1
            break
    sn23 = save_snapshot(g)
    bob_slices = {"V20": f30[26954:28002], "V21": f30[28002:28836], "V22": f30[28836:30095]}

    best = None

    # Search all 6 BoB perms x V023 variants (1: f30_v23 with tiny waits, 2: v023_exact _PRE_CAGE[1:] + small waits)
    for perm in itertools.permutations(["V20", "V21", "V22"]):
        load_snapshot(g, sn23)
        p_bob = []
        ok_b = True
        for nm in perm:
            st0 = s.stars
            for p in bob_slices[nm]:
                g.step_game(p)
            if s.stars != st0 + 1 or s.level != 6:
                ok_b = False
                break
            p_bob.extend(bob_slices[nm])
        if not ok_b:
            continue
        sn26 = save_snapshot(g)
        r26 = s.rng
        print(f"Perm {perm}: dist26={rng_dist(r26, 0xBA8D)}")

        # Variant A: f30_v23 with tiny waits at L26A1 entry (rel=523, 550, 580, 620, 660, 700, 740, 2100)
        for rel_ins in (0, 523, 540, 560, 600, 650, 700, 760, 815, 2050, 2100):
            load_snapshot(g, sn26)
            for p in f30_v23[:rel_ins]:
                g.step_game(p)
            sn_m = save_snapshot(g)
            max_w = 1 if rel_ins == 0 else 28
            for w in range(0, max_w):
                if rel_ins > 0 and w == 0:
                    continue
                load_snapshot(g, sn_m)
                for _ in range(w):
                    g.step_game(jp_core.NEUTRAL_PAD)
                for idx, p in enumerate(f30_v23[rel_ins:]):
                    g.step_game(p)
                    if s.stars == 27 and s.level == 26 and s.action == 0x192B and (read_save_stars_bytes(s)[5] & 1):
                        d27 = rng_dist(s.rng, 0xBA8D)
                        gt = jp_core.read_u32(s.base, jp_core.JP["gGlobalTimer"])
                        res = dial_v027_exact(s.rng, gt)
                        if res is not None:
                            v23_p = list(f30_v23[:rel_ins]) + [jp_core.NEUTRAL_PAD] * w + list(f30_v23[rel_ins : rel_ins + idx + 1])
                            tot29 = f23 + len(p_bob) + len(v23_p) + res["total_frames"]
                            print(f"  !!! V027_EXACT HIT (f30_v23) !!! perm={perm} rel={rel_ins} w={w} v23={len(v23_p)} d={d27} v27={res['total_frames']} ({res['tag']}) tot29={tot29}")
                            if best is None or tot29 < best[0]:
                                best = (tot29, perm, list(tail[:f23]) + p_bob + v23_p, res, gt)
                        break

        # Variant B: v023_exact _PRE_CAGE[1:] + small waits (w=0..25) + _DIRECT_TO_L4 + _L4_COURSE (saves ~210f!)
        load_snapshot(g, sn26)
        for p in apply_v023_exact._PRE_CAGE[1:]:
            g.step_game(p)
        sn_c = save_snapshot(g)
        for w in range(0, 35):
            load_snapshot(g, sn_c)
            for _ in range(w):
                g.step_game(jp_core.NEUTRAL_PAD)
            ok_l4 = False
            uh = 0
            for idx, p in enumerate(apply_v023_exact._DIRECT_TO_L4):
                g.step_game(p)
                uh = idx + 1
                if s.level == 4 and s.area == 1:
                    ok_l4 = True
                    break
            if not ok_l4:
                continue
            for idx, p in enumerate(apply_v023_exact._L4_COURSE):
                g.step_game(p)
                if s.stars == 27 and s.level == 26 and s.action == 0x192B and (read_save_stars_bytes(s)[5] & 1):
                    d27 = rng_dist(s.rng, 0xBA8D)
                    gt = jp_core.read_u32(s.base, jp_core.JP["gGlobalTimer"])
                    res = dial_v027_exact(s.rng, gt)
                    if res is not None:
                        v23_p = list(apply_v023_exact._PRE_CAGE[1:]) + [jp_core.NEUTRAL_PAD] * w + list(apply_v023_exact._DIRECT_TO_L4[:uh]) + list(apply_v023_exact._L4_COURSE[: idx + 1])
                        tot29 = f23 + len(p_bob) + len(v23_p) + res["total_frames"]
                        print(f"  !!! V027_EXACT HIT (v23_exact) !!! perm={perm} w={w} v23={len(v23_p)} d={d27} v27={res['total_frames']} ({res['tag']}) tot29={tot29}")
                        if best is None or tot29 < best[0]:
                            best = (tot29, perm, list(tail[:f23]) + p_bob + v23_p, res, gt)
                    break

    if best is None:
        print("NO V027_EXACT HIT FOUND.")
        return

    tot29, perm, p27, res27, gt27 = best
    print(f"\n=== BEST 29* V027_EXACT: tot29={tot29} perm={perm} v27={res27['total_frames']} ({res27['tag']}) ===")

    # Now append V027_exact (with optional menu_wait_f=0..7 if needed for downstream GT) + remaining 4 BBH stars (0x8, 0x4, 0x20, 0x10)!
    rem_bits = [0x8, 0x4, 0x20, 0x10]
    for mw in range(8):
        g = gen.create_game()
        s = jp_core.FastState(g, jp_core.JP)
        for p in p27:
            g.step_game(p)
        r27_m = dial_v027_exact(s.rng, jp_core.read_u32(s.base, jp_core.JP["gGlobalTimer"]), menu_wait_f=mw)
        if r27_m is None:
            continue
        for p in r27_m["pads"]:
            g.step_game(p)
        if s.stars != 29 or s.level != 26 or s.action != 0x192B:
            print(f"  mw={mw}: V027_exact verify failed st={s.stars} L={s.level} act={hex(s.action)}")
            continue
        print(f"  mw={mw}: V027_EXACT VERIFIED 29* L26A1! len={len(p27)+len(r27_m['pads'])} bbh={hex(read_save_stars_bytes(s)[5])} rng={hex(s.rng)}")
        sn29 = save_snapshot(g)

        # Try remaining 4 BBH stars in order (0x8, 0x4, 0x20, 0x10) and permutations!
        for bperm in itertools.permutations(rem_bits):
            load_snapshot(g, sn29)
            all_rem = []
            ok_all = True
            for bit in bperm:
                sl = bbh_sl[bit]
                st0 = s.stars
                sn_b = save_snapshot(g)
                found = False
                for sh in (0, 1, -1, 2, -2, 3, -3, 4, 5, 6, 7):
                    load_snapshot(g, sn_b)
                    cand = ([jp_core.NEUTRAL_PAD] * sh + sl) if sh >= 0 else sl[-sh:]
                    for idx, p in enumerate(cand):
                        g.step_game(p)
                        if s.stars == st0 + 1 and s.level == 26 and s.action == 0x192B and (read_save_stars_bytes(s)[5] & bit):
                            all_rem.extend(cand[: idx + 1])
                            found = True
                            break
                    if found:
                        break
                if not found:
                    ok_all = False
                    break
            if ok_all:
                full = list(p27) + list(r27_m["pads"]) + all_rem
                cs = read_save_stars_bytes(s)
                sf = jp_core.read_u32(s.base, jp_core.JP["gSaveBuffer"])
                print(f"\n*** FULL 33* M1 SOLVED WITH #346 V027_EXACT!! ***")
                print(f"  frames={len(full)} (vs 40944: {len(full)-40944:+d}f LIVE!! vs US 38750: {len(full)-38750:+d}f)")
                print(f"  mw={mw} bperm={[hex(x) for x in bperm]} stars={s.stars} L={s.level}A{s.area} act={hex(s.action)} rng={hex(s.rng)}")
                print(f"  BoB={hex(cs[1])} WF={hex(cs[2])} CCM={hex(cs[4])} BBH={hex(cs[5])}")
                out_p = os.path.join(ROOT, "runs/jp120_pass2/m1_33star_v027_exact.m64")
                jp_core.save_m64(out_p, hdr, full)
                fix_jp_m64_header(out_p)
                print("  SAVED:", out_p)
                return


if __name__ == "__main__":
    main()
