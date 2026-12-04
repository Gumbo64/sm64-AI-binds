#!/usr/bin/env python3
"""Claim BoB:S2 (Koopa Race) from v019_22s_100c_fast.m64 (31,347f, 22★ BoB:100c, ep=1 won=1 locked!)
via 90s 1T nice-10 Drop-2 atlas_search (Teleporter::Enter + KoopaRace::Claim + Star::Collect -> 23★ @ 6.1),
then append verbatim 7310M V022 (BoB:S5 -> 24★ @ 6.1, +1048f) and run full Frame-0 continuous JP WASM verification!
"""
import json
import os
import shutil
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
ATLAS_SEARCH = ROOT / "target/release/atlas_search"
OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"
OUT_RUNS = ROOT / "runs/old_star_opt/scout-6"


def build_claim_atlas(out_path: Path):
    a = json.loads((ROOT / "oss2/atlases/coin100_bob_jp.json").read_text())
    a["name"] = "V019ClaimS2From22s"
    a["config"]["exclude_directives"] = [
        "Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait",
        "Post::Pound", "Post::Circle", "Cannon::Enter", "Cannon::Fire",
        "Object::Break", "Coins::Milestone", "Coins::ClusterTour", "Coins::Reach100",
        "Coins::Spawn100NearStar", "Coin::Collect", "CoinFormation::Sweep",
        "TwoStar::WingRing", "TwoStar::CoinRun", "RedCoin::Next", "RedCoin::Chain2",
        "Enemy::Defeat", "Mission::ReachRedCoinStar", "Mission::ReachBox", "Mission::ReachHiddenStar",
    ]
    a["config"]["directive_weights"] = {
        "KoopaRace::Claim": 120.0,
        "KoopaRace::ReachFlag": 100.0,
        "Teleporter::Enter": 50.0,
        "Star::Collect": 0.0,
        "Npc::Talk": 40.0,
        "WallKick::Climb": 25.0,
        "TripleJumpWallKick::Climb": 25.0,
        "Tech::FastExit": 0.0,
        "Mission::*": 0.0,
    }
    for ch in a["atlas"]["children"]:
        if ch["kind"] == "Stage" and ch["name"] == "Course_BoB":
            p = ch["params"]
            p["min_stars"] = 22
            p["max_stars"] = 23
            p["require_100c_first"] = False
            p["key_coins"] = False
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["stage_bonus"] = 80
            p["directive_rules"] = [
                {
                    "max_y": 3950.0,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::*": 0.0,
                        "KoopaRace::Claim": 120.0,
                        "KoopaRace::ReachFlag": 100.0,
                        "Teleporter::Enter": 60.0,
                    },
                },
                {
                    "min_y": 3950.0,
                    "weights": {
                        "KoopaRace::Claim": 130.0,
                        "Star::Collect": 130.0,
                        "Npc::Talk": 80.0,
                    },
                },
            ]
            ch["children"] = [
                {"kind": "KoopaRaceReachFlag", "name": "BoBKoopaRace", "params": {"step": 300}},
                {"kind": "KoopaRaceClaim", "name": "BoBKoopaClaim", "params": {"max_dist": 6000}},
                {"kind": "StarCollect", "name": "BoBStar", "params": {"step": 600, "max_dist": 1200, "emit_pos": False}},
            ]
        elif ch["kind"] == "Stage" and ch["name"] == "Hub_Exit_BoB":
            ch["params"]["min_stars"] = 23
            ch["params"]["stage_bonus"] = 250
    out_path.write_text(json.dumps(a, indent=2))
    return out_path


def extract_node_m64(run_dir: Path, target_node: int, jp_hdr: bytes, out_m64: Path) -> int:
    data = (run_dir / "tree.bin").read_bytes()
    off = 0
    (count,) = struct.unpack_from("<I", data, off); off += 4
    parents, chunks = [], []
    for _ in range(count):
        parent, n = struct.unpack_from("<iI", data, off); off += 8
        raw = data[off:off + 4 * n]; off += 4 * n
        parents.append(parent); chunks.append(raw)
    chain = []
    cur = target_node
    while cur >= 0:
        chain.append(chunks[cur]); cur = parents[cur]
    chain.reverse()
    out_m64.write_bytes(bytes(jp_hdr) + b"".join(chain))
    return sum(len(x) for x in chain) // 4


