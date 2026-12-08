#!/usr/bin/env python3
"""V019 BoB:100c+S2 Exact 1-Frame Overlap via braking `back` frames before `thr_hf=8, lj=True`'s proven `early=True` Coin #100 touch!"""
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
START_F = 27264
base_pads = list(full_bp[:START_F])
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in base_pads: gj.step_game(p)
snap0 = C.dump_mutable(jp_gen, gj)

# 1. Record exact thr_hf=8, lj=True pads up to early c100!
prev_b = 0; hf = 0; threw = False; grabbed = False; throw_f = None
early_pads = []; snaps = []
for f in range(240):
    snaps.append(C.dump_mutable(jp_gen, gj))
    cur = START_F + f; cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
    if sj.coins >= 100:
        print(f"Proven early c100 @ f={cur} (+{f}f): m=({px:.1f},{pz:.1f}) act={act:#x} fv={sj.fvel:.1f} dlg={sj.dialog}", flush=True)
        break
    if act == 0x00000383: grabbed = True
    is_hold = act in (0x00000383, 0x08000207, 0x00000442, 0x04000442, 0x00000443, 0x00000474, 0x030008a0, 0x010008a2)
    if is_hold:
        sx, sy = stick_for_yaw(yto(px, pz, 3100, -4450), cy)
        if act != 0x00000383: hf += 1
        if hf == 8: b = 0x8000
        elif hf == 9: b = 0x4000; threw = True; throw_f = f
        else: b = 0
        p = GamePad(b, sx, sy)
    else:
        objs = C.scan_jp_objects(sj)
        coins = [o for o in objs if o['interact_type'] == 0x10 and o['pos'][1] > 4100 and math.hypot(o['pos'][0]-3200, o['pos'][2]+4350) < 1200]
        bobs = [o for o in objs if o['bhv'] == 0x7f7c90 and o['pos'][1] > 4100]
        if not grabbed and not threw:
            if bobs:
                bx, by, bz = bobs[0]['pos']; db = math.hypot(bx-px, bz-pz); ty = yto(px, pz, bx, bz)
                if act in (0x00880456, 0x00000478, 0x0188088a): sx, sy = stick_for_yaw(ty, cy); b = 0x8000 if (prev_b&0x8000)==0 else 0
                elif db < 135 and act in (0x04000440, 0x0c400201): sx, sy = stick_for_yaw(ty, cy, 45); b = 0x4000 if prev_b==0 else 0
                elif db < 180: sx, sy = stick_for_yaw(ty, cy, 55); b = 0
                else: sx, sy = stick_for_yaw(ty, cy); b = 0
                p = GamePad(b, sx, sy)
            else:
                p = GamePad(0, 0, 0) if f < 4 else GamePad(0, *stick_for_yaw(yto(px, pz, 3738, -3990), cy))
        else:
            tx, tz = (coins[0]['pos'][0], coins[0]['pos'][2]) if coins else (3140, -4320)
            sx, sy = stick_for_yaw(yto(px, pz, tx, tz), cy)
            if throw_f is not None and act == 0x04000440 and sj.fvel > 12 and 10 < f - throw_f < 22: b = 0x2000
            elif act == 0x04808459: b = 0xa000
            else: b = 0
            p = GamePad(b, sx, sy)
    prev_b = p.button; gj.step_game(p); early_pads.append(p)

f_early = len(early_pads)
print(f"Scanning back=1..28 from f_early={START_F+f_early}...", flush=True)

