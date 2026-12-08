#!/usr/bin/env python3
"""CRUSH #13 V014 WF:100c+S4 (+354f -> target +40..+150f, saving 205..315f!)
from our +4f-cost 0x818b seed that reaches rel=1430 (j=19,930) at d=0.00u with 95c + 8/8 reds!

1. Reconstruct exact +4f L6A1 0x818b prefix -> LockstepSession to rel=1430 (95c, 8/8 reds, d=0.00u).
2. Inspect all nearby +5 blue coins / yellow coins at rel=1375 & rel=1430!
3. Run 1T nice -n 10 Drop-2 (#180) atlas_search from f~19,930 (95c, 8/8 reds -> 100c + S4 -> L6A1)
   with Mission::ReachStar=0.0 so ONLY 100c + S4 (cs_wf=0x4f) can be collected!
4. Strict Frame-0 JP WASM verify + proper JP 0x400 header (0x4EAA3D0E/0x004A) + update v014_opt.m64!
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
US_START = 18161
US_END = 19996
US_VISIT_LEN = 1835
OLD_DELTA = 354


def world_to_stick(cam_yaw, dx, dz, mag=127.0):
    cam_rad = (cam_yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
    world_rad = math.atan2(dx, dz)
    rel = world_rad - (cam_rad + math.pi)
    sy = int(round(mag * math.cos(rel)))
    sx = int(round(-mag * math.sin(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def enter_wf_painting(g_jp, sj, pads_out, max_f=130):
    for k in range(max_f):
        if sj.level == 24 and sj.act_select:
            return True
        if sj.level == 24 or (sj.level == 6 and sj.action == 0x1300):
            p = GamePad(0, 0, 0)
        else:
            dx = 256.0 - sj.pos[0]
            dz = -4650.0 - sj.pos[2]
            sx, sy = world_to_stick(sj.lakitu_yaw, dx, dz, mag=127.0)
            btn = 0x8000 if (sj.pos[2] < -4320.0 and sj.vel[1] == 0.0 and k % 12 < 2) else 0
            p = GamePad(btn, sx, sy)
        g_jp.step_game(p); pads_out.append(p)
    return False


def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, pre13 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    _, v14_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v014.m64"))
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    opt_path = os.path.join(OUT_ROOT, "v014_opt.m64")

    # Replay US to WF ActSelect u_as=18428
    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(US_START): g_us.step_game(us_pads[f])
    u_as = US_START
    while not (su.level == 24 and su.act_select):
        g_us.step_game(us_pads[u_as]); u_as += 1
    u_snap_as = jc.dump_mutable(us_gen, g_us)

    # Find exact +4f L6A1 maneuver hitting rng=0x818b!
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in pre13: g_jp.step_game(p)
    for p in v14_pads[PRE_LEN:18652]: g_jp.step_game(p)
    j_snap_ctrl = jc.dump_mutable(jp_gen, g_jp)
    j_pads_ctrl = list(v14_pads[:18652])

    best_818b = None
    for dir_sx, dir_sy in [(127, 0), (-127, 0), (127, -127), (-127, -127), (0, -127)]:
        for n_run in range(0, 20, 2):
            for n_skid in (0, 2, 4, 6, 9):
                for n_crouch in (0, 2, 5):
                    jc.restore_mutable(jp_gen, g_jp, j_snap_ctrl); sj.refresh_base()
                    pads = list(j_pads_ctrl)
                    for _ in range(n_run): p = GamePad(0, dir_sx, dir_sy); g_jp.step_game(p); pads.append(p)
                    for _ in range(n_skid): p = GamePad(0, -dir_sx, -dir_sy); g_jp.step_game(p); pads.append(p)
                    for _ in range(n_crouch): p = GamePad(0x2000, -dir_sx // 2, 110); g_jp.step_game(p); pads.append(p)
                    if not enter_wf_painting(g_jp, sj, pads, max_f=130): continue
                    if sj.rng == 0x818b:
                        if best_818b is None or len(pads) < best_818b[0]:
                            best_818b = (len(pads), pads, jc.dump_mutable(jp_gen, g_jp))
    assert best_818b is not None, "Could not reconstruct 0x818b"
    as_f, pads_as, snap_as = best_818b
    print(f"Reconstructed 0x818b at f={as_f} (cost={as_f-18763:+d}f)!", flush=True)

    # Replay LockstepSession to rel=1530 (post Red Coin cutscene, 95c, 8/8 reds, Mario free on y=2560!)
    jc.restore_mutable(us_gen, g_us, u_snap_as); su.refresh_base()
    jc.restore_mutable(jp_gen, g_jp, snap_as); sj.refresh_base()
    s2 = jc.LockstepSession(g_us, u_as, g_jp, us_pads, jp_pads_out=list(pads_as), prev_jp_btn=0, jp_gen=jp_gen)
    snap_1430_pads = None
    snap_post_cs_pads = None
    while s2.u_idx < US_START + 1530:
        s2.step_once()
        rel = s2.u_idx - US_START
        if rel in (1376, 1426, 1430, 1525):
            print(f"  0x818b rel={rel} (j={len(s2.jp_pads)}) c={sj.coins} rc={sj.red_coins} d={su.pos_dist(sj):.1f} pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)} ts={sj.time_stop}", flush=True)
        if rel == 1430:
            snap_1430_pads = list(s2.jp_pads)
        if snap_post_cs_pads is None and rel >= 1430 and sj.time_stop == 0:
            snap_post_cs_pads = list(s2.jp_pads)
            print(f"  Post-RC-cutscene FREE at rel={rel} j={len(snap_post_cs_pads)} c={sj.coins} rc={sj.red_coins} pos={[round(x,1) for x in sj.pos]} act={hex(sj.action)}", flush=True)

    seed_pads = snap_post_cs_pads if snap_post_cs_pads else snap_1430_pads

    # Run 2.0m 1T nice -n 10 Drop-2 (#180) atlas_search from seed_pads (95c, 8/8 reds -> 100c + S4 -> L6A1)!
    work_dir = os.path.join(OUT_ROOT, "v014_0x818b_tail")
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
            c["params"]["coin_step"] = 1
            c["params"]["directive_rules"] = [
                {
                    "has_100c": False,
                    "max_coins": 99,
                    "weights": {
                        "Star::Collect": 0.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 0.0,
                        "Coins::ClusterTour": 55.0,
                        "Coins::Reach100": 55.0,
                        "Coins::Spawn100NearStar": 70.0,
                        "Enemy::Defeat": 45.0,
                    },
                },
                {
                    "has_100c": False,
                    "min_coins": 100,
                    "weights": {
                        "Star::Collect": 95.0,
                        "Mission::ReachStar": 0.0,
                        "Mission::ReachRedCoinStar": 40.0,
                    },
                },
                {
                    "has_100c": True,
                    "weights": {
                        "Star::Collect": 95.0,
                        "Mission::ReachRedCoinStar": 95.0,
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
    atlas_path = os.path.join(work_dir, "v014_818b_atlas.json")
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
        ATLAS_BIN, atlas_path, "2.00", "1",
        "--mode", "explore",
        "--seed", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"Launching 2.0m 1T nice -n 10 Drop-2 atlas_search from f={len(seed_pads)} (0x818b, 95c, 8/8 reds)...", flush=True)
    subprocess.run(cmd, cwd=BASE, env=env, text=True)

    if not os.path.exists(best_m64):
        print("NO best.m64 produced!", flush=True)
        return
    _, bp = jc.load_m64(best_m64)
    # Trim cleanly to exact first L6A1 17* cs_wf==0x4f non-save-menu frame (or mash save menu if ended in L24A1!)
    g_t = jp_gen.create_game(); st = jc.FastState(g_t, jc.JP)
    out = []
    cut = None
    for f, p in enumerate(bp):
        g_t.step_game(p); out.append(p)
        if f >= PRE_LEN + 500 and st.stars == 17 and st.course_stars[1] == 0x4F and st.level == 6 and st.area == 1 and not st.in_save_menu():
            cut = f + 1
            break
    if cut is None and st.stars == 17 and st.course_stars[1] == 0x4F:
        for _ in range(180):
            if st.level == 6 and st.area == 1 and not st.in_save_menu():
                cut = len(out); break
            p = jc.save_menu_mash_pad(st, out[-1].button)
            g_t.step_game(p); out.append(p)
    if cut is None:
        print(f"MISS: end L{st.level}A{st.area} st={st.stars} cs_wf={hex(st.course_stars[1])} f={len(bp)}", flush=True)
        return
    trimmed = out[:cut]
    tmp = os.path.join(OUT_ROOT, "_tmp_v014_818b_opt.m64")
    jc.save_m64(tmp, hdr_jp, trimmed)
    h2, p2 = jc.load_m64(tmp)
    crc, cty = struct.unpack_from("<IH", h2, 0xE4)
    gv = jp_gen.create_game(); sv = jc.FastState(gv, jc.JP)
    max_c = 0
    for f, p in enumerate(p2):
        gv.step_game(p)
        if f >= PRE_LEN and sv.level == 24 and sv.coins > max_c: max_c = sv.coins
    pref_ok = all((a.button,a.stick_x,a.stick_y)==(b.button,b.stick_x,b.stick_y) for a,b in zip(p2[:len(pre13)], pre13))
    vf = len(p2) - PRE_LEN; vd = vf - US_VISIT_LEN
    ok = pref_ok and crc == 0x4EAA3D0E and cty == 0x004A and sv.stars == 17 and sv.course_stars[1] == 0x4F and sv.level == 6 and sv.area == 1 and not sv.in_save_menu()
    print(f"0x818b FRAME-0 VERIFY: ok={ok} pref_ok={pref_ok} crc={hex(crc)} cty={hex(cty)} total={len(p2)}f vf={vf}f vd={vd:+d}f SAVED={OLD_DELTA-vd:+d}f L{sv.level}A{sv.area} st={sv.stars} cs_wf={hex(sv.course_stars[1])} max_c={max_c} pos={[round(x,1) for x in sv.pos]} act={hex(sv.action)} rng=0x{sv.rng:04x}", flush=True)
    if ok:
        keep = True
        if os.path.exists(opt_path):
            _, oldp = jc.load_m64(opt_path)
            if len(oldp) <= len(p2): keep = False
        if keep:
            shutil.copy2(tmp, opt_path)
            print(f">>> NEW BEST {opt_path}: {len(p2)}f (vd={vd:+d}f, SAVED={OLD_DELTA-vd:+d}f) <<<", flush=True)


if __name__ == "__main__":
    main()
