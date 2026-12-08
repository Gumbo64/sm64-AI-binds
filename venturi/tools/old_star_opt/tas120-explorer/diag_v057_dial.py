#!/usr/bin/env python3
"""Diagnostic for V057 2-Stage Hybrid Exact-0x38ae Solver:
1. Check neighborhood of us_entry_rng=0x38ae (idx=39390 +- 1..15) for verbatim Lockstep pass.
2. Profile every RNG step in L6A3 Basement (104205..104451) and test L6A3 fine-dial options
   (0f stick/cam toggles + 1..25f dust/skid/dive/crouch waits before SSL painting entry).
3. Test 40 random 0f combos from bank_jp_v057.json at j=104451 (SSL Act Select) to measure
   survival rate, RNG spread across the 65,114 cycle, and ms/combo.
"""
import json
import math
import os
import random
import struct
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def write_u16(game, addr, val):
    jc.write_bytes(game, addr, struct.pack("<H", val & 0xFFFF))

def _rng_step(s):
    if s == 22026: s = 0
    s0 = ((s & 0x00FF) << 8) ^ s
    s = ((s0 & 0x00FF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0x00FF) << 1) ^ s
    s1 = (s0 >> 1) ^ 0xFF80
    return (0 if s1 == 43605 else (s1 ^ 0x1FF4)) & 0xFFFF if (s0 & 1) == 0 else (s1 ^ 0x8180) & 0xFFFF

RNG_INDEX = {}
_s = 0
for _i in range(70000):
    if _s in RNG_INDEX: break
    RNG_INDEX[_s] = _i
    _s = _rng_step(_s)
RNG_CYCLE = len(RNG_INDEX)
RNG_FROM_IDX = {v: k for k, v in RNG_INDEX.items()}

def rng_dist(a, b):
    return (RNG_INDEX[b] - RNG_INDEX[a]) % RNG_CYCLE

