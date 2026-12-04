#!/usr/bin/env python3
"""V019 Summit Closer v2: Carry b63 to edge of Koopa circle -> Throw over Koopa -> Long-Jump OVER Koopa
to land SW right next to BoB:S2 (3025, -4608) -> 0x20001306 -> +1f Coin #100 overlap -> Jump+GP BOTH stars!
Also tests walking baseline (do_lj=False) with fixed Jump+GP on BOTH s22 and s23!
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
IN_M64 = sys.argv[1] if len(sys.argv) > 1 else f'{BASE}/tools/old_star_opt/scout-6/v019_7310m_summit_99c_LEGAL.m64'
OUT_PREFIX = sys.argv[2] if len(sys.argv) > 2 else 'v019'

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
START_F = len(full_bp) - 27  # 27264 for len=27291; automatically adjusts for any df!!
base_pads = list(full_bp[:START_F])
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in base_pads: gj.step_game(p)

# Phase 1: Grab summit Bob-omb slot 63!
pre_grab_pads = []
prev_b = 0; grab_f = None
for f in range(95):
    cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
    if act == 0x00000383:
        grab_f = START_F + f
        print(f"Grabbed Bob-omb @ f={grab_f} (START_F={START_F}): m={[round(x,1) for x in sj.pos]}", flush=True)
        break
    objs = C.scan_jp_objects(sj)
    bobs = [o for o in objs if o['bhv'] == 0x7f7c90 and o['pos'][1] > 4100]
    if bobs:
        bx, by, bz = bobs[0]['pos']; db = math.hypot(bx-px, bz-pz); ty = yto(px, pz, bx, bz)
        if act in (0x00880456, 0x00000478, 0x0188088a): sx, sy = stick_for_yaw(ty, cy); b = 0x8000 if (prev_b&0x8000)==0 else 0
        elif db < 135 and act in (0x04000440, 0x0c400201): sx, sy = stick_for_yaw(ty, cy, 45); b = 0x4000 if prev_b==0 else 0
        elif db < 180: sx, sy = stick_for_yaw(ty, cy, 55); b = 0
        else: sx, sy = stick_for_yaw(ty, cy); b = 0
        p = GamePad(b, sx, sy)
    else:
        p = GamePad(0, 0, 0) if f < 4 else GamePad(0, *stick_for_yaw(yto(px, pz, 3738, -3990), cy))
    prev_b = p.button; gj.step_game(p); pre_grab_pads.append(p)

assert grab_f is not None, "Did not grab Bob-omb!"
snap_grab = C.dump_mutable(jp_gen, gj)

# Phase 2: Sweep Carry + Throw + Long-Jump OVER Koopa (lj_dist in 380..520) + Walk baseline (lj_dist=0)!
hits = []
best_lj_miss = (9999.0,)
configs = []
# Long-jump configs (jump BEFORE Koopa's 380u trigger radius!)
for carry_f in (3, 6, 9, 12):
    for throw_ang in range(-4000, 4001, 1000):
        for lj_dist in (520, 600, 680):
            for run_ang in (-1500, 0, 1500):
                configs.append((carry_f, throw_ang, lj_dist, run_ang))
# Walk baseline configs (guaranteed hits!)
for carry_f in (1, 5):
    for throw_ang in (2000, 3000, 4000):
        for run_ang in (-1000, 0, 1000):
            configs.append((carry_f, throw_ang, 0, run_ang))

for carry_f, throw_ang, lj_dist, run_ang in configs:
    C.restore_mutable(jp_gen, gj, snap_grab)
    pads = []; prev_b = 0; hf = 0; threw = False; did_lj = False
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
            if coins and math.hypot(coins[0]['pos'][0]-px, coins[0]['pos'][2]-pz) >= 130:
                p = GamePad(0, *stick_for_yaw(yto(px, pz, coins[0]['pos'][0], coins[0]['pos'][2]), cy, 127))
            else:
                p = GamePad(0, *stick_for_yaw(yto(px, pz, 3025, -4608), cy, 127))
        else:
            is_hold = act in (0x00000383, 0x08000207, 0x00000442, 0x04000442, 0x00000443, 0x00000474, 0x030008a0, 0x010008a2)
            if is_hold:
                if act != 0x00000383: hf += 1
                if hf >= carry_f and act != 0x00000383:
                    ty = yto(px, pz, 3080, -4455) + throw_ang
                    sx, sy = stick_for_yaw(ty, cy)
                    b = 0x4000 if prev_b == 0 else 0
                    if b: threw = True
                else:
                    ty = yto(px, pz, 3080, -4455)
                    sx, sy = stick_for_yaw(ty, cy)
                    b = 0
                p = GamePad(b, sx, sy)
            else:
                dk = math.hypot(px - 3184, pz + 4357)
                ty = yto(px, pz, 3080, -4455) + run_ang
                if lj_dist > 0 and not did_lj and dk < lj_dist and act == 0x04000440 and sj.fvel > 12:
                    p = GamePad(0x2000, *stick_for_yaw(ty, cy, 127))
                elif lj_dist > 0 and not did_lj and act == 0x04808459:
                    p = GamePad(0xa000, *stick_for_yaw(ty, cy, 127)); did_lj = True
                elif did_lj and act == 0x03000888 and math.hypot(px - 3060, pz + 4510) < 120:
                    # Air-brake right over (3060, -4510)!
                    p = GamePad(0, *stick_for_yaw(ty + 32768, cy, 127))
                else:
                    p = GamePad(0, *stick_for_yaw(ty, cy, 127))
        prev_b = p.button; gj.step_game(p); pads.append(p)
        if ff is not None and cur >= ff + 3: break
    if lj_dist > 0 and not early and ff is not None:
        d_s2 = math.hypot(m_ff[0] - 3025, m_ff[1] + 4608)
        if dc_ff < best_lj_miss[0]:
            best_lj_miss = (dc_ff, d_s2, m_ff, (carry_f, throw_ang, lj_dist, run_ang), dlg7, ff, c100)
    if not early and dlg7 is not None and ff is not None and c100 is not None and (c100 - ff) <= 2:
        d_s2 = math.hypot(m_ff[0] - 3025, m_ff[1] + 4608)
        hits.append((c100 + d_s2 * 0.12, d_s2, c100, dlg7, ff, (carry_f, throw_ang, lj_dist, run_ang), m_ff, pre_grab_pads + pads, C.dump_mutable(jp_gen, gj)))
        if lj_dist > 0 or len(hits) <= 10:
            print(f"  *** HIT #{len(hits)}!! c100={c100} (ff={ff}, diff={c100-ff:+d}f) dlg7={dlg7} d_s2={d_s2:5.1f} m_ff={m_ff} cfg={(carry_f, throw_ang, lj_dist, run_ang)} ***", flush=True)

print(f"Total hits: {len(hits)} | Best LJ miss: {best_lj_miss}", flush=True)
assert len(hits) > 0, "No overlap hit!"
hits.sort(key=lambda x: x[0])

# Phase 3: Complete BoB:100c + BoB:S2 -> L6A1 (23*) with swept Jump+GP trigger distance on s23 so BOTH stars have 1f fall!
best_v1 = None
for score, d_s2, c100, dlg7, ff, cfg, m_ff, pre_p, ch_ov in hits[:12]:
    for s2_jd in (75, 95, 115, 135):
        C.restore_mutable(jp_gen, gj, ch_ov)
        tail = []; prev_b = 0; ev = {'dlg7': dlg7, 'ff': ff, 'c100': c100, 'd_s2': round(d_s2), 'jd': s2_jd}; ok = False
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
                    jd = s2_jd if sj.stars >= 22 else 75
                    if act == 0x03000880 and d < jd + 10:
                        b = 0x2000
                    elif d < jd and act in (0x04000440, 0x0c400201, 0x04000470, 0x04000471) and (prev_b & 0x8000) == 0:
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
out_v1 = f'{BASE}/runs/old_star_opt/scout-1/{OUT_PREFIX}_visit1_23s_opt.m64'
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
out_full = f'{BASE}/runs/old_star_opt/scout-1/{OUT_PREFIX}_opt.m64'
C.save_m64(out_full, hdr, full_pads)
print(f"*** BANKED COMBINED V019+V022: {out_full} len={len(full_pads)} (v1={v1_len-24924}f d={v1_len-24924-2769:+d}f, v2=+{len(ls.jp_pads)}f, saved={28998-len(full_pads)}f vs scout-6 v019_opt.m64!) L{sj2.level}A{sj2.area} st={sj2.stars} bob={sj2.course_stars[0]:#04x} rng={sj2.rng:#06x} ***", flush=True)
