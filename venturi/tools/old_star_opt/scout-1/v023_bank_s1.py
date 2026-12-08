#!/usr/bin/env python3
"""V023 BBH:S1 Fast Bank from v023_hit3_north.m64 -> Long-Jump North -> East Wall-Kick -> 2F -> Star S1 -> L26A1!
Jointly minimizes TOTAL dur (not just 2F arrival) and saves runs/old_star_opt/scout-1/v023_opt.m64!
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
CKPT3 = f'{BASE}/runs/old_star_opt/scout-1/v023_hit3_north.m64'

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
_, ck3_pads = C.load_m64(CKPT3)
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in ck3_pads: gj.step_game(p)
rel3 = len(ck3_pads) - len(pads22)

# Step through Star Spawn cutscene until Mario moves again!
pre_pads = []
prev_pos = sj.pos; frozen = False
for k in range(160):
    p = GamePad(0, 0, 0)
    gj.step_game(p); pre_pads.append(p)
    if k > 2 and sj.pos == prev_pos: frozen = True
    elif frozen and sj.pos != prev_pos: break
    prev_pos = sj.pos

ch_post = C.dump_mutable(jp_gen, gj)
rel_post = rel3 + len(pre_pads)

UX, UZ, UYAW = 1277.6, 687.7, 21014
RX = math.sin(UYAW * math.pi / 32768.0)
RZ = math.cos(UYAW * math.pi / 32768.0)

# Collect ALL 2F arrivals and pick the one with the FASTEST TOTAL L26A1 EXIT!
cands_2f = []
for lj_k in (99, 26, 30, 34, 38, 42):
    for t_wp in (660, 700, 740):
        wp_x = UX - t_wp * RX; wp_z = UZ - t_wp * RZ
        for trig_x in (720, 745, 760):
            for dj_yaw in (20300, 20500, 20800, 21014):
                C.restore_mutable(jp_gen, gj, ch_post)
                seq = []; st = 0; prev_a = False; wk_k = None
                for k in range(135):
                    cy = cam_yaw(gj, C.JP); act = sj.action; px, py, pz = sj.pos
                    if st == 0:
                        if math.hypot(wp_x - px, wp_z - pz) < 75 and act == 0x04000440:
                            st = 1
                        ty = int(math.atan2(wp_x - px, wp_z - pz) * 32768 / math.pi)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        if k == lj_k and act == 0x04000440 and sj.fvel > 10:
                            p = GamePad(0x2000, sx, sy)
                        elif k == lj_k + 1 and act == 0x04808459:
                            p = GamePad(0xa000, sx, sy)
                        else:
                            p = GamePad(0, sx, sy)
                    elif st == 1:
                        dx = UX - px; dz = UZ - pz
                        ty = int(math.atan2(dx, dz) * 32768 / math.pi) if math.hypot(dx, dz) > 40 else dj_yaw
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        if px >= trig_x and act == 0x04000440 and not prev_a:
                            p = GamePad(0x8000, sx, sy); st = 2
                        else:
                            p = GamePad(0, sx, sy)
                    elif st == 2:
                        sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                        if act in (0x04000470, 0x04000471):
                            p = GamePad(0x8000, sx, sy); st = 3
                        else:
                            p = GamePad(0, sx, sy)
                    elif st == 3:
                        if act == 0x000008a7:
                            sx, sy = stick_for_yaw(-21014, cy, 127)
                            p = GamePad(0x8000, sx, sy); st = 4; wk_k = k
                        elif act == 0x03000881:
                            sx, sy = stick_for_yaw(dj_yaw, cy, 127)
                            b = 0 if (px > 1480 or (py > 450 and px > 1350)) else 0x8000
                            p = GamePad(b, sx, sy)
                        else:
                            break
                    else:
                        if act == 0x03000886:
                            sx, sy = stick_for_yaw(-21014, cy, 127)
                            b = 0xc000 if (py >= 845 and px < 1400) else 0x8000
                            p = GamePad(b, sx, sy)
                        elif py >= 800 and px < 1400:
                            cands_2f.append((k, list(seq), C.dump_mutable(jp_gen, gj), sj.pos, (lj_k, t_wp, trig_x, dj_yaw, wk_k)))
                            break
                        else:
                            dx = 980.0 - px; dz = 250.0 - pz
                            ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                            sx, sy = stick_for_yaw(ty, cy, 127)
                            p = GamePad(0, sx, sy)
                            if py < 400: break
                    prev_a = bool(p.button & 0x8000)
                    gj.step_game(p); seq.append(p)

cands_2f.sort(key=lambda x: x[0])
print(f"Found {len(cands_2f)} 2F arrivals; fastest k={cands_2f[0][0]} (rel={rel_post+cands_2f[0][0]}) cfg={cands_2f[0][4]}", flush=True)

# Try top 20 fastest 2F arrivals to find the absolute fastest TOTAL L26A1 exit!
best_full = None
for on2f_k, pads_2f, ch_2f, p2f, cfg2f in cands_2f[:20]:
    rel_2f = rel_post + len(pads_2f)
    for jump_dist in (100, 150, 220):
        for gp_dist in (0, 80, 110):
            C.restore_mutable(jp_gen, gj, ch_2f)
            seq = []; prev_a = False; star_k = None; exit_k = None
            for k in range(180):
                cy = cam_yaw(gj, C.JP); act = sj.action; px, py, pz = sj.pos
                if sj.stars >= 27:
                    if star_k is None: star_k = k
                    p = GamePad(0, 0, 0)
                else:
                    dx = 980.0 - px; dz = 250.0 - pz
                    dist = math.hypot(dx, dz)
                    ty = int(math.atan2(dx, dz) * 32768 / math.pi)
                    sx, sy = stick_for_yaw(ty, cy, 127)
                    if act in (0x00880456, 0x00000478, 0x0188088a):
                        p = GamePad(0x8000 if not prev_a else 0, sx, sy)
                    elif act == 0x0100088c and gp_dist > 0 and dist < gp_dist:
                        p = GamePad(0xa000, sx, sy)
                    elif act in (0x04000470, 0x04000471):
                        p = GamePad(0x8000, sx, sy)
                    elif act in (0x03000880, 0x03000881):
                        p = GamePad(0x8000, sx, sy)
                    elif dist < jump_dist and not prev_a:
                        p = GamePad(0x8000, sx, sy)
                    else:
                        p = GamePad(0, sx, sy)
                prev_a = bool(p.button & 0x8000)
                gj.step_game(p); seq.append(p)
                if sj.level == 26:
                    exit_k = len(seq); break
            if exit_k is not None:
                dur = rel_2f + exit_k
                if best_full is None or dur < best_full[0]:
                    best_full = (dur, pads_2f + seq, on2f_k, star_k, cfg2f, (jump_dist, gp_dist))

assert best_full is not None
dur, tail, on2f_k, star_k, cfg2f, cfg_s = best_full
full = list(ck3_pads) + pre_pads + tail
out = f'{BASE}/runs/old_star_opt/scout-1/v023_opt.m64'
C.save_m64(out, hdr22, full)
print(f"*** BEST V023 {out}!! len={len(full)} dur={dur}f (US 1,842f -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) on2f={on2f_k} star={star_k} cfg={cfg2f} s={cfg_s} ***", flush=True)
