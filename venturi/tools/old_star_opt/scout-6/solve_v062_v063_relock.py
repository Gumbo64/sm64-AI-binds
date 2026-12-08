#!/usr/bin/env python3
"""Solve V062 JRB:100c+S4 (DELTA = +1f..+10f!!) + V063 JRB:S2 (+0f!) from chain/v061.m64!
Zero-frame (+0f) in-course micro-tweak RNG dial:
  1. Enter JRB Act 2 with delay=1 (gt%2==0 -> df=+1f!).
  2. Perturb 1-3 stick frames during dry-ground JRB (u=77775..78375) with EXTRA_F = 0 (rel_f NEVER shifts,
     so Unagi/Clam/bubble-ring timers stay 100.000% synced!).
  3. Fast 2-stage filter: c >= 3 at u=77959, c >= 57 at u=78465 (AFTER Clam coins settle!).
  4. For every c >= 57 candidate, check direct up[78465..79530] AND if needed run fast coordinate-descent
     relock on u=78440..78534 (dry ground before water plunge!) to pull dp -> ~0.0u!
  5. Finish V062 via LockstepSession to L6A1 67* jrb=0x49, then append verbatim V063 (+0f!) -> 68* jrb=0x4b!
  6. Full Frame-0 continuous JP verification + #211 alt-exit-RNG portfolio!
"""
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

    # Find exact US V062 & V063 boundaries and record US reference at u=77959, 78390, 78465, 78534
    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(77400): gu.step_game(up[f])
    u62_0 = u62_1 = u63_1 = None
    u_ref = {}
    for f in range(77400, 81300):
        gu.step_game(up[f])
        if f in (77959, 78390, 78465, 78534):
            cam_p = jc.read_u32(su.base, su.A["gCamera"]) & 0x7FFFFFFF
            cy = jc.read_i16(su.base, cam_p + 0x02)
            pitch = jc.read_i16(su.base, su.A["gMarioStates"] + 0x2C)
            u_ref[f] = (su.pos, su.vel, su.fvel, su.yaw, su.action, cy, pitch)
        if u62_0 is None and su.level == 6 and su.area == 1 and su.action == 0x1926: u62_0 = f
        if u62_0 is not None and u62_1 is None and f > u62_0 + 1500 and su.level == 6 and su.area == 1 and su.action == 0x1926: u62_1 = f
        if u62_1 is not None and u63_1 is None and f > u62_1 + 500 and su.level == 6 and su.area == 1 and su.action == 0x1926: u63_1 = f; break
    print(f"US V062: {u62_0}..{u62_1} ({u62_1-u62_0}f), V063: {u62_1}..{u63_1} ({u63_1-u62_1}f)", flush=True)

    # Replay v61 -> L6A1 -> JRB Act-2 (delay=1 -> gt%2==0 -> df=+1f!)
    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in v61: gj.step_game(p)
    gu0 = ug.create_game()
    for f in range(u62_0): gu0.step_game(up[f])
    ls0 = jc.LockstepSession(gu0, u62_0, gj, up, jp_pads_out=[], jp_gen=jg)
    while sj.level == 6: ls0.step_once()
    entry_pre = list(ls0.jp_pads)
    w_act = 0 if ((sj.gt + 44) & 1) == 0 else 1
    pads_a = [GamePad(0, 0, 0)] * 15 + [GamePad(0, 127, 0)] + [GamePad(0, 0, 0)] * (10 + w_act)
    for p in pads_a: gj.step_game(p)
    for k in range(30):
        p = GamePad(0x8000 if k == 0 else 0, 0, 0)
        gj.step_game(p); pads_a.append(p)
        if sj.level == 12 and sj.area == 1: break
    entry_pads = entry_pre + pads_a
    print(f"JRB entry (w_act={w_act}): len={len(entry_pads)} rng={sj.rng:#06x} gt={sj.gt} (gt%2={sj.gt&1})", flush=True)

    snap_ent = jc.dump_mutable(jg, gj)

    # First inspect base trajectory u=77767..78465 to find all walkable / non-zero-stick frames!
    base_pads = [up[f] for f in range(77767, 78535)]
    walk_frames_s1 = []  # before u=77955 (box #1)
    walk_frames_s2 = []  # u=77965..78375 (before clam)
    for idx, p in enumerate(base_pads):
        u = 77767 + idx
        if (sj.action in (0x04000440, 0x04000443, 0x04000470, 0x04000471, 0x04000442) or (p.stick_x != 0 or p.stick_y != 0)):
            if 77775 <= u <= 77945:
                walk_frames_s1.append(idx)
            elif 77965 <= u <= 78375:
                walk_frames_s2.append(idx)
        gj.step_game(p)
    print(f"Found {len(walk_frames_s1)} S1 tweakable frames, {len(walk_frames_s2)} S2 tweakable frames", flush=True)

    # Stage 1: Find 12 distinct small (+0f) S1 tweaks that get c == 3 at u=77959 with tiny dp (< 8u)!
    rr = random.Random(62001)
    s1_winners = []  # (dp, rng, pads_0_to_192, snap_192)
    seen_s1_rng = set()
    ref_77959 = u_ref[77959]

    def relock_window(start_snap, pads_init, f_start_u, target_u, target_ref, iters=60):
        """Coordinate descent on stick_x/stick_y in [f_start_u..target_u) to match target_ref."""
        best_p = [GamePad(p.button, p.stick_x, p.stick_y) for p in pads_init]
        t_pos, t_vel, t_fv, t_yaw, t_act, t_cy, t_pitch = target_ref
        def eval_p(ps):
            jc.restore_mutable(jg, gj, start_snap)
            for p in ps: gj.step_game(p)
            dp = math.dist(sj.pos, t_pos)
            dv = math.dist(sj.vel, t_vel)
            dy = abs(((sj.yaw - t_yaw + 32768) & 65535) - 32768) / 65536.0 * 360.0
            cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
            cy = jc.read_i16(sj.base, cam_p + 0x02)
            dc = abs(((cy - t_cy + 32768) & 65535) - 32768) / 65536.0 * 360.0
            act_pen = 0.0 if sj.action == t_act else 50.0
            return dp + 0.5 * dv + 0.3 * dy + 0.3 * dc + act_pen, dp, sj.coins
        best_sc, best_dp, best_c = eval_p(best_p)
        n = len(best_p)
        for step_mag in (16, 8, 4, 2, 1):
            for _ in range(iters // 5):
                idx = rr.randrange(n)
                orig = best_p[idx]
                for dsx, dsy in ((step_mag, 0), (-step_mag, 0), (0, step_mag), (0, -step_mag)):
                    best_p[idx] = GamePad(orig.button, clamp_s(orig.stick_x + dsx), clamp_s(orig.stick_y + dsy))
                    sc, dp, co = eval_p(best_p)
                    if sc < best_sc and co >= best_c:
                        best_sc, best_dp, best_c = sc, dp, co
                        orig = best_p[idx]
                    else:
                        best_p[idx] = orig
                if best_dp < 0.08:
                    return best_p, best_dp
        return best_p, best_dp

    # Try 600 S1 perturbations (0..2 frames tweaked in walk_frames_s1) -> collect 25 distinct (rng) with c==3 & dp < 12u!
    n_s1 = 77959 - 77767  # 192 frames
    for t in range(800):
        ps = list(base_pads[:n_s1])
        if t > 0:
            k_tw = rr.choice([1, 2, 3])
            for _ in range(k_tw):
                idx = rr.choice(walk_frames_s1)
                mag = rr.choice([2, 4, 8, 14, 22])
                p0 = ps[idx]
                ps[idx] = GamePad(p0.button, clamp_s(p0.stick_x + rr.randint(-mag, mag)), clamp_s(p0.stick_y + rr.randint(-mag, mag)))
        jc.restore_mutable(jg, gj, snap_ent)
        for p in ps: gj.step_game(p)
        if sj.coins >= 3:
            dp = math.dist(sj.pos, ref_77959[0])
            if dp < 15.0 and sj.rng not in seen_s1_rng:
                seen_s1_rng.add(sj.rng)
                s1_winners.append((dp, sj.rng, ps, jc.dump_mutable(jg, gj)))
                if len(s1_winners) >= 30:
                    break
    s1_winners.sort(key=lambda x: x[0])
    print(f"Stage 1: found {len(s1_winners)} distinct c>=3 seeds (best dp={s1_winners[0][0]:.3f}u)", flush=True)

    # Stage 2: From our S1 winners, perturb 1..3 stick frames in u=77965..78375 (+0f!) and test c>=57 at u=78465!
    # Also test pure S1 winners directly!
    n_s2_end = 78465 - 77767  # 698 frames
    n_s3_end = 78534 - 77767  # 767 frames
    jrb_tail = [up[f] for f in range(78534, 79530)]
    ref_78534 = u_ref[78534]

    solutions = []  # (ent_plus_jrb_pads, max_c, dp_534)
    seen_s2_rng = set()
    s2_tried = 0; s2_57 = 0

    for trial in range(4500):
        base_dp, _, ps1, snap1 = s1_winners[trial % len(s1_winners)]
        ps2 = list(base_pads[n_s1:n_s2_end])
        if trial >= len(s1_winners):
            k_tw = rr.choice([1, 2, 3])
            for _ in range(k_tw):
                u_idx = rr.choice(walk_frames_s2) - n_s1
                mag = rr.choice([1, 2, 4, 8, 14, 24])
                p0 = ps2[u_idx]
                ps2[u_idx] = GamePad(p0.button, clamp_s(p0.stick_x + rr.randint(-mag, mag)), clamp_s(p0.stick_y + rr.randint(-mag, mag)))
        jc.restore_mutable(jg, gj, snap1)
        for p in ps2: gj.step_game(p)
        s2_tried += 1
        if sj.coins < 57:
            continue
        dp_465 = math.dist(sj.pos, u_ref[78465][0])
        if dp_465 > 80.0:
            continue
        s2_57 += 1
        snap_465 = jc.dump_mutable(jg, gj)
        ps_465_534 = list(base_pads[n_s2_end:n_s3_end])
        # First try direct replay to 79530!
        mc = sj.coins
        for p in ps_465_534: gj.step_game(p)
        dp_534_dir = math.dist(sj.pos, ref_78534[0])
        for p in jrb_tail:
            gj.step_game(p)
            if sj.coins > mc: mc = sj.coins
        print(f"  [S2 hit #{s2_57}] trial={trial} c465=57 dp465={dp_465:.2f}u dp534_dir={dp_534_dir:.2f}u -> mc_dir={mc}", flush=True)
        if mc >= 100:
            solutions.append((ps1 + ps2 + ps_465_534, mc, dp_534_dir))
            if len(solutions) >= 3:
                break
            continue
        # Otherwise relock u=78465..78534 to exact US water-plunge state!
        ps_rel, dp_534_rel = relock_window(snap_465, ps_465_534, 78465, 78534, ref_78534, iters=180)
        jc.restore_mutable(jg, gj, snap_465)
        for p in ps_rel: gj.step_game(p)
        mc2 = sj.coins
        for p in jrb_tail:
            gj.step_game(p)
            if sj.coins > mc2: mc2 = sj.coins
        print(f"    -> after relock dp534={dp_534_rel:.3f}u -> mc_rel={mc2}", flush=True)
        if mc2 >= 100:
            solutions.append((ps1 + ps2 + ps_rel, mc2, dp_534_rel))
            if len(solutions) >= 3:
                break

    print(f"\nStage 2 done: tried={s2_tried}, c>=57 hits={s2_57}, 100c solutions={len(solutions)}", flush=True)
    if not solutions:
        print("NO 100c solution found!", flush=True)
        return

    # Finish V062 -> L6A1 + verbatim V063 -> L6A1 + Frame-0 verify!
    gu_534 = ug.create_game()
    for f in range(78534): gu_534.step_game(up[f])
    snap_u534 = jc.dump_mutable(ug, gu_534)
    gu_63 = ug.create_game()
    for f in range(u62_1): gu_63.step_game(up[f])
    snap_u63 = jc.dump_mutable(ug, gu_63)

    saved = []
    seen_exit = set()
    for idx_s, (jrb_pre_534, mc_s, dp534) in enumerate(solutions):
        gj_s = jg.create_game(); sj_s = jc.FastState(gj_s, jc.JP)
        for p in v61: gj_s.step_game(p)
        for p in entry_pads: gj_s.step_game(p)
        for p in jrb_pre_534: gj_s.step_game(p)
        jc.restore_mutable(ug, gu_534, snap_u534)
        ls_jrb = jc.LockstepSession(gu_534, 78534, gj_s, up, jp_pads_out=[], jp_gen=jg)
        mc = sj_s.coins
        for _ in range(1800):
            ls_jrb.step_once()
            if sj_s.coins > mc: mc = sj_s.coins
            if ls_jrb.u_idx > 79600 and sj_s.level == 6 and sj_s.area == 1 and sj_s.action == 0x1926:
                break
        if not (sj_s.level == 6 and sj_s.area == 1 and sj_s.stars == 67 and sj_s.course_stars[2] == 0x49 and mc >= 100):
            print(f"  cand #{idx_s} failed finish: lv={sj_s.level}.{sj_s.area} st={sj_s.stars} jrb={sj_s.course_stars[2]:#04x} mc={mc}", flush=True)
            continue
        v62_pads = entry_pads + jrb_pre_534 + list(ls_jrb.jp_pads)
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
        print(f"  VERIFIED #{idx_s}: V062 dur={len(v62_pads)} ({len(v62_pads)-(u62_1-u62_0):+d}f) exit_rng={v62_exit_rng:#06x} | V063 ok={v63_ok} dur={len(v63_pads)} ({len(v63_pads)-(u63_1-u62_1):+d}f) exit_rng={sj_s.rng:#06x}", flush=True)
        if v62_exit_rng not in seen_exit:
            seen_exit.add(v62_exit_rng)
            saved.append((len(v62_pads), v62_pads, v63_ok, v63_pads, v62_exit_rng, sj_s.rng))

    if not saved:
        return
    saved.sort(key=lambda x: x[0])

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
