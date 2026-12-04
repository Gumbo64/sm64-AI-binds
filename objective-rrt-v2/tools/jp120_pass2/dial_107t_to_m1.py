#!/usr/bin/env python3
"""Dial exact L4A1=0xBA8D via T3 Tree-Touch (+1t/f) + 0-dust tiptoe return to (0,-172)
+ turned_pad m1_to_a2 -> Boo30 dive -> Cage32 -> #346 V027_exact (2,474f) -> 33★ M1!"""
from __future__ import annotations

import ctypes
import itertools
import math
import os
import sys

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "tools/old_star_opt/scout-3"))
sys.path.insert(0, os.path.join(ROOT, "runs/old_star_opt/scout-3/v027_exact_rng"))

from gpu_matrix import ensure_paths
ensure_paths()

import jp_core
from gpu_matrix.pass2_compiler import read_save_stars_bytes
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import load_snapshot, save_snapshot
from apply_v027_exact import _ensure_loaded, rng_dist, build_v027_from_l4a1
import apply_v027_exact
from build_v027_exact_package import tree_touch_seq
from build_mgr_c70_seed import stick_toward


def walk_to_cage_and_l4a1(gj, st, act_sel_pads, w_cage=0, max_f=150):
    """Fast B-dive into Boo30 -> Cage32 -> L4A2 -> L4A1."""
    seq = []
    cage_w = 0
    for f in range(max_f):
        if st.level == 4 and st.area == 2:
            for ap in act_sel_pads:
                gj.step_game(ap)
                seq.append(ap)
                if st.level == 4 and st.area == 1:
                    return seq, True
            return seq, (st.level == 4 and st.area == 1)
        if st.level == 4 and st.area == 1:
            return seq, True
        if st.action in (0x00001535, 0x00001536):
            p = jp_core.NEUTRAL_PAD
        else:
            a30 = st.base + jp_core.JP["gObjectPool"] + 30 * 0x260
            af30 = ctypes.c_uint16.from_address(a30 + 0x74).value
            act30 = ctypes.c_int32.from_address(a30 + 0x14C).value
            a32 = st.base + jp_core.JP["gObjectPool"] + 32 * 0x260
            if (af30 & 1) and act30 < 3:
                bx = ctypes.c_float.from_address(a30 + 0xA0).value
                bz = ctypes.c_float.from_address(a30 + 0xA8).value
                d = math.hypot(bx - st.pos[0], bz - st.pos[2])
                sx, sy = stick_toward(st, bx, bz)
                if d < 240 and (st.action & 0x800) and st.action != 0x008008A9:
                    p = jp_core.GamePad(0x4000, sx, sy)
                elif d < 280 and st.action in (0x04000440, 0x0C400201, 0x04000443, 0x04000442, 0x04000470):
                    p = jp_core.GamePad(0x4000 if (f % 4 == 0) else 0x8000, sx, sy)
                else:
                    p = jp_core.GamePad(0x8000 if st.action == 0x00880456 else 0, sx, sy)
            else:
                cx = ctypes.c_float.from_address(a32 + 0xA0).value
                cz = ctypes.c_float.from_address(a32 + 0xA8).value
                d = math.hypot(cx - st.pos[0], cz - st.pos[2])
                if d < 280 and cage_w < w_cage:
                    cage_w += 1
                    p = jp_core.NEUTRAL_PAD
                else:
                    sx, sy = stick_toward(st, cx, cz)
                    p = jp_core.GamePad(0x8000 if st.action == 0x00880456 else 0, sx, sy)
        gj.step_game(p)
        seq.append(p)
    return seq, False


def extract_bbh_slices(gen, m1_pads):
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


