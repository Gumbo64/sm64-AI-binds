#!/usr/bin/env python3
"""Complete V077 v2 solver (~2,290..2,335f, <= +80f vs US 2,266f, saving ~-970..-1,010f vs #348 3,304f!):
Starts from _v077_v2_fast_141.json (rel=1624, u=96141 c=85 beach climb, -81f vs #348!):
  1. Step A (rel=1624..~1652): Fast slide/steer from u=96141 -> GP shockwave o123 + 1f wiggle so o70 Blue Coin rolls SOUTH straight to Koopa (7208, -6046)!
  2. Step B1 (rel~1652..~1745): Immediate LJ north -> instant GP shockwave o114 -> grab Blue Coin (c=85->90)!
  3. Step B2 (rel~1745..~1848): Direct vertical wind flight (NO dive!) -> immediate landing walk + 8..12f optimizer straight into EXACT u=96369 (ACT_CROUCH_SLIDE, fv=10.02, yaw=-10)!
  4. Step C (rel~1848..~1954): US 5-hop BLJ2 (u=96369..96475, fv=-103.41 -> -126.64, c=90->95) -> south beach slide -> BEAT KOOPA (< rel=1965!)!
  5. Step D (rel~1954..~2320): DIALOG_31 WIN + grab o70 (c=95->100) right at (7208,-6046) -> 100c+S3 Star overlap -> 81* cs_thi=0x47 L6A2!
Saves runs/old_star_opt/tas120-explorer/2f_exact_rng/_v077_v2_course_best.json.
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


def obj_pos(s, idx):
    a = s.base + jc.JP["gObjectPool"] + idx * 0x260
    act = ctypes.c_int16.from_address(a + 0x74).value & 1
    it = ctypes.c_uint32.from_address(a + 0x130).value
    ox, oy, oz = [ctypes.c_float.from_address(a + 0xA0 + 4 * k).value for k in range(3)]
    return act, it, ox, oy, oz


def find_objs(s, int_val, cx, cz, rad):
    pool = s.base + jc.JP["gObjectPool"]
    res = []
    for i in range(240):
        a = pool + i * 0x260
        if not (ctypes.c_int16.from_address(a + 0x74).value & 1):
            continue
        if ctypes.c_uint32.from_address(a + 0x130).value == int_val:
            ox, oy, oz = [ctypes.c_float.from_address(a + 0xA0 + 4 * k).value for k in range(3)]
            if math.hypot(ox - cx, oz - cz) < rad:
                res.append((i, ox, oy, oz))
    return res


def main():
    t0 = time.time()
    rng = random.Random(42)
    us_gen = SM64GameGenerator.from_file("/workspaces/sm64-combined/sm64-binds/baserom.us.z64")
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_v076 = jc.load_m64(os.path.join(BASE, "runs/old_star_opt/coin100-runner/v076_s1s2_prefix.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)
    out_dir = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng")
    fast_141 = json.load(open(os.path.join(out_dir, "_v077_v2_fast_141.json")))

    # Record US reference u=96141..96182 & u=96369..96480
    gu = us_gen.create_game()
    su = jc.FastState(gu, jc.US)
    for i in range(96141):
        gu.step_game(us_pads[i])
    us_cam, us_st, us_iyaw, us_imag = {}, {}, {}, {}
    for u in range(96141, 96485):
        if u <= 96182 or u >= 96369:
            us_cam[u] = su.lakitu_yaw
            us_st[u] = (su.pos, su.fvel, su.yaw, su.action)
        gu.step_game(us_pads[u])
        if u <= 96182 or u >= 96369:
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

    def comp_pad(op, ui_idx, s_cur):
        if ui_idx in us_imag and us_imag[ui_idx] == 0.0:
            return GamePad(op.button, 0, 0)
        if ui_idx in us_cam and (op.stick_x or op.stick_y):
            ang = (s_cur.lakitu_yaw - us_cam[ui_idx]) * math.pi / 32768.0
            return GamePad(op.button, max(-127, min(127, int(round(op.stick_x * math.cos(ang) + op.stick_y * math.sin(ang))))),
                           max(-127, min(127, int(round(op.stick_y * math.cos(ang) - op.stick_x * math.sin(ang))))))
        return op

    wl_path = os.path.join(out_dir, "_v077_v2_wind_land.json")
    if os.path.exists(wl_path):
        pads = [GamePad(b, x, y) for b, x, y in json.load(open(wl_path))]
        for p in pads:
            g.step_game(p)
        print(f"Loaded _v077_v2_wind_land.json @ rel={len(pads)}: act=0x{s.action:x} fv={s.fvel:.1f} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) yaw={s.yaw}", flush=True)
    else:
        # --- STEP A: Reuse proven o123 GP (best_course[:1678]) + 8f post-GP RNG wiggle so o125 Blue Coin shoots SSE (yaw~30500) straight to S3/Koopa (7200,-6050)!! ---
        best_prev = json.load(open(os.path.join(out_dir, "_v077_v2_course_best.json")))["course_pads"]
        pads = [GamePad(b, x, y) for b, x, y in best_prev[:1678]]
        for p in pads:
            g.step_game(p)
        sn_1678 = jc.dump_mutable(jp_gen, g)
        best_wig = (1e18, None, 0, 0, 0)
        rng_w = random.Random(19)
        for trial in range(360):
            jc.restore_mutable(jp_gen, g, sn_1678); s.refresh_base()
            wig = []
            for k in range(1678, 1687):
                b, sx, sy = best_prev[k]
                if 1680 <= k < 1686 and rng_w.random() < 0.7:
                    # Keep running NORTH cleanly (NO 0x4000 punch/dive!) while perturbing stick/dust for RNG!
                    b = rng_w.choice([0, 0, 0, 0x2000])
                    sx = max(-127, min(127, sx + rng_w.randint(-45, 45)))
                    sy = max(-127, min(127, sy + rng_w.randint(-45, 45)))
                p = GamePad(b, sx, sy); g.step_game(p); wig.append(p)
            bcs_w = find_objs(s, 0x10, 7000.0, -4800.0, 650.0)
            if not bcs_w:
                continue
            oi = bcs_w[0][0]
            ob_a = s.base + jc.JP["gObjectPool"] + oi * 0x260
            yaw_bc = ctypes.c_int32.from_address(ob_a + 0xC8).value & 0xFFFF
            # Ideal yaw from (6968,-4710) to (7200,-6050): 30980 (170.2 deg)!
            y_err = abs(yaw_bc - 31000)
            if y_err < 3600:
                m_x, m_z = s.pos[0], s.pos[2]
                for _ in range(55):
                    g.step_game(GamePad(0, 0, 0))
                bx2 = ctypes.c_float.from_address(ob_a + 0xA0).value
                bz2 = ctypes.c_float.from_address(ob_a + 0xA8).value
                sc_w = math.hypot(bx2 - 7180.0, bz2 + 6050.0) + y_err * 0.15 + max(0.0, -4720.0 - m_z) * 2.0
                if sc_w < best_wig[0]:
                    best_wig = (sc_w, list(wig), yaw_bc, bx2, bz2)
                if sc_w < 850.0:
                    break
        assert best_wig[1] is not None, "No south-shooting RNG wiggle found!"
        jc.restore_mutable(jp_gen, g, sn_1678); s.refresh_base()
        for q in best_wig[1]:
            g.step_game(q); pads.append(q)
        print(f"Step A RNG-wiggled o125 SOUTH @ rel={len(pads)}: yaw={best_wig[2]} ({best_wig[2]*360/65536:.1f}deg) +55f=({best_wig[3]:.0f},{best_wig[4]:.0f}) M=({s.pos[0]:.0f},{s.pos[2]:.0f})", flush=True)

        def step_init(p):
            g.step_game(p); pads.append(p)

        # --- STEP B1 (task-5291 EXACT working LJ north -> GP o114 -> c=90!): ---
        for _ in range(24):
            if s.action in (0x0C400201, 0x04000440):
                break
            _, _, gx, _, gz = obj_pos(s, 114)
            step_init(GamePad(0, *stick_to(s, gx, gz - 120.0)))
        for _ in range(95):
            _, _, gx, gy, gz = obj_pos(s, 114)
            d = math.hypot(gx - s.pos[0], gz - s.pos[2])
            if d < 260.0 and s.pos[2] < -2650.0:
                break
            if s.action in (0x0C008220, 0x0C008221, 0x04008448):
                step_init(GamePad(0, 0, 0)); continue
            tx_g, tz_g = gx, gz - 120.0
            sx, sy = stick_to(s, tx_g, tz_g)
            btn = 0
            if s.action == 0x04808459 and s.fvel > 12.0: btn = 0xA000
            elif d > 850.0 and s.action == 0x04000440 and s.fvel > 28.5:
                tyaw = math.atan2(tx_g - s.pos[0], tz_g - s.pos[2])
                myaw = s.yaw * math.pi / 32768.0
                if abs(((tyaw - myaw + math.pi) % (2 * math.pi)) - math.pi) < 0.25:
                    btn = 0x2000
            step_init(GamePad(btn, sx, sy))
        print(f"Step B1 pre-GP @ rel={len(pads)}: act=0x{s.action:x} pos=({s.pos[0]:.0f},{s.pos[1]:.0f},{s.pos[2]:.0f}) o114=({obj_pos(s,114)[2]:.0f},{obj_pos(s,114)[4]:.0f})", flush=True)
        if not (s.action & 0x800):
            step_init(GamePad(0x8000, 0, 0))
            step_init(GamePad(0, 0, 0))
        for _ in range(8):
            if s.action == 0x008008A9:
                break
            step_init(GamePad(0x2000, 0, 0))
        for _ in range(30):
            if s.action in (0x0C400201, 0x04000440) or s.coins >= 90:
                break
            bcs = find_objs(s, 0x10, s.pos[0], s.pos[2], 700.0)
            if bcs:
                _, bx, _, bz = bcs[0]
                step_init(GamePad(0, *stick_to(s, bx, bz)))
            else:
                step_init(GamePad(0, *stick_to(s, 5800.0, -780.0)))
        for _ in range(55):
            if s.coins >= 90:
                break
            bcs = find_objs(s, 0x10, s.pos[0], s.pos[2], 700.0)
            if bcs:
                bcs.sort(key=lambda b: (b[1] - s.pos[0]) ** 2 + (b[3] - s.pos[2]) ** 2)
                _, bx, by, bz = bcs[0]
                sx, sy = stick_to(s, bx, bz)
                btn = 0x8000 if (by > s.pos[1] + 55.0 and math.hypot(bx - s.pos[0], bz - s.pos[2]) < 170.0 and not (s.action & 0x800)) else (0x8000 if (s.action & 0x800) else 0)
                step_init(GamePad(btn, sx, sy))
            else:
                _, _, gx, gy, gz = obj_pos(s, 114)
                step_init(GamePad(0, *stick_to(s, gx, gz)))
        print(f"Step B1 o114 c={s.coins} @ rel={len(pads)} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)
        assert s.coins >= 90
        # Wind aim sweep -> land RIGHT ON THE SLOPE (y > -2036, near (5728, -2016, -755))!
        sn_b1 = jc.dump_mutable(jp_gen, g)
        best_wl = (1e18, None)
        for aim_x in (5780.0, 5840.0, 5880.0, 5940.0):
            for aim_z in (-1050.0, -1200.0):
                for z_j in (-3150.0, -3050.0, -2980.0, -2920.0):
                    for d_off in (150.0, 280.0, 420.0):
                        jc.restore_mutable(jp_gen, g, sn_b1); s.refresh_base()
                        sq_w = []
                        for _ in range(130):
                            if s.pos[2] > -1050.0 and s.pos[0] < 5950.0 and s.pos[1] > -2060.0 and not (s.action & 0x800):
                                break
                            if s.pos[2] > -650.0 or s.pos[1] < -3500.0:
                                break
                            if s.pos[2] < -3250.0:
                                sx, sy = stick_to(s, 6780.0, -3100.0)
                            else:
                                sx, sy = stick_to(s, aim_x, aim_z)
                            btn = 0
                            if s.action in (0x03000880, 0x0100088C) and (z_j + d_off) < s.pos[2] < (z_j + 750.0):
                                btn = 0x4000
                            elif z_j < s.pos[2] < (z_j + 550.0) and not (s.action & 0x800):
                                btn = 0x8000
                            p = GamePad(btn, sx, sy); g.step_game(p); sq_w.append(p)
                        on_slope = (s.pos[1] > -2036.0 and -950.0 < s.pos[2] < -690.0 and 5690.0 < s.pos[0] < 5820.0 and not (s.action & 0x800))
                        on_beach = (s.pos[1] > -2060.0 and -1050.0 < s.pos[2] < -690.0 and 5690.0 < s.pos[0] < 5950.0 and not (s.action & 0x800))
                        pen = 0.0 if on_slope else (500.0 if on_beach else 100000.0)
                        sc_w = len(sq_w) * 2.0 + math.hypot(s.pos[0] - 5730.0, s.pos[2] + 750.0) + pen
                        if sc_w < best_wl[0]:
                            best_wl = (sc_w, list(sq_w), (s.pos[0], s.pos[1], s.pos[2], s.action))
        assert best_wl[0] < 5000.0, f"Wind land failed! best sc={best_wl[0]:.1f} end={best_wl[2]}"
        jc.restore_mutable(jp_gen, g, sn_b1); s.refresh_base()
        for q in best_wl[1]:
            step_init(q)
        with open(wl_path, "w") as fp:
            json.dump([[q.button, q.stick_x, q.stick_y] for q in pads], fp)
        print(f"Saved _v077_v2_wind_land.json @ rel={len(pads)}: act=0x{s.action:x} fv={s.fvel:.1f} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) yaw={s.yaw}", flush=True)

    def step(p):
        g.step_game(p); pads.append(p)

    # Fast rollout from wind_land (5697, -2018, -743) -> ACT_IDLE at (5732, -2021, -718..-744) in ~30..36f so Mario beats Koopa!
    sn_wl = jc.dump_mutable(jp_gen, g)
    best_pre = (1e18, None)
    for n_sl in (0, 1):
        for b_exit in (0x8000, 0x4000):
            for mag_s in (0, 127):
                for tz_p in (-714.0, -724.0, -736.0):
                    for d_stop in (8.0, 16.0):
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
                        for _ in range(20):
                            d_t = math.hypot(5732.2 - s.pos[0], tz_p - s.pos[2])
                            if d_t < d_stop and abs(s.pos[1] + 2021.8) < 5.0 and not (s.action & 0x800):
                                break
                            p = GamePad(0, *stick_to(s, 5732.2, tz_p, mag=60 if d_t < 24 else 127))
                            g.step_game(p); sq.append(p)
                        for _ in range(18):
                            if s.action == 0x0C400201 and s.fvel == 0.0:
                                break
                            p = GamePad(0, 0, 0); g.step_game(p); sq.append(p)
                        ok_p = (s.action == 0x0C400201 and s.fvel == 0.0 and abs(s.pos[1] + 2021.8) < 5.0 and -750.0 < s.pos[2] < -700.0 and abs(s.pos[0] - 5732.0) < 12.0)
                        sc_p = len(sq) * 15.0 + abs(s.pos[0] - 5732.2) * 3.0 + (0.0 if ok_p else 5000.0)
                        if sc_p < best_pre[0]:
                            best_pre = (sc_p, list(sq))
    jc.restore_mutable(jp_gen, g, sn_wl); s.refresh_base()
    for q in best_pre[1]:
        step(q)
    tx, tz, tfv, tyaw = 5729.80, -634.85, 10.02, -10
    _, _, kx, _, kz = obj_pos(s, 16)
    print(f"Step B2 pre-96369 @ rel={len(pads)} (+{len(best_pre[1])}f): act=0x{s.action:x} fv={s.fvel:.1f} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) K=({kx:.0f},{kz:.0f})", flush=True)
    sn_pre = jc.dump_mutable(jp_gen, g)

    # --- STEP C1+C2: Lock u=96369 (EXACT task-5580 wind-clearing sweet spot: x=5729.83, z=-635.66, fv=10.14 -> 100% clears wind at u=96434!) ---
    tx, tz, tfv, tyaw = 5729.83, -635.66, 10.14, -10
    def run_blj2_from_lock(lock_seq):
        jc.restore_mutable(jp_gen, g, sn_pre); s.refresh_base()
        out_p = list(lock_seq)
        for q in lock_seq: g.step_game(q)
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
                    p2 = GamePad(p.button, max(-127, min(127, int(round(p.stick_x * math.cos(ang_n) - p.stick_y * math.sin(ang_n))))),
                                 max(-127, min(127, int(round(p.stick_y * math.cos(ang_n) + p.stick_x * math.sin(ang_n))))))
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
            if u in (96409, 96427, 96433, 96445, 96454, 96470, 96474):
                up = us_st[u + 1][0]
                _, _, kx, _, kz = obj_pos(s, 16)
                print(f"  BLJ2 u={u+1} (rel={len(pads)+len(out_p)}): c={s.coins} act=0x{s.action:08x} fv={s.fvel:7.2f}(US {us_st[u+1][1]:7.2f}) pos=({s.pos[0]:6.1f},{s.pos[1]:7.1f},{s.pos[2]:7.1f}) US=({up[0]:6.1f},{up[1]:7.1f},{up[2]:7.1f}) K=({kx:.0f},{kz:.0f})", flush=True)
        return True, out_p

    blj2_ok = False
    for n_w in (5, 6, 7, 8):
        for seed_c in (1, 13, 2, 42, 7, 99, 3, 5, 10, 77):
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
            for sc, iters in [(42, 800), (16, 700), (6, 600), (2, 500), (1, 400)]:
                for _ in range(iters):
                    cand = list(seq)
                    for idx in rng_c.sample(f_idxs, 2 if rng_c.random() < 0.8 else 1):
                        op = cand[idx]
                        cand[idx] = GamePad(op.button, max(-127, min(127, op.stick_x + rng_c.randint(-sc, sc))),
                                            max(-127, min(127, op.stick_y + rng_c.randint(-sc, sc))))
                    sc_v = ev_369(cand)
                    if sc_v < be: be = sc_v; seq = cand
                if be < 5.0: break
            jc.restore_mutable(jp_gen, g, sn_pre); s.refresh_base()
            for q in seq: g.step_game(q)
            print(f"  n_w={n_w} seed={seed_c}: err={be:.2f} fv={s.fvel:.3f} pos=({s.pos[0]:.3f},{s.pos[2]:.3f})", flush=True)
            if be < 100.0:
                ok_b, blj2_pads = run_blj2_from_lock(seq)
                if ok_b:
                    pads.extend(blj2_pads)
                    blj2_ok = True
                    break
        if blj2_ok:
            break
    assert blj2_ok, "No seed cleared BLJ2 wind!"
    # Check if ALREADY in 0x20001306 / DIALOG_31 from u=96369..96475! Otherwise sweep ground-stop / B-dive / Z-crouch!
    sn_flag = jc.dump_mutable(jp_gen, g)
    best_win = None
    if s.dialog == 31 or s.action == 0x20001306:
        best_win = (0, [])
    else:
        for mode in ("dive0", "dive1"):
            jc.restore_mutable(jp_gen, g, sn_flag); s.refresh_base()
            seq_f = []
            if mode == "dive0":
                p = GamePad(0x4000, *stick_to(s, 7400.0, -6380.0)); g.step_game(p); seq_f.append(p)
            elif mode == "dive1":
                p = GamePad(0, 0, 0); g.step_game(p); seq_f.append(p)
                p = GamePad(0x4000, *stick_to(s, 7400.0, -6380.0)); g.step_game(p); seq_f.append(p)
            for k_f in range(120):
                if s.dialog == 31:
                    best_win = (len(seq_f), list(seq_f)); break
                if s.dialog == 41:
                    break
                if s.action == 0x20001306:
                    p = GamePad(0x8000 if k_f % 2 == 0 else 0x4000, 0, 0)
                elif s.action == 0x00880456:
                    p = GamePad(0x8000, *stick_to(s, 7400.0, -6400.0))
                else:
                    # Stand right next to Koopa's finish spot (7390, -6420) so DIALOG_31 triggers IMMEDIATELY on Koopa arrival!
                    d_w = math.hypot(7390.0 - s.pos[0], -6420.0 - s.pos[2])
                    p = GamePad(0, *stick_to(s, 7390.0, -6420.0, mag=127 if d_w > 45 else 0))
                g.step_game(p); seq_f.append(p)
            print(f"  flag probe {mode}: end_dlg={s.dialog} act=0x{s.action:x} rel={len(pads)+len(seq_f)} pos=({s.pos[0]:.0f},{s.pos[2]:.0f})", flush=True)
            if best_win is not None:
                break
    assert best_win is not None, "Did not trigger DIALOG_31!"
    jc.restore_mutable(jp_gen, g, sn_flag); s.refresh_base()
    for q in best_win[1]:
        step(q)
    _, _, kx, _, kz = obj_pos(s, 16)
    bcs_now = find_objs(s, 0x10, 7200.0, -5800.0, 2600.0)
    print(f"Step D0 KOOPA WIN DIALOG_31 @ rel={len(pads)}!! c={s.coins} dlg={s.dialog} act=0x{s.action:x} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) K=({kx:.0f},{kz:.0f}) bcs={[(i,round(x),round(z)) for i,x,y,z in bcs_now]}", flush=True)

    # --- STEP D: DIALOG_31 WIN + grab o70 (c=95->100) right next to S3 + 100c (80*) FIRST then S3 (81*) -> L6A2! ---
    dlg31_done = False
    s3_idxs = set()
    best_path = os.path.join(out_dir, "_v077_v2_course_best.json")
    prev_dur = json.load(open(best_path))["course_dur"] if os.path.exists(best_path) else 99999
    for dk in range(800):
        if s.stars >= 81 and s.level == 6 and s.area == 2 and not s.in_save_menu():
            cs_v = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 12).value
            print(f"\n>>> BOOOOOOOOOOOOOOOOOOOM!! V077 v2 @ 0x8a22 COMPLETE!! course={len(pads)}f (US=2266f, delta={len(pads)-2266:+d}f!! SAVED {3304-len(pads)}f vs #348!!) st={s.stars} cs_thi=0x{cs_v:02x} exit_rng=0x{s.rng:04x} (dt={time.time()-t0:.1f}s) <<<", flush=True)
            if len(pads) < prev_dur:
                with open(best_path, "w") as fp:
                    json.dump({"course_dur": len(pads), "exit_rng": f"0x{s.rng:04x}",
                               "course_pads": [[q.button, q.stick_x, q.stick_y] for q in pads]}, fp)
                print(f"Saved NEW BEST _v077_v2_course_best.json ({len(pads)}f < prev {prev_dur}f)!", flush=True)
            return
        if s.coins < 100:
            for oi, _, _, _ in find_objs(s, 0x1000, 7200.0, -6000.0, 2200.0):
                s3_idxs.add(oi)
        if s.dialog >= 0 or s.in_save_menu():
            if s.dialog == 31:
                dlg31_done = True
            step(GamePad(0x8000 if dk % 2 == 0 else 0x4000, 0, 0))
        elif s.stars >= 81:
            step(GamePad(0, 0, 0))
        elif not dlg31_done:
            if s.action == 0x20001306:
                step(GamePad(0x8000 if dk % 2 == 0 else 0, 0, 0))
            else:
                _, _, kx, _, kz = obj_pos(s, 16)
                d_k = math.hypot(kx - s.pos[0], kz - s.pos[2])
                btn = 0x4000 if (d_k < 240 and dk % 3 == 0) else 0
                step(GamePad(btn, *stick_to(s, kx, kz, mag=127 if d_k > 80 else 0)))
        elif s.coins < 100:
            bcs = find_objs(s, 0x10, s.pos[0], s.pos[2], 2400.0)
            if bcs:
                _, bx, by, bz = bcs[0]
                d_bc = math.hypot(bx - s.pos[0], bz - s.pos[2])
                sx, sy = stick_to(s, bx, bz)
                btn = 0
                if s.action == 0x04808459 and s.fvel > 12.0: btn = 0xA000
                elif d_bc > 420.0 and s.action == 0x04000440 and s.fvel > 28.0:
                    if abs(((math.atan2(bx - s.pos[0], bz - s.pos[2]) - s.yaw * math.pi / 32768.0 + math.pi) % (2 * math.pi)) - math.pi) < 0.25:
                        btn = 0x2000
                elif by > s.pos[1] + 55.0 and d_bc < 140.0 and not (s.action & 0x800):
                    btn = 0x8000
                elif s.action & 0x800:
                    btn = 0x8000
                step(GamePad(btn, sx, sy))
            else:
                step(GamePad(0, 0, 0))
        else:
            stars_obj = find_objs(s, 0x1000, s.pos[0], s.pos[2], 2600.0)
            if s.stars < 80:
                c100_objs = [o for o in stars_obj if o[0] not in s3_idxs]
                if c100_objs:
                    stars_obj = c100_objs
            if stars_obj:
                stars_obj.sort(key=lambda o: (o[1] - s.pos[0]) ** 2 + (o[3] - s.pos[2]) ** 2)
                _, sx_o, sy_o, sz_o = stars_obj[0]
                d_s = math.hypot(sx_o - s.pos[0], sz_o - s.pos[2])
                sx, sy = stick_to(s, sx_o, sz_o, mag=127 if d_s > 18 else 0)
                if d_s > 420.0 and s.action == 0x04808459 and s.fvel > 12.0:
                    step(GamePad(0xA000, sx, sy))
                elif d_s > 450.0 and s.action == 0x04000440 and s.fvel > 28.0 and abs(((math.atan2(sx_o - s.pos[0], sz_o - s.pos[2]) - s.yaw * math.pi / 32768.0 + math.pi) % (2 * math.pi)) - math.pi) < 0.25:
                    step(GamePad(0x2000, sx, sy))
                elif d_s < 75.0 and sy_o > s.pos[1] + 55.0:
                    if s.action in (0x0C008220, 0x0C008221, 0x04808459):
                        step(GamePad(0xA000, 0, 0))
                    elif not (s.action & 0x800) and s.fvel < 16.0:
                        step(GamePad(0x2000, 0, 0))
                    elif not (s.action & 0x800):
                        step(GamePad(0, 0, 0))
                    else:
                        step(GamePad(0x8000, sx, sy))
                else:
                    step(GamePad(0x8000 if (s.action & 0x800) else 0, sx, sy))
            else:
                step(GamePad(0, *stick_to(s, 7208.0, -6046.0, mag=127 if math.hypot(7208 - s.pos[0], -6046 - s.pos[2]) > 40 else 0)))
        if dk % 50 == 0:
            _, _, kx, _, kz = obj_pos(s, 16)
            print(f"  Step D +{dk:3d}f (rel={len(pads)}): st={s.stars} c={s.coins} dlg={s.dialog} d31={dlg31_done} act=0x{s.action:x} pos=({s.pos[0]:.0f},{s.pos[1]:.0f},{s.pos[2]:.0f}) K=({kx:.0f},{kz:.0f})", flush=True)


if __name__ == "__main__":
    main()
