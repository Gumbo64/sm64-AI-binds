#!/usr/bin/env python3
"""Surgical V040 CotMC:S1 Optimizer (chain/v039 prefix -> beat scout-5's 807f toward ~792..799f!).
1. Pre-DLG 11 (+320..+325): Maximize east+south slide on y=469 while keeping exact earliest ts0=408 (s5 exact dialog mash).
2. Post-DLG 11 (+408..RC5): ES polish on s5[408..446] to hit RC4 + plunge into RC5 earliest AND furthest south (closer to RC6!).
3. Underwater (RC5 -> RC6 -> RC7 -> RC8 -> STAR 44 -> L6A3): Tangent-optimized Metal Mario walking (0x44f2) + optimal Star jump!
"""
import sys, math, struct, random
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
random.seed(4040)

def yaw_diff(a, b): return (a - b + 32768) % 65536 - 32768
def cam_yaw(g):
    ptr = struct.unpack('<I', g.read_memory(C.JP['gCamera'], 4))[0]
    return struct.unpack('<h', g.read_memory(ptr + 0x02, 2))[0] if ptr else 0
def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(rel))))), max(-128, min(127, int(round(-mag * math.cos(rel)))))

jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr39, c39 = C.load_m64(f'{BASE}/tools/jp_port/chain/v039.m64')
_, s5 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-5/v040_cotmc_s1_verified.m64')
assert s5[:len(c39)] == c39
P0 = len(c39) # 74294

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for i in range(P0 + 320): gj.step_game(s5[i])
snap320 = C.dump_mutable(jp_gen, gj)
dlg_mash = list(s5[P0+326 : P0+408])

# 1. Sweep +320..+325 to maximize x on y=469 while keeping EXACT ts0=408 (time_stop == 0 after dlg_mash)!
best_pre = None
for yw in range(14000, 21001, 500):
    for p320_mod in ('s5', 'east'):
        C.restore_mutable(jp_gen, gj, snap320)
        pre5 = []
        p0 = s5[P0 + 320]
        if p320_mod == 'east':
            sx, sy = stick_for_yaw(yw, cam_yaw(gj), 127)
            p0 = GamePad(p0.button, sx, sy)
        gj.step_game(p0); pre5.append(p0)
        for rel in range(321, 326):
            sx, sy = stick_for_yaw(yw, cam_yaw(gj), 127)
            p = GamePad(0, sx, sy)
            gj.step_game(p); pre5.append(p)
        for p in dlg_mash: gj.step_game(p)
        if sj.time_stop == 0 and sj.dialog == -1 and sj.action != 0x20001306:
            # Score: furthest east (x) + slightly north toward RC4 (-z)
            sc = sj.pos[0] - 0.15 * (sj.pos[2] + 6270.0)
            if best_pre is None or sc > best_pre[0]:
                best_pre = (sc, sj.pos, pre5, C.dump_mutable(jp_gen, gj), (yw, p320_mod))

# Also include s5 original
C.restore_mutable(jp_gen, gj, snap320)
for rel in range(320, 408): gj.step_game(s5[P0 + rel])
snap408_s5 = C.dump_mutable(jp_gen, gj)
print(f"Best pre-DLG11 @ +408: pos={[round(x,1) for x in best_pre[1]]} cfg={best_pre[4]} (vs s5 [73.3, 469.0, -6270.2])", flush=True)

# 2. Optimize +408..RC5 (and RC5->RC6!) from BOTH best_pre and s5_orig!
#    Wait: let's define an exact tangent-steered underwater closer from ANY state with rc >= 5 (after hitting RC5)
#    so we can evaluate the TRUE full-visit frame count (all the way to STAR 44 & L6A3 exit!) directly!
RC6 = (200.0, -291.0, -5600.0)
RC7 = (-540.0, -352.0, -5940.0)
RC8 = (-200.0, -400.0, -6680.0)
STAR44 = (-56.0, -304.0, -6898.0)

