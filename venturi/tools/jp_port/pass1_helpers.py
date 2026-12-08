#!/usr/bin/env python3
"""Clean, scout-verified helpers for Pass-1 120-star + Bowser 3 completion.

Encodes all swarm scout discoveries (#130-#147):
- Always sets Star::Collect=4.0, Mission::ReachStar=4.0, near_star_boost=[28.0, 32.0]
  unless explicitly overridden (prevents ga.rs:581 Star::Collect rollout hijack).
- Supports OBRRT_GEO=1, OSS_GPU_SIDECAR=127.0.0.1:18099, OSS_SAVE_BUDGET_MB=512.
- Adapts @coin100-runner's dedicated coin100_<lvl>_jp.json atlases to any star count st0.
- Prints concise stats.json diagnostics on miss (anti-brute-force #121).
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C
import castle_nav as N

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
        if (b & 0x7F) != 0x7F:
            miss[nm] = [f"S{k+1}" if k < 6 else "100c" for k in range(7) if not (b & (1 << k))]
    return hdr, pads, sj.stars, (sj.level, sj.area), sj.action, sj.act, sj.coins, sj.red_coins, miss


def summarize_stats(work_dir):
    sp = os.path.join(work_dir, "stats.json")
    if not os.path.exists(sp):
        return ""
    try:
        st = json.load(open(sp))
        ga = st.get("ga", {})
        kinds = ga.get("kinds", {})
        top = sorted(kinds.items(), key=lambda kv: -kv[1].get("tried", 0))[:6]
        kstr = ", ".join(f"{k}:{v.get('met',0)}/{v.get('tried',0)}" for k, v in top)
        return f"cells={st.get('cells',0)} exp={st.get('expansions',0)} top=[{kstr}]"
    except Exception as e:
        return f"stats_err={e}"


def run_atlas_v2(seed_m64, atlas_json, work_dir, goal, minutes, *, use_gpu=True, use_geo=False, extra_env=None, load_run=None):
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
    else:
        env.pop("OSS_GPU_SIDECAR", None)
    if use_geo:
        env["OBRRT_GEO"] = "1"
    if extra_env:
        env.update(extra_env)
    cmd = [
        ATLAS_BIN, atlas_json, f"{minutes:.2f}", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    if load_run:
        cmd += ["--load-run", load_run]
    print(f"  [ATLAS] goal={goal} from={n_seed} ({minutes:.2f}m, gpu={use_gpu}, geo={use_geo})...", flush=True)
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=int(minutes * 60 + 180))
    except subprocess.TimeoutExpired:
        print(f"  [ATLAS TIMEOUT] after {minutes*60+180:.0f}s | {summarize_stats(work_dir)}", flush=True)
        return best_m64 if os.path.exists(best_m64) and (os.path.getsize(best_m64) - 1024) // 4 > n_seed else None
    dt = time.time() - t0
    tail = [ln.strip() for ln in (proc.stdout or "").splitlines() if "exported" in ln or "trial" in ln or "done:" in ln][-3:]
    print(f"  [ATLAS DONE {dt:.1f}s] {' | '.join(tail)}", flush=True)
    if not os.path.exists(best_m64) or (os.path.getsize(best_m64) - 1024) // 4 <= n_seed:
        print(f"  [ATLAS MISS] {summarize_stats(work_dir)}", flush=True)
        return None
    return best_m64


def run_atlas_guided(
    seed_m64, atlas_json, work_dir, goal, minutes, *,
    guide_m64, guide_rom=None, guide_from=None, guide_to=None,
    use_gpu=True, use_geo=True, extra_env=None,
):
    """Run #174 --mode speedup --guide-m64 with automatic cross-game segment grafting!"""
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
    env["OSS_CORRIDOR"] = "0"
    env["OSS_SELECT"] = "route"
    env["OSS_SPEED_EXPLORE"] = "0.65"
    env["OSS_SPEED_FROM"] = str(max(0, n_seed - 5))
    if use_gpu:
        env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    else:
        env.pop("OSS_GPU_SIDECAR", None)
    if use_geo:
        env["OBRRT_GEO"] = "1"
    if extra_env:
        env.update(extra_env)
    cmd = [
        ATLAS_BIN, atlas_json, f"{minutes:.2f}", "1",
        "--mode", "speedup",
        "--rom", C.JP_ROM,
        "--load-m64", seed_m64,
        "--guide-m64", guide_m64,
        "--guide-rom", guide_rom or C.JP_ROM,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    if guide_from is not None:
        cmd += ["--guide-from", str(guide_from)]
    if guide_to is not None:
        cmd += ["--guide-to", str(guide_to)]
    print(f"  [GUIDED] goal={goal} from={n_seed} guide={os.path.basename(guide_m64)}[{guide_from}:{guide_to}] ({minutes:.2f}m)...", flush=True)
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=int(minutes * 60 + 180))
    except subprocess.TimeoutExpired:
        print(f"  [GUIDED TIMEOUT] | {summarize_stats(work_dir)}", flush=True)
        return best_m64 if os.path.exists(best_m64) and (os.path.getsize(best_m64) - 1024) // 4 > n_seed else None
    dt = time.time() - t0
    tail = [ln.strip() for ln in (proc.stdout or "").splitlines() if any(k in ln for k in ("exported", "trial", "done:", "human_path", "auto_graft"))][-4:]
    print(f"  [GUIDED DONE {dt:.1f}s] {' | '.join(tail)}", flush=True)
    if proc.returncode != 0 and proc.stderr:
        print(f"  [GUIDED ERR rc={proc.returncode}] {proc.stderr.strip()[:300]}", flush=True)
    if not os.path.exists(best_m64):
        print(f"  [GUIDED MISS] {summarize_stats(work_dir)}", flush=True)
        return None
    # Note: --mode speedup can beat n_seed (frames < n_seed!) when it finds a faster route to the goal!
    # Accept whenever trial printed a non-'-' best= OR best.m64 has frames > n_seed!
    stdout_txt = proc.stdout or ""
    hit_trial = ("best=-" not in stdout_txt) and ("best=" in stdout_txt)
    if not hit_trial and (os.path.getsize(best_m64) - 1024) // 4 <= n_seed:
        print(f"  [GUIDED MISS] {summarize_stats(work_dir)}", flush=True)
        return None
    return best_m64


