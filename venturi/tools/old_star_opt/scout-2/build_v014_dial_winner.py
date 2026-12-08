#!/usr/bin/env python3
"""1. Find ALL dm827 < 1.5u dust-dial frames in rel=150..826 (ALL actions, ALL scales) on k=72 (304f hub).
2. Check if dk=-187 (130u detour -> ~0f!), dk=-88 (464u -> ~+12f!), dk=-52 (627u -> ~+18f!),
   or ANY c=100 hit in reachable [min_dk..0] can be built with REAL controller inputs!
3. Build and save the exact REAL Frame-0 verified seed at rel=1075!
"""
import ctypes
import math
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def rng_advance(seed, k):
    s = seed & 0xFFFF
    for _ in range(k):
        if s == 0x560A:
            s = 0
        s0 = ((s & 0xFF) << 8) ^ s
        s = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = (((s0 & 0xFF) << 1) ^ s) & 0xFFFF
        s1 = (s0 >> 1) ^ 0xFF80
        if (s0 & 1) == 0:
            s = 0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
        else:
            s = s1 ^ 0x8180
        s &= 0xFFFF
    return s


def build_rng_index():
    idx = {}
    s = 0
    for i in range(65114):
        idx[s] = i
        s = rng_advance(s, 1)
    return idx


def find_subset(frames, target_dk):
    """DP to pick non-adjacent (or any) subset of frames whose dk sums to target_dk."""
    # frames: list of (r0, pm, dk)
    # Use simple DP over sum!
    dp = {0: []}
    for i, (r0, pm, dk) in enumerate(frames):
        # Avoid modifying two consecutive frames? Actually check real sim afterwards!
        new_dp = dict(dp)
        for s_val, chosen in dp.items():
            ns = s_val + dk
            if ns not in new_dp or len(chosen) + 1 < len(new_dp[ns]):
                # Keep space between frames >= 2 if possible, else allow any
                new_dp[ns] = chosen + [i]
        dp = new_dp
    return dp.get(target_dk)


