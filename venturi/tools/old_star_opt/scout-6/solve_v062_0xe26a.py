#!/usr/bin/env python3
"""Solve V062 JRB:100c+S4 (<= +27f!) + V063 JRB:S2 (+0f!) from chain/v061.m64!
Exploits near-miss 99c seeds (like 0xe26a where the missed Clam coin is ONLY 110.9u from Mario at u=78410 —
just ~6u outside grab radius!) with a ZERO-FRAME (extra_f = 0) micro-curve at u=78395..78415 to grab
coin #57 + exact coordinate-descent relock to US water-plunge state at u=78534 (0f shift to rel_f, so
Unagi/Clam/rings at u=78724 stay 100.000% synced!) -> LockstepSession V062 + verbatim V063 (+0f)!
"""
import ctypes
import math
import random
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_RUNS = ROOT / "runs/old_star_opt/scout-6"
OUT_RUNS.mkdir(parents=True, exist_ok=True)


def clamp_s(v):
    return max(-127, min(127, int(v)))


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr61, v61 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v061.m64"))

    # Record US V062/V063 boundaries & exact reference state at u=78534 (water plunge) and u=78470
    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(77400): gu.step_game(up[f])
    u62_0 = u62_1 = u63_1 = None
    u_ref = {}
    for f in range(77400, 81300):
        gu.step_game(up[f])
        if f in (78470, 78534):
            cam_p = jc.read_u32(su.base, su.A["gCamera"]) & 0x7FFFFFFF
            cy = jc.read_i16(su.base, cam_p + 0x02)
            pitch = jc.read_i16(su.base, su.A["gMarioStates"] + 0x2C)
            u_ref[f] = (su.pos, su.vel, su.fvel, su.yaw, su.action, cy, pitch)
        if u62_0 is None and su.level == 6 and su.area == 1 and su.action == 0x1926: u62_0 = f
        if u62_0 is not None and u62_1 is None and f > u62_0 + 1500 and su.level == 6 and su.area == 1 and su.action == 0x1926: u62_1 = f
        if u62_1 is not None and u63_1 is None and f > u62_1 + 500 and su.level == 6 and su.area == 1 and su.action == 0x1926: u63_1 = f; break
    print(f"US V062: {u62_0}..{u62_1} ({u62_1-u62_0}f), V063: {u62_1}..{u63_1} ({u63_1-u62_1}f)", flush=True)

    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in v61: gj.step_game(p)
    gu0 = ug.create_game()
    for f in range(u62_0): gu0.step_game(up[f])
    ls0 = jc.LockstepSession(gu0, u62_0, gj, up, jp_pads_out=[], jp_gen=jg)
    while ls0.u_idx < 77629: ls0.step_once()
    pre_wake = list(ls0.jp_pads)
    snap_wake = jc.dump_mutable(jg, gj)
    ls_b = jc.LockstepSession(gu0, 77629, gj, up, jp_pads_out=[], jp_gen=jg)
    while sj.level == 6: ls_b.step_once()
    base_pre_len = len(pre_wake) + len(ls_b.jp_pads)

    def steer_into_painting(max_f=34):
        pads = []; jumped = False
        for k in range(max_f):
            if sj.action == 0x1300: return pads, True
            dx = 4340.0 - sj.pos[0]; dz = -230.0 - sj.pos[2]
            cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
            cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
            rel = math.atan2(dx, dz) - cy
            sx = int(round(127.0 * math.sin(rel))); sy = int(round(-127.0 * math.cos(rel)))
            btn = 0
            if sj.pos[0] > 4100.0 and sj.pos[1] < 312.0 and not jumped:
                if sj.fvel > 12.0 and k >= 1: btn = 0x2000; jumped = True
                else: btn = 0x8000
            elif jumped and sj.action == 0x4808459: btn = 0x8000
            elif sj.pos[0] > 4170.0 and sj.pos[1] < 312.0: btn = 0x8000
            p = GamePad(btn, clamp_s(sx), clamp_s(sy))
            gj.step_game(p); pads.append(p)
        return pads, (sj.action == 0x1300)

    def enter_jrb_act2(delay_f):
        pads_a = [GamePad(0, 0, 0)] * 15 + [GamePad(0, 127, 0)] + [GamePad(0, 0, 0)] * (10 + delay_f)
        for p in pads_a: gj.step_game(p)
        for k in range(30):
            p = GamePad(0x8000 if k == 0 else 0, 0, 0)
            gj.step_game(p); pads_a.append(p)
            if sj.level == 12 and sj.area == 1: return pads_a, True
        return pads_a, False

    # Re-generate exact prefix pool from seed 6299 + find ALL near-miss (< 260u) 99c seeds sorted by df!
    rr = random.Random(6299)
    prefs = [[GamePad(0, 0, 0)] * w for w in range(25)]
    dirs = [(-50, 118), (50, -118), (118, 50), (-118, -50), (0, 127), (0, -127), (127, 0), (-127, 0)]
    for _ in range(1800):
        seq = [GamePad(0, 0, 0)] * rr.randint(0, 8)
        for _s in range(rr.choice([1, 2])):
            sx, sy = rr.choice(dirs)
            seq.extend([GamePad(rr.choice([0, 0x2000, 0x4000]), sx, sy)] * rr.randint(1, 5))
        if len(seq) <= 18: prefs.append(seq)
    prefs.sort(key=len)

    s1 = [up[f] for f in range(77767, 77959)]
    s2_a = [up[f] for f in range(77959, 78395)]
    s2_b = [up[f] for f in range(78395, 78470)]

    seen = set(); near_cands = []
    for pi, pref in enumerate(prefs):
        jc.restore_mutable(jg, gj, snap_wake)
        pads_l6 = []; ok_e = False
        for p in pref:
            gj.step_game(p); pads_l6.append(p)
            if sj.action == 0x1300: ok_e = True; break
            if sj.level != 6: break
        if sj.level != 6: continue
        if not ok_e:
            stp, ok_e = steer_into_painting(32)
            if not ok_e: continue
            pads_l6.extend(stp)
        for _ in range(95):
            gj.step_game(GamePad(0, 0, 0)); pads_l6.append(GamePad(0, 0, 0))
            if sj.level == 12: break
        if sj.level != 12 or sj.area != 2: continue
        w_act = 0 if ((sj.gt + 44) & 1) == 0 else 1
        pa, ok_a = enter_jrb_act2(w_act)
        if not ok_a: continue
        r_ent = sj.rng
        if r_ent in seen: continue
        seen.add(r_ent)
        df_e = (len(pre_wake) + len(pads_l6) + len(pa)) - (base_pre_len + 44)
        if df_e > 29: continue
        for p in s1: gj.step_game(p)
        if sj.coins < 3: continue
        for p in s2_a: gj.step_game(p)
        snap_395 = jc.dump_mutable(jg, gj)
        min_d = 9999.0; min_u = -1; min_cp = None
        for k, p in enumerate(s2_b):
            gj.step_game(p)
            if k >= 10:
                pool = sj.A["gObjectPool"]
                mx, my, mz = sj.pos
                for sl in range(240):
                    oa = pool + sl * 0x260
                    if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
                    if jc.read_u32(sj.base, oa + 0x130) != 0x10: continue
                    ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
                    oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
                    oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
                    d = math.dist((mx, my, mz), (ox, oy, oz))
                    if d < min_d:
                        min_d = d; min_u = 78395 + k; min_cp = (ox, oy, oz)
        if sj.coins >= 56 and min_d < 260.0:
            print(f"  CAND df={df_e:+d}f rng={r_ent:#06x} c470={sj.coins} min_d={min_d:.1f}u @ u={min_u} coin={tuple(round(v) for v in min_cp)}", flush=True)
            near_cands.append((df_e, min_d, r_ent, pre_wake + pads_l6 + pa, snap_395, min_u, min_cp))
            if len(near_cands) >= 6:
                break

    near_cands.sort(key=lambda t: (t[0], t[1]))
    print(f"Found {len(near_cands)} near-miss candidates (<260u)!", flush=True)
    assert near_cands

    # Prepare Lockstep references for V062 finish (from u=78534) & V063 (+0f)
    gu_534 = ug.create_game()
    for f in range(78534): gu_534.step_game(up[f])
    snap_u534 = jc.dump_mutable(ug, gu_534)
    gu_63 = ug.create_game()
    for f in range(u62_1): gu_63.step_game(up[f])
    snap_u63 = jc.dump_mutable(ug, gu_63)

    ref_534 = u_ref[78534]
    base_395_534 = [up[f] for f in range(78395, 78534)]  # 139 frames!
    jrb_tail = [up[f] for f in range(78534, 79530)]

    def eval_395_534(snap_395, ps):
        jc.restore_mutable(jg, gj, snap_395)
        for p in ps: gj.step_game(p)
        t_pos, t_vel, t_fv, t_yaw, t_act, t_cy, t_pitch = ref_534
        dp = math.dist(sj.pos, t_pos)
        dv = math.dist(sj.vel, t_vel)
        dy = abs(((sj.yaw - t_yaw + 32768) & 65535) - 32768) / 65536.0 * 360.0
        cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
        cy = jc.read_i16(sj.base, cam_p + 0x02)
        dc = abs(((cy - t_cy + 32768) & 65535) - 32768) / 65536.0 * 360.0
        pit = jc.read_i16(sj.base, sj.A["gMarioStates"] + 0x2C)
        dpit = abs(pit - t_pitch) / 65536.0 * 360.0
        act_pen = 0.0 if sj.action == t_act else 40.0
        c_pen = 0.0 if sj.coins >= 57 else 2000.0
        return c_pen + dp + 0.5 * dv + 0.3 * dy + 0.4 * dc + 0.5 * dpit + act_pen, dp, sj.coins

    saved = []
    seen_exit = set()
    rng_opt = random.Random(777)

    for df_e, min_d, r_ent, entry_pads, snap_395, min_u, min_cp in near_cands:
        print(f"\n--- Solving near-miss df={df_e:+d}f rng={r_ent:#06x} (min_d={min_d:.1f}u @ u={min_u}) ---", flush=True)
        # First check when c reaches 56 and where the remaining coin is at u=78395..78450!
        jc.restore_mutable(jg, gj, snap_395)
        k_c56 = 0
        for k, p in enumerate(base_395_534):
            gj.step_game(p)
            if sj.coins >= 56 and k_c56 == 0:
                k_c56 = k + 1
                print(f"  Reached c=56 at k={k_c56} (u={78395+k_c56}) pos={tuple(round(v,1) for v in sj.pos)} act={sj.action:#x}", flush=True)
                break

        def find_nearest_coin_pos(st):
            pool = st.A["gObjectPool"]
            mx, my, mz = st.pos
            bd = 2000.0; bp = None
            for sl in range(240):
                oa = pool + sl * 0x260
                if not (jc.read_u16(st.base, oa + 0x74) & 1): continue
                if jc.read_u32(st.base, oa + 0x130) != 0x10: continue
                ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(st.base, oa + 0xA0)))[0]
                oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(st.base, oa + 0xA4)))[0]
                oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(st.base, oa + 0xA8)))[0]
                d = math.dist((mx, my, mz), (ox, oy, oz))
                if d < bd: bd = d; bp = (ox, oy, oz)
            return bp, bd

        def steer_pad_to(st, tgt, btn=0):
            dx, dz = tgt[0] - st.pos[0], tgt[2] - st.pos[2]
            cam_p = jc.read_u32(st.base, st.A["gCamera"]) & 0x7FFFFFFF
            cy = jc.read_i16(st.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
            rel = math.atan2(dx, dz) - cy
            return GamePad(btn, clamp_s(round(127.0 * math.sin(rel))), clamp_s(round(-127.0 * math.cos(rel))))

        # Step A: Mario jumped OVER coin #57 (horiz_d=50u, dy=-48u!) during ACT_DIVE at k=9 (u=78404)!
        # Shift the dive frame k_dive in [5..18] (keeping Mario lower in Y over the coin) + small yaw offset!
        best_grab = None
        for k_dive in range(5, 22):
            for ang_i in range(-12, 13):
                ang_off = ang_i * 0.05
                ps = [GamePad(p.button, p.stick_x, p.stick_y) for p in base_395_534]
                # Clear original dive B on k=9..19 and place dive B at k_dive..k_dive+10 (and rollout A at k_dive+11..24)
                for k in range(5, 28):
                    ps[k] = GamePad(0, ps[k].stick_x, ps[k].stick_y)
                for k in range(k_dive, min(len(ps), k_dive + 11)):
                    ps[k] = GamePad(0x4000, ps[k].stick_x, ps[k].stick_y)
                if k_dive + 11 < len(ps):
                    for k in range(k_dive + 11, min(len(ps), 36)):
                        ps[k] = GamePad(0x8000, ps[k].stick_x, ps[k].stick_y)
                ca, sa = math.cos(ang_off), math.sin(ang_off)
                for k in range(5, min(len(ps), k_dive + 2)):
                    p0 = ps[k]
                    ps[k] = GamePad(p0.button, clamp_s(round(p0.stick_x * ca - p0.stick_y * sa)), clamp_s(round(p0.stick_x * sa + p0.stick_y * ca)))
                jc.restore_mutable(jg, gj, snap_395)
                for p in ps[:45]: gj.step_game(p)
                if sj.coins >= 57:
                    sc, dp, co = eval_395_534(snap_395, ps)
                    if best_grab is None or sc < best_grab[0]:
                        best_grab = (sc, dp, ps, k_dive, ang_off)
                        print(f"  [Dive-shift c=57!] k_dive={k_dive} (u={78395+k_dive}) ang={ang_off:+.2f} -> dp534={dp:.2f}u sc={sc:.2f}", flush=True)
        if best_grab is None:
            print("  Could not clip coin #57 with dive-shift!", flush=True)
            continue

        # Step B: Coordinate descent over ALL 139 frames [78395..78534) (buttons fixed!) to pull dp534 -> < 0.05u while keeping c >= 57!
        best_sc, best_dp, best_ps = best_grab[0], best_grab[1], best_grab[2]
        for step_mag in (32, 16, 8, 4, 2, 1):
            for _ in range(140):
                idx = rng_opt.randrange(len(best_ps))
                orig = best_ps[idx]
                for dsx, dsy in ((step_mag, 0), (-step_mag, 0), (0, step_mag), (0, -step_mag)):
                    best_ps[idx] = GamePad(orig.button, clamp_s(orig.stick_x + dsx), clamp_s(orig.stick_y + dsy))
                    sc, dp, co = eval_395_534(snap_395, best_ps)
                    if sc < best_sc and co >= 57:
                        best_sc, best_dp = sc, dp
                        orig = best_ps[idx]
                    else:
                        best_ps[idx] = orig
            print(f"  [Relock mag={step_mag:2d}] sc={best_sc:.3f} dp534={best_dp:.3f}u", flush=True)
            if best_dp < 0.05 and best_sc < 1.0:
                break

        # Step C: Test Lockstep finish for V062 + verbatim V063!
        gj_s = jg.create_game(); sj_s = jc.FastState(gj_s, jc.JP)
        for p in v61: gj_s.step_game(p)
        for p in entry_pads: gj_s.step_game(p)
        for p in s1: gj_s.step_game(p)
        for p in s2_a: gj_s.step_game(p)
        for p in best_ps: gj_s.step_game(p)
        jc.restore_mutable(ug, gu_534, snap_u534)
        ls_jrb = jc.LockstepSession(gu_534, 78534, gj_s, up, jp_pads_out=[], jp_gen=jg)
        mc = sj_s.coins
        for _ in range(1800):
            ls_jrb.step_once()
            if sj_s.coins > mc: mc = sj_s.coins
            if ls_jrb.u_idx > 79600 and sj_s.level == 6 and sj_s.area == 1 and sj_s.action == 0x1926:
                break
        if not (sj_s.level == 6 and sj_s.area == 1 and sj_s.stars == 67 and sj_s.course_stars[2] == 0x49 and mc >= 100):
            print(f"  Finish failed: lv={sj_s.level}.{sj_s.area} st={sj_s.stars} jrb={sj_s.course_stars[2]:#04x} mc={mc}", flush=True)
            continue
        v62_pads = entry_pads + s1 + s2_a + best_ps + list(ls_jrb.jp_pads)
        v62_df = len(v62_pads) - (u62_1 - u62_0)
        v62_exit_rng = sj_s.rng

        # Append verbatim V063!
        jc.restore_mutable(ug, gu_63, snap_u63)
        ls_63 = jc.LockstepSession(gu_63, u62_1, gj_s, up, jp_pads_out=[], jp_gen=jg)
        for _ in range(1300):
            ls_63.step_once()
            if ls_63.u_idx > u62_1 + 600 and sj_s.level == 6 and sj_s.area == 1 and sj_s.action == 0x1926:
                break
        v63_ok = (sj_s.level == 6 and sj_s.area == 1 and sj_s.stars == 68 and sj_s.course_stars[2] == 0x4b)
        v63_pads = list(ls_63.jp_pads)
        v63_df = len(v63_pads) - (u63_1 - u62_1)
        print(f"  *** SUCCESS!! V062 dur={len(v62_pads)} ({v62_df:+d}f) exit_rng={v62_exit_rng:#06x} | V063 ok={v63_ok} dur={len(v63_pads)} ({v63_df:+d}f) exit_rng={sj_s.rng:#06x} ***", flush=True)
        if v62_exit_rng not in seen_exit:
            seen_exit.add(v62_exit_rng)
            saved.append((v62_df, v62_pads, v63_ok, v63_pads, r_ent, v62_exit_rng, sj_s.rng))
        if len(saved) >= 2:
            break

    if not saved:
        print("NO verified V062 solution!", flush=True)
        return

    saved.sort(key=lambda t: t[0])

    def save_and_verify(path: Path, pads_list, exp_st, exp_jrb, exp_mc, label, us_dur):
        full = list(v61) + pads_list
        jc.save_m64(str(path), hdr61, full)
        gv = jg.create_game(); sv = jc.FastState(gv, jc.JP)
        mc = 0
        for i, p in enumerate(full):
            gv.step_game(p)
            if i >= len(v61) and sv.coins > mc: mc = sv.coins
        pref_ok = all(full[i].button == v61[i].button and full[i].stick_x == v61[i].stick_x and full[i].stick_y == v61[i].stick_y for i in range(len(v61)))
        hdr_crc = struct.unpack_from("<I", path.read_bytes(), 0xE4)[0]
        hdr_cc = struct.unpack_from("<H", path.read_bytes(), 0xE8)[0]
        print("============================================================", flush=True)
        print(f"*** [{label}] FRAME-0 VERIFIED: {path.name} ***", flush=True)
        print(f"  len={len(full)} dur={len(pads_list)}f vs US {us_dur}f -> DELTA = {len(pads_list)-us_dur:+d}f!! pref({len(v61)})={pref_ok}", flush=True)
        print(f"  hdr=({hdr_crc:#010x},{hdr_cc:#06x}) max_c={mc} exit: lv={sv.level}.{sv.area} st={sv.stars} jrb={sv.course_stars[2]:#04x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
        print("============================================================", flush=True)
        assert pref_ok and sv.level == 6 and sv.area == 1 and sv.stars == exp_st and sv.course_stars[2] == exp_jrb and mc >= exp_mc

    best = saved[0]
    save_and_verify(OUT_RUNS / "v062_jrb_100c_s4_opt.m64", best[1], 67, 0x49, 100, "V062_BEST", u62_1 - u62_0)
    if best[2]:
        save_and_verify(OUT_RUNS / "v063_jrb_s2_opt.m64", best[1] + best[3], 68, 0x4b, 100, "V062+V063_CONT", u63_1 - u62_0)
    if len(saved) >= 2:
        save_and_verify(OUT_RUNS / "v062_jrb_100c_s4_alt_rng.m64", saved[1][1], 67, 0x49, 100, "V062_ALT_RNG", u62_1 - u62_0)


if __name__ == "__main__":
    main()
