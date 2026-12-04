#!/usr/bin/env python3
"""Build verified Frame-0 v077_cache_east61c_1237.m64 (r=1237, c=61 at East Plateau (2983,-511,2827))."""
import ctypes, math, pathlib, random, sys

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "tools/old_star_opt/coin100-runner"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
import solve_v077_full as S
from solve_v077_clean import CleanV077
import solve_v077_fast as F

OUT_PATH = ROOT / "runs/old_star_opt/coin100-runner/v077_cache_east61c_1237.m64"


def main():
    gen = SM64GameGenerator(open(S.WASM_JP, "rb").read())
    hdr, inps_39f5 = S.load_m64(F.SEED_39F5)
    _, inps_e60 = S.load_m64(ROOT / "runs/old_star_opt/coin100-runner/v077_cache_east60c.m64")
    ms = jc.JP["gMarioStates"]

    # Record east60c reference from r=420 to r=1237 (817 frames)
    ref_e60 = F.record_ref(gen, inps_e60, F.ENTRY_39F5 + 420, F.ENTRY_39F5 + 1237)
    print(f"[REF] east60c r=420..1237 len={len(ref_e60)} end_pos={[round(x,1) for x in ref_e60[-1][0][0]]} end_c={ref_e60[-1][0][6]}", flush=True)

    # === 1. Spawn Beach r=229 -> Coin 114 (+1c -> 10c) -> [65] (+5c) -> [66] (+5c -> 20c at r=398!) ===
    g = gen.create_game()
    init_inps = list(inps_39f5[: F.ENTRY_39F5 + 229])
    for p in init_inps:
        g.step_game(GamePad(*p))
    run = CleanV077(gen, g, init_inps)
    for _ in range(20):
        if run.coins() >= 10:
            break
        cs = run.find_objs(it=0x10, near=run.pos(), rad=1200)
        if cs:
            dx, dz = cs[0][3] - run.pos()[0], cs[0][5] - run.pos()[2]
            sx, sy = run.stick_toward(dx, dz, 127)
            btn = S.BTN_A if run.act() in (0x00880456, 0x0100088a) else 0
            run.step(btn, sx, sy)
    gs = [o for o in run.find_objs(beh=0x7f9420) if o[4] < -2500 and math.hypot(o[3] + 6400, o[5] - 6600) < 1600]
    gs.sort(key=lambda o: -o[3])
    for o in gs:
        run.gp_huge_goomba((o[3], o[5]), rad=3600)
    r_spawn = len(run.inps) - F.ENTRY_39F5
    print(f"[SPAWN] r={r_spawn} c={run.coins()} pos={[round(x,1) for x in run.pos()]} act={run.act():#x}", flush=True)

    # === 2. Steer directly from r=399 (airborne!) -> ref_e60[k_join] at exact frame r=420+k_join! ===
    # Remember: east60c[0] is r=420 (idle), east60c[2] is r=422 (walking fv=8.91), east60c[6] is r=426 (walking fv=11.53).
    # Note: record_ref(gen, inps, ENTRY+420, ENTRY+1237) stores state BEFORE pad k at ref[k][0]!
    # So ref_e60[k] is the exact state at frame r = 420 + k!
    mlen = g.memory.data_len(g.store)
    # Pick the last walking frame (act=0x4000440) before r=430 jump so Mario has 28+ frames and matching fv~16-20!
    k_join = 7
    for kk in range(5, 14):
        if ref_e60[kk][0][4] == 0x04000440:
            k_join = kk
    t_join = ref_e60[k_join][0]
    r_target = 420 + k_join
    rem = r_target - (len(run.inps) - F.ENTRY_39F5)
    print(f"  from r={len(run.inps)-F.ENTRY_39F5} -> target_r={r_target} (k={k_join}, rem={rem}f) dist={math.hypot(t_join[0][0]-run.pos()[0], t_join[0][2]-run.pos()[2]):.1f} t_act={t_join[4]:#x} t_fv={t_join[2]:.1f} t_yaw={t_join[3]}", flush=True)
    snap_l = ctypes.string_at(run.b, mlen)
    base_seq = []
    for f in range(rem):
        dx, dz = t_join[0][0] - run.pos()[0], t_join[0][2] - run.pos()[2]
        d = math.hypot(dx, dz)
        if f >= rem - 8 and f < rem - 3:
            sx, sy = 0, 0
        elif f >= rem - 3:
            rad = t_join[3] * math.pi / 32768.0
            sx, sy = run.stick_toward(math.sin(rad), math.cos(rad), 90)
        else:
            mag = 127 if d > 60 else (int(d * 2.0) if d > 10 else 0)
            sx, sy = run.stick_toward(dx, dz, min(127, mag)) if mag > 0 else (0, 0)
        base_seq.append([0, sx, sy])
        g.step_game(GamePad(0, sx, sy))
    ctypes.memmove(run.b, snap_l, mlen)
    bs = F.hill_lock(
        run, base_seq, t_join, iters=18000, seed=101,
        w_pos=60.0, w_vel=20.0, w_fv=160.0, w_yaw=1.5,
        req_act=t_join[4], label=f"snap_r{r_target}"
    )
    r_now = len(run.inps) - F.ENTRY_39F5
    dp_join = math.dist(bs[0], t_join[0])
    print(f"[SNAP {r_target}] r={r_now} c={run.coins()} dp={dp_join:.3f} fv={bs[2]:.2f}/{t_join[2]:.2f} yaw={bs[3]}/{t_join[3]} act={bs[4]:#x}/{t_join[4]:#x}", flush=True)
    if dp_join > 1.5 or abs(bs[2] - t_join[2]) > 1.5 or bs[4] != t_join[4]:
        print("ABORT: snap_r failed — adjust k_join!", flush=True)
        return

    # === 3. Replay east60c r=428..1237 (k=k_join..817) in locked chunks! ===
    chunks = [
        (k_join, 47), (47, 75), (75, 107), (107, 137), (137, 165), (165, 202),
        (202, 240), (240, 275), (275, 295), (295, 340), (340, 395),
    ]
    for idx, (a, b_) in enumerate(chunks):
        st_c = F.replay_chunk_locked(
            run, ref_e60, a, b_,
            iters=6000, seed=200 + idx, label=f"e60_{a}_{b_}",
            w_pos=50.0, w_vel=12.0, w_fv=60.0, w_yaw=2.0, direct_tol=0.02,
        )
        if math.dist(st_c[0], ref_e60[b_][0][0]) > 25.0:
            print(f"ABORT: chunk e60_{a}_{b_} diverged!", flush=True)
            return
    print(f"[ENTER A3] r={len(run.inps)-F.ENTRY_39F5} A{run.area()} c={run.coins()} pos={[round(x,1) for x in run.pos()]}", flush=True)
    if run.area() != 3:
        print("ABORT: did not enter L13A3!", flush=True)
        return

    # Verbatim replay inside L13A3 + exit + [2] + East Plateau (k=395..817)!
    # Inside L13A3 cam is deterministic (-32768), so verbatim east60c pads work!
    for k in range(395, len(ref_e60) - 1):
        btn, sx, sy = ref_e60[k][1]
        run.step(btn, sx, sy)
    # Check if we got all 5/5 of [2] (c == 61)
    r_end = len(run.inps) - F.ENTRY_39F5
    print(f"[END EAST61 FAST] r={r_end} A{run.area()} c={run.coins()} pos={[round(x,1) for x in run.pos()]} act={run.act():#x}", flush=True)
    if run.coins() >= 61 and run.area() == 1 and math.hypot(run.pos()[0] - 2983, run.pos()[2] - 2827) < 200:
        S.save_m64(OUT_PATH, hdr, run.inps)
        print(f"SAVED {OUT_PATH} (r={r_end}, c={run.coins()})!", flush=True)
    else:
        print("NOTE: did not hit c=61 at (2983, 2827) — inspect coins/pos!", flush=True)


if __name__ == "__main__":
    main()
