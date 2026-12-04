#!/usr/bin/env python3
"""TEST FULL BIT-EXACT V002 + V003 REPLAY ON JP WITH ENTRY RNG SHIFTED BY -40 TICKS + exA=1 dive=823!"""
import struct, sys, math
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def rng_next(x):
    if x == 0x560a: x = 0
    s0 = (x & 0xff) << 8
    s0 ^= x
    x = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xff80
    if (s0 & 1) == 0:
        x = 0x1ff4 if s1 == 0xaa55 else (s1 ^ 0x1ff4)
    else:
        x = s1 ^ 0x8180
    return x & 0xffff

_RNG_SEQ = []
_RNG_IDX = {}
_x = 0
for _i in range(65114):
    _RNG_SEQ.append(_x)
    _RNG_IDX[_x] = _i
    _x = rng_next(_x)

def rng_shift(val, delta):
    return _RNG_SEQ[(_RNG_IDX[val] + delta) % 65114]

def rng_dist(a, b):
    return (_RNG_IDX[b] - _RNG_IDX[a]) % 65114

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
    tgt_pos, tgt_vel, tgt_yaw, tgt_act, tgt_rng1028 = su.pos, su.vel, su.yaw, su.action, su.rng
    print(f"US @ u+1028: pos={tuple(round(x,3) for x in tgt_pos)} rng=0x{tgt_rng1028:04x} gt={su.gt}")

    # Test entry RNG shifted by -40 ticks (exact compensation for +2f freeze at u+828!)
    # Check what RNG we land on at u+828 first, and verify snow in L5A1 didn't change RNG count!
    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in c01[:4171]: jg.step_game(p)
    sn_j0 = jc.dump_mutable(gen_j, jg)

    entry_rng = rng_shift(us_rng, -40)
    for it in range(3):
        jc.restore_mutable(gen_j, jg, sn_j0)
        jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", entry_rng))
        jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", us_gt))
        for k in range(835):
            o = us[U2_L6 + k]
            btn, sx, sy = o.button, o.stick_x, o.stick_y
            if k == 809: btn |= 0x8000
            if k == 822: btn &= ~0x4000
            if k == 823: btn |= 0x4000; sx = 0; sy = 70
            jg.step_game(make_pad(btn, sx, sy))
        d = rng_dist(sj.rng, 0xe5ef)
        if d > 32557: d -= 65114
        print(f"  iter {it}: entry_rng=0x{entry_rng:04x} -> u+835 rng=0x{sj.rng:04x} (diff to 0xe5ef: {d:+d}) c={sj.coins}")
        if d == 0:
            break
        entry_rng = rng_shift(entry_rng, d)

    # Now run from entry_rng with exact DIALOG_55 close at j+899!
    jc.restore_mutable(gen_j, jg, sn_j0)
    jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", entry_rng))
    jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", us_gt))
    jp_pre = []
    for k in range(835):
        o = us[U2_L6 + k]
        btn, sx, sy = o.button, o.stick_x, o.stick_y
        if k == 809: btn |= 0x8000
        if k == 822: btn &= ~0x4000
        if k == 823: btn |= 0x4000; sx = 0; sy = 70
        p = make_pad(btn, sx, sy); jp_pre.append(p); jg.step_game(p)
    # Close DIALOG_55 so ts==0 at EXACT j+899 (or test j+898 vs j+899!)
    # Find the exact frame to press A so ts drops to 0 at j+899:
    sn_835 = jc.dump_mutable(gen_j, jg)
    dlg_pads = None
    for a_frame in range(20, 75):
        jc.restore_mutable(gen_j, jg, sn_835)
        seq = []
        for t in range(80):
            # Press A once at t=10 to advance page/open cursor? Wait - let's check how DIALOG_55 closes!
            p = make_pad(0x8000 if (t >= a_frame and (t - a_frame) % 2 == 0) else 0, 0, 0)
            seq.append(p); jg.step_game(p)
            if sj.time_stop == 0:
                end_f = 835 + len(seq)
                if end_f == 899:
                    dlg_pads = seq
                    print(f"Found exact DIALOG_55 close at j+{end_f}: a_frame={a_frame}, rng=0x{sj.rng:04x}, gt={sj.gt}")
                break
        if dlg_pads is not None:
            break
    if dlg_pads is None:
        # fallback: check where ts==0 lands for a_frame=0..65
        for a_frame in [0, 30, 45, 50, 52, 54, 56, 58, 60]:
            jc.restore_mutable(gen_j, jg, sn_835)
            for t in range(90):
                p = make_pad(0x8000 if (t >= a_frame and (t - a_frame) % 2 == 0) else 0, 0, 0)
                jg.step_game(p)
                if sj.time_stop == 0:
                    print(f"  probe a_frame={a_frame}: ts=0 at j+{835+t+1} gt={sj.gt} rng=0x{sj.rng:04x}")
                    break
        return

    # Replay to u+966 (race start!)
    jc.restore_mutable(gen_j, jg, sn_835)
    for p in dlg_pads: jg.step_game(p)
    for k in range(899, 966):
        p = us[U2_L6 + k]; jg.step_game(p)
    print(f"JP @ j+966 (u+966): pos=({sj.pos[0]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} act={sj.action:08x} rng=0x{sj.rng:04x} (US=0x2991) gt={sj.gt} (US=5203)")

    # Optimize K0=966..K1=1028 to match US @ u+1028!
    sn_j966 = jc.dump_mutable(gen_j, jg)
    K0, K1 = 966, 1028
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
        if best_sc < 0.03: break
    print(f"Synced @ u+1028: sc={best_sc:.4f} dp={bdp:.4f} dv={bdv:.4f} dyaw={bdyaw} rng=0x{sj.rng:04x} (US=0x{tgt_rng1028:04x}) c={sj.coins}")

    # FULL V002 + V003 LOCKSTEP REPLAY!!
    print("\n=== FULL V002 + V003 LOCKSTEP REPLAY ===", flush=True)
    jc.restore_mutable(gen_j, jg, sn_j966)
    for i in range(N): jg.step_game(make_pad(btns[i], sxs[i], sys_[i]))
    jc.restore_mutable(gen_u, ug, sn_u1028)
    s2 = jc.LockstepSession(ug, U2_L6 + K1, jg, us, jp_gen=gen_j)
    base_f = 1028
    st_prev = sj.stars
    v2_end = None; v3_end = None
    for step in range(U3_END - (U2_L6 + K1) + 250):
        s2.step_once()
        tot_f = base_f + len(s2.jp_pads)
        du = s2.u_idx - U2_L6
        if du in (1044, 1060, 1180, 1340, 1360, 1500, 1700, 1890, 1995, 2100, 2280, 2450, 2562, 2860, 3160, 3340):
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
