#!/usr/bin/env python3
"""Directly sweep 2-segment approach to land in the exact US u=22801 sweet spot (x~1655..1670, z~-5780..-5760, yaw~-5870),
grab KBB at (1574.8, -5684.0) yaw~-5870, and run LockstepSession u=22807..23406 to L6A1!"""
import math
import os
import re
import sys

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

US_ROM = "/workspaces/sm64-combined/sm64-binds/baserom.us.z64"
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
PREFIX_M64 = os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_post_dlg17_prefix.m64")

def get_kbb(st, pool, kbb_bhv):
    for i in range(240):
        b = pool + i * 0x260
        if C.read_i16(st.base, b + 0x74) and C.read_u32(st.base, b + 0x20C) == kbb_bhv:
            return (
                C.read_i32(st.base, b + 332),
                C.read_i32(st.base, b + 340),
                C.read_f32(st.base, b + 0xA0),
                C.read_f32(st.base, b + 0xA4),
                C.read_f32(st.base, b + 0xA8),
                C.read_i16(st.base, b + 0xD4),
            )
    return None

def yaw_to_stick(target_yaw, cam_yaw, mag=127):
    rel = ((target_yaw - cam_yaw + 32768) % 65536) - 32768
    rad = rel * math.pi / 32768.0
    sx = max(-128, min(127, int(round(mag * math.sin(rad)))))
    sy = max(-128, min(127, int(round(-mag * math.cos(rad)))))
    return sx, sy

def ang_diff(a, b):
    return abs(((a - b + 32768) % 65536) - 32768)

def main():
    us_gen = SM64GameGenerator.from_file(US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(US_M64)
    jp_hdr, pre_pads = C.load_m64(PREFIX_M64)

    g_us = us_gen.create_game()
    for f in range(22807):
        g_us.step_game(us_pads[f])
    us_snap = C.dump_mutable(us_gen, g_us)
    su = C.FastState(g_us, C.US)
    tx, tz, tyaw, tcam = su.pos[0], su.pos[2], su.yaw, su.lakitu_yaw

    g_jp = jp_gen.create_game()
    for p in pre_pads:
        g_jp.step_game(p)
    jp_snap0 = C.dump_mutable(jp_gen, g_jp)
    sj = C.FastState(g_jp, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]

    # Remember: on frame 0 (ACT_IDLE -> ACT_WALKING), yaw snaps INSTANTLY to y0!
    # Then Mario turns at up to +2048/f toward y_end (e.g. -5870)!
    # If y0 is slightly north of -18405 (say -20500..-19000), Mario moves MORE NORTH on frame 0..1, erasing the +27u Z offset!
    grabs = []
    for y0 in range(-22500, -17500, 250):
        for n_hold in (0, 1, 2):
            for y_end in range(-6400, -5200, 200):
                for n_turn in range(5, 9):
                    C.restore_mutable(jp_gen, g_jp, jp_snap0)
                    sj.refresh_base()
                    pads = []
                    # Frame 0: snap to y0
                    sx, sy = yaw_to_stick(y0, sj.lakitu_yaw, 127)
                    p = GamePad(0, sx, sy)
                    g_jp.step_game(p); pads.append(p)
                    # Hold y0 for n_hold frames
                    for i in range(n_hold):
                        sx, sy = yaw_to_stick(y0, sj.lakitu_yaw, 127)
                        p = GamePad(0x0002 if len(pads) in (2,5,8) else 0, sx, sy)
                        g_jp.step_game(p); pads.append(p)
                    # Turn toward y_end for n_turn frames
                    for i in range(n_turn):
                        sx, sy = yaw_to_stick(y_end, sj.lakitu_yaw, 127)
                        p = GamePad(0x0002 if len(pads) in (2,5,8) else 0, sx, sy)
                        g_jp.step_game(p); pads.append(p)
                    # Punch (B, stick=(0,0))
                    ok = False
                    for k in range(6):
                        b = 0x4000 | (0x0002 if len(pads) in (2,5,8) else 0)
                        p = GamePad(b, 0, 0)
                        g_jp.step_game(p); pads.append(p)
                        if sj.action == 0x00000383:
                            for _ in range(2):
                                p2 = GamePad(0x4000, 0, 0)
                                g_jp.step_game(p2); pads.append(p2)
                                kb = get_kbb(sj, pool, kbb_jp)
                                if kb and kb[0] == 1:
                                    ok = True
                                    break
                            break
                        if sj.action not in (0x04000440, 0x00800457, 0x0c400201):
                            break
                    if ok:
                        dpos = math.hypot(sj.pos[0] - tx, sj.pos[2] - tz)
                        dy = ang_diff(sj.yaw, tyaw)
                        grabs.append((dpos + dy * 0.04, len(pads), dpos, dy, round(sj.pos[0],2), round(sj.pos[2],2), sj.yaw, sj.lakitu_yaw, pads))

    grabs.sort(key=lambda x: x[0])
    print(f"Found {len(grabs)} sweet-spot grabs! Top 12:")
    for g_it in grabs[:12]:
        print(f"  sc={g_it[0]:5.2f} len={g_it[1]:2d} dpos={g_it[2]:5.2f} dyaw={g_it[3]:4d} M=({g_it[4]:7.2f},{g_it[5]:8.2f}) yaw={g_it[6]:6d} cam={g_it[7]:5d}")

    best_win = None
    for idx, g_it in enumerate(grabs[:20]):
        for pd in (None, (0.3, 0.1, 25), (0.6, 0.15, 40), (0.9, 0.25, 55)):
            C.restore_mutable(us_gen, g_us, us_snap)
            su.refresh_base()
            C.restore_mutable(jp_gen, g_jp, jp_snap0)
            sj.refresh_base()
            jp_seg = list(g_it[8])
            for p in jp_seg:
                g_jp.step_game(p)
            sess = C.LockstepSession(g_us, 22807, g_jp, us_pads, jp_pads_out=jp_seg, prev_jp_btn=jp_seg[-1].button, jp_gen=jp_gen, pd_gain=pd)
            while sess.u_idx < 23406 and len(jp_seg) < 950:
                sess.step_once()
            if sj.stars == 21 and sj.level == 6 and sj.area == 1:
                tot = len(pre_pads) + len(jp_seg)
                dur = tot - 22807
                vdelta = dur - 1295
                print(f"  *** FULL WIN! grab={idx} pd={pd} total_jp={tot} dur={dur} visit_delta={vdelta:+d}f (SAVED {24924-tot:+d}f!) dlgs={sess.dialogs_synced}")
                if best_win is None or tot < best_win[0]:
                    best_win = (tot, vdelta, list(pre_pads) + list(jp_seg))
            elif idx < 3 and pd in (None, (0.6, 0.15, 40)):
                kb = get_kbb(sj, pool, kbb_jp)
                print(f"  grab={idx} pd={pd}: L{sj.level}A{sj.area} stars={sj.stars} pos={[round(x,1) for x in sj.pos]} kbb={kb[:3] if kb else None} dlgs={sess.dialogs_synced}")

    if best_win is not None:
        out_p = os.path.join(OBRRT, "runs/old_star_opt/scout-4/v018_opt_cand1.m64")
        C.save_m64(out_p, jp_hdr, best_win[2])
        print(f"\n>>> SAVED FULL WIN: {out_p} ({best_win[0]}f, visit_delta={best_win[1]:+d}f, saved={24924-best_win[0]:+d}f!)")

if __name__ == "__main__":
    main()
