#!/usr/bin/env python3
"""Solve exact L4A1 == 0xBA8D by +/-1..4 tick micro-edits inside m1_to_a2 on
the two already-found ultra-close candidates:
  A) t1_w40 ('V20','V22','V21') v23e_w0 (d27=235, -4 ticks, ~40,180f M1!)
  B) t2_w1  ('V20','V21','V22') f30_v23 (d27=240, +1 tick,  ~40,368f M1!)
and immediately verify + save full 33* M1."""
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
from gpu_matrix.compile_m1_v028 import steer_to
from apply_v027_exact import _ensure_loaded, rng_dist, build_v027_from_l4a1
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


def build_summit_variant(gen, src_pads, wait_w):
    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    summit_f = None
    for i, p in enumerate(src_pads):
        g.step_game(p)
        if summit_f is None and i > 27150 and s.level == 9 and s.stars == 22 and s.pos[0] > 2500.0 and s.pos[1] >= 4290.0 and s.pos[2] > -5100.0:
            summit_f = i + 1
            break
    extra = []
    for _ in range(25):
        if s.action == 0x0C400201:
            break
        g.step_game(jp_core.NEUTRAL_PAD)
        extra.append(jp_core.NEUTRAL_PAD)
    for _ in range(wait_w):
        g.step_game(jp_core.NEUTRAL_PAD)
        extra.append(jp_core.NEUTRAL_PAD)
    for f in range(240):
        if s.stars == 23 and s.level == 6 and s.action == 0x1926:
            return list(src_pads[:summit_f]) + extra, save_snapshot(g)
        if s.stars >= 23:
            p = jp_core.GamePad(jp_core.A_BTN if f % 2 == 0 else 0, 0, 0)
        else:
            dx = 3026.0 - s.pos[0]
            dz = -4608.0 - s.pos[2]
            btn = jp_core.A_BTN if (dx * dx + dz * dz < 220 * 220 and f % 12 == 0) else 0
            p = steer_to(s, 3026.0, -4608.0, btn=btn)
        g.step_game(p)
        extra.append(p)
    raise RuntimeError(f"Summit variant failed w={wait_w}")