def _load_star120_safe(path=None):
    """Load star120_jp.json safely even if atlas_search binary is momentarily behind a new tech/facet."""
    d = json.load(open(path or STAR120_JP))
    cfg = d.get("config", {})
    if isinstance(cfg.get("tech_explore"), str):
        cfg["tech_explore"] = ",".join(t for t in cfg["tech_explore"].split(",") if t != "vcutmsblj")
    if isinstance(cfg.get("directive_weights"), dict):
        cfg["directive_weights"].pop("Tech::VcutmBasementSblj", None)
    def _strip(n):
        if "children" in n and isinstance(n["children"], list):
            n["children"] = [c for c in n["children"] if c.get("kind") != "TechVcutmBasementSblj"]
            for c in n["children"]:
                _strip(c)
    _strip(d.get("atlas", {}))
    return d


def build_visit_atlas(
    course_stages, out_json, st0, tgt, hub=None, *,
    dw_extra=None, extra_facets=None, stage_patch=None, keep_children=None,
    star_collect=4.0, mission_star=4.0, base_atlas=None,
):
    """Build a focused single-course visit atlas with Star::Collect safely capped."""
    d = _load_star120_safe(base_atlas or STAR120_JP)
    d["atlas"]["children"] = [ch for ch in d["atlas"]["children"] if ch["name"] in (ALWAYS_KEEP | set(course_stages))]
    d["config"]["near_star_boost"] = [28.0, 32.0]
    dw = d["config"]["directive_weights"]
    dw["Star::Collect"] = star_collect
    dw["Mission::ReachStar"] = mission_star
    if dw_extra:
        dw.update(dw_extra)

    def patch(n):
        p = n.get("params")
        nm = n.get("name", "")
        if isinstance(p, dict):
            if n.get("kind") == "Stage":
                p["min_stars"] = st0
                p["max_stars"] = tgt
            if nm in course_stages:
                p["stage_bonus"] = 90
                p["directive_rules"] = []
                p["key_coins"] = False
                p["key_coin_pareto"] = False
                if "directive_weights" in p and isinstance(p["directive_weights"], dict):
                    p["directive_weights"]["Star::Collect"] = star_collect
                    p["directive_weights"]["Mission::ReachStar"] = mission_star
                if stage_patch and nm in stage_patch:
                    p.update(stage_patch[nm])
                if keep_children and nm in keep_children:
                    n["children"] = [c for c in n.get("children", []) if c["name"] in keep_children[nm]]
                if extra_facets and nm in extra_facets:
                    n.setdefault("children", []).extend(extra_facets[nm])
        for ch in n.get("children", []):
            patch(ch)

    patch(d["atlas"])
    if hub is not None:
        d["atlas"]["children"].append({
            "kind": "Stage", "name": "Hub_Exit",
            "params": {"level": hub[0], "area": hub[1], "min_stars": tgt, "grid_log2": 9, "stage_bonus": 200},
            "children": [],
        })
    os.makedirs(os.path.dirname(out_json), exist_ok=True)
    json.dump(d, open(out_json, "w"))
    return out_json


