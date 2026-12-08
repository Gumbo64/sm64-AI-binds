#!/usr/bin/env python3
"""Inspect 7310M hard visits: TTC (V100..V105), 100c RNG/platforming, and repair divergences."""
import ctypes
import json
import os
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def load_us_m64_pads(path):
    with open(path, "rb") as f:
        data = f.read()
    hdr = data[:0x400]
    raw = data[0x400:]
    n = len(raw) // 4
    pads = []
    for i in range(n):
        b0, b1, sx, sy = raw[4*i:4*i+4]
        btn = (b0 << 8) | b1
        if sx >= 128:
            sx -= 256
        if sy >= 128:
            sy -= 256
        pads.append(GamePad(btn, sx, sy))
    return pads


def read_u16(mem, addr):
    return int.from_bytes(mem[addr:addr+2], "little", signed=False)


def read_s16(mem, addr):
    return int.from_bytes(mem[addr:addr+2], "little", signed=True)


def read_u32(mem, addr):
    return int.from_bytes(mem[addr:addr+4], "little", signed=False)


def read_f32(mem, addr):
    import struct
    return struct.unpack("<f", mem[addr:addr+4])[0]


def inspect_ttc():
    with open(jc.ROUTE_JSON) as f:
        route = json.load(f)
    visits = route["visits"]
    ttc_visits = [v for v in visits if v["level"] == 14]
    print("=== 7310M TTC Visits ===")
    for v in ttc_visits:
        print(f"V{v['visit_idx']:03d} act={v['act']} entry={v['entry_frame']} exit={v['exit_frame']} dur={v['duration']} stars={v['stars_collected']} tech={v.get('tech')}")

    # Replay 7310M through V099 -> V105 on US ROM and inspect castle clock & TTC entry!
    _, pads = jc.load_m64(jc.US_M64)
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    su = jc.FastState(game, jc.US)

    # Fast-forward to frame 119400 (end of V099 RR)
    t_start = 119350
    for i in range(t_start):
        game.step_game(pads[i])
    su.refresh_base()

    last_lv = -1
    prev_c = -1
    prev_rc = -1
    for i in range(t_start, 124400):
        game.step_game(pads[i])
        f = i + 1
        lv = su.level
        ar = su.area
        act = su.act
        ttc_spd = su.ttc_speed
        gt = su.gt
        rng = su.rng
        coins = su.coins
        stars = su.stars
        x, y, z = su.pos
        mact = su.action

        if lv != last_lv or (lv == 14 and f in (119727, 119728, 120306, 120420, 120421, 120422, 121776, 122044, 122159, 122757, 122871, 123346, 123461, 123948, 124063)):
            print(f"f{f:6d} L{lv:2d}A{ar} act={act} ttc_spd={ttc_spd} gt={gt:6d} rng={rng:#06x} pos=({x:7.1f},{y:7.1f},{z:7.1f}) mact={mact:#010x} coins={coins} stars={stars}")
        last_lv = lv

        # Track coin pickups in V101 TTC 100c (120306..121776)
        if 120306 <= f <= 121776:
            if f == 120306:
                prev_c = coins
                prev_rc = su.red_coins
            else:
                rc = su.red_coins
                if coins != prev_c or rc != prev_rc:
                    print(f"  [TTC100c f{f} rel={f-120306:4d}] coins {prev_c}->{coins} (+{coins-prev_c}) rc={rc} gt={gt} rng={rng:#06x} pos=({x:6.1f},{y:6.1f},{z:6.1f}) act={mact:#010x}")
                    prev_c = coins
                    prev_rc = rc


if __name__ == "__main__":
    inspect_ttc()
