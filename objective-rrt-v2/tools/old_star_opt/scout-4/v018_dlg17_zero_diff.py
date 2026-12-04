#!/usr/bin/env python3
"""Trim midair speed by ~47u during u=22662..22671 so JP's +1f DIALOG_017 entry lands at US's EXACT (1972.8, 4293.0, -5868.8),
then run LockstepSession all the way through Throw #1, 1f Throw #2, 1f Throw #3, JP DIALOG_116, Star Grab, and Castle Lobby L6A1!"""
import math
import os
import sys

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

US_ROM = "/workspaces/sm64-combined/sm64-binds/baserom.us.z64"
US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
V017_M64 = os.path.join(OBRRT, "tools/jp_port/chain/v017.m64")

def main():
    us_gen = SM64GameGenerator.from_file(US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(US_M64)
    jp_hdr, v17_pads = C.load_m64(V017_M64)

    g_us = us_gen.create_game()
    for f in range(22111):
        g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game()
    for p in v17_pads:
        g_jp.step_game(p)
    su = C.FastState(g_us, C.US)
    sj = C.FastState(g_jp, C.JP)

    # Lockstep up to u=22660 (midair approach to summit!)
    jp_pre = []
    sess = C.LockstepSession(g_us, 22111, g_jp, us_pads, jp_pads_out=jp_pre, prev_jp_btn=v17_pads[-1].button, jp_gen=jp_gen)
    while sess.u_idx < 22660:
        sess.step_once()
    snap_jp_22660 = C.dump_mutable(jp_gen, g_jp)
    print(f"u=22660 j={len(v17_pads)+len(jp_pre)} JP=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} y={sj.yaw} act={sj.action:#x}")

    g_us2 = us_gen.create_game()
    for f in range(22677):
        g_us2.step_game(us_pads[f])
    snap_us_22677 = C.dump_mutable(us_gen, g_us2)
    su2 = C.FastState(g_us2, C.US)

    # Inspect u=22660..22676 pads
    for f in range(22660, 22677):
        p = us_pads[f]
        g_us.step_game(p)
        if f >= 22665:
            print(f"  US u={f+1}: M=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f}) fv={su.fvel:.1f} y={su.yaw} act={su.action:#x} pad=({p.button:#x},{p.stick_x},{p.stick_y})")

    # Sweep holding back (or varying stick) for k frames in u=22660..22671, plus optional stick tweaks on u=22675..22676!
    # Holding opposite Mario's travel dir decelerates midair fv by ~2-4u/f -> over 10f that's ~40-50u shorter!
    close_dlg = []
    # Opposite stick direction in camera frame around u=22665: try grid of (sx, sy) applied to windows [start..end]
    for start in range(22660, 22671, 2):
        for dur in (2, 4, 6, 8, 10):
            end = min(22672, start + dur)
            for sx, sy in [(0, 0), (127, 0), (127, 127), (0, 127), (-128, 127), (127, -128), (64, 64), (-64, 64), (64, -64), (-64, -64), (0, -128)]:
                C.restore_mutable(jp_gen, g_jp, snap_jp_22660)
                sj.refresh_base()
                seg = []
                dlg_f = None
                for f in range(22660, 22680):
                    if start <= f < end:
                        p = GamePad(us_pads[f].button, sx, sy)
                    else:
                        p = us_pads[f]
                    g_jp.step_game(p); seg.append(p)
                    if sj.action == 0x20001306:
                        dlg_f = f + 1
                        break
                if dlg_f is not None and abs(sj.pos[1] - 4293.0) < 1.0:
                    dpos = math.hypot(sj.pos[0] - 1972.8, sj.pos[2] - (-5868.8))
                    dfv = abs(sj.fvel - 48.0)
                    sc = dpos + dfv * 1.5 + max(0, dlg_f - 22677) * 8.0
                    close_dlg.append((sc, dlg_f, dpos, round(sj.pos[0],1), round(sj.pos[2],1), round(sj.fvel,1), sj.yaw, seg, (start, end, sx, sy)))

    close_dlg.sort(key=lambda x: x[0])
    print(f"\nFound {len(close_dlg)} midair-trimmed DIALOG_017 entries! Top 15:")
    seen = set()
    uniq = []
    for item in close_dlg:
        k = (item[1], int(item[3]), int(item[4]))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(item)
        if len(uniq) <= 15:
            print(f"  sc={item[0]:5.2f} dlg_f={item[1]} dpos={item[2]:5.2f} M=({item[3]},{item[4]}) fv={item[5]} y={item[6]} cfg={item[8]}")

    # Run LockstepSession from u=22677..23406 on the top 25 closest unique entries!
    best_win = None
    for idx, item in enumerate(uniq[:25]):
        for pd in (None, (0.4, 0.12, 30), (0.7, 0.2, 45), (1.0, 0.25, 60)):
            C.restore_mutable(us_gen, g_us2, snap_us_22677)
            su2.refresh_base()
            C.restore_mutable(jp_gen, g_jp, snap_jp_22660)
            sj.refresh_base()
            seg = list(item[7])
            for p in seg:
                g_jp.step_game(p)
            sess = C.LockstepSession(g_us2, 22677, g_jp, us_pads, jp_pads_out=seg, prev_jp_btn=seg[-1].button, jp_gen=jp_gen, pd_gain=pd)
            while sess.u_idx < 23406 and len(seg) < 1000:
                sess.step_once()
            if sj.stars == 21 and sj.level == 6 and sj.area == 1:
                tot = len(v17_pads) + len(jp_pre) + len(seg)
                dur = tot - 22807
                vdelta = dur - 1295
                print(f"  *** FULL WIN!! idx={idx} dpos={item[2]:.2f} pd={pd} total_jp={tot} dur={dur} visit_delta={vdelta:+d}f (SAVED {24924-tot:+d}f!) dlgs={sess.dialogs_synced}")
                if best_win is None or tot < best_win[0]:
                    best_win = (tot, vdelta, list(v17_pads) + list(jp_pre) + list(seg))
            elif idx < 5 and pd in (None, (0.7, 0.2, 45)):
                print(f"  idx={idx} dpos={item[2]:.2f} pd={pd}: L{sj.level}A{sj.area} stars={sj.stars} pos={[round(x,1) for x in sj.pos]} dlgs={sess.dialogs_synced}")

    if best_win is not None:
        out_p = os.path.join(OBRRT, "runs/old_star_opt/scout-4/v018_dlg17_win.m64")
        C.save_m64(out_p, jp_hdr, best_win[2])
        print(f"\n>>> SAVED FULL WIN: {out_p} ({best_win[0]}f, visit_delta={best_win[1]:+d}f, saved={24924-best_win[0]:+d}f!)")

if __name__ == "__main__":
    main()