def build_coin100_atlas(coin100_json, out_json, st0, tgt, hub=None, dw_extra=None):
    """Adapt a dedicated coin100_<lvl>_jp.json atlas to arbitrary starting star count st0."""
    d = json.load(open(coin100_json))
    if dw_extra:
        d.setdefault("config", {}).setdefault("directive_weights", {}).update(dw_extra)

    def patch(n):
        p = n.get("params")
        nm = n.get("name", "")
        if isinstance(p, dict) and n.get("kind") == "Stage":
            if nm in ALWAYS_KEEP:
                p["min_stars"] = st0
                p["max_stars"] = tgt
            elif nm.startswith("Hub") or p.get("level") == 6:
                if hub is not None:
                    p["level"] = hub[0]
                    p["area"] = hub[1]
                p["min_stars"] = tgt
                p.pop("max_stars", None)
            else:
                p["min_stars"] = st0
                p["max_stars"] = tgt
        for ch in n.get("children", []):
            patch(ch)

    patch(d["atlas"])
    os.makedirs(os.path.dirname(out_json), exist_ok=True)
    json.dump(d, open(out_json, "w"))
    return out_json


def settle_state(jp_gen, hdr, m64_path, want_exit_course=False):
    """Settle past star dance / save menu; optionally Pause -> Exit Course -> 6.1 Lobby."""
    _, pads = C.load_m64(m64_path)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    out = list(pads)
    prev_b = pads[-1].button if pads else 0
    for _ in range(320):
        if not sj.busy() and not sj.in_save_menu() and not sj.in_blocking_dialog() and sj.action == C.ACT_IDLE:
            break
        p = C.save_menu_mash_pad(sj, prev_b) if (sj.in_save_menu() or sj.in_blocking_dialog() or sj.busy()) else C.NEUTRAL_PAD
        g.step_game(p); out.append(p); prev_b = p.button
    if want_exit_course and sj.level != 6:
        N.exit_course_to_lobby(g, sj, out)
    return out, sj.stars, (sj.level, sj.area)


def ready_for_atlas(jp_gen, hdr, m64_path, out_path):
    """If m64_path ends in a busy spawn spin (e.g. 0x1924), step neutral frames until busy=False
    so OSS_SPEED_FROM always has a playable non-busy frontier cell inside the target course!"""
    _, pads = C.load_m64(m64_path)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    out = list(pads)
    for _ in range(120):
        if not sj.busy() and not sj.act_select:
            break
        g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
    C.save_m64(out_path, hdr, out)
    return out_path


def walk_and_enter(jp_gen, hdr, pads, wps, target_level, target_act, goal_area=1, tol=160.0, max_frames=260, jump_if_high=True):
    """Walk deterministic waypoints into target_level painting and select exact target_act."""
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    out = list(pads)
    for wp in wps:
        if sj.level == target_level or sj.act_select or sj.level == 16:
            break
        tx, ty, tz = wp[0], wp[1], wp[2]
        N.steer_to_point(g, sj, out, tx, ty, tz, tol=tol, max_frames=max_frames, jump_if_high=jump_if_high, stop_level=target_level)
    if sj.level == 16 and not sj.act_select:
        for _ in range(55):
            if sj.act_select or sj.level == target_level:
                break
            g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
    if sj.level != target_level and not sj.act_select:
        print(f"  [NAV MISS] wanted level {target_level}, ended at {sj.level}.{sj.area} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})", flush=True)
        return None, None, None
    ok = N.finish_act_select_in_place(g, sj, out, target_level, target_act, goal_area=goal_area, jp_gen=jp_gen)
    print(f"  [NAV OK={ok}] lvl={sj.level}.{sj.area} act={sj.act} (want {target_act}) st={sj.stars} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) f={len(out)}", flush=True)
    return (out if ok else None), sj.stars, (sj.level, sj.area)


