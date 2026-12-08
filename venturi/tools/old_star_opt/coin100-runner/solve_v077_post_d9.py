#!/usr/bin/env python3
"""Solve V077 Post-D9 -> L6A2 from any fast D9 cache (e.g. v077_cache_d9_fast.m64):
1. Post-D9: fast LJ + clean_gp on West Plateau [41] & [30] (+10c -> 76c) -> ref_b4[0]!
2. Overhang BLJ + HyperWalk (+9c -> 85c) -> 25f Flag Touch (flag_200_214 + backwards ride)!
3. Flag Peninsula ORDER SWAP (when c >= 85):
   [20] (+5c -> 90c) -> snap_wb440 + 71f Wind Bridge BLJ (+5c -> 95c, fv=-126 North!)
   -> [23] RIGHT NEXT TO FLAG (+5c -> 100c!) -> 100c FIRST -> D31 -> S3 SECOND -> L6A2!
"""
import ctypes, math, os, pathlib, sys

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "tools/old_star_opt/coin100-runner"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
import solve_v077_full as S
from solve_v077_clean import CleanV077
import solve_v077_fast as F

D9_IN = pathlib.Path(os.environ.get("D9_CACHE", str(ROOT / "runs/old_star_opt/coin100-runner/v077_cache_d9_fast.m64")))
HW_CACHE = pathlib.Path(os.environ.get("HW_CACHE", str(ROOT / "runs/old_star_opt/coin100-runner/v077_cache_hw_sub2500.m64")))
OUT_FAST = ROOT / "runs/old_star_opt/coin100-runner/v077_thi_100c_s3_fast.m64"


