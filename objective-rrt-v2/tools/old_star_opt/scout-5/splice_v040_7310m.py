#!/usr/bin/env python3
"""Splice US 7310M's exact rel=349..701 (352f!) underwater CotMC RC#5..#8 + Star + L6A3 exit
onto our hardware-minimum JP post-DIALOG_011 seed (74702f = jlen 408) using camera-yaw + PD tracking!"""
import math, os, sys
OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def steer_pad(sj, tx, tz, btn=0, mag=127, max_turn_rad=None):
    px, py, pz = sj.pos
    world_rad = math.atan2(tx - px, tz - pz)
    if max_turn_rad is not None and sj.fvel > 5.0:
        cur_rad = sj.yaw * math.pi / 32768.0
        diff = math.atan2(math.sin(world_rad - cur_rad), math.cos(world_rad - cur_rad))
        if abs(diff) > max_turn_rad:
            world_rad = cur_rad + math.copysign(max_turn_rad, diff)
    cam_yaw = sj.lakitu_yaw
    rel = world_rad - (cam_yaw * math.pi / 32768.0)
    sx = max(-127, min(127, int(round(mag * math.sin(rel)))))
    sy = max(-127, min(127, int(round(-mag * math.cos(rel)))))
    return GamePad(btn, sx, sy)


