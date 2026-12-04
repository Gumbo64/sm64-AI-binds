#!/usr/bin/env python3
"""V040 CotMC:S1 Surgical Record Builder:
1. east83 pre-DLG11 slide (+320..+325 -> [83.1, 366.3, -6320.6] @ +408, ts=0, 0f lost!).
2. Fast ES on +408..RC5 -> hits RC4+RC5 with -112u shorter path to RC6!
3. Direct Metal-Water walk to RC6 (123.0, -289.8, -5718.9) -> arrives -5..-8f ahead of scout-5's +495!
4. Splice scout-5's proven RC6->RC7->RC8->STAR44->L6A3 tail (cam-yaw rotated) + ES trim -> saves v040_opt.m64 (<800f)!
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
P0 = len(c39) # 74294

# Pre-record s5 cam_yaw from +490..+807
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for i in range(P0 + 490): gj.step_game(s5[i])
s5_cam = {}
for rel in range(490, 807):
    s5_cam[rel] = cam_yaw(gj)
    gj.step_game(s5[P0 + rel])

# Build east83 (+320..+408 -> [83.1, 366.3, -6320.6] @ +408, ts=0!)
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
assert sj.time_stop == 0 and sj.dialog == -1
snap408_e83 = C.dump_mutable(jp_gen, gj)
print(f"east83 @ +408: p={[round(x,1) for x in sj.pos]} act={hex(sj.action)}", flush=True)

C.restore_mutable(jp_gen, gj, snap320)
for rel in range(320, 408): gj.step_game(s5[P0 + rel])
snap408_s5 = C.dump_mutable(jp_gen, gj)

# Step 1+2: Run on BOTH s5_73 (guaranteed RC5 @ iter 0!) and east83 (lower starting ledge!)
s5_drop = [[p.button, p.stick_x, p.stick_y] for p in s5[P0+408 : P0+447]]
best = None

for mode_name, start_sn, start_pre in [('s5_73', snap408_s5, list(s5[P0+320:P0+326])), ('east83', snap408_e83, pre_east83)]:
    random.seed(4040)
    seq = [list(x) for x in s5_drop]
    def eval_drop(s_list):
        C.restore_mutable(jp_gen, gj, start_sn)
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

    if cur[1] is None:
        print(f"[{mode_name}] ES missed RC5 (d5={cur[2]:.1f})", flush=True)
        continue
    n_drop = cur[3]
    drop_pads = [GamePad(b, sx, sy) for b, sx, sy in seq[:n_drop]]
    C.restore_mutable(jp_gen, gj, start_sn)
    for p in drop_pads: gj.step_game(p)
    snap_rc5 = C.dump_mutable(jp_gen, gj)
    rel_rc5 = 408 + n_drop
    print(f"[{mode_name}] ES RC5 @ +{rel_rc5}: p={[round(x,1) for x in sj.pos]} d6={cur[2]:.1f} act={hex(sj.action)}", flush=True)

    # Walk cleanly from snap_rc5 to RC6 (~(123, -290, -5719)), then splice s5[+495..+807] (cam-yaw rotated)!
    for tx6 in (105.0, 123.0, 140.0, 155.0):
        for tz6 in (-5730.0, -5715.0, -5695.0, -5675.0):
            for mag6 in (127, 100):
                C.restore_mutable(jp_gen, gj, snap_rc5)
                walk6 = []; rc6_at = None
                for k in range(55):
                    px, py, pz = sj.pos
                    ty = int(round(math.atan2(tx6 - px, tz6 - pz) * 32768.0 / math.pi))
                    sx, sy = stick_for_yaw(ty, cam_yaw(gj), mag6)
                    p = GamePad(0, sx, sy)
                    gj.step_game(p); walk6.append(p)
                    if sj.red_coins >= 6:
                        rc6_at = rel_rc5 + len(walk6); break
                if rc6_at is None: continue
                snap_rc6 = C.dump_mutable(jp_gen, gj)
                p_rc6 = sj.pos
                for extra in (0, 1, 2):
                    C.restore_mutable(jp_gen, gj, snap_rc6)
                    ext_p = []
                    for _ in range(extra):
                        sx, sy = stick_for_yaw(-14000, cam_yaw(gj), 90)
                        p = GamePad(0, sx, sy); gj.step_game(p); ext_p.append(p)
                    snap_sp = C.dump_mutable(jp_gen, gj)
                    for u0 in (494, 495, 496, 497):
                        C.restore_mutable(jp_gen, gj, snap_sp)
                        tail = []; prev_a = False
                        for u in range(u0, 807):
                            dcam = yaw_diff(s5_cam[u], cam_yaw(gj))
                            p = C.turned_pad(s5[P0 + u], dcam) if abs(dcam) >= 16 else s5[P0 + u]
                            gj.step_game(p); tail.append(p)
                            if sj.stars >= 44 and sj.level == 6 and sj.area == 3:
                                dur = rc6_at + extra + len(tail)
                                if best is None or dur < best[0]:
                                    full = list(s5[:P0+320]) + start_pre + dlg_mash + drop_pads + walk6 + ext_p + tail
                                    best = (dur, rc6_at, full, (mode_name, tx6, tz6, mag6, extra, u0), [round(x,1) for x in p_rc6])
                                    print(f"*** V040 WIN!! dur={dur}f (vs chain 909 -> -{909-dur}f, vs s5 807 -> {dur-807:+d}f!!) rc6={rc6_at}@{best[4]} cfg={best[3]} ***", flush=True)
                                break
                        if sj.stars >= 44 and not (sj.level == 6 and sj.area == 3):
                            for _ in range(15):
                                p = GamePad(0x8000 if not prev_a else 0, 0, 0)
                                prev_a = bool(p.button & 0x8000)
                                gj.step_game(p); tail.append(p)
                                if sj.stars >= 44 and sj.level == 6 and sj.area == 3:
                                    dur = rc6_at + extra + len(tail)
                                    if best is None or dur < best[0]:
                                        full = list(s5[:P0+320]) + start_pre + dlg_mash + drop_pads + walk6 + ext_p + tail
                                        best = (dur, rc6_at, full, (mode_name, tx6, tz6, mag6, extra, u0), [round(x,1) for x in p_rc6])
                                        print(f"*** V040 WIN!! dur={dur}f (vs chain 909 -> -{909-dur}f, vs s5 807 -> {dur-807:+d}f!!) rc6={rc6_at}@{best[4]} cfg={best[3]} ***", flush=True)
                                    break

if best is not None:
    dur, rc6_at, full, cfg, p6 = best
    out_p = f'{BASE}/runs/old_star_opt/scout-1/v040_opt.m64'
    C.save_m64(out_p, hdr39, full)
    print(f"\nSAVED {out_p}: len={len(full)} dur={len(full)-P0}f (-{909-(len(full)-P0)}f vs chain, {len(full)-P0-807:+d}f vs s5!) rc6={rc6_at}", flush=True)
else:
    print("No splice win yet", flush=True)
