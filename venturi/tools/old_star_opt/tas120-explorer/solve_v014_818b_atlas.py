#!/usr/bin/env python3
"""CRUSH #13 V014 WF:100c+S4 (+354f -> ~+30..+90f, saving ~265..325f!!):
Starts from our +4f-cost 0x818b seed (_tmp_v014_818b_opt.m64) at f=19,912:
  - Mario is grounded (ACT_WALKING, y=2560.0) at [1635.8, 2560.0, 1046.9], c=93, rc=7, st=15!
  - RC#8 is right ahead at (1277, 2600, 1350) (+2c -> 95c, 8/8 reds).
  - Blue Coin #2 (0x7f5380, +5c -> 100c) is sitting STILL on y=2560 at (926, 2560, 1934)!
  - S4 Red Coin Star spawns at [4553, 256, 2457] (70f drop from y=2560!).
Phase 1: 1.50m 1T nice -n 10 Drop-2 atlas_search from f=19912 -> 17* cs_wf=0x4f @ L6A1.
Phase 2: 1.50m 1T nice -n 10 Drop-2 --mode speedup --guide-m64 7310M over [19905..end].
"""
import copy, json, os, shutil, struct, subprocess, sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator

ATLAS_BIN = os.path.join(BASE, "target/release/atlas_search")
STAR120_JP = os.path.join(BASE, "oss2/atlases/star120_jp.json")
OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}
PRE_LEN = 18496
US_START = 18161
US_END = 19996
US_VISIT_LEN = 1835
OLD_DELTA = 354
SEED_FRAME = 19912


def make_wf_atlas(out_path):
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_WF":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 15
            c["params"]["max_stars"] = 17
            c["params"]["stage_bonus"] = 100
            c["params"]["directive_rules"] = [
                {
                    "has_100c": False,
                    "weights": {
                        "Star::Collect": 95.0,
                        "Coins::Spawn100NearStar": 90.0,
                        "Coins::ClusterTour": 85.0,
                        "RedCoin::Next": 75.0,
                        "Mission::ReachRedCoinStar": 40.0,
                        "Mission::ReachStar": 0.0,
                    },
                },
                {
                    "has_100c": True,
                    "weights": {
                        "Star::Collect": 95.0,
                        "Mission::ReachRedCoinStar": 95.0,
                        "RedCoin::Next": 90.0,
                        "Mission::ReachStar": 0.0,
                    },
                },
            ]
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Mission::ReachStar"] = 0.0
    dw["Mission::ReachRedCoinStar"] = 95.0
    dw["Star::Collect"] = 95.0
    dw["Coins::Spawn100NearStar"] = 90.0
    dw["Coins::ClusterTour"] = 85.0
    dw["RedCoin::Next"] = 85.0
    with open(out_path, "w") as f:
        json.dump(d, f, indent=2)


def trim_and_verify(jp_gen, pre13, hdr_jp, raw_m64, out_tmp, label):
    if not os.path.exists(raw_m64):
        print(f"[{label}] NO {raw_m64}", flush=True)
        return None
    _, bp = jc.load_m64(raw_m64)
    g_t = jp_gen.create_game()
    st = jc.FastState(g_t, jc.JP)
    out = []
    cut = None
    for f, p in enumerate(bp):
        g_t.step_game(p)
        out.append(p)
        if (
            f >= PRE_LEN + 500
            and st.stars == 17
            and st.course_stars[1] == 0x4F
            and st.level == 6
            and st.area == 1
            and not st.in_save_menu()
        ):
            cut = f + 1
            break
    if cut is None and st.stars == 17 and st.course_stars[1] == 0x4F:
        for _ in range(180):
            if st.level == 6 and st.area == 1 and not st.in_save_menu():
                cut = len(out)
                break
            p = jc.save_menu_mash_pad(st, out[-1].button)
            g_t.step_game(p)
            out.append(p)
    if cut is None:
        print(
            f"[{label}] MISS: end L{st.level}A{st.area} st={st.stars} cs_wf={hex(st.course_stars[1])} c={st.coins} rc={st.red_coins} f={len(bp)}",
            flush=True,
        )
        return None
    trimmed = out[:cut]
    jc.save_m64(out_tmp, hdr_jp, trimmed)
    h2, p2 = jc.load_m64(out_tmp)
    crc, cty = struct.unpack_from("<IH", h2, 0xE4)
    gv = jp_gen.create_game()
    sv = jc.FastState(gv, jc.JP)
    max_c = 0
    for f, p in enumerate(p2):
        gv.step_game(p)
        if f >= PRE_LEN and sv.level == 24 and sv.coins > max_c:
            max_c = sv.coins
    pref_ok = len(p2) >= len(pre13) and all(
        (a.button, a.stick_x, a.stick_y) == (b.button, b.stick_x, b.stick_y)
        for a, b in zip(p2[: len(pre13)], pre13)
    )
    vf = len(p2) - PRE_LEN
    vd = vf - US_VISIT_LEN
    ok = (
        pref_ok
        and crc == 0x4EAA3D0E
        and cty == 0x004A
        and sv.stars == 17
        and sv.course_stars[1] == 0x4F
        and sv.level == 6
        and sv.area == 1
        and not sv.in_save_menu()
    )
    print(
        f"[{label}] VERIFY: ok={ok} pref_ok={pref_ok} crc={hex(crc)} cty={hex(cty)} "
        f"total={len(p2)}f vf={vf}f vd={vd:+d}f SAVED={OLD_DELTA-vd:+d}f "
        f"L{sv.level}A{sv.area} st={sv.stars} cs_wf={hex(sv.course_stars[1])} max_c={max_c} "
        f"pos={[round(x,1) for x in sv.pos]} act={hex(sv.action)} rng=0x{sv.rng:04x}",
        flush=True,
    )
    return (len(p2), vd, out_tmp) if ok else None


