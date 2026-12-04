#!/usr/bin/env python3
"""Tight solver for V002 CCM 100c+S3 in Milestone 1 (targeting <= +50f total, <= +40f gameplay)."""
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as P
import jp_core as C
from splicer import SplicerPool, run_lockstep_eval
import chain_builder as CB
from sm64_binds import SM64GameGenerator, GamePad


def steer_toward(sj, tx, tz, btn=0, mag=127):
    mx, _, mz = sj.pos
    wyaw = math.atan2(tx - mx, tz - mz)
    cam_rad = sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
    a = wyaw - cam_rad
    sx = max(-127, min(127, int(round(mag * math.sin(a)))))
    sy = max(-127, min(127, int(round(-mag * math.cos(a)))))
    return GamePad(btn, sx, sy)


def find_nearest_coin_a2(sj):
    base = sj.base
    pool_a = C.JP["gObjectPool"]
    mx, my, mz = sj.pos
    best = None
    best_d = 1e18
    for i in range(240):
        off = pool_a + i * C.OBJECT_SIZE
        if C.read_i16(base, off + C.OBJ_activeFlags) == 0:
            continue
        if (C.read_u32(base, off + C.OBJ_oInteractType) & 16) == 0:
            continue
        x = C.read_f32(base, off + C.OBJ_oPosX)
        y = C.read_f32(base, off + C.OBJ_oPosY)
        z = C.read_f32(base, off + C.OBJ_oPosZ)
        if y > -4500.0:
            continue
        # Avoid getting sucked into exit door warp around (-7250, -5836, -7300+) if z < -6900
        d = math.sqrt((x - mx) ** 2 + (y - my) ** 2 + (z - mz) ** 2)
        if d < best_d:
            best_d = d
            best = (x, y, z)
    return best


