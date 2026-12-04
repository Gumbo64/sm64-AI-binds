#!/usr/bin/env python3
"""Solve #13 V014 WF:100c+S4 (+354f -> ~+55..+90f, saving ~265..300f!)
by grabbing the missed +5 Piranha Plant blue coin at (1277, 2600, 1350) around f=19960..19985
right after Red Coin #8 (95 -> 100c!), then dropping straight to the S4 Red Coin Star -> L6A1!
"""
import json, math, os, shutil, struct, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer")
PRE_LEN = 18496
US_VISIT_LEN = 1835
OLD_DELTA = 354
OBJ_SIZE = 0x260


def find_blue_coin(g):
    raw = g.read_memory(jc.JP["gObjectPool"], 240 * OBJ_SIZE)
    res = []
    for i in range(240):
        off = i * OBJ_SIZE
        af = struct.unpack_from("<H", raw, off + 0x74)[0]
        if af == 0: continue
        bhv = struct.unpack_from("<I", raw, off + 0x20C)[0]
        x, y, z = struct.unpack_from("<fff", raw, off + 0xA0)
        if abs(x - 1277) < 350 and abs(z - 1350) < 350 and y > 2300:
            res.append((hex(bhv), round(x, 1), round(y, 1), round(z, 1)))
    return res


def main():
    sr = json.load(open(os.path.join(BASE, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v14 = sr[14]
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, pre13 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    _, v14_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v014.m64"))
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))

    # Inspect exact f=19940..19985 in chain/v014.m64 vs US rel=1380..1435!
    g_u = us_gen.create_game(); su = jc.FastState(g_u, jc.US)
    for f in range(18161 + 1375): g_u.step_game(us_pads[f])
    print("=== US rel=1376..1435 ===")
    for rel in range(1376, 1436):
        g_u.step_game(us_pads[18161 + rel - 1])
        if rel % 5 == 0 or rel in (1422, 1425, 1426, 1427):
            p = us_pads[18161 + rel - 1]
            print(f"  US rel={rel} c={su.coins} rc={su.red_coins} st={su.stars} pos={[round(x,1) for x in su.pos]} act={hex(su.action)} pad=({hex(p.button)},{p.stick_x},{p.stick_y})")

    g_j = jp_gen.create_game(); sj = jc.FastState(g_j, jc.JP)
    for f in range(19938): g_j.step_game(v14_pads[f])
    print("=== JP chain/v014 f=19939..19990 ===")
    snap_19940 = None
    for f in range(19939, 19991):
        g_j.step_game(v14_pads[f - 1])
        if f == 19940:
            snap_19940 = jc.dump_mutable(jp_gen, g_j)
        if f % 5 == 0 or f in (19940, 19973, 19974, 19975, 19976, 19977, 19978):
            p = v14_pads[f - 1]
            print(f"  JP f={f} (jrel={f-18496}) c={sj.coins} rc={sj.red_coins} st={sj.stars} pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)} pad=({hex(p.button)},{p.stick_x},{p.stick_y})")

    # Wait: WHY did chain/v014.m64 miss (1277, 2600, 1350) at f=19975?
    # Look at US rel=1422..1426 vs JP f=19975: at f=19975, Mario had JUST collected RC#8 (which spawns the Red Coin Star cutscene/time-stop?),
    # OR the Piranha Plant blue coin at (1277, 2600, 1350) was ALREADY SPAWNED (0x7f6e70) — Mario just jumped slightly too early/east!
    # Quick search over stick overrides from f=19955..19990 to grab RC#8 (95c) AND Blue Coin (100c) AND 100c star!
    jc.restore_mutable(jp_gen, g_j, snap_19940); sj.refresh_base()
    for f in range(19940, 19956): g_j.step_game(v14_pads[f])
    snap_19956 = jc.dump_mutable(jp_gen, g_j)

    hits = []
    # Try simple 2-segment stick/jump sweep from f=19956 (35 frames) to hit coins==100 AND rc==8!
    for s1_len in (8, 12, 16, 20):
        for sx1 in (-127, -80, -40, 0, 40, 80, 127):
            for sy1 in (-127, -60, 0, 60, 127):
                for btn1 in (0, 0x8000, 0x4000):
                    jc.restore_mutable(jp_gen, g_j, snap_19956); sj.refresh_base()
                    seq = []
                    for k in range(36):
                        if k < s1_len:
                            p = GamePad(btn1 if k < 3 else 0, sx1, sy1)
                        else:
                            # steer toward (1277, 2600, 1350) using US pad or neutral
                            p = v14_pads[19956 + k]
                        g_j.step_game(p); seq.append(p)
                        if sj.coins >= 100 and sj.red_coins == 8:
                            hits.append((19956 + k + 1, sj.stars, [round(x, 1) for x in sj.pos], s1_len, sx1, sy1, hex(btn1)))
                            break
    hits.sort()
    print(f"Quick 100c+8rc hits from f=19956: {len(hits)} hits! top 5={hits[:5]}")

if __name__ == "__main__":
    main()
