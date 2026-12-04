#!/usr/bin/env python3
"""Walk 3-6 frames in ACT_HOLD_WALKING from JP's Throw #1 ACT_HOLD_IDLE (1546.6, -5664.1)
onto US's EXACT u=22844 state (1574.85, 4293.0, -5683.98, yaw=-5870, cam=1563),
then run LockstepSession(u=22844..23406) -> Throw #1 + 1f Throw #2 + 1f Throw #3 + JP DIALOG_116 + Star Grab + L6A1!"""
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

    # Advance US to u=22844 (first frame of ACT_HOLD_IDLE right before Throw #1!)
    g_us = us_gen.create_game()
    for f in range(22844):
        g_us.step_game(us_pads[f])
    us_snap = C.dump_mutable(us_gen, g_us)
    su = C.FastState(g_us, C.US)
    tx, tz, tyaw, tcam = su.pos[0], su.pos[2], su.yaw, su.lakitu_yaw
    print(f"US target u=22844: M=({tx:.2f},{tz:.2f}) yaw={tyaw} cam={tcam} act={su.action:#x}")

    # Advance JP through Throw #1 grab -> ACT_PICKING_UP (matching US's C-right camera rotation to cam=1563!)
    g_jp = jp_gen.create_game()
    for p in pre_pads:
        g_jp.step_game(p)
    sj = C.FastState(g_jp, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]

    t1_pads = []
    # Grab at rel=12: (-20000, 1, -4500, 7) + punch
    sx, sy = yaw_to_stick(-20000, sj.lakitu_yaw)
    p = GamePad(0, sx, sy); g_jp.step_game(p); t1_pads.append(p)
    for i in range(7):
        sx, sy = yaw_to_stick(-4500, sj.lakitu_yaw)
        btn = 0x0002 if i in (1, 4, 6) else 0
        p = GamePad(btn, sx, sy); g_jp.step_game(p); t1_pads.append(p)
    for k in range(6):
        p = GamePad(0x4000 if k == 0 else 0, 0, 0)
        g_jp.step_game(p); t1_pads.append(p)
        if sj.action == 0x00000383:
            break
    # During 37f ACT_PICKING_UP, press C-right as needed so cam_yaw aligns to tcam=1563!
    while sj.action != 0x08000208:
        dcam = ((tcam - sj.lakitu_yaw + 32768) % 65536) - 32768
        btn = 0
        if dcam < -400:
            btn = 0x0002 # C-right rotates cam negative
        elif dcam > 400:
            btn = 0x0001 # C-left rotates cam positive
        p = GamePad(btn, 0, 0)
        g_jp.step_game(p); t1_pads.append(p)

    print(f"JP ACT_HOLD_IDLE at rel={len(t1_pads)} (US=51 -> {len(t1_pads)-51:+d}f): M=({sj.pos[0]:.2f},{sj.pos[2]:.2f}) yaw={sj.yaw} cam={sj.lakitu_yaw} act={sj.action:#x}")
    jp_snap_hold = C.dump_mutable(jp_gen, g_jp)

    # Fast direct walk to (tx, tz) + turn to tyaw in ACT_HOLD_HEAVY_WALKING (max fv ~ 4-10u/f, turn ~ 1024/f)!
    # First walk straight toward (tx, tz) until dpos < 2.0u, then stop & turn to tyaw (-5870)!
    C.restore_mutable(jp_gen, g_jp, jp_snap_hold)
    sj.refresh_base()
    # Check what speed ACT_HOLD_HEAVY_WALKING moves at + do a clean 2-phase walk-then-turn!
    aligned = []
    for stop_d in (1.0, 2.0, 3.0, 4.5, 6.0):
        for mag_w in (64, 96, 127):
            C.restore_mutable(jp_gen, g_jp, jp_snap_hold)
            sj.refresh_base()
            wp = []
            # Phase 1: walk toward (tx, tz)
            for _ in range(30):
                dx, dz = tx - sj.pos[0], tz - sj.pos[2]
                d = math.hypot(dx, dz)
                if d <= stop_d:
                    break
                aim = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
                dcam = ((tcam - sj.lakitu_yaw + 32768) % 65536) - 32768
                c_btn = 0x0002 if dcam < -400 else (0x0001 if dcam > 400 else 0)
                p = GamePad(c_btn, *yaw_to_stick(aim, sj.lakitu_yaw, mag_w))
                g_jp.step_game(p); wp.append(p)
            # Phase 2: turn gently toward tyaw (-5870) until dyaw < 150, then 1f neutral -> ACT_HOLD_HEAVY_IDLE!
            for _ in range(25):
                dy = ang_diff(sj.yaw, tyaw)
                dcam = ((tcam - sj.lakitu_yaw + 32768) % 65536) - 32768
                c_btn = 0x0002 if dcam < -400 else (0x0001 if dcam > 400 else 0)
                if dy < 150:
                    p = GamePad(c_btn, 0, 0)
                    g_jp.step_game(p); wp.append(p)
                    if sj.action == 0x08000208:
                        break
                else:
                    p = GamePad(c_btn, *yaw_to_stick(tyaw, sj.lakitu_yaw, 24))
                    g_jp.step_game(p); wp.append(p)
            kb = get_kbb(sj, pool, kbb_jp)
            if kb and kb[0] == 1:
                dpos = math.hypot(sj.pos[0] - tx, sj.pos[2] - tz)
                dy = ang_diff(sj.yaw, tyaw)
                aligned.append((dpos + dy * 0.02 + len(wp) * 0.2, len(wp), dpos, dy, round(sj.pos[0],2), round(sj.pos[2],2), sj.yaw, sj.lakitu_yaw, sj.action, wp))

    aligned.sort(key=lambda x: x[0])
    print(f"Found {len(aligned)} exact u=22844 alignments! Top 10:")
    for a in aligned[:10]:
        print(f"  sc={a[0]:5.2f} walk_f={a[1]:2d} dpos={a[2]:4.2f} dyaw={a[3]:3d} M=({a[4]},{a[5]}) y={a[6]} cam={a[7]} act={a[8]:#x}")

    best_win = None
    for idx, a in enumerate(aligned[:20]):
        for pd in (None, (0.5, 0.15, 35), (0.8, 0.2, 50)):
            C.restore_mutable(us_gen, g_us, us_snap)
            su.refresh_base()
            C.restore_mutable(jp_gen, g_jp, jp_snap_hold)
            sj.refresh_base()
            jp_seg = list(a[9])
            for p in jp_seg:
                g_jp.step_game(p)
            sess = C.LockstepSession(g_us, 22844, g_jp, us_pads, jp_pads_out=jp_seg, prev_jp_btn=jp_seg[-1].button, jp_gen=jp_gen, pd_gain=pd)
            while sess.u_idx < 23406 and len(jp_seg) < 950:
                sess.step_once()
            if sj.stars == 21 and sj.level == 6 and sj.area == 1:
                tot = len(pre_pads) + len(t1_pads) + len(jp_seg)
                dur = tot - 22807
                vdelta = dur - 1295
                print(f"  *** FULL WIN!! idx={idx} walk_f={a[1]} dpos={a[2]:.2f} dyaw={a[3]} pd={pd} total_jp={tot} dur={dur} visit_delta={vdelta:+d}f (SAVED {24924-tot:+d}f!!) dlgs={sess.dialogs_synced}")
                if best_win is None or tot < best_win[0]:
                    best_win = (tot, vdelta, list(pre_pads) + list(t1_pads) + list(jp_seg))
            elif idx < 4 and pd in (None, (0.5, 0.15, 35)):
                kb = get_kbb(sj, pool, kbb_jp)
                print(f"  idx={idx} pd={pd}: L{sj.level}A{sj.area} stars={sj.stars} pos={[round(x,1) for x in sj.pos]} kbb={kb[:3] if kb else None} dlgs={sess.dialogs_synced}")

    if best_win is not None:
        out_p = os.path.join(OBRRT, "runs/old_star_opt/scout-4/v018_holdwalk_win.m64")
        C.save_m64(out_p, jp_hdr, best_win[2])
        print(f"\n>>> SAVED FULL WIN: {out_p} ({best_win[0]}f, visit_delta={best_win[1]:+d}f, SAVED {24924-best_win[0]:+d}f!!)")

if __name__ == "__main__":
    main()
