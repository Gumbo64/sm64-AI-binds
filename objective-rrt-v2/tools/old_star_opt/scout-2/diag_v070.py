#!/usr/bin/env python3
"""Diagnose #9 V070 TTM:100c+S3 (+444f): compare v069->v070 in chain/ vs 7310M Lockstep & exact entry RNG sensitivity."""
import json
import os
import sys

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def main():
    hdr, pads_v69 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, pads_v70 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v070.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    print(f"chain/v069.m64: {len(pads_v69)}f | chain/v070.m64: {len(pads_v70)}f (dur={len(pads_v70)-len(pads_v69)}f)")

    # Replay JP v069 end and v070 end
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    jg = jp_gen.create_game()
    sj = jc.FastState(jg, jc.JP)
    for p in pads_v69:
        jg.step_game(p)
    sj.refresh_base()
    jp_snap = jc.dump_mutable(jp_gen, jg)
    print(f"JP v069 end (f={len(pads_v69)}): L{sj.level}A{sj.area} stars={sj.stars} pos={tuple(round(v,1) for v in sj.pos)} act={hex(sj.action)} rng={hex(sj.rng)} gt={sj.gt}")

    # Step through chain/v070.m64 to see what chain/v070 actually did
    t_enter = None
    t_100c = None
    t_s3 = None
    for i in range(len(pads_v69), len(pads_v70)):
        jg.step_game(pads_v70[i])
        if t_enter is None and sj.level == 36:
            t_enter = i + 1
        if t_100c is None and sj.stars >= 72:
            t_100c = (i + 1, sj.coins, sj.red_coins, tuple(round(v,1) for v in sj.pos))
        if t_s3 is None and sj.stars >= 73:
            t_s3 = (i + 1, sj.coins, sj.red_coins, tuple(round(v,1) for v in sj.pos))
    print(f"chain/v070: enter={t_enter} (+{t_enter-len(pads_v69)}f), 72*={t_100c}, 73*={t_s3}, end L{sj.level}A{sj.area} pos={tuple(round(v,1) for v in sj.pos)} act={hex(sj.action)} rng={hex(sj.rng)}")

    # Now replay US 7310M to us_frame = 87323 (v069 end) .. 90117 (v070 end)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    ug = us_gen.create_game()
    su = jc.FastState(ug, jc.US)
    for i in range(87323):
        ug.step_game(us_pads[i])
    su.refresh_base()
    us_snap = jc.dump_mutable(us_gen, ug)
    print(f"US v069 end (f=87323): L{su.level}A{su.area} stars={su.stars} pos={tuple(round(v,1) for v in su.pos)} act={hex(su.action)} rng={hex(su.rng)} gt={su.gt}")

    # Trace US V070 key milestones
    us_enter = None
    us_100c = None
    us_s3 = None
    us_entry_rng = None
    us_entry_gt = None
    for i in range(87323, 90117):
        ug.step_game(us_pads[i])
        if us_enter is None and su.level == 36:
            us_enter = i + 1
            us_entry_rng = su.rng
            us_entry_gt = su.gt
        if us_100c is None and su.stars >= 80: # check delta
            pass
    # Get exact US stars at 87323
    jc.restore_mutable(us_gen, ug, us_snap)
    su.refresh_base()
    us_st0 = su.stars
    for i in range(87323, 90117):
        ug.step_game(us_pads[i])
        if us_100c is None and su.stars >= us_st0 + 1:
            us_100c = (i + 1, i + 1 - 87323, su.coins, su.red_coins, tuple(round(v,1) for v in su.pos))
        if us_s3 is None and su.stars >= us_st0 + 2:
            us_s3 = (i + 1, i + 1 - 87323, su.coins, su.red_coins, tuple(round(v,1) for v in su.pos))
    print(f"US v070 (dur={90117-87323}f): enter={us_enter} (+{us_enter-87323}f) entry_rng={hex(us_entry_rng)} entry_gt={us_entry_gt}")
    print(f"  US +1*={us_100c} | +2*={us_s3} | end L{su.level}A{su.area} pos={tuple(round(v,1) for v in su.pos)}")

    # Test 1: Raw LockstepSession from JP v069 -> V070 (no RNG mod)
    jc.restore_mutable(jp_gen, jg, jp_snap)
    jc.restore_mutable(us_gen, ug, us_snap)
    sess = jc.LockstepSession(ug, jg, us_pads)
    res_raw = sess.run(87323, 90117)
    print(f"\n[Test 1: Raw Lockstep v069->v070] len={len(res_raw['jp_pads'])} (delta={len(res_raw['jp_pads'])-(90117-87323):+d}f) stars={res_raw.get('jp_stars')} end_dist={res_raw.get('end_dist')} lv={sj.level}A{sj.area} coins={sj.coins} rc={sj.red_coins} pos={tuple(round(v,1) for v in sj.pos)}")

    # Test 2: Lockstep with exact US entry RNG injected at f=87323 (diagnostic only! proves if RNG manip solves V070!)
    jc.restore_mutable(jp_gen, jg, jp_snap)
    jc.restore_mutable(us_gen, ug, us_snap)
    sj.refresh_base()
    # Set JP rng = US rng at v069 exit (or at TTM entry) to check if Pure_RNG reproduces 7310M verbatim!
    jc.write_u16(sj.base, jc.JP["gRandomSeed16"], su.rng)
    sess2 = jc.LockstepSession(ug, jg, us_pads)
    res_rng = sess2.run(87323, 90117)
    print(f"[Test 2: Lockstep w/ matched hub RNG (diag)] len={len(res_rng['jp_pads'])} (delta={len(res_rng['jp_pads'])-(90117-87323):+d}f) stars={sj.stars} (need 73) end_dist={res_rng.get('end_dist')} lv={sj.level}A{sj.area} coins={sj.coins} rc={sj.red_coins} pos={tuple(round(v,1) for v in sj.pos)}")

    # Test 3: Diagnostic — trace frame-by-frame where Test 1 (raw) and Test 2 (matched hub RNG) diverge!
    for label, match_rng in [("RAW", False), ("HUB_RNG", True)]:
        jc.restore_mutable(jp_gen, jg, jp_snap)
        jc.restore_mutable(us_gen, ug, us_snap)
        sj.refresh_base(); su.refresh_base()
        if match_rng:
            jc.write_u16(sj.base, jc.JP["gRandomSeed16"], su.rng)
        sess3 = jc.LockstepSession(ug, jg, us_pads)
        # Step manually to find first divergence
        first_div = None
        max_c = 0
        max_rc = 0
        t_ttm_jp = None
        for step in range(3200):
            if sess3.u >= 90117:
                break
            sess3.step_one()
            if t_ttm_jp is None and sj.level == 36:
                t_ttm_jp = (step, hex(sj.rng), hex(su.rng), sj.gt, su.gt)
            if sj.coins > max_c: max_c = sj.coins
            if sj.red_coins > max_rc: max_rc = sj.red_coins
            if sj.level == su.level and sj.area == su.area:
                d = sum((sj.pos[k] - su.pos[k])**2 for k in range(3))**0.5
                if d > 1.0 and first_div is None:
                    first_div = (step, sess3.u - 87323, round(d, 2), sj.level, sj.area, sj.coins, su.coins, sj.red_coins, su.red_coins, hex(sj.action), hex(su.action), tuple(round(v,1) for v in sj.pos), tuple(round(v,1) for v in su.pos), hex(sj.rng), hex(su.rng))
        print(f"  [{label}] t_ttm_jp={t_ttm_jp} max_c={max_c} max_rc={max_rc} end_stars={sj.stars} first_div={first_div}")

if __name__ == "__main__":
    main()
