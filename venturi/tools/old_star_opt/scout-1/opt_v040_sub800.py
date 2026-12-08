#!/usr/bin/env python3
"""Polish V040 CotMC:S1 from 802f -> SUB-800f (~793..798f, -111..-116f vs chain/v040 909f!).
Part 1: Test wider splice u0=494..503 on both east83 (d6=596.5) and s5_73 + check faster RC5 (allow 34..38f drop!).
Part 2: Direct ES polish on RC5->RC6->RC7->RC8->STAR44 (starting from best) to shave every remaining frame!
"""
import sys, math, struct, random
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
hdr39, c39 = C.load_m64(f'{BASE}/tools/jp_port/chain/v039.m64')
_, s5 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-5/v040_cotmc_s1_verified.m64')
_, cur_opt = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v040_opt.m64')
P0 = len(c39) # 74294

best_dur = len(cur_opt) - P0
best_pads = list(cur_opt)
print(f"Starting from v040_opt.m64: dur={best_dur}f", flush=True)

# Pre-record s5 cam_yaw from +490..+807
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for i in range(P0 + 490): gj.step_game(s5[i])
s5_cam = {}
for rel in range(490, 807):
    s5_cam[rel] = cam_yaw(gj)
    gj.step_game(s5[P0 + rel])

# Part 1: Rebuild east83 + wider RC5->RC6->s5[u0=494..503] splice!
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for i in range(P0 + 320): gj.step_game(s5[i])
snap320 = C.dump_mutable(jp_gen, gj)
dlg_mash = list(s5[P0+326 : P0+408])

pre_east83 = [s5[P0 + 320]]
gj.step_game(pre_east83[0])
for rel in range(321, 326):
    sx, sy = stick_for_yaw(17500, cam_yaw(gj), 127)
    p = GamePad(0, sx, sy)
    gj.step_game(p); pre_east83.append(p)
for p in dlg_mash: gj.step_game(p)
snap408_e83 = C.dump_mutable(jp_gen, gj)

s5_drop = [[p.button, p.stick_x, p.stick_y] for p in s5[P0+408 : P0+447]]
random.seed(4040)
seq = [list(x) for x in s5_drop]
def eval_drop(s_list):
    C.restore_mutable(jp_gen, gj, snap408_e83)
    rc4 = None
    for idx, (b, sx, sy) in enumerate(s_list):
        gj.step_game(GamePad(b, sx, sy))
        if sj.red_coins >= 4 and rc4 is None: rc4 = idx
        if sj.red_coins >= 5:
            d6 = math.hypot(sj.pos[0] - 123.0, sj.pos[2] + 5718.9)
            y_pen = max(0.0, sj.pos[1] + 340.0) * 1.5
            return idx * 24.0 + d6 + y_pen, idx, d6, idx + 1
    d5 = math.sqrt((sj.pos[0]-540.0)**2 + (sj.pos[1]+361.0)**2 + (sj.pos[2]+6340.0)**2)
    return 5000.0 + (0.0 if rc4 is not None else 2000.0) + d5, None, d5, len(s_list)

cur = eval_drop(seq)
for it in range(500):
    sig = max(1.5, 40.0 * (0.988 ** it))
    for _ in range(18):
        cand = [list(x) for x in seq]
        r = random.random()
        if r < 0.22:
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
        if ev[0] < cur[0]: cur = ev; seq = cand

if cur[1] is not None:
    n_drop = cur[3]
    drop_pads = [GamePad(b, sx, sy) for b, sx, sy in seq[:n_drop]]
    C.restore_mutable(jp_gen, gj, snap408_e83)
    for p in drop_pads: gj.step_game(p)
    snap_rc5 = C.dump_mutable(jp_gen, gj)
    rel_rc5 = 408 + n_drop
    print(f"[east83] ES RC5 @ +{rel_rc5}: p={[round(x,1) for x in sj.pos]} d6={cur[2]:.1f}", flush=True)
    for tx6 in (90.0, 105.0, 120.0, 135.0, 150.0):
        for tz6 in (-5735.0, -5715.0, -5695.0, -5675.0):
            for mag6 in (127, 105):
                C.restore_mutable(jp_gen, gj, snap_rc5)
                walk6 = []; rc6_at = None
                for k in range(52):
                    px, py, pz = sj.pos
                    ty = int(round(math.atan2(tx6 - px, tz6 - pz) * 32768.0 / math.pi))
                    sx, sy = stick_for_yaw(ty, cam_yaw(gj), mag6)
                    p = GamePad(0, sx, sy)
                    gj.step_game(p); walk6.append(p)
                    if sj.red_coins >= 6:
                        rc6_at = rel_rc5 + len(walk6); break
                if rc6_at is None: continue
                snap_rc6 = C.dump_mutable(jp_gen, gj)
                for u0 in range(494, 503):
                    C.restore_mutable(jp_gen, gj, snap_rc6)
                    tail = []; prev_a = False
                    for u in range(u0, 807):
                        dcam = yaw_diff(s5_cam[u], cam_yaw(gj))
                        p = C.turned_pad(s5[P0 + u], dcam) if abs(dcam) >= 16 else s5[P0 + u]
                        gj.step_game(p); tail.append(p)
                        if sj.stars >= 44 and sj.level == 6 and sj.area == 3:
                            dur = rc6_at + len(tail)
                            if dur < best_dur:
                                best_dur = dur
                                best_pads = list(s5[:P0+320]) + pre_east83 + dlg_mash + drop_pads + walk6 + tail
                                print(f"*** EAST83 NEW BEST!! dur={dur}f (-{909-dur}f vs chain, {dur-807:+d}f vs s5!) rc6={rc6_at} cfg={(tx6,tz6,mag6,u0)} ***", flush=True)
                            break