def main():
    t0 = time.time()
    sr = json.load(open(os.path.join(BASE, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    bank = json.load(open(os.path.join(BASE, "tools/tas120_explore/rng_toggles/bank_jp_v057.json")))
    print(f"bank target_frame={bank.get('target_frame')} window_start={bank.get('window_start_frame')} n_sites={len(bank['sites'])}")

    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))

    g_us = us_gen.create_game()
    su = jc.FastState(g_us, jc.US)
    for f in range(71022):
        g_us.step_game(us_pads[f])

    g_jp = jp_gen.create_game()
    sj = jc.FastState(g_jp, jc.JP)
    earliest_f = min(s["frame"] for s in bank["sites"])
    ckpt_f = earliest_f - 10
    jp_ckpt = None
    for f, p in enumerate(jp_v56_pads):
        if f == ckpt_f:
            jp_ckpt = jc.dump_mutable(jp_gen, g_jp)
        g_jp.step_game(p)
    base_v56_pos = sj.pos
    base_v56_stars = sj.stars
    base_v56_cs = sj.course_stars
    base_v56_sf = sj.save_flags
    print(f"Base v56_end ({len(jp_v56_pads)}): L{sj.level}A{sj.area} stars={sj.stars} pos={[round(x,1) for x in sj.pos]} rng=0x{sj.rng:04x}")

    # Step Lockstep from 71022 to SSL Act Select, logging every RNG advance in L6A3!
    sess = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56_pads), prev_jp_btn=0, jp_gen=jp_gen)
    prev_rng = sj.rng
    rng_events = []
    while sess.u_idx < 71350:
        sess.step_once()
        cur_rng = sj.rng
        if cur_rng != prev_rng:
            d = rng_dist(prev_rng, cur_rng)
            rng_events.append((len(sess.jp_pads), d, hex(sj.action), [round(x, 1) for x in sj.pos], sj.level, sj.area))
            prev_rng = cur_rng
        if su.level == 8 and sj.level == 8:
            entry_u = sess.u_idx
            entry_j = len(sess.jp_pads)
            us_entry_rng = su.rng
            jp_entry_rng = sj.rng
            u_entry_chunks = jc.dump_mutable(us_gen, g_us)
            j_entry_chunks = jc.dump_mutable(jp_gen, g_jp)
            break

    l6a3_pads = sess.jp_pads[len(jp_v56_pads):entry_j]
    print(f"L6A3 bridge len={len(l6a3_pads)}f (j={len(jp_v56_pads)}..{entry_j}), entry u={entry_u} us_rng=0x{us_entry_rng:04x} (idx={RNG_INDEX[us_entry_rng]}) jp_rng=0x{jp_entry_rng:04x} (idx={RNG_INDEX[jp_entry_rng]})")
    print(f"RNG events during L6A3 ({len(rng_events)} frames, total steps={sum(e[1] for e in rng_events)}):")
    for e in rng_events[:25]:
        print(" ", e)
    if len(rng_events) > 25:
        print(f"  ... ({len(rng_events)-25} more)")

    # 1. Check neighborhood of us_entry_rng (idx +- 1..15)
    def test_seed(seed_val):
        jc.restore_mutable(us_gen, g_us, u_entry_chunks); su.refresh_base()
        jc.restore_mutable(jp_gen, g_jp, j_entry_chunks); sj.refresh_base()
        write_u16(g_jp, jc.JP["gRandomSeed16"], seed_val)
        jp_cs0, jp_sf0 = sj.course_stars, sj.save_flags
        us_cs0, us_sf0 = su.course_stars, su.save_flags
        s2 = jc.LockstepSession(g_us, entry_u, g_jp, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        while s2.u_idx < 73558:
            s2.step_once()
        req_sb = jc.target_star_bits(us_cs0, su.course_stars)
        req_sf = jc.target_sf_bits(us_sf0, su.save_flags)
        ok = jc.check_jp_only_passed(v57, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 3)
        if not ok:
            for _ in range(45):
                if jc.check_jp_only_passed(v57, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 3):
                    ok = True; break
                s2._step_jp(jc.save_menu_mash_pad(sj, s2.prev_jp_btn))
        return ok, len(s2.jp_pads) - (s2.u_idx - entry_u), sj.coins, sj.stars, hex(sj.course_stars[7])

    u_idx_rng = RNG_INDEX[us_entry_rng]
    neigh_pass = []
    for delta in range(-10, 11):
        cand = RNG_FROM_IDX[(u_idx_rng + delta) % RNG_CYCLE]
        ok, df, c, st, cs = test_seed(cand)
        if ok:
            neigh_pass.append((delta, hex(cand), df, c, st, cs))
    print(f"Neighborhood [-10..+10] around 0x{us_entry_rng:04x}: {len(neigh_pass)}/21 passed -> {neigh_pass}")

    # 2. Test 40 random 0f combos from bank_jp_v057.json (replaying from ckpt_f to entry_j!)
    base_tail = jc.pads_to_tuples(jp_v56_pads[ckpt_f:] + l6a3_pads)
    sites = bank["sites"]
    rng_py = random.Random(42)
    t1 = time.time()
    n_ok = 0
    best_behind = (999999, None, None)
    best_abs = (999999, None, None)
    seen_rngs = set()
    for trial in range(40):
        k = rng_py.randint(1, 6)
        chosen = rng_py.sample(sites, k)
        edits = []
        for s in chosen:
            opt = rng_py.choice(s["options"])
            edits.append((opt["start_frame"], opt["replace_len"], [tuple(p) for p in opt["new_pads"]]))
        # check non-overlap
        edits.sort(key=lambda e: e[0])
        if any(edits[i][0] + edits[i][1] > edits[i+1][0] for i in range(len(edits)-1)):
            continue
        tups = list(base_tail)
        for sf, rlen, npads in reversed(edits):
            rel = sf - ckpt_f
            tups[rel:rel+rlen] = npads
        jc.restore_mutable(jp_gen, g_jp, jp_ckpt); sj.refresh_base()
        # replay to v56_end then to entry_j
        v56_rel = len(jp_v56_pads) - ckpt_f
        for p in jc.tuples_to_pads(tups[:v56_rel]):
            g_jp.step_game(p)
        d_v56 = math.sqrt(sum((a - b) ** 2 for a, b in zip(sj.pos, base_v56_pos)))
        if d_v56 > 0.5 or sj.stars != base_v56_stars or sj.course_stars != base_v56_cs or sj.save_flags != base_v56_sf:
            continue
        for p in jc.tuples_to_pads(tups[v56_rel:]):
            g_jp.step_game(p)
        if sj.level != 8:
            continue
        n_ok += 1
        er = sj.rng
        seen_rngs.add(er)
        behind = rng_dist(er, us_entry_rng)
        ad = min(behind, RNG_CYCLE - behind)
        if behind < best_behind[0]:
            best_behind = (behind, hex(er), trial)
        if ad < best_abs[0]:
            best_abs = (ad, hex(er), trial)
    dt1 = time.time() - t1
    print(f"40 bank_jp_v057 combos ({len(base_tail)}f each): ok={n_ok}/40, distinct_rng={len(seen_rngs)}, time={dt1:.2f}s ({dt1/40*1000:.1f}ms/trial)")
    print(f"  closest behind 0x{us_entry_rng:04x}: {best_behind}, closest abs: {best_abs}")
    print(f"Total time: {time.time()-t0:.1f}s")

if __name__ == "__main__":
    main()
