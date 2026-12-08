#!/usr/bin/env python3
"""Stage 1 for V057 Method A:
Find a 0f micro-nudge in rel=995..1025 around us_pads so JP:
1. Clips SW Pokey head (-5366, 541, 3108) at rel=1011 (act=101 -> spawns +5c SW blue coin at rel=1022!)
2. Re-converges cleanly back onto 7310M by rel=1026..1030 so verbatim us_pads for rel=1026..1185
   STILL triggers NW Pokey blue coin (rel=1041) AND collects all 4 sky red coins + 4 pillar coins (c1185 == 28)!
Result: ALL FOUR +5c Pokey blue coins (SW, NW, E, SE = +20c!) alive on the desert floor at rel=1185 with +0f!
"""
import ctypes, json, math, os, random, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def clamp(v, lo, hi): return lo if v < lo else (hi if v > hi else v)

def approach_s32(cur, tgt, inc, dec):
    if cur < tgt:
        cur += inc
        if cur > tgt: cur = tgt
    else:
        cur -= dec
        if cur < tgt: cur = tgt
    return cur

def sim_fly_step(x, y, z, fv, fa0, fa1, av0, av1, raw_sx, raw_sy):
    """Exact single-frame step of update_flying() + perform_air_step() (unobstructed)."""
    sx = raw_sx + 6 if raw_sx <= -8 else (raw_sx - 6 if raw_sx >= 8 else 0)
    sy = raw_sy + 6 if raw_sy <= -8 else (raw_sy - 6 if raw_sy >= 8 else 0)
    mag = math.hypot(sx, sy)
    if mag > 64.0:
        sx = sx * (64.0 / mag)
        sy = sy * (64.0 / mag)

    tpv = -int(sy * (fv / 5.0))
    if tpv > 0:
        if av0 < 0:
            av0 += 0x40
            if av0 > 0x20: av0 = 0x20
        else:
            av0 = approach_s32(av0, tpv, 0x20, 0x40)
    elif tpv < 0:
        if av0 > 0:
            av0 -= 0x40
            if av0 < -0x20: av0 = -0x20
        else:
            av0 = approach_s32(av0, tpv, 0x40, 0x20)
    else:
        av0 = approach_s32(av0, 0, 0x40, 0x40)

    tyv = -int(sx * (fv / 4.0))
    if tyv > 0:
        if av1 < 0:
            av1 += 0x40
            if av1 > 0x10: av1 = 0x10
        else:
            av1 = approach_s32(av1, tyv, 0x10, 0x20)
    elif tyv < 0:
        if av1 > 0:
            av1 -= 0x40
            if av1 < -0x10: av1 = -0x10
        else:
            av1 = approach_s32(av1, tyv, 0x20, 0x10)
    else:
        av1 = approach_s32(av1, 0, 0x40, 0x40)

    fa1 = ((fa1 + av1 + 32768) % 65536) - 32768
    fv = max(0.0, fv - (2.0 * (fa0 / 16384.0) + 0.1) - 0.5 * (1.0 - math.cos(av1 * math.pi / 32768.0)))
    if fv > 16.0:
        fa0 = fa0 + int((fv - 32.0) * 6.0)
    fa0 = max(-0x2AAA, min(0x2AAA, fa0 + av0))

    r0 = fa0 * math.pi / 32768.0
    r1 = fa1 * math.pi / 32768.0
    vx = fv * math.cos(r0) * math.sin(r1)
    vy = fv * math.sin(r0)
    vz = fv * math.cos(r0) * math.cos(r1)
    return x + vx, y + vy, z + vz, fv, fa0, fa1, av0, av1

def read_fly_state(sj):
    b = sj.base; m = sj.A["gMarioStates"]
    x, y, z = sj.pos
    fv = jc.read_f32(b, m + jc.MARIO_forwardVel)
    fa0 = jc.read_i16(b, m + jc.MARIO_faceAngle)
    fa1 = jc.read_i16(b, m + jc.MARIO_faceAngle + 2)
    av0 = jc.read_i16(b, m + 50)
    av1 = jc.read_i16(b, m + 52)
    return (x, y, z, fv, fa0, fa1, av0, av1)

