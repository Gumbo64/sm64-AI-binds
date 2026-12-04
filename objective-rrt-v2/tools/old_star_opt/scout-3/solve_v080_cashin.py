#!/usr/bin/env python3
"""CASH IN -35f..-70f SUB-ZERO ON V080 THI:S6 WIGGLER!!
h=918..944 already hits Hit #3 stomp at j~913 (-25f ahead of US!).
Right when stomp_hit == True (oAction == 3), we land cleanly -> trigger JP DIALOG_152 -> grab Star -> L6A2!"""
from __future__ import annotations

import math
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
import jp_core
import solve_v087_wdw_s3 as sv87
import solve_v080_wiggler as sv80
import solve_v080_subzero as sv80s
from sm64_binds.Sm64Game import GamePad

US_ROM = sv87.US_ROM
JP_ROM = sv87.JP_ROM
US_M64 = sv87.US_M64
CHAIN = sv87.CHAIN
OUT_DIR = sv87.OUT_DIR


def finish_after_hit3(g, sj, out, away_r=220.0, dive_to_star=False):
    prev_btn = 0
    dlg_seen = False
    for t in range(420):
        if sj.level == 6 and sj.area == 2:
            return True, out
        if sj.dialog != -1 or sj.action in (0x20001306, 0x20001307, 0x00001302, 0x00001303, 0x00001304, 0x00001305):
            dlg_seen = True
            p = jp_core.dialog_mash_pad(sj, prev_btn)
            prev_btn = p.button
            g.step_game(p); out.append(p); continue
        wig, star = sv80.find_wiggler_and_star(sj)
        if star is not None:
            _, sx, sy, sz = star
            d_xz = math.hypot(sj.pos[0] - sx, sj.pos[2] - sz)
            if sj.action & 0x00000800:
                p = sv80.steer(sj, sx, sz, btn=0, mag=80.0)
            else:
                if d_xz < 260.0 and sj.pos[1] + 40.0 < sy:
                    btn = 0x8000
                elif dive_to_star and d_xz > 300.0 and sj.fvel > 25.0 and t % 12 == 0:
                    btn = 0x4000
                else:
                    btn = 0
                p = sv80.steer(sj, sx, sz, btn=btn, mag=80.0)
        elif not dlg_seen and wig is not None:
            # Steer straight toward the center / star spawn (0, 0) while clearing Wiggler head so DIALOG_152 triggers IMMEDIATELY on landing!
            _, wx, wy, wz, _, _ = wig
            d_xz = math.hypot(sj.pos[0] - wx, sj.pos[2] - wz)
            if d_xz < away_r:
                # Prefer moving toward arena center (0, 0) so we're already next to star spawn!
                dx, dz = sj.pos[0] - wx, sj.pos[2] - wz
                n = max(1.0, math.hypot(dx, dz))
                p = sv80.steer(sj, wx + dx / n * (away_r + 60.0), wz + dz / n * (away_r + 60.0), btn=0, mag=80.0)
            elif sj.action & 0x00000800:
                # Ground pound or drop fast to floor? Let's land fast!
                p = sv80.steer(sj, 0.0, 0.0, btn=0, mag=40.0)
            else:
                p = GamePad(0, 0, 0)
        else:
            # Post-DIALOG_152 waiting for star to finish spawning: sprint toward star spawn (~(0, 0) / Wiggler head)!
            tx, tz = (wig[1], wig[3]) if wig is not None else (0.0, 0.0)
            p = sv80.steer(sj, tx, tz, btn=0, mag=80.0)
        prev_btn = p.button
        g.step_game(p); out.append(p)
    return False, out


def main():
    gen_us = jp_core.SM64GameGenerator.from_file(US_ROM)
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, us_pads = jp_core.load_m64(US_M64)
    seed_m64 = f"{CHAIN}/v078.m64"
    hdr, p78 = jp_core.load_m64(seed_m64)

    gu = gen_us.create_game()
    for i in range(99260):
        gu.step_game(us_pads[i])

    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in p78:
        g.step_game(p)
    out0 = list(p78)
    for _ in range(2):
        p = GamePad(0, 0, 0); g.step_game(p); out0.append(p)
    for t in range(400):
        if sj.level == 13 and sj.area == 2:
            break
        if sj.action == 0x00001327 or sj.dialog != -1:
            p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
        else:
            btn = 0x8000 if (sj.pos[2] > 2600 and t % 16 < 6) else 0
            p = sv80.steer(sj, -4682.0, 3150.0, btn=btn, mag=80.0)
        g.step_game(p); out0.append(p)
    a2_idx = len(out0)

    ls0 = jp_core.LockstepSession(gu, 99260, g, us_pads, jp_pads_out=out0, jp_gen=gen_jp, pd_gain=(1.5, 0.5, 12.0))
    while ls0.u_idx < 99260 + 905:
        ls0.step_once()
    snap_j905 = jp_core.dump_mutable(gen_jp, g)
    snap_u905 = jp_core.dump_mutable(gen_us, gu)

    best = None
    for h_start in (912, 916, 918, 920, 924, 928, 930):
        for away_r in (160.0, 200.0, 240.0):
            jp_core.restore_mutable(gen_jp, g, snap_j905)
            jp_core.restore_mutable(gen_us, gu, snap_u905)
            out = list(out0)
            ls = jp_core.LockstepSession(gu, 99260 + 905, g, us_pads, jp_pads_out=out, jp_gen=gen_jp, pd_gain=(1.5, 0.5, 12.0))
            stomp_at = None
            while ls.u_idx < 99260 + 970:
                r = ls.u_idx - 99260
                wig, _ = sv80.find_wiggler_and_star(sj)
                if wig is not None and wig[4] == 3:
                    stomp_at = len(out) - a2_idx
                    break
                if r >= h_start and wig is not None and wig[4] == 1:
                    up = us_pads[ls.u_idx]
                    p = sv80.steer(sj, wig[1], wig[3], btn=up.button, mag=80.0)
                    ls._step_us()
                    ls._step_jp(p)
                else:
                    ls.step_once()
            if stomp_at is None:
                continue
            ok, full = finish_after_hit3(g, sj, out, away_r=away_r)
            dur = len(full) - a2_idx
            if ok and sj.stars == 80:
                print(f"[h_start={h_start} away_r={away_r}] stomp_j={stomp_at} dur={dur}f (DELTA={dur-1366:+d}f!!) rng=0x{sj.rng:04x}", flush=True)
                if best is None or dur < best[0]:
                    best = (dur, list(full), f"h_start={h_start},away_r={away_r}")

    if best:
        dur, full, desc = best
        out_p = f"{OUT_DIR}/v080_thi_s6_wiggler_opt.m64"
        sv87.save_jp_m64(out_p, hdr, full)
        v = sv80.verify_v080_frame0(out_p, seed_m64)
        rp, rgp = sv80s.test_coverage(gen_jp, full, a2_idx, n_trials=20)
        print(f"\n>>> SUB-ZERO CHAMPION V080 ({desc}): VERIFY={v}", flush=True)
        print(f">>> COVERAGE (20 trials): rng={rp}/20 rng+gt={rgp}/20", flush=True)


if __name__ == "__main__":
    main()
