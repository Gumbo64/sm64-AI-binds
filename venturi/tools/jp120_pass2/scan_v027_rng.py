#!/usr/bin/env python3
"""4T scan of cheap L26A1 Courtyard RNG nudges into V027 course_pads (2,474f) on top of 35,720f V023_exact + BBH."""
import json
import multiprocessing as mp
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "runs/old_star_opt/scout-2/v023_exact_rng"))
sys.path.insert(0, os.path.join(ROOT, "runs/old_star_opt/scout-3/v027_exact_rng"))
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.compile_3f_bits import select_act_and_enter
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import load_snapshot, save_snapshot
from jp120_pass2.compile_m1_master import extract_bbh_parts, verify_m1_frame0
import apply_v023_exact as a23

with open(os.path.join(ROOT, "runs/old_star_opt/scout-3/v027_exact_rng/v027_exact_rng_package.json")) as f:
    PKG = json.load(f)
COURSE_PADS = [jp_core.GamePad(*t) for t in PKG["course_pads"]]
BASE_HUB = [jp_core.GamePad(*t) for t in PKG["dials_by_ticks"]["235"]["hub_pads"]]

# Build base 30* state (v19s2 + BoB(22,20,21) + V023_exact + V25 + V24 + V26 -> 30*, bbh=0x2d, leaving V28 for after V27!)
def build_30star_prefix():
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    hdr, v19s2 = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-2/v019_bob_100c_s2_welded_fast.m64"))
    _, f30 = jp_core.load_m64(os.path.join(ROOT, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    _, f30u = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/fast_30star_v026_us26.m64"))
    _, us_pads = jp_core.load_m64("/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64")
    bob_raw = {20: list(f30[26954:28002]), 21: list(f30[28002:28836]), 22: list(f30[28836:30095])}
    parts, _ = extract_bbh_parts(gen_jp, us_pads)
    us26_full = list(f30u[34798:35811])
    hub_cands = [list(f30[32284:32659])] + [list(parts[v][1]) for v in (24, 25, 26, 28)]

    g = gen_jp.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    p_bob = bob_raw[22] + bob_raw[20] + bob_raw[21]
    for p in list(v19s2) + p_bob[:-1]:
        g.step_game(p)
    mem22 = jp_core.dump_mutable(gen_jp, g)
    ok23, p23, m23 = a23.dial_v023_from_l6a1(gen_jp, mem22, max_extra_f=250)
    assert ok23
    pads = list(v19s2) + p_bob[:-1] + list(p23)
    for p in p23:
        g.step_game(p)

    def enter_hub():
        sn = save_snapshot(g)
        for h0 in hub_cands:
            load_snapshot(g, sn)
            out = []
            for p in h0:
                g.step_game(p); out.append(p)
                if s.level == 4: return out
            for _ in range(40):
                g.step_game(jp_core.NEUTRAL_PAD); out.append(jp_core.NEUTRAL_PAD)
                if s.level == 4: return out
        return None

    def do_star(vi):
        st0 = int(s.stars)
        tact, _, a1 = parts[vi]
        t_pads = us26_full if vi == 26 else a1
        hub_out = enter_hub()
        sn_l4 = save_snapshot(g)
        for w in range(0, 25):
            load_snapshot(g, sn_l4)
            wp = [jp_core.NEUTRAL_PAD] * w
            for p in wp: g.step_game(p)
            sel = select_act_and_enter(g, s, 4, tact)
            if sel is None: continue
            for p in t_pads: g.step_game(p)
            if s.level == 26 and s.stars == st0 + 1:
                return hub_out + wp + list(sel) + list(t_pads)
        raise RuntimeError(f"Failed V{vi}")

    for vi in (25, 28, 26):
        pads.extend(do_star(vi))
    return hdr, pads, save_snapshot(g), int(s.rng), int(s.stars), int(s.course_stars[4])


_SN30 = None


def _worker(args):
    chunk, sn30 = args
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    g = gen_jp.create_game()
    s = jp_core.FastState(g, jp_core.JP)

    # Find exact frame where Mario is on ground idle in BASE_HUB (before walking to cage!)
    load_snapshot(g, sn30)
    f_ground = None
    for i, p in enumerate(BASE_HUB):
        g.step_game(p)
        if s.action == 0x0C400201 and i < 120:
            f_ground = i + 1
            break
    if f_ground is None:
        # Check first grounded idle/walk frame after landing (i~30..70)
        load_snapshot(g, sn30)
        for i, p in enumerate(BASE_HUB[:120]):
            g.step_game(p)
            if (s.action & 0x00000800) == 0 and i > 20:
                f_ground = i + 1
                break

    load_snapshot(g, sn30)
    for p in BASE_HUB[:f_ground]:
        g.step_game(p)
    sn_g = save_snapshot(g)

    hits = []
    best = (0, None)
    seen = set()
    for tag, pre_t, hub_key in chunk:
        if hub_key is not None:
            load_snapshot(g, sn30)
            hp = [jp_core.GamePad(*t) for t in PKG["dials_by_ticks"][hub_key]["hub_pads"]]
            for p in hp:
                g.step_game(p)
            extra_f = len(hp) - len(BASE_HUB)
            full_hp = hp
        else:
            load_snapshot(g, sn_g)
            ins = [jp_core.GamePad(*t) for t in pre_t]
            for p in ins:
                g.step_game(p)
            for p in BASE_HUB[f_ground:]:
                g.step_game(p)
            extra_f = len(ins)
            full_hp = BASE_HUB[:f_ground] + ins + BASE_HUB[f_ground:]
        if s.level != 4:
            continue
        r_ent = int(s.rng)
        if r_ent in seen:
            continue
        seen.add(r_ent)
        for i, p in enumerate(COURSE_PADS):
            g.step_game(p)
            if i == 1000 and s.coins < 24:
                break
            if i == 1650 and s.coins < 58:
                break
        c = int(s.coins)
        if c > best[0]:
            best = (c, (tag, extra_f, f"0x{r_ent:04x}", int(s.stars), int(s.level)))
        if s.level == 26 and s.stars == 32 and (s.course_stars[4] & 0x42) == 0x42:
            hits.append((extra_f, tag, r_ent, int(s.rng), [(p.button, p.stick_x, p.stick_y) for p in full_hp]))
    return hits, best, len(seen)


def main():
    t0 = time.time()
    hdr, pads30, sn30, r30, st30, bbh30 = build_30star_prefix()
    print(f"[{time.time()-t0:.1f}s] Built 30* prefix: len={len(pads30)}f st={st30} bbh=0x{bbh30:02x} rng=0x{r30:04x}", flush=True)

    cands = []
    # 1. All 82 pre-verified Courtyard hub dials from package
    for tk in sorted(PKG["dials_by_ticks"].keys(), key=int):
        cands.append((f"pkg_{tk}", [], tk))
    # 2. Neutral waits w=1..200 at f_ground
    for w in range(1, 200):
        cands.append((f"w{w}", [(0, 0, 0)] * w, None))
    # 3. Crouch-Z waits + jumps + punches at f_ground (burns different RNG trajectories!)
    for w in range(1, 80):
        cands.append((f"z{w}", [(0x2000, 0, 0)] * w, None))
    for w0 in (0, 3, 7, 12, 18, 25):
        for w1 in range(16, 48, 2):
            cands.append((f"w{w0}_a_w{w1}", [(0, 0, 0)] * w0 + [(0x8000, 0, 0)] + [(0, 0, 0)] * w1, None))
        for w1 in range(10, 42, 2):
            cands.append((f"w{w0}_b_w{w1}", [(0, 0, 0)] * w0 + [(0x4000, 0, 0)] + [(0, 0, 0)] * w1, None))

    chunks = [(cands[i::4], sn30) for i in range(4)]
    ctx = mp.get_context("spawn")
    with ctx.Pool(4) as pool:
        res = pool.map(_worker, chunks)

    all_hits = []
    best = (0, None)
    tot_u = 0
    for h, b, u in res:
        all_hits.extend(h)
        tot_u += u
        if b[0] > best[0]:
            best = b
    all_hits.sort(key=lambda x: x[0])
    print(f"[{time.time()-t0:.1f}s] Scanned {len(cands)} cands ({tot_u} unique L4A1 RNGs) -> V027 HITS={len(all_hits)}, best={best}", flush=True)
    for h in all_hits[:5]:
        print(f"  HIT: extra_f={h[0]} tag={h[1]} r_ent=0x{h[2]:04x} r_exit=0x{h[3]:04x}", flush=True)


if __name__ == "__main__":
    main()
