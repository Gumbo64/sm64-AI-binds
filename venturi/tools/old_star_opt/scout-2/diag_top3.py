#!/usr/bin/env python3
"""Diagnose #9 V070 (+444f), #11 V088 (+388f), #15 V069 (+189f) from exact chain/ checkpoints."""
import ctypes
import os
import sys

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def write_u16(base, addr, val):
    ctypes.c_uint16.from_address(base + addr).value = val & 0xFFFF

def diag_course_lockstep(us_gen, jp_gen, us_pads, label, prev_m64, curr_m64, us_start, us_course_enter, us_end, target_level, inject_entry_rng=False):
    _, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain", prev_m64))
    _, jp_curr = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain", curr_m64))
    us_dur = us_end - us_start
    jp_curr_dur = len(jp_curr) - len(jp_prev)

    # Find exact frame in jp_curr where JP enters target_level!
    jg = jp_gen.create_game()
    sj = jc.FastState(jg, jc.JP)
    for p in jp_prev:
        jg.step_game(p)
    sj.refresh_base()
    jp_st0 = sj.stars
    jp_prev_info = f"L{sj.level}A{sj.area} st={sj.stars} act={hex(sj.action)} pos={tuple(round(v,1) for v in sj.pos)} rng={hex(sj.rng)}"

    jp_enter_idx = None
    for i in range(len(jp_prev), len(jp_curr)):
        jg.step_game(jp_curr[i])
        if sj.level == target_level and sj.area == 1:
            jp_enter_idx = i + 1
            break
    jp_hub_dur = (jp_enter_idx - len(jp_prev)) if jp_enter_idx else -1
    us_hub_dur = us_course_enter - us_start

    # Now replay US to exact first frame with level == target_level, area == 1
    ug = us_gen.create_game()
    su = jc.FastState(ug, jc.US)
    for i in range(us_start):
        ug.step_game(us_pads[i])
    su.refresh_base()
    us_prev_info = f"L{su.level}A{su.area} st={su.stars} act={hex(su.action)} pos={tuple(round(v,1) for v in su.pos)} rng={hex(su.rng)}"
    us_enter_idx = None
    for i in range(us_start, us_end):
        ug.step_game(us_pads[i])
        if su.level == target_level and su.area == 1:
            us_enter_idx = i + 1
            break
    us_hub_exact = us_enter_idx - us_start

    print(f"\n=== [{label}] chain_dur={jp_curr_dur}f vs us_dur={us_dur}f (delta={jp_curr_dur-us_dur:+d}f) ===")
    print(f"  JP prev ({len(jp_prev)}f): {jp_prev_info}")
    print(f"  US prev ({us_start}f): {us_prev_info}")
    print(f"  Hub-to-course: JP={jp_hub_dur}f (f={jp_enter_idx}, act={sj.act}, rng={hex(sj.rng)}, pos={tuple(round(v,1) for v in sj.pos)}) | US={us_hub_exact}f (f={us_enter_idx}, act={su.act}, rng={hex(su.rng)}, pos={tuple(round(v,1) for v in su.pos)})")
    print(f"  Course-only dur in chain: JP={len(jp_curr)-jp_enter_idx}f vs US={us_end-us_enter_idx}f (course_delta={(len(jp_curr)-jp_enter_idx)-(us_end-us_enter_idx):+d}f, hub_delta={jp_hub_dur-us_hub_exact:+d}f)")

    if inject_entry_rng:
        write_u16(sj.base, jc.JP["gRandomSeed16"], su.rng)

    # Run LockstepSession from exact course entry (jp_enter_idx synced to us_enter_idx)!
    sess = jc.LockstepSession(ug, us_enter_idx, jg, us_pads, jp_gen=jp_gen)
    first_div = None
    max_c = 0
    max_rc = 0
    star_events = []
    last_st = jp_st0

    for step in range((us_end - us_enter_idx) + 300):
        if sess.u_idx >= us_end:
            break
        sess.step_once()
        if sj.coins > max_c: max_c = sj.coins
        if sj.red_coins > max_rc: max_rc = sj.red_coins
        if sj.stars > last_st:
            star_events.append((len(sess.jp_pads), sess.u_idx - us_enter_idx, sj.stars, sj.coins, sj.red_coins, tuple(round(v,1) for v in sj.pos)))
            last_st = sj.stars
        if sj.level == su.level and sj.area == su.area and first_div is None:
            d = sj.pos_dist(su)
            if d > 2.0:
                first_div = (len(sess.jp_pads), sess.u_idx - us_enter_idx, round(d, 2), f"L{sj.level}A{sj.area}", f"c={sj.coins}/{su.coins}", f"rc={sj.red_coins}/{su.red_coins}", hex(sj.action), hex(su.action), tuple(round(v,1) for v in sj.pos), tuple(round(v,1) for v in su.pos))

    d_end = sj.pos_dist(su) if (sj.level == su.level and sj.area == su.area) else 99999.0
    total_dur = jp_hub_dur + len(sess.jp_pads)
    print(f"  LOCKSTEP FROM COURSE ENTRY (inject_rng={inject_entry_rng}): course_dur={len(sess.jp_pads)}f total_dur={total_dur}f (new_delta={total_dur-us_dur:+d}f) stars={sj.stars} (+{sj.stars-jp_st0}) L{sj.level}A{sj.area} act={hex(sj.action)} max_c={max_c} max_rc={max_rc} end_dist={d_end:.2f}")
    print(f"  star_events={star_events}")
    print(f"  first_div={first_div}")

def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)

    # 1. #9 V070 TTM:100c+S3 (+444f)
    diag_course_lockstep(us_gen, jp_gen, us_pads, "V070_COURSE_RAW", "v069.m64", "v070.m64", 87323, 87522, 90117, 36, inject_entry_rng=False)
    diag_course_lockstep(us_gen, jp_gen, us_pads, "V070_COURSE_MATCH_RNG", "v069.m64", "v070.m64", 87323, 87522, 90117, 36, inject_entry_rng=True)

    # 2. #11 V088 WDW:S1 (+388f)
    diag_course_lockstep(us_gen, jp_gen, us_pads, "V088_COURSE_RAW", "v087.m64", "v088.m64", 107178, 107428, 107932, 11, inject_entry_rng=False)

    # 3. #15 V069 TTM:S2 (+189f)
    diag_course_lockstep(us_gen, jp_gen, us_pads, "V069_COURSE_RAW", "v068.m64", "v069.m64", 86142, 86389, 87323, 36, inject_entry_rng=False)

if __name__ == "__main__":
    main()
