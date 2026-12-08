#!/usr/bin/env python3
"""Micro-edit the tail of V023 (last 400f before star grab) on Cand A (d27=235, ~40,190f)
and Cand B (d27=240, ~40,368f) to hit EXACT d27==239 -> live-verified L4A1==0xBA8D ->
V027_exact (29*) -> remaining 4 BBH stars -> Frame-0 verified 33* M1!"""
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
from apply_v027_exact import _ensure_loaded, rng_dist, build_v027_from_l4a1
import apply_v027_exact
import apply_v023_exact
from jp120_pass2.solve_1tick_m1 import build_summit_variant, extract_bbh_slices


def search_v23_tail(gen, sn26, v23_pads, m1_to_a2, act_sel, label):
    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)

    # Find exact star-grab frame inside v23_pads
    load_snapshot(g, sn26)
    grab_f = None
    snaps = {}
    n = len(v23_pads)
    for i, p in enumerate(v23_pads):
        if i >= max(0, n - 700):
            snaps[i] = save_snapshot(g)
        g.step_game(p)
        if grab_f is None and s.stars == 27:
            grab_f = i
    print(f"[{label}] v23_len={n} grab_f={grab_f} base_d27={rng_dist(s.rng, 0xBA8D)}", flush=True)

    start_k = max(0, (grab_f or n) - 450)
    end_k = min(n, (grab_f or n) + 15)

    def try_edit(k, tail_pads, tag):
        load_snapshot(g, snaps[k])
        used = []
        ok_l26 = False
        for p in tail_pads:
            g.step_game(p)
            used.append(p)
            if s.stars == 27 and s.level == 26 and s.action == 0x192B and (read_save_stars_bytes(s)[5] & 1):
                ok_l26 = True
                break
        if not ok_l26:
            return None
        d27 = rng_dist(s.rng, 0xBA8D)
        if d27 != 239:
            return None
        sn27 = save_snapshot(g)
        # Live-verify m1_to_a2 + act_sel -> L4A1 == 0xBA8D!
        to_a2 = []
        ok_a2 = False
        for p in m1_to_a2:
            g.step_game(p)
            to_a2.append(p)
            if s.level == 4 and s.area == 2:
                ok_a2 = True
                break
        if not ok_a2:
            return None
        for p in act_sel:
            g.step_game(p)
            if s.level == 4 and s.area == 1:
                if s.rng == 0xBA8D:
                    new_v23 = list(v23_pads[:k]) + used
                    print(f"  *** [{label}] LIVE VERIFIED L4A1==0xBA8D!! tag={tag} v23={len(new_v23)}f (delta={len(new_v23)-n:+d}f) ***", flush=True)
                    return new_v23, sn27, to_a2, tag
                return None
        return None

    # Sweep from end_k backwards (closest to star grab = fastest to test!)
    for k in range(end_k - 1, start_k - 1, -1):
        if k not in snaps:
            continue
        p0 = v23_pads[k]
        # 1) delete 1f (-1f), 0f tweaks, insert 1f (+1f)
        cands = [
            ("del1", list(v23_pads[k + 1 :]) + [jp_core.NEUTRAL_PAD] * 6),
            ("neut", [jp_core.NEUTRAL_PAD] + list(v23_pads[k + 1 :]) + [jp_core.NEUTRAL_PAD] * 6),
            ("sx+4", [jp_core.GamePad(p0.button, max(-128, min(127, p0.stick_x + 4)), p0.stick_y)] + list(v23_pads[k + 1 :]) + [jp_core.NEUTRAL_PAD] * 6),
            ("sx-4", [jp_core.GamePad(p0.button, max(-128, min(127, p0.stick_x - 4)), p0.stick_y)] + list(v23_pads[k + 1 :]) + [jp_core.NEUTRAL_PAD] * 6),
            ("sy+4", [jp_core.GamePad(p0.button, p0.stick_x, max(-128, min(127, p0.stick_y + 4)))] + list(v23_pads[k + 1 :]) + [jp_core.NEUTRAL_PAD] * 6),
            ("sy-4", [jp_core.GamePad(p0.button, p0.stick_x, max(-128, min(127, p0.stick_y - 4)))] + list(v23_pads[k + 1 :]) + [jp_core.NEUTRAL_PAD] * 6),
            ("sx+12", [jp_core.GamePad(p0.button, max(-128, min(127, p0.stick_x + 12)), p0.stick_y)] + list(v23_pads[k + 1 :]) + [jp_core.NEUTRAL_PAD] * 6),
            ("sx-12", [jp_core.GamePad(p0.button, max(-128, min(127, p0.stick_x - 12)), p0.stick_y)] + list(v23_pads[k + 1 :]) + [jp_core.NEUTRAL_PAD] * 6),
            ("ins1", [jp_core.NEUTRAL_PAD] + list(v23_pads[k:]) + [jp_core.NEUTRAL_PAD] * 6),
        ]
        for mtag, tp in cands:
            res = try_edit(k, tp, f"k{k}_{mtag}")
            if res is not None:
                return res
    return None


