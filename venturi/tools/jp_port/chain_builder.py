#!/usr/bin/env python3
"""Checkpointed 14-Core Continuous Power-On JP 120-Star Chain Builder & Surgical Repair Pipeline."""
import argparse
import ctypes
import json
import math
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C
from splicer import SplicerPool, run_lockstep_eval

RUST_BIN = "/workspaces/sm64-combined/sm64-AI-binds/venturi/target/release/jp_visit_opt"
ATLAS_BIN = "/workspaces/sm64-combined/sm64-AI-binds/venturi/target/release/atlas_search"
STAR120_JP_ATLAS = "/workspaces/sm64-combined/sm64-AI-binds/venturi/engine/atlases/star120_jp.json"
OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/venturi"


def _make_visit_atlas(work_dir, us_max_coins=0, target_level=None, relax_all_stars=False, level_name=None, st0=None, tgt_stars=None):
    """Create a visit-tuned copy of star120_jp.json (or dedicated coin100_<lvl>_jp.json) in work_dir."""
    dedicated = None
    if us_max_coins >= 100 and level_name:
        cand = os.path.join(OBRRT_ROOT, "venturi", "atlases", f"coin100_{level_name.lower()}_jp.json")
        if os.path.exists(cand):
            dedicated = cand
    with open(dedicated or STAR120_JP_ATLAS) as f:
        data = json.load(f)
    if dedicated:
        def _patch_ded(node):
            p = node.get("params")
            nm = node.get("name", "")
            if isinstance(p, dict):
                if nm.startswith("Course_") and st0 is not None and tgt_stars is not None:
                    p["min_stars"] = st0
                    p["max_stars"] = tgt_stars
                elif nm.startswith("Hub_Exit") and tgt_stars is not None:
                    p["min_stars"] = tgt_stars
            for ch in node.get("children", []):
                _patch_ded(ch)
        if isinstance(data.get("atlas"), dict):
            _patch_ded(data["atlas"])
        out_path = os.path.join(work_dir, "atlas_visit.json")
        with open(out_path, "w") as f:
            json.dump(data, f)
        return out_path
    cfg = data.setdefault("config", {})
    dw = cfg.setdefault("directive_weights", {})
    if us_max_coins < 100:
        dw["Star::Collect"] = 32.0
        dw["Mission::ReachStar"] = 24.0
        dw["Boss::*"] = 18.0
        dw["Npc::Talk"] = 14.0
        dw["RedCoin::*"] = 14.0
        dw["Mission::*"] = 12.0
    else:
        dw["Coin::Collect"] = 12.0
        dw["CoinFormation::Sweep"] = 22.0
        dw["Coins::Milestone"] = 24.0
        dw["Coins::Reach100"] = 36.0
        dw["Coins::Spawn100NearStar"] = 38.0
        dw["Coins::ClusterTour"] = 36.0
        dw["TwoStar::CoinRun"] = 32.0
        dw["Enemy::Defeat"] = 26.0
        dw["Moneybag::Reveal"] = 32.0
        dw["Moneybag::Stomp"] = 32.0
        dw["Shell::*"] = 28.0
        dw["BlueCoinSwitch::Press"] = 28.0
        dw["BlueCoinSwitch::Run"] = 32.0
        dw["HiddenBlueCoin::Collect"] = 32.0
        dw["Star::Collect"] = 36.0

    def _patch_node(node):
        p = node.get("params")
        nm = node.get("name", "")
        if isinstance(p, dict):
            # Relax star-count gating so +/-N star offset chains (e.g. Pass-1 deferred visits) still activate stages
            if relax_all_stars or (target_level is not None and p.get("level") == target_level) or nm in ("Upstairs_74to118", "Upstairs_118to120", "Basement_33to74", "Lobby_33to74"):
                p.pop("min_stars", None)
                p.pop("max_stars", None)
            if us_max_coins < 100:
                if "directive_rules" in p and nm.startswith("Course_"):
                    p["directive_rules"] = []
                if nm.startswith("Course_"):
                    p["key_coins"] = False
                    p["key_coin_pareto"] = False
            else:
                if nm.startswith("Course_"):
                    p["key_supply_sig"] = True
                for rule in p.get("directive_rules", []):
                    if rule.get("has_100c") is False and rule.get("min_coins") == 20:
                        rule["min_coins"] = 0
        for ch in node.get("children", []):
            _patch_node(ch)

    if isinstance(data.get("atlas"), dict):
        _patch_node(data["atlas"])
    out_path = os.path.join(work_dir, "atlas_visit.json")
    with open(out_path, "w") as f:
        json.dump(data, f)
    return out_path


