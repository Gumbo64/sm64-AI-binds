#!/usr/bin/env python3
"""Probe 0: Verify TtcClock::EnterAt on JP ROM + extract clean STOPPED(3), SLOW(0), RANDOM(2) JP entry seeds."""
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
SCOUT = os.path.join(ROOT, "tools/tas120_explore/scouts/scout-2")
ATLAS_BIN = os.path.join(ROOT, "target/release/atlas_search")
STAR120 = os.path.join(ROOT, "oss2/atlases/star120_jp.json")
HUB_SEED = os.path.join(SCOUT, "seed_jp_hub_ttc_clock.m64")

sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def make_clock_atlas():
    d = json.load(open(STAR120))
    keep = {"Busy", "Dialog", "SaveMenu", "ActSelect", "Upstairs_74to118", "Course_TTC"}
    d["atlas"]["children"] = [c for c in d["atlas"]["children"] if c["name"] in keep]
    for c in d["atlas"]["children"]:
        if c["name"] == "Upstairs_74to118":
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
        if c["name"] == "Course_TTC":
            c["params"]["min_stars"] = 0
            c["params"]["max_stars"] = 120
            c["params"]["stage_bonus"] = 100
    out = os.path.join(SCOUT, "atlas_probe0_clock.json")
    json.dump(d, open(out, "w"), indent=2)
    return out

def run_clock_probe():
    atlas = make_clock_atlas()
    out_dir = os.path.join(ROOT, "runs/scout_scout-2_probe0_clock")
    shutil.rmtree(out_dir, ignore_errors=True)
    os.makedirs(out_dir, exist_ok=True)
    n_seed = (os.path.getsize(HUB_SEED) - 1024) // 4
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "2"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_TRIAL_FROM"] = str(n_seed)
    # Don't stop early on first zone:14.1 so we see ALL 4 speeds entered in 30s!
    env["OSS_TRIAL_GOAL"] = "stars:100@6.2"
    cmd = [
        ATLAS_BIN, atlas, "0.50", "1",
        "--mode", "explore",
        "--seed", HUB_SEED,
        "--out", out_dir,
    ]
    print(f"[Probe 0] Running 30s JP TtcClock::EnterAt probe from f={n_seed}...", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=90)
    dt = time.time() - t0
    open(os.path.join(out_dir, "stdout.log"), "w").write(proc.stdout + "\n---STDERR---\n" + proc.stderr)
    print(f"[Probe 0] Done in {dt:.1f}s rc={proc.returncode}")

    stats = json.load(open(os.path.join(out_dir, "stats.json")))
    print("  groups:", stats.get("groups"))
    ga = stats.get("ga", {}).get("kinds", {})
    for k in sorted(ga.keys()):
        if any(w in k for w in ("Ttc", "Paint", "Star", "Door", "Clock", "Mission", "Red", "Blue", "Plat", "Pole")):
            print(f"  ga[{k}]: {ga[k]}")

    # Inspect cells.jsonl for TTC entries and which ttc_speed values were reached!
    speeds_seen = {}
    with open(os.path.join(out_dir, "cells.jsonl")) as f:
        for line in f:
            c = json.loads(line)
            if c.get("level") == 14:
                # Look at key for ttc_speed (field 7 of Course_TTC)
                spd = None
                for k_item in c.get("key", []):
                    pass
                # Also check fields/ttc_speed directly if present
                spd = c.get("ttc_speed")
                if spd is None:
                    # Parse from Stage key entries
                    for seg in c.get("key", []):
                        if isinstance(seg, dict) and "ttc_speed" in seg:
                            spd = seg["ttc_speed"]
                speeds_seen[spd] = speeds_seen.get(spd, 0) + 1
    print("  TTC cells by ttc_speed (direct field):", speeds_seen)
    # Print a sample TTC cell from cells.jsonl to see its exact schema
    with open(os.path.join(out_dir, "cells.jsonl")) as f:
        for line in f:
            c = json.loads(line)
            if c.get("level") == 14:
                print("  Sample TTC cell:", json.dumps(c)[:300])
                break

def make_speed_seeds():
    """Generate clean JP entry seeds for STOPPED(3), SLOW(0), FAST(1), RANDOM(2) by waiting N frames on the clock step."""
    hdr, pads = jc.load_m64(os.path.join(ROOT, "runs/coin100_ttc_jp_stopped_seed.m64"))
    # Wait: frames 142396..142633 walk onto the clock step and jump into the painting at f~142555.
    # Let's replay from f=142396..142510 (before jumping) and insert wait frames (neutral) at f=142450 (standing idle on floor at (-331.5, 2253, 6977)!)
    # Minute hand rotates -0x180/frame -> full cycle is 65536/384 = 170.67 frames!
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    game = gen.create_game()
    sj = jc.FastState(game, jc.JP)
    for i in range(142450):
        game.step_game(pads[i])
    sj.refresh_base()
    snap = jc.dump_mutable(gen, game)

    tail = pads[142450:]  # jump onto step & into painting -> lands in TTC at controllable frame!
    found = {}
    for wait in range(0, 175, 4):
        jc.restore_mutable(gen, game, snap)
        sj.refresh_base()
        for _ in range(wait):
            game.step_game(GamePad(0, 0, 0))
        ok = False
        for p in tail:
            game.step_game(p)
        # Step a few frames if still transitioning
        extra = 0
        while sj.level == 14 and (sj.action in (0x1300, 0x1302, 0x1303, 0x1924, 0x1925) or sj.pos[1] > -4700):
            game.step_game(GamePad(0, 0, 0))
            extra += 1
            if extra > 120:
                break
        if sj.level == 14 and sj.area == 1 and sj.ttc_speed not in found:
            spd = sj.ttc_speed
            out_pads = pads[:142450] + [GamePad(0, 0, 0)] * wait + tail + [GamePad(0, 0, 0)] * extra
            names = {0: "slow0", 1: "fast1", 2: "random2", 3: "stopped3"}
            out_path = os.path.join(SCOUT, f"seed_jp_ttc_{names[spd]}.m64")
            jc.save_m64(out_path, hdr, out_pads)
            found[spd] = (wait, len(out_pads), sj.pos, hex(sj.rng), sj.gt, hex(sj.action))
            print(f"  [SEED] ttc_speed={spd} ({names[spd]}): wait={wait}f total={len(out_pads)}f pos={tuple(round(v,1) for v in sj.pos)} act={hex(sj.action)} rng={hex(sj.rng)}")
        if len(found) == 4:
            break
    print("Generated speeds:", sorted(found.keys()))

if __name__ == "__main__":
    make_speed_seeds()
    run_clock_probe()
