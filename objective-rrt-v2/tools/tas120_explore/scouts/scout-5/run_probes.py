#!/usr/bin/env python3
"""Slice-5 JP smoke probes (strictly 2 CPU threads, 45s each) for HMC:S2, SSL:S6, JRB:S4, JRB:S2."""
import json, os, shutil, subprocess, sys, time

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SCOUT_DIR = os.path.join(OBRRT_ROOT, "tools/tas120_explore/scouts/scout-5")
ATLAS_BIN = os.path.join(OBRRT_ROOT, "target/release/atlas_search")
STAR120_JP = os.path.join(OBRRT_ROOT, "oss2/atlases/star120_jp.json")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}

sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator


def build_atlas(keep_stages, out_json, dw_extra=None, stage_patch=None):
    d = json.load(open(STAR120_JP))
    d["atlas"]["children"] = [ch for ch in d["atlas"]["children"] if ch["name"] in (ALWAYS_KEEP | set(keep_stages))]
    dw = d["config"]["directive_weights"]
    # Non-100c single-star baseline weights
    dw.update({
        "Star::Collect": 60.0,
        "Mission::ReachStar": 50.0,
        "RedCoin::Next": 48.0,
        "RedCoin::Chain2": 40.0,
        "RedCoin::Ride": 48.0,
        "Mission::ReachRedCoinStar": 55.0,
        "SecretTrigger::Touch": 50.0,
        "Secrets::Tour": 55.0,
    })
    if dw_extra:
        dw.update(dw_extra)

    def patch(n):
        p = n.get("params")
        nm = n.get("name", "")
        if isinstance(p, dict):
            if n.get("kind") == "Stage":
                p["min_stars"] = 0
                p["max_stars"] = 120
            if nm.startswith("Course_"):
                p["stage_bonus"] = 90
                p["directive_rules"] = []
                p["key_coins"] = False
                p["key_coin_pareto"] = False
            if stage_patch and nm in stage_patch:
                stage_patch[nm](n)
        for ch in n.get("children", []):
            patch(ch)

    patch(d["atlas"])
    json.dump(d, open(out_json, "w"), indent=2)


def run_probe(gen, name, seed_m64, keep_stages, goal, minutes=0.75, dw_extra=None, stage_patch=None, extra_env=None):
    atlas_json = os.path.join(SCOUT_DIR, f"atlas_{name}.json")
    work_dir = os.path.join(OBRRT_ROOT, f"runs/scout_scout-5_{name}")
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    build_atlas(keep_stages, atlas_json, dw_extra=dw_extra, stage_patch=stage_patch)

    best_m64 = os.path.join(work_dir, "best.m64")
    n_seed = (os.path.getsize(seed_m64) - 1024) // 4
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "2"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = C.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = goal
    if extra_env:
        env.update(extra_env)

    cmd = [
        ATLAS_BIN, atlas_json, f"{minutes:.2f}", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"\n================ PROBE: {name} (goal={goal}, {minutes*60:.0f}s, 2T) ================", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=int(minutes * 60 + 90))
    dt = time.time() - t0
    stats_path = os.path.join(work_dir, "stats.json")
    stats = json.load(open(stats_path)) if os.path.exists(stats_path) else {}
    groups = [(g["name"], g["cells"], g.get("best_frames"), g.get("visits"), g.get("succ")) for g in stats.get("groups", [])]
    kinds = stats.get("ga", {}).get("kinds", {})
    print(f"  elapsed={dt:.1f}s frames={stats.get('frames', 0)} cells={stats.get('cells', 0)}", flush=True)
    print(f"  groups={groups}", flush=True)
    for k, v in sorted(kinds.items(), key=lambda kv: -kv[1].get("tried", 0))[:10]:
        print(f"    {k:28s}: tried={v['tried']:4d} met={v['met']:4d} succ={v['succ']:4d} add={v['added']:4d} imp={v['improved']:4d} f={v['frames']//1000:6d}k", flush=True)

    # Inspect best.m64 if produced
    if os.path.exists(best_m64):
        _, bpads = C.load_m64(best_m64)
        g = gen.create_game()
        s = C.FastState(g, C.JP)
        max_rc = 0
        for i, p in enumerate(bpads):
            g.step_game(p)
            if i >= n_seed and s.red_coins > max_rc:
                max_rc = s.red_coins
        print(f"  best.m64 ({len(bpads)}f, +{len(bpads)-n_seed}f): lvl={s.level}.{s.area} st={s.stars} c={s.coins} rc={s.red_coins}(max={max_rc}) pos=({s.pos[0]:.0f},{s.pos[1]:.0f},{s.pos[2]:.0f})", flush=True)
    else:
        print("  best.m64: NOT EXPORTED", flush=True)
    return stats


def main():
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    which = sys.argv[1:] or ["hmc_s2_base", "ssl_s6_pyr_base", "jrb_s4_8rc_base", "jrb_s2_eel_base"]

    if "hmc_s2_base" in which:
        run_probe(
            gen, "hmc_s2_base",
            os.path.join(SCOUT_DIR, "hmc_entry.m64"),
            ["Course_HMC"],
            "stars:45",
            minutes=0.75,
            dw_extra={"Mission::ReachStar": 0.0, "Hmc::DriveCoin": 55.0, "RedCoin::Next": 55.0, "RedCoin::Ride": 55.0, "Mission::ReachRedCoinStar": 65.0},
            extra_env={"OBRRT_GEO": "1"},
        )

    if "ssl_s6_pyr_base" in which:
        run_probe(
            gen, "ssl_s6_pyr_base",
            os.path.join(SCOUT_DIR, "ssl_pyramid_entry.m64"),
            ["Course_SSL", "Course_SSL_Pyramid"],
            "stars:62",
            minutes=0.75,
            dw_extra={"Secrets::Tour": 65.0, "SecretTrigger::Touch": 55.0, "Star::Collect": 70.0, "Mission::ReachStar": 0.0},
            extra_env={"OBRRT_GEO": "1"},
        )

    if "jrb_s4_8rc_base" in which:
        run_probe(
            gen, "jrb_s4_8rc_base",
            os.path.join(OBRRT_ROOT, "runs/jp120_cleanup/blitz_01b_jrb_s4/seed_99_8rc.m64"),
            ["Course_JRB", "Course_JRB_Ship"],
            "stars:100",
            minutes=0.75,
            dw_extra={"Star::Collect": 65.0, "Mission::ReachRedCoinStar": 65.0, "Cannon::Enter": 35.0, "Cannon::Fire": 45.0, "Platform::Board": 35.0, "Platform::Ride": 35.0},
            extra_env={"OBRRT_GEO": "1"},
        )

    if "jrb_s2_eel_base" in which:
        run_probe(
            gen, "jrb_s2_eel_base",
            os.path.join(OBRRT_ROOT, "runs/jp120_cleanup/blitz_02_jrb_s2/course_entry.m64"),
            ["Course_JRB", "Course_JRB_Ship"],
            "stars:99",
            minutes=0.75,
            dw_extra={"Eel::TouchTail": 70.0, "Star::Collect": 70.0, "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0, "Mission::ReachRedCoinStar": 0.0, "Mission::ReachStar": 0.0},
            extra_env={"OBRRT_GEO": "1"},
        )


if __name__ == "__main__":
    main()
