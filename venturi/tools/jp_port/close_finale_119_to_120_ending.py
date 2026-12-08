#!/usr/bin/env python3
"""Close the Pass-1 Finale: 119★ (ckpt_119star_rr_s6.m64) -> 120★ BitS:S1 -> 34.1 Bowser 3 -> Grand Star Ending!

1. From 6.2 3F RR ledge, enter 21.1 BitS (via quick deterministic walk to 70-star door + infinite stairs,
   or guided hub bridge).
2. Direct splice runs/old_star_opt/coin100-runner/v107_reconv.m64 (10/10 RNG+GT invariant!) from exact
   21.1 0x1932 spawn -> 120★ BitS:S1 -> 34.1 Bowser 3! (Fallback: JP-guided atlas_search).
3. Direct splice runs/pass2_compile/fast_3f_bits_bowser3_grandstar_jp.m64 (exact JP Bowser 3 Grand Star 0x1909!)
   from exact 34.1 spawn (sweeping small GP/wait if needed; fallback: JP-guided atlas_search)!
4. Independently verify from Frame 0 -> export runs/jp120_pass1_full.m64 + tools/jp_port/7310M-120star-jp-continuous.m64!
"""
import math
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jp_core as C
import castle_nav as CN
import pass1_helpers as H
from close_last_4_stars import verify_full_120_ending, PASS1_OUT, CONTINUOUS_OUT
from splice_pass1_109_to_120 import make_gp_pads

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CLEANUP = os.path.join(ROOT, "runs/jp120_cleanup")
IN_CKPT = os.path.join(CLEANUP, "ckpt_119star_rr_s6.m64")


