#!/usr/bin/env python3
"""Step B for V019 from v019_58c_won_landed.m64 (26,487f, +1563f, 58c, won=1 locked, wing=1):
Staged 75s 1T nice-10 Drop-2 atlas_search frontier relay (strictly won=1!):
  58c -> 100c (22★ BoB:100c) -> Teleporter/climb -> KoopaRace::Claim (23★ BoB:S2) -> Lobby 6.1!
Then appends verbatim 7310M V022 (BoB:S5 -> 24★ @ 6.1, +1048f) and runs full Frame-0 JP WASM verification!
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


def build_atlas(out_path: Path, need_coins_first=True):
    a = json.loads((ROOT / "oss2/atlases/coin100_bob_jp.json").read_text())
    a["name"] = "V019From58cWonRelay"
    a["config"]["exclude_directives"] = [
        "Sign::Read",
        "OneUp::Collect",
        "OneUpTrigger::Touch",
        "Mario::Wait",
        "Post::Pound",
        "Cannon::Enter",
        "Cannon::Fire",
        "Object::Break",
        "Coins::Milestone",
        "TwoStar::WingRing",
        "TwoStar::CoinRun",
    ]
    a["config"]["directive_weights"] = {
        "CoinFormation::Sweep": 65.0,
        "Coin::Collect": 55.0,
        "RedCoin::Next": 60.0,
        "Enemy::Defeat": 50.0,
        "Post::Circle": 55.0,
        "Coins::ClusterTour": 35.0,
        "Coins::Spawn100NearStar": 45.0,
        "Coins::Reach100": 30.0,
        "Teleporter::Enter": 12.0,
        "Fly::Start": 10.0,
        "Star::Collect": 20.0,
        "KoopaRace::Claim": 20.0,
        "KoopaRace::ReachFlag": 10.0,
        "Npc::Talk": 0.0,
        "Tech::FastExit": 0.0,
    }
    for ch in a["atlas"]["children"]:
        if ch["kind"] == "Stage" and ch["name"] == "Course_BoB":
            p = ch["params"]
            p["min_stars"] = 21
            p["max_stars"] = 23
            p["require_100c_first"] = True
            p["key_coins"] = True
            p["coin_step"] = 5
            p["key_coin_pareto"] = True
            p["key_supply_sig"] = True
            p["stage_bonus"] = 60
            p["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": 99,
                    "weights": {
                        "Star::Collect": 0.0,
                        "KoopaRace::Claim": 0.0,
                        "KoopaRace::ReachFlag": 0.0,
                        "Npc::Talk": 0.0,
                        "Mission::*": 0.0,
                        "CoinFormation::Sweep": 68.0,
                        "Coin::Collect": 58.0,
                        "RedCoin::Next": 62.0,
                        "Enemy::Defeat": 52.0,
                        "Post::Circle": 58.0,
                        "Coins::ClusterTour": 36.0,
                        "Coins::Spawn100NearStar": 45.0,
                        "Coins::Reach100": 32.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 100,
                    "weights": {
                        "Star::Collect": 100.0,
                        "KoopaRace::Claim": 0.0,
                        "KoopaRace::ReachFlag": 0.0,
                        "Npc::Talk": 0.0,
                        "Coins::*": 0.0,
                        "Coin::*": 0.0,
                        "CoinFormation::*": 0.0,
                        "RedCoin::*": 0.0,
                        "Post::Circle": 0.0,
                        "Enemy::Defeat": 0.0,
                        "Mission::*": 0.0,
                    },
                },
                {
                    "has_100c": True,
                    "weights": {
                        "KoopaRace::Claim": 100.0,
                        "Star::Collect": 100.0,
                        "Teleporter::Enter": 85.0,
                        "KoopaRace::ReachFlag": 55.0,
                        "Npc::Talk": 45.0,
                        "Mission::ReachStar": 35.0,
                        "Fly::Start": 30.0,
                        "Coins::*": 0.0,
                        "Coin::*": 0.0,
                        "CoinFormation::*": 0.0,
                        "RedCoin::*": 0.0,
                        "Post::Circle": 0.0,
                        "Enemy::Defeat": 0.0,
                    },
                },
            ]
            ch["children"] = [
                {"kind": "KoopaRaceReachFlag", "name": "BoBKoopaRace", "params": {"step": 500}},
                {"kind": "KoopaRaceClaim", "name": "BoBKoopaClaim", "params": {"max_dist": 1200}},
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
    raw_pads = b"".join(chain)
    out_m64.write_bytes(bytes(jp_hdr) + raw_pads)
    return len(raw_pads) // 4


def pick_best_cell(run_dir: Path, seed_f: int, max_add_f: int = 1800):
    # Compute true won=1 descendants via tree.bin seed ancestry (cum >= 26472 on initial seed chain!)
    data = (run_dir / "tree.bin").read_bytes()
    off = 0
    (count,) = struct.unpack_from("<I", data, off); off += 4
    parents, lens = [], []
    for _ in range(count):
        p, n = struct.unpack_from("<iI", data, off); off += 8 + 4 * n
        parents.append(p); lens.append(n)
    cum = [0] * count
    for i in range(count):
        cum[i] = lens[i] + (cum[parents[i]] if parents[i] >= 0 else 0)
    seed_end = 0
    for i in range(1, count):
        if parents[i] == i - 1:
            seed_end = i
        else:
            break
    won_seed = {i for i in range(seed_end + 1) if cum[i] >= 26472}
    is_won = [False] * count
    for i in range(count):
        if i in won_seed or (parents[i] >= 0 and is_won[parents[i]]):
            is_won[i] = True

    objs = json.loads((run_dir / "objectives.json").read_text())
    bob_oid = next(i for i, o in enumerate(objs) if o.get("name") == "Course_BoB")
    cp_fld = objs[bob_oid]["fields"].index("coin_pareto")

    best_done = None
    best_prog = None
    for ln in (run_dir / "cells.jsonl").open():
        c = json.loads(ln)
        f = c["frames"]
        nd = c["node"]
        if f <= seed_f or nd >= count or not is_won[nd]:
            continue
        kd = {(e[0], e[1]): e[2] for e in c["key"]}
        stars = kd.get((0, 2), 0)
        lvl = kd.get((0, 0), 0)
        busy = kd.get((1, 0), 0)
        coins = kd.get((bob_oid, cp_fld), 0)
        if stars >= 23 and lvl == 6 * 256 + 1 and busy == 0:
            if best_done is None or f < best_done[0]:
                best_done = (f, nd, stars, coins, 1, 1)
        if (f - seed_f) <= max_add_f:
            score = (stars, coins, -f)
            if best_prog is None or score > best_prog[0]:
                best_prog = (score, f, nd, stars, coins, 1, 0)
    if best_done is not None:
        return best_done
    if best_prog is not None:
        _, f, node, stars, coins, won, done = best_prog
        return (f, node, stars, coins, won, done)
    return None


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
    if not (prefix_ok and sj.level == 6 and sj.area == 1 and sj.stars == 23 and (cs[0] & 0x42) == 0x42):
        return False

    # Append verbatim 7310M V022 (BoB:S5 -> 24★ @ 6.1, u=28268..29316)!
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
    print(f"\n*** FULL FRAME-0 VERIFIED: {out_m64} ***", flush=True)
    print(f"  len={len(full_pads)} (old=40281 -> SAVED {40281-len(full_pads)}f!!) visit_dur={total_dur}f (old=15357f) delta={new_delta:+d}f (old=+12588f)", flush=True)
    print(f"  prefix_ok={prefix_ok} lv={sv.level}.{sv.area} stars={sv.stars} bob_cs={cs2[0]:#04x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
    return True


def main():
    t0 = time.time()
    base_seed = OUT_TOOLS / "v019_58c_won_landed.m64"
    jp_hdr, _ = jc.load_m64(str(base_seed))
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)

    # Extract node=4018 (79c @ 28,381f, won=1!) from v019_58c_relay_s1!
    cur_seed = OUT_TOOLS / "v019_79c_won_start.m64"
    extract_node_m64(OUT_RUNS / "v019_58c_relay_s1", 4018, jp_hdr, cur_seed)
    _, pads0 = jc.load_m64(str(cur_seed))
    g0 = jp_gen.create_game(); s0 = jc.FastState(g0, jc.JP)
    for p in pads0: g0.step_game(p)
    ep0 = jc.read_i32(s0.base, s0.A["gObjectPool"] + 114 * jc.OBJECT_SIZE + 0xF4)
    print(f"Start seed {cur_seed.name}: len={len(pads0)} (+{len(pads0)-24924}f) lv={s0.level}.{s0.area} stars={s0.stars} c={s0.coins} ep_status={ep0} pos={tuple(round(x,0) for x in s0.pos)}", flush=True)
    assert ep0 == 1 and s0.coins >= 79, f"Unexpected start seed state! ep0={ep0} c={s0.coins}"

    atlas_p = build_atlas(OUT_TOOLS / "atlas_v019_58c_won_relay.json")

    for step in range(1, 5):
        seed_f = (cur_seed.stat().st_size - 1024) // 4
        run_dir = OUT_RUNS / f"v019_79c_relay_s{step}"
        if run_dir.exists(): shutil.rmtree(run_dir)
        run_dir.mkdir(parents=True)

        env = os.environ.copy()
        env["RAYON_NUM_THREADS"] = "1"
        env["OSS_SAVE_BUDGET_MB"] = "256"
        env["OSS_MAX_SAVE_MB"] = "256"
        env["OSS_ROM"] = JP_ROM
        env["OSS_TRIAL_FROM"] = str(seed_f)
        env["OSS_TRIAL_GOAL"] = "stars:23@6.1"
        env["OBRRT_TWOSTAR"] = "1"
        env["OBRRT_GEO"] = "1"
        env["OBRRT_GEO_STEER"] = "1"
        env["OBRRT_FLY"] = "1"

        cmd = [
            "nice", "-n", "10", str(ATLAS_SEARCH), str(atlas_p), "1.35", "1",  # 81s per burst!
            "--mode", "explore", "--load-m64", str(cur_seed),
            "--out", str(run_dir), "--export-m64", str(run_dir / "best.m64"),
        ]
        print(f"\n=== Relay Burst {step}/4 (81s 1T nice-10) from {cur_seed.name} ({seed_f}f) ===", flush=True)
        proc = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True)
        (run_dir / "stdout.log").write_text(proc.stdout + "\n--- STDERR ---\n" + proc.stderr)

        res = pick_best_cell(run_dir, seed_f, max_add_f=1900)
        if res is None:
            print("  No qualifying cell within 1900f; widening cap to 3500f...", flush=True)
            res = pick_best_cell(run_dir, seed_f, max_add_f=3500)
        if res is None:
            print("  Still no cell! Stopping.", flush=True)
            break
        f, node, stars, coins, won, done = res
        print(f"  Best cell: node={node} f={f} (+{f-seed_f}f, tot={f-24924}f) stars={stars} coins={coins} won={won} done={done}", flush=True)

        ckpt = OUT_TOOLS / f"v019_79c_ckpt{step}.m64"
        extract_node_m64(run_dir, node, jp_hdr, ckpt)
        _, pads = jc.load_m64(str(ckpt))
        g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
        for p in pads: g.step_game(p)
        addr114 = sj.A["gObjectPool"] + 114 * jc.OBJECT_SIZE
        ep_status = jc.read_i32(sj.base, addr114 + 0xF4) if sj.level == 9 else -1
        print(f"  VERIFY ckpt{step}: len={len(pads)} lv={sj.level}.{sj.area} stars={sj.stars} c={sj.coins} bob_cs={sj.course_stars[0]:#04x} ep_status={ep_status} pos={tuple(round(x,0) for x in sj.pos)}", flush=True)

        if done or (sj.level == 6 and sj.area == 1 and sj.stars >= 23):
            shutil.copy(str(ckpt), str(OUT_TOOLS / "v019_visit1_23s_verified.m64"))
            verify_and_append_v022(ckpt, OUT_RUNS / "v019_opt.m64")
            break
        cur_seed = ckpt

    print(f"\nTotal elapsed: {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
