#!/usr/bin/env python3
"""Tighten V077 Stage 2A on verified v077_cache_east60c.m64 (r=1237, c=60):
gp_turbo [29] (~45f) -> fast NW-aligned return (~30f) -> 78f Canyon Cross (w_yaw=12 direct to Koopa!) -> tight A-mash DIALOG 9 -> r_d9 <= 1,535f!"""
import ctypes, math, os, pathlib, sys

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "tools/old_star_opt/coin100-runner"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
import solve_v077_full as S
from solve_v077_clean import CleanV077
import solve_v077_fast as F
from solve_v077_post_d9 import gp_turbo

OUT_D9 = pathlib.Path(os.environ.get("OUT_D9", str(ROOT / "runs/old_star_opt/coin100-runner/v077_cache_d9_fast.m64")))
E_IN = pathlib.Path(os.environ.get("E_CACHE", str(ROOT / "runs/old_star_opt/coin100-runner/v077_cache_east60c.m64")))


def fast_mash_dialog(run, target_dlg=9, max_walk=65):
    """Walk straight to Koopa (if not already in 0x20001306) and frame-tight alternate A/B mash through dialog + countdown!"""
    seen = False
    for f in range(max_walk + 180):
        act = run.act()
        dlg = jc.read_i16(run.b, jc.JP["gDialogID"])
        if dlg == target_dlg:
            seen = True
        if act == 0x20001306:
            # Frame-tight alternating A/B mash while dialog is open; neutral during countdown
            btn = (S.BTN_A if f % 2 == 0 else S.BTN_B) if dlg != -1 else 0
            run.step(btn, 0, 0)
            continue
        if seen and act != 0x20001306:
            return True
        # Walk straight to Koopa (-1905, 2776) and press B to talk immediately!
        ks = [o for o in run.find_objs(beh=0x7f9250)]
        tx, tz = (ks[0][3], ks[0][5]) if ks else (-1905.0, 2776.0)
        mx, my, mz = run.pos()
        dx, dz = tx - mx, tz - mz
        d = math.hypot(dx, dz)
        sx, sy = run.stick_toward(dx, dz, 127)
        btn = S.BTN_B if (d < 260 and (act & 0x800) == 0 and f % 2 == 0) else 0
        run.step(btn, sx, sy)
    return seen


