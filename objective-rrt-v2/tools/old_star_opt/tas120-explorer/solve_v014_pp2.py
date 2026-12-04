#!/usr/bin/env python3
"""CRUSH #13 V014 WF:100c+S4 (+354f -> ~+40..+80f, saving ~275..315f!):
At f=19958 in chain/v014.m64 (93c, 7rc, [1586, 2560, 690]), Mario only missed the
Piranha Plant (+5 blue coin) at (1225, 2560, 1465) — 126u past Red Coin #8 (1277, 2600, 1350)!

1. Verify Piranha Plant at (1225, 2560, 1465) is alive at f=19958!
2. Steer Mario from f=19958 -> RC#8 (1277, 2600, 1350) + Piranha Plant (1225, 2560, 1465) -> 100c+8rc!
3. Grab 100c star + drop to S4 Red Coin Star [4496, 353, 2470] -> clean L6A1 exit -> Frame-0 verify!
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


def world_to_stick(cam_yaw, dx, dz, mag=127.0):
    cam_rad = (cam_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    world_rad = math.atan2(dx, dz)
    rel = world_rad - (cam_rad + math.pi)
    sy = int(round(mag * math.cos(rel)))
    sx = int(round(-mag * math.sin(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def find_near(g, tx, ty, tz, r=400):
    raw = g.read_memory(jc.JP["gObjectPool"], 240 * OBJ_SIZE)
    out = []
    for i in range(240):
        off = i * OBJ_SIZE
        if struct.unpack_from("<H", raw, off + 0x74)[0] == 0: continue
        bhv = struct.unpack_from("<I", raw, off + 0x20C)[0]
        x, y, z = struct.unpack_from("<fff", raw, off + 0xA0)
        d = math.sqrt((x-tx)**2 + (y-ty)**2 + (z-tz)**2)
        if d < r:
            out.append((round(d), hex(bhv), (round(x), round(y), round(z))))
    out.sort()
    return out


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, pre13 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    _, v14_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v014.m64"))
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))

    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for f in range(19958): g.step_game(v14_pads[f])
    print("At f=19958:", [round(x,1) for x in sj.pos], "c=", sj.coins, "rc=", sj.red_coins, "act=", hex(sj.action))
    print("Objects near (1225, 2560, 1465):", find_near(g, 1225, 2560, 1465, 300))

    # Also check f=19960..19978 in chain/v014.m64: WHY wasn't (1225, 2560, 1465) collected?
    # Let us print Mario's distance to (1225, 2560, 1465) and (1277, 2600, 1350) at f=19970..19982!
    snap_19958 = jc.dump_mutable(jp_gen, g)
    for f in range(19958, 19982):
        g.step_game(v14_pads[f])
        d_pp = math.sqrt((sj.pos[0]-1225)**2 + (sj.pos[1]-2560)**2 + (sj.pos[2]-1465)**2)
        if f >= 19970:
            print(f"  base f={f+1} c={sj.coins} rc={sj.red_coins} d_pp={d_pp:5.1f} pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)}")

    # Now test landing at f=19958 (using 1f brake/neutral) -> walking/jumping/diving straight onto (1225, 2560, 1465) + (1277, 2600, 1350)!
    # Remember: at f=19958 Mario is at [1586, 2560, 690] in ACT_DIVE_SLIDE / landing on the y=2560 bridge!
    # Wait: let us check f=19958..19995 across a clean grid of (f_div, jump_f, dive_f, aim_x, aim_z)!
    best = None
    for f_div in range(19952, 19974, 2):
        jc.restore_mutable(jp_gen, g, snap_19958); sj.refresh_base()
        # replay from 19950 if needed
        if f_div < 19958:
            continue
        for f in range(19958, f_div): g.step_game(v14_pads[f])
        s0 = jc.dump_mutable(jp_gen, g)
        for mode in ("dive_pp", "land_walk_pp", "jump_kick_pp"):
            for k_act in range(0, 26, 2):
                for aim_x, aim_z in [(1225, 1465), (1260, 1400), (1300, 1380), (1180, 1500)]:
                    jc.restore_mutable(jp_gen, g, s0); sj.refresh_base()
                    seq = []
                    for k in range(55):
                        tx, tz = (aim_x, aim_z) if (sj.coins < 98) else (1277.0, 1350.0)
                        if sj.red_coins < 8 and k < 12:
                            tx, tz = (1277.0 + aim_x) * 0.5, (1350.0 + aim_z) * 0.5
                        sx, sy = world_to_stick(sj.lakitu_yaw, tx - sj.pos[0], tz - sj.pos[2])
                        btn = 0
                        if mode == "dive_pp":
                            if k_act <= k < k_act + 3: btn = 0x4000
                        elif mode == "jump_kick_pp":
                            if k == k_act: btn = 0x8000
                            elif k_act + 4 <= k < k_act + 7: btn = 0x4000
                        else:
                            if k == k_act or k == k_act + 14: btn = 0x8000
                            elif k == k_act + 20: btn = 0x4000
                        p = GamePad(btn, sx, sy)
                        g.step_game(p); seq.append(p)
                        if sj.coins >= 100 and sj.red_coins == 8:
                            cf = f_div + k + 1
                            if best is None or cf < best[0]:
                                best = (cf, f_div, mode, k_act, (aim_x, aim_z), [round(x, 1) for x in sj.pos], list(v14_pads[:f_div]) + seq)
                            break
                        if sj.pos[1] < 2100.0:
                            break
    if best is None:
        print("No hit from 19958..19972 — check what object is at (1225, 2560, 1465)!")
    else:
        print(f"BOOM!! HIT 100c+8rc AT f={best[0]} (vs old 20158 -> -{20158-best[0]}f!!) info={best[1:6]}")
        # Save intermediate 100c+8rc seed so we can finish S4 + L6A1 cleanly!
        tmp100 = os.path.join(OUT_ROOT, "_tmp_v014_100c_8rc.m64")
        jc.save_m64(tmp100, hdr_jp, best[6])
        print("Saved", tmp100, "len=", len(best[6]))

if __name__ == "__main__":
    main()
