#!/usr/bin/env python3
"""Step A for V019 from v019_u25082_68c.m64 (26,601f, 68c, wing=1):
Reach Koopa Race summit flag (3304, 4293, -4603) BEFORE Koopa arrives at f=27,291 (+690f)
to permanently lock won=1 with >= 68 coins already banked!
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
from sm64_binds import SM64GameGenerator, GamePad

JP_ROM = "/workspaces/sm64-combined/baserom.jp.z64"
ATLAS_SEARCH = ROOT / "target/release/atlas_search"
OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"
OUT_RUNS = ROOT / "runs/old_star_opt/scout-6"


def build_flag_atlas(out_path: Path):
    a = json.loads((ROOT / "oss2/atlases/coin100_bob_jp.json").read_text())
    a["name"] = "V019WinRaceFrom68c"
    a["config"]["exclude_directives"] = [
        "Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait",
        "Post::Pound", "Cannon::Enter", "Cannon::Fire", "KoopaRace::Claim",
        "Star::Collect", "Npc::Talk", "Object::Break", "Post::Circle",
    ]
    a["config"]["directive_weights"] = {
        "KoopaRace::ReachFlag": 120.0,
        "Teleporter::Enter": 80.0,
        "Fly::Start": 60.0,
        "Fly::*": 45.0,
        "Tech::HyperFly": 50.0,
        "WingRed::Next": 15.0,
        "Coin::Collect": 8.0,
        "CoinFormation::Sweep": 8.0,
        "WallKick::Climb": 20.0,
        "TripleJumpWallKick::Climb": 20.0,
        "Mission::ReachStar": 30.0,
        "KoopaRace::Claim": 0.0,
        "Star::Collect": 0.0,
        "Cannon::Enter": 0.0,
        "Cannon::Fire": 0.0,
        "Npc::Talk": 0.0,
    }
    for ch in a["atlas"]["children"]:
        if ch["kind"] == "Stage" and ch["name"] == "Course_BoB":
            p = ch["params"]
            p["min_stars"] = 21
            p["max_stars"] = 21
            p["key_coins"] = False
            p["key_coin_pareto"] = False
            p["key_supply_sig"] = False
            p["require_100c_first"] = False
            p["directive_rules"] = []
            p["stage_bonus"] = 60
            ch["children"] = [
                {"kind": "KoopaRaceReachFlag", "name": "BoBKoopaRace", "params": {"step": 250}},
                {"kind": "CapState", "name": "BoBCap", "params": {"timer_step": 300}},
            ]
        elif ch["kind"] == "Stage" and ch["name"] == "Hub_Exit_BoB":
            ch["params"]["min_stars"] = 23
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
    raw_pads = b"".join(chain)
    out_m64.write_bytes(bytes(jp_hdr) + raw_pads)
    return len(raw_pads) // 4


def main():
    t0 = time.time()
    seed = OUT_TOOLS / "v019_u25082_68c.m64"
    jp_hdr, _ = jc.load_m64(str(seed))
    seed_f = (seed.stat().st_size - 1024) // 4
    atlas_p = build_flag_atlas(OUT_TOOLS / "atlas_v019_win_race.json")
    run_dir = OUT_RUNS / "v019_win_race"
    if run_dir.exists(): shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)

    env = os.environ.copy()
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = JP_ROM
    env["OSS_TRIAL_FROM"] = str(seed_f)
    env["OBRRT_GEO"] = "1"
    env["OBRRT_GEO_STEER"] = "1"
    env["OBRRT_FLY"] = "1"

    cmd = [
        "nice", "-n", "10", str(ATLAS_SEARCH), str(atlas_p), "0.95", "1",
        "--mode", "explore", "--load-m64", str(seed),
        "--out", str(run_dir), "--export-m64", str(run_dir / "best.m64"),
    ]
    print(f"Running 57s 1T nice-10 summit-flag dash from {seed.name} ({seed_f}f, 68c)...", flush=True)
    proc = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True)
    (run_dir / "stdout.log").write_text(proc.stdout + "\n--- STDERR ---\n" + proc.stderr)
    print("\n".join(proc.stdout.splitlines()[-12:]), flush=True)

    # Find best BoBKoopaRace cell (min dist_bucket / max won!) with frames < 27320!
    objs = json.loads((run_dir / "objectives.json").read_text())
    kr_oid = next(i for i, o in enumerate(objs) if o.get("name") == "BoBKoopaRace")
    print(f"BoBKoopaRace oid={kr_oid} fields={objs[kr_oid]['fields']}", flush=True)
    cands = []
    for ln in (run_dir / "cells.jsonl").open():
        c = json.loads(ln)
        if c["frames"] <= seed_f: continue
        kd = {(e[0], e[1]): e[2] for e in c["key"]}
        if any(e[0] == kr_oid for e in c["key"]):
            vals = tuple(kd.get((kr_oid, i), -1) for i in range(len(objs[kr_oid]["fields"])))
            cands.append((vals, c["frames"], c["node"]))
    # Sort by highest progress (fields typically: active/won or dist bucket)
    cands.sort(key=lambda x: (x[0], x[1]))
    print(f"Found {len(cands)} post-seed BoBKoopaRace cells! Top 10:", flush=True)
    for r in cands[:10]:
        print(" ", r, flush=True)
    print("Bottom 10:", flush=True)
    for r in cands[-10:]:
        print(" ", r, flush=True)

    # Extract the fastest cell that actually reached the summit flag (verify via WASM!)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    # Check top candidates from both ends (smallest dist bucket = 0!)
    test_nodes = []
    seen = set()
    for r in cands[:10] + cands[-10:]:
        if r[2] not in seen:
            seen.add(r[2]); test_nodes.append(r)

    best_win = None
    for vals, f, node in test_nodes:
        tmp = OUT_TOOLS / f"_tmp_flag_{node}.m64"
        extract_node_m64(run_dir, node, jp_hdr, tmp)
        _, pads = jc.load_m64(str(tmp))
        g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
        for p in pads: g.step_game(p)
        addr = sj.A["gObjectPool"] + 113 * jc.OBJECT_SIZE
        k_act = jc.read_i32(sj.base, addr + jc.OBJ_oAction)
        d_flag = ((sj.pos[0]-3304)**2 + (sj.pos[1]-4293)**2 + (sj.pos[2]+4603)**2)**0.5
        print(f"  node={node} f={f} (+{f-seed_f}f) vals={vals} c={sj.coins} wing={int((sj.flags&8)!=0)} d_flag={d_flag:.0f} k_act={k_act} pos={tuple(round(x,0) for x in sj.pos)}", flush=True)
        if d_flag < 400 and f < 27310 and (best_win is None or f < best_win[0]):
            best_win = (f, node, tmp, sj.coins)
        else:
            tmp.unlink(missing_ok=True)

    if best_win:
        f, node, tmp, c = best_win
        out_ckpt = OUT_TOOLS / "v019_68c_won.m64"
        shutil.move(str(tmp), str(out_ckpt))
        print(f"\n*** LOCKED SUMMIT FLAG BEFORE KOOPA!! {out_ckpt} f={f} (+{f-24924}f into V019!) coins={c} ***", flush=True)
    print(f"Elapsed: {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
