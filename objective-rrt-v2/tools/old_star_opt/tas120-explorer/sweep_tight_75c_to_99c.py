#!/usr/bin/env python3
"""From _v101_tight_75c_post_bs.m64 (len=147798, visit=1848f, 75c):
  Phase 0: Direct air-drop onto East RC platform (1645, -3332, 1100) (grounded & safe!)
  Phase 1: Sweep 7 top-to-bottom Red Coins (75c -> 89c, rem_red=1!)
  Phase 2: Smash BOX -4920 (280, -4920, 1660) (89c -> 99c, rem_red=1!)
Saves _v101_tight_99c_ready.m64 ready for finish_and_speedup_v101_4box.py!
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
SRC_75C = os.path.join(OUT_DIR, "_v101_tight_75c_post_bs.m64")

sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/tas120-explorer"))
from sweep_fast_bottom_97c import steer, active_reds, box4920_oact, nearby_coins


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, p75 = jc.load_m64(SRC_75C)
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in p75:
        g.step_game(p)
    sn0 = jc.dump_mutable(jp_gen, g)
    print(f"Start 75c: len={len(p75)} (visit={len(p75)-145950}f) c={s.coins} pos={tuple(round(v,1) for v in s.pos)}", flush=True)

    # Phase 0: Direct air-drop onto East Red Coin platform (~(1645, -3332, 1100), grounded!)
    tx0, ty0, tz0 = 1650.0, -3332.0, 1080.0
    beam = [(9999.0, sn0, [], s.coins, tuple(round(v, 1) for v in s.pos))]
    landed = None
    for step in range(34):
        nxt = {}
        for _, sn_b, ps_b, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            ang0 = math.atan2(tx0 - s.pos[0], tz0 - s.pos[2])
            for rad in (ang0, ang0 + 0.35, ang0 - 0.35, ang0 + 0.85, ang0 - 0.85):
                for btn0 in (0, 0x8000, 0xA000, 0x4000, 0x2000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    if btn0 == 0x2000 and ((s.action & 0x800) == 0 or s.pos[1] > -2400 or math.hypot(s.pos[0] - tx0, s.pos[2] - tz0) > 350):
                        continue
                    chunk = []; ok = True
                    for j in range(6):
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        elif btn0 == 0x2000: b = 0x2000 if j < 2 else 0
                        else: b = btn0 if j < 3 else 0
                        p = GamePad(b, 0, 0) if btn0 == 0x2000 else steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.level != 14 or s.pos[1] < -3550 or s.action in (0x20338, 0x20339):
                            ok = False; break
                        if (s.action & 0x800) == 0 and -3420 <= s.pos[1] <= -3100 and math.hypot(s.pos[0] - tx0, s.pos[2] - tz0) < 280:
                            landed = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                            break
                    if landed: break
                    if not ok: continue
                    d_xy = math.hypot(s.pos[0] - tx0, s.pos[2] - tz0)
                    sc = d_xy + max(0.0, s.pos[1] - ty0) * 0.28 - (s.coins - 75) * 400.0
                    key = (int(s.pos[0] // 180), int(s.pos[1] // 220), int(s.pos[2] // 180))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                if landed: break
            if landed: break
        if landed: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:42]
    assert landed is not None, "Failed to land on East RC platform!"
    pads = list(p75) + landed[1]
    sn = landed[2]
    print(f"Phase 0 East RC platform: len={len(pads)} (visit={len(pads)-145950}f!) c={landed[0]} pos={landed[3]}", flush=True)

    # Phase 1: Sweep 7 top-to-bottom Red Coins (75c -> 89c, rem_red=1!)
    jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
    beam = [(0.0, sn, [], s.coins, len(active_reds(s)), tuple(round(v, 1) for v in s.pos))]
    best_rc = None
    for step in range(44):
        nxt = {}
        for _, sn_b, ps_b, _, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            reds = active_reds(s)
            if not reds:
                continue
            reds.sort(key=lambda r: (-(r[1] // 400), math.hypot(r[0] - s.pos[0], r[2] - s.pos[2])))
            angs = [math.atan2(rx - s.pos[0], rz - s.pos[2]) for rx, ry, rz in reds[:2]]
            for deg in range(0, 360, 72):
                angs.append(math.radians(deg))
            for rad in angs:
                for btn0 in (0, 0x8000, 0xA000, 0x4000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []; ok = True
                    for j in range(7):
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        else: b = btn0 if j < 4 else 0
                        p = steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.level != 14 or s.pos[1] < -5350 or s.action in (0x20338, 0x20339):
                            ok = False; break
                        nred = len(active_reds(s))
                        if nred <= 1:
                            cand = (nred, -s.coins, len(ps_b) + len(chunk), s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                            if best_rc is None or cand[:3] < best_rc[:3]:
                                best_rc = cand
                            break
                    if not ok: continue
                    reds2 = active_reds(s)
                    nred2 = len(reds2)
                    if nred2 <= 1: continue
                    reds2.sort(key=lambda r: (-(r[1] // 400), math.hypot(r[0] - s.pos[0], r[2] - s.pos[2])))
                    tx, ty, tz = reds2[0]
                    d3 = math.sqrt((s.pos[0] - tx) ** 2 + ((s.pos[1] - ty) * 1.4) ** 2 + (s.pos[2] - tz) ** 2)
                    sc = -(8 - nred2) * 2000.0 + d3
                    key = (nred2, int(s.pos[0] // 200), int(s.pos[1] // 220), int(s.pos[2] // 200))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, nred2, tuple(round(v, 1) for v in s.pos))
        if best_rc is not None and best_rc[0] <= 1:
            break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:42]
        if step % 10 == 0 and beam:
            print(f"  rc step={step:2d} c={beam[0][3]} rem_red={beam[0][4]} pos={beam[0][5]}", flush=True)

    if best_rc is not None:
        pads += best_rc[4]; sn = best_rc[5]; c_now = best_rc[3]; rem_now = best_rc[0]; pos_now = best_rc[6]
    else:
        pads += beam[0][2]; sn = beam[0][1]; c_now = beam[0][3]; rem_now = beam[0][4]; pos_now = beam[0][5]
    print(f"Phase 1 RC sweep: len={len(pads)} (visit={len(pads)-145950}f!) c={c_now} rem_red={rem_now} pos={pos_now}", flush=True)

    # Phase 2: Smash BOX -4920 (280, -4920, 1660) (+10c -> 99c!)
    goal_box = c_now + 10
    beam = [(9999.0, sn, [], c_now, pos_now)]
    done_box = None
    best_box = None
    for step in range(30):
        nxt = {}
        for _, sn_b, ps_b, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            br = (box4920_oact(s) >= 3)
            angs = []
            if br:
                cs = nearby_coins(s)
                for _, cx, cy, cz in cs[:2]:
                    angs.append(math.atan2(cx - s.pos[0], cz - s.pos[2]))
            else:
                angs.append(math.atan2(280.0 - s.pos[0], 1660.0 - s.pos[2]))
            for deg in range(0, 360, 72): angs.append(math.radians(deg))
            for rad in angs:
                for btn0 in (0, 0x8000, 0xA000, 0x2000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    if btn0 == 0x2000 and (s.action & 0x800) == 0: continue
                    chunk = []; ok = True
                    for j in range(7):
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000: b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        else: b = btn0 if j < 3 else 0
                        p = steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.level != 14 or s.pos[1] < -5350 or s.action in (0x20338, 0x20339):
                            ok = False; break
                        if s.coins >= goal_box and box4920_oact(s) >= 3:
                            done_box = (s.coins, len(active_reds(s)), ps_b + chunk, tuple(round(v, 1) for v in s.pos))
                            break
                    if done_box: break
                    if not ok: continue
                    br2 = (box4920_oact(s) >= 3)
                    if br2:
                        cs2 = nearby_coins(s)
                        md = cs2[0][0] if cs2 else 0.0
                        sc = -(s.coins - c_now) * 1000.0 - 500.0 + md
                    else:
                        sc = -(s.coins - c_now) * 1000.0 + math.hypot(s.pos[0] - 280.0, s.pos[2] - 1660.0) + abs(s.pos[1] + 5050.0) * 0.4
                    if best_box is None or s.coins > best_box[0]:
                        best_box = (s.coins, len(active_reds(s)), ps_b + chunk, tuple(round(v, 1) for v in s.pos))
                    key = (s.coins, int(br2), int(s.pos[0] // 200), int(s.pos[1] // 200), int(s.pos[2] // 200))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                if done_box: break
            if done_box: break
        if done_box: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:36]
    res2 = done_box if done_box else best_box
    if res2 and res2[0] > c_now:
        pads += res2[2]
        print(f"Phase 2 BOX -4920: len={len(pads)} (visit={len(pads)-145950}f!!) c={res2[0]} rem_red={res2[1]} pos={res2[3]} (dt={time.time()-t0:.1f}s)", flush=True)
    out = os.path.join(OUT_DIR, "_v101_tight_99c_ready.m64")
    jc.save_m64(out, hdr_jp, pads)
    print(f">>> SAVED {out} (len={len(pads)}, visit={len(pads)-145950}f!!) <<<", flush=True)


if __name__ == "__main__":
    main()
