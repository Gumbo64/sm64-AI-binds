#!/usr/bin/env python3
"""1T (nice -n 10) Build real zero-RAM-edit Inside-MGR seed (c=70) from seed_v2_l4idle_c58:
  East Tilter -> East Yard -> kill obj[78] (+5c) -> kill obj[80] (+5c) -> East Fence backflip-wallkick
  -> grab obj[36] Red (+2c -> c=70!) -> Open East Pit -> Basement -> open East MGR Door obj[2] -> Inside MGR!
Also tests direct (no obj[80]) timing from East Tilter -> Inside MGR to measure exact +7c bridge cost vs US 155f!
"""
from __future__ import annotations

import ctypes
import math
import os
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

A, B, Z = 0x8000, 0x4000, 0x2000
OBJ_POOL = C.JP["gObjectPool"]
OBJ_SIZE = 0x260


def stick_toward(sj, tx: float, tz: float, mag: int = 127) -> tuple[int, int]:
    dx = tx - sj.pos[0]
    dz = tz - sj.pos[2]
    world_ang = math.atan2(dx, dz)
    cam_yaw = C.read_i16(sj.base, C.JP["gLakituState"] + C.LAKITU_yaw) * math.pi / 32768.0
    rel = world_ang - cam_yaw
    return max(-128, min(127, int(round(math.sin(rel) * mag)))), max(-128, min(127, int(round(-math.cos(rel) * mag))))


def read_obj(sj, idx: int):
    addr = sj.base + OBJ_POOL + idx * OBJ_SIZE
    return (
        ctypes.c_float.from_address(addr + 0xA0).value,
        ctypes.c_float.from_address(addr + 0xA4).value,
        ctypes.c_float.from_address(addr + 0xA8).value,
        ctypes.c_int32.from_address(addr + 0x14C).value,
    )


def kill_boo_gp(gj, sj, pads, boo_idx: int, coin_idx: int, target_c: int, max_f: int = 120) -> bool:
    for f in range(max_f):
        if sj.coins >= target_c:
            return True
        bx, by, bz, ba = read_obj(sj, boo_idx)
        if ba >= 3:
            cx, cy, cz, _ = read_obj(sj, coin_idx)
            sx, sy = stick_toward(sj, cx, cz, 127)
            p = GamePad(0, sx, sy)
        else:
            d = math.hypot(bx - sj.pos[0], bz - sj.pos[2])
            sx, sy = stick_toward(sj, bx, bz, 127)
            if d < 160 and sj.pos[1] < 10.0 and sj.action not in (0x018008a9, 0x008008a9):
                p = GamePad(A, sx, sy)
            elif sj.pos[1] > 75.0 and d < 140:
                p = GamePad(Z, 0, 0)
            else:
                p = GamePad(0, sx, sy)
        gj.step_game(p); pads.append(p)
    return sj.coins >= target_c


