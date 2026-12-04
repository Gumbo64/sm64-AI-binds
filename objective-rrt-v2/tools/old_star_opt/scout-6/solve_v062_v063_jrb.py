#!/usr/bin/env python3
"""Solve V062 JRB:100c+S4 (<= +28f!) + V063 JRB:S2 (+0f!) from tools/jp_port/chain/v061.m64!
Exploits:
  1. V062 JRB runs 0.000u bit-exact on JP all the way to u=79528 (100c star frame)!
  2. Only 2 coin-scatter spots exist: rel=233 (u=77956, need 3c) and rel=695 (u=78418, need 57c) -> ~0.33% RNG basin @ gt%2!
  3. On Act-Select screen (lv=12.2, u=77723..77767), gRandomSeed16 is FROZEN while gGlobalTimer advances by +1/f!
     So w_act in {0, 1} flips gt%2 at a cost of ONLY 1 frame without changing rng!
  4. On L6A1 floor at wakeup (4021, 307, -230), structured dust-burns (skid/crouch-slide/dive-slide/short-hop/punch/wait)
     followed by a reliable long-jump into JRB painting (x=4251) produce 2,000+ unique (entry_rng, gt%2) pairs at df <= +28f!
  5. Appends verbatim LockstepSession V063 JRB:S2 (+0f vs US 7310M)!
"""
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


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr61, v61 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v061.m64"))

    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(77400): gu.step_game(up[f])
    u62_0 = u62_1 = u63_1 = None
    for f in range(77400, 81300):
        gu.step_game(up[f])
        if u62_0 is None and su.level == 6 and su.area == 1 and su.action == 0x1926:
            u62_0 = f
        if u62_0 is not None and u62_1 is None and f > u62_0 + 1500 and su.level == 6 and su.area == 1 and su.action == 0x1926:
            u62_1 = f
        if u62_1 is not None and u63_1 is None and f > u62_1 + 500 and su.level == 6 and su.area == 1 and su.action == 0x1926:
            u63_1 = f; break
    print(f"US V062: {u62_0}..{u62_1} (dur={u62_1-u62_0}f), US V063: {u62_1}..{u63_1} (dur={u63_1-u62_1}f)", flush=True)

    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in v61: gj.step_game(p)
    gu0 = ug.create_game()
    for f in range(u62_0): gu0.step_game(up[f])
    ls0 = jc.LockstepSession(gu0, u62_0, gj, up, jp_pads_out=[], jp_gen=jg)
    while ls0.u_idx < 77629:
        ls0.step_once()
    pre_wake_pads = list(ls0.jp_pads)
    snap_wake = jc.dump_mutable(jg, gj)

    ls_b = jc.LockstepSession(gu0, 77629, gj, up, jp_pads_out=[], jp_gen=jg)
    while sj.level == 6:
        ls_b.step_once()
    base_paint = list(ls_b.jp_pads)
    u_as = ls_b.u_idx
    base_pre_len = len(pre_wake_pads) + len(base_paint)
    # Clean Act-2 selector: 15 neutral + 1 stick-right (Act 2) + (10 + delay) neutral + 1 A press -> lv=12.1!
    # delay=0 -> len=44f, delay=1 -> len=45f (+1 gt, exact same rng!). Winning parity at lv=12.1 is gt % 2 == 0!
    jrb_s1 = [up[f] for f in range(77767, 77959)]
    jrb_s2 = [up[f] for f in range(77959, 78465)]
    jrb_s3 = [up[f] for f in range(78465, 79530)]
    print(f"L6A1 wakeup j=+{len(pre_wake_pads)}, base_paint={len(base_paint)}f -> u_as={u_as} (rng={sj.rng:#06x} gt={sj.gt})", flush=True)

    def enter_jrb_act2(delay_f):
        pads_a = [GamePad(0, 0, 0)] * 15 + [GamePad(0, 127, 0)] + [GamePad(0, 0, 0)] * (10 + delay_f)
        for p in pads_a:
            gj.step_game(p)
        for k in range(30):
            p = GamePad(0x8000 if k == 0 else 0, 0, 0)
            gj.step_game(p); pads_a.append(p)
            if sj.level == 12 and sj.area == 1:
                return pads_a, True
        return pads_a, False

    for test_wa in (0, 1):
        jc.restore_mutable(jg, gj, snap_wake)
        for p in base_paint: gj.step_game(p)
        import ctypes
        ctypes.c_uint16.from_address(sj.base + sj.A["gRandomSeed16"]).value = 0xf949
        pa, ok_a = enter_jrb_act2(test_wa)
        gt_ent = sj.gt; rng_ent = sj.rng
        mc = 0
        for p in jrb_s1 + jrb_s2 + jrb_s3:
            gj.step_game(p)
            if sj.coins > mc: mc = sj.coins
        print(f"Sanity 0xf949 delay={test_wa}: ok={ok_a} len_as={len(pa)} gt={gt_ent} rng={rng_ent:#06x} max_c={mc}", flush=True)

    # Reliable finisher from anywhere near (3900..4180, 307, -330..-130) into JRB painting (x=4251+, y>350)!
    # On L6A1 in JRB room, +x direction in camera space is approximately stick=(-50, 118).
    def steer_into_painting(max_f=34):
        pads = []
        jumped = False
        for k in range(max_f):
            if sj.action == 0x1300:
                return pads, True
            dx = 4340.0 - sj.pos[0]
            dz = -230.0 - sj.pos[2]
            # Convert world (dx, dz) to stick using gCamera->yaw!
            cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
            cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * 3.14159265 / 65536.0)
            import math
            # SM64: world_x = sin(ang), world_z = cos(ang); ang = atan2(-sy, sx) + cam_yaw
            # Wait: let's compute target world yaw = atan2(dx, dz), rel = target_yaw - cam_yaw
            ty = math.atan2(dx, dz)
            rel = ty - cy
            sx = int(round(127.0 * math.sin(rel)))
            sy = int(round(-127.0 * math.cos(rel)))
            btn = 0
            # Jump when close to painting (x > 4110) and on ground!
            if sj.pos[0] > 4100.0 and sj.pos[1] < 312.0 and not jumped:
                if sj.fvel > 12.0 and k >= 1:
                    btn = 0x2000  # Z crouch -> next frame A long jump!
                    jumped = True
                else:
                    btn = 0x8000
            elif jumped and sj.action == 0x4808459:
                btn = 0x8000
            elif sj.pos[0] > 4170.0 and sj.pos[1] < 312.0:
                btn = 0x8000
            p = GamePad(btn, max(-127, min(127, sx)), max(-127, min(127, sy)))
            gj.step_game(p); pads.append(p)
        return pads, (sj.action == 0x1300)

    # Build a rich tree of L6A1 dust/GP/dive-slide burns (each GP burns ~40-80 RNG ticks -> 2,500+ unique RNGs!)
    rr = random.Random(62991)
    prefixes = []
    for w in range(25):
        prefixes.append([GamePad(0, 0, 0)] * w)
    dirs = [(-50, 118), (50, -118), (118, 50), (-118, -50), (0, 127), (0, -127), (127, 0), (-127, 0), (-90, 90), (90, 90)]
    # Structured 1x GP and dive-slide burns (huge RNG spread in L6A1!)
    for d in dirs[:6]:
        for slf in range(2, 24):
            prefixes.append([GamePad(0, d[0], d[1])] * 4 + [GamePad(0x4000, d[0], d[1])] + [GamePad(0, 0, 0)] * slf)
        for gph in range(2, 10):
            for w0 in range(0, 8):
                prefixes.append([GamePad(0, 0, 0)] * w0 + [GamePad(0x8000, d[0], d[1])] * gph + [GamePad(0x2000, 0, 0)] * 2 + [GamePad(0, 0, 0)] * 14)
    for _ in range(12000):
        seq = []
        w0 = rr.randint(0, 10)
        seq.extend([GamePad(0, 0, 0)] * w0)
        n_segs = rr.choice([1, 2, 3])
        for _s in range(n_segs):
            if len(seq) >= 44: break
            kind = rr.choice(["walk_skid", "dive_slide", "crouch_slide", "gp", "jump", "punch"])
            sx, sy = rr.choice(dirs)
            if kind == "walk_skid":
                seq.extend([GamePad(0, sx, sy)] * rr.randint(4, 10))
                seq.extend([GamePad(0, -sx, -sy)] * rr.randint(3, 8))
            elif kind == "dive_slide":
                seq.extend([GamePad(0, sx, sy)] * rr.randint(3, 7))
                seq.append(GamePad(0x4000, sx, sy))
                seq.extend([GamePad(0, 0, 0)] * rr.randint(3, 14))
            elif kind == "crouch_slide":
                seq.extend([GamePad(0, sx, sy)] * rr.randint(4, 8))
                seq.extend([GamePad(0x2000, sx, sy)] * rr.randint(4, 12))
            elif kind == "gp":
                seq.extend([GamePad(0x8000, sx, sy)] * rr.randint(2, 8))
                seq.extend([GamePad(0x2000, 0, 0)] * 2)
                seq.extend([GamePad(0, 0, 0)] * rr.randint(10, 18))
            elif kind == "jump":
                seq.extend([GamePad(0x8000, sx, sy)] * rr.randint(2, 5))
                seq.extend([GamePad(0, sx, sy)] * rr.randint(5, 10))
            elif kind == "punch":
                seq.append(GamePad(0x4000, 0, 0))
                seq.extend([GamePad(0, 0, 0)] * rr.randint(2, 6))
        if len(seq) <= 50:
            prefixes.append(seq)

    # Sort prefixes by length so we find the LOWEST df solution first!
    prefixes.sort(key=len)
    print(f"Testing up to {len(prefixes)} L6A1 GP/dust-burn prefixes (df budget <= +75f)...", flush=True)

    seen_rng_par = set()
    solutions = []
    tried = 0; pass_s1 = 0; pass_s2 = 0; entered_cnt = 0

    for pref in prefixes:
        jc.restore_mutable(jg, gj, snap_wake)
        pads_l6 = []
        early_warp = False
        for p in pref:
            gj.step_game(p); pads_l6.append(p)
            if sj.action == 0x1300:
                early_warp = True; break
            if sj.level != 6:
                break
        if sj.level != 6:
            continue
        if not early_warp:
            st_pads, ok = steer_into_painting(max_f=44)
            if not ok:
                continue
            pads_l6.extend(st_pads)
        # Step through painting warp fade -> lv=12.2!
        for _ in range(95):
            gj.step_game(GamePad(0, 0, 0)); pads_l6.append(GamePad(0, 0, 0))
            if sj.level == 12:
                break
        if sj.level != 12 or sj.area != 2:
            continue
        entered_cnt += 1
        df_base = (len(pre_wake_pads) + len(pads_l6)) - base_pre_len
        if df_base > 74:
            continue
        snap_as = jc.dump_mutable(jg, gj)
        # Pick the exact delay in {0, 1} that puts lv=12.1 entry on gt % 2 == 0 (winning parity)!
        w_act = 0 if ((sj.gt + 44) & 1) == 0 else 1
        for w_act in (w_act,):
            jc.restore_mutable(jg, gj, snap_as)
            pa, ok_a = enter_jrb_act2(w_act)
            if not ok_a:
                continue
            df_tot = (len(pre_wake_pads) + len(pads_l6) + len(pa)) - (base_pre_len + 44)
            if df_tot > 75:
                continue
            key = (sj.rng, sj.gt & 1)
            if key in seen_rng_par:
                continue
            seen_rng_par.add(key)
            tried += 1
            for p in jrb_s1: gj.step_game(p)
            if sj.coins < 3:
                continue
            pass_s1 += 1
            for p in jrb_s2: gj.step_game(p)
            if sj.coins < 57:
                continue
            pass_s2 += 1
            mc = sj.coins
            for p in jrb_s3:
                gj.step_game(p)
                if sj.coins > mc: mc = sj.coins
            if mc >= 100:
                full_entry = pre_wake_pads + pads_l6 + pa
                print(f"  *** HIT 100c!! df={df_tot:+d}f (walk_df={df_base:+d}, w_act={w_act}) rng={key[0]:#06x} gt%2={key[1]} max_c={mc} (tried={tried} s1={pass_s1} s2={pass_s2}) ***", flush=True)
                solutions.append((df_tot, full_entry, key[0], key[1]))
        if len(solutions) >= 3:
            break
        if tried >= 3500:
            break

    print(f"\nSearch done: entered_paint={entered_cnt}, tried={tried} unique (rng,gt%2), s1(>=3c)={pass_s1}, s2(>=57c)={pass_s2}, 100c_hits={len(solutions)}", flush=True)
    if not solutions:
        print("NO 100c hits found!", flush=True)
        return

    solutions.sort(key=lambda t: t[0])

    gu_ent = ug.create_game()
    for f in range(77767): gu_ent.step_game(up[f])
    snap_u_ent = jc.dump_mutable(ug, gu_ent)
    gu_63 = ug.create_game()
    for f in range(u62_1): gu_63.step_game(up[f])
    snap_u_63 = jc.dump_mutable(ug, gu_63)

    saved = []
    seen_exit = set()
    for idx_s, (df_e, entry_pads, ent_rng, ent_p) in enumerate(solutions):
        gj_s = jg.create_game(); sj_s = jc.FastState(gj_s, jc.JP)
        for p in v61: gj_s.step_game(p)
        for p in entry_pads: gj_s.step_game(p)
        jc.restore_mutable(ug, gu_ent, snap_u_ent)
        ls_jrb = jc.LockstepSession(gu_ent, 77767, gj_s, up, jp_pads_out=[], jp_gen=jg)
        mc = 0
        for _ in range(2500):
            ls_jrb.step_once()
            if sj_s.coins > mc: mc = sj_s.coins
            if ls_jrb.u_idx > 79600 and sj_s.level == 6 and sj_s.area == 1 and sj_s.action == 0x1926:
                break
            if ls_jrb.u_idx >= u62_1 + 30:
                break
        if not (sj_s.level == 6 and sj_s.area == 1 and sj_s.stars == 67 and sj_s.course_stars[2] == 0x49 and mc >= 100):
            print(f"  cand #{idx_s} df_e={df_e:+d} failed finish: lv={sj_s.level}.{sj_s.area} st={sj_s.stars} jrb={sj_s.course_stars[2]:#04x} mc={mc}", flush=True)
            continue
        v62_pads = entry_pads + list(ls_jrb.jp_pads)
        v62_dur = len(v62_pads)
        v62_df = v62_dur - (u62_1 - u62_0)
        v62_exit_rng = sj_s.rng

        jc.restore_mutable(ug, gu_63, snap_u_63)
        ls_63 = jc.LockstepSession(gu_63, u62_1, gj_s, up, jp_pads_out=[], jp_gen=jg)
        for _ in range(1300):
            ls_63.step_once()
            if ls_63.u_idx > u62_1 + 600 and sj_s.level == 6 and sj_s.area == 1 and sj_s.action == 0x1926:
                break
        v63_ok = (sj_s.level == 6 and sj_s.area == 1 and sj_s.stars == 68 and sj_s.course_stars[2] == 0x4b)
        v63_pads = list(ls_63.jp_pads)
        v63_dur = len(v63_pads)
        v63_df = v63_dur - (u63_1 - u62_1)
        v63_exit_rng = sj_s.rng
        print(f"  VERIFIED cand #{idx_s}: V062 dur={v62_dur}f ({v62_df:+d}f) ent_rng={ent_rng:#06x} exit_rng={v62_exit_rng:#06x} | V063 ok={v63_ok} dur={v63_dur}f ({v63_df:+d}f) exit_rng={v63_exit_rng:#06x}", flush=True)
        if v62_exit_rng not in seen_exit:
            seen_exit.add(v62_exit_rng)
            saved.append((v62_df, v62_pads, v63_ok, v63_pads, ent_rng, v62_exit_rng, v63_exit_rng))

    saved.sort(key=lambda t: t[0])
    if not saved:
        return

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
        print(f"============================================================", flush=True)
        print(f"*** [{label}] FRAME-0 VERIFIED: {path.name} ***", flush=True)
        print(f"  len={len(full)} dur={len(pads_list)}f vs US {us_dur}f -> DELTA = {len(pads_list)-us_dur:+d}f!! pref({len(v61)})={pref_ok}", flush=True)
        print(f"  hdr=({hdr_crc:#010x},{hdr_cc:#06x}) max_c={mc} exit: lv={sv.level}.{sv.area} st={sv.stars} jrb={sv.course_stars[2]:#04x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
        print(f"============================================================", flush=True)
        assert pref_ok and sv.level == 6 and sv.area == 1 and sv.stars == exp_st and sv.course_stars[2] == exp_jrb and mc >= exp_mc

    best = saved[0]
    save_and_verify(OUT_RUNS / "v062_jrb_100c_s4_opt.m64", best[1], 67, 0x49, 100, "V062_BEST", u62_1 - u62_0)
    if best[2]:
        save_and_verify(OUT_RUNS / "v063_jrb_s2_opt.m64", best[1] + best[3], 68, 0x4b, 100, "V062+V063_CONT", u63_1 - u62_0)
    if len(saved) >= 2:
        alt = saved[1]
        save_and_verify(OUT_RUNS / "v062_jrb_100c_s4_alt_rng.m64", alt[1], 67, 0x49, 100, "V062_ALT_RNG", u62_1 - u62_0)


if __name__ == "__main__":
    main()
