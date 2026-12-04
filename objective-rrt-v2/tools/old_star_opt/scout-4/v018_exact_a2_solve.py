#!/usr/bin/env python3
"""V018 BoB:S1 EXACT Solver using the cur_obj_rotate_yaw_toward zero-delta rule!
- Throw #1 lands KBB at (1318.12, -5272.78, y=-5195) at rel=88 (-21f vs US!).
- Delay US Triple Jump chain (u=22870..22952) by +1f so:
    * On t=59 (Mario midair at u=22939, y=4328): KBB snaps yaw -5195 -> ang_m_1 (an exact atan2s table value!).
    * On t=60 (Mario lands at u=22940, y=4293): sweep 1 frame stick on u=22939 so ang_m_2 == ang_m_1 (delta == 0!)
      -> cur_obj_rotate_yaw_toward returns TRUE -> KBB ENTERS a=2, t=0 IMMEDIATELY!!
    * On t=61 (u=22941): Mario slides north past KBB!
    * On t=62 (u=22942): KBB PUSHES MARIO TO x=1298.18!!
    * On t=65..70 (u=22945..22952): 1-FRAME WEST-RIM DROP THROW #2!!
- Repeat for Throw #3 (exact same +1f or 0f rule at u=23035..23047 -> 1-FRAME WEST-RIM DROP THROW #3!!).
- Dive to (1912, 4293, -4554) -> mash JP DIALOG_116 (-25f!) -> grounded star grab -> Save Menu -> Castle Lobby L6A1!
"""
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
                C.read_i32(st.base, b + 332),     # oAction
                C.read_i32(st.base, b + 336),     # oSubAction
                C.read_i32(st.base, b + 340),     # oTimer
                C.read_f32(st.base, b + 0xA0),
                C.read_f32(st.base, b + 0xA4),
                C.read_f32(st.base, b + 0xA8),
                C.read_i16(st.base, b + 0xD4),    # yaw
            )
    return None

def yaw_to_stick(target_yaw, cam_yaw, mag=127):
    rel = ((target_yaw - cam_yaw + 32768) % 65536) - 32768
    rad = rel * math.pi / 32768.0
    sx = max(-128, min(127, int(round(mag * math.sin(rad)))))
    sy = max(-128, min(127, int(round(-mag * math.cos(rad)))))
    return sx, sy

def rot_pad(op, dcam):
    if dcam == 0 or (op.stick_x == 0 and op.stick_y == 0):
        return op
    ang = dcam * math.pi / 32768.0
    c, s = math.cos(ang), math.sin(ang)
    sx = max(-128, min(127, int(round(op.stick_x * c + op.stick_y * s))))
    sy = max(-128, min(127, int(round(op.stick_y * c - op.stick_x * s))))
    return GamePad(op.button, sx, sy)

def pd_pad(sj, op, tx, tz, kp):
    ex = tx - sj.pos[0]
    ez = tz - sj.pos[2]
    ang = sj.lakitu_yaw * math.pi / 32768.0
    dsx = kp * (ex * math.cos(ang) - ez * math.sin(ang))
    dsy = kp * (-(ez * math.cos(ang) + ex * math.sin(ang)))
    sx = max(-128, min(127, int(round(op.stick_x + dsx))))
    sy = max(-128, min(127, int(round(op.stick_y + dsy))))
    return GamePad(op.button, sx, sy)

