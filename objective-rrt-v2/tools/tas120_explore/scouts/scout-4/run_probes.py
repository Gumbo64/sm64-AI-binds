#!/usr/bin/env python3
"""Slice 4 (scout-4) fast JP smoke probes (2T max, 45s each):
1. V077 THI:S3 Koopa Race (with boosted Koopa facets/weights)
2. V081 SL:S5 8 Red Coins (with missing key_red_coins/key_red_coin_mask/red_coin_star=4 added!)
3. V087 WDW:S3 Secrets in Shallows & Sky (with ObjectCount(bhvHiddenStarTrigger) + SecretTriggerTouch added!)
4. WDW Cannon::Fire post-#101 (with NpcTalk(Buddy) + ObjectCount(bhvCannonClosed) + CannonEnter + CannonFire!)
"""
import copy
import json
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
        print("  STDERR tail:", proc.stderr[-500:], flush=True)
    st_path = os.path.join(out_dir, "stats.json")
    if os.path.exists(st_path):
        st = json.load(open(st_path))
        print(f"  cells={st.get('cells')} elapsed_s={st.get('elapsed_s', 0):.1f}", flush=True)
        for g in st.get("groups", []):
            print(f"  group: {g}", flush=True)
        kinds = st.get("ga", {}).get("kinds", {})
        print("  ga.kinds (non-trivial):", flush=True)
        for k, v in sorted(kinds.items(), key=lambda kv: -kv[1].get("tried", 0)):
            print(f"    {k:28s} tried={v.get('tried',0):4d} met={v.get('met',0):4d} succ={v.get('succ',0):4d} added={v.get('added',0):4d} impr={v.get('improved',0):4d}", flush=True)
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
    print(
        f"  [{tag} END] f={len(pads)} lvl={st.level}.{st.area} act={st.act} "
        f"stars={st.stars} coins={st.coins} reds={st.red_coins} "
        f"pos={[round(x,1) for x in st.pos]} act_hex={hex(st.action)} "
        f"SL=0x{sl_b:02x} WDW=0x{wdw_b:02x} THI=0x{thi_b:02x}",
        flush=True,
    )


def make_sl_act5_seed(jp_gen):
    """Step chain/v081.m64 into SL Act 5 (Shell Shreddin' for Red Coins)."""
    g = jp_gen.create_game()
    hdr, pads = C.load_m64(os.path.join(OBRRT, "tools/jp_port/chain/v081.m64"))
    for p in pads:
        g.step_game(p)
    st = C.FastState(g, C.JP)
    out = list(pads)
    # Wait for act select, move right 4 times (Act 1 -> Act 5), then press A
    seen_sel = False
    sel_f = 0
    for f in range(400):
        if st.act_select:
            seen_sel = True
            # On JP act select, cursor starts at 0 (Act 1); flick stick right (+80) on alternating frames
            if sel_f in (2, 6, 10, 14):
                pad = GamePad(0, 80, 0)
            elif sel_f >= 20 and (sel_f % 2 == 0):
                pad = GamePad(C.A_BTN, 0, 0)
            else:
                pad = GamePad(0, 0, 0)
            sel_f += 1
        else:
            pad = GamePad(0, 0, 0)
        g.step_game(pad)
        out.append(pad)
        if st.level == 10 and st.area == 1 and st.transition == 0 and st.action == C.ACT_IDLE:
            break
    seed_path = os.path.join(SCOUT_DIR, "sl_s5_act5_jp_seed.m64")
    C.save_m64(seed_path, hdr, out)
    # Check shell & red coins
    txt = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    bhv_map = {}
    for m in re.finditer(r'(0x[0-9a-fA-F_]+)\s*,\s*"(bhv\w+)"', txt):
        bhv_map[int(m.group(1).replace("_", ""), 16)] = m.group(2)
    pool = C.JP["gObjectPool"]
    reds = 0
    shells = []
    for i in range(240):
        b = pool + i * 0x260
        if C.read_i16(st.base, b + 0x74) == 0:
            continue
        bn = bhv_map.get(C.read_u32(st.base, b + 0x20C), "")
        if bn == "bhvRedCoin":
            reds += 1
        elif "Shell" in bn or "Exclamation" in bn:
            pos = [round(C.read_f32(st.base, b + 0xA0 + k * 4), 1) for k in range(3)]
            bp = C.read_u32(st.base, b + 392)
            shells.append((bn, hex(bp), pos))
    print(f"[SL ACT5 SEED] f={len(out)} lvl={st.level}.{st.area} act={st.act} stars={st.stars} reds={reds} boxes/shells={shells[:6]}", flush=True)
    return seed_path


