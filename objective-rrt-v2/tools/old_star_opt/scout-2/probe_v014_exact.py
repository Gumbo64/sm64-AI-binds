#!/usr/bin/env python3
"""Fast dual probe for V014 WF:100c+S4:
A) Test punching/kicking/diving Plant #1 (slot 68) at rel=1075..1100 with calibrated stick axes.
B) Fast scan of k=72..668 (step 4) L6A1 RNG shifts (by poking gRandomSeed16 at L24A1 entry rel=0,
   just to find which reachable k = 0 mod 4 gives BOTH blue coins auto-collected or 1 auto + 1 near RC#8!).
"""
import ctypes
import math
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def rng_advance(seed, k):
    s = seed & 0xFFFF
    for _ in range(k):
        if s == 0x560A:
            s = 0
        s0 = ((s & 0xFF) << 8) ^ s
        s = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = (((s0 & 0xFF) << 1) ^ s) & 0xFFFF
        s1 = (s0 >> 1) ^ 0xFF80
        if (s0 & 1) == 0:
            s = 0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
        else:
            s = s1 ^ 0x8180
        s &= 0xFFFF
    return s


def calibrate_stick(jp_gen, g, s, snap):
    jc.restore_mutable(jp_gen, g, snap)
    x0, y0, z0 = s.pos
    for _ in range(3):
        g.step_game(GamePad(0, 127, 0))
    dx_x = s.pos[0] - x0; dz_x = s.pos[2] - z0

    jc.restore_mutable(jp_gen, g, snap)
    for _ in range(3):
        g.step_game(GamePad(0, 0, 127))
    dx_y = s.pos[0] - x0; dz_y = s.pos[2] - z0

    jc.restore_mutable(jp_gen, g, snap)
    for _ in range(3):
        g.step_game(GamePad(0, 0, 0))
    dx_0 = s.pos[0] - x0; dz_0 = s.pos[2] - z0

    vx = (dx_x - dx_0, dz_x - dz_0)
    vy = (dx_y - dx_0, dz_y - dz_0)
    jc.restore_mutable(jp_gen, g, snap)
    return vx, vy


