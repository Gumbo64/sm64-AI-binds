"""Audit Bucketing Schemes Against ALL Human-Made WR TAS References (Non-Reentry / No-False-Loop Invariant).

Tests the user's exact bucketing invariant:
- Consecutive frames staying in the same bucket (e.g., frames 0..10 in bucket A) are ALLOWED (just coarse density /
  longer horizon tradeoff).
- Leaving bucket A -> B -> ... -> A (re-entering an already-left bucket!) is a FALSE LOOP (two distinct gameplay phases
  collided in the same bucket, so scattershot would discard the later state as "slower"!).

Evaluates 10 bucketing schemes across all US WR TASes in `ref/tas/` (full 120-star 2012/2026/rikku, 70-star, and all 15
IL WR TASes), reports false-loop rates, bucket density (buckets/leg, mean dwell frames), worst failure modes, and logs
to MLflow `taswm-bucket-audit`.
"""
import collections
import glob
import json
import os
import time
import numpy as np

import env as E
import mlf
from warpweave import (
    CI_ACTION, CI_AREA, CI_CTRL, CI_KEYS, CI_LEVEL, CI_PMODE, CI_STARS, CI_YAW,
    CF_PX, CF_PY, CF_PZ, CF_VX, CF_VZ, CF_FWD,
)
from warpweave_v3 import MonotonicBackboneFrontier

CI_COINS = E.ci("coins")
CI_RED = E.ci("red_coins")
CI_HOLD = E.ci("holding")
CI_HSLOT = E.ci("held_slot")
CI_WIP = E.ci("wip")
CI_SFLAGS = E.ci("save_flags")
CI_MFLAGS = E.ci("mario_flags")
CI_LVCHG = E.ci("level_changes")
CI_HEALTH = E.ci("health")


def rle_reentry_stats(keys: list):
    """Collapse consecutive equal keys (dwell is OK!); count re-entries into previously-left buckets."""
    if not keys:
        return dict(frames=0, runs=0, unique=0, reentries=0, mean_dwell=0.0, reentry_examples=[])
    runs = []
    run_starts = []
    prev = object()
    for idx, k in enumerate(keys):
        if k != prev:
            runs.append(k)
            run_starts.append(idx)
            prev = k
    seen = {}
    reentries = 0
    examples = []
    for ri, k in enumerate(runs):
        if k in seen:
            reentries += 1
            if len(examples) < 5:
                examples.append((seen[k], run_starts[ri], k))
        else:
            seen[k] = run_starts[ri]
    return dict(
        frames=len(keys),
        runs=len(runs),
        unique=len(seen),
        reentries=reentries,
        mean_dwell=len(keys) / max(1, len(runs)),
        reentry_examples=examples,
    )


def segment_movie(I: np.ndarray, min_ctrl: int = 40):
    """Split a replayed TAS into individual per-level gameplay legs (controllable frames only)."""
    lvls = I[:, CI_LEVEL]
    ctrl = (I[:, CI_CTRL] == 1) & (I[:, CI_PMODE] == 0)
    chg = np.nonzero(lvls[1:] != lvls[:-1])[0] + 1
    bounds = [0] + [int(c) for c in chg] + [len(I)]
    legs = []
    for a, b in zip(bounds[:-1], bounds[1:]):
        c_idx = np.nonzero(ctrl[a:b])[0] + a
        if len(c_idx) >= min_ctrl and int(lvls[a]) not in (0, 1, 2):
            legs.append((a, b, int(lvls[a]), c_idx))
    return legs


