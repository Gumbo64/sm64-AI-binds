#!/usr/bin/env python3
"""14-Core Parallel Surgical Splicer, Micro-RNG Searcher, Direct Tail Optimizer, and Hub Bridge."""
import concurrent.futures
import math
import random
import time
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

# ---------------------------------------------------------------------------
# Worker-local globals (loaded ONCE per process!)
# ---------------------------------------------------------------------------
_W_US_GEN = None
_W_JP_GEN = None
_W_US_PADS = None
_W_CU = None
_W_CJ = None


def _init_worker():
    global _W_US_GEN, _W_JP_GEN, _W_US_PADS, _W_CU, _W_CJ
    _, _W_US_PADS = C.load_m64(C.US_M64)
    _W_US_GEN = SM64GameGenerator.from_file(C.US_ROM)
    _W_JP_GEN = SM64GameGenerator.from_file(C.JP_ROM)
    _W_CU = _W_US_GEN.create_game()
    _W_CJ = _W_JP_GEN.create_game()


# ---------------------------------------------------------------------------
# Helper: run Lockstep suffix and detect exact first divergence
# ---------------------------------------------------------------------------
def _finish_visit_tail(sess, visit, exp_next, req_sb, req_sf, jp_cs0, jp_sf0, max_extra=45):
    """If JP collected the target stars/flags (or is exiting), mash cleanly to expected_next_level."""
    sj = sess.sj
    if visit["level"] == 34:
        return
    if exp_next is not None and sj.level != exp_next:
        got_goal = (
            C.target_star_bits(jp_cs0, sj.course_stars) == req_sb
            and C.target_sf_bits(jp_sf0, sj.save_flags) == req_sf
        )
        if got_goal or sj.in_save_menu() or sj.in_blocking_dialog() or sj.busy():
            for _ in range(max_extra):
                p = C.save_menu_mash_pad(sj, sess.prev_jp_btn)
                sess._step_jp(p)
                if sj.level == exp_next and not sj.busy():
                    break


def run_lockstep_eval(us_gen, jp_gen, cu, cj, u_chunks, j_chunks, u_idx0, u_target,
                      us_pads, visit, exp_next, us_cs0, us_sf0, jp_cs0, jp_sf0,
                      prefix_tuples=None, prev_btn0=0, max_hub_dist=None, pos_diff_thresh=2.5, pd_gain=None,
                      exp_next_area=None):
    """Replay optional prefix_tuples on JP (while stepping US appropriately? No: prefix is applied BEFORE lockstep OR in place),
    then run LockstepSession from u_idx0 to u_target.
    Returns dict with passed, jp_tuples, delta, end_dist, first_diff, progress_rel, etc.
    """
    C.restore_mutable(us_gen, cu, u_chunks)
    C.restore_mutable(jp_gen, cj, j_chunks)
    su = C.FastState(cu, C.US)
    sj = C.FastState(cj, C.JP)
    req_sb = None

    jp_out = []
    prev_btn = prev_btn0
    if prefix_tuples:
        for (b, sx, sy) in prefix_tuples:
            pad = GamePad(b, sx, sy)
            cj.step_game(pad)
            jp_out.append(pad)
            prev_btn = b

    sess = C.LockstepSession(cu, u_idx0, cj, us_pads, jp_pads_out=jp_out, prev_jp_btn=prev_btn, jp_gen=jp_gen, pd_gain=pd_gain)
    su, sj = sess.su, sess.sj

    u_entry = visit["entry_frame"]
    first_pos_diff = None
    first_coin_diff = None
    first_any_diff = None
    init_coin_gap = su.coins - sj.coins
    init_rc_gap = su.red_coins - sj.red_coins
    coin_lag_streak = 0
    ts_lag_streak = 0

    while sess.u_idx < u_target:
        sess.step_once()
        rel = sess.u_idx - u_entry
        if rel > 3 and not su.busy() and not sj.busy() and su.level == visit["level"] and sj.level == visit["level"]:
            in_dlg_freeze = (
                su.action in C.DIALOG_ACTS
                or sj.action in C.DIALOG_ACTS
                or su.in_blocking_dialog()
                or sj.in_blocking_dialog()
                or (su.time_stop & 0x0A) != 0
                or (sj.time_stop & 0x0A) != 0
            )
            d = su.pos_dist(sj) if su.area == sj.area else 9999.0
            eff_thresh = max(pos_diff_thresh, 45.0) if (pos_diff_thresh >= 10.0 and abs(su.fvel) > 75.0) else pos_diff_thresh
            act_diff = (su.action != sj.action and not in_dlg_freeze)
            if (su.coins - sj.coins) > init_coin_gap or (su.red_coins - sj.red_coins) > init_rc_gap:
                coin_lag_streak += 1
            else:
                coin_lag_streak = 0
            if (su.time_stop & 0x08) != (sj.time_stop & 0x08):
                ts_lag_streak += 1
            else:
                ts_lag_streak = 0
            # Only flag persistent coin deficit (6+ frames) or persistent mstop mismatch (12+ frames)!
            coin_diff = (coin_lag_streak >= 6)
            ts_diff = (ts_lag_streak >= 12)
            cap_diff = ((su.flags & 0x0E) != (sj.flags & 0x0E))
            if first_pos_diff is None and not in_dlg_freeze and (d > eff_thresh or act_diff or cap_diff or su.area != sj.area):
                first_pos_diff = {
                    "us_frame": sess.u_idx,
                    "rel_frame": rel,
                    "jp_idx": len(sess.jp_pads),
                    "dist": round(d, 2),
                    "us_act": hex(su.action),
                    "jp_act": hex(sj.action),
                    "us_area": su.area,
                    "jp_area": sj.area,
                    "us_coins": su.coins,
                    "jp_coins": sj.coins,
                    "us_rc": su.red_coins,
                    "jp_rc": sj.red_coins,
                }
            if first_coin_diff is None and coin_diff:
                first_coin_diff = {
                    "us_frame": sess.u_idx,
                    "rel_frame": rel,
                    "jp_idx": len(sess.jp_pads),
                    "dist": round(d, 2),
                    "us_coins": su.coins,
                    "jp_coins": sj.coins,
                    "us_rc": su.red_coins,
                    "jp_rc": sj.red_coins,
                }
            if first_any_diff is None and ((not in_dlg_freeze and (d > eff_thresh or act_diff or cap_diff or su.area != sj.area)) or coin_diff or ts_diff):
                first_any_diff = {
                    "us_frame": sess.u_idx,
                    "rel_frame": rel,
                    "jp_idx": len(sess.jp_pads),
                    "dist": round(d, 2),
                    "kind": "pos" if (not in_dlg_freeze and (d > eff_thresh or act_diff or su.area != sj.area)) else ("coin" if coin_diff else "ts"),
                    "us_area": su.area,
                    "jp_area": sj.area,
                    "us_coins": su.coins,
                    "jp_coins": sj.coins,
                    "us_rc": su.red_coins,
                    "jp_rc": sj.red_coins,
                }

    req_sb = C.target_star_bits(us_cs0, su.course_stars)
    req_sf = C.target_sf_bits(us_sf0, su.save_flags)
    _finish_visit_tail(sess, visit, exp_next, req_sb, req_sf, jp_cs0, jp_sf0, max_extra=45)

    passed = C.check_visit_passed(
        visit, su, sj, us_cs0, us_sf0, jp_cs0, jp_sf0,
        expected_next_level=exp_next, max_hub_dist=max_hub_dist,
        expected_next_area=exp_next_area,
    )
    end_dist = su.pos_dist(sj) if su.level == sj.level else 99999.0
    return {
        "passed": passed,
        "jp_tuples": C.pads_to_tuples(sess.jp_pads),
        "jp_len": len(sess.jp_pads),
        "us_len": sess.u_idx - u_idx0,
        "end_dist": round(end_dist, 2),
        "jp_stars": sj.stars,
        "us_stars": su.stars,
        "jp_level": sj.level,
        "us_level": su.level,
        "jp_coins": sj.coins,
        "us_coins": su.coins,
        "first_pos_diff": first_pos_diff,
        "first_coin_diff": first_coin_diff,
        "first_any_diff": first_any_diff,
        "dialogs_synced": sess.dialogs_synced,
        "a_to_b_swaps": sess.a_to_b_swaps,
    }


