#!/usr/bin/env python3
"""Two-stage exact CCM slide sync (Stage 1: u+966..1085 c=30, Stage 2: u+1150..1338 c=52 & dp<0.002u) -> FULL V002+V003!"""
import struct, sys, math, json
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def make_pad(btn, sx, sy):
    p = GamePad()
    p.button = btn; p.stick_x = sx; p.stick_y = sy
    return p

def coord_descent(gen_j, jg, sj, sn_start, btns, sxs, sys_, tgt_pos, tgt_vel, tgt_yaw, tgt_act, tgt_c, wins_by_step, steps=(32,16,8,4,2,1)):
    N = len(btns)
    def eval_seq(sxs_c, sys_c):
        jc.restore_mutable(gen_j, jg, sn_start)
        for i in range(N): jg.step_game(make_pad(btns[i], sxs_c[i], sys_c[i]))
        dp = math.dist(sj.pos, tgt_pos)
        dv = math.hypot(sj.vel[0] - tgt_vel[0], sj.vel[2] - tgt_vel[2])
        dyaw = abs(((sj.yaw - tgt_yaw + 32768) % 65536) - 32768)
        cpen = max(0, tgt_c - sj.coins) * 500.0
        apen = 0.0 if sj.action == tgt_act else 5000.0
        return dp + 40.0*dv + 0.15*dyaw + cpen + apen, dp, dv, dyaw, sj.coins

    best_sc, bdp, bdv, bdyaw, bc = eval_seq(sxs, sys_)
    print(f"  Init: sc={best_sc:.4f} dp={bdp:.4f} dv={bdv:.4f} dyaw={bdyaw} c={bc}/{tgt_c}", flush=True)
    for step_sz in steps:
        wins = wins_by_step(step_sz, N)
        improved = True; rounds = 0
        while improved and rounds < 3:
            improved = False; rounds += 1
            for a, b in wins:
                for axis in (0, 1):
                    for delta in (-step_sz, step_sz):
                        sxs_t = list(sxs); sys_t = list(sys_)
                        changed = False
                        for i in range(a, b):
                            if axis == 0:
                                nv = max(-128, min(127, sxs_t[i] + delta))
                                if nv != sxs_t[i]: sxs_t[i] = nv; changed = True
                            else:
                                nv = max(-128, min(127, sys_t[i] + delta))
                                if nv != sys_t[i]: sys_t[i] = nv; changed = True
                        if not changed: continue
                        sc, dp, dv, dyaw, cc = eval_seq(sxs_t, sys_t)
                        if sc < best_sc - 1e-5:
                            best_sc, bdp, bdv, bdyaw, bc = sc, dp, dv, dyaw, cc
                            sxs, sys_ = sxs_t, sys_t; improved = True
        print(f"  step={step_sz:2d}: sc={best_sc:.5f} dp={bdp:.5f} dv={bdv:.5f} dyaw={bdyaw} c={bc}/{tgt_c}", flush=True)
        if best_sc < 0.005 and bc >= tgt_c:
            break
    return sxs, sys_, best_sc, bdp, bdv, bdyaw, bc