def main():
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr39, pads39 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v039.m64"))
    _, seed_pads = C.load_m64(os.path.join(OUT_TOOLS, "v040_post_dlg_seed.m64"))

    # Record exact US 7310M trajectory from rel=347..590!
    gu = us_gen.create_game(); su = C.FastState(gu, C.US)
    for p in us_pads[:54071]: gu.step_game(p)
    us_traj = {}
    for rel in range(1, 705):
        gu.step_game(us_pads[54071 + rel - 1])
        if 320 <= rel <= 600:
            us_traj[rel] = (su.pos, su.action, su.red_coins, su.fvel)

    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    for p in seed_pads: g.step_game(p)
    snap0 = C.dump_mutable(jp_gen, g)

    # Phase 1: Sweep fast ledge launch (jlen=408 -> RC#4 -> straight dive-slide plunge into RC#5!)
    # Goal: reach rc=5 and land on floor (y < -350) as early as possible!
    best_p1 = None
    for a_f in (-1, 0, 1, 2):
        for b_f in (-1, 0, 1, 2, 3, 4):
            if b_f != -1 and a_f != -1 and b_f <= a_f:
                continue
            for aim_rc4 in [(250, -6400), (300, -6380), (360, -6360)]:
                for aim_rc5 in [(585, -6400), (540, -6380), (500, -6360), (585, -6320)]:
                    C.restore_mutable(jp_gen, g, snap0); s.refresh_base()
                    tail1 = []
                    got_rc4 = None
                    for f in range(65):
                        btn = 0
                        if f == a_f: btn |= C.A_BTN
                        if f == b_f: btn |= C.B_BTN
                        tx, tz = aim_rc4 if s.red_coins < 4 else aim_rc5
                        pad = steer_pad(s, tx, tz, btn=btn)
                        g.step_game(pad); tail1.append(pad)
                        if s.red_coins == 4 and got_rc4 is None:
                            got_rc4 = f + 1
                        if s.red_coins >= 5 and s.pos[1] < -350 and (s.action & 0x4000):
                            cand = (f + 1, got_rc4, s.pos, s.action, s.fvel, list(tail1), C.dump_mutable(jp_gen, g))
                            if best_p1 is None or cand[0] < best_p1[0]:
                                best_p1 = cand
                            break
    if best_p1 is None:
        print("Phase 1 failed! Trying wider aim...", flush=True)
        return
    f5, f4, p5, act5, fv5, tail1, snap5 = best_p1
    print(f"PHASE 1 BEST: RC#4@{408+f4}f, RC#5+floor@{408+f5}f (+{f5}f vs US +29f!) pos=({p5[0]:.0f},{p5[1]:.0f},{p5[2]:.0f}) act=0x{act5:x} fv={fv5:.1f}", flush=True)

    # Phase 2: Smooth inner-hitbox Metal-Water walk (RC#5 -> RC#6 -> RC#7 -> RC#8 -> Star -> L6A3!)
    # Compare: (a) smooth curved waypoints matching US 7310M inner edges (max_turn_rad keeps fv=21.9!)
    #          (b) US 7310M exact trajectory pursuit (tracking us_traj[rel] + lookahead!)
    best_total = None
    for mode in ("us_pursuit", "inner_curve"):
        for lookahead in (3, 5, 7, 10, 14):
            for max_turn_deg in (25, 35, 45, 60, 180):
                C.restore_mutable(jp_gen, g, snap5); s.refresh_base()
                tail2 = []
                rc_log = [(408 + f4, 4), (408 + f5, 5)]
                prev_rc = s.red_coins
                prev_btn = 0
                star_f = None
                u_ptr = 350
                for f in range(420):
                    if s.stars >= 44:
                        if s.in_save_menu():
                            btn = C.A_BTN if not (prev_btn & C.A_BTN) else 0
                            pad = GamePad(btn, 0, 0)
                        else:
                            pad = C.NEUTRAL_PAD
                    elif s.red_coins < 8:
                        if mode == "us_pursuit":
                            # Advance u_ptr to closest point on us_traj[350..465], then aim lookahead frames ahead!
                            best_u = u_ptr; best_d = 1e9
                            for u in range(max(350, u_ptr - 2), min(465, u_ptr + 15)):
                                ux, uy, uz = us_traj[u][0]
                                d = math.hypot(ux - s.pos[0], uz - s.pos[2])
                                if d < best_d:
                                    best_d = d; best_u = u
                            u_ptr = best_u
                            aim_u = min(465, u_ptr + lookahead)
                            tx, _, tz = us_traj[aim_u][0]
                        else:
                            # Inner-hitbox exact US collection coords!
                            targets = {
                                5: (124.0, -5719.0),   # RC#6 inner edge
                                6: (-423.0, -6018.0),  # RC#7 inner edge
                                7: (-237.0, -6592.0),  # RC#8 inner edge
                            }
                            tx, tz = targets[s.red_coins]
                            # Smooth arc around center pillar/slope between RC#6 and RC#7 (US passes (-193, -5769))
                            if s.red_coins == 6 and s.pos[0] > -120 and lookahead >= 7:
                                tx, tz = (-193.0, -5769.0)
                        pad = steer_pad(s, tx, tz, btn=0, max_turn_rad=math.radians(max_turn_deg))
                    else:
                        # 8 red coins! Head straight to live star & jump on exact first grabbable frame!
                        stars = C.scan_jp_objects(s, star_or_key_only=True)
                        sx, sy, sz = stars[0]["pos"] if stars else (-56.0, -304.0, -6898.0)
                        dist_xz = math.hypot(sx - s.pos[0], sz - s.pos[2])
                        # In US 7310M, Mario stands at (-56, -304, -6898) and grabs star at y=-304!
                        btn = C.A_BTN if (dist_xz < 220 and sy > s.pos[1] + 60 and not (prev_btn & C.A_BTN)) else 0
                        pad = steer_pad(s, sx, sz, btn=btn, max_turn_rad=math.radians(max_turn_deg))
                    g.step_game(pad); tail2.append(pad); prev_btn = pad.button
                    if s.red_coins > prev_rc:
                        prev_rc = s.red_coins
                        rc_log.append((408 + f5 + f + 1, prev_rc))
                    if s.stars >= 44 and star_f is None:
                        star_f = 408 + f5 + f + 1
                    if s.stars >= 44 and s.level == 6 and s.area == 3:
                        tot_visit = 408 + f5 + f + 1
                        if best_total is None or tot_visit < best_total[0]:
                            best_total = (tot_visit, star_f, mode, lookahead, max_turn_deg, rc_log, list(seed_pads) + tail1 + tail2)
                            print(f"  NEW BEST! {mode:11s} la={lookahead:2d} turn={max_turn_deg:3d}: visit={tot_visit}f (total={len(pads39)+tot_visit}f, star@{star_f}f, SAVED={909-tot_visit}f!, delta={tot_visit-702:+d}f) rcs={rc_log}", flush=True)
                        break

    if best_total:
        tot_visit, star_f, mode, la, turn, rc_log, full_pads = best_total
        out_seed = os.path.join(OUT_TOOLS, "v040_7310m_splice.m64")
        C.save_m64(out_seed, hdr39, full_pads)
        print(f"\n*** SPLICE SEED SAVED: {out_seed} -> total={len(full_pads)}f (visit={tot_visit}f, SAVED {75203-len(full_pads)}f vs old 75203f!, delta={tot_visit-702:+d}f vs US 702f) ***", flush=True)
    else:
        print("Phase 2 failed!", flush=True)


if __name__ == "__main__":
    main()
