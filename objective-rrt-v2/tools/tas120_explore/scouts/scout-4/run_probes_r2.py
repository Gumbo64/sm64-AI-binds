#!/usr/bin/env python3
"""Slice 4 (scout-4) Round-2 targeted JP smoke probes (2T max, 30-55s each):
1. p2a_sl_enter_post130: Verify #130 Painting::Enter("sl") in Upstairs 6.2 -> 10.1 on JP ROM!
2. p2b_sl_s5_reds: Verify Course_SL WITH key_red_coins/key_red_coin_mask/red_coin_star=4 clears SL:S5 8 reds!
3. p3b_wdw_s3_low_water: Verify V087 WDW:S3 from LOW water (dry pushable metal boxes) + ObjectCount(bhvHiddenStarTrigger)!
4. p4b_wdw_cannon_fresh: Verify WDW Cannon chain (WdwWater::Raise -> Buddy -> Cannon::Enter -> Cannon::Fire) WITHOUT trial_cap bug!
5. Direct JP physics verification of CannonFire::aimed("wdw_town") trajectory AND KoopaRace::ReachFlag/Claim!
"""
import copy
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SCOUT_DIR = os.path.join(OBRRT, "tools/tas120_explore/scouts/scout-4")
ATLAS_BIN = os.path.join(OBRRT, "target/release/atlas_search")
STAR120_JP = os.path.join(OBRRT, "oss2/atlases/star120_jp.json")