# 2. Branch at f_early - back: brake/step/move toward Koopa (3169, -4355) while avoiding early c100!
hits = []
for back in range(1, 28):
    idx = f_early - back
    if idx < 10: continue
    for brake_mode in ('zero', 'rev4', 'rev8', 'rev12', 'koopa', 'side_n', 'side_s'):
        C.restore_mutable(jp_gen, gj, snaps[idx])
        pads = []; prev_b = 0; talked = False; dlg7 = None; doff = None; ff = None; c100 = None; early = False
        for k in range(160):
            cur = START_F + idx + k; cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
            if sj.dialog == 7 and dlg7 is None: dlg7 = cur; talked = True
            if talked and sj.dialog == -1 and doff is None: doff = cur
            if sj.coins >= 100 and c100 is None:
                c100 = cur
                if not talked: early = True; break
            if talked and doff is not None and act != 0x20001306 and ff is None: ff = cur
            objs = C.scan_jp_objects(sj)
            coins = [o for o in objs if o['interact_type'] == 0x10 and o['pos'][1] > 4100 and math.hypot(o['pos'][0]-3200, o['pos'][2]+4350) < 1200]
            if sj.dialog != -1 or act == 0x20001305:
                p = GamePad(0x8000 if prev_b == 0 else 0, 0, 0)
            elif act == 0x20001306:
                if talked and coins:
                    p = GamePad(0, *stick_for_yaw(yto(px, pz, coins[0]['pos'][0], coins[0]['pos'][2]), cy, 127))
                else:
                    p = GamePad(0x8000 if prev_b == 0 else 0, 0, 0)
            elif talked:
                if coins:
                    p = GamePad(0, *stick_for_yaw(yto(px, pz, coins[0]['pos'][0], coins[0]['pos'][2]), cy, 127))
                else:
                    p = GamePad(0, 0, 0)
            else:
                if brake_mode == 'zero':
                    p = GamePad(0, 0, 0)
                elif brake_mode.startswith('rev'):
                    nrev = int(brake_mode[3:])
                    if k < nrev and coins:
                        ang = yto(px, pz, coins[0]['pos'][0], coins[0]['pos'][2]) + 32768
                        p = GamePad(0, *stick_for_yaw(ang, cy, 127))
                    else:
                        p = GamePad(0, 0, 0)
                elif brake_mode == 'koopa':
                    p = GamePad(0, *stick_for_yaw(yto(px, pz, 3169, -4355), cy, 127 if k < 6 else 0))
                elif brake_mode == 'side_n':
                    ang = yto(px, pz, 3169, -4355) + 16384
                    p = GamePad(0, *stick_for_yaw(ang, cy, 127 if k < 6 else 0))
                else:
                    ang = yto(px, pz, 3169, -4355) - 16384
                    p = GamePad(0, *stick_for_yaw(ang, cy, 127 if k < 6 else 0))
            prev_b = p.button; gj.step_game(p); pads.append(p)
            if ff is not None and cur >= ff + 4: break
        if not early and dlg7 is not None and ff is not None and c100 is not None and (c100 - ff) <= 4:
            hits.append((c100, dlg7, ff, (back, brake_mode), early_pads[:idx] + pads, C.dump_mutable(jp_gen, gj)))
            print(f"  *** 1-FRAME OVERLAP HIT!! c100={c100} (ff={ff}, diff={c100-ff:+d}f!) dlg7={dlg7} cfg=(back={back}, {brake_mode}) ***", flush=True)

assert len(hits) > 0, "No 1-frame overlap hit — print closest dc_ff!"
hits.sort(key=lambda x: x[0])

# 3. Complete BoB:100c + BoB:S2 -> L6A1 (23*, bob=0x63) from top 10 hits!
best_v1 = None
for c100, dlg7, ff, cfg, pre_p, ch_ov in hits[:10]:
    C.restore_mutable(jp_gen, gj, ch_ov)
    tail = []; prev_b = 0; ev = {'dlg7': dlg7, 'ff': ff, 'c100': c100}; ok = False
    for f in range(420):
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
                if act == 0x03000880 and d < 80 and py > 4325: b = 0x2000
                elif d < 140 and act in (0x04000440, 0x0c400201) and prev_b == 0: b = 0x8000
                elif d > 250 and act == 0x04000440 and sj.fvel > 25 and prev_b == 0: b = 0x4000
                elif act in (0x00880456, 0x00000478, 0x0188088a): b = 0x8000 if (prev_b & 0x8000) == 0 else 0
                else: b = 0
                p = GamePad(b, sx, sy)
            else:
                p = GamePad(0, 0, 0)
        prev_b = p.button; gj.step_game(p); tail.append(p)
    if ok and (sj.course_stars[0] & 0x63) == 0x63:
        tot = START_F + len(pre_p) + len(tail); dur = tot - 24924
        print(f"  SOLVED V019 Visit 1: len={tot} dur={dur}f (US 2769 -> DELTA={dur-2769:+d}f, SAVED={3026-dur}f!!) cfg={cfg} ev={ev} rng={sj.rng:#06x}", flush=True)
        if best_v1 is None or tot < best_v1[0]:
            best_v1 = (tot, base_pads + pre_p + tail, ev, sj.rng)

assert best_v1 is not None, "Did not exit L6A1!"
v1_len, v1_pads, ev, rng1 = best_v1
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
