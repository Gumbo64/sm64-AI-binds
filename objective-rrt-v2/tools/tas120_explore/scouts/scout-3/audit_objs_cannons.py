#!/usr/bin/env python3
"""Audit live JP objects + CannonFire::aimed math in RR (15.1) and WMotR (31.1)."""
import math
import os
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
from sm64_binds import SM64GameGenerator
import jp_core as C

SCOUT_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/tas120_explore/scouts/scout-3"
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)


def read_u32(mem, addr):
    return int.from_bytes(mem[addr:addr+4], "little")


def read_i32(mem, addr):
    return int.from_bytes(mem[addr:addr+4], "little", signed=True)


def read_f32(mem, addr):
    import struct
    return struct.unpack("<f", mem[addr:addr+4])[0]


def check_cannon(name, cannon_pos, base_yaw, target):
    # cannon_aim_yaw for action 0|4: (yaw + 16305).rem_euclid(65536)
    aim_yaw = (base_yaw + 16305) % 65536
    dx = target[0] - cannon_pos[0]
    dz = target[2] - cannon_pos[2]
    want = int(round(math.atan2(dx, dz) * 65536.0 / (2.0 * math.pi))) & 0xFFFF
    diff = ((want - aim_yaw + 32768) % 65536) - 32768
    if abs(diff) > 0x4000:
        print(f"  [CANNON FAIL YAW] {name}: cannon={cannon_pos} base_yaw={base_yaw} aim_yaw={aim_yaw} want={want} diff={diff} (|diff| > 16384!)")
        return
    yaw = aim_yaw + diff
    to_rad = 2.0 * math.pi / 65536.0
    y = yaw * to_rad
    best_miss = 1e9
    best_p = 0
    for p_u16 in range(0, 0x38E4, 16):
        p = p_u16 * to_rad
        pos = [
            cannon_pos[0] + 120.0 * math.cos(p) * math.sin(y),
            cannon_pos[1] + 350.0 + 120.0 * math.sin(p),
            cannon_pos[2] + 120.0 * math.cos(p) * math.cos(y),
        ]
        fv = 100.0 * math.cos(p)
        vy = 100.0 * math.sin(p)
        m = math.dist(pos, target)
        for _ in range(600):
            pos[0] += fv * math.sin(y)
            pos[1] += vy
            pos[2] += fv * math.cos(y)
            vy = max(vy - 1.0, -75.0)
            d = math.dist(pos, target)
            if d < m:
                m = d
            if pos[1] < target[1] - 3000.0:
                break
        if m < best_miss:
            best_miss = m
            best_p = p_u16
    status = "PASS" if best_miss <= 300.0 else "FAIL(>300)"
    print(f"  [CANNON {status}] {name}: cannon=({cannon_pos[0]:.0f},{cannon_pos[1]:.0f},{cannon_pos[2]:.0f}) base_yaw={base_yaw} aim_yaw={aim_yaw} want={want} diff={diff} pitch=0x{best_p:04x}({best_p*360/65536:.1f}d) miss={best_miss:.1f}")


def inspect_scene(m64_path, label, cannon_targets):
    _, pads = C.load_m64(m64_path)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    objs = C.scan_jp_objects(sj)
    print(f"\n=== {label} (lvl={sj.level}.{sj.area} stars={sj.stars} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) objs={len(objs)}) ===")
    keywords = ("cannon", "bobomb", "star", "redcoin", "exclamation", "swing", "carpet", "platform", "switch", "blue")
    for o in objs:
        # Handle dict or object
        if isinstance(o, dict):
            nm = str(o.get("name", o.get("bhv", "")))
            low = nm.lower()
            if any(k in low for k in keywords):
                print(" ", o)
        else:
            print(" ", o)

    # Also read raw cannon yaw / beh_params directly from object pool if CannonClosed or Cannon exists
    # Let's check what fields scan_jp_objects returns
    if objs and isinstance(objs[0], dict):
        for o in objs:
            nm = str(o.get("name", o.get("bhv", "")))
            if "Cannon" in nm:
                pos = o.get("pos", [0, 0, 0])
                bp = o.get("beh_params", 0)
                base_yaw = ((bp >> 16) & 0xFF) << 8
                print(f"  Found {nm} pos={pos} beh_params=0x{bp:08x} base_yaw_from_bp={base_yaw}")
                for tname, tpos in cannon_targets:
                    check_cannon(tname, pos, base_yaw, tpos)


inspect_scene(
    os.path.join(SCOUT_DIR, "seed_rr_s6_entry.m64"),
    "RR Entry (15.1)",
    [
        ("rr_box_6", [5000.0, 4100.0, 4440.0]),
        ("rr_cruiser", [1450.0, 3400.0, -2352.0]),
        ("rr_house", [-4200.0, 6700.0, -4450.0]),
    ],
)
inspect_scene(
    os.path.join(SCOUT_DIR, "seed_wmotr.m64"),
    "WMotR Entry (31.1)",
    [
        ("wmotr_center", [-160.0, 1950.0, -470.0]),
        ("wmotr_high", [-2700.0, 4800.0, -4400.0]),
    ],
)
