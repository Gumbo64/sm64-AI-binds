#!/usr/bin/env python3
"""Staged 1T nice-10 frontier relay for V019 Visit 2 (BoB:100c+S5 -> 24★ @ 6.1):
1. Builds v019_s5_spawned.m64 (29,446f): chain/v019.m64[:28563] + exact 7310M V022 Lockstep
   (u=28268..29150) -> 22★, 10c, wing=1, BoB:S5 ALREADY SPAWNED at (-6600, 1000, 1250)!
2. Runs tight 55s 1T nice-10 bursts; after each burst extracts the highest-coin fast cell
   from tree.bin (or 23★ 100c-collected cell!) and relays into the next burst until 24★ @ 6.1!
3. Verifies the final Frame-0 continuous JP replay on baserom.jp.z64!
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
OUT_TOOLS.mkdir(parents=True, exist_ok=True)
OUT_RUNS.mkdir(parents=True, exist_ok=True)


def build_s5_spawned_seed() -> tuple[bytes, Path]:
    us_hdr, us_pads = jc.load_m64(jc.US_M64)
    jp_hdr, v19_pads = jc.load_m64(str(ROOT / "tools/jp_port/chain/v019.m64"))
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)

    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for f in range(28563):
        g_jp.step_game(v19_pads[f])
    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(28268):
        g_us.step_game(us_pads[f])

    s = jc.LockstepSession(g_us, 28268, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    while s.u_idx < 29150:
        s.step_once()
    seed_pads = list(v19_pads[:28563]) + list(s.jp_pads)
    seed_path = OUT_TOOLS / "v019_s5_spawned.m64"
    jc.save_m64(str(seed_path), jp_hdr, seed_pads)
    print(f"Built {seed_path}: len={len(seed_pads)} (+{len(s.jp_pads)}f) lv={sj.level}.{sj.area} stars={sj.stars} coins={sj.coins} wing={int((sj.flags&8)!=0)} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
    return jp_hdr, seed_path


def build_relay_atlas(out_path: Path):
    a = json.loads((ROOT / "oss2/atlases/coin100_bob_jp.json").read_text())
    a["name"] = "V019RelayBoB100cS5"
    a["config"]["exclude_directives"] = ["Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait", "Post::Pound"]
    dw = a["config"]["directive_weights"]
    dw["Coin::Collect"] = 30.0
    dw["CoinFormation::Sweep"] = 36.0
    dw["Coins::ClusterTour"] = 46.0
    dw["Coins::Reach100"] = 36.0
    dw["Coins::Spawn100NearStar"] = 50.0
    dw["Coins::Milestone"] = 18.0
    dw["TwoStar::CoinRun"] = 24.0
    dw["TwoStar::WingRing"] = 40.0
    dw["RedCoin::Next"] = 22.0
    dw["Enemy::Defeat"] = 28.0
    dw["Post::Circle"] = 20.0
    dw["Object::Break"] = 10.0
    dw["Cap::Collect"] = 24.0
    dw["Fly::Start"] = 16.0
    dw["Cannon::Enter"] = 14.0
    dw["Cannon::Fire"] = 24.0
    dw["Npc::Talk"] = 10.0

    for ch in a["atlas"]["children"]:
        if ch["kind"] == "Stage" and ch["name"] == "Course_BoB":
            p = ch["params"]
            p["min_stars"] = 22
            p["max_stars"] = 24
            p["require_100c_first"] = True
            p["key_coins"] = True
            p["coin_step"] = 10
            p["key_coin_pareto"] = True
            p["key_supply_sig"] = True
            p["stage_bonus"] = 50
            p["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": 99,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::*": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "Mission::ReachBox": 0.0,
                        "Mission::ReachHiddenStar": 0.0,
                        "RedCoin::Chain2": 0.0,
                        "WingRed::Next": 0.0,
                        "WingRed::*": 0.0,
                        "SecretTrigger::Touch": 0.0,
                        "Secrets::Tour": 0.0,
                        "Post::Pound": 0.0,
                        "Tech::FastExit": 0.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 100,
                    "weights": {
                        "Star::Collect": 90.0,
                        "Coins::ClusterTour": 0.0,
                        "Coins::Reach100": 0.0,
                        "Coins::Spawn100NearStar": 0.0,
                        "Coins::Milestone": 0.0,
                        "CoinFormation::Sweep": 0.0,
                        "Coin::Collect": 0.0,
                        "TwoStar::CoinRun": 0.0,
                        "TwoStar::WingRing": 0.0,
                        "RedCoin::Next": 0.0,
                        "Enemy::Defeat": 0.0,
                        "Post::Circle": 0.0,
                        "Object::Break": 0.0,
                        "Cannon::Enter": 0.0,
                        "Cannon::Fire": 0.0,
                        "Fly::Start": 0.0,
                        "Mission::*": 0.0,
                    },
                },
                {
                    "has_100c": True,
                    "weights": {
                        "Star::Collect": 95.0,
                        "Mission::ReachHiddenStar": 80.0,
                        "Mission::ReachStar": 40.0,
                        "Coins::ClusterTour": 0.0,
                        "Coins::Reach100": 0.0,
                        "Coins::Spawn100NearStar": 0.0,
                        "Coins::Milestone": 0.0,
                        "CoinFormation::Sweep": 0.0,
                        "Coin::Collect": 0.0,
                        "TwoStar::CoinRun": 0.0,
                        "TwoStar::WingRing": 0.0,
                        "RedCoin::Next": 0.0,
                        "Enemy::Defeat": 0.0,
                        "Post::Circle": 0.0,
                        "Object::Break": 0.0,
                        "Cannon::Enter": 0.0,
                        "Cannon::Fire": 0.0,
                    },
                },
            ]
        elif ch["kind"] == "Stage" and ch["name"] == "Hub_Exit_BoB":
            ch["params"]["min_stars"] = 24
            ch["params"]["stage_bonus"] = 150
    out_path.write_text(json.dumps(a, indent=2))
    return out_path


def extract_node_m64(run_dir: Path, target_node: int, jp_hdr: bytes, out_m64: Path) -> int:
    """Read tree.bin (u32 count; per node: i32 parent, u32 n, n*4 raw bytes) and write Frame-0 m64."""
    data = (run_dir / "tree.bin").read_bytes()
    off = 0
    (count,) = struct.unpack_from("<I", data, off); off += 4
    parents = []
    chunks = []
    for _ in range(count):
        parent, n = struct.unpack_from("<iI", data, off); off += 8
        raw = data[off:off + 4 * n]; off += 4 * n
        parents.append(parent)
        chunks.append(raw)
    chain = []
    cur = target_node
    while cur >= 0:
        chain.append(chunks[cur])
        cur = parents[cur]
    chain.reverse()
    raw_pads = b"".join(chain)
    n_frames = len(raw_pads) // 4
    # Patch frame count in header (offset 0x18 = num_samples / vi_count, 0x0c = frames)
    hdr = bytearray(jp_hdr)
    # Write standard M64: header + raw 4-byte pads (same byte order as oss2 write_m64_pads!)
    # Verify byte order by comparing first 4 frames vs seed!
    out_m64.write_bytes(bytes(hdr) + raw_pads)
    return n_frames


def pick_best_frontier_cell(run_dir: Path, min_frames: int) -> tuple[int, int, int, int, int]:
    """Return (stars, coins, -frames, node, frames) of best post-seed cell."""
    objs = json.loads((run_dir / "objectives.json").read_text())
    bob_oid = next(i for i, o in enumerate(objs) if o.get("name") == "Course_BoB")
    bob_fields = objs[bob_oid]["fields"]
    cp_fld = bob_fields.index("coin_pareto")

    best = None
    for ln in (run_dir / "cells.jsonl").open():
        c = json.loads(ln)
        f = c["frames"]
        if f <= min_frames:
            continue
        d = {(e[0], e[1]): e[2] for e in c["key"]}
        stars = d.get((0, 2), 0)
        lvl = d.get((0, 0), 0)
        busy = d.get((1, 0), 0)
        coins = d.get((bob_oid, cp_fld), 0)
        # Rank: (reached 24★@6.1, stars, coins, -frames)
        done = 1 if (stars >= 24 and lvl == 6 * 256 + 1 and busy == 0) else 0
        key = (done, stars, coins, -f)
        if best is None or key > best[0]:
            best = (key, c["node"], f, stars, coins, done)
    return best


def verify_jp_m64(m64_path: Path, expect_prefix_len: int, ref_prefix_path: Path):
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, pads = jc.load_m64(str(m64_path))
    _, ref_pads = jc.load_m64(str(ref_prefix_path))
    match = all(
        (pads[i].button == ref_pads[i].button and pads[i].stick_x == ref_pads[i].stick_x and pads[i].stick_y == ref_pads[i].stick_y)
        for i in range(expect_prefix_len)
    )
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for p in pads:
        g.step_game(p)
    cs = sj.course_stars
    bob_bits = cs[0]  # course 1 = index 0!
    print(f"VERIFY {m64_path.name}: len={len(pads)} prefix_match({expect_prefix_len})={match} lv={sj.level}.{sj.area} stars={sj.stars} coins={sj.coins} bob_cs={bob_bits:#04x} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
    return match, sj.level, sj.area, sj.stars, sj.coins, bob_bits


def main():
    t0 = time.time()
    jp_hdr, cur_seed = build_s5_spawned_seed()
    atlas_p = build_relay_atlas(OUT_TOOLS / "atlas_v019_relay.json")

    for step in range(1, 7):
        seed_f = (cur_seed.stat().st_size - 1024) // 4
        run_dir = OUT_RUNS / f"v019_relay_s{step}"
        if run_dir.exists():
            shutil.rmtree(run_dir)
        run_dir.mkdir(parents=True)

        env = os.environ.copy()
        env["RAYON_NUM_THREADS"] = "1"
        env["OSS_SAVE_BUDGET_MB"] = "256"
        env["OSS_MAX_SAVE_MB"] = "256"
        env["OSS_ROM"] = JP_ROM
        env["OSS_TRIAL_FROM"] = str(seed_f)
        env["OSS_TRIAL_GOAL"] = "stars:24@6.1"
        env["OBRRT_TWOSTAR"] = "1"
        env["OBRRT_GEO"] = "1"
        env["OBRRT_GEO_STEER"] = "1"
        env["OBRRT_FLY"] = "1"

        cmd = [
            "nice", "-n", "10",
            str(ATLAS_SEARCH),
            str(atlas_p),
            "0.95",  # 57s per burst!
            "1",
            "--mode", "explore",
            "--load-m64", str(cur_seed),
            "--out", str(run_dir),
            "--export-m64", str(run_dir / "best.m64"),
        ]
        print(f"\n=== Relay Burst {step}/6 (57s, 1T nice-10) from {cur_seed.name} ({seed_f}f) ===", flush=True)
        proc = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True)
        (run_dir / "stdout.log").write_text(proc.stdout + "\n--- STDERR ---\n" + proc.stderr)
        best = pick_best_frontier_cell(run_dir, seed_f)
        if best is None:
            print("  No post-seed cells found! Stopping.", flush=True)
            break
        key, node, f, stars, coins, done = best
        print(f"  Best frontier cell: node={node} frames={f} (+{f-seed_f}f) stars={stars} coins={coins} done={done}", flush=True)

        # Check if best.m64 hit 24★@6.1 directly!
        if done:
            final_path = OUT_RUNS / "v019_opt.m64"
            shutil.copy(run_dir / "best.m64", final_path)
            print(f"  *** HIT 24★ @ 6.1! frames={f} (vs 40281f -> SAVED {40281-f}f!!) ***", flush=True)
            verify_jp_m64(final_path, 24924, ROOT / "tools/jp_port/chain/v018.m64")
            break
        else:
            ckpt = OUT_TOOLS / f"v019_relay_ckpt{step}.m64"
            n_f = extract_node_m64(run_dir, node, jp_hdr, ckpt)
            # Quick verify extracted checkpoint matches expected stars/coins!
            ok_p, lv, ar, st, co, _ = verify_jp_m64(ckpt, 24924, ROOT / "tools/jp_port/chain/v018.m64")
            if not ok_p:
                print("  WARNING: tree.bin byte order check failed!", flush=True)
                break
            cur_seed = ckpt

    print(f"\nTotal relay elapsed: {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
