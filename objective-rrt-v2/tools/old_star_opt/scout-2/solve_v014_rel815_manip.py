#!/usr/bin/env python3
"""Solve V014 WF:100c+S4 to ~+0f..+15f vs US 7310M!
Key discovery:
  - At rel=815, Mario is at (1734, 2560, 219), dist to P2=(689, 2560, 1845) is 1933u < 2000u (P2 hasn't spawned BC yet!).
  - Every frame of idle/walk/crouch-slide/skid/jump-dust near rel=810..825 advances gRandomSeed16 BEFORE P2 spawns!
  - Using LockstepSession (from us_entry+827) after a short 1..15f manip at rel=810..825 re-aligns Mario to 0.00u US path!
  - If BOTH P1 & P2 auto-collect (c=100 at rel=1130, 4f AFTER RC#8 -> skips 100c spawn cutscene!):
      -> JP 100c dance is -10f faster than US!
      -> Verbatim US rel=1347..1538 (191f!) grabs WF:S4 -> 17* L6A1 at ~+0f..+15f TOTAL DELTA!!
  - Even if only P2 auto-collects AND P1 is < 220u from Mario's rel=1080..1115 path:
      -> Grab P1 (+3..8f), then RC#8 + auto-P2 (+0f, skips 100c cutscene!), -10f JP dance -> ~+5f..+20f TOTAL DELTA!!
"""
import math
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed1075 = jc.load_m64(os.path.join(WORK, "seed_v014_rel1075.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_entry = 18160 + 296
    jp_entry = len(v13) + 304  # 18800 (304f = +8f hub)
    base_course = list(seed1075[jp_entry:]) + [us_pads[us_entry + r] for r in range(1075, 1600)]

    # Prepare US state at rel=827 (18456 + 827)
    ug = us_gen.create_game()
    us = jc.FastState(ug, jc.US)
    for i in range(us_entry + 827):
        ug.step_game(us_pads[i])
    us_snap827 = jc.dump_mutable(us_gen, ug)
    # Also capture US rel=1075..1130 path
    path_pts = []
    for r in range(827, 1135):
        ug.step_game(us_pads[us_entry + r])
        if 1075 <= r <= 1130:
            path_pts.append((us.pos[0], us.pos[2]))

    # Prepare JP snapshots at rel=810..826
    jg = jp_gen.create_game()
    js = jc.FastState(jg, jc.JP)
    for i in range(jp_entry):
        jg.step_game(seed1075[i])
    snaps = {}
    for r in range(827):
        if 760 <= r <= 826:
            snaps[r] = jc.dump_mutable(jp_gen, jg)
        jg.step_game(base_course[r])

    #Wait: also check if inserting w=1..14f of idle / crouch / punch / kick / small stick at r0 in [818..825]
    # keeps Mario close to (1641, 2560, 53) so LockstepSession from us_entry+827 cleanly locks onto US!
    # First check how LockstepSession handles a 1..10f delay right at rel=824..826!
    seen_rng = set()
    hits_c100 = []
    hits_p2_auto = []

    # Try short manip sequences inserted at r0 in [820, 822, 824, 825, 826]
    # Wait: at rel=826, dist(M, P2) is 1990u; at rel=824 it's 1970u.
    # Let's test waiting w=1..18 frames with different actions (idle, Z-crouch, B-punch, stick-back, circle) then resuming Lockstep at us_entry+827!
    manip_patterns = [
        ("idle", lambda k: GamePad(0, 0, 0)),
        ("Z", lambda k: GamePad(jc.Z_TRIG, 0, 0)),
        ("B", lambda k: GamePad(jc.B_BTN if k % 3 == 0 else 0, 0, 0)),
        ("back", lambda k: GamePad(0, 0, -60)),
        ("left", lambda k: GamePad(0, -60, 0)),
        ("right", lambda k: GamePad(0, 60, 0)),
        ("Zback", lambda k: GamePad(jc.Z_TRIG, 0, -80)),
        ("Zfwd", lambda k: GamePad(jc.Z_TRIG, 0, 80)),
        ("spin", lambda k: GamePad(0, 80 if k % 2 == 0 else -80, 0)),
    ]

    for r0 in (824, 822, 820, 825, 818):
        for pname, pfn in manip_patterns:
            for w in range(1, 17):
                jc.restore_mutable(jp_gen, jg, snaps[r0])
                seq = []
                for k in range(w):
                    p = pfn(k)
                    jg.step_game(p); seq.append(p)
                # Step remaining r0..827 of base_course (so Mario crosses 2000u boundary at same angle!)
                for r in range(r0, 827):
                    p = base_course[r]
                    jg.step_game(p); seq.append(p)
                if js.rng in seen_rng:
                    continue
                seen_rng.add(js.rng)
                # Now run LockstepSession from us_entry+827 to us_entry+1140 (313 frames!)
                jc.restore_mutable(us_gen, ug, us_snap827)
                sess = jc.LockstepSession(ug, us_entry + 827, jg, us_pads, jp_gen=jp_gen)
                ok = True
                for step in range(320):
                    if sess.u_idx >= us_entry + 1140:
                        break
                    sess.step_once()
                    if js.level != 24 or js.pos[1] < 2200:
                        ok = False; break
                if not ok or js.red_coins < 8:
                    continue
                # Check coins & blue coins!
                bcs = [(o["slot"], round(o["pos"][0]), round(o["pos"][1]), round(o["pos"][2]))
                       for o in jc.scan_jp_objects(js) if o["bhv"] == 0x7f5380]
                if js.coins >= 100:
                    print(f"  *** C100 JACKPOT!! r0={r0} {pname} w={w}f -> c={js.coins} rc={js.red_coins} course_f={r0+len(seq)+len(sess.jp_pads)} (US=1140, +{r0+len(seq)+len(sess.jp_pads)-1140}f!) ***", flush=True)
                    hits_c100.append((r0 + len(seq) + len(sess.jp_pads), r0, pname, w, seq + list(sess.jp_pads)))
                    break
                elif js.coins >= 95:
                    # Check if remaining BC is P1 (near x=1600..2300, z=-900..800, y>2450) -> meaning P2 WAS AUTO-COLLECTED!!
                    if bcs and bcs[0][2] > 2450:
                        dp = min(math.hypot(bcs[0][1] - px, bcs[0][3] - pz) for px, pz in path_pts)
                        is_p1 = (bcs[0][3] < 900)
                        if is_p1 and dp < 450:
                            print(f"  *** P2 AUTO + P1 NEAR ({dp:.0f}u)!! r0={r0} {pname} w={w}f -> c={js.coins} rc={js.red_coins} bc={bcs[0]} extra_f={r0+len(seq)+len(sess.jp_pads)-1140:+d}f ***", flush=True)
                            hits_p2_auto.append((dp + (w * 20), r0, pname, w, bcs[0], seq + list(sess.jp_pads)))
            if hits_c100:
                break
        if hits_c100:
            break

    print(f"\nDone in {time.time()-t0:.1f}s: {len(seen_rng)} unique rngs tested | c100={len(hits_c100)} | p2_auto+p1_near={len(hits_p2_auto)}", flush=True)

    # If we got a C100 JACKPOT, IMMEDIATELY finish through 100c dance + verbatim US rel=1347..1538 -> 17* L6A1!!
    if hits_c100:
        hits_c100.sort(key=lambda x: x[0])
        cf, r0, pname, w, tail_1140 = hits_c100[0]
        full_1140 = list(seed1075[:jp_entry]) + base_course[:r0] + tail_1140
        g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
        for p in full_1140: g2.step_game(p)
        # Finish 100c dance!
        dance = []
        for k in range(260):
            if s2.stars >= 16 and s2.action not in (0x1307, 0x1902, 0x1303, 0x1900, 0x1302, 0x1304, 0x1306, 0x1904):
                break
            p = GamePad(jc.A_BTN if k % 2 == 0 else jc.B_BTN, 0, 0)
            g2.step_game(p); dance.append(p)
        print(f"  C100 dance ended at f={len(full_1140)+len(dance)} (course={len(full_1140)+len(dance)-jp_entry}f vs US 1347!) st={s2.stars} act=0x{s2.action:x} pos={tuple(round(v,1) for v in s2.pos)}", flush=True)
        # Splice verbatim US rel=1347..1550 using LockstepSession!
        ug2 = us_gen.create_game(); us2 = jc.FastState(ug2, jc.US)
        for i in range(us_entry + 1347): ug2.step_game(us_pads[i])
        sess2 = jc.LockstepSession(ug2, us_entry + 1347, g2, us_pads, jp_gen=jp_gen)
        for step in range(250):
            if s2.stars >= 17 and s2.level == 6 and s2.area == 1:
                break
            sess2.step_once()
        if s2.stars >= 17 and s2.level == 6 and s2.area == 1:
            final_pads = full_1140 + dance + list(sess2.jp_pads)
            out_p = os.path.join(OUT_DIR, "v014_wf_100c_s4_opt.m64")
            jc.save_m64(out_p, hdr, final_pads)
            dur = len(final_pads) - len(v13)
            print(f"  *** SAVED VERIFIED C100 JACKPOT {out_p}: dur={dur}f (delta_vs_US={dur-1835:+d}f!!) ***", flush=True)
    elif hits_p2_auto:
        hits_p2_auto.sort(key=lambda x: x[0])
        for row in hits_p2_auto[:5]:
            print("  Best P2-auto+P1-near:", row[:5], flush=True)
        sc, r0, pname, w, bc1, tail_1140 = hits_p2_auto[0]
        # Save seed at rel=1075 (65f before end of tail_1140!)
        full_1140 = list(seed1075[:jp_entry]) + base_course[:r0] + tail_1140
        out_s = os.path.join(WORK, "seed_v014_p2auto_rel1075.m64")
        jc.save_m64(out_s, hdr, full_1140[:-65])
        print(f"  Saved P2-auto+P1-near seed {out_s} ({len(full_1140)-65}f)!", flush=True)


if __name__ == "__main__":
    main()
