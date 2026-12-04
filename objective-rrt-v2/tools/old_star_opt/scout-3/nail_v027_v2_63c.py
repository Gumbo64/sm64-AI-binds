#!/usr/bin/env python3
"""1T (nice -n 10) Surgical LFSR Dialer for V027 on fast_30star_v026_v2.m64!
1) Finds ALL >=63/68c (and 68/68c!) LFSR offsets in +0..+1,400 from base 0xcca4,
2) Uses closed-loop dust/GP/brake counting right at k=364 -> bonk_and_enter_act2 to hit
   an EXACT >=63/68c target (0.00u Lockstep to rel=1405, ZERO RAM edits)!
"""
from __future__ import annotations

import ctypes
import math
import os
import random
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/v027_bbh_100c")


def next_rng(r):
    if r == 0x560A: r = 0
    s0 = (r & 0xFF) << 8; s0 ^= r
    r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xFF80
    r = (0 if s1 == 0xAA55 else s1 ^ 0x1FF4) if (s0 & 1) == 0 else (s1 ^ 0x8180)
    return r & 0xFFFF


def steer_to(s, tx, tz, btn=0, mag=127.0):
    tyaw = math.atan2(tx - s.pos[0], tz - s.pos[2])
    diff = tyaw - s.lakitu_yaw * (math.pi / 32768.0)
    sx = int(round(mag * math.sin(diff)))
    sy = int(round(-mag * math.cos(diff)))
    return GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))


def obj_pos(s, idx):
    a = s.base + C.JP["gObjectPool"] + idx * 0x260
    return (
        ctypes.c_float.from_address(a + 0xA0).value,
        ctypes.c_float.from_address(a + 0xA4).value,
        ctypes.c_float.from_address(a + 0xA8).value,
    )


