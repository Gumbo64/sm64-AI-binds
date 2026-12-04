#!/usr/bin/env python3
"""Build verified Frame-0 v077_cache_east61c.m64 (r~1,225, c=61 at East Plateau (2983,-511,2827))."""
import ctypes, math, pathlib, random, sys

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "tools/old_star_opt/coin100-runner"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
import solve_v077_full as S
from solve_v077_clean import CleanV077
import solve_v077_fast as F

OUT_EAST61 = ROOT / "runs/old_star_opt/coin100-runner/v077_cache_east61c.m64"


def main():
    gen = SM64GameGenerator(open(S.WASM_JP, "rb").read())
    hdr, inps_39f5 = S.load_m64(F.SEED_39F5)
    ms = jc.JP["gMarioStates"]
    ref_b1 = F.record_ref(gen, inps_39f5, F.ENTRY_39F5 + 252, F.ENTRY_39F5 + 592)

    CACHE_BLJ27 = ROOT / "runs/old_star_opt/coin100-runner/v077_cache_blj27c.m64"
    if CACHE_BLJ27.exists():
        _, b27_inps = S.load_m64(CACHE_BLJ27)
        g = gen.create_game()
        for p in b27_inps: g.step_game(GamePad(*p))
        run = CleanV077(gen, g, list(b27_inps))
        mlen = g.memory.data_len(g.store)
        print(f"[BLJ27 CACHED] r={len(run.inps)-F.ENTRY_39F5} c={run.coins()} pos={[round(x,1) for x in run.pos()]} ko={[round(x,1) for x in run.obj_info(38)[3:6]]}", flush=True)
    else:
        # === 1. Spawn Beach r=229 -> Coin 114 (+1c -> 10c) -> [65] (+5c) -> [66] (+5c -> 20c at r=399!) ===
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
        print(f"[SPAWN] r={len(run.inps)-F.ENTRY_39F5} c={run.coins()} pos={[round(x) for x in run.pos()]}", flush=True)

        _, inps_a3 = S.load_m64(ROOT / "runs/old_star_opt/coin100-runner/v077_cache_a3_31c.m64")
        ref_a3 = F.record_ref(gen, inps_a3, F.ENTRY_39F5 + 422, F.ENTRY_39F5 + 656)
        tx0, ty0, tz0 = ref_a3[0][0][0]
        for f in range(22):
            mx, my, mz = run.pos()
            if math.hypot(tx0 - mx, tz0 - mz) < 95.0: break
            sx, sy = run.stick_toward(tx0 - mx, tz0 - mz, 127)
            run.step(0, sx, sy)
        for _ in range(10):
            if run.act() == 0x0c400201 and abs(jc.read_f32(run.b, ms + 0x54)) < 1e-4: break
            run.step(0, 0, 0)
        run.step(0, 0, 0); run.step(0, 0, 0)
        mlen = g.memory.data_len(g.store)
        for idx, (a, b_) in enumerate([(0, 45), (45, 85), (85, 125), (125, 163)]):
            F.replay_chunk_locked(run, ref_a3, a, b_, iters=3000, seed=80 + idx, label=f"a3_{a}_{b_}", w_pos=30.0, w_vel=8.0, w_fv=40.0, w_yaw=0.5)
        snap163 = ctypes.string_at(run.b, mlen)
        base37 = []
        for k in range(163, 200):
            p = list(F.exact_remap_pad(run.b, ref_a3[k][0][5], *ref_a3[k][1]))
            g.step_game(GamePad(*p)); base37.append(p)
        r200 = ref_a3[200][0]
        def ev200(sq):
            ctypes.memmove(run.b, snap163, mlen)
            min_d = 1e9
            for kk, p in enumerate(sq):
                g.step_game(GamePad(*p))
                if 12 <= kk <= 19:
                    cs = run.find_objs(it=0x10, near=run.pos(), rad=400)
                    mx, my, mz = run.pos()
                    for o in cs:
                        d = math.dist((mx, my, mz), (o[3], o[4], o[5]))
                        if d < min_d: min_d = d
            st = F.get_mstate(run.b); dp = math.dist(st[0], r200[0])
            if st[6] >= 25:
                return (0.0 if st[4] == r200[4] else 10000.0) + 120.0 * dp + 30.0 * math.dist(st[1], r200[1]) + 350.0 * abs(st[2] - r200[2]) + 2.0 * abs(F.ang_diff(st[3], r200[3])), st
            return 50000.0 + min_d * 200.0 + 5.0 * dp, st
        bc200, bs200 = ev200(base37)
        rng200 = random.Random(84)
        for it in range(18000):
            if bs200[6] >= 25 and math.dist(bs200[0], r200[0]) < 0.05 and abs(bs200[2] - r200[2]) < 0.05 and bs200[4] == r200[4]: break
            cand = [list(x) for x in base37]
            sc = 45 if bs200[6] < 25 else (20 if it < 8000 else (6 if it < 14000 else 2))
            for _ in range(rng200.choice([1, 2])):
                j = rng200.randrange(37)
                cand[j][1] = max(-128, min(127, cand[j][1] + rng200.randint(-sc, sc)))
                cand[j][2] = max(-128, min(127, cand[j][2] + rng200.randint(-sc, sc)))
            c_, s_ = ev200(cand)
            if c_ < bc200: bc200, base37, bs200 = c_, cand, s_
        ctypes.memmove(run.b, snap163, mlen)
        for p in base37: run.step(*p)
        print(f"  [a3_163_200 5/5!] dp={math.dist(bs200[0],r200[0]):.3f} fv={bs200[2]:.2f}/{r200[2]:.2f} c={bs200[6]}", flush=True)
        for idx, (a, b_) in enumerate([(200, 212), (212, 222)]):
            F.replay_chunk_locked(run, ref_a3, a, b_, iters=6500, seed=85 + idx, label=f"a3_{a}_{b_}", w_pos=80.0, w_vel=20.0, w_fv=120.0, w_yaw=1.5)
        prev_a = False
        for f in range(32):
            fv = jc.read_f32(run.b, ms + 0x54); act = run.act(); at = jc.read_u16(run.b, ms + 0x1a)
            if fv <= -215.0 and at >= 5: break
            if fv <= -215.0: btn, sx, sy = 0, 0, 0; prev_a = False
            elif act == 0x479 and not prev_a: btn, sx, sy = 40960, 83, 20; prev_a = True
            else: btn, sx, sy = 8192, 98, 20; prev_a = False
            run.step(btn, sx, sy)
        for kk in (200, 201):
            p = F.exact_remap_pad(run.b, ref_b1[kk][0][5], *ref_b1[kk][1]); run.step(*p)
        F.replay_chunk_locked(run, ref_b1, 204, 215, iters=3500, seed=106, label="blj_204_215", w_pos=40.0, w_vel=10.0, w_fv=50.0, w_yaw=0.5)
        F.replay_chunk_locked(run, ref_b1, 215, 232, iters=3500, seed=107, label="blj_215_232", w_pos=40.0, w_vel=10.0, w_fv=50.0, w_yaw=0.5)
        S.save_m64(CACHE_BLJ27, hdr, run.inps)
        print(f"[SAVED BLJ27] r={len(run.inps)-F.ENTRY_39F5} c={run.coins()} pos={[round(x,1) for x in run.pos()]} ko={[round(x,1) for x in run.obj_info(38)[3:6]]}", flush=True)
    # Instant dead-stop brake: 1f neutral (clear A edge!) -> BTN_A (jump) -> BTN_Z on first airborne frame ((act & 0x800) != 0)!
    run.step(0, 0, 0)
    run.step(S.BTN_A, 0, 0)
    did_z = False
    for _ in range(35):
        a = run.act()
        if not did_z and (a & 0x800) != 0:
            run.step(S.BTN_Z, 0, 0)
            did_z = True
        else:
            run.step(0, 0, 0)
        if did_z and run.act() in (0x0c00023e, 0x0c400201, 0x04000440):
            break
    print(f"[POST BRAKE] r={len(run.inps)-F.ENTRY_39F5} did_z={did_z} pos={[round(x,1) for x in run.pos()]} fv={jc.read_f32(run.b, ms+0x54):.1f} act={run.act():#x} ko={[round(x,1) for x in run.obj_info(38)[3:6]]}", flush=True)
    # 1. Punch Koopa[38] off its shell -> mount shell immediately -> run over Naked Koopa (+5c Blue Coin -> c=32!) -> climb straight to L13A3 door!
    c_pre = run.coins()
    # Step A: Kick Koopa off shell & mount shell!
    for f in range(130):
        if run.act() in (0x20810446, 0x0281089a, 0x0281089b, 0x2081089a, 0x2081089b):
            break
        shs = run.find_objs(beh=0x7f6ad0, near=run.pos(), rad=2200)
        if shs:
            so = shs[0]; mx, my, mz = run.pos()
            sx, sy = run.stick_toward(so[3] - mx, so[5] - mz, 127)
            btn = S.BTN_A if run.act() in (0x00880456, 0x0100088a) else 0
            run.step(btn, sx, sy); continue
        ko = run.obj_info(38)
        if ko is None or ko[1] != 0x7f9250:
            run.step(0, 0, 0); continue
        mx, my, mz = run.pos(); dx, dz = ko[3] - mx, ko[5] - mz
        sx, sy = run.stick_toward(dx, dz, 127)
        btn = S.BTN_B if (math.hypot(dx, dz) < 170 and run.act() in (0x04000440, 0x0c400201)) else (S.BTN_A if run.act() in (0x00880456, 0x0100088a) else 0)
        run.step(btn, sx, sy)
    print(f"[SHELL MOUNT] r={len(run.inps)-F.ENTRY_39F5} c={run.coins()} act={run.act():#x} pos={[round(x) for x in run.pos()]} ko={[round(x) for x in (run.obj_info(38) or [0]*6)[3:6]]}", flush=True)
    # Step B: Kill Naked Koopa on shell & grab +5c Blue Coin -> c=32!
    for f in range(150):
        if run.coins() >= c_pre + 5:
            break
        bcs = run.find_objs(it=0x10, near=run.pos(), rad=1600)
        if bcs:
            bcs.sort(key=lambda o: math.hypot(o[3] - run.pos()[0], o[5] - run.pos()[2]))
            dx, dz = bcs[0][3] - run.pos()[0], bcs[0][5] - run.pos()[2]
            sx, sy = run.stick_toward(dx, dz, 127 if math.hypot(dx, dz) > 220 else 75)
            run.step(0, sx, sy); continue
        ko = run.obj_info(38)
        if ko is None or ko[1] != 0x7f9250:
            run.step(0, 0, 0); continue
        dx, dz = ko[3] - run.pos()[0], ko[5] - run.pos()[2]
        sx, sy = run.stick_toward(dx, dz, 127 if math.hypot(dx, dz) > 250 else 80)
        run.step(0, sx, sy)
    print(f"[POST NAKED KOOPA] r={len(run.inps)-F.ENTRY_39F5} c={c_pre}->{run.coins()} pos={[round(x) for x in run.pos()]} act={run.act():#x}", flush=True)
    # Climb straight up Center Canyon to L13A3 door!
    shell_wps = [(200, 2800, 260), (1400, 2050, 240), (1550, 1550, 200), (940, 1090, 90), (500, 1050, 90), (430, 717, 60)]
    prev_a = False
    for wi, (wx, wz, wtol) in enumerate(shell_wps):
        for sf in range(110):
            if run.area() == 3: break
            mx, my, mz = run.pos(); dx, dz = wx - mx, wz - mz
            if math.hypot(dx, dz) < wtol: break
            act = run.act()
            if wi >= 4 and act == 0x0281089a and mx < 980.0: sx, sy = run.stick_toward(1.0, -0.25, 127)
            elif wi == 5 and mz > 950.0: sx, sy = run.stick_toward(180.0 if mx < 470.0 else (460.0 - mx), -260.0, 127)
            else: sx, sy = run.stick_toward(dx, dz, 127)
            want_hop = (wi <= 2 and mx > 100.0) or (wi == 4 and mx > 580.0)
            if want_hop and act == 0x20810446 and not prev_a: btn = S.BTN_A; prev_a = True
            elif (wi <= 2) and act == 0x0281089a: btn = S.BTN_A; prev_a = True
            else: btn = 0; prev_a = False
            run.step(btn, sx, sy)
            if wi == 5 and act == 0x20810446 and my >= -520.0 and 350.0 <= mx <= 560.0 and mz <= 1300.0:
                run.step(S.BTN_Z, 0, 0); break
        if run.area() == 3: break
    print(f"[POST CLIMB] r={len(run.inps)-F.ENTRY_39F5} c={run.coins()} pos={[round(x) for x in run.pos()]} A{run.area()}", flush=True)
    assert run.coins() >= 32, f"coins only {run.coins()}"
    for _ in range(55):
        if run.act() == 0x00001300 or run.area() == 3: break
        mx, my, mz = run.pos()
        if run.act() == 0x20810446 and my >= -520.0 and 300.0 <= mx <= 580.0 and mz <= 1300.0:
            run.step(S.BTN_Z, 0, 0); continue
        sx, sy = run.stick_toward(410 - mx, 717 - mz, 127)
        run.step(0, sx, sy)
    g2 = gen.create_game()
    for p in run.inps[:-35]: g2.step_game(GamePad(*p))
    r2 = CleanV077(gen, g2, list(run.inps[:-35]))
    door_i = None
    for i in range(len(run.inps) - 35, len(run.inps)):
        r2.step(*run.inps[i])
        if r2.act() == 0x00001300:
            door_i = i; break
    snap_d = ctypes.string_at(r2.b, mlen)
    cdown = inps_39f5[F.ENTRY_39F5 + 590]
    a3_inps = None
    for fire_at in range(16, 26):
        ctypes.memmove(r2.b, snap_d, mlen)
        for t in range(fire_at + 4):
            g2.step_game(GamePad(*(cdown if t == fire_at else (0, 0, 0))))
            if r2.area() == 3 and r2.act() == 0x800380:
                cam = jc.read_i16(r2.b, jc.read_u32(r2.b, jc.JP["gCamera"]) + 2)
                if cam == -32768:
                    a3_inps = list(run.inps[:door_i + 1]) + [(cdown if k == fire_at else (0, 0, 0)) for k in range(t + 1)]
                    print(f"[L13A3 ENTRY] r={len(a3_inps)-F.ENTRY_39F5} c={r2.coins()} cam={cam}!", flush=True)
                break
        if a3_inps is not None: break
    assert a3_inps is not None, "cam=-32768 failed!"

    # === 3. Verbatim L13A3 + 1u nudge for 5/5 of [2] (+29c -> c=61!) ===
    l13a3 = list(inps_39f5[F.ENTRY_39F5 + 591 : F.ENTRY_39F5 + 1012])
    g3 = gen.create_game()
    for p in a3_inps: g3.step_game(GamePad(*p))
    for p in l13a3[:310]: g3.step_game(GamePad(*p))
    r3 = CleanV077(gen, g3, list(a3_inps) + l13a3[:310])
    snap310 = ctypes.string_at(r3.b, mlen)
    for p in l13a3[310:]: g3.step_game(GamePad(*p))
    base_end = F.get_mstate(r3.b)
    want_c_east = r3.coins() + (1 if r3.coins() < 61 else 0)
    if base_end[6] < want_c_east:
        tail = [list(x) for x in l13a3[310:]]
        def ev_tail(sq):
            ctypes.memmove(r3.b, snap310, mlen)
            min_c16 = 1e9
            for idx, p in enumerate(sq):
                g3.step_game(GamePad(*p))
                if idx == 48:
                    mx, my, mz = r3.pos()
                    min_c16 = math.hypot(mx - 870.0, mz - 2508.0)
            st = F.get_mstate(r3.b)
            dp = math.dist(st[0], base_end[0])
            if st[6] >= want_c_east:
                return dp * 5.0 + (20000.0 if st[0][1] < -530.0 else 0.0), st
            return 50000.0 + min_c16 * 50.0 + dp * 2.0 + (20000.0 if st[0][1] < -530.0 else 0.0), st
        bc, bs = ev_tail(tail)
        rng4 = random.Random(7)
        for it in range(1200):
            if bs[6] >= want_c_east and math.dist(bs[0], base_end[0]) < 150.0 and bs[0][1] >= -530.0: break
            cand = [list(x) for x in tail]
            for _ in range(rng4.choice([1, 2])):
                j = rng4.randrange(0, 52)
                cand[j][1] = max(-128, min(127, cand[j][1] + rng4.randint(-35, 35)))
                cand[j][2] = max(-128, min(127, cand[j][2] + rng4.randint(-35, 35)))
            c, s = ev_tail(cand)
            if c < bc: bc, tail, bs = c, cand, s
        ctypes.memmove(r3.b, snap310, mlen)
        for p in tail: r3.step(*p)
    else:
        ctypes.memmove(r3.b, snap310, mlen)
        for p in l13a3[310:]: r3.step(*p)
    print(f"=== SAVING {OUT_EAST61}: r={len(r3.inps)-F.ENTRY_39F5} c={r3.coins()} pos={[round(x,1) for x in r3.pos()]} ===", flush=True)
    S.save_m64(OUT_EAST61, hdr, r3.inps)


if __name__ == "__main__":
    main()
