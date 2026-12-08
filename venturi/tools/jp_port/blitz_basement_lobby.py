#!/usr/bin/env python3
"""Pass-1 Blitz: Clear Lobby (JRB:100c+S4, JRB:S2) + Basement (HMC:S2, SSL:S6) -> 103★!

Uses instant Exit-Course teleport to 6.1 Lobby, then 7310M verbatim course-prefix seeding
(e.g. JRB 97/100 coins, HMC 5/8 red coins) + zero-hub 4-thread Rust atlas_search.
"""
import json
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
ATLAS_BIN = os.path.join(OBRRT_ROOT, "target/release/atlas_search")
STAR120_JP = os.path.join(OBRRT_ROOT, "oss2/atlases/star120_jp.json")
OUT_DIR = os.path.join(OBRRT_ROOT, "runs/jp120_cleanup")
COURSE_NAMES = ["BoB","WF","JRB","CCM","BBH","HMC","LLL","SSL","DDD","SL","WDW","TTM","THI","TTC","RR"]
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}


def inspect_m64(jp_gen, path):
    hdr, pads = C.load_m64(path)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    miss = {}
    for i, nm in enumerate(COURSE_NAMES):
        b = sj.course_stars[i]
        if b != 0x7F:
            miss[nm] = [f"S{k+1}" if k < 6 else "100c" for k in range(7) if not (b & (1 << k))]
    return hdr, pads, sj.stars, (sj.level, sj.area), sj.action, sj.act, sj.coins, sj.red_coins, miss


def run_atlas(seed_m64, atlas_json, work_dir, goal, minutes, use_gpu=False):
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    best_m64 = os.path.join(work_dir, "best.m64")
    n_seed = (os.path.getsize(seed_m64) - 1024) // 4
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = os.environ.get("RAYON_NUM_THREADS", "6")
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = C.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = goal
    if use_gpu:
        env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    cmd = [
        ATLAS_BIN, atlas_json, f"{minutes:.2f}", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"  [ATLAS] goal={goal} from={n_seed} ({minutes:.2f}m)...", flush=True)
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=int(minutes * 60 + 180))
    except subprocess.TimeoutExpired:
        print(f"  [ATLAS TIMEOUT] after {minutes*60+180:.0f}s", flush=True)
        return best_m64 if os.path.exists(best_m64) and (os.path.getsize(best_m64) - 1024) // 4 > n_seed else None
    dt = time.time() - t0
    tail = [ln.strip() for ln in (proc.stdout or "").splitlines() if "exported" in ln or "trial" in ln or "done:" in ln][-3:]
    print(f"  [ATLAS DONE {dt:.1f}s] {' | '.join(tail)}", flush=True)
    if not os.path.exists(best_m64):
        return None
    if (os.path.getsize(best_m64) - 1024) // 4 <= n_seed:
        return None
    return best_m64


