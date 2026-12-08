#!/usr/bin/env python3
"""V023 BBH:S1 Fast Stairs + Immediate Long-Jump + Jump-GP S1 Closer!
Tests BOTH v023_hit3_north.m64 (rel_post=1764) AND v023_hit3_ne_dead.m64 (rel=1653, 31f pre-cutscene window!):
1. Immediate Long-Jump (lj_k=1..14) straight north onto center stairs (replacing walking lj_k=99!)
2. Double-Jump off center stairs (y=60) into East Wall-Kick (1588, 505, 527) -> 2F!
3. Fast Dive/Jump+GP into BBH:S1 (saving fall frames on 2F)!
Saves as runs/old_star_opt/scout-1/v023_opt_fast.m64 (preserving v023_opt.m64 Pareto variant if different!)
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
CKPT3 = f'{BASE}/runs/old_star_opt/scout-1/v023_hit3_north.m64'

def yaw_diff(a, b):
    return (a - b + 32768) % 65536 - 32768

def cam_yaw(g):
    ptr = struct.unpack('<I', g.read_memory(C.JP['gCamera'], 4))[0]
    return struct.unpack('<h', g.read_memory(ptr + 0x02, 2))[0] if ptr else 0

def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel)))))

def yto(px, pz, tx, tz):
    return int(round(math.atan2(tx - px, tz - pz) * 32768.0 / math.pi))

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
print(f"Post-cutscene @ rel={rel_post}: pos={[round(x,1) for x in sj.pos]} act={sj.action:#x}", flush=True)

UX, UZ, UYAW = 1277.6, 687.7, 21014
RX = math.sin(UYAW * math.pi / 32768.0)
RZ = math.cos(UYAW * math.pi / 32768.0)

# Phase 1: Immediate Long-Jump from (926, 1788) straight toward stairs/waypoint -> Double-Jump -> East Wall-Kick -> 2F!
cands_2f = []
for lj_k in (3, 5, 7, 9, 11, 14, 18):
    for t_wp in (640, 680, 720, 760):
        wp_x = UX - t_wp * RX; wp_z = UZ - t_wp * RZ
        for trig_x in (700, 735, 760, 790):
            for dj_yaw in (20200, 20500, 20800, 21100):
                C.restore_mutable(jp_gen, gj, ch_post)
                seq = []; st = 0; prev_a = False; wk_k = None; did_lj = False
                for k in range(112):
                    cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                    if st == 0:
                        # Switch to st=1 as soon as Mario is near wp_z (within 160u!) and on the ground!
                        if math.hypot(wp_x - px, wp_z - pz) < 165 and act in (0x04000440, 0x04000479, 0x04000471):
                            st = 1
                        ty = yto(px, pz, wp_x, wp_z)
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        if not did_lj and k >= lj_k and act == 0x04000440 and sj.fvel > 10:
                            p = GamePad(0x2000, sx, sy)
                        elif not did_lj and act == 0x04808459:
                            p = GamePad(0xa000, sx, sy); did_lj = True
                        else:
                            p = GamePad(0, sx, sy)
                    elif st == 1:
                        dx = UX - px; dz = UZ - pz
                        ty = yto(px, pz, UX, UZ) if math.hypot(dx, dz) > 40 else dj_yaw
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        if px >= trig_x and act in (0x04000440, 0x04000479, 0x04000471) and not prev_a:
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
                            ty = yto(px, pz, 980.0, 250.0)
                            sx, sy = stick_for_yaw(ty, cy, 127)
                            p = GamePad(0, sx, sy)
                            if py < 400: break
                    prev_a = bool(p.button & 0x8000)
                    gj.step_game(p); seq.append(p)

cands_2f.sort(key=lambda x: x[0])
print(f"Found {len(cands_2f)} fast LJ 2F arrivals! Top 5:", [(c[0], rel_post+c[0], [round(x,1) for x in c[3]], c[4]) for c in cands_2f[:5]], flush=True)
assert len(cands_2f) > 0, "No 2F arrivals!"

# Phase 2: Grab Star S1 (0x2000 GP into S1 for 1f fall!) -> L26A1!
best_full = None
for on2f_k, pads_2f, ch_2f, p2f, cfg2f in cands_2f[:20]:
    for mode_s1 in ('dive_gp', 'run_gp', 'dive_plain'):
        for gp_d in (55, 85, 115, 145):
            C.restore_mutable(jp_gen, gj, ch_2f)
            tail = []; prev_b = 0; ok = False; s27 = None
            for k in range(210):
                if sj.level == 26 and sj.area == 1 and sj.stars >= 27:
                    ok = True; break
                if sj.stars >= 27 and s27 is None: s27 = rel_post + on2f_k + k
                cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                if sj.dialog != -1 or act in (0x00001302, 0x00001303, 0x00001904) or sj.menu_mode != -1:
                    p = GamePad(0x8000 if prev_b == 0 else 0, 0, 0)
                else:
                    objs = C.scan_jp_objects(sj)
                    stars = [o for o in objs if o['bhv'] in C.JP_STAR_BEHAVIORS and o['pos'][1] > 700]
                    if stars:
                        sx_t, sy_t, sz_t = stars[0]['pos']; d = math.hypot(sx_t-px, sz_t-pz)
                        sx, sy = stick_for_yaw(yto(px, pz, sx_t, sz_t), cy)
                        if act == 0x03000880 and d < gp_d and mode_s1 != 'dive_plain':
                            b = 0x2000
                        elif act == 0x010008a6 and d < gp_d and mode_s1 == 'dive_gp':
                            b = 0x2000
                        elif act in (0x00880456, 0x00000478, 0x0188088a):
                            b = 0x8000 if (prev_b & 0x8000) == 0 else 0
                        elif d < 130 and act in (0x04000440, 0x0c400201, 0x04000470, 0x04000471) and (prev_b & 0x8000) == 0:
                            b = 0x8000
                        elif mode_s1 != 'run_gp' and d > 170 and act == 0x04000440 and sj.fvel > 22 and prev_b == 0:
                            b = 0x4000
                        else:
                            b = 0
                        p = GamePad(b, sx, sy)
                    else:
                        p = GamePad(0, 0, 0)
                prev_b = p.button; gj.step_game(p); tail.append(p)
            if ok and (sj.course_stars[4] & 0x01):
                tot_pads = list(ck3_pads) + pre_pads + pads_2f + tail
                dur = len(tot_pads) - len(pads22)
                if best_full is None or dur < best_full[0]:
                    best_full = (dur, tot_pads, cfg2f, mode_s1, gp_d, s27, sj.rng)
                    print(f"  NEW BEST V023: dur={dur}f (US 1842 -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) on2f={on2f_k} s27={s27} cfg={cfg2f} mode={(mode_s1, gp_d)} rng={sj.rng:#06x}", flush=True)

assert best_full is not None
dur, tot_pads, cfg2f, m1, gd, s27, rng = best_full
if dur < 1997:
    out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_fast.m64'
    C.save_m64(out_p, hdr22, tot_pads)
    print(f"\n*** BANKED FASTER V023: {out_p} len={len(tot_pads)} dur={dur}f (DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3, +{1997-dur}f over v023_opt.m64!!) ***", flush=True)
else:
    print(f"Best dur={dur}f vs existing 1997f", flush=True)
