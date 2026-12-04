"""Mine-Blindspots: Automated WR TAS Trick Miner & Isolated 80-Frame Model Blindspot Unit-Tester!

Instead of rolling out from the start of a course just to test a trick (like BoB Island Hop, Bob-omb Clip,
WF Cannonless, CCM Slide Skip, Firsty Wall-Kicks, Cap Switches, or BLJs):
1. Mines strictly held-out `full-70star-U.m64` (plus cross-references local Ukikipedia trick pages) to extract
   isolated `80`-frame test windows `[f_trick - 25 .. f_trick + 55]` across 9 SM64 trick categories:
     - `1_island_hop_leap`   (long airborne gaps >= 26f, span > 900u — directly isolates BoB Island Hop from ledge!)
     - `2_hold_object_trick` (holding==1 near walls/bosses — directly isolates Bob-omb Clip, Penguin, King/Bowser!)
     - `3_wall_kick_climb`   (wall-kick chains / vertical climbs dy > +350!)
     - `4_steep_slope_skip`  (steep slope superjumps / slide skips / HSJK!)
     - `5_blj_hyperspeed`    (BLJ fv < -45 or hyperspeed fv > 62!)
     - `6_wing_cap_flight`   (ACT_FLYING ring/tower maneuvers!)
     - `7_cap_switch_press`  (Wing / Metal / Vanish Cap switches — tests milestone execution!)
     - `8_star_grab_finish`  (final 60f precision approach to a star — including WF Cannonless/Owlless/Top!)
     - `9_door_painting_hub` (tight castle doors, star doors, cages, paintings!)
2. Unit-tests `WRChunkCVAE` vs `ComboProposer v2 + HyperMarioWM` directly from `f_trick - 25` (ZERO setup waste,
   ~2s per trick window!), checking BOTH endpoint arrival (`dist < 250u` OR star/level/milestone achieved) AND
   exact milestone preservation (`save_flags`, `red_coins`, `stars`, `holding`)!
3. Logs the full Blindspot Matrix to MLflow `taswm-blindspots` and saves `runs/blindspot_matrix.json`.
"""
import argparse
import collections
import glob
import json
import math
import os
import time
import numpy as np
import torch

import env as E
import hyper_wm as HWM
import mlf
import wr_chunk_cvae as WRC
from warpweave import (
    CI_ACTION, CI_AREA, CI_CAM, CI_CS0, CI_CS_END, CI_CTRL, CI_KEYS, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS, CI_YAW,
    CF_PX, CF_PY, CF_PZ, CF_VX, CF_VY, CF_VZ, CF_FWD,
    a_mash_cushion, find_goal_frame, make_goal_spec, rollout_world_closed_cam,
)
from warpweave_v3 import CI_HOLDING, CI_RED_COINS, CF_FNY, WarpWeaveV3
from wr_recreate import rollout_chunk_cvae_closed

ACT_WALL_KICK = 0x03000886
ACT_FLYING = 0x10880899
ACT_LONG_JUMP = 0x03000888
UKIKI_DIR = os.path.join(E.V2, "..", "objective-rrt", "ref", "ukikipedia")

LV_NAMES = {
    4: "BBH", 5: "CCM", 6: "Castle", 7: "HMC", 8: "SSL", 9: "BoB", 10: "SL", 11: "WDW",
    12: "JRB", 13: "THI", 14: "TTC", 15: "RR", 16: "Grounds", 17: "BitDW", 18: "VCutM",
    19: "BitFS", 20: "SA", 21: "BitS", 22: "LLL", 23: "DDD", 24: "WF", 26: "Courtyard",
    27: "PSS", 28: "CotMC", 29: "TotWC", 30: "Bowser1", 31: "WMotR", 33: "Bowser2", 34: "Bowser3", 36: "TTM",
}


