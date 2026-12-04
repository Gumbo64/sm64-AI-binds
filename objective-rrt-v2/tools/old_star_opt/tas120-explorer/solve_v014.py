#!/usr/bin/env python3
"""Solve #13 V014 WF:100c+S4 (+354f -> target <= +80f) continuously from exact
tools/jp_port/chain/v013.m64 (18,496f, 15*, L6A1 Lobby).

Two-stage 1-thread (nice -n 10) pipeline:
  Stage 1: Fast L6A1 hub-wait / dust-toggle sweep (0..90f wait + crouch/jump/stick variants)
           testing verbatim 7310M LockstepSession through V014 WF:100c+S4 -> L6A1!
  Stage 2: Windowed 1T atlas_search --mode speedup strictly over [18496..20685]
           on chain/v014.m64 (or Stage 1 winner if faster) to crush any remaining delta!
  Stage 3: Strict Frame-0 JP WASM verification + exact prefix check vs chain/v013.m64!
"""
import copy, json, os, shutil, struct, subprocess, sys, time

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
US_VISIT_LEN = US_END - US_START  # 1835f
OLD_DELTA = 354


def verify_f0(m64_path, pre_pads):
    hdr, pads = jc.load_m64(m64_path)
    prefix_exact = len(pads) >= len(pre_pads) and all(
        (a.button, a.stick_x, a.stick_y) == (b.button, b.stick_x, b.stick_y)
        for a, b in zip(pads[:len(pre_pads)], pre_pads)
    )
    crc, country = struct.unpack_from("<IH", hdr, 0xE4)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    max_c = 0
    for f, p in enumerate(pads):
        g.step_game(p)
        if f >= PRE_LEN and sj.level == 24 and sj.coins > max_c:
            max_c = sj.coins
    vf = len(pads) - PRE_LEN
    vd = vf - US_VISIT_LEN
    # WF is course_stars[1]: before V014 has S1+S2+S3 = 0x07; after V014 must have +S4(0x08)+100c(0x40) = 0x4f!
    ok = (
        prefix_exact
        and crc == 0x4EAA3D0E and country == 0x004A
        and sj.stars == 17 and sj.course_stars[1] == 0x4F
        and sj.level == 6 and sj.area == 1
        and not sj.busy() and not sj.in_save_menu()
    )
    return ok, {
        "ok": ok, "prefix_exact": prefix_exact, "total_frames": len(pads),
        "visit_frames": vf, "visit_delta": vd, "frames_saved": OLD_DELTA - vd,
        "stars": sj.stars, "cs_wf": hex(sj.course_stars[1]), "max_coins": max_c,
        "level": sj.level, "area": sj.area, "pos": [round(x, 1) for x in sj.pos],
        "act": hex(sj.action), "rng": hex(sj.rng), "crc": hex(crc), "country": hex(country),
    }


def make_wf_atlas(work_dir: str) -> str:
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
            c["params"]["stage_bonus"] = 90
            kept.append(c)
    d["atlas"]["children"] = kept
    path = os.path.join(work_dir, "v014_wf_atlas.json")
    with open(path, "w") as f:
        json.dump(d, f, indent=2)
    return path