# ---------------------------------------------------------------------------
# Strategy 2A/2B Worker: Wait / Hub-RNG / Pre-Diff Micro-Nudge batch
# ---------------------------------------------------------------------------
def _worker_batch_prefix_trials(job):
    """Test a batch of candidate prefix input modifications from a checkpoint, then Lockstep to u_target.
    Each candidate in job['candidates'] is:
      {'id': ..., 'mode': 'wait'|'replace_prefix', 'wait': w, 'prefix': [(b,sx,sy), ...], 'u_skip': k}
    """
    u_chunks = job["u_chunks"]
    j_chunks = job["j_chunks"]
    u_idx0 = job["u_idx0"]
    u_target = job["u_target"]
    visit = job["visit"]
    exp_next = job["exp_next"]
    exp_next_area = job.get("exp_next_area")
    us_cs0 = job["us_cs0"]
    us_sf0 = job["us_sf0"]
    jp_cs0 = job["jp_cs0"]
    jp_sf0 = job["jp_sf0"]
    prev_btn0 = job["prev_btn0"]
    max_hub_dist = job.get("max_hub_dist", None)

    best_pass = None
    best_progress = None

    for cand in job["candidates"]:
        C.restore_mutable(_W_US_GEN, _W_CU, u_chunks)
        C.restore_mutable(_W_JP_GEN, _W_CJ, j_chunks)
        jp_out = []
        prev_btn = prev_btn0

        mode = cand["mode"]
        u_cur = u_idx0

        if mode == "wait":
            w = cand["wait"]
            btn_seq = cand.get("wait_pads")
            for k in range(w):
                if btn_seq is not None:
                    b, sx, sy = btn_seq[k]
                    p = GamePad(b, sx, sy)
                else:
                    p = C.NEUTRAL_PAD
                _W_CJ.step_game(p)
                jp_out.append(p)
                prev_btn = p.button
        elif mode == "dust_shuffle":
            # Walk out & back in Castle ACT_IDLE to generate real dust-particle RNG seeds,
            # then use PD-tracked Lockstep through the hub back into visit["level"], then pure Lockstep inside!
            for (b, sx, sy) in cand["dust_seq"]:
                p = GamePad(b, sx, sy)
                _W_CJ.step_game(p)
                jp_out.append(p)
                prev_btn = b
            u_entry = visit["entry_frame"]
            if u_cur < u_entry:
                hsess = C.LockstepSession(
                    _W_CU, u_cur, _W_CJ, _W_US_PADS,
                    jp_pads_out=jp_out, prev_jp_btn=prev_btn, jp_gen=_W_JP_GEN,
                    pd_gain=(0.45, 2.0, 65.0),
                )
                while hsess.u_idx < u_entry:
                    hsess.step_once()
                u_cur = hsess.u_idx
                prev_btn = hsess.prev_jp_btn
        elif mode == "replace":
            # Step US by u_skip frames, step JP by cand['jp_prefix'] frames, then Lockstep!
            u_skip = cand["u_skip"]
            for _ in range(u_skip):
                if u_cur < len(_W_US_PADS):
                    _W_CU.step_game(_W_US_PADS[u_cur])
                    u_cur += 1
            for (b, sx, sy) in cand["jp_prefix"]:
                p = GamePad(b, sx, sy)
                _W_CJ.step_game(p)
                jp_out.append(p)
                prev_btn = b

        sess = C.LockstepSession(
            _W_CU, u_cur, _W_CJ, _W_US_PADS,
            jp_pads_out=jp_out, prev_jp_btn=prev_btn, jp_gen=_W_JP_GEN,
            pd_gain=cand.get("pd_gain"),
        )
        su, sj = sess.su, sess.sj

        # Check early bailout: if still in hub and supposed to enter visit, make sure we entered!
        u_entry = visit["entry_frame"]
        first_diff_rel = None
        entered_lvl = (sj.level == visit["level"])
        while sess.u_idx < u_target:
            sess.step_once()
            if sj.level == visit["level"]:
                entered_lvl = True
            rel = sess.u_idx - u_entry
            if rel > 3 and first_diff_rel is None and not su.busy() and not sj.busy() and su.level == visit["level"]:
                if sj.level != visit["level"] or su.pos_dist(sj) > 3.0:
                    first_diff_rel = rel

        req_sb = C.target_star_bits(us_cs0, su.course_stars)
        req_sf = C.target_sf_bits(us_sf0, su.save_flags)
        _finish_visit_tail(sess, visit, exp_next, req_sb, req_sf, jp_cs0, jp_sf0, max_extra=45)

        passed = C.check_visit_passed(
            visit, su, sj, us_cs0, us_sf0, jp_cs0, jp_sf0,
            expected_next_level=exp_next, max_hub_dist=max_hub_dist,
            expected_next_area=exp_next_area,
        )
        end_dist = su.pos_dist(sj) if su.level == sj.level else 99999.0

        if passed:
            score_key = (len(sess.jp_pads), end_dist)
            if best_pass is None or score_key < best_pass["score_key"]:
                best_pass = {
                    "score_key": score_key,
                    "cand_id": cand["id"],
                    "jp_tuples": C.pads_to_tuples(sess.jp_pads),
                    "jp_len": len(sess.jp_pads),
                    "end_dist": round(end_dist, 2),
                }
        elif entered_lvl:
            prog_rel = first_diff_rel if first_diff_rel is not None else (u_target - u_entry)
            got_stars = bin(int.from_bytes(C.target_star_bits(jp_cs0, sj.course_stars), "little")).count("1")
            pkey = (got_stars, prog_rel, -cand.get("wait", 0), -end_dist)
            if best_progress is None or pkey > best_progress["pkey"]:
                best_progress = {
                    "pkey": pkey,
                    "cand_id": cand["id"],
                    "cand": cand,
                    "prog_rel": prog_rel,
                    "got_stars": got_stars,
                    "end_dist": round(end_dist, 2),
                }

    return {"best_pass": best_pass, "best_progress": best_progress}


