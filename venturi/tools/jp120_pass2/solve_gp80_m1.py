#!/usr/bin/env python3
"""Solve exact L4A1=0xBA8D using ZERO-displacement GP1_1 (80t each) at m1_to_a2[174]
(exact pos=(0,0,-172), face=0, cam=-3623 -> m1_to_a2[174:] replays 100% verbatim!)
and compile Frame-0 verified 33★ M1 (~40,200..40,450f, -500..-750f LIVE!)."""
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
from apply_v027_exact import _ensure_loaded, rng_dist, build_v027_from_l4a1, dial_v027_exact
import apply_v027_exact
import apply_v023_exact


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


def make_gp80(gen, sn174):
    """Build exact zero-disp 1x ground pound (80t) returning to ACT_IDLE."""
    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    load_snapshot(g, sn174)
    pos0 = s.pos
    r0 = s.rng
    seq = [jp_core.GamePad(jp_core.A_BTN, 0, 0), jp_core.NEUTRAL_PAD, jp_core.GamePad(jp_core.Z_TRIG, 0, 0)]
    for p in seq:
        g.step_game(p)
    for _ in range(70):
        if s.action == 0x0C400201 and abs(s.pos[0] - pos0[0]) < 0.5 and abs(s.pos[2] - pos0[2]) < 0.5:
            break
        g.step_game(jp_core.NEUTRAL_PAD)
        seq.append(jp_core.NEUTRAL_PAD)
    dt = rng_dist(r0, s.rng)
    print(f"GP1_1 verified: len={len(seq)}f, dt={dt}t, end_act={hex(s.action)}, pos={tuple(round(v,2) for v in s.pos)}", flush=True)
    return seq, dt


