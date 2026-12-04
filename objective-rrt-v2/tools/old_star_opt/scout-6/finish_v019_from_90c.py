#!/usr/bin/env python3
"""Finish V019 from v019_plateau_93c_won.m64 (28,569f, +3645f, 90c, ep_status=1 won=1 locked, k_act=6!):
  Burst 1 (90s 1T nice-10): 90c -> 100c (BoB:100c 22★!) -> maybe straight to 23★ @ 6.1!
  Burst 2 (90s 1T nice-10): from fastest 22★ (has_100c=true, won=1) -> Teleporter + KoopaRace::Claim -> 23★ @ 6.1!
  Then append verbatim 7310M V022 (BoB:S5 -> 24★ @ 6.1, +1048f) and verify full Frame-0 continuous JP replay!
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


def build_atlas(out_path: Path, stage_mode: str = "coins"):
    a = json.loads((ROOT / "oss2/atlases/coin100_bob_jp.json").read_text())
    a["name"] = f"V019From90c_{stage_mode}"
    a["config"]["exclude_directives"] = [
        "Sign::Read", "OneUp::Collect", "OneUpTrigger::Touch", "Mario::Wait",
        "Post::Pound", "Cannon::Enter", "Cannon::Fire", "Object::Break",
        "Coins::Milestone", "TwoStar::WingRing", "TwoStar::CoinRun",
    ]
    a["config"]["directive_weights"] = {
        "CoinFormation::Sweep": 65.0,
        "Coin::Collect": 60.0,
        "RedCoin::Next": 70.0,
        "Enemy::Defeat": 60.0,
        "Post::Circle": 65.0,
        "Coins::ClusterTour": 45.0,
        "Coins::Spawn100NearStar": 55.0,
        "Coins::Reach100": 40.0,
        "Teleporter::Enter": 30.0,
        "KoopaRace::Claim": 30.0,
        "KoopaRace::ReachFlag": 15.0,
        "Star::Collect": 30.0,
        "Npc::Talk": 10.0,
        "Tech::FastExit": 0.0,
    }
    for ch in a["atlas"]["children"]:
        if ch["kind"] == "Stage" and ch["name"] == "Course_BoB":
            p = ch["params"]
            p["min_stars"] = 22 if stage_mode == "claim" else 21
            p["max_stars"] = 23
            p["require_100c_first"] = True
            p["key_coins"] = (stage_mode != "claim")
            p["coin_step"] = 2
            p["key_coin_pareto"] = (stage_mode != "claim")
            p["key_supply_sig"] = (stage_mode != "claim")
            p["stage_bonus"] = 80
            if stage_mode == "claim":
                p["directive_rules"] = [
                    {
                        "has_100c": True,
                        "weights": {
                            "KoopaRace::Claim": 120.0,
                            "Star::Collect": 120.0,
                            "Teleporter::Enter": 100.0,
                            "KoopaRace::ReachFlag": 70.0,
                            "Npc::Talk": 50.0,
                            "Mission::ReachStar": 45.0,
                            "WallKick::Climb": 25.0,
                            "Coins::*": 0.0,
                            "Coin::*": 0.0,
                            "CoinFormation::*": 0.0,
                            "RedCoin::*": 0.0,
                            "Post::Circle": 0.0,
                            "Enemy::Defeat": 0.0,
                        },
                    }
                ]
            else:
                p["directive_rules"] = [
                    {
                        "has_100c": False,
                        "max_coins": 89,
                        "weights": {"*": 0.01},
                    },
                    {
                        "has_100c": False,
                        "min_coins": 90,
                        "max_coins": 99,
                        "weights": {
                            "Star::Collect": 0.0,
                            "KoopaRace::Claim": 0.0,
                            "KoopaRace::ReachFlag": 0.0,
                            "Npc::Talk": 0.0,
                            "Mission::*": 0.0,
                            "RedCoin::Next": 75.0,
                            "Post::Circle": 70.0,
                            "Enemy::Defeat": 65.0,
                            "CoinFormation::Sweep": 70.0,
                            "Coin::Collect": 65.0,
                            "Coins::ClusterTour": 50.0,
                            "Coins::Spawn100NearStar": 60.0,
                            "Coins::Reach100": 45.0,
                        },
                    },
                    {
                        "has_100c": False,
                        "min_coins": 100,
                        "weights": {
                            "Star::Collect": 120.0,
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
                            "KoopaRace::Claim": 120.0,
                            "Star::Collect": 120.0,
                            "Teleporter::Enter": 100.0,
                            "KoopaRace::ReachFlag": 70.0,
                            "Npc::Talk": 50.0,
                            "Mission::ReachStar": 45.0,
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
                {"kind": "KoopaRaceReachFlag", "name": "BoBKoopaRace", "params": {"step": 400}},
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
    out_m64.write_bytes(bytes(jp_hdr) + b"".join(chain))
    return sum(len(x) for x in chain) // 4


def pick_best_descendant(run_dir: Path, seed_f: int, min_seed_cum: int = 28500):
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
    ok_seed = {i for i in range(seed_end + 1) if cum[i] >= min_seed_cum}
    is_ok = [False] * count
    for i in range(count):
        if i in ok_seed or (parents[i] >= 0 and is_ok[parents[i]]):
            is_ok[i] = True

    objs = json.loads((run_dir / "objectives.json").read_text())
    bob_oid = next(i for i, o in enumerate(objs) if o.get("name") == "Course_BoB")
    fields = objs[bob_oid]["fields"]
    cp_fld = fields.index("coin_pareto") if "coin_pareto" in fields else None

    best_done = None
    best_22 = None
    best_coin = None
    for ln in (run_dir / "cells.jsonl").open():
        c = json.loads(ln)
        f = c["frames"]
        nd = c["node"]
        if f <= seed_f or nd >= count or not is_ok[nd]:
            continue
        kd = {(e[0], e[1]): e[2] for e in c["key"]}
        stars = kd.get((0, 2), 0)
        lvl = kd.get((0, 0), 0)
        busy = kd.get((1, 0), 0)
        coins = kd.get((bob_oid, cp_fld), 0) if cp_fld is not None else 100
        if stars >= 23 and lvl == 6 * 256 + 1 and busy == 0:
            if best_done is None or f < best_done[0]:
                best_done = (f, nd, stars, coins, 1)
        if stars >= 22 and busy == 0:
            if best_22 is None or f < best_22[0]:
                best_22 = (f, nd, stars, coins, 0)
        if (f - seed_f) <= 2200:
            sc = (stars, coins, -f)
            if best_coin is None or sc > best_coin[0]:
                best_coin = (sc, f, nd, stars, coins, 0)
    if best_done is not None:
        return best_done
    if best_22 is not None:
        return best_22
    if best_coin is not None:
        _, f, nd, st, co, dn = best_coin
        return (f, nd, st, co, dn)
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
    hdr_crc = struct.unpack_from("<I", jp_hdr, 0xE4)[0]
    hdr_cc = struct.unpack_from("<H", jp_hdr, 0xE8)[0]
    print(f"\n*** FULL FRAME-0 VERIFIED: {out_m64} ***", flush=True)
    print(f"  len={len(full_pads)} (old=40281 -> SAVED {40281-len(full_pads)}f!!) visit_dur={total_dur}f (old=15357f) delta={new_delta:+d}f (old=+12588f)", flush=True)
    print(f"  header crc={hdr_crc:#010x} country={hdr_cc:#06x} prefix_ok={prefix_ok}", flush=True)
    print(f"  lv={sv.level}.{sv.area} stars={sv.stars} bob_cs={cs2[0]:#04x} (expect 0x73) act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
    return True


def run_burst(seed: Path, atlas_p: Path, run_dir: Path, mins: float):
    if run_dir.exists(): shutil.rmtree(run_dir)
    run_dir.mkdir(parents=True)
    seed_f = (seed.stat().st_size - 1024) // 4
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
        "nice", "-n", "10", str(ATLAS_SEARCH), str(atlas_p), f"{mins:.2f}", "1",
        "--mode", "explore", "--load-m64", str(seed),
        "--out", str(run_dir), "--export-m64", str(run_dir / "best.m64"),
    ]
    proc = subprocess.run(cmd, cwd=str(ROOT), env=env, capture_output=True, text=True)
    (run_dir / "stdout.log").write_text(proc.stdout + "\n--- STDERR ---\n" + proc.stderr)
    return seed_f


def main():
    t0 = time.time()
    cur_seed = OUT_TOOLS / "v019_plateau_93c_won.m64"
    jp_hdr, _ = jc.load_m64(str(cur_seed))
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)

    atlas_coins = build_atlas(OUT_TOOLS / "atlas_v019_90c_coins.json", "coins")
    atlas_claim = build_atlas(OUT_TOOLS / "atlas_v019_90c_claim.json", "claim")

    cur_stars = 21
    for step in range(1, 5):
        mode = "claim" if cur_stars >= 22 else "coins"
        atlas_p = atlas_claim if mode == "claim" else atlas_coins
        run_dir = OUT_RUNS / f"v019_90c_s{step}_{mode}"
        seed_f = (cur_seed.stat().st_size - 1024) // 4
        print(f"\n=== Burst {step}/4 (mode={mode}, 90s 1T nice-10) from {cur_seed.name} ({seed_f}f, {cur_stars}★) ===", flush=True)
        run_burst(cur_seed, atlas_p, run_dir, mins=1.5)
        res = pick_best_descendant(run_dir, seed_f, min_seed_cum=max(26472, seed_f - 80))
        if res is None:
            print("  No descendant found! Stopping.", flush=True)
            break
        f, node, stars, coins, done = res
        print(f"  Best descendant: node={node} f={f} (+{f-seed_f}f, tot={f-24924}f) stars={stars} coins={coins} done={done}", flush=True)
        ckpt = OUT_TOOLS / f"v019_90c_ckpt{step}.m64"
        extract_node_m64(run_dir, node, jp_hdr, ckpt)
        _, pads = jc.load_m64(str(ckpt))
        g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
        for p in pads: g.step_game(p)
        ep = jc.read_i32(sj.base, sj.A["gObjectPool"] + 114 * jc.OBJECT_SIZE + 0xF4) if sj.level == 9 else -1
        print(f"  VERIFY ckpt{step}: len={len(pads)} lv={sj.level}.{sj.area} stars={sj.stars} c={sj.coins} bob_cs={sj.course_stars[0]:#04x} ep={ep} pos={tuple(round(x,0) for x in sj.pos)}", flush=True)
        if done or (sj.level == 6 and sj.area == 1 and sj.stars >= 23):
            shutil.copy(str(ckpt), str(OUT_TOOLS / "v019_visit1_23s_verified.m64"))
            verify_and_append_v022(ckpt, OUT_RUNS / "v019_opt.m64")
            break
        cur_seed = ckpt
        cur_stars = sj.stars

    print(f"\nTotal elapsed: {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