def search_hub_micro(gen, sn27, m1_to_a2, act_sel, label):
    """Find a tiny edit in m1_to_a2 that still reaches L4A2 -> L4A1 with EXACT rng == 0xBA8D."""
    g = gen.create_game()
    s = jp_core.FastState(g, jp_core.JP)

    # Pre-snapshot every frame along m1_to_a2 so testing an edit at frame k only replays [k:]!
    load_snapshot(g, sn27)
    snaps = [save_snapshot(g)]
    for p in m1_to_a2:
        g.step_game(p)
        snaps.append(save_snapshot(g))
    n = len(m1_to_a2)

    def test_tail(k, tail_pads, tag):
        load_snapshot(g, snaps[k])
        used = []
        ok_a2 = False
        for p in tail_pads:
            g.step_game(p)
            used.append(p)
            if s.level == 4 and s.area == 2:
                ok_a2 = True
                break
        if not ok_a2:
            return None
        to_a2 = list(m1_to_a2[:k]) + used
        for p in act_sel:
            g.step_game(p)
            if s.level == 4 and s.area == 1:
                if s.rng == 0xBA8D:
                    print(f"  *** [{label}] EXACT 0xBA8D HIT!! tag={tag} to_a2={len(to_a2)}f ***", flush=True)
                    return to_a2, tag
                return None
        return None

    best = None

    # 1) Single-frame deletions (saves 1f!)
    for k in range(n):
        res = test_tail(k, m1_to_a2[k + 1 :] + [jp_core.NEUTRAL_PAD] * 5, f"del_{k}")
        if res is not None and (best is None or len(res[0]) < len(best[0])):
            best = res

    # 2) Single-frame neutral/stick/button tweak (0f overhead!)
    if best is None:
        for k in range(n):
            p0 = m1_to_a2[k]
            mods = [
                ("neut", jp_core.NEUTRAL_PAD),
                ("sx+2", jp_core.GamePad(p0.button, max(-128, min(127, p0.stick_x + 2)), p0.stick_y)),
                ("sx-2", jp_core.GamePad(p0.button, max(-128, min(127, p0.stick_x - 2)), p0.stick_y)),
                ("sy+2", jp_core.GamePad(p0.button, p0.stick_x, max(-128, min(127, p0.stick_y + 2)))),
                ("sy-2", jp_core.GamePad(p0.button, p0.stick_x, max(-128, min(127, p0.stick_y - 2)))),
                ("sx+8", jp_core.GamePad(p0.button, max(-128, min(127, p0.stick_x + 8)), p0.stick_y)),
                ("sx-8", jp_core.GamePad(p0.button, max(-128, min(127, p0.stick_x - 8)), p0.stick_y)),
                ("B", jp_core.GamePad(p0.button | jp_core.B_BTN, p0.stick_x, p0.stick_y)),
                ("Z", jp_core.GamePad(p0.button | jp_core.Z_TRIG, p0.stick_x, p0.stick_y)),
                ("A", jp_core.GamePad(p0.button | jp_core.A_BTN, p0.stick_x, p0.stick_y)),
            ]
            for mtag, mp in mods:
                res = test_tail(k, [mp] + list(m1_to_a2[k + 1 :]) + [jp_core.NEUTRAL_PAD] * 5, f"mod_{k}_{mtag}")
                if res is not None and (best is None or len(res[0]) < len(best[0])):
                    best = res
                    break
            if best is not None:
                break

    # 3) Single-frame / 2-frame neutral insert (+1..2f)
    if best is None:
        for ins in (1, 2, 3):
            for k in range(n):
                res = test_tail(k, [jp_core.NEUTRAL_PAD] * ins + list(m1_to_a2[k:]) + [jp_core.NEUTRAL_PAD] * 5, f"ins{ins}_{k}")
                if res is not None and (best is None or len(res[0]) < len(best[0])):
                    best = res
                    break
            if best is not None:
                break

    # 4) 2-frame deletions (-2f)
    if best is None:
        for k in range(0, n - 2):
            res = test_tail(k, m1_to_a2[k + 2 :] + [jp_core.NEUTRAL_PAD] * 5, f"del2_{k}")
            if res is not None and (best is None or len(res[0]) < len(best[0])):
                best = res
                break

    return best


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

    # Extract m1_to_a2 & f30_v23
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

    # Build the 2 candidates:
    candidates = []

    # Candidate A: t1_w40 ('V20','V22','V21') v23e_w0 (d27=235, ~40,180f M1!)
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
    print(f"Cand A (t1_w40 v23e_w0): len27={len(p23_a)+len(p_bob_a)+len(v23_a)} st={s.stars} rng={hex(s.rng)} d27={rng_dist(s.rng, 0xBA8D)}", flush=True)
    candidates.append(("A_t1_w40_v23e", p23_a + p_bob_a + v23_a, save_snapshot(g)))

    # Candidate B: t2_w1 ('V20','V21','V22') f30_v23 (d27=240, rem=1, ~40,368f M1!)
    p23_b, sn23_b = build_summit_variant(gen, tail2, 1)
    load_snapshot(g, sn23_b)
    p_bob_b = []
    for nm in ("V20", "V21", "V22"):
        for p in bob_slices[nm]:
            g.step_game(p)
        p_bob_b.extend(bob_slices[nm])
    v23_b = []
    for p in f30_v23:
        g.step_game(p)
        v23_b.append(p)
        if s.stars == 27 and s.level == 26 and s.action == 0x192B and (read_save_stars_bytes(s)[5] & 1):
            break
    print(f"Cand B (t2_w1 f30_v23): len27={len(p23_b)+len(p_bob_b)+len(v23_b)} st={s.stars} rng={hex(s.rng)} d27={rng_dist(s.rng, 0xBA8D)}", flush=True)
    candidates.append(("B_t2_w1_f30", p23_b + p_bob_b + v23_b, save_snapshot(g)))

    solved = []
    for label, p27, sn27 in candidates:
        res = search_hub_micro(gen, sn27, m1_to_a2, act_sel, label)
        if res is None:
            print(f"  [{label}] no single-frame hub micro-edit hit 0xBA8D", flush=True)
            continue
        to_a2, tag = res
        # Verify V027_exact + remaining 4 BBH stars!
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
            found_m1 = False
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
                    solved.append((len(full), label, tag, full))
                    found_m1 = True
                    break
            if found_m1:
                break

    if solved:
        solved.sort(key=lambda x: x[0])
        best_len, best_lbl, best_tag, best_full = solved[0]
        out_p = os.path.join(ROOT, "runs/jp120_pass2/m1_33star_v027_exact.m64")
        jp_core.save_m64(out_p, hdr, best_full)
        fix_jp_m64_header(out_p)
        print(f"\nSAVED BEST M1 ({best_len}f, {best_lbl}/{best_tag}): {out_p}", flush=True)
    else:
        print("\nNO SOLUTION FOUND YET.", flush=True)


if __name__ == "__main__":
    main()