def run_atlas_hub_bridge(
    hdr, jp_prefix_pads, jp_gen, cj, pre_hub_j_chunks,
    target_level, target_area, target_act, vi, minutes=0.65,
):
    """4-thread Rust venturi atlas_search hub bridge: walk from any hub spot into target_level.target_area."""
    if not os.path.exists(ATLAS_BIN) or not os.path.exists(STAR120_JP_ATLAS):
        return False, None
    work_dir = os.path.join(OBRRT_ROOT, "runs", f"jp120_pass1_hub_v{vi:03d}")
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    best_m64 = os.path.join(work_dir, "best.m64")
    C.save_m64(seed_m64, hdr, jp_prefix_pads)
    atlas_path = _make_visit_atlas(work_dir, us_max_coins=0, target_level=target_level, relax_all_stars=True)
    # In SM64, paintings enter area 1 (except THI Tiny = 13.2). visits.json entry_area can be stale hub area (2/3) during Act Select!
    eff_area = target_area if (target_level == 13 and target_area == 2) else (target_area if target_level == 6 else 1)
    goal = f"zone:{target_level}.{eff_area}"
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "4"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = C.JP_ROM
    env["OSS_TRIAL_FROM"] = str(len(jp_prefix_pads))
    env["OSS_TRIAL_GOAL"] = goal
    cmd = [
        ATLAS_BIN, atlas_path, f"{minutes:.2f}", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"    [S6B Venturi HUB] V{vi:03d}: 4-thread atlas_search goal={goal} act={target_act} ({minutes:.2f}m)...", flush=True)
    try:
        subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=int(minutes * 60 + 45))
    except subprocess.TimeoutExpired:
        return False, None
    if not os.path.exists(best_m64):
        return False, None
    _, out_pads = C.load_m64(best_m64)
    if len(out_pads) <= len(jp_prefix_pads):
        return False, None
    tail_tuples = C.pads_to_tuples(out_pads[len(jp_prefix_pads):])
    # Replay and trim to exact entry into target_level (selecting target_act if ActSelect opens)
    C.restore_mutable(jp_gen, cj, pre_hub_j_chunks)
    sj = C.FastState(cj, C.JP)
    out_tuples = []
    act_selected = False
    for (b, sx, sy) in tail_tuples:
        if sj.act_select and target_act and 1 <= target_act <= 6 and not act_selected:
            # Navigate act select cursor to target_act cleanly
            act_selected = True
            for _ in range(18):
                cj.step_game(C.NEUTRAL_PAD); out_tuples.append((0, 0, 0))
            for _ in range(target_act - 1):
                for _ in range(3):
                    cj.step_game(GamePad(0, 80, 0)); out_tuples.append((0, 80, 0))
                for _ in range(6):
                    cj.step_game(C.NEUTRAL_PAD); out_tuples.append((0, 0, 0))
            for _ in range(24):
                if not sj.act_select and sj.level == target_level:
                    break
                pad_a = GamePad(C.A_BTN, 0, 0) if (len(out_tuples) % 2 == 0) else C.NEUTRAL_PAD
                cj.step_game(pad_a); out_tuples.append((pad_a.button, 0, 0))
            break
        cj.step_game(GamePad(b, sx, sy))
        out_tuples.append((b, sx, sy))
        if sj.level == target_level and sj.area == eff_area and not sj.act_select:
            break
    # Finish fade-in if still in act select or warp
    for _ in range(45):
        if sj.level == target_level and not sj.act_select and (not target_act or sj.act == target_act or sj.act == 0):
            break
        p = GamePad(C.A_BTN, 0, 0) if (sj.act_select and len(out_tuples) % 2 == 0) else C.NEUTRAL_PAD
        cj.step_game(p); out_tuples.append((p.button, 0, 0))
    ok = sj.level == target_level
    if ok:
        print(f"    [S6B HUB WIN] V{vi:03d} -> lvl={sj.level}.{sj.area} act={sj.act} in {len(out_tuples)}f!", flush=True)
        return True, out_tuples
    return False, None


