#!/usr/bin/env python3
"""Solve #226 Target 3: V069 TTM:S2 (+189f chain / +147f opt -> NEGATIVE COURSE DELTA + 0x1928 DEATH-EXIT!)
1) 1-frame stick fix at u_rel=404 -> (84, -32) restores J_fv == 32.00 == U_fv (d=0.2u at u_rel=520).
2) 1-frame micro-nudge at u_rel=519/520 pushes z from 828.4 -> >=828.5 so DIALOG_080 triggers on EXACT u_rel=521 (d<0.5u!).
3) Verbatim Lockstep carries JP cleanly through DIALOG_080, wind-pit updraft, midair S2 star grab, and 0x1928 death-exit to L6A2!
"""
import ctypes
import math
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
os.makedirs(OUT_DIR, exist_ok=True)
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v68 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v068.m64"))
    _, v69_ch = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    u_start, u_enter, u_exit = 86142, 86433, 87322
    us_dur = u_exit - u_start
    us_hub = u_enter - u_start
    us_course = u_exit - u_enter

    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:u_start]: ug.step_game(p)
    su.refresh_base(); snap_u_start = jc.dump_mutable(us_gen, ug)

    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in v68: jg.step_game(p)
    sj.refresh_base(); snap_j_start = jc.dump_mutable(jp_gen, jg)

    # Step Lockstep cleanly to u_rel = 403, apply (84, -32) at u_rel=404, then step to u_rel=515!
    sess = jc.LockstepSession(ug, u_start, jg, us_pads, jp_gen=jp_gen)
    j_enter = None
    while sess.u_idx < u_enter + 403:
        sess.step_once()
        if j_enter is None and sj.level == 36 and sj.area == 1:
            j_enter = len(sess.jp_pads)
    p404 = GamePad(0, 84, -32)
    jg.step_game(p404)
    ug.step_game(us_pads[sess.u_idx])
    u_after404 = sess.u_idx + 1
    pads_0_404 = list(sess.jp_pads) + [p404]

    s2 = jc.LockstepSession(ug, u_after404, jg, us_pads, jp_gen=jp_gen)
    while s2.u_idx < u_enter + 517:
        s2.step_once()
    snap_j517 = jc.dump_mutable(jp_gen, jg)
    snap_u517 = jc.dump_mutable(us_gen, ug)
    u517 = s2.u_idx
    pads_0_517 = pads_0_404 + list(s2.jp_pads)
    print(f"At u_rel=517: j_enter={j_enter}f d={math.dist(su.pos,sj.pos):.3f} J={tuple(round(v,2) for v in sj.pos)} U={tuple(round(v,2) for v in su.pos)}")

    # Sweep tiny 1-frame micro-nudge on u_rel=518/519/520 so DIALOG_080 triggers on EXACT u_rel=521 (d < 1.0u!)
    best = None
    for nudge_rel in (518, 519, 520):
        for dx, dy in [(0, 10), (0, -10), (10, 0), (-10, 0), (0, 25), (0, -25), (25, 0), (-25, 0), (15, 15), (-15, 15), (15, -15), (-15, -15), (0, 50), (0, -50), (-50, 0), (50, 0)]:
            jc.restore_mutable(jp_gen, jg, snap_j517); sj.refresh_base()
            jc.restore_mutable(us_gen, ug, snap_u517); su.refresh_base()
            s_run = jc.LockstepSession(ug, u517, jg, us_pads, jp_gen=jp_gen)
            while s_run.u_idx < u_enter + nudge_rel:
                s_run.step_once()
            p0 = us_pads[s_run.u_idx]
            pm = GamePad(p0.button, max(-128, min(127, p0.stick_x + dx)), max(-128, min(127, p0.stick_y + dy)))
            jg.step_game(pm)
            ug.step_game(p0)
            s_run.u_idx += 1
            s_run.jp_pads.append(pm)
            # Step to u_rel=521 and check if DIALOG_080 triggered!
            while s_run.u_idx < u_enter + 521:
                s_run.step_once()
            if sj.action != 0x20001306:
                continue
            d521 = math.dist(su.pos, sj.pos)
            # Continue Lockstep all the way through wind-pit death-exit!
            exit_dur = None
            for _ in range(420):
                if sj.stars >= 71 and sj.level == 6 and sj.area == 2:
                    exit_dur = len(pads_0_517) + len(s_run.jp_pads); break
                if s_run.u_idx >= u_exit:
                    s_run._step_jp(GamePad(0, 0, 0))
                else:
                    s_run.step_once()
            if exit_dur is not None:
                c_dur = exit_dur - j_enter
                print(f"  *** JACKPOT V069 DEATH-EXIT!! nudge=({nudge_rel},{dx},{dy}) d521={d521:.2f} dur={exit_dur}f (RAW {exit_dur-us_dur:+d}f | COURSE {c_dur}f = {c_dur-us_course:+d}f!!) act={hex(sj.action)} rng={hex(sj.rng)}")
                if best is None or exit_dur < best[0]:
                    best = (exit_dur, c_dur, hex(sj.action), pads_0_517 + list(s_run.jp_pads), (nudge_rel, dx, dy, round(d521, 3)))
                break
        if best is not None:
            break

    assert best is not None, "Did not hit V069 death-exit!"
    exit_dur, c_dur, exit_act, best_pads, cfg = best
    out_m64 = os.path.join(OUT_DIR, "v069_ttm_s2_exact.m64")
    full_pads = list(v68) + best_pads
    jc.save_m64(out_m64, hdr, full_pads)

    # Frame-0 JP WASM verification!
    vhdr, vpads = jc.load_m64(out_m64)
    crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
    cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
    assert vpads[:len(v68)] == list(v68)
    g2 = jp_gen.create_game(); s2_v = jc.FastState(g2, jc.JP)
    for p in vpads: g2.step_game(p)
    s2_v.refresh_base()
    ttm_mask = jc.read_u16(s2_v.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
    ttm_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttm_mask >> i) & 1]
    assert crc == 0x4EAA3D0E and cc == 0x004A
    assert s2_v.stars == 71 and s2_v.level == 6 and s2_v.area == 2 and "S2" in ttm_stars

    # Test 10/10 random (rng, gt) perturbations at v68 end!
    rng_addr = jc.JP["gRandomSeed16"]
    gt_addr = jc.JP["gGlobalTimer"]
    pert_ok = 0
    for t in range(10):
        jc.restore_mutable(jp_gen, jg, snap_j_start); sj.refresh_base()
        ctypes.c_uint16.from_address(sj.base + rng_addr).value = (0x1234 + t * 5771) & 0xFFFF
        ctypes.c_uint32.from_address(sj.base + gt_addr).value += (t * 7 + 3)
        for p in best_pads: jg.step_game(p)
        if sj.stars == 71 and sj.level == 6 and sj.area == 2 and sj.action == s2_v.action:
            pert_ok += 1

    old_dur = len(v69_ch) - len(v68)
    print(f"\n[VERIFIED V069 EXACT!] {out_m64} in {time.time()-t0:.1f}s (cfg={cfg})")
    print(f"  frames={len(vpads)} crc={hex(crc)} cc={hex(cc)} prefix=chain/v068.m64 ({len(v68)}/{len(v68)})")
    print(f"  US={us_dur}f (hub={us_hub}f, course={us_course}f) | chain={old_dur}f (+{old_dur-us_dur}f)")
    print(f"  NEW={exit_dur}f (RAW {exit_dur-us_dur:+d}f | COURSE {c_dur}f = {c_dur-us_course:+d}f!! | EXCL 46f 70* DIALOG_146 = {(exit_dur-us_dur)-46:+d}f!!) | SAVED={old_dur-exit_dur}f vs chain!!")
    print(f"  end: L{s2_v.level}A{s2_v.area} st={s2_v.stars} ttm_mask={hex(ttm_mask)} ttm_stars={ttm_stars} pos={tuple(round(v,1) for v in s2_v.pos)} act={hex(s2_v.action)} exit_rng={hex(s2_v.rng)}")
    print(f"  (rng, gt) robustness: {pert_ok}/10 PASS!")


if __name__ == "__main__":
    main()