# ---------------------------------------------------------------------------
# Strategy 3 Worker: Local Re-Convergence Splice Evaluator
# ---------------------------------------------------------------------------
def _worker_eval_splice_batch(job):
    """Evaluate a batch of candidate local input sequences from (u_chunks, j_chunks)
    trying to match US target state at u_rejoin.
    """
    j_chunks = job["j_chunks"]
    us_goal = job["us_goal"]  # dict: pos, vel, yaw, action, coins, rc, stars, level, area
    visit = job["visit"]
    exp_next = job["exp_next"]
    exp_next_area = job.get("exp_next_area")
    req_sb = job["req_sb"]
    req_sf = job["req_sf"]
    jp_cs0 = job["jp_cs0"]
    jp_sf0 = job["jp_sf0"]

    gx, gy, gz = us_goal["pos"]
    gvx, gvy, gvz = us_goal["vel"]
    gyaw = us_goal["yaw"]
    gcam = us_goal.get("lakitu_yaw", 0)
    gfvel = us_goal.get("fvel", 0.0)
    gact = us_goal["action"]
    gas = us_goal.get("action_state", 0)
    gcoins = us_goal["coins"]
    grc = us_goal["rc"]
    gstars = us_goal["stars"]
    glvl = us_goal["level"]
    garea = us_goal["area"]

    results = []
    want_mstop = (us_goal.get("time_stop", 0) & 0x08) != 0
    want_held_ever = us_goal.get("want_held_ever", False)
    for cid, seq in job["candidates"]:
        C.restore_mutable(_W_JP_GEN, _W_CJ, j_chunks)
        sj = C.FastState(_W_CJ, C.JP)
        early_win = False
        ever_held = (sj.held_obj != 0)
        actual_len = 0

        for idx, (b, sx, sy) in enumerate(seq):
            _W_CJ.step_game(GamePad(b, sx, sy))
            actual_len = idx + 1
            if sj.held_obj != 0:
                ever_held = True
            if C.check_jp_only_passed(visit, sj, req_sb, req_sf, jp_cs0, jp_sf0, exp_next, expected_next_area=exp_next_area):
                early_win = True
                break
            if want_mstop and (sj.time_stop & 0x08) != 0 and sj.coins >= gcoins and sj.red_coins >= grc:
                # Hit the star-spawn cutscene cleanly! Stop here so Lockstep syncs mstop exit!
                break

        px, py, pz = sj.pos
        vx, vy, vz = sj.vel
        pd = math.sqrt((px - gx) ** 2 + (py - gy) ** 2 + (pz - gz) ** 2)
        vd = math.sqrt((vx - gvx) ** 2 + (vy - gvy) ** 2 + (vz - gvz) ** 2)
        yd = abs(C.angle_diff_u16(sj.yaw, gyaw))
        cd = abs(C.angle_diff_u16(sj.lakitu_yaw, gcam))

        pd_w = 0.25 if (gcoins >= 100 and (us_goal.get("time_stop", 0) & 0x08)) else 1.0
        loss = pd_w * pd + 5.0 * vd + 2.5 * abs(sj.fvel - gfvel) + 0.008 * yd + 0.003 * cd
        if sj.action != gact:
            loss += 45.0
        elif sj.action_state != gas:
            loss += 15.0
        if sj.coins < gcoins:
            loss += 600.0 * (gcoins - sj.coins)
        if sj.red_coins < grc:
            loss += 800.0 * (grc - sj.red_coins)
        if sj.stars < gstars:
            loss += 1500.0 * (gstars - sj.stars)
        if (sj.held_obj != 0) != us_goal.get("held", False):
            loss += 1200.0
        elif want_held_ever and not ever_held:
            loss += 1200.0
        req_caps = us_goal.get("cap_flags", 0)
        if req_caps and (sj.flags & req_caps) != req_caps:
            loss += 2000.0
        if sj.level != glvl:
            loss += 8000.0
        elif sj.area != garea:
            loss += 4000.0
        if sj.health < 0x100:
            loss += 10000.0
        loss += 0.25 * abs(actual_len - job["base_len"])
        max_extra_len = job.get("max_extra_len")
        if max_extra_len is not None and actual_len > job["base_len"] + max_extra_len:
            loss += 80.0 * (actual_len - (job["base_len"] + max_extra_len))

        if early_win:
            loss = -10000.0 + actual_len

        results.append({
            "cid": cid,
            "loss": loss,
            "pd": pd,
            "vd": vd,
            "early_win": early_win,
            "actual_len": actual_len,
            "coins": sj.coins,
            "rc": sj.red_coins,
            "stars": sj.stars,
            "action": sj.action,
        })
    return results


# ---------------------------------------------------------------------------
# Strategy 4 Worker: Direct Tail-to-Star-and-Exit Optimizer
# ---------------------------------------------------------------------------
def _find_nearest_coin(sj, red_only=False):
    """Scan JP gObjectPool for nearest active coin (weighting blue coins val=5 3x closer!)."""
    base = sj.base
    pool = C.JP["gObjectPool"]
    mx, my, mz = sj.pos
    best = None
    best_score = 1e18
    for i in range(240):
        off = pool + i * C.OBJECT_SIZE
        if C.read_i16(base, off + C.OBJ_activeFlags) == 0:
            continue
        it = C.read_u32(base, off + C.OBJ_oInteractType)
        if (it & 16) == 0:
            continue
        val = C.read_i32(base, off + 384)  # oDamageOrCoinValue
        if red_only and val != 2:
            continue
        x = C.read_f32(base, off + C.OBJ_oPosX)
        y = C.read_f32(base, off + C.OBJ_oPosY)
        z = C.read_f32(base, off + C.OBJ_oPosZ)
        d = math.sqrt((x - mx) ** 2 + (y - my) ** 2 + (z - mz) ** 2)
        if d > 3500.0:
            continue
        w = 0.35 if val == 5 else (0.55 if val == 2 else 1.0)
        sc = d * w
        if sc < best_score:
            best_score = sc
            best = (x, y, z)
    return best


