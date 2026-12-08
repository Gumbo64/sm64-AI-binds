#!/usr/bin/env python3
"""Direct calibrated steering for V014 WF:100c+S4 on seed_v014_best_rel1075.m64 (304f +8f hub, [743, 814]):
  BC#1 = (1737, 2560, 254)
  BC#2 = (985,  2560, 1772)
  RC#8 = (1277, 2600, 1350)
  S4   = (4553, 320,  2457)
1) Steer BC#1 -> BC#2 (bypassing RC#8!) -> RC#8 so c=98->100 ON RC#8 (overlaps 100c spawn with RC#8 cutscene!).
2) Wait through RC#8 cutscene + collect 100c star + mash JP 100c dance -> resumes ~rel=1350..1365!
3) Splice/Lockstep/steer exact US dive to WF:S4 (191f!) -> 17* L6A1 at <= +25f!!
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


def steer(s_cur, tx, tz, mag=127.0):
    """Exact SM64 update_mario_inputs inverse: intendedYaw = cam_yaw + atan2(stick_x, -stick_y)."""
    dx = tx - s_cur.pos[0]
    dz = tz - s_cur.pos[2]
    if dx * dx + dz * dz < 1e-9:
        return 0, 0
    target_yaw = math.atan2(dx, dz)
    cam_yaw = s_cur.lakitu_yaw * (2.0 * math.pi / 65536.0)
    rel = target_yaw - cam_yaw
    sx = math.sin(rel)
    sy = -math.cos(rel)
    m = max(abs(sx), abs(sy), 1e-9)
    return max(-128, min(127, int(round(sx / m * mag)))), max(-128, min(127, int(round(sy / m * mag))))


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed_best = jc.load_m64(os.path.join(WORK, "seed_v014_best_rel1075.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_entry = 18160 + 296
    jp_entry = len(v13) + 304  # 18800

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in seed_best:
        g.step_game(p)
    snap_1075 = jc.dump_mutable(jp_gen, g)
    print(f"At rel=1075: pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:x} c={s.coins} rc={s.red_coins} lyaw={s.lakitu_yaw}", flush=True)

    # Check exact rel=1075..1115 under US inputs so we see when Mario is closest to BC#1 (1737, 2560, 254)
    for r in range(1075, 1118):
        g.step_game(us_pads[us_entry + r])
        if r in (1080, 1086, 1090, 1095, 1100, 1104, 1108, 1112, 1116):
            print(f"  US rel={r}: pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) act=0x{s.action:x} fv={s.fvel:.1f} c={s.coins} lyaw={s.lakitu_yaw}", flush=True)

    # Use exact SM64 camera-to-stick inverse steer()!

    # Strategy: follow US rel=1075..r_div (where r_div in 1075..1095), then steer:
    #   Phase 1: hit BC#1 (1737, 2560, 254) -> c >= 93
    #   Phase 2: hit BC#2 (985, 2560, 1772) via waypoint (1040, 2560, 1150) to avoid RC#8 (1277, 2600, 1350) -> c >= 98
    #   Phase 3: hit RC#8 (1277, 2600, 1350) -> c == 100 and rc == 8!
    # Sweep (r_div, lj_mode, dive_mode) to find the FASTEST rel where c==100 and rc==8!
    best_overlap = None
    for r_div in (1075, 1080, 1084, 1088, 1092, 1096):
        for use_lj in (True, False):
            for dive_p2 in (True, False):
                for wp_x, wp_z in [(985.0, 1120.0), (1050.0, 1180.0), (1120.0, 1680.0), (1450.0, 1550.0), (1050.0, 1050.0)]:
                    jc.restore_mutable(jp_gen, g, snap_1075)
                    seq = []
                    for r in range(1075, r_div):
                        p = us_pads[us_entry + r]
                        g.step_game(p); seq.append(p)
                    phase = 1
                    hit_100_rel = None
                    c_at_rc8 = None
                    z_hold = 0
                    for k in range(145):
                        rel = r_div + k
                        if s.coins >= 93 and phase == 1:
                            phase = 2
                        if s.coins >= 98 and phase == 2:
                            phase = 3
                        if s.red_coins == 8 and c_at_rc8 is None:
                            c_at_rc8 = s.coins
                        if s.coins >= 100 and s.red_coins == 8:
                            hit_100_rel = rel
                            break
                        if s.pos[1] < 2350:
                            break  # fell off ledge

                        # Choose target
                        d_rc8 = math.hypot(s.pos[0] - 1277.0, s.pos[2] - 1350.0)
                        if phase == 1:
                            tx, tz = 1737.0, 254.0
                        elif phase == 2:
                            if s.pos[2] < 920:
                                tx, tz = 1660.0, 1000.0
                            elif s.pos[0] > 1180 and s.pos[2] < 1550:
                                tx, tz = wp_x, wp_z
                            else:
                                tx, tz = 985.0, 1772.0
                        else:
                            tx, tz = 1277.0, 1350.0

                        dist = math.hypot(tx - s.pos[0], tz - s.pos[2])
                        sx, sy = steer(s, tx, tz)
                        btn = 0
                        grounded = s.action in (0x04000440, 0x04000470, 0x04000471, 0x04000472, 0x04000443, 0x0c400201)
                        air_jump = s.action in (0x03000880, 0x03000881, 0x01000882, 0x010008a6, 0x01000888, 0x01000887)
                        if s.action == 0x00880456:  # dive slide -> rollout!
                            btn = jc.A_BTN
                        elif s.action == 0x0800034b:  # ledge grab -> climb up!
                            btn = jc.A_BTN
                        elif air_jump and s.vel[1] > 0:
                            btn = jc.A_BTN  # hold A for full jump height!
                        elif phase == 2 and (s.pos[2] >= 940 and s.pos[2] <= 1450) and grounded:
                            # Jump & DOUBLE-JUMP right over RC#8 (y>2800!) straight to BC#2!
                            btn = jc.A_BTN
                        elif phase == 3 and dist < 280 and grounded:
                            btn = jc.A_BTN
                        elif phase == 1 and s.pos[2] < 0 and grounded and use_lj and s.fvel > 20.0:
                            if z_hold == 0:
                                btn = jc.Z_TRIG; z_hold = 1
                            else:
                                btn = jc.Z_TRIG | jc.A_BTN; z_hold = 0
                        elif dive_p2 and grounded and s.fvel > 24.0 and phase == 2 and s.pos[2] < 850:
                            btn = jc.B_BTN
                        else:
                            z_hold = 0
                            if phase == 2 and s.pos[2] > 1450 and dist > 200 and grounded and use_lj and s.fvel > 16.0:
                                if z_hold == 0:
                                    btn = jc.Z_TRIG; z_hold = 1
                                else:
                                    btn = jc.Z_TRIG | jc.A_BTN; z_hold = 0
                            elif phase == 3 and dist > 260 and grounded and s.fvel > 16.0:
                                btn = jc.B_BTN if dive_p2 else jc.A_BTN
                        p = GamePad(btn, sx, sy)
                        g.step_game(p); seq.append(p)

                    if hit_100_rel is not None and c_at_rc8 == 100:
                        if best_overlap is None or hit_100_rel < best_overlap[0]:
                            best_overlap = (hit_100_rel, r_div, use_lj, dive_p2, wp_x, list(seq))
                            print(f"  OVERLAP HIT! c=100+rc=8 at rel={hit_100_rel} (US=1130, +{hit_100_rel-1130}f!) r_div={r_div} lj={use_lj} dive={dive_p2} wp={wp_x} pos={tuple(round(v,1) for v in s.pos)}", flush=True)
                    elif s.coins >= 98 or (s.coins >= 93 and wp_x == 780.0 and lj_val_ok if False else False):
                        pass
                    if s.coins >= 95:
                        print(f"  [c>=95] r_div={r_div} lj={use_lj} dive={dive_p2} wp={wp_x}: rel={r_div+len(seq)} c={s.coins} rc={s.red_coins} c_at_rc8={c_at_rc8} phase={phase} pos={tuple(round(v,1) for v in s.pos)}", flush=True)

    if best_overlap is None:
        print("No overlap hit yet — let's inspect why!", flush=True)
        return

    hit_rel, r_div, use_lj, dive_p2, wp_x, seq_to_100 = best_overlap
    print(f"\n=== Best overlap: rel={hit_rel} (+{hit_rel-1130}f vs US 1130!) — continuing through 100c star & WF:S4! ===", flush=True)
    jc.restore_mutable(jp_gen, g, snap_1075)
    for p in seq_to_100:
        g.step_game(p)
    snap_100 = jc.dump_mutable(jp_gen, g)

    # Trace 260f from hit_rel: find where 100c star spawns, grab it, mash JP 100c dance!
    # Wait: during RC#8 cutscene Mario can't move; right when cutscene ends (or while 100c star drops onto Mario!), jump/steer into 100c star!
    seq_post = []
    st16_end_rel = None
    for k in range(280):
        rel = hit_rel + k
        # Find 100c star object (bhv 0x7f7178? or check any star obj)
        stars = [o for o in jc.scan_jp_objects(s) if o["star_idx"] is not None]
        if s.stars < 16:
            # Steer to nearest star above y=2400 (100c star!) and jump if needed!
            s100 = [o for o in stars if o["pos"][1] > 2300]
            if s100:
                o = min(s100, key=lambda x: math.dist(x["pos"], s.pos))
                sx, sy = steer(s, o["pos"][0], o["pos"][2])
                btn = jc.A_BTN if (math.hypot(o["pos"][0]-s.pos[0], o["pos"][2]-s.pos[2]) < 150 and o["pos"][1] > s.pos[1] + 40 and k % 2 == 0) else 0
                p = GamePad(btn, sx, sy)
            else:
                p = GamePad(jc.A_BTN if k % 2 == 0 else 0, 0, 0)
        else:
            # Mash A/B to clear 100c dialog fastest!
            if s.action in (0x1307, 0x1902, 0x1303, 0x1900, 0x1302, 0x1304):
                p = GamePad(jc.A_BTN if k % 2 == 0 else jc.B_BTN, 0, 0)
            else:
                st16_end_rel = rel
                print(f"  JP 100c dance ended at rel={st16_end_rel} (vs US 1347 = {st16_end_rel-1347:+d}f!!) pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:x}", flush=True)
                break
        g.step_game(p); seq_post.append(p)
        if k in (0, 20, 40, 60, 80, 100, 120, 140, 160, 180, 200, 220) or (s.stars == 16 and len(seq_post) > 1 and k % 20 == 0):
            print(f"  rel={rel}: st={s.stars} act=0x{s.action:x} pos={tuple(round(v,1) for v in s.pos)} nstars={len(stars)}", flush=True)

    if st16_end_rel is None:
        print("Did not finish 100c star dance!", flush=True)
        return

    # Save post-100c seed!
    post16_pads = list(seed_best) + seq_to_100 + seq_post
    post16_path = os.path.join(WORK, "seed_v014_overlap_post16.m64")
    jc.save_m64(post16_path, hdr, post16_pads)
    print(f"Saved {post16_path} ({len(post16_pads)}f, rel={st16_end_rel}, vs US 1347 = {st16_end_rel-1347:+d}f!)", flush=True)

    # Now steer/dive straight to WF:S4 (4552.9, 320.5, 2457.2) -> 17* L6A1!
    snap_p16 = jc.dump_mutable(jp_gen, g)
    # Try simple calibrated long-jump/dive off ledge toward (4553, 320, 2457)!
    best_fin = None
    for dive_k in (0, 2, 5, 10, 15, 25, 40, 60, 999):
        for lj_start in (True, False):
            jc.restore_mutable(jp_gen, g, snap_p16)
            tail = []
            for k in range(280):
                if s.stars >= 17 and s.level == 6 and s.area == 1:
                    if best_fin is None or len(tail) < len(best_fin):
                        best_fin = list(tail)
                        tot = len(post16_pads) + len(tail)
                        dur = tot - len(v13)
                        print(f"  *** 17* L6A1!! dive_k={dive_k} lj={lj_start} tail={len(tail)}f -> TOTAL dur={dur}f ({dur-1835:+d}f vs US 7310M!!) ***", flush=True)
                    break
                # Find S4 star position dynamically!
                s4s = [o for o in jc.scan_jp_objects(s) if o["star_idx"] is not None and o["pos"][1] < 1000]
                tx, tz = (s4s[0]["pos"][0], s4s[0]["pos"][2]) if s4s else (4552.9, 2457.2)
                sx, sy = steer(s, tx, tz)
                btn = 0
                grounded = s.action in (0x04000440, 0x04000470, 0x04000471, 0x04000472, 0x04000443, 0x0c400201)
                if s.stars >= 17:
                    btn = jc.A_BTN if k % 2 == 0 else 0
                elif s.action == 0x00880456:
                    btn = jc.A_BTN
                elif lj_start and k == 2 and grounded:
                    btn = jc.Z_TRIG
                elif lj_start and k == 3:
                    btn = jc.Z_TRIG | jc.A_BTN
                elif k == dive_k:
                    btn = jc.B_BTN
                elif s.pos[1] < 500 and grounded and math.hypot(tx - s.pos[0], tz - s.pos[2]) < 250:
                    btn = jc.A_BTN
                p = GamePad(btn, sx, sy)
                g.step_game(p); tail.append(p)

    if best_fin is not None:
        full = post16_pads + best_fin
        out_p = os.path.join(OUT_DIR, "v014_wf_100c_s4_opt.m64")
        old_len = len(jc.load_m64(out_p)[1]) if os.path.exists(out_p) else 999999
        if len(full) < old_len:
            jc.save_m64(out_p, hdr, full)
            print(f"SAVED {out_p} ({len(full)}f, dur={len(full)-len(v13)}f = {len(full)-len(v13)-1835:+d}f vs US 7310M!)", flush=True)


if __name__ == "__main__":
    main()
