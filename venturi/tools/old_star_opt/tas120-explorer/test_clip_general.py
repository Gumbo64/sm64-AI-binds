#!/usr/bin/env python3
"""Solve #2 V057 SSL:100c+S6 via fast ground coin-pickup + 2-frame Standing Pyramid Top Clip
+ verbatim 1,179f 7310M L8A2 splice!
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


def world_to_stick(cam_yaw, dx, dz, mag=127.0):
    """Exact SM64 camera->stick: intendedYaw = atan2s(-sy, sx) + cam_yaw."""
    # Note: in SM64, cam_yaw = gCamera->yaw (NOT gLakituState.yaw, though closely aligned).
    # When Mario stands idle, sy=+127 walks in direction cam_yaw + pi; sx=+127 walks in cam_yaw + pi/2?
    # Let us use gCamera->yaw directly! (jc.JP["gCamera"] -> pointer or struct; we use sj.lakitu_yaw calibrated below!)
    cam_rad = (cam_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    world_rad = math.atan2(dx, dz)
    rel = world_rad - (cam_rad + math.pi)
    sy = int(round(mag * math.cos(rel)))
    sx = int(round(-mag * math.sin(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def read_cam_yaw(g):
    # Read gCamera pointer -> s16 yaw at offset 0x06 (or fallback to FastState.lakitu_yaw)
    ptr = struct.unpack_from("<I", g.read_memory(jc.JP["gCamera"], 4), 0)[0]
    if 0x80000000 <= ptr < 0x80800000:
        return struct.unpack_from("<h", g.read_memory(ptr + 6, 2), 0)[0]
    return 0


def walk_step(g, sj, tx, tz, btn=0, mag=127.0):
    mx, _, mz = sj.pos
    cy = sj.lakitu_yaw
    sx, sy = world_to_stick(cy, tx - mx, tz - mz, mag=mag)
    p = GamePad(btn, sx, sy)
    g.step_game(p)
    return p


def try_pyramid_top_clip(jp_gen, g, sj):
    """From Mario standing near (-1951, 1280, -902) on the Pyramid top plateau,
    search over camera-relative stick angles to hit act=0x54e at (-1949, 1280, -930.8)
    and clip straight into L8A2 [0, 5500, 256]!
    Returns list of GamePads if successful, else None.
    """
    snap = jc.dump_mutable(jp_gen, g)
    # First walk gently right to (-1951.1, 1280.0, -902.5) if within 400u
    pre_pads = []
    for k in range(80):
        mx, my, mz = sj.pos
        dx, dz = -1951.1 - mx, -902.5 - mz
        d = math.hypot(dx, dz)
        if d < 12.0 and sj.fvel < 5.0:
            break
        # Gently steer around the S2 star at (-2050, 1200, -580)!
        mag = 127.0 if d > 80 else max(30.0, d * 1.2)
        p = walk_step(g, sj, -1951.1, -902.5, btn=0, mag=mag)
        pre_pads.append(p)
        if sj.action == 0x54e:
            break
    # Settle 5 frames if not yet in 0x54e
    if sj.action != 0x54e:
        for _ in range(6):
            p = GamePad(0, 0, 0)
            g.step_game(p); pre_pads.append(p)

    snap_edge = jc.dump_mutable(jp_gen, g)
    cy = sj.lakitu_yaw
    # Try walking into SE corner (-1949, -930.8) across 16 angles around world direction (+2, -28) -> hit 0x54e -> press A -> drop!
    for ang_deg in range(-75, 95, 10):
        jc.restore_mutable(jp_gen, g, snap_edge); sj.refresh_base()
        rad = math.radians(ang_deg)
        # world dir centered on (-1949 - mx, -931 - mz) rotated by ang_deg
        dx0 = -1949.0 - sj.pos[0]
        dz0 = -931.0 - sj.pos[2]
        if math.hypot(dx0, dz0) < 1.0:
            dx0, dz0 = 2.0, -28.0
        dx = dx0 * math.cos(rad) - dz0 * math.sin(rad)
        dz = dx0 * math.sin(rad) + dz0 * math.cos(rad)
        pads = []
        hit_54e = False
        for k in range(18):
            sx, sy = world_to_stick(sj.lakitu_yaw, dx, dz, mag=96.0)
            p = GamePad(0, sx, sy)
            g.step_game(p); pads.append(p)
            if sj.action == 0x54e and sj.pos[2] < -920.0:
                hit_54e = True
                break
        if not hit_54e:
            continue
        # On the 0x54e frame, test pressing A + stick into corner!
        snap_54e = jc.dump_mutable(jp_gen, g)
        for ang2 in (-30, 0, 30, 60):
            jc.restore_mutable(jp_gen, g, snap_54e); sj.refresh_base()
            rad2 = math.radians(ang2)
            dx2 = dx * math.cos(rad2) - dz * math.sin(rad2)
            dz2 = dx * math.sin(rad2) + dz * math.cos(rad2)
            sx2, sy2 = world_to_stick(sj.lakitu_yaw, dx2, dz2, mag=84.0)
            tail = [GamePad(0x8000, sx2, sy2)]
            g.step_game(tail[0])
            if sj.pos[1] < 1220.0:
                # Clipped under the cap!! Now guide into (-1995, 768, -971) bhvWarp!
                for k2 in range(42):
                    if k2 < 6:
                        sx3, sy3 = world_to_stick(sj.lakitu_yaw, -1995.0 - sj.pos[0], -971.0 - sj.pos[2], mag=127.0)
                        p3 = GamePad(0, sx3, sy3)
                    else:
                        p3 = GamePad(0, 0, 0)
                    g.step_game(p3); tail.append(p3)
                    if sj.level == 8 and sj.area == 2 and sj.pos[1] > 5000.0:
                        return pre_pads + pads + tail
    jc.restore_mutable(jp_gen, g, snap); sj.refresh_base()
    return None


def main():
    sr = json.load(open(os.path.join(BASE, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v57 = sr[57]
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr, jp_v57_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v057.m64"))

    # Quick test 1: Test world_to_stick from standing idle on JP AND test try_pyramid_top_clip from US/JP!
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    # First check from chain/v057.m64 at f=109,929 (57c, on top of Pyramid!) - wait: at f=109929 is Mario already near (-1951, 1280, -902)?
    # Even better: check chain/v057.m64 at f=109,150 (56c, [-1660, 1406, -1213]) and f=109,929 (57c, [-2171, 1668, -1163])!
    for f, p in enumerate(jp_v57_pads[:109960]):
        g.step_game(p)
        if f == 106851:
            snap_106852 = jc.dump_mutable(jp_gen, g)
        if f == 109149:
            snap_109150 = jc.dump_mutable(jp_gen, g)
        if f == 109928:
            snap_109929 = jc.dump_mutable(jp_gen, g)

    # Test standing stick calibration at f=106,852 after landing (15f neutral)
    jc.restore_mutable(jp_gen, g, snap_106852); sj.refresh_base()
    for _ in range(25): g.step_game(GamePad(0, 0, 0))
    snap_land = jc.dump_mutable(jp_gen, g)
    print(f"Landed at { [round(x,1) for x in sj.pos] } act={hex(sj.action)} lakitu_yaw={sj.lakitu_yaw}")
    for name, dx, dz in [("+X", 1000, 0), ("-X", -1000, 0), ("+Z", 0, 1000), ("-Z", 0, -1000)]:
        jc.restore_mutable(jp_gen, g, snap_land); sj.refresh_base()
        x0, _, z0 = sj.pos
        for _ in range(12):
            sx, sy = world_to_stick(sj.lakitu_yaw, dx, dz)
            g.step_game(GamePad(0, sx, sy))
        print(f"  landed want {name}: moved dx={sj.pos[0]-x0:+6.1f} dz={sj.pos[2]-z0:+6.1f}")

    # Test try_pyramid_top_clip right at f=109,929 (57c, [-2171, 1668, -1163])!
    jc.restore_mutable(jp_gen, g, snap_109929); sj.refresh_base()
    print(f"At 109929: c={sj.coins} pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)}")
    # Wait for landing on pyramid top, walk to (-1951, 1280, -902), clip!
    pre = []
    for _ in range(40):
        if sj.pos[1] <= 1285.0 and abs(sj.vel[1]) < 1.0:
            break
        p = walk_step(g, sj, -1951.1, -902.5, btn=0, mag=90.0)
        pre.append(p)
    print(f"  after drop to plateau (+{len(pre)}f): pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)}")
    clip_pads = try_pyramid_top_clip(jp_gen, g, sj)
    if clip_pads is not None:
        print(f"  CLIP FROM 109929 SUCCEEDED IN {len(pre)+len(clip_pads)}f!! L{sj.level}A{sj.area} c={sj.coins} pos={[round(x,1) for x in sj.pos]}")
    else:
        print(f"  clip from 109929 failed, pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)}")

if __name__ == "__main__":
    main()
