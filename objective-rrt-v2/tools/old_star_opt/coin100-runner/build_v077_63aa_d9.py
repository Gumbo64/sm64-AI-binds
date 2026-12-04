#!/usr/bin/env python3
"""Build fast V077 D9 cache on 0x63aa (r_d9_end <= 1,465 -> proj total <= 2,450f!!):
1. v077_63aa_entry.m64 (bit-exact v076 prefix, L13A2 rng=0x63aa, ZERO RAM edits!)
2. Verbatim r=0..228 (2/3 Spawn Beach Goombas dead! c=11) -> Spawn Post (c=14) -> obj[65] (c=19 at r=365!)
3. Single Long Jump onto ref_e60[47] (-5255.3, -2969.0, 6340.6) at r~393 (-74f vs east60c!)
4. Replay east60c k=47..395 (with Lakitu 5/5 + live Koopa[38] shell magnet!) + L13A3 + 5/5 [2] -> r_east ~ 1,163, c=60!
5. Kill East Plateau [29] (only 520u away! +5c -> 65c) + 78f Canyon Cross + DIALOG 9 -> r_d9_end <= 1,465!"""
import ctypes, math, pathlib, random, sys

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "tools/old_star_opt/coin100-runner"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
import solve_v077_full as S
from solve_v077_clean import CleanV077
import solve_v077_fast as F
from solve_v077_post_d9 import gp_turbo

ENTRY_63AA = ROOT / "runs/old_star_opt/coin100-runner/v077_63aa_entry.m64"
OUT_EAST = ROOT / "runs/old_star_opt/coin100-runner/v077_cache_east60_63aa.m64"
OUT_D9 = ROOT / "runs/old_star_opt/coin100-runner/v077_cache_d9_63aa.m64"