def close_underwater(t6_off=(-45,-70), t7_off=(90,-30), t8_off=(-37,88), jump_dist=100.0, max_f=375):
    """Drive Metal Mario from RC5 -> RC6 -> mid-shelf -> RC7 -> RC8 -> STAR 44 -> L6A3 exit!"""
    out = []
    star_f = None; rc6_f = None; rc7_f = None; rc8_f = None
    prev_a = False
    for k in range(max_f):
        if sj.stars >= 44:
            if star_f is None: star_f = k
            p = GamePad(0x8000 if not prev_a else 0, 0, 0)
        elif sj.time_stop != 0:
            p = GamePad(0, 0, 0)
        else:
            rc = sj.red_coins
            if rc >= 6 and rc6_f is None: rc6_f = k
            if rc >= 7 and rc7_f is None: rc7_f = k
            if rc >= 8 and rc8_f is None: rc8_f = k
            px, py, pz = sj.pos
            if rc < 6:
                tx, tz = RC6[0] + t6_off[0], RC6[2] + t6_off[1]
            elif rc < 7:
                if px > -230.0:
                    tx, tz = -266.0, -5802.0
                else:
                    tx, tz = RC7[0] + t7_off[0], RC7[2] + t7_off[1]
            elif rc < 8:
                tx, tz = RC8[0] + t8_off[0], RC8[2] + t8_off[1]
            else:
                tx, tz = STAR44[0], STAR44[2]
            dist = math.hypot(tx - px, tz - pz)
            ty = int(round(math.atan2(tx - px, tz - pz) * 32768.0 / math.pi))
            sx, sy = stick_for_yaw(ty, cam_yaw(gj), 127)
            b = 0
            if rc >= 8 and dist < jump_dist and not prev_a and sj.action == 0x44f2:
                b = 0x8000
            elif rc >= 8 and sj.action == 0x44f8:
                b = 0x8000
            p = GamePad(b, sx, sy)
        prev_a = bool(p.button & 0x8000)
        gj.step_game(p); out.append(p)
        if sj.stars >= 44 and sj.level == 6 and sj.area == 3:
            return len(out), star_f, rc6_f, rc7_f, rc8_f, out
    return None, star_f, rc6_f, rc7_f, rc8_f, out

# First test close_underwater directly from s5 +447 (baseline = 807f -> remaining = 360f)!
C.restore_mutable(jp_gen, gj, snap408_s5)
for rel in range(408, 447): gj.step_game(s5[P0 + rel])
snap447_s5 = C.dump_mutable(jp_gen, gj)
best_uw = None
for ox6, oz6 in [(-35, -70), (-50, -80), (-65, -95), (-20, -60), (0, 0)]:
    for ox7, oz7 in [(80, -30), (105, -40), (60, -20), (115, -50)]:
        for ox8, oz8 in [(-37, 88), (-50, 80), (-20, 95), (0, 0)]:
            for jd in (80, 100, 120):
                C.restore_mutable(jp_gen, gj, snap447_s5)
                res = close_underwater((ox6, oz6), (ox7, oz7), (ox8, oz8), jd, 375)
                if res[0] is not None:
                    tot = 447 + res[0]
                    if best_uw is None or tot < best_uw[0]:
                        best_uw = (tot, 447 + res[1], (447+res[2], 447+res[3], 447+res[4]), ((ox6,oz6),(ox7,oz7),(ox8,oz8),jd), res[5])
                        print(f"  UW from s5@447: tot={tot}f (vs 807 -> {tot-807:+d}f!) star={best_uw[1]} rc678={best_uw[2]} cfg={best_uw[3]}", flush=True)

# 3. Now run fast 1T ES on +408..+447 (39 frames!) from best_pre (x=83.1!) AND s5_orig (x=73.3!)
#    to minimize RC5_frame + 0.05 * dist(mario_at_RC5, RC6)!
#    Seed with s5[408..447] (guaranteed valid RC4+RC5 @ +446!).
s5_drop = [[p.button, p.stick_x, p.stick_y] for p in s5[P0+408 : P0+447]]
best_t6, best_t7, best_t8, best_jd = best_uw[3] if best_uw else ((-55,-75),(50,-60),(20,-40),190)

best_all = None
if best_uw is not None and best_uw[0] < 807:
    best_all = (best_uw[0], list(s5[:P0+447]) + best_uw[4], f"uw_only_{best_uw[0]}")