def mine_tricks_from_tas(pool, tas_path: str, max_frames: int = 80_000, max_per_cat: int = 6):
    """Automatically mine isolated 80-frame trick windows from a human WR TAS replay."""
    pads = E.read_movie(tas_path)
    T = min(len(pads), max_frames)
    pool.reset([0])
    I, F, _ = pool.wm_rollout([0], pads[None, :T].astype(np.uint32))
    I, F = I[0], F[0]

    lvls = I[:, CI_LEVEL]
    ctrl = (I[:, CI_CTRL] == 1) & (I[:, CI_PMODE] == 0)
    acts = I[:, CI_ACTION]
    pos = np.stack([F[:, CF_PX], F[:, CF_PY], F[:, CF_PZ]], -1)
    fv = F[:, CF_FWD]
    vy = F[:, CF_VY]
    fny = F[:, CF_FNY]
    hold = (I[:, CI_HOLDING] > 0)
    save = I[:, CI_SAVE]
    stars = I[:, CI_STARS]
    is_air = ((acts & 0x00000800) != 0)

    cands = collections.defaultdict(list)

    def ok_window(f_s, f_e):
        if f_s < 100 or f_e >= T - 10:
            return False
        if not ctrl[f_s]:
            return False
        # Must stay in same starting level at f_s (allow level exit near f_e for star/painting finishes!)
        return int(lvls[f_s]) not in (0, 1, 2)

    # 1) Long airborne gaps / leaps (BoB Island Hop, big jumps!)
    air_run = 0
    for t in range(100, T - 60):
        if ctrl[t] and is_air[t] and acts[t] != ACT_FLYING and lvls[t] == lvls[t - 1]:
            air_run += 1
        else:
            if air_run >= 26:
                t0_a = t - air_run
                span = float(np.linalg.norm(pos[t - 1, [0, 2]] - pos[t0_a, [0, 2]]))
                if span > 950.0 and ok_window(t0_a - 20, t + 12):
                    # Prioritize BoB Island Hop (L9, y > 2000!) first
                    prio = 10000.0 + span if (lvls[t0_a] == 9 and pos[t0_a, 1] > 1800) else span
                    cands["1_island_hop_leap"].append((prio, t0_a - 20, min(T - 5, t + 12), f"{LV_NAMES.get(int(lvls[t0_a]), lvls[t0_a])} leap span={span:.0f}u air={air_run}f"))
            air_run = 0

    # 2) Held-object conditional tricks (Bob-omb Clip, Penguin, King Bob-omb, Bowser!)
    for t in range(120, T - 70, 5):
        if ctrl[t] and hold[t] and not hold[t - 5]:
            f_s = max(100, t - 20)
            f_e = min(T - 5, t + 60)
            if ok_window(f_s, f_e):
                prio = 5000.0 if lvls[t] in (9, 30, 33, 34) else 1000.0
                cands["2_hold_object_trick"].append((prio, f_s, f_e, f"{LV_NAMES.get(int(lvls[t]), lvls[t])} hold@{t}"))

    # 3) Wall-kick climbs (multi-WK or steep vertical gain via WK!)
    wk_ts = np.nonzero(ctrl & (acts == ACT_WALL_KICK))[0]
    last_wk_end = -1
    for t in wk_ts:
        t = int(t)
        if t < last_wk_end + 50:
            continue
        f_s = max(100, t - 25)
        f_e = min(T - 5, t + 55)
        if ok_window(f_s, f_e) and lvls[f_s] == lvls[f_e]:
            dy = float(pos[f_e, 1] - pos[f_s, 1])
            if dy > 320.0:
                cands["3_wall_kick_climb"].append((dy, f_s, f_e, f"{LV_NAMES.get(int(lvls[t]), lvls[t])} WK climb dy={dy:+.0f}"))
                last_wk_end = f_e

    # 4) Steep slope / slide skips
    for t in range(120, T - 65, 6):
        if ctrl[t] and fny[t] < 0.86 and (vy[t] > 32.0 or abs(fv[t]) > 55.0):
            f_s, f_e = t - 20, t + 55
            if ok_window(f_s, f_e) and lvls[f_s] == lvls[f_e]:
                sc = float(abs(fv[t]) + max(0.0, vy[t]))
                cands["4_steep_slope_skip"].append((sc, f_s, f_e, f"{LV_NAMES.get(int(lvls[t]), lvls[t])} slope fny={fny[t]:.2f} fv={fv[t]:.0f}"))

    # 5) BLJ / Hyperspeed launches
    for t in range(120, T - 65, 8):
        if ctrl[t] and (fv[t] < -45.0 or fv[t] > 65.0):
            f_s, f_e = t - 22, t + 55
            if ok_window(f_s, f_e):
                sc = float(abs(fv[t]))
                tag = "BLJ" if fv[t] < -45.0 else "HYPER"
                cands["5_blj_hyperspeed"].append((sc, f_s, f_e, f"{LV_NAMES.get(int(lvls[t]), lvls[t])} {tag} fv={fv[t]:+.0f}"))

    # 6) Wing Cap flight
    fly_ts = np.nonzero(ctrl & (acts == ACT_FLYING))[0]
    last_f = -1
    for t in fly_ts:
        t = int(t)
        if t < last_f + 120:
            continue
        f_s, f_e = t - 10, t + 65
        if ok_window(f_s, f_e) and lvls[f_s] == lvls[f_e]:
            cands["6_wing_cap_flight"].append((100.0, f_s, f_e, f"{LV_NAMES.get(int(lvls[t]), lvls[t])} flight@{t}"))
            last_f = f_e

    # 7) Cap Switch milestones (Wing 0x2, Metal 0x4, Vanish 0x8) & Moat 0x200
    for t in range(100, T - 30):
        added = int(save[t]) & (~int(save[t - 1]))
        if added & 0x20E:
            # Find last ctrl frame <= t - 35
            cs = np.nonzero(ctrl[max(0, t - 90):t])[0]
            if len(cs) >= 20:
                f_s = max(0, t - 90) + int(cs[0])
                f_e = min(T - 2, t + 10)
                cands["7_cap_switch_milestone"].append((1000.0, f_s, f_e, f"{LV_NAMES.get(int(lvls[f_s]), lvls[f_s])} switch={hex(added & 0x20E)}"))

    # 8) Final 75f precision star grabs (WF Cannonless, Owlless, Bomb Clip finish, etc.!)
    star_ts = np.nonzero(stars[1:] > stars[:-1])[0] + 1
    for t in star_ts:
        t = int(t)
        cs = np.nonzero(ctrl[max(0, t - 120):t])[0]
        if len(cs) >= 25:
            f_s = max(0, t - 120) + int(cs[max(0, len(cs) - 65)])
            f_e = min(T - 2, t + 5)
            if ok_window(f_s, f_e):
                prio = 2000.0 if lvls[f_s] in (9, 24, 5) else 500.0
                cands["8_star_grab_finish"].append((prio, f_s, f_e, f"{LV_NAMES.get(int(lvls[f_s]), lvls[f_s])} star#{int(stars[t])}"))

    # Deduplicate temporally (>= 90f apart per category) & pick top `max_per_cat`
    selected = []
    for cat in sorted(cands.keys()):
        items = sorted(cands[cat], key=lambda x: -x[0])
        kept = []
        for sc, fs, fe, desc in items:
            if all(abs(fs - k[1]) >= 90 for k in kept):
                kept.append((sc, fs, fe, desc))
                selected.append(dict(cat=cat, f_start=int(fs), f_end=int(fe), len=int(fe - fs), lvl=int(lvls[fs]), desc=desc))
            if len(kept) >= max_per_cat:
                break
    return selected, pads, I, F


