#!/usr/bin/env python3
"""Close v018_v019_weld_99c_seed.m64 (len=26413, coins=99, ep=1, b63=[2901, 4293, -4315]!)
using the EXACT 7310M summit overlap right on top of BoB:S2 (3025, 4500, -4608)!!
1. Start at START_F=26413 (L0): grab b63 right next to Mario at (2901, -4315) ~f=26435 (60f BEFORE Koopa arrives!).
2. Carry b63 straight to stand_pt near (3045, -4565) (d_s2=45u!!), throw near Koopa/S2, wait at stand_pt!
3. The exact frame Koopa arrives (~f=26496, dlg7~26515!), Mario enters 0x20001306 right at (3045, -4565)!
4. Coin #100 rolls within 137u during 0x20001306 -> 0-frame/1-frame pickup on f_free -> 100% overlap with BoB:S2!
5. Exact 7310M Jump+GP on BOTH BoB:100c (+4f, 1f fall!) and BoB:S2 (+4f, 1f fall!) -> L6A1 (23*) -> V022 (24*)!
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
IN_M64 = f'{BASE}/tools/old_star_opt/scout-1/v018_v019_weld_99c_seed.m64'

def yaw_diff(a, b): return (a - b + 32768) % 65536 - 32768
def cam_yaw(g):
    ptr = struct.unpack('<I', g.read_memory(C.JP['gCamera'], 4))[0]
    return struct.unpack('<h', g.read_memory(ptr + 0x02, 2))[0] if ptr else 0
def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel)))))
def yto(px, pz, tx, tz): return int(round(math.atan2(tx - px, tz - pz) * 32768.0 / math.pi))

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr, full_bp = C.load_m64(IN_M64)
START_F = len(full_bp)  # 26413

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in full_bp: gj.step_game(p)

# Phase 1: Grab b63 right at (2901, 4293, -4315)!
pre_grab_pads = []; prev_b = 0; grab_f = None
for f in range(60):
    cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
    if act == 0x00000383:
        grab_f = START_F + f
        print(f"Grabbed b63 @ f={grab_f} (+{f}f): m={[round(x,1) for x in sj.pos]}", flush=True)
        break
    objs = C.scan_jp_objects(sj)
    bobs = [o for o in objs if o['bhv'] == 0x7f7c90 and o['pos'][1] > 4100]
    if bobs:
        bx, by, bz = bobs[0]['pos']; db = math.hypot(bx-px, bz-pz); ty = yto(px, pz, bx, bz)
        if act in (0x00880456, 0x00000478): sx, sy = stick_for_yaw(ty, cy); b = 0x8000 if (prev_b&0x8000)==0 else 0
        elif db < 95 and act in (0x04000440, 0x0c400201, 0x04000470, 0x04000471, 0x04000443): sx, sy = stick_for_yaw(ty, cy, 50); b = 0x4000 if prev_b==0 else 0
        else: sx, sy = stick_for_yaw(ty, cy); b = 0
        p = GamePad(b, sx, sy)
    else:
        p = GamePad(0, 0, 0)
    prev_b = p.button; gj.step_game(p); pre_grab_pads.append(p)

assert grab_f is not None, "Did not grab b63!"
snap_grab = C.dump_mutable(jp_gen, gj)

# Phase 2: Two guaranteed tricks to land RIGHT on top of b63 & BoB:S2 (3025,-4608)!
# Mode A ('air_throw'): Hold-Jump (0x8000) + Air-Throw (0x4000) -> ZERO 25f throw lock!
# Mode B ('post_lj'): Ground-throw (cf=1..3) -> Jump/Long-Jump BEFORE Koopa arrives at f=26496 -> fly straight onto b63!
hits = []
best_miss = (9999.0,)
configs = []
for carry_f in (1, 2):
    for throw_ang in range(-5000, 2001, 250):
        for gp_air in (99, 6, 8, 10, 12, 14):
            configs.append(('post_jmp', carry_f, throw_ang, gp_air))

for mode, carry_f, throw_ang, gp_air in configs:
            C.restore_mutable(jp_gen, gj, snap_grab)
            pads = []; prev_b = 0; hf = 0; did_lj = False; jmp_k = None
            talked = False; dlg7 = None; doff = None; ff = None; c100 = None; early = False; m_ff = None; dc_ff = 9999.0
            for k in range(195):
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
                    p = GamePad(0, *stick_for_yaw(yto(px, pz, 3025, -4608), cy, 127)) if (talked and doff is not None) else GamePad(0x8000 if prev_b == 0 else 0, 0, 0)
                elif talked:
                    objs = C.scan_jp_objects(sj)
                    coins = [o for o in objs if o['interact_type'] == 0x10 and o['pos'][1] > 4100 and math.hypot(o['pos'][0]-3200, o['pos'][2]+4350) < 1500]
                    if coins:
                        cx, cy_c, cz = coins[0]['pos']
                        dc = math.hypot(cx-px, cz-pz)
                        b_c = 0x8000 if (cy_c > 4340 and dc < 180 and (prev_b & 0x8000) == 0) else 0
                        tgt_x, tgt_z = (cx, cz) if dc >= 80 else (3025, -4608)
                        p = GamePad(b_c, *stick_for_yaw(yto(px, pz, tgt_x, tgt_z), cy, 127))
                    else:
                        p = GamePad(0, *stick_for_yaw(yto(px, pz, 3025, -4608), cy, 127))
                else:
                    is_hold = act in (0x00000383, 0x08000207, 0x00000442, 0x04000442, 0x00000443, 0x00000474, 0x030008a0, 0x010008a2)
                    if is_hold:
                        if act != 0x00000383: hf += 1
                        ty = yto(px, pz, 3045, -4565) + throw_ang
                        if mode == 'air_throw' and hf >= carry_f and act != 0x00000383:
                            if not did_aj and act not in (0x030008a0, 0x010008a2):
                                p = GamePad(0x8000, *stick_for_yaw(ty, cy)); did_aj = True
                            else:
                                p = GamePad(0x4000 if prev_b == 0 else 0, *stick_for_yaw(ty, cy))
                        elif hf >= carry_f and act != 0x00000383:
                            b = 0x4000 if prev_b == 0 else 0
                            p = GamePad(b, *stick_for_yaw(ty, cy))
                        else:
                            p = GamePad(0, *stick_for_yaw(yto(px, pz, 3045, -4565), cy))
                    else:
                        # Follow the thrown b63 / coin directly!
                        objs = C.scan_jp_objects(sj)
                        bobs = [o for o in objs if o['bhv'] == 0x7f7c90 and o['pos'][1] > 4100]
                        tx, tz = (bobs[0]['pos'][0], bobs[0]['pos'][2]) if bobs else (3106, -4680)
                        d_st = math.hypot(tx-px, tz-pz)
                        ty = yto(px, pz, tx, tz)
                        if mode == 'post_jmp' and not did_lj and act in (0x04000440, 0x0c400201) and (prev_b & 0x8000) == 0:
                            p = GamePad(0x8000, *stick_for_yaw(ty, cy)); did_lj = True; jmp_k = k
                        elif mode == 'post_jmp' and act == 0x03000880:
                            if jmp_k is not None and k - jmp_k >= gp_air:
                                p = GamePad(0x2000, 0, 0)
                            else:
                                p = GamePad(0x4000 if (prev_b == 0 and d_st > 160) else 0x8000, *stick_for_yaw(ty, cy))
                        elif mode == 'post_jmp' and act == 0x010008a6 and jmp_k is not None and k - jmp_k >= gp_air:
                            p = GamePad(0x2000, 0, 0)
                        elif d_st > 30:
                            p = GamePad(0, *stick_for_yaw(ty, cy))
                        else:
                            p = GamePad(0, 0, 0)
                prev_b = p.button; gj.step_game(p); pads.append(p)
                if ff is not None and cur >= ff + 4: break
            if not early and ff is not None and dc_ff < best_miss[0]:
                best_miss = (dc_ff, (mode, carry_f, throw_ang, gp_air), dlg7, ff, c100, m_ff)
            if not early and dlg7 is not None and ff is not None and c100 is not None and (c100 - ff) <= 4:
                d_s2 = math.hypot(m_ff[0] - 3025, m_ff[1] + 4608)
                score = c100 + d_s2 * 0.12
                hits.append((score, d_s2, c100, dlg7, ff, (mode, carry_f, throw_ang, gp_air), m_ff, list(full_bp) + pre_grab_pads + pads, C.dump_mutable(jp_gen, gj)))
                if len(hits) <= 20 or d_s2 < 120:
                    print(f"  *** 7310M-GRADE WELD HIT #{len(hits)}!! c100={c100} (ff={ff}, diff={c100-ff:+d}f) dlg7={dlg7} d_s2={d_s2:5.1f} m_ff={m_ff} cfg={(carry_f, throw_ang, gp_air)} ***", flush=True)

print(f"Total 7310M-grade weld hits: {len(hits)} | Best miss: {best_miss}", flush=True)
assert len(hits) > 0, "No hits!"
hits.sort(key=lambda x: x[0])

# Phase 3: Exact 7310M standing Jump+GP on BOTH BoB:100c (+4f, 1f fall!) and BoB:S2 (+4f, 1f fall!) -> L6A1 (23*)!
best_v1 = None
for score, d_s2, c100, dlg7, ff, cfg, m_ff, full_pre, ch_ov in hits[:15]:
    for s2_stop in (True, False):
        C.restore_mutable(jp_gen, gj, ch_ov)
        tail = []; prev_b = 0; ev = {'dlg7': dlg7, 'ff': ff, 'c100': c100, 'd_s2': round(d_s2)}; ok = False
        for f in range(480):
            cur = len(full_pre) + len(tail)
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
                        if s2_stop and sj.stars >= 22 and sj.fvel > 14:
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
            tot = len(full_pre) + len(tail)
            # v018 ended at 24076 (df_kbb=+10 -> 1269f, -26f SUB-ZERO!); so v019 visit1 dur = tot - 24076!
            if best_v1 is None or tot < best_v1[0]:
                best_v1 = (tot, full_pre + tail, ev, sj.rng, cfg)
                print(f"  *** NEW RECORD WELD V018+V019 (23*): len={tot} (v18=1269f [-26f], v19={tot-24076}f [{tot-24076-2769:+d}f!!], SAVED={27950-tot}f vs scout-6 27950f!!) cfg={cfg} ev={ev} rng={sj.rng:#06x} ***", flush=True)

assert best_v1 is not None, "Did not exit L6A1!"
v1_len, v1_pads, ev, rng1, best_cfg = best_v1
out_v1 = f'{BASE}/runs/old_star_opt/scout-1/v018_to_v019_visit1_23s_weld.m64'
C.save_m64(out_v1, hdr, v1_pads)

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
    if sj2.level == 6 and sj2.area == 1 and sj2.stars >= 24 and sj2.action == 0x1926: break
    if ls.u_idx >= 29316: break
full_pads = list(v1_pads) + list(ls.jp_pads)
out_full = f'{BASE}/runs/old_star_opt/scout-1/v018_to_v019_weld.m64'
C.save_m64(out_full, hdr, full_pads)
print(f"\n*** BANKED CONTINUOUS WELD V018+V019+V022: {out_full} len={len(full_pads)} (v18=1269f [-26f], v19={v1_len-24076}f [{v1_len-24076-2769:+d}f], v22=+{len(ls.jp_pads)}f, SAVED={28998-len(full_pads)}f vs scout-6 28998f, SAVED={28893-len(full_pads)}f vs our v019_opt 28893f!!) L{sj2.level}A{sj2.area} st={sj2.stars} bob={sj2.course_stars[0]:#04x} act={sj2.action:#x} rng={sj2.rng:#06x} ***", flush=True)