def enter_course_from_hub(jp_gen, hdr, seed_m64, keep_stages, target_level, target_act, work_dir, goal_area=1, hub_dw=None, hub_progress=None, mins=1.2):
    _, pads, st0, lvl0, _, _, _, _, _ = inspect_m64(jp_gen, seed_m64)
    d = json.load(open(STAR120_JP))
    d["atlas"]["children"] = [ch for ch in d["atlas"]["children"] if ch["name"] in (ALWAYS_KEEP | keep_stages)]
    d["config"]["directive_weights"]["Painting::Enter"] = 90.0
    d["config"]["directive_weights"]["Door::Open"] = 85.0
    d["config"]["directive_weights"]["Warp::*"] = 85.0
    def patch(n):
        p = n.get("params")
        nm = n.get("name", "")
        if isinstance(p, dict):
            if n.get("kind") == "Stage":
                p["min_stars"] = st0
                p["max_stars"] = st0
            if hub_dw and nm in hub_dw:
                p.setdefault("directive_weights", {}).update(hub_dw[nm])
            if hub_progress and nm in hub_progress:
                p["progress"] = hub_progress[nm]
            if nm.startswith("Course_"):
                p["stage_bonus"] = 200
                p["directive_rules"] = []
        for ch in n.get("children", []):
            patch(ch)
    patch(d["atlas"])
    atlas_json = os.path.join(work_dir, "enter_atlas.json")
    os.makedirs(work_dir, exist_ok=True)
    json.dump(d, open(atlas_json, "w"))
    ent = run_atlas(seed_m64, atlas_json, os.path.join(work_dir, "enter"), f"stars:{st0}@{target_level}.{goal_area}", mins)
    if not ent:
        return None, None
    # Trim to exact FIRST frame where act_select opens (or level == target_level) after len(pads)
    _, epads = C.load_m64(ent)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    cut = None
    for i, p in enumerate(epads):
        g.step_game(p)
        if i >= len(pads):
            if sj.act_select:
                cut = i + 1; break
            if sj.level == target_level and cut is None:
                cut = i + 1
    out = list(epads[:cut]) if cut else list(epads)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in out: g.step_game(p)
    for _ in range(50):
        if sj.act_select: break
        g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
    if sj.act_select:
        for _ in range(48):
            g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
        for _ in range(max(0, target_act - 1)):
            for _ in range(3):
                g.step_game(GamePad(0, 80, 0)); out.append(GamePad(0, 80, 0))
            for _ in range(18):
                g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
        for i in range(40):
            if not sj.act_select: break
            p = GamePad(C.A_BTN, 0, 0) if (i % 2 == 0) else C.NEUTRAL_PAD
            g.step_game(p); out.append(p)
    # Stop on EXACT FIRST frame inside target_level.goal_area after Act Select closes (exact 7310M spawn sync!)
    for _ in range(120):
        if sj.level == target_level and sj.area == goal_area and not sj.act_select:
            break
        g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
    entry_m64 = os.path.join(work_dir, "course_entry.m64")
    C.save_m64(entry_m64, hdr, out)
    print(f"  [ENTERED] lvl={sj.level}.{sj.area} act={sj.act} (want {target_act}) act_code=0x{sj.action:x} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) f={len(out)}", flush=True)
    return entry_m64, out


