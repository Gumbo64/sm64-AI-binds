#!/usr/bin/env python3
"""Fast <= 2,500f Frame-0 solver for V077 THI:100c+S3 (strict order: 100c FIRST -> S3 SECOND -> L6A2).

Zero RAM edits, bit-exact v076_s1s2_prefix.m64 prefix (from v077_39f5_r1252.m64).
"""
import ctypes, math, pathlib, random, sys

ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
sys.path.insert(0, str(ROOT / "tools/old_star_opt/coin100-runner"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
import solve_v077_full as S
from solve_v077_clean import CleanV077

SEED_39F5 = ROOT / "runs/old_star_opt/coin100-runner/v077_39f5_r1252.m64"
SEED_1805 = ROOT / "runs/old_star_opt/coin100-runner/v077_seed_r1805.m64"
OUT_FAST = ROOT / "runs/old_star_opt/coin100-runner/v077_thi_100c_s3_fast.m64"
ENTRY_39F5 = 133074
ENTRY_1805 = 133065


def get_mstate(b):
    ms = jc.JP["gMarioStates"]
    p = (jc.read_f32(b, ms + 0x3c), jc.read_f32(b, ms + 0x40), jc.read_f32(b, ms + 0x44))
    v = (jc.read_f32(b, ms + 0x48), jc.read_f32(b, ms + 0x4c), jc.read_f32(b, ms + 0x50))
    fv = jc.read_f32(b, ms + 0x54)
    yaw = jc.read_i16(b, ms + 0x2e)
    act = jc.read_u32(b, ms + 0x0c)
    cam = jc.read_i16(b, jc.read_u32(b, jc.JP["gCamera"]) + 0x02)
    c = jc.read_i16(b, ms + 0xa8)
    return p, v, fv, yaw, act, cam, c


def ang_diff(a, b):
    d = (a - b) & 0xffff
    return d - 65536 if d >= 32768 else d


def record_ref(gen, inps, start_i, end_i):
    g = gen.create_game()
    b = ctypes.addressof(g.memory.data_ptr(g.store).contents)
    for btn, sx, sy in inps[:start_i]:
        g.step_game(GamePad(btn, sx, sy))
    out = []
    for btn, sx, sy in inps[start_i:end_i]:
        st = get_mstate(b)
        g.step_game(GamePad(btn, sx, sy))
        out.append((st, (btn, sx, sy)))
    out.append((get_mstate(b), (0, 0, 0)))
    return out


def sm64_adj(v):
    if v <= -8:
        return float(v + 6)
    if v >= 8:
        return float(v - 6)
    return 0.0


def sm64_intended(sx, sy, cam):
    ax, ay = sm64_adj(sx), sm64_adj(sy)
    mag = math.hypot(ax, ay)
    if mag == 0.0:
        return 0.0, cam & 0xffff
    if mag > 64.0:
        mag = 64.0
    imag = (mag / 64.0) ** 2 * 32.0
    iyaw = (int(round(math.atan2(ax, -ay) * 32768.0 / math.pi)) + cam) & 0xffff
    return imag, iyaw


def exact_remap_pad(b, ref_cam, btn, sx, sy):
    ax, ay = sm64_adj(sx), sm64_adj(sy)
    if ax == 0.0 and ay == 0.0:
        return [btn, 0, 0]
    lc = jc.read_i16(b, jc.read_u32(b, jc.JP["gCamera"]) + 0x02)
    if lc == ref_cam:
        return [btn, sx, sy]
    ref_imag, ref_iyaw = sm64_intended(sx, sy, ref_cam)
    rel = ((ref_iyaw - lc) & 0xffff) * math.pi / 32768.0
    if rel > math.pi:
        rel -= 2.0 * math.pi
    rmag = math.hypot(ax, ay)
    tmag = 95.0 if rmag >= 64.0 else rmag
    tax, tay = tmag * math.sin(rel), -tmag * math.cos(rel)
    inv = lambda a: int(round(a + 6.0)) if a > 0.5 else (int(round(a - 6.0)) if a < -0.5 else 0)
    cx, cy = max(-128, min(127, inv(tax))), max(-128, min(127, inv(tay)))
    best_c, best_xy = 1e18, (cx, cy)
    for dx in range(-4, 5):
        nx = max(-128, min(127, cx + dx))
        for dy in range(-4, 5):
            ny = max(-128, min(127, cy + dy))
            im, iy = sm64_intended(nx, ny, lc)
            dyaw = abs(((iy - ref_iyaw + 32768) % 65536) - 32768)
            dmag = abs(im - ref_imag)
            cost = dyaw * 0.02 + dmag * 25.0
            if cost < best_c:
                best_c, best_xy = cost, (nx, ny)
    return [btn, best_xy[0], best_xy[1]]


def guided_step(run, st_k, pad_k, ref_next):
    btn, sx, sy = pad_k
    p_pad = exact_remap_pad(run.b, st_k[5], btn, sx, sy)
    mlen = run.g.memory.data_len(run.g.store)
    snap = ctypes.string_at(run.b, mlen)
    run.g.step_game(GamePad(*p_pad))
    st = get_mstate(run.b)
    dp = math.dist(st[0], ref_next[0])
    dfv = abs(st[2] - ref_next[2])
    dy = abs(ang_diff(st[3], ref_next[3]))
    if st[4] != ref_next[4] or dp > 0.02 or dfv > 0.02 or dy > 2:
        best_pad = p_pad
        best_c = (0.0 if st[4] == ref_next[4] else 5000.0) + 40.0 * dp + 60.0 * dfv + 0.1 * dy
        rings = ((24, 6), (6, 2), (2, 1)) if (st[4] != ref_next[4] or dp > 0.3 or dfv > 0.3 or dy > 20) else ((6, 2), (2, 1))
        for rad, step in rings:
            bcx, bcy = best_pad[1], best_pad[2]
            for dx in range(-rad, rad + 1, step):
                nx = max(-128, min(127, bcx + dx))
                for dy_ in range(-rad, rad + 1, step):
                    ny = max(-128, min(127, bcy + dy_))
                    ctypes.memmove(run.b, snap, mlen)
                    run.g.step_game(GamePad(btn, nx, ny))
                    s2 = get_mstate(run.b)
                    c2 = (
                        (0.0 if s2[4] == ref_next[4] else 5000.0)
                        + 40.0 * math.dist(s2[0], ref_next[0])
                        + 60.0 * abs(s2[2] - ref_next[2])
                        + 0.1 * abs(ang_diff(s2[3], ref_next[3]))
                    )
                    if c2 < best_c:
                        best_c = c2
                        best_pad = [btn, nx, ny]
        ctypes.memmove(run.b, snap, mlen)
        run.step(*best_pad)
        return best_pad
    else:
        run.inps.append(tuple(p_pad))
        return p_pad


def hill_lock(run, base_seq, target_st, *, iters=2000, seed=42, w_pos=15.0, w_vel=5.0, w_fv=15.0, w_yaw=0.2, req_act=None, label="lock"):
    mlen = run.g.memory.data_len(run.g.store)
    snap = ctypes.string_at(run.b, mlen)
    rp, rv, rfv, ryaw, ract, rcam, _ = target_st
    want_act = req_act if req_act is not None else ract

    def eval_seq(seq):
        ctypes.memmove(run.b, snap, mlen)
        for btn, sx, sy in seq:
            run.g.step_game(GamePad(btn, sx, sy))
        st = get_mstate(run.b)
        p, v, fv, yaw, act, cam, _ = st
        dp = math.dist(p, rp)
        dv = math.dist(v, rv)
        dy = abs(ang_diff(yaw, ryaw))
        cost = w_pos * dp + w_vel * dv + w_fv * abs(fv - rfv) + w_yaw * dy
        if want_act is not None and act != want_act:
            cost += 5000.0
        return cost, st

    best = [list(x) for x in base_seq]
    bc, bs = eval_seq(best)
    rng = random.Random(seed)
    n = len(best)
    for it in range(iters):
        if bc < 0.05 and (want_act is None or bs[4] == want_act):
            break
        cand = [list(x) for x in best]
        sc = 35 if it < iters * 0.35 else (12 if it < iters * 0.7 else 2)
        km = rng.choice([1, 1, 2]) if it < iters * 0.5 else 1
        for _ in range(km):
            j = rng.randrange(n)
            cand[j][1] = max(-128, min(127, cand[j][1] + rng.randint(-sc, sc)))
            cand[j][2] = max(-128, min(127, cand[j][2] + rng.randint(-sc, sc)))
        c, s = eval_seq(cand)
        if c < bc:
            bc, best, bs = c, cand, s
    ctypes.memmove(run.b, snap, mlen)
    for btn, sx, sy in best:
        run.step(btn, sx, sy)
    dp = math.dist(bs[0], rp)
    print(f"  [{label}] cost={bc:.2f} dp={dp:.3f} fv={bs[2]:.1f}/{rfv:.1f} yaw={bs[3]}/{ryaw} act={bs[4]:#x}/{want_act:#x} c={bs[6]}", flush=True)
    return bs


def replay_chunk_locked(run, ref, k0, k1, iters=2200, seed=7, label="chunk", w_pos=15.0, w_vel=4.0, w_fv=15.0, w_yaw=0.2, direct_tol=0.08):
    mlen = run.g.memory.data_len(run.g.store)
    snap0 = ctypes.string_at(run.b, mlen)
    n0 = len(run.inps)
    base = []
    for k in range(k0, k1):
        p = guided_step(run, ref[k][0], ref[k][1], ref[k + 1][0])
        base.append(list(p))
    st_end = get_mstate(run.b)
    dp_end = math.dist(st_end[0], ref[k1][0][0])
    if dp_end < direct_tol and st_end[4] == ref[k1][0][4] and abs(st_end[2] - ref[k1][0][2]) < 0.15:
        print(f"  [{label}] direct guided OK dp={dp_end:.3f} fv={st_end[2]:.1f} c={st_end[6]}", flush=True)
        return st_end
    ctypes.memmove(run.b, snap0, mlen)
    del run.inps[n0:]
    return hill_lock(run, base, ref[k1][0], iters=iters, seed=seed, w_pos=w_pos, w_vel=w_vel, w_fv=w_fv, w_yaw=w_yaw, label=label)


def snap_idle_fast(run, target_st, max_f=16, iters=6500, seed=11, label="snap_idle"):
    """Fast reliable snap to idle target with tree avoidance + bounded micro-steps so dp < 0.005."""
    tx, ty, tz = target_st[0]
    tyaw = target_st[3]
    if run.pos()[0] > -2450.0 and tx < -2900.0:
        run.walk_smart(-2650.0, 2860.0, tol=220.0, max_f=45, use_lj=True)
        run.walk_smart(tx, tz, tol=150.0, max_f=55, use_lj=True)
    run.walk_smart(tx, tz, tol=20.0, max_f=100, use_lj=False)
    for _ in range(18):
        if run.act() == 0x0c400201 and abs(jc.read_f32(run.b, jc.JP["gMarioStates"] + 0x54)) < 1e-4:
            break
        run.step(0, 0, 0)
    for _ in range(10):
        mx, my, mz = run.pos()
        d = math.hypot(tx - mx, tz - mz)
        if d < 10.0:
            break
        sx, sy = run.stick_toward(tx - mx, tz - mz, min(95, max(24, int(d * 3.5))))
        run.step(0, sx, sy)
        for _ in range(10):
            if run.act() == 0x0c400201 and abs(jc.read_f32(run.b, jc.JP["gMarioStates"] + 0x54)) < 1e-4:
                break
            run.step(0, 0, 0)
    mlen = run.g.memory.data_len(run.g.store)
    snap = ctypes.string_at(run.b, mlen)
    rng = random.Random(seed)
    n_act = max_f - 5
    best = [[0, 0, 0] for _ in range(max_f)]

    def ev(seq):
        ctypes.memmove(run.b, snap, mlen)
        for btn, sx, sy in seq:
            run.g.step_game(GamePad(btn, sx, sy))
        p, v, fv, yaw, act, cam, c = get_mstate(run.b)
        return 50.0 * math.dist(p, (tx, ty, tz)) + 5.0 * abs(fv) + 0.5 * abs(ang_diff(yaw, tyaw)) + (5000.0 if act != 0x0c400201 else 0.0)

    bc = ev(best)
    for it in range(iters):
        if bc < 0.05:
            break
        cand = [list(x) for x in best]
        sc = 45 if it < iters * 0.3 else (15 if it < iters * 0.65 else 2)
        j = rng.randrange(n_act)
        cand[j][1] = max(-128, min(127, cand[j][1] + rng.randint(-sc, sc)))
        cand[j][2] = max(-128, min(127, cand[j][2] + rng.randint(-sc, sc)))
        c = ev(cand)
        if c < bc:
            bc, best = c, cand
    ctypes.memmove(run.b, snap, mlen)
    for btn, sx, sy in best:
        run.step(btn, sx, sy)
    st = get_mstate(run.b)
    print(f"  [{label}] dp={math.dist(st[0], (tx, ty, tz)):.4f} dy={abs(ang_diff(st[3], tyaw))} act={st[4]:#x} r={len(run.inps)-ENTRY_39F5}", flush=True)


def gp_goomba_fast(run, near_xy, rad=2200, use_lj=True):
    """Fast 1-shot Huge Goomba GP: LJ approach to dist=360, then clean 2f-A+Z GP (zero stomps!), immediate coin grab."""
    ms = jc.JP["gMarioStates"]
    c0 = run.coins()
    f0 = len(run.inps)
    gs = run.find_objs(beh=0x7f9420, near=(near_xy[0], 0, near_xy[1]), rad=rad)
    if not gs:
        print(f"  [gp_fast] NONE near {near_xy}", flush=True)
        return False
    gs.sort(key=lambda o: math.hypot(o[3] - near_xy[0], o[5] - near_xy[1]))
    gidx = gs[0][0]
    print(f"  [gp_fast] obj[{gidx}] at ({gs[0][3]:.0f},{gs[0][4]:.0f},{gs[0][5]:.0f}), c={c0}", flush=True)
    if use_lj:
        # Fast LJ close-in until within 560u (safely outside stomp range!), then settle briefly!
        for _ in range(70):
            info = run.obj_info(gidx)
            if info is None or info[1] != 0x7f9420:
                break
            mx, my, mz = run.pos()
            dx, dz = info[3] - mx, info[5] - mz
            dist = math.hypot(dx, dz)
            if dist <= 560.0:
                break
            sx, sy = run.stick_toward(dx, dz, 127)
            act = run.act()
            fv = jc.read_f32(run.b, ms + 0x54)
            if dist > 750.0 and fv > 24.0 and act == 0x04000440:
                ty = S.s16(int(round(math.atan2(dx, dz) * 32768.0 / math.pi)))
                if abs(S.ang_diff(run.yaw(), ty)) < 2500:
                    run.step(S.BTN_Z, sx, sy)
                    run.step(S.BTN_Z | S.BTN_A, sx, sy)
                    continue
            btn = S.BTN_A if act in (0x00880456, 0x0100088a, 0x00000380) else 0
            run.step(btn, sx, sy)
    for attempt in range(4):
        info = run.obj_info(gidx)
        if info is None or info[1] != 0x7f9420:
            break
        for f in range(95):
            info = run.obj_info(gidx)
            if info is None or info[1] != 0x7f9420:
                break
            mx, my, mz = run.pos()
            ox, oy, oz = info[3], info[4], info[5]
            dx, dz = ox - mx, oz - mz
            dist = math.hypot(dx, dz)
            act = run.act()
            if dist < 275 and abs(oy - my) < 100 and act in (0x04000440, 0x0c400201, 0x04000445, 0x00000443, 0x0c000230, 0x0c00023e):
                run.step(S.BTN_A, 0, 0)
                run.step(S.BTN_A, 0, 0)
                run.step(S.BTN_Z, 0, 0)
                for _ in range(24):
                    if run.coins() >= c0 + 5 or run.coins() >= 100:
                        break
                    run.step(0, 0, 0)
                    if run.act() in (0x0c00023e, 0x0c400201):
                        break
                break
            sx, sy = run.stick_toward(dx, dz, 127)
            btn = S.BTN_A if act in (0x00880456, 0x0100088a, 0x00000380) else 0
            run.step(btn, sx, sy)
        if run.coins() >= c0 + 5 or run.coins() >= 100 or run.find_objs(it=0x10, near=run.pos(), rad=850):
            break
    ok = run.collect_nearby_coins(5, rad=1100, max_f=70)
    print(f"  [gp_fast] {'OK' if ok else 'FAIL'} in {len(run.inps)-f0}f: c={c0}->{run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    return ok


def fast_canyon_cross(run):
    """Fast canyon cross East->West with early exit as soon as Mario lands on West Plateau (mx < -1120)."""
    f0 = len(run.inps)
    ms = jc.JP["gMarioStates"]
    run.walk_smart(3120, 2960, tol=50.0, max_f=110, use_lj=False)
    did_lj = False
    for _ in range(50):
        mx, my, mz = run.pos()
        fv = jc.read_f32(run.b, ms + 0x54)
        tx, tz = (2880, 2955) if mx > 2900.0 else (2623, 2812)
        sx, sy = run.stick_toward(tx - mx, tz - mz, 127)
        if not did_lj and fv >= 17.0 and mx <= 2840.0 and run.act() == 0x04000440:
            run.step(S.BTN_Z, sx, sy)
            run.step(S.BTN_A, sx, sy)
            did_lj = True
            break
        run.step(0, sx, sy)
    jumped_slide = False
    did_dj = False
    prev_a = True
    for f in range(95):
        mx, my, mz = run.pos()
        act = run.act()
        fv = jc.read_f32(run.b, ms + 0x54)
        if mx < -1120.0 and my >= -530.0 and act in (0x04000472, 0x04000470, 0x04000440, 0x0c400201, 0x0c000232):
            print(f"  [fast_canyon] LANDED West Plateau in {len(run.inps)-f0}f! pos=({mx:.0f},{my:.0f},{mz:.0f}) act={act:#x}", flush=True)
            return True
        if not jumped_slide:
            if act == 0x03000880:
                jumped_slide = True
            elif act == 0x00840452:
                yaw = jc.read_i16(run.b, ms + 0x2e)
                sx, sy = run.stick_toward(-200.0, -1000.0 if yaw > -17000 else 1000.0, 127)
                if fv >= 104.0 and not prev_a:
                    run.step(S.BTN_A, sx, sy)
                    prev_a = True
                    continue
                run.step(0, sx, sy)
                prev_a = False
                continue
            else:
                sx, sy = run.stick_toward(2623 - mx, 2812 - mz, 127)
                btn = S.BTN_A if (act == 0x03000888 and f < 6) else 0
                run.step(btn, sx, sy)
                prev_a = bool(btn)
                continue
        tx, tz = (920, 2925) if (not did_dj and mx > 900.0) else (-2000, 2780)
        sx, sy = run.stick_toward(tx - mx, tz - mz, 127)
        if act == 0x04000470 and not did_dj:
            run.step(S.BTN_A, sx, sy)
            did_dj = True
            prev_a = True
        elif act == 0x03000880:
            vy = jc.read_f32(run.b, ms + 0x4c)
            btn = S.BTN_A if (vy > 42.0 and prev_a) else 0
            run.step(btn, sx, sy)
            prev_a = bool(btn)
        elif act == 0x03000881:
            run.step(S.BTN_A, sx, sy)
            prev_a = True
        else:
            run.step(0, sx, sy)
            prev_a = False
    ok = run.pos()[0] < -950.0 and run.pos()[1] >= -540.0
    print(f"  [fast_canyon] {'OK' if ok else 'FAIL'} in {len(run.inps)-f0}f! pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    return ok


def fast_shell_climb(run, grab_flyguy=True):
    """Mount Green Koopa obj[38] (with LJ chase!), kill Naked Koopa (+5c) + Fly Guy [36] (+2c), climb straight to L13A3 door."""
    ms = jc.JP["gMarioStates"]
    f0 = len(run.inps)
    ks = [o for o in run.find_objs(beh=0x7f9250) if o[7] == 1]
    if not ks:
        print("  [fast_shell] NO Green Koopa!", flush=True)
        return False
    kidx = ks[0][0]
    lj_cd = 0
    for f in range(200):
        if run.act() in (0x20810446, 0x0281089a, 0x0281089b, 0x2081089a, 0x2081089b):
            break
        shells = run.find_objs(beh=0x7f6ad0, near=run.pos(), rad=1800)
        if shells:
            so = shells[0]
            mx, my, mz = run.pos()
            sx, sy = run.stick_toward(so[3] - mx, so[5] - mz, 127)
            btn = S.BTN_A if run.act() in (0x00880456, 0x0100088a) else 0
            run.step(btn, sx, sy)
            continue
        info = run.obj_info(kidx)
        if info is None or info[1] != 0x7f9250:
            run.step(0, 0, 0)
            continue
        mx, my, mz = run.pos()
        dx, dz = info[3] - mx, info[5] - mz
        dist = math.hypot(dx, dz)
        sx, sy = run.stick_toward(dx, dz, 127)
        act = run.act()
        btn = S.BTN_B if (dist < 170 and act in (0x04000440, 0x0c400201)) else (S.BTN_A if act in (0x00880456, 0x0100088a) else 0)
        run.step(btn, sx, sy)

    if run.act() not in (0x20810446, 0x0281089a, 0x0281089b, 0x2081089a, 0x2081089b):
        print(f"  [fast_shell] FAILED mount in {len(run.inps)-f0}f!", flush=True)
        return False
    c_sh = run.coins()
    # Kill Naked Koopa (+5c)
    for _ in range(95):
        if run.coins() >= c_sh + 5:
            break
        bcs = run.find_objs(it=0x10, near=run.pos(), rad=1100)
        if bcs:
            bcs.sort(key=lambda o: math.hypot(o[3] - run.pos()[0], o[5] - run.pos()[2]))
            sx, sy = run.stick_toward(bcs[0][3] - run.pos()[0], bcs[0][5] - run.pos()[2], 127)
            run.step(0, sx, sy)
            continue
        info = run.obj_info(kidx)
        if info is None or info[1] != 0x7f9250:
            break
        sx, sy = run.stick_toward(info[3] - run.pos()[0], info[5] - run.pos()[2], 127)
        run.step(0, sx, sy)
    print(f"  [fast_shell] post-naked-koopa +{len(run.inps)-f0}f c={c_sh}->{run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)

    # Bump Fly Guy [36] (any Fly Guy in South/Center Beach y<-1500, x<2000) for +2c!
    if grab_flyguy:
        c_fg = run.coins()
        fgs = [o for o in run.find_objs(beh=0x7f93d0) if o[4] < -1500 and o[3] < 2000]
        if fgs:
            fgs.sort(key=lambda o: math.hypot(o[3] - run.pos()[0], o[5] - run.pos()[2]))
            fg_idx = fgs[0][0]
            for f in range(85):
                if run.coins() >= c_fg + 2:
                    break
                cs = run.find_objs(it=0x10, near=run.pos(), rad=900)
                if cs:
                    cs.sort(key=lambda o: math.hypot(o[3] - run.pos()[0], o[5] - run.pos()[2]))
                    sx, sy = run.stick_toward(cs[0][3] - run.pos()[0], cs[0][5] - run.pos()[2], 127)
                    run.step(0, sx, sy)
                    continue
                fi = run.obj_info(fg_idx)
                if fi is None or fi[1] != 0x7f93d0:
                    break
                mx, my, mz = run.pos()
                dx, dz = fi[3] - mx, fi[5] - mz
                sx, sy = run.stick_toward(dx, dz, 127)
                btn = S.BTN_A if (math.hypot(dx, dz) < 380 and run.act() == 0x20810446) else 0
                run.step(btn, sx, sy)
        print(f"  [fast_shell] post-flyguy +{len(run.inps)-f0}f c={c_fg}->{run.coins()} fgs={len(fgs)}", flush=True)

    # Climb straight up Center Canyon to L13A3 door!
    shell_wps = [(200, 2800, 260), (1400, 2050, 240), (1550, 1550, 200), (940, 1090, 90), (500, 1050, 90), (430, 717, 60)]
    prev_a = False
    for wi, (wx, wz, wtol) in enumerate(shell_wps):
        for sf in range(110):
            if run.area() == 3:
                break
            mx, my, mz = run.pos()
            dx, dz = wx - mx, wz - mz
            if math.hypot(dx, dz) < wtol:
                break
            act = run.act()
            if wi >= 4 and act == 0x0281089a and mx < 980.0:
                sx, sy = run.stick_toward(1.0, -0.25, 127)
            elif wi == 5 and mz > 950.0:
                sx, sy = run.stick_toward(180.0 if mx < 470.0 else (460.0 - mx), -260.0, 127)
            else:
                sx, sy = run.stick_toward(dx, dz, 127)
            want_hop = (wi <= 2 and mx > 100.0) or (wi == 4 and mx > 580.0)
            if want_hop and act == 0x20810446 and not prev_a:
                btn = S.BTN_A
                prev_a = True
            elif (wi <= 2) and act == 0x0281089a:
                btn = S.BTN_A
                prev_a = True
            else:
                btn = 0
                prev_a = False
            run.step(btn, sx, sy)
            if wi == 5 and act == 0x20810446 and my >= -520.0 and 350.0 <= mx <= 560.0 and mz <= 1300.0:
                run.step(S.BTN_Z, 0, 0)
                break
        if run.area() == 3:
            break
    ok = (run.area() == 3) or (run.pos()[1] >= -535.0 and 280.0 <= run.pos()[0] <= 620.0 and run.pos()[2] <= 1360.0)
    print(f"  [fast_shell] CLIMB {'OK' if ok else 'FAIL'} in {len(run.inps)-f0}f! c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    return ok


def gp_clean_fast(run, gidx, use_lj=True):
    """Fast reliable 1-shot Huge Goomba GP by exact object index: LJ close-in to 420u, settle 1f, GP at dist<235."""
    ms = jc.JP["gMarioStates"]
    c0 = run.coins()
    f0 = len(run.inps)
    if use_lj:
        for _ in range(55):
            inf = run.obj_info(gidx)
            if inf is None or inf[1] != 0x7f9420:
                break
            mx, my, mz = run.pos()
            dx, dz = inf[3] - mx, inf[5] - mz
            dist = math.hypot(dx, dz)
            if dist <= 460.0:
                break
            sx, sy = run.stick_toward(dx, dz, 127)
            act = run.act()
            fv = jc.read_f32(run.b, ms + 0x54)
            if dist > 620.0 and fv > 24.0 and act == 0x04000440:
                ty = S.s16(int(round(math.atan2(dx, dz) * 32768.0 / math.pi)))
                if abs(S.ang_diff(run.yaw(), ty)) < 2500:
                    run.step(S.BTN_Z, sx, sy)
                    run.step(S.BTN_Z | S.BTN_A, sx, sy)
                    continue
            run.step(S.BTN_A if act in (0x00880456, 0x0100088a, 0x00000380) else 0, sx, sy)
    for attempt in range(4):
        inf = run.obj_info(gidx)
        if inf is None or inf[1] != 0x7f9420:
            break
        for _ in range(85):
            inf = run.obj_info(gidx)
            if inf is None or inf[1] != 0x7f9420:
                break
            mx, my, mz = run.pos()
            dx, dz = inf[3] - mx, inf[5] - mz
            dist = math.hypot(dx, dz)
            act = run.act()
            if dist < 245 and abs(inf[4] - my) < 100 and act in (0x04000440, 0x0c400201, 0x04000445, 0x00000443, 0x0c000230, 0x0c00023e):
                run.step(S.BTN_A, 0, 0)
                run.step(S.BTN_A, 0, 0)
                run.step(S.BTN_Z, 0, 0)
                for _ in range(24):
                    if run.coins() >= c0 + 5 or run.coins() >= 100:
                        break
                    run.step(0, 0, 0)
                    if run.act() in (0x0c00023e, 0x0c400201):
                        break
                break
            sx, sy = run.stick_toward(dx, dz, 127)
            run.step(S.BTN_A if act in (0x00880456, 0x0100088a, 0x00000380) else 0, sx, sy)
        if run.coins() >= c0 + 5 or run.coins() >= 100 or run.find_objs(it=0x10, near=run.pos(), rad=850):
            break
    ok = run.collect_nearby_coins(5, rad=1100, max_f=65)
    print(f"  [gp_clean] obj[{gidx}] {'OK' if ok else 'FAIL'} in {len(run.inps)-f0}f: c={c0}->{run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    return ok


def run_overhang_hyperwalk(run, ref_b4, want_all5_west=False):
    """Fast snap to r=1307 -> Overhang BLJ (fv=-385.03!) + HyperWalk (+9..10c West Ridge & North Bridge) -> Flag Peninsula!"""
    mlen = run.g.memory.data_len(run.g.store)
    snap_entry = ctypes.string_at(run.b, mlen)
    n_entry = len(run.inps)
    for wait_c in (0, 6, 12, 18, 24):
        ctypes.memmove(run.b, snap_entry, mlen)
        del run.inps[n_entry:]
        for _ in range(wait_c):
            run.step(0, 0, 0)
        c0 = run.coins()
        r0 = len(run.inps) - ENTRY_39F5
        snap_idle_fast(run, ref_b4[0][0], max_f=16, iters=6500, seed=11, label=f"snap_r1307_w{wait_c}")
        if math.dist(run.pos(), ref_b4[0][0][0]) > 0.05:
            continue
        replay_chunk_locked(run, ref_b4, 0, 52, iters=3000, seed=25, label="b4_0_52", w_pos=60.0, w_vel=15.0, w_fv=60.0, w_yaw=1.5)
        snap52 = ctypes.string_at(run.b, mlen)
        n52 = len(run.inps)
        got_blj = False
        for s_k69, tx_off in [(19, 0.00), (29, 0.06), (19, 0.08), (19, -0.08), (37, 0.04)]:
            ctypes.memmove(run.b, snap52, mlen)
            del run.inps[n52:]
            r69_orig = ref_b4[69][0]
            r69_tgt = ((r69_orig[0][0] + tx_off, r69_orig[0][1], r69_orig[0][2]),) + r69_orig[1:]
            base17 = []
            for k in range(52, 69):
                p = guided_step(run, ref_b4[k][0], ref_b4[k][1], ref_b4[k + 1][0])
                base17.append(list(p))
            ctypes.memmove(run.b, snap52, mlen)
            del run.inps[n52:]
            hill_lock(run, base17, r69_tgt, iters=5500, seed=s_k69, w_pos=150.0, w_vel=20.0, w_fv=150.0, w_yaw=3.0, label=f"lock_k69_o{tx_off:+.2f}")
            for k in range(69, 99):
                guided_step(run, ref_b4[k][0], ref_b4[k][1], ref_b4[k + 1][0])
            fv99 = jc.read_f32(run.b, jc.JP["gMarioStates"] + 0x54)
            print(f"  [post_blj99] w={wait_c} off={tx_off:+.2f} fv={fv99:.2f} act={run.act():#x} pos=({run.pos()[0]:.1f},{run.pos()[1]:.1f},{run.pos()[2]:.1f})", flush=True)
            if fv99 < -350.0 and run.act() == 0x479 and abs(run.pos()[0] + 2468.2) < 80.0:
                got_blj = True
                break
        if not got_blj:
            continue
        hw_chunks = [(99, 108), (108, 113), (113, 128), (128, 138), (138, 152), (152, 168), (168, 188), (188, 208)]
        ok = True
        for idx, (a, b_) in enumerate(hw_chunks):
            if a == 113 and want_all5_west:
                snap113 = ctypes.string_at(run.b, mlen)
                n113 = len(run.inps)
                c113 = run.coins()
                base15 = []
                for k in range(113, 128):
                    p = guided_step(run, ref_b4[k][0], ref_b4[k][1], ref_b4[k + 1][0])
                    base15.append(list(p))
                if run.coins() < c113 + 5:
                    r128 = ref_b4[128][0]
                    def ev128(sq):
                        ctypes.memmove(run.b, snap113, mlen)
                        min_c5 = 1e9
                        for kk_i, p in enumerate(sq):
                            run.g.step_game(GamePad(*p))
                            if kk_i >= 3:
                                mx, my, mz = run.pos()
                                d5 = math.hypot(mx + 4911.0, mz + 953.0)
                                if d5 < min_c5: min_c5 = d5
                        s = get_mstate(run.b)
                        if s[6] >= c113 + 5:
                            return (0.0 if s[4] == r128[4] else 10000.0) + 35.0 * math.dist(s[0], r128[0]) + 40.0 * abs(s[2] - r128[2]) + 0.5 * abs(ang_diff(s[3], r128[3])), s
                        return 60000.0 + min_c5 * 40.0 + 5.0 * math.dist(s[0], r128[0]), s
                    bc, bs = ev128(base15)
                    rngw = random.Random(32)
                    best15 = base15
                    for it in range(3000):
                        if bs[6] >= c113 + 5 and math.dist(bs[0], r128[0]) < 25.0: break
                        cand = [list(x) for x in best15]
                        sc = 35 if bs[6] < c113 + 5 else 8
                        for _ in range(rngw.choice([1, 2])):
                            j = rngw.randrange(15)
                            cand[j][1] = max(-128, min(127, cand[j][1] + rngw.randint(-sc, sc)))
                            cand[j][2] = max(-128, min(127, cand[j][2] + rngw.randint(-sc, sc)))
                        c, s = ev128(cand)
                        if c < bc: bc, best15, bs = c, cand, s
                    if bs[6] >= c113 + 5 and math.dist(bs[0], r128[0]) < 150.0:
                        ctypes.memmove(run.b, snap113, mlen)
                        del run.inps[n113:]
                        for p in best15: run.step(*p)
                        print(f"  [hw_113_128 +5/5!!] dp={math.dist(bs[0],r128[0]):.2f} fv={bs[2]:.1f} c={bs[6]}", flush=True)
                    else:
                        # ALWAYS restore exact base15 cleanly!
                        ctypes.memmove(run.b, snap113, mlen)
                        del run.inps[n113:]
                        for p in base15: run.step(*p)
                        print(f"  [hw_113_128 kept 4/5 cleanly] c={run.coins()} dp={math.dist(run.pos(), r128[0]):.2f}", flush=True)
                st = get_mstate(run.b)
            else:
                st = replay_chunk_locked(run, ref_b4, a, b_, iters=3000, seed=30 + idx, label=f"hw_{a}_{b_}", w_pos=35.0, w_vel=6.0, w_fv=35.0, w_yaw=0.3)
            if st[4] == 0x10208b0 or math.dist(st[0], ref_b4[b_][0][0]) > 400.0:
                print(f"  [OVERHANG RETRY] Chuckya/drift at hw_{a}_{b_} with wait_c={wait_c}, retrying...", flush=True)
                ok = False
                break
        if ok and run.pos()[0] > 4500.0 and run.pos()[2] < -4500.0:
            print(f"[OVERHANG BLJ+HW DONE] wait={wait_c} r={len(run.inps)-ENTRY_39F5} (+{len(run.inps)-ENTRY_39F5-r0}f) c={c0}->{run.coins()} (+{run.coins()-c0}) pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
            return True
    return False


def main():
    gen = SM64GameGenerator(open(S.WASM_JP, "rb").read())
    hdr, inps_39f5 = S.load_m64(SEED_39F5)
    _, inps_1805 = S.load_m64(SEED_1805)
    ms = jc.JP["gMarioStates"]

    ref_b4 = record_ref(gen, inps_1805, ENTRY_1805 + 1307, ENTRY_1805 + 1820)

    import os
    CACHE_HW = ROOT / "runs/old_star_opt/coin100-runner/v077_cache_hw.m64"
    if os.environ.get("USE_HW_CACHE") == "1" and CACHE_HW.exists():
        _, hw_inps = S.load_m64(CACHE_HW)
        g = gen.create_game()
        for p in hw_inps: g.step_game(GamePad(*p))
        run = CleanV077(gen, g, list(hw_inps))
        r_d9 = 2469
        print(f"[B4 HW CACHED] r={len(run.inps)-ENTRY_39F5} c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    else:
        CACHE_EAST61 = ROOT / "runs/old_star_opt/coin100-runner/v077_cache_east61c.m64"
        if CACHE_EAST61.exists():
            _, e_inps = S.load_m64(CACHE_EAST61)
            g = gen.create_game()
            for btn, sx, sy in e_inps:
                g.step_game(GamePad(btn, sx, sy))
            run = CleanV077(gen, g, list(e_inps))
            print(f"[B2 EAST61 CACHED] r={len(run.inps)-ENTRY_39F5} A{run.area()} c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
        else:
            print("ABORT: build v077_cache_east61c.m64 first!", flush=True)
            return

        c_in = run.coins()
        for _ in range(6):
            if run.act() in (0x0c400201, 0x0c00023e, 0x04000440):
                break
            run.step(0, 0, 0)
        run.gp_huge_goomba((3733, 3315), rad=1800)
        if run.act() in (0x03000880, 0x0100088c, 0x03000881):
            run.step(S.BTN_Z, 0, 0)
            for _ in range(20):
                if run.act() in (0x0c00023e, 0x0c400201, 0x04000440):
                    break
                run.step(0, 0, 0)
        print(f"[B2 EAST PLATEAU] r={len(run.inps)-ENTRY_39F5} c={c_in}->{run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
        run.walk_smart(3420, 3150, tol=50.0, max_f=45, use_lj=False)
        fast_canyon_cross(run)
        if run.pos()[0] > -900.0 or run.pos()[1] < -600.0:
            print("ABORT: canyon cross failed!", flush=True)
            return
        print(f"[B2 CANYON CROSS] r={len(run.inps)-ENTRY_39F5} c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)

        # === BLOCK 3: Proven fast order [30] (57f!) -> [41] -> DIALOG 9 ===
        run.walk_smart(-3450, 3200, tol=320, max_f=50, use_lj=True)
        run.gp_huge_goomba((-3600, 3250), rad=2600)
        if run.act() in (0x03000880, 0x0100088c, 0x03000881):
            run.step(S.BTN_Z, 0, 0)
            for _ in range(16):
                if run.act() in (0x0c00023e, 0x0c400201, 0x04000440): break
                run.step(0, 0, 0)
        run.walk_smart(-3500, 2200, tol=260, max_f=55, use_lj=True)
        run.gp_huge_goomba((-3050, 2000), rad=2600)
        if run.act() in (0x03000880, 0x0100088c, 0x03000881):
            run.step(S.BTN_Z, 0, 0)
            for _ in range(16):
                if run.act() in (0x0c00023e, 0x0c400201, 0x04000440): break
                run.step(0, 0, 0)
        print(f"  [B3 post-goombas] r={len(run.inps)-ENTRY_39F5} c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f}) act={run.act():#x}", flush=True)
        run.walk_smart(-2650, 2750, tol=220, max_f=45, use_lj=True)
        run.walk_smart(-2180, 2600, tol=180, max_f=40, use_lj=True)
        ok_d9 = run.talk_koopa_and_mash(target_dialog=9, max_walk=95)
        r_d9 = len(run.inps) - ENTRY_39F5
        print(f"[B3 DIALOG 9] ok={ok_d9} r={r_d9} c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)

        # === BLOCK 4: Overhang BLJ (fv=-385) + HyperWalk (+9c -> 85c!) -> Flag Peninsula! ===
        if not run_overhang_hyperwalk(run, ref_b4, want_all5_west=False):
            print("ABORT: Overhang BLJ + HyperWalk failed!", flush=True)
            return
        S.save_m64(CACHE_HW, hdr, run.inps)

    # === BLOCK 5: Fast Flag Peninsula (Flag in 18f -> [6] -> [7] -> [8] -> 100c FIRST -> Flag & D31 -> S3 SECOND -> L6A2!) ===
    for idx_f, (fa, fb) in enumerate([(208, 214), (214, 226), (226, 233)]):
        replay_chunk_locked(run, ref_b4, fa, fb, iters=3000, seed=41 + idx_f, label=f"b5_flag_{fa}_{fb}", w_pos=40.0, w_vel=10.0, w_fv=40.0, w_yaw=0.6)
    if not run.flag_won():
        for wx, wz, flj in [(6000, -6100, True), (7250, -6180, False)]:
            run.walk_smart(wx, wz, tol=150, max_f=90, use_lj=flj)
    print(f"[B5 FLAG TOUCH] r={len(run.inps)-ENTRY_39F5} (+{len(run.inps)-ENTRY_39F5-r_d9}f) c={run.coins()} flag_won={run.flag_won()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    mlen = run.g.memory.data_len(run.g.store)
    snap233 = ctypes.string_at(run.b, mlen)
    n233 = len(run.inps)
    c233 = run.coins()
    if math.dist(run.pos(), ref_b4[233][0][0]) < 80.0:
        for k in range(233, 286):
            guided_step(run, ref_b4[k][0], ref_b4[k][1], ref_b4[k + 1][0])
    if run.coins() >= c233 + 5:
        print(f"  [B5 [6] GUIDED 53f!!] r={len(run.inps)-ENTRY_39F5} (+{len(run.inps)-ENTRY_39F5-r_d9}f) c={c233}->{run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    else:
        ctypes.memmove(run.b, snap233, mlen)
        del run.inps[n233:]
        if abs(jc.read_f32(run.b, ms + 0x54)) > 45.0:
            run.step(0, 0, 0); run.step(S.BTN_A, 0, 0)
            for _ in range(20):
                if (run.act() & 0x800) != 0: run.step(S.BTN_Z, 0, 0); break
                run.step(0, 0, 0)
            for _ in range(20):
                if run.act() in (0x0c00023e, 0x0c400201, 0x04000440): break
                run.step(0, 0, 0)
        run.gp_huge_goomba((7080, -4550), rad=2200)
        print(f"  [B5 [6] CLOSED-LOOP] r={len(run.inps)-ENTRY_39F5} (+{len(run.inps)-ENTRY_39F5-r_d9}f) c={c233}->{run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    run.walk_smart(7150, -4100, tol=220, max_f=55, use_lj=False)
    run.gp_huge_goomba((7250, -3522), rad=2400)
    if (run.act() & 0x800) != 0:
        run.step(S.BTN_Z, 0, 0)
        for _ in range(18):
            if run.act() in (0x0c00023e, 0x0c400201, 0x04000440): break
            run.step(0, 0, 0)
    print(f"  [B5 [7]] r={len(run.inps)-ENTRY_39F5} (+{len(run.inps)-ENTRY_39F5-r_d9}f) c={run.coins()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)
    for wx, wz, flj, tol in [(7050, -4400, False, 150), (6200, -4850, False, 140), (5620, -4550, False, 110), (5620, -3800, False, 90), (5620, -2944, False, 90)]:
        run.walk_smart(wx, wz, tol=tol, max_f=110, use_lj=flj)
    if run.coins() < 100:
        run.collect_nearby_coins(100 - run.coins(), rad=700, max_f=70)
    print(f"[B5 PRE-100c] r={len(run.inps)-ENTRY_39F5} (+{len(run.inps)-ENTRY_39F5-r_d9}f) c={run.coins()} flag_won={run.flag_won()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f})", flush=True)

    if run.coins() >= 100:
        run.grab_star_obj(is_100c=True, max_f=420)
        print(f"[B5 POST-100c] r={len(run.inps)-ENTRY_39F5} (+{len(run.inps)-ENTRY_39F5-r_d9}f) st={run.stars()} c={run.coins()} flag_won={run.flag_won()}", flush=True)
        for wx, wz, flj, tol in [(5620, -3800, False, 110), (5620, -4650, False, 110), (6050, -4900, False, 140), (7250, -5050, False, 150), (7350, -6220, False, 120)]:
            run.walk_smart(wx, wz, tol=tol, max_f=120, use_lj=flj)
        # Settle cleanly to ground before talking to Koopa (DIALOG 31)!
        for _ in range(25):
            if run.pos()[1] <= -1525.0 and run.act() in (0x0c400201, 0x04000440, 0x0c00023e):
                break
            run.step(0, 0, 0)
        print(f"[B5 AT FLAG] r={len(run.inps)-ENTRY_39F5} (+{len(run.inps)-ENTRY_39F5-r_d9}f) flag_won={run.flag_won()} pos=({run.pos()[0]:.0f},{run.pos()[1]:.0f},{run.pos()[2]:.0f}) act={run.act():#x}", flush=True)
        for wf in range(900):
            ks = [o for o in run.find_objs(beh=0x7f9250) if o[7] == 3]
            if ks and ks[0][6] == 6:
                print(f"  [koopa_wait] Koopa arrived after +{wf}f (r={len(run.inps)-ENTRY_39F5}, +{len(run.inps)-ENTRY_39F5-r_d9}f)!", flush=True)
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
            print(f"=== FINAL: len={len(run.inps)} dur={len(run.inps)-ENTRY_39F5}f lv={run.level()}A{run.area()} st={run.stars()} thi_mask={thi_mask:#04x} ===", flush=True)
            if run.level() == 6 and run.stars() == 81 and thi_mask == 0x47:
                S.save_m64(OUT_FAST, hdr, run.inps)
                print(f"SAVED VERIFIED {OUT_FAST} (dur={len(run.inps)-ENTRY_39F5}f)!!", flush=True)


if __name__ == "__main__":
    main()
