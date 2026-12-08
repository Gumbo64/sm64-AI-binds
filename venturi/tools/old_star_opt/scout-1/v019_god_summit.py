#!/usr/bin/env python3
"""V019 GOD-TIER SUMMIT CLOSER (jmp_f=27257 b63 teleport to (3135, 4531, -4207)!!):
1. At f=27257 jump + f=27260 dive -> b63 teleports at f=27281 right onto (3135, 4531, -4207)!!
2. Grab b63 ~f=27315 (60f BEFORE Koopa arrives at f=27374!), carry straight to (3040, -4565) right next to BoB:S2 (3025, -4608)!
3. Throw b63 near (3100, -4500) and stand at (3040, -4565) (d_s2 = 45u!!, dk = 253u < 340u!)!
4. The EXACT frame Koopa arrives (f=27374, dlg7~27393!), Mario enters 0x20001306!
5. Coin #100 rolls within 137u during 0x20001306 -> 0-frame pickup on f_free -> 100% overlap with BoB:S2!
6. Exact 7310M Jump+GP on BOTH BoB:100c (+4f, 1f fall!) and BoB:S2 (+4f, 1f fall!) -> L6A1 (~2,835f, +66f, SAVING ~190f!!)!
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
IN_M64 = f'{BASE}/tools/old_star_opt/scout-6/v019_7310m_summit_99c_LEGAL.m64'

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
hdr, full_bp = C.load_m64(IN_M64)

# Phase 0: Replay up to f=27257, then high-jump + dive so b63 teleports at f=27281 to (3135, 4531, -4207)!
base_pads = list(full_bp[:27257])
for f in range(27257, 27282):
    if f == 27257: base_pads.append(GamePad(0x8000, full_bp[f].stick_x, full_bp[f].stick_y))
    elif f == 27260: base_pads.append(GamePad(0x4000, full_bp[f].stick_x, full_bp[f].stick_y))
    else: base_pads.append(full_bp[f])

START_F = len(base_pads)  # 27282
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in base_pads: gj.step_game(p)

# Phase 1: Immediately brake & grab b63 right at (3210, 4293, -4204)!
pre_grab_pads = []
prev_b = 0; grab_f = None
for f in range(95):
    cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
    if act == 0x00000383:
        grab_f = START_F + f
        print(f"Grabbed teleported b63 @ f={grab_f} (+{f}f): m={[round(x,1) for x in sj.pos]}", flush=True)
        break
    objs = C.scan_jp_objects(sj)
    bobs = [o for o in objs if o['bhv'] == 0x7f7c90 and o['pos'][1] > 4100]
    if bobs:
        bx, by, bz = bobs[0]['pos']; db = math.hypot(bx-px, bz-pz); ty = yto(px, pz, bx, bz)
        if act in (0x00880456, 0x00000478):
            sx, sy = stick_for_yaw(ty, cy); b = 0x8000 if (prev_b & 0x8000) == 0 else 0
        elif db < 145 and by < 4330 and act in (0x04000440, 0x0c400201, 0x04000470, 0x04000471):
            sx, sy = stick_for_yaw(ty, cy, 45); b = 0x4000 if prev_b == 0 else 0
        else:
            sx, sy = stick_for_yaw(ty, cy); b = 0
        p = GamePad(b, sx, sy)
    else:
        p = GamePad(0, 0, 0)
    prev_b = p.button; gj.step_game(p); pre_grab_pads.append(p)

assert grab_f is not None, "Did not grab b63!"
snap_grab = C.dump_mutable(jp_gen, gj)

# Phase 2: Fine sweep around ('jmp', 1, 0, 0) (which hit dc_ff=87.4u at (3044, -4317)!) + dive!
hits = []
best_miss = (9999.0,)
configs = []
for carry_f in (1, 2, 3, 4, 5):
    for throw_ang in range(-3500, 3501, 500):
        for run_ang in range(-3000, 3001, 1000):
            for jmp_mode in ('jmp', 'dive'):
                configs.append((jmp_mode, carry_f, throw_ang, run_ang))

for mode, carry_f, throw_ang, run_ang in configs:
            stand_pt = (3045, -4565)
            C.restore_mutable(jp_gen, gj, snap_grab)
            pads = []; prev_b = 0; hf = 0; threw = False; did_move = False
            talked = False; dlg7 = None; doff = None; ff = None; c100 = None; early = False
            m_ff = None; dc_ff = 9999.0
            for k in range(180):
                cur = grab_f + k; cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                if sj.dialog == 7 and dlg7 is None: dlg7 = cur; talked = True
                if talked and sj.dialog == -1 and doff is None: doff = cur
                if sj.coins >= 100 and c100 is None:
                    c100 = cur
                    if not talked: early = True; break
                if talked and doff is not None and act != 0x20001306 and ff is None:
                    ff = cur; m_ff = (round(px), round(pz))
                    objs = C.scan_jp_objects(sj)
                    coins = [o for o in objs if o['interact_type'] == 0x10 and o['pos'][1] > 4100 and math.hypot(o['pos'][0]-3200, o['pos'][2]+4350) < 1500]
                    if coins: dc_ff = math.hypot(coins[0]['pos'][0]-px, coins[0]['pos'][2]-pz)
                if sj.dialog != -1 or act == 0x20001305:
                    p = GamePad(0x8000 if prev_b == 0 else 0, 0, 0)
                elif act == 0x20001306:
                    if talked and doff is not None:
                        p = GamePad(0, *stick_for_yaw(yto(px, pz, 3025, -4608), cy, 127))
                    else:
                        p = GamePad(0x8000 if prev_b == 0 else 0, 0, 0)
                elif talked:
                    objs = C.scan_jp_objects(sj)
                    coins = [o for o in objs if o['interact_type'] == 0x10 and o['pos'][1] > 4100 and math.hypot(o['pos'][0]-3200, o['pos'][2]+4350) < 1500]
                    if coins:
                        cx, cy_c, cz = coins[0]['pos']
                        dc = math.hypot(cx-px, cz-pz)
                        b_c = 0x8000 if (cy_c > 4330 and dc < 140 and (prev_b & 0x8000) == 0) else 0
                        if dc >= 110:
                            p = GamePad(b_c, *stick_for_yaw(yto(px, pz, cx, cz), cy, 127))
                        else:
                            p = GamePad(b_c, *stick_for_yaw(yto(px, pz, 3025, -4608), cy, 127))
                    else:
                        p = GamePad(0, *stick_for_yaw(yto(px, pz, 3025, -4608), cy, 127))
                else:
                    is_hold = act in (0x00000383, 0x08000207, 0x00000442, 0x04000442, 0x00000443, 0x00000474, 0x030008a0, 0x010008a2)
                    if is_hold:
                        if act != 0x00000383: hf += 1
                        if hf >= carry_f and act != 0x00000383:
                            if mode == 'place':
                                # Stop stick -> ACT_HOLD_IDLE -> press B to PLACE DOWN right at Mario's feet!
                                if sj.fvel > 5:
                                    sx, sy, b = 0, 0, 0
                                else:
                                    sx, sy, b = 0, 0, (0x4000 if prev_b == 0 else 0)
                                    if b: threw = True
                            else:
                                ty = yto(px, pz, stand_pt[0], stand_pt[1]) + throw_ang
                                sx, sy = stick_for_yaw(ty, cy)
                                b = 0x4000 if prev_b == 0 else 0
                                if b: threw = True
                        else:
                            ty = yto(px, pz, stand_pt[0], stand_pt[1]) + run_ang
                            sx, sy = stick_for_yaw(ty, cy)
                            b = 0
                        p = GamePad(b, sx, sy)
                    else:
                        d_st = math.hypot(stand_pt[0]-px, stand_pt[1]-pz)
                        ty = yto(px, pz, stand_pt[0], stand_pt[1]) + run_ang
                        if mode == 'jmp' and not did_move and act in (0x04000440, 0x0c400201) and (prev_b & 0x8000) == 0:
                            p = GamePad(0x8000, *stick_for_yaw(ty, cy, 127)); did_move = True
                        elif mode == 'jmp' and act == 0x03000880:
                            # Kick/Dive mid-air toward stand_pt, or keep airborne over Koopa!
                            p = GamePad(0x4000 if (prev_b == 0 and d_st > 180) else 0x8000, *stick_for_yaw(ty, cy, 127))
                        elif mode == 'dive' and not did_move and act == 0x04000440 and sj.fvel > 18:
                            p = GamePad(0x4000, *stick_for_yaw(ty, cy, 127)); did_move = True
                        elif act in (0x00880456, 0x00000478) and d_st > 140:
                            p = GamePad(0x8000 if (prev_b & 0x8000) == 0 else 0, *stick_for_yaw(ty, cy, 127))
                        elif d_st > 25:
                            p = GamePad(0, *stick_for_yaw(ty, cy, 127))
                        else:
                            p = GamePad(0, 0, 0)
                prev_b = p.button; gj.step_game(p); pads.append(p)
                if ff is not None and cur >= ff + 3: break
            if not early and ff is not None and dc_ff < best_miss[0]:
                best_miss = (dc_ff, (mode, carry_f, throw_ang, run_ang), dlg7, ff, c100, m_ff)
            if not early and dlg7 is not None and ff is not None and c100 is not None and (c100 - ff) <= 2:
                d_s2 = math.hypot(m_ff[0] - 3025, m_ff[1] + 4608)
                hits.append((c100 + d_s2 * 0.15, d_s2, c100, dlg7, ff, (mode, carry_f, throw_ang, run_ang), m_ff, pre_grab_pads + pads, C.dump_mutable(jp_gen, gj)))
                if len(hits) <= 25 or d_s2 < 250:
                    print(f"  *** GOD HIT #{len(hits)}!! c100={c100} (ff={ff}, diff={c100-ff:+d}f) dlg7={dlg7} d_s2={d_s2:5.1f} m_ff={m_ff} cfg={(mode, carry_f, throw_ang, run_ang)} ***", flush=True)

print(f"Total hits: {len(hits)} | Best miss: {best_miss}", flush=True)
assert len(hits) > 0, "No hits!"
hits.sort(key=lambda x: x[0])

# Phase 3: Complete BoB:100c + BoB:S2 -> L6A1 (23*) with EXACT 7310M standing Jump+GP (1f fall on BOTH stars!!)!
best_v1 = None
for score, d_s2, c100, dlg7, ff, cfg, m_ff, pre_p, ch_ov in hits[:20]:
    for s2_stop in (True, False):
        C.restore_mutable(jp_gen, gj, ch_ov)
        tail = []; prev_b = 0; ev = {'dlg7': dlg7, 'ff': ff, 'c100': c100, 'd_s2': round(d_s2)}; ok = False
        for f in range(520):
            cur = START_F + len(pre_p) + len(tail)
            if sj.level == 6 and sj.area == 1 and sj.stars >= 23 and sj.action == 0x1926:
                ok = True; break
            if sj.stars >= 22 and 's22' not in ev: ev['s22'] = cur
            if sj.stars >= 23 and 's23' not in ev: ev['s23'] = cur
            cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
            if sj.dialog != -1 or act in (0x00001302, 0x00001307, 0x20001305, 0x20001306) or sj.menu_mode != -1:
                p = GamePad(0x8000 if prev_b == 0 else 0, 0, 0)
            else:
                objs = C.scan_jp_objects(sj)
                stars = [o for o in objs if o['bhv'] in C.JP_STAR_BEHAVIORS and o['pos'][1] > 3800]
                s100 = [o for o in stars if o['star_idx'] == 6]; s2 = [o for o in stars if o['star_idx'] == 1]
                tgt = s2[0] if (sj.stars >= 22 and s2) else (s100[0] if s100 else (s2[0] if s2 else None))
                if tgt is not None:
                    sx_t, sy_t, sz_t = tgt['pos']; d = math.hypot(sx_t-px, sz_t-pz)
                    sx, sy = stick_for_yaw(yto(px, pz, sx_t, sz_t), cy)
                    if act == 0x03000880 and d < 75:
                        b = 0x2000
                    elif d < 70 and act in (0x04000440, 0x0c400201, 0x04000470, 0x04000471) and (prev_b & 0x8000) == 0:
                        if s2_stop and sj.stars >= 22 and sj.fvel > 18:
                            # Brake 1f so Jump vy=+42 -> GP fires before touching BoB:S2 (1f fall!)
                            b = 0; sx, sy = 0, 0
                        else:
                            b = 0x8000
                    elif d > 220 and act == 0x04000440 and sj.fvel > 25 and prev_b == 0:
                        b = 0x4000
                    elif act in (0x00880456, 0x00000478, 0x0188088a):
                        b = 0x8000 if (prev_b & 0x8000) == 0 else 0
                    else:
                        b = 0
                    p = GamePad(b, sx, sy)
                else:
                    p = GamePad(0, 0, 0)
            prev_b = p.button; gj.step_game(p); tail.append(p)
        if ok and (sj.course_stars[0] & 0x63) == 0x63:
            tot = START_F + len(pre_p) + len(tail); dur = tot - 24924
            if best_v1 is None or tot < best_v1[0]:
                best_v1 = (tot, base_pads + pre_p + tail, ev, sj.rng, cfg)
                print(f"  NEW BEST V019 Visit 1: len={tot} dur={dur}f (US 2769 -> DELTA={dur-2769:+d}f, SAVED={3026-dur}f!!) cfg={cfg} ev={ev} rng={sj.rng:#06x}", flush=True)

assert best_v1 is not None, "Did not exit L6A1!"
v1_len, v1_pads, ev, rng1, best_cfg = best_v1
out_v1 = f'{BASE}/runs/old_star_opt/scout-1/v019_visit1_23s_opt.m64'
C.save_m64(out_v1, hdr, v1_pads)
print(f"\n*** BANKED V019 VISIT 1: {out_v1} len={v1_len} dur={v1_len-24924}f (DELTA={v1_len-24924-2769:+d}f, SAVED={3026-(v1_len-24924)}f vs scout-6!!) ***", flush=True)

# Append verbatim 7310M V022 (BoB:S5 -> 24* @ L6A1, +1048f)!
us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, us_pads = C.load_m64(C.US_M64)
g2 = jp_gen.create_game(); sj2 = C.FastState(g2, C.JP)
for p in v1_pads: g2.step_game(p)
g_us = us_gen.create_game()
for f in range(28268): g_us.step_game(us_pads[f])
ls = C.LockstepSession(g_us, 28268, g2, us_pads, jp_pads_out=[], jp_gen=jp_gen)
for _ in range(1300):
    ls.step_once()
    if sj2.level == 6 and sj2.area == 1 and sj2.stars >= 24 and sj2.action == 0x1926:
        break
    if ls.u_idx >= 29316:
        break
full_pads = list(v1_pads) + list(ls.jp_pads)
out_full = f'{BASE}/runs/old_star_opt/scout-1/v019_opt.m64'
C.save_m64(out_full, hdr, full_pads)
print(f"*** BANKED COMBINED V019+V022: {out_full} len={len(full_pads)} (v1={v1_len-24924}f d={v1_len-24924-2769:+d}f, v2=+{len(ls.jp_pads)}f, saved={28998-len(full_pads)}f vs scout-6 v019_opt.m64!) L{sj2.level}A{sj2.area} st={sj2.stars} bob={sj2.course_stars[0]:#04x} rng={sj2.rng:#06x} ***", flush=True)
