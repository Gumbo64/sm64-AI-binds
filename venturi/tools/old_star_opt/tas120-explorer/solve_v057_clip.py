#!/usr/bin/env python3
"""Solve #2 V057 SSL:100c+S6 via fast ground coin-pickup + 2-frame Standing Pyramid Top Clip
+ verbatim 1,179f 7310M L8A2 splice!

Starting from chain/v057.m64[:106851] (52c, pos=[-5861, 93, -820], +2,646f after v056):
  1. Grab nearby coins -> >=57c (using live gObjectPool yellow coins + Pyramid ledge coins)
  2. Climb Pyramid to top plateau (-1951, 1280, -902) (avoiding S2 star at (-2050, 1200, -580))
  3. Execute 2-frame Standing Pyramid Top Clip (into (-1949, 1280, -930.8) act=0x54e -> A -> y=1180 -> L8A2 [0, 5500, 256])
  4. Splice verbatim 7310M L8A2 LockstepSession (1,179f -> 100c + SSL:S6, cs_ssl=0x75, 63*, L6A3, d=0.00u)
  5. Strict Frame-0 JP WASM verification!
"""
import json, math, os, shutil, struct, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer")
PRE_LEN = 104205
US_VISIT_LEN = 2536
OBJ_SIZE = 0x260


def world_to_stick(lakitu_yaw, dx, dz, mag=127.0):
    """Convert desired world (dx, dz) into SM64 controller (sx, sy) given camera lakitu_yaw."""
    # In SM64, intendedYaw = atan2(-stick_y, stick_x) + cam_yaw (with +Z = 0, +X = +pi/2)
    # Specifically: stick_y > 0 walks AWAY from camera (forward = cam_yaw + pi),
    # stick_x > 0 walks RIGHT of camera (cam_yaw + pi/2).
    cam_rad = (lakitu_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    # Forward unit vector (sy=+127): (-sin(cam), -cos(cam))? Let us check standard SM64 formula:
    # SM64: intendedYaw = atan2s(-stick_y, stick_x) + gCamera->yaw
    # So world_yaw = atan2(dx, dz) -> rel = world_yaw - cam_rad
    # atan2s(-sy, sx) = atan2(sx, -sy) = rel -> sx = mag * sin(rel), -sy = mag * cos(rel) => sy = -mag * cos(rel)!
    world_rad = math.atan2(dx, dz)
    rel = world_rad - cam_rad
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def read_yellow_coins(g):
    raw = g.read_memory(jc.JP["gObjectPool"], 240 * OBJ_SIZE)
    coins = []
    for i in range(240):
        off = i * OBJ_SIZE
        af = struct.unpack_from("<H", raw, off + 0x74)[0]
        if af == 0: continue
        bhv = struct.unpack_from("<I", raw, off + 0x20C)[0]
        if bhv in (0x007f5380, 0x007f5460, 0x007f54a0):
            x, y, z = struct.unpack_from("<fff", raw, off + 0xA0)
            coins.append((x, y, z))
    return coins


def walk_to(g, sj, pads_out, tx, tz, tol=60.0, max_f=300, jump_if_stuck=True, jump_every=0, stop_if_coins=999):
    """Simple camera-aware ground walker/jumper toward (tx, tz)."""
    prev_pos = sj.pos
    stuck = 0
    for k in range(max_f):
        if sj.coins >= stop_if_coins:
            return True
        mx, my, mz = sj.pos
        dx, dz = tx - mx, tz - mz
        d = math.hypot(dx, dz)
        if d <= tol:
            return True
        # Avoid S2 star at (-2050, 1200, -580) if near y>1000!
        sx, sy = world_to_stick(sj.lakitu_yaw, dx, dz, mag=127.0 if d > 120 else 65.0)
        btn = 0
        if jump_every and (k % jump_every == 0) and sj.vel[1] == 0.0:
            btn = 0x8000
        elif jump_if_stuck and stuck >= 6:
            btn = 0x8000
            stuck = 0
        # Also jump when climbing slopes if vy <= 0 and speed low
        if math.hypot(mx - prev_pos[0], mz - prev_pos[2]) < 5.0:
            stuck += 1
        else:
            stuck = 0
        prev_pos = sj.pos
        p = GamePad(btn, sx, sy)
        g.step_game(p)
        pads_out.append(p)
    return False


def main():
    sr = json.load(open(os.path.join(BASE, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr, jp_v57_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v057.m64"))

    # First verify world_to_stick sign on JP f=106851!
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for p in jp_v57_pads[:106851]: g.step_game(p)
    snap = jc.dump_mutable(jp_gen, g)
    print(f"Start f=106851: c={sj.coins} pos={[round(x,1) for x in sj.pos]} lakitu_yaw={sj.lakitu_yaw} act={hex(sj.action)}")
    coins = read_yellow_coins(g)
    print("Nearby yellow coins at 106851:", [(round(x), round(y), round(z)) for x, y, z in coins])

    # Sanity check world_to_stick moving toward +X (+1000, 0)
    sx, sy = world_to_stick(sj.lakitu_yaw, 1000.0, 0.0)
    x0, _, z0 = sj.pos
    for _ in range(12): g.step_game(GamePad(0, sx, sy))
    print(f"Stick sign check want +X: pad=({sx},{sy}) -> dx={sj.pos[0]-x0:+.1f} dz={sj.pos[2]-z0:+.1f}")

    # Restore to f=106851 and route:
    # 1. Grab the 3 coins right next to Mario around (-5920, 72, -920) & (-5913, 72, -752) -> 54..55c
    # 2. Walk to Pyramid north ledge (-2290, 768, -2180) -> (-2130, 768, -2180) -> (-1970, 768, -2180) -> 57..58c!
    # 3. Walk up to Pyramid top plateau (-1951, 1280, -902)!
    jc.restore_mutable(jp_gen, g, snap); sj.refresh_base()
    out_pads = list(jp_v57_pads[:106851])

    # Step 1: grab local coins around (-5920, -760) & (-5920, -920)
    for tx, tz in [(-5915, -760), (-5920, -920)]:
        walk_to(g, sj, out_pads, tx, tz, tol=35.0, max_f=80)
    print(f"After local coins: f={len(out_pads)} c={sj.coins} pos={[round(x,1) for x in sj.pos]}")

    # Check if we need more coins or can head straight to Pyramid north ledge!
    # Wait: let us inspect Pyramid path in chain/v057.m64 around f=108900..109929!
    # Let us print waypoints from chain/v057.m64 where Mario climbed from ground -> (-2373, 768, -2185) -> (-2171, 1668, -1163)!
    g2 = jp_gen.create_game(); sj2 = jc.FastState(g2, jc.JP)
    for f, p in enumerate(jp_v57_pads[:110000]):
        g2.step_game(p)
        if 108700 <= f <= 109950 and f % 50 == 0:
            print(f"  v57 climb ref f={f}: c={sj2.coins} pos={[round(x) for x in sj2.pos]}")

if __name__ == "__main__":
    main()
