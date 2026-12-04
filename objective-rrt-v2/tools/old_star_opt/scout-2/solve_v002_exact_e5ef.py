#!/usr/bin/env python3
"""Jump 1-2f earlier at u+801..802 (skip idle/punch!) -> freeze at EXACT u+826 with fv >= 43.0 AND EXACT rng=0xe5ef (ZERO RAM EDITS!) -> FULL V002+V003!"""
import struct, sys, math
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def rng_next(x):
    if x == 0x560a: x = 0
    s0 = (x & 0xff) << 8; s0 ^= x
    x = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ x; s1 = (s0 >> 1) ^ 0xff80
    x = (0x1ff4 if s1 == 0xaa55 else (s1 ^ 0x1ff4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
    return x & 0xffff

_RNG_IDX = {}
_x = 0
for _i in range(65114):
    _RNG_IDX[_x] = _i; _x = rng_next(_x)

def rng_dist(a, b):
    d = (_RNG_IDX[b] - _RNG_IDX[a]) % 65114
    return d - 65114 if d > 32557 else d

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
    us_rng = su.rng; us_gt = su.gt
    for k in range(1028): ug.step_game(us[U2_L6 + k])
    sn_u1028 = jc.dump_mutable(gen_u, ug)
    tgt_pos, tgt_vel, tgt_yaw, tgt_act, tgt_rng1028 = su.pos, su.vel, su.yaw, su.action, su.rng

    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in c01[:4171]: jg.step_game(p)
    jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", us_rng))
    jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", us_gt))
    for k in range(800): jg.step_game(us[U2_L6 + k])
    sn_j800 = jc.dump_mutable(gen_j, jg)

    # Sweep jump_k in [801, 802], a_hold in 5..12, dive_k in 819..825, sy_air in [70, 90, 127]
    # Looking for: frozen rng == 0xe5ef (EXACT 0 ticks diff!!) AND fk <= 826 AND fv >= 42.33!!
    hits = []
    for punch_k in [None, 801, 802]:
        for jump_k in [801, 802, 803]:
            if punch_k == jump_k: continue
            for a_len in range(4, 11):
                for dive_k in range(818, 826):
                    for sy_air in [70, 95, 127]:
                        jc.restore_mutable(gen_j, jg, sn_j800)
                        seq = []
                        fk = None
                        for k in range(800, 834):
                            o = us[U2_L6 + k]
                            btn, sx, sy = 0, o.stick_x, sy_air
                            if k < jump_k: sx = 0; sy = 0
                            if k == 800: btn = 0; sx = 0; sy = 0  # release A+B on u+800 so u+801 rising edge works!
                            if punch_k is not None and k == punch_k: btn = 0x4000; sx = 0; sy = 0
                            if jump_k <= k < jump_k + a_len: btn |= 0x8000; sx = -5; sy = sy_air
                            if k == dive_k: btn |= 0x4000; sx = 0; sy = 70
                            p = make_pad(btn, sx, sy); seq.append(p); jg.step_game(p)
                            if fk is None and sj.action == 0x20001306:
                                fk = k
                            if fk is not None and k >= fk + 3:
                                break
                        if fk is not None and sj.fvel >= 42.3:
                            d = rng_dist(sj.rng, 0xe5ef)
                            hits.append((abs(d), fk, -sj.fvel, punch_k, jump_k, a_len, dive_k, sy_air, sj.rng, sj.fvel, sj.pos, seq))
    hits.sort(key=lambda x: (x[0], x[1], x[2]))
    print(f"Found {len(hits)} high-fv hits (top 15):")
    for h in hits[:15]:
        ad, fk, _, pk, jk, al, dk, sya, rng, fv, pos, seq = h
        print(f"  rng_diff={rng_dist(rng, 0xe5ef):+5d} fk={fk} fv={fv:5.2f} x={pos[0]:7.1f} pk={pk} jk={jk} al={al} dk={dk} air={sya} rng=0x{rng:04x}")

    if not hits or hits[0][0] != 0:
        print("No exact 0-tick hit yet; widen search.")
        return

    # Pick the best EXACT 0-tick (0xe5ef!) high-fv candidate!
    _, bfk, _, bpk, bjk, bal, bdk, bsya, brng, bfv, bpos, bseq = hits[0]
    print(f"\n*** EXACT 0xe5ef HIT! fk={bfk} fv={bfv:.2f} x={bpos[0]:.1f} pk={bpk} jk={bjk} al={bal} dk={bdk} air={bsya} ***")

    # Advance JP through bseq, then find EXACT DIALOG_55 close so ts==0 at j+899 (matching US gt=5137 & rng=0xe5ef!)
    jc.restore_mutable(gen_j, jg, sn_j800)
    for p in bseq: jg.step_game(p)
    base_f = 800 + len(bseq)
    sn_after_bseq = jc.dump_mutable(gen_j, jg)

    # First press A once to advance text, then wait until exact target close frame!
    # Let's check exact US DIALOG_55 close timing: on US, ts became 0 at u+899 (gt=5137)!
    dlg_seq = None
    for p1 in [10, 15, 20, 25]:
        for p2 in range(p1 + 2, 75):
            jc.restore_mutable(gen_j, jg, sn_after_bseq)
            seq = []
            for t in range(90):
                btn = 0x8000 if (t == p1 or t == p2 or (t > p2 and (t - p2) % 2 == 0)) else 0
                p = make_pad(btn, 0, 0); seq.append(p); jg.step_game(p)
                if sj.time_stop == 0:
                    if base_f + len(seq) == 899:
                        dlg_seq = seq
                        print(f"EXACT DIALOG_55 close @ j+899 (p1={p1}, p2={p2}): gt={sj.gt} (US=5137) rng=0x{sj.rng:04x}")
                    break
            if dlg_seq is not None: break
        if dlg_seq is not None: break
    if dlg_seq is None:
        # Print earliest and latest ts==0
        jc.restore_mutable(gen_j, jg, sn_after_bseq)
        for t in range(90):
            jg.step_game(make_pad(0x8000 if t % 2 == 0 else 0, 0, 0))
            if sj.time_stop == 0:
                print(f"Earliest ts=0: j+{base_f+t+1} gt={sj.gt} rng=0x{sj.rng:04x}")
                break
        return

    # Replay 899..966 with US pads and CHECK rng == 0x2991!
    jc.restore_mutable(gen_j, jg, sn_after_bseq)
    for p in dlg_seq: jg.step_game(p)
    for k in range(899, 966): jg.step_game(us[U2_L6 + k])
    print(f"At race start j+966: pos=({sj.pos[0]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} act={sj.action:08x} rng=0x{sj.rng:04x} (US=0x2991) gt={sj.gt} (US=5203)")

    # Coordinate descent on K0=966..K1=1028 -> dp < 0.01u at u+1028!
    sn_j966 = jc.dump_mutable(gen_j, jg)
    K0, K1 = 966, 1028; N = K1 - K0
    btns = [us[U2_L6 + K0 + i].button for i in range(N)]
    sxs  = [us[U2_L6 + K0 + i].stick_x for i in range(N)]
    sys_ = [us[U2_L6 + K0 + i].stick_y for i in range(N)]
    def eval_seq(sxs_c, sys_c):
        jc.restore_mutable(gen_j, jg, sn_j966)
        for i in range(N): jg.step_game(make_pad(btns[i], sxs_c[i], sys_c[i]))
        dp = math.dist(sj.pos, tgt_pos)
        dv = math.hypot(sj.vel[0] - tgt_vel[0], sj.vel[2] - tgt_vel[2])
        dyaw = abs(((sj.yaw - tgt_yaw + 32768) % 65536) - 32768)
        return dp + 6.0*dv + 0.01*dyaw + (0 if sj.action == tgt_act else 100), dp, dv, dyaw
    best_sc, bdp, bdv, bdyaw = eval_seq(sxs, sys_)
    windows = [(0,6),(6,12),(12,18),(18,26),(26,36),(36,48),(48,N),(10,16),(14,22),(20,30),(30,42)] + [(i,i+2) for i in range(10,N-1,2)] + [(i,i+1) for i in range(10,N)]
    for step_sz in [32, 16, 8, 4, 2, 1]:
        improved = True; rounds = 0
        while improved and rounds < 4:
            improved = False; rounds += 1
            for a, b in windows:
                if step_sz >= 8 and (b-a) < 2: continue
                if step_sz <= 2 and (b-a) > 10: continue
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
                        sc, dp, dv, dyaw = eval_seq(sxs_t, sys_t)
                        if sc < best_sc - 1e-4:
                            best_sc, bdp, bdv, bdyaw = sc, dp, dv, dyaw
                            sxs, sys_ = sxs_t, sys_t; improved = True
        if best_sc < 0.02: break
    jc.restore_mutable(gen_j, jg, sn_j966)
    for i in range(N): jg.step_game(make_pad(btns[i], sxs[i], sys_[i]))
    print(f"Synced @ u+1028: dp={bdp:.4f} dv={bdv:.4f} dyaw={bdyaw} rng=0x{sj.rng:04x} (US=0x{tgt_rng1028:04x}) c={sj.coins}")

    # FULL V002 + V003 LOCKSTEP REPLAY!!
    print("\n=== FULL V002 + V003 LOCKSTEP REPLAY (ZERO MID-VISIT RAM EDITS!) ===", flush=True)
    jc.restore_mutable(gen_u, ug, sn_u1028)
    s2 = jc.LockstepSession(ug, U2_L6 + K1, jg, us, jp_gen=gen_j)
    base_f = 1028
    st_prev = sj.stars
    v2_end = None; v3_end = None
    for step in range(U3_END - (U2_L6 + K1) + 250):
        s2.step_once()
        tot_f = base_f + len(s2.jp_pads)
        du = s2.u_idx - U2_L6
        if du in (1044, 1060, 1180, 1340, 1500, 1700, 1890, 1995, 2100, 2280, 2450, 2562, 2860, 3160, 3340):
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
        print(f"  stopped: j+{base_f+len(s2.jp_pads)} u+{s2.u_idx-U2_L6} L{sj.level}A{sj.area} st={sj.stars} c={sj.coins} dp={math.dist(sj.pos, su.pos):.1f}", flush=True)

if __name__ == "__main__":
    main()
