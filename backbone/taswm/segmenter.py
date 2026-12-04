"""Segment any verified power-on .m64 movie (e.g. t1/final.m64) into atomic hub/course segments
and high-slack controllable windows for WarpWeave & RiftRRT.

Runs builds/tools/tasplay ONCE (~15s for 726k frames) and caches compact JSON + NPZ metadata.
"""
import argparse
import csv
import json
import os
import subprocess
import tempfile
import time
import numpy as np
import env as E

HUB = {6, 16, 26}
LV_NAME = {
    4: "BBH", 5: "CCM", 6: "Castle", 7: "HMC", 8: "SSL", 9: "BoB", 10: "SL",
    11: "WDW", 12: "JRB", 13: "THI", 14: "TTC", 15: "RR", 16: "Grounds",
    17: "BitDW", 18: "VCutM", 19: "BitFS", 20: "SA", 21: "BitS", 22: "LLL",
    23: "DDD", 24: "WF", 25: "Ending", 26: "Courtyard", 27: "PSS", 28: "CotMC",
    29: "TotWC", 30: "B1", 31: "WMotR", 33: "B2", 34: "B3", 36: "TTM",
}


def segment_movie(m64_path: str, out_json: str, out_npz: str = None):
    t0 = time.time()
    tasplay = os.path.join(E.V2, "builds/tools/tasplay")
    with tempfile.TemporaryDirectory(prefix="taswm-seg-") as td:
        csv_path = os.path.join(td, "trace.csv")
        subprocess.run(
            ["nice", "-n", "10", tasplay, E.ROM, m64_path, csv_path],
            check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        frames, levels, areas, stars, keys, ctrl, pmode = [], [], [], [], [], [], []
        xs, ys, zs = [], [], []
        star_flags, save_flags = [], []
        with open(csv_path) as fh:
            for r in csv.DictReader(fh):
                frames.append(int(r["frame"]))
                levels.append(int(r["level"]))
                areas.append(int(r["area"]))
                stars.append(int(r["stars"]))
                keys.append(int(r["keys"]))
                ctrl.append(1 if r["controllable"] == "1" else 0)
                pmode.append(int(r["play_mode"]))
                xs.append(float(r["x"]))
                ys.append(float(r["y"]))
                zs.append(float(r["z"]))
                star_flags.append(r.get("star_flags", ""))
                save_flags.append(int(r.get("save_flags", "0"), 16))

    N = len(frames)
    levels_a = np.array(levels, dtype=np.int16)
    areas_a = np.array(areas, dtype=np.int8)
    stars_a = np.array(stars, dtype=np.int16)
    keys_a = np.array(keys, dtype=np.int8)
    ctrl_a = np.array(ctrl, dtype=np.uint8)
    pmode_a = np.array(pmode, dtype=np.int8)
    pos_a = np.stack([xs, ys, zs], axis=-1).astype(np.float32)

    if out_npz:
        np.savez_compressed(
            out_npz,
            level=levels_a, area=areas_a, stars=stars_a, keys=keys_a,
            ctrl=ctrl_a, pmode=pmode_a, pos=pos_a,
            save_flags=np.array(save_flags, dtype=np.uint32),
        )

    # Partition into segments at every Hub <-> Course level transition (and start/end of movie)
    segs = []
    cur_start = 0
    in_hub = levels[0] in HUB
    cur_lvl = levels[0]

    def close_seg(s_idx, e_idx):
        if e_idx - s_idx < 30:
            return
        # Find controllable spans inside [s_idx, e_idx)
        c_mask = (ctrl_a[s_idx:e_idx] == 1) & (pmode_a[s_idx:e_idx] == 0)
        c_frames = int(c_mask.sum())
        if c_frames < 20:
            return
        # Compute straight-line vs path length efficiency to rank fat/slow segments!
        p_seg = pos_a[s_idx:e_idx]
        step_d = np.linalg.norm(np.diff(p_seg, axis=0), axis=-1)
        active_d = step_d[c_mask[:-1]]
        mean_spd = float(active_d.mean()) if len(active_d) else 0.0
        slow_frames = int((active_d < 22.0).sum())  # Mario running is ~32 u/f, LJ/dive ~45-55 u/f!
        # Find contiguous controllable spans >= 40 frames
        spans = []
        run_s = None
        for i in range(e_idx - s_idx):
            ok = bool(c_mask[i]) and (i == 0 or levels_a[s_idx + i] == levels_a[s_idx + i - 1])
            if ok and run_s is None:
                run_s = s_idx + i
            elif not ok and run_s is not None:
                if (s_idx + i) - run_s >= 40:
                    spans.append([int(run_s), int(s_idx + i)])
                run_s = None
        if run_s is not None and e_idx - run_s >= 40:
            spans.append([int(run_s), int(e_idx)])

        # Slack score = estimated saveable frames (slow frames + excess over 36 u/f pace)
        slack_est = round(slow_frames * 0.45 + max(0.0, c_frames - float(active_d.sum()) / 38.0) * 0.5, 1)
        segs.append(dict(
            id=len(segs),
            start=int(s_idx),
            end=int(e_idx),
            len=int(e_idx - s_idx),
            ctrl_frames=c_frames,
            slow_frames=slow_frames,
            mean_spd=round(mean_spd, 2),
            slack_est=slack_est,
            kind="hub" if levels[s_idx] in HUB else "course",
            level=int(levels[s_idx]),
            name=LV_NAME.get(int(levels[s_idx]), str(levels[s_idx])),
            end_level=int(levels[e_idx - 1]),
            end_name=LV_NAME.get(int(levels[e_idx - 1]), str(levels[e_idx - 1])),
            stars_start=int(stars[s_idx]),
            stars_end=int(stars[e_idx - 1]),
            d_stars=int(stars[e_idx - 1] - stars[s_idx]),
            keys_start=int(keys[s_idx]),
            keys_end=int(keys[e_idx - 1]),
            star_flags_end=star_flags[e_idx - 1],
            save_flags_end=int(save_flags[e_idx - 1]),
            spans=spans,
        ))

    for i in range(1, N):
        lv = levels[i]
        is_h = lv in HUB
        # Split whenever switching between HUB and non-HUB, or when stars/keys increment inside HUB
        boundary = (is_h != in_hub) or (is_h and (stars[i] > stars[i - 1] or keys[i] > keys[i - 1]))
        if boundary:
            close_seg(cur_start, i)
            cur_start = i
            in_hub = is_h
            cur_lvl = lv
    close_seg(cur_start, N)

    meta = dict(
        movie=m64_path,
        total_frames=N,
        final_stars=int(stars[-1]),
        final_keys=int(keys[-1]),
        n_segments=len(segs),
        total_ctrl_frames=int(sum(s["ctrl_frames"] for s in segs)),
        total_slack_est=round(sum(s["slack_est"] for s in segs), 1),
        segments=segs,
    )
    os.makedirs(os.path.dirname(os.path.abspath(out_json)), exist_ok=True)
    json.dump(meta, open(out_json, "w"), indent=1)
    top5 = sorted(segs, key=lambda x: -x["slack_est"])[:8]
    print(
        f"[segmenter] {m64_path}: {N} frames, {meta['final_stars']} stars, {len(segs)} segments, "
        f"ctrl={meta['total_ctrl_frames']}f, est_slack={meta['total_slack_est']:.0f}f ({time.time()-t0:.1f}s)",
        flush=True,
    )
    for s in top5:
        print(
            f"  seg {s['id']:3d}: {s['name']:10s}->{s['end_name']:10s} [{s['start']:6d}..{s['end']:6d}] "
            f"len={s['len']:5d} ctrl={s['ctrl_frames']:5d} spd={s['mean_spd']:4.1f} slack~{s['slack_est']:6.0f}f dS={s['d_stars']}",
            flush=True,
        )
    return meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--movie", default=os.path.join(E.V2, "logs/campaign/t1/final.m64"))
    ap.add_argument("--out", default=os.path.join(E.RUNS_DIR, "t1_segments.json"))
    ap.add_argument("--npz", default=os.path.join(E.RUNS_DIR, "t1_trace.npz"))
    args = ap.parse_args()
    segment_movie(args.movie, args.out, args.npz)


if __name__ == "__main__":
    main()
