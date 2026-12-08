#!/usr/bin/env python3
"""Sequential bit-exact sim_fly_step CEM + real JP WASM verified shooting solver
for V057 SSL:100c+S6 (Method A: right on chain/v056.m64 AS-IS, ZERO reordering!).

Hops 1-5b (rel=1185 -> 48c + SW Blue Coin live on desert floor):
  Hop 1+2 (joint, seeded from us_pads!): SW Pokey Head kill (act=101 -> spawns +5c SW BC!) + NW BC slot=153 (+5c -> 33c)
  Hop 3: 3 Pyramid North Ledge coins [-2290/-2130/-1970, 768, -2180] (+3c -> 36c)
  Hop 4: North Red Coin [3380, 10, -4900] (+2c -> 38c)
  Hop 5a: E Blue Coin slot=196 (+5c -> 43c)
  Hop 5b: SE Blue Coin slot=137 (+5c -> 48c)
"""
import ctypes, json, math, os, random, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-5"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
from solve_stage1_sw_pokey import clamp, sim_fly_step, read_fly_state
from solve_v057_fly_hops import get_obj_pos, find_sw_pokey_head, find_sw_blue_coin, yaw_err, decode_knots

def shoot_hop_v2(jp_gen, g_jp, sj, snap_start, waypoints, T_range, next_target,
                 min_y=85.0, end_y_range=None, end_pitch_max=None, wasm_check_fn=None,
                 K=6, gens=55, pop_n=160, seed=42, tag="hop", init_pads=None, turn_dir=-1):
    jc.restore_mutable(jp_gen, g_jp, snap_start); sj.refresh_base()
    st0 = read_fly_state(sj)
    rng = random.Random(seed)
    best_wasm = None

    for T in T_range:
        def eval_kn(kn):
            pads = decode_knots(kn, T, K)
            s = st0
            wp_mins = [1e9] * len(waypoints)
            wp_best_k = [0] * len(waypoints)
            pen_floor = 0.0
            for k, (sx, sy) in enumerate(pads):
                s = sim_fly_step(*s, sx, sy)
                near_low_ys = [max(-26.0, wy - 10.0) for wx, wy, wz, _ in waypoints if math.hypot(s[0]-wx, s[2]-wz) < 550.0 and wy < min_y]
                fl = min(32.0, min(near_low_ys)) if near_low_ys else (32.0 if k < 4 else min_y)
                if s[1] < fl:
                    pen_floor += (fl - s[1]) * 80.0
                if abs(s[0]) > 8080.0: pen_floor += (abs(s[0]) - 8080.0) * 120.0
                if abs(s[2]) > 8080.0: pen_floor += (abs(s[2]) - 8080.0) * 120.0
                # SSL L8A1 solid obstacles (4 pillars, Tox Box wall, Oasis wall, SW cliff)
                if s[1] < 1260.0:
                    for px, pz in ((-5869.0, -2535.0), (-5896.0, 773.0), (1800.0, 800.0), (1805.0, -2536.0)):
                        dp = math.hypot(s[0] - px, s[2] - pz)
                        if dp < 480.0:
                            pen_floor += (480.0 - dp) * 450.0
                if 350.0 < s[0] < 2400.0 and -5650.0 < s[2] < -5120.0 and s[1] < 560.0:
                    pen_floor += (560.0 - s[1]) * 350.0
                if 5150.0 < s[0] < 5760.0 and 1800.0 < s[2] < 4050.0 and s[1] < 625.0:
                    pen_floor += (625.0 - s[1]) * 450.0
                if s[1] < 960.0:
                    for tx, tz in ((5840.0, 2500.0), (5860.0, 4180.0)):
                        dt = math.hypot(s[0] - tx, s[2] - tz)
                        if dt < 160.0:
                            pen_floor += (160.0 - dt) * 450.0
                if s[0] < -6550.0 and 1600.0 < s[2] < 3600.0 and s[1] < 650.0:
                    pen_floor += (-6550.0 - s[0]) * 350.0
                if -6400.0 < s[0] < -4800.0 and 1800.0 < s[2] < 3050.0:
                    fl_swc = 240.0 if s[0] < -5950.0 else (18.0 + (-4800.0 - s[0]) * 0.135)
                    if s[1] < fl_swc:
                        pen_floor += (fl_swc - s[1]) * 450.0
                d_pyr = max(abs(s[0] + 2048.0), abs(s[2] + 1024.0))
                if d_pyr < 1700.0:
                    y_pyr = 1550.0 - 0.92 * d_pyr
                    if s[1] < y_pyr:
                        pen_floor += (y_pyr - s[1]) * 450.0
                if s[0] < -7000.0 and -950.0 < s[2] < 50.0 and s[1] < 350.0:
                    pen_floor += (350.0 - s[1]) * 450.0
                if -5600.0 < s[0] < -2100.0 and 5250.0 < s[2] < 6350.0:
                    fl_sw = 1290.0
                    if s[1] < fl_sw:
                        pen_floor += (fl_sw - s[1]) * 450.0
                if 3800.0 < s[0] < 4600.0 and 4300.0 < s[2] < 4960.0:
                    fl_se = 250.0 if s[2] < 4620.0 else 168.0
                    if s[1] < fl_se:
                        pen_floor += (fl_se - s[1]) * 450.0
                if 2800.0 < s[0] < 3950.0 and 5400.0 < s[2] < 6050.0 and s[1] < 125.0:
                    pen_floor += (125.0 - s[1]) * 450.0
                if -2100.0 <= s[0] < 650.0 and 5250.0 < s[2] < 6250.0:
                    fl_arch = 1120.0 if s[0] < -1200.0 else 920.0
                    if s[1] < fl_arch:
                        pen_floor += (fl_arch - s[1]) * 450.0
                if -1300.0 < s[0] < -650.0 and 3850.0 < s[2] < 4700.0 and s[1] < 890.0:
                    pen_floor += (890.0 - s[1]) * 450.0
                if 4300.0 < s[0] < 7800.0 and -300.0 < s[2] < 1650.0:
                    if s[0] < 4620.0:
                        fl_e = max(25.0, 58.0 + 0.065 * s[2])
                    elif s[0] < 4850.0:
                        fl_e = max(35.0, 94.0 + 0.16 * s[2])
                    else:
                        fl_e = 112.0 + 0.195 * s[2]
                    if s[1] < fl_e:
                        pen_floor += (fl_e - s[1]) * 450.0
                for wi, (wx, wy, wz, tol) in enumerate(waypoints):
                    d = math.dist(s[:3], (wx, wy, wz))
                    if d < wp_mins[wi]:
                        wp_mins[wi] = d
                        wp_best_k[wi] = k
            pen_ord = 0.0
            for wi in range(len(waypoints) - 1):
                if wp_best_k[wi + 1] < wp_best_k[wi] + 2:
                    pen_ord += 2500.0
            pen_wp = sum(max(0.0, wp_mins[wi] - waypoints[wi][3]) * 140.0 + (wp_mins[wi] * 3.0 if waypoints[wi][3] <= 100.0 else 0.0) for wi in range(len(waypoints)))
            nx, ny, nz = next_target
            des_yaw = int(round(math.atan2(nx - s[0], nz - s[2]) * 32768.0 / math.pi))
            ey = abs(yaw_err(des_yaw, s[5]))
            pen_turn = (max(0.0, s[7] + 100.0) * 1.2 if turn_dir < 0 else (max(0.0, -s[7] + 100.0) * 1.2 if turn_dir > 0 else 0.0))
            pen_exit = ey * 0.45 + max(0.0, 320.0 - s[3]) * 15.0 + abs(s[6] - (-1950.0)) * 0.6 + pen_turn
            if end_y_range is not None:
                lo, hi = end_y_range
                if s[1] < lo: pen_exit += (lo - s[1]) * 15.0
                if s[1] > hi: pen_exit += (s[1] - hi) * 15.0
            if end_pitch_max is not None:
                if isinstance(end_pitch_max, tuple):
                    plo, phi = end_pitch_max
                    if s[4] < plo: pen_exit += (plo - s[4]) * 0.9
                    if s[4] > phi: pen_exit += (s[4] - phi) * 0.9
                elif s[4] > end_pitch_max:
                    pen_exit += (s[4] - end_pitch_max) * 0.8
            d_last = math.dist(s[:3], waypoints[-1][:3])
            if d_last > 1000.0:
                pen_exit += (d_last - 1000.0) * 0.8
            return pen_wp + pen_floor + pen_ord + pen_exit, wp_mins, s, ey

        # Multi-start initializations (straight, high-altitude phase-shift arc, wide-yaw arc)
        # so 355 u/f flight NEVER gets trapped halfway between integer frames on a 130u coin!
        starts = []
        if init_pads is not None:
            m0 = [float(init_pads[min(len(init_pads)-1, int(round(j/(K-1)*(T-1))))].stick_x) for j in range(K)] + \
                 [float(init_pads[min(len(init_pads)-1, int(round(j/(K-1)*(T-1))))].stick_y) for j in range(K)]
            starts.append((m0, 55.0))
        starts.append(([0.0]*K + [35.0]*(K-1) + [-80.0], 80.0))
        starts.append(([0.0]*K + [-45.0, -20.0] + [60.0]*(K-3) + [-90.0], 85.0))
        starts.append(([-45.0, -20.0] + [55.0]*(K-2) + [35.0]*(K-1) + [-80.0], 85.0))
        starts.append(([75.0, 45.0] + [-65.0]*(K-2) + [35.0]*(K-1) + [-80.0], 85.0))

        all_top = []
        for s_idx, (mu0, sd0) in enumerate(starts):
            mu = list(mu0)
            sd = [sd0] * (2 * K)
            top_s = []
            g_cnt = gens if s_idx == 0 else max(35, gens // 2)
            for g in range(g_cnt):
                pop = []
                for _ in range(pop_n):
                    kn = [clamp(rng.gauss(mu[j], sd[j]), -127.0, 127.0) for j in range(2 * K)]
                    r = eval_kn(kn)
                    pop.append((r[0], kn, r))
                pop.sort(key=lambda x: x[0])
                elites = [x[1] for x in pop[:16]]
                for j in range(2 * K):
                    mu[j] = sum(e[j] for e in elites) / len(elites)
                    sd[j] = max(2.0, math.sqrt(sum((e[j] - mu[j]) ** 2 for e in elites) / len(elites)) * 1.05)
                top_s = pop[:10]
            all_top.extend(top_s[:8])
        top = all_top

        first_fail = None
        best_noncrash = None # (loss, kn, w_mins)
        jc.restore_mutable(jp_gen, g_jp, snap_start); sj.refresh_base()
        c0_start = sj.coins
        for _, kn, r in top:
            pads = decode_knots(kn, T, K)
            jc.restore_mutable(jp_gen, g_jp, snap_start); sj.refresh_base()
            ok_fly = True
            w_mins = [1e9] * len(waypoints)
            for fi, (sx, sy) in enumerate(pads):
                g_jp.step_game(GamePad(0, sx, sy))
                if sj.action != 0x10880899:
                    ok_fly = False
                    if first_fail is None:
                        first_fail = f"CRASH k={fi}/{T} act={hex(sj.action)} pos={[round(v) for v in sj.pos]}"
                    break
                mp = sj.pos
                for wi, (wx, wy, wz, _) in enumerate(waypoints):
                    dd = math.sqrt((mp[0]-wx)**2 + (mp[2]-wz)**2 + 9.0*(mp[1]-wy)**2)
                    if dd < w_mins[wi]: w_mins[wi] = dd
            if not ok_fly:
                continue
            ok, score_extra, info = wasm_check_fn(g_jp, sj, pads)
            # Check SM64's 1-2 frame gMarioObject->oPos interaction lag if last frame touched/approached a coin!
            if not ok and w_mins[-1] < 260.0:
                snap_prelag = jc.dump_mutable(jp_gen, g_jp)
                for lag_seq in ([(pads[-1][0], pads[-1][1])], [(pads[-1][0], -127)], [(pads[-1][0], -127), (pads[-1][0], -127)]):
                    jc.restore_mutable(jp_gen, g_jp, snap_prelag); sj.refresh_base()
                    ok_l = True
                    for ep in lag_seq:
                        g_jp.step_game(GamePad(0, ep[0], ep[1]))
                        if sj.action != 0x10880899:
                            ok_l = False; break
                    if ok_l:
                        ok2, score2, info2 = wasm_check_fn(g_jp, sj, pads + lag_seq)
                        if ok2:
                            ok, score_extra, info, pads = ok2, score2, info2 + f"+{len(lag_seq)}f_lag", pads + lag_seq
                            break
            if not ok:
                if first_fail is None:
                    first_fail = f"CHK_FAIL {info} w_mins={[round(v) for v in w_mins]} pos={[round(v) for v in sj.pos]}"
                nc_loss = sum(max(0.0, w_mins[wi] - (waypoints[wi][3] if waypoints[wi][3] > 100.0 else 0.0)) for wi in range(len(waypoints))) - (sj.coins - c0_start) * 140.0
                if best_noncrash is None or nc_loss < best_noncrash[0]:
                    best_noncrash = (nc_loss, list(kn), w_mins, info)
            if ok:
                snap_ok = jc.dump_mutable(jp_gen, g_jp)
                st_end = read_fly_state(sj)
                surv = False
                for sx_s, sy_s in ((0, -127), (127 if turn_dir <= 0 else -127, -95)):
                    jc.restore_mutable(jp_gen, g_jp, snap_ok); sj.refresh_base()
                    ok_s = True
                    for _ in range(4):
                        g_jp.step_game(GamePad(0, sx_s, sy_s))
                        if sj.action != 0x10880899:
                            ok_s = False; break
                    if ok_s:
                        surv = True; break
                if not surv:
                    if first_fail is None:
                        first_fail = f"NOSURV {info} end={[round(v) for v in st_end[:3]]} fa0={st_end[4]} av0={st_end[6]} -> crash={hex(sj.action)} {[round(v) for v in sj.pos]}"
                    nc_loss = sum(max(0.0, w_mins[wi] - (waypoints[wi][3] if waypoints[wi][3] > 100.0 else 0.0)) for wi in range(len(waypoints))) - (sj.coins - c0_start) * 140.0 + 40.0
                    if best_noncrash is None or nc_loss < best_noncrash[0]:
                        best_noncrash = (nc_loss, list(kn), w_mins, info)
                    continue
                ey = abs(yaw_err(int(round(math.atan2(next_target[0]-st_end[0], next_target[2]-st_end[2])*32768.0/math.pi)), st_end[5]))
                cand = (score_extra, -len(pads), -ey, len(pads), pads, snap_ok, st_end, info)
                if best_wasm is None or cand[:3] > best_wasm[:3]:
                    best_wasm = cand

        # Real-WASM micro hill-climb (~2s) around best non-crashing candidate to snap integer-frame coin phase
        # while strictly maintaining 4-frame pull-up survivability at the end of the hop!
        if best_wasm is None and best_noncrash is not None and best_noncrash[0] < 1100.0 * len(waypoints):
            cur_loss, cur_kn, cur_wm, cur_info = best_noncrash
            for step in range(450):
                scale = 34.0 if step < 180 else (18.0 if step < 340 else 8.0)
                cand_kn = list(cur_kn)
                for _ in range(rng.randint(1, 3)):
                    idx = rng.randrange(len(cand_kn))
                    cand_kn[idx] = clamp(cand_kn[idx] + rng.gauss(0.0, scale), -127.0, 127.0)
                pads = decode_knots(cand_kn, T, K)
                jc.restore_mutable(jp_gen, g_jp, snap_start); sj.refresh_base()
                ok_fly = True
                w_mins = [1e9] * len(waypoints)
                for sx, sy in pads:
                    g_jp.step_game(GamePad(0, sx, sy))
                    if sj.action != 0x10880899:
                        ok_fly = False; break
                    mp = sj.pos
                    for wi, (wx, wy, wz, _) in enumerate(waypoints):
                        dd = math.sqrt((mp[0]-wx)**2 + (mp[2]-wz)**2 + 9.0*(mp[1]-wy)**2)
                        if dd < w_mins[wi]: w_mins[wi] = dd
                if not ok_fly:
                    continue
                ok, score_extra, info = wasm_check_fn(g_jp, sj, pads)
                # Account for SM64's 1-2 frame gMarioObject->oPos interaction lag!
                if not ok and w_mins[-1] < 260.0:
                    snap_prelag = jc.dump_mutable(jp_gen, g_jp)
                    for lag_seq in ([(pads[-1][0], pads[-1][1])], [(pads[-1][0], -127)], [(pads[-1][0], -127), (pads[-1][0], -127)]):
                        jc.restore_mutable(jp_gen, g_jp, snap_prelag); sj.refresh_base()
                        ok_l = True
                        for ep in lag_seq:
                            g_jp.step_game(GamePad(0, ep[0], ep[1]))
                            if sj.action != 0x10880899:
                                ok_l = False; break
                        if ok_l:
                            ok2, score2, info2 = wasm_check_fn(g_jp, sj, pads + lag_seq)
                            if ok2:
                                ok, score_extra, info, pads = ok2, score2, info2 + f"+{len(lag_seq)}f_lag", pads + lag_seq
                                break
                # Check 4-frame pull-up survivability!
                c_end = sj.coins
                snap_ok = jc.dump_mutable(jp_gen, g_jp)
                st_end = read_fly_state(sj)
                surv = False
                for sx_s, sy_s in ((0, -127), (127 if turn_dir <= 0 else -127, -95)):
                    jc.restore_mutable(jp_gen, g_jp, snap_ok); sj.refresh_base()
                    ok_s = True
                    for _ in range(4):
                        g_jp.step_game(GamePad(0, sx_s, sy_s))
                        if sj.action != 0x10880899:
                            ok_s = False; break
                    if ok_s:
                        surv = True; break
                if not surv:
                    continue
                if ok:
                    jc.restore_mutable(jp_gen, g_jp, snap_ok); sj.refresh_base()
                    ey = abs(yaw_err(int(round(math.atan2(next_target[0]-st_end[0], next_target[2]-st_end[2])*32768.0/math.pi)), st_end[5]))
                    best_wasm = (score_extra, -len(pads), -ey, len(pads), pads, snap_ok, st_end, info + f" (wasm_hc={step})")
                    break
                nl = sum(max(0.0, w_mins[wi] - (waypoints[wi][3] if waypoints[wi][3] > 100.0 else 0.0)) for wi in range(len(waypoints))) - (c_end - c0_start) * 140.0
                if nl < cur_loss:
                    cur_loss, cur_kn, cur_wm, cur_info = nl, cand_kn, w_mins, info
            if best_wasm is None:
                first_fail += f" -> hc_best={[round(v) for v in cur_wm]}({cur_info})"

        if best_wasm is not None:
            print(f"  [{tag}] PASS T={best_wasm[3]}f! {best_wasm[7]} end={[round(v) for v in best_wasm[6][:3]]} fv={best_wasm[6][3]:.1f} fa1={best_wasm[6][5]} ey={-best_wasm[2]}", flush=True)
            return best_wasm
        else:
            print(f"  [{tag}] T={T}f no WASM pass ({first_fail}; sim loss={top[0][0]:.0f} wp_mins={[round(v) for v in top[0][2][1]]} end={[round(v) for v in top[0][2][2][:3]]})", flush=True)
    return None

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
    while sess.u_idx < 72197: # rel=1175 (c=28, pos=[-3103, 840, -4040], fa1=+16901, room to swing South!)
        sess.step_once()
    snap_cur = jc.dump_mutable(jp_gen, g_jp)
    j_start = len(sess.jp_pads)
    u_start = sess.u_idx
    print(f"Start rel=1175 (j={j_start}): c={sj.coins} pos={[round(v,1) for v in sj.pos]} fa1={read_fly_state(sj)[5]} av1={read_fly_state(sj)[7]}", flush=True)

    all_pads = []

    # HOP 1: From rel=1175 [-3103, 840, -4040], swing South to (-2000, 480, 4800) then clip SW Pokey Head
    # [-5372, 540, 3090] arriving heading NNW straight toward NW BC [-6939, 17, -3618] with moderated av1 > -700!
    def chk_h1(g, s, pads):
        hd = find_sw_pokey_head(s)
        bc = find_sw_blue_coin(s)
        hit = (hd is not None and hd[2] == 101) or (bc is not None)
        st = read_fly_state(s)
        # Heading NNW (-31500..-24000) with gentle yaw-rate so Hop2 hits NW BC [-6939, -3618] directly!
        nnw_ok = (-32000 <= st[5] <= -24000) and (st[0] > -6800.0) and (st[7] > -750)
        return (hit and nnw_ok), (1 if hit else 0), f"c={s.coins} fa0={st[4]} av0={st[6]} fa1={st[5]} av1={st[7]} x={st[0]:.0f}"
    h1 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                      waypoints=[(-2000.0, 480.0, 4800.0, 600.0), (-5372.0, 540.0, 3090.0, 60.0)],
                      T_range=[41, 42, 43, 44, 45, 46],
                      next_target=(-6939.0, 45.0, -3618.0),
                      min_y=150.0, end_y_range=(320.0, 560.0), end_pitch_max=(-1450, -500),
                      wasm_check_fn=chk_h1, K=7, gens=65, pop_n=180, seed=11,
                      tag="Hop1_SouthLoopSWKill")
    if not h1: return
    all_pads.extend(h1[4]); snap_cur = h1[5]

    # HOP 2: Straight NNW into NW Blue Coin slot=153 (+5c -> 33c)!
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    nw_pos = get_obj_pos(sj, 153) or (-6939.0, 17.0, -3618.0)
    print(f"  Live NW BC={tuple(round(v,1) for v in nw_pos)} | SW BC={find_sw_blue_coin(sj)}", flush=True)
    def chk_h2(g, s, pads):
        return (s.coins >= 33), s.coins, f"c={s.coins} sw_bc={find_sw_blue_coin(s)}"
    h2 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                      waypoints=[(nw_pos[0], nw_pos[1]+45.0, nw_pos[2]-25.0, 65.0)],
                      T_range=[17, 18, 19, 20, 21, 22, 23],
                      next_target=(-2290.0, 795.0, -2180.0),
                      min_y=60.0, end_y_range=(45.0, 240.0),
                      wasm_check_fn=chk_h2, K=5, gens=55, pop_n=160, seed=21,
                      tag="Hop2_NW+5c")
    if not h2: return
    all_pads.extend(h2[4]); snap_cur = h2[5]

    # HOP 3: 3 Pyramid North Ledge coins [-2290, -2130, -1970, 768, -2180] (+3c -> 36c)!
    def chk_h3(g, s, pads):
        return (s.coins >= 36), s.coins, f"c={s.coins}"
    h3 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                      waypoints=[(-2290.0, 800.0, -2180.0, 55.0), (-1970.0, 800.0, -2180.0, 55.0)],
                      T_range=[15, 16, 17, 18, 19, 21, 23],
                      next_target=(3380.0, 50.0, -4900.0),
                      min_y=120.0, end_y_range=(750.0, 1050.0),
                      wasm_check_fn=chk_h3, K=5, gens=55, seed=33, tag="Hop3_PyrLedge+3c")
    if not h3: return
    all_pads.extend(h3[4]); snap_cur = h3[5]

    # HOP 4: North Red Coin [3380, 10, -4900] (+2c -> 38c)
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    e_pos = get_obj_pos(sj, 196) or (4875.0, 141.0, 760.0)
    def chk_h4(g, s, pads):
        return (s.coins >= 38), s.coins, f"c={s.coins}"
    h4 = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                      waypoints=[(3380.0, 45.0, -4900.0, 70.0)],
                      T_range=[17, 18, 19, 20, 22, 24],
                      next_target=(e_pos[0], e_pos[1]+45.0, e_pos[2]),
                      min_y=120.0, end_y_range=(50.0, 320.0),
                      wasm_check_fn=chk_h4, K=5, gens=50, seed=44, tag="Hop4_NRed+2c")
    if not h4: return
    all_pads.extend(h4[4]); snap_cur = h4[5]

    # HOP 5a: E Blue Coin slot=196 (+5c -> 43c)
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    e_pos = get_obj_pos(sj, 196) or (4875.0, 141.0, 760.0)
    se_pos = get_obj_pos(sj, 137) or (4741.0, 0.0, 4232.0)
    print(f"  Live E BC={tuple(round(v,1) for v in e_pos)} SE BC={tuple(round(v,1) for v in se_pos)} SW BC={find_sw_blue_coin(sj)}", flush=True)
    def chk_h5a(g, s, pads):
        return (s.coins >= 43), s.coins, f"c={s.coins}"
    h5a = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                       waypoints=[(e_pos[0], e_pos[1]+45.0, e_pos[2]+30.0, 65.0)],
                       T_range=[17, 18, 19, 20, 22, 24],
                       next_target=(se_pos[0], se_pos[1]+45.0, se_pos[2]),
                       min_y=180.0, end_y_range=(160.0, 380.0),
                       wasm_check_fn=chk_h5a, K=5, gens=55, seed=51, tag="Hop5a_E+5c")
    if not h5a: return
    all_pads.extend(h5a[4]); snap_cur = h5a[5]

    # HOP 5b: SE Blue Coin slot=137 (+5c -> 48c)
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    se_pos = get_obj_pos(sj, 137) or (4741.0, 0.0, 4232.0)
    def chk_h5b(g, s, pads):
        return (s.coins >= 48), s.coins, f"c={s.coins} sw_bc={find_sw_blue_coin(s)}"
    h5b = shoot_hop_v2(jp_gen, g_jp, sj, snap_cur,
                       waypoints=[(se_pos[0], se_pos[1]+45.0, se_pos[2]-20.0, 65.0)],
                       T_range=[10, 11, 12, 13, 14, 15, 16],
                       next_target=(-7450.0, 45.0, 7560.0),
                       min_y=120.0, end_y_range=(45.0, 260.0),
                       wasm_check_fn=chk_h5b, K=4, gens=50, seed=52, tag="Hop5b_SE+5c")
    if not h5b: return
    all_pads.extend(h5b[4]); snap_cur = h5b[5]

    out_path = os.path.join(BASE, "runs/old_star_opt/scout-5/v057_hops_1to5_48c.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    json.dump({"rel_start": 1175, "j_start": j_start, "n_pads": len(all_pads), "coins": sj.coins,
               "end_state": list(read_fly_state(sj)), "sw_bc": find_sw_blue_coin(sj),
               "pads": all_pads}, open(out_path, "w"), indent=2)
    print(f"\n*** HOPS 1-5 DONE in {time.time()-t0:.1f}s! fly_f={len(all_pads)} (rel={1175+len(all_pads)}) c={sj.coins} sw_bc={find_sw_blue_coin(sj)} ***")

if __name__ == "__main__":
    main()
