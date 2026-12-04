#!/usr/bin/env python3
"""SOLVE & FRAME-0 VERIFY V075 THI:S2 (us_dur=521f, u=92660..93180) from exact chain/v074.m64!!
1. First immediately solve & bank w=81 (already hit 0.000u through r=280 Slope BLJ & spawned STAR slot 78 at (2600,3535,-2400)!)
   by steering Mario 70u into STAR slot 78 at r=305..320 (or using raw US pads / PD on r=280..320)!
2. Then test w=0..30 + 1..6 dust/RNG ticks at r=82..88 (or micro-steer at r=95..112) to shrink V075 from +81f -> <= +20f!!"""
from __future__ import annotations

import ctypes
import math
import struct
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
import jp_core
import solve_v087_wdw_s3 as sv87
import solve_v075_thi_s2 as sv75
import solve_v075_ocean_blj as sv75o
from sm64_binds.Sm64Game import GamePad

US_ROM = sv87.US_ROM
JP_ROM = sv87.JP_ROM
US_M64 = sv87.US_M64
CHAIN = sv87.CHAIN
OUT_DIR = sv87.OUT_DIR


def exact_cam_pad(up, su_lyaw, sj_lyaw):
    mag = math.hypot(up.stick_x, up.stick_y)
    if mag < 0.5:
        return GamePad(up.button, 0, 0)
    us_rel = math.atan2(up.stick_x, -up.stick_y)
    jp_rel = us_rel + ((su_lyaw - sj_lyaw + 32768) % 65536 - 32768) * (math.pi / 32768.0)
    return GamePad(
        up.button,
        max(-127, min(127, int(round(mag * math.sin(jp_rel))))),
        max(-127, min(127, int(round(-mag * math.cos(jp_rel))))),
    )


def finish_star_at_summit(gj, sj, out):
    """Grab spawned STAR slot 78 at (2600, 3535, -2400) right after hitting the box -> mash save -> L6A2!"""
    prev_btn = 0
    for t in range(250):
        if sj.level == 6 and sj.area == 2:
            return True, out
        if sj.stars >= 78 or sj.dialog != -1 or sj.action in (0x1302, 0x1303, 0x1304, 0x1305, 0x20001306, 0x20001307):
            p = jp_core.dialog_mash_pad(sj, prev_btn)
            prev_btn = p.button
            gj.step_game(p); out.append(p); continue
        # Find active star near summit (2600, 3535, -2400)
        sx, sy, sz = 2600.0, 3535.0, -2400.0
        pool = sj.base + jp_core.JP["gObjectPool"]
        for i in range(240):
            a = pool + i * 0x260
            if ctypes.c_uint16.from_address(a + 0x74).value and ctypes.c_uint32.from_address(a + 0x130).value == 0x1000:
                x, y, z = struct.unpack_from("<fff", ctypes.string_at(a + 0xA0, 12))
                if y > 2800.0:
                    sx, sy, sz = x, y, z
                    break
        d_xz = math.hypot(sj.pos[0] - sx, sj.pos[2] - sz)
        if sj.action & 0x00000800:
            p = sv75o.steer(sj, sx, sz, btn=0, mag=80.0)
        else:
            # Backflip or double-jump up to y=3535!
            btn = 0x8000 if (d_xz < 260.0 and (t % 10 < 7)) else 0
            p = sv75o.steer(sj, sx, sz, btn=btn, mag=80.0)
        prev_btn = p.button
        gj.step_game(p); out.append(p)
    return False, out


