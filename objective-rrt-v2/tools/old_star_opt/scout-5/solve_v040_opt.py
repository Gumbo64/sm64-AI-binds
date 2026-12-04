#!/usr/bin/env python3
"""Optimize #12 V040 CotMC:S1 (old chain/v040.m64 = 75203f = 909f, +207f vs US 702f / progress visit_delta +373f).

1. Build exact continuous post-DIALOG_011 seed from chain/v039.m64 (74294 + 408 = 74702f, pos=(73.3,469.0,-6270.2), rc=3, sf=0x900012f, MetalCap=True).
2. Stage 1: 1T nice -n 10 --mode explore (60s) for RC #4..#8 + CotMC:S1 -> L6A3.
3. Stage 2: 1T nice -n 10 --mode speedup --load-m64 (120s, OSS_CORRIDOR=0, OSS_SPEED_EXPLORE=0.45) to hit ~7310M pace (~780-795f)!
4. Trim cleanly to exact first L6A3 arrival frame (matching US/chain act=0x192b, pos=(2483,-1688,-2662)) and run full Frame-0 JP WASM verification!
"""
import json, os, shutil, struct, subprocess, sys, time

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
ATLAS_BIN = os.path.join(OBRRT_ROOT, "target/release/atlas_search")
STAR120_JP = os.path.join(OBRRT_ROOT, "oss2/atlases/star120_jp.json")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}

sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def build_seed():
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    hdr39, pads39 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v039.m64"))

    gu = us_gen.create_game(); su = C.FastState(gu, C.US)
    for p in us_pads[:54071]: gu.step_game(p)
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for p in pads39: gj.step_game(p)
    assert su.pos_dist(sj) < 0.01, f"align dist={su.pos_dist(sj)}"

    sess = C.LockstepSession(gu, 54071, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=jp_gen)
    while sess.u_idx - 54071 < 319:
        sess.step_once()
    assert (sj.save_flags & 0x04) != 0, f"Switch not pressed! sf=0x{sj.save_flags:x}"

    # Optimal neutral + frame-perfect A/B mash through JP DIALOG_011 (hardware min = jlen 408)
    prev_btn = sess.prev_jp_btn
    jp_tail = list(sess.jp_pads)
    for f in range(1, 130):
        if sj.dialog >= 0 and sj.dialog_state == 1:
            btn = C.B_BTN if (prev_btn & C.A_BTN) else C.A_BTN
            pad = GamePad(btn, 0, 0)
        else:
            pad = C.NEUTRAL_PAD
        gj.step_game(pad)
        jp_tail.append(pad)
        prev_btn = pad.button
        if f > 15 and sj.time_stop == 0 and sj.dialog < 0 and (sj.action & C.ACT_GROUP_MASK) != C.ACT_GROUP_CUTSCENE:
            break

    full_seed = list(pads39) + jp_tail
    seed_path = os.path.join(OUT_TOOLS, "v040_post_dlg_seed.m64")
    C.save_m64(seed_path, hdr39, full_seed)
    print(f"SEED BUILT: {seed_path} ({len(full_seed)}f = 74294 + {len(jp_tail)}f) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} rc={sj.red_coins} sf=0x{sj.save_flags:x} mc={bool(sj.flags&4)}", flush=True)
    return seed_path, hdr39, pads39, len(full_seed)


def make_atlas(path):
    d = json.load(open(STAR120_JP))
    d["atlas"]["children"] = [ch for ch in d["atlas"]["children"] if ch["name"] in (ALWAYS_KEEP | {"Course_CotMC"})]
    d["atlas"]["children"].append({
        "kind": "Stage",
        "name": "Basement_Done",
        "params": {
            "level": 6,
            "area": 3,
            "min_stars": 44,
            "max_stars": 44,
            "grid_log2": 9,
            "stage_bonus": 250,
        },
        "children": [],
    })
    for ch in d["atlas"]["children"]:
        if ch["name"] == "Course_CotMC":
            p = ch["params"]
            p["min_stars"] = 43
            p["max_stars"] = 44
            p["grid_log2"] = 7
            p["y_grid_log2"] = 7
            p["key_red_coins"] = True
            p["key_red_coin_mask"] = True
            p["red_coin_star"] = 0
            p["stage_bonus"] = 80
            p["directive_weights"] = {
                "CapSwitch::CutsceneSkip": 0.0,
                "CapSwitch::Press": 0.0,
                "RedCoin::Next": 45.0,
                "Star::Collect": 55.0,
                "Mission::ReachRedCoinStar": 45.0,
            }
    json.dump(d, open(path, "w"), indent=2)


