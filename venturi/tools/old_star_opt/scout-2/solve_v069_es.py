#!/usr/bin/env python3
"""Solve #226 Target 3: V069 TTM:S2 via clean segmented ES bridge:
  Seg 1 (k=0..20): post-DIALOG_080 (j_rel=587, -6f!) -> US @k=20 (2143.1, 2104.7, 664.6, yaw=-19814, act=0x4000440)
  Seg 2 (k=20..50): US @k=20 -> US @k=50 (1819.2, 1737.6, 607.3, vy=-68.2) over the wall into void freefall!
  Seg 3 (k=50..116): US @k=50 -> US @ts_on (2587.4, -3352.9, 819.2, vy=-75.0)
  Seg 4 (ts_off..exit): death-plane upwarp -> midair TTM:S2 grab (2534.8, -1156.8, 1183.7) -> 0x1928 death-exit to L6A2!
"""
import ctypes
import math
import os
import random
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
os.makedirs(OUT_DIR, exist_ok=True)
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def es_match(jp_gen, jg, sj, snap0, init_seq, target_pos, target_vel=None, target_yaw=None, target_act=None,
             edit_from=0, iters=150, lam=16, allow_btn=False, seed=42, y_min_pen=None, y_max_pen=None, x_max_pen=None):
    rng = random.Random(seed)
    seq = list(init_seq)
    N = len(seq)

    def eval_s(s):
        jc.restore_mutable(jp_gen, jg, snap0); sj.refresh_base()
        for p in s: jg.step_game(p)
        dp = math.dist(sj.pos, target_pos)
        dv = math.dist(sj.vel, target_vel) if target_vel is not None else 0.0
        dyaw = abs(jc.angle_diff_u16(sj.yaw, target_yaw)) / 1000.0 if target_yaw is not None else 0.0
        apen = 0.0 if (target_act is None or sj.action == target_act) else 40.0
        ypen = 0.0
        if y_min_pen is not None and sj.pos[1] < y_min_pen: ypen += 500.0
        if y_max_pen is not None and sj.pos[1] > y_max_pen: ypen += 500.0
        if x_max_pen is not None and sj.pos[0] > x_max_pen: ypen += 2000.0 + 5.0 * (sj.pos[0] - x_max_pen)
        return dp + 4.0 * dv + 2.0 * dyaw + apen + ypen, dp, dv, sj.pos, sj.vel, sj.action

    best_loss, best_dp, best_dv, bp, bv, ba = eval_s(seq)
    for it in range(iters):
        sigma = 55 if it < iters * 0.35 else (20 if it < iters * 0.7 else 6)
        for _ in range(lam):
            cand = list(seq)
            a = rng.randint(edit_from, N - 1)
            b = min(N, a + rng.randint(1, min(6, N - a)))
            dsx = int(rng.gauss(0, sigma))
            dsy = int(rng.gauss(0, sigma))
            do_b = allow_btn and rng.random() < 0.25
            bval = rng.choice([0, 0x8000, 0x2000, 0xa000])
            for idx in range(a, b):
                p = cand[idx]
                cand[idx] = GamePad(bval if do_b else p.button,
                                    max(-128, min(127, p.stick_x + dsx)),
                                    max(-128, min(127, p.stick_y + dsy)))
            loss, dp, dv, pc, vc, ac = eval_s(cand)
            if loss < best_loss:
                best_loss, best_dp, best_dv, bp, bv, ba = loss, dp, dv, pc, vc, ac
                seq = cand
        if best_dp < 0.8 and best_dv < 0.3 and (target_act is None or ba == target_act):
            break
    return seq, best_dp, best_dv, bp, bv, ba


