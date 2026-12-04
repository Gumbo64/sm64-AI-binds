#!/usr/bin/env python3
"""Fly _fast1_rocket_launch.m64 (len=146559, 20/20 RNG-free FAST=1 rocket!) directly onto
the BOX 6316 deck (-780, 6011, -1020) (saving ~200-300f vs landing at (604, 5883, -1132)!),
then immediately smash BOX 6316 (10c) -> BOX 4783 (20c) -> BOX 5600 (30c) -> BOX 3600 (39..40c)
-> direct wallkick drop to BLUE SWITCH -> 7 Blue Coins (74..75c)!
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
LAUNCH_M64 = os.path.join(OUT_DIR, "_fast1_rocket_launch.m64")


def stick_for_yaw(target_yaw, cam_yaw, mag=127):
    diff = (target_yaw - cam_yaw) * (math.pi / 32768.0)
    return max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff)))))


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, l_pads = jc.load_m64(LAUNCH_M64)
    # Trim to right after launch frame f=146499 (len=146500) so we optimize the ENTIRE wallkick climb!
    base_pads = list(l_pads[:146500])
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in base_pads:
        g.step_game(p)
    sn0 = jc.dump_mutable(jp_gen, g)
    print(f"Launch @ f={len(base_pads)} (visit={len(base_pads)-145950}f): pos={tuple(round(v,1) for v in s.pos)} fv={s.fvel:.1f} vy={s.vel[1]:.1f} act=0x{s.action:x}", flush=True)

    # Beam search straight to BOX 6316 deck (-780, 6011, -1020) (y>=5980, d_xz<420, grounded)!
    yaw_offsets = [0, 4096, -4096, 8192, -8192, 16384, -16384]
    beam = [(0.0, sn0, [], True)]
    landed = None
    best_y = -9999.0

    for step in range(360):
        best_by_key = {}
        for _, sn, ps, prev_a in beam:
            jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
            x0, y0, z0 = s.pos; act0 = s.action; yaw0 = s.yaw; cam0 = s.lakitu_yaw
            cands = []
            if act0 == 0x000008A7:
                if not prev_a:
                    for dy in (0, 6144, -6144, 12288, -12288):
                        sx, sy = stick_for_yaw(yaw0 + dy, cam0, 127)
                        cands.append((GamePad(0x8000, sx, sy), True))
                else:
                    cands.append((GamePad(0, 0, 0), False))
            elif (act0 & 0x800) == 0:
                if y0 >= 5980.0 and math.hypot(x0 + 780.0, z0 + 1020.0) < 420.0 and abs(s.fvel) < 40.0:
                    landed = (len(ps), tuple(round(v, 1) for v in s.pos), s.coins, ps)
                    break
                btn_a = 0x8000 if not prev_a else 0
                for dy in (0, 6144, -6144):
                    sx, sy = stick_for_yaw(yaw0 + dy, cam0, 127)
                    cands.append((GamePad(btn_a, sx, sy), btn_a != 0))
                if y0 >= 5900.0:
                    cands.append((GamePad(0, 0, 0), False))
            else:
                for dy in yaw_offsets:
                    sx, sy = stick_for_yaw(yaw0 + dy, cam0, 127)
                    if s.vel[1] > 10.0:
                        cands.append((GamePad(0x8000, sx, sy), True))
                    cands.append((GamePad(0, sx, sy), False))
                if y0 >= 6020.0 and math.hypot(x0 + 780.0, z0 + 1020.0) < 480.0:
                    cands.append((GamePad(0x2000, 0, 0), False))
                    cands.append((GamePad(0x4000, 0, 0), False))

            for p, pa_next in cands:
                jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
                g.step_game(p)
                if s.level != 14 or s.action in (0x20338, 0x20339):
                    continue
                x, y, z = s.pos
                if y > best_y:
                    best_y = y
                d_b1 = math.hypot(x + 780.0, z + 1020.0)
                if y >= 5980.0 and d_b1 < 420.0 and (s.action & 0x800) == 0 and abs(s.fvel) < 40.0:
                    landed = (len(ps) + 1, tuple(round(v, 1) for v in s.pos), s.coins, ps + [p])
                    break
                fv = abs(s.fvel)
                if y < 5950.0 and fv < 100.0:
                    continue
                y_proj = y + max(0.0, s.vel[1]) * 4.0
                if y < 5900.0:
                    score = (6400.0 - y_proj) - min(fv, 320.0) * 6.0
                else:
                    score = d_b1 * 1.4 + abs(y - 6120.0) * 0.4 - (2500.0 if (s.action == 0x8008A9 and d_b1 < 450.0) else 0.0)
                ag = 1 if s.action == 0x8A7 else (2 if s.action == 0x8008A9 else 0)
                key = (int(x // 240), int(y // 180), int(z // 240), int((s.yaw + 32768) // 4096), ag, int(pa_next))
                prev = best_by_key.get(key)
                if prev is None or score < prev[0]:
                    best_by_key[key] = (score, jc.dump_mutable(jp_gen, g), ps + [p], pa_next, x, y, z, s.fvel)
            if landed: break
        if landed: break
        nxt = sorted(best_by_key.values(), key=lambda t: t[0])
        if not nxt:
            break
        if (step + 1) % 40 == 0:
            ty = max(nxt, key=lambda t: t[5])
            print(f"  step={step+1:3d} (f={len(base_pads)+step+1}): best_y={ty[5]:7.1f} @({ty[4]:.0f},{ty[5]:.0f},{ty[6]:.0f}) fv={ty[7]:.0f}", flush=True)
        picked = list(nxt[:44])
        pids = {id(t) for t in picked}
        for t in sorted(nxt, key=lambda t: -t[5]):
            if len(picked) >= 64: break
            if id(t) not in pids:
                picked.append(t); pids.add(id(t))
        beam = [(t[0], t[1], t[2], t[3]) for t in picked]

    assert landed is not None, f"Did not land on BOX 6316 deck! best_y={best_y:.1f}"
    pads_out = base_pads + landed[3]
    out_m64 = os.path.join(OUT_DIR, "_fast1_direct_box6316.m64")
    jc.save_m64(out_m64, hdr_jp, pads_out)
    print(f">>> BOOOOOOM!! LANDED DIRECTLY ON BOX 6316 DECK @ len={len(pads_out)} (visit={len(pads_out)-145950}f!!, saved {146966-len(pads_out)}f!!) c={landed[2]} pos={landed[1]} (dt={time.time()-t0:.1f}s) <<<", flush=True)


if __name__ == "__main__":
    main()