def tiptoe_return_to_ref(g, s):
    """0-dust tiptoe from T3 (-832, 131, 181) to (0, 0, -172) facing +Z."""
    seq = []
    stage = 0
    for _ in range(280):
        if stage == 0:
            d = math.hypot(0.0 - s.pos[0], -250.0 - s.pos[2])
            if d < 8.0:
                stage = 1
                continue
            sx, sy = stick_toward(s, 0.0, -250.0)
            p = jp_core.GamePad(0, int(round(sx * 0.35)), int(round(sy * 0.35)))
        elif stage == 1:
            d = math.hypot(0.0 - s.pos[0], -176.0 - s.pos[2])
            if d < 10.0:
                stage = 2
                continue
            sx, sy = stick_toward(s, 0.0, -176.0)
            p = jp_core.GamePad(0, int(round(sx * 0.24)), int(round(sy * 0.24)))
        else:
            p = jp_core.NEUTRAL_PAD
            if s.action == 0x0C400201:
                break
        g.step_game(p)
        seq.append(p)
    sx, sy = stick_toward(s, s.pos[0], s.pos[2] + 500.0)
    for _ in range(3):
        p = jp_core.GamePad(0, int(round(sx * 0.18)), int(round(sy * 0.18)))
        g.step_game(p)
        seq.append(p)
    for _ in range(8):
        if s.action == 0x0C400201:
            break
        g.step_game(jp_core.NEUTRAL_PAD)
        seq.append(jp_core.NEUTRAL_PAD)
    return seq


