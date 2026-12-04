#!/usr/bin/env python3
"""Warm-start u+966..1028 -> dp<0.01u (100% raw US u+0..835, exact fk=826/obj[8]/penguin!), then micro-nudge u+1028..1046 for c=29 & dp<0.001 -> FULL V002+V003!"""
import struct, sys, math, json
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

    U2_L6 = 4236; U3_END = 7690
    K0, K1, K2 = 966, 1028, 1052
    ug = gen_u.create_game(); su = jc.FastState(ug, jc.US)
    for p in us[:U2_L6]: ug.step_game(p)
    us_rng = su.rng; us_gt = su.gt
    us_tgt = {}
    for k in range(K2):
        ug.step_game(us[U2_L6 + k])
        if k + 1 in (K1, K2):
            us_tgt[k + 1] = (su.pos, su.vel, su.yaw, su.action, su.coins)
    sn_uK2 = jc.dump_mutable(gen_u, ug)

    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in c01[:4171]: jg.step_game(p)
    jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", us_rng))
    jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", us_gt))
    jp_pads = []
    for k in range(835):
        p = us[U2_L6 + k]; jp_pads.append(p); jg.step_game(p)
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
                    if 835 + len(seq) == 900: dlg_seq = seq
                    break
            if dlg_seq is not None: break
        if dlg_seq is not None: break
    jc.restore_mutable(gen_j, jg, sn835)
    for p in dlg_seq: jp_pads.append(p); jg.step_game(p)
    for k in range(900, 966):
        p = us[U2_L6 + k]; jp_pads.append(p); jg.step_game(p)
    sn_j966 = jc.dump_mutable(gen_j, jg)

    # STEP 1: Optimize K0=966..K1=1028 -> dp < 0.02u (NO coin penalty, exact US track!)
    N1 = K1 - K0
    btns1 = [us[U2_L6 + K0 + i].button for i in range(N1)]
    sxs1  = [us[U2_L6 + K0 + i].stick_x for i in range(N1)]
    sys1  = [us[U2_L6 + K0 + i].stick_y for i in range(N1)]
    sxs1[1] = -5; sys1[1] = 53
    for i in range(11, 15): sxs1[i] = -10; sys1[i] = 127

    t1_pos, t1_vel, t1_yaw, t1_act, _ = us_tgt[K1]
    def eval1(sxc, syc):
        jc.restore_mutable(gen_j, jg, sn_j966)
        for i in range(N1): jg.step_game(make_pad(btns1[i], sxc[i], syc[i]))
        dp = math.dist(sj.pos, t1_pos)
        dv = math.hypot(sj.vel[0] - t1_vel[0], sj.vel[2] - t1_vel[2])
        dyaw = abs(((sj.yaw - t1_yaw + 32768) % 65536) - 32768)
        return dp + 6.0*dv + 0.01*dyaw + (0.0 if sj.action == t1_act else 5000.0), dp, dv, dyaw

    best_sc, bdp, bdv, bdyaw = eval1(sxs1, sys1)
    for step_sz in [128, 64, 32, 16, 8, 4, 2, 1]:
        if step_sz >= 16: wins = [(i, min(N1, i+6)) for i in range(10, N1, 3)] + [(10, 16), (14, 22), (20, 30), (28, 40), (38, N1)]
        elif step_sz >= 4: wins = [(i, min(N1, i+4)) for i in range(10, N1, 2)] + [(i, i+2) for i in range(10, N1-1, 2)]
        else:            wins = [(i, i+2) for i in range(10, N1-1, 2)] + [(i, i+1) for i in range(10, N1)]
        improved = True; rounds = 0
        while improved and rounds < 4:
            improved = False; rounds += 1
            for a, b in wins:
                for axis in (0, 1):
                    for delta in (-step_sz, step_sz):
                        sxt = list(sxs1); syt = list(sys1)
                        ch = False
                        for i in range(a, b):
                            if axis == 0:
                                nv = max(-128, min(127, sxt[i] + delta))
                                if nv != sxt[i]: sxt[i] = nv; ch = True
                            else:
                                nv = max(-128, min(127, syt[i] + delta))
                                if nv != syt[i]: syt[i] = nv; ch = True
                        if not ch: continue
                        sc, dp, dv, dyaw = eval1(sxt, syt)
                        if sc < best_sc - 1e-5:
                            best_sc, bdp, bdv, bdyaw = sc, dp, dv, dyaw
                            sxs1, sys1 = sxt, syt; improved = True
        if best_sc < 0.005: break
    print(f"Step 1 @ u+{K1}: dp={bdp:.5f} dv={bdv:.5f} dyaw={bdyaw}", flush=True)

    # STEP 2: Extend to K2=1052 with warm-started sxs1/sys1 + raw US 1028..1052, and micro-nudge for c==29 & dp<0.002!
    N2 = K2 - K0
    btns2 = btns1 + [us[U2_L6 + k].button for k in range(K1, K2)]
    sxs2  = sxs1  + [us[U2_L6 + k].stick_x for k in range(K1, K2)]
    sys2  = sys1  + [us[U2_L6 + k].stick_y for k in range(K1, K2)]
    t2_pos, t2_vel, t2_yaw, t2_act, t2_c = us_tgt[K2]

    def eval2(sxc, syc):
        jc.restore_mutable(gen_j, jg, sn_j966)
        for i in range(N2): jg.step_game(make_pad(btns2[i], sxc[i], syc[i]))
        dp = math.dist(sj.pos, t2_pos)
        dv = math.hypot(sj.vel[0] - t2_vel[0], sj.vel[2] - t2_vel[2])
        dyaw = abs(((sj.yaw - t2_yaw + 32768) % 65536) - 32768)
        cpen = max(0, t2_c - sj.coins) * 100.0
        return dp + 15.0*dv + 0.05*dyaw + cpen + (0.0 if sj.action == t2_act else 5000.0), dp, dv, dyaw, sj.coins

    best_sc, bdp, bdv, bdyaw, bc = eval2(sxs2, sys2)
    print(f"Step 2 init @ u+{K2}: dp={bdp:.5f} dv={bdv:.5f} dyaw={bdyaw} c={bc}/{t2_c}", flush=True)
    # Only touch tiny steps [4, 2, 1] across i=45..N2 (u+1011..1052) so penguin NEVER shifts!
    for step_sz in [8, 4, 2, 1]:
        wins = [(i, i+2) for i in range(45, N2-1, 2)] + [(i, i+1) for i in range(45, N2)] + [(i, i+2) for i in range(14, 45, 2)]
        improved = True; rounds = 0
        while improved and rounds < 4:
            improved = False; rounds += 1
            for a, b in wins:
                for axis in (0, 1):
                    for delta in (-step_sz, step_sz):
                        sxt = list(sxs2); syt = list(sys2)
                        ch = False
                        for i in range(a, b):
                            if axis == 0:
                                nv = max(-128, min(127, sxt[i] + delta))
                                if nv != sxt[i]: sxt[i] = nv; ch = True
                            else:
                                nv = max(-128, min(127, syt[i] + delta))
                                if nv != syt[i]: syt[i] = nv; ch = True
                        if not ch: continue
                        sc, dp, dv, dyaw, cc = eval2(sxt, syt)
                        if sc < best_sc - 1e-5:
                            best_sc, bdp, bdv, bdyaw, bc = sc, dp, dv, dyaw, cc
                            sxs2, sys2 = sxt, syt; improved = True
        print(f"  step={step_sz}: sc={best_sc:.5f} dp={bdp:.5f} dv={bdv:.5f} dyaw={bdyaw} c={bc}/{t2_c}", flush=True)
        if best_sc < 0.002 and bc >= t2_c: break

    jc.restore_mutable(gen_j, jg, sn_j966)
    for i in range(N2):
        p = make_pad(btns2[i], sxs2[i], sys2[i]); jp_pads.append(p); jg.step_game(p)

    # FULL V002 + V003 LOCKSTEP REPLAY FROM u+1052!!
    jc.restore_mutable(gen_u, ug, sn_uK2)
    s2 = jc.LockstepSession(ug, U2_L6 + K2, jg, us, jp_gen=gen_j)
    base_f = len(jp_pads)
    st_prev = sj.stars
    v2_end = None; v3_end = None
    print(f"\n=== FULL V002 + V003 LOCKSTEP REPLAY from u+{K2} (j+{base_f}) ===", flush=True)
    for step in range(U3_END - (U2_L6 + K2) + 300):
        s2.step_once()
        tot_f = base_f + len(s2.jp_pads)
        du = s2.u_idx - U2_L6
        if du in (1060, 1180, 1340, 1345, 1500, 1700, 1890, 1995, 2100, 2280, 2450, 2562, 2860, 3160, 3340):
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
            full_pads = jp_pads + list(s2.jp_pads)
            with open(f"{BASE}/tools/old_star_opt/scout-2/v002_v003_solved_pads.json", "w") as f:
                json.dump({"v2_end": v2_end, "v3_end": v3_end, "exit_rng": sj.rng, "pads": [(p.button, p.stick_x, p.stick_y) for p in full_pads]}, f)
            break
    if v3_end is None:
        print(f"  stopped: j+{base_f+len(s2.jp_pads)} u+{s2.u_idx-U2_L6} L{sj.level}A{sj.area} st={sj.stars} c={sj.coins} dp={math.dist(sj.pos, su.pos):.1f}", flush=True)

if __name__ == "__main__":
    main()
