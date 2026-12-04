#!/usr/bin/env python3
"""Test 1: Tiny (dsx, dsy) micro-nudge at rel=1004..1016 to hit SW Pokey head (slot=186)
AND stay on verbatim us_pads for rel=1017..1185 (still collecting all 4 red coins + 4 pillar coins = 28c,
now with ALL FOUR +5c Pokey blue coins alive on the desert floor at rel=1195!).
"""
import ctypes, math, os, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def clamp(v, lo, hi): return lo if v < lo else (hi if v > hi else v)

def find_bcs(sj):
    sj.refresh_base()
    raw = ctypes.string_at(sj.base + jc.JP["gObjectPool"], 240 * jc.OBJECT_SIZE)
    out = []
    for i in range(240):
        off = i * jc.OBJECT_SIZE
        if not (struct.unpack_from("<H", raw, off + jc.OBJ_activeFlags)[0] & 1): continue
        if struct.unpack_from("<I", raw, off + jc.OBJ_behavior)[0] != 0x007f5380: continue
        x, y, z = struct.unpack_from("<fff", raw, off + jc.OBJ_oPosX)
        if abs(y - 768.0) < 15.0 or (abs(x + 5920.0) < 30.0 and -1300 < z < -500) or abs(y - 1200.0) < 15.0:
            continue
        if x < -2000 and z > 0: reg = "SW"
        elif x < -2000 and z <= 0: reg = "NW"
        elif x > 2000 and z < 2000: reg = "E"
        elif x > 2000 and z >= 2000 and y < 300: reg = "SE"
        else: reg = f"O({int(x)},{int(y)},{int(z)})"
        out.append((reg, i, (round(x,1), round(y,1), round(z,1))))
    return out

def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(71022): g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in jp_v56: g_jp.step_game(p)

    sess = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56), prev_jp_btn=0, jp_gen=jp_gen)
    snap_1000 = None
    ref_pos_1185 = None
    while sess.u_idx < 72210:
        sess.step_once()
        rel = sess.u_idx - 71022
        if rel == 1000:
            snap_1000 = (jc.dump_mutable(jp_gen, g_jp), sess.u_idx, len(sess.jp_pads))
        if rel == 1185:
            ref_pos_1185 = sj.pos
            print(f"Ref rel=1185: c={sj.coins} pos={[round(v,1) for v in sj.pos]} bcs={find_bcs(sj)}")

    # Note: SW Pokey head at rel=1011 is at (-5366, 541, 3108), while Mario is at (-5482, 572, 3040)
    # Mario is heading roughly (-220, -75, -300) per frame (NW-ish), so Pokey head is ~116u to Mario's RIGHT (+X, +Z) and ~31u BELOW!
    # Wait: in ACT_FLYING, stickX > 0 turns RIGHT, stickY > 0 pitches DOWN!
    # So adding +dsx (turn slightly right) and +dsy (pitch slightly down) at rel=1004..1010, then -dsx/-dsy at rel=1012..1018 to re-center!
    base_pads = us_pads[snap_1000[1] : snap_1000[1] + 185] # rel=1000..1184

    best = []
    for dsx in (-30, -20, -10, 0, 10, 20, 30, 45, 60):
        for dsy in (-15, 0, 10, 20, 30):
            for counter in (0.0, 0.8, 1.0):
                jc.restore_mutable(jp_gen, g_jp, snap_1000[0]); sj.refresh_base()
                for k, bp in enumerate(base_pads):
                    sx, sy = bp.stick_x, bp.stick_y
                    if 4 <= k <= 10:
                        sx = clamp(sx + dsx, -127, 127)
                        sy = clamp(sy + dsy, -127, 127)
                    elif 12 <= k <= 18:
                        sx = clamp(int(round(sx - dsx * counter)), -127, 127)
                        sy = clamp(int(round(sy - dsy * counter)), -127, 127)
                    g_jp.step_game(GamePad(bp.button, sx, sy))
                if sj.action != 0x10880899:
                    continue
                bcs = find_bcs(sj)
                regs = sorted(set(b[0] for b in bcs if b[0] in ("SW", "NW", "E", "SE")))
                if "SW" in regs and len(regs) == 4:
                    d1185 = math.dist(sj.pos, ref_pos_1185)
                    best.append((sj.coins, -d1185, dsx, dsy, counter, [round(v,1) for v in sj.pos], bcs))

    best.sort(reverse=True)
    print(f"\nFound {len(best)} configs with ALL 4 POKEY BLUE COINS at rel=1185 (in {time.time()-t0:.1f}s):")
    for b in best[:10]:
        print(f"  c1185={b[0]} d_ref={-b[1]:.0f} dsx={b[2]:+d} dsy={b[3]:+d} ctr={b[4]} pos={b[5]} bcs={[(x[0], x[2]) for x in b[6]]}")

if __name__ == "__main__":
    main()
