#!/usr/bin/env python3
"""From _v101_31c_post_box3600.m64 (len=147382, 29c):
  1) Drop onto y=-19 south deck (len=147537, 29c).
  2) Beam-sweep BOX_300_SOUTH (520,300,1500) (+3c) + BOX_300_EAST (1240,300,840) (+3c) -> 34..35c!
  3) Beam-walk to BLUE_SWITCH (-1203,-19,-170), pound it & sweep all 7 Blue Coins (+35c) -> 69..70c!
  4) Beam-drop to BOX_-2200 (840,-2200,860) (+3c -> 72..73c) & BOX_-3720 (-1140,-3720,-1620) (+3c -> 75..76c),
     keeping ALL 8 Red Coins (+16c) + BOX_-4920 (+10c) + 2 yellow (+2c) = +28c UNTOUCHED -> pot >= 103..104c!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import math
import os
import pickle
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")


def steer(s, tx, tz, btn=0, mag=127):
    diff = math.atan2(tx - s.pos[0], tz - s.pos[2]) - s.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def bs_oact(s):
    pool = jc.JP["gObjectPool"]
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value:
            continue
        if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007F7150:
            return ctypes.c_int32.from_address(a + 0x14C).value
    return 99


def box_oact(s, bx, by, bz):
    pool = jc.JP["gObjectPool"]
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value:
            continue
        if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007F6E20:
            if abs(ctypes.c_float.from_address(a + 0xA0).value - bx) < 80 and abs(ctypes.c_float.from_address(a + 0xA4).value - by) < 80 and abs(ctypes.c_float.from_address(a + 0xA8).value - bz) < 80:
                return ctypes.c_int32.from_address(a + 0x14C).value
    return 99


def active_blue_coins(s):
    pool = jc.JP["gObjectPool"]
    res = []
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value:
            continue
        if ctypes.c_uint32.from_address(a + 0x20C).value == 0x007F7170:
            res.append((ctypes.c_float.from_address(a + 0xA0).value, ctypes.c_float.from_address(a + 0xA8).value))
    return res


def nearby_coins(s, y_min, y_max, max_d=1400.0):
    pool = jc.JP["gObjectPool"]
    mx, my, mz = s.pos
    out = []
    for i in range(240):
        a = s.base + pool + i * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value:
            continue
        if (ctypes.c_uint32.from_address(a + 0x130).value & 0x0010) == 0:
            continue
        x = ctypes.c_float.from_address(a + 0xA0).value
        y = ctypes.c_float.from_address(a + 0xA4).value
        z = ctypes.c_float.from_address(a + 0xA8).value
        if y_min <= y <= y_max:
            d = math.hypot(x - mx, z - mz)
            if d <= max_d:
                out.append((d, x, y, z))
    out.sort()
    return out


def beam_box_and_coins(jp_gen, g, s, sn_start, bx, by, bz, target_gain, min_y, max_y, steps=26, clen=8, width=32):
    jc.restore_mutable(jp_gen, g, sn_start)
    s.refresh_base()
    c0 = s.coins
    goal_c = c0 + target_gain
    beam = [(9999.0, sn_start, [], c0, tuple(round(v, 1) for v in s.pos))]
    done = None
    best_any = None

    for step in range(steps):
        nxt = {}
        for _, sn_b, ps_b, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b)
            s.refresh_base()
            broke = (box_oact(s, bx, by, bz) >= 3)
            angs = []
            if broke:
                cs = nearby_coins(s, min_y - 100, max_y + 300, 1200.0)
                for _, cx, cy, cz in cs[:2]:
                    angs.append(math.atan2(cx - s.pos[0], cz - s.pos[2]))
            else:
                angs.append(math.atan2(bx - s.pos[0], bz - s.pos[2]))
            for deg in range(0, 360, 72):
                angs.append(math.radians(deg))
            for rad in angs:
                for btn0 in (0, 0x8000, 0xA000, 0x4000):
                    jc.restore_mutable(jp_gen, g, sn_b)
                    s.refresh_base()
                    chunk = []
                    ok = True
                    for j in range(clen):
                        ax = s.pos[0] + 1000 * math.sin(rad)
                        az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000:
                            b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        else:
                            b = btn0 if j < 3 else 0
                        p = steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.pos[1] < min_y or s.level != 14:
                            ok = False; break
                        if s.coins >= goal_c and s.pos[1] >= min_y:
                            done = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                            break
                    if done: break
                    if not ok: continue
                    br2 = (box_oact(s, bx, by, bz) >= 3)
                    if br2:
                        cs2 = nearby_coins(s, min_y - 100, max_y + 300, 1400.0)
                        md = cs2[0][0] if cs2 else 0.0
                        sc = -(s.coins - c0) * 1000.0 - 400.0 + md
                    else:
                        sc = -(s.coins - c0) * 1000.0 + math.hypot(s.pos[0] - bx, s.pos[2] - bz)
                    if best_any is None or s.coins > best_any[0]:
                        best_any = (s.coins, ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                    key = (s.coins, int(br2), int(s.pos[0] // 200), int(s.pos[1] // 200), int(s.pos[2] // 200))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                if done: break
            if done: break
        if done: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:width]
        if not beam: break
    if done:
        return done
    if best_any and best_any[0] > c0:
        return best_any
    return None


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    snap = pickle.load(open(os.path.join(OUT_DIR, "_snap_fast1.pkl"), "rb"))
    hdr_jp, p29 = jc.load_m64(os.path.join(OUT_DIR, "_v101_31c_post_box3600.m64"))
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    jc.restore_mutable(jp_gen, g, snap)
    s.refresh_base()
    for p in p29[146284:]:
        g.step_game(p)
    sn3 = jc.dump_mutable(jp_gen, g)

    # 1) Land on y=-19 south deck near Box 300 South (520, 300, 1500)
    best4a = None
    for wf in range(4, 34, 4):
        for tx, tz in [(520.0, 1500.0), (400.0, 1550.0), (650.0, 1450.0)]:
            jc.restore_mutable(jp_gen, g, sn3); s.refresh_base()
            dp = []
            for k in range(210):
                b = 0
                if k == wf: b = 0x2000
                elif k in (wf + 1, wf + 2): b = 0xA000
                d = math.hypot(s.pos[0] - tx, s.pos[2] - tz)
                if (s.action & 0x800) != 0 and -50 <= s.pos[1] <= 800 and d < 250:
                    b = 0x2000
                p = steer(s, tx, tz, b, 127 if d > 60 else 50)
                g.step_game(p); dp.append(p)
                if s.pos[1] < -200: break
                if (s.action & 0x800) == 0 and -60 <= s.pos[1] <= 400 and math.hypot(s.pos[0] - 520.0, s.pos[2] - 1500.0) < 600:
                    cand = (math.hypot(s.pos[0] - 520.0, s.pos[2] - 1500.0), len(dp), dp)
                    if best4a is None or cand[0] < best4a[0]:
                        best4a = cand
                    break
    pads = list(p29) + best4a[2]
    jc.restore_mutable(jp_gen, g, snap); s.refresh_base()
    for p in pads[146284:]: g.step_game(p)
    sn = jc.dump_mutable(jp_gen, g)
    print(f"1) Landed y=-19: len={len(pads)} c={s.coins} pos={tuple(round(v,1) for v in s.pos)}", flush=True)

    # 2a) Beam-sweep BOX_300_SOUTH (+3c -> 32c)
    r_s = beam_box_and_coins(jp_gen, g, s, sn, 520.0, 300.0, 1500.0, 3, -150.0, 450.0, steps=22)
    if r_s:
        pads += r_s[1]; sn = r_s[2]
        print(f"2a) BOX_300_SOUTH: c={r_s[0]} (+{len(r_s[1])}f, len={len(pads)}) pos={r_s[3]}", flush=True)

    # 2b) Beam-sweep BOX_300_EAST (+3c -> 35c)
    r_e = beam_box_and_coins(jp_gen, g, s, sn, 1240.0, 300.0, 840.0, 3, -150.0, 450.0, steps=26)
    if r_e:
        pads += r_e[1]; sn = r_e[2]
        print(f"2b) BOX_300_EAST:  c={r_e[0]} (+{len(r_e[1])}f, len={len(pads)}) pos={r_e[3]}", flush=True)

    # 3a) Beam-walk clockwise around y=-19 ring (via (300, -19, 1500) if x > 500) to BLUE_SWITCH (-1203,-19,-170) and POUND IT!
    jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
    # First get back to west/south side x <= 400 (from East (1182, 158, 841)) so we don't snag on center pillar!
    beam_w = [(9999.0, sn, [], s.coins, tuple(round(v, 1) for v in s.pos))]
    reached_s = None
    for step in range(25):
        nxt = {}
        for _, sn_b, ps_b, _, _ in beam_w:
            for ang_deg in range(0, 360, 45):
                rad = math.radians(ang_deg)
                for btn0 in (0, 0x8000, 0xA000):
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []
                    ok = True
                    for j in range(10):
                        ax = s.pos[0] + 1000 * math.sin(rad)
                        az = s.pos[2] + 1000 * math.cos(rad)
                        if btn0 == 0xA000:
                            b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                        else:
                            b = btn0 if j < 2 else 0
                        p = steer(s, ax, az, b, 127)
                        g.step_game(p); chunk.append(p)
                        if s.pos[1] < -350 or s.level != 14:
                            ok = False; break
                        if (s.action & 0x800) == 0 and s.pos[0] < 450 and s.pos[2] > 1100:
                            reached_s = (ps_b + chunk, jc.dump_mutable(jp_gen, g), s.coins, tuple(round(v, 1) for v in s.pos))
                            break
                    if reached_s: break
                    if not ok: continue
                    sc = math.hypot(s.pos[0] - 250.0, s.pos[2] - 1500.0) - s.coins * 15.0
                    key = (int(s.pos[0] // 200), int(s.pos[1] // 150), int(s.pos[2] // 200))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                if reached_s: break
            if reached_s: break
        if reached_s: break
        beam_w = sorted(nxt.values(), key=lambda x: x[0])[:32]
    if reached_s:
        pads += reached_s[0]; sn = reached_s[1]
        print(f"3a0) Back to south deck: c={reached_s[2]} (+{len(reached_s[0])}f, len={len(pads)}) pos={reached_s[3]}", flush=True)
        jc.save_m64(os.path.join(OUT_DIR, "_v101_34c_south.m64"), hdr_jp, pads)

    # Try idle delays 0, 30, 60, 90, 120 on south deck so the TTC clock hand aligns with Blue Coins!
    done_bs = None
    best_pads_bs = None
    best_sn_bs = None
    for wait_phase in (0, 35, 70, 105, 140, 175):
        jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
        w_pads = [GamePad(0, 0, 0)] * wait_phase
        for wp in w_pads: g.step_game(wp)
        sn_w = jc.dump_mutable(jp_gen, g)
        beam = [(9999.0, sn_w, [], s.coins, tuple(round(v, 1) for v in s.pos))]
        pressed = None
        for step in range(55):
            nxt = {}
            for _, sn_b, ps_b, _, _ in beam:
                jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                ang_bs = math.atan2(-1203.0 - s.pos[0], -170.0 - s.pos[2])
                d_bs0 = math.hypot(s.pos[0] + 1203.0, s.pos[2] + 170.0)
                if d_bs0 < 450:
                    angs = [ang_bs, ang_bs + 0.4, ang_bs - 0.4, ang_bs + math.pi]
                    btns = [(0, 127), (0, 60), (0x8000, 127), (0x2000, 0)]
                    clen = 6
                else:
                    angs = [math.radians(a) for a in range(0, 360, 45)]
                    btns = [(0, 127), (0x8000, 127), (0xA000, 127), (0x4000, 127)]
                    clen = 10
                for rad in angs:
                    for btn0, mag in btns:
                        jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                        if btn0 == 0x2000 and (s.action & 0x800) == 0: continue
                        chunk = []
                        ok = True
                        for j in range(clen):
                            ax = s.pos[0] + 1000 * math.sin(rad)
                            az = s.pos[2] + 1000 * math.cos(rad)
                            if btn0 == 0xA000:
                                b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                            else:
                                b = btn0 if j < 2 else 0
                            p = steer(s, ax, az, b, mag) if mag > 0 else GamePad(b, 0, 0)
                            g.step_game(p); chunk.append(p)
                            if s.pos[1] < -350 or s.level != 14:
                                ok = False; break
                            if bs_oact(s) >= 1 and math.hypot(s.pos[0] + 1203.0, s.pos[2] + 170.0) < 75.0:
                                pressed = (len(ps_b) + len(chunk), s.coins, tuple(round(v, 1) for v in s.pos), ps_b + chunk, jc.dump_mutable(jp_gen, g))
                                break
                        if pressed: break
                        if not ok: continue
                        d_bs = math.hypot(s.pos[0] + 1203.0, s.pos[2] + 170.0)
                        sc = d_bs - s.coins * 15.0 + (abs(s.pos[1] - 40.0) * 0.25 if d_bs < 500 else 0.0)
                        gxy = 120 if d_bs < 450 else 200
                        key = (int(s.pos[0] // gxy), int(s.pos[1] // 150), int(s.pos[2] // gxy), int(s.action == 0x8008A9))
                        if key not in nxt or sc < nxt[key][0]:
                            nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                    if pressed: break
                if pressed: break
            if pressed: break
            beam = sorted(nxt.values(), key=lambda x: x[0])[:40]
        if pressed is None:
            continue
        print(f"3a) [wait={wait_phase}] POUNDED BLUE SWITCH: c={pressed[1]} (+{pressed[0]}f) pos={pressed[2]}", flush=True)
        # 3b) Sweep all 7 Blue Coins (+35c)!
        c_pre_bs = pressed[1]
        goal_bs = c_pre_bs + 35
        beam = [(0.0, pressed[4], [], c_pre_bs, pressed[2])]
        for step in range(34):
            nxt = {}
            for _, sn_b, ps_b, _, _ in beam:
                jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                bcs = active_blue_coins(s)
                bcs.sort(key=lambda c: math.hypot(c[0] - s.pos[0], c[1] - s.pos[2]))
                angs = [math.atan2(bx - s.pos[0], bz - s.pos[2]) for bx, bz in bcs[:2]]
                if s.pos[2] > -1200:
                    angs.append(math.atan2(-850.0 - s.pos[0], -1200.0 - s.pos[2]))
                    angs.append(math.atan2(-450.0 - s.pos[0], -1400.0 - s.pos[2]))
                for deg in range(0, 360, 90):
                    angs.append(math.radians(deg))
                for rad in angs:
                    for btn0 in (0, 0x8000, 0xA000, 0x4000):
                        jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                        chunk = []
                        ok = True
                        for j in range(8):
                            ax = s.pos[0] + 1000 * math.sin(rad)
                            az = s.pos[2] + 1000 * math.cos(rad)
                            if btn0 == 0xA000:
                                b = 0x2000 if j == 0 else (0xA000 if j in (1, 2) else 0)
                            else:
                                b = btn0 if j < 2 else 0
                            p = steer(s, ax, az, b, 127)
                            g.step_game(p); chunk.append(p)
                            if s.pos[1] < -200 or s.level != 14:
                                ok = False; break
                            if s.coins >= goal_bs:
                                done_bs = (s.coins, w_pads + pressed[3] + ps_b + chunk, jc.dump_mutable(jp_gen, g), tuple(round(v, 1) for v in s.pos))
                                break
                        if done_bs: break
                        if not ok: continue
                        rem = active_blue_coins(s)
                        md = min((math.hypot(c[0] - s.pos[0], c[1] - s.pos[2]) for c in rem), default=0.0)
                        sc = -s.coins * 600.0 + md
                        key = (s.coins, int(s.pos[0] // 180), int(s.pos[2] // 180))
                        if key not in nxt or sc < nxt[key][0]:
                            nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, s.coins, tuple(round(v, 1) for v in s.pos))
                    if done_bs: break
                if done_bs: break
            if done_bs: break
            beam = sorted(nxt.values(), key=lambda x: x[0])[:36]
        if done_bs is not None:
            break
        print(f"    [wait={wait_phase}] 3b best={beam[0][3] if beam else None} pos={beam[0][4] if beam else None}", flush=True)
    assert done_bs is not None, "Failed Blue Coins across all phases!"
    pads += done_bs[1]; sn = done_bs[2]
    print(f"3b) 7 BLUE COINS DONE!! c={done_bs[0]} (+{len(done_bs[1])}f, len={len(pads)}) pos={done_bs[3]}", flush=True)
    jc.save_m64(os.path.join(OUT_DIR, "_v101_70c_post_bluesw.m64"), hdr_jp, pads)

    # 4a) Drop to BOX_-2200 (840,-2200,860) (+3c -> 73c)
    r_22 = beam_box_and_coins(jp_gen, g, s, sn, 840.0, -2200.0, 860.0, 3, -2700.0, 100.0, steps=34)
    if r_22:
        pads += r_22[1]; sn = r_22[2]
        print(f"4a) BOX_-2200: c={r_22[0]} (+{len(r_22[1])}f, len={len(pads)}) pos={r_22[3]}", flush=True)

    # 4b) Drop to BOX_-3720 (-1140,-3720,-1620) (+3c -> 76c)
    r_37 = beam_box_and_coins(jp_gen, g, s, sn, -1140.0, -3720.0, -1620.0, 3, -4300.0, -1500.0, steps=34)
    if r_37:
        pads += r_37[1]; sn = r_37[2]
        print(f"4b) BOX_-3720: c={r_37[0]} (+{len(r_37[1])}f, len={len(pads)}) pos={r_37[3]}", flush=True)

    out = os.path.join(OUT_DIR, "_v101_75c_bottom_ready.m64")
    jc.save_m64(out, hdr_jp, pads)
    jc.restore_mutable(jp_gen, g, snap); s.refresh_base()
    for p in pads[146284:]: g.step_game(p)
    print(f"\n>>> SAVED {out}: len={len(pads)} coins={s.coins} pos={tuple(round(v,1) for v in s.pos)} (dt={time.time()-t0:.1f}s) <<<", flush=True)


if __name__ == "__main__":
    main()
