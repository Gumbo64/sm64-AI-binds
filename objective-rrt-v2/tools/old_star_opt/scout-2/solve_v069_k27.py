#!/usr/bin/env python3
"""Solve #226 Target 3: V069 TTM:S2 via exact ES convergence to US k=27 ((2100.8, 2078.5, 712.9), act=0x840452, fv=20.3)
-> exact US k=27..41 OOB wall-seam clip ((1890.3,2224.1,673.9) -> (1823.1,2199.9,585.4))
-> exact US k=41..296 death-plane upwarp + midair TTM:S2 grab + 0x1928 death-exit to L6A2!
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
        u_st[k] = (su.pos, su.vel, su.yaw, su.lakitu_yaw, su.action, su.time_stop, su.fvel)
        if u_post80 + k < len(us_pads):
            ug.step_game(us_pads[u_post80 + k])
    t28_pos, t28_vel, t28_yaw, t28_lak, t28_act, _, t28_fv = u_st[28]
    print(f"Target US @k=28: pos={tuple(round(v,2) for v in t28_pos)} vel={tuple(round(v,2) for v in t28_vel)} fv={t28_fv:.2f} yaw={t28_yaw} lak={t28_lak} act={hex(t28_act)}")

    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in v68: jg.step_game(p)
    sj.refresh_base(); snap_j_v68 = jc.dump_mutable(jp_gen, jg)
    for p in seed_pads[len(v68):]: jg.step_game(p)
    sj.refresh_base(); snap_j0 = jc.dump_mutable(jp_gen, jg)

    # 1) Build our clean 21f landing onto (2150.9, 2096.2, 669.9), then add 6..8f to reach exact US @k=27!
    best_d = 9999.0; base21 = None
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
                                if d < best_d: best_d = d; base21 = list(pk)
                                break
    assert base21 is not None

    # Try extra = 6, 7, 8, 9 frames after base21 targeting exact midair US @k=28 (act=0x3000880, pos=(2082.2,2125.6,711.2), vel=(-18.6,43.1,-1.7))!
    rng = random.Random(777)
    best_clip = None
    for extra in (7, 8, 6, 9, 10):
        jc.restore_mutable(jp_gen, jg, snap_j0); sj.refresh_base()
        for p in base21: jg.step_game(p)
        seq = list(base21)
        for i in range(extra):
            # Press Z (0x2000) on frames before the jump (matching US k=22..26!) so A triggers ACT_JUMP (0x3000880)!
            if i == extra - 1:
                p = GamePad(0x8010, 21, 74)
            else:
                uk = min(26, 21 + i)
                up = us_pads[u_post80 + uk]
                btn_i = 0x2000 if i >= extra - 5 else 0
                p = GamePad(btn_i, up.stick_x, up.stick_y)
            jg.step_game(p); seq.append(p)
        N = len(seq)
        edit_from = 0

        def eval28(s):
            jc.restore_mutable(jp_gen, jg, snap_j0); sj.refresh_base()
            for p in s: jg.step_game(p)
            dp = math.dist(sj.pos, t28_pos)
            dv = math.dist(sj.vel, t28_vel)
            dyaw = abs(jc.angle_diff_u16(sj.yaw, t28_yaw)) / 500.0
            apen = 0.0 if sj.action == t28_act else 80.0
            return dp + 6.0 * dv + 1.5 * dyaw + apen, dp, dv, sj.pos, sj.fvel, sj.action, sj.yaw

        bl, bdp, bdv, bp, bfv, ba, by = eval28(seq)
        for it in range(300):
            sig = 45 if it < 100 else (18 if it < 220 else 5)
            for _ in range(16):
                cand = list(seq)
                a = rng.randint(edit_from, N - 1)
                b = min(N, a + rng.randint(1, min(4, N - a)))
                dsx = int(rng.gauss(0, sig)); dsy = int(rng.gauss(0, sig))
                for idx in range(a, b):
                    p = cand[idx]
                    nb = p.button
                    if idx >= N - 2 and rng.random() < 0.2:
                        nb = rng.choice([0, 0x8000, 0x8010])
                    cand[idx] = GamePad(nb, max(-128, min(127, p.stick_x + dsx)), max(-128, min(127, p.stick_y + dsy)))
                l, dp, dv, pc, fvc, ac, yc = eval28(cand)
                if l < bl:
                    bl, bdp, bdv, bp, bfv, ba, by = l, dp, dv, pc, fvc, ac, yc
                    seq = cand
            if bdp < 0.5 and bdv < 0.3 and ba == t28_act:
                break
        print(f"extra={extra} (len={N}f): dp={bdp:.2f} dv={bdv:.2f} fv={bfv:.2f}/{t28_fv:.2f} yaw={by}/{t28_yaw} lak={sj.lakitu_yaw}/{t28_lak} act={hex(ba)}/{hex(t28_act)} pos={tuple(round(v,2) for v in bp)}", flush=True)

        # Now test OOB clip k=28..44 from this aligned midair k=28 state!
        jc.restore_mutable(jp_gen, jg, snap_j0); sj.refresh_base()
        for p in seq: jg.step_game(p)
        snap_j28 = jc.dump_mutable(jp_gen, jg)

        for sign in (0, +1, -1):
            jc.restore_mutable(jp_gen, jg, snap_j28); sj.refresh_base()
            tail_clip = []
            clipped = False
            for k in range(28, 45):
                up = us_pads[u_post80 + k]
                p = jc.turned_pad(up, jc.angle_diff_u16(sj.lakitu_yaw, u_st[k][3]) * sign) if sign != 0 else up
                jg.step_game(p); tail_clip.append(p)
                if k >= 40 and sj.pos[0] < 1840 and sj.pos[1] < 2210 and sj.vel[1] < -20:
                    clipped = True
            print(f"  sign={sign:+d} @k=44: clipped={clipped} pos={tuple(round(v,1) for v in sj.pos)} vel={tuple(round(v,1) for v in sj.vel)} vs US (1808.3, 2103.2, 602.7)", flush=True)
            if clipped:
                ex = None
                u_k = 45
                for _ in range(280):
                    if sj.stars >= 71 and sj.level == 6 and sj.area == 2:
                        ex = len(seed_pads) - len(v68) + len(seq) + len(tail_clip); break
                    uk = min(295, u_k)
                    if sj.time_stop != 0 and u_st[uk][5] == 0:
                        p = GamePad(0, 0, 0); jg.step_game(p); tail_clip.append(p); continue
                    if u_st[uk][5] != 0 and sj.time_stop == 0 and u_k < 295:
                        u_k += 1; continue
                    up = us_pads[u_post80 + uk]
                    p = jc.turned_pad(up, jc.angle_diff_u16(sj.lakitu_yaw, u_st[uk][3]) * sign) if sign != 0 else up
                    jg.step_game(p); tail_clip.append(p); u_k += 1
                print(f"    -> FULL RUN AFTER CLIP: exit={ex} st={sj.stars} L{sj.level}A{sj.area} act={hex(sj.action)} pos={tuple(round(v,1) for v in sj.pos)}", flush=True)
                if ex is not None:
                    best_clip = (ex, seq + tail_clip, hex(sj.action), hex(sj.rng))
                    break
        if best_clip is not None:
            break

        # If verbatim k=28..44 didn't clip yet, run tiny ES on k=28..41 targeting EXACT US @k=41 (1823.1, 2199.9, 585.4)!
        if bdp < 35.0:
            jc.restore_mutable(jp_gen, jg, snap_j28); sj.refresh_base()
            init_c = [us_pads[u_post80 + k] for k in range(28, 42)]
            seq_c = list(init_c)
            def eval41(sc):
                jc.restore_mutable(jp_gen, jg, snap_j28); sj.refresh_base()
                for p in sc: jg.step_game(p)
                dp = math.dist(sj.pos, u_st[41][0])
                dv = math.dist(sj.vel, u_st[41][1])
                return dp + 4.0 * dv, dp, sj.pos, sj.vel
            blc, bdpc, bpc, bvc = eval41(seq_c)
            for it in range(180):
                sig = 40 if it < 70 else 10
                for _ in range(16):
                    cand = list(seq_c)
                    a = rng.randint(0, len(cand)-1); b = min(len(cand), a + rng.randint(1, 4))
                    dsx = int(rng.gauss(0, sig)); dsy = int(rng.gauss(0, sig))
                    for idx in range(a, b):
                        p = cand[idx]
                        cand[idx] = GamePad(p.button, max(-128, min(127, p.stick_x + dsx)), max(-128, min(127, p.stick_y + dsy)))
                    lc, dpc, pc, vc = eval41(cand)
                    if lc < blc: blc, bdpc, bpc, bvc = lc, dpc, pc, vc; seq_c = cand
                if bdpc < 10.0: break
            print(f"  ES_CLIP @k=41: dp={bdpc:.1f} pos={tuple(round(v,1) for v in bpc)} vel={tuple(round(v,1) for v in bvc)}", flush=True)
            if bdpc < 40.0 and bpc[0] < 1845:
                jc.restore_mutable(jp_gen, jg, snap_j28); sj.refresh_base()
                for p in seq_c: jg.step_game(p)
                snap_j42 = jc.dump_mutable(jp_gen, jg)
                for sign in (0, +1, -1):
                    for u_off in (0, -1, 1, -2, 2):
                        jc.restore_mutable(jp_gen, jg, snap_j42); sj.refresh_base()
                        tail_v = []
                        ex = None
                        u_k = 42 + u_off
                        for _ in range(280):
                            if sj.stars >= 71 and sj.level == 6 and sj.area == 2:
                                ex = len(seed_pads) - len(v68) + len(seq) + len(seq_c) + len(tail_v); break
                            uk = min(295, u_k)
                            if sj.time_stop != 0 and u_st[uk][5] == 0:
                                p = GamePad(0, 0, 0); jg.step_game(p); tail_v.append(p); continue
                            if u_st[uk][5] != 0 and sj.time_stop == 0 and u_k < 295:
                                u_k += 1; continue
                            up = us_pads[u_post80 + uk]
                            p = jc.turned_pad(up, jc.angle_diff_u16(sj.lakitu_yaw, u_st[uk][3]) * sign) if sign != 0 else up
                            jg.step_game(p); tail_v.append(p); u_k += 1
                        if ex is not None:
                            print(f"*** JACKPOT V069 OOB-CLIP DEATH-EXIT!! sign={sign} u_off={u_off:+d} dur={ex}f (COURSE {ex-j_enter}f vs 889f = {(ex-j_enter)-889:+d}f!!) act={hex(sj.action)} rng={hex(sj.rng)}", flush=True)
                            best_clip = (ex, seq + seq_c + tail_v, hex(sj.action), hex(sj.rng))
                            break
                    if best_clip is not None: break
            if best_clip is not None:
                break

    assert best_clip is not None, "Did not hit V069 OOB clip death-exit yet!"
    ex, tail_all, exit_act, exit_rng = best_clip
    full_pads = list(seed_pads) + tail_all
    out_m64 = os.path.join(OUT_DIR, "v069_ttm_s2_exact.m64")
    jc.save_m64(out_m64, hdr, full_pads)

    # Frame-0 JP WASM verification!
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
