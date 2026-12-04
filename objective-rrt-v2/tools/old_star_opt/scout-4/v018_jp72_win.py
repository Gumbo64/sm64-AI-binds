#!/usr/bin/env python3
"""V018 BoB:S1 JP 1-Frame West-Rim Drop Solver with EXACT JP 72f KBB recoil (a=6 t=0..71 -> a=2 t=0)!
Wait +13f before Throw #2 Triple Jump (u=22870..22952) and +13f before Throw #3 Backflip (u=23004..23047)
so BOTH US 1-frame rim-drops land on EXACTLY a=2 t=0 on JP!"""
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

    # Record US states u=22870..23074
    g_us = us_gen.create_game()
    for f in range(22870):
        g_us.step_game(us_pads[f])
    su = C.FastState(g_us, C.US)
    us_st, us_cam = {}, {}
    for f in range(22870, 23075):
        us_st[f] = (su.pos[0], su.pos[1], su.pos[2], su.fvel, su.yaw, su.action)
        us_cam[f] = su.lakitu_yaw
        g_us.step_game(us_pads[f])

    # Advance JP through Throw #1 grab -> throw -> exit ACT_THROWING (rel=77, cam=2075)
    g_jp = jp_gen.create_game()
    for p in pre_pads:
        g_jp.step_game(p)
    sj = C.FastState(g_jp, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    star_bhv = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvStar"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]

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

    snap_70 = C.dump_mutable(jp_gen, g_jp)
    dx1 = 1318.11975 - 1320.5
    dz1 = -5272.78027 - (-5306.1)
    print(f"JP post-Throw#1 rel={len(t1_pads)}, KBB offset=({dx1:+.2f},{dz1:+.2f})")

    # === STAGE 2: Wait +13f (while walking onto US u=22870 + (dx1, dz1) = (1572.5, -5650.7) AND jumping over shockwave at rel+11!),
    #     then replay US u=22870..22952 (Triple Jump -> lands at EXACTLY JP a=2 t=0 -> pushout -> 1-frame rim-drop Throw #2!!)! ===
    # Wait: KBB lands at dt=11 after snap_70! If we wait 13f before u=22870, Mario is on the ground at dt=11 (shockwave!)
    # UNLESS we jump at dt=8 (dodges dt=11 shockwave!) OR wait the +13f AFTER jumping over the shockwave (e.g. between Jump #1 u=22888 and Double Jump u=22889 -> wait no, Double Jump chains!).
    # BETTER: Jump at dt=5 (over dt=11 shockwave!) while steering to (1572.5, -5650.7) -> lands at dt=13 (t=2!) -> replay US u=22870..22952!
    # Wait: dt=13 means Mario is +13f shifted relative to US u=22870 -> US u=22940 (t=59) maps to JP t = 59 + 13 = 72 (a=2 t=0)!!
    t2_wins = []
    for wait_total in (11, 12, 13, 14):
        for shx in (-10.0, -6.0, -3.0, 0.0, 3.0):
            for shz in (-10.0, -5.0, 0.0, 5.0):
                C.restore_mutable(jp_gen, g_jp, snap_70)
                sj.refresh_base()
                seg = []
                # Spend `wait_total` frames jumping over dt=11 shockwave and arriving near US u=22870 + (dx1, dz1) = (1572.5, -5650.7)!
                tx0 = us_st[22870][0] + dx1
                tz0 = us_st[22870][2] + dz1
                for dt in range(wait_total):
                    # Jump on dt=4..5? Wait: a single jump lasts 19f (dt=4 -> dt=23 > 13)!
                    # A JUMP-KICK or DIVE-ROLLOUT or just jumping on dt=8 (when wait_total=13) lands at dt=27?
                    # No! In US u=22870..22877 (7f walk) -> u=22878 (Jump #1, 10f!) -> u=22888 (land, t=7).
                    # On JP, KBB lands at dt=11! So if Mario starts u=22870 at dt=0 (0 wait) -> jumps over shockwave at u=22878 (dt=8, IN THE AIR AT dt=11!!),
                    # lands at u=22888 (dt=18, t=7), THEN WAITS `wait_total` FRAMES AT u=22888 (t=7..20!) -> THEN DOES JUMP->DOUBLE->TRIPLE?
                    # No, even simpler: wait `wait_total` frames BEFORE u=22878? No, shockwave is at dt=11!
                    # Let's jump at dt=8 (dodging dt=11!), land at dt=22 (t=11), wait `wait_total - 11`? No, single jump from idle (fv=0) is 17f (dt=6 -> dt=23)!
                    # Check: if Mario does a 10f JUMP-KICK (`A+B`, 0xC000, JUST LIKE US u=22878!!) at dt=5 -> lands at dt=15 (t=4)!
                    # YES!! Look at US u=22878..22888: `0x18008ac` (`ACT_JUMP_KICK`) IS ONLY **10 FRAMES** LONG!!
                    if dt == 5:
                        dx, dz = tx0 - sj.pos[0], tz0 - sj.pos[2]
                        ty = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
                        p = GamePad(0xC000, *yaw_to_stick(ty, sj.lakitu_yaw, 90))
                    elif dt < 5:
                        dx, dz = tx0 - sj.pos[0], tz0 - sj.pos[2]
                        ty = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
                        p = GamePad(0, *yaw_to_stick(ty, sj.lakitu_yaw, 64))
                    else:
                        p = GamePad(0, 0, 0)
                    g_jp.step_game(p); seg.append(p)
                # Now replay US u=22870..22939 with PD tracking US + (dx1+shx, dz1+shz)!
                # On u=22870..22876, steer cleanly to US u=22877 + (dx1+shx, dz1+shz) facing yaw=146!
                for u in range(22870, 22939):
                    op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
                    kp = 1.4 if u < 22905 else 0.8
                    p = pd_pad(sj, op, us_st[u][0] + dx1 + shx, us_st[u][2] + dz1 + shz, kp)
                    g_jp.step_game(p); seg.append(p)
                # Now replay US u=22939..22954 verbatim (with dcam rotation)!
                t2_f = None
                for u in range(22939, 22955):
                    p = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
                    g_jp.step_game(p); seg.append(p)
                    kb = get_kbb(sj, pool, kbb_jp)
                    if kb and kb[0] == 4 and t2_f is None:
                        t2_f = (u, len(seg))
                kb = get_kbb(sj, pool, kbb_jp)
                if t2_f is not None:
                    print(f"  *** THROW #2 1f RIM-DROP!! wait={wait_total} sh=({shx},{shz}) t2@{t2_f} M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) KBB={kb}")
                    t2_wins.append((len(seg), wait_total, shx, shz, seg, C.dump_mutable(jp_gen, g_jp)))

    print(f"Total Throw #2 1f rim-drop wins: {len(t2_wins)}")
    if not t2_wins:
        # Print one trace around u=22938..22954 for wait=13, sh=(0,0) to see exact KBB a/t!
        C.restore_mutable(jp_gen, g_jp, snap_70); sj.refresh_base()
        tx0, tz0 = us_st[22870][0] + dx1, us_st[22870][2] + dz1
        for dt in range(13):
            if dt == 5:
                ty = int(round(math.atan2(tx0-sj.pos[0], tz0-sj.pos[2])*32768/math.pi))
                p = GamePad(0xC000, *yaw_to_stick(ty, sj.lakitu_yaw, 90))
            elif dt < 5:
                ty = int(round(math.atan2(tx0-sj.pos[0], tz0-sj.pos[2])*32768/math.pi))
                p = GamePad(0, *yaw_to_stick(ty, sj.lakitu_yaw, 64))
            else: p = GamePad(0,0,0)
            g_jp.step_game(p)
        print(f"DEBUG post-wait13: M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act={sj.action:#x} KBB={get_kbb(sj, pool, kbb_jp)}")
        for u in range(22870, 22955):
            op = rot_pad(us_pads[u], ((sj.lakitu_yaw - us_cam[u] + 32768) % 65536) - 32768)
            if u < 22939:
                p = pd_pad(sj, op, us_st[u][0] + dx1, us_st[u][2] + dz1, 1.4 if u < 22905 else 0.8)
            else: p = op
            g_jp.step_game(p)
            if u >= 22937 or u in (22888, 22904, 22905):
                print(f"  u={u+1} M=({sj.pos[0]:7.2f},{sj.pos[1]:6.1f},{sj.pos[2]:8.2f}) fv={sj.fvel:5.1f} y={sj.yaw:6d} act={sj.action:#010x} KBB={get_kbb(sj, pool, kbb_jp)}")

if __name__ == "__main__":
    main()