sys.path.insert(0, os.path.join(OBRRT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def load_base_atlas():
    return json.load(open(STAR120_JP))


def extract_children(base, names):
    by_name = {c["name"]: copy.deepcopy(c) for c in base["atlas"]["children"]}
    return [by_name[n] for n in names if n in by_name]


def build_wrapper_atlas(base, name, stage_children):
    d = copy.deepcopy(base)
    d["name"] = name
    keep_globals = extract_children(base, ["Busy", "Dialog", "SaveMenu", "ActSelect"])
    d["atlas"]["children"] = keep_globals + stage_children
    return d


def widen_stage(st, clear_100c_rules=True):
    p = st["params"]
    p["min_stars"] = 0
    p["max_stars"] = 120
    if clear_100c_rules and "directive_rules" in p:
        p["directive_rules"] = []
    return st


def run_probe(tag, atlas_obj, seed_m64, goal, seconds=45, extra_env=None):
    atlas_path = os.path.join(SCOUT_DIR, f"atlas_{tag}.json")
    with open(atlas_path, "w") as f:
        json.dump(atlas_obj, f, indent=2)
    out_dir = os.path.join(OBRRT, f"runs/scout_scout-4_{tag}")
    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir, exist_ok=True)
    best_m64 = os.path.join(out_dir, "best.m64")
    n_seed = (os.path.getsize(seed_m64) - 1024) // 4
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "2"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = C.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    env["OSS_TRIAL_GOAL"] = goal
    env.pop("OSS_GPU_SIDECAR", None)
    if extra_env:
        env.update(extra_env)

    mins = seconds / 60.0
    cmd = [
        ATLAS_BIN, atlas_path, f"{mins:.2f}", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", out_dir,
        "--export-m64", best_m64,
    ]
    print(f"\n================ PROBE [{tag}] goal={goal} ({seconds}s, 2T) ================", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=OBRRT, env=env, capture_output=True, text=True, timeout=seconds + 90)
    dt = time.time() - t0
    print(f"  rc={proc.returncode} dt={dt:.1f}s", flush=True)
    if proc.returncode != 0:
        print("  STDERR tail:", proc.stderr[-400:], flush=True)
    st_path = os.path.join(out_dir, "stats.json")
    if os.path.exists(st_path):
        st = json.load(open(st_path))
        print(f"  cells={st.get('cells')} elapsed_s={st.get('elapsed_s', 0):.1f}", flush=True)
        for g in st.get("groups", []):
            print(f"  group: {g}", flush=True)
        kinds = st.get("ga", {}).get("kinds", {})
        print("  ga.kinds:", flush=True)
        for k, v in sorted(kinds.items(), key=lambda kv: -kv[1].get("tried", 0)):
            print(f"    {k:28s} tried={v.get('tried',0):4d} met={v.get('met',0):4d} succ={v.get('succ',0):4d} added={v.get('added',0):4d}", flush=True)
    if os.path.exists(best_m64):
        n_out = (os.path.getsize(best_m64) - 1024) // 4
        print(f"  best.m64: {n_seed} -> {n_out}f (+{n_out - n_seed}f)", flush=True)
        return best_m64
    return None


def inspect_result(jp_gen, tag, m64_path):
    if not m64_path or not os.path.exists(m64_path):
        print(f"  [{tag}] NO best.m64", flush=True)
        return
    g = jp_gen.create_game()
    _, pads = C.load_m64(m64_path)
    for p in pads:
        g.step_game(p)
    st = C.FastState(g, C.JP)
    sl_b = C.read_u16(st.base, C.JP["gSaveBuffer"] + 0x0C + 9) & 0xFF
    wdw_b = C.read_u16(st.base, C.JP["gSaveBuffer"] + 0x0C + 10) & 0xFF
    thi_b = C.read_u16(st.base, C.JP["gSaveBuffer"] + 0x0C + 12) & 0xFF
    env_ptr = C.read_u32(st.base, 0xb435e4)
    wl = C.read_i16(st.base, env_ptr + 12) if env_ptr > 0x100000 else -11000
    print(
        f"  [{tag} END] f={len(pads)} lvl={st.level}.{st.area} act={st.act} "
        f"stars={st.stars} coins={st.coins} reds={st.red_coins} wl={wl} "
        f"pos={[round(x,1) for x in st.pos]} act_hex={hex(st.action)} "
        f"SL=0x{sl_b:02x} WDW=0x{wdw_b:02x} THI=0x{thi_b:02x}",
        flush=True,
    )


def make_wdw_low_water_seed(jp_gen):
    """Step chain/v086.m64 (85*, Upstairs 6.2) -> check if chain/v088 enters WDW at low water!"""
    # Actually check chain/v088.m64 & chain/v087.m64! Let's see where v088 enters WDW.
    g = jp_gen.create_game()
    hdr, pads = C.load_m64(os.path.join(OBRRT, "tools/jp_port/chain/v088.m64"))
    st = C.FastState(g, C.JP)
    # Find first idle frame in L11 A1 after frame 137907 (end of v086)
    first_wdw = None
    for i, p in enumerate(pads):
        g.step_game(p)
        if i >= 137907 and st.level == 11 and st.area == 1 and st.transition == 0 and st.action == C.ACT_IDLE:
            env_ptr = C.read_u32(st.base, 0xb435e4)
            wl = C.read_i16(st.base, env_ptr + 12) if env_ptr > 0x100000 else -11000
            first_wdw = (i + 1, wl, st.act, st.stars, [round(x, 1) for x in st.pos])
            break
    if first_wdw:
        seed_path = os.path.join(SCOUT_DIR, "wdw_fresh_a1_jp_seed.m64")
        C.save_m64(seed_path, hdr, pads[:first_wdw[0]])
        print(f"[WDW FRESH SEED] f={first_wdw[0]} wl={first_wdw[1]} act={first_wdw[2]} stars={first_wdw[3]} pos={first_wdw[4]}", flush=True)
        return seed_path, first_wdw[3]
    print("[WDW FRESH SEED] could not find L11 A1 idle in v088!", flush=True)
    return None, None


def main():
    base = load_base_atlas()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)

    # 1. PROBE 2a: Verify #130 Painting::Enter("sl") in Upstairs 6.2 -> 10.1 (30s, 2T)
    sl_enter_stages = extract_children(base, ["Upstairs_74to118", "Course_SL"])
    for s in sl_enter_stages:
        widen_stage(s)
    sl_enter_stages[0]["params"]["directive_weights"] = {
        "Painting::Enter": 50.0,
        "Door::Enter": 40.0,
        "StarDoor::Enter": 0.0,
        "BowserStage::Enter": 0.0,
        "TtcClock::EnterAt": 0.0,
        "Npc::Talk": 0.0,
    }
    atlas_sl_enter = build_wrapper_atlas(base, "Scout4_SL_Enter", sl_enter_stages)
    m_sl_enter = run_probe(
        "p2a_sl_enter",
        atlas_sl_enter,
        os.path.join(OBRRT, "tools/jp_port/chain/v080.m64"),
        "zone:10.1",
        seconds=30,
    )
    inspect_result(jp_gen, "p2a_sl_enter", m_sl_enter)

    # 2. PROBE 2b: Verify SL:S5 8 Red Coins WITH key_red_coins/key_red_coin_mask/red_coin_star=4 (55s, 2T)
    sl_stages = extract_children(base, ["Course_SL"])
    widen_stage(sl_stages[0])
    sl_stages[0]["params"]["key_red_coins"] = True
    sl_stages[0]["params"]["key_red_coin_mask"] = True
    sl_stages[0]["params"]["red_coin_star"] = 4
    sl_stages[0]["params"]["directive_weights"] = {
        "RedCoin::Next": 55.0,
        "RedCoin::Chain2": 30.0,
        "Mission::ReachRedCoinStar": 60.0,
        "Star::Collect": 2.0,
        "Shell::Ride": 18.0,
        "Object::Break": 8.0,
        "Mission::ReachStar": 0.0,
        "Mission::ReachBox": 0.0,
        "BigBully::PushOff": 0.0,
        "WarpHole::Enter": 0.0,
    }
    atlas_sl_reds = build_wrapper_atlas(base, "Scout4_SL_S5_Clean", sl_stages)
    m_sl_reds = run_probe(
        "p2b_sl_s5_clean",
        atlas_sl_reds,
        os.path.join(SCOUT_DIR, "sl_s5_jp_seed.m64"),
        "stars:81",
        seconds=55,
        extra_env={"OBRRT_EXCLUDE_KINDS": "Mission::ReachStar,Mission::ReachBox,BigBully::PushOff,Warp::Enter,Pipe::Enter,WarpHole::Enter"},
    )
    inspect_result(jp_gen, "p2b_sl_s5_clean", m_sl_reds)

    # 3. Build fresh WDW A1 seed (from chain/v088, ZERO prior WDW Town visit -> no trial_cap bug!)
    wdw_seed, wdw_stars = make_wdw_low_water_seed(jp_gen)
    if wdw_seed:
        # PROBE 3b: WDW:S3 Secrets in Shallows & Sky from fresh WDW A1 seed (45s, 2T)
        wdw_s3_stages = extract_children(base, ["Course_WDW"])
        widen_stage(wdw_s3_stages[0])
        wdw_s3_stages[0]["params"]["directive_weights"] = {
            "SecretTrigger::Touch": 45.0,
            "Secrets::Tour": 45.0,
            "Object::Break": 20.0,
            "Block::Push": 30.0,
            "WdwWater::Raise": 20.0,
            "WdwWater::Lower": 20.0,
            "WaterDiamond::Touch": 12.0,
            "Mission::ReachHiddenStar": 55.0,
            "Star::Collect": 10.0,
            "Mission::ReachStar": 0.0,
            "Mission::ReachBox": 0.0,
            "Npc::Talk": 0.0,
        }
        wdw_s3_stages[0]["children"].extend([
            {"kind": "ObjectCount", "name": "WDWSecretsCount", "params": {"bhv": ["bhvHiddenStarTrigger"], "max_count": 5}},
            {"kind": "SecretTriggerTouch", "name": "WDWSecretTouch", "params": {"step": 400}},
        ])
        atlas_wdw_s3 = build_wrapper_atlas(base, "Scout4_WDW_S3_Fresh", wdw_s3_stages)
        m_wdw_s3 = run_probe(
            "p3b_wdw_s3_fresh",
            atlas_wdw_s3,
            wdw_seed,
            f"stars:{wdw_stars + 1}",
            seconds=45,
            extra_env={"OBRRT_EXCLUDE_KINDS": "Mission::ReachStar,Mission::ReachBox"},
        )
        inspect_result(jp_gen, "p3b_wdw_s3_fresh", m_wdw_s3)

        # PROBE 4b: WDW Cannon -> Downtown (zone:11.2) from fresh WDW A1 seed (45s, 2T)
        wdw_can_stages = extract_children(base, ["Course_WDW", "Course_WDW_Town"])
        for s in wdw_can_stages:
            widen_stage(s)
        wdw_can_stages[0]["params"]["directive_weights"] = {
            "WdwWater::Raise": 40.0,
            "WaterDiamond::Touch": 20.0,
            "Npc::Talk": 40.0,
            "Dialog::Advance": 30.0,
            "Cannon::Enter": 50.0,
            "Cannon::Fire": 60.0,
            "SecretTrigger::Touch": 0.0,
            "Secrets::Tour": 0.0,
            "Object::Break": 0.0,
            "Mission::ReachStar": 0.0,
            "Mission::ReachBox": 0.0,
            "Star::Collect": 0.0,
        }
        wdw_can_stages[0]["children"].extend([
            {"kind": "ObjectCount", "name": "WDWCannonClosed", "params": {"bhv": ["bhvCannonClosed"], "max_count": 1}},
            {"kind": "NpcTalk", "name": "WDWCannonBuddy", "params": {"bhv": "bhvBobombBuddyOpensCannon", "step": 400}},
            {"kind": "CannonEnter", "name": "WDWCannonEnter", "params": {}},
            {"kind": "CannonFire", "name": "WDWCannonFire", "params": {"yaw_sectors": 64, "pitch_sectors": 16, "miss_step": 250.0}},
        ])
        atlas_wdw_can = build_wrapper_atlas(base, "Scout4_WDW_Cannon_Fresh", wdw_can_stages)
        m_wdw_can = run_probe(
            "p4b_wdw_cannon_fresh",
            atlas_wdw_can,
            wdw_seed,
            "zone:11.2",
            seconds=45,
            extra_env={"OBRRT_GOAL_WIDE": "1"},
        )
        inspect_result(jp_gen, "p4b_wdw_cannon_fresh", m_wdw_can)


if __name__ == "__main__":
    main()
