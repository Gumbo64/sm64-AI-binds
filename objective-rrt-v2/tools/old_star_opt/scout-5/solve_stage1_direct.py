#!/usr/bin/env python3
"""Exact Stage 1 solver (fixed):
1. Apply proven 1-frame SW Pokey hit pad=(72, 35) at rel=1010 -> ALREADY hits SW Pokey (y11=570.3) AND clears dune (y16=293.4)!
2. Step rel=1011..1013 verbatim (3f, max pull-up already!).
3. Optimize DIRECT (sx, sy) in [-127, 127] over rel=1014..1027 (14 frames, 28 ints!) via bit-exact sim_fly_step CEM
   to match ref_1028's EXACT (x, y, z, fv, fa0, fa1, av0, av1) while keeping y >= 285 on rel=1015..1018!
4. Replay rel=1028..1185 verbatim in JP WASM -> verify c1185=28c, ALL 4 +5c Pokey blue coins (SW, NW, E, SE) at +0f!
"""
import ctypes, json, math, os, random, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-5"))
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
    snap_1010 = None; u_1010 = None
    ref_1028 = None; ref_1185 = None
    while sess.u_idx < 72210:
        sess.step_once()
        rel = sess.u_idx - 71022
        if rel == 1010:
            snap_1010 = jc.dump_mutable(jp_gen, g_jp); u_1010 = sess.u_idx
        if rel == 1028:
            ref_1028 = read_fly_state(sj)
        if rel == 1185:
            ref_1185 = read_fly_state(sj)

    # Apply rel=1010 (72, 35) + rel=1011..1013 verbatim (4 frames total -> lands at rel=1014!)
    jc.restore_mutable(jp_gen, g_jp, snap_1010); sj.refresh_base()
    g_jp.step_game(GamePad(us_pads[u_1010].button, 72, 35))
    for off in (1, 2, 3):
        g_jp.step_game(us_pads[u_1010 + off])
    snap_1014 = jc.dump_mutable(jp_gen, g_jp)
    st_1014 = read_fly_state(sj)
    print(f"At rel=1014 (after SW hit): pos={[round(v,1) for v in st_1014[:3]]} fa0={st_1014[4]} av0={st_1014[6]} fa1={st_1014[5]} av1={st_1014[7]}")

    # Optimize DIRECT (sx, sy) for rel=1014..1027 (N=14 frames -> reaches rel=1028!)
    N = 14
    init_mu = []
    for k in range(N): init_mu.append(float(us_pads[u_1010 + 4 + k].stick_x))
    for k in range(N): init_mu.append(float(us_pads[u_1010 + 4 + k].stick_y))
    # Initialize sy on first 3 frames negative to pull up gently over dune!
    init_mu[N + 0] = -40.0
    init_mu[N + 1] = -20.0
    init_mu[N + 2] = 0.0

    def eval_direct(v):
        s = st_1014
        pen = 0.0
        for k in range(N):
            sx = int(clamp(round(v[k]), -127, 127))
            sy = int(clamp(round(v[N + k]), -127, 127))
            s = sim_fly_step(*s, sx, sy)
            if k <= 4 and s[1] < 292.0:
                pen += (292.0 - s[1]) * 100.0
        d_pos = math.dist(s[:3], ref_1028[:3])
        dfa0 = abs(s[4] - ref_1028[4])
        dfa1 = abs(((s[5] - ref_1028[5] + 32768) % 65536) - 32768)
        dav0 = abs(s[6] - ref_1028[6])
        dav1 = abs(s[7] - ref_1028[7])
        loss = pen + d_pos * 2.0 + (dfa0 + dfa1) * 0.6 + (dav0 + dav1) * 0.8
        return loss, d_pos, dfa0, dfa1, dav0, dav1, pen

    rng = random.Random(99)
    mu = list(init_mu)
    sd = [60.0] * (2 * N)
    best = (1e18, None, None)
    for gen in range(70):
        pop = []
        for _ in range(180):
            cand = [clamp(rng.gauss(mu[j], sd[j]), -127.0, 127.0) for j in range(2 * N)]
            res = eval_direct(cand)
            pop.append((res[0], cand, res))
            if res[0] < best[0]:
                best = (res[0], cand, res)
        pop.sort(key=lambda x: x[0])
        elites = [x[1] for x in pop[:18]]
        for j in range(2 * N):
            mu[j] = sum(e[j] for e in elites) / len(elites)
            sd[j] = max(1.0, math.sqrt(sum((e[j] - mu[j]) ** 2 for e in elites) / len(elites)) * 1.05)

    print(f"CEM best ({time.time()-t0:.1f}s): loss={best[0]:.1f} d_pos={best[2][1]:.1f}u dfa0={best[2][2]} dfa1={best[2][3]} dav0={best[2][4]} dav1={best[2][5]} pen={best[2][6]:.1f}")

    # Verify top 20 in REAL JP WASM through rel=1185!
    base_rem = us_pads[u_1010 + 4 + N : u_1010 + 175] # rel=1028..1184
    winners = []
    for idx, cand in enumerate([best[1]] + [x[1] for x in pop[:19]]):
        jc.restore_mutable(jp_gen, g_jp, snap_1014); sj.refresh_base()
        pads_14 = []
        for k in range(N):
            sx = int(clamp(round(cand[k]), -127, 127))
            sy = int(clamp(round(cand[N + k]), -127, 127))
            btn = us_pads[u_1010 + 4 + k].button
            pads_14.append((btn, sx, sy))
            g_jp.step_game(GamePad(btn, sx, sy))
        d28 = math.dist(sj.pos, ref_1028[:3])
        act28 = sj.action
        for bp in base_rem:
            g_jp.step_game(bp)
        bcs = find_bcs(sj)
        regs = sorted(set(b[0] for b in bcs if b[0] in ("SW", "NW", "E", "SE")))
        d1185 = math.dist(sj.pos, ref_1185[:3])
        if idx < 6 or len(regs) == 4:
            print(f"  WASM #{idx:2d}: @1028 d={d28:.1f} act={hex(act28)} | @1185 c={sj.coins:2d} act={hex(sj.action)} regs={regs} d={d1185:.1f}")
        if len(regs) == 4 and sj.action == 0x10880899:
            winners.append((sj.coins, -d1185, pads_14, bcs, [round(v,1) for v in sj.pos]))

    if winners:
        winners.sort(reverse=True)
        w = winners[0]
        full_18 = [(us_pads[u_1010].button, 72, 35)] + [(us_pads[u_1010+o].button, us_pads[u_1010+o].stick_x, us_pads[u_1010+o].stick_y) for o in (1,2,3)] + w[2]
        out_path = os.path.join(BASE, "runs/old_star_opt/scout-5/v057_stage1_sw_pads.json")
        os.makedirs(os.path.dirname(out_path), exist_ok=True)
        json.dump({
            "rel_start": 1010, "u_start": u_1010,
            "pads_18": full_18, "c1185": w[0], "d1185": -w[1],
            "pos_1185": w[4], "bcs": w[3]
        }, open(out_path, "w"), indent=2)
        print(f"\n*** STAGE 1 SOLVED!! c1185={w[0]}, d1185={-w[1]:.1f}u, ALL 4 POKEY BLUE COINS (+0f)! ***")
        print("  Blue coins at rel=1185:", [(b[0], b[2]) for b in w[3]])
    else:
        print("No 4-BC winner.")

if __name__ == "__main__":
    main()
