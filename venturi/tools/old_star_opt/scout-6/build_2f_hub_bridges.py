#!/usr/bin/env python3
"""Build & verify the 3 clean L6A2 inter-course bridges for SL -> THI -> WDW:
  1) Toad -> SL  (from m2 + v74[:528] [-799.4, 1203.0, 2584.3] -> L10A2 SL painting!)
  2) SL -> THI   (from SL exit [3538, 1766, -400] -> L13A2 Tiny THI painting!)
  3) THI -> WDW  (from THI exit [-4693, 2157, 1828] -> L11A2 WDW painting at low water y=1203!)
Also test clean SL snow-wait (at V083/V084/V085/V086) so we can hit +0..+5000t cleanly!
"""
import sys, json, math
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
OUT = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc

def rstep(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x; s1 = (s0 >> 1) ^ 0xFF80
    return ((0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)) & 0xFFFF

IDX = {}; _x = 0
for _i in range(65114): IDX[_x] = _i; _x = rstep(_x)

PAD_N = jc.GamePad(0, 0, 0)
A_BTN, B_BTN, Z_BTN = 0x8000, 0x4000, 0x2000

def steer_to(s, tx, tz, btn=0, mag=127.0):
    yaw = math.atan2(tx - s.pos[0], tz - s.pos[2])
    cam_rad = (s.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    sx = int(max(-127, min(127, round(-mag * math.sin(rel)))))
    sy = int(max(-127, min(127, round(mag * math.cos(rel)))))
    return jc.GamePad(btn, sx, sy)

def walk_waypoints(g, s, wps, target_lv, max_f=500, jump_at_end=True, jump_z=None, jump_x=None):
    """Steer through waypoints in L6A2 until entering target_lv (act=0x1300 -> target_lv)."""
    pads = []
    wp_i = 0
    prev_a = False
    for f in range(max_f):
        if s.level == target_lv:
            return pads, True
        if s.action == 0x1300 or (s.action & 0x1c0) == 0x100:
            # Cutscene / door / painting warp -> neutral!
            g.step_game(PAD_N); pads.append(PAD_N); prev_a = False
            continue
        tx, tz, rad = wps[wp_i]
        d = math.hypot(s.pos[0] - tx, s.pos[2] - tz)
        if d < rad and wp_i < len(wps) - 1:
            wp_i += 1
            tx, tz, rad = wps[wp_i]
        btn = 0
        # Long-jump or dive-roll on long flat stretches? Keep it super clean & reliable first, then add LJ!
        if wp_i == len(wps) - 1 and jump_at_end:
            cond = (d < 450)
            if jump_z is not None: cond = cond and (s.pos[2] < jump_z)
            if jump_x is not None: cond = cond and (s.pos[0] > jump_x if tx > s.pos[0] else s.pos[0] < jump_x)
            if cond:
                if s.pos[1] <= 1205.0 or (s.action in (0x04000440, 0x0c400201)):
                    btn = A_BTN if not prev_a else 0
                else:
                    btn = A_BTN
        p = steer_to(s, tx, tz, btn, 127.0)
        prev_a = bool(btn & A_BTN)
        g.step_game(p); pads.append(p)
    return pads, (s.level == target_lv)

def main():
    _, m2 = jc.load_m64(str(ROOT / "runs/pass2_compile/milestone2_v000_v073_78star_jp.m64"))
    _, p73 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v073.m64"))
    _, p74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))
    _, p76 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v076.m64"))
    _, p80 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v080.m64"))
    _, p81 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v081.m64"))
    _, p82 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v082.m64"))
    _, p86 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v086.m64"))
    _, p87 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v087.m64"))
    _, us = jc.load_m64(jc.US_M64)

    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); s = jc.FastState(g, jc.JP)

    # First inspect exact door/painting coordinates from existing US/chain hubs!
    # 1) US THI->SL hub (us[100626:100626+350]) -> gives exact SL Mirror Room door & SL painting coords!
    gu = jc.SM64GameGenerator.from_file(jc.US_ROM).create_game(); su = jc.FastState(gu, jc.US)
    for p in us[:100626]: gu.step_game(p)
    print("=== US THI->SL hub path (100626..) ===")
    for k in range(360):
        gu.step_game(us[100626+k])
        if k in (148, 180, 210, 230, 250, 265, 280, 300, 320, 340, 345) or su.level == 10:
            print(f"  k={k:3d} lv={su.level}A{su.area} act={su.action:#x} pos={[round(x,1) for x in su.pos]}")
            if su.level == 10: break

    # 2) US SL->WDW hub (us[105828:105828+260]) -> gives exact WDW painting & Mirror Room door coords!
    for p in us[100626+k+1:105828]: gu.step_game(p)
    print("\n=== US SL->WDW hub path (105828..) ===")
    for k in range(280):
        gu.step_game(us[105828+k])
        if k in (0, 140, 160, 180, 200, 220, 240, 250) or su.level == 11:
            print(f"  k={k:3d} lv={su.level}A{su.area} act={su.action:#x} pos={[round(x,1) for x in su.pos]}")
            if su.level == 11: break

    # 3) Check V076 Tiny THI entry coords from p76[130811:130977]!
    for p in p76[:130811]: g.step_game(p)
    print("\n=== chain/v076 Tiny THI entry path ===")
    for k in range(180):
        g.step_game(p76[130811+k])
        if k in (0, 30, 60, 90, 120, 140, 160) or s.level == 13:
            print(f"  k={k:3d} lv={s.level}A{s.area} act={s.action:#x} pos={[round(x,1) for x in s.pos]}")
            if s.level == 13: break

    # 4) Check V083/V084/V085/V086/V082 in SL: can we wait BEFORE grabbing the star (or right at Act Select? No, snow!)
    # Let's check V085 (p85[len(p84):]) and V086 (p86[len(p85):]) — where is Mario standing on flat ground right next to star?
    g2 = gen.create_game(); s2 = jc.FastState(g2, jc.JP)
    _, p85 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v085.m64"))
    for p in p85: g2.step_game(p)
    v86 = p86[len(p85):]
    print("\n=== V086 (SL:S4) trajectory near star ===")
    for k, p in enumerate(v86):
        ps = s2.course_stars[9]
        g2.step_game(p)
        if k in (330, 400, 500, 580, 620, 640, 650, 660) or s2.course_stars[9] != ps:
            print(f"  k={k:3d} lv={s2.level}A{s2.area} act={s2.action:#x} pos={[round(x,1) for x in s2.pos]} sl={s2.course_stars[9]:#04x} rng={s2.rng:#06x} IDX={IDX[s2.rng]}")
            if s2.course_stars[9] != ps: break

if __name__ == "__main__":
    main()
