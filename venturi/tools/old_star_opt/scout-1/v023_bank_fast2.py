#!/usr/bin/env python3
"""V023 BBH:S1 Direct Short-Path East Wall-Kick from v023_hit3_ne_dead.m64 (rel=1653, Mario=[1380,88,1133]):
ZERO detour to x=754! Run directly NW to (960..1120, 760..840) -> Jump-Kick/Single-Jump -> Double-Jump -> East Wall (1588,465+,515) -> 2F -> Star S1!
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
CKPT = f'{BASE}/runs/old_star_opt/scout-1/v023_hit3_ne_dead.m64'

def yaw_diff(a, b):
    return (a - b + 32768) % 65536 - 32768

def cam_yaw(g, sym):
    ptr = struct.unpack('<I', g.read_memory(sym['gCamera'], 4))[0]
    return struct.unpack('<h', g.read_memory(ptr + 0x02, 2))[0] if ptr else 0

def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel)))))

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, ck_pads = C.load_m64(CKPT)
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in ck_pads: gj.step_game(p)
ch3 = C.dump_mutable(jp_gen, gj)
rel3 = len(ck_pads) - len(pads22)

UX, UZ, UYAW = 1277.6, 687.7, 21014
RX = math.sin(UYAW * math.pi / 32768.0)
RZ = math.cos(UYAW * math.pi / 32768.0)

best = None
# Scan direct jump-kick (t_jk ~ 250..360u -> (950..1050, 800..840)) and direct single-jump (t_j1 ~ 420..520u)!
for mode, t_list in [('jk', (240, 280, 320, 360)), ('j1', (420, 460, 500))]:
    for t_wp in t_list:
        wp_x = UX - t_wp * RX; wp_z = UZ - t_wp * RZ
        for dj_yaw in (19800, 20500, 21014, 21500):
            for b_cancel in (12, 13):
                C.restore_mutable(jp_gen, gj, ch3)
                seq = []; st = 0; prev_a = False; jk_c = 0; star_k = None; exit_k = None; on2f_k = None
                for k in range(340):
                    cy = cam_yaw(gj, C.JP); act = sj.action; px, py, pz = sj.pos
                    if sj.stars >= 27:
                        if star_k is None: star_k = k
                        p = GamePad(0, 0, 0)
                    elif k == b_cancel:
                        p = GamePad(0x4000, 0, 0)
                    elif st == 0:
                        if math.hypot(wp_x - px, wp_z - pz) < 60 and act == 0x04000440:
                            st = 1
                        ty = int(math.atan2(wp_x - px, wp_z - pz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        p = GamePad(0, sx, sy)
                    elif st == 1:
                        sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                        if abs(yaw_diff(sj.yaw, dj_yaw)) < 2000 and act == 0x04000440 and not prev_a:
                            p = GamePad(0x8000, sx, sy); st = 2; jk_c = 1
                        else:
                            p = GamePad(0, sx, sy)
                    elif st == 2:
                        sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                        if act in (0x04000470, 0x04000471):
                            p = GamePad(0x8000, sx, sy); st = 3
                        elif mode == 'jk' and jk_c == 1 and act == 0x03000880:
                            jk_c = 2; p = GamePad(0x4000, sx, sy)
                        else:
                            p = GamePad(0, sx, sy)
                    elif st == 3:
                        if act == 0x000008a7:
                            sx, sy = stick_for_yaw(-21014, cy, 127)
                            p = GamePad(0x8000, sx, sy); st = 4
                        elif act == 0x03000881:
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                            b = 0 if (px > 1480 or (py > 450 and px > 1350)) else 0x8000
                            p = GamePad(b, sx, sy)
                        else:
                            break
                    elif st == 4:
                        if act == 0x03000886:
                            sx, sy = stick_for_yaw(-21014, cy, 127)
                            b = 0xc000 if (py >= 845 and px < 1400) else 0x8000
                            p = GamePad(b, sx, sy)
                        elif py >= 800 and px < 1400:
                            if on2f_k is None: on2f_k = k
                            dx = 980.0 - px; dz = 250.0 - pz
                            dist = math.hypot(dx, dz)
                            ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                            sx, sy = stick_for_yaw(ty, cy, 127)
                            if act in (0x00880456, 0x00000478, 0x0188088a):
                                p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                            elif act == 0x0100088c and dist < 95:
                                p = GamePad(0xa000, sx, sy)
                            elif act in (0x04000470, 0x04000471):
                                p = GamePad(0x8000, sx, sy)
                            elif act in (0x03000880, 0x03000881):
                                p = GamePad(0x8000, sx, sy)
                            elif dist < 120 and not prev_a:
                                p = GamePad(0x8000, sx, sy)
                            else:
                                p = GamePad(0, sx, sy)
                        else:
                            if py < 400: break
                            sx, sy = stick_for_yaw(-21014, cy, 127)
                            p = GamePad(0, sx, sy)
                    prev_a = bool(p.button & 0x8000)
                    gj.step_game(p); seq.append(p)
                    if sj.level == 26:
                        exit_k = len(seq); break
                if exit_k is not None:
                    dur = rel3 + exit_k
                    if best is None or dur < best[0]:
                        best = (dur, seq, on2f_k, star_k, (mode, t_wp, dj_yaw, b_cancel))

if best is not None:
    dur, seq, on2f_k, star_k, cfg = best
    full = list(ck_pads) + seq
    out = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_fast2.m64'
    C.save_m64(out, hdr22, full)
    print(f"*** BANKED FASTER V023 {out}!! len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) on2f={on2f_k} star={star_k} cfg={cfg} ***", flush=True)
else:
    print("No direct solve yet", flush=True)
