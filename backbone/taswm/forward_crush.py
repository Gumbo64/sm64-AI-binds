"""ForwardCrush: Chronological Forward 120-Star Re-Solver & Optimizer (6.7h -> <4h -> <2h!).

Walks `t1/final.m64`'s 210 segments strictly chronologically forward (`seg 0 -> seg 209`),
eliminating downstream open-loop RNG lock-in by RE-SOLVING broken or slow (>2200f) segments
from the new faster prefix!

At each segment k:
  1. Preserves any inter-segment gap from `t1` (or bridges it cleanly).
  2. Checks if `t1`'s original segment still achieves exact target milestone `gspec_k` from the
     new faster prefix (`cur_pads`).
  3. Re-solves / optimizes `seg k` via TWO complementary engines:
     - Audited `target/release/obrrt2` (16 threads @ ~380k f/s) with `OBRRT_BEAT=1`, `OBRRT_BNB=1`,
       `OBRRT_GA_REGRET=15`, `OBRRT_RRT_STAR=1`, `OBRRT_FAST_MODAL=1`, `OBRRT_ZONE_LOCK=1`
       (cuts 10,000-31,597f wandering slogs down to 1,000-3,500f AND cleanly re-solves any
       segment whose RNG shifted due to earlier speedups!).
     - `WarpWeave v3.1` (`HyperMarioWM-M-BLJ` + `ComboProposer v2` + Ukikipedia TAS tech) to shave
       hub walks and polish course approaches.
  4. Keeps the STRICTLY SHORTEST verified segment achieving exact `gspec_k` (`stars_end`, `keys_end`,
     `save_flags`, `cs` star bitmask, `level_end`, `area_end`), persists state after every segment
     (`runs/forward_crush/state.json` + `route.m64`), and logs live cumulative savings to MLflow!
"""
import argparse
import csv
import json
import os
import shutil
import subprocess
import tempfile
import time
import numpy as np

import env as E
import mlf
from warpweave import (
    CI_ACT, CI_ACTION, CI_AREA, CI_CS0, CI_CS_END, CI_CTRL, CI_KEYS, CI_LEVEL, CI_PMODE, CI_SAVE, CI_STARS,
    a_mash_cushion, find_goal_frame, make_goal_spec,
)
from warpweave_v3 import WarpWeaveV3

csv.field_size_limit(10**8)

HUB = {6, 16, 26}
GEO_LEVELS = {5, 13, 8, 11, 7, 4, 6, 16, 26}
ALL_COURSES = {9, 24, 12, 5, 4, 7, 22, 8, 23, 10, 11, 36, 13, 14, 15, 17, 19, 21, 27, 28, 29, 18, 31, 20}

OBRRT_BASE_ENV = {
    "OBRRT_SOFT_DEDUP": "1",
    "OBRRT_MEM_MB": "5500",
    "OBRRT_ROUND": "64",
    "OBRRT_BOOT_NOWAIT": "1",
    "OBRRT_TECH": "all",
    "OBRRT_NEW_ELIGIBLE": "1",
    "OBRRT_STARSET_KEY": "1",
    "OBRRT_PICK_BY_B": "0",
    "OBRRT_SWIM_HOLD": "1",
    "OBRRT_GP_CATCH": "1",
    "OBRRT_KEEP_WIP": "1",
    "OBRRT_MOVE_WEIGHT": "0.75",
    "OBRRT_CHAIN": "route",
    "OBRRT_SAMPLER": "rate",
    "OBRRT_RATE_ROUTE": "1.0",
    "OBRRT_MOVES": "1",
    "OBRRT_MOVE_GA": "1",
    "OBRRT_MOVE_GA_EXTRA": "1",
    "OBRRT_CALM": "1",
    "OBRRT_LAKITU_ARC": "1",
    "OBRRT_PAINTING_FAST": "1",
    "OBRRT_ADD": "last_gen",
    "OBRRT_KINSHIP_MULT": "10",
    "OBRRT_ZONE_LOCK": "1",
    # Audited & fixed speed optimizers (NOT enabled when t1/final.m64 was built!):
    "OBRRT_BEAT": "1",
    "OBRRT_BNB": "1",
    "OBRRT_GA_REGRET": "15",
    "OBRRT_RRT_STAR": "1",
    "OBRRT_FAST_MODAL": "1",
}


