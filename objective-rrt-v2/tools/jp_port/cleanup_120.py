#!/usr/bin/env python3
"""Monotonic 2-Stage Frame-0 Verified Pass-1 Cleanup Sweeper v3 (98★ -> 120★ + Bowser 3).

Key breakthroughs:
1. Exact Stage-1.5 Act Select control: trims to first act_select==True frame and selects target_act.
2. Zero-hub Stage-2 course search with goal=stars:{st0+1} (no hub distraction; 100c stars don't
   require pairing with a hard companion star — post_star_to_hub cleanly finishes star dance / save
   menu OR runs Pause->Exit Course for 100c stars!).
3. Instant Exit-Course teleport to 6.1 Lobby when transitioning from Upstairs -> Lobby (JRB) -> Basement (HMC/SSL).
"""
import argparse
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

COURSE_INFO = {
    "THI":  {"stages": {"Course_THI_Huge", "Course_THI_Tiny", "Course_THI_Cave"}, "hub_stages": {"Upstairs_74to118"}, "level": 13, "area": 1, "hub": (6, 2), "axis": ("x", -1, 6000.0)},
    "WDW":  {"stages": {"Course_WDW", "Course_WDW_Town"}, "hub_stages": {"Upstairs_74to118"}, "level": 11, "area": 1, "hub": (6, 2), "axis": ("x", 1, 6000.0)},
    "SL":   {"stages": {"Course_SL", "Course_SL_Igloo"}, "hub_stages": {"Upstairs_74to118"}, "level": 10, "area": 1, "hub": (6, 2), "axis": ("x", 1, 6000.0)},
    "TTC":  {"stages": {"Course_TTC"}, "hub_stages": {"Upstairs_74to118"}, "level": 14, "area": 1, "hub": (6, 2), "axis": ("y", 1, 0.0)},
    "RR":   {"stages": {"Course_RR"}, "hub_stages": {"Upstairs_74to118"}, "level": 15, "area": 1, "hub": (6, 2), "axis": ("y", 1, 0.0)},
    "JRB":  {"stages": {"Course_JRB", "Course_JRB_Ship"}, "hub_stages": {"Lobby_33to74"}, "level": 12, "area": 1, "hub": (6, 1), "axis": ("x", 1, 2000.0)},
    "HMC":  {"stages": {"Course_HMC"}, "hub_stages": {"Lobby_33to74", "Basement_33to74"}, "level": 7, "area": 1, "hub": (6, 3), "axis": ("x", 1, 4000.0)},
    "SSL":  {"stages": {"Course_SSL", "Course_SSL_Pyramid", "Course_SSL_Eyerok"}, "hub_stages": {"Lobby_33to74", "Basement_33to74"}, "level": 8, "area": 1, "hub": (6, 3), "axis": ("x", -1, 4000.0)},
    "BitS": {"stages": {"Course_BitS", "Bowser3", "Ending"}, "hub_stages": {"Upstairs_74to118", "Upstairs_118to120"}, "level": 21, "area": 1, "hub": (34, 1), "axis": ("y", 1, 0.0)},
}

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
    return hdr, pads, sj.stars, (sj.level, sj.area), sj.action, sj.act, sj.save_flags, bytes(sj.course_stars), miss


def settle_to_idle(jp_gen, hdr, pads, out_path):
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    out = list(pads)
    prev_b = pads[-1].button if pads else 0
    for _ in range(220):
        if not sj.busy() and not sj.in_save_menu() and not sj.in_blocking_dialog() and sj.action == C.ACT_IDLE:
            break
        p = C.save_menu_mash_pad(sj, prev_b) if (sj.in_save_menu() or sj.in_blocking_dialog() or sj.busy()) else C.NEUTRAL_PAD
        g.step_game(p)
        out.append(p)
        prev_b = p.button
    C.save_m64(out_path, hdr, out)
    return out, sj.stars, (sj.level, sj.area), sj.action


