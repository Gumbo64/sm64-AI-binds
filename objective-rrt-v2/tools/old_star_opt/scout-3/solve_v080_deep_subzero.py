#!/usr/bin/env python3
"""Unlock -30f..-60f SUB-ZERO on V080 THI:S6 Wiggler by taking pd=(1.55..1.65)
straight through ALL 4 dialogs (150, 151, 168, 152) + instant Star Grab!"""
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


def grab_star_and_exit(g, sj, out):
    prev_btn = 0
    for t in range(450):
        if sj.level == 6 and sj.area == 2:
            return True, out
        if sj.dialog != -1 or sj.action in (0x20001306, 0x20001307, 0x00001302, 0x00001303, 0x00001304, 0x00001305):
            p = jp_core.dialog_mash_pad(sj, prev_btn)
            prev_btn = p.button
            g.step_game(p); out.append(p); continue
        wig, star = sv80.find_wiggler_and_star(sj)
        if star is not None:
            _, sx, sy, sz = star
            d_xz = math.hypot(sj.pos[0] - sx, sj.pos[2] - sz)
            btn = 0x8000 if (sj.pos[1] + 60.0 < sy and d_xz < 240.0 and not (sj.action & 0x00000800)) else 0
            p = sv80.steer(sj, sx, sz, btn=btn, mag=80.0)
        elif wig is not None and wig[4] == 1:
            _, wx, wy, wz, _, _ = wig
            d_xz = math.hypot(sj.pos[0] - wx, sj.pos[2] - wz)
            if sj.action & 0x00000800:
                p = sv80.steer(sj, wx, wz, btn=0, mag=80.0)
            else:
                btn = 0x8000 if (d_xz < 320.0 and (t % 8 < 5)) else 0
                p = sv80.steer(sj, wx, wz, btn=btn, mag=80.0)
        elif wig is not None:
            # oact == 3 or 4: land cleanly next to Wiggler so DIALOG_152 fires immediately!
            _, wx, wy, wz, _, _ = wig
            d_xz = math.hypot(sj.pos[0] - wx, sj.pos[2] - wz)
            if d_xz < 190.0:
                dx, dz = sj.pos[0] - wx, sj.pos[2] - wz
                n = max(1.0, math.hypot(dx, dz))
                p = sv80.steer(sj, wx + dx / n * 230.0, wz + dz / n * 230.0, btn=0, mag=80.0)
            else:
                p = GamePad(0, 0, 0)
        else:
            p = GamePad(0, 0, 0)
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
    snap_us = jp_core.dump_mutable(gen_us, gu)

    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in p78:
        g.step_game(p)
    out0 = list(p78)
    for _ in range(2):
        p = GamePad(0, 0, 0); g.step_game(p); out0.append(p)
    for t in range(400):
        if sj.level == 13 and sj.area == 2: break
        if sj.action == 0x00001327 or sj.dialog != -1:
            p = GamePad(0x8000 if t % 2 == 0 else 0, 0, 0)
        else:
            btn = 0x8000 if (sj.pos[2] > 2600 and t % 16 < 6) else 0
            p = sv80.steer(sj, -4682.0, 3150.0, btn=btn, mag=80.0)
        g.step_game(p); out0.append(p)
    a2_idx = len(out0)
    snap_a2 = jp_core.dump_mutable(gen_jp, g)

    best = None
    # Sweep fine PD + stop Lockstep the moment DIALOG_152 appears (or at cut_rel=880..1040) -> grab star!
    for kp in (1.50, 1.54, 1.56, 1.58, 1.60, 1.62, 1.65):
        pd = (kp, 0.5, 13.0)
        jp_core.restore_mutable(gen_jp, g, snap_a2)
        jp_core.restore_mutable(gen_us, gu, snap_us)
        out = list(out0)
        ls = jp_core.LockstepSession(gu, 99260, g, us_pads, jp_pads_out=out, jp_gen=gen_jp, pd_gain=pd)
        # Run Lockstep until either DIALOG_152 closes OR u_rel == 1020
        hit152 = False
        while ls.u_idx < 99260 + 1045:
            ls.step_once()
            if any(d["us_id"] == 152 for d in ls.dialogs_synced):
                hit152 = True
                break
            if sj.dialog == 152:
                hit152 = True
                break
        dt_now = len(out) - a2_idx
        u_rel = ls.u_idx - 99260
        dlgs = [(d["us_id"], d["us_dur"], d["jp_dur"], d["delta"], round(d["post_dist"], 1)) for d in ls.dialogs_synced]
        ok, full = grab_star_and_exit(g, sj, out)
        dur = len(full) - a2_idx
        print(f"[kp={kp:.2f}] hit152={hit152} cut_u={u_rel} dt@cut={dt_now} ok={ok} dur={dur}f (delta={dur-1366:+d}f) stars={sj.stars} dlgs={dlgs}", flush=True)
        if ok and sj.stars == 80 and (best is None or dur < best[0]):
            best = (dur, list(full), f"kp={kp:.2f}+star")

    # Also test fast Hit #3 right after DIALOG_168 (u_rel=852..905) with tight chase (no 280u run-away)!
    print("=== Tight Hit #3 right after DIALOG_168 ===", flush=True)
    for kp in (1.50, 1.56, 1.60):
        for cut_rel in (850, 865, 880, 895, 910, 930, 955, 975, 995):
            jp_core.restore_mutable(gen_jp, g, snap_a2)
            jp_core.restore_mutable(gen_us, gu, snap_us)
            out = list(out0)
            ls = jp_core.LockstepSession(gu, 99260, g, us_pads, jp_pads_out=out, jp_gen=gen_jp, pd_gain=(kp, 0.5, 13.0))
            while ls.u_idx < 99260 + cut_rel:
                ls.step_once()
            ok, full = grab_star_and_exit(g, sj, out)
            dur = len(full) - a2_idx
            if ok and sj.stars == 80 and dur <= 1366:
                print(f"  [SUB-ZERO! kp={kp} cut={cut_rel}] dur={dur}f (delta={dur-1366:+d}f)!", flush=True)
            if ok and sj.stars == 80 and (best is None or dur < best[0]):
                best = (dur, list(full), f"tight(kp={kp},cut={cut_rel})")

    if best:
        dur, full, desc = best
        out_p = f"{OUT_DIR}/v080_thi_s6_wiggler_opt.m64"
        sv87.save_jp_m64(out_p, hdr, full)
        v = sv80.verify_v080_frame0(out_p, seed_m64)
        rp, rgp = sv80s.test_coverage(gen_jp, full, a2_idx, n_trials=20)
        print(f">>> SUB-ZERO WINNER V080 ({desc}): VERIFY={v}", flush=True)
        print(f">>> COVERAGE (20 trials): rng={rp}/20 rng+gt={rgp}/20", flush=True)


if __name__ == "__main__":
    main()
