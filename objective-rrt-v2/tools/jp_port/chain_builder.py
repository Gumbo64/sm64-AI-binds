#!/usr/bin/env python3
"""Checkpointed 14-Core Continuous Power-On JP 120-Star Chain Builder & Surgical Repair Pipeline."""
import argparse
import json
import math
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C
from splicer import SplicerPool, run_lockstep_eval

RUST_BIN = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/target/release/jp_visit_opt"


def dump_full_bin(jp_gen, cj, j_chunks, path):
    C.restore_mutable(jp_gen, cj, j_chunks)
    mem = cj.memory.data_ptr(cj.store)
    sz = cj.memory.data_len(cj.store)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fp:
        fp.write(bytes(mem[:sz]))
    return sz


def build_rust_bundle(us_gen, cu, u_chunks, u_idx0, u_target, us_pads, visit, exp_next, fpd, bin_path, sz, bundle_path):
    """Build an exact jp_visit_opt --mode splice bundle JSON from live US state."""
    C.restore_mutable(us_gen, cu, u_chunks)
    su = C.FastState(cu, C.US)
    traj = []
    inputs = []
    for k in range(u_idx0, u_target):
        p = us_pads[k]
        inputs.append([int(p.button), int(p.stick_x), int(p.stick_y)])
        cu.step_game(p)
        x, y, z = su.pos
        vx, vy, vz = su.vel
        traj.append([
            k + 1, int(su.level), int(su.area),
            round(x, 2), round(y, 2), round(z, 2),
            round(vx, 2), round(vy, 2), round(vz, 2),
            int(su.yaw), int(su.action),
            int(su.coins), int(su.red_coins), int(su.stars), int(su.save_flags),
        ])
    bundle = {
        "visit_idx": visit["visit_idx"],
        "level": visit["level"],
        "level_name": visit["level_name"],
        "act": visit["act"],
        "entry_frame": u_idx0,
        "exit_frame": u_target - 1,
        "frame_budget": u_target - u_idx0,
        "stars_before": visit["stars_before"],
        "stars_after": visit["stars_after"],
        "stars_collected": visit.get("stars_collected", []),
        "dialogs": visit.get("dialogs", []),
        "expected_next_level": exp_next,
        "root_cause": "continuous_chain_fallback",
        "stage1_first_diff": fpd,
        "jp_savestate_bin": bin_path,
        "jp_savestate_mem_len": sz,
        "us_traj_fields": [
            "frame", "level", "area", "x", "y", "z", "vx", "vy", "vz",
            "yaw", "action", "coins", "red_coins", "stars", "save_flags",
        ],
        "us_trajectory": traj,
        "us_inputs": inputs,
    }
    with open(bundle_path, "w") as fp:
        json.dump(bundle, fp)
    return bundle_path


def run_rust_visit_opt(jp_gen, cj, j_chunks, visit, exp_next, exp_next_area, req_sb, req_sf, jp_cs0, jp_sf0, cmd, out_path, timeout_sec=60):
    """Run native 14-thread Rust jp_visit_opt and strictly verify returned pads on JP WASM engine."""
    if not os.path.exists(RUST_BIN):
        return False, None, "binary_missing"
    if os.path.exists(out_path):
        try:
            os.remove(out_path)
        except OSError:
            pass
    env = dict(os.environ)
    env["OBRRT_RH"] = "1"
    try:
        proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=timeout_sec)
    except subprocess.TimeoutExpired:
        return False, None, "timeout"
    if not os.path.exists(out_path):
        return False, None, f"no_out_rc{proc.returncode}"
    try:
        data = json.load(open(out_path))
    except Exception as e:
        return False, None, f"bad_json:{e}"
    if not data.get("ok") or not data.get("pads"):
        return False, None, "ok_false"
    jp_tuples = [(int(p[0]), int(p[1]), int(p[2])) for p in data["pads"]]
    # Strictly verify on JP WASM engine from exact j_chunks!
    C.restore_mutable(jp_gen, cj, j_chunks)
    sj = C.FastState(cj, C.JP)
    prev_btn = 0
    for (b, sx, sy) in jp_tuples:
        cj.step_game(GamePad(b, sx, sy))
        prev_btn = b
    # If Rust exited slightly early (still busy/save menu), mash cleanly up to 20f
    if exp_next is not None and (sj.level != exp_next or sj.busy()):
        for _ in range(20):
            if sj.level == exp_next and not sj.busy():
                break
            mp = C.save_menu_mash_pad(sj, prev_btn) if (sj.in_save_menu() or sj.in_blocking_dialog() or sj.busy()) else C.NEUTRAL_PAD
            cj.step_game(mp)
            jp_tuples.append((mp.button, mp.stick_x, mp.stick_y))
            prev_btn = mp.button
    ok = C.check_jp_only_passed(visit, sj, req_sb, req_sf, jp_cs0, jp_sf0, exp_next)
    if ok and exp_next_area is not None and exp_next is not None and sj.level == exp_next and sj.area != exp_next_area:
        ok = False
    return ok, jp_tuples if ok else None, ("ok" if ok else f"verify_fail_lvl{sj.level}_a{sj.area}_st{sj.stars}")


def solve_v018_king_bobomb(us_gen, jp_gen, cu, cj, u_entry_chunks, j_entry_chunks, u_entry_idx, prev_btn_entry,
                           us_pads, visit, exp_next, req_sb, req_sf, jp_cs0, jp_sf0):
    """Fast deterministic closed-loop 3-throw King Bob-omb solver for V018 after DIALOG_017."""
    C.restore_mutable(us_gen, cu, u_entry_chunks)
    C.restore_mutable(jp_gen, cj, j_entry_chunks)
    sess = C.LockstepSession(cu, u_entry_idx, cj, us_pads, jp_pads_out=[], prev_jp_btn=prev_btn_entry, jp_gen=jp_gen)
    while sess.u_idx < visit["entry_frame"] + 479:
        sess.step_once()
    sj = sess.sj
    base = sj.base
    pool_addr = C.JP["gObjectPool"]
    kb_slots = [i for i in range(240) if (C.read_u16(base, pool_addr + i * 0x260 + 0x74) & 1) and C.read_u32(base, pool_addr + i * 0x260 + 0x20C) == 0x7F4BA0]
    if not kb_slots:
        return None
    off = pool_addr + kb_slots[0] * 0x260

    def stick_toward(tx, tz, mag=127):
        mx, _, mz = sj.pos
        wyaw = math.atan2(tx - mx, tz - mz)
        cam_rad = sj.lakitu_yaw * (2.0 * math.pi / 65536.0)
        a = wyaw - cam_rad
        return max(-127, min(127, int(round(mag * math.sin(a))))), max(-127, min(127, int(round(-mag * math.cos(a)))))

    CX, CZ = 1950.0, -5150.0
    prev_btn = sess.prev_jp_btn
    jp_tuples = C.pads_to_tuples(sess.jp_pads)
    for f in range(1800):
        if C.check_jp_only_passed(visit, sj, req_sb, req_sf, jp_cs0, jp_sf0, exp_next) and not sj.busy():
            return jp_tuples
        if sj.in_blocking_dialog() or sj.in_save_menu():
            p = C.save_menu_mash_pad(sj, prev_btn)
        elif sj.action in (0x1302, 0x1303, 0x1307, 0x20001306, 0x20001305) or (sj.time_stop & 0x08):
            p = C.NEUTRAL_PAD
        else:
            stars = [o for o in C.scan_jp_objects(sj, star_or_key_only=True) if o["bhv"] in (C.JP_BHV_STAR_SPAWN_COORDS, C.JP_BHV_SPAWNED_STAR, C.JP_BHV_SPAWNED_STAR_NO_EXIT) or o["pos"][1] > 4000.0]
            if stars:
                tx, ty, tz = stars[0]["pos"]
                sx, sy = stick_toward(tx, tz, 127)
                d_s = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
                btn = C.A_BTN if (d_s < 220 and ty > sj.pos[1] + 50 and not (prev_btn & C.A_BTN)) else 0
                p = GamePad(btn, sx, sy)
            elif sj.held_obj != 0:
                sx, sy = stick_toward(CX, CZ, 110)
                to_c = int(math.atan2(CX - sj.pos[0], CZ - sj.pos[2]) * 65536 / (2 * math.pi))
                if sj.action in (0x8000208, 0x447) and abs(C.angle_diff_u16(sj.yaw, to_c)) < 12000 and not (prev_btn & C.B_BTN):
                    p = GamePad(C.B_BTN, 0, 0)
                else:
                    p = GamePad(0, sx, sy)
            else:
                kx, kz = C.read_f32(base, off + 0xA0), C.read_f32(base, off + 0xA8)
                kyaw = C.read_i32(base, off + 0xC8)
                kact = C.read_i32(base, off + 0x14C)
                mx, _, mz = sj.pos
                d_k = math.hypot(kx - mx, kz - mz)
                to_m = int(math.atan2(mx - kx, mz - kz) * 65536 / (2 * math.pi))
                to_k = int(math.atan2(kx - mx, kz - mz) * 65536 / (2 * math.pi))
                ang_from_front = abs(C.angle_diff_u16(to_m, kyaw))
                facing_k = abs(C.angle_diff_u16(sj.yaw, to_k))
                if kact not in (2, 6):
                    krad = kyaw * (2.0 * math.pi / 65536.0)
                    tx, tz = kx - 140.0 * math.sin(krad), kz - 140.0 * math.cos(krad)
                    dd = math.hypot(tx - CX, tz - CZ)
                    if dd > 520.0:
                        tx, tz = CX + (tx - CX) * 520.0 / dd, CZ + (tz - CZ) * 520.0 / dd
                    sx, sy = stick_toward(tx, tz, 110)
                    p = GamePad(0, sx, sy)
                elif ang_from_front > 19000 and d_k < 175:
                    sx, sy = stick_toward(kx, kz, 127)
                    btn = C.B_BTN if (d_k < 145 and facing_k < 10000 and not (prev_btn & C.B_BTN)) else 0
                    p = GamePad(btn, sx, sy)
                elif math.hypot(kx - CX, kz - CZ) > 580 and d_k > 220:
                    sx, sy = stick_toward(CX, CZ, 127)
                    p = GamePad(0, sx, sy)
                else:
                    ang_m = math.atan2(mx - kx, mz - kz)
                    diff_back = C.angle_diff_u16(kyaw + 32768, to_m)
                    sgn = 1.0 if diff_back >= 0 else -1.0
                    ang_t = ang_m + sgn * 1.0
                    rad_t = 220.0 if ang_from_front < 16000 else 115.0
                    tx = kx + rad_t * math.sin(ang_t)
                    tz = kz + rad_t * math.cos(ang_t)
                    dd = math.hypot(tx - CX, tz - CZ)
                    if dd > 540.0:
                        tx = CX + (tx - CX) * 540.0 / dd
                        tz = CZ + (tz - CZ) * 540.0 / dd
                    sx, sy = stick_toward(tx, tz, 127)
                    p = GamePad(0, sx, sy)
        cj.step_game(p)
        jp_tuples.append((p.button, p.stick_x, p.stick_y))
        prev_btn = p.button
    return None


