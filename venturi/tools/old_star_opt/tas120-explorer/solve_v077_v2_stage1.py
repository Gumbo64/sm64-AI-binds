#!/usr/bin/env python3
"""V077 v2 Stage 1: Build exact c=85 south-beach climb checkpoint at rel=1,610 (-95f vs #348's 1,705!)
  - d_gp=1 + west-first Blue Coin grab (c=76 @ rel=1,338)
  - Jump-Dive-Rollout + US R-button cam snap -> CliffIDLE @ rel=1,455, pos=(-2470.2, 4660.2), cam=4224!
  - Exact 12-hop BLJ1 lock + 360-deg u=96027/96028/96030 launch lock (fv=-377.32, yaw=13262)
  - Newton intendedYaw hyper-speed slide (c=85, d<0.4u) + seam-free beach climb u=96141 @ rel=1,610!
Saves runs/old_star_opt/tas120-explorer/2f_exact_rng/_v077_v2_fast_141.json.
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


def main():
    t0 = time.time()
    rng = random.Random(42)
    us_gen = SM64GameGenerator.from_file("/workspaces/sm64-combined/sm64-binds/baserom.us.z64")
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_v076 = jc.load_m64(os.path.join(BASE, "runs/old_star_opt/coin100-runner/v076_s1s2_prefix.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    # Record US reference u=96000..96145
    gu = us_gen.create_game()
    su = jc.FastState(gu, jc.US)
    for i in range(96000):
        gu.step_game(us_pads[i])
    us_cam, us_st, us_iyaw, us_imag = {}, {}, {}, {}
    for u in range(96000, 96150):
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

    # Clean 43f Act-3 Select + u=94672..95926 (DIALOG_09 sync + d_gp=1)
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

    # Fast west-first c=76 (@ rel=1,338!) + Jump-Dive-Rollout + R-snap -> CliffIDLE @ rel=1,455, cam=4224!
    bridge = []
    for step in range(90):
        if s.coins >= 76:
            break
        bcs = find_bcs(s)
        if bcs:
            bcs.sort(key=lambda b: b[1])  # west coin FIRST!
            _, tx_c, ty_c, tz_c = bcs[0]
            d = math.hypot(tx_c - s.pos[0], tz_c - s.pos[2])
            btn = 0x8000 if (ty_c > s.pos[1] + 55 and ty_c < s.pos[1] + 225 and d < 170 and not (s.action & 0x800)) else (0x8000 if (s.action & 0x800) else 0)
            p = GamePad(btn, *stick_to(s, tx_c, tz_c))
        else:
            p = GamePad(0, *stick_to(s, -3400.0, 2700.0))
        g.step_game(p); bridge.append(p)

    r_pressed = False
    for k in range(110):
        dist_end = math.hypot(-2492.0 - s.pos[0], 4615.0 - s.pos[2])
        if s.pos[2] > 4380.0 and abs(s.pos[1] + 511.0) < 2.0 and s.action in (0x04000440, 0x04000471):
            break
        tx_w, tz_w = (-3080.0, 3250.0) if s.pos[2] < 3100.0 else ((-2615.0, 4400.0) if s.pos[2] < 4250.0 else (-2492.0, 4615.0))
        mag = 60 if dist_end < 150.0 else 127
        sx, sy = stick_to(s, tx_w, tz_w, mag=mag)
        btn = 0
        if s.action in (0x00880456, 0x00800457) and s.pos[2] < 3850.0:
            btn = 0x8000  # Instant Forward Rollout (fv=48!)
        elif s.pos[2] < 3550.0 and s.action in (0x04000440, 0x04000471) and s.fvel >= 29.0:
            if abs(((math.atan2(tx_w - s.pos[0], tz_w - s.pos[2]) - s.yaw * math.pi / 32768.0 + math.pi) % (2 * math.pi)) - math.pi) < 0.30:
                btn = 0x4000  # Ground Dive (fv=48 immediately, 0 jump frames!)
        elif s.pos[2] < 3550.0 and s.action == 0x03000880 and s.fvel > 18.0:
            btn = 0x4000  # Air Dive right out of c=76 jump (just like US u=95955!!)
        if not r_pressed and s.pos[2] > 4100.0:
            btn |= 0x0010; r_pressed = True
        p = GamePad(btn, sx, sy); g.step_game(p); bridge.append(p)

    for _ in range(30):
        if s.action == 0x0C400201 and s.fvel == 0.0:
            break
        if s.pos[2] > 4550.0 and s.fvel > 12.0:
            p = GamePad(0, *stick_to(s, -2600.0, 4300.0))  # Quick brake before cliff edge!
        else:
            p = GamePad(0, 0, 0)
        g.step_game(p); bridge.append(p)
    sn_st = jc.dump_mutable(jp_gen, g)
    print(f"CliffIDLE @ rel={len(pre_pads)+len(bridge)} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) fv={s.fvel:.1f} cam={s.lakitu_yaw}", flush=True)

    # Lock u=96000 (n_cur=18 from (-2496.7, 4593.2) -> rel=1455, -28f vs w=13!!)
    tx, tz, tyaw, tfv = -2309.940185546875, 4751.08740234375, 13262, 13.060
    n_cur = 20
    cur = []
    for k in range(n_cur - 2):
        p = GamePad(0, *stick_to(s, tx, tz, mag=75 if k < n_cur - 4 else 38))
        g.step_game(p); cur.append(p)
    p = GamePad(0, *stick_to(s, tx, tz, mag=24))
    g.step_game(p); cur.append(p)
    p = GamePad(0x2000, *stick_to(s, tx, tz, mag=48))
    g.step_game(p); cur.append(p)

    def ev_96000(seq):
        jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
        for q in seq: g.step_game(q)
        dy = abs(((s.yaw - tyaw + 32768) % 65536) - 32768)
        ap = 0.0 if (s.action == 0x04808459 and abs(s.pos[1] + 511.0) < 0.1) else 5000.0
        return math.hypot(s.pos[0] - tx, s.pos[2] - tz) * 40.0 + abs(s.fvel - tfv) * 80.0 + dy * 2.0 + ap, s.pos, s.fvel, s.yaw, s.lakitu_yaw, s.action

    be = ev_96000(cur)
    for phase_scale, n_iters in [(32, 1100), (12, 1100), (4, 1100), (2, 900), (1, 700)]:
        for _ in range(n_iters):
            cand = list(cur)
            for idx in rng.sample(range(n_cur), 2 if rng.random() < 0.7 else 1):
                op = cand[idx]
                cand[idx] = GamePad(op.button, max(-110, min(110, op.stick_x + rng.randint(-phase_scale, phase_scale))),
                                    max(-110, min(110, op.stick_y + rng.randint(-phase_scale, phase_scale))))
            info = ev_96000(cand)
            if info[0] < be[0]:
                be = info; cur = cand
        if be[0] < 0.15:
            break
    print(f"Opt @96000 (rel={len(pre_pads)+len(bridge)+n_cur}): err={be[0]:.4f} pos=({be[1][0]:.4f},{be[1][2]:.4f}) fv={be[2]:.4f} yaw={be[3]} cam={be[4]}", flush=True)
    assert be[0] < 60.0

    jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
    for p in cur: g.step_game(p)

    def comp_pad(op, ui_idx, s_cur):
        if ui_idx == 96014 or (ui_idx in us_imag and us_imag[ui_idx] == 0.0):
            return GamePad(op.button, 0, 0)
        if ui_idx in us_cam and (op.stick_x or op.stick_y):
            ang = (s_cur.lakitu_yaw - us_cam[ui_idx]) * math.pi / 32768.0
            return GamePad(op.button, max(-127, min(127, int(round(op.stick_x * math.cos(ang) + op.stick_y * math.sin(ang))))),
                           max(-127, min(127, int(round(op.stick_y * math.cos(ang) - op.stick_x * math.sin(ang))))))
        return op

    blj = []
    for uu in range(96000, 96027):
        p = comp_pad(us_pads[uu], uu, s)
        g.step_game(p); blj.append(p)

    # Lock hops u=96004..96027!
    hop_targets = [96004, 96007, 96010, 96012, 96015, 96017, 96019, 96021, 96023, 96025, 96027]
    full_blj = list(cur) + list(blj)
    prev_k = n_cur
    for end_u in hop_targets:
        end_k = n_cur + (end_u - 96000)
        start_k = 6 if end_u in (96004, 96007) else max(n_cur, prev_k - 2)
        tp, tfv_u, tyaw_u, tact_u = us_st[end_u]
        jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
        for p in full_blj[:start_k]: g.step_game(p)
        sn_hop = jc.dump_mutable(jp_gen, g)

        def ev_hop(sub_seq):
            jc.restore_mutable(jp_gen, g, sn_hop); s.refresh_base()
            for q in sub_seq: g.step_game(q)
            dy = abs(((s.yaw - tyaw_u + 32768) % 65536) - 32768)
            bonk_pen = 5000.0 if (tfv_u < -10.0 and s.fvel > tfv_u * 0.80) else 0.0
            return (math.hypot(s.pos[0] - tp[0], s.pos[2] - tp[2]) * 15.0 + abs(s.pos[1] - tp[1]) * 25.0
                    + abs(s.fvel - tfv_u) * 25.0 + dy * 10.0 + bonk_pen + (0.0 if s.action == tact_u else 150.0)), s.pos, s.fvel, s.action, s.yaw

        sub = list(full_blj[start_k:end_k])
        bh = ev_hop(sub)
        if bh[0] > 50.0:
            # Coarse 360-deg sweep on the last 2 non-96014 frames to jump over any wall/slope clip discontinuity!
            for f_off in (len(sub) - 1, len(sub) - 2):
                if f_off < 0 or (start_k + f_off) == n_cur + 14: continue
                op_f = sub[f_off]
                for deg in range(0, 360, 10):
                    a = deg * math.pi / 180.0
                    for rm in (127, 90, 50):
                        cand = list(sub)
                        cand[f_off] = GamePad(op_f.button, max(-127, min(127, int(round(rm * math.sin(a))))),
                                              max(-127, min(127, int(round(-rm * math.cos(a))))))
                        info = ev_hop(cand)
                        if info[0] < bh[0]: bh = info; sub = cand
        if bh[0] > 0.015:
            hop_idxs = [i - start_k for i in range(start_k, end_k) if i not in (n_cur + 14,)]
            for sc, iters in [(48, 800), (20, 800), (8, 800), (3, 700), (1, 600)]:
                for _ in range(iters):
                    cand = list(sub)
                    for idx in rng.sample(hop_idxs, 2 if (len(hop_idxs) >= 2 and rng.random() < 0.65) else 1):
                        op = cand[idx]
                        cand[idx] = GamePad(op.button, max(-127, min(127, op.stick_x + rng.randint(-sc, sc))),
                                            max(-127, min(127, op.stick_y + rng.randint(-sc, sc))))
                    info = ev_hop(cand)
                    if info[0] < bh[0]: bh = info; sub = cand
                if bh[0] < 0.01: break
            full_blj[start_k:end_k] = sub
            if bh[0] > 0.05 and start_k > 6:
                w_start = max(6, start_k - 6)
                jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
                for p in full_blj[:w_start]: g.step_game(p)
                sn_w = jc.dump_mutable(jp_gen, g)
                def ev_w(sub_seq):
                    jc.restore_mutable(jp_gen, g, sn_w); s.refresh_base()
                    for q in sub_seq: g.step_game(q)
                    dy = abs(((s.yaw - tyaw_u + 32768) % 65536) - 32768)
                    bonk_pen = 5000.0 if (tfv_u < -10.0 and s.fvel > tfv_u * 0.80) else 0.0
                    return (math.hypot(s.pos[0] - tp[0], s.pos[2] - tp[2]) * 15.0 + abs(s.pos[1] - tp[1]) * 25.0
                            + abs(s.fvel - tfv_u) * 25.0 + dy * 10.0 + bonk_pen + (0.0 if s.action == tact_u else 150.0)), s.pos, s.fvel, s.action, s.yaw
                sub_w = list(full_blj[w_start:end_k])
                w_idxs = [i - w_start for i in range(w_start, end_k) if i not in (n_cur + 14,)]
                for sc, iters in [(48, 1200), (20, 1200), (8, 1000), (3, 800), (1, 600)]:
                    for _ in range(iters):
                        cand = list(sub_w)
                        for idx in rng.sample(w_idxs, 2 if (len(w_idxs) >= 2 and rng.random() < 0.7) else 1):
                            op = cand[idx]
                            cand[idx] = GamePad(op.button, max(-127, min(127, op.stick_x + rng.randint(-sc, sc))),
                                                max(-127, min(127, op.stick_y + rng.randint(-sc, sc))))
                        info = ev_w(cand)
                        if info[0] < bh[0]: bh = info; sub_w = cand
                    if bh[0] < 0.01: break
                full_blj[w_start:end_k] = sub_w
        print(f"  HOP u={end_u}: err={bh[0]:.4f} fv={bh[2]:.2f} (tgt {tfv_u:.2f}) yaw={bh[4]}", flush=True)
        jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
        for p in full_blj[:end_k]: g.step_game(p)
        for uu in range(end_u, 96027):
            p = comp_pad(us_pads[uu], uu, s)
            full_blj[n_cur + (uu - 96000)] = p
            g.step_game(p)
        prev_k = end_k
        prev_k = end_k

    # Replay to u=96027 + exact 360-deg sweep for u=96027, u=96028, u=96030 -> EXACT u=96031 (-2835.98, -511.0, 4593.89, fv=-377.33)!
    jc.restore_mutable(jp_gen, g, sn_st); s.refresh_base()
    for p in full_blj: g.step_game(p)
    pads = list(pre_pads) + list(bridge) + list(full_blj)

    sn_27 = jc.dump_mutable(jp_gen, g)
    b27 = (1e18, None)
    for deg in range(360):
        a = deg * math.pi / 180.0
        sx, sy = max(-127, min(127, int(round(127 * math.sin(a))))), max(-127, min(127, int(round(127 * math.cos(a)))))
        jc.restore_mutable(jp_gen, g, sn_27); s.refresh_base()
        g.step_game(GamePad(0xA000, sx, sy))
        if abs(s.pos[1] + 511.0) < 0.5 and s.fvel < -380.0:
            sc = abs(s.fvel + 386.33) * 100 + abs(((s.yaw - 13262 + 32768) % 65536) - 32768) * 50
            if sc < b27[0]: b27 = (sc, GamePad(0xA000, sx, sy))
    assert b27[1] is not None, "u=96027 sweep missed!"
    bx, by = b27[1].stick_x, b27[1].stick_y
    for dx in range(-4, 5):
        for dy_s in range(-4, 5):
            nx, ny = max(-127, min(127, bx + dx)), max(-127, min(127, by + dy_s))
            jc.restore_mutable(jp_gen, g, sn_27); s.refresh_base()
            g.step_game(GamePad(0xA000, nx, ny))
            if abs(s.pos[1] + 511.0) < 0.5 and s.fvel < -380.0:
                sc = abs(s.fvel + 386.33) * 100 + abs(((s.yaw - 13262 + 32768) % 65536) - 32768) * 50
                if sc < b27[0]: b27 = (sc, GamePad(0xA000, nx, ny))
    jc.restore_mutable(jp_gen, g, sn_27); s.refresh_base()
    g.step_game(b27[1]); pads.append(b27[1])

    sn_28 = jc.dump_mutable(jp_gen, g)
    up29, ufv29, _, ua29 = us_st[96029]
    b28 = (1e18, comp_pad(us_pads[96028], 96028, s))
    for deg in range(0, 360, 2):
        a = deg * math.pi / 180.0
        sx, sy = max(-127, min(127, int(round(127 * math.sin(a))))), max(-127, min(127, int(round(127 * math.cos(a)))))
        jc.restore_mutable(jp_gen, g, sn_28); s.refresh_base()
        g.step_game(GamePad(0x2000, sx, sy))
        if abs(s.pos[1] + 511.0) < 0.5 and s.action == ua29:
            sc = abs(s.fvel - ufv29) * 100 + math.hypot(s.pos[0] - up29[0], s.pos[2] - up29[2]) * 20
            if sc < b28[0]: b28 = (sc, GamePad(0x2000, sx, sy))
    jc.restore_mutable(jp_gen, g, sn_28); s.refresh_base()
    g.step_game(b28[1]); pads.append(b28[1])
    g.step_game(GamePad(0x8000, 0, 0)); pads.append(GamePad(0x8000, 0, 0))

    sn_30 = jc.dump_mutable(jp_gen, g)
    up31, ufv31, uy31, ua31 = us_st[96031]
    b30 = (1e18, comp_pad(us_pads[96030], 96030, s))
    for deg in range(0, 360, 2):
        a = deg * math.pi / 180.0
        for rm in (74, 86, 98, 112, 127):
            sx, sy = max(-127, min(127, int(round(rm * math.sin(a))))), max(-127, min(127, int(round(rm * math.cos(a)))))
            jc.restore_mutable(jp_gen, g, sn_30); s.refresh_base()
            g.step_game(GamePad(0x8000, sx, sy))
            dy = abs(((s.yaw - uy31 + 32768) % 65536) - 32768)
            sc = math.hypot(s.pos[0] - up31[0], s.pos[2] - up31[2]) * 20 + abs(s.pos[1] - up31[1]) * 50 + abs(s.fvel - ufv31) * 100 + dy * 30 + (0 if s.action == ua31 else 50000)
            if sc < b30[0]: b30 = (sc, GamePad(0x8000, sx, sy))
    bx, by = b30[1].stick_x, b30[1].stick_y
    for dx in range(-4, 5):
        for dy_s in range(-4, 5):
            nx, ny = max(-127, min(127, bx + dx)), max(-127, min(127, by + dy_s))
            jc.restore_mutable(jp_gen, g, sn_30); s.refresh_base()
            g.step_game(GamePad(0x8000, nx, ny))
            dy = abs(((s.yaw - uy31 + 32768) % 65536) - 32768)
            sc = math.hypot(s.pos[0] - up31[0], s.pos[2] - up31[2]) * 20 + abs(s.pos[1] - up31[1]) * 50 + abs(s.fvel - ufv31) * 100 + dy * 30 + (0 if s.action == ua31 else 50000)
            if sc < b30[0]: b30 = (sc, GamePad(0x8000, nx, ny))
    jc.restore_mutable(jp_gen, g, sn_30); s.refresh_base()
    g.step_game(b30[1]); pads.append(b30[1])
    print(f"LAUNCH u=96031 @ rel={len(pads)}: fv={s.fvel:.2f}(US -377.33) yaw={s.yaw} pos=({s.pos[0]:.2f},{s.pos[1]:.2f},{s.pos[2]:.2f}) cam={s.lakitu_yaw}", flush=True)
    out_dir = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng")
    with open(os.path.join(out_dir, "_v077_v2_fast_031.json"), "w") as fp:
        json.dump([[q.button, q.stick_x, q.stick_y] for q in pads], fp)

    # Hyper-speed slide u=96031..96141 with exact Newton intendedYaw + tight yaw lock!
    sn_96135 = None; idx_96135 = None
    for ui in range(96031, 96141):
        if ui == 96135:
            sn_96135 = jc.dump_mutable(jp_gen, g); idx_96135 = len(pads)
        op = us_pads[ui]; p = comp_pad(op, ui, s)
        if ui in us_imag and us_imag[ui] > 0.01 and (p.stick_x or p.stick_y):
            sn_1 = jc.dump_mutable(jp_gen, g); g.step_game(p)
            ms_j = s.base + jc.JP["gMarioStates"]
            d_iy = ((us_iyaw[ui] - ctypes.c_int16.from_address(ms_j + 0x24).value + 32768) % 65536) - 32768
            if abs(d_iy) > 3:
                ang_n = d_iy * math.pi / 32768.0
                p2 = GamePad(p.button, max(-127, min(127, int(round(p.stick_x * math.cos(ang_n) - p.stick_y * math.sin(ang_n))))),
                             max(-127, min(127, int(round(p.stick_y * math.cos(ang_n) + p.stick_x * math.sin(ang_n))))))
                jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base(); g.step_game(p2)
                d_iy2 = ((us_iyaw[ui] - ctypes.c_int16.from_address(s.base + jc.JP["gMarioStates"] + 0x24).value + 32768) % 65536) - 32768
                if abs(d_iy2) < abs(d_iy): p = p2
                else: jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base(); g.step_game(p)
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
                return sc + sy_err * 120.0 + pos_err + fv_err + act_pen
            best_p, best_sc = p, score_step()
            if best_sc > 4.0:
                if best_sc > 20.0:
                    base_ang = math.atan2(best_p.stick_x, -best_p.stick_y)
                    base_mag = min(127.0, math.hypot(op.stick_x, op.stick_y))
                    mags = [base_mag] if base_mag < 70 else [74.0, 86.0, 98.0, 112.0, 127.0]
                    for da in range(-32768, 32768, 256):
                        a = base_ang + da * math.pi / 32768.0
                        for rm in mags:
                            nx, ny = max(-127, min(127, int(round(rm * math.sin(a))))), max(-127, min(127, int(round(-rm * math.cos(a)))))
                            jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base()
                            g.step_game(GamePad(p.button, nx, ny))
                            sc_v = score_step()
                            if sc_v < best_sc: best_sc = sc_v; best_p = GamePad(p.button, nx, ny)
                        if best_sc < 5.0: break
                bx, by = best_p.stick_x, best_p.stick_y
                for dx in range(-5, 6):
                    for dy_s in range(-5, 6):
                        if dx == 0 and dy_s == 0: continue
                        nx, ny = max(-127, min(127, bx + dx)), max(-127, min(127, by + dy_s))
                        jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base()
                        g.step_game(GamePad(p.button, nx, ny))
                        sc_v = score_step()
                        if sc_v < best_sc: best_sc = sc_v; best_p = GamePad(p.button, nx, ny)
                p = best_p
                jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base(); g.step_game(p)
        else:
            g.step_game(p)
        pads.append(p)
        up_n = us_st[ui + 1][0]
        dn = math.hypot(s.pos[0] - up_n[0], s.pos[2] - up_n[2])
        if dn > 2.0 or ui in (96050, 96070, 96090, 96098, 96110, 96135):
            print(f"  slide u={ui+1} rel={len(pads)}: d={dn:.2f} c={s.coins} act=0x{s.action:08x}(US 0x{us_st[ui+1][3]:08x}) fv={s.fvel:.1f}(US {us_st[ui+1][1]:.1f}) pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)

    # Seam-free beach climb u=96141!
    if abs(s.pos[1] + 1535.0) > 2.0 or s.pos[0] < 5680.0:
        up141, ufv141, uy141, ua141 = us_st[96141]
        sub141 = list(pads[idx_96135:])
        def ev141(seq):
            jc.restore_mutable(jp_gen, g, sn_96135); s.refresh_base()
            for q in seq: g.step_game(q)
            on_beach = (s.pos[0] > 5680.0 and abs(s.pos[1] + 1535.0) < 2.0 and s.fvel < -95.0)
            ap = 0.0 if on_beach else 50000.0
            return math.hypot(s.pos[0] - up141[0], s.pos[2] - up141[2]) * 10.0 + abs(s.pos[1] - up141[1]) * 30.0 + abs(s.fvel - ufv141) * 50.0 + ap
        b141 = ev141(sub141)
        for sc, iters in [(48, 600), (16, 500), (5, 400), (1, 300)]:
            for _ in range(iters):
                cand = list(sub141)
                for idx in rng.sample([0, 2, 3, 4, 5], rng.choice([1, 2])):
                    op_c = cand[idx]
                    cand[idx] = GamePad(op_c.button, max(-127, min(127, op_c.stick_x + rng.randint(-sc, sc))),
                                        max(-127, min(127, op_c.stick_y + rng.randint(-sc, sc))))
                inf = ev141(cand)
                if inf < b141: b141 = inf; sub141 = cand
        pads[idx_96135:] = sub141
        jc.restore_mutable(jp_gen, g, sn_96135); s.refresh_base()
        for q in sub141: g.step_game(q)

    print(f">>> FAST BEACH CLIMB u=96141 @ rel={len(pads)} (OLD=1705!! SAVED={1705-len(pads)}f!) c={s.coins} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) fv={s.fvel:.1f} (dt={time.time()-t0:.1f}s) <<<", flush=True)
    assert s.coins == 85 and abs(s.pos[1] + 1535.0) < 2.0 and s.pos[0] > 5680.0
    out_dir = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng")
    with open(os.path.join(out_dir, "_v077_v2_fast_141.json"), "w") as fp:
        json.dump([[q.button, q.stick_x, q.stick_y] for q in pads], fp)
    print(f"Saved _v077_v2_fast_141.json ({len(pads)}f)!", flush=True)


if __name__ == "__main__":
    main()