# Part 2: Segment-by-segment ES + frame deletion on best_pads from RC5 (+446) -> STAR 44 (+688)!
# Find exact RC5..STAR44 frames on best_pads!
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for i in range(P0 + 445): gj.step_game(best_pads[i])
snap_seg = C.dump_mutable(jp_gen, gj)

# Evaluate full tail from +445 -> STAR 44 (star_rel) + exact L6A3 exit!
def eval_tail(pad_tups):
    C.restore_mutable(jp_gen, gj, snap_seg)
    star_idx = None; rc8_idx = None
    for i, (b, sx, sy) in enumerate(pad_tups):
        gj.step_game(GamePad(b, sx, sy))
        if sj.red_coins >= 8 and rc8_idx is None: rc8_idx = i
        if sj.stars >= 44 and star_idx is None:
            star_idx = i
            return star_idx, rc8_idx
    return None, rc8_idx

tail_arr = [[p.button, p.stick_x, p.stick_y] for p in best_pads[P0+445 : P0+best_dur-100]]
cur_st, cur_rc8 = eval_tail(tail_arr)
print(f"Part 2 ES start @ +445: star={445+cur_st} rc8={445+cur_rc8} (dur={best_dur}f)", flush=True)

# Try shaving frames by:
#   (a) deleting 1 frame in RC5..RC8 (indices 0..cur_rc8) or RC8..STAR (cur_rc8..cur_st) + mutating 2..6 nearby stick frames!
#   (b) jumping 1-2 frames earlier for STAR 44!
random.seed(999)
for round_i in range(6):
    improved = False
    # Try deleting 1 frame and polishing!
    for _trial in range(350):
        cand = [list(x) for x in tail_arr]
        if random.random() < 0.65:
            # Delete 1 frame in active walking window (skip time_stop cutscene frames cur_rc8+4 .. cur_rc8+119!)
            if random.random() < 0.75:
                del_i = random.randint(2, max(3, cur_rc8 - 2))
            else:
                del_i = random.randint(min(len(cand)-2, cur_rc8 + 115), max(cur_rc8 + 116, cur_st - 1))
            del cand[del_i]
            # Smoothly perturb stick around del_i
            for j in range(max(0, del_i - 8), min(len(cand), del_i + 12)):
                if random.random() < 0.5:
                    cand[j][1] = max(-127, min(127, cand[j][1] + random.randint(-28, 28)))
                    cand[j][2] = max(-127, min(127, cand[j][2] + random.randint(-28, 28)))
        else:
            # Pure stick/jump polish (try pressing A 1-2f earlier near STAR 44!)
            for _m in range(random.randint(2, 8)):
                j = random.randint(0, len(cand) - 1)
                cand[j][1] = max(-127, min(127, cand[j][1] + random.randint(-25, 25)))
                cand[j][2] = max(-127, min(127, cand[j][2] + random.randint(-25, 25)))
            if random.random() < 0.4 and cur_st > 10:
                j_a = random.randint(max(0, cur_st - 14), cur_st - 2)
                cand[j_a][0] = 0x8000
        st_i, rc8_i = eval_tail(cand)
        if st_i is not None and st_i < cur_st:
            # Verify full exit to L6A3!
            C.restore_mutable(jp_gen, gj, snap_seg)
            new_tail = []
            for b, sx, sy in cand[:st_i+1]:
                p = GamePad(b, sx, sy); gj.step_game(p); new_tail.append(p)
            prev_a = False; ex_ok = False
            for _ in range(135):
                p = GamePad(0x8000 if not prev_a else 0, 0, 0)
                prev_a = bool(p.button & 0x8000)
                gj.step_game(p); new_tail.append(p)
                if sj.stars >= 44 and sj.level == 6 and sj.area == 3:
                    ex_ok = True; break
            if ex_ok:
                new_dur = 445 + len(new_tail)
                if new_dur < best_dur:
                    best_dur = new_dur
                    best_pads = list(best_pads[:P0+445]) + new_tail
                    tail_arr = [[p.button, p.stick_x, p.stick_y] for p in new_tail[:st_i+15]]
                    cur_st, cur_rc8 = st_i, rc8_i
                    improved = True
                    print(f"*** SHAVED!! dur={best_dur}f (-{909-best_dur}f vs chain, {best_dur-807:+d}f vs s5!) star={445+cur_st} rc8={445+cur_rc8} ***", flush=True)
                    break
    if not improved:
        break

out_p = f'{BASE}/runs/old_star_opt/scout-1/v040_opt.m64'
C.save_m64(out_p, hdr39, best_pads)
print(f"\nFINAL SAVED {out_p}: len={len(best_pads)} dur={len(best_pads)-P0}f (-{909-(len(best_pads)-P0)}f vs chain, {len(best_pads)-P0-807:+d}f vs s5!)", flush=True)