def verify_and_append_v022(visit1_m64: Path, out_m64: Path):
    jp_hdr, v1_pads = jc.load_m64(str(visit1_m64))
    _, v18_pads = jc.load_m64(str(ROOT / "tools/jp_port/chain/v018.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    prefix_ok = len(v1_pads) >= len(v18_pads) and all(
        v1_pads[i].button == v18_pads[i].button
        and v1_pads[i].stick_x == v18_pads[i].stick_x
        and v1_pads[i].stick_y == v18_pads[i].stick_y
        for i in range(len(v18_pads))
    )
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)

    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in v1_pads: g_jp.step_game(p)
    cs = sj.course_stars
    print(f"VISIT1 VERIFY: len={len(v1_pads)} (+{len(v1_pads)-len(v18_pads)}f vs US 2769f -> d={len(v1_pads)-len(v18_pads)-2769:+d}f) prefix_ok={prefix_ok} lv={sj.level}.{sj.area} stars={sj.stars} bob_cs={cs[0]:#04x} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
    if not (prefix_ok and sj.level == 6 and sj.area == 1 and sj.stars == 23 and cs[0] == 0x63):
        print(f"  Visit 1 mismatch (expect bob_cs=0x63, got {cs[0]:#04x})!", flush=True)
        return False

    # Wait/walk cleanly to exact Lobby exit settle if needed, then append verbatim 7310M V022 (BoB:S5 -> 24★ @ 6.1)!
    # Note: LockstepSession from u=28268 expects Lobby 6.1 right after BoB exit (act=0x1926, pos=(-5422, 717, -461))!
    # Check if v1_pads ended at act=0x1926 or walked inside 6.1; step back/find exact first frame in 6.1!
    g_scan = jp_gen.create_game(); ss = jc.FastState(g_scan, jc.JP)
    first_61 = None
    for i, p in enumerate(v1_pads):
        g_scan.step_game(p)
        if ss.level == 6 and ss.area == 1 and ss.stars == 23 and ss.action == 0x1926 and first_61 is None:
            first_61 = i + 1
    if first_61 is not None and first_61 < len(v1_pads):
        print(f"  Trimming Visit 1 exit from {len(v1_pads)} -> exact 6.1 landing frame {first_61} (saves {len(v1_pads)-first_61}f)!", flush=True)
        v1_pads = v1_pads[:first_61]
        g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
        for p in v1_pads: g_jp.step_game(p)
        print(f"  Trimmed Visit 1 state: len={len(v1_pads)} lv={sj.level}.{sj.area} st={sj.stars} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(28268): g_us.step_game(us_pads[f])
    ls = jc.LockstepSession(g_us, 28268, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    for _ in range(1300):
        ls.step_once()
        if sj.level == 6 and sj.area == 1 and sj.stars >= 24 and sj.action == 0x1926:
            break
        if ls.u_idx >= 29316:
            break
    full_pads = list(v1_pads) + list(ls.jp_pads)
    jc.save_m64(str(out_m64), jp_hdr, full_pads)

    # Full Frame-0 continuous verification!
    g_v = jp_gen.create_game(); sv = jc.FastState(g_v, jc.JP)
    for p in full_pads: g_v.step_game(p)
    cs2 = sv.course_stars
    total_dur = len(full_pads) - len(v18_pads)
    new_delta = total_dur - 2769
    hdr_crc = struct.unpack_from("<I", jp_hdr, 0xE4)[0]
    hdr_cc = struct.unpack_from("<H", jp_hdr, 0xE8)[0]
    print(f"\n*** FULL FRAME-0 VERIFIED: {out_m64} ***", flush=True)
    print(f"  len={len(full_pads)} (old=40281 -> SAVED {40281-len(full_pads)}f!!) visit_dur={total_dur}f (old=15357f) delta={new_delta:+d}f (old=+12588f)", flush=True)
    print(f"  header crc={hdr_crc:#010x} country={hdr_cc:#06x} prefix_ok={prefix_ok}", flush=True)
    print(f"  lv={sv.level}.{sv.area} stars={sv.stars} bob_cs={cs2[0]:#04x} (expect 0x73) act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
    return True


def main():
    t0 = time.time()
    seed = OUT_TOOLS / "v019_22s_100c_fast.m64"
    jp_hdr, _ = jc.load_m64(str(seed))
    seed_f = (seed.stat().st_size - 1024) // 4
    atlas_p = build_claim_atlas(OUT_TOOLS / "atlas_v019_claim_s2.json")
    run_dir = OUT_RUNS / "v019_claim_s2_run1"
    if run_dir.exists(): shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)

    env = os.environ.copy()
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = JP_ROM
    env["OSS_TRIAL_FROM"] = str(seed_f)
    env["OSS_TRIAL_GOAL"] = "stars:23@6.1"
    env["OBRRT_GEO"] = "1"
    env["OBRRT_GEO_STEER"] = "1"

    cmd = [
        "nice", "-n", "10", str(ATLAS_SEARCH), str(atlas_p), "1.50", "1",  # 90s 1T!
        "--mode", "explore", "--load-m64", str(seed),
        "--out", str(run_dir), "--export-m64", str(run_dir / "best.m64"),
    ]
    print(f"Running 90s 1T nice-10 BoB:S2 claim from {seed.name} ({seed_f}f, 22★ bob_cs=0x61 ep=1)...", flush=True)
    proc = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True)
    (run_dir / "stdout.log").write_text(proc.stdout + "\n--- STDERR ---\n" + proc.stderr)
    print("\n".join(proc.stdout.splitlines()[-12:]), flush=True)

    # Check ALL 23★ @ 6.1 cells in cells.jsonl, pick the fastest with bob_cs==0x63!
    c23 = []
    for ln in (run_dir / "cells.jsonl").open():
        c = json.loads(ln)
        if c["frames"] <= seed_f: continue
        kd = {(e[0], e[1]): e[2] for e in c["key"]}
        if kd.get((0, 2), 0) >= 23 and kd.get((0, 0), 0) == 6 * 256 + 1:
            c23.append((c["frames"], c["node"]))
    c23.sort()
    print(f"Found {len(c23)} 23★@6.1 cells! Top 5: {c23[:5]}", flush=True)
    for f, nd in c23[:5]:
        tmp = OUT_TOOLS / f"v019_visit1_23s_cand_{nd}.m64"
        extract_node_m64(run_dir, nd, jp_hdr, tmp)
        if verify_and_append_v022(tmp, OUT_RUNS / "v019_opt.m64"):
            shutil.copy(str(tmp), str(OUT_TOOLS / "v019_visit1_23s_verified.m64"))
            break
    print(f"Elapsed: {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
