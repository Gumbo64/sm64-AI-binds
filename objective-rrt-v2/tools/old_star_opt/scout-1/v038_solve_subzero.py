#!/usr/bin/env python3
"""Solve V038 Castle:MIPS1+Toad1 to SUB-ZERO (-20f .. -32f vs US 7310M 1,283f)!
Uses RAW pads_u initialization (no broken 180-deg cam_yaw rotation across x=0!),
converges Stage 2A (u=53051) -> Stage 2B (u=53077, fv~34.85!) -> Stage 2C (u=53101, dp<0.05u!)
-> verbatim 2-wall-kick MIPS HMC-door clip -> Toad1 -> JP shorter dialog -> Tech::ToadHmcKnockback -> L7A2!
"""
import sys, math, struct, random
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
random.seed(17)

def cam_yaw(g, sym):
    ptr = struct.unpack('<I', g.read_memory(sym['gCamera'], 4))[0]
    if not ptr: return 0
    return struct.unpack('<h', g.read_memory(ptr + 0x06, 2))[0]

def yaw_diff(a, b):
    return (a - b + 32768) % 65536 - 32768

def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    return max(-128, min(127, sx)), max(-128, min(127, sy))

# 1. Record US 7310M reference states u=53010..53595
us_gen = SM64GameGenerator.from_file(C.US_ROM)
_, pads_u = C.load_m64(C.US_M64)
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for i in range(53010): gu.step_game(pads_u[i])

us_ref = {}
for u in range(53010, 53596):
    gu.step_game(pads_u[u])
    us_ref[u] = (su.pos, su.fvel, su.vel[1], su.yaw, cam_yaw(gu, C.US), su.action, su.stars, su.level)

# 2. Load JP v038_post_mips1_693.m64
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
hdr37, pads37 = C.load_m64(f'{BASE}/tools/jp_port/chain/v037.m64')
_, pads_jp = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v038_post_mips1_693.m64')
assert pads_jp[:len(pads37)] == pads37

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for p in pads_jp: gj.step_game(p)
ch_693 = C.dump_mutable(jp_gen, gj)
cy0 = cam_yaw(gj, C.JP)

# Stage 1: Grab MIPS -> HOLD_IDLE
best_grab = None
for deg in range(-180, 180, 2):
    ty = int(deg * 32768 / 180)
    sx, sy = stick_for_yaw(ty, cy0, 127)
    C.restore_mutable(jp_gen, gj, ch_693)
    seq = []
    for k in range(18):
        b = 0x4000 if k < 12 else 0
        p = GamePad(b, sx, sy)
        gj.step_game(p); seq.append(p)
        if sj.action == 0x08000207:
            up = us_ref[53027][0]
            dist_us = math.hypot(sj.pos[0]-up[0], sj.pos[2]-up[2])
            cand = (k, dist_us, ty, sj.pos, list(seq), C.dump_mutable(jp_gen, gj))
            if best_grab is None or (k, dist_us) < (best_grab[0], best_grab[1]):
                best_grab = cand
            break

k_hold, dist_us, ty, hpos, grab_seq, ch_hold = best_grab
print(f"Stage 1: MIPS HOLD_IDLE at rel={693+len(grab_seq)} (US 719, {693+len(grab_seq)-719:+d}f), pos={[round(x,1) for x in hpos]}, dist={dist_us:.1f}u", flush=True)

