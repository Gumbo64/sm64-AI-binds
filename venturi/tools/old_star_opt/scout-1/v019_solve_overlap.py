#!/usr/bin/env python3
"""V019 BoB:100c+S2 Exact 1-Frame Overlap Solver starting at f=27,266 of v019_7310m_summit_99c_LEGAL.m64
(1 frame BEFORE Mario touches Bob-omb slot 63 at db=0u with 99 coins!!):
1. Land next to Bob-omb slot 63 (f~27,275), GRAB (B) fresh Bob-omb, CARRY it all the way to Koopa's finish
   spot (3100, 4293, -4460), and THROW it so Coin #100 lands RIGHT ON TOP of BoB:S2 spawn (3056, 4490, -4502)
   BEFORE Koopa arrives (f=27,393)!
2. Park exact 1-frame wait_dist outside Coin #100's pickup radius inside Koopa's dialog zone -> DIALOG_007 (f=27,393..27,415).
3. Hold stick straight toward Coin #100 through Koopa's 32f anim -> step into Coin #100 on EXACT f_free (27,447)
   -> 100% OVERLAP of BoB:100c and BoB:S2 cutscene!
4. Jump+GP BoB:100c -> mash JP DIALOG_013 -> Jump+GP BoB:S2 -> L6A1 (23*, bob_cs=0x63)!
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

def yaw_to(px, pz, tx, tz):
    return int(round(math.atan2(tx - px, tz - pz) * 32768.0 / math.pi))

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr, full_bp = C.load_m64(IN_M64)
# Truncate to f=27,256 (99 coins, just BEFORE diving past Bob-omb slot 63!)
START_F = 27256
base_pads = list(full_bp[:START_F])
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in base_pads: gj.step_game(p)
snap0 = C.dump_mutable(jp_gen, gj)
base_len = len(base_pads)
print(f"Loaded summit99[:{START_F}] (rel={base_len-24924}): coins={sj.coins} pos={[round(x,1) for x in sj.pos]} act={sj.action:#x} fv={sj.fvel:.1f}", flush=True)

# Phase 1: Approach (3738, -3990) so Bob-omb slot 63 spawns, GRAB it fresh, CARRY it to Koopa (3100, -4460), THROW!
def run_grab_throw(approach_mode, carry_f, throw_tx, throw_tz):
    C.restore_mutable(jp_gen, gj, snap0)
    pads = []; prev_b = 0; held_f = 0; threw = False; grabbed = False
    for f in range(155):
        cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
        if sj.dialog != -1:
            return None
        objs = C.scan_jp_objects(sj)
        coins = [o for o in objs if o['interact_type'] == 0x10 and o['pos'][1] > 4100 and math.hypot(o['pos'][0]-3200, o['pos'][2]+4350) < 1200]
        if coins:
            co = coins[0]
            cx, cy_c, cz = co['pos']
            return (f, (cx, cy_c, cz), sj.pos, C.dump_mutable(jp_gen, gj), list(pads))
        if act == 0x00000383: grabbed = True
        is_hold = act in (0x00000383, 0x08000207, 0x00000442, 0x04000442, 0x00000443, 0x00000474, 0x030008a0, 0x010008a2)
        if is_hold:
            ty = yaw_to(px, pz, throw_tx, throw_tz)
            sx, sy = stick_for_yaw(ty, cy, 127)
            if act != 0x00000383: held_f += 1
            if held_f >= carry_f and act != 0x00000383:
                b = 0x4000 if prev_b == 0 else 0
                threw = True
            else:
                b = 0
            p = GamePad(b, sx, sy)
        else:
            bobs = [o for o in objs if o['bhv'] == 0x7f7c90 and o['pos'][1] > 4100]
            if not grabbed and not threw:
                if bobs:
                    bx, by, bz = bobs[0]['pos']
                    db = math.hypot(bx - px, bz - pz)
                    ty = yaw_to(px, pz, bx, bz)
                    if act in (0x00880456, 0x00000478, 0x0188088a):
                        sx, sy = stick_for_yaw(ty, cy, 127); b = 0x8000 if (prev_b & 0x8000) == 0 else 0
                    elif db < 135 and act in (0x04000440, 0x0c400201):
                        sx, sy = stick_for_yaw(ty, cy, 45); b = 0x4000 if prev_b == 0 else 0
                    elif db < 180:
                        sx, sy = stick_for_yaw(ty, cy, 55); b = 0
                    else:
                        sx, sy = stick_for_yaw(ty, cy, 127); b = 0
                    p = GamePad(b, sx, sy)
                else:
                    # Walk straight toward Bob-omb spawn (3738, -3990) so it loads!
                    ty = yaw_to(px, pz, 3738, -3990)
                    sx, sy = stick_for_yaw(ty, cy, 127)
                    if approach_mode == 'gp' and f == 0: b = 0x2000
                    elif approach_mode == 'brake' and f < 6: sx, sy = (0, 0); b = 0
                    else: b = 0
                    p = GamePad(b, sx, sy)
            else:
                ty = yaw_to(px, pz, 3120, -4450)
                sx, sy = stick_for_yaw(ty, cy, 127)
                p = GamePad(0, sx, sy)
        prev_b = p.button
        gj.step_game(p); pads.append(p)
    return None

good_throws = []
for approach_mode in ('walk', 'brake', 'gp'):
    for carry_f in (1, 10, 20, 30, 40, 50, 60):
        for tx, tz in [(3060, -4500), (3120, -4450)]:
            res = run_grab_throw(approach_mode, carry_f, tx, tz)
            if res is not None:
                cf, cpos, mpos, ch_c, cpads = res
                d_s2 = math.hypot(cpos[0] - 3056.0, cpos[2] + 4502.0)
                d_k = math.hypot(cpos[0] - 3169.0, cpos[2] + 4355.0)
                if d_k < 550:
                    good_throws.append((d_s2 + 0.4*d_k, cf, cpos, mpos, ch_c, cpads, (approach_mode, carry_f, tx, tz)))

good_throws.sort(key=lambda x: x[0])
print(f"Found {len(good_throws)} close pre-Koopa Bob-omb throws (d_k < 500u)!", flush=True)
for sc, cf, cpos, mpos, _, _, cfg in good_throws[:6]:
    print(f"  throw cfg={cfg}: coin@f={START_F+cf} (+{cf}f) pos=({cpos[0]:.0f},{cpos[2]:.0f}) d_s2={math.hypot(cpos[0]-3056,cpos[2]+4502):.0f}u d_k={math.hypot(cpos[0]-3169,cpos[2]+4355):.0f}u", flush=True)

assert len(good_throws) > 0, "No close Bob-omb throw found!"

# Phase 2: Park 1 frame outside Coin #100's pickup radius inside Koopa's dialog zone -> DIALOG_007 -> f_free 1-frame OVERLAP!
best_full = None
for sc, cf, cpos0, mpos0, ch_c, cpads, tcfg in good_throws[:5]:
    for wait_d in range(55, 130, 5):
        for side_ang in (0.0, 0.5, -0.5, 1.2, -1.2):
            C.restore_mutable(jp_gen, gj, ch_c)
            pads = []; prev_b = 0; talked = False; ev = {}; ok = False
            for f in range(470):
                cur_f = base_len + len(cpads) + len(pads)
                if sj.level == 6 and sj.area == 1 and sj.stars >= 23 and sj.action == 0x1926:
                    ok = True; break
                if sj.coins >= 100 and 'c100' not in ev: ev['c100'] = cur_f
                if sj.dialog == 7 and 'dlg7' not in ev: ev['dlg7'] = cur_f
                if sj.stars >= 22 and 's22' not in ev: ev['s22'] = cur_f
                if sj.stars >= 23 and 's23' not in ev: ev['s23'] = cur_f

                cy = cam_yaw(gj); act = sj.action; px, py, pz = sj.pos
                if sj.dialog != -1 or act in (0x00001302, 0x00001307, 0x20001305) or sj.menu_mode != -1:
                    if sj.dialog == 7: talked = True
                    b = 0x8000 if prev_b == 0 else 0
                    p = GamePad(b, 0, 0)
                elif act == 0x20001306:
                    if talked:
                        objs = C.scan_jp_objects(sj)
                        coins = [o for o in objs if o['interact_type'] == 0x10 and o['pos'][1] > 4100 and math.hypot(o['pos'][0]-3200, o['pos'][2]+4350) < 1200]
                        if coins:
                            cx, _, cz = coins[0]['pos']
                            sx, sy = stick_for_yaw(yaw_to(px, pz, cx, cz), cy, 127)
                            p = GamePad(0, sx, sy)
                        else:
                            p = GamePad(0, 0, 0)
                    else:
                        b = 0x8000 if prev_b == 0 else 0
                        p = GamePad(b, 0, 0)
                else:
                    objs = C.scan_jp_objects(sj)
                    stars = [o for o in objs if o['bhv'] in C.JP_STAR_BEHAVIORS and o['pos'][1] > 3800]
                    s100 = [o for o in stars if o['star_idx'] == 6]
                    s2 = [o for o in stars if o['star_idx'] == 1]

                    if sj.stars >= 22 and s2:
                        st_o = s2[0]; sx_t, sy_t, sz_t = st_o['pos']
                        d = math.hypot(sx_t - px, sz_t - pz)
                        sx, sy = stick_for_yaw(yaw_to(px, pz, sx_t, sz_t), cy, 127)
                        if act == 0x03000880 and d < 75 and py > 4325: b = 0x2000
                        elif d < 120 and act in (0x04000440, 0x0c400201) and prev_b == 0: b = 0x8000
                        else: b = 0
                        p = GamePad(b, sx, sy)
                    elif sj.coins >= 100 and s100:
                        st_o = s100[0]; sx_t, sy_t, sz_t = st_o['pos']
                        d = math.hypot(sx_t - px, sz_t - pz)
                        sx, sy = stick_for_yaw(yaw_to(px, pz, sx_t, sz_t), cy, 127)
                        if act == 0x03000880 and d < 75 and py > 4325: b = 0x2000
                        elif d < 120 and act in (0x04000440, 0x0c400201) and prev_b == 0: b = 0x8000
                        else: b = 0
                        p = GamePad(b, sx, sy)
                    else:
                        coins = [o for o in objs if o['interact_type'] == 0x10 and o['pos'][1] > 4100 and math.hypot(o['pos'][0]-3200, o['pos'][2]+4350) < 1200]
                        if coins:
                            cx, _, cz = coins[0]['pos']
                            if not talked:
                                ang = math.atan2(3169.0 - cx, -4355.0 - cz) + side_ang
                                tx = cx + wait_d * math.sin(ang)
                                tz = cz + wait_d * math.cos(ang)
                                dp = math.hypot(tx - px, tz - pz)
                                if dp > 15:
                                    mag = 127 if dp > 80 else max(30, int(dp * 1.4))
                                    sx, sy = stick_for_yaw(yaw_to(px, pz, tx, tz), cy, mag)
                                    p = GamePad(0, sx, sy)
                                else:
                                    p = GamePad(0, 0, 0)
                            else:
                                sx, sy = stick_for_yaw(yaw_to(px, pz, cx, cz), cy, 127)
                                p = GamePad(0, sx, sy)
                        else:
                            sx, sy = stick_for_yaw(yaw_to(px, pz, 3169, -4355), cy, 127)
                            p = GamePad(0, sx, sy)
                prev_b = p.button
                gj.step_game(p); pads.append(p)
                if best_full is not None and (base_len + len(cpads) + len(pads)) >= best_full[0]:
                    break
            if ok and (sj.course_stars[0] & 0x63) == 0x63:
                tot = base_len + len(cpads) + len(pads)
                dur = tot - 24924
                if best_full is None or tot < best_full[0]:
                    best_full = (tot, list(cpads) + list(pads), (tcfg, wait_d, side_ang), ev, sj.rng)
                    print(f"  *** NEW BEST V019 Visit1: len={tot} dur={dur}f (US 2769 -> DELTA={dur-2769:+d}f, SAVED={3026-dur}f!!) cfg={(tcfg,wait_d,side_ang)} ev={ev} ***", flush=True)

assert best_full is not None, "No overlap solution found!"
v1_len, tail, cfg, ev, rng1 = best_full
v1_pads = list(base_pads) + tail
out_v1 = f'{BASE}/runs/old_star_opt/scout-1/v019_visit1_overlap.m64'
C.save_m64(out_v1, hdr, v1_pads)
print(f"\nSAVED {out_v1}: len={v1_len} dur={v1_len-24924}f (DELTA={v1_len-24924-2769:+d}f, SAVED={3026-(v1_len-24924)}f vs scout-6!) rng={rng1:#06x} ev={ev}", flush=True)
