#!/usr/bin/env python3
"""Quick 2s test to cleanly bypass RC#8 (1277, 2600, 1350), grab BC#2 (985, 2560, 1772) -> c=98,
then grab RC#8 -> c=100+rc=8 (100c overlaps RC#8 cutscene!) -> 17* L6A1 at <= +25f!!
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
    dx = tx - s_cur.pos[0]
    dz = tz - s_cur.pos[2]
    if dx * dx + dz * dz < 1e-9:
        return 0, 0
    rel = math.atan2(dx, dz) - s_cur.lakitu_yaw * (2.0 * math.pi / 65536.0)
    sx = math.sin(rel); sy = -math.cos(rel)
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

    # First: get fast BC#1 grab (keep US high speed! Test r_div=1080..1090, dive-rollout or slide into BC#1)
    # Then bypass RC#8 (1277, 2600, 1350) either by:
    #   A) High jump OVER RC#8: jump at d_rc8 in (300..520) -> hold A -> peak y >= 2740 right over (1277, 1350)!
    #   B) Outer arc around RC#8: (1580, 1280) -> (1420, 1580) -> (1120, 1750) -> (985, 1772)!
    #   C) Inner arc around RC#8: (1400, 1080) -> (1100, 1180) -> (985, 1772)!
    best_overlap = None
    waypoints_list = [
        ("over_d460", None, 460),
        ("over_d400", None, 400),
        ("over_d350", None, 350),
        ("over_d300", None, 300),
        ("over_d260", None, 260),
        ("outer1", [(1580, 1280), (1440, 1540), (1180, 1720)], 380),
        ("outer2", [(1600, 1350), (1480, 1620), (1200, 1780)], 420),
        ("inner1", [(1480, 1080), (1140, 1180), (1020, 1450)], 380),
        ("inner2", [(1420, 1060), (1080, 1220), (985, 1520)], 340),
    ]

    for r_div in (1080, 1084, 1088):
        for mode_name, wps, jmp_d in waypoints_list:
            for jmp_type in ("A", "DJ", "LJ"):
                jc.restore_mutable(jp_gen, g, snap_1075)
                seq = []
                for r in range(1075, r_div):
                    p = us_pads[us_entry + r]
                    g.step_game(p); seq.append(p)
                phase = 1
                wp_idx = 0
                c_at_rc8 = None
                hit_100_rel = None
                z_hold = 0
                jumped_over = False
                for k in range(230):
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
                        break

                    d_rc8 = math.hypot(s.pos[0] - 1277.0, s.pos[2] - 1350.0)
                    if phase == 1:
                        tx, tz = 1737.0, 254.0
                    elif phase == 2:
                        if s.pos[2] < 920:
                            tx, tz = 1660.0, 1020.0
                        elif wps is not None and wp_idx < len(wps):
                            tx, tz = wps[wp_idx]
                            if math.hypot(tx - s.pos[0], tz - s.pos[2]) < 150:
                                wp_idx += 1
                        else:
                            tx, tz = 985.0, 1772.0
                    else:
                        tx, tz = 1277.0, 1350.0

                    sx, sy = steer(s, tx, tz)
                    btn = 0
                    grounded = s.action in (0x04000440, 0x04000470, 0x04000471, 0x04000472, 0x04000443, 0x0c400201)
                    air_jump = s.action in (0x03000880, 0x03000881, 0x01000882, 0x010008a6, 0x01000888, 0x01000887)
                    if s.action == 0x00880456:
                        btn = jc.A_BTN
                    elif s.action == 0x0800034b:
                        btn = jc.A_BTN
                    elif air_jump and s.vel[1] > 0:
                        btn = jc.A_BTN
                    elif phase == 2 and s.pos[2] >= 900 and d_rc8 < jmp_d and grounded and s.pos[2] < 1420:
                        if jmp_type == "LJ" and s.fvel > 12.0:
                            if z_hold == 0: btn = jc.Z_TRIG; z_hold = 1
                            else: btn = jc.Z_TRIG | jc.A_BTN; z_hold = 0
                        else:
                            btn = jc.A_BTN
                    elif phase == 2 and jmp_type == "DJ" and 900 <= s.pos[2] <= 1150 and grounded and not jumped_over:
                        btn = jc.A_BTN; jumped_over = True
                    elif phase == 3 and math.hypot(tx - s.pos[0], tz - s.pos[2]) < 300 and grounded:
                        btn = jc.A_BTN
                    elif grounded and s.fvel > 25.0 and ((phase == 1 and s.pos[2] < -100) or (phase == 2 and s.pos[2] < 750) or (phase == 3 and math.hypot(tx - s.pos[0], tz - s.pos[2]) > 320)):
                        btn = jc.B_BTN
                    else:
                        z_hold = 0
                    p = GamePad(btn, sx, sy)
                    g.step_game(p); seq.append(p)

                if s.coins >= 98 and (c_at_rc8 is None or c_at_rc8 == 100):
                    print(f"  *** C98+ BYPASS!! r_div={r_div} {mode_name} {jmp_type}: rel={r_div+len(seq)} c={s.coins} rc={s.red_coins} c_at_rc8={c_at_rc8} hit100={hit_100_rel} pos={tuple(round(v,1) for v in s.pos)} ***", flush=True)
                if hit_100_rel is not None and c_at_rc8 == 100:
                    if best_overlap is None or hit_100_rel < best_overlap[0]:
                        best_overlap = (hit_100_rel, r_div, mode_name, jmp_type, list(seq))

    if best_overlap is None:
        print(f"Done in {time.time()-t0:.1f}s: no clean c=100 overlap yet!", flush=True)
        return

    hit_rel, r_div, mname, jtype, seq_to_100 = best_overlap
    print(f"\n=== JACKPOT OVERLAP!! rel={hit_rel} (+{hit_rel-1130}f vs US 1130!) ({r_div} {mname} {jtype}) ===", flush=True)
    jc.restore_mutable(jp_gen, g, snap_1075)
    for p in seq_to_100:
        g.step_game(p)

    # Continue through RC#8 cutscene + grab 100c star (bhv=0x7f5250) + mash JP 100c dance!
    seq_post = []
    st16_end_rel = None
    for k in range(420):
        rel = hit_rel + k
        if s.stars < 16:
            s100 = [o for o in jc.scan_jp_objects(s) if o["bhv"] == 0x7f5250]
            if s100:
                o = s100[0]
                sx, sy = steer(s, o["pos"][0], o["pos"][2])
                d2 = math.hypot(o["pos"][0] - s.pos[0], o["pos"][2] - s.pos[2])
                grounded = s.action in (0x04000440, 0x04000470, 0x04000471, 0x04000472, 0x04000443, 0x0c400201)
                air_jump = s.action in (0x03000880, 0x03000881, 0x01000882, 0x010008a6, 0x01000888, 0x01000887)
                btn = 0
                if air_jump and s.vel[1] > 0:
                    btn = jc.A_BTN
                elif d2 < 220 and grounded:
                    btn = jc.A_BTN  # jump / double-jump up to y=2854!
                p = GamePad(btn, sx, sy)
            else:
                p = GamePad(jc.A_BTN if k % 2 == 0 else 0, 0, 0)
        else:
            if s.action in (0x1307, 0x1902, 0x1303, 0x1900, 0x1302, 0x1304, 0x1306, 0x1904, 0x1907):
                p = GamePad(jc.A_BTN if k % 2 == 0 else jc.B_BTN, 0, 0)
            else:
                st16_end_rel = rel
                print(f"  JP 100c dance ended at rel={st16_end_rel} (vs US 1347 = {st16_end_rel-1347:+d}f!!) pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:x}", flush=True)
                break
        g.step_game(p); seq_post.append(p)
        if k in (80, 100, 120, 140, 180, 220, 260):
            print(f"  post+{k:3d}: st={s.stars} act=0x{s.action:x} pos={tuple(round(v,1) for v in s.pos)}", flush=True)

    if st16_end_rel is None:
        print("Did not finish 100c dance!", flush=True)
        return

    post16_pads = list(seed_best) + seq_to_100 + seq_post
    post16_path = os.path.join(WORK, "seed_v014_overlap_post16.m64")
    jc.save_m64(post16_path, hdr, post16_pads)
    print(f"Saved {post16_path} ({len(post16_pads)}f, rel={st16_end_rel}, vs US 1347 = {st16_end_rel-1347:+d}f!)", flush=True)

    # Steer/dive to WF:S4 (4552.9, 320.5, 2457.2) -> 17* L6A1!
    snap_p16 = jc.dump_mutable(jp_gen, g)
    best_fin = None
    for dive_k in (0, 5, 15, 30, 50, 999):
        for lj_start in (True, False):
            jc.restore_mutable(jp_gen, g, snap_p16)
            tail = []
            for k in range(420):
                if s.stars >= 17 and s.level == 6 and s.area == 1:
                    if best_fin is None or len(tail) < len(best_fin):
                        best_fin = list(tail)
                        tot = len(post16_pads) + len(tail)
                        dur = tot - len(v13)
                        print(f"  *** 17* L6A1!! dive_k={dive_k} lj={lj_start} tail={len(tail)}f -> TOTAL dur={dur}f ({dur-1835:+d}f vs US 7310M!!) ***", flush=True)
                    break
                s4s = [o for o in jc.scan_jp_objects(s) if o["bhv"] in (0x7f8a40, 0x7f8a10) and o["star_idx"] == 3]
                tx, tz = (s4s[0]["pos"][0], s4s[0]["pos"][2]) if s4s else (4552.9, 2457.2)
                sx, sy = steer(s, tx, tz)
                btn = 0
                grounded = s.action in (0x04000440, 0x04000470, 0x04000471, 0x04000472, 0x04000443, 0x0c400201)
                air_jump = s.action in (0x03000880, 0x03000881, 0x01000882, 0x010008a6, 0x01000888, 0x01000887)
                if s.stars >= 17:
                    btn = jc.A_BTN if k % 2 == 0 else 0
                elif s.action in (0x00880456, 0x0800034b):
                    btn = jc.A_BTN
                elif air_jump and s.vel[1] > 0:
                    btn = jc.A_BTN
                elif lj_start and k == 2 and grounded:
                    btn = jc.Z_TRIG
                elif lj_start and k == 3:
                    btn = jc.Z_TRIG | jc.A_BTN
                elif k == dive_k:
                    btn = jc.B_BTN
                elif grounded and s.pos[1] < 900 and math.hypot(tx - s.pos[0], tz - s.pos[2]) < 350:
                    btn = jc.A_BTN
                elif grounded and s.pos[1] < 2400 and s.fvel > 22.0 and math.hypot(tx - s.pos[0], tz - s.pos[2]) > 450:
                    btn = jc.B_BTN
                p = GamePad(btn, sx, sy)
                g.step_game(p); tail.append(p)
            if best_fin is None and dive_k == 15 and lj_start:
                print(f"  [S4 diag] end st={s.stars} pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:x} lvl={s.level}A{s.area}", flush=True)

    if best_fin is not None:
        full = post16_pads + best_fin
        seed_full = os.path.join(WORK, "seed_v014_overlap_full.m64")
        jc.save_m64(seed_full, hdr, full)
        print(f"SAVED OVERLAP FULL SEED: {seed_full} ({len(full)}f, dur={len(full)-len(v13)}f = {len(full)-len(v13)-1835:+d}f vs US 7310M!)", flush=True)
        out_p = os.path.join(OUT_DIR, "v014_wf_100c_s4_opt.m64")
        old_len = len(jc.load_m64(out_p)[1]) if os.path.exists(out_p) else 999999
        if len(full) < old_len:
            jc.save_m64(out_p, hdr, full)
            print(f"UPDATED {out_p} ({old_len}f -> {len(full)}f!)", flush=True)


if __name__ == "__main__":
    main()