def bonk_and_enter_act2(gj, sj):
    used = []
    as_k = 0
    for st in range(210):
        if sj.level == 4 and sj.area == 1 and not sj.act_select:
            an = int(ctypes.c_int16.from_address(sj.base + C.JP["gCurrActNum"]).value)
            return used if an == 2 else None
        if sj.level == 4 and sj.act_select:
            cur_idx = int(ctypes.c_int8.from_address(sj.base + C.JP["sSelectableStarIndex"]).value)
            t_as = int(ctypes.c_int16.from_address(sj.base + C.JP["sActSelectorMenuTimer"]).value)
            if cur_idx < 1 and t_as >= 1: p = GamePad(0, 127 if (as_k % 2 == 0) else 0, 0)
            elif cur_idx > 1 and t_as >= 1: p = GamePad(0, -127 if (as_k % 2 == 0) else 0, 0)
            elif cur_idx == 1 and t_as >= 10: p = GamePad(0x8000 if (as_k % 2 == 0) else 0, 0, 0)
            else: p = GamePad(0, 0, 0)
            as_k += 1
        elif sj.action == 0x00001535 or sj.level == 4:
            p = GamePad(0, 0, 0)
        else:
            cx, cy, cz = obj_pos(sj, 32)
            bx, by, bz = obj_pos(sj, 30)
            if abs(cy) < 12.0 and math.hypot(cx - bx, cz - bz) > 8.0:
                p = steer_to(sj, cx, cz, btn=0)
            else:
                d_b = math.hypot(sj.pos[0] - bx, sj.pos[2] - bz)
                if d_b < 260.0:
                    m = st % 16
                    btn = 0x8000 if m in (0, 1, 2, 3) else (0x4000 if m == 4 else 0)
                    if m == 0 and (sj.action & 0x800) != 0:
                        btn = 0
                    p = steer_to(sj, bx, bz, btn=btn)
                else:
                    p = steer_to(sj, bx, bz, btn=0)
        gj.step_game(p); used.append(p)
    return None


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    t0 = time.time()
    idx_of = {}
    rng_at = [0] * 65114
    rr = 0
    for i in range(65114):
        idx_of[rr] = i; rng_at[i] = rr; rr = next_rng(rr)
    def lfsr_dist(r1, r2):
        return (idx_of[r2] - idx_of[r1]) % 65114

    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, _ = C.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, p26 = C.load_m64(os.path.join(BASE, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    _, us_all = C.load_m64(C.US_M64)

    g_jp = jp_gen.create_game()
    for p in p26: g_jp.step_game(p)
    snap_26 = C.dump_mutable(jp_gen, g_jp)

    g_us = us_gen.create_game()
    for i in range(34685): g_us.step_game(us_all[i])
    all_pads = []
    sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=all_pads, prev_jp_btn=p26[-1].button, jp_gen=jp_gen)
    while sess.u_idx < 35167: sess.step_once()
    n_court = len(all_pads)
    r_base = sess.sj.rng
    snap_l4 = C.dump_mutable(jp_gen, g_jp)
    ctypes.c_uint16.from_address(sess.sj.base + C.JP["gRandomSeed16"]).value = sess.su.rng
    while sess.u_idx < 36572: sess.step_once()
    ref_pos = tuple(sess.sj.pos)
    base_court = all_pads[:n_court]
    bbh_1405 = all_pads[n_court:]

    # 1. Scan LFSR offsets +900..+1500 (right where n_gp=3..4 bonks land!) for >=58/68c targets!
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    rng_addr = C.JP["gRandomSeed16"]
    targets = {0xF534: (63, 288), 0x8C7D: (63, 630), 0x786A: (58, 189), 0x44C9: (58, 625)}
    i0 = idx_of[r_base]
    for st in range(900, 1500):
        rv = rng_at[(i0 + st) % 65114]
        C.restore_mutable(jp_gen, gj, snap_l4); sj.refresh_base()
        ctypes.c_uint16.from_address(sj.base + rng_addr).value = rv
        ok = True
        for k, p in enumerate(bbh_1405):
            gj.step_game(p)
            if k == 585 and sj.action == 0x20465: ok = False; break
        if ok and sj.level == 4 and sj.area == 1 and math.dist(sj.pos, ref_pos) < 5.0 and sj.coins >= 58:
            targets[rv] = (sj.coins, st)
            print(f"  Target: step=+{st:4d} rng=0x{rv:04x} -> c={sj.coins}/68!", flush=True)
    print(f"Total >=58c targets: {len(targets)} ({time.time()-t0:.1f}s)", flush=True)

    # 2. Build a 1-step fine-dust palette right at k=364 after n_gp=3 (which hits step=+936 cleanly at ef=+103f!)
    # AND n_gp=0, 1, 2, 4!
    C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
    for p in base_court[:364]: gj.step_game(p)
    snap_364 = C.dump_mutable(jp_gen, gj)
    A, B, Z = 0x8000, 0x4000, 0x2000
    def mk_gp():
        return [GamePad(A, 0, 0), GamePad(0, 0, 0), GamePad(0, 0, 0), GamePad(Z, 0, 0)] + [GamePad(0, 0, 0)] * 26

    # First check EXACT LFSR step of (n_gp, wait_w) for n_gp=0..4, w=0..20!
    step_samples = []
    for n_gp in (0, 1, 2, 3, 4):
        gp_seq = mk_gp() * n_gp
        for w in range(0, 22, 2):
            C.restore_mutable(jp_gen, gj, snap_364); sj.refresh_base()
            seq = gp_seq + [GamePad(0, 0, 0)] * w
            ok_p = True
            for p in seq:
                gj.step_game(p)
                if sj.level != 26 or sj.action == 0x1535: ok_p = False; break
            if not ok_p: continue
            tail = bonk_and_enter_act2(gj, sj)
            if tail is None: continue
            d = lfsr_dist(r_base, sj.rng)
            ef = 364 + len(seq) + len(tail) - n_court
            step_samples.append((d, ef, n_gp, w, sj.rng))
            if sj.rng in targets:
                co, st = targets[sj.rng]
                full_c = base_court[:364] + seq + tail
                out_p = os.path.join(OUT_DIR, f"seed_v2_nailed_c{co}_ef{ef:+d}_r{sj.rng:04x}.m64")
                C.save_m64(out_p, hdr_jp, list(p26) + full_c + bbh_1405)
                print(f"⭐⭐⭐ INSTANT HIT!! c={co}/68 step=+{st} rng=0x{sj.rng:04x} n_gp={n_gp} w={w} ef={ef:+d}f -> {out_p} ⭐⭐⭐", flush=True)
                if co >= 63: return

    print(f"Sampled {len(step_samples)} (n_gp, w) LFSR steps:", flush=True)
    for d, ef, ng, w, r in sorted(step_samples)[:20]:
        print(f"  step=+{d:4d} ef={ef:+4d}f (n_gp={ng}, w={w:2d}) rng=0x{r:04x}", flush=True)

    # 3. For each target with st in [min_d..max_d+150], pick the closest starting (n_gp, w) JUST BELOW target step
    # and run fine dust-braking / crouch-slide / dive steps right after gp_seq to hit the EXACT target step!
    rng_py = random.Random(636363)
    best_hit = None
    for n_gp in (3, 4, 2, 1, 0):
        gp_seq = mk_gp() * n_gp
        C.restore_mutable(jp_gen, gj, snap_364); sj.refresh_base()
        for p in gp_seq: gj.step_game(p)
        sn_gp = C.dump_mutable(jp_gen, gj)
        seen_d = set()
        for trial in range(350):
            if time.time() - t0 > 78.0: break
            C.restore_mutable(jp_gen, gj, sn_gp); sj.refresh_base()
            # Vary crouch-slide/brake/wait/dive length smoothly to sweep EVERY LFSR step!
            fine = []
            mode = rng_py.randint(0, 3)
            if mode == 0:
                # Run + brake (1..20f) + wait (0..12f)
                d1 = rng_py.randint(3, 14); d2 = rng_py.randint(1, 14); dw = rng_py.randint(0, 12)
                sx = rng_py.choice((-127, 0, 127)); sy = rng_py.choice((-127, 0, 127))
                if sx == 0 and sy == 0: sx = 127
                fine = [GamePad(0, sx, sy)] * d1 + [GamePad(0, -sx, -sy)] * d2 + [GamePad(0, 0, 0)] * dw
            elif mode == 1:
                # Crouch-slide (1..16f) + wait (0..12f)
                d1 = rng_py.randint(2, 10); d2 = rng_py.randint(1, 14); dw = rng_py.randint(0, 12)
                sx = rng_py.choice((-127, 127)); sy = rng_py.choice((-127, 127))
                fine = [GamePad(0, sx, sy)] * d1 + [GamePad(Z, sx, sy)] * d2 + [GamePad(0, 0, 0)] * dw
            elif mode == 2:
                # 1-2 dives + wait
                for _ in range(rng_py.randint(1, 2)):
                    fine += [GamePad(B, rng_py.choice((-127, 0, 127)), rng_py.choice((-127, 0, 127)))] + [GamePad(0, 0, 0)] * rng_py.randint(8, 16)
            else:
                # Single crouch/wait/punch + brake
                fine = [GamePad(B, 0, 0)] + [GamePad(0, 0, 0)] * rng_py.randint(10, 18) + [GamePad(0, 127, 0)] * rng_py.randint(4, 10) + [GamePad(0, -127, 0)] * rng_py.randint(2, 10)

            ok_p = True
            for p in fine:
                gj.step_game(p)
                if sj.level != 26 or sj.action == 0x1535: ok_p = False; break
            if not ok_p: continue
            tail = bonk_and_enter_act2(gj, sj)
            if tail is None: continue
            r = sj.rng
            d = lfsr_dist(r_base, r)
            seen_d.add(d)
            if r in targets:
                co, st = targets[r]
                full_c = base_court[:364] + gp_seq + fine + tail
                ef = len(full_c) - n_court
                # Verify full bbh_1405
                C.restore_mutable(jp_gen, gj, snap_26); sj.refresh_base()
                for p in full_c: gj.step_game(p)
                for p in bbh_1405: gj.step_game(p)
                dp = math.dist(sj.pos, ref_pos)
                if dp < 5.0 and sj.coins == co:
                    out_p = os.path.join(OUT_DIR, f"seed_v2_nailed_c{co}_ef{ef:+d}_r{r:04x}.m64")
                    C.save_m64(out_p, hdr_jp, list(p26) + full_c + bbh_1405)
                    print(f"⭐⭐⭐ NAILED TARGET!! c={co}/68 step=+{st} rng=0x{r:04x} n_gp={n_gp} ef={ef:+d}f d={dp:.2f}u -> {os.path.basename(out_p)} ({time.time()-t0:.1f}s)!! ⭐⭐⭐", flush=True)
                    if best_hit is None or (co, -ef) > (best_hit[0], best_hit[1]):
                        best_hit = (co, -ef, ef, r, out_p)
                    if co >= 63 and ef <= 180:
                        return
        if seen_d:
            print(f"  n_gp={n_gp}: covered {len(seen_d)} unique LFSR steps in [{min(seen_d)}..{max(seen_d)}] ({time.time()-t0:.1f}s)", flush=True)
    print(f"Finished ({time.time()-t0:.1f}s). Best hit: {best_hit}", flush=True)


if __name__ == "__main__":
    main()