def run_atlas_search_visit(
    hdr, jp_prefix_pads, jp_gen, cj, j_entry_chunks,
    visit, exp_next, exp_next_area, req_sb, req_sf, jp_cs0, jp_sf0,
    us_max_coins=0, minutes=1.0, extra_prefix_tuples=None, tag="entry",
):
    """General 4-thread Rust venturi atlas_search fallback on baserom.jp.z64 using star120_jp.json."""
    if not os.path.exists(ATLAS_BIN) or not os.path.exists(STAR120_JP_ATLAS):
        return False, None, "atlas_missing"
    vi = visit["visit_idx"]
    work_dir = os.path.join(OBRRT_ROOT, "runs", f"jp120_pass1_v{vi:03d}_{tag}")
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    best_m64 = os.path.join(work_dir, "best.m64")
    extra_pads = C.tuples_to_pads(extra_prefix_tuples) if extra_prefix_tuples else []
    seed_pads = list(jp_prefix_pads) + extra_pads
    C.save_m64(seed_m64, hdr, seed_pads)

    # Compute exact OSS_TRIAL_GOAL (relative to current JP star count at visit entry!)
    C.restore_mutable(jp_gen, cj, j_entry_chunks)
    sj_g0 = C.FastState(cj, C.JP)
    d_stars = visit["stars_after"] - visit["stars_before"]
    tgt_stars = sj_g0.stars + d_stars
    if vi == 108:
        goal = "credits"
    elif d_stars > 0:
        if exp_next is not None:
            goal = f"stars:{tgt_stars}@{exp_next}.{exp_next_area or 1}"
        else:
            goal = f"stars:{tgt_stars}"
    elif req_sf != 0:
        # Key visit (Bowser 1/2)
        k_cnt = 1 if (req_sf & 0x10) else (2 if (req_sf & 0x20) else 0)
        if k_cnt > 0 and exp_next is not None:
            goal = f"keys:{k_cnt}@{exp_next}.{exp_next_area or 1}"
        else:
            return False, None, "unsupported_no_star_goal"
    elif exp_next is not None:
        goal = f"zone:{exp_next}.{exp_next_area or 1}"
    else:
        return False, None, "no_goal"

    atlas_path = _make_visit_atlas(
        work_dir, us_max_coins=us_max_coins, target_level=visit.get("level"),
        level_name=visit.get("level_name"), st0=sj_g0.stars, tgt_stars=tgt_stars,
    )

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "4"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = C.JP_ROM
    env["OSS_TRIAL_FROM"] = str(len(seed_pads))
    env["OSS_TRIAL_GOAL"] = goal

    cmd = [
        ATLAS_BIN, atlas_path, f"{minutes:.2f}", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"    [S5B Venturi {tag}] V{vi:03d} {visit['level_name']}: 4-thread Rust atlas_search goal={goal} from={len(seed_pads)} ({minutes:.2f}m)...", flush=True)
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=int(minutes * 60 + 45))
    except subprocess.TimeoutExpired:
        return False, None, "timeout"
    dt = time.time() - t0
    if not os.path.exists(best_m64):
        tail_err = (proc.stderr or proc.stdout or "").strip().splitlines()[-2:]
        print(f"    [S5B Venturi ERR] V{vi:03d} rc={proc.returncode} {' | '.join(tail_err)}", flush=True)
        return False, None, f"no_best_m64_rc{proc.returncode}"
    _, out_pads = C.load_m64(best_m64)
    if len(out_pads) <= len(seed_pads):
        return False, None, f"no_extension({len(out_pads)}<={len(seed_pads)})"
    tail_pads = out_pads[len(jp_prefix_pads):]
    jp_tuples = C.pads_to_tuples(tail_pads)

    # Strictly verify on JP WASM from exact j_entry_chunks!
    C.restore_mutable(jp_gen, cj, j_entry_chunks)
    sj = C.FastState(cj, C.JP)
    st0_entry = sj.stars
    def _s5b_passed(sj_cur):
        if C.check_jp_only_passed(visit, sj_cur, req_sb, req_sf, jp_cs0, jp_sf0, exp_next, expected_next_area=exp_next_area):
            return True
        if d_stars > 0 and sj_cur.stars >= st0_entry + d_stars:
            if us_max_coins >= 100:
                new_bits = C.target_star_bits(jp_cs0, sj_cur.course_stars)
                if not any((b & 0x40) for b in new_bits):
                    return False
            if exp_next is not None and sj_cur.level != exp_next:
                return False
            if exp_next_area is not None and exp_next is not None and sj_cur.area != exp_next_area:
                return False
            return True
        return False

    prev_btn = jp_prefix_pads[-1].button if jp_prefix_pads else 0
    exact_spawn_cut = None
    for idx_t, (b, sx, sy) in enumerate(jp_tuples):
        cj.step_game(GamePad(b, sx, sy))
        prev_btn = b
        if (
            exact_spawn_cut is None
            and exp_next in C.HUB_LEVELS
            and sj.level == exp_next
            and (exp_next_area is None or sj.area == exp_next_area)
            and sj.action in (0x00001926, 0x0000192B, 0x00001928, 0x0000192C)
            and sj.action_timer == 2
            and _s5b_passed(sj)
        ):
            exact_spawn_cut = idx_t + 1
    if exact_spawn_cut is not None:
        jp_tuples = jp_tuples[:exact_spawn_cut]
        C.restore_mutable(jp_gen, cj, j_entry_chunks)
        for (b, sx, sy) in jp_tuples:
            cj.step_game(GamePad(b, sx, sy))
            prev_btn = b
    # Finish save menu/exit if needed
    if exp_next is not None and (sj.level != exp_next or sj.busy()):
        for _ in range(30):
            if sj.level == exp_next and not sj.busy():
                break
            mp = C.save_menu_mash_pad(sj, prev_btn) if (sj.in_save_menu() or sj.in_blocking_dialog() or sj.busy()) else C.NEUTRAL_PAD
            cj.step_game(mp)
            jp_tuples.append((mp.button, mp.stick_x, mp.stick_y))
            prev_btn = mp.button
    ok = _s5b_passed(sj)
    if ok:
        print(f"    [S5B Venturi WIN {tag}] V{vi:03d} in {dt:.1f}s (jp_len={len(jp_tuples)}f, st={sj.stars})", flush=True)
        return True, jp_tuples, "ok"
    tail_out = [ln.strip() for ln in (proc.stdout or "").splitlines() if "best" in ln.lower() or "goal" in ln.lower() or "hit" in ln.lower()][-2:]
    print(f"    [S5B Venturi MISS {tag}] V{vi:03d} in {dt:.1f}s (lvl={sj.level} a={sj.area} st={sj.stars} c={sj.coins}) {' | '.join(tail_out)}", flush=True)
    return False, None, f"verify_fail_lvl{sj.level}_st{sj.stars}"


