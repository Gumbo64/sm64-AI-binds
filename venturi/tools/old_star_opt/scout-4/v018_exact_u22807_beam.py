#!/usr/bin/env python3
"""Fast beam search from jp=23467 (10..14f) to match US u=22807 grab state (1574.85, -5683.98, yaw=-5870, cam=7195),
then replay LockstepSession u=22807..23406 all the way to Castle Lobby L6A1!"""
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

    # Record US reference trajectory u=22793..22807
    g_us = us_gen.create_game()
    for f in range(22793):
        g_us.step_game(us_pads[f])
    su = C.FastState(g_us, C.US)
    us_ref = {}
    for f in range(22793, 22808):
        us_ref[f] = (su.pos[0], su.pos[2], su.fvel, su.yaw, su.lakitu_yaw, su.action, us_pads[f].button)
        if f < 22807:
            g_us.step_game(us_pads[f])
    us_snap = C.dump_mutable(us_gen, g_us)
    tx, tz, _, tyaw, tcam, _, _ = us_ref[22807]
    print(f"US target u=22807: M=({tx:.2f},{tz:.2f}) yaw={tyaw} cam={tcam}")

    # Advance JP to end of prefix (jp=23467)
    g_jp = jp_gen.create_game()
    for p in pre_pads:
        g_jp.step_game(p)
    jp_snap0 = C.dump_mutable(jp_gen, g_jp)
    sj = C.FastState(g_jp, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]

    # Step 0..8: beam search to arrive at u=22801's pre-punch state:
    # u=22801: M=(1670.3, -5769.5) fv=40.0 yaw=-5870 cam=10267 act=0x4000440
    # Then from u=22801..22807 (6 frames), US just holds B with stick=(0,0) -> slides straight into KBB at (1574.85, -5683.98) yaw=-5870!
    ux8, uz8, ufv8, uyaw8, ucam8, _, _ = us_ref[22801]
    print(f"US pre-punch u=22801: M=({ux8:.2f},{uz8:.2f}) fv={ufv8:.1f} yaw={uyaw8} cam={ucam8}")

    # Aim slightly northwest of US's path (shift rx -20, rz -10) so Mario stays BEHIND KBB (x < 1600, avoiding KBB's front grab cone at yaw=24405!),
    # then punches straight into (1574.85, -5683.98) facing yaw=-5870!
    beam = [(0.0, jp_snap0, [])]
    grabs = []

    for step in range(9):
        u_f = 22793 + step
        rx, rz, rfv, ryaw, _, _, ubtn = us_ref[min(u_f + 1, 22801)]
        # Shift target slightly NW until step=6 so Mario clears KBB's +398 yaw front cone!
        c_btn = ubtn & 0x0002
        next_beam = []
        if step == 0:
            yaws = list(range(-24000, -17500, 300))
            mags = [60, 95, 127]
        else:
            yaws = None

        for _, snap, pads in beam:
            C.restore_mutable(jp_gen, g_jp, snap)
            sj.refresh_base()
            cur_yaw = sj.yaw
            cur_cam = sj.lakitu_yaw
            if yaws is not None:
                cand_pads = [GamePad(c_btn, *yaw_to_stick(y, cur_cam, m)) for y in yaws for m in mags]
            else:
                dy_opts = [0, 512, 1024, 1536, 2048, -512]
                cand_pads = []
                for dy in dy_opts:
                    y_aim = ((cur_yaw + dy + 32768) % 65536) - 32768
                    for m in (70, 127):
                        cand_pads.append(GamePad(c_btn, *yaw_to_stick(y_aim, cur_cam, m)))
                for m in (50, 127):
                    cand_pads.append(GamePad(c_btn, *yaw_to_stick(-5870, cur_cam, m)))

            for p in cand_pads:
                C.restore_mutable(jp_gen, g_jp, snap)
                sj.refresh_base()
                g_jp.step_game(p)
                if sj.action not in (0x04000440, 0x0400044a, 0x0c400201):
                    continue
                # Guide toward u=22801's pre-punch spot (slightly NW of KBB)
                dpos = math.hypot(sj.pos[0] - (rx - 15.0), sj.pos[2] - (rz - 10.0))
                dy = ang_diff(sj.yaw, ryaw)
                dfv = abs(sj.fvel - rfv)
                sc = dpos + dy * 0.025 + dfv * 1.5
                next_beam.append((sc, C.dump_mutable(jp_gen, g_jp), pads + [p], (round(sj.pos[0],1), round(sj.pos[2],1), round(sj.fvel,1), sj.yaw)))

        next_beam.sort(key=lambda x: x[0])
        seen = set()
        pruned = []
        for item in next_beam:
            x, z, fv, yw = item[3]
            key = (int(x // 4), int(z // 4), int(yw // 300))
            if key in seen:
                continue
            seen.add(key)
            pruned.append((item[0], item[1], item[2]))
            if len(pruned) >= 45:
                break
        beam = pruned
        if beam:
            C.restore_mutable(jp_gen, g_jp, beam[0][1])
            sj.refresh_base()
            print(f"step={step} best sc={beam[0][0]:.1f} M=({sj.pos[0]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} y={sj.yaw} cam={sj.lakitu_yaw}")
        if step >= 5:
            for _, snap, pads in beam[:45]:
                C.restore_mutable(jp_gen, g_jp, snap)
                sj.refresh_base()
                pp = list(pads)
                ok = False
                for k in range(8):
                    b = 0x4000 | (0x0002 if (len(pp) == 8) else 0)
                    p = GamePad(b, 0, 0)
                    g_jp.step_game(p); pp.append(p)
                    if sj.action == 0x00000383:
                        for _ in range(2):
                            p2 = GamePad(0x4000, 0, 0)
                            g_jp.step_game(p2); pp.append(p2)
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
                    grabs.append((dpos + dy * 0.04, len(pp), dpos, dy, round(sj.pos[0],2), round(sj.pos[2],2), sj.yaw, sj.lakitu_yaw, pp))

    grabs.sort(key=lambda x: x[0])
    print(f"\nFound {len(grabs)} beam grabs! Top 12:")
    for g_it in grabs[:12]:
        print(f"  sc={g_it[0]:5.2f} len={g_it[1]:2d} dpos={g_it[2]:5.2f} dyaw={g_it[3]:4d} M=({g_it[4]:7.2f},{g_it[5]:8.2f}) yaw={g_it[6]:6d} cam={g_it[7]:5d}")

    # Test top 15 grabs with LockstepSession(u=22807..23406)!
    best_win = None
    for idx, g_it in enumerate(grabs[:15]):
        for pd in (None, (0.4, 0.12, 30), (0.7, 0.2, 45), (1.0, 0.25, 60)):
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
                print(f"  *** FULL WIN! grab={idx} pd={pd} total_jp={tot} dur={dur} visit_delta={vdelta:+d}f (SAVED {24924-tot:+d}f!) dialogs={sess.dialogs_synced}")
                if best_win is None or tot < best_win[0]:
                    best_win = (tot, vdelta, list(pre_pads) + list(jp_seg))
            elif idx < 4 and pd in (None, (0.7, 0.2, 45)):
                kb = get_kbb(sj, pool, kbb_jp)
                print(f"  grab={idx} pd={pd}: L{sj.level}A{sj.area} stars={sj.stars} pos={[round(x,1) for x in sj.pos]} kbb={kb[:3] if kb else None} dlgs={sess.dialogs_synced}")

    if best_win is not None:
        out_p = os.path.join(OBRRT, "runs/old_star_opt/scout-4/v018_opt_cand1.m64")
        C.save_m64(out_p, jp_hdr, best_win[2])
        print(f"\n>>> SAVED FULL WIN: {out_p} ({best_win[0]}f, visit_delta={best_win[1]:+d}f, saved={24924-best_win[0]:+d}f!)")

if __name__ == "__main__":
    main()