def cross_fence_to_mgr(gj, sj, pads, us_gen, us_all) -> bool:
    """From East Yard solid ground (y=0), walk to (3283, 0, 2342), crouch-backflip-wallkick over East Fence,
    grab Red Coin obj[36] (2856, 50, 2144), fall down Open East Pit -> Basement -> open East MGR Door obj[2]!"""
    # Step 1: Walk to (3290, 0, 2342) and come to ACT_IDLE / slow walk
    for _ in range(90):
        d = math.hypot(sj.pos[0] - 3290.0, sj.pos[2] - 2342.0)
        if d < 12.0 and abs(sj.pos[1]) < 2.0:
            break
        sx, sy = stick_toward(sj, 3290.0, 2342.0, min(127, max(45, int(d * 2.5))))
        p = GamePad(0, sx, sy); gj.step_game(p); pads.append(p)
    # Face EAST (+x = 3500, z = 2400) for 4 frames, then CROUCH (Z) + BACKFLIP (Z|A) WEST toward (2856, 2144)!
    for _ in range(5):
        sx, sy = stick_toward(sj, 3550.0, 2450.0, 90)
        p = GamePad(0, sx, sy); gj.step_game(p); pads.append(p)
    # Stop + Crouch + Backflip!
    for _ in range(5):
        p = GamePad(Z, 0, 0); gj.step_game(p); pads.append(p)
    sx, sy = stick_toward(sj, 2856.0, 2144.0, 127)
    p = GamePad(Z | A, sx, sy); gj.step_game(p); pads.append(p)
    # Fly WEST over East Fence -> grab Red Coin obj[36] (2856, 50, 2144) -> drop down Open East Pit (2860, -11, 2009)!
    # If Mario hits the fence/wall, press A to wall-kick!
    for f in range(55):
        if sj.pos[1] < -200.0:
            break
        tx, tz = (2856.0, 2144.0) if sj.pos[0] > 2860.0 else (2840.0, 1950.0)
        sx, sy = stick_toward(sj, tx, tz, 127)
        btn = A if (sj.action == 0x01000886 or sj.action == 0x00000886) else 0
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    if sj.pos[1] >= -200.0:
        print(f"  Fence cross check: M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:08x} c={sj.coins}")
        # Try 1 more jump/dive over fence toward (2856, 2144) if landed on top or short!
        for f in range(55):
            if sj.pos[1] < -200.0: break
            sx, sy = stick_toward(sj, 2856.0, 2144.0, 127)
            btn = A if (f % 15 == 2 and sj.pos[1] < 20.0) else 0
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    if sj.pos[1] >= -200.0:
        return False

    # Step 2: Falling down Open East Pit! Steer toward Basement floor (2115, -2427, 868) -> East MGR Door (1587, -2457, 205)!
    for f in range(130):
        if sj.pos[1] < -2400.0 and sj.pos[0] < 1300.0:
            return True
        if sj.pos[1] > -2200.0:
            # Falling in pit: steer toward (2200, 1000) so we avoid the water moat at x>2700!
            sx, sy = stick_toward(sj, 2050.0, 800.0, 127)
            btn = B if (sj.pos[1] < -1400.0 and sj.pos[1] > -1600.0 and sj.action != 0x0188088a) else 0
        else:
            # On Basement floor (y=-2457): run straight into East MGR Door (1587, -2457, 205)!
            # Keep z near 205 and push into x=1587 (door opens automatically on push!)
            if sj.pos[0] > 1750.0:
                sx, sy = stick_toward(sj, 1660.0, 205.0, 127)
                btn = A if (sj.action in (0x00880456, 0x00000479)) else 0
            else:
                sx, sy = stick_toward(sj, 1450.0, 200.0, 127)
                btn = 0
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    return sj.pos[1] < -2400.0 and sj.pos[0] < 1300.0


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    _, us_all = C.load_m64(C.US_M64)
    hdr_jp, p_seed = C.load_m64(os.path.join(BASE, "runs/old_star_opt/scout-3/v027_bbh_100c/seed_v2_l4idle_c58_ef+92_w0+2gp+w20.m64"))
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in p_seed: gj.step_game(p)
    c0 = sj.coins
    pads = []
    # 1. East Tilter -> East Yard (wf=5, df=18, target=(3260, 2520) -> +42f!)
    for f in range(42):
        ax, az = (3150.0, 2120.0) if f < 5 else (3260.0, 2520.0)
        sx, sy = stick_toward(sj, ax, az, 127)
        btn = B if f == 18 else (A if (f > 22 and sj.action == 0x00880456) else 0)
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    print(f"East Yard land: +{len(pads)}f pos={tuple(round(x,1) for x in sj.pos)} c={sj.coins}")

    # 2. Kill obj[78] (+5c -> 63c)
    ok78 = kill_boo_gp(gj, sj, pads, 78, 113, c0 + 5, 110)
    print(f"After obj[78]: ok={ok78} +{len(pads)}f c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}")

    # 3. Cross East Fence -> Red Coin obj[36] (+2c -> 65c!) -> Open East Pit -> East MGR Door -> Inside MGR!
    ok_mgr = cross_fence_to_mgr(gj, sj, pads, us_gen, us_all)
    print(f"INSIDE MGR: ok={ok_mgr} +{len(pads)}f c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)} act=0x{sj.action:08x}")
    if ok_mgr:
        out_p = os.path.join(BASE, f"runs/old_star_opt/scout-3/v027_bbh_100c/seed_v2_in_mgr_c{sj.coins}.m64")
        C.save_m64(out_p, hdr_jp, p_seed + pads)
        print(f"SAVED {out_p} (len={len(p_seed)+len(pads)})!!")


if __name__ == "__main__":
    main()