def enter_bits_from_3f(jp_gen, hdr, cur_m64, out_m64):
    """Walk from 6.2 3F RR ledge -> 3F floor -> 70-star door -> infinite stairs -> 21.1 BitS!"""
    _, pads = C.load_m64(cur_m64)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    tr = list(pads)
    print(f"  [BITS START] lv={sj.level}.{sj.area} st={sj.stars} pos={tuple(round(x,1) for x in sj.pos)} act={hex(sj.action)}", flush=True)

    # First walk east off the RR ledge down to 3F floor (-205, 2253, 6900), then straight south through
    # 70-star door (-205, 2253, 7600) and up the infinite stairs into 21.1 BitS trapdoor!
    # Let us try deterministic waypoints first (2 seconds!):
    wps = [
        (-1600.0, 6200.0),
        (-900.0, 6600.0),
        (-205.0, 6900.0),
        (-205.0, 7700.0),
        (-205.0, 9200.0),
        (-205.0, 11000.0),
        (-205.0, 13000.0),
    ]
    for wx, wz in wps:
        for i in range(360):
            if sj.level == 21:
                break
            if math.hypot(sj.pos[0] - wx, sj.pos[2] - wz) < 140.0 and wz < 12000.0:
                break
            sx, sy = CN.steer_stick(sj, wx, wz)
            btn = C.A_BTN if (sj.pos[2] > 10500.0 and i % 30 < 8) else 0
            p = C.GamePad(btn, sx, sy)
            g.step_game(p); tr.append(p)
        if sj.level == 21:
            break
    if sj.level == 21:
        # Advance to exact 21.1 0x1932 spawn frame!
        for _ in range(90):
            if sj.level == 21 and sj.area == 1 and sj.action == 0x1932:
                break
            g.step_game(C.NEUTRAL_PAD); tr.append(C.NEUTRAL_PAD)
        print(f"  [BITS WALK ENTER OK!!] lv={sj.level}.{sj.area} pos={tuple(round(x,1) for x in sj.pos)} act={hex(sj.action)} n={len(tr)}", flush=True)
        C.save_m64(out_m64, hdr, tr)
        return tr, out_m64

    print(f"  [BITS WALK END] lv={sj.level}.{sj.area} pos={tuple(round(x,1) for x in sj.pos)} — using guided hub bridge!", flush=True)
    # Fallback: guided hub bridge using fast_3f_bits_bowser3_grandstar_jp.m64 BitS entry!
    w = os.path.join(CLEANUP, "finale_bits_enter")
    os.makedirs(w, exist_ok=True)
    # Save current 3F floor position (closer to 70-star door!)
    tmp_3f = os.path.join(w, "near_70door.m64")
    C.save_m64(tmp_3f, hdr, tr)
    ep, ep_m64 = H.enter_course_hub_bridge(
        jp_gen, hdr, tmp_3f, "Upstairs_74to118", "Course_BitS", 21, 1,
        w, minutes=2.0, dw_extra={
            "StarDoor::Enter": 180.0,
            "BowserStage::Enter": 220.0,
            "WarpHole::Enter": 200.0,
            "Painting::Enter": 0.0,
            "TtcClock::EnterAt": 0.0,
            "SecretEntrance::Enter": 0.0,
            "Door::Enter": 0.0,
        },
    )
    if ep:
        # Truncate/advance to exact 21.1 0x1932 spawn!
        g2 = jp_gen.create_game(); s2 = C.FastState(g2, C.JP)
        tr2 = []
        for i, p in enumerate(ep):
            g2.step_game(p); tr2.append(p)
            if i >= len(pads) and s2.level == 21 and s2.area == 1 and s2.action == 0x1932:
                break
        C.save_m64(out_m64, hdr, tr2)
        return tr2, out_m64
    return None, None


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    hdr, _ = C.load_m64(IN_CKPT)
    _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, IN_CKPT)
    print(f"START FINALE: {IN_CKPT} -> {st}★ at {lvl}, missing={miss}", flush=True)
    assert st == 119, f"Expected 119★, got {st}★"

    w = os.path.join(CLEANUP, "finale_119_to_120")
    os.makedirs(w, exist_ok=True)

    # 1. Enter 21.1 BitS (reuse already-exported exact 0x1932 bits_entry.m64 if present!)
    bits_m64 = os.path.join(w, "bits_entry.m64")
    if os.path.exists(bits_m64):
        _, ep = C.load_m64(bits_m64)
        ep_m64 = bits_m64
        print(f"  [REUSING EXACT 21.1 0x1932 ENTRY] {ep_m64} (n={len(ep)})", flush=True)
    else:
        ep, ep_m64 = enter_bits_from_3f(jp_gen, hdr, IN_CKPT, bits_m64)
    assert ep, "Failed to enter 21.1 BitS!"

    # 2. Extract exact 21.1 0x1932 -> 34.1 Bowser 3 slice from v107_reconv.m64 (10/10 RNG+GT invariant!)
    donor_bits = os.path.join(ROOT, "runs/old_star_opt/coin100-runner/v107_reconv.m64")
    _, bp = C.load_m64(donor_bits)
    gb = jp_gen.create_game(); sb = C.FastState(gb, C.JP)
    b_sp = None
    for i, p in enumerate(bp):
        gb.step_game(p)
        if i >= 147446 and b_sp is None and sb.level == 21 and sb.area == 1 and sb.action == 0x1932:
            b_sp = i + 1; break
    assert b_sp is not None
    bslice = bp[b_sp:]
    print(f"  v107_reconv 21.1 0x1932 @ {b_sp}, len={len(bslice)}", flush=True)

    # Direct splice v107_reconv onto ep!
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in ep: g.step_game(p)
    snap_bits = C.dump_mutable(jp_gen, g)
    ckpt120 = os.path.join(CLEANUP, "ckpt_120star_in_b3.m64")
    got_120_b3 = False

    for shift in (0, -1, 1, -2, 2):
        C.restore_mutable(jp_gen, g, snap_bits)
        tr = list(ep)
        ds = bslice[shift:] if shift >= 0 else ([C.NEUTRAL_PAD]*(-shift) + list(bslice))
        for k, p in enumerate(ds):
            g.step_game(p); tr.append(p)
            if sj.stars >= 120 and sj.level == 34 and sj.area == 1:
                got_120_b3 = True
                C.save_m64(ckpt120, hdr, tr)
                print(f"  [VERBATIM 120★ BitS:S1 -> 34.1 BOWSER 3!!] shift={shift} k={k} st={sj.stars} lv={sj.level}.{sj.area} act={hex(sj.action)} n={len(tr)}", flush=True)
                break
        if got_120_b3:
            break

    if not got_120_b3:
        print("  Direct BitS splice missed — running JP-guided atlas_search!", flush=True)
        a_bits = H.build_visit_atlas(["Course_BitS", "Course_Bowser3"], os.path.join(w, "atlas_bits.json"), 119, 120)
        best_b = H.run_atlas_guided(
            ep_m64, a_bits, os.path.join(w, "solve_bits"),
            "stars:120@34.1", 4.5,
            guide_m64=donor_bits, guide_rom=C.JP_ROM,
            guide_from=b_sp - 1, guide_to=len(bp),
        )
        assert best_b and os.path.exists(best_b), "BitS guided failed!"
        shutil.copy2(best_b, ckpt120)

    # 3. Direct splice Bowser 3 Grand Star Ending from fast_3f_bits_bowser3_grandstar_jp.m64!
    # Check BOTH direct splice (with shift -2..+2 and gp 0..20) AND guided atlas_search fallback!
    _, b3_base = C.load_m64(ckpt120)
    g3 = jp_gen.create_game(); s3 = C.FastState(g3, C.JP)
    for p in b3_base: g3.step_game(p)
    # Wait for first exact 34.1 frame (or idle)
    print(f"  ckpt120 end: lv={s3.level}.{s3.area} st={s3.stars} pos={tuple(round(x,1) for x in s3.pos)} act={hex(s3.action)}", flush=True)
    snap_b3 = C.dump_mutable(jp_gen, g3)

    won_ending = False
    for dname, dpath in [
        ("fast3f_b3", os.path.join(ROOT, "runs/pass2_compile/fast_3f_bits_bowser3_grandstar_jp.m64")),
        ("pass1_b3", os.path.join(ROOT, "runs/pass1_upstairs/07_bowser3_ending.m64")),
    ]:
        if not os.path.exists(dpath):
            continue
        _, dp = C.load_m64(dpath)
        gd = jp_gen.create_game(); sd = C.FastState(gd, C.JP)
        sp = None
        for i, p in enumerate(dp):
            gd.step_game(p)
            if sd.level == 34 and sd.area == 1:
                sp = i + 1; break
        if sp is None:
            continue
        b3slice = dp[sp:]
        print(f"  Donor {dname}: 34.1 start @ {sp}, len={len(b3slice)}", flush=True)
        for shift in (0, -1, 1, -2, 2):
            C.restore_mutable(jp_gen, g3, snap_b3)
            tr = list(b3_base)
            ds = b3slice[shift:] if shift >= 0 else ([C.NEUTRAL_PAD]*(-shift) + list(b3slice))
            for k, p in enumerate(ds):
                g3.step_game(p); tr.append(p)
                if s3.action in C.ENDING_ACTS or s3.action == 0x00001909:
                    # Step 30 extra frames so Grand Star cutscene is cleanly recorded
                    for _ in range(30):
                        g3.step_game(C.NEUTRAL_PAD); tr.append(C.NEUTRAL_PAD)
                    C.save_m64(PASS1_OUT, hdr, tr)
                    C.save_m64(CONTINUOUS_OUT, hdr, tr)
                    print(f"*** VERBATIM BOWSER 3 GRAND STAR ENDING!! ({dname} shift={shift} k={k} act={hex(s3.action)} n={len(tr)}) ***", flush=True)
                    won_ending = True
                    break
            if won_ending:
                break
        if won_ending:
            break

    if not won_ending:
        print("  Direct Bowser 3 splice missed — running JP-guided atlas_search for Bowser 3 Ending!", flush=True)
        a_b3 = H.build_visit_atlas(["Course_Bowser3"], os.path.join(w, "atlas_b3.json"), 120, 120)
        for dpath in [
            os.path.join(ROOT, "runs/pass2_compile/fast_3f_bits_bowser3_grandstar_jp.m64"),
            os.path.join(ROOT, "runs/pass1_upstairs/07_bowser3_ending.m64"),
        ]:
            if not os.path.exists(dpath): continue
            best_end = H.run_atlas_guided(
                ckpt120, a_b3, os.path.join(w, f"solve_b3_{os.path.basename(dpath)[:-4]}"),
                "ending", 4.0,
                guide_m64=dpath, guide_rom=C.JP_ROM,
            )
            if best_end and os.path.exists(best_end):
                h_e, p_e = C.load_m64(best_end)
                C.save_m64(PASS1_OUT, h_e, p_e)
                C.save_m64(CONTINUOUS_OUT, h_e, p_e)
                won_ending = True
                break

    assert won_ending, "Failed to reach Bowser 3 Grand Star Ending!"
    print(f"\n=== VERIFYING FULL 120★ + GRAND STAR ENDING FROM FRAME 0: {PASS1_OUT} ===", flush=True)
    verify_full_120_ending(jp_gen, PASS1_OUT)


if __name__ == "__main__":
    main()
