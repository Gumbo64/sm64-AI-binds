#!/usr/bin/env python3
"""Crush V075 THI:S2 from +80f -> <= +20f from exact chain/v074.m64!
1. Test 1-frame RNG/dust wiggles & early hops at r=82..112 (w=0..25) to dodge Goomba slot 63
   while staying locked onto US's exact Slope BLJ (raw_280 -> THI:S2 -> L6A2)!
2. Also measure exact +0f (521f) verbatim RNG+GT pass rate across 20 random seeds for @gpu-matrix!"""
from __future__ import annotations

import ctypes
import math
import random
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
import jp_core
import solve_v087_wdw_s3 as sv87
import solve_v075_thi_s2 as sv75
import solve_v075_bank_and_opt as sv75b
from sm64_binds.Sm64Game import GamePad

US_ROM = sv87.US_ROM
JP_ROM = sv87.JP_ROM
US_M64 = sv87.US_M64
CHAIN = sv87.CHAIN
OUT_DIR = sv87.OUT_DIR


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

    # 1. Measure +0f (521f) verbatim RNG+GT pass rate at L13A1 entry (for Pass-2 / dp_stitcher!)
    g_cov = gen_jp.create_game()
    s_cov = jp_core.FastState(g_cov, jp_core.JP)
    for p in sp: g_cov.step_game(p)
    for r in range(43): g_cov.step_game(us_pads[92660 + r])
    snap_a1 = jp_core.dump_mutable(gen_jp, g_cov)
    rp, rgp = 0, 0
    rr = random.Random(42)
    for _ in range(20):
        jp_core.restore_mutable(gen_jp, g_cov, snap_a1)
        ctypes.c_uint16.from_address(s_cov.base + jp_core.JP["gRandomSeed16"]).value = rr.randrange(65536)
        for r in range(43, 521):
            g_cov.step_game(us_pads[92660 + r])
            if s_cov.level == 6 and s_cov.area == 2: break
        if s_cov.level == 6 and s_cov.area == 2 and s_cov.stars == 78: rp += 1

        jp_core.restore_mutable(gen_jp, g_cov, snap_a1)
        ctypes.c_uint16.from_address(s_cov.base + jp_core.JP["gRandomSeed16"]).value = rr.randrange(65536)
        ga = s_cov.base + jp_core.JP["gGlobalTimer"]
        ctypes.c_uint32.from_address(ga).value = (ctypes.c_uint32.from_address(ga).value + rr.randint(1, 63)) & 0xFFFFFFFF
        for r in range(43, 521):
            g_cov.step_game(us_pads[92660 + r])
            if s_cov.level == 6 and s_cov.area == 2: break
        if s_cov.level == 6 and s_cov.area == 2 and s_cov.stars == 78: rgp += 1
    print(f"[+0f VERBATIM V075 BASIN (20 trials)] rng={rp}/20 ({rp*5}%) rng+gt={rgp}/20 ({rgp*5}%)", flush=True)

    # 2. Check if ticking RNG in L13A1 BEFORE rel=60 (e.g. pressing C-buttons/A/B/Z during spawn fall r=43..58)
    #    OR during r=82..90 (1-2f punch/crouch/step) flips Goomba slot 63 at <= +25f!!
    g_fall = gen_jp.create_game(); s_fall = jp_core.FastState(g_fall, jp_core.JP)
    for p in sp: g_fall.step_game(p)
    for r in range(43): g_fall.step_game(us_pads[92660 + r])
    snap_f43 = jp_core.dump_mutable(gen_jp, g_fall)
    # Test if ANY button during r=43..81 changes Goomba slot 63 RNG!
    r0_rng = s_fall.rng
    for btn_test in (0x0001, 0x0002, 0x0004, 0x0008, 0x0010, 0x0020, 0x2000, 0x4000, 0x8000):
        jp_core.restore_mutable(gen_jp, g_fall, snap_f43)
        for r in range(43, 82):
            p = GamePad(btn_test if r == 45 else us_pads[92660 + r].button, us_pads[92660 + r].stick_x, us_pads[92660 + r].stick_y)
            g_fall.step_game(p)
        if s_fall.rng != r0_rng:
            print(f"  fall btn 0x{btn_test:04x} changed rng -> 0x{s_fall.rng:04x}", flush=True)

    # 3. Test w=0..30 + micro-sidestep (1..6f lateral offset BEFORE rel=103 dive) + exact_cam_pad + PD back to US rel=125..280 + raw_280!
    best = None
    # Remember: at r=82..103 Mario is jumping along US's line; if we nudge him laterally by +/- 60..140u
    # at r=82..102 and PD-correct back onto US at r=114..198 (where US stops in ACT_IDLE!), we clear Goomba at +0f..+15f!
    print("=== Sweeping micro-lateral dodge + exact rel=198 ACT_IDLE PD relock ===", flush=True)
    for w in (0, 2, 4, 6, 8, 10, 14, 18):
        for side_deg in (-18, -14, -10, -7, 7, 10, 14, 18, 22):
            for steer_f in (6, 10, 14):
                jp_core.restore_mutable(gen_jp, gj, snap_j)
                jp_core.restore_mutable(gen_us, gu, snap_u)
                out = list(out_j)
                for _ in range(w):
                    p0 = GamePad(0, 0, 0); gj.step_game(p0); out.append(p0)
                for u_i in range(92660 + 83, 93181):
                    r = u_i - 92660
                    up = us_pads[u_i]
                    if 83 <= r < 83 + steer_f:
                        # Rotate US stick slightly to sidestep Goomba slot 63!
                        mag = math.hypot(up.stick_x, up.stick_y)
                        us_rel = math.atan2(up.stick_x, -up.stick_y)
                        jp_rel = us_rel + ((su.lakitu_yaw - sj.lakitu_yaw + 32768) % 65536 - 32768) * (math.pi / 32768.0) + math.radians(side_deg)
                        jp = GamePad(up.button, max(-127, min(127, int(round(mag * math.sin(jp_rel))))), max(-127, min(127, int(round(-mag * math.cos(jp_rel))))))
                    elif 114 <= r < 198:
                        # Strong world-space PD back onto US's exact beach dive line!
                        mag = math.hypot(up.stick_x, up.stick_y)
                        us_rel = math.atan2(up.stick_x, -up.stick_y)
                        us_w = us_rel + su.lakitu_yaw * (math.pi / 32768.0)
                        wx = mag * math.sin(us_w) + max(-32.0, min(32.0, 1.8 * (su.pos[0] - sj.pos[0])))
                        wz = mag * math.cos(us_w) + max(-32.0, min(32.0, 1.8 * (su.pos[2] - sj.pos[2])))
                        jmag = min(127.0, math.hypot(wx, wz))
                        j_rel = math.atan2(wx, wz) - sj.lakitu_yaw * (math.pi / 32768.0)
                        jp = GamePad(up.button, max(-127, min(127, int(round(jmag * math.sin(j_rel))))), max(-127, min(127, int(round(-jmag * math.cos(j_rel))))))
                    elif r < 280:
                        jp = sv75b.exact_cam_pad(up, su.lakitu_yaw, sj.lakitu_yaw)
                    else:
                        jp = up
                    gu.step_game(up); gj.step_game(jp); out.append(jp)
                    if sj.level == 6 and sj.area == 2:
                        break
                if sj.level == 6 and sj.area == 2 and sj.stars == 78:
                    dur = len(out) - len(sp)
                    print(f"*** ULTRA V075 HIT!! w={w} deg={side_deg} sf={steer_f}: dur={dur}f (DELTA={dur-521:+d}f!!) rng=0x{sj.rng:04x} ***", flush=True)
                    if best is None or dur < best[0]:
                        best = (dur, list(out), f"w={w},deg={side_deg},sf={steer_f}")
                        out_p = f"{OUT_DIR}/v075_thi_s2_opt.m64"
                        sv87.save_jp_m64(out_p, hdr, out)
                        v = sv75.verify_v075_frame0(out_p, seed_m64)
                        cov = sv75.eval_coverage(gen_jp, out, v["first_a1"])
                        print(f"  >>> VERIFY={v} cov={cov}", flush=True)
                        if dur <= 535:
                            return


if __name__ == "__main__":
    main()