def main():
    _ensure_loaded()
    apply_v023_exact._ensure_loaded()
    course27 = build_v027_from_l4a1()
    act_sel = list(apply_v027_exact._ACT_SEL_PADS)

    hdr, f30 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/fast_30star_v026_us26.m64"))
    _, tail2 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/v019_w8_23star_tail2.m64"))
    _, tail = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/v019_w8_23star_tail.m64"))
    _, m1 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_m1_star33.m64"))
    gen = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)

    bbh_sl = extract_bbh_slices(gen, m1)
    bob_slices = {"V20": f30[26954:28002], "V21": f30[28002:28836], "V22": f30[28836:30095]}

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

    # Cand A: t1_w40 ('V20','V22','V21') v23e_w0 (len27=32583 -> ~40,220f M1!)
    p23_a, sn23_a = build_summit_variant(gen, tail, 40)
    load_snapshot(g, sn23_a)
    p_bob_a = []
    for nm in ("V20", "V22", "V21"):
        for p in bob_slices[nm]:
            g.step_game(p)
        p_bob_a.extend(bob_slices[nm])
    sn26_a = save_snapshot(g)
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

    # Cand B: t2_w1 ('V20','V21','V22') f30_v23 (len27=32751 -> ~40,388f M1!)
    p23_b, sn23_b = build_summit_variant(gen, tail2, 1)
    load_snapshot(g, sn23_b)
    p_bob_b = []
    for nm in ("V20", "V21", "V22"):
        for p in bob_slices[nm]:
            g.step_game(p)
        p_bob_b.extend(bob_slices[nm])
    sn26_b = save_snapshot(g)
    v23_b = []
    for p in f30_v23:
        g.step_game(p)
        v23_b.append(p)
        if s.stars == 27 and s.level == 26 and s.action == 0x192B and (read_save_stars_bytes(s)[5] & 1):
            break

    for label, p26, sn26, v23_pads in [
        ("A_t1_w40_v23e", p23_a + p_bob_a, sn26_a, v23_a),
        ("B_t2_w1_f30", p23_b + p_bob_b, sn26_b, v23_b),
    ]:
        res = search_v23_tail(gen, sn26, v23_pads, m1_to_a2, act_sel, label)
        if res is None:
            print(f"  [{label}] no hit in tail sweep.", flush=True)
            continue
        new_v23, sn27, to_a2, tag = res
        p27 = p26 + new_v23

        rem_bits = [0x8, 0x4, 0x20, 0x10]
        for mw in range(8):
            load_snapshot(g, sn27)
            cand_v27 = list(to_a2) + [jp_core.NEUTRAL_PAD] * mw + list(act_sel) + list(course27)
            v27_used = []
            ok29 = False
            for p in cand_v27:
                g.step_game(p)
                v27_used.append(p)
                if s.stars == 29 and s.level == 26 and s.area == 1 and s.action == 0x192B:
                    ok29 = True
                    break
            if not ok29:
                continue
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
                    full = p27 + v27_used + all_rem
                    cs = read_save_stars_bytes(s)
                    sf = jp_core.read_u32(s.base, jp_core.JP["gSaveBuffer"])
                    print(f"\n*** [{label} / {tag}] FULL 33* M1 SOLVED!! ***", flush=True)
                    print(f"  frames={len(full)} (vs 40944: {len(full)-40944:+d}f LIVE!! vs US 38750: {len(full)-38750:+d}f)", flush=True)
                    print(f"  mw={mw} bperm={[hex(x) for x in bperm]} stars={s.stars} L={s.level}A{s.area} act={hex(s.action)} rng={hex(s.rng)}", flush=True)
                    print(f"  BoB={hex(cs[1])} WF={hex(cs[2])} CCM={hex(cs[4])} BBH={hex(cs[5])} sf={hex(sf)}", flush=True)
                    out_p = os.path.join(ROOT, "runs/jp120_pass2/m1_33star_v027_exact.m64")
                    jp_core.save_m64(out_p, hdr, full)
                    fix_jp_m64_header(out_p)
                    print("  SAVED:", out_p, flush=True)
                    return


if __name__ == "__main__":
    main()
