#!/usr/bin/env python3
"""Build & verify all 3 clean L6A2 inter-course bridges for SL -> THI -> WDW:
  1) Toad -> SL   (from m2 + v74[:528] [-799.4, 1203.0, 2584.3] -> L10A2 SL painting x=3544, z=-450!)
  2) SL -> THI    (from SL exit [3538, 1766, -400] act=0x1926 -> L13A2 Tiny THI painting x=-4699, z=3200!)
  3) THI -> WDW   (from THI exit [-4693, 2157, 1828] act=0x192d -> L11A2 WDW painting x=-659, z=-250, LOW WATER!)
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
A_BTN, B_BTN, Z_BTN = jc.A_BTN, jc.B_BTN, jc.Z_TRIG

def steer_to(s, tx, tz, btn=0, mag=127.0):
    yaw = math.atan2(tx - s.pos[0], tz - s.pos[2])
    cam_rad = (s.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    sx = int(max(-127, min(127, round(-mag * math.sin(rel)))))
    sy = int(max(-127, min(127, round(mag * math.cos(rel)))))
    return jc.GamePad(btn, sx, sy)

def run_wps(g, s, wps, target_lv, max_f=550, lj_allowed=True):
    pads = []
    wi = 0
    for f in range(max_f):
        if s.level == target_lv:
            return pads, True
        if s.in_save_menu():
            p = jc.GamePad(A_BTN if (f % 2 == 0) else 0, 0, 0)
            g.step_game(p); pads.append(p); continue
        if s.action == 0x1300 or (s.action & 0x1c0) == 0x100:
            g.step_game(PAD_N); pads.append(PAD_N); continue
        tx, tz, rad, mode = wps[wi]
        d = math.hypot(s.pos[0] - tx, s.pos[2] - tz)
        if d < rad and wi < len(wps) - 1:
            wi += 1
            tx, tz, rad, mode = wps[wi]
            d = math.hypot(s.pos[0] - tx, s.pos[2] - tz)
        btn = 0
        if mode == "lj" and lj_allowed:
            if s.action == 0x04000440 and s.fvel > 24.0 and d > 420:
                btn = Z_BTN
            elif s.action == 0x04000445:
                btn = A_BTN
        elif mode == "paint_sl":
            # Exact proven formula from build_sl_dial_tables.py!
            btn = A_BTN if (s.pos[2] < -40.0 and abs(s.pos[0] - 3544.0) < 160.0 and s.pos[1] <= 1410.0) else (A_BTN if (s.pos[2] < -100.0 and s.vel[1] > 0.0) else 0)
        elif mode == "paint_thi":
            # Tiny THI painting at (-4699, 1306, 3060)
            btn = A_BTN if (s.pos[2] > 2860.0 and abs(s.pos[0] + 4699.0) < 160.0 and s.pos[1] <= 1308.0 and (f % 2 == 0)) else (A_BTN if (s.pos[2] > 2900.0 and s.vel[1] > 0.0) else 0)
        elif mode == "paint_wdw":
            # Exact proven formula from build_wdw_dial_tables.py!
            if s.pos[2] < 25.0 and abs(s.pos[0] + 659.0) < 120.0 and s.pos[1] <= 1204.0:
                btn = A_BTN if (f % 2 == 0) else 0
        p = steer_to(s, tx, tz, btn, 127.0)
        g.step_game(p); pads.append(p)
    return pads, (s.level == target_lv)

def main():
    _, m2 = jc.load_m64(str(ROOT / "runs/pass2_compile/milestone2_v000_v073_78star_jp.m64"))
    _, p73 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v073.m64"))
    _, p74 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v074.m64"))
    _, p76 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v076.m64"))
    _, p86 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v086.m64"))
    _, s1_88 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-1/v088_opt.m64"))
    _, us = jc.load_m64(jc.US_M64)

    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    bridges = {}

    # --- BRIDGE 1: Toad -> SL ---
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in m2: g.step_game(p)
    v74 = p74[len(p73):]
    for p in v74[:528]: g.step_game(p)
    i0 = IDX[s.rng]
    wps_toad_sl = [
        (800, 2250, 250, "lj"),
        (1650, 1960, 140, "walk"),
        (2100, 1700, 180, "walk"),
        (2717, 1302, 220, "walk"),
        (3544, 500, 220, "walk"),
        (3544, 100, 150, "walk"),
        (3544, -450, 80, "paint_sl"),
    ]
    pads1, ok1 = run_wps(g, s, wps_toad_sl, 10, max_f=900)
    print(f"Bridge 1 (Toad -> SL): ok={ok1} dur={len(pads1)}f (total w/ Toad={528+len(pads1)}f) lv={s.level}A{s.area} pos={[round(x,1) for x in s.pos]} drng={(IDX[s.rng]-i0)%65114}t")
    if ok1:
        bridges["toad_to_sl"] = {"dur": len(pads1), "drng": (IDX[s.rng]-i0)%65114, "pads": [[p.button, p.stick_x, p.stick_y] for p in pads1]}

    # --- BRIDGE 2: SL exit -> Tiny THI ---
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in p86: g.step_game(p)
    i0 = IDX[s.rng]
    pre2 = list(s1_88[len(p86):len(p86)+285])
    for p in pre2: g.step_game(p)
    wps_sl_thi = [
        (500, 2500, 250, "lj"),
        (-1200, 2500, 250, "lj"),
        (-2100, 2000, 200, "lj"),
        (-2550, 1828, 120, "walk"),
        (-3300, 1828, 180, "walk"),
        (-4400, 1850, 250, "lj"),
        (-4800, 2300, 200, "walk"),
        (-4699, 2750, 120, "walk"),
        (-4699, 3250, 80, "paint_thi"),
    ]
    p2_rest, ok2 = run_wps(g, s, wps_sl_thi, 13, max_f=900)
    pads2 = pre2 + p2_rest
    print(f"Bridge 2 (SL -> Tiny THI): ok={ok2} dur={len(pads2)}f lv={s.level}A{s.area} pos={[round(x,1) for x in s.pos]} drng={(IDX[s.rng]-i0)%65114}t")
    if ok2:
        bridges["sl_to_tiny_thi"] = {"dur": len(pads2), "drng": (IDX[s.rng]-i0)%65114, "pads": [[p.button, p.stick_x, p.stick_y] for p in pads2]}

    # --- BRIDGE 3: THI exit -> WDW painting (LOW WATER!) ---
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in p76: g.step_game(p)
    i0 = IDX[s.rng]
    pre3 = list(us[100626:100626+238])
    for p in pre3: g.step_game(p)
    brake = []
    for _ in range(10):
        if abs(s.fvel) < 40: break
        p = jc.GamePad(Z_BTN, 0, 0); g.step_game(p); brake.append(p)
    wps_thi_wdw = [
        (-1750, 800, 220, "lj"),
        (-1200, 150, 200, "lj"),
        (-659, 100, 100, "walk"),
        (-659, -250, 60, "paint_wdw"),
    ]
    p3_rest, ok3 = run_wps(g, s, wps_thi_wdw, 11, max_f=600)
    pads3 = pre3 + brake + p3_rest
    py = jc.read_f32(s.base, jc.JP["gPaintingMarioYEntry"])
    print(f"Bridge 3 (THI -> WDW): ok={ok3} dur={len(pads3)}f lv={s.level}A{s.area} paintY={py:.1f} pos={[round(x,1) for x in s.pos]} drng={(IDX[s.rng]-i0)%65114}t")
    if ok3:
        bridges["thi_to_wdw"] = {"dur": len(pads3), "drng": (IDX[s.rng]-i0)%65114, "paintY": py, "pads": [[p.button, p.stick_x, p.stick_y] for p in pads3]}

    (OUT / "hub_bridges_2f.json").write_text(json.dumps(bridges))
    print(f"\nSaved {len(bridges)}/3 bridges to {OUT / 'hub_bridges_2f.json'}")

if __name__ == "__main__":
    main()