def post_star_settle_or_exit(jp_gen, hdr, m64_path, want_exit_course=False):
    """After a star grab (or 100c grab), mash SaveMenu/star-dance to hub idle; if still in course
    after 100c dance, optionally Pause->Down->A (Exit Course) cleanly to 6.1 Lobby."""
    _, pads = C.load_m64(m64_path)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    out = list(pads)
    prev_b = pads[-1].button if pads else 0
    # Step up to 240f past star dance + SaveMenu
    for _ in range(240):
        if sj.level == 6 and not sj.busy() and not sj.in_save_menu() and not sj.in_blocking_dialog() and sj.action == C.ACT_IDLE:
            break
        if sj.level != 6 and not sj.busy() and not sj.in_save_menu() and not sj.in_blocking_dialog() and sj.action == C.ACT_IDLE:
            # 100c star dance finished and Mario is standing idle inside course!
            break
        p = C.save_menu_mash_pad(sj, prev_b) if (sj.in_save_menu() or sj.in_blocking_dialog() or sj.busy()) else C.NEUTRAL_PAD
        g.step_game(p)
        out.append(p)
        prev_b = p.button
    if want_exit_course and sj.level != 6:
        # Pause -> Down x1 -> A (Exit Course -> 6.1 Castle Lobby!)
        seq = (
            [GamePad(C.START_BTN, 0, 0)] * 2 + [C.NEUTRAL_PAD] * 14
            + [GamePad(0, 0, -80)] * 3 + [C.NEUTRAL_PAD] * 10
            + [GamePad(C.A_BTN, 0, 0)] * 2 + [C.NEUTRAL_PAD] * 8
        )
        for p in seq:
            g.step_game(p); out.append(p)
        for _ in range(180):
            if sj.level == 6 and sj.action == C.ACT_IDLE:
                break
            g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
    return out, sj.stars, (sj.level, sj.area), sj.action


def finish_act_select(jp_gen, hdr, m64_path, seed_len, target_level, target_act, out_path):
    """Trim to the FIRST frame after seed_len where act_select==True (or level==target_level),
    select target_act cleanly, and settle at first ACT_IDLE frame inside target_level."""
    _, pads = C.load_m64(m64_path)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    cut = None
    for i, p in enumerate(pads):
        g.step_game(p)
        if i >= seed_len:
            if sj.act_select:
                cut = i + 1
                break
            if sj.level == target_level and cut is None:
                cut = i + 1
    if cut is not None:
        pads = pads[:cut]
        g = jp_gen.create_game()
        sj = C.FastState(g, C.JP)
        for p in pads:
            g.step_game(p)
    out = list(pads)
    for _ in range(50):
        if sj.act_select:
            break
        g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
    if sj.act_select:
        for _ in range(20):
            g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
        for _ in range(max(0, target_act - 1)):
            for _ in range(3):
                g.step_game(GamePad(0, 80, 0)); out.append(GamePad(0, 80, 0))
            for _ in range(8):
                g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
        for i in range(40):
            if not sj.act_select:
                break
            p = GamePad(C.A_BTN, 0, 0) if (i % 2 == 0) else C.NEUTRAL_PAD
            g.step_game(p); out.append(p)
    for _ in range(180):
        if sj.level == target_level and not sj.act_select and not sj.busy() and sj.action == C.ACT_IDLE:
            break
        g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
    C.save_m64(out_path, hdr, out)
    return out, sj.stars, (sj.level, sj.area), sj.act, sj.action


