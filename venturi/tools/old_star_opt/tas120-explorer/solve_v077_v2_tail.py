#!/usr/bin/env python3
"""Stage 2 of V077 v2: Start from _v077_v2_chk_141.json[:1524] (0.001u exact u=96027, rel=1524, -67f vs #348!)
+ GamePad(0xA000, -15, -126) -> finish exact hyper-speed slide u=96028..96141 (c=85) -> beach GP u=96179 (kills o123!)
-> replay US 7310M u=96179..96894 (o114 + wind + 4-hop BLJ2 + Koopa WIN + rolling Blue Coin 100c+S3 overlap)!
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
    out_dir = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/2f_exact_rng")
    chk2 = json.load(open(os.path.join(out_dir, "_v077_v2_chk_141.json")))

    # Record US reference u=96027..96900
    gu = us_gen.create_game()
    su = jc.FastState(gu, jc.US)
    for i in range(96027):
        gu.step_game(us_pads[i])
    us_cam, us_st, us_iyaw, us_imag = {}, {}, {}, {}
    for u in range(96027, 96905):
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

    pads = [GamePad(b, x, y) for b, x, y in chk2[:1524]]
    for p in pads:
        g.step_game(p)

    def comp_pad(op, ui_idx, s_cur):
        if ui_idx in us_imag and us_imag[ui_idx] == 0.0:
            return GamePad(op.button, 0, 0)
        if ui_idx in us_cam and (op.stick_x or op.stick_y):
            ang = (s_cur.lakitu_yaw - us_cam[ui_idx]) * math.pi / 32768.0
            nsx = max(-127, min(127, int(round(op.stick_x * math.cos(ang) + op.stick_y * math.sin(ang)))))
            nsy = max(-127, min(127, int(round(op.stick_y * math.cos(ang) - op.stick_x * math.sin(ang)))))
            return GamePad(op.button, nsx, nsy)
        return op

    # u=96027 (locked exact (-15, -126)) + fine-tune u=96027,96028,96030 -> EXACT US u=96031 (-2835.98, -511.0, 4593.89, fv=-377.33)!
    sn_27 = jc.dump_mutable(jp_gen, g)
    up31, ufv31, uy31, ua31 = us_st[96031]
    best27 = (1e18, GamePad(0xA000, -15, -126), GamePad(0x2000, -127, 0), GamePad(0x8000, -15, -112))
    # First get exact u=96028 (-2468.223, -511.0, 4707.922, fv=-386.33)
    b27_p = GamePad(0xA000, -15, -126)
    best_27s = (1e18, b27_p)
    for dx in range(-4, 5):
        for dy in range(-4, 5):
            nx, ny = max(-127, min(127, -15 + dx)), max(-127, min(127, -126 + dy))
            jc.restore_mutable(jp_gen, g, sn_27); s.refresh_base()
            g.step_game(GamePad(0xA000, nx, ny))
            if abs(s.pos[1] + 511.0) < 0.5 and s.fvel < -380.0:
                sc = abs(s.fvel + 386.33) * 100 + abs(((s.yaw - 13262 + 32768) % 65536) - 32768) * 50
                if sc < best_27s[0]: best_27s = (sc, GamePad(0xA000, nx, ny))
    p27 = best_27s[1]
    jc.restore_mutable(jp_gen, g, sn_27); s.refresh_base()
    g.step_game(p27); pads.append(p27)
    # Sweep u=96028 stick -> hit EXACT US u=96029 (fv=-385.03, y=-511.0)!
    sn_28 = jc.dump_mutable(jp_gen, g)
    up29, ufv29, uy29, ua29 = us_st[96029]
    best28 = (1e18, comp_pad(us_pads[96028], 96028, s))
    for deg in range(0, 360, 2):
        a = deg * math.pi / 180.0
        sx = max(-127, min(127, int(round(127 * math.sin(a)))))
        sy = max(-127, min(127, int(round(127 * math.cos(a)))))
        jc.restore_mutable(jp_gen, g, sn_28); s.refresh_base()
        g.step_game(GamePad(0x2000, sx, sy))
        if abs(s.pos[1] + 511.0) < 0.5 and s.action == ua29:
            sc = abs(s.fvel - ufv29) * 100 + math.hypot(s.pos[0] - up29[0], s.pos[2] - up29[2]) * 20
            if sc < best28[0]: best28 = (sc, GamePad(0x2000, sx, sy))
    p28 = best28[1]
    jc.restore_mutable(jp_gen, g, sn_28); s.refresh_base()
    g.step_game(p28); pads.append(p28)
    print(f"PRE-LAUNCH u=96029: fv={s.fvel:.3f}(US {ufv29:.3f}) pos=({s.pos[0]:.3f},{s.pos[2]:.3f}) act=0x{s.action:x}", flush=True)
    p29 = GamePad(0x8000, 0, 0)
    g.step_game(p29); pads.append(p29)
    # Sweep u=96030 launch stick finely (including 5x5 local polish) -> EXACT u=96031!
    sn_30 = jc.dump_mutable(jp_gen, g)
    best30 = (1e18, comp_pad(us_pads[96030], 96030, s))
    for deg in range(0, 360, 2):
        a = deg * math.pi / 180.0
        for rm in (74, 86, 98, 112, 127):
            sx = max(-127, min(127, int(round(rm * math.sin(a)))))
            sy = max(-127, min(127, int(round(rm * math.cos(a)))))
            jc.restore_mutable(jp_gen, g, sn_30); s.refresh_base()
            g.step_game(GamePad(0x8000, sx, sy))
            dy = abs(((s.yaw - uy31 + 32768) % 65536) - 32768)
            sc = math.hypot(s.pos[0] - up31[0], s.pos[2] - up31[2]) * 20 + abs(s.pos[1] - up31[1]) * 50 + abs(s.fvel - ufv31) * 100 + dy * 30 + (0 if s.action == ua31 else 50000)
            if sc < best30[0]:
                best30 = (sc, GamePad(0x8000, sx, sy))
    bx, by = best30[1].stick_x, best30[1].stick_y
    for dx in range(-4, 5):
        for dy_s in range(-4, 5):
            nx, ny = max(-127, min(127, bx + dx)), max(-127, min(127, by + dy_s))
            jc.restore_mutable(jp_gen, g, sn_30); s.refresh_base()
            g.step_game(GamePad(0x8000, nx, ny))
            dy = abs(((s.yaw - uy31 + 32768) % 65536) - 32768)
            sc = math.hypot(s.pos[0] - up31[0], s.pos[2] - up31[2]) * 20 + abs(s.pos[1] - up31[1]) * 50 + abs(s.fvel - ufv31) * 100 + dy * 30 + (0 if s.action == ua31 else 50000)
            if sc < best30[0]:
                best30 = (sc, GamePad(0x8000, nx, ny))
    jc.restore_mutable(jp_gen, g, sn_30); s.refresh_base()
    g.step_game(best30[1]); pads.append(best30[1])
    print(f"LAUNCH u=96031 (rel={len(pads)}): err={best30[0]:.3f} act=0x{s.action:x} pos=({s.pos[0]:.2f},{s.pos[1]:.1f},{s.pos[2]:.2f}) fv={s.fvel:.2f} yaw={s.yaw}", flush=True)

    # Hyper-speed slide u=96031..96141 with exact intendedYaw lock!
    sn_96135 = None; idx_96135 = None
    for ui in range(96031, 96141):
        if ui == 96135:
            sn_96135 = jc.dump_mutable(jp_gen, g); idx_96135 = len(pads)
        op = us_pads[ui]
        p = comp_pad(op, ui, s)
        if ui in us_imag and us_imag[ui] > 0.01 and (p.stick_x or p.stick_y):
            sn_1 = jc.dump_mutable(jp_gen, g)
            g.step_game(p)
            ms_j = s.base + jc.JP["gMarioStates"]
            jp_iyaw = ctypes.c_int16.from_address(ms_j + 0x24).value
            jp_imag = ctypes.c_float.from_address(ms_j + 0x20).value
            d_iy = ((us_iyaw[ui] - jp_iyaw + 32768) % 65536) - 32768
            if abs(d_iy) > 3:
                ang_n = d_iy * math.pi / 32768.0
                nsx = max(-127, min(127, int(round(p.stick_x * math.cos(ang_n) - p.stick_y * math.sin(ang_n)))))
                nsy = max(-127, min(127, int(round(p.stick_y * math.cos(ang_n) + p.stick_x * math.sin(ang_n)))))
                p2 = GamePad(p.button, nsx, nsy)
                jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base()
                g.step_game(p2)
                ms_j = s.base + jc.JP["gMarioStates"]
                d_iy2 = ((us_iyaw[ui] - ctypes.c_int16.from_address(ms_j + 0x24).value + 32768) % 65536) - 32768
                if abs(d_iy2) < abs(d_iy):
                    p = p2
                else:
                    jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base()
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
                return sc + sy_err * 120.0 + pos_err + fv_err + act_pen
            best_p, best_sc = p, score_step()
            if best_sc > 4.0:
                if best_sc > 20.0:
                    base_ang = math.atan2(best_p.stick_x, -best_p.stick_y)
                    base_mag = min(127.0, math.hypot(op.stick_x, op.stick_y))
                    mags = [base_mag] if base_mag < 70 else [74.0, 86.0, 98.0, 112.0, 127.0]
                    for da in range(-2400, 2401, 15):
                        a = base_ang + da * math.pi / 32768.0
                        for rm in mags:
                            nx = max(-127, min(127, int(round(rm * math.sin(a)))))
                            ny = max(-127, min(127, int(round(-rm * math.cos(a)))))
                            jc.restore_mutable(jp_gen, g, sn_1); s.refresh_base()
                            g.step_game(GamePad(p.button, nx, ny))
                            sc_v = score_step()
                            if sc_v < best_sc:
                                best_sc = sc_v; best_p = GamePad(p.button, nx, ny)
                        if best_sc < 5.0:
                            break
                bx, by = best_p.stick_x, best_p.stick_y
                for dx in range(-5, 6):
                    for dy_s in range(-5, 6):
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
        pads.append(p)
        if ui in (96060, 96090, 96097, 96120, 96135):
            up = us_st[ui + 1][0]
            print(f"  slide u={ui+1}: c={s.coins} fv={s.fvel:.2f}(US {us_st[ui+1][1]:.2f}) d={math.dist(s.pos, up):.2f} act=0x{s.action:x}", flush=True)

    # Seam-free beach climb u=96141!
    if abs(s.pos[1] + 1535.0) > 2.0 or s.pos[0] < 5680.0:
        up141, ufv141, uy141, ua141 = us_st[96141]
        sub141 = list(pads[idx_96135:])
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
        pads[idx_96135:] = sub141
        jc.restore_mutable(jp_gen, g, sn_96135); s.refresh_base()
        for q in sub141: g.step_game(q)

    print(f">>> BEACH CLIMB u=96141 @ rel={len(pads)} (OLD=1705!! SAVED={1705-len(pads)}f!) c={s.coins} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) fv={s.fvel:.1f} <<<", flush=True)
    assert s.coins == 85 and abs(s.pos[1] + 1535.0) < 2.0 and s.pos[0] > 5680.0

    # Optimize 37 flat-sand frames u=96141..96179 -> EXACT US u=96179 (7014.88, -1515.0, -4591.42, yaw=-27824)!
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
        return math.hypot(s.pos[0] - up160[0], s.pos[2] - up160[2]) * 20.0 + abs(s.fvel - ufv160) * 50.0 + dy * 3.0 + ap
    b160 = ev160(sub160)
    for sc, iters in [(48, 800), (20, 800), (8, 800), (3, 700), (1, 500)]:
        for _ in range(iters):
            cand = list(sub160)
            for idx in rng.sample(range(19), rng.choice([1, 2])):
                op_c = cand[idx]
                cand[idx] = GamePad(op_c.button, max(-127, min(127, op_c.stick_x + rng.randint(-sc, sc))),
                                    max(-127, min(127, op_c.stick_y + rng.randint(-sc, sc))))
            inf = ev160(cand)
            if inf < b160: b160 = inf; sub160 = cand
        if b160 < 5.0: break
    jc.restore_mutable(jp_gen, g, sn_141); s.refresh_base()
    for q in sub160: g.step_game(q)
    up179, ufv179, uy179, ua179 = us_st[96179]
    sub179 = []
    for uu in range(96160, 96177):
        q = comp_pad(us_pads[uu], uu, s)
        g.step_game(q); sub179.append(q)
    sub179.append(GamePad(0xA000, 0, 0))
    joint179 = list(sub160) + list(sub179)
    def ev_j179(seq):
        jc.restore_mutable(jp_gen, g, sn_141); s.refresh_base()
        for q in seq: g.step_game(q)
        dy = abs(((s.yaw - uy179 + 32768) % 65536) - 32768)
        ap = 0.0 if (s.action == ua179 and abs(s.pos[1] - up179[1]) < 2.0) else 50000.0
        return math.hypot(s.pos[0] - up179[0], s.pos[2] - up179[2]) * 40.0 + abs(s.pos[1] - up179[1]) * 40.0 + abs(s.fvel - ufv179) * 50.0 + dy * 2.0 + ap
    bj = ev_j179(joint179)
    for sc, iters in [(48, 900), (20, 900), (8, 900), (3, 800), (1, 700)]:
        for _ in range(iters):
            cand = list(joint179)
            for idx in rng.sample(range(36), rng.choice([1, 2])):
                op_c = cand[idx]
                cand[idx] = GamePad(op_c.button, max(-127, min(127, op_c.stick_x + rng.randint(-sc, sc))),
                                    max(-127, min(127, op_c.stick_y + rng.randint(-sc, sc))))
            inf = ev_j179(cand)
            if inf < bj: bj = inf; joint179 = cand
        if bj < 0.25: break
    jc.restore_mutable(jp_gen, g, sn_141); s.refresh_base()
    for q in joint179: g.step_game(q)
    pads.extend(joint179)
    _, _, gx123, _, gz123 = obj_pos(s, 123)
    _, _, gx114, _, gz114 = obj_pos(s, 114)
    _, _, kx, _, kz = obj_pos(s, 16)
    print(f">>> FULL-STOP LOCK u=96179 @ rel={len(pads)} (OLD=1743!! SAVED={1743-len(pads)}f!) err={bj:.3f} pos=({s.pos[0]:.2f},{s.pos[1]:.1f},{s.pos[2]:.2f}) o123=({gx123:.0f},{gz123:.0f},d={math.hypot(gx123-s.pos[0],gz123-s.pos[2]):.0f}) o114=({gx114:.0f},{gz114:.0f}) K=({kx:.0f},{kz:.0f}) <<<", flush=True)

    # Save exact fast u=96179 checkpoint!
    with open(os.path.join(out_dir, "_v077_v2_chk_179.json"), "w") as fp:
        json.dump([[q.button, q.stick_x, q.stick_y] for q in pads], fp)

    # Now replay US u=96179..96900 directly with camera compensation + DIALOG_31/13 sync and see what happens!!
    ui = 96179; synced = set()
    while ui < 96902:
        if s.dialog in (31, 13) and s.dialog not in synced:
            did = s.dialog; synced.add(did)
            us_close = {31: 96523, 13: 96762}[did]
            dk = 0
            while s.dialog == did and dk < 100:
                p = GamePad(0x8000 if dk % 2 == 0 else 0x4000, 0, 0)
                g.step_game(p); pads.append(p); dk += 1
            print(f"  SYNC DIALOG_{did} dk={dk} @ rel={len(pads)} st={s.stars} c={s.coins}", flush=True)
            ui = us_close; continue
        p = comp_pad(us_pads[ui], ui, s)
        g.step_game(p); pads.append(p); ui += 1
        if ui in (96210, 96254, 96284, 96354, 96366, 96401, 96411, 96434, 96455, 96476, 96555, 96660, 96780):
            up = us_st[ui][0]
            a123, _, _, _, _ = obj_pos(s, 123)
            _, _, kx, _, kz = obj_pos(s, 16)
            print(f"  rel={len(pads):4d} u={ui}: st={s.stars} c={s.coins:3d} o123={a123} act=0x{s.action:08x} pos=({s.pos[0]:6.1f},{s.pos[1]:6.1f},{s.pos[2]:6.1f}) US=({up[0]:6.1f},{up[1]:6.1f},{up[2]:6.1f}) K=({kx:.0f},{kz:.0f})", flush=True)
        if s.stars >= 81 and s.level == 6 and s.area == 2 and not s.in_save_menu():
            cs_v = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 12).value
            print(f"\n>>> BOOOOOOOOOOOM!! V077 v2 COMPLETE IN ONE SHOT!! course={len(pads)}f (US=2266f, delta={len(pads)-2266:+d}f!!) st={s.stars} cs_thi=0x{cs_v:02x} exit_rng=0x{s.rng:04x} (dt={time.time()-t0:.1f}s) <<<", flush=True)
            with open(os.path.join(out_dir, "_v077_v2_course_best.json"), "w") as fp:
                json.dump({"course_dur": len(pads), "exit_rng": f"0x{s.rng:04x}",
                           "course_pads": [[q.button, q.stick_x, q.stick_y] for q in pads]}, fp)
            return


if __name__ == "__main__":
    main()
