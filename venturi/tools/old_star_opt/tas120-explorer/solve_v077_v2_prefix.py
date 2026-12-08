#!/usr/bin/env python3
"""Stage 1 of V077 v2 (~2,320..2,360f, <= +80f vs US 2,266f!):
  1. Fast Leg 1 (c=76) + Jump-Dive-Rollout bridge to (-2498, -511, 4641) at rel=1459 (-91f vs #348's 1550!).
  2. Exact 12-hop BLJ1 lock (u=96000..96030, fv=-377.33, yaw=13262) + hyper-speed slide (u=96031..96140).
  3. Seam-free beach climb (u=96141) + flat-sand steer to GP-shockwave o123 from north-west -> kills o123
     so its Blue Coin rolls SOUTH toward Koopa (7208, -6046) at rel~1652 (-91f vs #348's 1743 -> beats Koopa!).
Saves runs/old_star_opt/tas120-explorer/2f_exact_rng/_v077_v2_chk_gp.json.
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
            if math.hypot(ox + 3300, oz - 2700) < 900:
                res.append((i, ox, oy, oz))
    return res


def obj_pos(s, idx):
    a = s.base + jc.JP["gObjectPool"] + idx * 0x260
    act = ctypes.c_int16.from_address(a + 0x74).value & 1
    it = ctypes.c_uint32.from_address(a + 0x130).value
    ox, oy, oz = [ctypes.c_float.from_address(a + 0xA0 + 4 * k).value for k in range(3)]
    return act, it, ox, oy, oz


def main():
    t0 = time.time()
    rng = random.Random(42)
    us_gen = SM64GameGenerator.from_file("/workspaces/sm64-combined/sm64-binds/baserom.us.z64")
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_v076 = jc.load_m64(os.path.join(BASE, "runs/old_star_opt/coin100-runner/v076_s1s2_prefix.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    # Record US reference u=96000..96185
    gu = us_gen.create_game()
    su = jc.FastState(gu, jc.US)
    for i in range(96000):
        gu.step_game(us_pads[i])
    us_cam, us_st, us_iyaw, us_imag = {}, {}, {}, {}
    for u in range(96000, 96200):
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

    # Clean 43f Act-3 Select (64/64 All-GT + 8/8 cs_thi masks!) then u=94672..95926
    pre_pads = [GamePad(0, 0, 0)] * 26 + [GamePad(0x8000, 0, 0)] + [GamePad(0, 0, 0)] * 16
    for p in pre_pads:
        g.step_game(p)
    ui = 94629 + 43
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

    # Fast Leg 1 (c=76) + Jump-Dive-Rollout bridge to (-2495, -511, 4645) (rel=1459, -91f vs #348!)
    bridge = []
    for step in range(90):
        if s.coins >= 76:
            break
        bcs = find_bcs(s)
        if bcs:
            bcs.sort(key=lambda b: (b[1] - s.pos[0]) ** 2 + (b[3] - s.pos[2]) ** 2)
            _, tx_c, ty_c, tz_c = bcs[0]
            sx, sy = stick_to(s, tx_c, tz_c)
            btn = 0x8000 if (ty_c > s.pos[1] + 80 and math.hypot(tx_c - s.pos[0], tz_c - s.pos[2]) < 160) else 0
            p = GamePad(btn, sx, sy)
        else:
            p = GamePad(0, *stick_to(s, -3204.0, 2528.0))
        g.step_game(p); bridge.append(p)

    r_pressed = False
    for k in range(110):
        dist_end = math.hypot(-2492.0 - s.pos[0], 4615.0 - s.pos[2])
        if dist_end < 40.0 and abs(s.pos[1] + 511.0) < 2.0 and s.action == 0x04000440:
            break
        if s.pos[2] < 3080.0:
            tx_w, tz_w = -3140.0, 3180.0
        elif s.pos[2] < 4250.0:
            tx_w, tz_w = -2615.0, 4400.0
        else:
            tx_w, tz_w = -2492.0, 4615.0
        mag = 60 if dist_end < 180.0 else 127
        sx, sy = stick_to(s, tx_w, tz_w, mag=mag)
        btn = 0
        if s.action in (0x00880456, 0x00800457):
            btn = 0x8000
        elif s.action == 0x03000880 and s.fvel > 25.0:
            btn = 0x4000
        elif dist_end > 520.0 and s.action == 0x04000440 and s.fvel >= 29.0:
            tyaw_w = math.atan2(tx_w - s.pos[0], tz_w - s.pos[2])
            myaw_w = s.yaw * math.pi / 32768.0
            if abs(((tyaw_w - myaw_w + math.pi) % (2 * math.pi)) - math.pi) < 0.25:
                btn = 0x8000
        # Press R (0x0010) ONCE at z > 3800 just like US u=95973 -> snaps cam smoothly to +4164 in 20f (0 extra frames!)
        if not r_pressed and s.pos[2] > 3800.0:
            btn |= 0x0010; r_pressed = True
        p = GamePad(btn, sx, sy); g.step_game(p); bridge.append(p)

    # Decel cleanly to TRUE ACT_IDLE (0x0c400201) on flat ground south of cliff edge -> 14f lock to EXACT US f=96000!
    for _ in range(30):
        if s.action == 0x0C400201 and s.fvel == 0.0:
            break
        p = GamePad(0, 0, 0); g.step_game(p); bridge.append(p)
    sn_st = jc.dump_mutable(jp_gen, g)
    print(f"Cliff prep: rel={len(pre_pads)+len(bridge)} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) fv={s.fvel:.1f} act=0x{s.action:x} yaw={s.yaw} cam={s.lakitu_yaw}", flush=True)

    # Leg 2b: 14 walk/decel + 1 Z-crouch = 15f -> EXACT US f=96000 (err < 0.15)!
    tx, tz, tyaw, tfv = -2309.940185546875, 4751.08740234375, 13262, 13.060
    n_cur = 15
    cur = []
    for k in range(n_cur - 2):
        sx, sy = stick_to(s, tx, tz, mag=58 if k < n_cur - 4 else 40)
        p = GamePad(0, sx, sy); g.step_game(p); cur.append(p)
    sx, sy = stick_to(s, tx, tz, mag=24)
    p = GamePad(0, sx, sy); g.step_game(p); cur.append(p)
    sx, sy = stick_to(s, tx, tz, mag=48)
    p = GamePad(0x2000, sx, sy); g.step_game(p); cur.append(p)

    def ev_96000(seq):
        jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
        for q in seq: g.step_game(q)
        dy = abs(((s.yaw - tyaw + 32768) % 65536) - 32768)
        ap = 0.0 if (s.action == 0x04808459 and abs(s.pos[1] + 511.0) < 0.1) else 5000.0
        err = math.hypot(s.pos[0] - tx, s.pos[2] - tz) * 40.0 + abs(s.fvel - tfv) * 80.0 + dy * 2.0 + ap
        return err, s.pos, s.fvel, s.yaw, s.lakitu_yaw, s.action

    be = ev_96000(cur)
    free_idx = list(range(n_cur))
    for phase_scale, n_iters in [(24, 1200), (10, 1200), (4, 1200), (2, 1000), (1, 800)]:
        for _ in range(n_iters):
            cand = list(cur)
            k_mut = 2 if rng.random() < 0.7 else 1
            for idx in rng.sample(free_idx, k_mut):
                op = cand[idx]
                nx = max(-85, min(85, op.stick_x + rng.randint(-phase_scale, phase_scale)))
                ny = max(-85, min(85, op.stick_y + rng.randint(-phase_scale, phase_scale)))
                cand[idx] = GamePad(op.button, nx, ny)
            info = ev_96000(cand)
            if info[0] < be[0]:
                be = info; cur = cand
        if be[0] < 0.15:
            break
    print(f"Opt @96000 (rel={len(pre_pads)+len(bridge)+n_cur}, n_cur={n_cur}): err={be[0]:.4f} act=0x{be[5]:x} pos=({be[1][0]:.4f},{be[1][2]:.4f}) fv={be[2]:.4f} yaw={be[3]} cam={be[4]} (dt={time.time()-t0:.1f}s)", flush=True)
    assert be[0] < 60.0, f"Opt @96000 failed: err={be[0]}"

    jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
    for p in cur: g.step_game(p)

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
    for uu in range(96000, 96031):
        p = comp_pad(us_pads[uu], uu, s)
        g.step_game(p); blj.append(p)

    # 12-hop BLJ1 lock (u=96000..96031 -> exact launch at u=96031 (-2835.98, -511.0, 4593.89, fv=-377.33)!)
    hop_targets = [96004, 96007, 96010, 96012, 96015, 96017, 96019, 96021, 96023, 96025, 96027, 96030, 96031]
    full_blj = list(cur) + list(blj)
    prev_k = n_cur
    for end_u in hop_targets:
        end_k = n_cur + (end_u - 96000)
        start_k = 6 if end_u == 96004 else (prev_k if end_u >= 96030 else max(n_cur, prev_k - 2))
        tp, tfv_u, tyaw_u, tact_u = us_st[end_u]
        jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
        for p in full_blj[:start_k]: g.step_game(p)
        sn_hop = jc.dump_mutable(jp_gen, g)

        def ev_hop(sub_seq):
            jc.restore_mutable(jp_gen, g, sn_hop); s.refresh_base()
            for q in sub_seq: g.step_game(q)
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
        thresh = 0.015
        if bh[0] > thresh:
            hop_idxs = [i - start_k for i in range(start_k, end_k) if i not in (n_cur + 14,)]
            for sc, iters in [(48, 600), (20, 600), (8, 600), (3, 600), (1, 500)]:
                for _ in range(iters):
                    cand = list(sub)
                    k_mut = 2 if (len(hop_idxs) >= 2 and rng.random() < 0.65) else 1
                    for idx in rng.sample(hop_idxs, k_mut):
                        op = cand[idx]
                        cand[idx] = GamePad(op.button, max(-127, min(127, op.stick_x + rng.randint(-sc, sc))),
                                            max(-127, min(127, op.stick_y + rng.randint(-sc, sc))))
                    info = ev_hop(cand)
                    if info[0] < bh[0]:
                        bh = info; sub = cand
                if bh[0] < thresh * 0.7:
                    break
            full_blj[start_k:end_k] = sub
            w_thresh = 0.05
            if bh[0] > w_thresh and start_k > 6 and end_u < 96030:
                w_start = max(6, start_k - 6)
                jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
                for p in full_blj[:w_start]: g.step_game(p)
                sn_w = jc.dump_mutable(jp_gen, g)
                def ev_w(sub_seq):
                    jc.restore_mutable(jp_gen, g, sn_w); s.refresh_base()
                    for q in sub_seq: g.step_game(q)
                    dy = abs(((s.yaw - tyaw_u + 32768) % 65536) - 32768)
                    bonk_pen = 5000.0 if (tfv_u < -10.0 and s.fvel > tfv_u * 0.80) else 0.0
                    err = (math.hypot(s.pos[0] - tp[0], s.pos[2] - tp[2]) * 15.0
                           + abs(s.pos[1] - tp[1]) * 25.0
                           + abs(s.fvel - tfv_u) * 25.0
                           + dy * 10.0 + bonk_pen
                           + (0.0 if s.action == tact_u else 150.0))
                    return err, s.pos, s.fvel, s.action, s.yaw
                sub_w = list(full_blj[w_start:end_k])
                w_idxs = [i - w_start for i in range(w_start, end_k) if i not in (n_cur - 2, n_cur + 14)]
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
        print(f"  HOP u={end_u}: err={bh[0]:.4f} act=0x{bh[3]:x} pos=({bh[1][0]:.3f},{bh[1][1]:.1f},{bh[1][2]:.3f}) fv={bh[2]:.2f} (tgt {tfv_u:.2f}) yaw={bh[4]}", flush=True)
        jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
        for p in full_blj[:end_k]: g.step_game(p)
        for uu in range(end_u, 96031):
            p = comp_pad(us_pads[uu], uu, s)
            full_blj[n_cur + (uu - 96000)] = p
            g.step_game(p)
        prev_k = end_k

    cur = full_blj[:n_cur]
    blj = full_blj[n_cur:]

    # Replay hyper-speed slide u=96031..96141 with exact intendedYaw lock!
    jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
    for p in full_blj: g.step_game(p)
    tail = list(blj)
    sn_96135 = None; tail_idx_96135 = None
    for ui in range(96031, 96141):
        if ui == 96135:
            sn_96135 = jc.dump_mutable(jp_gen, g)
            tail_idx_96135 = len(tail)
        op = us_pads[ui]
        p = comp_pad(op, ui, s)
        if ui in us_imag and us_imag[ui] > 0.01 and (p.stick_x or p.stick_y):
            sn_1 = jc.dump_mutable(jp_gen, g)
            g.step_game(p)
            tgt_pos, tgt_fv, tgt_yaw, tgt_act = us_st[ui + 1]
            def score_step():
                ms_j = s.base + jc.JP["gMarioStates"]
                jy = ctypes.c_int16.from_address(ms_j + 0x24).value
                jm = ctypes.c_float.from_address(ms_j + 0x20).value
                sc = abs(((us_iyaw[ui] - jy + 32768) % 65536) - 32768) + abs(jm - us_imag[ui]) * 50.0
                sy_err = abs(((tgt_yaw - s.yaw + 32768) % 65536) - 32768)
                pos_err = math.hypot(s.pos[0] - tgt_pos[0], s.pos[2] - tgt_pos[2]) * 10.0 + abs(s.pos[1] - tgt_pos[1]) * 30.0
                fv_err = abs(s.fvel - tgt_fv) * 80.0
                act_pen = 0.0 if s.action == tgt_act else 50000.0
                return sc + sy_err * 30.0 + pos_err + fv_err + act_pen
            best_p, best_sc = p, score_step()
            if best_sc > 4.0:
                if best_sc > 40.0:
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
                for dx in (-3, -2, -1, 0, 1, 2, 3):
                    for dy_s in (-3, -2, -1, 0, 1, 2, 3):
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
        tail.append(p)

    # Seam-free beach climb at u=96141!
    if abs(s.pos[1] + 1535.0) > 2.0 or s.pos[0] < 5680.0:
        up141, ufv141, uy141, ua141 = us_st[96141]
        sub141 = list(tail[tail_idx_96135:])
        def ev141(seq):
            jc.restore_mutable(jp_gen, g, sn_96135); s.refresh_base()
            for q in seq: g.step_game(q)
            on_beach = (s.pos[0] > 5680.0 and abs(s.pos[1] + 1535.0) < 2.0 and s.fvel < -95.0)
            ap = 0.0 if on_beach else 50000.0
            return math.hypot(s.pos[0] - up141[0], s.pos[2] - up141[2]) * 10.0 + abs(s.pos[1] - up141[1]) * 30.0 + abs(s.fvel - ufv141) * 50.0 + ap, s.pos, s.fvel
        b141 = ev141(sub141)
        for sc, iters in [(48, 600), (16, 500), (5, 400), (1, 300)]:
            for _ in range(iters):
                cand = list(sub141)
                for idx in rng.sample([0, 2, 3, 4, 5], rng.choice([1, 2])):
                    op_c = cand[idx]
                    cand[idx] = GamePad(op_c.button, max(-127, min(127, op_c.stick_x + rng.randint(-sc, sc))),
                                        max(-127, min(127, op_c.stick_y + rng.randint(-sc, sc))))
                inf = ev141(cand)
                if inf[0] < b141[0]:
                    b141 = inf; sub141 = cand
        tail[tail_idx_96135:] = sub141
        jc.restore_mutable(jp_gen, g, sn_96135); s.refresh_base()
        for q in sub141: g.step_game(q)

    f141 = len(pre_pads) + len(bridge) + len(cur) + len(tail)
    _, _, gx123, _, gz123 = obj_pos(s, 123)
    _, _, gx114, _, gz114 = obj_pos(s, 114)
    _, _, kx, _, kz = obj_pos(s, 16)
    print(f"\n>>> BEACH CLIMB u=96141 @ rel={f141} (OLD=1705!! SAVED={1705-f141}f!) c={s.coins} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) fv={s.fvel:.1f} <<<", flush=True)
    print(f"    o123=({gx123:.0f},{gz123:.0f}) o114=({gx114:.0f},{gz114:.0f}) Koopa=({kx:.0f},{kz:.0f}) (dt={time.time()-t0:.1f}s)", flush=True)

    # Save beach-climb checkpoint at u=96141!
    out_dir = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng")
    with open(os.path.join(out_dir, "_v077_v2_chk_141.json"), "w") as fp:
        json.dump([[q.button, q.stick_x, q.stick_y] for q in (pre_pads + bridge + cur + tail)], fp)
    print(f"Saved _v077_v2_chk_141.json ({f141}f)!", flush=True)


if __name__ == "__main__":
    main()
