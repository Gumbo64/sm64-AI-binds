#!/usr/bin/env python3
"""Finish #13 V014 WF:100c+S4 fast S4 drop:
From v014_opt.m64[:20302] ([775.3, 2560.0, 1891.4], 16* done!), one clean 40f long-jump NE
lands at [1740.4, 2560.0, 1030.0] (1.9u from US 7310M's u=19820 launchpad, 1,800u away from S6!).
From f=20342, run 1.25m 1T nice -n 10 Drop-2 atlas_search directly to S4 [4553, 256, 2457] -> L6A1!
Expected: ~60-70f to S4 -> ~20,520f (vd ~ +189f, ~165f saved out of +354f!).
"""
import copy, json, math, os, shutil, struct, subprocess, sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

ATLAS_BIN = os.path.join(BASE, "target/release/atlas_search")
STAR120_JP = os.path.join(BASE, "oss2/atlases/star120_jp.json")
OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}
PRE_LEN = 18496
US_START = 18161
US_END = 19996
US_VISIT_LEN = 1835
OLD_DELTA = 354


def w2s(cam_yaw, dx, dz, mag=127.0):
    cam_rad = (cam_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    n = math.hypot(dx, dz)
    if n < 1e-6:
        return 0, 0
    ux, uz = dx / n, dz / n
    c, s = math.cos(cam_rad), math.sin(cam_rad)
    sx = int(round(mag * (ux * c - uz * s)))
    sy = int(round(mag * (-ux * s - uz * c)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def make_s4_atlas(out_path):
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == "Course_WF":
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = 16
            c["params"]["max_stars"] = 17
            c["params"]["stage_bonus"] = 100
            c["children"] = [sub for sub in c.get("children", []) if sub["name"] in ("WFStar",)]
            c["params"]["directive_rules"] = [
                {
                    "has_100c": True,
                    "weights": {
                        "Star::Collect": 95.0,
                        "Mission::ReachRedCoinStar": 95.0,
                        "Mission::ReachStar": 0.0,
                    },
                }
            ]
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Mission::ReachStar"] = 0.0
    dw["Mission::ReachRedCoinStar"] = 95.0
    dw["Star::Collect"] = 95.0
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
            f"[{label}] MISS: end L{st.level}A{st.area} st={st.stars} cs_wf={hex(st.course_stars[1])} f={len(bp)}",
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
    opt_path = os.path.join(OUT_ROOT, "v014_opt.m64")
    _, cur_pads = jc.load_m64(opt_path)

    # Build seed up to f=20342 at [1740.4, 2560.0, 1030.0]!
    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    seed_pads = list(cur_pads[:20302])
    for p in seed_pads:
        g.step_game(p)
    for k in range(40):
        sx, sy = w2s(sj.lakitu_yaw, 1750.0 - sj.pos[0], 1050.0 - sj.pos[2])
        btn = 0x2000 if k == 5 else (0xA000 if k == 6 else 0)
        p = GamePad(btn, sx, sy)
        g.step_game(p)
        seed_pads.append(p)
    seed_f = len(seed_pads)
    print(f"Seed at f={seed_f}: pos={[round(x,1) for x in sj.pos]} st={sj.stars} act={hex(sj.action)}", flush=True)

    work1 = os.path.join(OUT_ROOT, "v014_1740_p1")
    if os.path.exists(work1):
        shutil.rmtree(work1, ignore_errors=True)
    os.makedirs(work1, exist_ok=True)
    seed_m64 = os.path.join(work1, "seed_20342.m64")
    best1 = os.path.join(work1, "best.m64")
    atlas_path = os.path.join(work1, "v014_1740_atlas.json")
    jc.save_m64(seed_m64, hdr_jp, seed_pads)
    make_s4_atlas(atlas_path)

    env1 = dict(os.environ)
    env1["RAYON_NUM_THREADS"] = "1"
    env1["OSS_MAX_SAVE_MB"] = "512"
    env1["OSS_SAVE_BUDGET_MB"] = "512"
    env1["OSS_ROM"] = jc.JP_ROM
    env1["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env1["OSS_TRIAL_FROM"] = str(seed_f)
    env1["OSS_TRIAL_GOAL"] = "stars:17@6.1"

    print(f"=== Phase 1: 1.25m 1T Drop-2 explore S4 from [1740, 2560, 1030] f={seed_f} ===", flush=True)
    subprocess.run(
        [
            "nice", "-n", "10",
            ATLAS_BIN, atlas_path, "1.25", "1",
            "--mode", "explore",
            "--seed", seed_m64,
            "--out", work1,
            "--export-m64", best1,
        ],
        cwd=BASE, env=env1, text=True,
    )

    res1 = trim_and_verify(
        jp_gen, pre13, hdr_jp, best1,
        os.path.join(OUT_ROOT, "_tmp_v014_1740_p1.m64"),
        "1740-P1",
    )
    if res1 is None:
        return
    maybe_promote(res1, opt_path)

    # Phase 2: 1.00m 1T Drop-2 speedup over [20302..end]!
    n1, vd1, tmp1 = res1
    work2 = os.path.join(OUT_ROOT, "v014_1740_p2")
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
    env2["OSS_SPEED_FROM"] = "20302"
    env2["OSS_SPEED_TO"] = str(n1)
    env2["OSS_TRIAL_GOAL"] = "stars:17@6.1"

    print(f"=== Phase 2: 1.00m 1T Drop-2 speedup [20302..{n1}] (cur vd={vd1:+d}f) ===", flush=True)
    subprocess.run(
        [
            "nice", "-n", "10",
            ATLAS_BIN, atlas_path, "1.00", "1",
            "--mode", "speedup",
            "--seed", tmp1,
            "--guide-m64", jc.US_M64,
            "--guide-rom", jc.US_ROM,
            "--guide-from", str(US_START + 1655),
            "--guide-to", str(US_END),
            "--out", work2,
            "--export-m64", best2,
        ],
        cwd=BASE, env=env2, text=True,
    )

    res2 = trim_and_verify(
        jp_gen, pre13, hdr_jp, best2,
        os.path.join(OUT_ROOT, "_tmp_v014_1740_p2.m64"),
        "1740-P2",
    )
    maybe_promote(res2, opt_path)


if __name__ == "__main__":
    main()
