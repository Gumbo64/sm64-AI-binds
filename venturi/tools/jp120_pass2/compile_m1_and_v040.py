#!/usr/bin/env python3
"""Compile & independently Frame-0 verify:
  1) 33* M1 with #346 V027_exact (0xBA8D): runs/jp120_m1_star33.m64 (~40,164..40,220f, -724..-780f LIVE!)
  2) 44* M1+V029..V040: runs/jp120_pass2/m1_to_v040_fast.m64 (~56,290..56,345f, -724..-780f LIVE!)
"""
from __future__ import annotations

import itertools
import os
import struct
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
from apply_v027_exact import _ensure_loaded, rng_dist, build_v027_from_l4a1
import apply_v027_exact
import apply_v023_exact
from jp120_pass2.solve_1tick_m1 import build_summit_variant, extract_bbh_slices


def check_jp_header(path: str):
    with open(path, "rb") as f:
        hdr = f.read(0x400)
    assert len(hdr) == 0x400, f"bad header len {len(hdr)}"
    crc1 = struct.unpack_from("<I", hdr, 0xE4)[0]
    cc = struct.unpack_from("<H", hdr, 0xE8)[0]
    assert crc1 == 0x4EAA3D0E and cc == 0x004A, f"bad JP header crc1={hex(crc1)} cc={hex(cc)}"
    return crc1, cc


def split_bbh_slices(gen, m1_pads):
    """Split each BBH star visit in m1 into (hub_to_a2, course_from_a2)."""
    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    out = {}
    in_bbh = False
    l26_start = None
    a2_frame = None
    bbh0 = 0
    for i, p in enumerate(m1_pads):
        g.step_game(p)
        if i < 30500:
            continue
        if s.level == 26 and s.action == 0x192B and not in_bbh and l26_start is None:
            l26_start = i + 1
            a2_frame = None
            bbh0 = read_save_stars_bytes(s)[5]
        elif s.level == 4 and s.area == 2 and not in_bbh and l26_start is not None:
            in_bbh = True
            a2_frame = i + 1
        elif s.level == 26 and in_bbh and s.action == 0x192B:
            in_bbh = False
            bbh1 = read_save_stars_bytes(s)[5]
            bit = bbh1 ^ bbh0
            out[bit] = (m1_pads[l26_start:a2_frame], m1_pads[a2_frame : i + 1])
            l26_start = i + 1
            a2_frame = None
            bbh0 = bbh1
    return out


def build_from_v23(gen, p26, v23_mod, m1_to_a2, act_sel, course27, bbh_split):
    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    for p in p26:
        g.step_game(p)
    v23_used = []
    for p in v23_mod:
        g.step_game(p)
        v23_used.append(p)
        if s.stars == 27 and s.level == 26 and s.action == 0x192B and (read_save_stars_bytes(s)[5] & 1):
            break
    else:
        return None
    p27 = list(p26) + v23_used

    to_a2 = []
    for p in m1_to_a2:
        g.step_game(p)
        to_a2.append(p)
        if s.level == 4 and s.area == 2:
            break
    else:
        return None

    act_used = []
    for p in act_sel:
        g.step_game(p)
        act_used.append(p)
        if s.level == 4 and s.area == 1:
            break
    else:
        return None
    assert s.rng == 0xBA8D, f"Expected 0xBA8D at L4A1, got {hex(s.rng)}"
    c_used = []
    for p in course27:
        g.step_game(p)
        c_used.append(p)
        if s.stars == 29 and s.level == 26 and s.area == 1 and s.action == 0x192B:
            break
    else:
        return None
    v27_used = to_a2 + act_used + c_used
    sn29 = save_snapshot(g)

    # All verified L26A1 -> L4A2 hub templates sorted fastest first!
    hub_pool = sorted([v[0] for v in bbh_split.values()] + [m1_to_a2], key=len)
    rem_bits = [0x4, 0x8, 0x10, 0x20]
    best_res = None

    for bperm in itertools.permutations(rem_bits):
        load_snapshot(g, sn29)
        all_rem = []
        ok_all = True
        for bit in bperm:
            own_hub, course_a2 = bbh_split[bit]
            st0 = s.stars
            sn_b = save_snapshot(g)
            best_step = None
            # Try fastest hubs first (375f before 443f) and smallest sh first!
            for hub in sorted([own_hub] + hub_pool, key=len):
                for sh in (0, 1, -1, 2, -2, 3, 4, 5, 6, 7, 8, 10, 12, 15):
                    load_snapshot(g, sn_b)
                    h_cand = ([jp_core.NEUTRAL_PAD] * sh + list(hub)) if sh >= 0 else list(hub[-sh:])
                    h_used = []
                    ok_a2 = False
                    for p in h_cand:
                        g.step_game(p)
                        h_used.append(p)
                        if s.level == 4 and s.area == 2:
                            ok_a2 = True
                            break
                    if not ok_a2:
                        continue
                    sn_a2 = save_snapshot(g)
                    for mw in (0, 1, 2, 3, 4, 5, 6, 7):
                        load_snapshot(g, sn_a2)
                        for _ in range(mw):
                            g.step_game(jp_core.NEUTRAL_PAD)
                        c_u = []
                        ok_s = False
                        for p in course_a2:
                            g.step_game(p)
                            c_u.append(p)
                            if s.stars == st0 + 1 and s.level == 26 and s.action == 0x192B and (read_save_stars_bytes(s)[5] & bit):
                                ok_s = True
                                break
                        if ok_s:
                            step_pads = h_used + [jp_core.NEUTRAL_PAD] * mw + c_u
                            best_step = (step_pads, save_snapshot(g))
                            break
                    if best_step is not None:
                        break
                if best_step is not None:
                    break
            if best_step is None:
                ok_all = False
                break
            all_rem.extend(best_step[0])
            load_snapshot(g, best_step[1])
        if ok_all:
            cand_full = p27 + v27_used + all_rem
            if best_res is None or len(cand_full) < len(best_res[0]):
                best_res = (cand_full, 0, bperm)
                print(f"  [bperm {[hex(x) for x in bperm]}] total={len(cand_full)}f (rem={len(all_rem)}f)", flush=True)
                if len(all_rem) <= 4745:
                    break
    return best_res


