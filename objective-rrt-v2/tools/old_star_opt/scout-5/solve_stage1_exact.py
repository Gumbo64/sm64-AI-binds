#!/usr/bin/env python3
"""Exact Stage 1 solver (rel=1002..1027):
Drop y by ~3u at rel=1011 (572.0 -> <=570.0 to clip SW Pokey head -5366,541,3108!)
WHILE ALREADY PITCHING UP so y >= ref_ys[rel] across the rel=1015..1020 sand dune,
and re-converge EXACTLY onto ref_1028 so verbatim rel=1028..1185 hits NW Pokey + all 4 red + 4 pillar coins (c1185=28, ALL 4 BLUE COINS)!
"""
import ctypes, json, math, os, random, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
from solve_stage1_sw_pokey import clamp, sim_fly_step, read_fly_state, find_bcs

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
    snap_1001 = None; u_1001 = None
    ref_1028 = None; ref_1185 = None
    ref_ys = {}
    while sess.u_idx < 72210:
        sess.step_once()
        rel = sess.u_idx - 71022
        if rel == 995:
            snap_1001 = jc.dump_mutable(jp_gen, g_jp); u_1001 = sess.u_idx
            st_1001 = read_fly_state(sj)
        if 1012 <= rel <= 1028:
            ref_ys[rel] = sj.pos[1]
        if rel == 1028:
            ref_1028 = read_fly_state(sj)
        if rel == 1185:
            ref_1185 = read_fly_state(sj)

    # Window: rel=995..1027 (N=33 frames). rel=1011 is after k=15 (16 steps from rel=995).
    N = 33
    base_N = [(us_pads[u_1001 + k].stick_x, us_pads[u_1001 + k].stick_y) for k in range(N)]

    def eval_pads(params):
        s = st_1001
        pen_sw = 0.0
        pen_dune = 0.0
        y11 = 999.0; dxz11 = 999.0
        for k in range(N):
            sx = int(clamp(round(base_N[k][0] + params[k]), -127, 127))
            sy = int(clamp(round(base_N[k][1] + params[N + k]), -127, 127))
            s = sim_fly_step(*s, sx, sy)
            rel = 996 + k
            if rel == 1011:
                # SW Pokey head is at (-5366, 541, 3108): hitbox radius 157u, top 571.0, bottom 511.0!
                y11 = s[1]
                dxz11 = math.hypot(s[0] - (-5366.0), s[2] - 3108.0)
                if y11 > 565.0: pen_sw += (y11 - 565.0) * 150.0
                if y11 < 530.0: pen_sw += (530.0 - y11) * 80.0
                if dxz11 > 135.0: pen_sw += (dxz11 - 135.0) * 80.0
            if 1014 <= rel <= 1022:
                # NEVER dip below ref_ys[rel] + 5.0 over the dune!
                if s[1] < ref_ys[rel] + 5.0:
                    pen_dune += (ref_ys[rel] + 5.0 - s[1]) * 80.0
        d_pos = math.dist(s[:3], ref_1028[:3])
        dfa0 = abs(s[4] - ref_1028[4])
        dfa1 = abs(((s[5] - ref_1028[5] + 32768) % 65536) - 32768)
        dav0 = abs(s[6] - ref_1028[6])
        dav1 = abs(s[7] - ref_1028[7])
        loss = pen_sw + pen_dune + d_pos * 1.5 + (dfa0 + dfa1) * 0.4 + (dav0 + dav1) * 0.5
        return loss, y11, dxz11, d_pos, dfa0, dfa1, pen_dune

    rng = random.Random(2026)
    # Parameterize with 10 knots for dsx and 10 knots for dsy (smooth, fast convergence!)
    K = 10
    def decode(knots):
        out = [0.0] * (2 * N)
        for k in range(N):
            t = k / (N - 1) * (K - 1)
            i0 = min(K - 2, int(t))
            f = t - i0
            out[k] = knots[i0] * (1 - f) + knots[i0 + 1] * f
            out[N + k] = knots[K + i0] * (1 - f) + knots[K + i0 + 1] * f
        return out

    mu = [0.0] * (2 * K)
    sd = [50.0] * (2 * K)
    best = (1e18, None, None)
    for gen in range(60):
        pop = []
        for _ in range(200):
            kn = [clamp(rng.gauss(mu[j], sd[j]), -127.0, 127.0) for j in range(2 * K)]
            res = eval_pads(decode(kn))
            pop.append((res[0], kn, res))
            if res[0] < best[0]:
                best = (res[0], kn, res)
        pop.sort(key=lambda x: x[0])
        elites = [x[1] for x in pop[:20]]
        for j in range(2 * K):
            mu[j] = sum(e[j] for e in elites) / len(elites)
            sd[j] = max(1.0, math.sqrt(sum((e[j] - mu[j]) ** 2 for e in elites) / len(elites)) * 1.05)

    print(f"CEM best ({time.time()-t0:.1f}s): loss={best[0]:.1f} y11={best[2][1]:.1f} dxz11={best[2][2]:.1f} d_pos={best[2][3]:.1f}u dfa0={best[2][4]} dfa1={best[2][5]} pen_dune={best[2][6]:.1f}")

    base_rem = us_pads[u_1001 + N : u_1001 + 190] # rel=1028..1184
    winners = []
    for idx, kn in enumerate([best[1]] + [x[1] for x in pop[:19]]):
        params = decode(kn)
        jc.restore_mutable(jp_gen, g_jp, snap_1001); sj.refresh_base()
        pads_N = []
        for k in range(N):
            sx = int(clamp(round(base_N[k][0] + params[k]), -127, 127))
            sy = int(clamp(round(base_N[k][1] + params[N + k]), -127, 127))
            btn = us_pads[u_1001 + k].button
            pads_N.append((btn, sx, sy))
            g_jp.step_game(GamePad(btn, sx, sy))
        d28 = math.dist(sj.pos, ref_1028[:3])
        act28 = sj.action
        for bp in base_rem:
            g_jp.step_game(bp)
        bcs = find_bcs(sj)
        regs = sorted(set(b[0] for b in bcs if b[0] in ("SW", "NW", "E", "SE")))
        d1185 = math.dist(sj.pos, ref_1185[:3])
        if idx < 8 or len(regs) == 4:
            print(f"  WASM #{idx:2d}: @1028 d={d28:.1f} act={hex(act28)} | @1185 c={sj.coins:2d} act={hex(sj.action)} regs={regs} d={d1185:.1f}")
        if len(regs) == 4 and sj.action == 0x10880899:
            winners.append((sj.coins, -d1185, pads_N, bcs, [round(v,1) for v in sj.pos]))

    if winners:
        winners.sort(reverse=True)
        w = winners[0]
        out_path = os.path.join(BASE, "runs/old_star_opt/scout-5/v057_stage1_sw_pads.json")
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        json.dump({
            "rel_start": 995, "u_start": u_1001,
            "pads_N": w[2], "c1185": w[0], "d1185": -w[1],
            "pos_1185": w[4], "bcs": w[3]
        }, open(out_path, "w"), indent=2)
        print(f"\n*** STAGE 1 SOLVED!! c1185={w[0]}, d1185={-w[1]:.1f}u, ALL 4 POKEY BLUE COINS (+0f)! Saved -> {out_path} ***")
        print("  Blue coins at rel=1185:", [(b[0], b[2]) for b in w[3]])
    else:
        print("No 4-BC winner.")

if __name__ == "__main__":
    main()
