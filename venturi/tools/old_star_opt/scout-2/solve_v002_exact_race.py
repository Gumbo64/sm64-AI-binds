#!/usr/bin/env python3
"""Use raw_us (EXACT 0xe5ef!) + exact DIALOG_55 close @ j+899 (EXACT rng=0x2991, gt=5203!) + button boost @ u+966..978 -> FULL V002+V003!"""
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
    us_rng = su.rng; us_gt = su.gt
    for k in range(1028): ug.step_game(us[U2_L6 + k])
    sn_u1028 = jc.dump_mutable(gen_u, ug)
    tgt_pos, tgt_vel, tgt_yaw, tgt_act, tgt_rng1028 = su.pos, su.vel, su.yaw, su.action, su.rng
    print(f"US @ u+1028: pos={tuple(round(x,3) for x in tgt_pos)} vel=({tgt_vel[0]:.3f},{tgt_vel[2]:.3f}) yaw={tgt_yaw} rng=0x{tgt_rng1028:04x} gt={su.gt}")

    # Advance JP with 100% RAW US pads up to u+835 (EXACT 0xe5ef!)
    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in c01[:4171]: jg.step_game(p)
    jc.write_bytes(jg, jc.JP["gRandomSeed16"], struct.pack("<H", us_rng))
    jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", us_gt))
    for k in range(835): jg.step_game(us[U2_L6 + k])
    sn_j835 = jc.dump_mutable(gen_j, jg)
    print(f"JP @ j+835: pos=({sj.pos[0]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} act={sj.action:08x} rng=0x{sj.rng:04x} gt={sj.gt}")

    # Close DIALOG_55 at EXACT j+899 (gt == 5137 == US gt @ u+899!)
    # Note: on US, ts became 0 at u+899 (gt=5137). Let's check exact frame!
    dlg_seq = None
    for p1 in [10, 15, 20, 25]:
        for p2 in range(p1 + 2, 75):
            jc.restore_mutable(gen_j, jg, sn_j835)
            seq = []
            for t in range(90):
                btn = 0x8000 if (t == p1 or t == p2 or (t > p2 and (t - p2) % 2 == 0)) else 0
                p = make_pad(btn, 0, 0); seq.append(p); jg.step_game(p)
                if sj.time_stop == 0:
                    if 835 + len(seq) == 899:
                        dlg_seq = seq
                        print(f"EXACT DIALOG_55 close @ j+899 (p1={p1}, p2={p2}): gt={sj.gt} rng=0x{sj.rng:04x}")
                    break
            if dlg_seq is not None: break
        if dlg_seq is not None: break

    # Advance j+899..j+966 with US pads!
    jc.restore_mutable(gen_j, jg, sn_j835)
    for p in dlg_seq: jg.step_game(p)
    for k in range(899, 966): jg.step_game(us[U2_L6 + k])
    sn_j966 = jc.dump_mutable(gen_j, jg)
    print(f"JP @ j+966: pos=({sj.pos[0]:.2f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} act={sj.action:08x} rng=0x{sj.rng:04x} (US=0x2991) gt={sj.gt} (US=5203)")

    # Sweep button/timing tweaks on u+966..978 to get dx(u+1028) >= 0 AND check rng at u+1028!
    # Options at race start (u+966..978):
    # - Keep US u+966..967 or press A/B/Z at various frames (e.g. A at 966->967 dive, or A at 967 + B at 968, or B only at 967, or rollout A at 977/978!)
    cands = []
    patterns = [
        ("us_orig", {}),
        ("no_B_967_B968", {967: 0x8000, 968: 0x4000}),
        ("no_B_967_B969", {967: 0x8000, 969: 0x4000}),
        ("B_only_967", {967: 0x4000}),
        ("A_967_roll977", {977: 0x8000}),
        ("A_967_roll978", {978: 0x8000}),
        ("B_966_idle", {966: 0x4000, 967: 0x8000}),
        ("Z_966_A967", {966: 0x2000, 967: 0xa000}),
        ("noA_966_AB967", {966: 0x0000, 967: 0xc000}),
        ("noA_966_A967_B968", {966: 0x0000, 967: 0x8000, 968: 0x4000}),
        ("Z_967_A968", {967: 0x2000, 968: 0xa000}),
        ("B_977", {977: 0x4000}),
        ("B_978", {978: 0x4000}),
        ("A_979", {979: 0x8000}),
        ("B_979", {979: 0x4000}),
    ]
    for name, bmap in patterns:
        for sy_967 in [53, 127]:
            jc.restore_mutable(gen_j, jg, sn_j966)
            for k in range(966, 1028):
                o = us[U2_L6 + k]
                btn = bmap.get(k, o.button)
                sx, sy = o.stick_x, (sy_967 if k in (967, 968) else o.stick_y)
                jg.step_game(make_pad(btn, sx, sy))
            dx = sj.pos[0] - tgt_pos[0]; dz = sj.pos[2] - tgt_pos[2]
            print(f"  {name:20s} sy={sy_967:3d} -> @u+1028: dx={dx:+7.2f} dz={dz:+7.2f} act={sj.action:08x} rng=0x{sj.rng:04x} (US=0x{tgt_rng1028:04x}) c={sj.coins}")
            if dx >= 0.0 and sj.action == tgt_act:
                cands.append((0 if sj.rng == tgt_rng1028 else 1, abs(dx) + abs(dz), name, bmap, sy_967))

    if not cands:
        print("No dx >= 0 pattern! Let's check A-jump + B-dive or rollout timing.")
        return

    cands.sort(key=lambda x: (x[0], x[1]))
    _, _, bname, bbmap, bsy = cands[0]
    print(f"\nSelected pattern: {bname} (sy={bsy})")

    # Coordinate descent on K0=966..K1=1028 -> dp < 0.01u!
    K0, K1 = 966, 1028; N = K1 - K0
    btns = [bbmap.get(K0 + i, us[U2_L6 + K0 + i].button) for i in range(N)]
    sxs  = [us[U2_L6 + K0 + i].stick_x for i in range(N)]
    sys_ = [(bsy if (K0 + i) in (967, 968) else us[U2_L6 + K0 + i].stick_y) for i in range(N)]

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