def make_schemes(I: np.ndarray, F: np.ndarray, a: int, b: int, c_idx: np.ndarray):
    """Compute bucket key sequences over controllable frames `c_idx` of leg [a:b] for 10 schemes."""
    px = F[c_idx, CF_PX]
    py = F[c_idx, CF_PY]
    pz = F[c_idx, CF_PZ]
    vx = F[c_idx, CF_VX]
    vz = F[c_idx, CF_VZ]
    hspd = np.hypot(vx, vz)
    fv = F[c_idx, CF_FWD]

    lv = I[c_idx, CI_LEVEL]
    ar = I[c_idx, CI_AREA]
    st = I[c_idx, CI_STARS]
    ky = I[c_idx, CI_KEYS]
    cn = I[c_idx, CI_COINS]
    rc = I[c_idx, CI_RED]
    hd = (I[c_idx, CI_HOLD] > 0).astype(np.int32)
    hs = I[c_idx, CI_HSLOT]
    wp = I[c_idx, CI_WIP]
    sf = I[c_idx, CI_SFLAGS]
    mf = (I[c_idx, CI_MFLAGS] & 0x1E)  # cap flags (wing/metal/vanish/on-head)
    lc = I[c_idx, CI_LVCHG]
    yw = I[c_idx, CI_YAW]
    act = I[c_idx, CI_ACTION]
    yaw_oct = ((yw.astype(np.int32) + 0x1000) % 0x10000) // 0x2000
    yaw_quad = ((yw.astype(np.int32) + 0x2000) % 0x10000) // 0x4000
    air = ((act & 0x00000800) != 0).astype(np.int32)
    # Count non-controllable transitions crossed so far in this leg (doors, dialogs, cannons, star-dances!)
    ctrl_full = ((I[a:b, CI_CTRL] == 1) & (I[a:b, CI_PMODE] == 0)).astype(np.int32)
    trans_full = np.cumsum(np.concatenate([[0], (ctrl_full[1:] == 1) & (ctrl_full[:-1] == 0)]))
    tr = trans_full[c_idx - a]

    # Build monotonic backbone projections (for WarpWeave-style directional schemes)
    ref_pos = np.stack([F[a:b, CF_PX], F[a:b, CF_PY], F[a:b, CF_PZ]], -1)
    ref_ctrl = (I[a:b, CI_CTRL] == 1) & (I[a:b, CI_PMODE] == 0)
    fr100 = MonotonicBackboneFrontier(ref_pos, ref_ctrl, h_bin=180.0, step_u=95.0, max_dt=18)
    fr250 = MonotonicBackboneFrontier(ref_pos, ref_ctrl, h_bin=220.0, step_u=250.0, max_dt=35)
    fr400 = MonotonicBackboneFrontier(ref_pos, ref_ctrl, h_bin=260.0, step_u=400.0, max_dt=55)

    # Project each controllable frame sequentially with monotonic local window (exactly as WarpWeave does!)
    def proj_backbone(fr, win=16):
        pis = []
        cur = 0
        pos_c = np.stack([px, py, pz], -1)
        for i in range(len(c_idx)):
            pi_arr, _, _ = fr.project_local(pos_c[i:i + 1], max(0, cur - 1), cur + win)
            cur = int(pi_arr[0])
            pis.append(cur)
        return pis

    pi100 = proj_backbone(fr100, 16)
    pi250 = proj_backbone(fr250, 10)
    pi400 = proj_backbone(fr400, 8)

    N = len(c_idx)
    out = {}
    out["1_spatial_200"] = [
        (int(lv[i]), int(ar[i]), int(px[i] // 200), int(py[i] // 150), int(pz[i] // 200))
        for i in range(N)
    ]
    out["2_spatial_400"] = [
        (int(lv[i]), int(ar[i]), int(px[i] // 400), int(py[i] // 250), int(pz[i] // 400))
        for i in range(N)
    ]
    out["3_prog_spatial_200"] = [
        (int(lv[i]), int(ar[i]), int(st[i]), int(ky[i]), int(rc[i]), int(cn[i]), int(hd[i]),
         int(px[i] // 200), int(py[i] // 150), int(pz[i] // 200))
        for i in range(N)
    ]
    out["4_prog_spatial_400"] = [
        (int(lv[i]), int(ar[i]), int(st[i]), int(ky[i]), int(rc[i]), int(cn[i]), int(hd[i]),
         int(px[i] // 400), int(py[i] // 250), int(pz[i] // 400))
        for i in range(N)
    ]
    out["5_obrrt2_cell_200"] = [
        (int(lv[i]), int(ar[i]), int(st[i]), int(ky[i]), int(cn[i]), int(rc[i]), int(wp[i]),
         int(sf[i]), int(hd[i]), int(hs[i]), int(px[i] // 200), int(py[i] // 200), int(pz[i] // 200))
        for i in range(N)
    ]
    out["6_obrrt2_motion_200"] = [
        (int(lv[i]), int(ar[i]), int(st[i]), int(ky[i]), int(cn[i]), int(rc[i]), int(wp[i]),
         int(sf[i]), int(hd[i]), int(hs[i]), int(hspd[i] // 16), int(yaw_oct[i]),
         int(px[i] // 200), int(py[i] // 200), int(pz[i] // 200))
        for i in range(N)
    ]
    out["7_coarse_ctx_400_trans"] = [
        (int(lv[i]), int(ar[i]), int(st[i]), int(ky[i]), int(cn[i]), int(rc[i]), int(wp[i]),
         int(sf[i]), int(mf[i]), int(hd[i]), int(hs[i]), int(tr[i]), int(yaw_quad[i]),
         int(px[i] // 400), int(py[i] // 250), int(pz[i] // 400))
        for i in range(N)
    ]
    out["8_ww_old_pi_div2"] = [
        (int(pi100[i] // 2), int(py[i] // 180), int(lv[i]), int(ar[i]), int(hd[i]), int(rc[i]), int(st[i]), int(ky[i]))
        for i in range(N)
    ]
    out["9_ww_fixed_pi100"] = [
        (int(pi100[i]), int(py[i] // 180), int(lv[i]), int(ar[i]), int(hd[i]), int(rc[i]), int(st[i]), int(ky[i]))
        for i in range(N)
    ]
    out["10_ww_coarse_pi250_tr"] = [
        (int(pi250[i]), int(tr[i]), int(lv[i]), int(ar[i]), int(hd[i]), int(rc[i]), int(st[i]), int(ky[i]))
        for i in range(N)
    ]
    out["11_ww_coarse_pi400_tr"] = [
        (int(pi400[i]), int(tr[i]), int(lv[i]), int(ar[i]), int(hd[i]), int(rc[i]), int(st[i]), int(ky[i]))
        for i in range(N)
    ]
    return out


def main():
    t0 = time.time()
    tas_dir = os.path.join(E.V2, "ref/tas")
    # All US TASes (exclude J-version full-1key-J which needs JP ROM)
    movies = sorted(p for p in glob.glob(os.path.join(tas_dir, "*.m64")) if "-J." not in os.path.basename(p))
    pool = E.make_pool(2, threads=4)

    agg = collections.defaultdict(lambda: dict(
        legs=0, loop_legs=0, frames=0, runs=0, unique=0, reentries=0,
        worst_legs=[],
    ))
    movie_summary = []

    print(f"=== Auditing Bucketing Non-Reentry Invariant Across {len(movies)} Human WR TASes ===", flush=True)
    for mp in movies:
        name = os.path.basename(mp)
        pads = E.read_movie(mp)
        # Replay up to 160,000 frames (covers full 120-star 2026/2012/70-star and ALL ILs completely!)
        T = min(len(pads), 160_000)
        pool.reset([0])
        I, F, _ = pool.wm_rollout([0], pads[None, :T].astype(np.uint32))
        I, F = I[0], F[0]
        legs = segment_movie(I, min_ctrl=40)
        max_stars = int(I[:, CI_STARS].max())
        movie_summary.append(dict(movie=name, frames=T, max_stars=max_stars, legs=len(legs)))
        print(f"  {name:32s}: {T:6d}f, max_stars={max_stars:3d}, {len(legs):3d} gameplay legs", flush=True)
        for li, (a, b, lv, c_idx) in enumerate(legs):
            schemes = make_schemes(I, F, a, b, c_idx)
            for sname, keys in schemes.items():
                st = rle_reentry_stats(keys)
                d = agg[sname]
                d["legs"] += 1
                if st["reentries"] > 0:
                    d["loop_legs"] += 1
                    d["worst_legs"].append((st["reentries"], st["reentries"] / max(1, st["runs"]), name, li, lv, len(c_idx)))
                d["frames"] += st["frames"]
                d["runs"] += st["runs"]
                d["unique"] += st["unique"]
                d["reentries"] += st["reentries"]

    print(f"\n=== SUMMARY ACROSS ALL {agg['1_spatial_200']['legs']} HUMAN WR TAS LEGS ({agg['1_spatial_200']['frames']:,} controllable frames) ===")
    print(f"{'Scheme':26s} {'LoopLegs%':>9s} {'Reent/Run%':>10s} {'Reentries':>10s} {'Uniq/Leg':>9s} {'Dwell(f)':>9s}")
    report = {}
    for sname in sorted(agg.keys(), key=lambda x: int(x.split("_")[0])):
        d = agg[sname]
        ll_pct = 100.0 * d["loop_legs"] / max(1, d["legs"])
        rr_pct = 100.0 * d["reentries"] / max(1, d["runs"])
        u_leg = d["unique"] / max(1, d["legs"])
        dwell = d["frames"] / max(1, d["runs"])
        print(f"{sname:26s} {ll_pct:8.2f}% {rr_pct:9.2f}% {d['reentries']:10d} {u_leg:9.1f} {dwell:9.2f}")
        worst = sorted(d["worst_legs"], key=lambda x: -x[0])[:5]
        report[sname] = dict(
            legs=d["legs"], loop_legs=d["loop_legs"], loop_legs_pct=round(ll_pct, 2),
            reentries=d["reentries"], runs=d["runs"], reentry_rate_pct=round(rr_pct, 2),
            unique_per_leg=round(u_leg, 1), mean_dwell_f=round(dwell, 2),
            worst_legs=[dict(reentries=w[0], rate=round(w[1]*100, 1), movie=w[2], leg=w[3], level=w[4], ctrl_f=w[5]) for w in worst],
        )

    print("\n--- TOP FALSE-LOOP FAILURE MODES (for key schemes) ---")
    for sname in ("1_spatial_200", "5_obrrt2_cell_200", "7_coarse_ctx_400_trans", "8_ww_old_pi_div2", "9_ww_fixed_pi100", "10_ww_coarse_pi250_tr"):
        print(f"  {sname}:")
        for w in report[sname]["worst_legs"][:3]:
            print(f"    {w['movie']} leg={w['leg']} L{w['level']} ({w['ctrl_f']}f): {w['reentries']} reentries ({w['rate']}%)")

    out_p = os.path.join(E.RUNS_DIR, "bucket_audit_report.json")
    json.dump(dict(movies=movie_summary, schemes=report), open(out_p, "w"), indent=2)
    with mlf.start_run("taswm-bucket-audit", f"human_wr_tas_bucket_audit_{len(movies)}movies", dict(movies=len(movies))):
        for sname, r in report.items():
            mlf.log_metrics({
                f"{sname}_loop_legs_pct": r["loop_legs_pct"],
                f"{sname}_reentry_pct": r["reentry_rate_pct"],
                f"{sname}_uniq_per_leg": r["unique_per_leg"],
                f"{sname}_dwell_f": r["mean_dwell_f"],
            })
        mlf.log_artifact(out_p)
    print(f"\n[audit_buckets] DONE in {time.time()-t0:.1f}s -> {out_p}", flush=True)


if __name__ == "__main__":
    main()