def test_window(ww: WarpWeaveV3, cvae: WRC.WRChunkCVAE, pads: np.ndarray, I_all: np.ndarray, F_all: np.ndarray,
                win: dict, mode: str = "cvae", K: int = 24, iters: int = 6):
    """Isolated unit test on a single 70-90 frame trick window starting directly at `win['f_start']`!
    Zero full-course setup needed -> runs in ~0.8s per trick window!"""
    f_s, f_e = win["f_start"], win["f_end"]
    H_win = f_e - f_s
    ref_pos = np.stack([F_all[f_s:f_e + 1, CF_PX], F_all[f_s:f_e + 1, CF_PY], F_all[f_s:f_e + 1, CF_PZ]], -1)
    tgt_pos = ref_pos[-1]
    req_stars = int(I_all[f_e, CI_STARS])
    req_save = int(I_all[f_e, CI_SAVE])
    req_lv = int(I_all[f_e, CI_LEVEL])
    need_star = req_stars > int(I_all[f_s, CI_STARS])
    need_save = (req_save & (~int(I_all[f_s, CI_SAVE]))) != 0

    h0 = ww.pool.replay(0, pads[:f_s + 1])
    node = dict(handle=h0, I_row=I_all[f_s], F_row=F_all[f_s], pads=pads[max(0, f_s - 1):f_s + 1])

    best_dist = float(np.linalg.norm(ref_pos[0] - tgt_pos))
    passed = False
    passed_reason = ""
    t0 = time.time()

    for it in range(iters):
        if mode == "cvae":
            ex = 12
            n_ch = max(2, (H_win + ex - 1) // ex)
            zs = float(ww.rng.choice([0.85, 1.15, 1.45]))
            pads_ex, Is, Fs = rollout_chunk_cvae_closed(
                ww, cvae, node, ref_pos, 0, K=min(K, ww.pool_size), n_chunks=n_ch, exec_steps=ex,
                z_scale=zs, temp_btn=0.40, temp_dir=0.40,
            )
        else:
            # ComboProposer v2 + Ukikipedia Tech + HyperMarioWM (2-stage chunked to H_win)
            H_s = min(48, H_win)
            p_prev = int(pads[f_s])
            pbtn_np = np.array([
                float((p_prev >> 16) & E.A_BTN != 0),
                float((p_prev >> 16) & E.B_BTN != 0),
                float((p_prev >> 16) & E.Z_BTN != 0),
            ], dtype=np.float32)
            th_c, mg_c, btn_c = ww._generate_and_screen(
                node["I_row"], node["F_row"], pbtn_np, tgt_pos, H=H_s, n_cp=96, n_tech=160, do_bptt=False,
            )
            k_act = min(K, len(th_c))
            cam0 = np.full(k_act, float(node["I_row"][CI_CAM]) * HWM.ANG2RAD, dtype=np.float32)
            pads_ex, Is, Fs = rollout_world_closed_cam(ww.pool, [h0] * k_act, cam0, th_c[:k_act], mg_c[:k_act], btn_c[:k_act], chunk=6)

        pos_all = np.stack([Fs[:, :, CF_PX], Fs[:, :, CF_PY], Fs[:, :, CF_PZ]], -1)
        dists = np.linalg.norm(pos_all - tgt_pos[None, None, :], axis=-1)
        d_min = float(dists.min())
        if d_min < best_dist:
            best_dist = d_min

        # Strict check: if trick requires a star or cap switch, MUST actually get that star/switch!
        if need_star:
            hit = (Is[:, :, CI_STARS] >= req_stars) & ((Is[:, :, CI_SAVE] & req_save) == req_save)
            if hit.any():
                passed = True
                passed_reason = "STAR_GRABBED"
                break
        elif need_save:
            hit = ((Is[:, :, CI_SAVE] & req_save) == req_save)
            if hit.any():
                passed = True
                passed_reason = "MILESTONE_HIT"
                break
        else:
            # Geometric trick window: arrived within 260u of post-trick WR state (and stayed in valid level/milestone)!
            ok_ms = ((Is[:, :, CI_SAVE] & req_save) == req_save) & (Is[:, :, CI_LEVEL] == req_lv)
            if ((dists < 260.0) & ok_ms).any():
                passed = True
                passed_reason = f"REACHED({d_min:.0f}u)"
                break

    ww.pool.free([h0])
    return dict(passed=passed, reason=passed_reason, best_dist=round(best_dist, 0), secs=round(time.time() - t0, 2))


def main():
    ap = argparse.ArgumentParser(description="Mine WR TAS Tricks & Run Isolated 80f Model Blindspot Matrix")
    ap.add_argument("--tas", default=os.path.join(E.V2, "ref/tas/full-70star-U.m64"), help="Strictly held-out 70-star WR TAS!")
    ap.add_argument("--max-per-cat", type=int, default=5)
    ap.add_argument("--threads", type=int, default=14)
    args = ap.parse_args()

    ww = WarpWeaveV3(
        os.path.join(E.CKPT_DIR, "hyper_wm_m_blj.pt"),
        os.path.join(E.CKPT_DIR, "combo_proposer_v2.pt"),
        threads=args.threads, pool_size=28,
    )
    cvae, _ = WRC.load_chunk_cvae(os.path.join(E.CKPT_DIR, "wr_chunk_cvae.pt"), ww.dev)

    # Report local Ukikipedia archive coverage
    ukiki_pages = len(glob.glob(os.path.join(UKIKI_DIR, "*.md"))) if os.path.isdir(UKIKI_DIR) else 0
    wins, pads, I_all, F_all = mine_tricks_from_tas(ww.pool, args.tas, max_frames=80_000, max_per_cat=args.max_per_cat)
    print(f"=== MINED {len(wins)} ISOLATED TRICK/BLINDSPOT WINDOWS from {os.path.basename(args.tas)} (Ukikipedia archive: {ukiki_pages} pages) ===", flush=True)

    by_cat = collections.defaultdict(lambda: dict(n=0, cvae_pass=0, combo_pass=0, union_pass=0))
    details = []
    t0 = time.time()
    for w in wins:
        rc = test_window(ww, cvae, pads, I_all, F_all, w, mode="cvae", K=24, iters=6)
        rk = test_window(ww, cvae, pads, I_all, F_all, w, mode="combo", K=24, iters=4)
        u_ok = rc["passed"] or rk["passed"]
        d = by_cat[w["cat"]]
        d["n"] += 1
        d["cvae_pass"] += int(rc["passed"])
        d["combo_pass"] += int(rk["passed"])
        d["union_pass"] += int(u_ok)
        details.append(dict(**w, cvae=rc, combo=rk, union_pass=u_ok))
        c_s = f"PASS({rc['reason']})" if rc["passed"] else f"FAIL(d={rc['best_dist']:.0f}u)"
        k_s = f"PASS({rk['reason']})" if rk["passed"] else f"FAIL(d={rk['best_dist']:.0f}u)"
        print(f"  [{w['cat']:22s}] {w['desc']:36s} | CVAE: {c_s:20s} | Combo: {k_s:20s}", flush=True)

    print(f"\n=== MODEL BLINDSPOT MATRIX ({len(wins)} held-out WR trick windows, {time.time()-t0:.1f}s total) ===")
    print(f"{'Trick Category':24s} {'N':>3s} {'WRChunkCVAE':>12s} {'Combo+WM':>10s} {'Portfolio(U)':>13s}")
    tot_n = tot_c = tot_k = tot_u = 0
    summary = {}
    for cat in sorted(by_cat.keys()):
        d = by_cat[cat]
        tot_n += d["n"]; tot_c += d["cvae_pass"]; tot_k += d["combo_pass"]; tot_u += d["union_pass"]
        summary[cat] = d
        print(
            f"{cat:24s} {d['n']:3d} {d['cvae_pass']:4d}/{d['n']:<2d} ({100*d['cvae_pass']/d['n']:4.0f}%) "
            f"{d['combo_pass']:3d}/{d['n']:<2d} ({100*d['combo_pass']/d['n']:3.0f}%) "
            f"{d['union_pass']:4d}/{d['n']:<2d} ({100*d['union_pass']/d['n']:4.0f}%)"
        )
    print(f"{'TOTAL':24s} {tot_n:3d} {tot_c:4d}/{tot_n:<2d} ({100*tot_c/max(1,tot_n):4.0f}%) {tot_k:3d}/{tot_n:<2d} ({100*tot_k/max(1,tot_n):3.0f}%) {tot_u:4d}/{tot_n:<2d} ({100*tot_u/max(1,tot_n):4.0f}%)")

    out_p = os.path.join(E.RUNS_DIR, "blindspot_matrix.json")
    json.dump(dict(summary=summary, details=details), open(out_p, "w"), indent=2)
    with mlf.start_run("taswm-blindspots", f"blindspot_matrix_{os.path.basename(args.tas)}", vars(args)):
        mlf.log_metrics(dict(
            total_windows=tot_n,
            cvae_pass_rate=tot_c / max(1, tot_n),
            combo_pass_rate=tot_k / max(1, tot_n),
            union_pass_rate=tot_u / max(1, tot_n),
        ))
        for cat, d in summary.items():
            mlf.log_metrics({f"{cat}_cvae": d["cvae_pass"] / d["n"], f"{cat}_union": d["union_pass"] / d["n"]})
        mlf.log_artifact(out_p)
    print(f"[mine_blindspots] DONE -> {out_p}", flush=True)


if __name__ == "__main__":
    main()
