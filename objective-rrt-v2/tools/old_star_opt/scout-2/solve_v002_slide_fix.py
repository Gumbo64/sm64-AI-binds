#!/usr/bin/env python3
"""Hold A 1-3 extra frames on u+809..811 -> air-dive at u+823/824 -> fv >= 43.2 at DIALOG_55 -> 0.00u sync at u+1028 -> FULL V002+V003!"""
import struct, sys, math
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def make_pad(btn, sx, sy):
    p = GamePad()
    p.button = btn; p.stick_x = sx; p.stick_y = sy
    return p

def main():
    _, us = jc.load_m64(jc.US_M64)
    _, c01 = jc.load_m64(f"{BASE}/tools/jp_port/chain/v001.m64")
    gen_u = SM64GameGenerator.from_file(jc.US_ROM)
    gen_j = SM64GameGenerator.from_file(jc.JP_ROM)

    U2_L6 = 4236
    U3_END = 7690
    ug = gen_u.create_game(); su = jc.FastState(ug, jc.US)
    for p in us[:U2_L6]: ug.step_game(p)
    sn_u2 = jc.dump_mutable(gen_u, ug)
    us_rng = su.rng; us_gt = su.gt

    for k in range(1028): ug.step_game(us[U2_L6 + k])
    sn_u1028 = jc.dump_mutable(gen_u, ug)
    tgt_pos, tgt_vel, tgt_yaw, tgt_act = su.pos, su.vel, su.yaw, su.action
    print(f"US @ u+1028: pos={tuple(round(x,3) for x in tgt_pos)} vel=({tgt_vel[0]:.3f},{tgt_vel[2]:.3f}) yaw={tgt_yaw} act={tgt_act:08x}")

    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in c01[:4171]: jg.step_game(p)
    jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", us_rng))
    jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", us_gt))
    for k in range(800): jg.step_game(us[U2_L6 + k])
    sn_j800 = jc.dump_mutable(gen_j, jg)

    # Sweep extra A hold frames (0..5) + dive frame (822..828)!
    good = []
    for extra_a in [1, 2, 3, 4]:
        for dive_k in range(822, 829):
            jc.restore_mutable(gen_j, jg, sn_j800)
            pre_seq = []
            fk = None
            for k in range(800, 838):
                o = us[U2_L6 + k]
                btn, sx, sy = o.button, o.stick_x, o.stick_y
                if 809 <= k < 809 + extra_a: btn |= 0x8000
                if k == 822 and dive_k != 822: btn &= ~0x4000
                if k == dive_k: btn |= 0x4000; sx = 0; sy = 70
                p = make_pad(btn, sx, sy); pre_seq.append(p); jg.step_game(p)
                if sj.action == 0x20001306:
                    fk = k; break
            if fk is None or sj.fvel < 42.3:
                continue
            fpos, ffv, fyaw = sj.pos, sj.fvel, sj.yaw
            jc.restore_mutable(gen_u, ug, sn_u2)
            for k in range(826): ug.step_game(us[U2_L6 + k])
            sess = jc.LockstepSession(ug, U2_L6 + 826, jg, us, jp_gen=gen_j)
            while sess.u_idx < U2_L6 + 1028:
                sess.step_once()
            dx = sj.pos[0] - tgt_pos[0]; dz = sj.pos[2] - tgt_pos[2]
            dp = math.dist(sj.pos, tgt_pos)
            tot_j = 800 + len(pre_seq) + len(sess.jp_pads)
            print(f"  exA={extra_a} dive={dive_k} -> fk={fk} fv={ffv:5.2f} x_f={fpos[0]:7.1f} | @u+1028(j+{tot_j}): dx={dx:+6.2f} dz={dz:+6.2f} dp={dp:6.2f} act={sj.action:08x}")
            if dx >= 0.0 and sj.action == tgt_act:
                good.append((tot_j - 1022 + 0.05*abs(dx), extra_a, dive_k, fk, pre_seq, ffv, dx, dz, tot_j))

    if not good:
        print("No dx >= 0 found!")
        return
    good.sort(key=lambda x: x[0])
    _, bexA, bdive, bfk, bpre, bfv, bdx, bdz, btot = good[0]
    print(f"\nSelected: exA={bexA} dive={bdive} fk={bfk} fv={bfv:.2f} raw_dx1028={bdx:+.2f} raw_dz1028={bdz:+.2f} j1028={btot}")

    # Advance to u+966
    jc.restore_mutable(gen_j, jg, sn_j800)
    for p in bpre: jg.step_game(p)
    jc.restore_mutable(gen_u, ug, sn_u2)
    for k in range(826): ug.step_game(us[U2_L6 + k])
    sess = jc.LockstepSession(ug, U2_L6 + 826, jg, us, jp_gen=gen_j)
    K0, K1 = 966, 1028
    while sess.u_idx < U2_L6 + K0:
        sess.step_once()
    sn_j966 = jc.dump_mutable(gen_j, jg)
    j966_len = 800 + len(bpre) + len(sess.jp_pads)

    N = K1 - K0
    btns = [us[U2_L6 + K0 + i].button for i in range(N)]
    sxs  = [us[U2_L6 + K0 + i].stick_x for i in range(N)]
    sys_ = [us[U2_L6 + K0 + i].stick_y for i in range(N)]

    def eval_seq(sxs_c, sys_c):
        jc.restore_mutable(gen_j, jg, sn_j966)
        for i in range(N):
            jg.step_game(make_pad(btns[i], sxs_c[i], sys_c[i]))
        dp = math.dist(sj.pos, tgt_pos)
        dv = math.hypot(sj.vel[0] - tgt_vel[0], sj.vel[2] - tgt_vel[2])
        dyaw = abs(((sj.yaw - tgt_yaw + 32768) % 65536) - 32768)
        pen = 0.0 if sj.action == tgt_act else 100.0
        return dp + 6.0 * dv + 0.01 * dyaw + pen, dp, dv, dyaw, sj.pos

    best_sc, bdp, bdv, bdyaw, bpos = eval_seq(sxs, sys_)
    print(f"Init @ u+1028: sc={best_sc:.3f} dp={bdp:.3f} dv={bdv:.3f} dyaw={bdyaw} dx={bpos[0]-tgt_pos[0]:+.3f} dz={bpos[2]-tgt_pos[2]:+.3f}")

    windows = [
        (0, 6), (6, 12), (12, 18), (18, 26), (26, 36), (36, 48), (48, N),
        (10, 16), (14, 22), (20, 30), (30, 42),
    ] + [(i, i+2) for i in range(10, N-1, 2)] + [(i, i+1) for i in range(10, N)]

    for step_sz in [32, 16, 8, 4, 2, 1]:
        improved = True; rounds = 0
        while improved and rounds < 4:
            improved = False; rounds += 1
            for a, b in windows:
                if step_sz >= 8 and (b - a) < 2: continue
                if step_sz <= 2 and (b - a) > 10: continue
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
                        sc, dp, dv, dyaw, pos = eval_seq(sxs_t, sys_t)
                        if sc < best_sc - 1e-4:
                            best_sc, bdp, bdv, bdyaw, bpos = sc, dp, dv, dyaw, pos
                            sxs, sys_ = sxs_t, sys_t
                            improved = True
        print(f"After step={step_sz:2d}: sc={best_sc:.4f} dp={bdp:.4f} dv={bdv:.4f} dyaw={bdyaw} dx={bpos[0]-tgt_pos[0]:+.4f} dz={bpos[2]-tgt_pos[2]:+.4f}", flush=True)
        if best_sc < 0.03:
            break

    # FULL V002 + V003 REPLAY!!
    print("\n=== FULL V002 + V003 LOCKSTEP REPLAY ===", flush=True)
    jc.restore_mutable(gen_j, jg, sn_j966)
    for i in range(N):
        jg.step_game(make_pad(btns[i], sxs[i], sys_[i]))
    jc.restore_mutable(gen_u, ug, sn_u1028)
    s2 = jc.LockstepSession(ug, U2_L6 + K1, jg, us, jp_gen=gen_j)
    base_f = j966_len + N
    st_prev = sj.stars
    v2_end = None; v3_end = None
    for step in range(U3_END - (U2_L6 + K1) + 250):
        s2.step_once()
        tot_f = base_f + len(s2.jp_pads)
        du = s2.u_idx - U2_L6
        if du in (1060, 1180, 1340, 1345, 1350, 1360, 1500, 1700, 1950, 2000, 2100, 2280, 2450):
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
            break
    if v3_end is None:
        print(f"  stopped: j+{base_f+len(s2.jp_pads)} u+{s2.u_idx-U2_L6} L{sj.level}A{sj.area} st={sj.stars} c={sj.coins} dp={math.dist(sj.pos, su.pos):.1f} pos={tuple(round(x,1) for x in sj.pos)} act={hex(sj.action)}", flush=True)

if __name__ == "__main__":
    main()