def es_opt(ch_start, base_seq, target_u, iters=600, lam=24, sigma0=24.0,
           w_pos=1.0, w_fv=15.0, w_yaw=0.05, req_act=None, require_hold=True,
           custom_pos=None, custom_fv=None, allow_fv_above=False):
    t_pos, t_fv, t_vy, t_yaw, t_cam, t_act, _, _ = us_ref[target_u]
    if custom_pos is not None: t_pos = custom_pos
    if custom_fv is not None: t_fv = custom_fv
    n = len(base_seq)
    best_seq = [[p.button, p.stick_x, p.stick_y] for p in base_seq]

    def eval_seq(seq):
        C.restore_mutable(jp_gen, gj, ch_start)
        for b, sx, sy in seq:
            gj.step_game(GamePad(b, sx, sy))
        dp = math.sqrt((sj.pos[0]-t_pos[0])**2 + (sj.pos[1]-t_pos[1])**2 + (sj.pos[2]-t_pos[2])**2)
        dfv = max(0.0, t_fv - sj.fvel) if allow_fv_above else abs(sj.fvel - t_fv)
        dy = abs(yaw_diff(sj.yaw, t_yaw))
        act_pen = 0.0 if (req_act is None or sj.action == req_act) else 1000.0
        if require_hold and sj.action not in (0x00000474, 0x00000442, 0x030008a0, 0x000008a7, 0x08000207):
            act_pen += 5000.0
        loss = w_pos * dp + w_fv * dfv + w_yaw * dy + act_pen
        return loss, dp, abs(sj.fvel - t_fv), dy, sj.action, sj.pos, sj.fvel, sj.yaw

    best_res = eval_seq(best_seq)
    for it in range(iters):
        cur_sig = max(0.8, sigma0 * (0.992 ** it))
        for _ in range(lam):
            cand = [list(x) for x in best_seq]
            mode = random.random()
            if mode < 0.25:
                a = random.randint(0, n-1)
                b = min(n, a + random.randint(1, max(2, n//2)))
                dsx = int(round(random.gauss(0, cur_sig)))
                dsy = int(round(random.gauss(0, cur_sig)))
                for j in range(a, b):
                    cand[j][1] = max(-128, min(127, cand[j][1] + dsx))
                    cand[j][2] = max(-128, min(127, cand[j][2] + dsy))
            elif mode < 0.85:
                for _m in range(random.randint(1, min(4, n))):
                    j = random.randint(0, n-1)
                    cand[j][1] = max(-128, min(127, cand[j][1] + int(round(random.gauss(0, cur_sig)))))
                    cand[j][2] = max(-128, min(127, cand[j][2] + int(round(random.gauss(0, cur_sig)))))
            else:
                j = random.randint(0, min(2, n-1))
                cand[j][1] = max(-128, min(127, cand[j][1] + int(round(random.gauss(0, cur_sig * 1.5)))))
                cand[j][2] = max(-128, min(127, cand[j][2] + int(round(random.gauss(0, cur_sig * 1.5)))))
            res = eval_seq(cand)
            if res[0] < best_res[0]:
                best_res = res
                best_seq = cand
        if best_res[1] < 0.03 and best_res[2] < 0.03 and best_res[3] < 10 and best_res[0] < 1.0:
            break
    C.restore_mutable(jp_gen, gj, ch_start)
    out = [GamePad(b, sx, sy) for b, sx, sy in best_seq]
    for p in out: gj.step_game(p)
    return out, C.dump_mutable(jp_gen, gj), best_res

# Stage 2A (u=53028..53051): DO NOT BRAKE! Keep FULL fv=30.456 by targeting +21u ahead along yaw=22519
# so Jump 2 starts at FULL speed and hits u=53077 (390.28,-1279,-2176.08, fv=34.846) at dp=0.00u!!
seed_j1 = list(pads_u[53028:53052])
pads_j1, ch_51, res51 = es_opt(ch_hold, seed_j1, 53051, iters=350, lam=24, sigma0=24.0,
                               w_pos=0.5, w_fv=60.0, w_yaw=0.1, req_act=0x00000474,
                               custom_pos=(-278.0, -1279.0, -1699.0))
print(f"Stage 2A (u=53051): dp_custom={res51[1]:.2f}u dfv={res51[2]:.3f} dyaw={res51[3]} pos={[round(x,1) for x in res51[5]]} fv={res51[6]:.3f} yaw={res51[7]}", flush=True)

# Check raw US Jump 2 from ch_51!
C.restore_mutable(jp_gen, gj, ch_51)
for u in range(53052, 53078):
    gj.step_game(pads_u[u])
print(f"  RAW J2 from ch_51 -> u=53077: act={sj.action:#x} pos={[round(x,1) for x in sj.pos]} (US {[round(x,1) for x in us_ref[53077][0]]}) fv={sj.fvel:.3f} (US {us_ref[53077][1]:.3f}) yaw={sj.yaw}", flush=True)

# Stage 2B (u=53052..53077): aim +2.5u ahead (+2.5, 0, -2.5) so Stage 2C has full slack to hit u=53101 at dp=0.0000u!
seed_j2 = list(pads_u[53052:53078])
pads_j2, ch_77, res77 = es_opt(ch_51, seed_j2, 53077, iters=700, lam=24, sigma0=12.0,
                               w_pos=3.0, w_fv=40.0, w_yaw=0.05, req_act=0x00000474,
                               custom_pos=(392.8, -1279.0, -2178.6))
print(f"Stage 2B (u=53077+slack): dp={res77[1]:.4f}u dfv={res77[2]:.4f} dyaw={res77[3]} pos={[round(x,3) for x in res77[5]]} fv={res77[6]:.4f} yaw={res77[7]}", flush=True)

# Check raw US Jump 3 + clip from ch_77!
C.restore_mutable(jp_gen, gj, ch_77)
for u in range(53078, 53102):
    gj.step_game(pads_u[u])
up101 = us_ref[53101][0]
dp_raw = math.sqrt(sum((sj.pos[i]-up101[i])**2 for i in range(3)))
print(f"  RAW J3 from ch_77 -> u=53101: act={sj.action:#x} dp={dp_raw:.4f}u pos={[round(x,3) for x in sj.pos]} fv={sj.fvel:.4f} yaw={sj.yaw}", flush=True)

# Stage 2C (u=53078..53101): exact 24f -> hit u=53101 at dp < 0.005u, dfv < 0.005, dyaw=0!
seed_j3 = list(pads_u[53078:53102])
pads_j3, ch_101, res101 = es_opt(ch_77, seed_j3, 53101, iters=1500, lam=24, sigma0=10.0,
                                 w_pos=15.0, w_fv=50.0, w_yaw=0.2, req_act=us_ref[53101][5])
print(f"Stage 2C (u=53101): dp={res101[1]:.4f}u dfv={res101[2]:.4f} dyaw={res101[3]} act={res101[4]:#x} pos={[round(x,3) for x in res101[5]]} fv={res101[6]:.4f} yaw={res101[7]} (US {us_ref[53101][3]})", flush=True)

# Check if RAW clip works; if not, run targeted ES directly on u=53094..53104 to trigger x > 1200!
C.restore_mutable(jp_gen, gj, ch_101)
for u in range(53102, 53107): gj.step_game(pads_u[u])
if sj.pos[0] < 1200.0:
    print(f"RAW clip landed at x={sj.pos[0]:.1f}; running 8-frame clip-lock ES on u=53098..53106...", flush=True)
    C.restore_mutable(jp_gen, gj, ch_77)
    for p in pads_j3[:20]: gj.step_game(p) # through u=53097
    ch_97 = C.dump_mutable(jp_gen, gj)
    seed_cl = list(pads_j3[20:]) + list(pads_u[53102:53107])
    # First optimize u=53098..53102 to match u=53102 (act=0x08a7, pos=(1046.0,-1025.08,-2589.69), yaw=17945)!
    cl5, ch_102, res102 = es_opt(ch_97, seed_cl[:5], 53102, iters=800, lam=24, sigma0=12.0,
                                 w_pos=15.0, w_fv=20.0, w_yaw=0.5, req_act=0x000008a7, require_hold=False)
    print(f"  Clip-lock u=53102: dp={res102[1]:.4f}u act={res102[4]:#x} pos={[round(x,2) for x in res102[5]]} fv={res102[6]:.2f} yaw={res102[7]}", flush=True)
    pads_j3 = list(pads_j3[:20]) + cl5[:4]
    C.restore_mutable(jp_gen, gj, ch_77)
    for p in pads_j3: gj.step_game(p)
    ch_101 = C.dump_mutable(jp_gen, gj)
    # Also replace pads_u[53102] with cl5[4] if different!
    pads_u_53102_override = cl5[4]
else:
    pads_u_53102_override = None

# Stage 3: Replay RAW pads_u[53102..53154] (2-wall-kick MIPS HMC-door clip + Toad1 run!)
C.restore_mutable(jp_gen, gj, ch_101)
clip_toad = []
toad_talk_u = None
for u in range(53102, 53162):
    p = pads_u_53102_override if (u == 53102 and pads_u_53102_override) else pads_u[u]
    gj.step_game(p); clip_toad.append(p)
    if u in (53102, 53103, 53104, 53105, 53106, 53129, 53152, 53153, 53154):
        up = us_ref[u][0]
        dp = math.sqrt(sum((sj.pos[i]-up[i])**2 for i in range(3)))
        print(f"  CLIP+TOAD u={u} act={sj.action:#010x} (US {us_ref[u][5]:#010x}) pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) dp={dp:.3f}u fv={sj.fvel:.2f} yaw={sj.yaw}", flush=True)
    if sj.action == 0x20001306:
        toad_talk_u = u
        break

# If we clipped into HMC room (x > 1500) but missed exact Toad1 spot, refine u=53130..53152!
if toad_talk_u is None and sj.pos[0] > 1500.0:
    print("Refining HMC room run u=53130..53152 to hit exact Toad1 talk spot...", flush=True)
    C.restore_mutable(jp_gen, gj, ch_101)
    fly_pads = list(pads_u[53102:53130])
    for p in fly_pads: gj.step_game(p)
    ch_129 = C.dump_mutable(jp_gen, gj)
    tr_opt, ch_152, res152 = es_opt(ch_129, list(pads_u[53130:53153]), 53152, iters=600, lam=24, sigma0=16.0,
                                    w_pos=3.0, w_fv=20.0, w_yaw=0.05, req_act=0x04000440, require_hold=False)
    print(f"Toad1 approach (u=53152): dp={res152[1]:.3f}u dfv={res152[2]:.3f} pos={[round(x,2) for x in res152[5]]} fv={res152[6]:.2f}", flush=True)
    C.restore_mutable(jp_gen, gj, ch_152)
    talk_tail = []
    for u in range(53153, 53158):
        p = pads_u[u]
        gj.step_game(p); talk_tail.append(p)
        if sj.action == 0x20001306:
            toad_talk_u = u
            break
    clip_toad = fly_pads + tr_opt + talk_tail

if toad_talk_u is None:
    print("FAIL: Did not enter Toad1 dialog 0x20001306.")
    sys.exit(1)

print(f"\n*** STAGE 3 SUCCESS!! Entered Toad1 dialog 0x20001306! pos={[round(x,2) for x in sj.pos]} fv={sj.fvel:.2f} (US 32.00) rel={693+len(grab_seq)+len(pads_j1)+len(pads_j2)+len(pads_j3)+len(clip_toad)} (US 846!) ***", flush=True)

# Stage 4A: Mash JP Toad1 dialog fastest
ch_dlg = C.dump_mutable(jp_gen, gj)
best_dlg = None
for pat in [(0x8000, 0), (0, 0x8000), (0x4000, 0), (0, 0x4000)]:
    C.restore_mutable(jp_gen, gj, ch_dlg)
    dseq = []
    for k in range(130):
        b = pat[k % 2]
        p = GamePad(b, 0, 0)
        gj.step_game(p); dseq.append(p)
        if sj.action != 0x20001306:
            if best_dlg is None or len(dseq) < len(best_dlg[0]):
                best_dlg = (dseq, C.dump_mutable(jp_gen, gj), sj.action, sj.pos, sj.fvel)
            break

dlg_seq, ch_post_dlg, act_pd, pos_pd, fv_pd = best_dlg
print(f"Stage 4A: Exited JP Toad1 dialog in {len(dlg_seq)}f! (US 108f -> {len(dlg_seq)-108:+d}f!) act={act_pd:#x} pos={[round(x,2) for x in pos_pd]} fv={fv_pd:.2f}", flush=True)

# Stage 4B: Detect EXACT unfreeze frame after Toad1 star-spawn cutscene
C.restore_mutable(jp_gen, gj, ch_post_dlg)
wait_seq = []
for k in range(130):
    ch_here = C.dump_mutable(jp_gen, gj)
    gj.step_game(pads_u[53364])
    if sj.action == 0x04000440:
        print(f"Stage 4B: Star-spawn cutscene ended after {k}f wait!", flush=True)
        break
    C.restore_mutable(jp_gen, gj, ch_here)
    p = GamePad(0, 0, 0)
    gj.step_game(p); wait_seq.append(p)

# Stage 4C: Tech::ToadHmcKnockback (RAW pads_u[53364..53389]) -> HMC pool -> L7A2!
best_full = None
for use_pre_stick in (True, False):
    C.restore_mutable(jp_gen, gj, ch_post_dlg)
    wseq = list(wait_seq)
    if use_pre_stick and len(wseq) > 0:
        wseq[-1] = pads_u[53363]
    for p in wseq: gj.step_game(p)

    kb_seq = []
    for u in range(53364, 53390):
        p = pads_u[u]
        gj.step_game(p); kb_seq.append(p)
        if u in (53364, 53365, 53366, 53368, 53379, 53380, 53388):
            print(f"  KB(pre={use_pre_stick}) u={u} st={sj.stars} act={sj.action:#010x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} vy={sj.vel[1]:.1f} yaw={sj.yaw}", flush=True)

    ch_pool = C.dump_mutable(jp_gen, gj)
    for mash in (False, True):
        C.restore_mutable(jp_gen, gj, ch_pool)
        end_seq = []
        for k in range(250):
            b = (0x8000 if k % 2 == 0 else 0) if mash else 0
            p = GamePad(b, 0, 0)
            gj.step_game(p); end_seq.append(p)
            if sj.level == 7 and sj.area == 2:
                full_pads = list(pads_jp) + grab_seq + pads_j1 + pads_j2 + pads_j3 + clip_toad + dlg_seq + wseq + kb_seq + end_seq
                dur = len(full_pads) - len(pads37)
                if best_full is None or dur < best_full[0]:
                    best_full = (dur, full_pads, sj.stars, sj.rng, use_pre_stick, mash)
                break

if best_full:
    dur, full_pads, st, rng, pre, mash = best_full
    delta = dur - 1283
    out_path = f'{BASE}/runs/old_star_opt/scout-1/v038_opt_subzero.m64'
    C.save_m64(out_path, hdr37, full_pads)
    print(f"\n*** BOOM!! V038 SUB-ZERO L7A2 REACHED!! pre={pre} mash={mash} len={len(full_pads)} dur={dur}f (US 1,283f -> DELTA = {delta:+d}f!!) st={st} rng={rng:#06x} saved -> {out_path} ***", flush=True)
else:
    print("KB did not reach L7A2 yet; inspect KB trace above.")
