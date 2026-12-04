#!/usr/bin/env python3
"""Stage 2A of V077 v2: From _v077_v2_chk_179.json[:1638] (u=96141 beach climb, c=85, rel=1638):
  1. Steer 37f on flat sand -> GP shockwave o123 from north-west -> kills o123, Blue Coin rolls SOUTH!
  2. Run/LJ north -> GP o114 + grab Blue Coin (c=85 -> 90)!
  3. Jump into vertical wind -> land on north ledge near US u=96365 (5728.1, -2028.0, -663.2)!
Saves _v077_v2_chk_ledge.json and reports exact rel, o123 Blue Coin pos, and Koopa pos!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import json
import math
import os
import random
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def stick_to(s, tx, tz, mag=127):
    rel = math.atan2(tx - s.pos[0], tz - s.pos[2]) - (s.lakitu_yaw * math.pi / 32768.0)
    return max(-127, min(127, int(round(mag * math.sin(rel))))), max(-127, min(127, int(round(-mag * math.cos(rel)))))


def obj_pos(s, idx):
    a = s.base + jc.JP["gObjectPool"] + idx * 0x260
    act = ctypes.c_int16.from_address(a + 0x74).value & 1
    it = ctypes.c_uint32.from_address(a + 0x130).value
    ox, oy, oz = [ctypes.c_float.from_address(a + 0xA0 + 4 * k).value for k in range(3)]
    return act, it, ox, oy, oz


def find_objs(s, int_val, cx, cz, rad):
    pool = s.base + jc.JP["gObjectPool"]
    res = []
    for i in range(240):
        a = pool + i * 0x260
        if not (ctypes.c_int16.from_address(a + 0x74).value & 1):
            continue
        if ctypes.c_uint32.from_address(a + 0x130).value == int_val:
            ox, oy, oz = [ctypes.c_float.from_address(a + 0xA0 + 4 * k).value for k in range(3)]
            if math.hypot(ox - cx, oz - cz) < rad:
                res.append((i, ox, oy, oz))
    return res


def main():
    t0 = time.time()
    rng = random.Random(7)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_v076 = jc.load_m64(os.path.join(BASE, "runs/old_star_opt/coin100-runner/v076_s1s2_prefix.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)
    out_dir = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng")
    chk179 = json.load(open(os.path.join(out_dir, "_v077_v2_chk_179.json")))

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in jp_v076:
        g.step_game(p)
    for ui in range(94300, 94629):
        g.step_game(us_pads[ui])
    ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = 0x8A22

    # Replay to u=96141 (rel=1638)
    pads = [GamePad(b, x, y) for b, x, y in chk179[:1638]]
    for p in pads:
        g.step_game(p)
    sn_141 = jc.dump_mutable(jp_gen, g)

    # Step A: Optimize 33..37 flat-sand frames from sn_141 to GP right at (7135, -1515, -4725) (north-west of o123=(7213,-4916), d=206u!)
    # Start from existing chk179[1638:1675] (37f ending in 0xa000!)
    seq37 = [GamePad(b, x, y) for b, x, y in chk179[1638:1675]]
    # Target: GP at (7120, -4710) -> check o123 dies after 30f AND its Blue Coin is active!
    tx_gp, tz_gp = 7115.0, -4735.0
    def ev_gp(seq):
        jc.restore_mutable(jp_gen, g, sn_141); s.refresh_base()
        for q in seq: g.step_game(q)
        ap = 0.0 if (s.action == 0x008008A9 and abs(s.pos[1] + 1515.0) < 5.0) else 50000.0
        return math.hypot(s.pos[0] - tx_gp, s.pos[2] - tz_gp) * 20.0 + ap

    bg = ev_gp(seq37)
    for sc, iters in [(48, 700), (20, 600), (8, 500), (3, 400)]:
        for _ in range(iters):
            cand = list(seq37)
            for idx in rng.sample(range(36), rng.choice([1, 2])):
                op = cand[idx]
                cand[idx] = GamePad(op.button, max(-127, min(127, op.stick_x + rng.randint(-sc, sc))),
                                    max(-127, min(127, op.stick_y + rng.randint(-sc, sc))))
            sc_v = ev_gp(cand)
            if sc_v < bg:
                bg = sc_v; seq37 = cand
        if bg < 50.0:
            break
    jc.restore_mutable(jp_gen, g, sn_141); s.refresh_base()
    for q in seq37:
        g.step_game(q); pads.append(q)
    _, _, gx123, _, gz123 = obj_pos(s, 123)
    print(f"Step A GP @ rel={len(pads)}: pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) act=0x{s.action:x} o123=({gx123:.0f},{gz123:.0f}, d={math.hypot(gx123-s.pos[0],gz123-s.pos[2]):.0f})", flush=True)

    def step(p):
        g.step_game(p); pads.append(p)

    # Land GP (wait until ground recover, ~20f), then sprint/LJ straight NORTH to o114 -> GP o114 + grab Blue Coin (c=85->90)!
    for _ in range(24):
        if s.action in (0x0C400201, 0x04000440):
            break
        step(GamePad(0, 0, 0))
    # Verify o123 died or dies right after landing!
    for k in range(15):
        a123, _, _, _, _ = obj_pos(s, 123)
        sx, sy = stick_to(s, 7100.0, -3400.0)
        step(GamePad(0, sx, sy))
    a123, _, _, _, _ = obj_pos(s, 123)
    bcs_s = find_objs(s, 0x10, 7200.0, -4900.0, 600.0)
    print(f"Post-GP land @ rel={len(pads)}: o123_alive={a123} south_bcs={[(i,round(x),round(z)) for i,x,y,z in bcs_s]} M=({s.pos[0]:.0f},{s.pos[2]:.0f})", flush=True)

    # Run/LJ north cleanly along x=7080 -> stop ~230u from o114 -> INSTANT A+Z (0xa000) GP SHOCKWAVE kills o114 in 20f!!
    for _ in range(70):
        _, _, gx, gy, gz = obj_pos(s, 114)
        d = math.hypot(gx - s.pos[0], gz - s.pos[2])
        if d < 250.0 and not (s.action & 0x800):
            break
        if s.action in (0x0C008220, 0x0C008221, 0x04008448):
            step(GamePad(0, 0, 0)); continue
        sx, sy = stick_to(s, gx - 60.0, gz - 120.0)
        btn = 0
        if s.action == 0x04808459 and s.fvel > 12.0: btn = 0xA000
        elif d > 650.0 and s.action == 0x04000440 and s.fvel > 28.5:
            tyaw = math.atan2(gx - 60.0 - s.pos[0], gz - 120.0 - s.pos[2])
            myaw = s.yaw * math.pi / 32768.0
            if abs(((tyaw - myaw + math.pi) % (2 * math.pi)) - math.pi) < 0.25:
                btn = 0x2000
        step(GamePad(btn, sx, sy))

    # Instant GP shockwave on o114 + grab its Blue Coin (c=85 -> 90)!
    step(GamePad(0xA000, 0, 0))
    for _ in range(26):
        if s.action in (0x0C400201, 0x04000440):
            break
        step(GamePad(0, 0, 0))
    for k in range(60):
        if s.coins >= 90:
            break
        bcs = find_objs(s, 0x10, s.pos[0], s.pos[2], 700.0)
        if bcs:
            bcs.sort(key=lambda b: (b[1] - s.pos[0]) ** 2 + (b[3] - s.pos[2]) ** 2)
            _, bx, by, bz = bcs[0]
            sx, sy = stick_to(s, bx, bz)
            btn = 0x8000 if (by > s.pos[1] + 55.0 and math.hypot(bx - s.pos[0], bz - s.pos[2]) < 170.0 and not (s.action & 0x800)) else (0x8000 if (s.action & 0x800) else 0)
            step(GamePad(btn, sx, sy))
        else:
            _, _, gx, gy, gz = obj_pos(s, 114)
            step(GamePad(0, *stick_to(s, gx, gz)))
    print(f"Step B1 o114 -> c={s.coins} @ rel={len(pads)} (US=1654!! OLD=2079!!) pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)
    assert s.coins >= 90, f"o114 shockwave missed: c={s.coins}"

    # Step B2: Jump west-northwest into vertical wind -> land on north ledge near (5735, -2047, -640)!
    for k in range(110):
        if s.pos[2] > -1050.0 and not (s.action & 0x800):
            break
        sx, sy = stick_to(s, 5735.0, -640.0)
        btn = 0x8000 if (s.pos[0] > 6650.0 and s.pos[0] < 6950.0 and not (s.action & 0x800)) else 0
        step(GamePad(btn, sx, sy))
    _, _, kx, _, kz = obj_pos(s, 16)
    bcs_s = find_objs(s, 0x10, 7200.0, -5600.0, 1200.0)
    print(f"Step B2 North Ledge @ rel={len(pads)} (US=1736!! OLD=2192!!) act=0x{s.action:x} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) K=({kx:.0f},{kz:.0f}) south_bcs={[(i,round(x),round(z)) for i,x,y,z in bcs_s]} (dt={time.time()-t0:.1f}s)", flush=True)

    with open(os.path.join(out_dir, "_v077_v2_chk_ledge.json"), "w") as fp:
        json.dump([[q.button, q.stick_x, q.stick_y] for q in pads], fp)


if __name__ == "__main__":
    main()
