#!/usr/bin/env python3
"""V023 BBH:S1 Clean Bank via West Hit #2 -> sk@49 (32f open-hall flight!) -> Unfreeze @ k=200 right on East Wall-Kick runway
-> SJ/JK -> Double Jump -> East Wall-Kick (x=1588, y~465, z~515) -> 2F -> Star 27 -> L26A1!
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
def yaw_diff(a, b): return (a - b + 32768) % 65536 - 32768
def cam_yaw(g):
    ptr = struct.unpack('<I', g.read_memory(C.JP['gCamera'], 4))[0]
    return struct.unpack('<h', g.read_memory(ptr + 0x02, 2))[0] if ptr else 0
def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel)))))

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, ck2 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_west_h2_ckpt.m64')
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in ck2: gj.step_game(p)
ch_h2 = C.dump_mutable(jp_gen, gj)
rel2 = len(ck2) - len(pads22)

# Proven East Wall-Kick runway from v023_bank_fast2.py:
# Launch point along line ending at UX=1277.6, UZ=687.7 with UYAW=21014!
UX, UZ, UYAW = 1277.6, 687.7, 21014
RX = math.sin(UYAW * math.pi / 32768.0)
RZ = math.cos(UYAW * math.pi / 32768.0)

best = None
for air_y in (11500, 12500, 13500):
    for brake_y in (-16384, -10000, -4000, 4000, 10000):
        # First advance to k=200 (unfreeze!) once per (air_y, brake_y)
        C.restore_mutable(jp_gen, gj, ch_h2)
        pre_seq = []; saw_fr = False; prev_a = False; unfr_k = None
        for k in range(215):
            cy = cam_yaw(gj); act = sj.action
            if sj.time_stop & 0x48:
                saw_fr = True; p = GamePad(0, 0, 0)
            elif saw_fr:
                unfr_k = k; break
            else:
                if k < 27: sx, sy = stick_for_yaw(air_y, cy, 127); b = 0
                elif act == 0x880456: sx, sy = stick_for_yaw(21014, cy, 127); b = 0x8000
                elif k < 49: sx, sy = stick_for_yaw(21014, cy, 127); b = 0
                elif k == 49: sx, sy = stick_for_yaw(21014, cy, 127); b = 0x2000
                elif k == 50: sx, sy = stick_for_yaw(21014, cy, 127); b = 0x4000
                elif act == 0x80045a: sx, sy = stick_for_yaw(brake_y, cy, 127); b = 0x8000 if not prev_a else 0
                else: sx, sy = stick_for_yaw(brake_y, cy, 127); b = 0
                p = GamePad(b, sx, sy)
            prev_a = bool(p.button & 0x8000)
            gj.step_game(p); pre_seq.append(p)
        if unfr_k is None: continue
        ch_unfr = C.dump_mutable(jp_gen, gj)
        # Sweep proven SJ/JK -> DJ (HOLD A for max y=500!) -> East Upper Wall (x=1588, y>=410) -> WK -> 2F -> Star 27!
        for mode, t_list in [('jk', (260, 320, 380, 440)), ('j1', (420, 480, 540, 600))]:
            for t_wp in t_list:
                wp_x = UX - t_wp * RX; wp_z = UZ - t_wp * RZ
                for dj_yaw in (19800, 20500, 21014, 21600):
                    C.restore_mutable(jp_gen, gj, ch_unfr)
                    seq = []; st = 0; prev_a = False; jk_c = 0; star_k = None; exit_k = None
                    for k in range(250):
                        cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                        if sj.stars >= 27:
                            if star_k is None: star_k = k
                            p = GamePad(0x8000 if not prev_a else 0, 0, 0)
                        elif st == 0:
                            if math.hypot(wp_x - px, wp_z - pz) < 75 and act == 0x04000440:
                                st = 1
                            ty = int(math.atan2(wp_x - px, wp_z - pz) * 32768 / math.pi)
                            sx, sy = stick_for_yaw(ty, cy, 127)
                            b = 0x8000 if (act == 0x80045a and not prev_a) else 0
                            p = GamePad(b, sx, sy)
                        elif st == 1:
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                            if abs(yaw_diff(sj.yaw, dj_yaw)) < 2500 and act == 0x04000440 and not prev_a:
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
                                p = GamePad(0x8000 if (mode == 'j1' and act == 0x03000880) else 0, sx, sy)
                        elif st == 3:
                            if act == 0x000008a7:
                                sx, sy = stick_for_yaw(-21014, cy, 127)
                                p = GamePad(0x8000, sx, sy); st = 4
                            elif act == 0x03000881:
                                sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                                b = 0 if (px > 1565 and py > 410) else 0x8000
                                p = GamePad(b, sx, sy)
                            else:
                                break
                        elif st == 4:
                            if act == 0x03000886:
                                sx, sy = stick_for_yaw(-21014, cy, 127)
                                b = 0xc000 if (py >= 845 and px < 1400) else 0x8000
                                p = GamePad(b, sx, sy)
                            elif py >= 800 and px < 1400:
                                dx = 980.0 - px; dz = 250.0 - pz
                                dist = math.hypot(dx, dz)
                                ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                                sx, sy = stick_for_yaw(ty, cy, 127)
                                if act in (0x00880456, 0x00000478, 0x0188088a):
                                    p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                                elif act == 0x0100088c and dist < 95:
                                    p = GamePad(0xa000, sx, sy)
                                elif act in (0x04000470, 0x04000471, 0x03000880, 0x03000881):
                                    p = GamePad(0x8000 if not prev_a else 0, sx, sy)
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
                        if sj.stars >= 27 and sj.level == 26 and sj.area == 1 and sj.action == 0x1926:
                            exit_k = len(seq); break
                    if exit_k is not None:
                        dur = rel2 + len(pre_seq) + exit_k
                        if best is None or dur < best[0]:
                            best = (dur, rel2 + len(pre_seq) + star_k, (air_y, brake_y, mode, t_wp, dj_yaw), list(pre_seq) + list(seq))
                            print(f"*** V023 NEW RECORD!! dur={dur}f (-{1997-dur}f vs v023_opt, DELTA={dur-1842:+d}f!!) star={best[1]} cfg={best[2]} ***", flush=True)

if best is not None:
    dur, star_rel, cfg, tail = best
    full = list(ck2) + tail
    out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_v2.m64'
    C.save_m64(out_p, hdr22, full)
    print(f"\nSAVED {out_p}: len={len(full)} dur={len(full)-len(pads22)}f (-{1997-(len(full)-len(pads22))}f vs v023_opt!) star={star_rel}", flush=True)
else:
    print("No hit yet", flush=True)
