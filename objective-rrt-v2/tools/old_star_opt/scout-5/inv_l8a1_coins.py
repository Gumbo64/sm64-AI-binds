#!/usr/bin/env python3
"""Inventory EVERY coin / coin-formation / Pokey / blue-coin in JP L8A1 vs 7310M's flight path (rel=960..1365)."""
import ctypes, math, os, struct, sys
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

def dump_objs(st, rom):
    st.refresh_base()
    raw = ctypes.string_at(st.base + rom["gObjectPool"], 240 * jc.OBJECT_SIZE)
    out = []
    for i in range(240):
        off = i * jc.OBJECT_SIZE
        act = struct.unpack_from("<H", raw, off + jc.OBJ_activeFlags)[0]
        if not (act & 1): continue
        x, y, z = struct.unpack_from("<fff", raw, off + jc.OBJ_oPosX)
        bhv = struct.unpack_from("<I", raw, off + jc.OBJ_behavior)[0]
        oit = struct.unpack_from("<I", raw, off + jc.OBJ_oInteractType)[0]
        obp = struct.unpack_from("<I", raw, off + jc.OBJ_oBehParams)[0]
        oact = struct.unpack_from("<I", raw, off + jc.OBJ_oAction)[0]
        # oDamageOrCoinValue: check offset 0x168 / 0x164 / 0x154? In SM64 oDamageOrCoinValue is field 0x3D -> 0x88 + 0x3D*4 = 0x17C!
        val = struct.unpack_from("<i", raw, off + 0x17C)[0]
        out.append((i, bhv, (x, y, z), oit, obp, oact, val))
    return out

def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(71022): g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in jp_v56: g_jp.step_game(p)
    sess = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56), prev_jp_btn=0, jp_gen=jp_gen)

    fly_pts = []
    objs_300 = None
    objs_1360 = None
    objs_1205 = None
    while sess.u_idx < 72395:
        sess.step_once()
        rel = sess.u_idx - 71022
        if rel == 300:
            objs_300 = dump_objs(sj, jc.JP)
        if 960 <= rel <= 1365:
            fly_pts.append((rel, sj.pos))
        if rel == 1205:
            objs_1205 = dump_objs(sj, jc.JP)
        if rel == 1360:
            objs_1360 = dump_objs(sj, jc.JP)

    # Known JP coin-related behaviors? Let's print ALL distinct behaviors present at rel=300 and rel=1360!
    print("=== ALL JP OBJECTS AT rel=1360 (just before TopHole) grouped by bhv ===")
    by_bhv = {}
    for o in objs_1360:
        by_bhv.setdefault(o[1], []).append(o)
    for bhv, lst in sorted(by_bhv.items(), key=lambda kv: -len(kv[1])):
        # compute closest approach to fly_pts (rel=1185..1360)
        fly_late = [pt for pt in fly_pts if pt[0] >= 1185]
        items = []
        for o in lst:
            b = min(fly_late, key=lambda pt: math.dist(pt[1], o[2]))
            d3 = math.dist(b[1], o[2])
            items.append((o[0], [round(v) for v in o[2]], hex(o[3]), hex(o[4]), o[6], b[0], round(d3)))
        items.sort(key=lambda t: t[6])
        if any(o[3] & 0x10 for o in lst) or bhv in (0x7f5380, 0x7f5460, 0x7f54a0, 0x7f54c0, 0x7f5500, 0x7f8a90, 0x7f9310, 0x7f93d0, 0x7f9420, 0x7f7c90, 0x7f7ff0) or len(lst) <= 10:
            print(f"bhv=0x{bhv:08x} n={len(lst):2d}:")
            for it in items[:10]:
                print(f"  slot={it[0]:3d} pos={it[1]} int={it[2]} bp={it[3]} val={it[4]} near_rel={it[5]} d={it[6]}")

if __name__ == "__main__":
    main()
