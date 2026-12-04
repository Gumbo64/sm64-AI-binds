#!/usr/bin/env python3
"""Sequential bit-exact sim_fly_step CEM + real JP WASM verified shooting solver
for V057 SSL:100c+S6 (Method A: <= +30f right on chain/v056.m64 AS-IS, ZERO reordering!).

Natural-curvature clockwise loop starting from rel=1185 (100% verbatim 7310M, c=28, pos=[-467,714,-1961], fa1=+3345):
  Hop 1: -> SW Pokey Head kill [-5372, 541, 3083] (act=101 -> spawns +5c SW blue coin 10f later!)
  Hop 2: -> 2 static coins [-5920, 72, -760/-920] (+2c -> 30c) -> NW blue coin slot=153 (+5c -> 35c)
  Hop 3: -> 3 Pyramid North Ledge coins [-2290/-2130/-1970, 768, -2180] (+3c -> 38c)
  Hop 4: -> North Red Coin [3380, 10, -4900] (+2c -> 40c)
  Hop 5: -> E blue coin slot=196 (+5c -> 45c) -> SE blue coin slot=137 (+5c -> 50c)
"""
import ctypes, json, math, os, random, struct, sys, time
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-5"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad
from solve_stage1_sw_pokey import clamp, sim_fly_step, read_fly_state

def get_obj_pos(sj, slot):
    sj.refresh_base()
    off = jc.JP["gObjectPool"] + slot * jc.OBJECT_SIZE
    act = jc.read_u16(sj.base, off + jc.OBJ_activeFlags)
    if not (act & 1):
        return None
    x = jc.read_f32(sj.base, off + jc.OBJ_oPosX)
    y = jc.read_f32(sj.base, off + jc.OBJ_oPosY)
    z = jc.read_f32(sj.base, off + jc.OBJ_oPosZ)
    return (x, y, z)

def find_sw_pokey_head(sj):
    sj.refresh_base()
    raw = ctypes.string_at(sj.base + jc.JP["gObjectPool"], 240 * jc.OBJECT_SIZE)
    best = None
    for i in range(240):
        off = i * jc.OBJECT_SIZE
        if not (struct.unpack_from("<H", raw, off + jc.OBJ_activeFlags)[0] & 1): continue
        if struct.unpack_from("<I", raw, off + jc.OBJ_behavior)[0] == 0x007f9350:
            x, y, z = struct.unpack_from("<fff", raw, off + jc.OBJ_oPosX)
            oact = struct.unpack_from("<I", raw, off + jc.OBJ_oAction)[0]
            if x < -2000 and z > 1000:
                if best is None or y > best[1][1]:
                    best = (i, (x, y, z), oact)
    return best

def find_sw_blue_coin(sj):
    sj.refresh_base()
    raw = ctypes.string_at(sj.base + jc.JP["gObjectPool"], 240 * jc.OBJECT_SIZE)
    for i in range(240):
        off = i * jc.OBJECT_SIZE
        if not (struct.unpack_from("<H", raw, off + jc.OBJ_activeFlags)[0] & 1): continue
        if struct.unpack_from("<I", raw, off + jc.OBJ_behavior)[0] != 0x007f5380: continue
        x, y, z = struct.unpack_from("<fff", raw, off + jc.OBJ_oPosX)
        if x < -2000 and z > 1500 and abs(y - 1200.0) > 50.0:
            return (i, (round(x,1), round(y,1), round(z,1)))
    return None

def yaw_err(a, b):
    return ((a - b + 32768) % 65536) - 32768

def decode_knots(knots, N, K):
    out = []
    for k in range(N):
        t = (k / max(1, N - 1)) * (K - 1)
        i0 = min(K - 2, int(t))
        f = t - i0
        sx = int(clamp(round(knots[i0] * (1 - f) + knots[i0 + 1] * f), -127, 127))
        sy = int(clamp(round(knots[K + i0] * (1 - f) + knots[K + i0 + 1] * f), -127, 127))
        out.append((sx, sy))
    return out