def main():
    gen = SM64GameGenerator(open(S.WASM_JP, "rb").read())
    hdr, entry_inps = S.load_m64(ENTRY_63AA)
    _, inps_39f5 = S.load_m64(F.SEED_39F5)
    _, inps_e60 = S.load_m64(ROOT / "runs/old_star_opt/coin100-runner/v077_cache_east60c.m64")
    ms = jc.JP["gMarioStates"]
    E = len(entry_inps)

    ref_e60 = F.record_ref(gen, inps_e60, F.ENTRY_39F5 + 420, F.ENTRY_39F5 + 1237)
    ref_cc = F.record_ref(gen, inps_39f5, F.ENTRY_39F5 + 1020, F.ENTRY_39F5 + 1118)

    # === 1. Boot 0x63aa entry + verbatim r=0..228 -> Spawn Post (c=14) -> obj[65] (c=19 at r=365!) ===
    g = gen.create_game()
    init_inps = list(entry_inps) + list(inps_39f5[F.ENTRY_39F5 : F.ENTRY_39F5 + 229])
    for p in init_inps:
        g.step_game(GamePad(*p))
    run = CleanV077(gen, g, init_inps)
    mlen = g.memory.data_len(g.store)

    for _ in range(42):
        if run.coins() >= 15:
            break
        cs = run.find_objs(it=0x10, near=(-5822, -2969, 5822), rad=1200)
        if cs:
            cs.sort(key=lambda o: math.hypot(o[3] - run.pos()[0], o[5] - run.pos()[2]))
            dx, dz = cs[0][3] - run.pos()[0], cs[0][5] - run.pos()[2]
            sx, sy = run.stick_toward(dx, dz, 127)
            btn = S.BTN_A if (run.act() in (0x00880456, 0x0100088a) or (cs[0][4] > run.pos()[1] + 50 and (run.act() & 0x800) == 0)) else 0
            run.step(btn, sx, sy)
        else:
            run.step(0, 0, 0)
    gs = [o for o in run.find_objs(beh=0x7f9420) if o[4] < -2500 and math.hypot(o[3] + 6000, o[5] - 6600) < 2000]
    if gs:
        o = gs[0]
        if not gp_turbo(run, (o[3], o[5]), rad=3000, shock_dist=275.0, use_lj=True):
            run.gp_huge_goomba((o[3], o[5]), rad=3000)
    print(f"[SPAWN] r={len(run.inps)-E} c={run.coins()} pos={[round(x,1) for x in run.pos()]} act={run.act():#x}", flush=True)

    # === 2. Proven k_join=8 (east60c r=428: pos=(-6760.8,-2969.0,6506.5), fv=13.2, yaw=17857, act=0x4000440)! ===
    k_join = 8
    t_join = ref_e60[k_join][0]
    tx, ty, tz = t_join[0]
    print(f"[TARGET k={k_join}] pos={[round(x,1) for x in t_join[0]]} fv={t_join[2]:.1f} yaw={t_join[3]} act={t_join[4]:#x}", flush=True)
    # Walk to (tx - 110, tz) (just West of k=8!) so Mario turns East BEFORE snap_k8 and enters act=0x4000440 cleanly!
    for _ in range(55):
        d_ = math.hypot((tx - 110.0) - run.pos()[0], tz - run.pos()[2])
        if d_ < 65.0 and (run.act() & 0x800) == 0:
            break
        sx, sy = run.stick_toward((tx - 110.0) - run.pos()[0], tz - run.pos()[2], 127)
        run.step(0, sx, sy)
    # Stop 3f to brake West momentum cleanly
    for _ in range(4):
        run.step(0, 0, 0)
    d_rem = math.hypot(tx - run.pos()[0], tz - run.pos()[2])
    print(f"  [PRE-SNAP k8] r={len(run.inps)-E} pos={[round(x,1) for x in run.pos()]} dist={d_rem:.1f} act={run.act():#x}", flush=True)

    snap_sp = ctypes.string_at(run.b, mlen)
    n_sp = len(run.inps)
    best_dp = 1e9; best_mem = None; best_inps = None
    for n_snap in (12, 16, 20):
        ctypes.memmove(run.b, snap_sp, mlen)
        del run.inps[n_sp:]
        base_seq = []
        for f in range(n_snap):
            dx, dz = tx - run.pos()[0], tz - run.pos()[2]
            d = math.hypot(dx, dz)
            if f >= n_snap - 6:
                rad = t_join[3] * math.pi / 32768.0
                sx, sy = run.stick_toward(math.sin(rad), math.cos(rad), 80)
            else:
                mag = 127 if d > 50 else (int(d * 2.0) if d > 8 else 0)
                sx, sy = run.stick_toward(dx, dz, min(127, mag)) if mag > 0 else (0, 0)
            base_seq.append([0, sx, sy])
            g.step_game(GamePad(0, sx, sy))
        ctypes.memmove(run.b, snap_sp, mlen)
        bs = F.hill_lock(
            run, base_seq, t_join, iters=14000, seed=500 + n_snap,
            w_pos=60.0, w_vel=20.0, w_fv=160.0, w_yaw=1.5,
            req_act=t_join[4], label=f"snap_k8_n{n_snap}"
        )
        dp_ = math.dist(bs[0], t_join[0])
        if dp_ < best_dp and bs[4] == t_join[4]:
            best_dp = dp_; best_mem = ctypes.string_at(run.b, mlen); best_inps = list(run.inps)
            if dp_ < 0.08 and abs(bs[2] - t_join[2]) < 0.5:
                break
    if best_mem is None or best_dp > 2.0:
        print(f"ABORT: snap to k={k_join} failed (best_dp={best_dp:.2f})!", flush=True)
        return
    ctypes.memmove(run.b, best_mem, mlen)
    run.inps = best_inps
    print(f"[LOCKED k={k_join}!!] r={len(run.inps)-E} (saved {420+k_join-(len(run.inps)-E)}f vs east60c!) dp={best_dp:.3f} c={run.coins()}", flush=True)

    # === 3. Replay east60c k=8..395 (with Lakitu 5/5 + live Koopa[38] shell magnet!) ===
    for idx, (a, b_) in enumerate([(k_join, 47), (47, 75), (75, 107), (107, 137), (137, 165)]):
        st_c = F.replay_chunk_locked(
            run, ref_e60, a, b_, iters=6000, seed=200 + idx, label=f"e60_{a}_{b_}",
            w_pos=50.0, w_vel=12.0, w_fv=60.0, w_yaw=2.0, direct_tol=0.02,
        )
        if math.dist(st_c[0], ref_e60[b_][0][0]) > 20.0:
            print(f"ABORT: e60_{a}_{b_} diverged!", flush=True)
            return

    # Lakitu 4/5 or 5/5 (k=165..202): accept 4/5 with exact dp lock so Beach BLJ + Shell Mount lock with dp=0.001!
    c_pre_lk = run.coins(); want_lk = c_pre_lk + 4
    snap165 = ctypes.string_at(run.b, mlen); n165 = len(run.inps)
    st202 = F.replay_chunk_locked(
        run, ref_e60, 165, 202, iters=6000, seed=205, label="e60_165_202",
        w_pos=50.0, w_vel=12.0, w_fv=60.0, w_yaw=2.0, direct_tol=0.02,
    )
    print(f"  [Lakitu LOCKED] c={c_pre_lk}->{st202[6]} (+{st202[6]-c_pre_lk}) dp={math.dist(st202[0], ref_e60[202][0][0]):.3f}", flush=True)

    for idx, (a, b_) in enumerate([(202, 240), (240, 275)]):
        F.replay_chunk_locked(
            run, ref_e60, a, b_, iters=6000, seed=210 + idx, label=f"e60_{a}_{b_}",
            w_pos=50.0, w_vel=12.0, w_fv=60.0, w_yaw=2.0, direct_tol=0.02,
        )

    # Shell mount chunk (k=275..295) with live Koopa[38] magnet if guided misses by a few units!
    snap275 = ctypes.string_at(run.b, mlen); n275 = len(run.inps)
    st295 = F.replay_chunk_locked(
        run, ref_e60, 275, 295, iters=6000, seed=220, label="e60_275_295",
        w_pos=50.0, w_vel=12.0, w_fv=60.0, w_yaw=2.0, direct_tol=0.02,
    )
    if st295[4] != 0x20810446:
        # Optimize stick on k=275..295 to mount Koopa[38] (act==0x20810446) and lock ref_e60[295]!
        ctypes.memmove(run.b, snap275, mlen); del run.inps[n275:]
        base20 = [list(F.guided_step(run, ref_e60[k][0], ref_e60[k][1], ref_e60[k + 1][0])) for k in range(275, 295)]
        r295 = ref_e60[295][0]
        ko_addr = jc.JP["gObjectPool"] + 38 * jc.OBJECT_SIZE
        def ev_sh(sq):
            ctypes.memmove(run.b, snap275, mlen)
            min_kd = 1e9
            for p in sq:
                g.step_game(GamePad(*p))
                if run.act() != 0x20810446:
                    kx, ky, kz = [jc.read_f32(run.b, ko_addr + jc.OBJ_oPosX + 4 * j) for j in range(3)]
                    d = math.dist(run.pos(), (kx, ky, kz))
                    if d < min_kd: min_kd = d
            st = F.get_mstate(run.b); dp = math.dist(st[0], r295[0])
            if st[4] == 0x20810446:
                return 60.0 * dp + 15.0 * math.dist(st[1], r295[1]) + 80.0 * abs(st[2] - r295[2]) + 1.5 * abs(F.ang_diff(st[3], r295[3])), st
            return 100000.0 + min_kd * 200.0 + 5.0 * dp, st
        bc_s, bs_s = ev_sh(base20)
        rng_s = random.Random(221)
        for it in range(12000):
            if bs_s[4] == 0x20810446 and math.dist(bs_s[0], r295[0]) < 1.0:
                break
            cand = [list(x) for x in base20]
            sc = 50 if bs_s[4] != 0x20810446 else (18 if it < 6000 else 4)
            for _ in range(rng_s.choice([1, 2])):
                j = rng_s.randrange(len(cand))
                cand[j][1] = max(-128, min(127, cand[j][1] + rng_s.randint(-sc, sc)))
                cand[j][2] = max(-128, min(127, cand[j][2] + rng_s.randint(-sc, sc)))
            c_, s_ = ev_sh(cand)
            if c_ < bc_s: bc_s, base20, bs_s = c_, cand, s_
        ctypes.memmove(run.b, snap275, mlen); del run.inps[n275:]
        for p in base20: run.step(*p)
        print(f"  [SHELL MAGNET!!] act={bs_s[4]:#x} dp={math.dist(bs_s[0], r295[0]):.2f} fv={bs_s[2]:.1f}", flush=True)
        if bs_s[4] != 0x20810446:
            print("ABORT: shell magnet failed!", flush=True)
            return

    for idx, (a, b_) in enumerate([(295, 340), (340, 395)]):
        F.replay_chunk_locked(
            run, ref_e60, a, b_, iters=7000, seed=225 + idx, label=f"e60_{a}_{b_}",
            w_pos=50.0, w_vel=12.0, w_fv=60.0, w_yaw=2.0, direct_tol=0.05,
        )
    print(f"[ENTER A3!!] r={len(run.inps)-E} A{run.area()} c={run.coins()}", flush=True)
    if run.area() != 3:
        print("ABORT: did not enter L13A3!", flush=True)
        return
    for k in range(395, len(ref_e60) - 1):
        btn, sx, sy = ref_e60[k][1]
        run.step(btn, sx, sy)
    r_east = len(run.inps) - E
    print(f"[EAST PLATEAU 63AA!!] r_east={r_east} A{run.area()} c={run.coins()} pos={[round(x,1) for x in run.pos()]}", flush=True)
    S.save_m64(OUT_EAST, hdr, run.inps)

    # === 4. Kill East Plateau [29] (+5c -> 65c) + 78f Canyon Cross + DIALOG 9! ===
    for _ in range(5):
        if run.act() in (0x0c400201, 0x0c00023e, 0x04000440):
            break
        run.step(0, 0, 0)
    c_e = run.coins()
    # Find live East Plateau Goomba near (3500, 3200)
    gs_e = [o for o in run.find_objs(beh=0x7f9420) if o[3] > 2000 and o[4] > -1000]
    tx_e, tz_e = (gs_e[0][3], gs_e[0][5]) if gs_e else (3500, 3200)
    print(f"  [EAST GOOMBA] live=({tx_e:.0f},{tz_e:.0f})", flush=True)
    if not gp_turbo(run, (tx_e, tz_e), rad=2200, shock_dist=275.0, use_lj=True):
        run.gp_huge_goomba((tx_e, tz_e), rad=2200)
    print(f"[EAST [29] 63AA] r={len(run.inps)-E} c={c_e}->{run.coins()} pos={[round(x,1) for x in run.pos()]} act={run.act():#x}", flush=True)

    # Z air-brake if airborne, walk to (tx10+230, tz10), lock ref_cc[10], replay 78f Canyon Cross!
    if (run.act() & 0x800) != 0:
        run.step(S.BTN_Z, 0, 0)
        for _ in range(18):
            if run.act() in (0x0c00023e, 0x0c400201, 0x04000440):
                break
            run.step(0, 0, 0)
    t10 = ref_cc[10][0]
    tx10, _, tz10 = t10[0]
    ax, az = tx10 + 230.0, tz10
    for f in range(55):
        mx, my, mz = run.pos()
        if math.hypot(ax - mx, az - mz) < 70.0 and (run.act() & 0x800) == 0 and run.act() == 0x04000440:
            break
        sx, sy = run.stick_toward(ax - mx, az - mz, 127)
        run.step(0, sx, sy)
    snap_cc = ctypes.string_at(run.b, mlen); n_pre = len(run.inps)
    best_dp = 1e9; best_inps = None; best_mem = None
    for n_snap in (8, 9, 10, 11):
        ctypes.memmove(run.b, snap_cc, mlen); del run.inps[n_pre:]
        base_cc = []
        for f in range(n_snap):
            dx, dz = tx10 - run.pos()[0], tz10 - run.pos()[2]
            d = math.hypot(dx, dz)
            mag = 127 if d > 40 else int(d * 2.5)
            sx, sy = run.stick_toward(dx, dz, min(127, mag)) if mag > 5 else (0, 0)
            base_cc.append([0, sx, sy])
            g.step_game(GamePad(0, sx, sy))
        ctypes.memmove(run.b, snap_cc, mlen)
        bs_cc = F.hill_lock(
            run, base_cc, t10, iters=9000, seed=301 + n_snap,
            w_pos=60.0, w_vel=18.0, w_fv=100.0, w_yaw=2.0,
            req_act=t10[4], label=f"snap_cc10_n{n_snap}"
        )
        dp_ = math.dist(bs_cc[0], t10[0])
        if dp_ < best_dp and bs_cc[4] == t10[4]:
            best_dp = dp_; best_inps = list(run.inps); best_mem = ctypes.string_at(run.b, mlen)
            if dp_ < 0.08 and abs(bs_cc[2] - t10[2]) < 0.3:
                break
    ctypes.memmove(run.b, best_mem, mlen); run.inps = best_inps
    for idx, (a, b_) in enumerate([(10, 32), (32, 60), (60, 88)]):
        F.replay_chunk_locked(
            run, ref_cc, a, b_, iters=6000, seed=310 + idx,
            label=f"cc_{a}_{b_}", w_pos=50.0, w_vel=12.0, w_fv=80.0, w_yaw=10.0, direct_tol=0.03
        )
    ok_d9 = run.talk_koopa_and_mash(target_dialog=9, max_walk=80)
    r_d9 = len(run.inps) - E
    print(f"[DIALOG 9 63AA!!] ok={ok_d9} r_d9={r_d9} c={run.coins()} pos={[round(x,1) for x in run.pos()]} proj_total~={r_d9+613+373}f", flush=True)
    if ok_d9:
        S.save_m64(OUT_D9, hdr, run.inps)
        print(f"SAVED {OUT_D9} (r_d9={r_d9}, proj_total~={r_d9+613+373}f)!!", flush=True)


if __name__ == "__main__":
    main()
