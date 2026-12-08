#!/usr/bin/env python3
"""Fast 1T (nice -n 10) L6A1 RNG-toggle sweep for #13 V014 WF:100c+S4!
Generates 250 distinct gRandomSeed16 values at WF Act Select at 0..20f cost using L6A1
crouch/skid/jump/stick micro-perturbations before entering the WF painting, then checks:
  1. Verbatim 7310M Lockstep pass (visit_delta ~+11..+35f -> saves ~320..343f!!), OR
  2. Best coins at rel=1426 (d=0.0u on y=2560 with 8/8 reds!) for instant S4 drop!
"""
import json, math, os, random, shutil, struct, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer")
PRE_LEN = 18496
US_START = 18161
US_END = 19996
US_VISIT_LEN = 1835
OLD_DELTA = 354


def main():
    t0 = time.time()
    sr = json.load(open(os.path.join(BASE, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v14 = sr[14]
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, pre13 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    opt_path = os.path.join(OUT_ROOT, "v014_opt.m64")

    # Replay US to 18161 and save snapshot + also replay to WF Act Select (u=18428)
    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(US_START): g_us.step_game(us_pads[f])
    u_snap0 = jc.dump_mutable(us_gen, g_us)
    us_cs0, us_sf0 = su.course_stars, su.save_flags

    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in pre13: g_jp.step_game(p)
    j_snap0 = jc.dump_mutable(jp_gen, g_jp)
    jp_cs0, jp_sf0 = sj.course_stars, sj.save_flags

    # First trace base L6A1 frames (18496..18763) to find Mario's controllable L6A1 frames!
    sess0 = jc.LockstepSession(g_us, US_START, g_jp, us_pads, jp_pads_out=list(pre13), prev_jp_btn=pre13[-1].button, jp_gen=jp_gen)
    base_l6_u = []
    while not (sj.level == 24 and sj.act_select):
        sess0.step_once()
        if sj.level == 6 and not sj.busy():
            base_l6_u.append((sess0.u_idx, len(sess0.jp_pads), hex(sj.action), sj.rng))
    u_as = sess0.u_idx
    base_as_len = len(sess0.jp_pads)
    print(f"Base WF ActSelect: u={u_as}, j={base_as_len} (+{base_as_len-PRE_LEN}f), controllable L6A1 frames={len(base_l6_u)} (u={base_l6_u[0][0]}..{base_l6_u[-1][0]})", flush=True)

    # Mine distinct gRandomSeed16 values at WF ActSelect by injecting 1..4f stick/Z/A/B/C perturbations
    # during controllable L6A1 frames (cost 0..18f!) while ensuring Mario still enters WF ActSelect cleanly!
    # First snapshot right at first controllable L6A1 frame (u_ctrl0)
    u_ctrl0 = base_l6_u[0][0]
    jc.restore_mutable(us_gen, g_us, u_snap0); su.refresh_base()
    jc.restore_mutable(jp_gen, g_jp, j_snap0); sj.refresh_base()
    s_pre = jc.LockstepSession(g_us, US_START, g_jp, us_pads, jp_pads_out=list(pre13), prev_jp_btn=pre13[-1].button, jp_gen=jp_gen)
    while s_pre.u_idx < u_ctrl0:
        s_pre.step_once()
    u_snap_c0 = jc.dump_mutable(us_gen, g_us)
    j_snap_c0 = jc.dump_mutable(jp_gen, g_jp)
    j_pads_c0 = list(s_pre.jp_pads)
    pb_c0 = s_pre.prev_jp_btn

    # Also build u_snap_as at WF ActSelect (u_as)
    while s_pre.u_idx < u_as:
        s_pre.step_once()
    u_snap_as = jc.dump_mutable(us_gen, g_us)

    # Step 1: Collect unique RNG seeds at WF ActSelect via small L6A1 perturbations!
    rng_py = random.Random(2026)
    seen_rngs = {}  # rng -> (cost_f, j_as_pads, j_as_snap, pb_as)
    # Include base
    seen_rngs[sess0.sj.rng] = (0, list(sess0.jp_pads), None, sess0.prev_jp_btn)

    ctrl_us = [x[0] for x in base_l6_u[:-15]]  # leave last 15f to enter painting cleanly
    for trial in range(450):
        jc.restore_mutable(us_gen, g_us, u_snap_c0); su.refresh_base()
        jc.restore_mutable(jp_gen, g_jp, j_snap_c0); sj.refresh_base()
        s = jc.LockstepSession(g_us, u_ctrl0, g_jp, us_pads, jp_pads_out=list(j_pads_c0), prev_jp_btn=pb_c0, jp_gen=jp_gen)
        # Pick 1..3 random perturbation spots in L6A1 (0..12 extra frames!)
        n_ev = rng_py.randint(1, 3)
        ev_us = sorted(rng_py.sample(ctrl_us, min(n_ev, len(ctrl_us))))
        evs = []
        for eu in ev_us:
            kind = rng_py.choice(["insert_z", "insert_wait", "insert_skid", "insert_cam", "insert_jump"])
            n_f = rng_py.randint(1, 4)
            sx = rng_py.choice([-127, -64, 0, 64, 127])
            sy = rng_py.choice([-127, -64, 0, 64, 127])
            evs.append((eu, kind, n_f, sx, sy))
        ev_i = 0
        entered = False
        while s.u_idx < u_as + 40:
            while ev_i < len(evs) and s.u_idx == evs[ev_i][0]:
                _, kind, n_f, sx, sy = evs[ev_i]
                ev_i += 1
                for _ in range(n_f):
                    if kind == "insert_z":
                        p = GamePad(0x2000, sx, sy)
                    elif kind == "insert_wait":
                        p = GamePad(0, 0, 0)
                    elif kind == "insert_skid":
                        p = GamePad(0, sx, sy)
                    elif kind == "insert_cam":
                        p = GamePad(rng_py.choice([0x0001, 0x0002, 0x0004, 0x0008]), sx, sy)
                    else:
                        p = GamePad(0x8000, sx, sy)
                    s._step_jp(p)
            s.step_once()
            if sj.level == 24 and sj.act_select:
                entered = True
                break
            if len(s.jp_pads) - base_as_len > 25:
                break
        if not entered:
            continue
        cost_f = len(s.jp_pads) - base_as_len
        if cost_f > 25:
            continue
        r = sj.rng
        if r not in seen_rngs or cost_f < seen_rngs[r][0]:
            seen_rngs[r] = (cost_f, list(s.jp_pads), jc.dump_mutable(jp_gen, g_jp), s.prev_jp_btn)

    print(f"Mined {len(seen_rngs)} distinct L6A1->WF RNG seeds (cost<=25f) in {time.time()-t0:.1f}s!", flush=True)

    # Step 2: Evaluate every distinct RNG seed through V014 LockstepSession!
    best_pass = None
    best_near = (0, 0, 999, None, None)  # (coins_at_1430, rc, cost_f, rng, pads)
    n_pass_438 = 0
    for r, (cost_f, j_as_pads, j_as_snap, pb_as) in sorted(seen_rngs.items(), key=lambda kv: kv[1][0]):
        if j_as_snap is None:
            continue
        jc.restore_mutable(us_gen, g_us, u_snap_as); su.refresh_base()
        jc.restore_mutable(jp_gen, g_jp, j_as_snap); sj.refresh_base()
        s2 = jc.LockstepSession(g_us, u_as, g_jp, us_pads, jp_pads_out=list(j_as_pads), prev_jp_btn=pb_as, jp_gen=jp_gen)
        aborted = False
        c_1430 = 0
        rc_1430 = 0
        pads_1430 = None
        while s2.u_idx < US_END:
            s2.step_once()
            rel = s2.u_idx - US_START
            if rel == 460 and su.pos_dist(sj) > 8.0:
                aborted = True; break
            if rel == 460:
                n_pass_438 += 1
            if rel == 1430:
                c_1430 = sj.coins
                rc_1430 = sj.red_coins
                if su.pos_dist(sj) < 15.0 and (c_1430, rc_1430, -cost_f) > (best_near[0], best_near[1], -best_near[2]):
                    best_near = (c_1430, rc_1430, cost_f, hex(r), list(s2.jp_pads))
            if rel == 1500 and sj.coins < 100:
                aborted = True; break
        if aborted:
            continue
        req_sb = jc.target_star_bits(us_cs0, su.course_stars)
        req_sf = jc.target_sf_bits(us_sf0, su.save_flags)
        ok = jc.check_jp_only_passed(v14, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 1)
        if not ok:
            for _ in range(45):
                if jc.check_jp_only_passed(v14, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 1):
                    ok = True; break
                s2._step_jp(jc.save_menu_mash_pad(sj, s2.prev_jp_btn))
        if ok:
            vf = len(s2.jp_pads) - PRE_LEN
            vd = vf - US_VISIT_LEN
            print(f"  >>> VERBATIM PASS!! rng=0x{r:04x} cost={cost_f:+d}f total={len(s2.jp_pads)}f vd={vd:+d}f SAVED={OLD_DELTA-vd:+d}f end_d={su.pos_dist(sj):.2f} <<<", flush=True)
            if best_pass is None or len(s2.jp_pads) < best_pass[0]:
                best_pass = (len(s2.jp_pads), vd, r, list(s2.jp_pads))
                if vd <= 25:
                    break

    print(f"Done in {time.time()-t0:.1f}s | passed rel=438: {n_pass_438}/{len(seen_rngs)} | best_near_at_1430=(c={best_near[0]}, rc={best_near[1]}, cost={best_near[2]}f, rng={best_near[3]})", flush=True)
    if best_pass is not None:
        tot, vd, r, fpads = best_pass
        tmp = os.path.join(OUT_ROOT, "_tmp_v014_rngpass.m64")
        jc.save_m64(tmp, hdr_jp, fpads)
        # Strict Frame-0 verify!
        h2, p2 = jc.load_m64(tmp)
        crc, cty = struct.unpack_from("<IH", h2, 0xE4)
        gv = jp_gen.create_game(); sv = jc.FastState(gv, jc.JP)
        for p in p2: gv.step_game(p)
        pref_ok = all((a.button,a.stick_x,a.stick_y)==(b.button,b.stick_x,b.stick_y) for a,b in zip(p2[:len(pre13)], pre13))
        ok = pref_ok and crc == 0x4EAA3D0E and cty == 0x004A and sv.stars == 17 and sv.course_stars[1] == 0x4F and sv.level == 6 and sv.area == 1
        print(f"FRAME-0 VERIFY: ok={ok} pref_ok={pref_ok} crc={hex(crc)} cty={hex(cty)} total={len(p2)}f vd={vd:+d}f saved={OLD_DELTA-vd:+d}f L{sv.level}A{sv.area} st={sv.stars} cs_wf={hex(sv.course_stars[1])} pos={[round(x,1) for x in sv.pos]} act={hex(sv.action)} rng=0x{sv.rng:04x}", flush=True)
        if ok:
            shutil.copy2(tmp, opt_path)
            print(f"SAVED {opt_path}!!", flush=True)
    elif best_near[4] is not None:
        # Save best_near_at_1430 so we see how close it got!
        jc.save_m64(os.path.join(OUT_ROOT, "_tmp_v014_near1430.m64"), hdr_jp, best_near[4])


if __name__ == "__main__":
    main()
