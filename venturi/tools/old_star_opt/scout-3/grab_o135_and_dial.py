#!/usr/bin/env python3
"""1T (nice -n 10) Grab o135 (+5c!) at rel=744 on seed_v2_inflight_c53_ef+5.m64, then re-open door -> LockstepSession to rel=1405!
At rel=744, Mario lands on y=0 at (444,0,-264) while o135 (Boo #5's blue coin!) lands at (421,46,-527) at rel=753!
Turning around to grab o135 and re-opening the door at (439,0,-160) guarantees >= 58/68c at ef ~ +28f,
and sweeping wait w=0..18f before the door can ALSO catch o126 (Boo #12) -> 63/68c at ef <= +40f!!
"""
from __future__ import annotations

import ctypes
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/v027_bbh_100c")
A, B, Z = 0x8000, 0x4000, 0x2000


def stick_toward(sj, tx: float, tz: float, mag: int = 127) -> tuple[int, int]:
    dx = tx - sj.pos[0]; dz = tz - sj.pos[2]
    rel = math.atan2(dx, dz) - C.read_i16(sj.base, C.JP["gLakituState"] + C.LAKITU_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(math.sin(rel) * mag)))), max(-128, min(127, int(round(-math.cos(rel) * mag))))


def rpos(sj, idx: int):
    a = sj.base + C.JP["gObjectPool"] + idx * 0x260
    af = ctypes.c_uint16.from_address(a + 0x74).value
    return af, (
        ctypes.c_float.from_address(a + 0xA0).value,
        ctypes.c_float.from_address(a + 0xA4).value,
        ctypes.c_float.from_address(a + 0xA8).value,
    )


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, _ = C.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, base_m64 = C.load_m64(os.path.join(OUT_DIR, "seed_v2_inflight_c53_ef+5.m64"))
    _, us_all = C.load_m64(C.US_M64)

    L4_START = 36323
    US_L4_START = 35167
    l4_base = base_m64[L4_START:]

    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for i in range(L4_START + 744): gj.step_game(base_m64[i])
    snap_744 = C.dump_mutable(jp_gen, gj)
    c_744 = sj.coins
    print(f"rel=744: c={c_744} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:08x}", flush=True)

    # Also find exact US door-open frame around u = 35167 + 750 = 35917 and ref_end
    gu = us_gen.create_game(); su = C.FastState(gu, C.US)
    for i in range(US_L4_START + 745): gu.step_game(us_all[i])
    us_snaps = {}
    for rel in range(745, 765):
        us_snaps[US_L4_START + rel] = C.dump_mutable(us_gen, gu)
        if rel in (748, 749, 750, 751, 752):
            print(f"  US rel={rel} u={US_L4_START+rel} act=0x{su.action:08x} pos=({su.pos[0]:.1f},{su.pos[1]:.1f},{su.pos[2]:.1f})", flush=True)
        gu.step_game(us_all[US_L4_START + rel])
    for rel in range(765, 1405): gu.step_game(us_all[US_L4_START + rel])
    ref_end = tuple(su.pos)

    # Step 1: Turn around at rel=744 -> dive/run to o135 -> grab o135 (+5c) -> return to door (439, 0, -160)!
    C.restore_mutable(jp_gen, gj, snap_744); sj.refresh_base()
    grab_pads = []
    got = False
    for f in range(40):
        af, op = rpos(sj, 135)
        sx, sy = stick_toward(sj, op[0], op[2])
        btn = 0
        if f == 2 and math.hypot(op[0]-sj.pos[0], op[2]-sj.pos[2]) > 140:
            btn = B  # fast dive toward o135!
        elif sj.action == 0x00880456:
            btn = A  # rollout!
        p = GamePad(btn, sx, sy)
        gj.step_game(p); grab_pads.append(p)
        if sj.coins >= c_744 + 5:
            got = True
            print(f"  GRABBED o135 in {len(grab_pads)}f!! c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:08x}", flush=True)
            break
    if not got:
        # Try plain running without dive
        C.restore_mutable(jp_gen, gj, snap_744); sj.refresh_base()
        grab_pads = []
        for f in range(40):
            af, op = rpos(sj, 135)
            sx, sy = stick_toward(sj, op[0], op[2])
            p = GamePad(0, sx, sy)
            gj.step_game(p); grab_pads.append(p)
            if sj.coins >= c_744 + 5:
                got = True
                print(f"  GRABBED o135 (run) in {len(grab_pads)}f!! c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)
                break
    if not got:
        print("Failed to grab o135!"); return

    # Step 2: Return to door (439, 0, -160) and stop right in front of it!
    snap_got = C.dump_mutable(jp_gen, gj)
    best = None
    for ret_mode in ("run", "dive"):
        C.restore_mutable(jp_gen, gj, snap_got); sj.refresh_base()
        ret_pads = []
        for f in range(40):
            d = math.hypot(439.0 - sj.pos[0], -160.0 - sj.pos[2])
            if sj.action in (0x00001320, 0x00001321):
                break
            sx, sy = stick_toward(sj, 439.0, -160.0)
            btn = 0
            if ret_mode == "dive" and f == 3 and d > 180 and sj.action == 0x04000440:
                btn = B
            elif sj.action == 0x00880456:
                btn = A
            p = GamePad(btn, sx, sy)
            gj.step_game(p); ret_pads.append(p)
            if d < 95.0 and sj.action in (0x04000440, 0x0C400201, 0x04000443):
                # Ready to wait or open door!
                break
        print(f"  Return ({ret_mode}): {len(ret_pads)}f, pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:08x}", flush=True)
        snap_door = C.dump_mutable(jp_gen, gj)

        # Sweep wait w=0..18f at door, then push into door + LockstepSession(u_door..36572)!
        for w in range(0, 18):
            C.restore_mutable(jp_gen, gj, snap_door); sj.refresh_base()
            w_pads = [GamePad(0, 0, 0)] * w
            for p in w_pads: gj.step_game(p)
            # Walk forward into door until act in (0x1320, 0x1321)
            open_pads = []
            for _ in range(18):
                if sj.action in (0x00001320, 0x00001321):
                    break
                sx, sy = stick_toward(sj, 439.0, -50.0)
                p = GamePad(0, sx, sy); gj.step_game(p); open_pads.append(p)
            if sj.action not in (0x00001320, 0x00001321):
                continue
            # Hand over to LockstepSession right on first frame of door open (US rel=750, u=35917)!
            C.restore_mutable(us_gen, gu, us_snaps[US_L4_START + 750])
            ls_out = []
            s = C.LockstepSession(gu, US_L4_START + 750, gj, us_all, jp_pads_out=ls_out, prev_jp_btn=0, jp_gen=jp_gen)
            while s.u_idx < US_L4_START + 1405 and len(ls_out) < 690:
                s.step_once()
                if sj.level != 4 or sj.area != 1: break
            if s.u_idx == US_L4_START + 1405 and math.dist(sj.pos, ref_end) < 10.0:
                full_l4 = list(l4_base[:744]) + grab_pads + ret_pads + w_pads + open_pads + ls_out
                ef_us = (len(full_l4) - 1405) + 5
                print(f"  >>> DOOR RESYNC OK ({ret_mode} w={w:2d}): c={sj.coins}/68 vsUS={ef_us:+3d}f d={math.dist(sj.pos,ref_end):.2f}u rng=0x{sj.rng:04x}", flush=True)
                cand = (-sj.coins, ef_us, full_l4, f"{ret_mode}_w{w}")
                if best is None or cand[:2] < best[:2]:
                    best = cand

    if best:
        neg_c, ef_us, full_l4, tag = best
        full = base_m64[:L4_START] + full_l4
        out_p = os.path.join(OUT_DIR, f"seed_v2_o135_c{-neg_c}_ef{ef_us:+d}.m64")
        C.save_m64(out_p, hdr_jp, full)
        print(f"\n=== SAVED: {out_p} (c={-neg_c}/68, vsUS={ef_us:+d}f, tag={tag}, {time.time()-t0:.1f}s) ===", flush=True)


if __name__ == "__main__":
    main()
