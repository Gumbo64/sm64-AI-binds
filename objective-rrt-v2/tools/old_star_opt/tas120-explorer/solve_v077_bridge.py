#!/usr/bin/env python3
"""Solve V077 THI:100c+S3 exact-RNG (0x8a22) via 2-frame coupled perturbation lock-in:
  1. Replay 94629..95876 + d=1 GP land (squishes BOTH Huge Goombas o24 & o30 -> aliveG=0!)
  2. Leg 1 (+56f): Collect BOTH Blue Coins -> c=76!
  3. Leg 2: Walk safely to (-2470.8, -511.0, 4688.6), snap cam via 5 C-R taps, then 14f walk+decel+Z-crouch
     with 2-frame coupled perturbations hitting EXACT US f=96000 (-2309.9402, -511.0, 4751.0874), fv=13.060, yaw=13262!
  4. Leg 3: Replay us_pads[96000:96910] (camera-compensated + progressive BLJ hop lock if needed) -> 81* cs_thi=0x47 L6A2!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import json
import math
import os
import random
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def stick_to(s, tx, tz, mag=127):
    rel = math.atan2(tx - s.pos[0], tz - s.pos[2]) - (s.lakitu_yaw * math.pi / 32768.0)
    return max(-127, min(127, int(round(mag * math.sin(rel))))), max(-127, min(127, int(round(-mag * math.cos(rel)))))


def find_bcs(s):
    pool = s.base + jc.JP["gObjectPool"]
    res = []
    for i in range(240):
        a = pool + i * 0x260
        if not (ctypes.c_int16.from_address(a + 0x74).value & 1):
            continue
        if ctypes.c_uint32.from_address(a + 0x130).value == 0x10:
            ox, oy, oz = [ctypes.c_float.from_address(a + 0xA0 + 4 * k).value for k in range(3)]
            if ((ox + 3300) ** 2 + (oz - 2700) ** 2) ** 0.5 < 700:
                res.append((i, ox, oy, oz))
    return res


def main():
    t0 = time.time()
    rng = random.Random(42)
    us_gen = SM64GameGenerator.from_file("/workspaces/sm64-combined/sm64-binds/baserom.us.z64")
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_v076 = jc.load_m64(os.path.join(BASE, "runs/old_star_opt/coin100-runner/v076_s1s2_prefix.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    # Record exact US state + cam + intendedYaw/intendedMag for u=96000..96910
    gu = us_gen.create_game()
    su = jc.FastState(gu, jc.US)
    for i in range(96000):
        gu.step_game(us_pads[i])
    us_cam = {}
    us_st = {}
    us_iyaw = {}
    us_imag = {}
    for u in range(96000, 96910):
        us_cam[u] = su.lakitu_yaw
        us_st[u] = (su.pos, su.fvel, su.yaw, su.action)
        gu.step_game(us_pads[u])
        ms_u = su.base + jc.US["gMarioStates"]
        us_iyaw[u] = ctypes.c_int16.from_address(ms_u + 0x24).value
        us_imag[u] = ctypes.c_float.from_address(ms_u + 0x20).value

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in jp_v076:
        g.step_game(p)
    for ui in range(94300, 94629):
        g.step_game(us_pads[ui])
    ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = 0x8A22

    pre_pads = []
    ui = 94629
    synced = set()
    while ui < 95876:
        if s.dialog == 9 and 9 not in synced:
            synced.add(9)
            dk = 0
            while s.dialog == 9 and dk < 100:
                p = GamePad(0x8000 if dk % 2 == 0 else 0x4000, 0, 0)
                g.step_game(p); pre_pads.append(p); dk += 1
            ui = 95794
            continue
        p = us_pads[ui]
        g.step_game(p); pre_pads.append(p); ui += 1
    for p in list(us_pads[95876:95895]) + [us_pads[95894]] + list(us_pads[95895:95926]):
        g.step_game(p); pre_pads.append(p)

    # Leg 1 + Leg 2a
    bridge = []
    for step in range(90):
        if s.coins >= 76:
            break
        bcs = find_bcs(s)
        if bcs:
            bcs.sort(key=lambda b: (b[1] - s.pos[0]) ** 2 + (b[3] - s.pos[2]) ** 2)
            _, tx, ty, tz = bcs[0]
            sx, sy = stick_to(s, tx, tz)
            btn = 0x8000 if (ty > s.pos[1] + 80 and ((tx - s.pos[0]) ** 2 + (tz - s.pos[2]) ** 2) ** 0.5 < 160) else 0
            p = GamePad(btn, sx, sy)
        else:
            sx, sy = stick_to(s, -3204.0, 2528.0)
            p = GamePad(0, sx, sy)
        g.step_game(p); bridge.append(p)
    for tx_w, tz_w, tol_w, mag in [(-3100.0, 3200.0, 140.0, 127), (-2650.0, 4400.0, 100.0, 127), (-2495.0, 4650.0, 35.0, 65)]:
        for _ in range(120):
            if math.hypot(tx_w - s.pos[0], tz_w - s.pos[2]) < tol_w and abs(s.pos[1] + 511.0) < 1.0:
                break
            sx, sy = stick_to(s, tx_w, tz_w, mag=mag)
            p = GamePad(0, sx, sy); g.step_game(p); bridge.append(p)
    for _ in range(14):
        p = GamePad(0, 0, 0); g.step_game(p); bridge.append(p)
    for _ in range(5):
        p = GamePad(0x0001, 0, 0); g.step_game(p); bridge.append(p)
        for _ in range(15):
            p = GamePad(0, 0, 0); g.step_game(p); bridge.append(p)
    sn_st = jc.dump_mutable(jp_gen, g)

    # Leg 2b: Proven 12 walk + 1 decel + 1 Z-crouch = 14f (exact task-4215 seed that locked 96004..96012 to 0.01u!)
    tx, tz, tyaw, tfv = -2309.940185546875, 4751.08740234375, 13262, 13.060
    cur = []
    for k in range(12):
        sx, sy = stick_to(s, tx, tz, mag=62 if k < 10 else 44)
        p = GamePad(0, sx, sy); g.step_game(p); cur.append(p)
    p = GamePad(0, 0, 0); g.step_game(p); cur.append(p)
    sx, sy = stick_to(s, tx, tz, mag=48)
    p = GamePad(0x2000, sx, sy); g.step_game(p); cur.append(p)

    def ev_96000(seq):
        jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
        for p in seq: g.step_game(p)
        dy = abs(((s.yaw - tyaw + 32768) % 65536) - 32768)
        ap = 0.0 if (s.action == 0x04808459 and abs(s.pos[1] + 511.0) < 0.1) else 5000.0
        err = math.hypot(s.pos[0] - tx, s.pos[2] - tz) * 40.0 + abs(s.fvel - tfv) * 80.0 + dy * 2.0 + ap
        return err, s.pos, s.fvel, s.yaw, s.lakitu_yaw, s.action

    be = ev_96000(cur)
    free_idx = list(range(12)) + [13]
    for phase_scale, n_iters in [(20, 600), (8, 600), (3, 600), (1, 500)]:
        for _ in range(n_iters):
            cand = list(cur)
            k_mut = 2 if rng.random() < 0.7 else 1
            for idx in rng.sample(free_idx, k_mut):
                op = cand[idx]
                nx = max(-80, min(80, op.stick_x + rng.randint(-phase_scale, phase_scale)))
                ny = max(-80, min(80, op.stick_y + rng.randint(-phase_scale, phase_scale)))
                cand[idx] = GamePad(op.button, nx, ny)
            info = ev_96000(cand)
            if info[0] < be[0]:
                be = info; cur = cand
        if be[0] < 0.15:
            break
    print(f"Opt @96000: err={be[0]:.4f} act=0x{be[5]:x} pos=({be[1][0]:.4f},{be[1][2]:.4f}) fv={be[2]:.4f} yaw={be[3]} cam={be[4]} (dt={time.time()-t0:.1f}s)", flush=True)

    # Snapshot right at f=96000!
    jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
    for p in cur: g.step_game(p)
    sn_96000 = jc.dump_mutable(jp_gen, g)

    def comp_pad(op, ui_idx, s_cur):
        if ui_idx == 96014 or (ui_idx in us_imag and us_imag[ui_idx] == 0.0):
            return GamePad(op.button, 0, 0)
        if ui_idx in us_cam and (op.stick_x or op.stick_y):
            ang = (s_cur.lakitu_yaw - us_cam[ui_idx]) * math.pi / 32768.0
            nsx = max(-127, min(127, int(round(op.stick_x * math.cos(ang) + op.stick_y * math.sin(ang)))))
            nsy = max(-127, min(127, int(round(op.stick_y * math.cos(ang) - op.stick_x * math.sin(ang)))))
            return GamePad(op.button, nsx, nsy)
        return op

    blj = []
    for uu in range(96000, 96030):
        p = comp_pad(us_pads[uu], uu, s)
        g.step_game(p); blj.append(p)

    # Fast local-snapshot hop-by-hop lock-in!
    n_cur = len(cur)
    hop_targets = [96004, 96007, 96010, 96012, 96015, 96017, 96019, 96021, 96023, 96025, 96027, 96030]
    full_blj = list(cur) + list(blj)
    prev_k = n_cur
    for end_u in hop_targets:
        end_k = n_cur + (end_u - 96000)
        start_k = 6 if end_u == 96004 else max(n_cur, prev_k - 2)
        # Launch 1f early on u=96029 -> match exact US u=96031 launch state (-2835.979, -511.0, 4593.894, fv=-377.33)!
        tp, tfv_u, tyaw_u, tact_u = us_st[96031 if end_u == 96030 else end_u]
        # Snapshot right at start_k (10x faster eval!)
        jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
        for p in full_blj[:start_k]: g.step_game(p)
        sn_hop = jc.dump_mutable(jp_gen, g)

        def ev_hop(sub_seq):
            jc.restore_mutable(jp_gen, g, sn_hop); s.refresh_base()
            for p in sub_seq: g.step_game(p)
            dy = abs(((s.yaw - tyaw_u + 32768) % 65536) - 32768)
            bonk_pen = 5000.0 if (tfv_u < -10.0 and s.fvel > tfv_u * 0.80) else 0.0
            err = (math.hypot(s.pos[0] - tp[0], s.pos[2] - tp[2]) * 15.0
                   + abs(s.pos[1] - tp[1]) * 25.0
                   + abs(s.fvel - tfv_u) * 25.0
                   + dy * 10.0
                   + bonk_pen
                   + (0.0 if s.action == tact_u else 150.0))
            return err, s.pos, s.fvel, s.action, s.yaw

        sub = list(full_blj[start_k:end_k])
        bh = ev_hop(sub)
        if end_u >= 96017:
            print(f"    raw u={end_u}: err={bh[0]:.3f} act=0x{bh[3]:x} pos=({bh[1][0]:.4f},{bh[1][1]:.1f},{bh[1][2]:.4f}) fv={bh[2]:.2f} yaw={bh[4]}", flush=True)
        thresh = 0.015 if end_u >= 96017 else 0.20
        if bh[0] > thresh:
            hop_idxs = [i - start_k for i in range(start_k, end_k) if i not in (12, n_cur + 14)]
            for sc, iters in [(48, 600), (20, 600), (8, 600), (3, 600), (1, 500)]:
                for _ in range(iters):
                    cand = list(sub)
                    k_mut = 2 if (len(hop_idxs) >= 2 and rng.random() < 0.65) else 1
                    for idx in rng.sample(hop_idxs, k_mut):
                        op = cand[idx]
                        lo, hi = (-80, 80) if (start_k + idx) < n_cur else (-127, 127)
                        cand[idx] = GamePad(op.button, max(lo, min(hi, op.stick_x + rng.randint(-sc, sc))),
                                            max(lo, min(hi, op.stick_y + rng.randint(-sc, sc))))
                    info = ev_hop(cand)
                    if info[0] < bh[0]:
                        bh = info; sub = cand
                if bh[0] < thresh * 0.7:
                    break
            full_blj[start_k:end_k] = sub
            # If still > 0.05 on critical hops (>= 96017), widen lookback by 6 frames and polish!
            w_thresh = 0.05 if end_u >= 96017 else 0.8
            if bh[0] > w_thresh and start_k > n_cur:
                w_start = max(n_cur, start_k - 6)
                jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
                for p in full_blj[:w_start]: g.step_game(p)
                sn_w = jc.dump_mutable(jp_gen, g)
                def ev_w(sub_seq):
                    jc.restore_mutable(jp_gen, g, sn_w); s.refresh_base()
                    for p in sub_seq: g.step_game(p)
                    bonk_pen = 5000.0 if (tfv_u < -10.0 and s.fvel > tfv_u * 0.80) else 0.0
                    err = (math.hypot(s.pos[0] - tp[0], s.pos[2] - tp[2]) * 15.0
                           + abs(s.pos[1] - tp[1]) * 25.0
                           + abs(s.fvel - tfv_u) * 25.0
                           + bonk_pen
                           + (0.0 if s.action == tact_u else 150.0))
                    return err, s.pos, s.fvel, s.action, s.yaw
                sub_w = list(full_blj[w_start:end_k])
                w_idxs = [i - w_start for i in range(w_start, end_k) if i not in (12, n_cur + 14)]
                for sc, iters in [(48, 800), (18, 800), (6, 800), (2, 600), (1, 500)]:
                    for _ in range(iters):
                        cand = list(sub_w)
                        k_mut = 2 if (len(w_idxs) >= 2 and rng.random() < 0.7) else 1
                        for idx in rng.sample(w_idxs, k_mut):
                            op = cand[idx]
                            cand[idx] = GamePad(op.button, max(-127, min(127, op.stick_x + rng.randint(-sc, sc))),
                                                max(-127, min(127, op.stick_y + rng.randint(-sc, sc))))
                        info = ev_w(cand)
                        if info[0] < bh[0]:
                            bh = info; sub_w = cand
                    if bh[0] < thresh * 0.7:
                        break
                full_blj[w_start:end_k] = sub_w
        print(f"  HOP u={end_u}: err={bh[0]:.4f} act=0x{bh[3]:x} pos=({bh[1][0]:.4f},{bh[1][1]:.1f},{bh[1][2]:.4f}) fv={bh[2]:.2f} (tgt {tfv_u:.2f}) yaw={bh[4]}", flush=True)
        # Re-project remaining BLJ frames after end_u with updated camera!
        jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
        for p in full_blj[:end_k]: g.step_game(p)
        for uu in range(end_u, 96030):
            p = comp_pad(us_pads[uu], uu, s)
            full_blj[n_cur + (uu - 96000)] = p
            g.step_game(p)
        prev_k = end_k

    # Insert the 1 in-place 0x479 frame (GamePad(0x8000, 0, 0)) right before the final launch frame so animFrame matches US u=96031 EXACTLY!
    full_blj = full_blj[:-1] + [GamePad(0x8000, 0, 0), full_blj[-1]]
    cur = full_blj[:n_cur]
    blj = full_blj[n_cur:]

    # Replay FULL rest of V077 (u=96031..96910) with EXACT intendedYaw lock (1-step Newton correction against SM64's own camera->yaw)!
    jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
    for p in full_blj: g.step_game(p)
    f_in = len(pre_pads) + len(bridge) + len(full_blj)
    ui = 96031; synced = {9}; tail = list(blj)
    sn_96135 = None; tail_idx_96135 = None
    print(f"\n--- Leg 3 post-BLJ launch (f_in={f_in}, pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}), fv={s.fvel:.1f}, cam={s.lakitu_yaw}) ---", flush=True)
    while ui < 96910 and f_in < 2700:
        if ui == 96135:
            sn_96135 = jc.dump_mutable(jp_gen, g)
            tail_idx_96135 = len(tail)
        if s.dialog in (31, 13) and s.dialog not in synced:
            did = s.dialog; synced.add(did)
            us_close = {31: 96523, 13: 96762}[did]
            dk = 0
            while s.dialog == did and dk < 100:
                p = GamePad(0x8000 if dk % 2 == 0 else 0x4000, 0, 0)
                g.step_game(p); tail.append(p); f_in += 1; dk += 1
            print(f"  SYNC DIALOG_{did:02d} (dk={dk}) @ f_in={f_in} ui->{us_close} st={s.stars} c={s.coins}", flush=True)
            ui = us_close; continue
        op = us_pads[ui]
        p = comp_pad(op, ui, s)
        if ui in us_imag and us_imag[ui] > 0.01 and (p.stick_x or p.stick_y):
            sn_1 = jc.dump_mutable(jp_gen, g)
            g.step_game(p)
            ms_j = s.base + jc.JP["gMarioStates"]
            jp_iyaw = ctypes.c_int16.from_address(ms_j + 0x24).value
            jp_imag = ctypes.c_float.from_address(ms_j + 0x20).value
            d = ((us_iyaw[ui] - jp_iyaw + 32768) % 65536) - 32768
            tgt_yaw_chk = us_st[ui + 1][2] if (ui <= 96145 and (ui + 1) in us_st) else s.yaw
            tgt_act_chk = us_st[ui + 1][3] if (ui <= 96145 and (ui + 1) in us_st) else s.action
            tgt_fv_chk = us_st[ui + 1][1] if (ui <= 96145 and (ui + 1) in us_st) else s.fvel
            if abs(d) > 3 or abs(jp_imag - us_imag[ui]) > 0.2 or s.yaw != tgt_yaw_chk or s.action != tgt_act_chk or abs(s.fvel - tgt_fv_chk) > 0.5:
                ang = d * math.pi / 32768.0
                nsx = max(-127, min(127, int(round(p.stick_x * math.cos(ang) - p.stick_y * math.sin(ang)))))
                nsy = max(-127, min(127, int(round(p.stick_y * math.cos(ang) + p.stick_x * math.sin(ang)))))
                p2 = GamePad(p.button, nsx, nsy)
                jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base()
                g.step_game(p2)
                ms_j = s.base + jc.JP["gMarioStates"]
                jp_iyaw2 = ctypes.c_int16.from_address(ms_j + 0x24).value
                jp_imag2 = ctypes.c_float.from_address(ms_j + 0x20).value
                d2 = ((us_iyaw[ui] - jp_iyaw2 + 32768) % 65536) - 32768
                if abs(d2) + abs(jp_imag2 - us_imag[ui]) * 50.0 < abs(d) + abs(jp_imag - us_imag[ui]) * 50.0:
                    p = p2; d = d2; jp_imag = jp_imag2
                else:
                    jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base()
                    g.step_game(p)
                # Fine 5x5 polish + exact yaw/pos/fv/act lock on hyper-speed slide (u=96031..96145)!
                tgt_pos, tgt_fv, tgt_yaw, tgt_act = us_st[ui + 1] if (ui + 1) in us_st else (None, 0, None, None)
                def score_step():
                    ms_j = s.base + jc.JP["gMarioStates"]
                    jy = ctypes.c_int16.from_address(ms_j + 0x24).value
                    jm = ctypes.c_float.from_address(ms_j + 0x20).value
                    sc = abs(((us_iyaw[ui] - jy + 32768) % 65536) - 32768) + abs(jm - us_imag[ui]) * 50.0
                    if tgt_yaw is not None and ui <= 96145:
                        sy_err = abs(((tgt_yaw - s.yaw + 32768) % 65536) - 32768)
                        pos_err = math.hypot(s.pos[0] - tgt_pos[0], s.pos[2] - tgt_pos[2]) * 10.0 + abs(s.pos[1] - tgt_pos[1]) * 30.0
                        fv_err = abs(s.fvel - tgt_fv) * 80.0
                        act_pen = 0.0 if s.action == tgt_act else 50000.0
                        sc += sy_err * 30.0 + pos_err + fv_err + act_pen
                    return sc
                best_p, best_sc = p, score_step()
                if best_sc > 4.0:
                    if ui <= 96145 and tgt_yaw is not None and best_sc > 40.0:
                        base_ang = math.atan2(best_p.stick_x, -best_p.stick_y)
                        base_mag = min(127.0, math.hypot(op.stick_x, op.stick_y))
                        mags = [base_mag] if base_mag < 70 else [74.0, 86.0, 98.0, 112.0, 127.0]
                        for da in range(-1800, 1801, 20):
                            a = base_ang + da * math.pi / 32768.0
                            for rm in mags:
                                nx = max(-127, min(127, int(round(rm * math.sin(a)))))
                                ny = max(-127, min(127, int(round(-rm * math.cos(a)))))
                                jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base()
                                g.step_game(GamePad(p.button, nx, ny))
                                sc_v = score_step()
                                if sc_v < best_sc:
                                    best_sc = sc_v; best_p = GamePad(p.button, nx, ny)
                            if best_sc < 10.0:
                                break
                    bx, by = best_p.stick_x, best_p.stick_y
                    r_win = (-3, -2, -1, 0, 1, 2, 3) if ui <= 96145 else (-2, -1, 0, 1, 2)
                    for dx in r_win:
                        for dy_s in r_win:
                            if dx == 0 and dy_s == 0: continue
                            nx, ny = max(-127, min(127, bx + dx)), max(-127, min(127, by + dy_s))
                            jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base()
                            g.step_game(GamePad(p.button, nx, ny))
                            sc_v = score_step()
                            if sc_v < best_sc:
                                best_sc = sc_v; best_p = GamePad(p.button, nx, ny)
                    p = best_p
                    jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base()
                    g.step_game(p)
        else:
            g.step_game(p)
        tail.append(p); f_in += 1; ui += 1
        # Seam-free beach climb at u=96141 + 19f flat-sand steer -> EXACT US u=96160 (7229.9, -1535.0, -5831.5)!
        if ui == 96141 and sn_96135 is not None and (abs(s.pos[1] + 1535.0) > 2.0 or s.pos[0] < 5680.0):
            up141, ufv141, uy141, ua141 = us_st[96141]
            sub141 = list(tail[tail_idx_96135:])  # u=96135..96140 (6 frames)
            def ev141(seq):
                jc.restore_mutable(jp_gen, g, sn_96135); s.refresh_base()
                for q in seq: g.step_game(q)
                on_beach = (s.pos[0] > 5680.0 and abs(s.pos[1] + 1535.0) < 2.0 and s.fvel < -95.0)
                ap = 0.0 if on_beach else 50000.0
                return math.hypot(s.pos[0] - up141[0], s.pos[2] - up141[2]) * 10.0 + abs(s.pos[1] - up141[1]) * 30.0 + abs(s.fvel - ufv141) * 50.0 + ap, s.pos, s.fvel, s.action
            b141 = ev141(sub141)
            for sc, iters in [(48, 600), (16, 500), (5, 400), (1, 300)]:
                for _ in range(iters):
                    cand = list(sub141)
                    for idx in rng.sample([0, 2, 3, 4, 5], rng.choice([1, 2])):  # skip idx 1 (u=96136 deadzone)
                        op_c = cand[idx]
                        cand[idx] = GamePad(op_c.button, max(-127, min(127, op_c.stick_x + rng.randint(-sc, sc))),
                                            max(-127, min(127, op_c.stick_y + rng.randint(-sc, sc))))
                    inf = ev141(cand)
                    if inf[0] < b141[0]:
                        b141 = inf; sub141 = cand
            tail[tail_idx_96135:] = sub141
            jc.restore_mutable(jp_gen, g, sn_96135); s.refresh_base()
            for q in sub141: g.step_game(q)
            print(f"  >>> BEACH CLIMB u=96141: act=0x{s.action:x} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) fv={s.fvel:.2f} <<<", flush=True)
            # Now optimize u=96141..96160 (19 frames on flat y=-1535.0 sand!) to hit EXACT US u=96160!
            sn_141 = jc.dump_mutable(jp_gen, g)
            up160, ufv160, uy160, ua160 = us_st[96160]
            sub160 = []
            for uu in range(96141, 96160):
                q = comp_pad(us_pads[uu], uu, s)
                g.step_game(q); sub160.append(q)
            def ev160(seq):
                jc.restore_mutable(jp_gen, g, sn_141); s.refresh_base()
                for q in seq: g.step_game(q)
                dy = abs(((s.yaw - uy160 + 32768) % 65536) - 32768)
                ap = 0.0 if (s.action == ua160 and abs(s.pos[1] - up160[1]) < 2.0) else 50000.0
                return math.hypot(s.pos[0] - up160[0], s.pos[2] - up160[2]) * 20.0 + abs(s.fvel - ufv160) * 50.0 + dy * 3.0 + ap, s.pos, s.fvel, s.yaw, s.action
            b160 = ev160(sub160)
            for sc, iters in [(48, 800), (20, 800), (8, 800), (3, 700), (1, 500)]:
                for _ in range(iters):
                    cand = list(sub160)
                    for idx in rng.sample(range(19), rng.choice([1, 2])):
                        op_c = cand[idx]
                        cand[idx] = GamePad(op_c.button, max(-127, min(127, op_c.stick_x + rng.randint(-sc, sc))),
                                            max(-127, min(127, op_c.stick_y + rng.randint(-sc, sc))))
                    inf = ev160(cand)
                    if inf[0] < b160[0]:
                        b160 = inf; sub160 = cand
                if b160[0] < 5.0:
                    break
            jc.restore_mutable(jp_gen, g, sn_141); s.refresh_base()
            for q in sub160: g.step_game(q)
            tail.extend(sub160); f_in += 19; ui = 96160
            print(f"  >>> REJOIN LOCK u=96160: err={b160[0]:.2f} act=0x{s.action:x} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) US=({up160[0]:.1f},{up160[1]:.1f},{up160[2]:.1f}) fv={s.fvel:.2f}(US {ufv160:.2f}) <<<", flush=True)
            # Optimize u=96160..96176 (17 flat-sand frames) + A+Z (0xa000) GP-stop -> EXACT US u=96179 (7014.88, -1515.0, -4591.42, yaw=-27824) to <0.1u (1f faster!)
            sn_160 = jc.dump_mutable(jp_gen, g)
            up179, ufv179, uy179, ua179 = us_st[96179]
            sub179 = []
            for uu in range(96160, 96177):
                q = comp_pad(us_pads[uu], uu, s)
                g.step_game(q); sub179.append(q)
            sub179.append(GamePad(0xA000, 0, 0))
            def ev179(seq):
                jc.restore_mutable(jp_gen, g, sn_160); s.refresh_base()
                for q in seq: g.step_game(q)
                dy = abs(((s.yaw - uy179 + 32768) % 65536) - 32768)
                ap = 0.0 if (s.action == ua179 and abs(s.pos[1] - up179[1]) < 2.0) else 50000.0
                return math.hypot(s.pos[0] - up179[0], s.pos[2] - up179[2]) * 40.0 + abs(s.pos[1] - up179[1]) * 40.0 + abs(s.fvel - ufv179) * 50.0 + dy * 2.0 + ap, s.pos, s.fvel, s.yaw, s.action
            b179 = ev179(sub179)
            for sc, iters in [(48, 900), (20, 900), (8, 900), (3, 800), (1, 700)]:
                for _ in range(iters):
                    cand = list(sub179)
                    for idx in rng.sample(range(17), rng.choice([1, 2])):
                        op_c = cand[idx]
                        cand[idx] = GamePad(op_c.button, max(-127, min(127, op_c.stick_x + rng.randint(-sc, sc))),
                                            max(-127, min(127, op_c.stick_y + rng.randint(-sc, sc))))
                    inf = ev179(cand)
                    if inf[0] < b179[0]:
                        b179 = inf; sub179 = cand
                if b179[0] < 0.5:
                    break
            # Joint 37-frame polish from sn_141 -> EXACT US u=96179 (collapses 15u -> <0.02u!)
            joint179 = list(sub160) + list(sub179)  # len = 19 + 18 = 37; last frame is 0xa000 GP stop!
            def ev_j179(seq):
                jc.restore_mutable(jp_gen, g, sn_141); s.refresh_base()
                for q in seq: g.step_game(q)
                dy = abs(((s.yaw - uy179 + 32768) % 65536) - 32768)
                ap = 0.0 if (s.action == ua179 and abs(s.pos[1] - up179[1]) < 2.0) else 50000.0
                return math.hypot(s.pos[0] - up179[0], s.pos[2] - up179[2]) * 40.0 + abs(s.pos[1] - up179[1]) * 40.0 + abs(s.fvel - ufv179) * 50.0 + dy * 2.0 + ap, s.pos, s.fvel, s.yaw, s.action
            bj = ev_j179(joint179)
            for sc, iters in [(36, 900), (14, 900), (5, 900), (2, 800), (1, 700)]:
                for _ in range(iters):
                    cand = list(joint179)
                    for idx in rng.sample(range(36), rng.choice([1, 2])):
                        op_c = cand[idx]
                        cand[idx] = GamePad(op_c.button, max(-127, min(127, op_c.stick_x + rng.randint(-sc, sc))),
                                            max(-127, min(127, op_c.stick_y + rng.randint(-sc, sc))))
                    inf = ev_j179(cand)
                    if inf[0] < bj[0]:
                        bj = inf; joint179 = cand
                if bj[0] < 0.25:
                    break
            jc.restore_mutable(jp_gen, g, sn_141); s.refresh_base()
            for q in joint179: g.step_game(q)
            tail[-19:] = joint179[:19]
            tail.extend(joint179[19:])
            f_in += 18; ui = 96179
            print(f"  >>> FULL-STOP LOCK u=96179: err={bj[0]:.4f} act=0x{s.action:x} pos=({s.pos[0]:.3f},{s.pos[1]:.1f},{s.pos[2]:.3f}) US=({up179[0]:.3f},{up179[1]:.1f},{up179[2]:.3f}) fv={s.fvel:.2f} yaw={s.yaw}(US {uy179}) <<<", flush=True)
            out_dir = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng")
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "_v077_chk_96179.json"), "w") as fp:
                json.dump([[q.button, q.stick_x, q.stick_y] for q in (pre_pads + bridge + cur + tail)], fp)
        if ui in (96180, 96200, 96240, 96284, 96285, 96340, 96366, 96380, 96401, 96405, 96410, 96434, 96493, 96555, 96660, 96780):
            up = us_st[ui][0] if ui in us_st else (0,0,0)
            ua = us_st[ui][3] if ui in us_st else 0
            print(f"  f={f_in:4d} u={ui}: L{s.level}A{s.area} st={s.stars} c={s.coins:3d} act=0x{s.action:8x}(US 0x{ua:x}) pos=({s.pos[0]:7.1f},{s.pos[1]:6.1f},{s.pos[2]:7.1f}) US=({up[0]:7.1f},{up[1]:6.1f},{up[2]:7.1f}) fv={s.fvel:6.1f}", flush=True)
        if s.level == 6 and s.stars < 81:
            print(f"  ABORT: died to L6 at f={f_in} u={ui}", flush=True)
            break
        if s.stars >= 81 and s.level == 6 and s.area == 2 and not s.in_save_menu():
            cs_v = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 12).value
            print(f"\n>>> BOOOOOOOOOOOM!! V077 @ 0x8a22 COMPLETE!! course={f_in}f (US=2266f, delta={f_in-2266:+d}f!!) st={s.stars} cs_thi=0x{cs_v:02x} exit_rng=0x{s.rng:04x} (dt={time.time()-t0:.1f}s) <<<", flush=True)
            out_dir = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng")
            os.makedirs(out_dir, exist_ok=True)
            with open(os.path.join(out_dir, "_v077_course_best.json"), "w") as fp:
                json.dump({"course_dur": f_in, "exit_rng": f"0x{s.rng:04x}",
                           "course_pads": [[q.button, q.stick_x, q.stick_y] for q in (pre_pads + bridge + cur + tail)]}, fp)
            return


if __name__ == "__main__":
    main()