def run_atlas(atlas_json, mode, load_flag, m64_in, work_dir, mins, from_f, extra_env=None):
    shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    best_m64 = os.path.join(work_dir, "best.m64")
    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_SAVE_BUDGET_MB"] = "256"
    env["OSS_MAX_SAVE_MB"] = "256"
    env["OSS_ROM"] = C.JP_ROM
    env["OSS_TRIAL_FROM"] = str(from_f)
    env["OSS_TRIAL_GOAL"] = "stars:44@6.3"
    env["OBRRT_GEO"] = "1"
    if extra_env:
        env.update(extra_env)

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_json, f"{mins:.2f}", "1",
        "--mode", mode,
        load_flag, m64_in,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"\n=== {os.path.basename(work_dir)} ({mode}, {mins*60:.0f}s, from={from_f}, 1T nice -n 10) ===", flush=True)
    t0 = time.time()
    proc = subprocess.run(cmd, cwd=OBRRT_ROOT, env=env, capture_output=True, text=True, timeout=int(mins * 60 + 120))
    dt = time.time() - t0
    print(f"Done in {dt:.1f}s rc={proc.returncode}", flush=True)
    if proc.returncode != 0:
        print("STDERR:", proc.stderr[-800:], flush=True)
    for ln in (proc.stdout or "").splitlines()[-10:]:
        print("  ", ln, flush=True)
    return best_m64 if os.path.exists(best_m64) else None


def verify_and_trim(m64_path, pads39, hdr39):
    _, pads = C.load_m64(m64_path)
    if pads[:len(pads39)] != pads39:
        print(f"  PREFIX MISMATCH vs v039 ({len(pads39)}f)!", flush=True)
        return None
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    first_l6a3 = None
    rc_frames = []
    star_frame = None
    prev_rc = 0
    prev_st = 0
    for i, p in enumerate(pads):
        g.step_game(p)
        if i >= len(pads39):
            if s.red_coins > prev_rc:
                prev_rc = s.red_coins
                rc_frames.append((i + 1 - len(pads39), prev_rc, tuple(round(v) for v in s.pos)))
            if s.stars > prev_st and prev_st == 43:
                star_frame = i + 1 - len(pads39)
            if s.stars >= 44 and s.level == 6 and s.area == 3 and first_l6a3 is None:
                first_l6a3 = i + 1
                break
        prev_st = s.stars
    if first_l6a3 is None:
        print(f"  FAILED to reach 44* @ L6A3: end lvl={s.level}.{s.area} st={s.stars} rc={s.red_coins}", flush=True)
        return None
    cotmc_bit = bool(s.course_stars[19] & 1)
    metal_ok = bool(s.save_flags & 0x04)
    print(f"  VERIFIED Frame-0: total={first_l6a3}f (visit={first_l6a3-len(pads39)}f, star@{star_frame}f) lvl={s.level}.{s.area} st={s.stars} CotMC:S1={cotmc_bit} metal={metal_ok} act=0x{s.action:x} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) rng=0x{s.rng:04x}", flush=True)
    print(f"  RCs: {rc_frames}", flush=True)
    if s.stars == 44 and cotmc_bit and metal_ok and (s.level, s.area) == (6, 3):
        return pads[:first_l6a3]
    return None


def main():
    os.makedirs(OUT_TOOLS, exist_ok=True)
    os.makedirs(OUT_RUNS, exist_ok=True)
    seed_path, hdr39, pads39, n_seed = build_seed()
    atlas_json = os.path.join(OUT_TOOLS, "atlas_v040.json")
    make_atlas(atlas_json)

    # Stage 1: Explore from jlen=408 (74702f) for 60s
    w1 = os.path.join(OUT_RUNS, "v040_explore")
    b1 = run_atlas(atlas_json, "explore", "--seed", seed_path, w1, 1.00, n_seed)
    best_pads = None
    best_src = None
    if b1:
        p1 = verify_and_trim(b1, pads39, hdr39)
        if p1:
            best_pads = p1
            best_src = os.path.join(OUT_TOOLS, "v040_stage1_trimmed.m64")
            C.save_m64(best_src, hdr39, p1)

    # Stage 2: Speedup (120s, OSS_CORRIDOR=0, OSS_SPEED_EXPLORE=0.45) from best_src (or chain/v040.m64)
    sp_in = best_src if best_src else os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v040.m64")
    w2 = os.path.join(OUT_RUNS, "v040_speedup")
    b2 = run_atlas(
        atlas_json, "speedup", "--load-m64", sp_in, w2, 2.00, n_seed - 2,
        extra_env={
            "OSS_SPEED_FROM": str(n_seed - 2),
            "OSS_CORRIDOR": "0",
            "OSS_SPEED_EXPLORE": "0.45",
        },
    )
    if b2:
        p2 = verify_and_trim(b2, pads39, hdr39)
        if p2 and (best_pads is None or len(p2) < len(best_pads)):
            best_pads = p2

    if best_pads:
        out_path = os.path.join(OUT_RUNS, "v040_cotmc_s1_verified.m64")
        C.save_m64(out_path, hdr39, best_pads)
        old_total = 75203
        us_dur = 702
        new_dur = len(best_pads) - len(pads39)
        print(f"\n*** V040 OPT SAVED: {out_path} | total={len(best_pads)}f (old={old_total}f, SAVED {old_total - len(best_pads)}f!) | visit={new_dur}f vs US {us_dur}f (delta={new_dur - us_dur:+d}f) ***", flush=True)
    else:
        print("\n*** V040 OPT FAILED TO FIND VALID SOLUTION ***", flush=True)


if __name__ == "__main__":
    main()