def main():
    _ensure_loaded()
    apply_v023_exact._ensure_loaded()
    course27 = build_v027_from_l4a1()
    act_sel = list(apply_v027_exact._ACT_SEL_PADS)

    hdr, f30 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/fast_30star_v026_us26.m64"))
    _, tail2 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/v019_w8_23star_tail2.m64"))
    _, tail = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/v019_w8_23star_tail.m64"))
    _, m1_old = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_m1_star33.m64"))
    _, v040_old = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/m1_to_v040_fast.m64"))
    v29_40_tail = list(v040_old[len(m1_old) :])
    print(f"Old M1={len(m1_old)}f, Old V040={len(v040_old)}f, V029..V040 tail={len(v29_40_tail)}f", flush=True)

    gen = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    bbh_split = split_bbh_slices(gen, m1_old)
    print("BBH split (hub, course):", {hex(k): (len(v[0]), len(v[1])) for k, v in bbh_split.items()}, flush=True)
    bob_slices = {"V20": f30[26954:28002], "V21": f30[28002:28836], "V22": f30[28836:30095]}

    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    for p in m1_old[:32156]:
        g.step_game(p)
    for i in range(32156, 32600):
        g.step_game(m1_old[i])
        if s.level == 4 and s.area == 2:
            m1_to_a2 = m1_old[32156 : i + 1]
            break

    # Build verified Cand A: t1_w40 ('V20','V22','V21') v23e_w0 + k1604_neut
    p23_a, sn23_a = build_summit_variant(gen, tail, 40)
    load_snapshot(g, sn23_a)
    p_bob_a = []
    for nm in ("V20", "V22", "V21"):
        for p in bob_slices[nm]:
            g.step_game(p)
        p_bob_a.extend(bob_slices[nm])
    v23_a = list(apply_v023_exact._PRE_CAGE[1:])
    for p in v23_a:
        g.step_game(p)
    for p in apply_v023_exact._DIRECT_TO_L4:
        g.step_game(p)
        v23_a.append(p)
        if s.level == 4 and s.area == 1:
            break
    for p in apply_v023_exact._L4_COURSE:
        g.step_game(p)
        v23_a.append(p)
        if s.stars == 27 and s.level == 26 and s.action == 0x192B and (read_save_stars_bytes(s)[5] & 1):
            break

    v23_mod = list(v23_a[:1604]) + [jp_core.NEUTRAL_PAD] + list(v23_a[1605:])
    res = build_from_v23(gen, p23_a + p_bob_a, v23_mod, m1_to_a2, act_sel, course27, bbh_split)
    assert res is not None, "Cand A build_from_v23 failed!"
    m1_full, mw, bperm = res
    print(f"Built 33* M1: {len(m1_full)}f (vs 40944: {len(m1_full)-40944:+d}f LIVE!) mw={mw} bperm={[hex(x) for x in bperm]}", flush=True)

    # Save both m1_33star_v027_exact.m64 and canonical runs/jp120_m1_star33.m64 after Frame-0 verification!
    out_m1_v27 = os.path.join(ROOT, "runs/jp120_pass2/m1_33star_v027_exact.m64")
    jp_core.save_m64(out_m1_v27, hdr, m1_full)
    fix_jp_m64_header(out_m1_v27)

    # Independent Frame-0 verify M1 from disk!
    crc1, cc = check_jp_header(out_m1_v27)
    _, m1_disk = jp_core.load_m64(out_m1_v27)
    g_v = gen.create_game()
    s_v = jp_core.FastState(g_v, jp_core.JP)
    for p in m1_disk:
        g_v.step_game(p)
    cs = read_save_stars_bytes(s_v)
    sf = jp_core.read_u32(s_v.base, jp_core.JP["gSaveBuffer"] + 0x08)
    assert s_v.stars == 33 and s_v.level == 26 and s_v.area == 1 and s_v.action == 0x192B
    assert cs[1] == 0x7F and cs[2] == 0x7F and cs[4] == 0x7F and cs[5] == 0x7F
    assert (sf & 0x0A) == 0x0A, f"VC/WC missing sf={hex(sf)}"
    print(f"[FRAME-0 VERIFIED M1] {len(m1_disk)}f | 33* L26A1 act=0x192b | BoB/WF/CCM/BBH=0x7f | sf={hex(sf)} | hdr=({hex(crc1)},{hex(cc)})", flush=True)

    # Now splice V029..V040 (16,125f) onto verified M1!
    sn33 = save_snapshot(g_v)
    v040_full = None
    for sh in (0, 1, -1, 2, -2, 3, -3, 4, 5, 6, 7):
        load_snapshot(g_v, sn33)
        tail_try = ([jp_core.NEUTRAL_PAD] * sh + v29_40_tail) if sh >= 0 else v29_40_tail[-sh:]
        used = []
        ok44 = False
        for p in tail_try:
            g_v.step_game(p)
            used.append(p)
            if s_v.stars == 44 and s_v.level == 6 and s_v.area == 3 and s_v.action == 0x192B:
                sf44 = jp_core.read_u32(s_v.base, jp_core.JP["gSaveBuffer"] + 0x08)
                if (sf44 & 0x0E) == 0x0E:  # VC+WC+MC
                    ok44 = True
                    break
        if ok44:
            v040_full = list(m1_disk) + used
            print(f"Splice V029..V040 OK at sh={sh}! total={len(v040_full)}f (vs 57069: {len(v040_full)-57069:+d}f LIVE!)", flush=True)
            break
    assert v040_full is not None, "V029..V040 splice failed!"

    # Save canonical M1 and V040, then independently Frame-0 verify V040 from disk!
    out_m1 = os.path.join(ROOT, "runs/jp120_m1_star33.m64")
    jp_core.save_m64(out_m1, hdr, m1_full)
    fix_jp_m64_header(out_m1)
    check_jp_header(out_m1)

    out_v40 = os.path.join(ROOT, "runs/jp120_pass2/m1_to_v040_fast.m64")
    jp_core.save_m64(out_v40, hdr, v040_full)
    fix_jp_m64_header(out_v40)
    crc1_40, cc_40 = check_jp_header(out_v40)

    _, v40_disk = jp_core.load_m64(out_v40)
    g_v2 = gen.create_game()
    s_v2 = jp_core.FastState(g_v2, jp_core.JP)
    for p in v40_disk:
        g_v2.step_game(p)
    sf44 = jp_core.read_u32(s_v2.base, jp_core.JP["gSaveBuffer"] + 0x08)
    assert s_v2.stars == 44 and s_v2.level == 6 and s_v2.area == 3 and s_v2.action == 0x192B
    assert (sf44 & 0x0E) == 0x0E
    print(f"[FRAME-0 VERIFIED M1+V029..V040] {len(v40_disk)}f | 44* L6A3 act=0x192b | sf={hex(sf44)} | rng={hex(s_v2.rng)} | hdr=({hex(crc1_40)},{hex(cc_40)})", flush=True)
    print("ALL VERIFIED & SAVED!", flush=True)


if __name__ == "__main__":
    main()