def main():
    _, us = jc.load_m64(jc.US_M64)
    _, c01 = jc.load_m64(f"{BASE}/tools/jp_port/chain/v001.m64")
    gen_u = SM64GameGenerator.from_file(jc.US_ROM)
    gen_j = SM64GameGenerator.from_file(jc.JP_ROM)

    U2_L6 = 4236
    U3_END = 7690
    K0, K1, K2 = 966, 1085, 1338
    ug = gen_u.create_game(); su = jc.FastState(ug, jc.US)
    for p in us[:U2_L6]: ug.step_game(p)
    us_rng = su.rng; us_gt = su.gt
    us_targets = {}
    for k in range(K2):
        ug.step_game(us[U2_L6 + k])
        if k + 1 in (K1, 1185, K2):
            us_targets[k + 1] = (su.pos, su.vel, su.yaw, su.action, su.coins)
    sn_uK2 = jc.dump_mutable(gen_u, ug)

    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in c01[:4171]: jg.step_game(p)
    jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", us_rng))
    jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", us_gt))
    jp_pads_all = []
    for k in range(835):
        o = us[U2_L6 + k]
        btn, sx, sy = o.button, o.stick_x, o.stick_y
        if k == 809: btn |= 0x8000
        if k == 822: btn &= ~0x4000
        if k == 823: btn |= 0x4000; sx = 0; sy = 70
        p = make_pad(btn, sx, sy); jp_pads_all.append(p); jg.step_game(p)

    # Close DIALOG_55 at EXACT j+900 so Racing Penguin is 100% BIT-EXACT at u+1341 penguin boost!
    sn835 = jc.dump_mutable(gen_j, jg)
    dlg_seq = None
    for p1 in [10, 15, 20]:
        for p2 in range(p1 + 2, 75):
            jc.restore_mutable(gen_j, jg, sn835)
            seq = []
            for t in range(90):
                p = make_pad(0x8000 if (t == p1 or t == p2 or (t > p2 and (t - p2) % 2 == 0)) else 0, 0, 0)
                seq.append(p); jg.step_game(p)
                if sj.time_stop == 0:
                    if 835 + len(seq) == 900:
                        dlg_seq = seq
                    break
            if dlg_seq is not None: break
        if dlg_seq is not None: break
    assert dlg_seq is not None, "Failed to close DIALOG_55 at j+900"
    jc.restore_mutable(gen_j, jg, sn835)
    for p in dlg_seq: jp_pads_all.append(p); jg.step_game(p)
    for k in range(900, 966):
        p = us[U2_L6 + k]; jp_pads_all.append(p); jg.step_game(p)
    sn_j966 = jc.dump_mutable(gen_j, jg)

    # STAGE 1: K0=966..K1=1085 (grab c==30 & align!)
    print("=== STAGE 1: u+966..1085 (c=30) ===", flush=True)
    N1 = K1 - K0
    b1 = [us[U2_L6 + K0 + i].button for i in range(N1)]
    x1 = [us[U2_L6 + K0 + i].stick_x for i in range(N1)]
    y1 = [us[U2_L6 + K0 + i].stick_y for i in range(N1)]
    def w1(step_sz, N):
        if step_sz >= 16: return [(i, min(N, i+10)) for i in range(14, N, 6)] + [(i, min(N, i+6)) for i in range(14, N, 4)]
        if step_sz >= 4:  return [(i, min(N, i+4)) for i in range(14, N, 3)] + [(i, i+2) for i in range(14, N-1, 2)]
        return [(i, i+2) for i in range(14, N-1, 2)] + [(i, i+1) for i in range(14, N)]
    x1, y1, *_ = coord_descent(gen_j, jg, sj, sn_j966, b1, x1, y1, *us_targets[K1], w1)

    jc.restore_mutable(gen_j, jg, sn_j966)
    for i in range(N1):
        p = make_pad(b1[i], x1[i], y1[i]); jp_pads_all.append(p); jg.step_game(p)

    # Advance to u+1160 (just before air jump coin line u+1160..1185), then Stage 2 u+1160..1338 -> c=52 & dp<0.002u!
    for k in range(K1, 1160):
        p = us[U2_L6 + k]; jp_pads_all.append(p); jg.step_game(p)
    sn_j1160 = jc.dump_mutable(gen_j, jg)

    print("=== STAGE 2: u+1160..1338 (c=52 & dp<0.002u) ===", flush=True)
    N2 = K2 - 1160
    b2 = [us[U2_L6 + 1160 + i].button for i in range(N2)]
    x2 = [us[U2_L6 + 1160 + i].stick_x for i in range(N2)]
    y2 = [us[U2_L6 + 1160 + i].stick_y for i in range(N2)]
    def w2(step_sz, N):
        # Only tweak small windows around coin jump [0..35] and straightaway [60..N-10]
        if step_sz >= 4: return [(i, min(N, i+4)) for i in range(0, 36, 3)] + [(i, min(N, i+6)) for i in range(45, N-8, 5)]
        return [(i, i+2) for i in range(0, 34, 2)] + [(i, i+2) for i in range(45, N-8, 2)] + [(i, i+1) for i in range(100, N-6)]
    x2, y2, *_ = coord_descent(gen_j, jg, sj, sn_j1160, b2, x2, y2, *us_targets[K2], w2, steps=(8,4,2,1))

    jc.restore_mutable(gen_j, jg, sn_j1160)
    for i in range(N2):
        p = make_pad(b2[i], x2[i], y2[i]); jp_pads_all.append(p); jg.step_game(p)

    # Save solved prefix pads up to K2 so we never have to re-solve!
    with open(f"{BASE}/tools/old_star_opt/scout-2/v002_slide_patch.json", "w") as f:
        json.dump({"pads_u0_to_K2": [(p.button, p.stick_x, p.stick_y) for p in jp_pads_all], "K2": K2}, f)

    # FULL V002 + V003 LOCKSTEP REPLAY FROM K2=1338!!
    jc.restore_mutable(gen_u, ug, sn_uK2)
    s2 = jc.LockstepSession(ug, U2_L6 + K2, jg, us, jp_gen=gen_j)
    base_f = len(jp_pads_all)
    st_prev = sj.stars
    v2_end = None; v3_end = None
    print(f"\n=== FULL V002 + V003 LOCKSTEP REPLAY from u+{K2} (j+{base_f}) ===", flush=True)
    for step in range(U3_END - (U2_L6 + K2) + 300):
        s2.step_once()
        tot_f = base_f + len(s2.jp_pads)
        du = s2.u_idx - U2_L6
        if du in (1345, 1360, 1500, 1700, 1890, 1995, 2100, 2280, 2450, 2562, 2860, 3160, 3340):
            print(f"  chk u+{du:4d} j+{tot_f:4d} dp={math.dist(sj.pos, su.pos):6.2f} J(L{sj.level}A{sj.area} st={sj.stars} c={sj.coins:3d} rng={sj.rng:04x}) U(L{su.level}A{su.area} st={su.stars} c={su.coins:3d} rng={su.rng:04x})", flush=True)
        if sj.stars != st_prev:
            print(f"  *** f+{tot_f:4d} (u+{du:4d}): STAR {sj.stars} ccm=0x{sj.course_stars[3]:02x} c={sj.coins} rng=0x{sj.rng:04x} (U=0x{su.rng:04x}) ***", flush=True)
            st_prev = sj.stars
        if v2_end is None and sj.stars >= 4 and sj.level == 6 and sj.area == 1 and sj.action == 0x1926:
            v2_end = tot_f
            print(f"  *** V002 COMPLETE @ +{v2_end}f ({v2_end-2562:+d}f vs US 2562!) rng=0x{sj.rng:04x} (U=0x{su.rng:04x}) ***", flush=True)
        if v2_end is not None and v3_end is None and sj.stars >= 5 and sj.level == 6 and sj.area == 1 and sj.action == 0x1926:
            v3_end = tot_f
            print(f"  *** V003 COMPLETE @ +{v3_end}f (V003={v3_end-v2_end}f {v3_end-v2_end-892:+d}f, TOTAL={v3_end}f {v3_end-3454:+d}f!) rng=0x{sj.rng:04x} (U=0x{su.rng:04x}) ***", flush=True)
            # Save FULL V002+V003 pads!
            full_pads = jp_pads_all + list(s2.jp_pads)
            with open(f"{BASE}/tools/old_star_opt/scout-2/v002_v003_solved_pads.json", "w") as f:
                json.dump({"v2_end": v2_end, "v3_end": v3_end, "exit_rng": sj.rng, "pads": [(p.button, p.stick_x, p.stick_y) for p in full_pads]}, f)
            break
    if v3_end is None:
        print(f"  stopped: j+{base_f+len(s2.jp_pads)} u+{s2.u_idx-U2_L6} L{sj.level}A{sj.area} st={sj.stars} c={sj.coins} dp={math.dist(sj.pos, su.pos):.1f}", flush=True)

if __name__ == "__main__":
    main()