def main():
    _ensure_loaded()
    course27 = build_v027_from_l4a1()
    act_sel = list(apply_v027_exact._ACT_SEL_PADS)

    hdr, f30 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/fast_30star_v026_us26.m64"))
    _, tail = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/v019_w8_23star_tail.m64"))
    _, m1 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_m1_star33.m64"))
    gen = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)

    bbh_sl = extract_bbh_slices(gen, m1)

    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    for p in m1[:32156]:
        g.step_game(p)
    for i in range(32156, 32600):
        g.step_game(m1[i])
        if s.level == 4 and s.area == 2:
            m1_to_a2 = m1[32156 : i + 1]
            break

    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    for p in f30[:30095]:
        g.step_game(p)
    for i in range(30095, 32350):
        g.step_game(f30[i])
        if s.stars == 27 and s.level == 26 and s.action == 0x192B:
            f30_v23 = f30[30095 : i + 1]
            break

    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    for i, p in enumerate(tail):
        g.step_game(p)
        if s.stars == 23 and s.level == 6 and s.action == 0x1926:
            f23 = i + 1
            break
    p27 = list(tail[:f23]) + list(f30[26954:30095]) + list(f30_v23)
    for p in p27[f23:]:
        g.step_game(p)
    sn_l26 = save_snapshot(g)

    for p in m1_to_a2[:174]:
        g.step_game(p)
    sn174 = save_snapshot(g)
    print(f"p27={len(p27)} @174 dist={rng_dist(s.rng, 0xBA8D)}", flush=True)

    # Record ref_cams for m1_to_a2[174:]
    g_r = gen.create_game()
    s_r = jp_core.FastState(g_r, jp_core.JP)
    load_snapshot(g_r, sn174)
    ref_cams = []
    for p in m1_to_a2[174:]:
        ref_cams.append(s_r.lakitu_yaw)
        g_r.step_game(p)

    # First check cf=0 with cut2 in (85, 95, 105, 115, 125) to see exact L4A1 dist!
    best_hub = None
    best_close = (9999, None)

    for cut2 in (110, 100, 120, 90, 80, 130):
        # Quick probe at cf=0 to see baseline dist!
        load_snapshot(g, sn174)
        tseq, ok_t = tree_touch_seq(g, s, -820.0, 201.0, 0, sc_run=0.85, max_approach=110)
        if not ok_t:
            continue
        rseq = tiptoe_return_to_ref(g, s)
        mseq = []
        for idx, p in enumerate(m1_to_a2[174 : 174 + cut2]):
            dy = (((ref_cams[idx] - s.lakitu_yaw) + 32768) % 65536) - 32768
            p2 = jp_core.turned_pad(p, dy)
            g.step_game(p2)
            mseq.append(p2)
        fseq, ok_f = walk_to_cage_and_l4a1(g, s, act_sel, w_cage=0, max_f=150)
        d0 = rng_dist(s.rng, 0xBA8D) if ok_f else -1
        print(f"probe cut2={cut2}: ok_f={ok_f} flen={len(fseq)} L4_dist={d0} hub={174+len(tseq)+len(rseq)+len(mseq)+len(fseq)}", flush=True)
        if not ok_f or d0 > 120:
            continue

        # d0 is in [0..120]! Sweep cf around d0 (d0-15 .. d0+15) to hit EXACT 0xBA8D!!
        for cf in range(max(0, d0 - 12), min(120, d0 + 18)):
            load_snapshot(g, sn174)
            tseq, ok_t = tree_touch_seq(g, s, -820.0, 201.0, cf, sc_run=0.85, max_approach=110)
            if not ok_t:
                continue
            rseq = tiptoe_return_to_ref(g, s)
            mseq = []
            for idx, p in enumerate(m1_to_a2[174 : 174 + cut2]):
                dy = (((ref_cams[idx] - s.lakitu_yaw) + 32768) % 65536) - 32768
                p2 = jp_core.turned_pad(p, dy)
                g.step_game(p2)
                mseq.append(p2)
            sn_m = save_snapshot(g)
            for wc in (0, 1, 2):
                load_snapshot(g, sn_m)
                fseq, ok_f = walk_to_cage_and_l4a1(g, s, act_sel, w_cage=wc, max_f=150)
                if not ok_f:
                    continue
                d = rng_dist(s.rng, 0xBA8D)
                hub = list(m1_to_a2[:174]) + tseq + rseq + mseq + fseq
                if d == 0:
                    print(f"!!! EXACT 0xBA8D HIT !!! cut2={cut2} cf={cf} wc={wc} hub_len={len(hub)}", flush=True)
                    best_hub = (hub, f"T3_cf{cf}_c{cut2}_w{wc}")
                    break
                else:
                    err = min(d, 65114 - d)
                    if err < best_close[0]:
                        best_close = (err, (cut2, cf, wc, d, len(hub)))
                        print(f"  close: err={err} d={d} cut2={cut2} cf={cf} wc={wc} hub={len(hub)}", flush=True)
            if best_hub is not None:
                break
        if best_hub is not None:
            break

    if best_hub is None:
        print("NO EXACT 0xBA8D HIT! best_close=", best_close, flush=True)
        return

    v27_hub, htag = best_hub
    # Verify V027_exact course27!
    load_snapshot(g, sn_l26)
    for p in v27_hub:
        g.step_game(p)
    assert s.level == 4 and s.area == 1 and s.rng == 0xBA8D, f"Bad L4A1: L={s.level}A{s.area} rng={hex(s.rng)}"
    for idx, p in enumerate(course27):
        g.step_game(p)
        if s.stars == 29 and s.level == 26 and s.area == 1 and s.action == 0x192B:
            v27_full = v27_hub + list(course27[: idx + 1])
            print(f"!!! V027_EXACT VERIFIED 29* L26A1 !!! tag={htag} v27_len={len(v27_full)} bbh={hex(read_save_stars_bytes(s)[5])} rng={hex(s.rng)} tot29={len(p27)+len(v27_full)}", flush=True)
            break
    else:
        print(f"course27 failed! st={s.stars} c={s.coins} L={s.level} act={hex(s.action)} bbh={hex(read_save_stars_bytes(s)[5])}", flush=True)
        return

    # Append remaining 4 BBH stars (0x8, 0x4, 0x20, 0x10)!
    rem_bits = [0x8, 0x4, 0x20, 0x10]
    sn29 = save_snapshot(g)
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
            full = p27 + v27_full + all_rem
            cs = read_save_stars_bytes(s)
            sf = jp_core.read_u32(s.base, jp_core.JP["gSaveBuffer"])
            print(f"\n*** FULL 33* M1 SOLVED WITH #346 V027_EXACT (0xBA8D)!! ***", flush=True)
            print(f"  frames={len(full)} (vs 40944: {len(full)-40944:+d}f LIVE!! vs US 38750: {len(full)-38750:+d}f)", flush=True)
            print(f"  bperm={[hex(x) for x in bperm]} stars={s.stars} L={s.level}A{s.area} act={hex(s.action)} rng={hex(s.rng)}", flush=True)
            print(f"  BoB={hex(cs[1])} WF={hex(cs[2])} CCM={hex(cs[4])} BBH={hex(cs[5])} sf={hex(sf)}", flush=True)
            out_p = os.path.join(ROOT, "runs/jp120_pass2/m1_33star_v027_exact.m64")
            jp_core.save_m64(out_p, hdr, full)
            fix_jp_m64_header(out_p)
            print("  SAVED:", out_p, flush=True)
            return
    print("Remaining 4 BBH stars failed on sn29!", flush=True)


if __name__ == "__main__":
    main()