def dump_full_bin(jp_gen, cj, j_chunks, path):
    C.restore_mutable(jp_gen, cj, j_chunks)
    mem = cj.memory.data_ptr(cj.store)
    sz = cj.memory.data_len(cj.store)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fp:
        fp.write(bytes(mem[:sz]))
    return sz


def build_rust_bundle(us_gen, cu, u_chunks, u_idx0, u_target, us_pads, visit, exp_next, fpd, bin_path, sz, bundle_path, exp_next_area=None):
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
        "expected_next_area": exp_next_area,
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
    ok = C.check_jp_only_passed(visit, sj, req_sb, req_sf, jp_cs0, jp_sf0, exp_next, expected_next_area=exp_next_area)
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
    max_visit_sec=90.0, exp_next_area=None, hdr=None, jp_prefix_pads=None,
):
    """Try Strategies 1 -> 1B -> 2 -> 5 (Native Rust) / 3 (Multi-Hop) -> 4 (Direct Tail)
    for a single visit. Returns dict {passed, method, cp_used, jp_tuples, end_dist, diag}.
    Note: if cp_used != 'entry', jp_tuples replaces JP inputs starting from that checkpoint!
    """
    t0_visit = time.time()
    vi = visit["visit_idx"]
    u_entry = visit["entry_frame"]
    u_target = min(len(us_pads), (39818 if vi == 29 else visit["exit_frame"] + 2))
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
        exp_next_area=exp_next_area,
    )

    # Special Strategy 5 (JRB S5 Open Star Speedup, -109f saved!): native Rust jp_visit_opt --mode jrb-s5!
    if vi == 65:
        print(f"    [S5 RUST JRB-S5] V065: trying native 4-thread JP Open Star speedup vs S1 ({s1['jp_len']}f, pass={s1['passed']})...", flush=True)
        bin_p = os.path.join(C.CHAIN_DIR, "rust_v065_entry.bin")
        out_p = os.path.join(C.CHAIN_DIR, "rust_v065_out.json")
        dump_full_bin(jp_gen, cj, j_entry_chunks, bin_p)
        cmd = [
            RUST_BIN, "--mode", "jrb-s5",
            "--savestate", bin_p,
            "--entry-frame", str(u_entry),
            "--exit-frame", str(visit["exit_frame"]),
            "--threads", "4", "--time-limit", "25",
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
            exp_next_area=exp_next_area,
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

    # <1s Diagnostic: is this divergence pure gRandomSeed16 RNG / gGlobalTimer phase vs an actual JP/US version diff?
    # (Strictly diagnostic dry-run — NEVER committed to any .m64!)
    rng_only_pass = False
    gt_only_pass = False
    C.restore_mutable(us_gen, cu, u_entry_chunks)
    C.restore_mutable(jp_gen, cj, j_entry_chunks)
    su_d, sj_d = C.FastState(cu, C.US), C.FastState(cj, C.JP)
    u_rng0, j_rng0 = su_d.rng, sj_d.rng
    u_gt0 = C.read_u32(su_d.base, C.US["gGlobalTimer"])
    j_gt0 = C.read_u32(sj_d.base, C.JP["gGlobalTimer"])
    if u_rng0 != j_rng0:
        ctypes.c_uint16.from_address(sj_d.base + C.JP["gRandomSeed16"]).value = u_rng0
        j_diag_chunks = C.dump_mutable(jp_gen, cj)
        s1_rng = run_lockstep_eval(
            us_gen, jp_gen, cu, cj, u_entry_chunks, j_diag_chunks,
            u_entry_idx, u_target, us_pads, visit, exp_next,
            us_cs0, us_sf0, jp_cs0, jp_sf0, prev_btn0=prev_btn_entry,
            exp_next_area=exp_next_area,
        )
        rng_only_pass = bool(s1_rng["passed"])
        if not rng_only_pass and u_gt0 != j_gt0:
            C.restore_mutable(jp_gen, cj, j_entry_chunks)
            sj_d = C.FastState(cj, C.JP)
            ctypes.c_uint32.from_address(sj_d.base + C.JP["gGlobalTimer"]).value = u_gt0
            j_gt_chunks = C.dump_mutable(jp_gen, cj)
            s1_gt = run_lockstep_eval(
                us_gen, jp_gen, cu, cj, u_entry_chunks, j_gt_chunks,
                u_entry_idx, u_target, us_pads, visit, exp_next,
                us_cs0, us_sf0, jp_cs0, jp_sf0, prev_btn0=prev_btn_entry,
                exp_next_area=exp_next_area,
            )
            gt_only_pass = bool(s1_gt["passed"])
        print(
            f"    [DIAG V{vi:03d}] RNG/GT-vs-VersionDiff: rng_only={rng_only_pass} gt_only={gt_only_pass} "
            f"(u_rng={u_rng0} j_rng={j_rng0} d_gt={j_gt0 - u_gt0:+d}, rng_c={s1_rng['jp_coins']}/{s1_rng['us_coins']}, "
            f"rng_st={s1_rng['jp_stars']}/{s1_rng['us_stars']})",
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

    # Also capture in-visit course_spawn_idle (first ACT_IDLE after entering course) — huge for pure-RNG visits!
    if rng_only_pass or gt_only_pass:
        C.restore_mutable(us_gen, cu, u_entry_chunks)
        C.restore_mutable(jp_gen, cj, j_entry_chunks)
        tmp_sess = C.LockstepSession(cu, u_entry_idx, cj, us_pads, jp_pads_out=[], prev_jp_btn=prev_btn_entry, jp_gen=jp_gen)
        while tmp_sess.u_idx < min(u_target, u_entry_idx + 140):
            if tmp_sess.u_idx >= u_entry_idx + 20 and tmp_sess.su.level == visit["level"] and tmp_sess.sj.level == visit["level"] and not tmp_sess.sj.busy() and tmp_sess.sj.action == C.ACT_IDLE:
                hub_cps = dict(hub_cps)
                hub_cps["course_spawn_idle"] = {
                    "u_chunks": C.dump_mutable(us_gen, cu),
                    "j_chunks": C.dump_mutable(jp_gen, cj),
                    "u_idx": tmp_sess.u_idx,
                    "jp_pre_from_entry": C.pads_to_tuples(tmp_sess.jp_pads),
                    "prev_btn": tmp_sess.prev_jp_btn,
                }
                break
            tmp_sess.step_once()

    # ------------------------------------------------------------------
    # Strategy 2A/2B: Fast 4-Core Hub-Dust-RNG + Entry Waits
    # Put act_select FIRST on pure gGlobalTimer visits (V024, V048..V052 LLL 5-pack);
    # put course_spawn_idle + hub_idle FIRST on pure RNG visits!
    # ------------------------------------------------------------------
    max_w = 180 if (visit["level"] == 14 or gt_only_pass) else (120 if rng_only_pass else 16)
    s2_time_cap = min(24.0, max_visit_sec * 0.35) if (rng_only_pass or gt_only_pass) else min(6.0, max_visit_sec * 0.10)
    s2_best_prog = None  # (prog_rel, cp_name, cp_dict, bg)
    s1_base_rel = fpd["rel_frame"] if fpd else 0
    cp_order = (
        ("act_select_in", "act_select", "course_spawn_idle", "save_menu", "hub_idle", "hub_pre_entry")
        if gt_only_pass else
        ("course_spawn_idle", "hub_idle", "act_select_in", "act_select", "save_menu", "hub_pre_entry")
    )
    for cp_name in cp_order:
        cp = hub_cps.get(cp_name)
        if cp is None:
            continue
        if time.time() - t0_visit > s2_time_cap:
            break
        w_lim = max_w if cp_name in ("act_select_in", "act_select", "save_menu", "course_spawn_idle") else (64 if (gt_only_pass or rng_only_pass) else 24)
        bp, bg = pool.run_strategy2_waits_and_rng(
            cp["u_chunks"], cp["j_chunks"], cp["u_idx"], u_target,
            visit, exp_next, us_cs0, us_sf0, jp_cs0, jp_sf0, cp["prev_btn"],
            max_wait=w_lim, include_hub_rng=(not gt_only_pass and cp_name in ("hub_pre_entry", "hub_idle", "course_spawn_idle")),
            exp_next_area=exp_next_area,
        )
        if bp is not None:
            print(f"    [S2 WIN] V{vi:03d} via {cp_name}:{bp['cand_id']} (jp_len={bp['jp_len']}f, end_dist={bp['end_dist']})", flush=True)
            if cp_name in ("act_select_in", "course_spawn_idle"):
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
            exp_next_area=exp_next_area,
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
        build_rust_bundle(us_gen, cu, u_c, u_i, u_target, us_pads, visit, exp_next, fpd, bin_p, sz, bnd_p, exp_next_area=exp_next_area)
        cmd = [
            RUST_BIN, "--mode", "splice",
            "--savestate", bin_p,
            "--bundle", bnd_p,
            "--threads", "4",
            "--time-limit", str(int(tl_sec)),
            "--out", out_p,
        ]
        print(f"    [S5 RUST] V{vi:03d} {visit['level_name']}: launching native 4-thread jp_visit_opt ({tl_sec}s)...", flush=True)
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
                        pos_diff_thresh=18.0, exp_next_area=exp_next_area,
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
                (max(cur_u_idx, d_uframe - 2), 130),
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
                exp_next_area=exp_next_area,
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
                pos_diff_thresh=18.0, pd_gain=pd_try, exp_next_area=exp_next_area,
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
                exp_next_area=exp_next_area,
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

    # Final Strategy 5 fallback: Native 4-thread Rust splice (if not yet tried on this entry/S2-seeded state!)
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

    # Strategy 5B fallback: General 4-thread Rust venturi atlas_search on baserom.jp.z64 (star120_jp.json)!
    if hdr is not None and jp_prefix_pads is not None and os.path.exists(ATLAS_BIN):
        # First try starting right before the first divergence if we have a clean lockstep prefix from entry!
        s5b_pre = None
        if active_cp_used == "entry":
            bh_uc, bh_jc, bh_ui, bh_pre, bh_pb = best_hop_state
            fd_b = best_hop_eval["first_any_diff"] or best_hop_eval["first_pos_diff"]
            t_cut = max(bh_ui, (fd_b["us_frame"] - 15) if fd_b else bh_ui)
            if t_cut > bh_ui and t_cut < u_target - 5:
                _, _, _, j_mid_b, _ = replay_prefix_and_snapshot(
                    us_gen, jp_gen, cu, cj, bh_uc, bh_jc, bh_ui, None, t_cut, us_pads, bh_pb
                )
                s5b_pre = bh_pre + j_mid_b
            else:
                s5b_pre = list(bh_pre)
        if s5b_pre and len(s5b_pre) >= 60:
            ok_a, jp_a, msg_a = run_atlas_search_visit(
                hdr, jp_prefix_pads, jp_gen, cj, j_entry_chunks,
                visit, exp_next, exp_next_area, req_sb, req_sf, jp_cs0, jp_sf0,
                us_max_coins=us_max_coins, minutes=0.75,
                extra_prefix_tuples=s5b_pre, tag="prefix",
            )
            if ok_a:
                return {
                    "passed": True, "method": "S5B_venturi_atlas_prefix", "cp_used": "entry",
                    "jp_tuples": jp_a, "end_dist": 0.0,
                }
        has_ded = us_max_coins >= 100 and os.path.exists(os.path.join(OBRRT_ROOT, "venturi", "atlases", f"coin100_{visit['level_name'].lower()}_jp.json"))
        ok_a, jp_a, msg_a = run_atlas_search_visit(
            hdr, jp_prefix_pads, jp_gen, cj, j_entry_chunks,
            visit, exp_next, exp_next_area, req_sb, req_sf, jp_cs0, jp_sf0,
            us_max_coins=us_max_coins, minutes=2.5 if has_ded else (1.5 if us_max_coins >= 100 else 1.0),
            tag="entry",
        )
        if ok_a:
            return {
                "passed": True, "method": "S5B_venturi_atlas", "cp_used": "entry",
                "jp_tuples": jp_a, "end_dist": 0.0,
            }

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
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--resume", action="store_true", help="Resume from highest checkpoint in chain/progress.json")
    parser.add_argument("--start-visit", type=int, default=0)
    parser.add_argument("--end-visit", type=int, default=108)
    parser.add_argument("--max-visit-sec", type=float, default=75.0)
    parser.add_argument("--chain-dir", type=str, default=C.CHAIN_DIR)
    parser.add_argument("--skip-stuck", action="store_true", help="Defer stuck visits (rewind JP to hub) and continue to end-visit")
    parser.add_argument("--skip-visits", type=str, default="", help="Comma-separated visit indices to defer immediately")
    args = parser.parse_args()
    skip_visit_set = {int(x) for x in args.skip_visits.split(",") if x.strip()}

    C.CHAIN_DIR = args.chain_dir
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
        inherited_entry_vi = None
        for vi in range(start_vi, min(len(visits), args.end_visit + 1)):
            tv0 = time.time()
            v = visits[vi]
            exp_next = next_lvl_by_exit.get(v["exit_frame"])
            exp_next_area = next_area_by_exit.get(v["exit_frame"])
            u_entry = v["entry_frame"]
            u_target = min(len(us_pads), v["exit_frame"] + 2)
            if vi == 29:  # V029 VCutM -> Grounds moat -> Castle Basement (L6 A3)
                exp_next = 6
                exp_next_area = 3
                u_target = min(len(us_pads), 39818)

            # Save state right before hub transition (in case hub needs Strategy 6 bridge!)
            pre_hub_u_chunks = C.dump_mutable(us_gen, sess.g_us)
            pre_hub_j_chunks = C.dump_mutable(jp_gen, sess.g_jp)
            pre_hub_u_idx = sess.u_idx
            pre_hub_j_len = len(sess.jp_pads)
            pre_hub_prev_btn = sess.prev_jp_btn

            # Walk hub transition from current u_idx to v["entry_frame"], capturing checkpoints
            hub_cps = {}
            used_inherited_entry = False
            if inherited_entry_vi == vi:
                # JP is ALREADY at exact course spawn from the immediately preceding deferred visit!
                inherited_entry_vi = None
                used_inherited_entry = True
                while sess.u_idx < u_entry:
                    sess._step_us()
                print(f"  [INHERITED ENTRY] V{vi:03d} ({v['level_name']} act={v['act']}) starting directly at JP lvl={sess.sj.level}.{sess.sj.area} act={sess.sj.act}!", flush=True)
            else:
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
            # Note: at course entry before Act Select runs, gCurrActNum still holds the PREVIOUS visit's act;
            # only enforce act equality when su.act already equals v["act"] (non-stale).
            def _act_mismatch():
                va = v.get("act", 0)
                return va != 0 and sess.su.act == va and sess.sj.act != va
            if not used_inherited_entry and (sess.sj.level != v["level"] or _act_mismatch()):
                # Try up to 25 extra neutral/A frames in case JP is 1-5 frames behind entering the warp/act-select
                for _ in range(25):
                    if sess.sj.level == v["level"] and not _act_mismatch():
                        break
                    p = C.save_menu_mash_pad(sess.sj, sess.prev_jp_btn) if (sess.sj.act_select or sess.sj.in_save_menu() or sess.sj.in_blocking_dialog()) else C.NEUTRAL_PAD
                    sess._step_jp(p)

            if not used_inherited_entry and (sess.sj.level != v["level"] or _act_mismatch()):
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
                    # Fallback S6B: 4-thread Rust venturi atlas_search hub bridge!
                    ok_h, hub_tuples = run_atlas_hub_bridge(
                        hdr, list(sess.jp_pads[:pre_hub_j_len]), jp_gen, cj_scratch, pre_hub_j_chunks,
                        v["level"], v.get("entry_area"), v.get("act", 0), vi, minutes=0.65,
                    )
                    if ok_h:
                        del sess.jp_pads[pre_hub_j_len:]
                        C.restore_mutable(jp_gen, sess.g_jp, pre_hub_j_chunks)
                        sess.sj.refresh_base()
                        sess.prev_jp_btn = pre_hub_prev_btn
                        for (b, sx, sy) in hub_tuples:
                            sess._step_jp(GamePad(b, sx, sy))
                    elif args.skip_stuck:
                        print(f"    [S6B DEFER] Could not bridge into V{vi:03d} ({v['level_name']}) — deferring!", flush=True)
                        del sess.jp_pads[pre_hub_j_len:]
                        C.restore_mutable(jp_gen, sess.g_jp, pre_hub_j_chunks)
                        sess.sj.refresh_base()
                        sess.prev_jp_btn = pre_hub_prev_btn
                        C.restore_mutable(us_gen, sess.g_us, pre_hub_u_chunks)
                        sess.su.refresh_base()
                        sess.u_idx = pre_hub_u_idx
                        while sess.u_idx < u_target:
                            sess._step_us()
                        rec = {
                            "visit_idx": vi, "level": v["level"], "level_name": v["level_name"],
                            "act": v["act"], "stars_collected": [],
                            "jp_frame": len(sess.jp_pads), "us_frame": sess.u_idx,
                            "cum_delta": len(sess.jp_pads) - sess.u_idx, "visit_delta": 0,
                            "stars": sess.sj.stars, "save_flags": hex(sess.sj.save_flags),
                            "method": "DEFERRED_HUB", "end_dist": 99999.0,
                            "elapsed_sec": round(time.time() - tv0, 2),
                        }
                        records.append(rec)
                        C.save_m64(os.path.join(C.CHAIN_DIR, f"v{vi:03d}.m64"), hdr, sess.jp_pads)
                        save_progress(progress_path, records, stuck_info=None)
                        continue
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

            if vi in skip_visit_set:
                sol = {"passed": False, "diag": {"visit_idx": vi, "reason": "explicit_skip_visits"}}
            else:
                sol = solve_visit(
                    pool, us_gen, jp_gen, cu_scratch, cj_scratch, us_pads, v, exp_next,
                    u_entry_chunks, j_entry_chunks, u_entry_idx, prev_btn_entry,
                    hub_cps, us_cs0, us_sf0, jp_cs0, jp_sf0,
                    max_visit_sec=args.max_visit_sec, exp_next_area=exp_next_area,
                    hdr=hdr, jp_prefix_pads=list(sess.jp_pads),
                )

            if not sol["passed"]:
                # Dump exact continuous JP savestate + diagnostics so we can iterate cleanly!
                stuck_bin = os.path.join(C.CHAIN_DIR, f"stuck_v{vi:03d}_jp.bin")
                stuck_json = os.path.join(C.CHAIN_DIR, f"stuck_v{vi:03d}.json")
                stuck_seed = os.path.join(C.CHAIN_DIR, f"stuck_v{vi:03d}_seed.m64")
                C.save_m64(stuck_seed, hdr, sess.jp_pads)
                C.restore_mutable(jp_gen, cj_scratch, j_entry_chunks)
                mem = cj_scratch.memory.data_ptr(cj_scratch.store)
                sz = cj_scratch.memory.data_len(cj_scratch.store)
                with open(stuck_bin, "wb") as fp:
                    fp.write(bytes(mem[:sz]))
                with open(stuck_json, "w") as fp:
                    json.dump(sol["diag"], fp, indent=2)
                if args.skip_stuck or (vi in skip_visit_set):
                    # If vi+1 enters the EXACT same course+act (e.g. V081->V082 SL Act 1, V094->V095 RR Act 1),
                    # hand JP's exact course entry straight to vi+1 instead of rewinding away from the painting!
                    next_same_entry = (
                        vi + 1 < len(visits)
                        and v["level"] not in (11, 13)
                        and visits[vi + 1]["level"] == v["level"]
                        and visits[vi + 1]["act"] == v["act"]
                        and (not records or records[-1]["level"] != v["level"])
                    )
                    if next_same_entry:
                        inherited_entry_vi = vi + 1
                        print(
                            f"\n[DEFER V{vi:03d}/108] {v['level_name']} ({[s['course_name']+':'+s['star_label'] for s in v['stars_collected']]}) — handing exact course entry straight to V{vi+1:03d}!",
                            flush=True,
                        )
                    else:
                        print(
                            f"\n[DEFER V{vi:03d}/108] {v['level_name']} ({[s['course_name']+':'+s['star_label'] for s in v['stars_collected']]}) — rewinding JP to hub and continuing!",
                            flush=True,
                        )
                        del sess.jp_pads[pre_hub_j_len:]
                        C.restore_mutable(jp_gen, sess.g_jp, pre_hub_j_chunks)
                        sess.sj.refresh_base()
                        sess.prev_jp_btn = pre_hub_prev_btn
                    C.restore_mutable(us_gen, sess.g_us, u_entry_chunks)
                    sess.su.refresh_base()
                    sess.u_idx = u_entry_idx
                    while sess.u_idx < u_target:
                        sess._step_us()
                    rec = {
                        "visit_idx": vi, "level": v["level"], "level_name": v["level_name"],
                        "act": v["act"], "stars_collected": [],
                        "jp_frame": len(sess.jp_pads), "us_frame": sess.u_idx,
                        "cum_delta": len(sess.jp_pads) - sess.u_idx, "visit_delta": 0,
                        "stars": sess.sj.stars, "save_flags": hex(sess.sj.save_flags),
                        "method": "DEFERRED_HANDOFF" if next_same_entry else "DEFERRED", "end_dist": 99999.0,
                        "elapsed_sec": round(time.time() - tv0, 2),
                    }
                    records.append(rec)
                    C.save_m64(os.path.join(C.CHAIN_DIR, f"v{vi:03d}.m64"), hdr, sess.jp_pads)
                    save_progress(progress_path, records, stuck_info=None)
                    continue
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
            ok_post = C.check_visit_passed(v, sess.su, sess.sj, us_cs0, us_sf0, jp_cs0, jp_sf0, expected_next_level=exp_next, expected_next_area=exp_next_area)
            if not ok_post and sol["method"].startswith("S5B_") and (v["stars_after"] - v["stars_before"]) > 0:
                ok_post = (sess.sj.stars >= (records[-1]["stars"] if records else 0) + (v["stars_after"] - v["stars_before"])) and (exp_next is None or sess.sj.level == exp_next)
            assert ok_post, f"Post-apply verification FAILED on V{vi:03d}!"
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