def main():
    hdr, us_pads = C.load_m64(C.US_M64)
    visits, next_lvl, next_area = P.load_route()
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    cu = us_gen.create_game()
    cj = jp_gen.create_game()

    g_us, u_idx, g_jp, jp_pads = C.boot_us_and_jp(us_gen, jp_gen, us_pads)
    sess = C.LockstepSession(g_us, u_idx, g_jp, us_pads, jp_pads_out=jp_pads, prev_jp_btn=jp_pads[-1].button, jp_gen=jp_gen)
    records = []
    for vi in (0, 1):
        v = visits[vi]
        P.walk_hub_to_entry(sess, v["entry_frame"], v)
        us_cs0, us_sf0 = sess.su.course_stars, sess.su.save_flags
        jp_cs0, jp_sf0 = sess.sj.course_stars, sess.sj.save_flags
        u_target = v["exit_frame"] + 2
        sess.dialogs_synced.clear()
        while sess.u_idx < u_target:
            sess.step_once()
        txt_d = sum(d["delta"] for d in sess.dialogs_synced)
        records = P.commit_visit(hdr, records, vi, v, sess, us_cs0, us_sf0, jp_cs0, jp_sf0,
                                 next_lvl.get(v["exit_frame"]), next_area.get(v["exit_frame"]),
                                 "S1_lockstep", dialogs_delta=txt_d)

    v2 = visits[2]
    exp_next = next_lvl.get(v2["exit_frame"])
    exp_next_area = next_area.get(v2["exit_frame"])
    us_cs0, us_sf0 = sess.su.course_stars, sess.su.save_flags
    jp_cs0, jp_sf0 = sess.sj.course_stars, sess.sj.save_flags
    while sess.u_idx < 4395:
        sess.step_once()
    for b, x, y in [(0, 0, -127)] * 5 + [(0, 0, 127)] * 5:
        sess._step_jp(GamePad(b, x, y))
    sess.pd_gain = (0.45, 2.0, 65.0)
    while sess.u_idx < 4488:
        sess.step_once()
    sess.pd_gain = None
    while sess.u_idx < 4488 + 728:
        sess.step_once()

    u_entry = sess.u_idx
    u_target = v2["exit_frame"] + 2
    cur_uc = C.dump_mutable(us_gen, sess.g_us)
    cur_jc = C.dump_mutable(jp_gen, sess.g_jp)
    cur_ui = sess.u_idx
    cur_pb = sess.prev_jp_btn
    v2_sub = dict(v2)
    v2_sub["entry_frame"] = u_entry

    # Cache the post-hop state (u=6124, c=100) so bottom-room tuning is instant!
    cache_path = os.path.join(P.PACE33_DIR, "v002_c100_cache.json")
    import json
    if os.path.exists(cache_path):
        cdata = json.load(open(cache_path))
        cur_pre = [tuple(x) for x in cdata["cur_pre"]]
        cur_ui = int(cdata["cur_ui"])
        solved_pre = None
        print(f"Loaded cached V002 post-hop state: cur_ui={cur_ui} len(cur_pre)={len(cur_pre)}", flush=True)
    else:
        # Run S3 hops until pass (or up to 10 hops) using first_any_diff so coin diffs are caught immediately!
        ev = run_lockstep_eval(us_gen, jp_gen, cu, cj, cur_uc, cur_jc, cur_ui, u_target,
                               us_pads, v2_sub, exp_next, us_cs0, us_sf0, jp_cs0, jp_sf0,
                               prev_btn0=cur_pb, exp_next_area=exp_next_area)
        cur_pre = []
        solved_pre = None
        pool = SplicerPool(workers=4)
        try:
            for hop in range(10):
                if ev["passed"]:
                    solved_pre = cur_pre + ev["jp_tuples"]
                    print(f"hop={hop}: ALREADY PASSED! jp_len={len(solved_pre)}", flush=True)
                    break
                fd = ev["first_any_diff"] or ev["first_pos_diff"]
                if fd is None:
                    break
                d_u = fd["us_frame"]
                best_h = None
                best_snap = None
                for ts, W in (
                    (max(cur_ui, d_u - 14), 24),
                    (max(cur_ui, d_u - 16), 44),
                    (max(cur_ui, d_u - 28), 64),
                    (max(cur_ui, d_u - 10), 96),
                ):
                    if ts >= u_target - 8:
                        continue
                    u_sc, j_sc, u_si, j_mid, pb_si = CB.replay_prefix_and_snapshot(
                        us_gen, jp_gen, cu, cj, cur_uc, cur_jc, cur_ui, None, ts, us_pads, cur_pb
                    )
                    tb = 8.0 if (cur_ui >= 5950 or hop >= 3) else 3.5
                    gens = 22 if (cur_ui >= 5950 or hop >= 3) else 12
                    hres = pool.run_strategy3_hop(
                        us_gen, jp_gen, cu, cj, u_sc, j_sc, u_si, u_target, us_pads, v2_sub, exp_next,
                        us_cs0, us_sf0, jp_cs0, jp_sf0, pb_si,
                        window_len=W, pop_size=64, generations=gens,
                        seed=2 * 1000 + hop * 100 + W + (ts & 31), time_budget=tb,
                        exp_next_area=exp_next_area,
                    )
                    if hres["passed"]:
                        solved_pre = cur_pre + j_mid + hres["jp_tuples"]
                        print(f"hop={hop}: DIRECT S3 PASS! method={hres['method']} jp_len={len(solved_pre)}", flush=True)
                        break
                    if best_h is None or hres["best_loss"] < best_h["best_loss"]:
                        best_h = hres
                        best_snap = (u_sc, j_sc, u_si, j_mid, pb_si)
                    if hres["best_loss"] < 8.0 and hres["best_pd"] < 5.0:
                        break
                if solved_pre is not None:
                    break
                if best_h is None:
                    break
                u_sc, j_sc, u_si, j_mid, pb_si = best_snap
                u_rej = best_h["u_rejoin"]
                nuc, njc, nui, _, npb = CB.replay_prefix_and_snapshot(
                    us_gen, jp_gen, cu, cj, u_sc, j_sc, u_si, best_h["best_seq"], u_rej, us_pads, pb_si
                )
                best = None
                for pd_try in (None, (0.18, 1.0, 35.0), (0.30, 1.6, 50.0)):
                    et = run_lockstep_eval(
                        us_gen, jp_gen, cu, cj, nuc, njc, nui, u_target, us_pads, v2_sub, exp_next,
                        us_cs0, us_sf0, jp_cs0, jp_sf0, prev_btn0=npb,
                        pos_diff_thresh=18.0, pd_gain=pd_try, exp_next_area=exp_next_area,
                    )
                    if et["passed"]:
                        solved_pre = cur_pre + j_mid + best_h["best_seq"] + et["jp_tuples"]
                        print(f"hop={hop}: CHAINED S3 PASS (pd={pd_try})! jp_len={len(solved_pre)} end_d={et['end_dist']}", flush=True)
                        break
                    efd = et["first_any_diff"] or et["first_pos_diff"]
                    er = efd["rel_frame"] if efd else 9999
                    if best is None or (et["jp_coins"] >= 100, er, et["jp_coins"]) > (best[1]["jp_coins"] >= 100, best[0], best[1]["jp_coins"]):
                        best = (er, et, pd_try)
                if solved_pre is not None:
                    break
                er, et, pd_u = best
                print(f"hop={hop}: diff->{er} (u={u_entry+er}) c={et['jp_coins']}/{et['us_coins']} st={et['jp_stars']}/{et['us_stars']} loss={best_h['best_loss']:.1f} pd={best_h['best_pd']:.1f} pd_u={pd_u}", flush=True)
                if pd_u is not None and er > (u_rej - u_entry) + 35:
                    u_pd = min(u_target - 8, u_entry + er - 20)
                    C.restore_mutable(us_gen, cu, nuc)
                    C.restore_mutable(jp_gen, cj, njc)
                    ps = C.LockstepSession(cu, nui, cj, us_pads, jp_pads_out=[], prev_jp_btn=npb, jp_gen=jp_gen, pd_gain=pd_u)
                    while ps.u_idx < u_pd:
                        ps.step_once()
                    cur_uc = C.dump_mutable(us_gen, cu)
                    cur_jc = C.dump_mutable(jp_gen, cj)
                    cur_ui = ps.u_idx
                    cur_pre = cur_pre + j_mid + best_h["best_seq"] + C.pads_to_tuples(ps.jp_pads)
                    cur_pb = ps.prev_jp_btn
                    ev = run_lockstep_eval(
                        us_gen, jp_gen, cu, cj, cur_uc, cur_jc, cur_ui, u_target, us_pads, v2_sub, exp_next,
                        us_cs0, us_sf0, jp_cs0, jp_sf0, prev_btn0=cur_pb,
                        pos_diff_thresh=18.0, pd_gain=pd_u, exp_next_area=exp_next_area,
                    )
                else:
                    cur_uc, cur_jc, cur_ui = nuc, njc, nui
                    cur_pre = cur_pre + j_mid + best_h["best_seq"]
                    cur_pb = npb
                    ev = et
                # Stop as soon as cur_jc reaches 100 coins!
                C.restore_mutable(jp_gen, cj, cur_jc)
                if C.FastState(cj, C.JP).coins >= 100:
                    print(f"hop={hop}: REACHED 100 COINS at cur_ui={cur_ui}!", flush=True)
                    break
        finally:
            pool.close()
        if solved_pre is None:
            with open(cache_path, "w") as fp:
                json.dump({"cur_ui": cur_ui, "cur_pre": cur_pre}, fp)
            print(f"Saved V002 cache to {cache_path}", flush=True)

    if solved_pre is not None:
        for b, sx, sy in solved_pre:
            sess._step_jp(GamePad(b, sx, sy))
        while sess.u_idx < u_target:
            sess._step_us()
        sj = sess.sj
        print(f"FINAL V002 (S3 FULL): lvl={sj.level}/{exp_next} stars={sj.stars}/{sess.su.stars} coins={sj.coins} jp={len(sess.jp_pads)} us={sess.u_idx} cum_delta={len(sess.jp_pads)-sess.u_idx:+d}f", flush=True)
        if C.check_visit_passed(v2, sess.su, sj, us_cs0, us_sf0, jp_cs0, jp_sf0, expected_next_level=exp_next):
            P.commit_visit(hdr, records, 2, v2, sess, us_cs0, us_sf0, jp_cs0, jp_sf0, exp_next, exp_next_area, "S3_full_tight")
            return

    # Apply cur_pre to live sess and finish deterministically!
    for b, sx, sy in cur_pre:
        sess._step_jp(GamePad(b, sx, sy))
    while sess.u_idx < cur_ui:
        sess._step_us()

    sj = sess.sj
    print(f"After hops: u={sess.u_idx} jp={len(sess.jp_pads)} c={sj.coins} st={sj.stars} pos={[round(x,1) for x in sj.pos]}", flush=True)

    # Run lockstep with pd=(0.18, 1.0, 35.0) up to u=6065 (c=97, x=-6407 inside bottom room!)
    sess.pd_gain = (0.18, 1.0, 35.0)
    while sess.u_idx < 6065 and sj.level == 5:
        sess.step_once()
    sess.pd_gain = None
    print(f"At 6065: jp={len(sess.jp_pads)} c={sj.coins} st={sj.stars} act={hex(sj.action)} pos={[round(x,1) for x in sj.pos]}", flush=True)

    prev_btn = sess.prev_jp_btn
    penguin_done = False
    for f in range(1100):
        if sj.stars >= 4 and sj.level == exp_next and not sj.busy():
            break
        if sj.in_blocking_dialog() or sj.in_save_menu() or sj.act_select:
            if sj.dialog in (56, 57, 142):
                print(f"  [DLG f={f}] id={sj.dialog} state={sj.dialog_state}", flush=True)
            if sj.dialog == 56:
                penguin_done = True
            p = C.save_menu_mash_pad(sj, prev_btn)
        elif sj.action in (C.ACT_STAR_DANCE_NO_EXIT, C.ACT_STAR_DANCE_EXIT, C.ACT_READING_NPC_DIALOG, C.ACT_READING_AUTOMATIC_DIALOG) or (sj.time_stop & 0x08):
            if sj.dialog in (56, 57, 142) and f % 10 == 0:
                print(f"  [ACT-DLG f={f}] id={sj.dialog} act={hex(sj.action)}", flush=True)
            if sj.dialog == 56:
                penguin_done = True
            p = C.NEUTRAL_PAD
        elif sj.action == 0x800034b:
            p = GamePad(C.A_BTN if not (prev_btn & C.A_BTN) else 0, 0, 127)
        elif sj.stars < 3:
            if sj.coins < 100:
                ct = find_nearest_coin_a2(sj)
                if f < 20 or sj.pos[0] > -6350.0 or sj.pos[2] < -6300.0:
                    tx, tz = -6650.0, -5400.0
                    btn = 0
                elif ct is not None:
                    tx, ty, tz = ct
                    btn = C.A_BTN if (f >= 45 and sj.vel[2] < 12.0 and sj.action in (0x840452, 0x880456) and not (prev_btn & C.A_BTN)) else 0
                else:
                    tx, tz = -6460.0, -3000.0
                    btn = C.A_BTN if (f >= 45 and sj.vel[2] < 12.0 and sj.action in (0x840452, 0x880456) and not (prev_btn & C.A_BTN)) else 0
                p = steer_toward(sj, tx, tz, btn=btn)
            else:
                stars = [o for o in C.scan_jp_objects(sj, star_or_key_only=True) if o["pos"][1] < -4500.0]
                if stars:
                    tx, ty, tz = stars[0]["pos"]
                    d_s = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
                    if f % 20 == 0:
                        print(f"  100c star at {[round(x,1) for x in stars[0]['pos']]} mario={[round(x,1) for x in sj.pos]} d={d_s:.1f} act={hex(sj.action)}", flush=True)
                    # Hold A in air for max height; tap A immediately on any ground/slide frame when near star!
                    in_air = (sj.action & 0x00000800) != 0
                    if in_air:
                        btn = C.A_BTN if (d_s < 280 and ty > sj.pos[1] - 20) else 0
                    else:
                        btn = C.A_BTN if (d_s < 340 and ty > sj.pos[1] + 15 and not (prev_btn & C.A_BTN)) else 0
                    p = steer_toward(sj, tx, tz, btn=btn, mag=127 if d_s > 90 else 80)
                else:
                    p = C.NEUTRAL_PAD
        elif sj.stars == 3:
            if not penguin_done:
                # Dive/slide fast down to Big Penguin (-7256, -6816)!
                if sj.pos[2] > -5700.0:
                    tx, tz = -6460.0, -5950.0
                else:
                    tx, tz = -7256.0, -6816.0
                d_p = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
                btn = C.B_BTN if (d_p > 550 and sj.action == 0x04000440 and sj.fvel > 25.0 and not (prev_btn & C.B_BTN)) else 0
                p = steer_toward(sj, tx, tz, btn=btn, mag=127 if d_p > 120 else 65)
            else:
                stars = [o for o in C.scan_jp_objects(sj, star_or_key_only=True) if o["pos"][1] < -4500.0]
                if stars:
                    tx, ty, tz = stars[0]["pos"]
                    d_s = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
                    if f % 40 == 0:
                        print(f"  S3 star at {[round(x,1) for x in stars[0]['pos']]} mario={[round(x,1) for x in sj.pos]} d={d_s:.1f}", flush=True)
                    in_air = (sj.action & 0x00000800) != 0
                    btn = C.A_BTN if ((in_air and d_s < 260) or (not in_air and d_s < 300 and ty > sj.pos[1] + 15 and not (prev_btn & C.A_BTN))) else 0
                    p = steer_toward(sj, tx, tz, btn=btn, mag=127 if d_s > 120 else 65)
                else:
                    if f % 40 == 0:
                        all_st = C.scan_jp_objects(sj, star_or_key_only=True)
                        print(f"  no star < -4500; all_st={[(hex(o['bhv']), [round(x,1) for x in o['pos']]) for o in all_st]}", flush=True)
                    p = steer_toward(sj, -7249.0, -6815.0, mag=65)
        else:
            p = C.save_menu_mash_pad(sj, prev_btn)
        if (f < 60 and f % 10 == 0) or (f >= 60 and f % 100 == 0):
            print(f"  f={f:3d} lvl={sj.level} c={sj.coins} st={sj.stars} act={hex(sj.action)} pos={[round(x,1) for x in sj.pos]}", flush=True)
        sess._step_jp(p)
        prev_btn = p.button
        if sj.level == 6 and sj.stars < 4:
            print(f"  EARLY EXIT at f={f}! pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)}", flush=True)
            break

    while sess.u_idx < u_target:
        sess._step_us()

    print(f"FINAL V002: lvl={sj.level}/{exp_next} stars={sj.stars}/{sess.su.stars} coins={sj.coins} jp={len(sess.jp_pads)} us={sess.u_idx} delta={len(sess.jp_pads)-sess.u_idx:+d}f", flush=True)
    if sj.stars == 4 and sj.level == exp_next:
        P.commit_visit(hdr, records, 2, v2, sess, us_cs0, us_sf0, jp_cs0, jp_sf0, exp_next, exp_next_area, "S3_det_bottom")


if __name__ == "__main__":
    main()