def gp_turbo(run, near_xy, rad=2800, shock_dist=275.0, use_lj=True, want_coins=5):
    """Fast Huge Goomba kill: LJ approach -> GP shockwave at dist<275 -> instant A-cancel toward rising Blue Coin!"""
    c0 = run.coins()
    f0 = len(run.inps)
    ms = jc.JP["gMarioStates"]
    gs = run.find_objs(beh=0x7f9420, near=(near_xy[0], 0, near_xy[1]), rad=rad)
    if not gs:
        return False
    gs.sort(key=lambda o: math.hypot(o[3] - near_xy[0], o[5] - near_xy[1]))
    gidx = gs[0][0]
    gp_done = False
    for f in range(95):
        if run.coins() >= c0 + want_coins:
            break
        info = run.obj_info(gidx)
        mx, my, mz = run.pos()
        act = run.act()
        if info is None or info[1] != 0x7f9420 or gp_done:
            cs = run.find_objs(it=0x10, near=run.pos(), rad=1100)
            if cs:
                cs.sort(key=lambda o: math.hypot(o[3] - mx, o[5] - mz))
                co = cs[0]
                dx, dz = co[3] - mx, co[5] - mz
                sx, sy = run.stick_toward(dx, dz, 127)
                btn = 0
                if act == 0x0080023c:
                    btn = S.BTN_A
                elif (act & 0x800) == 0 and co[4] > my + 45 and math.hypot(dx, dz) < 350:
                    btn = S.BTN_A
                run.step(btn, sx, sy)
                continue
            if info is None or info[1] != 0x7f9420:
                run.step(0, 0, 0)
                continue
            gp_done = False
        dx, dz = info[3] - mx, info[5] - mz
        dist = math.hypot(dx, dz)
        if dist < shock_dist and abs(info[4] - my) < 120 and (act & 0x800) == 0:
            sx, sy = run.stick_toward(dx, dz, 127)
            run.step(S.BTN_A, sx, sy)
            run.step(S.BTN_A, sx, sy)
            run.step(S.BTN_Z, 0, 0)
            for _ in range(24):
                if run.coins() >= c0 + want_coins:
                    break
                if run.act() == 0x0080023c:
                    gp_done = True
                    cs2 = run.find_objs(it=0x10, near=run.pos(), rad=900)
                    tx2, tz2 = (cs2[0][3], cs2[0][5]) if cs2 else (info[3], info[5])
                    sx2, sy2 = run.stick_toward(tx2 - run.pos()[0], tz2 - run.pos()[2], 127)
                    run.step(S.BTN_A, sx2, sy2)
                    break
                run.step(0, 0, 0)
            continue
        sx, sy = run.stick_toward(dx, dz, 127)
        btn = 0
        if use_lj and dist > 600 and act == 0x04000440 and jc.read_f32(run.b, ms + 0x54) > 22.0:
            btn = S.BTN_Z
        elif use_lj and act in (0x04000443, 0x0c000220, 0x04000420):
            btn = S.BTN_A | S.BTN_Z
        elif act == 0x0080023c:
            btn = S.BTN_A
        run.step(btn, sx, sy)
    print(f"  [gp_turbo] obj[{gidx}] {'OK' if run.coins()>=c0+want_coins else 'PARTIAL'} in {len(run.inps)-f0}f: c={c0}->{run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    return run.coins() >= c0 + want_coins


def clean_gp_one(run, gidx, stop_dist=325.0, max_f=110, use_lj=False):
    """Stop-and-GP kill on Huge Goomba slot gidx without colliding with its 220u hurtbox."""
    c0 = run.coins()
    f0 = len(run.inps)
    ms = jc.JP["gMarioStates"]
    for f in range(max_f):
        if run.coins() >= c0 + 5:
            break
        info = run.obj_info(gidx)
        mx, my, mz = run.pos()
        act = run.act()
        if info is None or info[1] != 0x7f9420:
            cs = run.find_objs(it=0x10, near=run.pos(), rad=1100)
            if cs:
                cs.sort(key=lambda o: math.hypot(o[3] - mx, o[5] - mz))
                dx, dz = cs[0][3] - mx, cs[0][5] - mz
                sx, sy = run.stick_toward(dx, dz, 127)
                btn = S.BTN_A if (act == 0x0080023c or ((act & 0x800) == 0 and cs[0][4] > my + 40 and math.hypot(dx, dz) < 320)) else 0
                run.step(btn, sx, sy)
                continue
            run.step(0, 0, 0)
            continue
        dx, dz = info[3] - mx, info[5] - mz
        dist = math.hypot(dx, dz)
        if dist < stop_dist and (act & 0x800) == 0 and act != 0x0080023c:
            run.step(S.BTN_A, 0, 0)
            run.step(S.BTN_A, 0, 0)
            run.step(S.BTN_Z, 0, 0)
            for _ in range(24):
                if run.coins() >= c0 + 5:
                    break
                if run.act() == 0x0080023c:
                    run.step(S.BTN_A, 0, 0)
                    break
                run.step(0, 0, 0)
            continue
        sx, sy = run.stick_toward(dx, dz, 127)
        btn = 0
        if act == 0x0080023c:
            btn = S.BTN_A
        elif use_lj and dist > 780 and act == 0x04000440 and jc.read_f32(run.b, ms + 0x54) > 22.0:
            btn = S.BTN_Z
        elif use_lj and act in (0x04000443, 0x0c000220, 0x04000420):
            btn = S.BTN_A | S.BTN_Z
        run.step(btn, sx, sy)
    print(f"  [clean_gp obj[{gidx}]] {len(run.inps)-f0}f c={c0}->{run.coins()} pos={[round(x) for x in run.pos()]} act={run.act():#x}", flush=True)
    return run.coins() >= c0 + 5


def kill_flag_goomba(run, gidx, max_f=110):
    """Kill a specific Flag Peninsula Huge Goomba (obj[20] or obj[23]), staying East of Warp Pipe (6656, -5632)."""
    info = run.obj_info(gidx)
    if info is None or info[1] != 0x7f9420:
        return False
    # If north of Warp Pipe (z < -5400) and going south, route East at x=7350!
    if run.pos()[2] < -5400 and info[5] > -5200:
        run.walk_smart(7350, -5250, tol=160, max_f=40, use_lj=False)
    return clean_gp_one(run, gidx, stop_dist=325.0, max_f=max_f, use_lj=True)


def run_wind_bridge_blj(run, ref_b4, mlen):
    """Snap to ref_b4[440] (PURE IDLE at (5727.4, -2027.8, -665.3)) and execute the 71f Wind Bridge BLJ (+5c, fv=-126 North!)."""
    # Approach Wind Bridge start staying on low ground East of cliff
    run.walk_smart(6350, -2100, tol=160, max_f=55, use_lj=False)
    run.walk_smart(5850, -1150, tol=160, max_f=65, use_lj=False)
    run.walk_smart(5727, -665, tol=22, max_f=70, use_lj=False)
    for _ in range(16):
        if run.act() == 0x0c400201 and abs(jc.read_f32(run.b, jc.JP["gMarioStates"] + 0x54)) < 1e-3:
            break
        run.step(0, 0, 0)
    snap_wb = ctypes.string_at(run.b, mlen)
    n_wb = len(run.inps)
    c_before = run.coins()
    ok_wb = False
    if math.hypot(run.pos()[0] - 5727.4, run.pos()[2] + 665.3) < 250 and abs(run.pos()[1] + 2027.8) < 120:
        F.snap_idle_fast(run, ref_b4[440][0], max_f=18, iters=9000, seed=501, label="snap_wb440")
        if math.dist(run.pos(), ref_b4[440][0][0]) < 1.5 and run.act() == 0x0c400201:
            for idx_w, (wa, wb) in enumerate([(440, 465), (465, 485), (485, 500), (500, 511)]):
                F.replay_chunk_locked(
                    run, ref_b4, wa, wb, iters=4500, seed=510 + idx_w,
                    label=f"wb_{wa}_{wb}", w_pos=40.0, w_vel=10.0, w_fv=60.0, w_yaw=1.5, direct_tol=0.05
                )
            if run.coins() >= c_before + 5:
                ok_wb = True
                print(f"  [WIND BRIDGE BLJ 71f!!] r={len(run.inps)-F.ENTRY_39F5} c={c_before}->{run.coins()} pos={[round(x) for x in run.pos()]} fv={jc.read_f32(run.b, jc.JP['gMarioStates']+0x54):.1f}", flush=True)
    if not ok_wb:
        ctypes.memmove(run.b, snap_wb, mlen)
        del run.inps[n_wb:]
        for wx, wz in [(5730, -1600), (5730, -2550), (5730, -3350)]:
            run.walk_smart(wx, wz, tol=90, max_f=110, use_lj=False)
        if run.coins() < c_before + 5:
            run.collect_nearby_coins(c_before + 5 - run.coins(), rad=900, max_f=60)
    return ok_wb


def main():
    gen = SM64GameGenerator(open(S.WASM_JP, "rb").read())
    hdr, _ = S.load_m64(F.SEED_39F5)
    _, inps_1805 = S.load_m64(F.SEED_1805)
    ms = jc.JP["gMarioStates"]

    ref_b4 = F.record_ref(gen, inps_1805, F.ENTRY_1805 + 1307, F.ENTRY_1805 + 1820)
    _, d9_inps = S.load_m64(D9_IN)
    r_d9 = len(d9_inps) - F.ENTRY_39F5

    if os.environ.get("USE_HW_SUB") == "1" and HW_CACHE.exists():
        _, hw_inps = S.load_m64(HW_CACHE)
        g = gen.create_game()
        for p in hw_inps:
            g.step_game(GamePad(*p))
        run = CleanV077(gen, g, list(hw_inps))
        print(f"[HW SUB CACHED] r={len(run.inps)-F.ENTRY_39F5} (+{len(run.inps)-F.ENTRY_39F5-r_d9}f) c={run.coins()} pos={[round(x) for x in run.pos()]}", flush=True)
    else:
        g = gen.create_game()
        for p in d9_inps:
            g.step_game(GamePad(*p))
        run = CleanV077(gen, g, list(d9_inps))
        print(f"[START D9] r_d9={r_d9} c={run.coins()} pos={[round(x) for x in run.pos()]}", flush=True)

        # === 1. Fast Post-D9 West Plateau: clean_gp [41] -> LJ South of mountain corner -> clean_gp [30] -> LJ to ref_b4[0]! ===
        for f in range(25):
            if run.pos()[0] < -2650.0:
                break
            sx, sy = run.stick_toward(-2800.0 - run.pos()[0], 2760.0 - run.pos()[2], 127)
            run.step(0, sx, sy)
        gs_w = [o for o in run.find_objs(beh=0x7f9420) if o[3] < -1800 and o[5] > 800 and o[4] > -1000]
        gs_w.sort(key=lambda o: math.hypot(o[3] - run.pos()[0], o[5] - run.pos()[2]))
        if gs_w:
            clean_gp_one(run, gs_w[0][0], stop_dist=325.0, max_f=100, use_lj=False)
        # Fast LJ South-West staying strictly south of mountain wall at (-2634, 2533)
        run.walk_smart(-2620.0, 3040.0, tol=160.0, max_f=30, use_lj=False)
        run.walk_smart(-3500.0, 3060.0, tol=180.0, max_f=40, use_lj=True)
        gs_w2 = [o for o in run.find_objs(beh=0x7f9420) if o[3] < -1800 and o[5] > 800 and o[4] > -1000]
        if gs_w2:
            gs_w2.sort(key=lambda o: math.hypot(o[3] - run.pos()[0], o[5] - run.pos()[2]))
            clean_gp_one(run, gs_w2[0][0], stop_dist=325.0, max_f=110, use_lj=True)
        print(f"  [WEST BOTH DONE] r={len(run.inps)-F.ENTRY_39F5} (+{len(run.inps)-F.ENTRY_39F5-r_d9}f) c={run.coins()} pos={[round(x) for x in run.pos()]}", flush=True)
        # Fast LJ directly to ref_b4[0] (-3160.7, -511.0, 2718.4)!
        tx_b4, _, tz_b4 = ref_b4[0][0][0]
        run.walk_smart(tx_b4, tz_b4, tol=160.0, max_f=45, use_lj=True)
        for f in range(30):
            if math.hypot(tx_b4 - run.pos()[0], tz_b4 - run.pos()[2]) < 85.0 and (run.act() & 0x800) == 0:
                break
            sx, sy = run.stick_toward(tx_b4 - run.pos()[0], tz_b4 - run.pos()[2], 127)
            run.step(0, sx, sy)
        for _ in range(12):
            if (run.act() & 0x800) == 0 and abs(jc.read_f32(run.b, ms + 0x54)) < 4.0:
                break
            run.step(0, 0, 0)
        print(f"  [PRE-OVERHANG] r={len(run.inps)-F.ENTRY_39F5} (+{len(run.inps)-F.ENTRY_39F5-r_d9}f) c={run.coins()} pos={[round(x) for x in run.pos()]} dist={math.hypot(tx_b4-run.pos()[0], tz_b4-run.pos()[2]):.1f}", flush=True)
        if run.coins() < 75 or (len(run.inps) - F.ENTRY_39F5 - r_d9) > 350:
            print("ABORT: West Goombas slow or incomplete!", flush=True)
            return

        # === 2. Overhang BLJ (fv=-385) + HyperWalk (+9c) -> Flag Peninsula! ===
        if not F.run_overhang_hyperwalk(run, ref_b4, want_all5_west=False):
            print("ABORT: Overhang BLJ + HyperWalk failed!", flush=True)
            return
        S.save_m64(HW_CACHE, hdr, run.inps)
        print(f"[SAVED HW SUB] r={len(run.inps)-F.ENTRY_39F5} (+{len(run.inps)-F.ENTRY_39F5-r_d9}f) c={run.coins()}", flush=True)

    # === 3. ULTRA-FAST FLAG TOUCH: trim 8f back to k=200 -> lock flag_200_214 -> backwards ride straight into Flag (+18f!) ===
    mlen = run.g.memory.data_len(run.g.store)
    hw_inps_base = list(run.inps[:-8])
    g2 = gen.create_game()
    for p in hw_inps_base:
        g2.step_game(GamePad(*p))
    run = CleanV077(gen, g2, hw_inps_base)
    F.replay_chunk_locked(
        run, ref_b4, 200, 214, iters=6000, seed=41,
        label="flag_200_214", w_pos=40.0, w_vel=10.0, w_fv=40.0, w_yaw=1.0
    )
    for f in range(32):
        if run.flag_won():
            break
        mx, my, mz = run.pos()
        fv = jc.read_f32(run.b, ms + 0x54)
        dx, dz = 7180.0 - mx, -6180.0 - mz
        sx, sy = run.stick_toward(-dx, -dz, 127) if fv < -20.0 else run.stick_toward(dx, dz, 127)
        run.step(0, sx, sy)
    if not run.flag_won():
        for wx, wz, flj in [(6000, -6100, True), (7250, -6180, False)]:
            run.walk_smart(wx, wz, tol=150, max_f=75, use_lj=flj)
    # CRITICAL: Brake fv < -20 immediately via A + Z GP-cancel so we NEVER slide backwards into Warp Pipe (6656, -5632)!
    if jc.read_f32(run.b, ms + 0x54) < -15.0:
        run.step(S.BTN_A, 0, 0)
        run.step(S.BTN_Z, 0, 0)
        for _ in range(16):
            if run.act() == 0x0080023c:
                run.step(S.BTN_A, 0, 0)
                break
            if (run.act() & 0x800) == 0 and abs(jc.read_f32(run.b, ms + 0x54)) < 10.0:
                break
            run.step(0, 0, 0)
    print(f"[FLAG TOUCH FAST!!] r={len(run.inps)-F.ENTRY_39F5} (+{len(run.inps)-F.ENTRY_39F5-r_d9}f) c={run.coins()} flag_won={run.flag_won()} pos={[round(x) for x in run.pos()]} fv={jc.read_f32(run.b, ms+0x54):.1f}", flush=True)

    # === 4. ORDER SWAP ON FLAG PENINSULA (saves ~100f!):
    # Kill [20] (South, z~-3400) FIRST -> 71f Wind Bridge BLJ (+5c -> 95c, launches Mario North!)
    # -> Kill [23] RIGHT NEXT TO FLAG (+5c -> 100c!) -> 100c star spawns AT THE FLAG!! ===
    # Route East of Warp Pipe (7350, -5250) -> South past [23] to [20] (z > -4000)!
    run.walk_smart(7450, -5100, tol=180, max_f=45, use_lj=False)
    run.walk_smart(7450, -3950, tol=220, max_f=55, use_lj=True)
    kill_flag_goomba(run, 20, max_f=110)
    print(f"  [AFTER [20]] r={len(run.inps)-F.ENTRY_39F5} (+{len(run.inps)-F.ENTRY_39F5-r_d9}f) c={run.coins()} pos={[round(x) for x in run.pos()]}", flush=True)

    # 71f Wind Bridge BLJ (+5c, launches Mario North at fv=-126 to (5736, -1645, -3325)!)
    ok_wb = run_wind_bridge_blj(run, ref_b4, mlen)
    # Air-brake if moving fast North from Wind Bridge BLJ, then ride/LJ straight to [23] near Flag!
    if abs(jc.read_f32(run.b, ms + 0x54)) > 45.0:
        for _ in range(12):
            mx, my, mz = run.pos()
            if mz < -4350.0:
                break
            sx, sy = run.stick_toward(-(7150.0 - mx), -(-4750.0 - mz), 127)
            run.step(0, sx, sy)
        run.step(S.BTN_A, 0, 0)
        run.step(S.BTN_Z, 0, 0)
        for _ in range(18):
            if run.act() == 0x0080023c:
                run.step(S.BTN_A, 0, 0)
                break
            if (run.act() & 0x800) == 0 and abs(jc.read_f32(run.b, ms + 0x54)) < 15.0:
                break
            run.step(0, 0, 0)
    print(f"  [POST-WB] r={len(run.inps)-F.ENTRY_39F5} (+{len(run.inps)-F.ENTRY_39F5-r_d9}f) c={run.coins()} pos={[round(x) for x in run.pos()]}", flush=True)

    # Now kill [23] RIGHT NEXT TO THE FLAG (+5c -> 100c!)!
    run.walk_smart(7200, -4550, tol=250, max_f=65, use_lj=True)
    kill_flag_goomba(run, 23, max_f=110)
    print(f"[PRE-100c AT FLAG!!] r={len(run.inps)-F.ENTRY_39F5} (+{len(run.inps)-F.ENTRY_39F5-r_d9}f) c={run.coins()} flag_won={run.flag_won()} pos={[round(x) for x in run.pos()]}", flush=True)

    if run.coins() >= 100:
        # 100c STAR FIRST!
        run.grab_star_obj(is_100c=True, max_f=300)
        print(f"[POST-100c] r={len(run.inps)-F.ENTRY_39F5} (+{len(run.inps)-F.ENTRY_39F5-r_d9}f) st={run.stars()} c={run.coins()} flag_won={run.flag_won()} pos={[round(x) for x in run.pos()]}", flush=True)
        # Short sprint North-East (staying East of Warp Pipe!) to Koopa at Flag (7350, -6220)!
        if run.pos()[2] > -5650:
            run.walk_smart(7380, -5450, tol=160, max_f=45, use_lj=True)
        run.walk_smart(7350, -6220, tol=120, max_f=65, use_lj=False)
        for _ in range(25):
            if run.pos()[1] <= -1525.0 and run.act() in (0x0c400201, 0x04000440, 0x0c00023e):
                break
            run.step(0, 0, 0)
        print(f"[AT FLAG] r={len(run.inps)-F.ENTRY_39F5} (+{len(run.inps)-F.ENTRY_39F5-r_d9}f) flag_won={run.flag_won()} pos={[round(x) for x in run.pos()]} act={run.act():#x}", flush=True)
        for wf in range(900):
            ks = [o for o in run.find_objs(beh=0x7f9250) if o[7] == 3]
            if ks and ks[0][6] == 6:
                print(f"  [koopa_wait] Koopa arrived after +{wf}f (r={len(run.inps)-F.ENTRY_39F5}, +{len(run.inps)-F.ENTRY_39F5-r_d9}f)!", flush=True)
                break
            run.step(0, 0, 0)
        if run.level() == 13 and run.stars() == 80:
            run.talk_koopa_and_mash(target_dialog=31, max_walk=260)
            run.grab_star_obj(is_100c=False, max_f=450)
            for _ in range(220):
                if run.level() == 6:
                    break
                run.step(0, 0, 0)
            thi_mask = jc.read_i8(run.b, jc.JP["gSaveBuffer"] + 0x0c + 12) & 0xff
            dur = len(run.inps) - F.ENTRY_39F5
            print(f"=== FINAL: len={len(run.inps)} dur={dur}f lv={run.level()}A{run.area()} st={run.stars()} thi_mask={thi_mask:#04x} ===", flush=True)
            if run.level() == 6 and run.stars() == 81 and thi_mask == 0x47:
                S.save_m64(OUT_FAST, hdr, run.inps)
                print(f"SAVED VERIFIED {OUT_FAST} (dur={dur}f)!!", flush=True)


if __name__ == "__main__":
    main()