def main():
    gen_us = jp_core.SM64GameGenerator.from_file(US_ROM)
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, us_pads = jp_core.load_m64(US_M64)
    seed_m64 = f"{CHAIN}/v074.m64"
    hdr, sp = jp_core.load_m64(seed_m64)

    gj = gen_jp.create_game()
    sj = jp_core.FastState(gj, jp_core.JP)
    for p in sp:
        gj.step_game(p)
    out_j = list(sp)
    for r in range(82):
        up = us_pads[92660 + r]
        gj.step_game(up); out_j.append(up)

    gu = gen_us.create_game()
    su = jp_core.FastState(gu, jp_core.US)
    for i in range(92660 + 83):
        gu.step_game(us_pads[i])
    snap_j = jp_core.dump_mutable(gen_jp, gj)
    snap_u = jp_core.dump_mutable(gen_us, gu)

    # 1. Immediately solve w=81 (exact 0.000u BLJ to summit!) -> test exact raw/PD/cam at r=280..320 for instant mid-air Star Grab!
    jp_core.restore_mutable(gen_jp, gj, snap_j)
    jp_core.restore_mutable(gen_us, gu, snap_u)
    out = list(out_j)
    for _ in range(81):
        p0 = GamePad(0, 0, 0); gj.step_game(p0); out.append(p0)
    for u_i in range(92660 + 83, 92660 + 280):
        up = us_pads[u_i]
        jp = exact_cam_pad(up, su.lakitu_yaw, sj.lakitu_yaw)
        gu.step_game(up); gj.step_game(jp); out.append(jp)
    snap_j280 = jp_core.dump_mutable(gen_jp, gj)
    snap_u280 = jp_core.dump_mutable(gen_us, gu)
    print(f"w=81 @r=280: d={math.dist(sj.pos, su.pos):.4f}u pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)

    best = None
    # Try (a) exact_cam_pad to r=305 then steer into star, (b) raw US pads from r=280, (c) LockstepSession from r=280!
    for mode in ("raw_280", "cam_280_to_415_grab", "lockstep_280"):
        jp_core.restore_mutable(gen_jp, gj, snap_j280)
        jp_core.restore_mutable(gen_us, gu, snap_u280)
        cand = list(out)
        if mode == "raw_280":
            for u_i in range(92660 + 280, 93181):
                up = us_pads[u_i]; gu.step_game(up); gj.step_game(up); cand.append(up)
                if sj.level == 6 and sj.area == 2: break
        elif mode == "lockstep_280":
            ls = jp_core.LockstepSession(gu, 92660 + 280, gj, us_pads, jp_pads_out=cand, jp_gen=gen_jp, pd_gain=(1.5, 0.5, 14.0))
            while ls.u_idx <= 93180 and (len(cand) - len(sp)) < 680:
                ls.step_once()
                if sj.level == 6 and sj.area == 2: break
        else:
            # exact_cam_pad to r=405 (star finishes spawn cutscene), then jump into star!
            for u_i in range(92660 + 280, 92660 + 410):
                up = us_pads[u_i]; jp = exact_cam_pad(up, su.lakitu_yaw, sj.lakitu_yaw)
                gu.step_game(up); gj.step_game(jp); cand.append(jp)
            ok, cand = finish_star_at_summit(gj, sj, cand)
        if sj.level == 6 and sj.area == 2 and sj.stars == 78:
            dur = len(cand) - len(sp)
            print(f"*** BANKED V075 [{mode}]!! dur={dur}f (DELTA={dur-521:+d}f) rng=0x{sj.rng:04x} ***", flush=True)
            if best is None or dur < best[0]:
                best = (dur, list(cand), f"w81_{mode}")
        else:
            print(f"  [{mode}] end L{sj.level}A{sj.area} stars={sj.stars} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)

    # 2. Check why r=280..310 diverged slightly (70u) on w=81!
    jp_core.restore_mutable(gen_jp, gj, snap_j280); jp_core.restore_mutable(gen_us, gu, snap_u280)
    for u_i in range(92660 + 280, 92660 + 312):
        up = us_pads[u_i]; jp = exact_cam_pad(up, su.lakitu_yaw, sj.lakitu_yaw)
        gu.step_game(up); gj.step_game(jp)
        r = u_i - 92660
        if r >= 295 and r <= 310:
            print(f"  r={r} d={math.dist(sj.pos,su.pos):5.1f} j=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f},st={sj.stars}) u=({su.pos[0]:6.1f},{su.pos[1]:6.1f},{su.pos[2]:6.1f},st={su.stars}) jly={sj.lakitu_yaw} uly={su.lakitu_yaw}", flush=True)

    if best:
        dur, cand, desc = best
        out_p = f"{OUT_DIR}/v075_thi_s2_opt.m64"
        sv87.save_jp_m64(out_p, hdr, cand)
        v = sv75.verify_v075_frame0(out_p, seed_m64)
        cov = sv75.eval_coverage(gen_jp, cand, v["first_a1"])
        print(f"\n>>> VERIFIED BANKED V075 ({desc}): {v} cov={cov}", flush=True)


if __name__ == "__main__":
    main()
