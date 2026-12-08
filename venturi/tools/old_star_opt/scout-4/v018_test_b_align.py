#!/usr/bin/env python3
"""Test B: Bridge JP post-DIALOG_017 (jp=23467) to match US u=22806 grab state (1574.8, -5684.0, yaw=-5870),
then run LockstepSession from u=22806..23406 (Throw #1 + 1f Throw #2 + 1f Throw #3 + JP DIALOG_116 + Star Grab + Lobby)!"""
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

def main():
    us_gen = SM64GameGenerator.from_file(US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(US_M64)
    jp_hdr, pre_pads = C.load_m64(PREFIX_M64)

    # Advance US to u=22807 (first frame KBB a=1, M=(1574.8, 4293.0, -5684.0), yaw=-5870, cam=7195)
    g_us = us_gen.create_game()
    for f in range(22807):
        g_us.step_game(us_pads[f])
    us_snap = C.dump_mutable(us_gen, g_us)
    su = C.FastState(g_us, C.US)
    print(f"US target u=22807: M=({su.pos[0]:.2f},{su.pos[1]:.1f},{su.pos[2]:.2f}) yaw={su.yaw} cam={su.lakitu_yaw} act={su.action:#x}")

    # Advance JP to end of prefix (jp=23467)
    g_jp = jp_gen.create_game()
    for p in pre_pads:
        g_jp.step_game(p)
    jp_snap0 = C.dump_mutable(jp_gen, g_jp)
    sj = C.FastState(g_jp, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]

    # Remember in US: u=22793..22806 has C-right/C-left (0x0002) presses to rotate camera from 14363 -> 7195!
    # Look at US pads: u=22795, 22798, 22801 had btn & 0x0002 (C-Right)!
    # Let's search a clean grab near (1574.8, -5684.0), yaw ~ -5870, AND match C-right buttons so cam_yaw aligns too!
    candidates = []
    for y1 in range(-22000, -14000, 500):
        for n1 in range(1, 5):
            for y2 in range(-7500, -1500, 500):
                for n2 in range(4, 9):
                    for c_btn in (0, 0x0002):
                        C.restore_mutable(jp_gen, g_jp, jp_snap0)
                        sj.refresh_base()
                        pads = []
                        grabbed = False
                        for i in range(n1):
                            sx, sy = yaw_to_stick(y1, sj.lakitu_yaw, 127)
                            btn = c_btn if i == 2 else 0
                            p = GamePad(btn, sx, sy)
                            g_jp.step_game(p); pads.append(p)
                        for i in range(n2):
                            sx, sy = yaw_to_stick(y2, sj.lakitu_yaw, 127)
                            btn = c_btn if (n1 + i) in (2, 5, 8) else 0
                            p = GamePad(btn, sx, sy)
                            g_jp.step_game(p); pads.append(p)
                        # Punch + grab (press B on k==0, hold 0 after so ACT_MOVE_PUNCHING advances cleanly)
                        for k in range(6):
                            p = GamePad(0x4000 if k == 0 else 0, 0, 0)
                            g_jp.step_game(p); pads.append(p)
                            if sj.action == 0x00000383:
                                # Step 2 frames: 0x383 ast=0 -> ast=1 (KBB a=1)
                                for _ in range(2):
                                    p2 = GamePad(0, 0, 0)
                                    g_jp.step_game(p2); pads.append(p2)
                                    kb = get_kbb(sj, pool, kbb_jp)
                                    if kb and kb[0] == 1:
                                        grabbed = True
                                        break
                                break
                            if sj.action not in (0x04000440, 0x00800457, 0x0c400201):
                                break
                        if grabbed:
                            dpos = math.hypot(sj.pos[0] - su.pos[0], sj.pos[2] - su.pos[2])
                            dyaw = abs(((sj.yaw - su.yaw + 32768) % 65536) - 32768)
                            score = dpos + dyaw * 0.03 + len(pads) * 2.0
                            candidates.append((score, len(pads), dpos, dyaw, round(sj.pos[0],1), round(sj.pos[2],1), sj.yaw, sj.lakitu_yaw, pads))

    candidates.sort(key=lambda x: x[0])
    print(f"Found {len(candidates)} grab candidates! Top 10:")
    for c in candidates[:10]:
        print(f"  score={c[0]:6.1f} len={c[1]:2d} dpos={c[2]:4.1f} dyaw={c[3]:4d} pos=({c[4]},{c[5]}) yaw={c[6]} cam={c[7]}")

    # Test top 20 candidates with LockstepSession(u=22807..23406, pd_gain=(0.6, 0.2, 40)) AND without pd_gain!
    best_win = None
    for idx, c in enumerate(candidates[:20]):
        for pd in (None, (0.5, 0.15, 35), (0.8, 0.2, 50)):
            C.restore_mutable(us_gen, g_us, us_snap)
            su.refresh_base()
            C.restore_mutable(jp_gen, g_jp, jp_snap0)
            sj.refresh_base()
            jp_seg = list(c[8])
            for p in jp_seg:
                g_jp.step_game(p)
            sess = C.LockstepSession(g_us, 22807, g_jp, us_pads, jp_pads_out=jp_seg, prev_jp_btn=jp_seg[-1].button, jp_gen=jp_gen, pd_gain=pd)
            while sess.u_idx < 23406 and len(jp_seg) < 1000:
                sess.step_once()
            if sj.stars == 21 and sj.level == 6 and sj.area == 1:
                tot = len(pre_pads) + len(jp_seg)
                dur = tot - 22807
                vdelta = dur - 1295
                print(f"  *** FULL WIN! cand={idx} pd={pd} total_jp={tot} dur={dur} visit_delta={vdelta:+d}f (saved={24924-tot:+d}f!) dialogs={sess.dialogs_synced}")
                if best_win is None or tot < best_win[0]:
                    best_win = (tot, vdelta, list(pre_pads) + list(jp_seg))
            elif idx < 3 and pd is None:
                kb = get_kbb(sj, pool, kbb_jp)
                print(f"  cand={idx} pd={pd}: end L{sj.level}A{sj.area} stars={sj.stars} pos={[round(x,1) for x in sj.pos]} kbb={kb[:3] if kb else None} dialogs={sess.dialogs_synced}")

    if best_win is not None:
        out_p = os.path.join(OBRRT, "runs/old_star_opt/scout-4/v018_test_b.m64")
        C.save_m64(out_p, jp_hdr, best_win[2])
        print(f"\nSAVED BEST TEST B: {out_p} ({best_win[0]}f, visit_delta={best_win[1]:+d}f)")

if __name__ == "__main__":
    main()