def shoot_hop(jp_gen, g_jp, sj, snap_start, waypoints, T_range, next_target,
              min_y=95.0, end_y_range=None, wasm_check_fn=None,
              K=5, gens=50, pop_n=150, seed=42, tag="hop"):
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
                near_low_wp = any(math.hypot(s[0]-wx, s[2]-wz) < 800.0 and wy < min_y for wx, wy, wz, _ in waypoints)
                fl = 35.0 if near_low_wp else min_y
                if s[1] < fl:
                    pen_floor += (fl - s[1]) * 45.0
                # Stay safely inside SSL [-7650, +7650] boundary walls!
                if abs(s[0]) > 7650.0: pen_floor += (abs(s[0]) - 7650.0) * 50.0
                if abs(s[2]) > 7650.0: pen_floor += (abs(s[2]) - 7650.0) * 50.0
                for wi, (wx, wy, wz, tol) in enumerate(waypoints):
                    d = math.dist(s[:3], (wx, wy, wz))
                    if d < wp_mins[wi]:
                        wp_mins[wi] = d
                        wp_best_k[wi] = k
            pen_ord = 0.0
            for wi in range(len(waypoints) - 1):
                if wp_best_k[wi + 1] < wp_best_k[wi]:
                    pen_ord += 1500.0
            pen_wp = sum(max(0.0, wp_mins[wi] - waypoints[wi][3]) * 14.0 + wp_mins[wi] * 0.6 for wi in range(len(waypoints)))
            nx, ny, nz = next_target
            des_yaw = int(round(math.atan2(nx - s[0], nz - s[2]) * 32768.0 / math.pi))
            ey = abs(yaw_err(des_yaw, s[5]))
            pen_exit = ey * 0.45 + max(0.0, 325.0 - s[3]) * 15.0
            if end_y_range is not None:
                lo, hi = end_y_range
                if s[1] < lo: pen_exit += (lo - s[1]) * 15.0
                if s[1] > hi: pen_exit += (s[1] - hi) * 15.0
            d_last = math.dist(s[:3], waypoints[-1][:3])
            if d_last > 900.0:
                pen_exit += (d_last - 900.0) * 0.9
            return pen_wp + pen_floor + pen_ord + pen_exit, wp_mins, s, ey

        mu = [0.0] * K + [35.0] * K
        sd = [75.0] * (2 * K)
        top = []
        for g in range(gens):
            pop = []
            for _ in range(pop_n):
                kn = [clamp(rng.gauss(mu[j], sd[j]), -127.0, 127.0) for j in range(2 * K)]
                r = eval_kn(kn)
                pop.append((r[0], kn, r))
            pop.sort(key=lambda x: x[0])
            elites = [x[1] for x in pop[:15]]
            for j in range(2 * K):
                mu[j] = sum(e[j] for e in elites) / len(elites)
                sd[j] = max(2.0, math.sqrt(sum((e[j] - mu[j]) ** 2 for e in elites) / len(elites)) * 1.05)
            top = pop[:16]

        for _, kn, r in top:
            pads = decode_knots(kn, T, K)
            jc.restore_mutable(jp_gen, g_jp, snap_start); sj.refresh_base()
            ok_fly = True
            for sx, sy in pads:
                g_jp.step_game(GamePad(0, sx, sy))
                if sj.action != 0x10880899:
                    ok_fly = False
                    break
            if not ok_fly:
                continue
            ok, score_extra, info = wasm_check_fn(g_jp, sj, pads)
            if ok:
                st_end = read_fly_state(sj)
                ey = abs(yaw_err(int(round(math.atan2(next_target[0]-st_end[0], next_target[2]-st_end[2])*32768.0/math.pi)), st_end[5]))
                cand = (score_extra, -T, -ey, T, pads, jc.dump_mutable(jp_gen, g_jp), st_end, info)
                if best_wasm is None or cand[:3] > best_wasm[:3]:
                    best_wasm = cand
        if best_wasm is not None:
            print(f"  [{tag}] PASS T={best_wasm[3]}f! {best_wasm[7]} end={[round(v) for v in best_wasm[6][:3]]} fv={best_wasm[6][3]:.1f} fa1={best_wasm[6][5]} ey={-best_wasm[2]}", flush=True)
            return best_wasm
        else:
            print(f"  [{tag}] T={T}f no WASM pass (sim loss={top[0][0]:.0f} wp_mins={[round(v) for v in top[0][2][1]]} end={[round(v) for v in top[0][2][2][:3]]})", flush=True)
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
    while sess.u_idx < 72207: # rel=1185
        sess.step_once()
    snap_cur = jc.dump_mutable(jp_gen, g_jp)
    j_start = len(sess.jp_pads)
    print(f"Start rel=1185 (j={j_start}): c={sj.coins} pos={[round(v,1) for v in sj.pos]} fa1={read_fly_state(sj)[5]} av1={read_fly_state(sj)[7]}", flush=True)

    all_pads = []

    # HOP 1: Curve SW into SW Pokey Head [-5372, 541, 3083] (act=101!), exiting naturally toward NW BC [-6939, 17, -3621]!
    def chk_hop1(g, s, pads):
        hd = find_sw_pokey_head(s)
        bc = find_sw_blue_coin(s)
        hit = (hd is not None and hd[2] == 101) or (bc is not None)
        return hit, (1 if hit else 0), f"c={s.coins} hd={hd} bc={bc}"
    h1 = shoot_hop(jp_gen, g_jp, sj, snap_cur,
                   waypoints=[(-5372.0, 545.0, 3090.0, 75.0)],
                   T_range=[23, 24, 25, 26],
                   next_target=(-6939.0, 60.0, -3621.0),
                   min_y=150.0, end_y_range=(350.0, 680.0),
                   wasm_check_fn=chk_hop1, K=5, gens=50, seed=11, tag="Hop1_SWPokeyKill")
    if not h1: return
    all_pads.extend(h1[4]); snap_cur = h1[5]

    # HOP 2: Natural smooth curve North straight into NW Pokey Blue Coin slot=153 (+5c -> 33c)!
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    nw_pos = get_obj_pos(sj, 153) or (-6939.0, 17.0, -3621.0)
    print(f"  Live NW BC={tuple(round(v,1) for v in nw_pos)} | SW BC={find_sw_blue_coin(sj)}", flush=True)
    def chk_hop2(g, s, pads):
        return (s.coins >= 33), s.coins, f"c={s.coins} sw_bc={find_sw_blue_coin(s)}"
    h2 = shoot_hop(jp_gen, g_jp, sj, snap_cur,
                   waypoints=[(nw_pos[0], nw_pos[1]+45.0, nw_pos[2]-25.0, 65.0)],
                   T_range=[19, 20, 21, 22, 23, 24, 25],
                   next_target=(-2290.0, 785.0, -2180.0),
                   min_y=100.0, end_y_range=(40.0, 240.0),
                   wasm_check_fn=chk_hop2, K=5, gens=55, seed=22, tag="Hop2_NW+5c")
    if not h2: return
    all_pads.extend(h2[4]); snap_cur = h2[5]

    # HOP 3: 3 Pyramid North Ledge coins [-2290, -2130, -1970, 768, -2180] (+3c -> 36c)!
    def chk_hop3(g, s, pads):
        return (s.coins >= 36), s.coins, f"c={s.coins}"
    h3 = shoot_hop(jp_gen, g_jp, sj, snap_cur,
                   waypoints=[(-2290.0, 800.0, -2180.0, 55.0), (-1970.0, 800.0, -2180.0, 55.0)],
                   T_range=[15, 16, 17, 18, 19, 20, 22],
                   next_target=(3380.0, 50.0, -4900.0),
                   min_y=120.0, end_y_range=(750.0, 1050.0),
                   wasm_check_fn=chk_hop3, K=5, gens=55, seed=33, tag="Hop3_PyrLedge+3c")
    if not h3: return
    all_pads.extend(h3[4]); snap_cur = h3[5]

    # HOP 4: North Red Coin [3380, 10, -4900] (+2c -> 38c)
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    e_pos = get_obj_pos(sj, 196) or (4875.0, 141.0, 760.0)
    def chk_hop4(g, s, pads):
        return (s.coins >= 38), s.coins, f"c={s.coins}"
    h4 = shoot_hop(jp_gen, g_jp, sj, snap_cur,
                   waypoints=[(3380.0, 45.0, -4900.0, 70.0)],
                   T_range=[17, 18, 19, 20, 22, 24],
                   next_target=(e_pos[0], e_pos[1]+45.0, e_pos[2]),
                   min_y=120.0, end_y_range=(50.0, 320.0),
                   wasm_check_fn=chk_hop4, K=5, gens=50, seed=44, tag="Hop4_NRed+2c")
    if not h4: return
    all_pads.extend(h4[4]); snap_cur = h4[5]

    # HOP 5a: E Blue Coin slot=196 (+5c -> 43c)
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    e_pos = get_obj_pos(sj, 196) or (4875.0, 141.0, 760.0)
    se_pos = get_obj_pos(sj, 137) or (4741.0, 0.0, 4232.0)
    print(f"  Live E BC={tuple(round(v,1) for v in e_pos)} SE BC={tuple(round(v,1) for v in se_pos)} SW BC={find_sw_blue_coin(sj)}", flush=True)
    def chk_hop5a(g, s, pads):
        return (s.coins >= 43), s.coins, f"c={s.coins}"
    h5a = shoot_hop(jp_gen, g_jp, sj, snap_cur,
                    waypoints=[(e_pos[0], e_pos[1]+45.0, e_pos[2]+30.0, 65.0)],
                    T_range=[17, 18, 19, 20, 22],
                    next_target=(se_pos[0], se_pos[1]+45.0, se_pos[2]),
                    min_y=180.0, end_y_range=(160.0, 380.0),
                    wasm_check_fn=chk_hop5a, K=5, gens=50, seed=51, tag="Hop5a_E+5c")
    if not h5a: return
    all_pads.extend(h5a[4]); snap_cur = h5a[5]

    # HOP 5b: SE Blue Coin slot=137 (+5c -> 48c)
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    se_pos = get_obj_pos(sj, 137) or (4741.0, 0.0, 4232.0)
    def chk_hop5b(g, s, pads):
        return (s.coins >= 48), s.coins, f"c={s.coins} sw_bc={find_sw_blue_coin(s)}"
    h5b = shoot_hop(jp_gen, g_jp, sj, snap_cur,
                    waypoints=[(se_pos[0], se_pos[1]+45.0, se_pos[2]-20.0, 65.0)],
                    T_range=[10, 11, 12, 13, 14, 15],
                    next_target=(-7450.0, 45.0, 7560.0),
                    min_y=120.0, end_y_range=(45.0, 260.0),
                    wasm_check_fn=chk_hop5b, K=4, gens=50, seed=52, tag="Hop5b_SE+5c")
    if not h5b: return
    all_pads.extend(h5b[4]); snap_cur = h5b[5]

    out_path = os.path.join(BASE, "runs/old_star_opt/scout-5/v057_hops_1to5_50c.json")
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    jc.restore_mutable(jp_gen, g_jp, snap_cur); sj.refresh_base()
    json.dump({"rel_start": 1185, "j_start": j_start, "n_pads": len(all_pads), "coins": sj.coins,
               "end_state": list(read_fly_state(sj)), "sw_bc": find_sw_blue_coin(sj),
               "pads": all_pads}, open(out_path, "w"), indent=2)
    print(f"\n*** HOPS 1-5 DONE in {time.time()-t0:.1f}s! fly_f={len(all_pads)} (rel={1185+len(all_pads)}) c={sj.coins} sw_bc={find_sw_blue_coin(sj)} ***")

if __name__ == "__main__":
    main()