def _worker_eval_tail_batch(job):
    """Evaluate a batch of candidate input sequences directly trying to collect target star/flags
    and exit cleanly to exp_next!
    """
    j_chunks = job["j_chunks"]
    visit = job["visit"]
    exp_next = job["exp_next"]
    exp_next_area = job.get("exp_next_area")
    req_sb = job["req_sb"]
    req_sf = job["req_sf"]
    jp_cs0 = job["jp_cs0"]
    jp_sf0 = job["jp_sf0"]
    fallback_target = job["fallback_target"]  # (tx, ty, tz)
    target_bhvs = job.get("target_bhvs")  # optional set of behavior addrs
    need_coins = job.get("need_coins", 0)
    need_rc = job.get("need_rc", 0)

    global _W_CJ
    results = []
    for cid, seq in job["candidates"]:
        trapped = False
        try:
            C.restore_mutable(_W_JP_GEN, _W_CJ, j_chunks)
        except Exception:
            _W_CJ = _W_JP_GEN.create_game()
            C.restore_mutable(_W_JP_GEN, _W_CJ, j_chunks)
        sj = C.FastState(_W_CJ, C.JP)
        min_dist = 1e9
        got_goal = False
        goal_frame = -1
        passed = False
        jp_out_len = 0
        extra_pads = []
        max_coins = sj.coins
        max_rc = sj.red_coins
        prev_btn = 0

        for idx, (b, sx, sy) in enumerate(seq):
            # Auto-mash blocking dialogs & save menus WITHOUT consuming movement frames from seq!
            dlg_guard = 0
            while (sj.in_blocking_dialog() or sj.in_save_menu()) and dlg_guard < 160:
                mp = C.save_menu_mash_pad(sj, prev_btn)
                try:
                    _W_CJ.step_game(mp)
                except Exception:
                    trapped = True
                    _W_CJ = _W_JP_GEN.create_game()
                    break
                extra_pads.append((mp.button, mp.stick_x, mp.stick_y))
                prev_btn = mp.button
                jp_out_len += 1
                dlg_guard += 1
                if C.check_jp_only_passed(visit, sj, req_sb, req_sf, jp_cs0, jp_sf0, exp_next, expected_next_area=exp_next_area) and not sj.busy():
                    passed = True
                    break
            if passed or trapped:
                break
            if b == -1:
                # 3-Priority Dynamic Camera-Relative Homing:
                #   1. Uncollected red coin (if need_rc > sj.red_coins)
                #   2. Nearest coin / blue coin (if need_coins > sj.coins)
                #   3. Live spawned star/key (or fallback_target)
                tx, ty, tz = fallback_target
                coin_tgt = None
                if need_rc > sj.red_coins:
                    coin_tgt = _find_nearest_coin(sj, red_only=True)
                if coin_tgt is None and need_coins > sj.coins:
                    coin_tgt = _find_nearest_coin(sj, red_only=False)
                if coin_tgt is not None:
                    tx, ty, tz = coin_tgt
                else:
                    objs = C.scan_jp_objects(sj, behaviors=target_bhvs) if target_bhvs is not None else C.scan_jp_objects(sj, star_or_key_only=True)
                    # Prefer spawned stars/keys, or static stars closest to fallback_target (ignore irrelevant already-collected stars!)
                    if objs:
                        spawned = [o for o in objs if o["bhv"] in (C.JP_BHV_STAR_SPAWN_COORDS, C.JP_BHV_SPAWNED_STAR, C.JP_BHV_SPAWNED_STAR_NO_EXIT, C.JP_BHV_BOWSER_KEY, C.JP_BHV_GRAND_STAR)]
                        cand_objs = spawned if spawned else objs
                        fx, fy, fz = fallback_target
                        best_o = min(cand_objs, key=lambda o: (o["pos"][0] - fx) ** 2 + (o["pos"][1] - fy) ** 2 + (o["pos"][2] - fz) ** 2)
                        if spawned or math.sqrt((best_o["pos"][0] - fx) ** 2 + (best_o["pos"][1] - fy) ** 2 + (best_o["pos"][2] - fz) ** 2) < 1200.0:
                            tx, ty, tz = best_o["pos"]
                px, py, pz = sj.pos
                d_tgt = math.sqrt((tx - px) ** 2 + (ty - py) ** 2 + (tz - pz) ** 2)
                target_yaw = math.atan2(tx - px, tz - pz)
                cam_yaw = sj.lakitu_yaw * math.pi / 32768.0
                rel_ang = target_yaw - (cam_yaw + math.pi)
                # Optional angle offset encoded in sy (degrees)
                rel_ang += math.radians(sy)
                dsx = clamp_stick(-math.sin(rel_ang) * 127)
                dsy = clamp_stick(math.cos(rel_ang) * 127)
                db = sx
                # If holding an object (e.g. baby penguin / MIPS / boss), don't accidentally drop it far from target;
                # drop it once close (<280u) to deliver!
                if sj.held_obj != 0:
                    if d_tgt > 340.0:
                        db = db & ~C.B_BTN
                    else:
                        # Close to delivery target (e.g. Tuxie's Mother): gently set down with neutral stick + B!
                        dsx, dsy = 0, 0
                        db = C.B_BTN if (idx & 1) == 0 else 0
                p = GamePad(db, dsx, dsy)
                b, sx, sy = db, dsx, dsy
            else:
                p = GamePad(b, sx, sy)
            try:
                _W_CJ.step_game(p)
            except Exception:
                trapped = True
                _W_CJ = _W_JP_GEN.create_game()
                break
            extra_pads.append((b, sx, sy))
            prev_btn = b
            jp_out_len += 1

            if sj.coins > max_coins:
                max_coins = sj.coins
            if sj.red_coins > max_rc:
                max_rc = sj.red_coins

            # Check goal
            sb_ok = C.target_star_bits(jp_cs0, sj.course_stars) == req_sb
            sf_ok = C.target_sf_bits(jp_sf0, sj.save_flags) == req_sf
            if sb_ok and sf_ok:
                if not got_goal:
                    got_goal = True
                    goal_frame = jp_out_len
                if C.check_jp_only_passed(visit, sj, req_sb, req_sf, jp_cs0, jp_sf0, exp_next, expected_next_area=exp_next_area):
                    passed = True
                    break
                # Once goal collected, auto-mash until we exit to exp_next!
                for _ in range(180):
                    mp = C.save_menu_mash_pad(sj, prev_btn)
                    try:
                        _W_CJ.step_game(mp)
                    except Exception:
                        trapped = True
                        _W_CJ = _W_JP_GEN.create_game()
                        break
                    extra_pads.append((mp.button, mp.stick_x, mp.stick_y))
                    prev_btn = mp.button
                    jp_out_len += 1
                    if C.check_jp_only_passed(visit, sj, req_sb, req_sf, jp_cs0, jp_sf0, exp_next, expected_next_area=exp_next_area) and not sj.busy():
                        passed = True
                        break
                break

            # Track distance to live star/key or fallback target every 4 frames
            if (idx & 3) == 0 or idx == len(seq) - 1:
                tx, ty, tz = fallback_target
                if target_bhvs is not None:
                    objs = C.scan_jp_objects(sj, behaviors=target_bhvs)
                else:
                    objs = C.scan_jp_objects(sj, star_or_key_only=True)
                if objs:
                    # Pick closest active star/key object
                    px, py, pz = sj.pos
                    best_o = min(objs, key=lambda o: (o["pos"][0] - px) ** 2 + (o["pos"][1] - py) ** 2 + (o["pos"][2] - pz) ** 2)
                    tx, ty, tz = best_o["pos"]
                px, py, pz = sj.pos
                d = math.sqrt((px - tx) ** 2 + (py - ty) ** 2 + (pz - tz) ** 2)
                if d < min_dist:
                    min_dist = d

        # Score
        if trapped:
            loss = 1e8
        elif passed:
            loss = -100000.0 + jp_out_len
        elif got_goal:
            loss = -50000.0 + goal_frame
        else:
            px, py, pz = sj.pos
            tx, ty, tz = fallback_target
            objs = C.scan_jp_objects(sj, behaviors=target_bhvs) if target_bhvs is not None else C.scan_jp_objects(sj, star_or_key_only=True)
            if objs:
                best_o = min(objs, key=lambda o: (o["pos"][0] - px) ** 2 + (o["pos"][1] - py) ** 2 + (o["pos"][2] - pz) ** 2)
                tx, ty, tz = best_o["pos"]
            end_d = math.sqrt((px - tx) ** 2 + (py - ty) ** 2 + (pz - tz) ** 2)
            stars_got = bin(int.from_bytes(C.target_star_bits(jp_cs0, sj.course_stars), "little")).count("1")
            spawned_bonus = 8000.0 if any(o["bhv"] in (C.JP_BHV_SPAWNED_STAR, C.JP_BHV_SPAWNED_STAR_NO_EXIT, C.JP_BHV_BOWSER_KEY) for o in objs) else 0.0
            loss = 0.6 * min_dist + 0.4 * end_d - 18000.0 * stars_got - spawned_bonus
            if need_coins > max_coins:
                loss += 350.0 * (need_coins - max_coins)
            if need_rc > max_rc:
                loss += 500.0 * (need_rc - max_rc)
            if sj.health < 0x100:
                loss += 15000.0
            if sj.level != visit["level"]:
                loss += 20000.0

        results.append({
            "cid": cid,
            "loss": loss,
            "min_dist": round(min_dist, 1),
            "passed": passed,
            "got_goal": got_goal,
            "jp_len": jp_out_len,
            "seq": extra_pads if passed else None,
        })
    return results


# ---------------------------------------------------------------------------
# Strategy 6 Worker: Hub Re-Alignment Bridge (reach next visit entry cleanly!)
# ---------------------------------------------------------------------------
def _worker_eval_hub_batch(job):
    """Evaluate hub input sequences from post-Visit-i Castle state to either:
      (a) match US trajectory at hub rejoin frame, OR
      (b) directly enter target_level (and act_select -> target_act)!
    """
    j_chunks = job["j_chunks"]
    target_level = job["target_level"]
    target_act = job["target_act"]
    us_goal = job["us_goal"]  # pos, vel, yaw, level, area at hub rejoin OR painting entry
    gx, gy, gz = us_goal["pos"]
    gvx, gvy, gvz = us_goal["vel"]

    results = []
    for cid, seq in job["candidates"]:
        C.restore_mutable(_W_JP_GEN, _W_CJ, j_chunks)
        sj = C.FastState(_W_CJ, C.JP)
        entered = False
        enter_len = 0
        out_seq = []
        prev_btn = 0
        min_d = 1e9

        for idx, (b, sx, sy) in enumerate(seq):
            if sj.act_select:
                # Choose target_act if needed (for act=1 just press A!)
                p = GamePad(C.A_BTN if not (prev_btn & C.A_BTN) else 0, 0, 0)
                b, sx, sy = p.button, p.stick_x, p.stick_y
            elif sj.in_blocking_dialog():
                p = C.dialog_mash_pad(sj, prev_btn)
                b, sx, sy = p.button, p.stick_x, p.stick_y
            elif sj.in_save_menu():
                p = C.save_menu_mash_pad(sj, prev_btn)
                b, sx, sy = p.button, p.stick_x, p.stick_y
            else:
                p = GamePad(b, sx, sy)
            _W_CJ.step_game(p)
            out_seq.append((b, sx, sy))
            prev_btn = b

            if sj.level == target_level and (target_act == 0 or sj.act == target_act):
                entered = True
                enter_len = len(out_seq)
                break
            px, py, pz = sj.pos
            d = math.sqrt((px - gx) ** 2 + (py - gy) ** 2 + (pz - gz) ** 2)
            if d < min_d:
                min_d = d

        px, py, pz = sj.pos
        vx, vy, vz = sj.vel
        pd = math.sqrt((px - gx) ** 2 + (py - gy) ** 2 + (pz - gz) ** 2)
        vd = math.sqrt((vx - gvx) ** 2 + (vy - gvy) ** 2 + (vz - gvz) ** 2)
        if entered:
            loss = -50000.0 + enter_len
        else:
            loss = pd + 2.0 * vd + 0.2 * min_d
            if sj.level != us_goal["level"]:
                loss += 10000.0
        results.append({
            "cid": cid,
            "loss": loss,
            "pd": round(pd, 2),
            "entered": entered,
            "seq": out_seq if entered else None,
        })
    return results


