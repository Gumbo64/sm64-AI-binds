#!/usr/bin/env python3
"""Test proportional Wing-Cap autopilot from V057 rel=1185 (j=105390, 28c, fvel=360.9)
to fly straight through all 4 Pokeys (+20c -> 48c) + remaining L8A1 coins (-> 57c+)
and reach the Pyramid top plateau (-1951, 1280, -902) for the 15f Pyramid Top Clip!
"""
import math, os, sys, struct
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OBJ_SIZE = 0x260

def signed16(x):
    x &= 0xFFFF
    return x - 65536 if x >= 32768 else x

def read_pokeys_and_coins(g):
    raw = g.read_memory(jc.JP["gObjectPool"], 240 * OBJ_SIZE)
    pokeys = []
    coins = []
    for i in range(240):
        off = i * OBJ_SIZE
        af = struct.unpack_from("<H", raw, off + 0x74)[0]
        if af == 0: continue
        bhv = struct.unpack_from("<I", raw, off + 0x20C)[0]
        x, y, z = struct.unpack_from("<fff", raw, off + 0xA0)
        if bhv in (0x007f9310, 0x007f6e70):
            pokeys.append((i, bhv, x, y, z))
        elif bhv in (0x007f5380, 0x007f93d0, 0x007f9420, 0x007f6b30):
            coins.append((i, bhv, x, y, z))
    return pokeys, coins

def fly_toward(sj, tx, ty, tz, dive_bias=0):
    """Proportional Wing-Cap flight controller (ACT_FLYING = 0x10880899)."""
    mx, my, mz = sj.pos
    dx, dz = tx - mx, tz - mz
    hdist = math.hypot(dx, dz)
    want_yaw = int(math.atan2(dx, dz) * 32768.0 / math.pi) & 0xFFFF
    dyaw = signed16(want_yaw - (sj.yaw & 0xFFFF))
    # Note from probe: sx>0 makes dyaw negative (turns right); sx<0 turns left!
    # Wait: probe had sx+80 -> dyaw=-13460, sx-80 -> dyaw=-9060 (so sx>0 turns MORE negative = right, sx<0 turns MORE positive = left!)
    # Wait: why was sx-80 ALSO negative?! Because Mario was ALREADY turning! Let us steer proportionally:
    sx = int(max(-127, min(127, -dyaw / 18.0)))
    # Height control: sy>0 dives DOWN, sy<0 pulls UP!
    dy = ty - my
    # Estimate pitch needed based on hdist
    want_vy = max(-80.0, min(80.0, dy / max(3.0, hdist / max(80.0, sj.fvel))))
    sy = int(max(-127, min(127, -(want_vy - sj.vel[1]) * 3.0 + dive_bias)))
    return GamePad(0, sx, sy)

def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))

    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(71022): g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in jp_v56_pads: g_jp.step_game(p)

    # First check exact US yaw/roll/pitch controls during rel=1185..1230!
    sess = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56_pads), prev_jp_btn=0, jp_gen=jp_gen)
    while sess.u_idx < 71022 + 1185:
        sess.step_once()
    snap = jc.dump_mutable(jp_gen, g_jp)
    print(f"Snap rel=1185: j={len(sess.jp_pads)} c={sj.coins} pos={[round(x,1) for x in sj.pos]} fvel={sj.fvel:.1f} yaw={sj.yaw} act={hex(sj.action)}")

    # Print stick_x effect cleanly (compare sx=-127, 0, +127 from rel=1185 for 1, 3, 5 frames!)
    for sx in (-127, 0, 127):
        jc.restore_mutable(jp_gen, g_jp, snap); sj.refresh_base()
        y0 = sj.yaw
        for _ in range(5): g_jp.step_game(GamePad(0, sx, 0))
        print(f"  5f sx={sx:4d}: yaw={sj.yaw:6d} dyaw={signed16(sj.yaw-y0):+6d} pos={[round(x) for x in sj.pos]} fvel={sj.fvel:.1f} act={hex(sj.action)}")
    for sy in (-127, 0, 127):
        jc.restore_mutable(jp_gen, g_jp, snap); sj.refresh_base()
        py0 = sj.pos[1]
        for _ in range(5): g_jp.step_game(GamePad(0, 0, sy))
        print(f"  5f sy={sy:4d}: dy={sj.pos[1]-py0:+6.1f} vy={sj.vel[1]:+6.1f} fvel={sj.fvel:.1f} act={hex(sj.action)}")

    # Test greedy Pokey-chasing Wing-Cap flight from rel=1185!
    # Wait: in SM64, how do you kill a Pokey while flying? Touch its head/body -> spawns a blue coin (+5) at its pos!
    jc.restore_mutable(jp_gen, g_jp, snap); sj.refresh_base()
    # Order of 4 Pokey regions (counterclockwise around SSL, matching US 7310M!):
    # 1: (-5372, 120, 3083), 2: (-6854, 120, -3715), 3: (5057, 150, 256), 4: (4602, 100, 4622)
    waypoints = [
        ("Pokey1", -5372, 120, 3083),
        ("Pokey2", -6854, 120, -3715),
        ("Pokey3", 5057, 180, 256),
        ("Pokey4", 4602, 120, 4622),
    ]
    wp_i = 0
    for step in range(250):
        if sj.action != 0x10880899:
            print(f"  step={step}: left ACT_FLYING -> act={hex(sj.action)} c={sj.coins} pos={[round(x) for x in sj.pos]}")
            break
        if wp_i >= len(waypoints):
            break
        name, tx, ty, tz = waypoints[wp_i]
        # Track live nearest Pokey to (tx, tz) if still alive!
        pokeys, _ = read_pokeys_and_coins(g_jp)
        cands = [(math.hypot(x-tx, z-tz), x, y, z) for _, _, x, y, z in pokeys if math.hypot(x-tx, z-tz) < 1500]
        if cands:
            cands.sort()
            _, tx, ty, tz = cands[0]
            ty = max(80.0, ty + 40.0)
        d = math.hypot(sj.pos[0]-tx, sj.pos[2]-tz)
        if d < 250 or not cands:
            print(f"  step={step:3d} REACHED {name}! c={sj.coins} d={d:.0f} pos={[round(x) for x in sj.pos]} fvel={sj.fvel:.1f}")
            wp_i += 1
            continue
        pad = fly_toward(sj, tx, ty, tz)
        pc = sj.coins
        g_jp.step_game(pad)
        if sj.coins != pc:
            print(f"  step={step:3d} COIN {pc}->{sj.coins} (+{sj.coins-pc}) pos={[round(x) for x in sj.pos]} fvel={sj.fvel:.1f}")
    print(f"END WingCap test: c={sj.coins} pos={[round(x) for x in sj.pos]} fvel={sj.fvel:.1f} act={hex(sj.action)}")

if __name__ == "__main__":
    main()
