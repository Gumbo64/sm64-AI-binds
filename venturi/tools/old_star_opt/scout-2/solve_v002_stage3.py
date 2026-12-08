#!/usr/bin/env python3
"""Stage 3: correct the tiny 2.8u penguin-bump offset on u+1345..1415 -> dp<0.002u -> FULL V002+V003 CLEAR!"""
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
    patch = json.load(open(f"{BASE}/tools/old_star_opt/scout-2/v002_slide_patch.json"))
    gen_u = SM64GameGenerator.from_file(jc.US_ROM)
    gen_j = SM64GameGenerator.from_file(jc.JP_ROM)

    U2_L6 = 4236; U3_END = 7690
    K2 = patch["K2"] # 1338
    # Start Stage 3 BEFORE the u+1341 penguin bump (at u+1310!) so Mario controls the exact penguin boost & longitudinal dx!
    K3A, K3B = 1310, 1425

    ug = gen_u.create_game(); su = jc.FastState(ug, jc.US)
    for p in us[:U2_L6 + K3B]: ug.step_game(p)
    sn_uK3B = jc.dump_mutable(gen_u, ug)
    tgt_pos, tgt_vel, tgt_yaw, tgt_act, tgt_c = su.pos, su.vel, su.yaw, su.action, su.coins
    print(f"US @ u+{K3B}: pos={tuple(round(x,3) for x in tgt_pos)} vel=({tgt_vel[0]:.3f},{tgt_vel[2]:.3f}) yaw={tgt_yaw} c={tgt_c} act={tgt_act:08x}")

    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in c01[:4171]: jg.step_game(p)
    jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", 0xa0b9))
    jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", 4237))
    jp_pads = []
    # patch["pads_u0_to_K2"] has length K2 (1338) when ts0@900; take up to K3A!
    cut = len(patch["pads_u0_to_K2"]) - (K2 - K3A)
    for b, sx, sy in patch["pads_u0_to_K2"][:cut]:
        p = make_pad(b, sx, sy); jp_pads.append(p); jg.step_game(p)
    sn_jK3A = jc.dump_mutable(gen_j, jg)

    N = K3B - K3A
    btns = [us[U2_L6 + K3A + i].button for i in range(N)]
    sxs  = [us[U2_L6 + K3A + i].stick_x for i in range(N)]
    sys_ = [us[U2_L6 + K3A + i].stick_y for i in range(N)]

    def eval_seq(sxs_c, sys_c):
        jc.restore_mutable(gen_j, jg, sn_jK3A)
        for i in range(N): jg.step_game(make_pad(btns[i], sxs_c[i], sys_c[i]))
        dp = math.dist(sj.pos, tgt_pos)
        dv = math.hypot(sj.vel[0] - tgt_vel[0], sj.vel[2] - tgt_vel[2])
        dyaw = abs(((sj.yaw - tgt_yaw + 32768) % 65536) - 32768)
        cpen = max(0, tgt_c - sj.coins) * 500.0
        apen = 0.0 if sj.action == tgt_act else 5000.0
        return dp + 40.0*dv + 0.15*dyaw + cpen + apen, dp, dv, dyaw, sj.coins

    best_sc, bdp, bdv, bdyaw, bc = eval_seq(sxs, sys_)
    print(f"Init @ u+{K3B}: sc={best_sc:.3f} dp={bdp:.3f} dv={bdv:.3f} dyaw={bdyaw} c={bc}/{tgt_c}", flush=True)
    for step_sz in [32, 16, 8, 4, 2, 1]:
        if step_sz >= 8: wins = [(i, min(N, i+8)) for i in range(0, N, 5)] + [(i, min(N, i+4)) for i in range(0, N, 3)]
        else:            wins = [(i, i+2) for i in range(0, N-1, 2)] + [(i, i+1) for i in range(0, N)]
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
        if best_sc < 0.005 and bc >= tgt_c: break

    jc.restore_mutable(gen_j, jg, sn_jK3A)
    for i in range(N):
        p = make_pad(btns[i], sxs[i], sys_[i]); jp_pads.append(p); jg.step_game(p)

    # FULL V002 + V003 LOCKSTEP REPLAY FROM K3B=1415!!
    jc.restore_mutable(gen_u, ug, sn_uK3B)
    s2 = jc.LockstepSession(ug, U2_L6 + K3B, jg, us, jp_gen=gen_j)
    base_f = len(jp_pads)
    st_prev = sj.stars
    v2_end = None; v3_end = None
    print(f"\n=== FULL V002 + V003 LOCKSTEP REPLAY from u+{K3B} (j+{base_f}) ===", flush=True)
    for step in range(U3_END - (U2_L6 + K3B) + 300):
        s2.step_once()
        tot_f = base_f + len(s2.jp_pads)
        du = s2.u_idx - U2_L6
        if du in (1450, 1500, 1600, 1700, 1800, 1890, 1995, 2100, 2280, 2450, 2562, 2860, 3160, 3340):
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
