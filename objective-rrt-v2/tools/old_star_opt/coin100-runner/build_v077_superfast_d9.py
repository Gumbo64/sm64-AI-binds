#!/usr/bin/env python3
"""Build superfast V077 D9 cache (r_d9_end <= 1465, c=66 -> proj total <= 2450f!):
1. Spawn Beach r=229 -> Coin 114 (c=10) -> gp_turbo [65] & [66] (c=20 by r<=330!)
2. Replay east60c Beach BLJ + 5/5 Lakitu + 2/2 Canyon + Koopa[38] live shell mount + L13A3 + 5/5 [2] -> r_east <= 1160, c=61!
3. gp_turbo [29] (+5c -> 66c) -> 78f US/JP Canyon Cross (w_yaw=10 direct to Koopa) -> DIALOG 9 (r_d9_end <= 1465)!"""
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

OUT_EAST = ROOT / "runs/old_star_opt/coin100-runner/v077_cache_east61_sf.m64"
OUT_D9 = ROOT / "runs/old_star_opt/coin100-runner/v077_cache_d9_sf.m64"


def main():
    gen = SM64GameGenerator(open(S.WASM_JP, "rb").read())
    hdr, inps_39f5 = S.load_m64(F.SEED_39F5)
    _, inps_e60 = S.load_m64(ROOT / "runs/old_star_opt/coin100-runner/v077_cache_east60c.m64")
    ms = jc.JP["gMarioStates"]

    ref_e60 = F.record_ref(gen, inps_e60, F.ENTRY_39F5 + 420, F.ENTRY_39F5 + 1237)
    ref_cc = F.record_ref(gen, inps_39f5, F.ENTRY_39F5 + 1020, F.ENTRY_39F5 + 1118)

    # === 1. Superfast Spawn Beach (r=229 -> c=20 by r<=340!) ===
    g = gen.create_game()
    init_inps = list(inps_39f5[: F.ENTRY_39F5 + 229])
    for p in init_inps:
        g.step_game(GamePad(*p))
    run = CleanV077(gen, g, init_inps)
    mlen = g.memory.data_len(g.store)

    # Grab 5th Spawn Post coin (+1c -> 10c)
    for _ in range(18):
        if run.coins() >= 10:
            break
        cs = run.find_objs(it=0x10, near=run.pos(), rad=1200)
        if cs:
            dx, dz = cs[0][3] - run.pos()[0], cs[0][5] - run.pos()[2]
            sx, sy = run.stick_toward(dx, dz, 127)
            btn = S.BTN_A if run.act() in (0x00880456, 0x0100088a) else 0
            run.step(btn, sx, sy)
    print(f"[POST 5/5] r={len(run.inps)-F.ENTRY_39F5} c={run.coins()} pos={[round(x) for x in run.pos()]}", flush=True)

    # Kill [65] & [66] with gp_turbo (true shockwave dist=275)!
    for pass_g in range(2):
        gs = [o for o in run.find_objs(beh=0x7f9420) if o[4] < -2500 and math.hypot(o[3] + 6400, o[5] - 6600) < 1600]
        gs.sort(key=lambda o: math.hypot(o[3] - run.pos()[0], o[5] - run.pos()[2]))
        if not gs:
            break
        o = gs[0]
        if not gp_turbo(run, (o[3], o[5]), rad=3200, shock_dist=275.0, use_lj=True):
            run.gp_huge_goomba((o[3], o[5]), rad=3200)
    r_sp = len(run.inps) - F.ENTRY_39F5
    print(f"[SPAWN DONE] r={r_sp} c={run.coins()} pos={[round(x,1) for x in run.pos()]} act={run.act():#x}", flush=True)
    if run.coins() < 20:
        print("ABORT: Spawn Beach < 20c!", flush=True)
        return

    # === 2. Snap to ref_e60[k_join] (k=8, walking fv=13.2) as FAST as possible! ===
    k_join = 8
    t_join = ref_e60[k_join][0]
    tx, ty, tz = t_join[0]
    # First walk close to (tx, tz) if far
    for _ in range(30):
        d = math.hypot(tx - run.pos()[0], tz - run.pos()[2])
        if d < 280.0 and (run.act() & 0x800) == 0:
            break
        sx, sy = run.stick_toward(tx - run.pos()[0], tz - run.pos()[2], 127)
        btn = S.BTN_A if run.act() == 0x0080023c else 0
        run.step(btn, sx, sy)
    d_rem = math.hypot(tx - run.pos()[0], tz - run.pos()[2])
    n_snap = max(12, min(26, int(d_rem / 16.0) + 8))
    print(f"  [PRE-SNAP e60] r={len(run.inps)-F.ENTRY_39F5} dist={d_rem:.1f} n_snap={n_snap} act={run.act():#x}", flush=True)
    snap_l = ctypes.string_at(run.b, mlen)
    base_seq = []
    for f in range(n_snap):
        dx, dz = tx - run.pos()[0], tz - run.pos()[2]
        d = math.hypot(dx, dz)
        if f >= n_snap - 6 and f < n_snap - 2:
            sx, sy = 0, 0
        elif f >= n_snap - 2:
            rad = t_join[3] * math.pi / 32768.0
            sx, sy = run.stick_toward(math.sin(rad), math.cos(rad), 90)
        else:
            mag = 127 if d > 50 else int(d * 2.2)
            sx, sy = run.stick_toward(dx, dz, min(127, mag)) if mag > 5 else (0, 0)
        base_seq.append([0, sx, sy])
        g.step_game(GamePad(0, sx, sy))
    ctypes.memmove(run.b, snap_l, mlen)
    bs = F.hill_lock(
        run, base_seq, t_join, iters=18000, seed=101,
        w_pos=60.0, w_vel=20.0, w_fv=160.0, w_yaw=1.5,
        req_act=t_join[4], label="snap_e60_k8"
    )
    print(f"[SNAP e60] r={len(run.inps)-F.ENTRY_39F5} (saved {428-(len(run.inps)-F.ENTRY_39F5)}f vs east60c!) dp={math.dist(bs[0], t_join[0]):.3f} fv={bs[2]:.2f}/{t_join[2]:.2f}", flush=True)
    if math.dist(bs[0], t_join[0]) > 2.0:
        print("ABORT: snap_e60 failed!", flush=True)
        return

    # === 3. Replay east60c k=8..275 (Beach BLJ + 5/5 Lakitu + 2/2 Canyon Ledge!) ===
    for idx, (a, b_) in enumerate([(k_join, 47), (47, 75), (75, 107), (107, 137), (137, 165)]):
        st_c = F.replay_chunk_locked(
            run, ref_e60, a, b_, iters=6000, seed=200 + idx, label=f"e60_{a}_{b_}",
            w_pos=50.0, w_vel=12.0, w_fv=60.0, w_yaw=2.0, direct_tol=0.02,
        )
        if math.dist(st_c[0], ref_e60[b_][0][0]) > 20.0:
            print(f"ABORT: e60_{a}_{b_} diverged!", flush=True)
            return

    # Special Lakitu 5/5 chunk (k=165..202): optimize for c >= 25 + exact lock onto ref_e60[202]!
    snap165 = ctypes.string_at(run.b, mlen)
    n165 = len(run.inps)
    base37 = []
    for k in range(165, 202):
        p = list(F.guided_step(run, ref_e60[k][0], ref_e60[k][1], ref_e60[k + 1][0]))
        base37.append(p)
    st202 = F.get_mstate(run.b)
    if st202[6] < 25 or math.dist(st202[0], ref_e60[202][0][0]) > 0.2:
        r202 = ref_e60[202][0]
        def ev202(sq):
            ctypes.memmove(run.b, snap165, mlen)
            min_d = 1e9
            for kk, p in enumerate(sq):
                g.step_game(GamePad(*p))
                if 10 <= kk <= 22:
                    cs = run.find_objs(it=0x10, near=run.pos(), rad=450)
                    mx, my, mz = run.pos()
                    for o in cs:
                        d = math.dist((mx, my, mz), (o[3], o[4], o[5]))
                        if d < min_d: min_d = d
            st = F.get_mstate(run.b)
            dp = math.dist(st[0], r202[0])
            if st[6] >= 25:
                return (0.0 if st[4] == r202[4] else 10000.0) + 120.0 * dp + 30.0 * math.dist(st[1], r202[1]) + 300.0 * abs(st[2] - r202[2]) + 2.0 * abs(F.ang_diff(st[3], r202[3])), st
            return 50000.0 + (25 - st[6]) * 20000.0 + min_d * 100.0 + 10.0 * dp, st
        bc202, bs202 = ev202(base37)
        rng202 = random.Random(205)
        for it in range(15000):
            if bs202[6] >= 25 and math.dist(bs202[0], r202[0]) < 0.05 and abs(bs202[2] - r202[2]) < 0.08 and bs202[4] == r202[4]:
                break
            cand = [list(x) for x in base37]
            sc = 45 if bs202[6] < 25 else (16 if it < 8000 else 3)
            for _ in range(rng202.choice([1, 2])):
                j = rng202.randrange(len(cand))
                cand[j][1] = max(-128, min(127, cand[j][1] + rng202.randint(-sc, sc)))
                cand[j][2] = max(-128, min(127, cand[j][2] + rng202.randint(-sc, sc)))
            c_, s_ = ev202(cand)
            if c_ < bc202: bc202, base37, bs202 = c_, cand, s_
        ctypes.memmove(run.b, snap165, mlen)
        del run.inps[n165:]
        for p in base37: run.step(*p)
        print(f"  [e60_165_202 Lakitu] c={bs202[6]} dp={math.dist(bs202[0], r202[0]):.3f} fv={bs202[2]:.1f}/{r202[2]:.1f}", flush=True)
    else:
        print(f"  [e60_165_202 Lakitu DIRECT 5/5!] c={st202[6]} dp={math.dist(st202[0], ref_e60[202][0][0]):.3f}", flush=True)

    for idx, (a, b_) in enumerate([(202, 240), (240, 275)]):
        F.replay_chunk_locked(
            run, ref_e60, a, b_, iters=6000, seed=210 + idx, label=f"e60_{a}_{b_}",
            w_pos=50.0, w_vel=12.0, w_fv=60.0, w_yaw=2.0, direct_tol=0.02,
        )

    # Check Koopa[38] position right at k=275 and lock shell mount (k=275..295 -> act=0x20810446)!
    ko = jc.JP["gObjectPool"] + 38 * jc.OBJECT_SIZE
    kx, ky, kz = [jc.read_f32(run.b, ko + jc.OBJ_oPosX + 4 * j) for j in range(3)]
    print(f"  [PRE-SHELL k=275] r={len(run.inps)-F.ENTRY_39F5} c={run.coins()} pos={[round(x,1) for x in run.pos()]} ko=({kx:.0f},{ky:.0f},{kz:.0f}) ref_ko_approx=(-580,-2660,3740)", flush=True)
    for idx, (a, b_) in enumerate([(275, 295), (295, 340), (340, 395)]):
        st_c = F.replay_chunk_locked(
            run, ref_e60, a, b_, iters=7000, seed=220 + idx, label=f"e60_{a}_{b_}",
            w_pos=50.0, w_vel=12.0, w_fv=60.0, w_yaw=2.0, direct_tol=0.02,
        )
        if a == 275 and st_c[4] != 0x20810446:
            print(f"  NOTE: shell mount missed at k=295 (act={st_c[4]:#x})! Inspecting ko pos!", flush=True)
            kx2, ky2, kz2 = [jc.read_f32(run.b, ko + jc.OBJ_oPosX + 4 * j) for j in range(3)]
            print(f"  ko at k=295: ({kx2:.0f},{ky2:.0f},{kz2:.0f})", flush=True)
            return

    print(f"[ENTER A3] r={len(run.inps)-F.ENTRY_39F5} A{run.area()} c={run.coins()}", flush=True)
    if run.area() != 3:
        print("ABORT: did not enter L13A3!", flush=True)
        return
    for k in range(395, len(ref_e60) - 1):
        btn, sx, sy = ref_e60[k][1]
        run.step(btn, sx, sy)
    r_east = len(run.inps) - F.ENTRY_39F5
    print(f"[EAST PLATEAU SF!!] r_east={r_east} A{run.area()} c={run.coins()} pos={[round(x,1) for x in run.pos()]}", flush=True)
    S.save_m64(OUT_EAST, hdr, run.inps)

    # === 4. Fast [29] (+5c -> 66c) + 78f US/JP Canyon Cross (w_yaw=10 direct to Koopa!) + DIALOG 9! ===
    for _ in range(4):
        if run.act() in (0x0c400201, 0x0c00023e, 0x04000440):
            break
        run.step(0, 0, 0)
    c_e = run.coins()
    if not gp_turbo(run, (3733, 3315), rad=2200, shock_dist=275.0, use_lj=True):
        run.gp_huge_goomba((3733, 3315), rad=2200)
    print(f"[EAST [29] SF] r={len(run.inps)-F.ENTRY_39F5} c={c_e}->{run.coins()} pos={[round(x,1) for x in run.pos()]} act={run.act():#x}", flush=True)

    # Z air-brake if airborne, cancel GP land, run straight to (tx+230, tz)
    if (run.act() & 0x800) != 0:
        run.step(S.BTN_Z, 0, 0)
        for _ in range(18):
            if run.act() == 0x0080023c:
                run.step(S.BTN_A, 0, 0)
                break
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
    snap_cc = ctypes.string_at(run.b, mlen)
    n_pre = len(run.inps)
    best_dp = 1e9; best_inps = None; best_mem = None
    for n_snap in (8, 9, 10, 11):
        ctypes.memmove(run.b, snap_cc, mlen)
        del run.inps[n_pre:]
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
    ctypes.memmove(run.b, best_mem, mlen)
    run.inps = best_inps
    for idx, (a, b_) in enumerate([(10, 32), (32, 60), (60, 88)]):
        F.replay_chunk_locked(
            run, ref_cc, a, b_, iters=6000, seed=310 + idx,
            label=f"cc_{a}_{b_}", w_pos=50.0, w_vel=12.0, w_fv=80.0, w_yaw=10.0, direct_tol=0.03
        )
    ok_d9 = run.talk_koopa_and_mash(target_dialog=9, max_walk=80)
    r_d9 = len(run.inps) - F.ENTRY_39F5
    print(f"[DIALOG 9 SF!!] ok={ok_d9} r_d9={r_d9} c={run.coins()} pos={[round(x,1) for x in run.pos()]} proj_total~={r_d9+613+373}f", flush=True)
    if ok_d9:
        S.save_m64(OUT_D9, hdr, run.inps)
        print(f"SAVED {OUT_D9}!!", flush=True)


if __name__ == "__main__":
    main()
