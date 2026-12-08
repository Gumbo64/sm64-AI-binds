#!/usr/bin/env python3
"""Tighten all 3 L6A2 inter-course bridges (Toad->SL, SL->TinyTHI, THI->WDW) with continuous Long Jumps!"""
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

def run_wps(g, s, wps, target_lv, max_f=900):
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
        if mode == "lj":
            # Aggressive chained Long Jumps!
            if s.action in (0x04000440, 0x04000471) and s.fvel > 18.0 and d > 280:
                btn = Z_BTN
            elif s.action == 0x04000445:
                btn = A_BTN
        elif mode == "paint_sl":
            btn = A_BTN if (s.pos[2] < -40.0 and abs(s.pos[0] - 3544.0) < 160.0 and s.pos[1] <= 1410.0) else (A_BTN if (s.pos[2] < -100.0 and s.vel[1] > 0.0) else 0)
        elif mode == "paint_thi":
            btn = A_BTN if (s.pos[2] > 2860.0 and abs(s.pos[0] + 4699.0) < 160.0 and s.pos[1] <= 1308.0 and (f % 2 == 0)) else (A_BTN if (s.pos[2] > 2900.0 and s.vel[1] > 0.0) else 0)
        elif mode == "paint_wdw":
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
    bridges = json.loads((OUT / "hub_bridges_2f.json").read_text())

    # 1. Tighten Bridge 1 (Toad -> SL, currently 501f)
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in m2: g.step_game(p)
    v74 = p74[len(p73):]
    for p in v74[:528]: g.step_game(p)
    i0 = IDX[s.rng]
    wps1 = [
        (1650, 1960, 160, "lj"),
        (2100, 1700, 200, "walk"),
        (2717, 1302, 260, "lj"),
        (3544, 200, 220, "lj"),
        (3544, -450, 80, "paint_sl"),
    ]
    p1, ok1 = run_wps(g, s, wps1, 10, max_f=520)
    print(f"Bridge 1 tight: ok={ok1} dur={len(p1)}f (was {bridges['toad_to_sl']['dur']}f) drng={(IDX[s.rng]-i0)%65114}t")
    if ok1 and len(p1) < bridges["toad_to_sl"]["dur"]:
        bridges["toad_to_sl"] = {"dur": len(p1), "drng": (IDX[s.rng]-i0)%65114, "pads": [[p.button, p.stick_x, p.stick_y] for p in p1]}

    # 2. Tighten Bridge 2 (SL -> Tiny THI, currently 982f!)
    # Notice s1_88 exited Mirror door at k=285 ([1370, 1203, 1828]); chain LJs across 2F and inside THI hallway!
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in p86: g.step_game(p)
    i0 = IDX[s.rng]
    pre2 = list(s1_88[len(p86):len(p86)+285])
    for p in pre2: g.step_game(p)
    sn2 = jc.dump_mutable(gen, g)
    wps2 = [
        (500, 2480, 300, "lj"),
        (-1300, 2480, 300, "lj"),
        (-2550, 1828, 160, "lj"),
        (-3300, 1828, 220, "walk"),
        (-4699, 2500, 260, "lj"),
        (-4699, 3250, 80, "paint_thi"),
    ]
    p2r, ok2 = run_wps(g, s, wps2, 13, max_f=650)
    print(f"Bridge 2 tight: ok={ok2} dur={len(pre2)+len(p2r)}f (was {bridges['sl_to_tiny_thi']['dur']}f) drng={(IDX[s.rng]-i0)%65114}t")
    if ok2 and (len(pre2)+len(p2r)) < bridges["sl_to_tiny_thi"]["dur"]:
        p2 = pre2 + p2r
        bridges["sl_to_tiny_thi"] = {"dur": len(p2), "drng": (IDX[s.rng]-i0)%65114, "pads": [[p.button, p.stick_x, p.stick_y] for p in p2]}

    # 3. Tighten Bridge 3 (THI -> WDW, currently 660f!)
    # Use US THI->SL BLJ to k=237 ([-2503, 1877]) or k=238 -> immediate LJ to (-1400, 400) -> (-659, -250)!
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in p76: g.step_game(p)
    i0 = IDX[s.rng]; sn3 = jc.dump_mutable(gen, g)
    for kc in (237, 238, 239):
        jc.restore_mutable(gen, g, sn3)
        pre3 = list(us[100626:100626+kc])
        for p in pre3: g.step_game(p)
        brake = []
        for _ in range(10):
            if abs(s.fvel) < 40: break
            p = jc.GamePad(Z_BTN, 0, 0); g.step_game(p); brake.append(p)
        wps3 = [
            (-1600, 700, 280, "lj"),
            (-659, 120, 140, "lj"),
            (-659, -250, 60, "paint_wdw"),
        ]
        p3r, ok3 = run_wps(g, s, wps3, 11, max_f=380)
        tot3 = len(pre3) + len(brake) + len(p3r)
        py = jc.read_f32(s.base, jc.JP["gPaintingMarioYEntry"])
        print(f"Bridge 3 tight kc={kc}: ok={ok3} dur={tot3}f (was {bridges['thi_to_wdw']['dur']}f) paintY={py:.1f} drng={(IDX[s.rng]-i0)%65114}t")
        if ok3 and py < 1400.0 and tot3 < bridges["thi_to_wdw"]["dur"]:
            p3 = pre3 + brake + p3r
            bridges["thi_to_wdw"] = {"dur": len(p3), "drng": (IDX[s.rng]-i0)%65114, "paintY": py, "pads": [[p.button, p.stick_x, p.stick_y] for p in p3]}

    (OUT / "hub_bridges_2f.json").write_text(json.dumps(bridges))
    print("\nFinal bridges:", {k: (v["dur"], v["drng"]) for k, v in bridges.items()})

if __name__ == "__main__":
    main()