def main():
    t0 = time.time()
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr, v68 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v068.m64"))
    _, v69_ch = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, seed_pads = jc.load_m64(os.path.join(ROOT, "tools/old_star_opt/scout-2/seed_v069_post80_exact.m64"))

    u_start, u_enter, u_post80, u_exit = 86142, 86433, 87026, 87322
    us_dur, us_hub, us_course = u_exit - u_start, u_enter - u_start, u_exit - u_enter
    old_dur = len(v69_ch) - len(v68)
    j_enter = 337

    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:u_post80]: ug.step_game(p)
    su.refresh_base()
    u_st = {}
    for k in range(297):
        u_st[k] = (su.pos, su.vel, su.yaw, su.lakitu_yaw, su.action, su.time_stop)
        if k in (20, 42, 50, 117, 234, 235):
            u_st[f"snap_{k}"] = jc.dump_mutable(us_gen, ug)
        if u_post80 + k < len(us_pads):
            ug.step_game(us_pads[u_post80 + k])

    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in v68: jg.step_game(p)
    sj.refresh_base(); snap_j_v68 = jc.dump_mutable(jp_gen, jg)
    for p in seed_pads[len(v68):]: jg.step_game(p)
    sj.refresh_base(); snap_j0 = jc.dump_mutable(jp_gen, jg)

    # === SEG 1: post-DIALOG_080 (j_rel=587) -> US @k=20 (2143.1, 2104.7, 664.6) ===
    # Find quick 20-21f seed landing near US @k=20
    best_d = 9999.0; init1 = None
    for w0 in (0, 1):
        for j1_sy in (-128, -100, -80, -60):
            for j1_sx in (80, 100, 115, 127):
                for j1_len in (7, 8, 9):
                    for dj_len in (3, 4, 5):
                        jc.restore_mutable(jp_gen, jg, snap_j0); sj.refresh_base()
                        pk = []
                        for step in range(w0 + 1):
                            p = GamePad(0x10 if step == 0 else 0, j1_sx, j1_sy); jg.step_game(p); pk.append(p)
                        for step in range(j1_len):
                            p = GamePad(0x8000, j1_sx, j1_sy); jg.step_game(p); pk.append(p)
                        l1 = False
                        for _ in range(7):
                            if sj.action in (0x4000470, 0x4000471, 0x4000440): l1 = True; break
                            p = GamePad(0, j1_sx, j1_sy); jg.step_game(p); pk.append(p)
                        if not l1 or sj.pos[1] < 1750: continue
                        for step in range(dj_len):
                            p = GamePad(0x8000, 110, -30); jg.step_game(p); pk.append(p)
                        for _ in range(14):
                            p = GamePad(0, 90, -20); jg.step_game(p); pk.append(p)
                            if sj.pos[1] > 2050 and sj.action in (0x4000440, 0x4000470):
                                d = math.dist(sj.pos, u_st[20][0])
                                if d < best_d: best_d = d; init1 = list(pk)
                                break
    seq1, dp1, dv1, p1, v1, a1 = es_match(
        jp_gen, jg, sj, snap_j0, init1, u_st[20][0], u_st[20][1], u_st[20][2], None,
        edit_from=0, iters=120, lam=16, allow_btn=False, seed=1
    )
    # If ES moved further from x=2143 than init1, keep init1!
    jc.restore_mutable(jp_gen, jg, snap_j0); sj.refresh_base()
    for p in init1: jg.step_game(p)
    if math.dist(sj.pos, u_st[20][0]) < dp1:
        seq1 = init1; dp1 = math.dist(sj.pos, u_st[20][0]); dv1 = math.dist(sj.vel, u_st[20][1]); p1 = sj.pos; v1 = sj.vel; a1 = sj.action
    print(f"SEG 1 (len={len(seq1)}f -> US k=20): dp={dp1:.2f} dv={dv1:.2f} act={hex(a1)}/{hex(u_st[20][4])} pos={tuple(round(v,1) for v in p1)} lak={sj.lakitu_yaw}/{u_st[20][3]}", flush=True)

    jc.restore_mutable(jp_gen, jg, snap_j0); sj.refresh_base()
    for p in seq1: jg.step_game(p)
    snap_j1 = jc.dump_mutable(jp_gen, jg)

    # === SEG 2: US k=20 -> US k=50 (over the -X wall into void freefall: (1819.2, 1737.6, 607.3), vy=-68.2) ===
    # Seed Seg 2 with a direct run+jump in -X direction (sx=+127, sy=-20 -> moves -X!) over the wall!
    best_init2 = None; best_init2_loss = 999999.0
    for j_start in (2, 4, 6, 8, 10):
        for sx, sy in [(127, -20), (127, 0), (120, -40), (127, 20), (110, -60)]:
            jc.restore_mutable(jp_gen, jg, snap_j1); sj.refresh_base()
            cand2 = []
            for i in range(30):
                btn = 0x8000 if j_start <= i < j_start + 8 else 0
                p = GamePad(btn, sx, sy)
                jg.step_game(p); cand2.append(p)
            xpen = 2000.0 + 5.0 * (sj.pos[0] - 1860.0) if sj.pos[0] > 1860.0 else 0.0
            ypen = 500.0 if sj.pos[1] > 2050.0 else 0.0
            loss = math.dist(sj.pos, u_st[50][0]) + 4.0 * math.dist(sj.vel, u_st[50][1]) + xpen + ypen
            if loss < best_init2_loss:
                best_init2_loss = loss; best_init2 = cand2
                best_init2_info = (j_start, sx, sy, tuple(round(v,1) for v in sj.pos), tuple(round(v,1) for v in sj.vel), hex(sj.action))
    print(f"  Seg2 best init: cfg={best_init2_info[:3]} pos={best_init2_info[3]} vel={best_init2_info[4]} act={best_init2_info[5]} loss={best_init2_loss:.1f}", flush=True)

    seq2, dp2, dv2, p2, v2, a2 = es_match(
        jp_gen, jg, sj, snap_j1, best_init2, u_st[50][0], u_st[50][1], None, None,
        edit_from=0, iters=180, lam=16, allow_btn=True, seed=2, y_max_pen=2050.0, x_max_pen=1860.0
    )
    print(f"SEG 2 (len={len(seq2)}f -> US k=50): dp={dp2:.2f} dv={dv2:.2f} act={hex(a2)} pos={tuple(round(v,1) for v in p2)} vel={tuple(round(v,1) for v in v2)}", flush=True)

    jc.restore_mutable(jp_gen, jg, snap_j1); sj.refresh_base()
    for p in seq2: jg.step_game(p)
    snap_j2 = jc.dump_mutable(jp_gen, jg)

    # === SEG 3: k=50 -> ts_on (around 66f later!) matching US @k=117 (2590.4, -3277.9, 808.5) ===
    # First measure exact number of frames from snap_j2 until sj.time_stop != 0!
    jc.restore_mutable(jp_gen, jg, snap_j2); sj.refresh_base()
    n_to_ts = 0
    for k in range(100):
        if sj.time_stop != 0: break
        jg.step_game(GamePad(0, 0, 0)); n_to_ts += 1
    print(f"Frames from Seg2 end to JP ts_on: {n_to_ts}f (US k=50..118 = 68f)", flush=True)

    jc.restore_mutable(jp_gen, jg, snap_j2); sj.refresh_base()
    init3 = []
    for i in range(n_to_ts):
        uk = min(117, 50 + i)
        up = us_pads[u_post80 + uk]
        p = jc.turned_pad(up, jc.angle_diff_u16(sj.lakitu_yaw, u_st[uk][3]))
        jg.step_game(p); init3.append(p)
    print(f"  Seg3 init @ts_on: pos={tuple(round(v,1) for v in sj.pos)} vel={tuple(round(v,1) for v in sj.vel)} vs US {tuple(round(v,1) for v in u_st[117][0])}", flush=True)

    seq3, dp3, dv3, p3, v3, a3 = es_match(
        jp_gen, jg, sj, snap_j2, init3, u_st[117][0], u_st[117][1], None, None,
        edit_from=0, iters=180, lam=16, allow_btn=False, seed=3
    )
    print(f"SEG 3 (len={len(seq3)}f -> ts_on): dp={dp3:.2f} dv={dv3:.2f} pos={tuple(round(v,1) for v in p3)} vel={tuple(round(v,1) for v in v3)}", flush=True)

    # === SEG 4: Wait through ts!=0, then ES-match/ride updraft to TTM:S2 (2534.8, -1156.8, 1183.7) & 0x1928 death-exit! ===
    jc.restore_mutable(jp_gen, jg, snap_j2); sj.refresh_base()
    for p in seq3: jg.step_game(p)
    pads_ts = []
    for _ in range(150):
        if sj.time_stop == 0 and len(pads_ts) > 5: break
        p = GamePad(0, 0, 0); jg.step_game(p); pads_ts.append(p)
    snap_j_tsoff = jc.dump_mutable(jp_gen, jg)
    print(f"After JP ts_off (+{len(pads_ts)}f): pos={tuple(round(v,1) for v in sj.pos)} vel={tuple(round(v,1) for v in sj.vel)} act={hex(sj.action)}", flush=True)

    # Try riding updraft with lakitu-compensated US pads[u_post80+234..u_exit] + small ES if needed!
    tail_win = None
    for sign in (+1, -1, 0):
        for uk0 in (234, 235, 233):
            jc.restore_mutable(jp_gen, jg, snap_j_tsoff); sj.refresh_base()
            tail = []
            for i in range(90):
                if sj.stars >= 71 and sj.level == 6 and sj.area == 2:
                    tail_win = tail; break
                uk = min(295, uk0 + i)
                up = us_pads[u_post80 + uk]
                p = jc.turned_pad(up, jc.angle_diff_u16(sj.lakitu_yaw, u_st[uk][3]) * sign) if sign != 0 else up
                jg.step_game(p); tail.append(p)
            if tail_win is not None:
                print(f"*** DIRECT SEG 4 DEATH-EXIT!! sign={sign:+d} uk0={uk0} tail={len(tail_win)}f act={hex(sj.action)} rng={hex(sj.rng)}", flush=True)
                break
        if tail_win is not None: break

    if tail_win is None:
        # ES on the 58-frame Seg 4 updraft to hit S2 star (2534.8, -1156.8, 1183.7) and exit L6A2 71*!
        print("Running Seg 4 ES on final 60f updraft...", flush=True)
        init4 = [us_pads[min(u_exit - 1, u_post80 + 234 + i)] for i in range(62)]
        rng4 = random.Random(99)
        best4_l = 999999.0; seq4 = list(init4)
        for it in range(120):
            sigma = 50 if it < 50 else 15
            for _ in range(16):
                cand = list(seq4)
                a = rng4.randint(0, len(cand) - 1); b = min(len(cand), a + rng4.randint(1, 8))
                dsx = int(rng4.gauss(0, sigma)); dsy = int(rng4.gauss(0, sigma))
                for idx in range(a, b):
                    p = cand[idx]
                    cand[idx] = GamePad(p.button, max(-128, min(127, p.stick_x + dsx)), max(-128, min(127, p.stick_y + dsy)))
                jc.restore_mutable(jp_gen, jg, snap_j_tsoff); sj.refresh_base()
                min_d = 99999.0; got71 = None
                for idx, p in enumerate(cand):
                    jg.step_game(p)
                    d = math.dist(sj.pos, (2534.8, -1156.8, 1183.7))
                    if d < min_d: min_d = d
                    if sj.stars >= 71 and sj.level == 6 and sj.area == 2:
                        got71 = idx + 1; break
                if got71 is not None:
                    tail_win = cand[:got71]
                    print(f"*** SEG 4 ES DEATH-EXIT!! it={it} tail={got71}f act={hex(sj.action)} rng={hex(sj.rng)}", flush=True)
                    break
                if min_d < best4_l:
                    best4_l = min_d; seq4 = cand
            if tail_win is not None: break
            if it % 20 == 0: print(f"  Seg4 ES it={it}: min_d_to_S2={best4_l:.1f}", flush=True)

    assert tail_win is not None, "Seg 4 did not grab S2!"
    full_pads = list(seed_pads) + seq1 + seq2 + seq3 + pads_ts + tail_win
    out_m64 = os.path.join(OUT_DIR, "v069_ttm_s2_exact.m64")
    jc.save_m64(out_m64, hdr, full_pads)

    # Continuous Frame-0 JP WASM verification!
    vhdr, vpads = jc.load_m64(out_m64)
    crc = int.from_bytes(vhdr[0xE4:0xE8], "little")
    cc = int.from_bytes(vhdr[0xE8:0xEA], "little")
    assert vpads[:len(v68)] == list(v68)
    g2 = jp_gen.create_game(); s2_v = jc.FastState(g2, jc.JP)
    for pad in vpads: g2.step_game(pad)
    s2_v.refresh_base()
    ttm_mask = jc.read_u16(s2_v.base, jc.JP["gSaveBuffer"] + 0x0C + 11) & 0xFF
    ttm_stars = [f"S{i+1}" if i < 6 else "100c" for i in range(7) if (ttm_mask >> i) & 1]
    assert crc == 0x4EAA3D0E and cc == 0x004A
    assert s2_v.stars == 71 and s2_v.level == 6 and s2_v.area == 2 and "S2" in ttm_stars

    # 10/10 (rng, gt) perturbation check!
    rng_addr = jc.JP["gRandomSeed16"]; gt_addr = jc.JP["gGlobalTimer"]
    pert_ok = 0
    visit_pads = vpads[len(v68):]
    for t in range(10):
        jc.restore_mutable(jp_gen, jg, snap_j_v68); sj.refresh_base()
        ctypes.c_uint16.from_address(sj.base + rng_addr).value = (0x1234 + t * 5771) & 0xFFFF
        ctypes.c_uint32.from_address(sj.base + gt_addr).value += (t * 7 + 3)
        for pad in visit_pads: jg.step_game(pad)
        if sj.stars == 71 and sj.level == 6 and sj.area == 2 and sj.action == s2_v.action:
            pert_ok += 1

    new_dur = len(vpads) - len(v68)
    c_dur = new_dur - j_enter
    print(f"\n[VERIFIED V069 EXACT DEATH-EXIT!!] {out_m64} in {time.time()-t0:.1f}s")
    print(f"  frames={len(vpads)} crc={hex(crc)} cc={hex(cc)} prefix=chain/v068.m64 ({len(v68)}/{len(v68)})")
    print(f"  US={us_dur}f (hub={us_hub}f, course={us_course}f) | chain={old_dur}f (+{old_dur-us_dur}f)")
    print(f"  NEW={new_dur}f (RAW {new_dur-us_dur:+d}f | COURSE {c_dur}f = {c_dur-us_course:+d}f!! | EXCL 46f 70* DIALOG_146 = {(new_dur-us_dur)-46:+d}f!!) | SAVED={old_dur-new_dur}f vs chain!!")
    print(f"  end: L{s2_v.level}A{s2_v.area} st={s2_v.stars} ttm_mask={hex(ttm_mask)} ttm_stars={ttm_stars} pos={tuple(round(v,1) for v in s2_v.pos)} act={hex(s2_v.action)} exit_rng={hex(s2_v.rng)}")
    print(f"  (rng, gt) robustness: {pert_ok}/10 PASS!")


if __name__ == "__main__":
    main()