def main():
    base = load_base_atlas()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)

    # 1. PROBE 1: V077 THI:S3 Koopa Race
    thi_stages = extract_children(base, ["Course_THI_Huge", "Course_THI_Tiny", "Course_THI_Cave"])
    for s in thi_stages:
        widen_stage(s)
    thi_huge = thi_stages[0]
    thi_huge["params"]["directive_weights"] = {
        "Npc::Talk": 30.0,
        "Dialog::Yes": 40.0,
        "Dialog::Advance": 30.0,
        "KoopaRace::ReachFlag": 50.0,
        "KoopaRace::Await": 40.0,
        "KoopaRace::Claim": 45.0,
        "Star::Collect": 45.0,
        "WarpHole::Enter": 0.0,
        "Pipe::Enter": 0.0,
    }
    # Add uncapped NpcTalk facet for bhvKoopa so approaching Koopa is keyed from >1200u too!
    thi_huge["children"].append({
        "kind": "NpcTalk",
        "name": "THIKoopaApproach",
        "params": {"bhv": "bhvKoopa", "param2": [3], "star_bhv": "self", "step": 400}
    })
    atlas_thi = build_wrapper_atlas(base, "Scout4_THI_S3", thi_stages)
    m_thi = run_probe(
        "p1_thi_s3",
        atlas_thi,
        os.path.join(OBRRT, "runs/jp120_cleanup/v3_step_01_thi_s3_koopa/course_start.m64"),
        "stars:99",
        seconds=45,
        extra_env={"OBRRT_GOAL_WIDE": "1", "OBRRT_GOAL_MIN": "10.0"},
    )
    inspect_result(jp_gen, "p1_thi_s3", m_thi)

    # 2. PROBE 2: V081 SL:S5 8 Red Coins (WITH key_red_coins + key_red_coin_mask + red_coin_star=4!)
    sl_seed = make_sl_act5_seed(jp_gen)
    sl_stages = extract_children(base, ["Course_SL"])
    widen_stage(sl_stages[0])
    sl_stages[0]["params"]["key_red_coins"] = True
    sl_stages[0]["params"]["key_red_coin_mask"] = True
    sl_stages[0]["params"]["red_coin_star"] = 4
    sl_stages[0]["params"]["directive_weights"] = {
        "RedCoin::Next": 40.0,
        "RedCoin::Chain2": 20.0,
        "Mission::ReachRedCoinStar": 45.0,
        "Star::Collect": 50.0,
        "Shell::Ride": 18.0,
        "Object::Break": 10.0,
        "Mission::ReachStar": 0.0,
        "Mission::ReachBox": 0.0,
        "BigBully::PushOff": 0.0,
    }
    atlas_sl = build_wrapper_atlas(base, "Scout4_SL_S5", sl_stages)
    m_sl = run_probe(
        "p2_sl_s5",
        atlas_sl,
        sl_seed,
        "stars:81",
        seconds=45,
        extra_env={"OBRRT_EXCLUDE_KINDS": "Mission::ReachStar,Mission::ReachBox,BigBully::PushOff,Warp::Enter,Pipe::Enter"},
    )
    inspect_result(jp_gen, "p2_sl_s5", m_sl)

    # 3. PROBE 3: V087 WDW:S3 Secrets in Shallows & Sky (WITH ObjectCount(bhvHiddenStarTrigger) + SecretTriggerTouch!)
    wdw_stages = extract_children(base, ["Course_WDW"])
    widen_stage(wdw_stages[0])
    wdw_stages[0]["params"]["directive_weights"] = {
        "SecretTrigger::Touch": 40.0,
        "Secrets::Tour": 40.0,
        "Object::Break": 24.0,
        "Block::Push": 28.0,
        "WdwWater::Raise": 28.0,
        "WaterDiamond::Touch": 14.0,
        "Mission::ReachHiddenStar": 45.0,
        "Star::Collect": 50.0,
        "Npc::Talk": 0.0,
    }
    wdw_stages[0]["children"].extend([
        {
            "kind": "ObjectCount",
            "name": "WDWSecretsCount",
            "params": {"bhv": ["bhvHiddenStarTrigger"], "max_count": 5}
        },
        {
            "kind": "SecretTriggerTouch",
            "name": "WDWSecretTouch",
            "params": {"step": 400}
        },
    ])
    atlas_wdw_s3 = build_wrapper_atlas(base, "Scout4_WDW_S3", wdw_stages)
    m_wdw_s3 = run_probe(
        "p3_wdw_s3",
        atlas_wdw_s3,
        os.path.join(OBRRT, "runs/jp120_cleanup/v3_step_03_wdw_s3/course_start.m64"),
        "stars:99",
        seconds=45,
    )
    inspect_result(jp_gen, "p3_wdw_s3", m_wdw_s3)

    # 4. PROBE 4: WDW Cannon -> Downtown post-#101
    wdw_can_stages = extract_children(base, ["Course_WDW", "Course_WDW_Town"])
    for s in wdw_can_stages:
        widen_stage(s)
    wdw_can_stages[0]["params"]["directive_weights"] = {
        "WdwWater::Raise": 35.0,
        "WaterDiamond::Touch": 20.0,
        "Npc::Talk": 35.0,
        "Dialog::Advance": 30.0,
        "Cannon::Enter": 45.0,
        "Cannon::Fire": 50.0,
        "SecretTrigger::Touch": 0.0,
        "Secrets::Tour": 0.0,
        "Object::Break": 0.0,
    }
    wdw_can_stages[0]["children"].extend([
        {
            "kind": "ObjectCount",
            "name": "WDWCannonClosed",
            "params": {"bhv": ["bhvCannonClosed"], "max_count": 1}
        },
        {
            "kind": "NpcTalk",
            "name": "WDWCannonBuddy",
            "params": {"bhv": "bhvBobombBuddyOpensCannon", "step": 400}
        },
        {
            "kind": "CannonEnter",
            "name": "WDWCannonEnter",
            "params": {}
        },
        {
            "kind": "CannonFire",
            "name": "WDWCannonFire",
            "params": {"yaw_sectors": 64, "pitch_sectors": 16, "miss_step": 250.0}
        },
    ])
    atlas_wdw_can = build_wrapper_atlas(base, "Scout4_WDW_Cannon", wdw_can_stages)
    m_wdw_can = run_probe(
        "p4_wdw_cannon",
        atlas_wdw_can,
        os.path.join(OBRRT, "runs/jp120_cleanup/v3_step_04_wdw_s5/course_start.m64"),
        "zone:11.2",
        seconds=45,
        extra_env={"OBRRT_GOAL_WIDE": "1"},
    )
    inspect_result(jp_gen, "p4_wdw_cannon", m_wdw_can)


if __name__ == "__main__":
    main()