def main():
    t0 = time.time()
    ridx = build_rng_index()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed1075 = jc.load_m64(os.path.join(WORK, "seed_v014_rel1075.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_entry = 18160 + 296
    jp_entry = len(v13) + 304  # 18800 (304f = +8f hub)
    base_course = list(seed1075[jp_entry:]) + [us_pads[us_entry + r] for r in range(1075, 1600)]

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for i in range(jp_entry):
        g.step_game(seed1075[i])
    snap_rel0 = jc.dump_mutable(jp_gen, g)

    snaps = {}
    for r in range(828):
        if 150 <= r <= 826 and r % 10 == 0:
            snaps[r] = jc.dump_mutable(jp_gen, g)
        if r == 827:
            base_rng827 = s.rng
            base_pos827 = s.pos
        g.step_game(base_course[r])

    # Find ALL dm827 < 1.5u dust-dial frames in rel=150..825 (ALL actions!)
    safe = []
    for r0 in range(150, 826):
        p0 = base_course[r0]
        if p0.stick_x == 0 and p0.stick_y == 0:
            continue
        g0 = (r0 // 10) * 10
        jc.restore_mutable(jp_gen, g, snaps[g0])
        for r in range(g0, r0):
            g.step_game(base_course[r])
        sn_r0 = jc.dump_mutable(jp_gen, g)
        best_for_r = None
        for sc in (0.75, 0.5, 0.25, 0.0, 0.88):
            pm = GamePad(p0.button, int(p0.stick_x * sc), int(p0.stick_y * sc))
            if pm.stick_x == p0.stick_x and pm.stick_y == p0.stick_y:
                continue
            jc.restore_mutable(jp_gen, g, sn_r0)
            g.step_game(pm)
            for r in range(r0 + 1, 827):
                g.step_game(base_course[r])
            dm = math.dist(s.pos, base_pos827)
            if dm < 1.5 and s.rng != base_rng827:
                dk = (ridx[s.rng] - ridx[base_rng827]) % 65114
                if dk > 32557:
                    dk -= 65114
                if best_for_r is None or dm < best_for_r[4]:
                    best_for_r = (r0, sc, pm, dk, round(dm, 3))
                    if dm == 0.0:
                        break
        if best_for_r:
            safe.append(best_for_r)

    tot_neg = sum(x[3] for x in safe if x[3] < 0)
    tot_pos = sum(x[3] for x in safe if x[3] > 0)
    print(f"Found {len(safe)} dm<1.5u dust-dial frames in {time.time()-t0:.1f}s! range=[{tot_neg}, +{tot_pos}]", flush=True)
    for x in safe:
        print(f"  r={x[0]:3d} sc={x[1]:4.2f} dk={x[3]:+3d} dm={x[4]}", flush=True)

    # Check if we can also get dk = -88, -52, -187, +8 (in priority order of smallest detour!)
    # Note: adjacent frames may interact (suppressing dust on r=351 might affect r=352), so use greedy/iterative real-sim dialing!
    def dial_target(target_dk):
        target_rng = rng_advance(base_rng827, target_dk % 65114)
        # Try subsets iteratively: pick non-adjacent frames first, verify real rng827, adjust residual!
        # Start with spaced frames (gap >= 2)
        spaced = []
        for x in safe:
            if not spaced or x[0] - spaced[-1][0] >= 2:
                spaced.append((x[0], x[2], x[3]))
        chosen_idx = find_subset(spaced, target_dk)
        if chosen_idx is None:
            all_f = [(x[0], x[2], x[3]) for x in safe]
            chosen_idx = find_subset(all_f, target_dk)
            pool = all_f
        else:
            pool = spaced
        if chosen_idx is None:
            return None

        # Test in real sim and iteratively fix any interaction residual!
        active = {pool[i][0]: pool[i][1] for i in chosen_idx}
        for it in range(15):
            jc.restore_mutable(jp_gen, g, snap_rel0)
            for r in range(827):
                g.step_game(active.get(r, base_course[r]))
            cur_dk = (ridx[s.rng] - ridx[base_rng827]) % 65114
            if cur_dk > 32557:
                cur_dk -= 65114
            rem = target_dk - cur_dk
            dm = math.dist(s.pos, base_pos827)
            if rem == 0 and dm < 5.0:
                return active, cur_dk, dm
            # Adjust by adding/removing a frame from safe
            adjusted = False
            if rem < 0:
                # need more negative dk: pick unused frame closest to rem
                cands = [x for x in safe if x[0] not in active and x[3] < 0]
                cands.sort(key=lambda x: abs(x[3] - rem))
                if cands:
                    active[cands[0][0]] = cands[0][2]
                    adjusted = True
            else:
                # need less negative (more positive): try removing an active frame or adding positive frame
                pos_cands = [x for x in safe if x[0] not in active and x[3] > 0]
                if pos_cands:
                    pos_cands.sort(key=lambda x: abs(x[3] - rem))
                    active[pos_cands[0][0]] = pos_cands[0][2]
                    adjusted = True
                elif active:
                    # remove active frame whose dk is closest to -rem
                    rem_k = min(active.keys(), key=lambda rk: abs(next((x[3] for x in safe if x[0] == rk), -5) + rem))
                    del active[rem_k]
                    adjusted = True
            if not adjusted:
                break
        return None

    for tdk, desc in [(-187, "c95 P1@130u!"), (8, "c95 P2@464u!"), (-88, "c95 P2@464u!"), (-52, "c95 P2@627u!"), (-57, "c95 P2@796u!")]:
        res = dial_target(tdk)
        if res is not None:
            active, cur_dk, dm = res
            # Verify full real run through rel=1140!
            jc.restore_mutable(jp_gen, g, snap_rel0)
            mod_course = [active.get(r, base_course[r]) for r in range(1140)]
            for r in range(1140):
                g.step_game(mod_course[r])
            bcs = [(o["slot"], round(o["pos"][0]), round(o["pos"][1]), round(o["pos"][2]))
                   for o in jc.scan_jp_objects(s) if o["bhv"] == 0x7f5380]
            print(f"  *** REAL DIAL HIT! target_dk={tdk} ({desc}): {len(active)} frames, dm827={dm:.2f} -> rel1140 c={s.coins} rc={s.red_coins} bcs={bcs} ***", flush=True)
            if s.coins >= 95 and s.red_coins == 8:
                out_seed = os.path.join(WORK, f"seed_v014_dk{tdk}_rel1075.m64")
                jc.save_m64(out_seed, hdr, list(seed1075[:jp_entry]) + mod_course[:1075])
                print(f"  SAVED {out_seed} ({jp_entry+1075}f)!", flush=True)
                break
        else:
            print(f"  target_dk={tdk} ({desc}): not reached", flush=True)


if __name__ == "__main__":
    main()