def maybe_promote(res, opt_path):
    if res is None:
        return False
    n_f, vd, tmp = res
    if os.path.exists(opt_path):
        _, oldp = jc.load_m64(opt_path)
        if len(oldp) <= n_f:
            print(f"  (existing {opt_path} is {len(oldp)}f <= {n_f}f, keeping existing)", flush=True)
            return False
    shutil.copy2(tmp, opt_path)
    print(f">>> NEW BEST {opt_path}: {n_f}f (vd={vd:+d}f, SAVED={OLD_DELTA-vd:+d}f) <<<", flush=True)
    return True


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, pre13 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, pads_818b = jc.load_m64(os.path.join(OUT_ROOT, "_tmp_v014_818b_opt.m64"))
    opt_path = os.path.join(OUT_ROOT, "v014_opt.m64")

    work_dir = os.path.join(OUT_ROOT, "v014_818b_p1")
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed_19912.m64")
    best_m64 = os.path.join(work_dir, "best.m64")
    atlas_path = os.path.join(work_dir, "v014_atlas.json")
    jc.save_m64(seed_m64, hdr_jp, pads_818b[:SEED_FRAME])
    make_wf_atlas(atlas_path)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_TRIAL_FROM"] = str(SEED_FRAME)
    env["OSS_TRIAL_GOAL"] = "stars:17@6.1"

    print(f"=== Phase 1: 1.50m 1T Drop-2 explore from 0x818b f={SEED_FRAME} ===", flush=True)
    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_path, "1.50", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    subprocess.run(cmd, cwd=BASE, env=env, text=True)

    res1 = trim_and_verify(
        jp_gen, pre13, hdr_jp, best_m64,
        os.path.join(OUT_ROOT, "_tmp_v014_818b_p1.m64"),
        "P1-explore",
    )
    if res1 is None:
        return
    maybe_promote(res1, opt_path)

    # Phase 2: Drop-2 --mode speedup --guide-m64 7310M strictly over [19905..end]!
    n1, vd1, tmp1 = res1
    work2 = os.path.join(OUT_ROOT, "v014_818b_p2")
    if os.path.exists(work2):
        shutil.rmtree(work2, ignore_errors=True)
    os.makedirs(work2, exist_ok=True)
    best2 = os.path.join(work2, "best.m64")

    env2 = dict(os.environ)
    env2["RAYON_NUM_THREADS"] = "1"
    env2["OSS_MAX_SAVE_MB"] = "512"
    env2["OSS_SAVE_BUDGET_MB"] = "512"
    env2["OSS_ROM"] = jc.JP_ROM
    env2["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env2["OSS_SPEED_FROM"] = "19905"
    env2["OSS_SPEED_TO"] = str(n1)
    env2["OSS_TRIAL_GOAL"] = "stars:17@6.1"

    print(f"=== Phase 2: 1.50m 1T Drop-2 speedup+guide [19905..{n1}] (cur vd={vd1:+d}f) ===", flush=True)
    cmd2 = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_path, "1.50", "1",
        "--mode", "speedup",
        "--seed", tmp1,
        "--guide-m64", jc.US_M64,
        "--guide-rom", jc.US_ROM,
        "--guide-from", str(US_START + 1390),
        "--guide-to", str(US_END),
        "--out", work2,
        "--export-m64", best2,
    ]
    subprocess.run(cmd2, cwd=BASE, env=env2, text=True)

    res2 = trim_and_verify(
        jp_gen, pre13, hdr_jp, best2,
        os.path.join(OUT_ROOT, "_tmp_v014_818b_p2.m64"),
        "P2-speedup",
    )
    maybe_promote(res2, opt_path)


if __name__ == "__main__":
    main()
