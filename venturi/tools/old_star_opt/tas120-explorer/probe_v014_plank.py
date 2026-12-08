#!/usr/bin/env python3
"""Surgical V014 WF:100c+S4 (+354f -> ~+50..+80f, saving ~275..305f!) solver:
At f=19955..19973 in chain/v014.m64, Mario overshoots the y=2560 floating plank at [1578, 2560, 1121]
and misses the Piranha Plant (+5 blue coin at [1277, 2600, 1350]) that US rel=1415..1426 kills via ACT_DIVE!

Strategy:
  1. From f=19945..19972, brake/ground-pound/turn to land cleanly on the y=2560 plank around [1550, 2560, 1120]
     (or walk/jump right onto the Piranha Plant platform [1277, 2600, 1350]!).
  2. Grab RC#8 (93->95c) AND dive/punch/jump-kick the Piranha Plant (95->100c!) at f~19985..20030!
  3. Grab 100c star right there, drop to S4 Red Coin Star [4496, 353, 2470], exit to L6A1 -> Frame-0 verify!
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


def world_to_stick(cam_yaw, dx, dz, mag=127.0):
    cam_rad = (cam_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    world_rad = math.atan2(dx, dz)
    rel = world_rad - (cam_rad + math.pi)
    sy = int(round(mag * math.cos(rel)))
    sx = int(round(-mag * math.sin(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def main():
    sr = json.load(open(os.path.join(BASE, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v14 = sr[14]
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, pre13 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    _, v14_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v014.m64"))
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))

    # Inspect exact floor/platform around f=19950..19978 AND test landing on y=2560!
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for f in range(19950): g.step_game(v14_pads[f])
    snap_19950 = jc.dump_mutable(jp_gen, g)

    # First check what happens if we just ground-pound / brake at f=19960..19972!
    for f_gp in range(19958, 19974, 2):
        jc.restore_mutable(jp_gen, g, snap_19950); sj.refresh_base()
        for f in range(19950, f_gp): g.step_game(v14_pads[f])
        # Hold stick toward (-Z, +X) to brake / land on y=2560 plank, OR press Z to ground pound!
        for mode in ("brake", "gp"):
            jc.restore_mutable(jp_gen, g, snap_19950); sj.refresh_base()
            for f in range(19950, f_gp): g.step_game(v14_pads[f])
            landed = None
            for k in range(25):
                if mode == "gp" and k < 3:
                    p = GamePad(0x2000, 0, 0)
                else:
                    sx, sy = world_to_stick(sj.lakitu_yaw, 1450.0 - sj.pos[0], 1220.0 - sj.pos[2], mag=127.0)
                    p = GamePad(0, sx, sy)
                g.step_game(p)
                if 2550.0 <= sj.pos[1] <= 2610.0 and abs(sj.vel[1]) < 1.0:
                    landed = (f_gp + k + 1, [round(x, 1) for x in sj.pos], hex(sj.action), sj.coins, sj.red_coins)
                    break
            if landed:
                print(f"LANDED on y=2560! f_gp={f_gp} mode={mode} -> {landed}")

    # WAIT A SECOND! Check where US rel=1415..1426 ACTUALLY GOT +5 COINS!
    # Print ALL objects near US Mario at rel=1420..1426!
    g_u = us_gen.create_game(); su = jc.FastState(g_u, jc.US)
    for f in range(18161 + 1414): g_u.step_game(us_pads[f])
    for rel in range(1415, 1428):
        g_u.step_game(us_pads[18161 + rel - 1])
        print(f"US rel={rel} c={su.coins} rc={su.red_coins} pos={[round(x,1) for x in su.pos]} vel={[round(x,1) for x in su.vel]} act={hex(su.action)}")
        if rel in (1420, 1425, 1426):
            raw = g_u.read_memory(jc.US["gObjectPool"], 240 * 0x260)
            mx, my, mz = su.pos
            near = []
            for i in range(240):
                off = i * 0x260
                if struct.unpack_from("<H", raw, off + 0x74)[0] == 0: continue
                bhv = struct.unpack_from("<I", raw, off + 0x20C)[0]
                x, y, z = struct.unpack_from("<fff", raw, off + 0xA0)
                d = math.sqrt((x-mx)**2 + (y-my)**2 + (z-mz)**2)
                if 1.0 < d < 500:
                    near.append((round(d), hex(bhv), (round(x), round(y), round(z))))
            near.sort()
            print("  US near:", near[:6])

if __name__ == "__main__":
    main()