def get_us_star_grab_target(us_gen, cu_scratch, u_entry_chunks, u_idx0, u_target, us_pads, us_cs0, us_sf0):
    """Step US from u_idx0 to u_target to find exact (req_sb, req_sf, star_grab_pos, need_coins, need_rc)."""
    C.restore_mutable(us_gen, cu_scratch, u_entry_chunks)
    su = C.FastState(cu_scratch, C.US)
    grab_pos = su.pos
    max_coins = su.coins
    max_rc = su.red_coins
    prev_stars = su.stars
    prev_sf = su.save_flags
    for k in range(u_idx0, u_target):
        cu_scratch.step_game(us_pads[k])
        if su.coins > max_coins:
            max_coins = su.coins
        if su.red_coins > max_rc:
            max_rc = su.red_coins
        if su.stars > prev_stars or (C.target_sf_bits(prev_sf, su.save_flags) != 0):
            grab_pos = su.pos
            prev_stars = su.stars
            prev_sf = su.save_flags
    req_sb = C.target_star_bits(us_cs0, su.course_stars)
    req_sf = C.target_sf_bits(us_sf0, su.save_flags)
    return req_sb, req_sf, grab_pos, max_coins, max_rc


def replay_prefix_and_snapshot(us_gen, jp_gen, cu, cj, u_chunks, j_chunks, u_idx0, jp_prefix_tuples, u_stop, us_pads, prev_btn0):
    """Step JP through jp_prefix_tuples and US to u_stop (or lockstep from u_idx0 up to u_stop).
    When jp_prefix_tuples is None, runs LockstepSession until sess.u_idx == u_stop.
    """
    C.restore_mutable(us_gen, cu, u_chunks)
    C.restore_mutable(jp_gen, cj, j_chunks)
    if jp_prefix_tuples is None:
        sess = C.LockstepSession(cu, u_idx0, cj, us_pads, jp_pads_out=[], prev_jp_btn=prev_btn0, jp_gen=jp_gen)
        while sess.u_idx < u_stop:
            sess.step_once()
        return (
            C.dump_mutable(us_gen, cu),
            C.dump_mutable(jp_gen, cj),
            sess.u_idx,
            C.pads_to_tuples(sess.jp_pads),
            sess.prev_jp_btn,
        )
    else:
        for k in range(u_idx0, u_stop):
            cu.step_game(us_pads[k])
        prev_btn = prev_btn0
        for (b, sx, sy) in jp_prefix_tuples:
            cj.step_game(GamePad(b, sx, sy))
            prev_btn = b
        return (
            C.dump_mutable(us_gen, cu),
            C.dump_mutable(jp_gen, cj),
            u_stop,
            list(jp_prefix_tuples),
            prev_btn,
        )


def save_progress(progress_path, records, stuck_info=None):
    os.makedirs(os.path.dirname(progress_path), exist_ok=True)
    last = records[-1] if records else None
    payload = {
        "visits_done": len(records),
        "total_visits": 109,
        "stars_done": last["stars"] if last else 0,
        "jp_total_frames": last["jp_frame"] if last else 1579,
        "us_total_frames": last["us_frame"] if last else 1646,
        "cum_delta": last["cum_delta"] if last else -67,
        "stuck": stuck_info,
        "visits": records,
    }
    with open(progress_path, "w") as fp:
        json.dump(payload, fp, indent=2)


