#!/usr/bin/env python3
"""Solve V014 WF:100c+S4 to ~0f vs US 7310M using DECOUPLED Piranha Plant RNG manip!
- Stage 1 (rel=680..825): 1-frame micro-tweak so P2's blue coin (spawns rel=827) lands right at (1338, 2560, 1423) -> collected verbatim at rel=1126..1134!
- Stage 2 (rel=828..902): 1-frame micro-tweak so P1's blue coin (spawns rel=904) lands on Mario's rel=1075..1125 path -> c=100 at rel=1130!
- Stage 3: Resume verbatim US after JP's faster 100c dance -> 17* L6A1 at ~-2f..+15f vs US 7310M!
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


def get_p2_bcs(s):
    return [(o["slot"], o["pos"][0], o["pos"][1], o["pos"][2])
            for o in jc.scan_jp_objects(s)
            if o["bhv"] == 0x7f5380 and o["pos"][0] < 2400 and o["pos"][2] > 600]


def get_p1_bcs(s):
    return [(o["slot"], o["pos"][0], o["pos"][1], o["pos"][2])
            for o in jc.scan_jp_objects(s)
            if o["bhv"] == 0x7f5380 and 1000 < o["pos"][0] < 2600 and -1200 < o["pos"][2] < 900]


def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed1075 = jc.load_m64(os.path.join(WORK, "seed_v014_rel1075.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_entry = 18160 + 296
    jp_entry = len(v13) + 304  # 18800 (304f = +8f hub)

    # Find exact US frame when 100c star dance ends (first frame with st==16 and act != 0x1307)
    ug = us_gen.create_game()
    us = jc.FastState(ug, jc.US)
    for i in range(us_entry):
        ug.step_game(us_pads[i])
    u_post16_rel = None
    for r in range(1450):
        ug.step_game(us_pads[us_entry + r])
        if r >= 1220 and us.stars == 16 and us.action not in (0x1307, 0x1902, 0x1303, 0x1900, 0x1904):
            if u_post16_rel is None:
                u_post16_rel = r
                print(f"US post-100c dance resumes at rel={r}: act=0x{us.action:x} pos={tuple(round(v,1) for v in us.pos)}", flush=True)
                break

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for i in range(jp_entry):
        g.step_game(seed1075[i])

    base_pads = list(seed1075[jp_entry:]) + [us_pads[us_entry + r] for r in range(1075, 1600)]

    # Build snapshot grid every 5f for rel=680..826
    s_grid = {}
    for r in range(826):
        if r >= 680 and r % 5 == 0:
            s_grid[r] = jc.dump_mutable(jp_gen, g)
        g.step_game(base_pads[r])

    perts = [
        ("dx+2", 2, 0), ("dx-2", -2, 0), ("dy+2", 0, 2), ("dy-2", 0, -2),
        ("dx+6", 6, 0), ("dx-6", -6, 0), ("dy+6", 0, 6), ("dy-6", 0, -6),
        ("dx+14", 14, 0), ("dx-14", -14, 0), ("dy+14", 0, 14), ("dy-14", 0, -14),
        ("dx+30", 30, 0), ("dx-30", -30, 0), ("dy+30", 0, 30), ("dy-30", 0, -30),
        ("half", 999, 0), ("zero", 998, 0),
    ]

    print("=== STAGE 1: Sweep 1-frame tweaks in rel=680..825 for P2 auto-collect at rel=1130 ===", flush=True)
    seen_rng827 = set()
    stage1_hits = []
    for r0 in range(680, 826, 1):
        g0 = (r0 // 5) * 5
        jc.restore_mutable(jp_gen, g, s_grid[g0])
        for r in range(g0, r0):
            g.step_game(base_pads[r])
        sn_r0 = jc.dump_mutable(jp_gen, g)
        p_orig = base_pads[r0]
        for pname, ddx, ddy in perts:
            if ddx == 999:
                p_mod = GamePad(p_orig.button, p_orig.stick_x // 2, p_orig.stick_y // 2)
            elif ddx == 998:
                p_mod = GamePad(p_orig.button, 0, 0)
            else:
                sx = max(-128, min(127, p_orig.stick_x + ddx))
                sy = max(-128, min(127, p_orig.stick_y + ddy))
                p_mod = GamePad(p_orig.button, sx, sy)
            if p_mod.stick_x == p_orig.stick_x and p_mod.stick_y == p_orig.stick_y:
                continue
            jc.restore_mutable(jp_gen, g, sn_r0)
            g.step_game(p_mod)
            for r in range(r0 + 1, 827):
                g.step_game(base_pads[r])
            rng827 = s.rng
            if rng827 in seen_rng827:
                continue
            seen_rng827.add(rng827)
            for r in range(827, 980):
                g.step_game(base_pads[r])
            bcs = get_p2_bcs(s)
            if not bcs:
                continue
            bc = min(bcs, key=lambda b: math.hypot(b[1] - 1338.0, b[3] - 1423.0))
            d_t = math.hypot(bc[1] - 1338.0, bc[3] - 1423.0)
            if bc[2] > 2450 and d_t < 320:
                # Verify to rel=1150!
                for r in range(980, 1150):
                    g.step_game(base_pads[r])
                if s.coins >= 95 and s.red_coins == 8:
                    stage1_hits.append((r0, pname, p_mod, hex(rng827), s.coins, round(d_t, 1)))
                    print(f"  STAGE1 HIT! r0={r0} {pname} rng827=0x{rng827:04x} c1150={s.coins} rc={s.red_coins} d_p2={d_t:.1f}", flush=True)
                    if s.coins >= 100:
                        print("  WHOA!! ALREADY c=100 FROM STAGE 1 ALONE!!", flush=True)
                    if len(stage1_hits) >= 12:
                        break
        if len(stage1_hits) >= 12:
            break

    print(f"Stage 1 done in {time.time()-t0:.1f}s: {len(seen_rng827)} unique rng827, {len(stage1_hits)} P2+RC8 hits!", flush=True)
    if not stage1_hits:
        return

    # ===== STAGE 2: For each Stage 1 winner, sweep 1-frame tweaks in rel=828..902 for P1 auto-collect! =====
    print("\n=== STAGE 2: Sweep 1-frame tweaks in rel=828..902 for P1 auto-collect (c=100 at rel=1130!) ===", flush=True)
    winner_pads = None
    for s1_idx, (r1, pname1, pmod1, rng1, c1, dp2) in enumerate(stage1_hits):
        mod1_pads = list(base_pads)
        mod1_pads[r1] = pmod1
        # Check if ALREADY c>=100!
        if c1 >= 100:
            winner_pads = mod1_pads
            print(f"  Using Stage 1 direct c=100 hit r1={r1} {pname1}!", flush=True)
            break

        # Build snapshot grid every 4f from rel=828..903
        g0 = (r1 // 5) * 5
        jc.restore_mutable(jp_gen, g, s_grid[g0])
        for r in range(g0, 828):
            g.step_game(mod1_pads[r])
        s2_grid = {}
        for r in range(828, 904):
            if (r - 828) % 4 == 0:
                s2_grid[r] = jc.dump_mutable(jp_gen, g)
            g.step_game(mod1_pads[r])

        seen_rng904 = set()
        for r2 in range(828, 903):
            g2 = 828 + ((r2 - 828) // 4) * 4
            jc.restore_mutable(jp_gen, g, s2_grid[g2])
            for r in range(g2, r2):
                g.step_game(mod1_pads[r])
            sn_r2 = jc.dump_mutable(jp_gen, g)
            p_orig = mod1_pads[r2]
            for pname2, ddx, ddy in perts:
                if ddx == 999:
                    p_mod = GamePad(p_orig.button, p_orig.stick_x // 2, p_orig.stick_y // 2)
                elif ddx == 998:
                    p_mod = GamePad(p_orig.button, 0, 0)
                else:
                    sx = max(-128, min(127, p_orig.stick_x + ddx))
                    sy = max(-128, min(127, p_orig.stick_y + ddy))
                    p_mod = GamePad(p_orig.button, sx, sy)
                if p_mod.stick_x == p_orig.stick_x and p_mod.stick_y == p_orig.stick_y:
                    continue
                jc.restore_mutable(jp_gen, g, sn_r2)
                g.step_game(p_mod)
                for r in range(r2 + 1, 904):
                    g.step_game(mod1_pads[r])
                rng904 = s.rng
                if rng904 in seen_rng904:
                    continue
                seen_rng904.add(rng904)
                # Step to 1140 to check c>=100 and rc==8!
                for r in range(904, 1140):
                    g.step_game(mod1_pads[r])
                if s.coins >= 100 and s.red_coins == 8:
                    print(f"  *** STAGE 2 JACKPOT!! s1=({r1},{pname1}) s2=({r2},{pname2}) rng904=0x{rng904:04x} c={s.coins} rc={s.red_coins} pos={tuple(round(v,1) for v in s.pos)} ***", flush=True)
                    winner_pads = list(mod1_pads)
                    winner_pads[r2] = p_mod
                    break
            if winner_pads is not None:
                break
        print(f"  s1[{s1_idx}] ({r1},{pname1}): {len(seen_rng904)} unique rng904 tested in {time.time()-t0:.1f}s", flush=True)
        if winner_pads is not None:
            break

    if winner_pads is None:
        print("No Stage 2 c=100 hit yet — expand r2 window / 2-frame tweaks!", flush=True)
        return

    # ===== STAGE 3: Run winner_pads through 100c star dance, then splice US post-16 tail -> 17* L6A1! =====
    print("\n=== STAGE 3: Splice post-100c tail -> 17* L6A1! ===", flush=True)
    # Run from frame 0 cleanly to verify!
    g2 = jp_gen.create_game()
    s2 = jc.FastState(g2, jc.JP)
    full_prefix = list(seed1075[:jp_entry])
    for p in full_prefix:
        g2.step_game(p)
    j_post16_rel = None
    final_course_pads = []
    for r in range(1320):
        # Mash A/B during 100c dance? Let's use winner_pads[r] up to dance end, or mash A during dialog!
        p = winner_pads[r]
        g2.step_game(p)
        final_course_pads.append(p)
        if r >= 1125 and (r % 15 == 0 or s2.stars == 16):
            if r in (1126, 1130, 1140, 1160, 1180, 1200, 1215, 1220, 1223, 1225, 1230, 1233) or (s2.stars == 16 and j_post16_rel is None):
                print(f"  JP rel={r}: c={s2.coins} rc={s2.red_coins} st={s2.stars} act=0x{s2.action:x} pos={tuple(round(v,1) for v in s2.pos)}", flush=True)
        if r >= 1150 and s2.stars == 16 and s2.action not in (0x1307, 0x1902):
            j_post16_rel = r + 1
            print(f"  JP post-100c dance resumes at rel={j_post16_rel}! (vs US {u_post16_rel} = {j_post16_rel - u_post16_rel:+d}f!)", flush=True)
            break

    if j_post16_rel is None:
        print("Did not finish 100c dance by rel=1320!", flush=True)
        return

    # Now splice verbatim US u_post16_rel..1550 (with Lockstep? Try verbatim first, then +1/-1 shift!)
    snap_post16 = jc.dump_mutable(jp_gen, g2)
    for shift in (0, -1, 1, -2, 2):
        jc.restore_mutable(jp_gen, g2, snap_post16)
        tail = []
        hit_17 = None
        for k in range(360):
            u_r = u_post16_rel + shift + k
            p = us_pads[us_entry + u_r] if us_entry + u_r < len(us_pads) else GamePad(0, 0, 0)
            g2.step_game(p)
            tail.append(p)
            if s2.stars >= 17 and s2.level == 6 and s2.area == 1:
                hit_17 = k + 1
                break
        tot_course = j_post16_rel + (hit_17 if hit_17 else 999)
        print(f"  shift={shift:+d}: hit_17={hit_17} (course={tot_course}f, total_dur={304+tot_course}f, delta_vs_US={304+tot_course-1835:+d}f) end_st={s2.stars} lvl={s2.level}A{s2.area} pos={tuple(round(v,1) for v in s2.pos)}", flush=True)
        if hit_17 is not None:
            out_pads = full_prefix + final_course_pads + tail
            out_path = os.path.join(OUT_DIR, "v014_wf_100c_s4_opt.m64")
            jc.save_m64(out_path, hdr, out_pads)
            print(f"  SAVED {out_path} ({len(out_pads)}f, dur={len(out_pads)-len(v13)}f = {len(out_pads)-len(v13)-1835:+d}f vs US 7310M!)", flush=True)
            break


if __name__ == "__main__":
    main()
