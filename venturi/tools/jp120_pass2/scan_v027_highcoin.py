#!/usr/bin/env python3
"""4T fast scan of cheap L26A1 Courtyard hub variants on prefix_30star_bbh2d.m64 (35,697f)
to maximize coins at i=1800 (Merry-Go-Round entry) & cmax in V027 course_pads (2,474f)."""
import json
import multiprocessing as mp
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools"))
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.state_hash import load_snapshot, save_snapshot


def _worker(args):
    chunk, sn30, course_t = args
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    g = gen_jp.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    course = [jp_core.GamePad(*t) for t in course_t]

    seen = set()
    out = []
    for tag, hp_t in chunk:
        load_snapshot(g, sn30)
        for t in hp_t:
            g.step_game(jp_core.GamePad(*t))
        if s.level != 4 or s.area != 1 or s.act != 2:
            continue
        r0 = int(s.rng)
        if r0 in seen:
            continue
        seen.add(r0)
        c1800 = 0
        cmax = 0
        stmax = 30
        for i, p in enumerate(course):
            g.step_game(p)
            if i == 1800:
                c1800 = int(s.coins)
            if s.coins > cmax:
                cmax = int(s.coins)
            if s.stars > stmax:
                stmax = int(s.stars)
        out.append((c1800, cmax, stmax, -len(hp_t), tag, f"0x{r0:04x}", int(s.level), int(s.stars)))
    return out


def main():
    t0 = time.time()
    pkg27 = json.load(open(os.path.join(ROOT, "runs/old_star_opt/scout-3/v027_exact_rng/v027_exact_rng_package.json")))
    course_t = pkg27["course_pads"]
    base_t = pkg27["dials_by_ticks"]["235"]["hub_pads"]

    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    _, p30 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/prefix_30star_bbh2d.m64"))
    g = gen_jp.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    for p in p30:
        g.step_game(p)
    sn30 = save_snapshot(g)

    # Check exact ACT_IDLE frames in base_t (around 158)
    load_snapshot(g, sn30)
    idle_f = 158
    for i, t in enumerate(base_t[:220]):
        g.step_game(jp_core.GamePad(*t))
        if s.action == 0x0C400201 and i >= 120:
            idle_f = i + 1
            break
    print(f"p30={len(p30)}f idle_f={idle_f} base_hub={len(base_t)}f", flush=True)

    cands = []
    # 1. All 82 pre-verified dials
    for k, v in pkg27["dials_by_ticks"].items():
        cands.append((f"dial_{k}", v["hub_pads"]))
    # 2. Neutral waits w=1..120 at idle_f (AND at 158)
    for w in range(1, 120):
        cands.append((f"w{w}", base_t[:idle_f] + [(0, 0, 0)] * w + base_t[idle_f:]))
    # 3. Cheap in-place actions at idle_f (Z crouch, B punch, A jump, GP + waits)
    for k in (1, 3, 6, 10, 15, 22):
        for w in range(0, 35, 3):
            cands.append((f"z{k}_w{w}", base_t[:idle_f] + [(0x2000, 0, 0)] * k + [(0, 0, 0)] * w + base_t[idle_f:]))
    for w0 in (0, 2, 5, 9, 14, 20):
        for w1 in range(15, 45, 3):
            cands.append((f"w{w0}_b_w{w1}", base_t[:idle_f] + [(0, 0, 0)] * w0 + [(0x4000, 0, 0)] + [(0, 0, 0)] * w1 + base_t[idle_f:]))
            cands.append((f"w{w0}_a_w{w1}", base_t[:idle_f] + [(0, 0, 0)] * w0 + [(0x8000, 0, 0)] + [(0, 0, 0)] * w1 + base_t[idle_f:]))
    # 4. Also add waits on top of dial_1163 (532f!) and dial_1259 (641f!)
    for dk in ("1163", "1139", "1259", "1222"):
        ht = pkg27["dials_by_ticks"][dk]["hub_pads"]
        for w in range(1, 30):
            cands.append((f"d{dk}_w{w}", ht[:idle_f] + [(0, 0, 0)] * w + ht[idle_f:]))

    print(f"Scanning {len(cands)} Courtyard hub candidates on 4 cores...", flush=True)
    ctx = mp.get_context("spawn")
    with ctx.Pool(4) as pool:
        res = pool.map(_worker, [(cands[i::4], sn30, course_t) for i in range(4)])

    all_r = [x for sub in res for x in sub]
    # Deduplicate by RNG keeping shortest hub
    by_r = {}
    for row in all_r:
        r0 = row[5]
        if r0 not in by_r or row[3] > by_r[r0][3]:
            by_r[r0] = row
    uniq = sorted(by_r.values(), reverse=True)
    print(f"[{time.time()-t0:.1f}s] Done! {len(uniq)} unique L4A1 RNGs. Top 20 by (c1800, cmax):", flush=True)
    for r in uniq[:20]:
        print(f"  c1800={r[0]:2d} cmax={r[1]:3d} stmax={r[2]} hub={-r[3]:3d}f {r[4]:14s} r={r[5]} end=(lv={r[6]},st={r[7]})", flush=True)


if __name__ == "__main__":
    main()