for start_lbl, start_sn, start_pre in [('east83', best_pre[3], best_pre[2]), ('s5_73', snap408_s5, list(s5[P0+320:P0+326]))]:
    seq = [list(x) for x in s5_drop]
    def eval_drop(s_list):
        C.restore_mutable(jp_gen, gj, start_sn)
        rc4 = None; rc5 = None
        for idx, (b, sx, sy) in enumerate(s_list):
            gj.step_game(GamePad(b, sx, sy))
            if sj.red_coins >= 4 and rc4 is None: rc4 = idx
            if sj.red_coins >= 5 and rc5 is None:
                rc5 = idx
                # Score: earliest rc5 + distance to RC6 (200, -5600) + penalty if still high in water plunge!
                d6 = math.hypot(sj.pos[0] - (RC6[0]+best_t6[0]), sj.pos[2] - (RC6[2]+best_t6[1]))
                return rc5 * 25.0 + d6, rc5, d6, idx + 1
        # Didn't reach RC5
        d5 = math.sqrt((sj.pos[0]-540.0)**2 + (sj.pos[1]+361.0)**2 + (sj.pos[2]+6340.0)**2)
        return 5000.0 + (0.0 if rc4 is not None else 2000.0) + d5, None, d5, len(s_list)

    cur = eval_drop(seq)
    print(f"[{start_lbl}] init drop: rc5={408+cur[1] if cur[1] is not None else None} d6={cur[2]:.1f}", flush=True)
    for it in range(600):
        sig = max(1.5, 40.0 * (0.99 ** it))
        for _ in range(18):
            cand = [list(x) for x in seq]
            r = random.random()
            if r < 0.25:
                # Toggle A/B/Z button on a frame in 0..22!
                j = random.randint(0, 22)
                cand[j][0] = random.choice([0, 0x8000, 0x4000, 0x2000])
            elif r < 0.55:
                a = random.randint(0, len(cand)-5)
                b = min(len(cand), a + random.randint(1, 8))
                dsx = int(round(random.gauss(0, sig))); dsy = int(round(random.gauss(0, sig)))
                for j in range(a, b):
                    cand[j][1] = max(-128, min(127, cand[j][1] + dsx))
                    cand[j][2] = max(-128, min(127, cand[j][2] + dsy))
            else:
                for _m in range(random.randint(1, 4)):
                    j = random.randint(0, len(cand)-1)
                    cand[j][1] = max(-128, min(127, cand[j][1] + int(round(random.gauss(0, sig)))))
                    cand[j][2] = max(-128, min(127, cand[j][2] + int(round(random.gauss(0, sig)))))
            ev = eval_drop(cand)
            if ev[0] < cur[0]:
                cur = ev; seq = cand
    print(f"[{start_lbl}] ES drop done: rc5={408+cur[1] if cur[1] is not None else None} d6={cur[2]:.1f} sc={cur[0]:.1f}", flush=True)
    if cur[1] is not None:
        # Close underwater from this faster RC5!
        n_drop = cur[3]
        drop_pads = [GamePad(b, sx, sy) for b, sx, sy in seq[:n_drop]]
        C.restore_mutable(jp_gen, gj, start_sn)
        for p in drop_pads: gj.step_game(p)
        snap_rc5 = C.dump_mutable(jp_gen, gj)
        for ox6, oz6 in [(-35, -70), (-50, -80), (-65, -95), (-20, -60)]:
            for ox7, oz7 in [(80, -30), (105, -40), (60, -20), (115, -50)]:
                for ox8, oz8 in [(-37, 88), (-50, 80), (-20, 95)]:
                    for jd in (80, 100, 120):
                        C.restore_mutable(jp_gen, gj, snap_rc5)
                        res = close_underwater((ox6, oz6), (ox7, oz7), (ox8, oz8), jd, 375)
                        if res[0] is not None:
                            tot = 408 + n_drop + res[0]
                            if best_all is None or tot < best_all[0]:
                                full_pads = list(s5[:P0+320]) + start_pre + dlg_mash + drop_pads + res[5]
                                best_all = (tot, full_pads, f"{start_lbl}_rc5@{408+cur[1]}_uw={((ox6,oz6),(ox7,oz7),(ox8,oz8),jd)}")
                                print(f"*** NEW V040 RECORD!! dur={tot}f (vs chain 909 -> -{909-tot}f, vs s5 807 -> {tot-807:+d}f!!) star={408+n_drop+res[1]} rc5={408+cur[1]} rc678={(408+n_drop+res[2],408+n_drop+res[3],408+n_drop+res[4])} {start_lbl} ***", flush=True)

if best_all is not None:
    tot, full_pads, desc = best_all
    out_p = f'{BASE}/runs/old_star_opt/scout-1/v040_opt.m64'
    C.save_m64(out_p, hdr39, full_pads)
    print(f"\nSAVED {out_p}: len={len(full_pads)} dur={len(full_pads)-P0}f (-{909-(len(full_pads)-P0)}f vs chain, {len(full_pads)-P0-807:+d}f vs s5!) desc={desc}", flush=True)
else:
    print("Did not beat 807f yet!", flush=True)