# ---------------------------------------------------------------------------
# Area-Warp Bridge Worker (when JP missed a chimney/pipe/door/igloo/volcano warp!)
# ---------------------------------------------------------------------------
def _worker_eval_area_warp_batch(job):
    j_chunks = job["j_chunks"]
    target_level = job["target_level"]
    target_area = job["target_area"]
    wx, wy, wz = job["warp_pos"]

    results = []
    for cid, seq in job["candidates"]:
        C.restore_mutable(_W_JP_GEN, _W_CJ, j_chunks)
        sj = C.FastState(_W_CJ, C.JP)
        reached = False
        reach_len = 0
        min_d = 1e9
        out_seq = []
        for idx, (b, sx, sy) in enumerate(seq):
            if b == -1:
                # Special sentinel: dynamic camera-relative steering toward warp_pos!
                px, py, pz = sj.pos
                target_yaw = math.atan2(wx - px, wz - pz)
                cam_yaw = sj.lakitu_yaw * math.pi / 32768.0
                rel_ang = target_yaw - (cam_yaw + math.pi) + math.radians(sy)
                dsx = clamp_stick(-math.sin(rel_ang) * 127)
                dsy = clamp_stick(math.cos(rel_ang) * 127)
                db = sx  # button encoded in sx!
                p = GamePad(db, dsx, dsy)
                out_seq.append((db, dsx, dsy))
            else:
                p = GamePad(b, sx, sy)
                out_seq.append((b, sx, sy))
            _W_CJ.step_game(p)
            if sj.level == target_level and sj.area == target_area:
                reached = True
                reach_len = len(out_seq)
                break
            px, py, pz = sj.pos
            d = math.sqrt((px - wx) ** 2 + (py - wy) ** 2 + (pz - wz) ** 2)
            if d < min_d:
                min_d = d
        px, py, pz = sj.pos
        end_d = math.sqrt((px - wx) ** 2 + (py - wy) ** 2 + (pz - wz) ** 2)
        loss = (-50000.0 + reach_len) if reached else (0.5 * min_d + 0.5 * end_d + (15000.0 if sj.level != target_level else 0.0))
        results.append({
            "cid": cid,
            "loss": loss,
            "reached": reached,
            "reach_len": reach_len,
            "seq": out_seq if reached else None,
        })
    return results


# ---------------------------------------------------------------------------
# Mutation helpers
# ---------------------------------------------------------------------------
def clamp_stick(v):
    return max(-128, min(127, int(round(v))))