def apply_7310m_prefix(jp_gen, hdr, entry_pads, us_pads, visit, max_rel=None, stop_on_max_coins=False, stop_on_max_rc=False, out_path=None):
    """Replay verbatim 7310M inputs via LockstepSession from exact first in-course frame
    (level==target, area==entry_area, not act_select) and return peak coin / peak RC / clean prefix!"""
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    cu = us_gen.create_game(); su = C.FastState(cu, C.US)
    u0 = visit["entry_frame"]
    u1 = visit["exit_frame"]
    for p in us_pads[:u0]: cu.step_game(p)
    # Advance US to exact same first in-course frame (not act_select and in course area)
    cj = jp_gen.create_game(); sj = C.FastState(cj, C.JP)
    for p in entry_pads: cj.step_game(p)
    u_sync = u0
    for f in range(u0, min(u1, u0 + 180)):
        if su.level == visit["level"] and su.area == sj.area and not su.act_select:
            u_sync = f; break
        cu.step_game(us_pads[f])
    # Align action_timer if 1-2 frames off
    while sj.action == su.action and sj.action_timer < su.action_timer:
        cj.step_game(C.NEUTRAL_PAD); entry_pads = list(entry_pads) + [C.NEUTRAL_PAD]
    while sj.action == su.action and su.action_timer < sj.action_timer and u_sync < u1:
        cu.step_game(us_pads[u_sync]); u_sync += 1
    print(f"  [SYNC V{visit['visit_idx']:03d}] u_sync={u_sync} (rel={u_sync-u0}) U_act=0x{su.action:x}(t={su.action_timer}) J_act=0x{sj.action:x}(t={sj.action_timer}) dist={su.pos_dist(sj):.2f}", flush=True)

    end_f = min(u1, u_sync + max_rel) if max_rel else u1
    sess = C.LockstepSession(cu, u_sync, cj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
    best_i, best_metric = 0, -1
    best_pass_i = None
    st0 = sj.stars
    while sess.u_idx < end_f:
        sess.step_once()
        if sess.sj.stars > st0 and sess.sj.level == 6:
            best_pass_i = len(sess.jp_pads)
            break
        if sess.sj.level != visit["level"]:
            break
        if stop_on_max_coins:
            # Prefer highest coins BEFORE Mario leaves or dies (keep 15f cushion before first blowup if possible)
            if sess.sj.coins > best_metric:
                best_metric = sess.sj.coins
                best_i = len(sess.jp_pads)
        elif stop_on_max_rc:
            if sess.sj.red_coins > best_metric:
                best_metric = sess.sj.red_coins
                best_i = len(sess.jp_pads)
        else:
            best_i = len(sess.jp_pads)
    if best_pass_i is not None:
        out_pads = list(entry_pads) + sess.jp_pads[:best_pass_i]
    else:
        out_pads = list(entry_pads) + sess.jp_pads[:best_i]
    cj2 = jp_gen.create_game(); sj2 = C.FastState(cj2, C.JP)
    for p in out_pads: cj2.step_game(p)
    print(f"  [7310M PREFIX] V{visit['visit_idx']:03d}: +{len(out_pads)-len(entry_pads)}f -> lvl={sj2.level}.{sj2.area} coins={sj2.coins} rc={sj2.red_coins} st={sj2.stars} pos=({sj2.pos[0]:.0f},{sj2.pos[1]:.0f},{sj2.pos[2]:.0f})", flush=True)
    if out_path:
        C.save_m64(out_path, hdr, out_pads)
    return out_pads, sj2.stars, sj2.coins, sj2.red_coins


def settle_to_hub(jp_gen, hdr, m64_path, want_exit_course=False):
    _, pads = C.load_m64(m64_path)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    out = list(pads)
    prev_b = pads[-1].button if pads else 0
    for _ in range(260):
        if sj.level == 6 and not sj.busy() and not sj.in_save_menu() and not sj.in_blocking_dialog() and sj.action == C.ACT_IDLE:
            break
        if sj.level != 6 and not sj.busy() and not sj.in_save_menu() and not sj.in_blocking_dialog() and sj.action == C.ACT_IDLE:
            break
        p = C.save_menu_mash_pad(sj, prev_b) if (sj.in_save_menu() or sj.in_blocking_dialog() or sj.busy()) else C.NEUTRAL_PAD
        g.step_game(p); out.append(p); prev_b = p.button
    if want_exit_course and sj.level != 6:
        seq = (
            [GamePad(C.START_BTN, 0, 0)] * 2 + [C.NEUTRAL_PAD] * 14
            + [GamePad(0, 0, -80)] * 3 + [C.NEUTRAL_PAD] * 10
            + [GamePad(C.A_BTN, 0, 0)] * 2 + [C.NEUTRAL_PAD] * 8
        )
        for p in seq: g.step_game(p); out.append(p)
        for _ in range(180):
            if sj.level == 6 and sj.action == C.ACT_IDLE: break
            g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
    return out, sj.stars, (sj.level, sj.area)


def make_course_atlas(course_stages, out_json, st0, tgt, hub, is_100c=False, dw_extra=None):
    d = json.load(open(STAR120_JP))
    d["atlas"]["children"] = [ch for ch in d["atlas"]["children"] if ch["name"] in (ALWAYS_KEEP | course_stages)]
    dw = d["config"]["directive_weights"]
    if not is_100c:
        dw["Star::Collect"] = 60.0
        dw["Mission::ReachStar"] = 50.0
        dw["RedCoin::Next"] = 48.0
        dw["RedCoin::Chain2"] = 40.0
        dw["Mission::ReachRedCoinStar"] = 55.0
        dw["SecretTrigger::Touch"] = 50.0
        dw["Secrets::Tour"] = 50.0
    if dw_extra:
        dw.update(dw_extra)
    def patch(n):
        p = n.get("params")
        nm = n.get("name", "")
        if isinstance(p, dict):
            if n.get("kind") == "Stage":
                p["min_stars"] = st0
                p["max_stars"] = tgt
            if nm.startswith("Course_"):
                p["stage_bonus"] = 90
                if not is_100c:
                    p["directive_rules"] = []
                    p["key_coins"] = False
                    p["key_coin_pareto"] = False
                else:
                    p["key_supply_sig"] = True
                    for r in p.get("directive_rules", []):
                        if r.get("has_100c") is False and r.get("min_coins") == 20:
                            r["min_coins"] = 0
        for ch in n.get("children", []):
            patch(ch)
    patch(d["atlas"])
    d["atlas"]["children"].append({
        "kind": "Stage", "name": "Hub_Exit",
        "params": {"level": hub[0], "area": hub[1], "min_stars": tgt, "grid_log2": 9, "stage_bonus": 200},
        "children": [],
    })
    json.dump(d, open(out_json, "w"))


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, us_pads = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    # Step 0: Teleport from 98★ inside THI (v3_step_01_thi_s3_koopa/course_start.m64) to 6.1 Lobby via Exit Course!
    src_in_thi = os.path.join(OUT_DIR, "v3_step_01_thi_s3_koopa/course_start.m64")
    lobby_m64 = os.path.join(OUT_DIR, "blitz_00_lobby_98star.m64")
    lpads, st, lvl = settle_to_hub(jp_gen, hdr, src_in_thi, want_exit_course=True)
    assert lvl == (6, 1) and st == 98, f"Expected 98★ at 6.1, got {st}★ at {lvl}"
    C.save_m64(lobby_m64, hdr, lpads)
    print(f"=== STEP 0: Teleported to 6.1 Lobby ({len(lpads)}f, {st}★) -> {lobby_m64} ===", flush=True)
    cur = lobby_m64

    # STEP 1: Finish JRB:S4 from already-achieved 99★ 100c + 8/8 red coins checkpoint!
    jrb_99_src = os.path.join(OUT_DIR, "blitz_01_jrb_100c_s4/solve/best.m64")
    print("\n=== BLITZ 1B: Grab already-spawned JRB:S4 (8/8 red coins!) from 99★ -> 100★ ===", flush=True)
    w1b = os.path.join(OUT_DIR, "blitz_01b_jrb_s4")
    os.makedirs(w1b, exist_ok=True)
    # Settle past 100c star dance (staying in 12.1!)
    p99, st99, lvl99 = settle_to_hub(jp_gen, hdr, jrb_99_src, want_exit_course=False)
    seed99 = os.path.join(w1b, "seed_99_8rc.m64")
    C.save_m64(seed99, hdr, p99)
    print(f"  Settled 99★ 8/8rc at lvl={lvl99} ({len(p99)}f)", flush=True)
    a1b = os.path.join(w1b, "atlas.json")
    make_course_atlas({"Course_JRB", "Course_JRB_Ship"}, a1b, 99, 100, (6, 1), is_100c=False, dw_extra={"Star::Collect": 95.0, "Mission::ReachRedCoinStar": 95.0, "Mission::ReachStar": 80.0})
    out1b = run_atlas(seed99, a1b, os.path.join(w1b, "solve"), "stars:100@6.1", 1.2, use_gpu=False)
    if out1b:
        fp, st1, lvl1 = settle_to_hub(jp_gen, hdr, out1b)
        if st1 >= 100 and lvl1 == (6, 1):
            cur = os.path.join(OUT_DIR, f"blitz_ckpt_01_jrb100c_s4_{st1}star.m64")
            C.save_m64(cur, hdr, fp)
            print(f"  [WIN!!] JRB:100c+S4 -> {st1}★ at {lvl1} ({len(fp)}f)!!", flush=True)
    if cur == lobby_m64:
        # Fallback: bank 99★ (JRB:100c) cleanly via Exit Course!
        fp, st1, lvl1 = settle_to_hub(jp_gen, hdr, jrb_99_src, want_exit_course=True)
        cur = os.path.join(OUT_DIR, f"blitz_ckpt_01_jrb100c_{st1}star.m64")
        C.save_m64(cur, hdr, fp)
        print(f"  [BANKED] JRB:100c -> {st1}★ at {lvl1} ({len(fp)}f)!", flush=True)

    # STEP 2: JRB:S2 (Act 2, Mario is right in front of JRB painting at 6.1!) -> 101★ (JRB 7/7 COMPLETE!)
    _, _, st_now, _, _, _, _, _, miss_now = inspect_m64(jp_gen, cur)
    if "S2" in miss_now.get("JRB", []):
        print(f"\n=== BLITZ 2: JRB:S2 ({st_now} -> {st_now+1}★) ===", flush=True)
        w2 = os.path.join(OUT_DIR, "blitz_02_jrb_s2")
        ent2, ep2 = enter_course_from_hub(
            jp_gen, hdr, cur, {"Lobby_33to74", "Course_JRB", "Course_JRB_Ship"}, 12, 2, w2,
            hub_dw={"Lobby_33to74": {"Painting::Enter": 95.0, "Door::Open": 0.0}},
            hub_progress={"Lobby_33to74": {"kind": "axis", "axis": "x", "offset": 2000.0, "step": 350.0, "weight": 8}},
            mins=1.0,
        )
        if ent2:
            # Try direct 7310M Lockstep prefix for JRB:S2 first (often passes or gets right to the eel star!)
            pref2 = os.path.join(w2, "jrb_s2_prefix.m64")
            p2, st2_p, _, _ = apply_7310m_prefix(jp_gen, hdr, ep2, us_pads, visits[63], out_path=pref2)
            if st2_p >= st_now + 1:
                fp, st2, lvl2 = settle_to_hub(jp_gen, hdr, pref2)
                if st2 >= st_now + 1 and lvl2 == (6, 1):
                    cur = os.path.join(OUT_DIR, f"blitz_ckpt_02_jrbs2_{st2}star.m64")
                    C.save_m64(cur, hdr, fp)
                    print(f"  [WIN!! 7310M DIRECT] JRB:S2 -> {st2}★ at {lvl2} ({len(fp)}f)! JRB 7/7 DONE!", flush=True)
                    ent2 = None
        if ent2:
            a2 = os.path.join(w2, "atlas.json")
            make_course_atlas({"Course_JRB", "Course_JRB_Ship"}, a2, st_now, st_now + 1, (6, 1), is_100c=False)
            out2 = run_atlas(ent2, a2, os.path.join(w2, "solve"), f"stars:{st_now+1}@6.1", 1.5, use_gpu=False)
            if out2:
                fp, st2, lvl2 = settle_to_hub(jp_gen, hdr, out2)
                if st2 >= st_now + 1 and lvl2 == (6, 1):
                    cur = os.path.join(OUT_DIR, f"blitz_ckpt_02_jrbs2_{st2}star.m64")
                    C.save_m64(cur, hdr, fp)
                    print(f"  [WIN!!] JRB:S2 -> {st2}★ at {lvl2} ({len(fp)}f)! JRB 7/7 DONE!", flush=True)

    # STEP 3: HMC:S2 (Act 2, 7310M V046 prefix hits 5/8 red coins in Work Elevator!) -> 102★ (HMC 7/7 COMPLETE!)
    _, _, st_now, _, _, _, _, _, miss_now = inspect_m64(jp_gen, cur)
    if "S2" in miss_now.get("HMC", []):
        print(f"\n=== BLITZ 3: HMC:S2 ({st_now} -> {st_now+1}★) ===", flush=True)
        w3 = os.path.join(OUT_DIR, "blitz_03_hmc_s2")
        ent3, ep3 = enter_course_from_hub(
            jp_gen, hdr, cur, {"Lobby_33to74", "Basement_33to74", "Course_HMC"}, 7, 2, w3,
            hub_dw={"Lobby_33to74": {"Door::Open": 95.0, "Painting::Enter": 0.0}, "Basement_33to74": {"Warp::*": 95.0, "Painting::Enter": 95.0, "Door::Open": 80.0}},
            mins=1.5,
        )
        if ent3:
            pref3 = os.path.join(w3, "hmc_rc_prefix.m64")
            _, _, _, rc3 = apply_7310m_prefix(jp_gen, hdr, ep3, us_pads, visits[46], stop_on_max_rc=True, out_path=pref3)
            a3 = os.path.join(w3, "atlas.json")
            make_course_atlas({"Course_HMC"}, a3, st_now, st_now + 1, (6, 3), is_100c=False, dw_extra={"Object::Break": 0.0, "Pole::Climb": 32.0, "Hmc::DriveCoin": 40.0, "RedCoin::Next": 60.0, "RedCoin::Chain2": 50.0, "Mission::ReachRedCoinStar": 65.0})
            out3 = run_atlas(pref3 if rc3 >= 2 else ent3, a3, os.path.join(w3, "solve"), f"stars:{st_now+1}@6.3", 2.5, use_gpu=True)
            if out3:
                fp, st3, lvl3 = settle_to_hub(jp_gen, hdr, out3)
                if st3 >= st_now + 1 and lvl3 == (6, 3):
                    cur = os.path.join(OUT_DIR, f"blitz_ckpt_03_hmcs2_{st3}star.m64")
                    C.save_m64(cur, hdr, fp)
                    print(f"  [WIN!!] HMC:S2 -> {st3}★ at {lvl3} ({len(fp)}f)! HMC 7/7 DONE!", flush=True)

    # STEP 4: SSL:S6 (Pyramid Puzzle, right across 6.3 Basement!) -> 103★ (SSL 7/7 COMPLETE!)
    _, _, st_now, _, _, _, _, _, miss_now = inspect_m64(jp_gen, cur)
    if "S6" in miss_now.get("SSL", []):
        print(f"\n=== BLITZ 4: SSL:S6 ({st_now} -> {st_now+1}★) ===", flush=True)
        w4 = os.path.join(OUT_DIR, "blitz_04_ssl_s6")
        ent4, ep4 = enter_course_from_hub(
            jp_gen, hdr, cur, {"Lobby_33to74", "Basement_33to74", "Course_SSL", "Course_SSL_Pyramid"}, 8, 6, w4,
            hub_dw={"Basement_33to74": {"Painting::Enter": 95.0, "Warp::*": 95.0}},
            mins=1.2,
        )
        if ent4:
            a4 = os.path.join(w4, "atlas.json")
            make_course_atlas({"Course_SSL", "Course_SSL_Pyramid"}, a4, st_now, st_now + 1, (6, 3), is_100c=False, dw_extra={"WarpHole::Enter": 50.0, "Warp::*": 50.0, "SecretTrigger::Touch": 60.0, "Secrets::Tour": 60.0})
            out4 = run_atlas(ent4, a4, os.path.join(w4, "solve"), f"stars:{st_now+1}@6.3", 2.5, use_gpu=True)
            if out4:
                fp, st4, lvl4 = settle_to_hub(jp_gen, hdr, out4)
                if st4 >= st_now + 1 and lvl4 == (6, 3):
                    cur = os.path.join(OUT_DIR, f"blitz_ckpt_04_ssls6_{st4}star.m64")
                    C.save_m64(cur, hdr, fp)
                    print(f"  [WIN!!] SSL:S6 -> {st4}★ at {lvl4} ({len(fp)}f)! SSL 7/7 DONE!", flush=True)

    hdr, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"\n=== BLITZ LOBBY+BASEMENT SUMMARY: {cur} | {st}/120★ at {lvl} ({len(pads)}f) ===", flush=True)
    for k, v in miss.items():
        print(f"  MISSING {k:4s}: {v}", flush=True)


if __name__ == "__main__":
    main()
