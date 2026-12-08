#!/usr/bin/env python3
"""Test hitting the Piranha Plant at (1277, 2600, 1350) around f=19968..19995
right with Red Coin #8 -> instant 100c+8rc at f~19980 (285f faster than chain/v014.m64!)
Then finish 100c star + S4 star -> L6A1 cleanly via Lockstep or fast 1T atlas_search!
"""
import copy, json, math, os, shutil, struct, subprocess, sys, time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

ATLAS_BIN = os.path.join(BASE, "target/release/atlas_search")
STAR120_JP = os.path.join(BASE, "oss2/atlases/star120_jp.json")
OUT_ROOT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}
PRE_LEN = 18496
US_VISIT_LEN = 1835
OLD_DELTA = 354


def world_to_stick(cam_yaw, dx, dz, mag=127.0):
    cam_rad = (cam_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    world_rad = math.atan2(dx, dz)
    rel = world_rad - (cam_rad + math.pi)
    sy = int(round(mag * math.cos(rel)))
    sx = int(round(-mag * math.sin(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, pre13 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    _, v14_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v014.m64"))
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))

    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for f in range(19960): g.step_game(v14_pads[f])
    snap_19960 = jc.dump_mutable(jp_gen, g)

    # Search over f_div in [19960..19975]: steer toward (1277, 2600, 1350) + dive/jumpkick (B=0x4000) or land+punch!
    best = None
    for f_start in range(19960, 19974, 2):
        jc.restore_mutable(jp_gen, g, snap_19960); sj.refresh_base()
        pre = list(v14_pads[:f_start])
        for f in range(19960, f_start): g.step_game(v14_pads[f])
        s0 = jc.dump_mutable(jp_gen, g)
        for b_at in range(0, 22, 2):
            for ang_off in (-45, -20, 0, 20, 45):
                for btn_mode in (0x4000, 0x8000, 0x2000):
                    jc.restore_mutable(jp_gen, g, s0); sj.refresh_base()
                    seq = []
                    for k in range(38):
                        dx = 1277.0 - sj.pos[0]
                        dz = 1350.0 - sj.pos[2]
                        rad = math.radians(ang_off)
                        rx = dx * math.cos(rad) - dz * math.sin(rad)
                        rz = dx * math.sin(rad) + dz * math.cos(rad)
                        sx, sy = world_to_stick(sj.lakitu_yaw, rx, rz, mag=127.0)
                        btn = btn_mode if (b_at <= k < b_at + 3) else 0
                        p = GamePad(btn, sx, sy)
                        g.step_game(p); seq.append(p)
                        if sj.coins >= 100 and sj.red_coins == 8:
                            cand_f = f_start + k + 1
                            if best is None or cand_f < best[0]:
                                best = (cand_f, f_start, b_at, ang_off, hex(btn_mode), sj.stars, [round(x, 1) for x in sj.pos], pre + seq)
                            break
    if best is None:
        print("No direct B/A/Z hit from 19960..19974; testing tiny 1T atlas_search from f=19940 (93c, 7rc)!", flush=True)
        seed_pads = list(v14_pads[:19940])
    else:
        print(f"HIT 100c+8rc AT f={best[0]} (vs old 20158 -> -{20158 - best[0]}f!!) info={best[1:7]}", flush=True)
        seed_pads = best[7]

    # Finish cleanly to 17*@6.1 via 1.5m 1T nice -n 10 atlas_search (explore from seed_pads)!
    work_dir = os.path.join(OUT_ROOT, "v014_tail_100c_s4")
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    best_m64 = os.path.join(work_dir, "best.m64")
    jc.save_m64(seed_m64, hdr_jp, seed_pads)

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
            c["params"]["coin_step"] = 2
            c["params"]["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": 99,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "RedCoin::Next": 40.0,
                        "Enemy::Defeat": 45.0,
                        "Coins::ClusterTour": 45.0,
                        "Coins::Reach100": 45.0,
                        "Coins::Spawn100NearStar": 45.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 100,
                    "weights": {
                        "Star::Collect": 80.0,
                        "Mission::ReachRedCoinStar": 40.0,
                    },
                },
                {
                    "has_100c": True,
                    "weights": {
                        "Star::Collect": 80.0,
                        "Mission::ReachRedCoinStar": 80.0,
                        "Mission::ReachStar": 60.0,
                        "RedCoin::Next": 50.0,
                    },
                },
            ]
            kept.append(c)
    d["atlas"]["children"] = kept
    atlas_path = os.path.join(work_dir, "v014_tail_atlas.json")
    with open(atlas_path, "w") as f:
        json.dump(d, f, indent=2)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_TRIAL_FROM"] = str(len(seed_pads))
    env["OSS_TRIAL_GOAL"] = "stars:17@6.1"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_path, "1.50", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"Launching 1.5m 1T nice -n 10 atlas_search from f={len(seed_pads)} -> stars:17@6.1...", flush=True)
    subprocess.run(cmd, cwd=BASE, env=env, text=True)

    if not os.path.exists(best_m64):
        print("NO best.m64 produced!", flush=True)
        return
    _, out_pads = jc.load_m64(best_m64)
    # Trim cleanly to the EXACT first non-save-menu L6A1 frame (matching chain/v014.m64 act=0x1926 exit convention!)
    g_t = jp_gen.create_game(); st = jc.FastState(g_t, jc.JP)
    cut_exit = None
    cut_idle = None
    for f, p in enumerate(out_pads):
        g_t.step_game(p)
        if f >= PRE_LEN + 500 and st.stars == 17 and st.course_stars[1] == 0x4F and st.level == 6 and st.area == 1:
            if cut_exit is None and not st.in_save_menu():
                cut_exit = f + 1
            if cut_idle is None and not st.busy() and not st.in_save_menu():
                cut_idle = f + 1
                break
    print(f"Found cut_exit(0x1926)={cut_exit} (vf={cut_exit-PRE_LEN if cut_exit else None}, vd={cut_exit-PRE_LEN-US_VISIT_LEN if cut_exit else None}) | cut_idle={cut_idle} (vd={cut_idle-PRE_LEN-US_VISIT_LEN if cut_idle else None})", flush=True)
    if cut_exit is not None:
        # Save BOTH idle-verified and exit-cut; check which matches chain/ contract (note: chain/v014.m64 ends at act=0x1926!)
        # Wait: let us check #148 contract: "exit cleanly back to the Castle hub" — cut_exit (act=0x1926) is IDENTICAL to chain/v014.m64 & scout-2's v070/v088/v069/v055/v003/v011!
        final_pads = out_pads[:cut_exit]
        opt_path = os.path.join(OUT_ROOT, "v014_opt.m64")
        jc.save_m64(opt_path, hdr_jp, final_pads)
        # Strict Frame-0 verify!
        h2, p2 = jc.load_m64(opt_path)
        crc, cty = struct.unpack_from("<IH", h2, 0xE4)
        g_v = jp_gen.create_game(); sv = jc.FastState(g_v, jc.JP)
        for p in p2: g_v.step_game(p)
        pref_ok = all((a.button,a.stick_x,a.stick_y)==(b.button,b.stick_x,b.stick_y) for a,b in zip(p2[:len(pre13)], pre13))
        vf = len(p2) - PRE_LEN; vd = vf - US_VISIT_LEN
        print(f"V014 FINAL VERIFY: pref_ok={pref_ok} crc={hex(crc)} cty={hex(cty)} total={len(p2)}f vf={vf}f vd={vd:+d}f saved={OLD_DELTA-vd:+d}f L{sv.level}A{sv.area} st={sv.stars} cs_wf={hex(sv.course_stars[1])} pos={[round(x,1) for x in sv.pos]} act={hex(sv.action)} rng=0x{sv.rng:04x}", flush=True)


if __name__ == "__main__":
    main()
