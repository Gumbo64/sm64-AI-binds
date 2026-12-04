#!/usr/bin/env python3
"""V023 BBH:S1 Instant -30..-40f Shave directly on v023_opt.m64 (+1770..+1830 slow-walk elimination!).
v023_opt.m64 wastes 60 frames (+1770..+1830) slow-walking 820u from (887,0,1689) to (777,0,876) with ZERO LJs/dives!
Replace +1770..+1830 with fast Dive+Rollout / Long-Jump straight onto EXACT v023_opt +1830 (777, 0, 876, fv=32, yaw=20000)
and splice v023_opt[+1831..+1997] (proven 49f stair-DJ-EastWK-2F-Star27 + 116f exit)!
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
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, v23 = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_opt.m64')
P0 = len(pads22) # 42375

# Record exact v23 state & cam_yaw from +1828..+1997
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for i in range(P0 + 1763): gj.step_game(v23[i])
snap1763 = C.dump_mutable(jp_gen, gj)
print(f"v23 @ +1763: p={[round(x,1) for x in sj.pos]} act={hex(sj.action)} ts={hex(sj.time_stop)}", flush=True)

v23_cam = {}; v23_st = {}
for rel in range(1763, len(v23) - P0):
    v23_cam[rel] = cam_yaw(gj)
    v23_st[rel] = (sj.pos, sj.fvel, sj.yaw, sj.action)
    gj.step_game(v23[P0 + rel])
t_pos, t_fv, t_yaw, t_act = v23_st[1830]
t_cam = v23_cam[1830]
print(f"Target v23 +1830: p={[round(x,1) for x in t_pos]} fv={t_fv:.1f} y={t_yaw} act={hex(t_act)} cam={t_cam}", flush=True)

# Also check v023_hit3_dead.m64 (rel=1638, -6f earlier unfreeze!)
_, h3d = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_hit3_dead.m64')
gj_d = jp_gen.create_game(); sj_d = C.FastState(gj_d, C.JP)
for p in h3d: gj_d.step_game(p)
h3d_pre = list(h3d)
saw_fr = False
for _ in range(140):
    if sj_d.time_stop & 0x48: saw_fr = True
    elif saw_fr: break
    p = GamePad(0, 0, 0); gj_d.step_game(p); h3d_pre.append(p)
snap_h3d = C.dump_mutable(jp_gen, gj_d)
rel_h3d = len(h3d_pre) - P0
print(f"h3d unfreeze @ +{rel_h3d}: p={[round(x,1) for x in sj_d.pos]} act={hex(sj_d.action)} fv={sj_d.fvel:.1f}", flush=True)

# Test fast Dive+Rollout / LJ bridge from snap1763 (and snap_h3d!) onto EXACT v23 +1830 (or +1829..+1831) + splice v23[+1830..+1997]!
best = None
for src_name, src_rel, src_snap, src_prefix in [
    ('v23_1763', 1763, snap1763, list(v23[:P0+1763])),
    ('h3d_unfr', rel_h3d, snap_h3d, h3d_pre),
]:
    # Sweep fast LJ / Dive bridges of length n_bridge = 26..52 (vs old 67f!) to land near t_pos=(777,0,876) facing t_yaw!
    for n_br in range(28, 56, 2):
        best_seed = None
        for mode in ('lj', 'dive', 'run'):
            for t_act1 in (8, 12, 16, 20):
                for aim_y in (-32768, -30000, 30000, -27000):
                    C.restore_mutable(jp_gen, gj, src_snap)
                    seq = []
                    for k in range(n_br):
                        cy = cam_yaw(gj); px, py, pz = sj.pos; act = sj.action
                        if k < n_br - 6:
                            if k < 8:
                                ty = aim_y
                            else:
                                ty = int(math.atan2(t_pos[0] - px, t_pos[2] - pz) * 32768 / math.pi)
                        else:
                            ty = t_yaw
                        sx, sy = stick_for_yaw(ty, cy, 127)
                        b = 0
                        if act == 0x00880456: b = 0x8000
                        elif mode == 'lj':
                            if k == t_act1: b = 0x2000
                            elif k == t_act1 + 1: b = 0xa000
                        elif mode == 'dive':
                            if k == t_act1: b = 0x4000
                        seq.append([b, sx, sy])
                        gj.step_game(GamePad(b, sx, sy))
                    dp = math.sqrt((sj.pos[0]-t_pos[0])**2 + (sj.pos[1]-t_pos[1])**2 + (sj.pos[2]-t_pos[2])**2)
                    dfv = abs(sj.fvel - t_fv)
                    dy = abs(yaw_diff(sj.yaw, t_yaw))
                    sc = dp + 5.0 * dfv + 0.04 * dy + (0.0 if sj.action == t_act else 400.0)
                    if best_seed is None or sc < best_seed[0]:
                        best_seed = (sc, dp, dfv, dy, seq)
        if best_seed[1] > 180 or best_seed[0] > 700:
            continue
        # Quick 180-iter ES to snap DEAD ON v23 +1830 (dp < 5u, dfv < 1, dy < 300) and splice v23[+1830..+1997]!
        random.seed(777 + n_br)
        seq = [list(x) for x in best_seed[4]]
        def eval_br(s_l):
            C.restore_mutable(jp_gen, gj, src_snap)
            for b, sx, sy in s_l: gj.step_game(GamePad(b, sx, sy))
            dp = math.sqrt((sj.pos[0]-t_pos[0])**2 + (sj.pos[1]-t_pos[1])**2 + (sj.pos[2]-t_pos[2])**2)
            dfv = abs(sj.fvel - t_fv)
            dy = abs(yaw_diff(sj.yaw, t_yaw))
            apen = 0.0 if sj.action == t_act else 800.0
            return dp + 8.0 * dfv + 0.05 * dy + apen, dp, dfv, dy
        cur = eval_br(seq)
        for it in range(180):
            sig = max(1.0, 28.0 * (0.98 ** it))
            for _ in range(16):
                cand = [list(x) for x in seq]
                for _m in range(random.randint(1, 4)):
                    j = random.randint(0, n_br - 1)
                    cand[j][1] = max(-128, min(127, cand[j][1] + int(round(random.gauss(0, sig)))))
                    cand[j][2] = max(-128, min(127, cand[j][2] + int(round(random.gauss(0, sig)))))
                ev = eval_br(cand)
                if ev[0] < cur[0]: cur = ev; seq = cand
            if cur[1] < 2.0 and cur[2] < 0.8 and cur[3] < 200:
                break
        # Test splicing v23[+1830..+1997] (cam-yaw rotated)!
        br_pads = [GamePad(b, sx, sy) for b, sx, sy in seq]
        C.restore_mutable(jp_gen, gj, src_snap)
        for p in br_pads: gj.step_game(p)
        snap_j = C.dump_mutable(jp_gen, gj)
        for rot in (True, False):
            C.restore_mutable(jp_gen, gj, snap_j)
            tail = []; star_rel = None; prev_a = False
            for u in range(1830, len(v23) - P0):
                if rot:
                    dcam = yaw_diff(v23_cam[u], cam_yaw(gj))
                    p = C.turned_pad(v23[P0 + u], dcam) if abs(dcam) >= 16 else v23[P0 + u]
                else:
                    p = v23[P0 + u]
                gj.step_game(p); tail.append(p)
                if sj.stars >= 27 and star_rel is None:
                    star_rel = src_rel + n_br + len(tail)
                if sj.stars >= 27 and sj.level == 26 and sj.area == 1 and sj.action == 0x1926:
                    dur = src_rel + n_br + len(tail)
                    if best is None or dur < best[0]:
                        full = src_prefix + br_pads + tail
                        best = (dur, star_rel, (src_name, n_br, rot, round(cur[1],1)), full)
                        print(f"*** V023 NEW RECORD!! dur={dur}f (-{1997-dur}f vs v023_opt, DELTA={dur-1842:+d}f!!) star={star_rel} cfg={best[2]} ***", flush=True)
                    break
            if sj.stars >= 27 and not (sj.level == 26 and sj.area == 1 and sj.action == 0x1926):
                for _ in range(25):
                    p = GamePad(0x8000 if not prev_a else 0, 0, 0)
                    prev_a = bool(p.button & 0x8000)
                    gj.step_game(p); tail.append(p)
                    if sj.stars >= 27 and sj.level == 26 and sj.area == 1 and sj.action == 0x1926:
                        dur = src_rel + n_br + len(tail)
                        if best is None or dur < best[0]:
                            full = src_prefix + br_pads + tail
                            best = (dur, star_rel, (src_name, n_br, rot, round(cur[1],1)), full)
                            print(f"*** V023 NEW RECORD!! dur={dur}f (-{1997-dur}f vs v023_opt, DELTA={dur-1842:+d}f!!) star={star_rel} cfg={best[2]} ***", flush=True)
                        break
        if best is not None and best[0] <= src_rel + n_br + 168:
            break # already found fastest for this src!

if best is not None:
    dur, star_rel, cfg, full = best
    out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_v2.m64'
    C.save_m64(out_p, hdr22, full)
    print(f"\nSAVED {out_p}: len={len(full)} dur={len(full)-P0}f (-{1997-(len(full)-P0)}f vs v023_opt!) star={star_rel} cfg={cfg}", flush=True)
else:
    print("No splice win yet", flush=True)
