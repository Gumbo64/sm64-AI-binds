#!/usr/bin/env python3
"""Inspect US vs JP from u=22870..22905 and align JP Mario at u=22905 to US u=22905 + KBB_offset (-2.38, +33.32)
so US u=22905..23072 (BOTH 1-frame rim-drop Throws #2 & #3!) replay verbatim on JP!"""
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
    for f in range(22870):
        g_us.step_game(us_pads[f])
    su = C.FastState(g_us, C.US)
    us_states = {}
    for f in range(22870, 22955):
        us_states[f] = (su.pos[0], su.pos[1], su.pos[2], su.fvel, su.yaw, su.lakitu_yaw, su.action)
        g_us.step_game(us_pads[f])

    # Advance JP through Throw #1 grab -> throw -> exit ACT_THROWING (rel=77)
    g_jp = jp_gen.create_game()
    for p in pre_pads:
        g_jp.step_game(p)
    sj = C.FastState(g_jp, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]

    t1_pads = []
    sx, sy = yaw_to_stick(-20000, sj.lakitu_yaw)
    p = GamePad(0, sx, sy); g_jp.step_game(p); t1_pads.append(p)
    for i in range(7):
        sx, sy = yaw_to_stick(-4500, sj.lakitu_yaw)
        btn = 0x0002 if i in (1, 4, 6) else 0
        p = GamePad(btn, sx, sy); g_jp.step_game(p); t1_pads.append(p)
    # Wait: US presses 0x0002 at u=22795(t=2), 22798(t=5), 22801(t=8)!
    # That's 3 presses of 0x0002 -> check cam at end of ACT_THROWING!
    for k in range(6):
        b = 0x4000 if k == 0 else 0
        if k == 0:
            b |= 0x0002 # 3rd C-right press at t=8? Wait i in (1,4) + k==0 is 3 presses!
        p = GamePad(b, 0, 0)
        g_jp.step_game(p); t1_pads.append(p)
        if sj.action == 0x00000383:
            break
    while True:
        btn = 0x4000 if sj.action == 0x08000208 else 0
        p = GamePad(btn, 0, 0)
        g_jp.step_game(p); t1_pads.append(p)
        kb = get_kbb(sj, pool, kbb_jp)
        if kb and kb[0] == 4 and sj.action != 0x80000589:
            break

    print(f"JP rel={len(t1_pads)} cam={sj.lakitu_yaw} (US {us_states[22870][5]}) M=({sj.pos[0]:.2f},{sj.pos[2]:.2f}) (US ({us_states[22870][0]:.2f},{us_states[22870][2]:.2f}))")
    snap_70 = C.dump_mutable(jp_gen, g_jp)

    # Check exact JP cam if we only press 0x0002 at i=1, i=4, k=0 (3 presses total, exact match to US!)
    # Actually let's fix t1_pads to get cam==1563 EXACT!
    g_jp2 = jp_gen.create_game()
    for p in pre_pads:
        g_jp2.step_game(p)
    sj2 = C.FastState(g_jp2, C.JP)
    for n_cright in range(0, 6):
        g_jp3 = jp_gen.create_game()
        for p in pre_pads:
            g_jp3.step_game(p)
        sj3 = C.FastState(g_jp3, C.JP)
        tp = []
        sx, sy = yaw_to_stick(-20000, sj3.lakitu_yaw)
        p = GamePad(0, sx, sy); g_jp3.step_game(p); tp.append(p)
        c_left = n_cright
        for i in range(7):
            sx, sy = yaw_to_stick(-4500, sj3.lakitu_yaw)
            btn = 0
            if c_left > 0 and i in (0, 2, 4, 6):
                btn = 0x0002; c_left -= 1
            p = GamePad(btn, sx, sy); g_jp3.step_game(p); tp.append(p)
        for k in range(6):
            p = GamePad(0x4000 if k == 0 else 0, 0, 0)
            g_jp3.step_game(p); tp.append(p)
            if sj3.action == 0x00000383:
                break
        while True:
            btn = 0x4000 if sj3.action == 0x08000208 else 0
            if c_left > 0 and len(tp) % 4 == 0:
                btn |= 0x0002; c_left -= 1
            p = GamePad(btn, 0, 0)
            g_jp3.step_game(p); tp.append(p)
            kb = get_kbb(sj3, pool, kbb_jp)
            if kb and kb[0] == 4 and sj3.action != 0x80000589:
                break
        print(f"  n_cright={n_cright}: cam={sj3.lakitu_yaw} (diff={sj3.lakitu_yaw - 1563:+d}) M=({sj3.pos[0]:.1f},{sj3.pos[2]:.1f})")
        if sj3.lakitu_yaw == 1563:
            t1_pads = tp
            snap_70 = C.dump_mutable(jp_gen, g_jp3)
            break

    # Now beam-search u=22870..22905 (35 frames, only tweaking ground walk u=22870..22877 + air stick u=22878..22904!)
    # Target at u=22905: US u=22905 + KBB_offset (-2.38, +33.32) -> M=(1534.47, 4362.0, -5282.03), fv=14.85, yaw=146, act=0x01000882!
    # Wait: let's check what happens if we just steer JP Mario to US_pos + (-2.38, +33.32) with closed-loop PD on u=22870..22905!
    dx_off = 1318.11975 - 1320.5
    dz_off = -5272.78027 - (-5306.1)
    print(f"\nKBB offset JP-US = ({dx_off:+.2f}, {dz_off:+.2f})")

    def rot_pad(op, dcam):
        if dcam == 0 or (op.stick_x == 0 and op.stick_y == 0):
            return op
        ang = dcam * math.pi / 32768.0
        c, s = math.cos(ang), math.sin(ang)
        # Rotate stick by -dcam so intendedYaw stays identical!
        # intendedYaw = atan2(-sy, sx) + cam -> want atan2(-sy', sx') + cam_jp = atan2(-sy, sx) + cam_us
        # -> angle' = angle - (cam_jp - cam_us) = angle - dcam
        # Since sx = r*sin(a), -sy = r*cos(a):
        # sx' = sx*cos(dcam) - (-sy)*sin(dcam) = sx*c + sy*s
        # -sy' = (-sy)*cos(dcam) + sx*sin(dcam) -> sy' = sy*c - sx*s
        sx = max(-128, min(127, int(round(op.stick_x * c + op.stick_y * s))))
        sy = max(-128, min(127, int(round(op.stick_y * c - op.stick_x * s))))
        return GamePad(op.button, sx, sy)

    # Use n_cright=4 (cam=2075, only +512 from US 1563!) and rotate ALL US sticks by dcam = sj.lakitu_yaw - ucam!
    # Also record full US cam_yaw up to u=23073!
    g_us2 = us_gen.create_game()
    for f in range(22870):
        g_us2.step_game(us_pads[f])
    su2 = C.FastState(g_us2, C.US)
    us_cam = {}
    for f in range(22870, 23075):
        us_cam[f] = su2.lakitu_yaw
        g_us2.step_game(us_pads[f])

    # At u=22939 (t=58), US Mario is at (kx-5.5, kz+14.5) so angle_from_KBB ~ -3800 (within 0x800 of KBB yaw=-5195)!
    # Earlier shx=-14, shz=0 gave u=22939 M=(1317.1, -5231.1) = (kx-1.0, kz+41.7) -> need shx~-18..-26, shz~-22..-34!
    best_wins = []
    C.restore_mutable(jp_gen, g_jp, snap_70)
    sj.refresh_base()
    base_77 = []
    for u in range(22870, 22877):
        k = u - 22870
        p = GamePad(0, *yaw_to_stick(10000 if k < 2 else 146, sj.lakitu_yaw, 64 if k < 2 else 127))
        g_jp.step_game(p); base_77.append(p)
    snap_77 = C.dump_mutable(jp_gen, g_jp)

    star_bhv = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvStar"', txt_jp).group(1).replace("_", ""), 16)
    def get_star():
        for i in range(240):
            b = pool + i * 0x260
            if C.read_i16(sj.base, b + 0x74) and C.read_u32(sj.base, b + 0x20C) == star_bhv:
                return (C.read_f32(sj.base, b + 0xA0), C.read_f32(sj.base, b + 0xA4), C.read_f32(sj.base, b + 0xA8))
        return None

    # At u=22940, US Mario lands at (kx-4.17, kz+6.70) so ang_to_M == KBB.yaw (-5870) -> KBB enters a=2@22940 with 0f turning!
    # On JP, KBB is at (1318.12, -5272.78) with yaw=-5195 -> exact ray at r=8u is (1314.30, -5265.75)!
    # Notice: earlier shx=0, shz=0 landed at u=22940 (1324.72, -5251.92) -> off by (+10.4, +13.8) from (1314.30, -5265.75)!
    # Apply (shx, shz) across ALL u=22877..22939 so Mario hits (1314.30, -5265.75) AT u=22940 WITH FULL PRECISION!
    a2_hits = 0
    for shx in range(-18, -2, 2):
        for shz in range(-28, -4, 3):
            for kp_tj in (0.6, 1.0):
                C.restore_mutable(jp_gen, g_jp, snap_77)
                sj.refresh_base()
                seg = list(base_77)
                for u in range(22877, 22939):
                    op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
                    kp = 1.2 if u < 22905 else kp_tj
                    ux, uy, uz = us_states[u][0], us_states[u][1], us_states[u][2]
                    ex = (ux + dx_off + shx) - sj.pos[0]
                    ez = (uz + dz_off + shz) - sj.pos[2]
                    ang = sj.lakitu_yaw * math.pi / 32768.0
                    dsx = kp * (ex * math.cos(ang) - ez * math.sin(ang))
                    dsy = kp * (-(ez * math.cos(ang) + ex * math.sin(ang)))
                    sx = max(-128, min(127, int(round(op.stick_x + dsx))))
                    sy = max(-128, min(127, int(round(op.stick_y + dsy))))
                    p = GamePad(op.button, sx, sy)
                    g_jp.step_game(p); seg.append(p)
                # Replay US u=22939..23072 with dcam rotation!
                t2 = t3 = False
                u_t2 = u_t3 = -1
                hit_a2_40 = False
                for u in range(22939, 23073):
                    p = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
                    g_jp.step_game(p); seg.append(p)
                    kb = get_kbb(sj, pool, kbb_jp)
                    if u == 22939 and kb and kb[0] == 2:
                        hit_a2_40 = True
                        a2_hits += 1
                    if kb and kb[0] == 4 and u < 22980 and not t2:
                        t2 = True; u_t2 = u
                    if kb and kb[0] == 4 and u >= 23040 and not t3:
                        t3 = True; u_t3 = u
                    if sj.pos[1] < 4280.0:
                        break
                kb = get_kbb(sj, pool, kbb_jp)
                if hit_a2_40 and (t2 or a2_hits <= 10):
                    print(f"  [a=2@22940!] t2={t2}@{u_t2} t3={t3}@{u_t3} sh=({shx},{shz}) kp={kp_tj} end_u={u} M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) KBB={kb[:5] if kb else None}")
                if t2:
                    best_wins.append((t3, u, shx, shz, kp_tj, seg, C.dump_mutable(jp_gen, g_jp)))

    print(f"\na=2@22940 hits={a2_hits}, Throw #2 1f rim-drops={len(best_wins)} ({sum(1 for w in best_wins if w[0])} with BOTH Throw #2 & #3!)")
    if best_wins:
        best_wins.sort(key=lambda x: (x[0], x[1]), reverse=True)
        w = best_wins[0]
        print(f"Best: t3={w[0]} end_u={w[1]} sh=({w[2]},{w[3]}) kp={w[4]}")
        if w[0]:
            # Finish JP DIALOG_116 + Star Grab + Save Menu -> Castle Lobby L6A1!
            C.restore_mutable(jp_gen, g_jp, w[6])
            sj.refresh_base()
            fin = list(w[5])
            prev_btn = fin[-1].button
            for f in range(400):
                if sj.stars == 21 and sj.level == 6 and sj.area == 1:
                    break
                if sj.in_blocking_dialog() or sj.action == 0x20001306:
                    p = C.dialog_mash_pad(sj, prev_btn)
                elif sj.in_save_menu() or sj.action == 0x00001302 or sj.stars == 21:
                    p = C.save_menu_mash_pad(sj, prev_btn)
                else:
                    st_pos = get_star()
                    if st_pos is not None:
                        sx_t, sy_t, sz_t = st_pos
                        dx, dz = sx_t - sj.pos[0], sz_t - sj.pos[2]
                        d2 = math.hypot(dx, dz)
                        ty = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
                        sx, sy = yaw_to_stick(ty, sj.lakitu_yaw, 127 if d2 > 25 else 50)
                        btn = 0
                        if d2 < 25 and sy_t > sj.pos[1] + 25 and sy_t < sj.pos[1] + 150 and sj.pos[1] < 4294.0:
                            btn = 0x8000
                        elif sj.action == 0x03000880 and sj.pos[1] > 4330.0:
                            btn = 0x2000; sx = sy = 0
                        p = GamePad(btn, sx, sy)
                    else:
                        # Steer to (1912, -4554) if not there yet
                        dx, dz = 1915.0 - sj.pos[0], -4552.0 - sj.pos[2]
                        if math.hypot(dx, dz) > 25.0:
                            ty = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
                            p = GamePad(0, *yaw_to_stick(ty, sj.lakitu_yaw, 127))
                        else:
                            p = GamePad(0, 0, 0)
                g_jp.step_game(p); fin.append(p); prev_btn = p.button
            all_jp = list(pre_pads) + list(t1_pads) + fin
            tot = len(all_jp)
            dur = tot - 22807
            vdelta = dur - 1295
            print(f"\n=== FULL V018 VICTORY CHECK ===")
            print(f"L{sj.level}A{sj.area} stars={sj.stars} act={sj.action:#x} pos={[round(x,1) for x in sj.pos]} rng={sj.rng:#06x}")
            print(f"total_jp={tot} dur={dur} (US=1295 -> visit_delta={vdelta:+d}f!! SAVED {24924-tot:+d}f vs old v018.m64!!)")
            if sj.stars == 21 and sj.level == 6 and sj.area == 1:
                out_p = os.path.join(OBRRT, "runs/old_star_opt/scout-4/v018_opt.m64")
                C.save_m64(out_p, jp_hdr, all_jp)
                print(f">>> SAVED VERIFIED CANDIDATE: {out_p}")

if __name__ == "__main__":
    main()