def walk_lobby_to_upstairs(jp_gen, hdr, pads):
    """Walk from 6.1 Lobby up the main stairs through UpstairsKeyDoor into 6.2 Upstairs."""
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    out = list(pads)
    # If inside a side room (e.g. JRB room x > 1400), walk back through JRB door (1150, 307, -300) first!
    wps = []
    if sj.pos[0] > 1400:
        wps += [(2400, 307, -350), (1450, 307, -300), (950, 307, -250), (400, 102, 200)]
    wps += [
        (-250, 0, 150),
        (-900, 150, -350),
        (-1025, 512, -880),
        (-1025, 512, -1180),  # UpstairsKeyDoor -> warps to 6.2!
    ]
    for tx, ty, tz in wps:
        if sj.level == 6 and sj.area == 2:
            break
        N.steer_to_point(g, sj, out, tx, ty, tz, tol=150.0, max_frames=280, stop_level=6, stop_area=2)
    # Settle into ACT_IDLE in 6.2
    for _ in range(120):
        if sj.level == 6 and sj.area == 2 and sj.action == C.ACT_IDLE:
            break
        g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
    print(f"  [LOBBY->UPSTAIRS] lvl={sj.level}.{sj.area} st={sj.stars} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) f={len(out)}", flush=True)
    return (out if (sj.level == 6 and sj.area == 2) else None), sj.stars


def replay_jp_course_segment(jp_gen, hdr, entry_pads, donor_m64, target_level, *, want_stars=1, out_path=None):
    """Replay verbatim JP in-course inputs from a verified donor JP .m64 (e.g. @coin100-runner)
    starting from exact spawn sync in target_level. Returns (out_pads, st_gain, max_coins, max_rc, lvl_end)."""
    _, dpads = C.load_m64(donor_m64)
    # 1. Inspect our entry state
    gj = jp_gen.create_game()
    sj = C.FastState(gj, C.JP)
    for p in entry_pads:
        gj.step_game(p)
    st0 = sj.stars
    entry_area = sj.area

    # 2. Locate LONGEST visit into (target_level, entry_area) in donor_m64
    gd = jp_gen.create_game()
    sd = C.FastState(gd, C.JP)
    visits_found = []
    cur_start = None
    in_tgt = False
    for i, p in enumerate(dpads):
        gd.step_game(p)
        now_in = (sd.level == target_level and sd.area == entry_area and not sd.act_select)
        if now_in and not in_tgt:
            cur_start = i + 1
        elif not now_in and in_tgt and cur_start is not None:
            visits_found.append((i - cur_start, cur_start))
            cur_start = None
        in_tgt = now_in
    if cur_start is not None:
        visits_found.append((len(dpads) - cur_start, cur_start))
    if not visits_found:
        print(f"  [DONOR MISS] {donor_m64} never entered {target_level}.{entry_area}", flush=True)
        return None, 0, 0, 0, (sj.level, sj.area)
    # Pick the longest in-course visit (avoids picking a tiny trailing/re-entry stub!)
    visits_found.sort(reverse=True)
    d_start = visits_found[0][1]

    # Replay donor up to d_start to align action_timer
    gd = jp_gen.create_game()
    sd = C.FastState(gd, C.JP)
    for p in dpads[:d_start]:
        gd.step_game(p)
    out = list(entry_pads)
    while sj.action == sd.action and sj.action_timer < sd.action_timer:
        gj.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
    while sj.action == sd.action and sd.action_timer < sj.action_timer and d_start < len(dpads):
        gd.step_game(dpads[d_start]); d_start += 1
    print(f"  [DONOR SYNC] {os.path.basename(donor_m64)} d_start={d_start} act=0x{sj.action:x}(t={sj.action_timer})/0x{sd.action:x}(t={sd.action_timer}) dist={sj.pos_dist(sd):.2f}", flush=True)

    best_pads = None
    best_gain = 0
    best_coins = 0
    best_rc = 0
    best_coin_pads = None
    for p in dpads[d_start:]:
        gj.step_game(p); out.append(p)
        gain = sj.stars - st0
        if sj.level == target_level:
            if sj.coins > best_coins:
                best_coins = sj.coins
                best_coin_pads = list(out)
            if sj.red_coins > best_rc:
                best_rc = sj.red_coins
        if gain > best_gain:
            best_gain = gain
            best_pads = list(out)
        # If we already gained >= want_stars and cleanly exited to Castle (or finished dance), capture!
        if gain >= want_stars and sj.level == 6 and not sj.busy() and not sj.in_save_menu():
            best_pads = list(out)
            break
        if sj.level == 6 and gain == 0:
            break
    chosen = best_pads if best_pads is not None else (best_coin_pads if best_coin_pads is not None else out)
    gj2 = jp_gen.create_game(); sj2 = C.FastState(gj2, C.JP)
    for p in chosen: gj2.step_game(p)
    print(f"  [DONOR RESULT] +{sj2.stars - st0}★ (want {want_stars}) max_c={best_coins} max_rc={best_rc} end_lvl={sj2.level}.{sj2.area} f={len(chosen)}", flush=True)
    if out_path:
        C.save_m64(out_path, hdr, chosen)
    return chosen, (sj2.stars - st0), best_coins, best_rc, (sj2.level, sj2.area)