def extract_obrrt2_best_exit(pool, out_dir: str, prefix_len: int, gspec: dict, orig_len_cap: int = None):
    """Scan `out_dir/nodes.csv` for exits matching `gspec`, extract shortest via `nodepath`,
    and exact-verify on `sm64env`! Returns (seg_pads, exact_len) or (None, -1)."""
    ncsv = os.path.join(out_dir, "nodes.csv")
    if not os.path.exists(ncsv):
        return None, -1

    # Filter candidate nodes by level/stars/keys and keep shortest 2 per distinct star_flags
    # so exits for a *different* star in the same course never crowd out our target star!
    by_flags = {}
    with open(ncsv) as f:
        for r in csv.DictReader(f):
            fr = int(r["frame"])
            if fr <= prefix_len:
                continue
            if orig_len_cap is not None and (fr - prefix_len) >= orig_len_cap:
                continue
            lv = int(r["level"])
            st = int(r["stars"])
            ky = int(r["keys"])
            if lv == gspec["level"] and st >= gspec["stars"] and ky >= gspec["keys"]:
                if gspec["area"] < 0 or int(r["area"]) == gspec["area"]:
                    sf_key = (r.get("star_flags", ""), r.get("save_flags", ""))
                    by_flags.setdefault(sf_key, []).append((fr, r["id"]))
    if not by_flags:
        return None, -1

    cands = []
    for lst in by_flags.values():
        lst.sort(key=lambda x: x[0])
        cands.extend(lst[:2])
    cands.sort(key=lambda x: x[0])
    nodepath_bin = os.path.join(E.V2, "builds/tools/nodepath")
    for fr, nid in cands:
        with tempfile.TemporaryDirectory(prefix="fc-np-") as td:
            mpath = os.path.join(td, "n.m64")
            rc = subprocess.run([nodepath_bin, out_dir, str(nid), mpath], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode
            if rc != 0 or not os.path.exists(mpath):
                continue
            full_p = E.read_movie(mpath)
            if len(full_p) <= prefix_len:
                continue
            seg_p = full_p[prefix_len:]
            # Exact verify from prefix_len!
            h0 = pool.replay(0, full_p[:prefix_len])
            pool.load([0], [h0])
            test_p = np.concatenate([seg_p, a_mash_cushion(24)])
            Iv, _, _ = pool.wm_rollout([0], test_p[None].astype(np.uint32))
            pool.free([h0])
            td_ok = find_goal_frame(Iv[0], gspec)
            if td_ok > 0:
                exact_seg = test_p[:td_ok].copy()
                if orig_len_cap is None or len(exact_seg) < orig_len_cap:
                    return exact_seg, len(exact_seg)
    return None, -1


def find_boot_lead_in(pool, prefix_pads: np.ndarray, orig_seg: np.ndarray) -> np.ndarray:
    """Advance past non-controllable level transitions / Act Select / spawn falls so `obrrt2`
    starts cleanly on a controllable frame (avoiding 'Mario didn't stand still after booting')!"""
    h0 = pool.replay(0, prefix_pads)
    pool.load([0], [h0])
    probe_len = min(len(orig_seg), 450)
    Ip, _, _ = pool.wm_rollout([0], orig_seg[None, :probe_len].astype(np.uint32))
    pool.free([h0])
    Ip = Ip[0]
    ctrl = (Ip[:, CI_CTRL] == 1) & (Ip[:, CI_PMODE] == 0)
    cidx = np.nonzero(ctrl)[0]
    if len(cidx) == 0:
        return np.zeros(0, dtype=np.uint32)
    # Step 8 frames into the first controllable span so Mario has finished landing/spawn animation!
    t_boot = min(probe_len, int(cidx[0]) + 8)
    return orig_seg[:t_boot].copy()


def resolve_with_obrrt2(
    pool, prefix_pads: np.ndarray, lead_in: np.ndarray, cur_level: int, gspec: dict,
    is_hub: bool, budget_frames: int = 35_000_000, grace_frames: int = 12_000_000,
    wall_secs: int = 45, threads: int = 14, seed: int = 1, orig_len_cap: int = None,
    is_final: bool = False,
):
    """Run audited `target/release/obrrt2` from `prefix_pads + lead_in` targeting exact `gspec`."""
    obrrt2_bin = os.path.join(E.V2, "target/release/obrrt2")
    full_seed = np.concatenate([prefix_pads, lead_in]) if len(lead_in) else prefix_pads
    # Check actual level after lead_in (e.g. inside WF area 1 instead of act-select area 2!)
    h_chk = pool.replay(0, full_seed)
    pool.load([0], [h_chk])
    Ic, _, _ = pool.wm_rollout([0], np.zeros((1, 1), dtype=np.uint32))
    pool.free([h_chk])
    boot_lvl = int(Ic[0, 0, CI_LEVEL])

    with tempfile.TemporaryDirectory(prefix="fc-obrrt-") as td:
        seed_m64 = os.path.join(td, "seed.m64")
        out_dir = os.path.join(td, "out")
        E.write_movie(seed_m64, full_seed)

        env = dict(os.environ, **OBRRT_BASE_ENV)
        env["RAYON_NUM_THREADS"] = str(threads)
        env["OBRRT_MAX_FRAMES"] = str(int(budget_frames))
        if is_hub:
            env["OBRRT_STOP_EXIT_GRACE"] = str(int(grace_frames))
        else:
            # Don't stop early on a *different* star in the same course — let obrrt2 explore
            # all reachable stars in this course so it finds exact gspec['cs'] + Beat-optimizes it!
            env["OBRRT_EXIT_NOSTOP"] = "1"
        if boot_lvl in GEO_LEVELS or is_hub:
            env["OBRRT_GEO"] = "1"
        if is_hub and gspec["level"] in ALL_COURSES:
            skip = sorted(ALL_COURSES - {gspec["level"]})
            env["OBRRT_EXIT_SKIP"] = ",".join(str(x) for x in skip)
        if is_final:
            env["OBRRT_FINAL"] = "1"
            env.pop("OBRRT_EXIT_NOSTOP", None)
            env["OBRRT_STOP_EXIT_GRACE"] = str(int(grace_frames))

        cmd = ["nice", "-n", "5", obrrt2_bin, E.ROM, out_dir, str(seed), str(wall_secs), seed_m64]
        log_p = os.path.join(td, "run.log")
        t0 = time.time()
        rc = subprocess.run(cmd, env=env, stdout=open(log_p, "w"), stderr=subprocess.STDOUT).returncode
        dt = time.time() - t0
        sub_cap = (orig_len_cap - len(lead_in)) if orig_len_cap is not None else None
        sub_seg, sub_len = extract_obrrt2_best_exit(pool, out_dir, len(full_seed), gspec, orig_len_cap=sub_cap)
        frames_used = 0
        sp = os.path.join(out_dir, "summary.json")
        if os.path.exists(sp):
            try:
                frames_used = int(json.load(open(sp)).get("frames", 0))
            except Exception:
                pass
        if sub_seg is not None:
            full_seg = np.concatenate([lead_in, sub_seg]) if len(lead_in) else sub_seg
            return full_seg, len(full_seg), dict(rc=rc, secs=round(dt, 1), frames=frames_used)
        return None, -1, dict(rc=rc, secs=round(dt, 1), frames=frames_used)


def check_orig_seg(pool, prefix_pads: np.ndarray, orig_seg: np.ndarray, gspec: dict):
    """Check if `orig_seg` (plus optional A-mash cushion) satisfies exact `gspec` from `prefix_pads`."""
    h0 = pool.replay(0, prefix_pads)
    pool.load([0], [h0])
    test_p = np.concatenate([orig_seg, a_mash_cushion(36)])
    Iv, _, _ = pool.wm_rollout([0], test_p[None].astype(np.uint32))
    pool.free([h0])
    td = find_goal_frame(Iv[0], gspec)
    if td > 0:
        return test_p[:td].copy(), td
    return None, -1


def main():
    ap = argparse.ArgumentParser(description="ForwardCrush: Chronological Forward 120-Star Re-Solver & Optimizer")
    ap.add_argument("--movie", default=os.path.join(E.V2, "logs/campaign/t1/final.m64"))
    ap.add_argument("--segments", default=os.path.join(E.RUNS_DIR, "t1_segments.json"))
    ap.add_argument("--work-dir", default=os.path.join(E.RUNS_DIR, "forward_crush"))
    ap.add_argument("--wm", default=os.path.join(E.CKPT_DIR, "hyper_wm_m_blj.pt"))
    ap.add_argument("--combo", default=os.path.join(E.CKPT_DIR, "combo_proposer_v2.pt"))
    ap.add_argument("--start-seg", type=int, default=0)
    ap.add_argument("--max-segs", type=int, default=20, help="Process up to N segments in this invocation")
    ap.add_argument("--slog-thresh", type=int, default=1600, help="Run obrrt2 fast re-solver whenever orig_len >= this")
    ap.add_argument("--obrrt-secs", type=int, default=30, help="Wall-clock seconds per obrrt2 Beat/BNB re-solve")
    ap.add_argument("--obrrt-budget", type=float, default=25e6)
    ap.add_argument("--ww-secs", type=float, default=12.0, help="WarpWeave polish seconds per segment")
    ap.add_argument("--threads", type=int, default=14)
    ap.add_argument("--reset", action="store_true", help="Restart forward_crush state from seg 0")
    args = ap.parse_args()

    os.makedirs(args.work_dir, exist_ok=True)
    state_p = os.path.join(args.work_dir, "state.json")
    route_p = os.path.join(args.work_dir, "route.m64")

    meta = json.load(open(args.segments))
    segments = meta["segments"]
    orig_pads = E.read_movie(args.movie)

    if args.reset or not os.path.exists(state_p):
        s0_first = segments[0]["start"] + 1
        cur_pads = orig_pads[:s0_first].copy()
        E.write_movie(route_p, cur_pads)
        state = dict(
            next_seg=0, orig_pos=s0_first, cur_frames=len(cur_pads), orig_frames_so_far=s0_first,
            saved_total=0, history=[],
        )
        json.dump(state, open(state_p, "w"), indent=2)
    else:
        state = json.load(open(state_p))
        cur_pads = E.read_movie(route_p)

    ww = WarpWeaveV3(args.wm, args.combo, threads=args.threads)
    pool = ww.pool

    # Pre-compute reference gspec for each segment we'll touch by replaying t1 once up to end_seg!
    seg_from = max(args.start_seg, state["next_seg"])
    seg_to = min(len(segments), seg_from + args.max_segs)
    print(
        f"=== ForwardCrush: segs [{seg_from}..{seg_to - 1}] | cur={len(cur_pads)}f vs orig={state['orig_frames_so_far']}f "
        f"(saved so far: -{state['saved_total']}f = -{state['saved_total']/30.0:.1f}s) ===",
        flush=True,
    )

    with mlf.start_run("taswm-forward-crush", f"fc_seg{seg_from}_{seg_to - 1}", vars(args)):
        for sid in range(seg_from, seg_to):
            seg = segments[sid]
            s0 = seg["start"] + 1
            e1 = min(len(orig_pads), seg["end"] + 1)

            # 1) Append any inter-segment gap from orig_pads (e.g., short Castle re-entry between two WF stars)
            if s0 > state["orig_pos"]:
                gap = orig_pads[state["orig_pos"]:s0]
                cur_pads = np.concatenate([cur_pads, gap])
                state["orig_frames_so_far"] += len(gap)
                state["orig_pos"] = s0

            orig_seg = orig_pads[s0:e1]
            orig_len = len(orig_seg)

            # Compute exact target milestone `gspec` on baseline t1!
            h_orig = pool.replay(0, orig_pads[:s0])
            pool.load([0], [h_orig])
            I_o, _, _ = pool.wm_rollout([0], orig_seg[None].astype(np.uint32))
            pool.free([h_orig])
            is_hub = (seg["kind"] == "hub")
            gspec = make_goal_spec(I_o[0, -1], is_hub=is_hub)

            # Check current state at end of cur_pads
            h_cur = pool.replay(0, cur_pads)
            pool.load([0], [h_cur])
            I_c0, _, _ = pool.wm_rollout([0], np.zeros((1, 1), dtype=np.uint32))
            pool.free([h_cur])
            cur_lvl = int(I_c0[0, 0, CI_LEVEL])

            # 2) Test if t1's original segment still works from cur_pads
            best_seg, best_len = check_orig_seg(pool, cur_pads, orig_seg, gspec)
            orig_ok = (best_seg is not None)
            how = "orig_ok" if orig_ok else "ORIG_DESYNC"

            # 3) If orig_ok, run fast WarpWeave v3.1 polish (great on hubs & short-medium segments!)
            if orig_ok and args.ww_secs > 0:
                fake_full = np.concatenate([cur_pads, best_seg])
                fake_seg = dict(
                    seg, start=len(cur_pads) - 1, end=len(fake_full) - 1, len=len(best_seg),
                )
                ww_seg, _, ww_sv, _ = ww.optimize_segment(fake_full, fake_seg, max_iters=45, max_secs=args.ww_secs)
                if ww_sv > 0 and len(ww_seg) < best_len:
                    # Double check exact gspec!
                    chk_s, chk_l = check_orig_seg(pool, cur_pads, ww_seg, gspec)
                    if chk_s is not None and chk_l < best_len:
                        best_seg, best_len = chk_s, chk_l
                        how = f"warpweave(-{orig_len - best_len}f)"

            # 4) Run audited `obrrt2` Beat+BNB+Regret+RRT* re-solver whenever:
            #    (a) orig segment DESYNCED (must re-solve!), OR
            #    (b) segment is a slog (>= slog_thresh frames!) -> can chop 2x-10x off wandering slogs!
            need_obrrt = (not orig_ok) or (best_len >= args.slog_thresh)
            ob_info = {}
            if need_obrrt:
                # If orig_ok failed, allow larger budget & no upper length cap so it cleanly re-solves!
                cap = best_len if orig_ok else None
                bud = args.obrrt_budget * (2.0 if not orig_ok else 1.0)
                wsec = args.obrrt_secs * (2 if not orig_ok else 1)
                # Ensure Mario is grounded/in-control before starting obrrt2 (act-select/transition lead-in!)
                # Wait: obrrt2 handles act-select & level transitions cleanly via OBRRT_FAST_MODAL=1!
                lead_in = find_boot_lead_in(pool, cur_pads, orig_seg)
                ob_seg, ob_len, ob_info = resolve_with_obrrt2(
                    pool, cur_pads, lead_in, cur_lvl, gspec, is_hub=is_hub,
                    budget_frames=int(bud), grace_frames=int(bud * 0.35),
                    wall_secs=wsec, threads=args.threads, seed=sid + 101,
                    orig_len_cap=cap, is_final=(sid == len(segments) - 1),
                )
                if ob_seg is not None and (best_seg is None or ob_len < best_len):
                    best_seg, best_len = ob_seg, ob_len
                    how = f"obrrt2_beat({ob_info['secs']}s,{ob_info['frames']/1e6:.1f}Mf)"

            # Fallback: if orig_desynced and obrrt2 didn't solve in 1st try, try wf=1..28 phase align on orig_seg!
            if best_seg is None:
                for wf in range(1, 29):
                    pad_try = np.concatenate([np.zeros(wf, dtype=np.uint32), orig_seg])
                    chk_s, chk_l = check_orig_seg(pool, cur_pads, pad_try, gspec)
                    if chk_s is not None:
                        best_seg, best_len = chk_s, chk_l
                        how = f"phase_align(+{wf}f)"
                        break

            if best_seg is None:
                print(f"  [seg {sid:3d} {seg['name']:9s}->{seg['end_name']:9s}] BLOCKED (desync + obrrt2 unresolved); stopping cleanly at seg {sid}!", flush=True)
                break

            sv = orig_len - best_len
            cur_pads = np.concatenate([cur_pads, best_seg])
            state["next_seg"] = sid + 1
            state["orig_pos"] = e1
            state["cur_frames"] = len(cur_pads)
            state["orig_frames_so_far"] += orig_len
            state["saved_total"] = state["orig_frames_so_far"] - len(cur_pads)
            rec = dict(
                seg_id=sid, name=f"{seg['name']}->{seg['end_name']}", kind=seg["kind"],
                orig_len=orig_len, new_len=best_len, saved=sv, how=how,
                cum_orig=state["orig_frames_so_far"], cum_new=len(cur_pads),
                cum_saved=state["saved_total"],
            )
            state["history"].append(rec)
            E.write_movie(route_p, cur_pads)
            json.dump(state, open(state_p + ".tmp", "w"), indent=2)
            os.replace(state_p + ".tmp", state_p)

            pct = 100.0 * state["saved_total"] / max(1, state["orig_frames_so_far"])
            print(
                f"  [seg {sid:3d} {seg['name']:9s}->{seg['end_name']:9s} {seg['kind']:6s}] "
                f"{orig_len:5d} -> {best_len:5d} (sv={sv:+5d}f | {how}) || "
                f"CUM: {state['orig_frames_so_far']} -> {len(cur_pads)} (-{state['saved_total']}f = -{state['saved_total']/30.0:.1f}s, -{pct:.1f}%!)",
                flush=True,
            )
            mlf.log_metrics(dict(
                seg_orig=orig_len, seg_new=best_len, seg_saved=sv,
                cum_orig=state["orig_frames_so_far"], cum_new=len(cur_pads),
                cum_saved_frames=state["saved_total"], cum_saved_secs=state["saved_total"] / 30.0,
                cum_reduction_pct=pct,
            ), step=sid)

    print(
        f"\n=== ForwardCrush Batch DONE: segs 0..{state['next_seg']-1} | "
        f"{state['orig_frames_so_far']} -> {len(cur_pads)}f "
        f"(SAVED -{state['saved_total']}f = -{state['saved_total']/30.0:.1f}s = -{100.0*state['saved_total']/max(1,state['orig_frames_so_far']):.1f}%!) ===",
        flush=True,
    )


if __name__ == "__main__":
    main()
