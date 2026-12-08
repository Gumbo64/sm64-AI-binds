#!/usr/bin/env python3
"""Fast 1T diagnostic for V057 SSL:100c+S6:
1. Exact coin-by-coin diff between US 7310M and JP chain/v056.m64 throughout L8A1.
2. Exact objects near Mario at rel=485..520 (the -7c gap) and along the ACT_FLYING loop rel=1185..1365.
3. V057 verbatim RNG basin probe: [-15..+15] around us_entry_rng + 100 evenly spaced seeds (coins at L8A2 entry).
"""
import ctypes
import json
import math
import os
import struct
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

def write_u16(game, addr, val):
    jc.write_bytes(game, addr, struct.pack("<H", val & 0xFFFF))

def _rng_step(s):
    if s == 22026: s = 0
    s0 = ((s & 0x00FF) << 8) ^ s
    s = ((s0 & 0x00FF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0x00FF) << 1) ^ s
    s1 = (s0 >> 1) ^ 0xFF80
    return (0 if s1 == 43605 else (s1 ^ 0x1FF4)) & 0xFFFF if (s0 & 1) == 0 else (s1 ^ 0x8180) & 0xFFFF

RNG_INDEX = {}
_s = 0
for _i in range(70000):
    if _s in RNG_INDEX: break
    RNG_INDEX[_s] = _i
    _s = _rng_step(_s)
RNG_CYCLE = len(RNG_INDEX)
RNG_FROM_IDX = {v: k for k, v in RNG_INDEX.items()}

def dump_objects(state, rom_info):
    objs = []
    state.refresh_base()
    pool = rom_info["gObjectPool"]
    raw = ctypes.string_at(state.base + pool, 240 * jc.OBJECT_SIZE)
    for i in range(240):
        off = i * jc.OBJECT_SIZE
        active = struct.unpack_from("<H", raw, off + jc.OBJ_activeFlags)[0]
        if not (active & 1):
            continue
        x, y, z = struct.unpack_from("<fff", raw, off + jc.OBJ_oPosX)
        bhv = struct.unpack_from("<I", raw, off + jc.OBJ_behavior)[0]
        o_action = struct.unpack_from("<I", raw, off + jc.OBJ_oAction)[0]
        o_beh_params = struct.unpack_from("<I", raw, off + jc.OBJ_oBehParams)[0]
        o_interact = struct.unpack_from("<I", raw, off + jc.OBJ_oInteractType)[0]
        objs.append((i, bhv, (x, y, z), o_action, o_beh_params, o_interact))
    return objs