def enter_course_hub_bridge(jp_gen, hdr, seed_m64, hub_stage_name, course_stage_name, target_level, target_act, work_dir, goal_area=1, minutes=0.75, dw_extra=None):
    """Fast #149 atlas_search hub bridge (e.g. 6.2 2F -> 3F RR/TTC/BitS) + exact Act Select."""
    _, pads, st0, _, _, _, _, _, _ = inspect_m64(jp_gen, seed_m64)
    d = _load_star120_safe(STAR120_JP)
    d["atlas"]["children"] = [ch for ch in d["atlas"]["children"] if ch["name"] in (ALWAYS_KEEP | {hub_stage_name, course_stage_name})]
    dw = d["config"]["directive_weights"]
    dw["Painting::Enter"] = 90.0
    dw["Painting::*"] = 90.0
    dw["StarDoor::*"] = 70.0
    dw["Tech::Climb3F"] = 85.0
    dw["BowserStage::*"] = 85.0
    dw["Warp::*"] = 80.0
    dw["Door::Enter"] = 4.0
    if dw_extra:
        dw.update(dw_extra)
    for ch in d["atlas"]["children"]:
        p = ch.get("params", {})
        if ch.get("kind") == "Stage":
            p["min_stars"] = st0
            p["max_stars"] = st0
            if ch["name"] == course_stage_name:
                p["stage_bonus"] = 300
                p["directive_rules"] = []
    os.makedirs(work_dir, exist_ok=True)
    a_json = os.path.join(work_dir, "enter_atlas.json")
    json.dump(d, open(a_json, "w"))
    ent = run_atlas_v2(seed_m64, a_json, os.path.join(work_dir, "enter"), f"stars:{st0}@{target_level}.{goal_area}", minutes, use_gpu=False, use_geo=False)
    if not ent:
        return None, None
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
    ok = N.finish_act_select_in_place(g, sj, out, target_level, target_act, goal_area=goal_area, jp_gen=jp_gen)
    out_m64 = os.path.join(work_dir, "course_entry.m64")
    C.save_m64(out_m64, hdr, out)
    print(f"  [BRIDGE OK={ok}] lvl={sj.level}.{sj.area} act={sj.act} (want {target_act}) st={sj.stars} f={len(out)}", flush=True)
    return (out if ok else None), out_m64


def export_tree_node_m64(run_dir, node_id, hdr, out_m64):
    """Export ANY node_id directly from oss2 tree.bin into a valid JP 0x400-header .m64 in ~50ms."""
    data = open(os.path.join(run_dir, "tree.bin"), "rb").read()
    (count,) = struct.unpack_from("<I", data, 0)
    pos, recs = 4, []
    for _ in range(count):
        parent, n = struct.unpack_from("<iI", data, pos)
        recs.append((parent, pos + 8, n))
        pos += 8 + 4 * n
    chain, i = [], int(node_id)
    while i >= 0:
        chain.append(i)
        i = recs[i][0]
    raw = b"".join(data[recs[idx][1] : recs[idx][1] + 4 * recs[idx][2]] for idx in reversed(chain))
    pads = []
    for off in range(0, len(raw), 4):
        btn, sx, sy = struct.unpack_from(">Hbb", raw, off)
        pads.append(GamePad(btn, sx, sy))
    os.makedirs(os.path.dirname(os.path.abspath(out_m64)), exist_ok=True)
    C.save_m64(out_m64, hdr, pads)
    return pads


def export_best_cell_from_run(run_dir, hdr, out_m64, score_fn, min_frames=0):
    """Scan cells.jsonl in run_dir, pick the cell with highest score_fn(cell, objs_by_id) >= 0
    (ties broken by earliest frames), and export its exact Frame-0 .m64 from tree.bin!"""
    objs = {o["id"]: o["name"] for o in json.load(open(os.path.join(run_dir, "objectives.json")))}
    best = None  # (score, -frames, node_id, cell_id)
    with open(os.path.join(run_dir, "cells.jsonl")) as f:
        for ln in f:
            c = json.loads(ln)
            if c.get("frames", 0) < min_frames:
                continue
            sc = score_fn(c, objs)
            if sc is None or sc < 0:
                continue
            cand = (sc, -c["frames"], c["node"], c["id"])
            if best is None or cand > best:
                best = cand
    if best is None:
        return None, None
    pads = export_tree_node_m64(run_dir, best[2], hdr, out_m64)
    print(f"  [TREE EXPORT] cell={best[3]} node={best[2]} score={best[0]} f={len(pads)} -> {out_m64}", flush=True)
    return pads, best[0]


