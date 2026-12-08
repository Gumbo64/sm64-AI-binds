#!/usr/bin/env python3
"""CRUSH #13 V014 WF:100c+S4 (+354f -> ~+15..+60f, saving ~295..340f!):
In our +4f-cost 0x818b seed (_tmp_v014_818b_opt.m64):
  - Mario is 0.00u exact with US 7310M all the way through rel=1430 (95c, 8/8 reds)!
  - The ONLY missed pickup is Blue Coin #1 (+5c) sitting 161u away at (2061, 2555, -597) at f=19877!

Stage 1 (10s): Test tiny stick nudges over f=19860..19885 to grab (2061, 2555, -597) (+5c -> 93c)
               and continue verbatim 7310M Lockstep -> 100c + S4 -> L6A1 at visit_delta ~+15f!!
Stage 2 (2.0m): Run Drop-2 (#180) 1T nice -n 10 --mode speedup --guide-m64 7310M strictly over
                [19840..end] on _tmp_v014_818b_opt.m64 (or Stage 1 hit!) to hammer to near-human pace!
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


def verify_and_update(cand_pads, hdr_jp, pre13, jp_gen, opt_path, tag):
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    out = []
    cut = None
    for f, p in enumerate(cand_pads):
        g.step_game(p); out.append(p)
        if f >= PRE_LEN + 500 and sj.stars == 17 and sj.course_stars[1] == 0x4F and sj.level == 6 and sj.area == 1 and not sj.in_save_menu():
            cut = f + 1
            break
    if cut is None and sj.stars == 17 and sj.course_stars[1] == 0x4F:
        for _ in range(180):
            if sj.level == 6 and sj.area == 1 and not sj.in_save_menu():
                cut = len(out); break
            p = jc.save_menu_mash_pad(sj, out[-1].button)
            g.step_game(p); out.append(p)
    if cut is None:
        print(f"  [{tag}] MISS: end L{sj.level}A{sj.area} st={sj.stars} cs_wf={hex(sj.course_stars[1])} f={len(cand_pads)}", flush=True)
        return None
    trimmed = out[:cut]
    tmp = os.path.join(OUT_ROOT, f"_tmp_v014_{tag}.m64")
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
    info = {
        "tag": tag, "ok": ok, "prefix_exact": pref_ok, "total_frames": len(p2),
        "visit_frames": vf, "visit_delta": vd, "frames_saved": OLD_DELTA - vd,
        "stars": sv.stars, "cs_wf": hex(sv.course_stars[1]), "max_coins": max_c,
        "level": sv.level, "area": sv.area, "pos": [round(x, 1) for x in sv.pos],
        "act": hex(sv.action), "rng": hex(sv.rng), "crc": hex(crc), "country": hex(cty),
    }
    print(f"  [{tag}] FRAME-0 VERIFY: {json.dumps(info)}", flush=True)
    if ok:
        keep = True
        if os.path.exists(opt_path):
            _, oldp = jc.load_m64(opt_path)
            if len(oldp) <= len(p2): keep = False
        if keep:
            shutil.copy2(tmp, opt_path)
            print(f"  >>> NEW BEST {opt_path}: {len(p2)}f (vd={vd:+d}f, SAVED={OLD_DELTA-vd:+d}f) <<<", flush=True)
    return info


def main():
    sr = json.load(open(os.path.join(BASE, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    v14 = sr[14]
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    _, pre13 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v013.m64"))
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    seed_818b_path = os.path.join(OUT_ROOT, "_tmp_v014_818b_opt.m64")
    _, pads_818b = jc.load_m64(seed_818b_path)
    opt_path = os.path.join(OUT_ROOT, "v014_opt.m64")

    # Stage 1: Quick stick-nudge sweep at f=19860..19884 to grab Blue Coin #1 (2061, 2555, -597) (+5c -> 93c)!
    g_u = us_gen.create_game(); su = jc.FastState(g_u, jc.US)
    for f in range(US_START): g_u.step_game(us_pads[f])
    us_cs0, us_sf0 = su.course_stars, su.save_flags
    for f in range(US_START, US_START + 1360): g_u.step_game(us_pads[f])
    u_snap_1360 = jc.dump_mutable(us_gen, g_u)

    g_j = jp_gen.create_game(); sj = jc.FastState(g_j, jc.JP)
    for p in pre13: g_j.step_game(p)
    jp_cs0, jp_sf0 = sj.course_stars, sj.save_flags
    for p in pads_818b[PRE_LEN:19860]: g_j.step_game(p)
    j_snap_19860 = jc.dump_mutable(jp_gen, g_j)
    print(f"Stage 1 snap @19860 (u=19521): d={su.pos_dist(sj):.2f} c={sj.coins} pos={[round(x,1) for x in sj.pos]}", flush=True)

    best_nudge = None
    best_c93 = None
    for f_n in (19864, 19868, 19872, 19875):
        for dur in (3, 6, 10):
            for dsx in (-80, -40, 0, 40, 80):
                for dsy in (-80, -40, 0, 40, 80):
                    if dsx == 0 and dsy == 0: continue
                    jc.restore_mutable(us_gen, g_u, u_snap_1360); su.refresh_base()
                    jc.restore_mutable(jp_gen, g_j, j_snap_19860); sj.refresh_base()
                    s2 = jc.LockstepSession(g_u, US_START + 1360, g_j, us_pads, jp_pads_out=list(pads_818b[:19860]), prev_jp_btn=pads_818b[19859].button, jp_gen=jp_gen)
                    got_93 = False
                    while s2.u_idx < US_END:
                        cur_j = len(s2.jp_pads)
                        if f_n <= cur_j < f_n + dur:
                            up = us_pads[s2.u_idx]
                            nx = max(-127, min(127, up.stick_x + dsx))
                            ny = max(-127, min(127, up.stick_y + dsy))
                            g_u.step_game(up); s2.u_idx += 1
                            s2._step_jp(GamePad(up.button, nx, ny))
                        else:
                            s2.step_once()
                        rel = s2.u_idx - US_START
                        if rel == 1385:
                            if sj.coins < 93:
                                break
                            got_93 = True
                            if best_c93 is None or su.pos_dist(sj) < best_c93[0]:
                                best_c93 = (round(su.pos_dist(sj), 1), f_n, dur, dsx, dsy, sj.coins)
                        if rel == 1435 and sj.coins < 100:
                            break
                    if not got_93 or s2.u_idx < US_END:
                        continue
                    req_sb = jc.target_star_bits(us_cs0, su.course_stars)
                    req_sf = jc.target_sf_bits(us_sf0, su.save_flags)
                    ok = jc.check_jp_only_passed(v14, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 1)
                    if not ok:
                        for _ in range(45):
                            if jc.check_jp_only_passed(v14, sj, req_sb, req_sf, jp_cs0, jp_sf0, 6, 1):
                                ok = True; break
                            s2._step_jp(jc.save_menu_mash_pad(sj, s2.prev_jp_btn))
                    if ok:
                        print(f"  >>> STAGE 1 NUDGE PASS!! f_n={f_n} dur={dur} ({dsx},{dsy}) total={len(s2.jp_pads)}f vd={len(s2.jp_pads)-PRE_LEN-US_VISIT_LEN:+d}f <<<", flush=True)
                        best_nudge = list(s2.jp_pads)
                        break
                if best_nudge: break
            if best_nudge: break
        if best_nudge: break

    print("Stage 1 best_c93 (dist_at_1385, f_n, dur, dsx, dsy, c):", best_c93, flush=True)
    if best_nudge is not None:
        info = verify_and_update(best_nudge, hdr_jp, pre13, jp_gen, opt_path, "nudge_818b")
        if info and info["ok"] and info["visit_delta"] <= 30:
            return

    # Stage 2: Drop-2 (#180) 1T nice -n 10 --mode speedup --guide-m64 7310M strictly over [19840..end] on 0x818b!
    work_dir = os.path.join(OUT_ROOT, "v014_818b_guide")
    if os.path.exists(work_dir):
        shutil.rmtree(work_dir, ignore_errors=True)
    os.makedirs(work_dir, exist_ok=True)
    seed_m64 = os.path.join(work_dir, "seed.m64")
    best_m64 = os.path.join(work_dir, "best.m64")
    shutil.copy2(seed_818b_path, seed_m64)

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
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    dw["Mission::ReachStar"] = 0.0
    dw["Mission::ReachRedCoinStar"] = 95.0
    atlas_path = os.path.join(work_dir, "v014_818b_guide_atlas.json")
    with open(atlas_path, "w") as f:
        json.dump(d, f, indent=2)

    env = dict(os.environ)
    env["RAYON_NUM_THREADS"] = "1"
    env["OSS_MAX_SAVE_MB"] = "512"
    env["OSS_SAVE_BUDGET_MB"] = "512"
    env["OSS_ROM"] = jc.JP_ROM
    env["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env["OSS_CORRIDOR"] = "0"
    env["OSS_SPEED_EXPLORE"] = "0.40"
    env["OSS_SPEED_FROM"] = "19840"
    env["OSS_SPEED_TO"] = str(len(pads_818b))
    env["OSS_TRIAL_FROM"] = "19840"
    env["OSS_TRIAL_GOAL"] = "stars:17@6.1"

    cmd = [
        "nice", "-n", "10",
        ATLAS_BIN, atlas_path, "2.50", "1",
        "--mode", "speedup",
        "--rom", jc.JP_ROM,
        "--load-m64", seed_m64,
        "--guide-m64", jc.US_M64,
        "--guide-rom", jc.US_ROM,
        "--guide-from", str(US_START),
        "--guide-to", str(US_END),
        "--out", work_dir,
        "--export-m64", best_m64,
    ]
    print(f"Launching Stage 2 Drop-2 1T nice -n 10 --guide-m64 speedup [19840..{len(pads_818b)}] for 2.5m...", flush=True)
    subprocess.run(cmd, cwd=BASE, env=env, text=True)
    if os.path.exists(best_m64):
        _, bp = jc.load_m64(best_m64)
        verify_and_update(bp, hdr_jp, pre13, jp_gen, opt_path, "guide_818b")


if __name__ == "__main__":
    main()