def build_enter_atlas(course, out_json, st0, hub_area=2):
    d = json.load(open(STAR120_JP))
    info = COURSE_INFO[course]
    keep = ALWAYS_KEEP | info["hub_stages"] | info["stages"]
    if hub_area == 2:
        keep.add("Upstairs_74to118")
    elif hub_area == 1:
        keep.add("Lobby_33to74")
    elif hub_area == 3:
        keep.add("Basement_33to74")
    d["atlas"]["children"] = [ch for ch in d["atlas"].get("children", []) if ch.get("name") in keep]
    cfg = d.setdefault("config", {})
    dw = cfg.setdefault("directive_weights", {})
    dw["Painting::Enter"] = 85.0
    dw["Warp::*"] = 65.0
    dw["Door::Open"] = 65.0

    def patch(n):
        p = n.get("params")
        nm = n.get("name", "")
        if isinstance(p, dict):
            if n.get("kind") == "Stage":
                p["min_stars"] = st0
                p["max_stars"] = st0
            if nm == "Upstairs_74to118":
                udw = p.setdefault("directive_weights", {})
                if course == "TTC":
                    udw["TtcClock::EnterAt"] = 95.0
                    udw["Door::Open"] = 0.0
                    udw["Painting::Enter"] = 0.0
                elif course == "RR":
                    udw["TtcClock::EnterAt"] = 0.0
                    udw["Door::Open"] = 0.0
                    udw["WarpHole::Enter"] = 95.0
                    udw["Warp::*"] = 95.0
                    udw["Painting::Enter"] = 0.0
                elif course in ("WDW", "SL", "THI"):
                    udw["TtcClock::EnterAt"] = 0.0
                    udw["Door::Open"] = 0.0
                    udw["Painting::Enter"] = 95.0
                ax, sign, off = info["axis"]
                if sign > 0:
                    p["progress"] = {"kind": "axis", "axis": ax, "offset": off, "step": 350.0, "weight": 8}
            if nm == "Lobby_33to74" and course in ("HMC", "SSL"):
                p.setdefault("directive_weights", {})["Door::Open"] = 90.0
            if nm == "Lobby_33to74" and course == "JRB":
                p.setdefault("directive_weights", {})["Painting::Enter"] = 95.0
                p["progress"] = {"kind": "axis", "axis": "x", "offset": 2000.0, "step": 350.0, "weight": 8}
            if nm == "Basement_33to74" and course in ("HMC", "SSL"):
                p.setdefault("directive_weights", {})["Painting::Enter"] = 95.0
                p.setdefault("directive_weights", {})["Warp::*"] = 95.0
            if nm.startswith("Course_"):
                p["stage_bonus"] = 200
                p["directive_rules"] = []
        for ch in n.get("children", []):
            patch(ch)
    patch(d["atlas"])
    json.dump(d, open(out_json, "w"))