def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))

    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(71022):
        g_us.step_game(us_pads[f])

    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in jp_v56_pads:
        g_jp.step_game(p)

    sess = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56_pads), prev_jp_btn=0, jp_gen=jp_gen)

    entry_u = None
    u_entry_chunks = j_entry_chunks = None
    us_entry_rng = jp_entry_rng = None

    prev_uc, prev_jc = 0, 0
    coin_events = []
    fly_path = []

    while sess.u_idx < 72400:
        sess.step_once()
        rel = sess.u_idx - 71022
        if entry_u is None and su.level == 8 and sj.level == 8:
            entry_u = sess.u_idx
            us_entry_rng = su.rng
            jp_entry_rng = sj.rng
            u_entry_chunks = jc.dump_mutable(us_gen, g_us)
            j_entry_chunks = jc.dump_mutable(jp_gen, g_jp)
            print(f"SSL ActSelect u={entry_u} j={len(sess.jp_pads)} us_rng=0x{us_entry_rng:04x}(idx={RNG_INDEX[us_entry_rng]}) jp_rng=0x{jp_entry_rng:04x}(idx={RNG_INDEX[jp_entry_rng]})")

        if su.coins != prev_uc or sj.coins != prev_jc:
            du = su.coins - prev_uc
            dj = sj.coins - prev_jc
            coin_events.append((rel, sess.u_idx, du, dj, su.coins, sj.coins, [round(x, 1) for x in sj.pos], hex(sj.action)))
            prev_uc, prev_jc = su.coins, sj.coins

        if rel == 488:
            # Inspect nearby objects in US vs JP!
            u_objs = dump_objects(su, jc.US)
            j_objs = dump_objects(sj, jc.JP)
            mx, my, mz = sj.pos
            print(f"\n--- Objects within 1200u of Mario at rel=488 pos={[round(x,1) for x in sj.pos]} ---")
            print("US nearby:")
            for o in u_objs:
                d = math.dist((mx, my, mz), o[2])
                if d < 1200:
                    print(f"  slot={o[0]:3d} bhv=0x{o[1]:08x} pos={[round(v,1) for v in o[2]]} d={d:.0f} act={o[3]} bp=0x{o[4]:08x} int=0x{o[5]:04x}")
            print("JP nearby:")
            for o in j_objs:
                d = math.dist((mx, my, mz), o[2])
                if d < 1200:
                    print(f"  slot={o[0]:3d} bhv=0x{o[1]:08x} pos={[round(v,1) for v in o[2]]} d={d:.0f} act={o[3]} bp=0x{o[4]:08x} int=0x{o[5]:04x}")

        if 1185 <= rel <= 1365:
            fly_path.append((rel, sess.u_idx, sj.pos, sj.action, sj.coins, su.coins))

        if rel == 1200:
            # Dump ALL interactable objects (coins, enemies, pokeys, boxes, etc.) in JP L8A1!
            j_objs = dump_objects(sj, jc.JP)
            print(f"\n--- All JP L8A1 objects with interact!=0 or Pokey/Coin at rel=1200 (total active={len(j_objs)}) ---")
            interesting = []
            for o in j_objs:
                # interact types: 0x10=COIN, 0x08=BOUNCE_TOP, 0x40=HIT_FROM_BELOW, 0x04=GRABBABLE, 0x800=BULLY, 0x8000=DAMAGE
                if o[5] != 0:
                    interesting.append(o)
            # Group by bhv
            by_bhv = {}
            for o in interesting:
                by_bhv.setdefault(o[1], []).append(o)
            for bhv, lst in sorted(by_bhv.items(), key=lambda kv: -len(kv[1])):
                sample = [([round(v, 0) for v in o[2]], hex(o[5])) for o in lst[:8]]
                print(f"  bhv=0x{bhv:08x} count={len(lst):2d} samples={sample}")

        if rel > 400 and su.level == 8 and su.area == 2:
            print(f"\nEntered L8A2 at rel={rel} u={sess.u_idx} j={len(sess.jp_pads)} US_c={su.coins} JP_c={sj.coins} d={su.pos_dist(sj):.2f}")
            break

    print("\n--- Coin Gain Diff Events in L8A1 ---")
    for e in coin_events:
        flag = "  <-- DIFF!" if e[2] != e[3] else ""
        print(f"  rel={e[0]:4d} u={e[1]} dUS={e[2]:+2d} dJP={e[3]:+2d} totUS={e[4]:2d} totJP={e[5]:2d} pos={e[6]} act={e[7]}{flag}")

    # Check closest distance from fly_path to ALL JP objects at rel=1200 with interact in coin/enemy
    print("\n--- RNG Basin Probe for L8A1 Coins at TopHole (u=72392) ---")
    def test_l8a1_seed(seed_val):
        jc.restore_mutable(us_gen, g_us, u_entry_chunks); su.refresh_base()
        jc.restore_mutable(jp_gen, g_jp, j_entry_chunks); sj.refresh_base()
        write_u16(g_jp, jc.JP["gRandomSeed16"], seed_val)
        s2 = jc.LockstepSession(g_us, entry_u, g_jp, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
        while s2.u_idx < 72395:
            s2.step_once()
            if s2.u_idx > 71500 and su.level == 8 and su.area == 2 and sj.level == 8 and sj.area == 2:
                return sj.coins, round(su.pos_dist(sj), 2), True
        return sj.coins, round(su.pos_dist(sj), 2), (sj.level == 8 and sj.area == 2)

    u_idx_rng = RNG_INDEX[us_entry_rng]
    neigh = []
    for delta in range(-15, 16):
        cand = RNG_FROM_IDX[(u_idx_rng + delta) % RNG_CYCLE]
        c, d, in_a2 = test_l8a1_seed(cand)
        if c >= 50 or delta in (-2, -1, 0, 1, 2):
            neigh.append((delta, hex(cand), c, d, in_a2))
    print(f"Neighborhood [-15..+15] around 0x{us_entry_rng:04x} (c>=50 or |d|<=2): {neigh}")

    hist = {}
    high_seeds = []
    for k in range(1, 101):
        cand = RNG_FROM_IDX[(u_idx_rng + k * 647) % RNG_CYCLE]
        c, d, in_a2 = test_l8a1_seed(cand)
        bucket = (c // 5) * 5
        hist[bucket] = hist.get(bucket, 0) + 1
        if c >= 50 and in_a2:
            high_seeds.append((hex(cand), c, d))
    print(f"100 evenly-spaced seeds L8A2 coin histogram (by 5c): {dict(sorted(hist.items()))}")
    print(f"High seeds (>=50c in A2): {len(high_seeds)}/100 -> {high_seeds[:15]}")
    print(f"Total elapsed: {time.time()-t0:.1f}s")

if __name__ == "__main__":
    main()