def find_bcs(sj):
    sj.refresh_base()
    raw = ctypes.string_at(sj.base + jc.JP["gObjectPool"], 240 * jc.OBJECT_SIZE)
    out = []
    for i in range(240):
        off = i * jc.OBJECT_SIZE
        if not (struct.unpack_from("<H", raw, off + jc.OBJ_activeFlags)[0] & 1): continue
        if struct.unpack_from("<I", raw, off + jc.OBJ_behavior)[0] != 0x007f5380: continue
        x, y, z = struct.unpack_from("<fff", raw, off + jc.OBJ_oPosX)
        if abs(y - 768.0) < 15.0 or (abs(x + 5920.0) < 30.0 and -1300 < z < -500) or abs(y - 1200.0) < 15.0:
            continue
        if x < -2000 and z > 0: reg = "SW"
        elif x < -2000 and z <= 0: reg = "NW"
        elif x > 2000 and z < 2000: reg = "E"
        elif x > 2000 and z >= 2000 and y < 300: reg = "SE"
        else: reg = f"O({int(x)},{int(y)},{int(z)})"
        out.append((reg, i, (round(x,1), round(y,1), round(z,1))))
    return out

def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, jp_v56 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(71022): g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in jp_v56: g_jp.step_game(p)

    sess = jc.LockstepSession(g_us, 71022, g_jp, us_pads, jp_pads_out=list(jp_v56), prev_jp_btn=0, jp_gen=jp_gen)
    snap_992 = None
    st_992 = None
    st_1026 = None
    st_1185 = None
    u_992 = None
    while sess.u_idx < 72210:
        sess.step_once()
        rel = sess.u_idx - 71022
        if rel == 992:
            snap_992 = jc.dump_mutable(jp_gen, g_jp)
            st_992 = read_fly_state(sj)
            u_992 = sess.u_idx
        if rel == 1026:
            st_1026 = read_fly_state(sj)
        if rel == 1185:
            st_1185 = read_fly_state(sj)

    # 1. Verify sim_fly_step accuracy over 34 frames (rel=992..1026)!
    s = st_992
    for k in range(34):
        bp = us_pads[u_992 + k]
        s = sim_fly_step(*s, bp.stick_x, bp.stick_y)
    err_pos = math.dist(s[:3], st_1026[:3])
    print(f"sim_fly_step 34f accuracy (rel=992..1026): pos_err={err_pos:.2f}u, dfa0={s[4]-st_1026[4]}, dfa1={s[5]-st_1026[5]}, dav0={s[6]-st_1026[6]}, dav1={s[7]-st_1026[7]}")

    # 2. Pure-Python fast CEM / random-search over 34 frames (rel=992..1025) parameterized by 8 control points (dsx, dsy)!
    # Target: at k=19 (rel=1011), pos close to SW Pokey head (-5366, 541, 3108) (within <80u!),
    #         AND at k=34 (rel=1026), exact state match to st_1026!
    base_34 = [(us_pads[u_992 + k].stick_x, us_pads[u_992 + k].stick_y) for k in range(34)]
    sw_tgt = (-5366.0, 541.0, 3108.0)

    def eval_ctrl(params):
        # params: 12 floats = 6 knots for dsx, 6 knots for dsy across k=0..33
        s = st_992
        d_sw_min = 1e9
        for k in range(34):
            t = k / 33.0 * 5.0
            i0 = min(4, int(t))
            frac = t - i0
            dsx = params[i0] * (1 - frac) + params[i0 + 1] * frac
            dsy = params[6 + i0] * (1 - frac) + params[6 + i0 + 1] * frac
            sx = int(clamp(round(base_34[k][0] + dsx), -127, 127))
            sy = int(clamp(round(base_34[k][1] + dsy), -127, 127))
            s = sim_fly_step(*s, sx, sy)
            if 17 <= k <= 21:
                d_sw = math.dist(s[:3], sw_tgt)
                if d_sw < d_sw_min: d_sw_min = d_sw
        d_end = math.dist(s[:3], st_1026[:3])
        dfa0 = abs(s[4] - st_1026[4])
        dfa1 = abs(((s[5] - st_1026[5] + 32768) % 65536) - 32768)
        dav0 = abs(s[6] - st_1026[6])
        dav1 = abs(s[7] - st_1026[7])
        # Heavy weight on hitting SW head (<30u) FIRST, then exact end-state match!
        loss = max(0.0, d_sw_min - 20.0) * 60.0 + d_end * 1.2 + (dfa0 + dfa1) * 0.25 + (dav0 + dav1) * 0.35
        return loss, d_sw_min, d_end, dfa0, dfa1

    rng = random.Random(123)
    mu = [0.0] * 12
    sd = [65.0] * 12
    best_p = (1e18, None)
    for gen in range(45):
        pop = []
        for _ in range(160):
            cand = [clamp(rng.gauss(mu[j], sd[j]), -127.0, 127.0) for j in range(12)]
            res = eval_ctrl(cand)
            pop.append((res[0], cand, res))
            if res[0] < best_p[0]:
                best_p = (res[0], cand, res)
        pop.sort(key=lambda x: x[0])
        elites = [x[1] for x in pop[:16]]
        for j in range(12):
            mu[j] = sum(e[j] for e in elites) / len(elites)
            sd[j] = max(1.5, math.sqrt(sum((e[j] - mu[j]) ** 2 for e in elites) / len(elites)) * 1.05)

    print(f"Pure-Python CEM best ({time.time()-t0:.2f}s): loss={best_p[0]:.1f} d_sw={best_p[2][1]:.1f}u d_end={best_p[2][2]:.1f}u dfa0={best_p[2][3]} dfa1={best_p[2][4]}")

    # 3. Test top elites + slight perturbations in REAL JP WASM through rel=1185!
    base_193 = us_pads[u_992 : u_992 + 193] # rel=992..1184
    winners = []
    # Also test a small grid of scale/jitter around best_p[1] in real JP WASM!
    cands = [best_p[1]] + [x[1] for x in pop[:15]]
    for idx_c, params in enumerate(cands):
        jc.restore_mutable(jp_gen, g_jp, snap_992); sj.refresh_base()
        pads_34 = []
        for k in range(34):
            t = k / 33.0 * 5.0
            i0 = min(4, int(t))
            frac = t - i0
            dsx = params[i0] * (1 - frac) + params[i0 + 1] * frac
            dsy = params[6 + i0] * (1 - frac) + params[6 + i0 + 1] * frac
            sx = int(clamp(round(base_34[k][0] + dsx), -127, 127))
            sy = int(clamp(round(base_34[k][1] + dsy), -127, 127))
            pads_34.append((base_193[k].button, sx, sy))
            g_jp.step_game(GamePad(base_193[k].button, sx, sy))
        d1026 = math.dist(sj.pos, st_1026[:3])
        # Finish rel=1026..1185 verbatim
        for k in range(34, 193):
            g_jp.step_game(base_193[k])
        bcs = find_bcs(sj)
        regs = sorted(set(b[0] for b in bcs if b[0] in ("SW", "NW", "E", "SE")))
        d1185 = math.dist(sj.pos, st_1185[:3])
        print(f"  WASM cand #{idx_c:2d}: c1185={sj.coins:2d} act={hex(sj.action)} regs={regs} d1026={d1026:.1f}u d1185={d1185:.1f}u bcs={[(b[0], b[2]) for b in bcs]}")
        if len(regs) == 4 and sj.action == 0x10880899:
            winners.append((sj.coins, -d1185, pads_34, bcs))

    if winners:
        winners.sort(reverse=True)
        w = winners[0]
        out_path = os.path.join(BASE, "runs/old_star_opt/scout-5/v057_stage1_sw_pads.json")
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        json.dump({"rel_start": 992, "u_start": u_992, "pads_34": w[2], "c1185": w[0], "d1185": -w[1], "bcs": w[3]}, open(out_path, "w"), indent=2)
        print(f"\nSAVED STAGE 1 WINNER -> {out_path} (c1185={w[0]}, d1185={-w[1]:.1f}u, ALL 4 POKEY BLUE COINS!)")
    else:
        print("\nNo 4-BC winner yet.")

if __name__ == "__main__":
    main()
