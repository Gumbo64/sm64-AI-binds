#!/usr/bin/env python3
"""Close `V019 BoB:100c+S2` onto `v014_welded_fast -> V015_opt -> V016(+2f) -> V017 -> v018_fast (-33f!)` (23,616f).

Exact root cause found:
- `b91` (+16f L6A1 micro-burst) matches `#324` `s2` at 0.000u all the way to BoB summit (k=2417) except for
  9 RNG-bouncing yellow coins missed across cork boxes #2/#3/#4 (k=1744, 1803, 1860 on the y=973 square ledge)!
- On `s2`, Mario waits ~90f at the summit for Koopa the Quick to arrive (k=2350 -> k=2440)!
- So starting right at cork box #2 (k=1735, f=25,367, c=73) with 90f of free Koopa slack and a Koopa+100c-focused
  atlas (Red Coins zeroed!) + `--guide-m64 s2` lets 4T `atlas_search` sweep the 9 cork-box coins -> cannon -> summit
  -> `100c + S2` (`23* bob=0x63 L6A1`) at ~26,500f (-428f LIVE vs #324 s2 26,928f!!).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(ROOT, "runs/jp120_pass2")
os.makedirs(OUT_DIR, exist_ok=True)
ATLAS_BIN = os.path.join(ROOT, "target/release/atlas_search")
STAR120_JP = os.path.join(ROOT, "oss2/atlases/star120_jp.json")

sys.path.insert(0, os.path.join(ROOT, "tools"))
sys.path.insert(0, os.path.join(ROOT, "runs/old_star_opt/scout-3/v027_exact_rng"))
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from apply_v027_exact import rng_dist
from gpu_matrix.pass2_compiler import read_save_stars_bytes
from gpu_matrix.solve_hub_edges import fix_jp_m64_header


def sl(p, vi):
    n = (os.path.getsize(os.path.join(ROOT, f"tools/jp_port/chain/v{vi:03d}.m64")) - 1024) // 4
    return jp_core.load_m64(os.path.join(ROOT, p))[1][n:]


def make_v019_s2_atlas(out_path: str):
    """Focused BoB 100c + Koopa S2 atlas (high coin + Koopa + summit weight, no Red Coin distraction)."""
    d = json.load(open(STAR120_JP))
    w = d.setdefault("config", {}).setdefault("directive_weights", {})
    w["Coin::Collect"] = 80.0
    w["Star::Collect"] = 250.0
    w["Koopa::Talk"] = 180.0
    w["Koopa::Win"] = 220.0
    w["Cannon::Enter"] = 100.0
    w["Cannon::Fire"] = 120.0
    w["RedCoin::Collect"] = 0.0
    with open(out_path, "w") as f:
        json.dump(d, f)
    return out_path


def main():
    gen = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    hdr, v14 = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-2/v014_welded_fast.m64"))
    _, v18f = jp_core.load_m64(os.path.join(OUT_DIR, "neg_delta/v018_bob_s1_king_fast.m64"))
    s2_path = os.path.join(ROOT, "runs/old_star_opt/scout-2/v019_bob_100c_s2_welded_fast.m64")
    _, s2 = jp_core.load_m64(s2_path)

    sl15 = sl("runs/old_star_opt/scout-1/v015_opt.m64", 14)
    sl16 = sl("tools/jp_port/chain/v016.m64", 15)
    sl17 = sl("tools/jp_port/chain/v017.m64", 16)
    sl18 = v18f[22806:]
    sl19 = s2[24076:]

    base18 = list(v14) + list(sl15) + list(sl16[:335]) + [jp_core.NEUTRAL_PAD] * 2 + list(sl16[335:]) + list(sl17) + list(sl18)

    g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
    for p in base18: g.step_game(p)
    idle_i = None
    for k, p in enumerate(sl19[:220]):
        g.step_game(p)
        if s.action == jp_core.ACT_IDLE and k > 100:
            idle_i = k; break
    b91 = [jp_core.GamePad(0, -100, -100)] * 3 + [jp_core.GamePad(0, 100, 100)] * 3 + [jp_core.NEUTRAL_PAD] * 10
    cand91 = list(sl19[:idle_i]) + b91 + list(sl19[idle_i:])
    # Seed right before cork box #2 (k=1735 + 16 = 1751 -> f=25,367, c=73 on y=973 platform!)
    seed_pads = base18 + cand91[:1751]

    g = gen.create_game(); s = jp_core.FastState(g, jp_core.JP)
    for p in seed_pads: g.step_game(p)
    print(f"Seed ready: len={len(seed_pads)}f st={s.stars} c={s.coins} L{s.level}A{s.area} pos=({s.pos[0]:.0f},{s.pos[1]:.0f},{s.pos[2]:.0f}) rng=0x{s.rng:04x}", flush=True)

    atlas_path = make_v019_s2_atlas(os.path.join(OUT_DIR, "atlas_v019_s2.json"))
    wdir = os.path.join(OUT_DIR, "work_v019_cork")
    shutil.rmtree(wdir, ignore_errors=True)
    os.makedirs(wdir, exist_ok=True)
    seed_m64 = os.path.join(wdir, "seed.m64")
    exp_m64 = os.path.join(wdir, "explore.m64")
    jp_core.save_m64(seed_m64, hdr, seed_pads)
    fix_jp_m64_header(seed_m64)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "4"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jp_core.JP_ROM
    env["OSS_TRIAL_FROM"] = str(len(seed_pads))
    env["OSS_TRIAL_GOAL"] = "stars:23@6.1"
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"

    cmd = [
        ATLAS_BIN, atlas_path, "2.50", "55",
        "--mode", "explore",
        "--rom", jp_core.JP_ROM,
        "--load-m64", seed_m64,
        "--guide-m64", s2_path,
        "--guide-rom", jp_core.JP_ROM,
        "--guide-from", "25810",
        "--guide-to", str(len(s2)),
        "--out", wdir,
        "--export-m64", exp_m64,
    ]
    print(f"=== Phase 1: 4T guided --mode explore from f={len(seed_pads)} (c={s.coins}, cork box #2!) -> stars:23@6.1 ===", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True, timeout=280)
    print(f"Phase 1 done in {time.time()-t0:.1f}s (rc={proc.returncode})", flush=True)
    for ln in (proc.stdout or "").splitlines()[-8:]:
        print("  ", ln, flush=True)

    # Check exported m64
    hit_m64 = None; ex_f = None; end_rng = 0; end_bob = 0
    for cand_f in (exp_m64, os.path.join(wdir, "route.m64"), os.path.join(wdir, "best.m64")):
        if not os.path.exists(cand_f): continue
        _, bp = jp_core.load_m64(cand_f)
        if len(bp) <= len(seed_pads): continue
        g = gen.create_game(); sv = jp_core.FastState(g, jp_core.JP)
        mc = 0
        for i, p in enumerate(bp):
            g.step_game(p)
            if i >= len(base18) and sv.coins > mc: mc = sv.coins
            if i >= len(base18) and sv.stars == 23 and sv.level == 6 and sv.area == 1:
                hit_m64 = cand_f; ex_f = i + 1; end_rng = int(sv.rng); end_bob = read_save_stars_bytes(sv)[1]; break
        print(f"  Checked {os.path.basename(cand_f)}: len={len(bp)} max_c={mc} end_st={sv.stars} bob=0x{read_save_stars_bytes(sv)[1]:02x} ex_f={ex_f}", flush=True)
        if hit_m64: break

    assert hit_m64 is not None, "Phase 1 did not close 23*!"
    _, bp = jp_core.load_m64(hit_m64)
    out_m64 = os.path.join(OUT_DIR, "v019_on_v14wf_23star.m64")
    jp_core.save_m64(out_m64, hdr, bp[:ex_f])
    fix_jp_m64_header(out_m64)
    print(f"[PHASE 1 VERIFIED!!] {out_m64}: {ex_f:,}f (V019 dur={ex_f-len(base18)}f, bob=0x{end_bob:02x}, SAVED -{len(s2)-ex_f}f vs #324 s2!) exit_rng=0x{end_rng:04x} (d_ba8d={rng_dist(end_rng, 0xBA8D)}t)", flush=True)

    # Phase 2: 2.0m --mode speedup polish!
    wdir2 = os.path.join(OUT_DIR, "work_v019_polish")
    shutil.rmtree(wdir2, ignore_errors=True)
    os.makedirs(wdir2, exist_ok=True)
    best2 = os.path.join(wdir2, "best.m64")
    env["OSS_TRIAL_FROM"] = str(len(seed_pads) - 10)
    env["OSS_SPEED_FROM"] = str(len(seed_pads) - 10)
    env["OSS_SPEED_TO"] = str(ex_f + 5)
    env["OSS_CORRIDOR"] = "0"
    env["OSS_SELECT"] = "route"
    env["OSS_SPEED_EXPLORE"] = "0.45"
    cmd2 = [
        ATLAS_BIN, atlas_path, "2.00", "88",
        "--mode", "speedup",
        "--rom", jp_core.JP_ROM,
        "--load-m64", out_m64,
        "--out", wdir2,
        "--export-m64", best2,
    ]
    print(f"=== Phase 2: Polishing {out_m64} ({ex_f}f) for 2.00m (4T) ===", flush=True)
    proc2 = subprocess.run(cmd2, cwd=ROOT, env=env, capture_output=True, text=True, timeout=240)
    for ln in (proc2.stdout or "").splitlines()[-6:]:
        print("  ", ln, flush=True)
    if os.path.exists(best2):
        _, bp2 = jp_core.load_m64(best2)
        g2 = gen.create_game(); s2v = jp_core.FastState(g2, jp_core.JP)
        for i, p in enumerate(bp2):
            g2.step_game(p)
            if i >= len(base18) and s2v.stars == 23 and s2v.level == 6 and s2v.area == 1 and read_save_stars_bytes(s2v)[1] == end_bob:
                if i + 1 < ex_f:
                    ex_f = i + 1
                    jp_core.save_m64(out_m64, hdr, bp2[:ex_f])
                    fix_jp_m64_header(out_m64)
                    print(f"[PHASE 2 POLISHED!!] {out_m64}: {ex_f:,}f (V019 dur={ex_f-len(base18)}f! bob=0x{end_bob:02x} SAVED -{len(s2)-ex_f}f vs #324 s2!) exit_rng=0x{s2v.rng:04x} (d_ba8d={rng_dist(s2v.rng, 0xBA8D)}t)", flush=True)
                break
    shutil.rmtree(wdir, ignore_errors=True)
    shutil.rmtree(wdir2, ignore_errors=True)


if __name__ == "__main__":
    main()
