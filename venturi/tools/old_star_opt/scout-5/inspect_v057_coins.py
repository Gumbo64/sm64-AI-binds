#!/usr/bin/env python3
"""Map ALL coins, Pokeys, and coin-dropping enemies in JP L8A1 during V057:
- What causes the 9c at rel=489..512 on US vs 2c on JP?
- Where are ALL 4 Pokeys (+ any other uncollected yellow/red/blue coins) during rel=960..1360?
- How far is each uncollected coin/Pokey from US 7310M's ACT_FLYING path (rel=960..1360)?
"""
import ctypes, math, os, struct, sys
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

def dump_all_objs(state, rom_info):
    state.refresh_base()
    pool = rom_info["gObjectPool"]
    raw = ctypes.string_at(state.base + pool, 240 * jc.OBJECT_SIZE)
    out = []
    for i in range(240):
        off = i * jc.OBJECT_SIZE
        active = struct.unpack_from("<H", raw, off + jc.OBJ_activeFlags)[0]
        if not (active & 1): continue
        x, y, z = struct.unpack_from("<fff", raw, off + jc.OBJ_oPosX)
        bhv = struct.unpack_from("<I", raw, off + jc.OBJ_behavior)[0]
        o_int = struct.unpack_from("<I", raw, off + jc.OBJ_oInteractType)[0]
        o_dmg = struct.unpack_from("<I", raw, off + 0x138)[0] # oDamageOrCoinValue! (0x138 in SM64?)
        o_bp = struct.unpack_from("<I", raw, off + jc.OBJ_oBehParams)[0]
        o_act = struct.unpack_from("<I", raw, off + jc.OBJ_oAction)[0]
        out.append((i, bhv, (x, y, z), o_int, o_dmg, o_bp, o_act))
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

    # Track Mario flight path rel=960..1365
    fly_pts = []
    objs_at_1200 = None
    objs_at_960 = None

    while sess.u_idx < 72395:
        sess.step_once()
        rel = sess.u_idx - 71022

        if rel in (460, 480, 488, 505):
            print(f"\n=== rel={rel} u={sess.u_idx} Mario={[round(x,1) for x in sj.pos]} US_c={su.coins} JP_c={sj.coins} ===")
            for o in dump_all_objs(sj, jc.JP):
                if math.dist(sj.pos, o[2]) < 1300 and (o[3] != 0 or o[1] in (0x7f6e70, 0x7f9310, 0x7f5380, 0x7f7b70, 0x7f7ff0)):
                    print(f"  JP slot={o[0]:3d} bhv=0x{o[1]:08x} pos={[round(v,1) for v in o[2]]} d={math.dist(sj.pos,o[2]):.0f} int=0x{o[3]:x} dmg={o[4]} act={o[6]}")

        if rel == 960:
            objs_at_960 = dump_all_objs(sj, jc.JP)
        if 960 <= rel <= 1365:
            fv = jc.read_f32(sj.base, sj.A["gMarioStates"] + jc.MARIO_forwardVel)
            fly_pts.append((rel, sess.u_idx, sj.pos, fv, sj.action))
        if rel == 1200:
            objs_at_1200 = dump_all_objs(sj, jc.JP)

        if rel in (1206, 1227, 1276, 1292):
            fv = jc.read_f32(sj.base, sj.A["gMarioStates"] + jc.MARIO_forwardVel)
            print(f"\n=== POKEY FRAME rel={rel} u={sess.u_idx} Mario={[round(x,1) for x in sj.pos]} fv={fv:.1f} ===")
            u_objs = dump_all_objs(su, jc.US)
            j_objs = dump_all_objs(sj, jc.JP)
            for tag, lst in [("US", u_objs), ("JP", j_objs)]:
                near = [o for o in lst if math.dist(sj.pos, o[2]) < 2000 and (o[3] & 0x10 or o[1] in (0x7f6e70, 0x7f9310, 0x7f95c0, 0x7fa050))]
                near.sort(key=lambda o: math.dist(sj.pos, o[2]))
                for o in near[:6]:
                    print(f"  {tag} slot={o[0]:3d} bhv=0x{o[1]:08x} pos={[round(v,1) for v in o[2]]} d={math.dist(sj.pos,o[2]):.0f} int=0x{o[3]:x} dmg={o[4]} act={o[6]}")

    # Check ALL coins (int & 0x10) and Pokeys/Spindrifts/FlyGuys/Goombas alive at rel=1200 and their closest approach to fly_pts!
    print("\n=== ALL JP COIN OBJECTS (int & 0x10) ALIVE AT rel=1200 & CLOSEST FLY_PT (rel=960..1365) ===")
    for o in objs_at_1200:
        if o[3] & 0x10:
            best = min(fly_pts, key=lambda pt: math.dist(pt[2], o[2]))
            d3 = math.dist(best[2], o[2])
            dxz = math.hypot(best[2][0]-o[2][0], best[2][2]-o[2][2])
            print(f"  slot={o[0]:3d} bhv=0x{o[1]:08x} pos={[round(v,1) for v in o[2]]} dmg={o[4]} closest_rel={best[0]} d3={d3:.0f} dxz={dxz:.0f} mario_y={best[2][1]:.0f}")

    print("\n=== ALL JP COIN OBJECTS (int & 0x10) ALIVE AT rel=960 & CLOSEST FLY_PT (rel=960..1365) ===")
    coins_960 = [o for o in objs_at_960 if o[3] & 0x10]
    print(f"Total active coin objects at rel=960: {len(coins_960)}")
    for o in sorted(coins_960, key=lambda o: min(math.dist(pt[2], o[2]) for pt in fly_pts)):
        best = min(fly_pts, key=lambda pt: math.dist(pt[2], o[2]))
        d3 = math.dist(best[2], o[2])
        dxz = math.hypot(best[2][0]-o[2][0], best[2][2]-o[2][2])
        if d3 < 2500:
            print(f"  slot={o[0]:3d} bhv=0x{o[1]:08x} pos={[round(v,1) for v in o[2]]} dmg={o[4]} closest_rel={best[0]} d3={d3:.0f} dxz={dxz:.0f} mario_y={best[2][1]:.0f}")

    print("\n=== ALL JP POKEYS / ENEMIES (int!=0) AT rel=1200 ===")
    for o in objs_at_1200:
        if o[1] in (0x7f6e70, 0x7f9310, 0x7f7ff0, 0x7f93d0, 0x7f9420):
            best = min(fly_pts, key=lambda pt: math.dist(pt[2], o[2]))
            d3 = math.dist(best[2], o[2])
            print(f"  slot={o[0]:3d} bhv=0x{o[1]:08x} pos={[round(v,1) for v in o[2]]} int=0x{o[3]:x} closest_rel={best[0]} d3={d3:.0f}")

if __name__ == "__main__":
    main()
