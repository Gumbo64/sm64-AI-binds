#!/usr/bin/env python3
"""Solve V077 THI:100c+S3 exact-RNG (0x8a22) post-Koopa-GO! realignment with d=1 GP delay:
  - d=1 squishes BOTH Huge Goombas (o24 & o30) at M=(-3256.5, 2730.0)!
  - Collect BOTH Blue Coins (c=66->76) + hit exact US f=95950 state!
  - Replay FULL rest of V077 (THI BLJ @96030 -> DIALOG_31 -> 100c -> DIALOG_13 -> S3 -> L6A2)!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import json
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file("/workspaces/sm64-combined/sm64-binds/baserom.us.z64")
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_v076 = jc.load_m64(os.path.join(BASE, "runs/old_star_opt/coin100-runner/v076_s1s2_prefix.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    gu = us_gen.create_game(); su = jc.FastState(gu, jc.US)
    for i in range(95950): gu.step_game(us_pads[i])
    t_pos = su.pos; t_yaw = su.yaw; t_fv = su.fvel
    t_vy = ctypes.c_float.from_address(su.base + jc.US["gMarioStates"] + 0x4C).value
    t_cam = su.lakitu_yaw; t_act = su.action
    print(f"US @95950: act=0x{t_act:x} pos=({t_pos[0]:.2f},{t_pos[1]:.2f},{t_pos[2]:.2f}) yaw={t_yaw} fv={t_fv:.2f} vy={t_vy:.2f} cam={t_cam} c={su.coins}", flush=True)

    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in jp_v076: g.step_game(p)
    for ui in range(94300, 94629): g.step_game(us_pads[ui])
    ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = 0x8A22
    pre_pads = []
    ui = 94629; synced = set()
    while ui < 95876:
        if s.dialog == 9 and 9 not in synced:
            synced.add(9); dk = 0
            while s.dialog == 9 and dk < 100:
                p = GamePad(0x8000 if dk % 2 == 0 else 0x4000, 0, 0)
                g.step_game(p); pre_pads.append(p); dk += 1
            ui = 95794; continue
        p = us_pads[ui]; g.step_game(p); pre_pads.append(p); ui += 1
    sn_go = jc.dump_mutable(jp_gen, g)

    # Try w_walk = 0, 1, 2, 3 extra walk frames inserted right after GP land (at u=95933) to cleanly pick up BOTH Blue Coins (c=76) and match f=95950!
    def eval_seq(seq):
        jc.restore_mutable(jp_gen, g, sn_go); s.refresh_base()
        for p in seq: g.step_game(p)
        vy = ctypes.c_float.from_address(s.base + jc.JP["gMarioStates"] + 0x4C).value
        pool = s.base + jc.JP["gObjectPool"]
        alive_g = 0
        for i in range(240):
            a = pool + i * 0x260
            if not (ctypes.c_int16.from_address(a + 0x74).value & 1): continue
            if ctypes.c_uint32.from_address(a + 0x130).value == 0x8000:
                ox = ctypes.c_float.from_address(a + 0xA0).value
                oz = ctypes.c_float.from_address(a + 0xA8).value
                if ((ox + 3250) ** 2 + (oz - 2750) ** 2) ** 0.5 < 700:
                    alive_g += 1
        dyaw = abs(((s.yaw - t_yaw + 32768) % 65536) - 32768)
        dcam = abs(((s.lakitu_yaw - t_cam + 32768) % 65536) - 32768)
        act_pen = 0.0 if s.action == t_act else 300.0
        coin_pen = max(0, 76 - s.coins) * 500.0
        err = (math.sqrt((s.pos[0] - t_pos[0]) ** 2 + (s.pos[1] - t_pos[1]) ** 2 + (s.pos[2] - t_pos[2]) ** 2)
               + dyaw * 0.25 + dcam * 0.08 + abs(s.fvel - t_fv) * 3.0 + abs(vy - t_vy) * 5.0
               + act_pen + coin_pen + alive_g * 2000.0)
        return err, s.pos, s.yaw, s.lakitu_yaw, s.fvel, vy, s.action, s.coins, alive_g

    best_overall = None
    for w_walk in (0, 2, 4, 6):
        # Build d=1 sequence + w_walk extra walk frames at u=95936 (before jump at u=95941)
        cur = (list(us_pads[95876:95895]) + [us_pads[95894]]
               + list(us_pads[95895:95936]) + [us_pads[95935]] * w_walk
               + list(us_pads[95936:95950]))
        best_info = eval_seq(cur)
        print(f"\n=== w_walk={w_walk} (len={len(cur)}) init: err={best_info[0]:.2f} c={best_info[7]} aliveG={best_info[8]} pos=({best_info[1][0]:.1f},{best_info[1][1]:.1f},{best_info[1][2]:.1f}) yaw={best_info[2]} cam={best_info[3]} ===", flush=True)
        # Optimize post-GP frames (from u=95925 onward: idx = 50..len-1)
        opt_indices = list(range(50, len(cur)))
        for step_sz in (32, 16, 8, 4, 2, 1):
            for _pass in range(2):
                improved = False
                for idx in opt_indices:
                    op = cur[idx]
                    for dx, dy in ((step_sz, 0), (-step_sz, 0), (0, step_sz), (0, -step_sz),
                                   (step_sz, step_sz), (-step_sz, -step_sz), (step_sz, -step_sz), (-step_sz, step_sz)):
                        nx = max(-127, min(127, op.stick_x + dx))
                        ny = max(-127, min(127, op.stick_y + dy))
                        cand = list(cur); cand[idx] = GamePad(op.button, nx, ny)
                        info = eval_seq(cand)
                        if info[0] < best_info[0] - 1e-4:
                            best_info = info; cur = cand; op = cur[idx]; improved = True
                if not improved:
                    break
        print(f"  opt w_walk={w_walk}: err={best_info[0]:.4f} c={best_info[7]} aliveG={best_info[8]} pos=({best_info[1][0]:.2f},{best_info[1][1]:.2f},{best_info[1][2]:.2f}) yaw={best_info[2]} fv={best_info[4]:.2f} vy={best_info[5]:.2f} cam={best_info[3]}", flush=True)

        # Test FULL rest of V077!
        jc.restore_mutable(jp_gen, g, sn_go); s.refresh_base()
        for p in cur: g.step_game(p)
        tail_pads = []
        f_in = len(pre_pads) + len(cur)
        ui = 95950; synced = {9}
        done = False
        while ui < 96910 and f_in < 2500:
            if s.dialog in (31, 13) and s.dialog not in synced:
                did = s.dialog; synced.add(did)
                us_close = {31: 96523, 13: 96762}[did]
                dk = 0
                while s.dialog == did and dk < 100:
                    p = GamePad(0x8000 if dk % 2 == 0 else 0x4000, 0, 0)
                    g.step_game(p); tail_pads.append(p); f_in += 1; dk += 1
                print(f"    SYNC DIALOG_{did:02d} (JP={dk}f) @ f_in={f_in} ui->{us_close} st={s.stars} c={s.coins} rng=0x{s.rng:04x}", flush=True)
                ui = us_close; continue
            p = us_pads[ui]; g.step_game(p); tail_pads.append(p); f_in += 1; ui += 1
            if ui in (95958, 96000, 96030, 96050, 96493, 96660, 96780):
                print(f"    f_in={f_in:4d} (ui={ui}): st={s.stars} c={s.coins:3d} act=0x{s.action:8x} pos=({s.pos[0]:7.1f},{s.pos[1]:6.1f},{s.pos[2]:7.1f}) fv={s.fvel:6.1f} rng=0x{s.rng:04x}", flush=True)
            if s.stars >= 81 and s.level == 6 and s.area == 2 and not s.in_save_menu():
                cs_v = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 12).value
                print(f"\n>>> BOOOOOOOOOOOM!! V077 @ 0x8a22 COMPLETE (w_walk={w_walk})!! course={f_in}f (US=2266f, delta={f_in-2266:+d}f!!) st={s.stars} cs_thi=0x{cs_v:02x} exit_rng=0x{s.rng:04x} (dt={time.time()-t0:.1f}s) <<<", flush=True)
                done = True
                if best_overall is None or f_in < best_overall[0]:
                    best_overall = (f_in, s.rng, pre_pads + cur + tail_pads)
                break
        if done:
            out_dir = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng")
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "_v077_course_best.json"), "w") as fp:
                json.dump({"course_dur": best_overall[0], "exit_rng": f"0x{best_overall[1]:04x}",
                           "course_pads": [[p.button, p.stick_x, p.stick_y] for p in best_overall[2]]}, fp)
            break


if __name__ == "__main__":
    main()