def main():
    _ensure_loaded()
    apply_v023_exact._ensure_loaded()
    course27 = build_v027_from_l4a1()
    act_sel = list(apply_v027_exact._ACT_SEL_PADS)

    hdr, f30 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/fast_30star_v026_us26.m64"))
    _, tail2 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/v019_w8_23star_tail2.m64"))
    _, tail = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/v019_w8_23star_tail.m64"))
    _, sp4 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/v019_w8_23star_sp4.m64"))
    _, m1 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_m1_star33.m64"))
    gen = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)

    bbh_sl = extract_bbh_slices(gen, m1)

    # Extract m1_to_a2 (L26A1 -> L4A2, 375f)
    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    for p in m1[:32156]:
        g.step_game(p)
    for i in range(32156, 32600):
        g.step_game(m1[i])
        if s.level == 4 and s.area == 2:
            m1_to_a2 = m1[32156 : i + 1]
            break

    # Extract f30_v23
    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    for p in f30[:30095]:
        g.step_game(p)
    for i in range(30095, 32350):
        g.step_game(f30[i])
        if s.stars == 27 and s.level == 26 and s.action == 0x192B:
            f30_v23 = f30[30095 : i + 1]
            break

    bob_slices = {"V20": f30[26954:28002], "V21": f30[28002:28836], "V22": f30[28836:30095]}

    # Generate candidate 23* L6A1 prefixes:
    # 1) tail2, tail, sp4 directly
    # 2) summit-wait variants of tail2, tail, sp4 right before S2 star grab (3026, 4500, -4608)
    cands_23 = []
    for name, src in [("tail2", tail2), ("tail", tail), ("sp4", sp4)]:
        g = gen.create_game()
        s = jp_core.FastState(g, jp_core.JP)
        for i, p in enumerate(src):
            g.step_game(p)
            if s.stars == 23 and s.level == 6 and s.action == 0x1926:
                cands_23.append((name, list(src[: i + 1]), save_snapshot(g), s.rng))
                print(f"Base {name}: f23={i+1} rng={hex(s.rng)} dist={rng_dist(s.rng, 0xBA8D)}", flush=True)
                break

    from gpu_matrix.compile_m1_v028 import steer_to
    seen_r23 = {c[3] for c in cands_23}
    for tag_src, src_pads in [("t2", tail2), ("t1", tail), ("sp4", sp4)]:
        g = gen.create_game()
        s = jp_core.FastState(g, jp_core.JP)
        summit_f = None
        for i, p in enumerate(src_pads):
            g.step_game(p)
            if summit_f is None and i > 27150 and s.level == 9 and s.stars == 22 and s.pos[0] > 2500.0 and s.pos[1] >= 4290.0 and s.pos[2] > -5100.0:
                summit_f = i + 1
                break
        if summit_f is None:
            continue
        settle = []
        for _ in range(25):
            if s.action == 0x0C400201:
                break
            g.step_game(jp_core.NEUTRAL_PAD)
            settle.append(jp_core.NEUTRAL_PAD)
        sn_idle_sum = save_snapshot(g)
        variants = [(f"w{w}", [jp_core.NEUTRAL_PAD] * w) for w in range(0, 85)]
        variants += [(f"Jw{w}", [jp_core.GamePad(jp_core.A_BTN, 0, 0)] * 2 + [jp_core.NEUTRAL_PAD] * (22 + w)) for w in range(0, 65)]
        variants += [(f"J4w{w}", [jp_core.GamePad(jp_core.A_BTN, 0, 0)] * 5 + [jp_core.NEUTRAL_PAD] * (26 + w)) for w in range(0, 50)]
        for vtag, vpre in variants:
            load_snapshot(g, sn_idle_sum)
            extra = list(settle) + list(vpre)
            for p in vpre:
                g.step_game(p)
            ok_s2 = False
            for f in range(240):
                if s.stars == 23 and s.level == 6 and s.action == 0x1926:
                    ok_s2 = True
                    break
                if s.stars >= 23:
                    p = jp_core.GamePad(jp_core.A_BTN if f % 2 == 0 else 0, 0, 0)
                else:
                    dx = 3026.0 - s.pos[0]
                    dz = -4608.0 - s.pos[2]
                    btn = jp_core.A_BTN if (dx * dx + dz * dz < 220 * 220 and f % 12 == 0) else 0
                    p = steer_to(s, 3026.0, -4608.0, btn=btn)
                g.step_game(p)
                extra.append(p)
            if ok_s2 and s.rng not in seen_r23:
                seen_r23.add(s.rng)
                cands_23.append((f"{tag_src}_{vtag}", list(src_pads[:summit_f]) + extra, save_snapshot(g), s.rng))
    cands_23.sort(key=lambda c: len(c[1]))
    print(f"Total distinct 23* L6A1 candidates: {len(cands_23)} (min={len(cands_23[0][1])}f max={len(cands_23[-1][1])}f)", flush=True)

    best = None
    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    g_chk = gen.create_game()
    s_chk = jp_core.FastState(g_chk, jp_core.JP)

    for cname, p23, sn23, r23 in cands_23:
        if best is not None and len(p23) + 3141 + 1979 + 419 + len(course27) >= best[0]:
            break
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
            d26 = rng_dist(r26, 0xBA8D)
            if d26 > 6500 or d26 < 2300:
                continue

            # Helper to test a V023 landing at L26A1 0x192b
            def check_l26_hit(v23_tag, v23_pads):
                nonlocal best
                d27 = rng_dist(s.rng, 0xBA8D)
                if not (230 <= d27 <= 250):
                    return
                # Live-verify exact 0-GP raw m1_to_a2 + act_sel -> L4A1 == 0xBA8D!
                sn_l26 = save_snapshot(g)
                load_snapshot(g_chk, sn_l26)
                hub_used = []
                ok_a2 = False
                for p in m1_to_a2:
                    g_chk.step_game(p)
                    hub_used.append(p)
                    if s_chk.level == 4 and s_chk.area == 2:
                        ok_a2 = True
                        break
                if not ok_a2:
                    return
                to_a2_len = len(hub_used)
                ok_a1 = False
                for p in act_sel:
                    g_chk.step_game(p)
                    hub_used.append(p)
                    if s_chk.level == 4 and s_chk.area == 1:
                        ok_a1 = True
                        break
                if ok_a1 and s_chk.rng == 0xBA8D:
                    tot29 = len(p23) + len(p_bob) + len(v23_pads) + len(hub_used) + len(course27)
                    print(f"!!! LIVE VERIFIED 0-GP BULLSEYE L4A1==0xBA8D !!! {cname} {perm} {v23_tag} v23={len(v23_pads)} d27={d27} hub={len(hub_used)} tot29={tot29}", flush=True)
                    if best is None or tot29 < best[0]:
                        best = (tot29, f"{cname}_{perm}_{v23_tag}_direct0", p23 + p_bob + v23_pads, hub_used + list(course27), list(m1_to_a2[:to_a2_len]))
                else:
                    print(f"  [near d27={d27}] {cname} {perm} {v23_tag} ok_a1={ok_a1} L={s_chk.level}A{s_chk.area} rng={hex(s_chk.rng)} (rem={rng_dist(s_chk.rng, 0xBA8D)})", flush=True)

            # Try 1: f30_v23
            load_snapshot(g, sn26)
            for idx, p in enumerate(f30_v23):
                g.step_game(p)
                if s.stars == 27 and s.level == 26 and s.action == 0x192B and (read_save_stars_bytes(s)[5] & 1):
                    check_l26_hit("f30_v23", list(f30_v23[: idx + 1]))
                    break

            # Try 2: v023_exact _PRE_CAGE[1:] + w=0..35 + _DIRECT_TO_L4 + _L4_COURSE (saves 210f!)
            load_snapshot(g, sn26)
            for p in apply_v023_exact._PRE_CAGE[1:]:
                g.step_game(p)
            sn_c = save_snapshot(g)
            for w in range(0, 36):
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
                        vp = list(apply_v023_exact._PRE_CAGE[1:]) + [jp_core.NEUTRAL_PAD] * w + list(apply_v023_exact._DIRECT_TO_L4[:uh]) + list(apply_v023_exact._L4_COURSE[: idx + 1])
                        check_l26_hit(f"v23e_w{w}", vp)
                        break

    if best is None:
        print("NO EXACT 0xBA8D BULLSEYE HIT FOUND!", flush=True)
        return

    tot29, tag, p27, v27_pads, to_a2 = best
    print(f"\n=== VERIFYING BEST 29* V027_EXACT: tot29={tot29} tag={tag} ===", flush=True)
    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    for p in p27:
        g.step_game(p)
    sn27 = save_snapshot(g)

    # Try mw = 0..7 zero-RNG neutral frames at L4A2 (before act_sel) in case remaining 4 BBH stars need gt%8 alignment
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
            print(f"  mw={mw} V027 verify FAILED! st={s.stars} c={s.coins} L={s.level} act={hex(s.action)} rng={hex(s.rng)}", flush=True)
            continue
        print(f"  mw={mw} VERIFIED 29* L26A1! v27_len={len(v27_used)} bbh={hex(read_save_stars_bytes(s)[5])} rng={hex(s.rng)} tot29={len(p27)+len(v27_used)}", flush=True)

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
                print(f"\n*** FULL 33* M1 SOLVED WITH #346 V027_EXACT (0xBA8D)!! ***", flush=True)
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
