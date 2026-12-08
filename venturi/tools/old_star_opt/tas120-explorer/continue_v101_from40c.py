#!/usr/bin/env python3
"""Continue from _v101_tight_39c_box3600.m64 (40c @ visit=1488f!!):
  5a) South-wall wallkick escape (+31f -> visit=1519f)
  5b) Direct air-drop GP onto BLUE SWITCH (-1203,-19,-170) (~120f -> visit~1640f)
  6)  All 7 Blue Coins (+35c -> 75c! @ visit~1850f)
  7)  Direct air-drop -> East RC#1 (1780,-3300,1000) -> RC#2..RC#7 -> BOX -4920 (99c, 1 RC left!)
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")
SRC_40C = os.path.join(OUT_DIR, "_v101_tight_39c_box3600.m64")

sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/tas120-explorer"))
from build_v101_sub2200 import steer, bs_oact, active_blue_coins, active_reds, beam_box, beam_point


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, pads = jc.load_m64(SRC_40C)
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in pads: g.step_game(p)
    sn = jc.dump_mutable(jp_gen, g)
    print(f"Start 40c @ len={len(pads)} (visit={len(pads)-145950}f): c={s.coins} pos={tuple(round(v,1) for v in s.pos)}", flush=True)

    # 5a) South-wall wallkick escape from Box 3600 alcove!
    escaped = None
    for wf in range(2, 24, 2):
        jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
        dp = []
        for _ in range(18):
            if (s.action & 0x800) == 0: break
            p = steer(s, -390.0, 1850.0, 0, 100); g.step_game(p); dp.append(p)
        wk = False
        for k in range(55):
            if s.action == 0x8A7: wk = True; p = steer(s, -1203.0, -170.0, 0x8000, 127)
            elif wk: p = steer(s, -1203.0, -170.0, 0x8000 if s.vel[1] > 0 else 0, 127)
            elif k < wf: p = steer(s, -390.0, 2050.0, 0, 127)
            else: p = steer(s, -390.0, 2050.0, 0x8000 if k in (wf, wf+1, wf+2, wf+3, wf+4) else 0, 127)
            g.step_game(p); dp.append(p)
            if s.pos[2] < 1600.0:
                escaped = (dp, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                break
        if escaped: break
    assert escaped is not None, "Escape failed!"
    pads += escaped[0]; sn = escaped[1]
    print(f"5a) Escaped alcove: (+{len(escaped[0]):3d}f, visit={len(pads)-145950:4d}f) pos={escaped[2]}", flush=True)

    # 5b) Direct air-drop + GP onto BLUE SWITCH (-1203, -19, -170)
    # Allow both mid-air GP onto switch AND landing on platform -> jump+GP onto switch!
    beam = [(9999.0, sn, [], tuple(round(v, 1) for v in s.pos))]
    pressed = None
    for step in range(44):
        nxt = {}
        for _, sn_b, ps_b, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            ang_bs = math.atan2(-1203.0 - s.pos[0], -170.0 - s.pos[2])
            d_bs0 = math.hypot(s.pos[0] + 1203.0, s.pos[2] + 170.0)
            rads = [ang_bs, ang_bs + 0.35, ang_bs - 0.35, ang_bs + 0.85, ang_bs - 0.85]
            if d_bs0 < 300.0:
                rads.append(ang_bs + math.pi)
            for rad in rads:
                acts = [(0, 127), (0, 55), (0x8000, 127), (0x4000, 127)]
                if d_bs0 < 500.0 and s.pos[1] < 1400.0:
                    acts.append((0x2000, 0))
                    acts.append((0x8200, 127))  # jump then GP!
                for btn0, mag in acts:
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []; ok = True
                    for j in range(6):
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0x8200:
                            if j < 3: p = steer(s, -1203.0, -170.0, 0x8000, 100)
                            else: p = GamePad(0x2000 if j == 3 else 0, 0, 0)
                        elif btn0 == 0x2000:
                            p = GamePad(0x2000 if j < 2 else 0, 0, 0)
                        else:
                            b = btn0 if j < 3 else 0
                            p = steer(s, ax, az, b, mag)
                        g.step_game(p); chunk.append(p)
                        if s.pos[1] < -260 or s.level != 14 or s.action in (0x20338, 0x20339):
                            ok = False; break
                        if bs_oact(s) >= 1 and math.hypot(s.pos[0] + 1203.0, s.pos[2] + 170.0) < 150.0:
                            pressed = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                            break
                    if pressed: break
                    if not ok: continue
                    d_bs = math.hypot(s.pos[0] + 1203.0, s.pos[2] + 170.0)
                    sc = d_bs * (0.45 if s.pos[1] > 500.0 else 1.0) + max(0.0, s.pos[1] - 40.0) * 1.4 - (250.0 if (s.action == 0x8008A9 and d_bs < 160.0 and s.pos[1] < 600.0) else 0.0)
                    key = (int(s.pos[0] // 140), int(s.pos[1] // 180), int(s.pos[2] // 140), int(s.action == 0x8008A9))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, tuple(round(v, 1) for v in s.pos))
                if pressed: break
            if pressed: break
        if pressed: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:48]
        if (step + 1) % 10 == 0 and beam:
            print(f"   bs step={step+1}: best_d={beam[0][0]:.0f} pos={beam[0][3]}", flush=True)
    assert pressed is not None, "Blue switch miss!"
    pads += pressed[1]; sn = pressed[2]
    print(f"5b) POUNDED BLUE SWITCH: c={pressed[0]:2d} (+{len(pressed[1]):3d}f, visit={len(pads)-145950:4d}f!!) pos={pressed[3]}", flush=True)

    # 6) All 7 Blue Coins (+35c -> 75c!)
    goal_c = pressed[0] + 35
    beam = [(0.0, sn, [], pressed[0], pressed[3])]
    done_bs = None
    for step in range(36):
        nxt = {}
        for _, sn_b, ps_b, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            bcs = active_blue_coins(s)
            bcs.sort(key=lambda c: math.hypot(c[0] - s.pos[0], c[1] - s.pos[2]))
            angs = [math.atan2(bx - s.pos[0], bz - s.pos[2]) for bx, bz in bcs[:2]]
            if s.pos[2] > -1300:
                angs.append(math.atan2(0.0 - s.pos[0], -1400.0 - s.pos[2]))
                angs.append(math.atan2(-560.0 - s.pos[0], -890.0 - s.pos[2]))
            for deg in range(0, 360, 72): angs.append(math.radians(deg))
            for rad in angs:
                for btn0 in (0, 0x8000, 0xA000, 0x4000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []; ok = True
                    for j in range(8):
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        else: b = btn0 if j < 2 else 0
                        p = steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.pos[1] < -200 or s.level != 14: ok = False; break
                        if s.coins >= goal_c:
                            done_bs = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                            break
                    if done_bs: break
                    if not ok: continue
                    rem = active_blue_coins(s)
                    md = min((math.hypot(c[0] - s.pos[0], c[1] - s.pos[2]) for c in rem), default=0.0)
                    sc = -s.coins * 600.0 + md
                    key = (s.coins, int(s.pos[0] // 160), int(s.pos[2] // 160))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                if done_bs: break
            if done_bs: break
        if done_bs: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:40]
    assert done_bs is not None, f"7 Blue Coins failed! best={beam[0][3] if beam else None}"
    pads += done_bs[1]; sn = done_bs[2]
    print(f"6) ALL 7 BLUE COINS: c={done_bs[0]:2d} (+{len(done_bs[1]):3d}f, visit={len(pads)-145950:4d}f!!) pos={done_bs[3]}", flush=True)
    jc.save_m64(os.path.join(OUT_DIR, "_v101_tight_75c_post_bs.m64"), hdr_jp, pads)

    # 7) Direct air-drop onto East RC#1 (1780, -3300, 1000)
    r_rc1 = beam_point(jp_gen, g, s, sn, 1780.0, -3300.0, 1000.0, min_y=-3800.0, steps=28, clen=6, width=40, want_coin_gain=2)
    assert r_rc1 is not None, "RC#1 miss!"
    pads += r_rc1[1]; sn = r_rc1[2]
    print(f"7) RC#1 (1780,-3300,1000): c={r_rc1[0]:2d} (+{len(r_rc1[1]):3d}f, visit={len(pads)-145950:4d}f!) pos={r_rc1[3]}", flush=True)

    # 8) STRICT ORDERED RC#2..RC#7 -> BOX -4920 (+10c -> 99c, 1 RC left!)
    rc_targets = [
        ("RC#2 (1388,-3300,1428)", 1388.0, -3300.0, 1428.0, -3850.0),
        ("RC#3 (800,-3000,1900)",   800.0, -3000.0, 1900.0, -3850.0),
        ("RC#4 (800,-3700,1900)",   800.0, -3700.0, 1900.0, -4200.0),
        ("RC#5 (200,-3000,2000)",   200.0, -3000.0, 2000.0, -4200.0),
        ("RC#6 (200,-3700,2000)",   200.0, -3700.0, 2000.0, -4300.0),
        ("RC#7 (200,-4400,2000)",   200.0, -4400.0, 2000.0, -5250.0),
    ]
    for nm, rx, ry, rz, my in rc_targets:
        jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
        reds = active_reds(s)
        if not any(abs(r[0] - rx) < 60 and abs(r[1] - ry) < 60 and abs(r[2] - rz) < 60 for r in reds):
            print(f"   {nm}: already collected!", flush=True)
            continue
        rr = beam_point(jp_gen, g, s, sn, rx, ry, rz, min_y=my, steps=24, clen=6, width=38, want_coin_gain=2)
        if rr and rr[0] > s.coins:
            pads += rr[1]; sn = rr[2]
            print(f"   {nm}: c={rr[0]:2d} (+{len(rr[1]):3d}f, visit={len(pads)-145950:4d}f) pos={rr[3]}", flush=True)
        else:
            print(f"   {nm}: MISSED!", flush=True)

    # 9) Smash BOX -4920 (280, -4920, 1660) (+10c -> 99c!)
    rb = beam_box(jp_gen, g, s, sn, 280.0, -4920.0, 1660.0, 10, -5350.0, -4200.0, steps=26, clen=7, width=38)
    if rb:
        pads += rb[1]; sn = rb[2]
        jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
        print(f"9) BOX -4920: c={rb[0]:2d} rem_red={len(active_reds(s))} (+{len(rb[1]):3d}f, visit={len(pads)-145950:4d}f!!) pos={rb[3]}", flush=True)

    out = os.path.join(OUT_DIR, "_v101_tight_99c_pre_rc8.m64")
    jc.save_m64(out, hdr_jp, pads)
    print(f"\n>>> SAVED {out}: len={len(pads)} (visit={len(pads)-145950}f!!) (dt={time.time()-t0:.1f}s) <<<", flush=True)


if __name__ == "__main__":
    main()
