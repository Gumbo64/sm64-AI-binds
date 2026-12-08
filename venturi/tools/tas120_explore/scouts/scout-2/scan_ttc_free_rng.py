#!/usr/bin/env python3
"""Scan 0f-cost RNG manip toggles in:
  1. End of TTC star grab -> star dance -> save menu -> L6 A2 exit (V100..V105)
  2. Castle Upstairs (L6 A2) mandatory clock-hand wait window before TTC entry (RANDOM=2 / FAST=1)
Measure distinct reachable gRandomSeed16 values, Δrng distribution, and exact mod-65114 additivity!
"""
import json
import os
import sys
from collections import Counter

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SCOUT = os.path.join(ROOT, "tools/tas120_explore/scouts/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

# Build exact 65114-cycle RNG index lookup table (SM64 random_u16 LFSR)
def build_rng_table():
    idx_of = {}
    val_of = [0] * 65114
    s = 0
    for i in range(65114):
        idx_of[s] = i
        val_of[i] = s
        if s == 0x560A:
            s = 0
        s0 = ((s & 0xFF) << 8) ^ s
        s = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = ((s0 & 0xFF) << 1) ^ s
        s1 = (s0 >> 1) ^ 0xFF80
        if (s0 & 1) == 0:
            if s1 == 0xAA55:
                s = 0
            else:
                s = s1 ^ 0x1FF4
        else:
            s = s1 ^ 0x8180
        s &= 0xFFFF
    return idx_of, val_of

IDX_OF, VAL_OF = build_rng_table()

def rng_delta(a, b):
    if a not in IDX_OF or b not in IDX_OF:
        return None
    return (IDX_OF[b] - IDX_OF[a]) % 65114

A_BTN, B_BTN, Z_TRIG, R_TRIG = 0x8000, 0x4000, 0x2000, 0x0010
C_UP, C_DOWN, C_LEFT, C_RIGHT = 0x0008, 0x0004, 0x0002, 0x0001

def scan_hub_wait_window():
    """Window 2: L6 A2 clock-hand wait window on JP ROM (seed_jp_ttc_random2.m64: 36f wait at f=142450..142486,
    plus the original ~114f idle/walk f=142396..142510 before jumping onto step -> RANDOM=2 entry at f=142669!)."""
    seed_path = os.path.join(SCOUT, "seed_jp_ttc_random2.m64")
    hdr, pads = jc.load_m64(seed_path)
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    game = gen.create_game()
    sj = jc.FastState(game, jc.JP)

    # First check exact base trajectory in L6 A2 (f=142396..142753)
    for i in range(142396):
        game.step_game(pads[i])
    sj.refresh_base()
    snap_ctrl = jc.dump_mutable(gen, game)

    # Step through end to record base entry frame, level, ttc_speed, pos, rng
    entry_f = None
    for i in range(142396, len(pads)):
        game.step_game(pads[i])
        if sj.level == 14 and entry_f is None:
            entry_f = i + 1
    base_end_pos = sj.pos
    base_end_rng = sj.rng
    base_end_gt = sj.gt
    base_end_spd = sj.ttc_speed
    print(f"[Window 2: L6 A2 Clock-Wait -> RANDOM(2)] ctrl=142396 entry_f={entry_f} end_f={len(pads)} ttc_spd={base_end_spd} base_rng={hex(base_end_rng)} gt={base_end_gt} pos={tuple(round(v,1) for v in base_end_pos)}")

    # Also test a longer mandatory wait (~90f wait, e.g. entering RANDOM=2 from worst-case clock phase)
    # Wait: in seed_jp_ttc_random2.m64, f=142440..142490 Mario is standing at (-331.5, 2253.0, 6977.0) waiting 50 frames!
    # Let's check exact frames where Mario is idle in L6 A2
    jc.restore_mutable(gen, game, snap_ctrl)
    sj.refresh_base()
    idle_frames = []
    for i in range(142396, entry_f):
        game.step_game(pads[i])
        if sj.level == 6 and sj.action == 0x0C400201:
            idle_frames.append(i + 1)
    print(f"  Idle frames in L6 A2 before jump: {len(idle_frames)} (range {idle_frames[0] if idle_frames else None}..{idle_frames[-1] if idle_frames else None})")

    # Test 0f-cost toggles inside the L6 A2 wait window (f=142430..142525):
    # We must land on the EXACT same TTC entry frame, ttc_speed=2, end_dist == 0.0u (or <= 0.1u) at len(pads)!
    # Candidate micro-actions at offset frames t in [142430..142515]:
    #   1) Single-frame stick/button taps (C_LEFT, C_RIGHT, R_TRIG, B_BTN punch, stick micro-nudges)
    #   2) Standing jump-in-place (A_BTN for 1f -> lands ~24f later at exact same spot, emitting landing dust!)
    #   3) Jump + Ground Pound (A_BTN then Z_TRIG at +5f -> big dust burst, lands at exact same spot!)
    #   4) Short skid/turn-in-place (forward 3f + opposite 3f -> skid dust!)
    #   5) Crouch (Z_TRIG 1..4f) + Backflip / Sideflip? No, backflip moves Mario. Stick tiny wiggle while walking (142396..142430)!
    # Let's test all of these cleanly and record exact (label, start_f, dur, end_dist, d_rng, end_rng)!

    def eval_mod(mod_dict):
        jc.restore_mutable(gen, game, snap_ctrl)
        sj.refresh_base()
        for i in range(142396, len(pads)):
            p = mod_dict.get(i, pads[i])
            game.step_game(p)
        dpos = sum((sj.pos[k] - base_end_pos[k]) ** 2 for k in range(3)) ** 0.5
        ok = (sj.level == 14 and sj.area == 1 and sj.ttc_speed == base_end_spd and sj.gt == base_end_gt and dpos < 0.05)
        return ok, dpos, sj.rng, rng_delta(base_end_rng, sj.rng)

    verified = []
    seen_rngs = {base_end_rng}

    # A. Camera / button 1f toggles across f=142396..142560
    for f in range(142396, 142555, 3):
        for bname, bval in [("C_L", C_LEFT), ("C_R", C_RIGHT), ("C_U", C_UP), ("R", R_TRIG), ("B", B_BTN)]:
            p0 = pads[f]
            mod = {f: GamePad(p0.button | bval, p0.stick_x, p0.stick_y)}
            ok, dpos, r, dr = eval_mod(mod)
            if ok and dr != 0:
                verified.append(("btn_" + bname, f, 1, dr, r, mod))
                seen_rngs.add(r)

    # B. Stick micro-wiggles while walking / waiting (1f and 2f)
    for f in range(142396, 142520, 2):
        p0 = pads[f]
        for dx, dy in [(12, 0), (-12, 0), (0, 12), (0, -12), (24, 0), (-24, 0), (0, -24)]:
            sx = max(-127, min(127, p0.stick_x + dx))
            sy = max(-127, min(127, p0.stick_y + dy))
            mod = {f: GamePad(p0.button, sx, sy)}
            ok, dpos, r, dr = eval_mod(mod)
            if ok and dr != 0:
                verified.append((f"stick_{dx}_{dy}", f, 1, dr, r, mod))
                seen_rngs.add(r)

    # C. Jump-in-place (1f A_BTN) & Jump+GroundPound (A_BTN + Z_TRIG) during idle wait f=142442..142480
    for f in range(142442, 142478, 2):
        for hold in (1, 3, 6):
            mod = {f + k: GamePad(A_BTN, 0, 0) for k in range(hold)}
            ok, dpos, r, dr = eval_mod(mod)
            if ok and dr != 0:
                verified.append((f"jump_h{hold}", f, hold + 24, dr, r, mod))
                seen_rngs.add(r)
        # Jump + GP
        mod = {f: GamePad(A_BTN, 0, 0), f + 5: GamePad(Z_TRIG, 0, 0)}
        ok, dpos, r, dr = eval_mod(mod)
        if ok and dr != 0:
            verified.append(("jump_gp", f, 28, dr, r, mod))
            seen_rngs.add(r)
        # Punch (B_BTN) at idle
        mod = {f: GamePad(B_BTN, 0, 0)}
        ok, dpos, r, dr = eval_mod(mod)
        if ok and dr != 0:
            verified.append(("punch", f, 10, dr, r, mod))
            seen_rngs.add(r)

    # D. Neutralize / delay stick during walk-stop to create dust skids (zero net pos diff if settled in idle wait!)
    # Check pairwise additivity among verified toggles with non-overlapping frame ranges!
    distinct_deltas = sorted(set(v[3] for v in verified))
    print(f"  Single 0f toggles verified: {len(verified)} hits -> {len(distinct_deltas)} distinct Δrng ({len(seen_rngs)} distinct seeds incl. base)")
    by_kind = Counter(v[0].split("_")[0] for v in verified)
    print(f"  By kind: {dict(by_kind)}")
    print(f"  Sample Δrng values (first 20): {distinct_deltas[:20]}")

    # Pairwise additivity test on 25 non-overlapping pairs
    non_ov = []
    # Deduplicate by frame window to get diverse sites
    by_frame = {}
    for v in verified:
        if v[1] not in by_frame:
            by_frame[v[1]] = v
    sites = sorted(by_frame.values(), key=lambda x: x[1])
    pairs_tested = 0
    pairs_ok = 0
    pairs_additive = 0
    for i in range(len(sites)):
        for j in range(i + 1, len(sites)):
            a, b = sites[i], sites[j]
            if b[1] < a[1] + a[2] + 4:
                continue
            mod = dict(a[5])
            mod.update(b[5])
            ok, dpos, r, dr = eval_mod(mod)
            pairs_tested += 1
            if ok:
                pairs_ok += 1
                exp = (a[3] + b[3]) % 65114
                if dr == exp:
                    pairs_additive += 1
            if pairs_tested >= 30:
                break
        if pairs_tested >= 30:
            break
    print(f"  Pairwise additivity (non-overlapping L6 A2 wait sites): tested={pairs_tested}, 0f_preserved={pairs_ok}/{pairs_tested}, exact_additive={pairs_additive}/{pairs_ok}")

    # Now test Window 1: End of V100 TTC:S3 (last 40f before star grab + star dance + save menu + L6 A2 exit!)
    # Find V100 star grab frame in seed_jp_ttc_random2.m64 (TTC visit was f=141922..142234)
    jc.restore_mutable(gen, game, snap_ctrl)
    # Re-run from 141920 to 142396
    game2 = gen.create_game()
    sj2 = jc.FastState(game2, jc.JP)
    for i in range(142050):
        game2.step_game(pads[i])
    sj2.refresh_base()
    snap_v100 = jc.dump_mutable(gen, game2)

    grab_f = None
    for i in range(142050, 142396):
        game2.step_game(pads[i])
        if grab_f is None and sj2.stars == 98:
            grab_f = i + 1
    base_hub_pos = sj2.pos
    base_hub_rng = sj2.rng
    base_hub_gt = sj2.gt
    print(f"\n[Window 1: End of V100 TTC:S3 -> Star Dance -> Save Menu -> L6 A2 f=142396] grab_f={grab_f} base_hub_rng={hex(base_hub_rng)} gt={base_hub_gt} pos={tuple(round(v,1) for v in base_hub_pos)}")

    def eval_w1(mod_dict):
        jc.restore_mutable(gen, game2, snap_v100)
        sj2.refresh_base()
        for i in range(142050, 142396):
            game2.step_game(mod_dict.get(i, pads[i]))
        dpos = sum((sj2.pos[k] - base_hub_pos[k]) ** 2 for k in range(3)) ** 0.5
        ok = (sj2.level == 6 and sj2.area == 2 and sj2.stars == 98 and sj2.gt == base_hub_gt and dpos < 0.05)
        return ok, dpos, sj2.rng, rng_delta(base_hub_rng, sj2.rng)

    w1_hits = []
    # Pre-grab (last 35f before star grab) + post-grab (star dance / save menu / L6 exit landing)
    for phase, f0, f1 in [("pre_grab", max(142050, grab_f - 35), grab_f), ("dance_exit", grab_f, 142395)]:
        for f in range(f0, f1, 2):
            p0 = pads[f]
            for label, npad in [
                ("C_L", GamePad(p0.button | C_LEFT, p0.stick_x, p0.stick_y)),
                ("C_R", GamePad(p0.button | C_RIGHT, p0.stick_x, p0.stick_y)),
                ("R", GamePad(p0.button | R_TRIG, p0.stick_x, p0.stick_y)),
                ("sx+16", GamePad(p0.button, max(-127, min(127, p0.stick_x + 16)), p0.stick_y)),
                ("sy+16", GamePad(p0.button, p0.stick_x, max(-127, min(127, p0.stick_y + 16)))),
                ("sx-16", GamePad(p0.button, max(-127, min(127, p0.stick_x - 16)), p0.stick_y)),
            ]:
                ok, dpos, r, dr = eval_w1({f: npad})
                if ok and dr != 0:
                    w1_hits.append((phase, label, f, dr, r))

    w1_pre = [h for h in w1_hits if h[0] == "pre_grab"]
    w1_post = [h for h in w1_hits if h[0] == "dance_exit"]
    print(f"  Window 1 pre-grab (last 35f) 0f toggles: {len(w1_pre)} hits, {len(set(h[3] for h in w1_pre))} distinct Δrng: {sorted(set(h[3] for h in w1_pre))[:15]}")
    print(f"  Window 1 dance/save/exit 0f toggles: {len(w1_post)} hits, {len(set(h[3] for h in w1_post))} distinct Δrng: {sorted(set(h[3] for h in w1_post))[:15]}")

    # Also test full 170f worst-case clock-wait reachability (how many distinct RNG states via 1-3 jumps/skids/wiggles inside a 90f L6 A2 wait)
    # Using a 2-minute-hand-cycle subset sum on our verified additive L6 A2 wait sites!
    out = {
        "window2_hub_wait": {
            "base_rng": hex(base_end_rng),
            "entry_frame": entry_f,
            "idle_frames": len(idle_frames),
            "single_hits": len(verified),
            "distinct_deltas": len(distinct_deltas),
            "sample_deltas": distinct_deltas[:25],
            "by_kind": dict(by_kind),
            "pairs_tested": pairs_tested,
            "pairs_ok": pairs_ok,
            "pairs_additive": pairs_additive,
        },
        "window1_end_of_star": {
            "grab_frame": grab_f,
            "base_hub_rng": hex(base_hub_rng),
            "pre_grab_hits": len(w1_pre),
            "pre_grab_distinct_deltas": len(set(h[3] for h in w1_pre)),
            "pre_grab_sample_deltas": sorted(set(h[3] for h in w1_pre))[:15],
            "dance_exit_hits": len(w1_post),
            "dance_exit_distinct_deltas": len(set(h[3] for h in w1_post)),
            "dance_exit_sample_deltas": sorted(set(h[3] for h in w1_post))[:15],
        }
    }
    json.dump(out, open(os.path.join(SCOUT, "res_free_rng_windows.json"), "w"), indent=2)
    print("\nSaved res_free_rng_windows.json")

if __name__ == "__main__":
    scan_hub_wait_window()