def solve_visit(
    pool, us_gen, jp_gen, cu, cj, us_pads, visit, exp_next,
    u_entry_chunks, j_entry_chunks, u_entry_idx, prev_btn_entry,
    hub_cps, us_cs0, us_sf0, jp_cs0, jp_sf0,
    max_visit_sec=90.0, exp_next_area=None,
):
    """Try Strategies 1 -> 1B -> 2 -> 5 (Native Rust) / 3 (Multi-Hop) -> 4 (Direct Tail)
    for a single visit. Returns dict {passed, method, cp_used, jp_tuples, end_dist, diag}.
    Note: if cp_used != 'entry', jp_tuples replaces JP inputs starting from that checkpoint!
    """
    t0_visit = time.time()
    vi = visit["visit_idx"]
    u_entry = visit["entry_frame"]
    u_target = min(len(us_pads), visit["exit_frame"] + 2)
    us_dur = u_target - u_entry

    req_sb, req_sf, us_grab_pos, us_max_coins, us_max_rc = get_us_star_grab_target(
        us_gen, cu, u_entry_chunks, u_entry_idx, u_target, us_pads, us_cs0, us_sf0
    )

    def _verify_area(jp_tuples):
        if exp_next_area is None or exp_next is None:
            return True
        C.restore_mutable(jp_gen, cj, j_entry_chunks)
        sj_v = C.FastState(cj, C.JP)
        for (b, sx, sy) in jp_tuples:
            cj.step_game(GamePad(b, sx, sy))
        return sj_v.level == exp_next and sj_v.area == exp_next_area

    # ------------------------------------------------------------------
    # Strategy 1: Upgraded Lockstep Replay (<0.3s)
    # ------------------------------------------------------------------
    s1 = run_lockstep_eval(
        us_gen, jp_gen, cu, cj, u_entry_chunks, j_entry_chunks,
        u_entry_idx, u_target, us_pads, visit, exp_next,
        us_cs0, us_sf0, jp_cs0, jp_sf0, prev_btn0=prev_btn_entry,
    )

    # Special Strategy 5 (JRB S5 Open Star Speedup, -109f saved!): native Rust jp_visit_opt --mode jrb-s5!
    if vi == 65:
        print(f"    [S5 RUST JRB-S5] V065: trying native 14-thread JP Open Star speedup vs S1 ({s1['jp_len']}f, pass={s1['passed']})...", flush=True)
        bin_p = os.path.join(C.CHAIN_DIR, "rust_v065_entry.bin")
        out_p = os.path.join(C.CHAIN_DIR, "rust_v065_out.json")
        dump_full_bin(jp_gen, cj, j_entry_chunks, bin_p)
        cmd = [
            RUST_BIN, "--mode", "jrb-s5",
            "--savestate", bin_p,
            "--entry-frame", str(u_entry),
            "--exit-frame", str(visit["exit_frame"]),
            "--threads", "14", "--time-limit", "25",
            "--out", out_p,
        ]
        ok_r, jp_r, msg_r = run_rust_visit_opt(
            jp_gen, cj, j_entry_chunks, visit, exp_next, exp_next_area,
            req_sb, req_sf, jp_cs0, jp_sf0, cmd, out_p, timeout_sec=40,
        )
        if ok_r and (not s1["passed"] or len(jp_r) < s1["jp_len"]):
            print(f"    [S5 RUST JRB-S5 WIN] V065 JP Open Star: {len(jp_r)}f vs US {us_dur}f (saved {len(jp_r) - us_dur:+d}f)!", flush=True)
            return {
                "passed": True, "method": "S5_rust_jrb_s5", "cp_used": "entry",
                "jp_tuples": jp_r, "end_dist": 0.0,
            }
        print(f"    [S5 RUST JRB-S5] fallback ({msg_r})", flush=True)

    if s1["passed"] and s1["jp_len"] <= us_dur + 45 and _verify_area(s1["jp_tuples"]):
        return {
            "passed": True, "method": "S1_lockstep", "cp_used": "entry",
            "jp_tuples": s1["jp_tuples"], "end_dist": s1["end_dist"],
        }

    # Strategy 1B: Closed-Loop PD-Tracked Lockstep (<1s!)
    for pd_g in ((0.15, 0.8, 30.0), (0.28, 1.6, 45.0), (0.50, 2.5, 65.0), (0.85, 3.8, 90.0)):
        s1b = run_lockstep_eval(
            us_gen, jp_gen, cu, cj, u_entry_chunks, j_entry_chunks,
            u_entry_idx, u_target, us_pads, visit, exp_next,
            us_cs0, us_sf0, jp_cs0, jp_sf0, prev_btn0=prev_btn_entry, pd_gain=pd_g,
        )
        if s1b["passed"] and s1b["jp_len"] <= us_dur + 60 and _verify_area(s1b["jp_tuples"]):
            print(f"    [S1B PD WIN] V{vi:03d} via PD{pd_g} (jp_len={s1b['jp_len']}f, end_dist={s1b['end_dist']})", flush=True)
            return {
                "passed": True, "method": f"S1B_pd_{pd_g[0]}", "cp_used": "entry",
                "jp_tuples": s1b["jp_tuples"], "end_dist": s1b["end_dist"],
            }

    # Special V018 King Bob-omb deterministic closed-loop 3-throw boss solver (<0.5s!)
    if vi == 18:
        kb_seq = solve_v018_king_bobomb(
            us_gen, jp_gen, cu, cj, u_entry_chunks, j_entry_chunks, u_entry_idx, prev_btn_entry,
            us_pads, visit, exp_next, req_sb, req_sf, jp_cs0, jp_sf0,
        )
        if kb_seq is not None and _verify_area(kb_seq):
            print(f"    [S4B KING-BOBOMB WIN] V018 (jp_len={len(kb_seq)}f vs US {us_dur}f)", flush=True)
            return {
                "passed": True, "method": "S4B_king_bobomb", "cp_used": "entry",
                "jp_tuples": kb_seq, "end_dist": 0.0,
            }

    fpd = s1["first_pos_diff"]
    fcd = s1["first_coin_diff"]
    fad = s1["first_any_diff"]
    print(
        f"    [S1 FAIL] V{vi:03d} {visit['level_name']} dur={us_dur}f | "
        f"pos_diff={fpd['rel_frame'] if fpd else None} coin_diff={fcd['rel_frame'] if fcd else None} "
        f"jp_c={s1['jp_coins']}/{s1['us_coins']} jp_st={s1['jp_stars']}/{s1['us_stars']} end_dist={s1['end_dist']}",
        flush=True,
    )

    # Also capture in-visit act_select checkpoint (occurs right after entry_frame on painting levels!)
    if "act_select" not in hub_cps:
        C.restore_mutable(us_gen, cu, u_entry_chunks)
        C.restore_mutable(jp_gen, cj, j_entry_chunks)
        tmp_sess = C.LockstepSession(cu, u_entry_idx, cj, us_pads, jp_pads_out=[], prev_jp_btn=prev_btn_entry, jp_gen=jp_gen)
        while tmp_sess.u_idx < min(u_target, u_entry_idx + 70):
            if tmp_sess.su.act_select and tmp_sess.sj.act_select and (us_pads[tmp_sess.u_idx].button & (C.A_BTN | C.START_BTN)):
                hub_cps = dict(hub_cps)
                hub_cps["act_select_in"] = {
                    "u_chunks": C.dump_mutable(us_gen, cu),
                    "j_chunks": C.dump_mutable(jp_gen, cj),
                    "u_idx": tmp_sess.u_idx,
                    "jp_pre_from_entry": C.pads_to_tuples(tmp_sess.jp_pads),
                    "prev_btn": tmp_sess.prev_jp_btn,
                }
                break
            tmp_sess.step_once()

    # ------------------------------------------------------------------
    # Strategy 2A/2B: Fast 14-Core Hub-Dust-RNG + Entry Waits
    # Put hub_idle FIRST so Castle Walk-Dust RNG Shuffler can immediately solve/seed RNG-sensitive visits!
    # ------------------------------------------------------------------
    max_w = 180 if visit["level"] == 14 else 64
    s2_best_prog = None  # (prog_rel, cp_name, cp_dict, bg)
    s1_base_rel = fpd["rel_frame"] if fpd else 0
    for cp_name in ("hub_idle", "act_select_in", "act_select", "save_menu", "hub_pre_entry"):
        cp = hub_cps.get(cp_name)
        if cp is None:
            continue
        if time.time() - t0_visit > min(16.0, max_visit_sec * 0.22):
            break
        w_lim = max_w if cp_name in ("act_select_in", "act_select") else (36 if cp_name in ("hub_idle", "hub_pre_entry") else 32)
        bp, bg = pool.run_strategy2_waits_and_rng(
            cp["u_chunks"], cp["j_chunks"], cp["u_idx"], u_target,
            visit, exp_next, us_cs0, us_sf0, jp_cs0, jp_sf0, cp["prev_btn"],
            max_wait=w_lim, include_hub_rng=(cp_name in ("hub_pre_entry", "hub_idle")),
        )
        if bp is not None:
            print(f"    [S2 WIN] V{vi:03d} via {cp_name}:{bp['cand_id']} (jp_len={bp['jp_len']}f, end_dist={bp['end_dist']})", flush=True)
            if cp_name == "act_select_in":
                return {
                    "passed": True, "method": f"S2_{cp_name}_{bp['cand_id']}",
                    "cp_used": "entry", "jp_tuples": cp["jp_pre_from_entry"] + bp["jp_tuples"], "end_dist": bp["end_dist"],
                }
            return {
                "passed": True, "method": f"S2_{cp_name}_{bp['cand_id']}",
                "cp_used": cp_name, "jp_tuples": bp["jp_tuples"], "end_dist": bp["end_dist"],
            }
        if bg is not None and bg["prog_rel"] >= s1_base_rel + 40:
            if s2_best_prog is None or bg["pkey"] > s2_best_prog[3]["pkey"]:
                s2_best_prog = (bg["prog_rel"], cp_name, cp, bg)

    # ------------------------------------------------------------------
    # Strategy 2C: In-Level Pre-Divergence Micro-Nudges (~2s across 14 cores)
    # ------------------------------------------------------------------
    diff_targets = []
    if fad is not None:
        diff_targets.append(("any", fad["rel_frame"]))
    if fpd is not None and (not diff_targets or abs(fpd["rel_frame"] - diff_targets[0][1]) > 15):
        diff_targets.append(("pos", fpd["rel_frame"]))
    if fcd is not None and all(abs(fcd["rel_frame"] - x[1]) > 15 for x in diff_targets):
        diff_targets.append(("coin", fcd["rel_frame"]))
    if not diff_targets:
        diff_targets.append(("tail", max(5, us_dur - 80)))

    # If the window right before diff is all neutral/coasting (e.g. BLJ hyperspeed!), also add last non-neutral frame!
    extra_ctrl = []
    for tag, d_rel in diff_targets:
        u_d = u_entry + d_rel
        neutral_run = 0
        for k in range(u_d - 1, max(u_entry + 5, u_d - 120), -1):
            p = us_pads[k]
            if p.stick_x == 0 and p.stick_y == 0 and p.button == 0:
                neutral_run += 1
            else:
                if neutral_run >= 15:
                    extra_ctrl.append((f"{tag}_precoast", k - u_entry + 6))
                break
    diff_targets.extend(extra_ctrl)

    for tag, d_rel in diff_targets[:2]:
        if time.time() - t0_visit > min(18.0, max_visit_sec * 0.28):
            break
        t_snap = max(u_entry + 1, u_entry + d_rel - 22)
        u_sc, j_sc, u_si, j_pre, pb_si = replay_prefix_and_snapshot(
            us_gen, jp_gen, cu, cj, u_entry_chunks, j_entry_chunks, u_entry_idx, None, t_snap, us_pads, prev_btn_entry
        )
        bp, _ = pool.run_strategy2c_micro_nudges(
            u_sc, j_sc, u_si, u_target, us_pads, visit, exp_next,
            us_cs0, us_sf0, jp_cs0, jp_sf0, pb_si,
            window_len=28, n_cands=84, seed=vi * 100 + d_rel,
        )
        if bp is not None:
            full_jp = j_pre + bp["jp_tuples"]
            print(f"    [S2C WIN] V{vi:03d} micro-nudge@{tag}={d_rel} via {bp['cand_id']} (jp_len={len(full_jp)}f)", flush=True)
            return {
                "passed": True, "method": f"S2C_{tag}{d_rel}_{bp['cand_id']}",
                "cp_used": "entry", "jp_tuples": full_jp, "end_dist": bp["end_dist"],
            }

    def _try_rust_splice(tl_sec=45, tag="entry", u_c=u_entry_chunks, j_c=j_entry_chunks, u_i=u_entry_idx, pre_jp=None, cp_u="entry"):
        bin_p = os.path.join(C.CHAIN_DIR, f"rust_v{vi:03d}_{tag}.bin")
        bnd_p = os.path.join(C.CHAIN_DIR, f"rust_v{vi:03d}_{tag}.json")
        out_p = os.path.join(C.CHAIN_DIR, f"rust_v{vi:03d}_{tag}_out.json")
        sz = dump_full_bin(jp_gen, cj, j_c, bin_p)
        build_rust_bundle(us_gen, cu, u_c, u_i, u_target, us_pads, visit, exp_next, fpd, bin_p, sz, bnd_p)
        cmd = [
            RUST_BIN, "--mode", "splice",
            "--savestate", bin_p,
            "--bundle", bnd_p,
            "--threads", "14",
            "--time-limit", str(int(tl_sec)),
            "--out", out_p,
        ]
        print(f"    [S5 RUST] V{vi:03d} {visit['level_name']}: launching native 14-thread jp_visit_opt ({tl_sec}s)...", flush=True)
        t_r0 = time.time()
        ok_r, jp_r, msg_r = run_rust_visit_opt(
            jp_gen, cj, j_c, visit, exp_next, exp_next_area,
            req_sb, req_sf, jp_cs0, jp_sf0, cmd, out_p, timeout_sec=tl_sec + 25,
        )
        dt_r = time.time() - t_r0
        if ok_r:
            full_jp = (list(pre_jp) if pre_jp else []) + jp_r
            print(f"    [S5 RUST WIN] V{vi:03d} ({dt_r:.1f}s, jp_len={len(full_jp)}f vs US {us_dur}f)", flush=True)
            return {
                "passed": True, "method": f"S5_rust_{tag}", "cp_used": cp_u,
                "jp_tuples": full_jp, "end_dist": 0.0,
            }
        print(f"    [S5 RUST MISS] V{vi:03d} ({dt_r:.1f}s, {msg_r})", flush=True)
        return None

    # For non-100c visits, run native 14-thread Rust splice BEFORE slow Python S3/S4!
    rust_tried_entry = False
    if us_max_coins < 100 and os.path.exists(RUST_BIN):
        rust_tried_entry = True
        r_res = _try_rust_splice(tl_sec=40, tag="entry")
        if r_res is not None:
            return r_res

    # ------------------------------------------------------------------
    # Strategy 3: Multi-Hop Surgical Local Re-Convergence Splicer (up to 18 fast hops!)
    # If S2 found a hub-wait/RNG candidate that pushed divergence way forward (+40f+), START S3/S4 FROM IT!
    # ------------------------------------------------------------------
    active_cp_used = "entry"
    cur_u_chunks = u_entry_chunks
    cur_j_chunks = j_entry_chunks
    cur_u_idx = u_entry_idx
    cur_jp_prefix = []
    cur_prev_btn = prev_btn_entry
    cur_eval = s1

    if s2_best_prog is not None:
        prog_rel, p_cp_name, p_cp, p_bg = s2_best_prog
        cand = p_bg["cand"]
        C.restore_mutable(us_gen, cu, p_cp["u_chunks"])
        C.restore_mutable(jp_gen, cj, p_cp["j_chunks"])
        pre_s2 = []
        pb_s2 = p_cp["prev_btn"]
        if cand["mode"] == "dust_shuffle":
            for (b, sx, sy) in cand["dust_seq"]:
                p = GamePad(b, sx, sy)
                cj.step_game(p)
                pre_s2.append((b, sx, sy))
                pb_s2 = b
            u_cur_s2 = p_cp["u_idx"]
            if u_cur_s2 < u_entry:
                tmp_s = C.LockstepSession(cu, u_cur_s2, cj, us_pads, jp_pads_out=[], prev_jp_btn=pb_s2, jp_gen=jp_gen, pd_gain=(0.45, 2.0, 65.0))
                while tmp_s.u_idx < u_entry:
                    tmp_s.step_once()
                pre_s2.extend(C.pads_to_tuples(tmp_s.jp_pads))
                u_cur_s2 = tmp_s.u_idx
                pb_s2 = tmp_s.prev_jp_btn
        else:
            w = cand["wait"]
            w_pads = cand.get("wait_pads")
            for k in range(w):
                p = GamePad(*w_pads[k]) if w_pads is not None else C.NEUTRAL_PAD
                cj.step_game(p)
                pre_s2.append((p.button, p.stick_x, p.stick_y))
                pb_s2 = p.button
            u_cur_s2 = p_cp["u_idx"]
            if u_cur_s2 < u_entry:
                tmp_s = C.LockstepSession(cu, u_cur_s2, cj, us_pads, jp_pads_out=[], prev_jp_btn=pb_s2, jp_gen=jp_gen)
                while tmp_s.u_idx < u_entry:
                    tmp_s.step_once()
                pre_s2.extend(C.pads_to_tuples(tmp_s.jp_pads))
                u_cur_s2 = tmp_s.u_idx
                pb_s2 = tmp_s.prev_jp_btn
        s2_uc = C.dump_mutable(us_gen, cu)
        s2_jc = C.dump_mutable(jp_gen, cj)
        s2_eval = run_lockstep_eval(
            us_gen, jp_gen, cu, cj, s2_uc, s2_jc, u_cur_s2, u_target,
            us_pads, visit, exp_next, us_cs0, us_sf0, jp_cs0, jp_sf0, prev_btn0=pb_s2,
        )
        print(
            f"    [S2 SEED->S3] V{vi:03d} via {p_cp_name}:{p_bg['cand_id']} pushed diff {s1_base_rel}->{prog_rel}!",
            flush=True,
        )
        if p_cp_name == "act_select_in":
            active_cp_used = "entry"
            cur_jp_prefix = list(p_cp["jp_pre_from_entry"]) + pre_s2
        else:
            active_cp_used = p_cp_name
            cur_jp_prefix = pre_s2
        cur_u_chunks = s2_uc
        cur_j_chunks = s2_jc
        cur_u_idx = u_cur_s2
        cur_prev_btn = pb_s2
        cur_eval = s2_eval

    best_hop_state = (cur_u_chunks, cur_j_chunks, cur_u_idx, list(cur_jp_prefix), cur_prev_btn)
    best_hop_eval = cur_eval

    need_coins_strict = (us_max_coins >= 100 or us_max_rc >= 8)

    s3_deadline = t0_visit + max(35.0, max_visit_sec - 28.0)
    for hop in range(18):
        rem_time = s3_deadline - time.time()
        if rem_time < 3.0:
            break

        # Pick divergence point relative to entry (for 100c/red-coin visits, respect 6f-persistent coin deficits!)
        fd_obj = (cur_eval["first_any_diff"] or cur_eval["first_pos_diff"]) if need_coins_strict else (cur_eval["first_pos_diff"] or cur_eval["first_any_diff"])
        if fd_obj is None:
            break
        d_uframe = fd_obj["us_frame"]
        t_snap = max(cur_u_idx, d_uframe - 18)
        if t_snap >= u_target - 8:
            break

        # CHECK FOR AREA-WARP MISS (e.g. CCM chimney, LLL volcano, SSL pyramid, SL igloo, THI pipe)!
        # If US changes area within [d_uframe .. d_uframe + 80] while JP stays in old area, bridge JP into target_area!
        C.restore_mutable(us_gen, cu, cur_u_chunks)
        su_chk = C.FastState(cu, C.US)
        for k in range(cur_u_idx, min(u_target, d_uframe)):
            cu.step_game(us_pads[k])
        old_area = su_chk.area
        warp_pos = su_chk.pos
        u_new_area_frame = None
        target_area = old_area
        for k in range(d_uframe, min(u_target, d_uframe + 90)):
            if su_chk.area == old_area and su_chk.action != 0x1300:
                warp_pos = su_chk.pos
            cu.step_game(us_pads[k])
            if su_chk.area != old_area and su_chk.level == visit["level"]:
                u_new_area_frame = k + 1
                target_area = su_chk.area
                break

        if u_new_area_frame is not None:
            # Check if JP is STILL in old_area at u_new_area_frame when running lockstep!
            u_wa, j_wa, u_wi, j_mid_wa, pb_wa = replay_prefix_and_snapshot(
                us_gen, jp_gen, cu, cj, cur_u_chunks, cur_j_chunks, cur_u_idx, None, u_new_area_frame, us_pads, cur_prev_btn
            )
            C.restore_mutable(jp_gen, cj, j_wa)
            sj_wa = C.FastState(cj, C.JP)
            if sj_wa.level == visit["level"] and sj_wa.area == old_area:
                print(
                    f"    [S3 AREA-WARP BRIDGE] V{vi:03d} hop={hop}: US entered area {target_area} at rel={u_new_area_frame - u_entry}, "
                    f"bridging JP toward {[round(x,1) for x in warp_pos]}...",
                    flush=True,
                )
                wb = pool.run_area_warp_bridge(
                    j_wa, visit["level"], target_area, warp_pos,
                    max_frames=100, pop_size=56, generations=10,
                    seed=vi * 999 + hop * 17, time_budget=min(10.0, rem_time * 0.4),
                )
                if wb["reached"]:
                    # Snap JP right to US's exact Area-2 spawn frame (u_new_area_frame)!
                    C.restore_mutable(jp_gen, cj, j_wa)
                    for (b, sx, sy) in wb["jp_tuples"]:
                        cj.step_game(GamePad(b, sx, sy))
                    next_j_c = C.dump_mutable(jp_gen, cj)
                    next_pb = wb["jp_tuples"][-1][0] if wb["jp_tuples"] else pb_wa
                    new_pre = cur_jp_prefix + j_mid_wa + wb["jp_tuples"]
                    next_eval = run_lockstep_eval(
                        us_gen, jp_gen, cu, cj, u_wa, next_j_c, u_new_area_frame, u_target,
                        us_pads, visit, exp_next, us_cs0, us_sf0, jp_cs0, jp_sf0, prev_btn0=next_pb,
                        pos_diff_thresh=18.0,
                    )
                    if next_eval["passed"]:
                        full_jp = new_pre + next_eval["jp_tuples"]
                        print(f"    [S3 AREA-WARP WIN] V{vi:03d} hop={hop} (+{wb['reach_len']}f warp -> PASS! jp_len={len(full_jp)}f)", flush=True)
                        return {
                            "passed": True, "method": f"S3_h{hop}_areawarp",
                            "cp_used": active_cp_used, "jp_tuples": full_jp, "end_dist": next_eval["end_dist"],
                        }
                    nfd = next_eval["first_any_diff"] or next_eval["first_pos_diff"]
                    print(
                        f"    [S3 AREA-WARP OK] V{vi:03d} hop={hop}: reached area {target_area} in +{wb['reach_len']}f! "
                        f"next_diff={nfd['rel_frame'] if nfd else None}",
                        flush=True,
                    )
                    cur_u_chunks = u_wa
                    cur_j_chunks = next_j_c
                    cur_u_idx = u_new_area_frame
                    cur_jp_prefix = new_pre
                    cur_prev_btn = next_pb
                    cur_eval = next_eval
                    best_hop_state = (cur_u_chunks, cur_j_chunks, cur_u_idx, list(cur_jp_prefix), cur_prev_btn)
                    best_hop_eval = cur_eval
                    continue

        hop_won = False
        best_hop_res = None
        best_hop_snap = None
        # Check if d_uframe is right after a dialog (e.g. BUGFIX_DIALOG_TIME_STOP overshoot!):
        # Start right when Mario regains control (d_uframe - 2) so we don't waste window frames frozen inside DIALOG_ACTS!
        after_dlg = False
        for dlg in visit.get("dialogs", []):
            if dlg["end_frame"] - 8 <= d_uframe <= dlg["end_frame"] + 35:
                after_dlg = True
                break

        if after_dlg:
            window_configs = [
                (max(cur_u_idx, d_uframe - 2), 26),
                (max(cur_u_idx, d_uframe - 2), 55),
                (max(cur_u_idx, d_uframe - 16), 36),
                (max(cur_u_idx, d_uframe - 2), 95),
            ]
        else:
            window_configs = [
                (max(cur_u_idx, d_uframe - 16), 28),
                (max(cur_u_idx, d_uframe - 18), 55),
                (max(cur_u_idx, d_uframe - 36), 46),
                (max(cur_u_idx, d_uframe - 18), 95),
            ]
        # Avoid u_rejoin landing inside a 100-frame star-spawn cutscene (ts & 0x08)!
        # If US is in mstop at ts_cfg + W, extend W to just past mstop exit or stop right at mstop entry!
        snap_cache = {}
        for cfg_i, (ts_cfg, W) in enumerate(window_configs):
            if time.time() > s3_deadline:
                break
            if ts_cfg >= u_target - 8:
                continue
            if ts_cfg not in snap_cache:
                u_sc_i, j_sc_i, u_si_i, j_mid_i, pb_si_i = replay_prefix_and_snapshot(
                    us_gen, jp_gen, cu, cj, cur_u_chunks, cur_j_chunks, cur_u_idx, None, ts_cfg, us_pads, cur_prev_btn
                )
                snap_cache[ts_cfg] = (u_sc_i, j_sc_i, u_si_i, cur_jp_prefix + j_mid_i, pb_si_i)
            u_sc_i, j_sc_i, u_si_i, pre_i, pb_si_i = snap_cache[ts_cfg]

            h_budget = min(2.8, max(1.5, (s3_deadline - time.time()) * 0.18))
            hres = pool.run_strategy3_hop(
                us_gen, jp_gen, cu, cj,
                u_sc_i, j_sc_i, u_si_i, u_target, us_pads, visit, exp_next,
                us_cs0, us_sf0, jp_cs0, jp_sf0, pb_si_i,
                window_len=W, pop_size=56, generations=10,
                seed=vi * 1000 + hop * 100 + W + (ts_cfg & 31), time_budget=h_budget,
            )
            if hres["passed"]:
                full_jp = pre_i + hres["jp_tuples"]
                print(f"    [S3 WIN] V{vi:03d} hop={hop} {hres['method']} (jp_len={len(full_jp)}f, end_dist={hres['end_dist']})", flush=True)
                return {
                    "passed": True, "method": f"S3_h{hop}_{hres['method']}",
                    "cp_used": active_cp_used, "jp_tuples": full_jp, "end_dist": hres["end_dist"],
                }
            if best_hop_res is None or hres["best_loss"] < best_hop_res["best_loss"]:
                best_hop_res = hres
                best_hop_snap = (u_sc_i, j_sc_i, u_si_i, pre_i, pb_si_i)
            if (hres["best_loss"] < 8.0 and hres["best_pd"] < 5.0) or (cfg_i >= 2 and best_hop_res["best_loss"] < 25.0 and best_hop_res["best_pd"] < 15.0):
                break

        if best_hop_res is None:
            break

        u_sc, j_sc, u_si, prefix_to_snap, pb_si = best_hop_snap

        # Check if this hop pushed divergence forward enough to chain another hop!
        u_rejoin = best_hop_res["u_rejoin"]
        next_u_c, next_j_c, next_u_i, _, next_pb = replay_prefix_and_snapshot(
            us_gen, jp_gen, cu, cj, u_sc, j_sc, u_si, best_hop_res["best_seq"], u_rejoin, us_pads, pb_si
        )
        # Test both pure Lockstep and PD-tracked Lockstep from u_rejoin — pick whichever rides furthest (or passes)!
        best_next_eval = None
        best_pd_used = None
        for pd_try in (None, (0.18, 1.0, 35.0), (0.30, 1.6, 50.0)):
            ev_try = run_lockstep_eval(
                us_gen, jp_gen, cu, cj, next_u_c, next_j_c, next_u_i, u_target,
                us_pads, visit, exp_next, us_cs0, us_sf0, jp_cs0, jp_sf0, prev_btn0=next_pb,
                pos_diff_thresh=18.0, pd_gain=pd_try,
            )
            if ev_try["passed"]:
                full_jp = prefix_to_snap + best_hop_res["best_seq"] + ev_try["jp_tuples"]
                tag_pd = f"_pd{pd_try[0]}" if pd_try else ""
                print(f"    [S3 WIN] V{vi:03d} hop={hop} chained{tag_pd} pass (jp_len={len(full_jp)}f)", flush=True)
                return {
                    "passed": True, "method": f"S3_h{hop}_chain{tag_pd}",
                    "cp_used": active_cp_used, "jp_tuples": full_jp, "end_dist": ev_try["end_dist"],
                }
            ev_fd = (ev_try["first_any_diff"] or ev_try["first_pos_diff"]) if need_coins_strict else (ev_try["first_pos_diff"] or ev_try["first_any_diff"])
            ev_rel = ev_fd["rel_frame"] if ev_fd else us_dur
            if best_next_eval is None or ev_rel > best_next_eval[0]:
                best_next_eval = (ev_rel, ev_try)
                best_pd_used = pd_try

        next_rel, next_eval = best_next_eval
        next_fd = (next_eval["first_any_diff"] or next_eval["first_pos_diff"]) if need_coins_strict else (next_eval["first_pos_diff"] or next_eval["first_any_diff"])
        old_rel = fd_obj["rel_frame"]
        print(
            f"    [S3 hop={hop}] V{vi:03d} diff {old_rel}->{next_rel} (rejoin={u_rejoin - u_entry}, pd={best_hop_res['best_pd']:.1f}, "
            f"loss={best_hop_res['best_loss']:.1f}, c={next_eval['jp_coins']}/{next_eval['us_coins']}, st={next_eval['jp_stars']}/{next_eval['us_stars']}, pd_mode={best_pd_used})",
            flush=True,
        )
        if next_rel >= old_rel + 5 or best_hop_res["best_pd"] < 120.0:
            # If PD-tracked lockstep rode significantly further than pure lockstep, commit the PD-tracked prefix up to next_rel - 20!
            if best_pd_used is not None and next_rel > (u_rejoin - u_entry) + 35:
                # Re-run PD lockstep up to u_entry + next_rel - 20 and commit it!
                u_pd_stop = min(u_target - 8, u_entry + next_rel - 20)
                C.restore_mutable(us_gen, cu, next_u_c)
                C.restore_mutable(jp_gen, cj, next_j_c)
                psess = C.LockstepSession(cu, next_u_i, cj, us_pads, jp_pads_out=[], prev_jp_btn=next_pb, jp_gen=jp_gen, pd_gain=best_pd_used)
                while psess.u_idx < u_pd_stop:
                    psess.step_once()
                cur_u_chunks = C.dump_mutable(us_gen, cu)
                cur_j_chunks = C.dump_mutable(jp_gen, cj)
                cur_u_idx = psess.u_idx
                cur_jp_prefix = prefix_to_snap + best_hop_res["best_seq"] + C.pads_to_tuples(psess.jp_pads)
                cur_prev_btn = psess.prev_jp_btn
                cur_eval = run_lockstep_eval(
                    us_gen, jp_gen, cu, cj, cur_u_chunks, cur_j_chunks, cur_u_idx, u_target,
                    us_pads, visit, exp_next, us_cs0, us_sf0, jp_cs0, jp_sf0, prev_btn0=cur_prev_btn,
                    pos_diff_thresh=18.0, pd_gain=best_pd_used,
                )
            else:
                cur_u_chunks = next_u_c
                cur_j_chunks = next_j_c
                cur_u_idx = next_u_i
                cur_jp_prefix = prefix_to_snap + best_hop_res["best_seq"]
                cur_prev_btn = next_pb
                cur_eval = next_eval
            if best_hop_res["best_loss"] < 35.0:
                best_hop_state = (cur_u_chunks, cur_j_chunks, cur_u_idx, list(cur_jp_prefix), cur_prev_btn)
                best_hop_eval = cur_eval
        else:
            break

    # ------------------------------------------------------------------
    # Strategy 4: Direct Tail-to-Star-and-Exit Optimizer
    # ------------------------------------------------------------------
    rem_time = max_visit_sec - (time.time() - t0_visit)
    if rem_time >= 5.0:
        # Start from the last CLEAN hop state (never after a coin-dropping blowup!)
        bh_uc, bh_jc, bh_ui, bh_pre, bh_pb = best_hop_state
        fd_obj = best_hop_eval["first_any_diff"] or best_hop_eval["first_pos_diff"]
        t_tail = max(bh_ui, (fd_obj["us_frame"] - 20) if fd_obj else bh_ui)
        if t_tail > bh_ui and t_tail < u_target - 5:
            u_tc, j_tc, u_ti, j_mid, pb_ti = replay_prefix_and_snapshot(
                us_gen, jp_gen, cu, cj, bh_uc, bh_jc, bh_ui, None, t_tail, us_pads, bh_pb
            )
            tail_prefix = bh_pre + j_mid
        else:
            u_tc, j_tc, u_ti, tail_prefix, pb_ti = bh_uc, bh_jc, bh_ui, bh_pre, bh_pb

        tail_len = max(160, min(900, u_target - u_ti + 260))
        if u_target - u_ti <= 900 or vi in (3, 37, 38, 40, 47, 65, 74):
            # Override fallback target for known JP-divergent star positions!
            fb_target = us_grab_pos
            target_bhvs = None
            if vi == 3:  # CCM S2: Tuxie's Mother delivery -> JP star at (3500, -4300, 4650)!
                fb_target = (3275.0, -4646.0, 4737.0)
                target_bhvs = {C.JP_BHV_SPAWNED_STAR}
            elif vi in (38, 47):  # Castle MIPS
                target_bhvs = {C.JP_BHV_MIPS, C.JP_BHV_TOAD_MESSAGE, C.JP_BHV_SPAWNED_STAR, C.JP_BHV_STAR}
            elif vi == 74:  # Castle Toad 2
                target_bhvs = {C.JP_BHV_TOAD_MESSAGE, C.JP_BHV_SPAWNED_STAR, C.JP_BHV_STAR}

            base_tail = C.pads_to_tuples(us_pads[u_ti:min(u_target, u_ti + tail_len)])
            if len(base_tail) < tail_len:
                base_tail = base_tail + [(0, 0, 0)] * (tail_len - len(base_tail))
            s4 = pool.run_strategy4_direct_tail(
                j_tc, base_tail, visit, exp_next,
                req_sb, req_sf, jp_cs0, jp_sf0,
                fallback_target=fb_target,
                target_bhvs=target_bhvs,
                need_coins=100 if us_max_coins >= 100 else 0,
                need_rc=8 if us_max_rc >= 8 else 0,
                pop_size=56, generations=28, seed=vi * 777 + 13,
                time_budget=min(35.0, rem_time),
            )
            if s4["passed"]:
                full_jp = tail_prefix + s4["jp_tuples"]
                print(f"    [S4 WIN] V{vi:03d} via {s4['method']} (jp_len={len(full_jp)}f)", flush=True)
                return {
                    "passed": True, "method": f"S4_{s4['method']}",
                    "cp_used": active_cp_used, "jp_tuples": full_jp, "end_dist": 0.0,
                }
            else:
                print(f"    [S4 FAIL] V{vi:03d} min_dist={s4.get('best_min_dist')}", flush=True)

    # Final Strategy 5 fallback: Native 14-thread Rust splice (if not yet tried on this entry/S2-seeded state!)
    if os.path.exists(RUST_BIN):
        if s2_best_prog is not None:
            r_res = _try_rust_splice(
                tl_sec=45, tag="s2seed",
                u_c=cur_u_chunks, j_c=cur_j_chunks, u_i=cur_u_idx,
                pre_jp=cur_jp_prefix, cp_u=active_cp_used,
            )
            if r_res is not None:
                return r_res
        if not rust_tried_entry:
            r_res = _try_rust_splice(tl_sec=45, tag="entry")
            if r_res is not None:
                return r_res

    return {
        "passed": False,
        "diag": {
            "visit_idx": vi,
            "level": visit["level_name"],
            "us_dur": us_dur,
            "s1_first_pos_diff": fpd,
            "s1_first_coin_diff": fcd,
            "s1_jp_coins": s1["jp_coins"],
            "s1_us_coins": s1["us_coins"],
            "s1_jp_stars": s1["jp_stars"],
            "s1_us_stars": s1["us_stars"],
            "s1_end_dist": s1["end_dist"],
            "us_grab_pos": [round(x, 1) for x in us_grab_pos],
        },
    }