def build_course_only_atlas(course, out_json, mode, st0, tgt, extra_weights=None):
    """ZERO HUB STAGE for st0: 100% of expansions stay inside Course_<course> until stars >= tgt!"""
    if mode == "coin100":
        ded = os.path.join(OBRRT_ROOT, "oss2/atlases", f"coin100_{course.lower()}_jp.json")
        if os.path.exists(ded):
            d = json.load(open(ded))
            def patch_ded(n):
                p = n.get("params")
                nm = n.get("name", "")
                if isinstance(p, dict):
                    if nm.startswith("Course_"):
                        p["min_stars"] = st0
                        p["max_stars"] = tgt
                    elif nm.startswith("Hub_Exit"):
                        p["min_stars"] = tgt
                for ch in n.get("children", []):
                    patch_ded(ch)
            patch_ded(d["atlas"])
            json.dump(d, open(out_json, "w"))
            return

    d = json.load(open(STAR120_JP))
    info = COURSE_INFO[course]
    keep = ALWAYS_KEEP | info["stages"]
    d["atlas"]["children"] = [ch for ch in d["atlas"].get("children", []) if ch.get("name") in keep]
    cfg = d.setdefault("config", {})
    dw = cfg.setdefault("directive_weights", {})
    if mode == "single":
        dw["Star::Collect"] = 60.0
        dw["Mission::ReachStar"] = 50.0
        dw["RedCoin::Next"] = 42.0
        dw["RedCoin::Chain2"] = 36.0
        dw["Mission::ReachRedCoinStar"] = 55.0
        dw["Boss::*"] = 36.0
        dw["Npc::Talk"] = 36.0
        dw["Object::Break"] = 26.0
        dw["Mission::*"] = 34.0
        dw["SecretTrigger::Touch"] = 46.0
        dw["Secrets::Tour"] = 46.0
        dw["WarpPipe::*"] = 20.0
        dw["WarpHole::Enter"] = 24.0
        dw["Cannon::Enter"] = 30.0
        dw["Cannon::Fire"] = 40.0
        if course == "TTC":
            dw["Platform::Board"] = 30.0
            dw["Platform::Ride"] = 30.0
            dw["Pole::Climb"] = 28.0
            dw["WallKick::Climb"] = 24.0
            dw["TripleJumpWallKick::Climb"] = 22.0
            dw["Tech::Blj"] = 20.0
        elif course == "RR":
            dw["Platform::Board"] = 32.0
            dw["Platform::Ride"] = 32.0
            dw["Pole::Climb"] = 26.0
            dw["WallKick::Climb"] = 24.0
        elif course == "WDW":
            dw["WdwWater::Raise"] = 30.0
            dw["WdwWater::Lower"] = 30.0
            dw["WdwRed::Break"] = 40.0
            dw["Object::Break"] = 36.0
        elif course == "THI":
            dw["Koopa::*"] = 55.0
            dw["Npc::Talk"] = 50.0
        elif course == "HMC":
            dw["Object::Break"] = 0.0
            dw["Pole::Climb"] = 30.0
            dw["Hmc::DriveCoin"] = 36.0
            dw["RedCoin::Next"] = 55.0
            dw["RedCoin::Chain2"] = 45.0
        elif course == "SSL":
            dw["WarpHole::Enter"] = 45.0
            dw["SecretTrigger::Touch"] = 55.0
            dw["Secrets::Tour"] = 55.0
    if extra_weights:
        dw.update(extra_weights)

    def patch(n):
        p = n.get("params")
        nm = n.get("name", "")
        if isinstance(p, dict):
            if n.get("kind") == "Stage":
                p["min_stars"] = st0
                p["max_stars"] = tgt
            if nm.startswith("Course_"):
                if mode == "single":
                    p["directive_rules"] = []
                    p["key_coins"] = False
                    p["key_coin_pareto"] = False
                    p["stage_bonus"] = 90
                elif mode == "coin100":
                    p["key_supply_sig"] = True
                    p["stage_bonus"] = 90
                    for r in p.get("directive_rules", []):
                        if r.get("has_100c") is False and r.get("min_coins") == 20:
                            r["min_coins"] = 0
        for ch in n.get("children", []):
            patch(ch)
    patch(d["atlas"])
    hub = info["hub"]
    d["atlas"]["children"].append({
        "kind": "Stage",
        "name": f"Hub_Exit_{course}",
        "params": {"level": hub[0], "area": hub[1], "min_stars": tgt, "grid_log2": 9, "stage_bonus": 200},
        "children": [],
    })
    json.dump(d, open(out_json, "w"))


