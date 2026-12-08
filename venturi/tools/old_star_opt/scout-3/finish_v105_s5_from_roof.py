#!/usr/bin/env python3
"""1T (nice -n 10) Finish V105 TTC:S5 (bit 0x10 -> cs_ttc=0x14) straight from the y=2626.0 S5 alcove roof!
From v105_s5_alcove_closest.m64 f=146765 (0x8a7):
  1) Wall-kick west onto the y=2626.0 S5 roof (-792..-1050, 2626.0, -770..-900)!
  2) Drop off the NORTH lip (-1034, y, -1050) and dive/steer SOUTH (+Z) straight into S5 (-1034.1, 2193.0, -695.4)!
  3) Complete star dance + save menu -> clean L6A2 exit!
"""
from __future__ import annotations

import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/scout-3")
WORK_DIR = os.path.join(OUT_ROOT, "ttc_rocket_fast1")
SEED_M64 = os.path.join(WORK_DIR, "v105_s5_alcove_closest.m64")
OUT_M64 = os.path.join(OUT_ROOT, "v105_ttc_s5_fast1_rocket_opt.m64")

TX, TY, TZ = -1034.1, 2193.0, -695.4
LIP_X, LIP_Z = -1034.0, -1060.0  # North edge of the S5 roof!
BIT = 0x10


def steer_fyaw(sj, target_fyaw, btn=0, mag=127.0):
    diff = target_fyaw * (math.pi / 32768.0) - sj.lakitu_yaw * (math.pi / 32768.0)
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def steer_yaw(s, yaw_rad, btn=0, mag=127.0):
    diff = yaw_rad - s.lakitu_yaw * (math.pi / 32768.0)
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def steer_to(s, tx, tz, btn=0, mag=127.0):
    return steer_yaw(s, math.atan2(tx - s.pos[0], tz - s.pos[2]), btn=btn, mag=mag)