def main():
    os.makedirs(OUT_ROOT, exist_ok=True)
    sr = json.load(open(os.path.join(BASE, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v14 = sr[14]
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr, pre_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    _, old_v14_pads = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v014.m64"))
    opt_path = os.path.join(OUT_ROOT, "v014_opt.m64")

    # Stage 1: L6A1 hub-wait / action-toggle sweep for verbatim 7310M Lockstep!
    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(US_START): g_us.step_game(us_pads[f])
    u_snap0 = jc.dump_mutable(us_gen, g_us)
    us_cs0, us_sf0 = su.course_stars, su.save_flags

    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in pre_pads: g_jp.step_game(p)
    j_snap0 = jc.dump_mutable(jp_gen, g_jp)
    jp_cs0, jp_sf0 = sj.course_stars, sj.save_flags
    print(f"V014 pre-state: JP={len(pre_pads)}f L{sj.level}A{sj.area} st={sj.stars} cs_wf={hex(sj.course_stars[1])} rng=0x{sj.rng:04x} | US={US_START}f rng=0x{su.rng:04x}", flush=True)

    # First check w=0..90 neutral waits + crouch/jump perturbations before WF painting entry
    best_ls = None
    best_near = (0, 0, None)
    # Build (label, prefix_extra_pads) list: wait w=0..85 neutral, plus 1f Z-crouch at various frames!
    trials = [(f"w{w}", [jc.NEUTRAL_PAD] * w) for w in range(0, 86)]
    for w in range(0, 25):
        trials.append((f"w{w}_z1", [jc.NEUTRAL_PAD] * w + [GamePad(0x2000, 0, 0)]))
        trials.append((f"w{w}_z2", [jc.NEUTRAL_PAD] * w + [GamePad(0x2000, 0, 127), GamePad(0x2000, 0, 0)]))

    t0 = time.time()
    for label, extra in trials:
        if best_ls is not None and len(extra) >= best_ls[0] - PRE_LEN - US_VISIT_LEN - 10:
            continue
        jc.restore_mutable(us_gen, g_us, u_snap0); su.refresh_base()
        jc.restore_mutable(jp_gen, g_jp, j_snap0); sj.refresh_base()
        out_p = list(pre_pads)
        for ep in extra:
            g_jp.step_game(ep); out_p.append(ep)
        sess = jc.LockstepSession(g_us, US_START, g_jp, us_pads, jp_pads_out=out_p, prev_jp_btn=out_p[-1].button, jp_gen=jp_gen)
        aborted = False
        while sess.u_idx < US_END:
            sess.step_once()
            rel = sess.u_idx - US_START
            if rel == 600 and su.pos_dist(sj) > 40.0:
                aborted = True; break
            if rel == 1250 and su.pos_dist(sj) > 80.0:
                aborted = True; break
        if aborted:
            continue
        req_sb = jc.target_star_bits(us_cs0, su.course_stars)
        req_sf = jc.target_sf_bits(us_sf0, su.save_flags)
        ok = jc.check_jp_only_passed(v14, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 1)
        if not ok:
            for _ in range(45):
                if jc.check_jp_only_passed(v14, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 1):
                    ok = True; break
                sess._step_jp(jc.save_menu_mash_pad(sj, sess.prev_jp_btn))
        if sj.coins > best_near[0]:
            best_near = (sj.coins, sj.red_coins, label)
        if ok:
            tot = len(sess.jp_pads)
            vd = (tot - PRE_LEN) - US_VISIT_LEN
            print(f"  [STAGE 1 HIT!] {label}: total={tot}f visit_delta={vd:+d}f saved={OLD_DELTA - vd:+d}f end_d={su.pos_dist(sj):.2f}", flush=True)
            if best_ls is None or tot < best_ls[0]:
                best_ls = (tot, label, list(sess.jp_pads))
                if vd <= 35:
                    break
    print(f"Stage 1 done in {time.time()-t0:.1f}s | best_ls={best_ls[0] if best_ls else None} | best_near={best_near}", flush=True)

    if best_ls is not None:
        cand = os.path.join(OUT_ROOT, "v014_stage1.m64")
        jc.save_m64(cand, hdr, best_ls[2])
        ok, info = verify_f0(cand, pre_pads)
        print("STAGE 1 FRAME-0 VERIFY:", json.dumps(info), flush=True)
        if ok:
            shutil.copy2(cand, opt_path)
            if info["visit_delta"] <= 40:
                print(f"V014 CRUSHED TO {info['visit_delta']:+d}f -> DONE!", flush=True)
                return

    # Stage 2: Windowed 1T atlas_search --mode speedup on chain/v014.m64 (or Stage 1 winner!)
    seed_src = opt_path if os.path.exists(opt_path) else os.path.join(BASE, "tools/jp_port/chain/v014.m64")
    _, spads = jc.load_m64(seed_src)
    work_dir = os.path.join(OUT_ROOT, "v014_speedup")
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    best_m64 = os.path.join(work_dir, "best.m64")
    jc.save_m64(seed_m64, hdr, spads)
    atlas_path = make_wf_atlas(work_dir)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_CORRIDOR"] = "0"
    env["OSS_SPEED_EXPLORE"] = "0.45"
    env["OSS_SPEED_FROM"] = str(PRE_LEN + 250)
    env["OSS_SPEED_TO"] = str(len(spads))
    env["OSS_TRIAL_FROM"] = str(PRE_LEN + 250)
    env["OSS_TRIAL_GOAL"] = "stars:17@6.1"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_path, "2.50", "1",
        "--mode", "speedup",
        "--load-m64", seed_m64,
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"Launching Stage 2 1T nice -n 10 speedup on {seed_src} ({len(spads)}f) for 2.5m...", flush=True)
    proc = subprocess.run(cmd, cwd=BASE, env=env, text=True)
    if os.path.exists(best_m64):
        _, bp = jc.load_m64(best_m64)
        cand = os.path.join(work_dir, "best_jp_hdr.m64")
        jc.save_m64(cand, hdr, bp)
        ok, info = verify_f0(cand, pre_pads)
        print("STAGE 2 FRAME-0 VERIFY:", json.dumps(info), flush=True)
        if ok and (not os.path.exists(opt_path) or info["total_frames"] < len(spads)):
            shutil.copy2(cand, opt_path)
            print(f">>> SAVED VERIFIED {opt_path}: {info['total_frames']}f (visit_delta={info['visit_delta']:+d}f, SAVED={info['frames_saved']:+d}f)!", flush=True)


if __name__ == "__main__":
    main()
