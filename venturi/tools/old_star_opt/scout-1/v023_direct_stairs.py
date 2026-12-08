#!/usr/bin/env python3
"""V023 Fast Stairs v2: Immediate Long-Jump to (t_wp=420..620) -> quick ENE turn -> Jump 1 + DJ ENE -> East Wall-Kick -> 2F -> Star S1!
Also checks v023_hit3_ne_dead.m64 (rel=1653, 31f pre-cutscene window)!
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
CKPT3 = f'{BASE}/runs/old_star_opt/scout-1/v023_hit3_north.m64'

def yaw_diff(a, b): return (a - b + 32768) % 65536 - 32768
def cam_yaw(g):
    ptr = struct.unpack('<I', g.read_memory(C.JP['gCamera'], 4))[0]
    return struct.unpack('<h', g.read_memory(ptr + 0x02, 2))[0] if ptr else 0
def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel)))))
def yto(px, pz, tx, tz): return int(round(math.atan2(tx - px, tz - pz) * 32768.0 / math.pi))

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, ck3_pads = C.load_m64(CKPT3)
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in ck3_pads: gj.step_game(p)
rel3 = len(ck3_pads) - len(pads22)

pre_pads = []; prev_pos = sj.pos; frozen = False
for k in range(160):
    p = GamePad(0, 0, 0); gj.step_game(p); pre_pads.append(p)
    if k > 2 and sj.pos == prev_pos: frozen = True
    elif frozen and sj.pos != prev_pos: break
    prev_pos = sj.pos

ch_post = C.dump_mutable(jp_gen, gj)
rel_post = rel3 + len(pre_pads)

UX, UZ, UYAW = 1277.6, 687.7, 21014
RX = math.sin(UYAW * math.pi / 32768.0)
RZ = math.cos(UYAW * math.pi / 32768.0)

cands_2f = []
for lj_k in (2, 4, 6, 8, 12, 16, 20):
    for t_wp in (460, 520, 580, 640):
        wp_x = UX - t_wp * RX; wp_z = UZ - t_wp * RZ
        for trig_x in (740, 800, 860, 920, 980):
            for dj_yaw in (19800, 20400, 21000):
                C.restore_mutable(jp_gen, gj, ch_post)
                seq = []; st = 0; prev_a = False; did_lj = False; wk_k = None
                for k in range(104):
                    cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                    if st == 0:
                        if math.hypot(wp_x - px, wp_z - pz) < 180 and act in (0x04000440, 0x04000479, 0x04000471):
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
                        ty = yto(px, pz, UX, UZ) if math.hypot(UX-px, UZ-pz) > 40 else dj_yaw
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
                            sx, sy = stick_for_yaw(yto(px, pz, 980.0, 250.0), cy, 127)
                            p = GamePad(0, sx, sy)
                            if py < 400: break
                    prev_a = bool(p.button & 0x8000)
                    gj.step_game(p); seq.append(p)

cands_2f.sort(key=lambda x: x[0])
print(f"Found {len(cands_2f)} <104f 2F arrivals! Top 5:", [(c[0], rel_post+c[0], [round(x,1) for x in c[3]], c[4]) for c in cands_2f[:5]], flush=True)
if not cands_2f: sys.exit(0)

best_full = None
for on2f_k, pads_2f, ch_2f, p2f, cfg2f in cands_2f[:25]:
    for jump_dist in (90, 140, 200):
        for gp_dist in (0, 75, 110):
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
                        if gp_dist > 0 and act in (0x03000880, 0x010008a6) and d < gp_dist: b = 0x2000
                        elif act in (0x00880456, 0x00000478, 0x0188088a): b = 0x8000 if (prev_b & 0x8000) == 0 else 0
                        elif d < jump_dist and act in (0x04000440, 0x0c400201, 0x04000470, 0x04000471) and (prev_b & 0x8000) == 0: b = 0x8000
                        elif d > 180 and act == 0x04000440 and sj.fvel > 22 and prev_b == 0: b = 0x4000
                        else: b = 0
                        p = GamePad(b, sx, sy)
                    else: p = GamePad(0, 0, 0)
                prev_b = p.button; gj.step_game(p); tail.append(p)
            if ok and (sj.course_stars[4] & 0x01):
                tot_pads = list(ck3_pads) + pre_pads + pads_2f + tail
                dur = len(tot_pads) - len(pads22)
                if best_full is None or dur < best_full[0]:
                    best_full = (dur, tot_pads, cfg2f, (jump_dist, gp_dist), s27, sj.rng)
                    print(f"  NEW BEST V023: dur={dur}f (US 1842 -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) on2f={on2f_k} s27={s27} cfg={cfg2f} jg={(jump_dist, gp_dist)} rng={sj.rng:#06x}", flush=True)

if best_full and best_full[0] < 1997:
    dur, tot_pads, cfg2f, jg, s27, rng = best_full
    out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_fast.m64'
    C.save_m64(out_p, hdr22, tot_pads)
    print(f"\n*** BANKED FASTER V023: {out_p} len={len(tot_pads)} dur={dur}f (DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3, +{1997-dur}f over v023_opt.m64!!) ***", flush=True)