def run_search(seed_m64, atlas_json, work_dir, goal, minutes, use_gpu=True):
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    best_m64 = os.path.join(work_dir, "best.m64")
    n_seed = (os.path.getsize(seed_m64) - 1024) // 4
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "4"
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
    print(f"  [RUN] goal={goal} from={n_seed} ({minutes:.2f}m) atlas={os.path.basename(atlas_json)}...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=int(minutes * 60 + 60))
    dt = time.time() - t0
    if not os.path.exists(best_m64):
        print(f"  [MISS] no best.m64 in {dt:.1f}s rc={proc.returncode}", flush=True)
        return None
    n_out = (os.path.getsize(best_m64) - 1024) // 4
    if n_out <= n_seed:
        print(f"  [MISS] no extension ({n_out}<={n_seed}) in {dt:.1f}s", flush=True)
        return None
    print(f"  [OUT] {best_m64} ({n_seed} -> {n_out}f, +{n_out-n_seed}f in {dt:.1f}s)", flush=True)
    return best_m64


def run_step(jp_gen, cur_m64, course, mode, minutes, tag, step_idx, target_act=1, target_area=1, exit_to_lobby=False, extra_weights=None):
    hdr, pads, st0, lvl0, act0, cur_act, sf0, cs0, miss0 = inspect_m64(jp_gen, cur_m64)
    print(f"\n=== V3 STEP {step_idx:02d} [{tag}] {course} ({mode}, act={target_act}) | cur={st0}★ at {lvl0[0]}.{lvl0[1]} ({len(pads)}f) | missing[{course}]={miss0.get(course, [])} ===", flush=True)
    if course in COURSE_NAMES and not miss0.get(course):
        print(f"  [SKIP] {course} already 7/7 complete!", flush=True)
        return cur_m64, True
    if mode == "coin100" and course in COURSE_NAMES and "100c" not in miss0.get(course, []):
        print(f"  [SKIP] {course}:100c already collected!", flush=True)
        return cur_m64, True

    work_dir = os.path.join(OUT_DIR, f"v3_step_{step_idx:02d}_{tag}")
    os.makedirs(work_dir, exist_ok=True)
    seed_idle = os.path.join(work_dir, "seed_idle.m64")
    pads_idle, st_i, lvl_i, _ = settle_to_idle(jp_gen, hdr, pads, seed_idle)

    info = COURSE_INFO[course]
    c_lvl = info["level"]
    tgt = st_i + 1  # Always target +1 star (100c or regular); fast & reliable!
    use_gpu = (course != "JRB")

    # Stage 1: Enter course cleanly from hub!
    course_seed = seed_idle
    if lvl_i[0] != c_lvl:
        enter_atlas = os.path.join(work_dir, "atlas_enter.json")
        build_enter_atlas(course, enter_atlas, st0=st_i, hub_area=lvl_i[1] if lvl_i[0] == 6 else 2)
        enter_dir = os.path.join(work_dir, "enter")
        enter_goal = f"stars:{st_i}@{c_lvl}.{target_area}"
        ent_m64 = run_search(seed_idle, enter_atlas, enter_dir, enter_goal, minutes=1.0, use_gpu=use_gpu)
        if not ent_m64:
            print(f"  [FAIL] Stage 1 could not enter {course} ({enter_goal})!", flush=True)
            return cur_m64, False
        # Stage 1.5: Exact Act Select -> target_act!
        act_seed = os.path.join(work_dir, "course_start.m64")
        _, st_a, lvl_a, act_a, action_a = finish_act_select(jp_gen, hdr, ent_m64, len(pads_idle), c_lvl, target_act, act_seed)
        print(f"  [ENTERED] {course}: lvl={lvl_a[0]}.{lvl_a[1]} act={act_a} (want {target_act}) action=0x{action_a:x} st={st_a}", flush=True)
        if lvl_a[0] != c_lvl:
            print(f"  [FAIL] Stage 1.5 not inside {course}!", flush=True)
            return cur_m64, False
        course_seed = act_seed

    # Stage 2: ZERO-HUB pure course search -> goal=stars:{tgt}!
    atlas_json = os.path.join(work_dir, "atlas_course.json")
    build_course_only_atlas(course, atlas_json, mode=mode, st0=st_i, tgt=tgt, extra_weights=extra_weights)
    run_dir = os.path.join(work_dir, "solve")
    goal = f"stars:{tgt}"
    out_m64 = run_search(course_seed, atlas_json, run_dir, goal, minutes=minutes, use_gpu=use_gpu)
    if not out_m64:
        return cur_m64, False

    # Settle past star dance / SaveMenu (and Exit Course if 100c left Mario inside course or exit_to_lobby requested!)
    final_pads, st1, lvl1, act1 = post_star_settle_or_exit(jp_gen, hdr, out_m64, want_exit_course=(mode == "coin100" or exit_to_lobby))
    if st1 >= tgt and (lvl1[0] == 6 or lvl1[0] == 34):
        ckpt = os.path.join(OUT_DIR, f"v3_ckpt_{step_idx:02d}_{tag}_{st1}star.m64")
        C.save_m64(ckpt, hdr, final_pads)
        _, _, _, _, _, _, _, _, miss1 = inspect_m64(jp_gen, ckpt)
        print(f"  [WIN!!] {tag}: {st0}★ -> {st1}★ at {lvl1[0]}.{lvl1[1]} ({len(final_pads)}f) | still missing[{course}]={miss1.get(course, [])} -> {ckpt}", flush=True)
        return ckpt, True
    print(f"  [VERIFY FAIL] {tag}: st={st1}/{tgt} lvl={lvl1}", flush=True)
    return cur_m64, False


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", default=os.path.join(OUT_DIR, "v2_ckpt_02_thi_s3_koopa_98star.m64"))
    args = parser.parse_args()
    os.makedirs(OUT_DIR, exist_ok=True)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    cur = args.seed
    step = 1

    # Complete monotonic upstairs -> lobby -> basement tour!
    plan = [
        # THI (Mario is right in front of THI! Missing: S3, 100c)
        ("THI", "single",  1.5, "thi_s3_koopa", 3, 1, False, None),
        ("THI", "coin100", 3.0, "thi_100c",     1, 2, False, None),
        # WDW (right next door! Missing: S3, S5, 100c)
        ("WDW", "single",  1.5, "wdw_s3",       3, 1, False, None),
        ("WDW", "single",  2.0, "wdw_s5",       5, 1, False, None),
        ("WDW", "coin100", 3.5, "wdw_100c",     2, 1, False, None),
        # SL (right across 6.2! Missing: S5, 100c)
        ("SL",  "single",  1.5, "sl_s5",        5, 1, False, None),
        ("SL",  "coin100", 3.5, "sl_100c",      1, 1, False, None),
        # TTC (up 50* stairs! Missing: S1, S2, S4, S5, S6, 100c)
        ("TTC", "single",  1.5, "ttc_s1",       1, 1, False, None),
        ("TTC", "single",  1.5, "ttc_s2",       2, 1, False, None),
        ("TTC", "single",  1.5, "ttc_s4",       4, 1, False, None),
        ("TTC", "single",  1.5, "ttc_s5",       5, 1, False, None),
        ("TTC", "single",  1.5, "ttc_s6",       6, 1, False, None),
        # RR (right across Tippy! Missing: S4, S6, 100c)
        ("RR",  "single",  2.0, "rr_s4",        4, 1, False, None),
        ("RR",  "single",  2.0, "rr_s6",        6, 1, False, None),
    ]

    for (course, mode, mins, tag, act, area, ex_lob, ew) in plan:
        cur, ok = run_step(jp_gen, cur, course, mode, mins, tag, step, target_act=act, target_area=area, exit_to_lobby=ex_lob, extra_weights=ew)
        step += 1

    hdr, pads, st, lvl, act, _, sf, cs, miss = inspect_m64(jp_gen, cur)
    final_out = os.path.join(OUT_DIR, f"v3_latest_{st}star.m64")
    C.save_m64(final_out, hdr, pads)
    print(f"\n=== V3 CLEANUP SUMMARY ===")
    print(f"Final: {final_out} | {st}/120★ | lvl={lvl[0]}.{lvl[1]} | {len(pads)}f")
    for k, v in miss.items():
        print(f"  STILL MISSING {k:4s}: {v}")


if __name__ == "__main__":
    main()