def stick_towards(vx, vy, tx, tz, x, z):
    dx, dz = tx - x, tz - z
    det = vx[0] * vy[1] - vx[1] * vy[0]
    if abs(det) < 1e-6:
        return 0, 0
    a = (dx * vy[1] - dz * vy[0]) / det
    b = (vx[0] * dz - vx[1] * dx) / det
    m = max(abs(a), abs(b), 1e-9)
    sx = int(round(a / m * 127))
    sy = int(round(b / m * 127))
    return max(-128, min(127, sx)), max(-128, min(127, sy))


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed1075 = jc.load_m64(os.path.join(WORK, "seed_v014_rel1075.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    us_v014_entry = 18160 + 296
    jp_entry = len(v13) + 304  # 18800

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for i in range(jp_entry):
        g.step_game(seed1075[i])
    snap_rel0 = jc.dump_mutable(jp_gen, g)
    rng_rel0_base = s.rng
    print(f"At rel=0 (f={jp_entry}): lvl={s.level}A{s.area} rng=0x{rng_rel0_base:04x} pos={tuple(round(v,1) for v in s.pos)}", flush=True)

    for i in range(jp_entry, len(seed1075)):
        g.step_game(seed1075[i])
    snap_1075 = jc.dump_mutable(jp_gen, g)
    print(f"At rel=1075: pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:x} c={s.coins} rc={s.red_coins} rng=0x{s.rng:04x}", flush=True)

    # Identify exact blue coin bhv at rel=1075
    objs0 = {o["slot"]: o for o in jc.scan_jp_objects(s)}
    bc_bhvs = set()
    for sl in (12, 66, 68, 108, 168):
        if sl in objs0:
            o = objs0[sl]
            print(f"  slot={sl} bhv=0x{o['bhv']:x} act={o['action']} pos={tuple(round(v,1) for v in o['pos'])}", flush=True)
            if sl in (12, 168):
                bc_bhvs.add(o["bhv"])

    # Check rel=1075..1110 under US inputs
    for r in range(1075, 1110):
        g.step_game(us_pads[us_v014_entry + r])
        if r in (1075, 1082, 1088, 1092, 1096, 1100, 1105):
            objs = {o["slot"]: o for o in jc.scan_jp_objects(s)}
            p1 = objs.get(68)
            bc1 = objs.get(12)
            print(f"  rel={r}: M=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) act=0x{s.action:x} c={s.coins} "
                  f"P1={(tuple(round(v,1) for v in p1['pos']), p1['action']) if p1 else None} "
                  f"bc1={tuple(round(v,1) for v in bc1['pos']) if bc1 else None}", flush=True)

    # ===== PART A: Test killing Plant #1 (slot 68 at 1822, 2560, -101) =====
    print("\n=== PART A: Plant #1 Kill / 2nd Blue Coin Dup Test ===", flush=True)
    for r0 in (1075, 1080, 1085, 1088, 1090, 1092, 1095):
        jc.restore_mutable(jp_gen, g, snap_1075)
        for r in range(1075, r0):
            g.step_game(us_pads[us_v014_entry + r])
        sn0 = jc.dump_mutable(jp_gen, g)
        vx0, vy0 = calibrate_stick(jp_gen, g, s, sn0)
        for mode in ("run_B", "dive_B", "jump_kick", "gp"):
            jc.restore_mutable(jp_gen, g, sn0)
            p1_act_hist = []
            max_c = s.coins
            bc_list = []
            for k in range(45):
                objs = {o["slot"]: o for o in jc.scan_jp_objects(s)}
                p1 = objs.get(68)
                tx, tz = (p1["pos"][0], p1["pos"][2]) if p1 else (1822.0, -101.0)
                sx, sy = stick_towards(vx0, vy0, tx, tz, s.pos[0], s.pos[2])
                dist = math.hypot(tx - s.pos[0], tz - s.pos[2])
                btn = 0
                if mode == "run_B":
                    if dist < 170 and k % 3 == 0:
                        btn = jc.B_BTN
                elif mode == "dive_B":
                    if dist < 240 and k == 2:
                        btn = jc.B_BTN
                elif mode == "jump_kick":
                    if k == 0:
                        btn = jc.A_BTN
                    elif 3 <= k <= 12 and dist < 170:
                        btn = jc.B_BTN
                elif mode == "gp":
                    if k == 0:
                        btn = jc.A_BTN
                    elif k == 7:
                        btn = jc.Z_TRIG
                g.step_game(GamePad(btn, sx, sy))
                max_c = max(max_c, s.coins)
                objs2 = {o["slot"]: o for o in jc.scan_jp_objects(s)}
                p1_2 = objs2.get(68)
                a2 = p1_2["action"] if p1_2 else -1
                if not p1_act_hist or p1_act_hist[-1] != a2:
                    p1_act_hist.append(a2)
                for o in objs2.values():
                    if o["bhv"] in bc_bhvs and o["slot"] not in (12, 168):
                        bc_list.append((k, o["slot"], tuple(round(v, 1) for v in o["pos"])))
            if (-1 in p1_act_hist) or (1 in p1_act_hist) or (2 in p1_act_hist) or (max_c > 88) or bc_list:
                print(f"  HIT! r0={r0} mode={mode}: max_c={max_c} p1_acts={p1_act_hist} NEW_BC={bc_list[:3]} end=({s.pos[0]:.0f},{s.pos[1]:.0f},{s.pos[2]:.0f})", flush=True)

    # ===== PART B: Fast scan of RNG shifts at rel=825 (just before P2 spawns at rel=830!) =====
    # First get exact snap at rel=825 AND check rel=0 shifts k=72..668 (step 4)
    print("\n=== PART B: Scan k=72..668 (step 4) L6A1 RNG shifts at rel=0 ===", flush=True)
    rng_addr = jc.JP["gRandomSeed16"]
    hits = []
    best_near = []
    for idx in range(150):
        dk = idx * 4
        jc.restore_mutable(jp_gen, g, snap_rel0)
        new_rng = rng_advance(rng_rel0_base, dk)
        ctypes.c_uint16.from_address(s.base + rng_addr).value = new_rng
        for r in range(1075):
            g.step_game(seed1075[jp_entry + r])
        c = s.coins
        bcs = []
        for o in jc.scan_jp_objects(s):
            if o["bhv"] in bc_bhvs:
                d_rc8 = math.hypot(o["pos"][0] - 1277.0, o["pos"][2] - 1350.0)
                bcs.append((o["slot"], round(o["pos"][0]), round(o["pos"][1]), round(o["pos"][2]), round(d_rc8)))
        if c >= 93:
            hits.append((72 + dk, hex(new_rng), c, bcs))
            if c >= 98 or any(b[2] > 2400 and b[4] < 900 for b in bcs):
                print(f"  GREAT! k={72+dk} rng0=0x{new_rng:04x} c={c} bcs={bcs}", flush=True)
        else:
            # Check if BOTH blue coins stay on y>2400 and close to path/RC8!
            if len(bcs) == 2 and all(b[2] > 2400 for b in bcs):
                tot_d = sum(b[4] for b in bcs)
                best_near.append((tot_d, 72 + dk, hex(new_rng), bcs))
    print(f"Scanned 150 k-shifts (k=72..668, step 4) in {time.time()-t0:.1f}s: {len(hits)} with c>=93, {len(best_near)} with both y>2400!", flush=True)
    for h in hits[:15]:
        print("  c>=93:", h, flush=True)
    best_near.sort()
    for bn in best_near[:10]:
        print("  both_up:", bn, flush=True)


if __name__ == "__main__":
    main()
