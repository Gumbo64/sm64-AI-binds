#!/usr/bin/env python3
"""Test Wing-Cap autopilot from V057 rel=1185 (j=105390, 28c, ACT_FLYING)
to hit all 4 Pokeys (+20c -> 48c) + extra coins (-> 57c) + Pyramid Top Clip -> L8A2 [0,5500,256]!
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

def read_objs(g):
    raw = g.read_memory(jc.JP["gObjectPool"], 240 * OBJ_SIZE)
    out = []
    for i in range(240):
        off = i * OBJ_SIZE
        af = struct.unpack_from("<H", raw, off + 0x74)[0]
        if af == 0: continue
        bhv = struct.unpack_from("<I", raw, off + 0x20C)[0]
        x, y, z = struct.unpack_from("<fff", raw, off + 0xA0)
        out.append((i, bhv, x, y, z))
    return out

def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))

    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(71022): g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in jp_v56_pads: g_jp.step_game(p)

    sess = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56_pads), prev_jp_btn=0, jp_gen=jp_gen)
    snap_1185 = None
    while sess.u_idx < 72392:
        sess.step_once()
        rel = sess.u_idx - 71022
        if rel == 1185:
            snap_1185 = (len(sess.jp_pads), jc.dump_mutable(jp_gen, g_jp))
        if 1318 <= rel <= 1352:
            p = us_pads[sess.u_idx - 1]
            print(f"CLIP rel={rel} pos={[round(x,1) for x in su.pos]} vel={[round(x,1) for x in su.vel]} fvel={su.fvel:.1f} yaw={su.yaw} act={hex(su.action)} pad=({hex(p.button)},{p.stick_x},{p.stick_y})")

    # Restore to rel=1185 (j=105390, 28c, ACT_FLYING) and test Wing-Cap autopilot!
    jc.restore_mutable(jp_gen, g_jp, snap_1185[1]); sj.refresh_base()
    ms_raw = g_jp.read_memory(jc.JP["gMarioStates"], 0xD0)
    print("At rel=1185: pos=", [round(x,1) for x in sj.pos], "vel=", [round(x,1) for x in sj.vel], "fvel=", round(sj.fvel,1), "yaw=", sj.yaw, "coins=", sj.coins)
    print("  capTimer u16@0xBA=", struct.unpack_from("<H", ms_raw, 0xBA)[0], "@0xBC=", struct.unpack_from("<H", ms_raw, 0xBC)[0], "flags=", hex(sj.flags))

    # Print all Pokeys & coin-like objects at rel=1185!
    objs = read_objs(g_jp)
    for bhv_t, name in [(0x007f9310, "PokeyHead"), (0x007f6e70, "PokeyBody"), (0x007f5380, "YellowCoin"), (0x007f5350, "CoinLine"), (0x007f93d0, "RedCoin?"), (0x007f9420, "Goomba/Fly?"), (0x007f7e20, "Box?"), (0x007f6b30, "FlyGuy?")]:
        pts = [(round(x), round(y), round(z)) for _, b, x, y, z in objs if b == bhv_t]
        if pts:
            print(f"  {name:12s} (0x{bhv_t:08x}): n={len(pts)} {pts}")

    # Test simple Wing-Cap proportional autopilot flying through the 4 Pokeys!
    # Wait: first verify stick_x/stick_y sign in ACT_FLYING!
    for label, sx, sy in [("sx+80", 80, 0), ("sx-80", -80, 0), ("sy+80", 0, 80), ("sy-80", 0, -80)]:
        jc.restore_mutable(jp_gen, g_jp, snap_1185[1]); sj.refresh_base()
        y0, py0 = sj.yaw, sj.pos[1]
        for _ in range(10): g_jp.step_game(GamePad(0, sx, sy))
        print(f"  probe {label}: dyaw={signed16(sj.yaw - y0):+d} dy={sj.pos[1]-py0:+.1f} fvel={sj.fvel:.1f} act={hex(sj.action)}")

if __name__ == "__main__":
    main()