def mutate_seq(rng, base_seq, intensity=1.0, allow_len_change=True, steer_vec=None):
    """Create a mutated copy of a [(btn, sx, sy), ...] sequence."""
    seq = list(base_seq)
    n = len(seq)
    if n == 0:
        return seq

    n_ops = rng.choices([1, 2, 3, 4], weights=[40, 35, 18, 7])[0]
    for _ in range(n_ops):
        op = rng.random()
        if op < 0.45:
            # Smooth stick perturbation over [a, b)
            span = rng.randint(1, min(14, max(1, n // 3)))
            a = rng.randint(0, max(0, n - span))
            dx = rng.gauss(0, 28 * intensity)
            dy = rng.gauss(0, 28 * intensity)
            for i in range(a, a + span):
                b, sx, sy = seq[i]
                if b == -1:
                    seq[i] = (-1, sx, max(-90, min(90, int(round(sy + dx * 0.6)))))
                else:
                    seq[i] = (b, clamp_stick(sx + dx), clamp_stick(sy + dy))
        elif op < 0.65:
            # Replace stick over short window with fresh strong direction
            span = rng.randint(1, min(10, max(1, n // 4)))
            a = rng.randint(0, max(0, n - span))
            if steer_vec is not None and rng.random() < 0.5:
                ang = math.atan2(steer_vec[1], steer_vec[0]) + rng.gauss(0, 0.55)
                mag = rng.uniform(50, 127)
                nsx, nsy = clamp_stick(math.cos(ang) * mag), clamp_stick(math.sin(ang) * mag)
            else:
                nsx = rng.randint(-128, 127)
                nsy = rng.randint(-128, 127)
            for i in range(a, a + span):
                b, sx0, sy0 = seq[i]
                if b == -1:
                    seq[i] = (-1, sx0, rng.randint(-60, 60))
                else:
                    seq[i] = (b, nsx, nsy)
        elif op < 0.82:
            # Button flip / shift
            i = rng.randint(0, n - 1)
            btn_choice = rng.choice([C.A_BTN, C.B_BTN, C.Z_TRIG, C.L_CBUTTONS, C.R_CBUTTONS])
            span = rng.randint(1, min(4, n - i))
            turn_on = rng.random() < 0.5
            for k in range(i, i + span):
                b, sx, sy = seq[k]
                if b == -1:
                    nb = (sx | btn_choice) if turn_on else (sx & ~btn_choice)
                    seq[k] = (-1, nb, sy)
                else:
                    nb = (b | btn_choice) if turn_on else (b & ~btn_choice)
                    seq[k] = (nb, sx, sy)
        elif allow_len_change and n >= 6:
            if rng.random() < 0.55:
                # Insert 1-2 frames (duplicate or neutral)
                pos = rng.randint(0, n - 1)
                cnt = rng.choice([1, 1, 2])
                fill = seq[pos] if rng.random() < 0.6 else (0, 0, 0)
                for _ in range(cnt):
                    seq.insert(pos, fill)
                n = len(seq)
            else:
                # Delete 1-2 frames
                cnt = rng.choice([1, 1, 2])
                if n - cnt >= 4:
                    pos = rng.randint(0, n - cnt)
                    del seq[pos:pos + cnt]
                    n = len(seq)
        else:
            # Single-frame stick jitter
            i = rng.randint(0, n - 1)
            b, sx, sy = seq[i]
            if b == -1:
                seq[i] = (-1, sx, max(-90, min(90, int(round(sy + rng.gauss(0, 20 * intensity))))))
            else:
                seq[i] = (b, clamp_stick(sx + rng.gauss(0, 45 * intensity)), clamp_stick(sy + rng.gauss(0, 45 * intensity)))
    return seq


def crossover_seq(rng, s1, s2):
    if len(s1) < 4 or len(s2) < 4:
        return list(s1)
    cut1 = rng.randint(1, len(s1) - 2)
    cut2 = min(len(s2) - 1, max(1, int(round(cut1 * len(s2) / len(s1)))))
    return list(s1[:cut1]) + list(s2[cut2:])


# ---------------------------------------------------------------------------
# Main Parallel Splicer Engine
# ---------------------------------------------------------------------------
class SplicerPool:
    def __init__(self, workers=4):
        self.workers = workers
        self.pool = concurrent.futures.ProcessPoolExecutor(
            max_workers=workers, initializer=_init_worker
        )

    def close(self):
        self.pool.shutdown(wait=True)

    def _split_batches(self, items):
        nw = self.workers
        batches = [[] for _ in range(nw)]
        for i, it in enumerate(items):
            batches[i % nw].append(it)
        return [b for b in batches if b]

    # -----------------------------------------------------------------------
    # Strategy 2: Entry Wait + Zero-Frame Hub RNG + Pre-Diff Micro-Nudge
    # -----------------------------------------------------------------------
    def run_strategy2_waits_and_rng(
        self, u_chunks, j_chunks, u_idx0, u_target, visit, exp_next,
        us_cs0, us_sf0, jp_cs0, jp_sf0, prev_btn0,
        max_wait=48, include_hub_rng=True, max_hub_dist=None, exp_next_area=None,
    ):
        cands = []
        # 2A: Pure waits 1..max_wait
        for w in range(1, max_wait + 1):
            cands.append({"id": f"wait_{w}f", "mode": "wait", "wait": w})

        # 2B: Zero-frame / tiny-frame Hub micro-RNG perturbations + Castle Walk-Dust RNG Shuffler!
        if include_hub_rng:
            tap_btns = [C.L_CBUTTONS, C.R_CBUTTONS, C.U_CBUTTONS, C.D_CBUTTONS, C.L_TRIG, C.R_TRIG]
            for idx_b, tb in enumerate(tap_btns):
                for w in (1, 2, 4):
                    seq = [(tb, 0, 0)] + [(0, 0, 0)] * (w - 1)
                    cands.append({"id": f"tap{idx_b}_w{w}", "mode": "wait", "wait": w, "wait_pads": seq})
            # Castle Walk-Dust RNG Shuffler: walk out `steps` frames & back -> real dust particles advance gRandomSeed16!
            if u_idx0 < visit["entry_frame"] - 20:
                dirs = [(0, 127), (127, 0), (-127, 0), (0, -127)]
                for steps in range(2, 24):
                    for di, (sx, sy) in enumerate(dirs):
                        dseq = [(0, sx, sy)] * steps + [(0, -sx, -sy)] * (steps + 2) + [(0, 0, 0)] * 8
                        cands.append({"id": f"dust_s{steps}_d{di}", "mode": "dust_shuffle", "wait": len(dseq), "dust_seq": dseq})

        batches = self._split_batches(cands)
        jobs = [{
            "u_chunks": u_chunks, "j_chunks": j_chunks,
            "u_idx0": u_idx0, "u_target": u_target,
            "visit": visit, "exp_next": exp_next, "exp_next_area": exp_next_area,
            "us_cs0": us_cs0, "us_sf0": us_sf0,
            "jp_cs0": jp_cs0, "jp_sf0": jp_sf0,
            "prev_btn0": prev_btn0, "max_hub_dist": max_hub_dist,
            "candidates": b,
        } for b in batches]

        best_pass = None
        best_prog = None
        for res in self.pool.map(_worker_batch_prefix_trials, jobs):
            bp = res["best_pass"]
            if bp is not None:
                if best_pass is None or bp["score_key"] < best_pass["score_key"]:
                    best_pass = bp
            bg = res["best_progress"]
            if bg is not None:
                if best_prog is None or bg["pkey"] > best_prog["pkey"]:
                    best_prog = bg
        return best_pass, best_prog

    def run_strategy2c_micro_nudges(
        self, u_chunks, j_chunks, u_idx0, u_target, us_pads, visit, exp_next,
        us_cs0, us_sf0, jp_cs0, jp_sf0, prev_btn0, window_len=24, n_cands=112, seed=42, max_hub_dist=None,
        exp_next_area=None,
    ):
        """Try n_cands tiny in-level perturbations over [u_idx0 .. u_idx0 + window_len] then full Lockstep."""
        rng = random.Random(seed)
        u_skip = min(window_len, max(4, u_target - u_idx0 - 2))
        base = C.pads_to_tuples(us_pads[u_idx0:u_idx0 + u_skip])
        cands = []
        # Deterministic 1-frame insert/delete/button taps first
        for pos in range(0, u_skip, max(1, u_skip // 8)):
            s_ins = list(base); s_ins.insert(pos, base[pos])
            cands.append({"id": f"ins_{pos}", "mode": "replace", "u_skip": u_skip, "jp_prefix": s_ins})
            if len(base) > 4:
                s_del = list(base); del s_del[pos]
                cands.append({"id": f"del_{pos}", "mode": "replace", "u_skip": u_skip, "jp_prefix": s_del})
            for tb in (C.L_CBUTTONS, C.R_CBUTTONS, C.L_TRIG):
                s_tap = list(base)
                b0, sx0, sy0 = s_tap[pos]
                s_tap[pos] = (b0 | tb, sx0, sy0)
                cands.append({"id": f"ctap_{pos}_{tb}", "mode": "replace", "u_skip": u_skip, "jp_prefix": s_tap})

        # Random micro-stick nudges
        for k in range(n_cands):
            inten = 0.25 if k < n_cands // 3 else (0.6 if k < 2 * n_cands // 3 else 1.2)
            m = mutate_seq(rng, base, intensity=inten, allow_len_change=(k % 3 == 0))
            cands.append({"id": f"nudge_{k}", "mode": "replace", "u_skip": u_skip, "jp_prefix": m})

        batches = self._split_batches(cands)
        jobs = [{
            "u_chunks": u_chunks, "j_chunks": j_chunks,
            "u_idx0": u_idx0, "u_target": u_target,
            "visit": visit, "exp_next": exp_next, "exp_next_area": exp_next_area,
            "us_cs0": us_cs0, "us_sf0": us_sf0,
            "jp_cs0": jp_cs0, "jp_sf0": jp_sf0,
            "prev_btn0": prev_btn0, "max_hub_dist": max_hub_dist,
            "candidates": b,
        } for b in batches]

        best_pass = None
        best_prog = None
        for res in self.pool.map(_worker_batch_prefix_trials, jobs):
            bp = res["best_pass"]
            if bp is not None:
                if best_pass is None or bp["score_key"] < best_pass["score_key"]:
                    best_pass = bp
            bg = res["best_progress"]
            if bg is not None:
                if best_prog is None or bg["pkey"] > best_prog["pkey"]:
                    best_prog = bg
        return best_pass, best_prog

    # -----------------------------------------------------------------------
    # Strategy 3: Surgical Local Re-Convergence Splicer (single hop)
    # -----------------------------------------------------------------------
    def run_strategy3_hop(
        self, us_gen, jp_gen, cu_local, cj_local,
        u_chunks, j_chunks, u_idx0, u_target, us_pads, visit, exp_next,
        us_cs0, us_sf0, jp_cs0, jp_sf0, prev_btn0,
        window_len=60, pop_size=56, generations=14, seed=100, time_budget=15.0, max_hub_dist=None,
        exp_next_area=None, max_extra_len=None,
    ):
        """Evolve a local splice over W frames to match US state at u_idx0 + W,
        periodically testing full Lockstep suffix replay on the top 14 elites!
        Returns dict: {passed, jp_tuples (if passed), best_prefix_tuples, best_u_rejoin, best_pd, best_loss}.
        """
        t_start = time.time()
        rng = random.Random(seed)
        W = min(window_len, max(12, u_target - u_idx0 - 4))
        u_rejoin = u_idx0 + W

        # Compute exact US target state at u_rejoin
        C.restore_mutable(us_gen, cu_local, u_chunks)
        su_g = C.FastState(cu_local, C.US)
        hit_mstop_at = None
        want_held_ever = (su_g.held_obj != 0)
        for k in range(u_idx0, u_rejoin):
            cu_local.step_game(us_pads[k])
            if su_g.held_obj != 0:
                want_held_ever = True
            if hit_mstop_at is None and (su_g.time_stop & 0x08) != 0:
                hit_mstop_at = k + 1
                break
        if hit_mstop_at is not None:
            u_rejoin = hit_mstop_at
            W = u_rejoin - u_idx0
        us_goal = {
            "pos": su_g.pos, "vel": su_g.vel, "yaw": su_g.yaw,
            "lakitu_yaw": su_g.lakitu_yaw, "fvel": su_g.fvel,
            "action": su_g.action, "action_state": su_g.action_state,
            "time_stop": su_g.time_stop, "held": (su_g.held_obj != 0),
            "want_held_ever": want_held_ever,
            "cap_flags": (su_g.flags & 0x0E),
            "coins": su_g.coins, "rc": su_g.red_coins,
            "stars": su_g.stars, "level": su_g.level, "area": su_g.area,
        }
        # Compute req_sb / req_sf at u_target
        for k in range(u_rejoin, u_target):
            cu_local.step_game(us_pads[k])
        req_sb = C.target_star_bits(us_cs0, su_g.course_stars)
        req_sf = C.target_sf_bits(us_sf0, su_g.save_flags)

        pad_extra = 12 if (us_goal.get("time_stop", 0) & 0x08) else 0
        base_seq = C.pads_to_tuples(us_pads[u_idx0:min(len(us_pads), u_rejoin + pad_extra)])
        pop = [list(base_seq)]
        # Seed closed-loop PD-tracked Lockstep rollouts over [u_idx0 .. u_rejoin] for smooth gap closing!
        for pd_seed in ((0.18, 0.9, 40.0), (0.35, 1.6, 65.0), (0.60, 2.5, 95.0)):
            C.restore_mutable(us_gen, cu_local, u_chunks)
            C.restore_mutable(jp_gen, cj_local, j_chunks)
            ps = C.LockstepSession(cu_local, u_idx0, cj_local, us_pads, jp_pads_out=[], prev_jp_btn=prev_btn0, jp_gen=jp_gen, pd_gain=pd_seed)
            while ps.u_idx < u_rejoin and len(ps.jp_pads) < W + 24:
                ps.step_once()
            if ps.jp_pads:
                pop.append(C.pads_to_tuples(ps.jp_pads))
        # Seed smooth constant stick-offset biases across first half of window!
        half_w = max(4, min(14, len(base_seq) // 2))
        for dx, dy in ((35, 0), (-35, 0), (0, 35), (0, -35), (30, 30), (-30, 30), (30, -30), (-30, -30)):
            s = list(base_seq)
            for idx in range(half_w):
                b, sx, sy = s[idx]
                s[idx] = (b, max(-127, min(127, sx + dx)), max(-127, min(127, sy + dy)))
            pop.append(s)
        # Seed diverse initial population (including +/-1..5 frame timing shifts!)
        for shift in (-3, -2, -1, 1, 2, 3, 4, 5):
            if shift < 0 and len(base_seq) + shift >= 8:
                s = list(base_seq)
                for _ in range(-shift):
                    del s[rng.randint(0, min(len(s) - 1, 25))]
                pop.append(s)
            elif shift > 0:
                s = list(base_seq)
                for _ in range(shift):
                    pos = rng.randint(0, min(len(s) - 1, 25))
                    s.insert(pos, s[pos])
                pop.append(s)
        while len(pop) < pop_size:
            inten = 0.4 if len(pop) < pop_size // 2 else 1.1
            pop.append(mutate_seq(rng, base_seq, intensity=inten, allow_len_change=True))

        best_overall = None
        elites = []

        for gen in range(generations):
            if time.time() - t_start > time_budget:
                break
            indexed = list(enumerate(pop))
            batches = self._split_batches(indexed)
            jobs = [{
                "j_chunks": j_chunks, "us_goal": us_goal, "base_len": W,
                "max_extra_len": max_extra_len,
                "visit": visit, "exp_next": exp_next, "exp_next_area": exp_next_area,
                "req_sb": req_sb, "req_sf": req_sf,
                "jp_cs0": jp_cs0, "jp_sf0": jp_sf0,
                "candidates": b,
            } for b in batches]

            scores = []
            for res_list in self.pool.map(_worker_eval_splice_batch, jobs):
                scores.extend(res_list)
            scores.sort(key=lambda r: r["loss"])

            # Early win inside the window?
            if scores[0]["early_win"]:
                win_seq = pop[scores[0]["cid"]][:scores[0]["actual_len"]]
                return {
                    "passed": True,
                    "method": f"splice_early_W{W}_g{gen}",
                    "jp_tuples": win_seq,
                    "end_dist": 0.0,
                }

            top_k = scores[:14]
            elites = [pop[r["cid"]][:r["actual_len"]] for r in top_k]
            if best_overall is None or top_k[0]["loss"] < best_overall["loss"]:
                best_overall = {
                    "loss": top_k[0]["loss"],
                    "pd": top_k[0]["pd"],
                    "seq": list(elites[0]),
                    "u_rejoin": u_rejoin,
                }

            # Every 3rd generation (or final gen, or whenever pd < 25), test FULL Lockstep suffix on top 14 elites!
            should_verify = (gen == generations - 1) or (gen % 3 == 2) or (top_k[0]["pd"] < 25.0) or (time.time() - t_start > time_budget * 0.85)
            if should_verify:
                verify_cands = []
                for i in range(len(elites)):
                    verify_cands.append({"id": f"e{i}_g{gen}", "mode": "replace", "u_skip": W, "jp_prefix": elites[i], "pd_gain": None})
                    if i < 7:
                        verify_cands.append({"id": f"e{i}_g{gen}_pd", "mode": "replace", "u_skip": W, "jp_prefix": elites[i], "pd_gain": (0.25, 1.5, 45.0)})
                        verify_cands.append({"id": f"e{i}_g{gen}_pd2", "mode": "replace", "u_skip": W, "jp_prefix": elites[i], "pd_gain": (0.14, 0.8, 30.0)})
                vbatches = self._split_batches(verify_cands)
                vjobs = [{
                    "u_chunks": u_chunks, "j_chunks": j_chunks,
                    "u_idx0": u_idx0, "u_target": u_target,
                    "visit": visit, "exp_next": exp_next, "exp_next_area": exp_next_area,
                    "us_cs0": us_cs0, "us_sf0": us_sf0,
                    "jp_cs0": jp_cs0, "jp_sf0": jp_sf0,
                    "prev_btn0": prev_btn0, "max_hub_dist": max_hub_dist,
                    "candidates": b,
                } for b in vbatches]
                best_pass = None
                for vres in self.pool.map(_worker_batch_prefix_trials, vjobs):
                    bp = vres["best_pass"]
                    if bp is not None:
                        if best_pass is None or bp["score_key"] < best_pass["score_key"]:
                            best_pass = bp
                if best_pass is not None:
                    return {
                        "passed": True,
                        "method": f"splice_W{W}_g{gen}_{best_pass['cand_id']}",
                        "jp_tuples": best_pass["jp_tuples"],
                        "end_dist": best_pass["end_dist"],
                    }

            # Breed next generation
            next_pop = [list(e) for e in elites[:8]]
            anneal = max(0.25, 1.0 - 0.65 * (gen / max(1, generations - 1)))
            while len(next_pop) < pop_size:
                if rng.random() < 0.25 and len(elites) >= 2:
                    p1, p2 = rng.sample(elites[:8], 2)
                    child = mutate_seq(rng, crossover_seq(rng, p1, p2), intensity=0.5 * anneal)
                else:
                    parent = rng.choice(elites[:10])
                    inten = (0.35 if rng.random() < 0.5 else 1.0) * anneal
                    child = mutate_seq(rng, parent, intensity=inten)
                next_pop.append(child)
            pop = next_pop

        return {
            "passed": False,
            "best_seq": best_overall["seq"] if best_overall else base_seq,
            "best_pd": best_overall["pd"] if best_overall else 9999.0,
            "best_loss": best_overall["loss"] if best_overall else 1e9,
            "u_rejoin": u_rejoin,
        }

    # -----------------------------------------------------------------------
    # Strategy 4: Direct Tail-to-Star-and-Exit Optimizer
    # -----------------------------------------------------------------------
    def run_strategy4_direct_tail(
        self, j_chunks, base_tail_tuples, visit, exp_next,
        req_sb, req_sf, jp_cs0, jp_sf0, fallback_target,
        target_bhvs=None, need_coins=0, need_rc=0,
        pop_size=56, generations=22, seed=777, time_budget=25.0, exp_next_area=None,
    ):
        t_start = time.time()
        rng = random.Random(seed)
        base = list(base_tail_tuples)
        if len(base) < 60:
            base = base + [(0, 0, 0)] * (120 - len(base))

        # Seed population: original tail + dynamic camera-relative homing + action templates
        pop = [list(base)]
        n_b = len(base)
        # Dynamic camera-relative homing macros toward live target (with varied jump/dive/B-talk patterns & angle offsets)
        for ang_off in (0, -15, 15, -35, 35):
            pop.append([(-1, 0, ang_off) for _ in range(n_b)])
            pop.append([(-1, C.A_BTN if (k % 18 in (0, 1, 2)) else 0, ang_off) for k in range(n_b)])
            pop.append([(-1, C.B_BTN if (k % 14 == 0) else (C.A_BTN if (k % 14 == 5) else 0), ang_off) for k in range(n_b)])
        # Also splice US prefix (first 25%, 50%, 75%) + dynamic homing tail!
        for frac in (0.25, 0.5, 0.75):
            k0 = int(n_b * frac)
            pop.append(list(base[:k0]) + [(-1, C.A_BTN if (k % 16 in (0, 1)) else 0, 0) for k in range(n_b - k0)])
            pop.append(list(base[:k0]) + [(-1, C.B_BTN if (k % 12 == 0) else 0, 0) for k in range(n_b - k0)])
        while len(pop) < pop_size:
            pop.append(mutate_seq(rng, base, intensity=1.4, allow_len_change=False))

        best_min_dist = 1e9
        for gen in range(generations):
            if time.time() - t_start > time_budget:
                break
            indexed = list(enumerate(pop))
            batches = self._split_batches(indexed)
            jobs = [{
                "j_chunks": j_chunks, "visit": visit, "exp_next": exp_next, "exp_next_area": exp_next_area,
                "req_sb": req_sb, "req_sf": req_sf,
                "jp_cs0": jp_cs0, "jp_sf0": jp_sf0,
                "fallback_target": fallback_target,
                "target_bhvs": target_bhvs,
                "need_coins": need_coins, "need_rc": need_rc,
                "candidates": b,
            } for b in batches]

            scores = []
            for rlist in self.pool.map(_worker_eval_tail_batch, jobs):
                scores.extend(rlist)
            scores.sort(key=lambda r: r["loss"])

            if scores[0]["passed"]:
                return {
                    "passed": True,
                    "method": f"direct_tail_g{gen}",
                    "jp_tuples": scores[0]["seq"],
                }

            best_min_dist = min(best_min_dist, scores[0]["min_dist"])
            elites = [pop[r["cid"]] for r in scores[:12]]
            next_pop = [list(e) for e in elites[:6]]
            anneal = max(0.3, 1.0 - 0.55 * (gen / max(1, generations - 1)))
            while len(next_pop) < pop_size:
                if rng.random() < 0.25 and len(elites) >= 2:
                    p1, p2 = rng.sample(elites[:8], 2)
                    child = mutate_seq(rng, crossover_seq(rng, p1, p2), intensity=0.8 * anneal, allow_len_change=False)
                else:
                    parent = rng.choice(elites[:10])
                    child = mutate_seq(rng, parent, intensity=1.1 * anneal, allow_len_change=False)
                next_pop.append(child)
            pop = next_pop

        return {"passed": False, "best_min_dist": best_min_dist}

    # -----------------------------------------------------------------------
    # Strategy 6: Castle Hub Re-Alignment Bridge
    # -----------------------------------------------------------------------
    def run_strategy6_hub_bridge(
        self, j_chunks, base_hub_tuples, target_level, target_act, us_goal,
        pop_size=56, generations=16, seed=314, time_budget=18.0,
    ):
        t_start = time.time()
        rng = random.Random(seed)
        base = list(base_hub_tuples) + [(0, 0, 0)] * 40
        pop = [list(base)]
        while len(pop) < pop_size:
            inten = 0.5 if len(pop) < pop_size // 2 else 1.3
            pop.append(mutate_seq(rng, base, intensity=inten, allow_len_change=True))

        for gen in range(generations):
            if time.time() - t_start > time_budget:
                break
            indexed = list(enumerate(pop))
            batches = self._split_batches(indexed)
            jobs = [{
                "j_chunks": j_chunks,
                "target_level": target_level,
                "target_act": target_act,
                "us_goal": us_goal,
                "candidates": b,
            } for b in batches]

            scores = []
            for rlist in self.pool.map(_worker_eval_hub_batch, jobs):
                scores.extend(rlist)
            scores.sort(key=lambda r: r["loss"])

            if scores[0]["entered"]:
                return {
                    "passed": True,
                    "method": f"hub_bridge_g{gen}",
                    "jp_tuples": scores[0]["seq"],
                }

            elites = [pop[r["cid"]] for r in scores[:12]]
            next_pop = [list(e) for e in elites[:6]]
            anneal = max(0.3, 1.0 - 0.55 * (gen / max(1, generations - 1)))
            while len(next_pop) < pop_size:
                parent = rng.choice(elites[:10])
                next_pop.append(mutate_seq(rng, parent, intensity=0.9 * anneal, allow_len_change=True))
            pop = next_pop

        return {"passed": False}

    # -----------------------------------------------------------------------
    # Area-Warp Bridge: steer JP into an area warp (chimney/pipe/door/igloo/etc.)
    # -----------------------------------------------------------------------
    def run_area_warp_bridge(
        self, j_chunks, target_level, target_area, warp_pos, max_frames=95,
        pop_size=56, generations=10, seed=555, time_budget=8.0,
    ):
        t_start = time.time()
        rng = random.Random(seed)
        pop = []
        # Seed diverse camera-relative homing macros toward warp_pos!
        for j_period in (0, 12, 20, 30):
            for ang_off in (0, -15, 15, -30, 30):
                seq = []
                for k in range(max_frames):
                    btn = C.A_BTN if (j_period > 0 and (k % j_period in (2, 3))) else 0
                    seq.append((-1, btn, ang_off))
                pop.append(seq)
        # Also dive / ground-pound / B-kick variants
        for gp_k in (8, 16, 24, 32):
            pop.append([(-1, C.Z_TRIG if k >= gp_k else (C.A_BTN if k in (2, 3) else 0), 0) for k in range(max_frames)])
        while len(pop) < pop_size:
            pop.append(mutate_seq(rng, rng.choice(pop[:20]), intensity=1.0, allow_len_change=False))

        for gen in range(generations):
            if time.time() - t_start > time_budget:
                break
            indexed = list(enumerate(pop))
            batches = self._split_batches(indexed)
            jobs = [{
                "j_chunks": j_chunks,
                "target_level": target_level,
                "target_area": target_area,
                "warp_pos": warp_pos,
                "candidates": b,
            } for b in batches]
            scores = []
            for rlist in self.pool.map(_worker_eval_area_warp_batch, jobs):
                scores.extend(rlist)
            scores.sort(key=lambda r: r["loss"])
            if scores[0]["reached"]:
                return {"reached": True, "jp_tuples": scores[0]["seq"], "reach_len": scores[0]["reach_len"]}
            elites = [pop[r["cid"]] for r in scores[:12]]
            next_pop = [list(e) for e in elites[:6]]
            while len(next_pop) < pop_size:
                next_pop.append(mutate_seq(rng, rng.choice(elites[:10]), intensity=0.9, allow_len_change=False))
            pop = next_pop
        return {"reached": False}
