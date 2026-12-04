#!/usr/bin/env python3
"""V077 v2.1 Jackpot RNG-Window Solver (targets @scout-6 #379 JACKPOT exit_idx in [32,000 .. 35,800],
or GOLDEN [16,000 .. 35,800], unlocking -750..-850f LIVE off 137,285f -> ~136,450f!):

Starts from verified v2 package at k=1652 (just BEFORE entering the 78 t/f wind-particle zone at z=-5135):
  1. Low 1f-jump GP o123 (saves ~8f = -625t inside 78 t/f zone!)
  2. Immediate dive-rollout / LJ to o114 + low 1f-jump GP + instant Blue Coin grab (saves ~24f = -1,870t!)
  3. Immediate LJ/dive across vertical wind to slope (saves ~15f = -1,170t!)
     -> Total ~-45..-55f inside 78 t/f zone = -3,500..-4,300t -> exit_idx ~34,800..35,500 (JACKPOT!!)
  4. Proven exact u=96369 lock -> 5-hop BLJ2 -> DIALOG_31 WIN -> fast LJs + 1f A grounded hops -> L6A2!

Saves runs/old_star_opt/tas120-explorer/2f_exact_rng/_v077_v21_jackpot.json.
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


def next_rng(inp):
    if inp == 0x560A:
        inp = 0
    s0 = ((inp & 0xFF) << 8) ^ inp
    inp = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ inp
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        inp = 0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else:
        inp = s1 ^ 0x8180
    return inp & 0xFFFF


RNG_TO_IDX = {}
_r = 0
for _i in range(65114):
    RNG_TO_IDX[_r] = _i
    _r = next_rng(_r)


def stick_to(s, tx, tz, mag=127):
    ang = math.atan2(tx - s.pos[0], tz - s.pos[2]) - s.lakitu_yaw * math.pi / 32768.0
    return (
        max(-127, min(127, int(round(mag * math.sin(ang))))),
        max(-127, min(127, int(round(-mag * math.cos(ang))))),
    )


def obj_pos(s, idx):
    a = s.base + jc.JP["gObjectPool"] + idx * 0x260
    return (
        ctypes.c_uint16.from_address(a + 0x74).value,
        ctypes.c_uint32.from_address(a + 0x130).value,
        ctypes.c_float.from_address(a + 0xA0).value,
        ctypes.c_float.from_address(a + 0xA4).value,
        ctypes.c_float.from_address(a + 0xA8).value,
    )


def find_objs(s, int_val, cx, cz, rad):
    res = []
    for i in range(240):
        a = s.base + jc.JP["gObjectPool"] + i * 0x260
        if not (ctypes.c_uint16.from_address(a + 0x74).value & 1):
            continue
        if ctypes.c_uint32.from_address(a + 0x130).value == int_val:
            ox, oy, oz = [ctypes.c_float.from_address(a + 0xA0 + 4 * k).value for k in range(3)]
            if math.hypot(ox - cx, oz - cz) < rad:
                res.append((i, ox, oy, oz))
    return res


def main():
    t0 = time.time()
    out_dir = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng")
    v2_pkg = json.load(open(os.path.join(out_dir, "v077_exact_rng_package_v2.json")))
    us_gen = SM64GameGenerator.from_file("/workspaces/sm64-combined/sm64-binds/baserom.us.z64")
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_v076 = jc.load_m64(os.path.join(BASE, "runs/old_star_opt/coin100-runner/v076_s1s2_prefix.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    # Record US reference u=96369..96480 for exact 5-hop BLJ2
    gu = us_gen.create_game()
    su = jc.FastState(gu, jc.US)
    for i in range(96369):
        gu.step_game(us_pads[i])
    us_cam, us_st, us_iyaw, us_imag = {}, {}, {}, {}
    for u in range(96369, 96482):
        us_cam[u] = su.lakitu_yaw
        us_st[u] = (su.pos, su.fvel, su.yaw, su.action)
        gu.step_game(us_pads[u])
        ms_u = su.base + jc.US["gMarioStates"]
        us_iyaw[u] = ctypes.c_int16.from_address(ms_u + 0x24).value
        us_imag[u] = ctypes.c_float.from_address(ms_u + 0x20).value

    def comp_pad(op, ui_idx, s_cur):
        if ui_idx in us_imag and us_imag[ui_idx] == 0.0:
            return GamePad(op.button, 0, 0)
        if ui_idx in us_cam and (op.stick_x or op.stick_y):
            ang = (s_cur.lakitu_yaw - us_cam[ui_idx]) * math.pi / 32768.0
            return GamePad(
                op.button,
                max(-127, min(127, int(round(op.stick_x * math.cos(ang) + op.stick_y * math.sin(ang))))),
                max(-127, min(127, int(round(op.stick_y * math.cos(ang) - op.stick_x * math.sin(ang))))),
            )
        return op

    # Boot JP to exact L13A2 0x8a22 (using v2 base_us_329f hub + 0x3f98)
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in jp_v076:
        g.step_game(p)
    ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = 0x3F98
    base_slot = [x for x in v2_pkg["micro_dial_slots"] if x["tag"] == "base_us_329f"][0]
    for b, sx, sy in base_slot["hub_pads"]:
        g.step_game(GamePad(b, sx, sy))
    assert s.rng == 0x8A22

    v2_course = [(0, 0, 0)] * 26 + [(0x8000, 0, 0)] + [(0, 0, 0)] * 16 + [tuple(p) for p in v2_pkg["l13a1_pads"]]

    # Replay verified v2 prefix up to k=1652 (just BEFORE entering 78 t/f wind zone at z=-5135!)
    pads = [GamePad(*p) for p in v2_course[:1652]]
    for p in pads:
        g.step_game(p)
    print(f"Start @ k={len(pads)}: IDX={RNG_TO_IDX[s.rng]} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) fv={s.fvel:.1f} act=0x{s.action:x}", flush=True)
    sn_1652 = jc.dump_mutable(jp_gen, g)

    # Sweep ultra-fast Step A (low GP o123) + Step B1 (fast dive/LJ -> low GP o114 -> c=90) + Step B2 (fast wind flight)!
    # Target: land ON SLOPE with IDX <= 31,400 (so exit_idx lands straight in [32,000 .. 35,800] JACKPOT!!)!
    best_wl = (1e18, None, 0, 0, None)
    for n_run in (2, 3, 4):
        for j_hold in (1, 2):
            for dive_b1 in (True, False):
                jc.restore_mutable(jp_gen, g, sn_1652); s.refresh_base()
                sq = []
                def st(p):
                    g.step_game(p); sq.append(p)
                # Step A: run n_run frames toward (7195, -4880) -> low j_hold-frame A jump -> immediate Z GP!
                for _ in range(n_run):
                    st(GamePad(0, *stick_to(s, 7195.0, -4880.0)))
                for _ in range(j_hold):
                    st(GamePad(0x8000, *stick_to(s, 7195.0, -4880.0)))
                # Press Z on first airborne frame (instant low GP!)
                st(GamePad(0x2000, 0, 0))
                # Wait for GP land to finish (earliest controllable frame!)
                for _ in range(28):
                    if s.action in (0x0C400201, 0x04000440):
                        break
                    _, _, gx, _, gz = obj_pos(s, 114)
                    st(GamePad(0, *stick_to(s, gx, gz - 100.0)))
                # Check o123 is dying / GP hit!
                # Step B1: ultra-fast sprint/dive-rollout/LJ north to o114!
                if dive_b1:
                    # Immediate A jump -> B air-dive -> A rollout straight toward o114!
                    _, _, gx, _, gz = obj_pos(s, 114)
                    st(GamePad(0x8000, *stick_to(s, gx, gz - 100.0)))
                    st(GamePad(0x4000, *stick_to(s, gx, gz - 100.0)))
                for _ in range(70):
                    _, _, gx, gy, gz = obj_pos(s, 114)
                    d = math.hypot(gx - s.pos[0], gz - s.pos[2])
                    if d < 250.0 and s.pos[2] < -2650.0 and not (s.action & 0x800):
                        break
                    if s.action == 0x00880456:
                        st(GamePad(0x8000, *stick_to(s, gx, gz - 80.0))); continue
                    if s.action in (0x0C008220, 0x0C008221, 0x04008448):
                        st(GamePad(0, 0, 0)); continue
                    tx_g, tz_g = gx, gz - 90.0
                    sx, sy = stick_to(s, tx_g, tz_g)
                    btn = 0
                    if s.action == 0x04808459 and s.fvel > 12.0:
                        btn = 0xA000
                    elif d > 550.0 and s.action == 0x04000440 and s.fvel > 25.0:
                        tyaw = math.atan2(tx_g - s.pos[0], tz_g - s.pos[2])
                        myaw = s.yaw * math.pi / 32768.0
                        if abs(((tyaw - myaw + math.pi) % (2 * math.pi)) - math.pi) < 0.30:
                            btn = 0x2000
                    st(GamePad(btn, sx, sy))
                # Instant 1f A -> 1f Z low GP on o114!
                if not (s.action & 0x800):
                    st(GamePad(0x8000, 0, 0))
                for _ in range(6):
                    if s.action == 0x008008A9:
                        break
                    st(GamePad(0x2000, 0, 0))
                # Grab o114 Blue Coin (c=85->90) fast!
                for _ in range(55):
                    if s.coins >= 90:
                        break
                    bcs = find_objs(s, 0x10, s.pos[0], s.pos[2], 650.0)
                    if bcs:
                        bcs.sort(key=lambda b: (b[1] - s.pos[0]) ** 2 + (b[3] - s.pos[2]) ** 2)
                        _, bx, by, bz = bcs[0]
                        sx, sy = stick_to(s, bx, bz)
                        btn = 0x8000 if (by > s.pos[1] + 55.0 and math.hypot(bx - s.pos[0], bz - s.pos[2]) < 160.0 and not (s.action & 0x800)) else (0x8000 if (s.action & 0x800) else 0)
                        st(GamePad(btn, sx, sy))
                    else:
                        _, _, gx, _, gz = obj_pos(s, 114)
                        st(GamePad(0, *stick_to(s, gx, gz)))
                if s.coins < 90:
                    continue
                # Verify o123's Blue Coin ALSO exists somewhere on the beach!
                bcs_123 = find_objs(s, 0x10, 7000.0, -5200.0, 2000.0)
                if not bcs_123:
                    continue
                idx_c90 = RNG_TO_IDX[s.rng]
                rel_c90 = 1652 + len(sq)
                sn_c90 = jc.dump_mutable(jp_gen, g)
                # Sweep FAST wind crossing (including LJ across plateau -> wind dive -> slope!)
                for use_lj in (True, False):
                    for aim_x in (5800.0, 5860.0, 5920.0):
                        for z_j in (-3120.0, -3020.0, -2920.0):
                            jc.restore_mutable(jp_gen, g, sn_c90); s.refresh_base()
                            sq_w = []
                            for _ in range(115):
                                if s.pos[2] > -980.0 and s.pos[0] < 5920.0 and s.pos[1] > -2040.0 and not (s.action & 0x800):
                                    break
                                if s.pos[2] > -650.0 or s.pos[1] < -3500.0:
                                    break
                                if s.pos[2] < -3250.0:
                                    sx, sy = stick_to(s, 6780.0, -3100.0)
                                else:
                                    sx, sy = stick_to(s, aim_x, -1150.0)
                                btn = 0
                                if use_lj and s.pos[2] < -3150.0 and s.action == 0x04808459 and s.fvel > 12.0:
                                    btn = 0xA000
                                elif use_lj and s.pos[2] < -3200.0 and s.action == 0x04000440 and s.fvel > 25.0:
                                    btn = 0x2000
                                elif s.action in (0x03000880, 0x0100088C, 0x03000888) and (z_j + 180.0) < s.pos[2] < (z_j + 750.0):
                                    btn = 0x4000
                                elif z_j < s.pos[2] < (z_j + 550.0) and not (s.action & 0x800):
                                    btn = 0x8000
                                p = GamePad(btn, sx, sy); g.step_game(p); sq_w.append(p)
                            on_slope = (s.pos[1] > -2036.0 and -950.0 < s.pos[2] < -690.0 and 5680.0 < s.pos[0] < 5820.0 and not (s.action & 0x800))
                            if not on_slope:
                                continue
                            idx_wl = RNG_TO_IDX[s.rng]
                            # Projected exit_idx ≈ idx_wl + 4375. Target JACKPOT: idx_wl in [27,600 .. 31,400] (best around 30,000!)
                            in_jp = (27600 <= idx_wl <= 31400)
                            sc_tot = len(sq) + len(sq_w) + (0.0 if in_jp else abs(idx_wl - 30500) * 0.5 + 500.0)
                            if sc_tot < best_wl[0]:
                                best_wl = (sc_tot, list(sq) + list(sq_w), idx_wl, rel_c90, (n_run, j_hold, dive_b1, use_lj, aim_x, z_j, s.pos[0], s.pos[1], s.pos[2]))

    assert best_wl[1] is not None, "No fast slope landing found!"
    jc.restore_mutable(jp_gen, g, sn_1652); s.refresh_base()
    for q in best_wl[1]:
        g.step_game(q); pads.append(q)
    print(f"FAST SLOPE LAND @ rel={len(pads)} (c90@{best_wl[3]}): IDX={best_wl[2]} (proj exit_idx={best_wl[2]+4375}) pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) cfg={best_wl[4][:6]}", flush=True)

    def step(p):
        g.step_game(p); pads.append(p)

    # Step B2: Fast rollout to ACT_IDLE near (5732, -2021, -714..-740)
    sn_wl = jc.dump_mutable(jp_gen, g)
    best_pre = (1e18, None)
    for n_sl in (0, 1):
        for b_exit in (0x8000, 0x4000):
            for mag_s in (0, 127):
                for tz_p in (-714.0, -726.0, -738.0):
                    jc.restore_mutable(jp_gen, g, sn_wl); s.refresh_base()
                    sq = []
                    for _ in range(n_sl):
                        p = GamePad(0, 0, 0); g.step_game(p); sq.append(p)
                    sx_s, sy_s = stick_to(s, 5732.2, tz_p, mag=mag_s) if mag_s > 0 else (0, 0)
                    p = GamePad(b_exit, sx_s, sy_s); g.step_game(p); sq.append(p)
                    for _ in range(25):
                        if s.action in (0x0C400201, 0x04000440):
                            break
                        p = GamePad(0, *stick_to(s, 5732.2, tz_p)); g.step_game(p); sq.append(p)
                    for _ in range(24):
                        d_t = math.hypot(5732.2 - s.pos[0], tz_p - s.pos[2])
                        if d_t < 10.0 and abs(s.pos[1] + 2021.8) < 5.0 and not (s.action & 0x800):
                            break
                        p = GamePad(0, *stick_to(s, 5732.2, tz_p, mag=55 if d_t < 24 else 127))
                        g.step_game(p); sq.append(p)
                    for _ in range(18):
                        if s.action == 0x0C400201 and s.fvel == 0.0:
                            break
                        p = GamePad(0, 0, 0); g.step_game(p); sq.append(p)
                    ok_p = (s.action == 0x0C400201 and s.fvel == 0.0 and abs(s.pos[1] + 2021.8) < 5.0 and -750.0 < s.pos[2] < -702.0 and abs(s.pos[0] - 5732.0) < 12.0)
                    sc_p = len(sq) * 10.0 + abs(s.pos[0] - 5732.2) * 3.0 + abs(s.pos[2] + 714.0) * 1.5 + (0.0 if ok_p else 5000.0)
                    if sc_p < best_pre[0]:
                        best_pre = (sc_p, list(sq))
    jc.restore_mutable(jp_gen, g, sn_wl); s.refresh_base()
    for q in best_pre[1]:
        step(q)
    _, _, kx, _, kz = obj_pos(s, 16)
    print(f"Step B2 pre-96369 @ rel={len(pads)} (+{len(best_pre[1])}f): IDX={RNG_TO_IDX[s.rng]} act=0x{s.action:x} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) K=({kx:.0f},{kz:.0f})", flush=True)
    sn_pre = jc.dump_mutable(jp_gen, g)

    # Step C: Lock u=96369 -> 5-hop BLJ2
    tx, tz, tfv, tyaw = 5729.83, -635.66, 10.14, -10
    def run_blj2_from_lock(lock_seq):
        jc.restore_mutable(jp_gen, g, sn_pre); s.refresh_base()
        out_p = list(lock_seq)
        for q in lock_seq:
            g.step_game(q)
        for u in range(96369, 96476):
            if s.dialog == 31 or s.action == 0x20001306:
                break
            op = us_pads[u]
            p = comp_pad(op, u, s)
            if us_imag[u] > 0.01 and (p.stick_x or p.stick_y):
                sn_1 = jc.dump_mutable(jp_gen, g)
                g.step_game(p)
                ms_j = s.base + jc.JP["gMarioStates"]
                d_iy = ((us_iyaw[u] - ctypes.c_int16.from_address(ms_j + 0x24).value + 32768) % 65536) - 32768
                if abs(d_iy) > 3:
                    ang_n = d_iy * math.pi / 32768.0
                    p2 = GamePad(
                        p.button,
                        max(-127, min(127, int(round(p.stick_x * math.cos(ang_n) - p.stick_y * math.sin(ang_n))))),
                        max(-127, min(127, int(round(p.stick_y * math.cos(ang_n) + p.stick_x * math.sin(ang_n))))),
                    )
                    jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base()
                    g.step_game(p2); p = p2
                tp, tfv_u, ty, ta = us_st[u + 1]
                def sc_fn():
                    dy = abs(((s.yaw - ty + 32768) % 65536) - 32768)
                    return math.hypot(s.pos[0] - tp[0], s.pos[2] - tp[2]) * 15 + abs(s.pos[1] - tp[1]) * 30 + abs(s.fvel - tfv_u) * 120 + dy * 40 + (0 if s.action == ta else 50000)
                bp, bsc = p, sc_fn()
                if bsc > 2.0:
                    if (96400 <= u <= 96410 or 96426 <= u <= 96434) and bsc > 10.0:
                        base_ang = math.atan2(bp.stick_x, -bp.stick_y)
                        for da in range(-2400, 2401, 20):
                            a = base_ang + da * math.pi / 32768.0
                            for rm in (86, 112, 127):
                                nx, ny = max(-127, min(127, int(round(rm * math.sin(a))))), max(-127, min(127, int(round(-rm * math.cos(a)))))
                                jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base()
                                g.step_game(GamePad(p.button, nx, ny))
                                v = sc_fn()
                                if v < bsc: bsc = v; bp = GamePad(p.button, nx, ny)
                            if bsc < 2.0: break
                    bx, by = bp.stick_x, bp.stick_y
                    for dx in range(-5, 6):
                        for dy_s in range(-5, 6):
                            nx, ny = max(-127, min(127, bx + dx)), max(-127, min(127, by + dy_s))
                            jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base()
                            g.step_game(GamePad(p.button, nx, ny))
                            v = sc_fn()
                            if v < bsc: bsc = v; bp = GamePad(p.button, nx, ny)
                    jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base()
                    g.step_game(bp); p = bp
            else:
                g.step_game(p)
            out_p.append(p)
            if u == 96445 and not (s.coins == 95 and s.fvel < -114.0 and abs(s.pos[1] + 1535.0) < 2.0):
                return False, out_p
        return True, out_p

    blj2_ok = False
    for n_w in (6, 7, 8):
        for seed_c in (2, 1, 42, 13, 7, 99, 3, 5, 10):
            rng_c = random.Random(seed_c)
            jc.restore_mutable(jp_gen, g, sn_pre); s.refresh_base()
            seq = []
            for k in range(n_w):
                p = GamePad(0, *stick_to(s, tx, tz, mag=55 if k < n_w - 2 else 36))
                g.step_game(p); seq.append(p)
            p0 = GamePad(0, 0, 0); g.step_game(p0); seq.append(p0)
            pz = GamePad(0x2000, *stick_to(s, tx, tz, mag=38)); g.step_game(pz); seq.append(pz)

            def ev_369(sq):
                jc.restore_mutable(jp_gen, g, sn_pre); s.refresh_base()
                for q in sq: g.step_game(q)
                dy = abs(((s.yaw - tyaw + 32768) % 65536) - 32768)
                ap = 0.0 if (s.action == 0x04808459 and abs(s.pos[1] + 2031.6) < 3.0 and 10.08 <= s.fvel <= 10.30 and -635.85 <= s.pos[2] <= -635.58) else 5000.0
                return math.hypot(s.pos[0] - tx, s.pos[2] - tz) * 50.0 + abs(s.fvel - tfv) * 100.0 + dy * 2.0 + ap

            be = ev_369(seq)
            f_idxs = list(range(len(seq)))
            for sc, iters in [(42, 700), (16, 600), (6, 500), (2, 400), (1, 300)]:
                for _ in range(iters):
                    cand = list(seq)
                    for idx in rng_c.sample(f_idxs, 2 if rng_c.random() < 0.8 else 1):
                        op = cand[idx]
                        cand[idx] = GamePad(op.button, max(-127, min(127, op.stick_x + rng_c.randint(-sc, sc))), max(-127, min(127, op.stick_y + rng_c.randint(-sc, sc))))
                    sc_v = ev_369(cand)
                    if sc_v < be: be = sc_v; seq = cand
                if be < 5.0: break
            if be < 80.0:
                ok_b, blj2_pads = run_blj2_from_lock(seq)
                if ok_b:
                    pads.extend(blj2_pads)
                    blj2_ok = True
                    print(f"BLJ2 CLEARED (n_w={n_w} seed={seed_c}) @ rel={len(pads)}: c={s.coins} IDX={RNG_TO_IDX[s.rng]} pos=({s.pos[0]:.0f},{s.pos[2]:.0f})", flush=True)
                    break
        if blj2_ok:
            break
    assert blj2_ok, "BLJ2 failed!"

    # Step D0: Flagpole stop -> DIALOG_31 WIN
    sn_flag = jc.dump_mutable(jp_gen, g)
    best_win = None
    for mode in ("dive0", "dive1"):
        jc.restore_mutable(jp_gen, g, sn_flag); s.refresh_base()
        seq_f = []
        if mode == "dive0":
            p = GamePad(0x4000, *stick_to(s, 7400.0, -6380.0)); g.step_game(p); seq_f.append(p)
        else:
            p = GamePad(0, 0, 0); g.step_game(p); seq_f.append(p)
            p = GamePad(0x4000, *stick_to(s, 7400.0, -6380.0)); g.step_game(p); seq_f.append(p)
        for k_f in range(130):
            if s.dialog == 31:
                best_win = list(seq_f); break
            if s.dialog == 41:
                break
            if s.action == 0x20001306:
                p = GamePad(0x8000 if k_f % 2 == 0 else 0x4000, 0, 0)
            elif s.action == 0x00880456:
                p = GamePad(0x8000, *stick_to(s, 7400.0, -6400.0))
            else:
                d_w = math.hypot(7390.0 - s.pos[0], -6420.0 - s.pos[2])
                p = GamePad(0, *stick_to(s, 7390.0, -6420.0, mag=127 if d_w > 45 else 0))
            g.step_game(p); seq_f.append(p)
        if best_win is not None:
            break
    assert best_win is not None, "Did not trigger DIALOG_31!"
    jc.restore_mutable(jp_gen, g, sn_flag); s.refresh_base()
    for q in best_win:
        step(q)
    bcs_now = find_objs(s, 0x10, 7200.0, -5800.0, 2600.0)
    print(f"Step D0 KOOPA WIN DIALOG_31 @ rel={len(pads)} IDX={RNG_TO_IDX[s.rng]} bcs={[(i,round(x),round(z)) for i,x,y,z in bcs_now]}", flush=True)

    # Step D: fast LJs + 1f A grounded hops -> 81* L6A2!
    s3_idxs = set()
    for dk in range(750):
        if s.stars >= 81 and s.level == 6 and s.area == 2 and not s.in_save_menu():
            cs_v = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 12).value
            ex_idx = RNG_TO_IDX[s.rng]
            tier = "JACKPOT [32k..35.8k]!!" if 32000 <= ex_idx <= 35800 else ("GOLDEN [16k..35.8k]!" if 16000 <= ex_idx <= 35800 else "WRAP")
            print(f"\n>>> V077 v2.1 COMPLETE!! course={len(pads)}f (SAVED {3304-len(pads)}f vs #348, {2697-len(pads):+d}f vs v2!) cs=0x{cs_v:02x} exit_rng=0x{s.rng:04x} EXIT_IDX={ex_idx} [{tier}] (dt={time.time()-t0:.1f}s) <<<", flush=True)
            with open(os.path.join(out_dir, "_v077_v21_jackpot.json"), "w") as fp:
                json.dump({"course_dur": len(pads), "exit_rng": f"0x{s.rng:04x}", "exit_idx": ex_idx, "course_pads": [[q.button, q.stick_x, q.stick_y] for q in pads]}, fp)
            return
        if s.coins < 100:
            for oi, _, _, _ in find_objs(s, 0x1000, 7200.0, -6000.0, 2200.0):
                s3_idxs.add(oi)
        if s.dialog >= 0 or s.in_save_menu():
            step(GamePad(0x8000 if dk % 2 == 0 else 0x4000, 0, 0))
        elif s.stars >= 81:
            step(GamePad(0, 0, 0))
        elif s.coins < 100:
            bcs = find_objs(s, 0x10, s.pos[0], s.pos[2], 2400.0)
            if bcs:
                _, bx, by, bz = bcs[0]
                d_bc = math.hypot(bx - s.pos[0], bz - s.pos[2])
                sx, sy = stick_to(s, bx, bz)
                btn = 0
                if s.action == 0x00880456: btn = 0x8000
                elif s.action == 0x04808459 and s.fvel > 12.0: btn = 0xA000
                elif d_bc > 320.0 and s.action == 0x04000440 and s.fvel > 22.0 and abs(((math.atan2(bx - s.pos[0], bz - s.pos[2]) - s.yaw * math.pi / 32768.0 + math.pi) % (2 * math.pi)) - math.pi) < 0.35:
                    btn = 0x2000
                elif s.action & 0x800: btn = 0x8000
                step(GamePad(btn, sx, sy))
            else:
                step(GamePad(0, 0, 0))
        else:
            stars = find_objs(s, 0x1000, s.pos[0], s.pos[2], 2600.0)
            if s.stars < 80:
                stars = [o for o in stars if o[0] not in s3_idxs]
            if stars:
                _, sx_o, sy_o, sz_o = stars[0]
                d_s = math.hypot(sx_o - s.pos[0], sz_o - s.pos[2])
                sx, sy = stick_to(s, sx_o, sz_o, mag=127 if d_s > 12 else 0)
                if d_s < 110.0:
                    step(GamePad(0x8000 if (not (s.action & 0x800) and dk % 2 == 0) else 0, sx, sy))
                else:
                    btn = 0
                    if s.action == 0x00880456: btn = 0x8000
                    elif d_s > 360.0 and s.action == 0x04808459 and s.fvel > 12.0: btn = 0xA000
                    elif d_s > 380.0 and s.action == 0x04000440 and s.fvel > 22.0 and abs(((math.atan2(sx_o - s.pos[0], sz_o - s.pos[2]) - s.yaw * math.pi / 32768.0 + math.pi) % (2 * math.pi)) - math.pi) < 0.35:
                        btn = 0x2000
                    step(GamePad(btn, sx, sy))
            else:
                step(GamePad(0, 0, 0))
    raise RuntimeError(f"Step D timeout! st={s.stars} c={s.coins} pos={s.pos}")


if __name__ == "__main__":
    main()