def main():
    us_gen = SM64GameGenerator.from_file(US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(US_M64)
    jp_hdr, pre_pads = C.load_m64(PREFIX_M64)

    g_us = us_gen.create_game()
    for f in range(22870):
        g_us.step_game(us_pads[f])
    su = C.FastState(g_us, C.US)
    us_st, us_cam = {}, {}
    for f in range(22870, 23080):
        us_st[f] = (su.pos[0], su.pos[1], su.pos[2], su.fvel, su.yaw, su.action)
        us_cam[f] = su.lakitu_yaw
        g_us.step_game(us_pads[f])

    g_jp = jp_gen.create_game()
    for p in pre_pads:
        g_jp.step_game(p)
    sj = C.FastState(g_jp, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    star_bhv = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvStar"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]

    # === THROW #1 (rel=12 grab, rel=64 throw, rel=77 free, KBB lands at (1318.12, -5272.78, y=-5195)!) ===
    t1_pads = []
    sx, sy = yaw_to_stick(-20000, sj.lakitu_yaw)
    p = GamePad(0, sx, sy); g_jp.step_game(p); t1_pads.append(p)
    for i in range(7):
        sx, sy = yaw_to_stick(-4500, sj.lakitu_yaw)
        btn = 0x0002 if i in (0, 2, 4, 6) else 0
        p = GamePad(btn, sx, sy); g_jp.step_game(p); t1_pads.append(p)
    for k in range(6):
        p = GamePad(0x4000 if k == 0 else 0, 0, 0)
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

    dx1 = 1318.11975 - 1320.5
    dz1 = -5272.78027 - (-5306.1)

    # Insert +1f neutral wait at rel=77 so US u=22939 maps to JP t=59 (KBB snaps to ang_m_1!)
    # and US u=22940 maps to JP t=60 (KBB sees ang_m_2 == ang_m_1 -> delta==0 -> KBB ENTERS a=2, t=0!!)
    t1_pads.append(GamePad(0, 0, 0))
    g_jp.step_game(GamePad(0, 0, 0))

    # Ground align u=22870..22877 + Jump/DoubleJump u=22877..22905
    t2_pre = []
    for u in range(22870, 22877):
        k = u - 22870
        p = GamePad(0, *yaw_to_stick(10000 if k < 2 else 146, sj.lakitu_yaw, 64 if k < 2 else 127))
        g_jp.step_game(p); t2_pre.append(p)
    for u in range(22877, 22905):
        op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
        p = pd_pad(sj, op, us_st[u][0] + dx1, us_st[u][2] + dz1, 1.2)
        g_jp.step_game(p); t2_pre.append(p)
    print(f"u=22905 (+1f): M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act={sj.action:#x} y={sj.yaw} KBB={get_kbb(sj, pool, kbb_jp)[:3]}")
    snap05 = C.dump_mutable(jp_gen, g_jp)

    # Sweep (shx, shz) on u=22905..22939 so at u=22939 (JP t=59) KBB snaps to ang_m_1,
    # then sweep u=22939's single pad (sx, sy) so at u=22940 (JP t=60) ang_m_2 == ang_m_1 -> KBB=(a=2, t=0)!!
    t2_success = None
    for shx in (-16, -12, -8, -4, 0):
        for shz in (-16, -12, -8, -4):
            C.restore_mutable(jp_gen, g_jp, snap05)
            sj.refresh_base()
            tj_pads = []
            for u in range(22905, 22939):
                op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
                p = pd_pad(sj, op, us_st[u][0] + dx1 + shx, us_st[u][2] + dz1 + shz, 1.2)
                g_jp.step_game(p); tj_pads.append(p)
            kb39 = get_kbb(sj, pool, kbb_jp)
            snap39 = C.dump_mutable(jp_gen, g_jp)
            # Now sweep u=22939 pad (sx, sy) to hit KBB a=2 on u=22940!
            a2_pad = None
            for sx in range(-128, 128, 8):
                for sy in range(-128, 128, 8):
                    C.restore_mutable(jp_gen, g_jp, snap39)
                    sj.refresh_base()
                    p39 = GamePad(0, sx, sy)
                    g_jp.step_game(p39)
                    kb40 = get_kbb(sj, pool, kbb_jp)
                    if kb40 and kb40[0] == 2:
                        a2_pad = p39
                        break
                if a2_pad is not None:
                    break
            if a2_pad is not None:
                # WE HIT a=2@u=22940!! Now step US u=22940..22944 (slide -> pushout to x=1298.1 -> stop!)
                C.restore_mutable(jp_gen, g_jp, snap39)
                sj.refresh_base()
                g_jp.step_game(a2_pad)
                kb40 = get_kbb(sj, pool, kbb_jp)
                print(f"*** HIT KBB a=2@u=22940!! sh=({shx},{shz}) p39=({a2_pad.stick_x},{a2_pad.stick_y}) M40=({sj.pos[0]:.2f},{sj.pos[2]:.2f}) KBB={kb40[:3]+(kb40[6],)}")
                post_pads = [a2_pad]
                for u in range(22940, 22954):
                    p = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
                    g_jp.step_game(p); post_pads.append(p)
                    kb = get_kbb(sj, pool, kbb_jp)
                    if u in (22941, 22942, 22943, 22950, 22951, 22952):
                        print(f"    u={u+1}: M=({sj.pos[0]:7.3f},{sj.pos[1]:6.1f},{sj.pos[2]:8.2f}) fv={sj.fvel:5.1f} y={sj.yaw:6d} act={sj.action:#010x} KBB=(a={kb[0]} t={kb[2]} ({kb[3]:.1f},{kb[5]:.1f}) y={kb[6]})")
                    if kb and kb[0] == 4 and t2_success is None:
                        t2_success = (t2_pre + tj_pads + post_pads, C.dump_mutable(jp_gen, g_jp), u)
                        print(f"  >>> *** 1-FRAME RIM-DROP THROW #2 AT u={u+1}!! ***")
                        break
            if t2_success is not None:
                break
        if t2_success is not None:
            break

if __name__ == "__main__":
    main()