def main():
    parser = argparse.ArgumentParser(description="Continuous Power-On JP 120-Star Chain Builder")
    parser.add_argument("--workers", type=int, default=14)
    parser.add_argument("--resume", action="store_true", help="Resume from highest checkpoint in chain/progress.json")
    parser.add_argument("--start-visit", type=int, default=0)
    parser.add_argument("--end-visit", type=int, default=108)
    parser.add_argument("--max-visit-sec", type=float, default=75.0)
    args = parser.parse_args()

    os.makedirs(C.CHAIN_DIR, exist_ok=True)
    progress_path = os.path.join(C.CHAIN_DIR, "progress.json")

    hdr, us_pads = C.load_m64(C.US_M64)
    route = json.load(open(C.ROUTE_JSON))
    visits = route["visits"]
    raw_segs = route["raw_level_segments"]
    next_lvl_by_exit = {raw_segs[i]["exit_frame"]: raw_segs[i + 1]["level"] for i in range(len(raw_segs) - 1)}
    next_area_by_exit = {raw_segs[i]["exit_frame"]: raw_segs[i + 1]["entry_area"] for i in range(len(raw_segs) - 1)}

    print("Loading US & JP WASM engines...", flush=True)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    cu_scratch = us_gen.create_game()
    cj_scratch = jp_gen.create_game()

    records = []
    start_vi = args.start_visit

    if args.resume and os.path.exists(progress_path):
        prev = json.load(open(progress_path))
        if prev.get("visits"):
            records = prev["visits"]
            last = records[-1]
            start_vi = last["visit_idx"] + 1
            ckpt_m64 = os.path.join(C.CHAIN_DIR, f"v{last['visit_idx']:03d}.m64")
            print(
                f"RESUMING from V{last['visit_idx']:03d} ({last['level_name']}, {last['stars']} stars, "
                f"jp={last['jp_frame']}f, us={last['us_frame']}f, delta={last['cum_delta']:+d}f) -> verifying {ckpt_m64}...",
                flush=True,
            )
            _, jp_pads = C.load_m64(ckpt_m64)
            g_jp = jp_gen.create_game()
            for p in jp_pads:
                g_jp.step_game(p)
            g_us = us_gen.create_game()
            u_idx = last["us_frame"]
            for f in range(u_idx):
                g_us.step_game(us_pads[f])
            sj_chk = C.FastState(g_jp, C.JP)
            assert sj_chk.stars == last["stars"], f"Checkpoint replay star mismatch: {sj_chk.stars} != {last['stars']}"
            print(f"  Verified continuous replay from Frame 0: {sj_chk.stars} stars at frame {len(jp_pads)}!", flush=True)
        else:
            g_us, u_idx, g_jp, jp_pads = C.boot_us_and_jp(us_gen, jp_gen, us_pads)
    else:
        g_us, u_idx, g_jp, jp_pads = C.boot_us_and_jp(us_gen, jp_gen, us_pads)
        print(f"Booted JP cleanly in {len(jp_pads)}f (US={u_idx}f, delta={len(jp_pads) - u_idx:+d}f)", flush=True)

    sess = C.LockstepSession(g_us, u_idx, g_jp, us_pads, jp_pads_out=jp_pads, prev_jp_btn=jp_pads[-1].button, jp_gen=jp_gen)

    print(f"Starting {args.workers}-worker SplicerPool...", flush=True)
    pool = SplicerPool(workers=args.workers)

    try:
        for vi in range(start_vi, min(len(visits), args.end_visit + 1)):
            tv0 = time.time()
            v = visits[vi]
            exp_next = next_lvl_by_exit.get(v["exit_frame"])
            exp_next_area = next_area_by_exit.get(v["exit_frame"])
            u_entry = v["entry_frame"]
            u_target = min(len(us_pads), v["exit_frame"] + 2)

            # Save state right before hub transition (in case hub needs Strategy 6 bridge!)
            pre_hub_u_chunks = C.dump_mutable(us_gen, sess.g_us)
            pre_hub_j_chunks = C.dump_mutable(jp_gen, sess.g_jp)
            pre_hub_u_idx = sess.u_idx
            pre_hub_j_len = len(sess.jp_pads)
            pre_hub_prev_btn = sess.prev_jp_btn

            # Walk hub transition from current u_idx to v["entry_frame"], capturing checkpoints
            hub_cps = {}
            while sess.u_idx < u_entry:
                rem = u_entry - sess.u_idx
                if "save_menu" not in hub_cps and sess.su.in_save_menu() and sess.sj.in_save_menu():
                    if sess.u_idx < len(us_pads) and (us_pads[sess.u_idx].button & (C.A_BTN | C.START_BTN)):
                        hub_cps["save_menu"] = {
                            "u_chunks": C.dump_mutable(us_gen, sess.g_us),
                            "j_chunks": C.dump_mutable(jp_gen, sess.g_jp),
                            "u_idx": sess.u_idx,
                            "j_len": len(sess.jp_pads),
                            "prev_btn": sess.prev_jp_btn,
                        }
                if "act_select" not in hub_cps and sess.su.act_select and sess.sj.act_select:
                    if sess.u_idx < len(us_pads) and (us_pads[sess.u_idx].button & (C.A_BTN | C.START_BTN)):
                        hub_cps["act_select"] = {
                            "u_chunks": C.dump_mutable(us_gen, sess.g_us),
                            "j_chunks": C.dump_mutable(jp_gen, sess.g_jp),
                            "u_idx": sess.u_idx,
                            "j_len": len(sess.jp_pads),
                            "prev_btn": sess.prev_jp_btn,
                        }
                if "hub_idle" not in hub_cps and sess.su.level in C.HUB_LEVELS and sess.sj.level == sess.su.level:
                    if not sess.su.busy() and not sess.sj.busy() and sess.su.action == C.ACT_IDLE and sess.sj.action == C.ACT_IDLE:
                        hub_cps["hub_idle"] = {
                            "u_chunks": C.dump_mutable(us_gen, sess.g_us),
                            "j_chunks": C.dump_mutable(jp_gen, sess.g_jp),
                            "u_idx": sess.u_idx,
                            "j_len": len(sess.jp_pads),
                            "prev_btn": sess.prev_jp_btn,
                        }
                if "hub_pre_entry" not in hub_cps and 25 <= rem <= 45 and sess.su.level in C.HUB_LEVELS and sess.sj.level == sess.su.level:
                    if not sess.su.busy() and not sess.sj.busy():
                        hub_cps["hub_pre_entry"] = {
                            "u_chunks": C.dump_mutable(us_gen, sess.g_us),
                            "j_chunks": C.dump_mutable(jp_gen, sess.g_jp),
                            "u_idx": sess.u_idx,
                            "j_len": len(sess.jp_pads),
                            "prev_btn": sess.prev_jp_btn,
                        }
                sess.step_once()

            # Check if JP cleanly entered v["level"] (or if we need Strategy 6 Hub Re-Alignment Bridge!)
            if sess.sj.level != v["level"] or (sess.su.act != 0 and sess.sj.act != sess.su.act):
                # Try up to 25 extra neutral/A frames in case JP is 1-5 frames behind entering the warp/act-select
                for _ in range(25):
                    if sess.sj.level == v["level"] and (sess.su.act == 0 or sess.sj.act == sess.su.act):
                        break
                    p = C.save_menu_mash_pad(sess.sj, sess.prev_jp_btn) if (sess.sj.act_select or sess.sj.in_save_menu() or sess.sj.in_blocking_dialog()) else C.NEUTRAL_PAD
                    sess._step_jp(p)

            if sess.sj.level != v["level"] or (sess.su.act != 0 and sess.sj.act != sess.su.act):
                print(
                    f"  [S6 HUB BRIDGE] V{vi:03d} JP missed entry (lvl={sess.sj.level} vs {v['level']}, act={sess.sj.act} vs {sess.su.act}) — bridging...",
                    flush=True,
                )
                us_goal = {
                    "pos": sess.su.pos, "vel": sess.su.vel, "yaw": sess.su.yaw,
                    "level": sess.su.level, "area": sess.su.area,
                }
                base_hub = C.pads_to_tuples(us_pads[pre_hub_u_idx:u_entry])
                s6 = pool.run_strategy6_hub_bridge(
                    pre_hub_j_chunks, base_hub, v["level"], sess.su.act, us_goal,
                    pop_size=56, generations=18, seed=vi * 314 + 7, time_budget=20.0,
                )
                if s6["passed"]:
                    del sess.jp_pads[pre_hub_j_len:]
                    C.restore_mutable(jp_gen, sess.g_jp, pre_hub_j_chunks)
                    sess.sj.refresh_base()
                    sess.prev_jp_btn = pre_hub_prev_btn
                    for (b, sx, sy) in s6["jp_tuples"]:
                        sess._step_jp(GamePad(b, sx, sy))
                    print(f"    [S6 WIN] Bridged into V{vi:03d} ({v['level_name']} act={v['act']}) in {len(s6['jp_tuples'])}f!", flush=True)
                else:
                    print(f"    [S6 FAIL] Could not bridge into V{vi:03d} ({v['level_name']}). Stopping.", flush=True)
                    save_progress(progress_path, records, stuck_info={"visit_idx": vi, "reason": "hub_bridge_failed"})
                    break

            # Snapshot exact visit entry!
            u_entry_chunks = C.dump_mutable(us_gen, sess.g_us)
            j_entry_chunks = C.dump_mutable(jp_gen, sess.g_jp)
            u_entry_idx = sess.u_idx
            j_entry_len = len(sess.jp_pads)
            prev_btn_entry = sess.prev_jp_btn
            us_cs0, us_sf0 = sess.su.course_stars, sess.su.save_flags
            jp_cs0, jp_sf0 = sess.sj.course_stars, sess.sj.save_flags

            sol = solve_visit(
                pool, us_gen, jp_gen, cu_scratch, cj_scratch, us_pads, v, exp_next,
                u_entry_chunks, j_entry_chunks, u_entry_idx, prev_btn_entry,
                hub_cps, us_cs0, us_sf0, jp_cs0, jp_sf0,
                max_visit_sec=args.max_visit_sec, exp_next_area=exp_next_area,
            )

            if not sol["passed"]:
                # Dump exact continuous JP savestate + diagnostics so we can iterate cleanly!
                stuck_bin = os.path.join(C.CHAIN_DIR, f"stuck_v{vi:03d}_jp.bin")
                stuck_json = os.path.join(C.CHAIN_DIR, f"stuck_v{vi:03d}.json")
                C.restore_mutable(jp_gen, cj_scratch, j_entry_chunks)
                mem = cj_scratch.memory.data_ptr(cj_scratch.store)
                sz = cj_scratch.memory.data_len(cj_scratch.store)
                with open(stuck_bin, "wb") as fp:
                    fp.write(bytes(mem[:sz]))
                with open(stuck_json, "w") as fp:
                    json.dump(sol["diag"], fp, indent=2)
                print(
                    f"\n[STUCK] V{vi:03d} {v['level_name']} ({v['stars_before']}->{v['stars_after']}★) — saved {stuck_json} & {stuck_bin}",
                    flush=True,
                )
                save_progress(progress_path, records, stuck_info=sol["diag"])
                break

            # Apply winning JP input sequence onto live continuous session!
            cp_used = sol["cp_used"]
            if cp_used == "entry":
                del sess.jp_pads[j_entry_len:]
                C.restore_mutable(jp_gen, sess.g_jp, j_entry_chunks)
                sess.sj.refresh_base()
                sess.prev_jp_btn = prev_btn_entry
            else:
                cp = hub_cps[cp_used]
                del sess.jp_pads[cp["j_len"]:]
                C.restore_mutable(jp_gen, sess.g_jp, cp["j_chunks"])
                sess.sj.refresh_base()
                sess.prev_jp_btn = cp["prev_btn"]

            for (b, sx, sy) in sol["jp_tuples"]:
                sess._step_jp(GamePad(b, sx, sy))

            # Advance US to u_target cleanly!
            C.restore_mutable(us_gen, sess.g_us, u_entry_chunks)
            sess.su.refresh_base()
            sess.u_idx = u_entry_idx
            while sess.u_idx < u_target:
                sess._step_us()

            # Verify continuous state!
            assert C.check_visit_passed(v, sess.su, sess.sj, us_cs0, us_sf0, jp_cs0, jp_sf0, expected_next_level=exp_next), \
                f"Post-apply verification FAILED on V{vi:03d}!"
            if exp_next_area is not None and exp_next is not None and sess.sj.level == exp_next:
                assert sess.sj.area == exp_next_area, f"Post-apply area mismatch on V{vi:03d}: {sess.sj.area} != {exp_next_area}"

            jp_frame = len(sess.jp_pads)
            us_frame = sess.u_idx
            cum_delta = jp_frame - us_frame
            prev_cum = records[-1]["cum_delta"] if records else -67
            visit_delta = cum_delta - prev_cum
            end_dist = round(sess.su.pos_dist(sess.sj), 2) if sess.su.level == sess.sj.level else 99999.0

            rec = {
                "visit_idx": vi,
                "level": v["level"],
                "level_name": v["level_name"],
                "act": v["act"],
                "stars_collected": [f"{s['course_name']}:{s['star_label']}" for s in v["stars_collected"]],
                "jp_frame": jp_frame,
                "us_frame": us_frame,
                "cum_delta": cum_delta,
                "visit_delta": visit_delta,
                "stars": sess.sj.stars,
                "save_flags": hex(sess.sj.save_flags),
                "method": sol["method"],
                "end_dist": end_dist,
                "elapsed_sec": round(time.time() - tv0, 2),
            }
            records.append(rec)

            # Save checkpoint .m64 + progress.json!
            ckpt_m64 = os.path.join(C.CHAIN_DIR, f"v{vi:03d}.m64")
            C.save_m64(ckpt_m64, hdr, sess.jp_pads)
            save_progress(progress_path, records, stuck_info=None)

            print(
                f"[PASS V{vi:03d}/108] {v['level_name']:8s} {str(rec['stars_collected']):26s} | "
                f"{rec['stars']:3d}★ | JP={jp_frame:6d} US={us_frame:6d} (v={visit_delta:+4d}f, cum={cum_delta:+5d}f) | "
                f"dist={end_dist:5.1f} | {sol['method']} ({rec['elapsed_sec']}s)",
                flush=True,
            )

    finally:
        pool.close()

    # Write latest continuous .m64 alias
    if records:
        final_m64 = os.path.join(C.OUT_DIR, "7310M-120star-jp-continuous.m64")
        C.save_m64(final_m64, hdr, sess.jp_pads)
        last = records[-1]
        print(
            f"\n=== CHAIN SUMMARY ===\n"
            f"Visits passed: {len(records)}/109 | Stars: {last['stars']}/120\n"
            f"JP frames: {last['jp_frame']} vs US frames: {last['us_frame']} (cum_delta={last['cum_delta']:+d}f)\n"
            f"Saved: {final_m64}\n"
            f"Progress: {progress_path}",
            flush=True,
        )


if __name__ == "__main__":
    main()