def finish_star_exit(jp_gen, hdr, star_pads):
    g2 = jp_gen.create_game()
    s2 = jc.FastState(g2, jc.JP)
    for p in star_pads:
        g2.step_game(p)
    full = list(star_pads)
    exit_f = None
    for _ in range(340):
        p = jc.save_menu_mash_pad(s2, full[-1].button) if s2.in_save_menu() else GamePad(0, 0, 0)
        g2.step_game(p)
        full.append(p)
        if s2.level == 6 and s2.area == 2 and s2.stars >= 96 and not s2.in_save_menu():
            exit_f = len(full)
            for _ in range(5):
                g2.step_game(GamePad(0, 0, 0))
                full.append(GamePad(0, 0, 0))
            break
    jc.save_m64(OUT_M64, hdr, full)
    print(
        f"  [v105_s5] SAVED {OUT_M64}: len={len(full)} visit={len(full)-145950}f "
        f"exit_f={exit_f} L{s2.level}A{s2.area} stars={s2.stars} cs_ttc=0x{s2.course_stars[13]:02x}",
        flush=True,
    )
    return full


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, pads = jc.load_m64(SEED_M64)
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)

    for i in range(146765):
        g.step_game(pads[i])
    sn65 = jc.dump_mutable(jp_gen, g)

    # Stage 1: Land cleanly on top of the y=2626.0 S5 roof!
    roof_states = {}
    for off in (0, -4000, -8000, -12000, 4000, 8000):
        for ah in range(5, 13):
            jc.restore_mutable(jp_gen, g, sn65)
            c = list(pads[:146765])
            p = steer_fyaw(s, s.yaw + off, btn=0x8000)
            g.step_game(p); c.append(p)
            for t in range(28):
                p = steer_fyaw(s, s.yaw + off, btn=0x8000 if t < ah else 0)
                g.step_game(p); c.append(p)
                if s.pos[1] >= 2550.0 and (s.action & 0x800) == 0:
                    # Also press A if ledge-grabbing to climb up!
                    for _ in range(25):
                        if s.action in (0x08000345, 0x0800034b, 0x0000034b) or (s.action & 0xFF) in (0x45, 0x4b, 0x4e, 0x4f):
                            p2 = GamePad(0x8000, 0, 0)
                        else:
                            break
                        g.step_game(p2); c.append(p2)
                    k = (int(s.pos[0] // 80), int(s.pos[1] // 60), int(s.pos[2] // 80))
                    if k not in roof_states or len(c) < len(roof_states[k][1]):
                        roof_states[k] = (jc.dump_mutable(jp_gen, g), list(c), tuple(s.pos), s.action)
                    break
                if s.pos[1] < 2200.0:
                    break

    print(f"Found {len(roof_states)} roof landings on y~2626:", flush=True)
    for k, v in list(roof_states.items())[:12]:
        print(f"  pos=({v[2][0]:.1f},{v[2][1]:.1f},{v[2][2]:.1f}) f={len(v[1])} act=0x{v[3]:08x}", flush=True)

    # Stage 2: Walk/jump off the NORTH/WEST/EAST lip of the y=2626 roof and enter the S5 alcove (-1034, 2193, -695)!
    # Use a 2-phase score:
    #   Phase A (y > 2400): move toward the north lip (-1034, 2400, -1080) to drop off the roof!
    #   Phase B (y <= 2400): dive/steer straight into (-1034, 2193, -695)!
    beam = []
    for v in roof_states.values():
        beam.append((0.0, v[0], v[1], False))

    best_low = (99999.0, None)
    for step in range(130):
        by_key = {}
        for _, sn, ps, pa in beam:
            jc.restore_mutable(jp_gen, g, sn)
            x0, y0, z0 = s.pos
            act = s.action
            # Aim at north lip while on roof, or at S5 once below roof / north of z=-980!
            tx_cur, tz_cur = (TX, TZ) if (y0 <= 2450.0 or z0 < -980.0) else (LIP_X, LIP_Z)
            to_cur = math.atan2(tx_cur - x0, tz_cur - z0)

            cands = []
            if act == 0x000008A7:
                cands.append((GamePad(0x8000, 0, 0), True) if not pa else (GamePad(0, 0, 0), False))
                cands.append((steer_to(s, TX, TZ, btn=0x8000 if not pa else 0), not pa))
            elif (act & 0x800) == 0:
                for ang in (0.0, 0.5, -0.5, 1.1, -1.1, 2.0, -2.0, math.pi):
                    cands.append((steer_yaw(s, to_cur + ang, btn=0), False))
                    if not pa:
                        cands.append((steer_yaw(s, to_cur + ang, btn=0x8000), True))
                cands.append((steer_to(s, tx_cur, tz_cur, btn=0x4000), False))
                cands.append((GamePad(0, 0, 0), False))
            else:
                for ang in (0.0, 0.5, -0.5, 1.1, -1.1, 2.0, -2.0, math.pi):
                    cands.append((steer_yaw(s, to_cur + ang, btn=0), False))
                    if s.vel[1] > 4.0 and pa:
                        cands.append((steer_yaw(s, to_cur + ang, btn=0x8000), True))
                cands.append((steer_to(s, TX, TZ, btn=0x4000), False))  # B-dive into alcove!
                cands.append((GamePad(0x2000, 0, 0), False))            # Z-gp onto alcove floor!
                cands.append((GamePad(0, 0, 0), False))

            for p, npa in cands:
                jc.restore_mutable(jp_gen, g, sn)
                g.step_game(p)
                if s.stars >= 96 and (s.course_stars[13] & BIT) != 0:
                    print(
                        f"\n⭐⭐⭐ BOOOOOOM!! [v105_s5] ROOF-DROP GRABBED S5 AT f={len(ps)+1} (rel={len(ps)+1-146239}, dt={time.time()-t0:.1f}s)!! ⭐⭐⭐",
                        flush=True,
                    )
                    finish_star_exit(jp_gen, hdr, ps + [p])
                    return
                if s.stars >= 96:
                    continue
                x, y, z = s.pos
                if y < 1950.0 or s.action in (0x00020338, 0x00020339):
                    continue
                d_s5 = math.dist((x, y, z), (TX, TY, TZ))
                d_lip = math.dist((x, y, z), (LIP_X, 2400.0, LIP_Z))
                if y < 2450.0 and d_s5 < best_low[0]:
                    best_low = (d_s5, (x, y, z, s.fvel, s.vel[1], hex(s.action), len(ps) + 1))
                # Score: reward dropping below roof (y < 2450) near S5, OR getting close to the north lip while on roof!
                if y < 2450.0:
                    score = d_s5 - 450.0
                else:
                    score = d_lip + 0.3 * d_s5
                ag = 1 if s.action == 0x8A7 else (2 if (s.action & 0x800) == 0 else 0)
                k = (int(x // 55), int(y // 55), int(z // 55), int(s.vel[1] // 22), ag)
                prev = by_key.get(k)
                if prev is None or score < prev[0]:
                    by_key[k] = (score, jc.dump_mutable(jp_gen, g), ps + [p], npa, d_s5, x, y, z, s.action)

        nxt = sorted(by_key.values(), key=lambda t: t[0])
        if not nxt:
            print(f"Beam emptied at step={step}!", flush=True)
            break
        if (step + 1) % 10 == 0:
            b = min(nxt, key=lambda t: t[0])
            print(f"  step={step+1:3d}: n={len(nxt):4d} best=({b[5]:.0f},{b[6]:.0f},{b[7]:.0f}) d_s5={b[4]:.0f} act=0x{b[8]:x} | best_low={best_low[0]:.0f} ({time.time()-t0:.1f}s)", flush=True)
        picked = list(nxt[:55])
        pids = {id(t) for t in picked}
        for sort_fn, lim in (
            (lambda t: t[4] + (500.0 if t[6] > 2450.0 else 0.0), 85),
            (lambda t: t[6], 100),  # lowest y (dropping off roof!)
        ):
            for t in sorted(nxt, key=sort_fn):
                if len(picked) >= lim:
                    break
                if id(t) not in pids:
                    picked.append(t); pids.add(id(t))
        beam = [(t[0], t[1], t[2], t[3]) for t in picked]
        if time.time() - t0 > 65.0:
            print(f"Time cap reached; best_low={best_low}", flush=True)
            break


if __name__ == "__main__":
    main()
