#!/usr/bin/env python3
"""Bank V023 West Hit #2 -> sk@49 (32f flight!) -> fast East Wall-Kick -> Star 27 -> L26A1 seed!"""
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
_, ckpt = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_hit1_ckpt.m64')
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in ckpt: gj.step_game(p)

# Stage 1 West Hit #2 -> BB80=(757.3, 60.3, 1134.4)
wx, wz, br, face, atk_k = 600, 1720, 37, -30000, 55
h2_pads = []
saw_a1 = False
for k in range(60):
    cy = cam_yaw(gj)
    if k < 13: p = GamePad(0,0,0)
    elif k == 13: p = GamePad(0x4000,0,0)
    elif k < br:
        ty = int(math.atan2(wx - sj.pos[0], wz - sj.pos[2]) * 32768 / math.pi)
        sx, sy = stick_for_yaw(ty, cy, 127)
        p = GamePad(0x2000 if k==16 else (0xa000 if k==17 else 0), sx, sy)
    elif k < atk_k - 2:
        sx, sy = stick_for_yaw(-32768, cy, 127); p = GamePad(0, sx, sy)
    else:
        sx, sy = stick_for_yaw(face, cy, 127)
        p = GamePad(0x8000 if k==atk_k-1 else (0x4000 if k==atk_k else 0), sx, sy)
    gj.step_game(p); h2_pads.append(p)
    bact = struct.unpack_from('<I', gj.read_memory(C.JP['gObjectPool'] + 80*0x260, 0x160), 0x14c)[0]
    if bact == 1: saw_a1 = True
    if saw_a1 and bact == 3: break

ch_h2 = C.dump_mutable(jp_gen, gj)
rel2 = len(ckpt) - len(pads22) + len(h2_pads)
C.save_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_west_h2_ckpt.m64', hdr22, list(ckpt) + h2_pads)
print(f"Saved v023_west_h2_ckpt.m64 @ rel={rel2} (len={len(ckpt)+len(h2_pads)})", flush=True)

# Stage 2+3: Use sk@49 (HIT3@51 -> 32f flight -> FREEZE@83) AND steer Mario right to (1000..1150, 0, 750..850) BEFORE/AFTER cutscene,
# then execute proven East Wall-Kick (from v023_bank_fast2.py!) -> 2F -> Star 27 -> L26A1!
UX, UZ, UYAW = 1277.6, 687.7, 21014
RX = math.sin(UYAW * math.pi / 32768.0)
RZ = math.cos(UYAW * math.pi / 32768.0)

best = None
for air_y in (11500, 12500, 13500):
    for post_sk_y in (-16384, -22000, -28000, 0): # brake/turn back toward launch spot (950, 820) during k=62..83 so we're right on launch pad when cutscene ends!
        for t_wp in (240, 280, 320, 360):
            wp_x = UX - t_wp * RX; wp_z = UZ - t_wp * RZ
            for dj_yaw in (20200, 21014, 21800):
                C.restore_mutable(jp_gen, gj, ch_h2)
                seq = []; st = 0; prev_a = False; jk_c = 0; star_k = None; exit_k = None; saw_freeze = False; unfreeze_k = None
                for k in range(420):
                    cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                    if sj.time_stop & 0x48:
                        saw_freeze = True
                        p = GamePad(0, 0, 0)
                    elif sj.stars >= 27:
                        if star_k is None: star_k = k
                        p = GamePad(0, 0, 0)
                    elif not saw_freeze:
                        if k < 27:
                            sx, sy = stick_for_yaw(air_y, cy, 127); b = 0
                        elif act == 0x880456:
                            sx, sy = stick_for_yaw(21014, cy, 127); b = 0x8000
                        elif k < 49:
                            sx, sy = stick_for_yaw(21014, cy, 127); b = 0
                        elif k == 49:
                            sx, sy = stick_for_yaw(21014, cy, 127); b = 0x2000
                        elif k == 50:
                            sx, sy = stick_for_yaw(21014, cy, 127); b = 0x4000
                        elif act == 0x80045a: # slide kick slide -> press A to rollout toward wp!
                            sx, sy = stick_for_yaw(post_sk_y, cy, 127); b = 0x8000 if not prev_a else 0
                        else:
                            sx, sy = stick_for_yaw(post_sk_y, cy, 127); b = 0
                        p = GamePad(b, sx, sy)
                    else:
                        if unfreeze_k is None: unfreeze_k = k
                        if st == 0:
                            if math.hypot(wp_x - px, wp_z - pz) < 65 and act == 0x04000440:
                                st = 1
                            ty = int(math.atan2(wp_x - px, wp_z - pz) * 32768 / math.pi)
                            sx, sy = stick_for_yaw(ty, cy, 127)
                            b = 0x8000 if (act == 0x80045a and not prev_a) else 0
                            p = GamePad(b, sx, sy)
                        elif st == 1:
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                            if abs(yaw_diff(sj.yaw, dj_yaw)) < 2200 and act == 0x04000440 and not prev_a:
                                p = GamePad(0x8000, sx, sy); st = 2; jk_c = 1
                            else:
                                p = GamePad(0, sx, sy)
                        elif st == 2:
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                            if act in (0x04000470, 0x04000471):
                                p = GamePad(0x8000, sx, sy); st = 3
                            elif jk_c == 1 and act == 0x03000880:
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
                    dur = rel2 + exit_k
                    if best is None or dur < best[0]:
                        best = (dur, rel2 + star_k, unfreeze_k, (air_y, post_sk_y, t_wp, dj_yaw), list(seq))
                        print(f"  BANKED! dur={dur}f (-{1997-dur}f vs v023_opt!) star={rel2+star_k} unfr={rel2+unfreeze_k} cfg={(air_y,post_sk_y,t_wp,dj_yaw)}", flush=True)

if best is not None:
    dur, star_rel, unfr, cfg, tail = best
    full = list(ckpt) + h2_pads + tail
    out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_v2.m64'
    C.save_m64(out_p, hdr22, full)
    print(f"\nSAVED {out_p}: len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={1997-dur}f vs v023_opt!) star={star_rel}", flush=True)
else:
    print("No seed hit yet", flush=True)