def main():
    gen = SM64GameGenerator(open(S.WASM_JP, "rb").read())
    hdr, inps_39f5 = S.load_m64(F.SEED_39F5)
    _, inps_e60 = S.load_m64(E_IN)
    ms = jc.JP["gMarioStates"]

    ref_cc = F.record_ref(gen, inps_39f5, F.ENTRY_39F5 + 1020, F.ENTRY_39F5 + 1118)
    g = gen.create_game()
    for p in inps_e60:
        g.step_game(GamePad(*p))
    run = CleanV077(gen, g, list(inps_e60))
    mlen = g.memory.data_len(g.store)
    print(f"[START] r={len(run.inps)-F.ENTRY_39F5} c={run.coins()} pos={[round(x,1) for x in run.pos()]}", flush=True)

    # 1. Fast gp_turbo on East Plateau Huge Goomba obj[29] at (3733, -511, 3315)
    for _ in range(4):
        if run.act() in (0x0c400201, 0x0c00023e, 0x04000440):
            break
        run.step(0, 0, 0)
    c0 = run.coins()
    ok29 = gp_turbo(run, (3733, 3315), rad=2000, shock_dist=275.0, use_lj=True)
    if not ok29:
        ok29 = run.gp_huge_goomba((3733, 3315), rad=2000)
    print(f"[EAST [29]] ok={ok29} r={len(run.inps)-F.ENTRY_39F5} c={c0}->{run.coins()} pos={[round(x,1) for x in run.pos()]} act={run.act():#x}", flush=True)
    if run.coins() < c0 + 5:
        print("ABORT: missed [29]!", flush=True)
        return

    # 2. Immediate air-steer/run NW (avoiding z=3394 wall!) straight to (tx10+230, tz10)!
    k_cc = 10
    t10 = ref_cc[k_cc][0]
    tx10, _, tz10 = t10[0]
    ax, az = tx10 + 210.0, tz10
    # If airborne and drifting south toward z=3394, steer hard North-West toward (ax, az)!
    for f in range(55):
        mx, my, mz = run.pos()
        if math.hypot(ax - mx, az - mz) < 60.0 and (run.act() & 0x800) == 0 and run.act() == 0x04000440:
            break
        # Aim slightly North first if z > 3250 so we never clip wall at z=3394!
        tx_step, tz_step = (ax, az - 80.0) if mz > 3220 else (ax, az)
        sx, sy = run.stick_toward(tx_step - mx, tz_step - mz, 127)
        btn = S.BTN_A if run.act() == 0x0080023c else 0
        run.step(btn, sx, sy)
    print(f"  [PRE-CC] r={len(run.inps)-F.ENTRY_39F5} pos={[round(x,1) for x in run.pos()]} dist={math.hypot(tx10-run.pos()[0], tz10-run.pos()[2]):.1f} fv={jc.read_f32(run.b,ms+0x54):.1f} act={run.act():#x}", flush=True)

    # 3. Lock onto ref_cc[10] with proven n_snap=10 (dp=0.031!) + proven [(10,32),(32,60),(60,88)] w_yaw=2.0!
    snap_cc = ctypes.string_at(run.b, mlen)
    n_pre = len(run.inps)
    best_dp = 1e9; best_inps = None; best_mem = None
    for n_snap in (10, 12):
        ctypes.memmove(run.b, snap_cc, mlen)
        del run.inps[n_pre:]
        base_cc = []
        for f in range(n_snap):
            dx, dz = tx10 - run.pos()[0], tz10 - run.pos()[2]
            d = math.hypot(dx, dz)
            if f < 2 and n_snap >= 12:
                sx, sy = 0, 0
            else:
                mag = 127 if d > 40 else int(d * 2.5)
                sx, sy = run.stick_toward(dx, dz, min(127, mag)) if mag > 5 else (0, 0)
            base_cc.append([0, sx, sy])
            g.step_game(GamePad(0, sx, sy))
        ctypes.memmove(run.b, snap_cc, mlen)
        bs_cc = F.hill_lock(
            run, base_cc, t10, iters=12000, seed=301 + n_snap,
            w_pos=60.0, w_vel=18.0, w_fv=100.0, w_yaw=2.0,
            req_act=t10[4], label=f"snap_cc10_n{n_snap}"
        )
        dp_ = math.dist(bs_cc[0], t10[0])
        if dp_ < best_dp and bs_cc[4] == t10[4]:
            best_dp = dp_; best_inps = list(run.inps); best_mem = ctypes.string_at(run.b, mlen)
            if dp_ < 0.08:
                break
    if best_mem is None or best_dp > 1.0:
        print("ABORT: snap_cc10 failed!", flush=True)
        return
    ctypes.memmove(run.b, best_mem, mlen)
    run.inps = best_inps
    for idx, (a, b_) in enumerate([(10, 32), (32, 60), (60, 88)]):
        F.replay_chunk_locked(
            run, ref_cc, a, b_, iters=6500, seed=310 + idx,
            label=f"cc_{a}_{b_}", w_pos=50.0, w_vel=12.0, w_fv=80.0, w_yaw=2.0, direct_tol=0.03
        )
    print(f"[POST-CC] r={len(run.inps)-F.ENTRY_39F5} c={run.coins()} pos={[round(x,1) for x in run.pos()]} act={run.act():#x}", flush=True)

    # 4. Frame-tight DIALOG 9 mash!
    ok_d9 = fast_mash_dialog(run, target_dlg=9, max_walk=65)
    r_d9 = len(run.inps) - F.ENTRY_39F5
    print(f"[DIALOG 9 TIGHT!!] ok={ok_d9} r_d9={r_d9} c={run.coins()} pos={[round(x,1) for x in run.pos()]} proj_total~={r_d9+613+345}f", flush=True)
    if ok_d9:
        S.save_m64(OUT_D9, hdr, run.inps)
        print(f"SAVED {OUT_D9} (r_d9={r_d9}, proj_total~={r_d9+613+345}f)!!", flush=True)


if __name__ == "__main__":
    main()
