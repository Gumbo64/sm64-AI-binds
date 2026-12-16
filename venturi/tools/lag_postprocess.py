#!/usr/bin/env python3
"""Camera-only real-N64 lag-reduction post-processor (`venturi_cli.py lag-post`).

For a laggy visit (ranked by `vi_scorer.py`, `lag_vis = dur_vis - 2*dur_frames > 0`)
this tries CAMERA-ONLY variations -- OR-ing one camera button (`C-Left`, `C-Right`,
`C-Down`, `C-Up`, `R`) into an existing input frame (frame count unchanged) -- and
re-derives every later camera-relative stick in the visit with
`convert_camera_mode.convert_stream` (deterministic exact stick inverse), so Mario's
world path, star grab and exit RNG/gt stay BIT-EXACT.  A candidate is kept ONLY if:

  1. WASM: the visit end state matches the reference (`end_dp == 0`, rng, gt, stars, coins, cf);
  2. WASM Frame-0 replay of the whole spliced movie reaches the same final star count
     (and same final rng/gt) as the input movie;
  3. Real N64 (`libmupen64plus`, +1f neutral boot, fresh EEPROM): the visit's
     `dur_vis` is STRICTLY lower than the incumbent's.

No search engine, no RAM edits: candidates are a fixed small grid (`--points` x 5 buttons).

Usage:
  lag_postprocess.py --in M.m64 --rom us --visit V098 --out O.m64 [--vi-json vi.json]
  lag_postprocess.py --in M.m64 --rom us --all-laggy --top 3 --vi-json vi.json --out O.m64
  lag_postprocess.py self-test          # fast smoke (V098, 1 point x 2 buttons, WASM + VI on truncated movie)
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

THIS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(THIS_DIR))
sys.path.insert(0, str(THIS_DIR / "jp_port"))
sys.path.insert(0, str(THIS_DIR / "gpu_matrix"))


from venturi_lib.commands import ConsistentValue

import vi_scorer  # noqa: E402

# v87: same-camera-mode lag post-processing must keep the reference's OWN C-left/right/down/up presses
# verbatim ("preserve"); the converter's cf-conversion default "smart" strips them, so the camera never
# re-converges with the reference after a tap and every DDD V029 candidate died at end_dp=1265.155.
CONV_CAM_BUTTONS = os.environ.get("LAGPOST_CAM_BUTTONS", "preserve")
CAM_BUTTONS = {"C_LEFT": 0x0002, "C_RIGHT": 0x0001, "C_DOWN": 0x0004, "C_UP": 0x0008, "R": 0x0010}


def _save_m64(path: str, hdr: bytes, pads) -> None:
    body = b"".join(struct.pack(">Hbb", p.button, p.stick_x, p.stick_y) for p in pads)
    h = bytearray(hdr[:1024])
    struct.pack_into("<I", h, 0x18, len(pads))  # input frame count
    Path(path).write_bytes(bytes(h) + body)


def _end_key(s: Dict[str, Any]) -> Tuple:
    return (s["rng"], s["gt"], s["stars"], s["coins"], s["level"], s["area"], tuple(round(x, 3) for x in s["pos"]))


HUB_LEVELS = (6, 16, 26)


def _strict_key(s: Dict[str, Any]) -> Tuple:
    """v87 --allow-hub: pos/vel BIT-EXACT (no rounding) + rng/gt/stars/coins/level/area/cf."""
    return (s["rng"], s["gt"], s["stars"], s["coins"], s["level"], s["area"], s["cf"],
            tuple(s["pos"]), tuple(s["vel"]))


def wasm_candidates(m64: str, rom: str, visit: Dict[str, Any], points: int, buttons: List[str],
                    verbose: bool = False, require_path_exact: bool = False,
                    force_points: Optional[List[int]] = None, allow_hub: bool = False) -> List[Dict[str, Any]]:
    """Generate bit-exact camera-only variants of one visit (WASM).

    `force_points`, when given, replaces the evenly-spaced auto injection frames with explicit
    in-visit injection frames (used by hotspot targeting of real N64 lag clusters).

    `allow_hub` (v87): also allow injection in the castle hub (levels 6/16/26) BEFORE
    `course_entry_f` (t >= start_frame + 5).  Conversion then runs from t through `end_frame`
    and a candidate is `exact` ONLY if pos/vel/rng/gt/stars/coins/cf are bit-exact BOTH at
    `course_entry_f` (entry RNG preserved) AND at visit end."""
    import jp_core as jc
    import convert_camera_mode as ccm
    from sm64_binds import GamePad, SM64GameGenerator
    lay = ccm.ROM_LAYOUT[rom]
    hdr, pads = jc.load_m64(m64)
    entry_f = int(visit.get("course_entry_f") or visit["start_frame"])
    f0 = int(visit["start_frame"]) + 5 if allow_hub else entry_f
    f0 = min(f0, entry_f)
    f1 = int(visit["end_frame"])
    gen = SM64GameGenerator.from_file(lay["rom_path"])
    g = gen.create_game()
    st = jc.FastState(g, lay["addr"])
    for f in range(f0):
        g.step_game(pads[f])
    inv = ccm.ExactStickInverter(g, rom=rom)
    # Reference trace of the whole course part of the visit (one pass), with snapshots at injection points.
    span = f1 - f0
    if force_points is not None:
        pts = sorted({t for t in force_points if f0 + 1 <= t <= f1 - 2})
    else:
        pts = sorted({f0 + 30 + (span - 60) * (k + 1) // (points + 1) for k in range(points)}) if span > 120 else []
    snaps: Dict[int, Any] = {}
    trace: List[Dict[str, Any]] = []
    for f in range(f0, f1):
        pre = ccm.read_state(g, st, rom)
        if f in pts:
            if ccm._is_cutscene_or_menu(pre, pre) or (pre["level"] in HUB_LEVELS and not allow_hub):
                pts.append(f + 15) if f + 15 < f1 - 30 else None  # slide past cutscenes/hub
            else:
                snaps[f] = ccm._save_snap(g)
        p = pads[f]
        g.step_game(p)
        trace.append({"f": f, "pad": p, "pre": pre, "post": ccm.read_state(g, st, rom)})
    ref_end = trace[-1]["post"]
    out: List[Dict[str, Any]] = []
    for t, snap in sorted(snaps.items()):
        for bname in buttons:
            ccm._load_snap(g, snap)
            p = pads[t]
            mod = GamePad(p.button | CAM_BUTTONS[bname], p.stick_x, p.stick_y)
            if mod.button == p.button:
                continue
            g.step_game(mod)
            sub = trace[t - f0 + 1:]
            conv, stats = ccm.convert_stream(g, st, inv, sub, rom=rom, verbose=False, cam_buttons=CONV_CAM_BUTTONS)
            end = ccm.read_state(g, st, rom)
            exact = (_end_key(end) == _end_key(ref_end)) and (end["cf"] == ref_end["cf"])
            entry_ok = None
            if allow_hub and exact:
                exact = _strict_key(end) == _strict_key(ref_end)
                if exact and t < entry_f:
                    # replay the candidate to course_entry_f and compare the entry state bit-exact
                    ccm._load_snap(g, snap)
                    allp = [mod] + conv
                    for k in range(entry_f - t):
                        g.step_game(allp[k])
                    ent = ccm.read_state(g, st, rom)
                    entry_ok = _strict_key(ent) == _strict_key(trace[entry_f - f0]["pre"])
                    exact = exact and entry_ok
            changed = sum(1 for a, b in zip(conv, pads[t + 1:f1]) if (a.button, a.stick_x, a.stick_y) != (b.button, b.stick_x, b.stick_y))
            cand = {"t": t, "button": bname, "exact": exact and (stats["max_dp"] == 0.0 or not require_path_exact),
                    "path_exact": stats["max_dp"] == 0.0, "end_dp": stats["end_dp"], "max_dp": stats["max_dp"],
                    "changed_frames": changed + 1, "pads": [mod] + conv, "entry_ok": entry_ok}
            if verbose:
                print(f"  [cand] t={t} +{bname:7s} exact={cand['exact']} entry_ok={entry_ok} path_exact={cand['path_exact']} end_dp={stats['end_dp']} max_dp={stats['max_dp']} changed={changed + 1}", flush=True)
            out.append(cand)
    return out


def wasm_candidates_multi(m64: str, rom: str, visit: Dict[str, Any], t: int, bname: str, n_taps: int,
                         tmpdir: str, verbose: bool = False) -> Optional[Dict[str, Any]]:
    """Camera-turn multi-tap: inject `n_taps` presses of `bname` at frames t, t+2, t+4, ... (release frames
    between presses), re-inverting sticks after EACH press (deterministic recursion on `wasm_candidates`),
    preserving bit-exact Mario path + visit end (rng/gt/stars/coins/pos/vel/cf).  Returns a `wasm_candidates`
    -style candidate `{t, button, pads (for t..f1-1), ...}` or None if not bit-exact."""
    import jp_core as jc
    if bname not in ("C_LEFT", "C_RIGHT"):
        raise ValueError("multi-tap only for C_LEFT / C_RIGHT")
    f1 = int(visit["end_frame"])
    cur = m64
    last_cand: Optional[Dict[str, Any]] = None
    for k in range(1, n_taps + 1):
        inj_t = t + 2 * (k - 1)
        if inj_t + 1 >= f1:
            return None
        cands = wasm_candidates(cur, rom, visit, 0, [bname], verbose=False, force_points=[inj_t])
        c = next((x for x in cands if x["t"] == inj_t and x["button"] == bname), None)
        if c is None or not c["exact"]:
            return None
        hdr, pads = jc.load_m64(cur)
        new = list(pads[:inj_t]) + c["pads"] + list(pads[f1:])
        assert len(new) == len(pads)
        cur = os.path.join(tmpdir, f"multitap_{os.getpid()}_{bname}_{t}_{k}.m64")
        _save_m64(cur, hdr, new)
        last_cand = c
    if last_cand is None:
        return None
    # extract pads for frames t..f1-1 from the final full movie `cur`
    _, final_pads = jc.load_m64(cur)
    pads_out = list(final_pads[t:f1])
    return {"t": t, "button": bname, "n_taps": n_taps, "exact": True, "pads": pads_out,
            "changed_frames": sum(1 for a, b in zip(pads_out, _orig_slice(m64, t, f1)) if (a.button, a.stick_x, a.stick_y) != (b.button, b.stick_x, b.stick_y))}


def _orig_slice(m64: str, t: int, f1: int):
    import jp_core as jc
    _, pads = jc.load_m64(m64)
    return pads[t:f1]


def frame0_verify(m64: str, rom: str) -> Dict[str, Any]:
    """WASM Frame-0 replay of a whole movie -> final stars / rng / gt (zero RAM edits)."""
    import jp_core as jc
    import convert_camera_mode as ccm
    from sm64_binds import SM64GameGenerator
    lay = ccm.ROM_LAYOUT[rom]
    _, pads = jc.load_m64(m64)
    g = SM64GameGenerator.from_file(lay["rom_path"]).create_game()
    st = jc.FastState(g, lay["addr"])
    mx = 0
    for p in pads:
        g.step_game(p)
        s = st.stars
        mx = s if s > mx else mx
    return {"frames": len(pads), "stars": int(st.stars), "max_stars": int(mx), "rng": int(st.rng), "gt": int(st.gt), "level": int(st.level),
            "cf": int(st.camera_selection_flags)}


def _vi_visit(m64: str, rom: str, f0: int, f1: int, tmpdir: str) -> int:
    """Real-N64 VIs between m64 frames f0 and f1 (mupen replays only up to f1)."""
    import jp_core as jc
    hdr, pads = jc.load_m64(m64)
    cut = os.path.join(tmpdir, f"cut_{os.getpid()}_{f1}_{abs(hash(m64)) % 10**8}.m64")
    _save_m64(cut, hdr, pads[: f1 + 2])
    tr = vi_scorer.mupen_trace(cut, rom, extra=4)
    lead = tr["lead"]
    return int(tr["vi"][f1 + lead] - tr["vi"][f0 + lead])


def process_visit(m64: str, rom: str, visit: Dict[str, Any], *, points: int, buttons: List[str],
                  workers: int, measure_vi: bool, verbose: bool, tmpdir: str, require_path_exact: bool = False) -> Dict[str, Any]:
    import jp_core as jc
    t0 = time.time()
    hdr, pads = jc.load_m64(m64)
    f0, f1 = int(visit["start_frame"]), int(visit["end_frame"])
    cands = wasm_candidates(m64, rom, visit, points, buttons, verbose=verbose, require_path_exact=require_path_exact)
    exact = [c for c in cands if c["exact"]]
    res: Dict[str, Any] = {"visit": visit["visit"], "course": visit.get("course"), "start_frame": f0, "end_frame": f1,
                           "candidates": len(cands), "wasm_exact": len(exact), "accepted": None}
    if not exact or not measure_vi:
        res["note"] = "no bit-exact camera-only candidate" if not exact else "VI measurement skipped (--no-vi)"
        res["elapsed_s"] = round(time.time() - t0, 1)
        return res
    paths = []
    for i, c in enumerate(exact):
        new = list(pads[: c["t"]]) + c["pads"] + list(pads[f1:])
        assert len(new) == len(pads)
        pth = os.path.join(tmpdir, f"{visit['visit']}_c{i}_{c['button']}_{c['t']}.m64")
        _save_m64(pth, hdr, new)
        paths.append(pth)
    with ProcessPoolExecutor(max(1, workers)) as ex:
        fut_base = ex.submit(_vi_visit, m64, rom, f0, f1, tmpdir)
        futs = [ex.submit(_vi_visit, p, rom, f0, f1, tmpdir) for p in paths]
        base_vis = fut_base.result()
        vis = [f.result() for f in futs]
    res["base_dur_vis"] = base_vis
    res["tested"] = [{"t": c["t"], "button": c["button"], "dur_vis": v, "delta_vis": v - base_vis, "changed_frames": c["changed_frames"]}
                     for c, v in zip(exact, vis)]
    order = sorted(range(len(exact)), key=lambda i: vis[i])
    base_v = frame0_verify(m64, rom)
    for i in order:
        if vis[i] >= base_vis:
            break
        fv = frame0_verify(paths[i], rom)
        if (fv["stars"], fv["max_stars"], fv["rng"], fv["gt"], fv["cf"]) == (base_v["stars"], base_v["max_stars"], base_v["rng"], base_v["gt"], base_v["cf"]):
            res["accepted"] = {"path": paths[i], "t": exact[i]["t"], "button": exact[i]["button"], "dur_vis": vis[i],
                               "delta_vis": vis[i] - base_vis, "frame0": fv}
            break
    res["elapsed_s"] = round(time.time() - t0, 1)
    return res


def _visit_f1(visit: Dict[str, Any]) -> int:
    return int(visit["end_frame"])


def find_containing_visit(visits: List[Dict[str, Any]], frame: int, prefer_course: bool = True) -> Optional[Dict[str, Any]]:
    """Innermost chronological visit containing `frame`; prefer visits whose conversion region
    (`course_entry_f..end_frame`) contains `frame` when `prefer_course`."""
    hits = [v for v in visits if int(v["start_frame"]) <= frame < int(v["end_frame"])]
    if not hits:
        return None
    if prefer_course:
        in_course = [v for v in hits if int(v.get("course_entry_f") or v["start_frame"]) <= frame < int(v["end_frame"])]
        if in_course:
            return in_course[0]
    return hits[0]


def process_cluster(m64: str, rom: str, visit: Dict[str, Any], cluster: Dict[str, Any], *,
                    offsets: Tuple[int, int, int, int] = (10, 20, 30, 40),
                    buttons: List[str], workers: int, verbose: bool, tmpdir: str,
                    multi_tap: bool = False, multi_tap_offset: int = 20, allow_hub: bool = False) -> Dict[str, Any]:
    """Hotspot variant of `process_visit`: injection frames are chosen `10..40f BEFORE` a real N64
    `vi_delta >= 3` gameplay cluster instead of evenly-spaced.  Candidates per injection frame `t`:
      * `C_UP` (zoom in)
      * `C_LEFT` / `C_RIGHT` (camera turn; 1-tap; plus 2- and 3-tap runs when `multi_tap`)
      * `R` (Mario-cam; safe only on non-movement / star-dance / carpet-ride / swimming / flying stretches)
    All injections re-invert sticks via `convert_camera_mode.convert_stream`; accepted only if
    bit-exact visit end incl. rng/gt/stars/coins/pos + FULL `cf`, then strictly lower real-N64 `dur_vis`,
    then Frame-0 whole-movie checks + unchanged `cf`, rng/gt, stars."""
    import jp_core as jc
    t0 = time.time()
    f0c = int(visit.get("course_entry_f") or visit["start_frame"])
    if allow_hub:
        f0c = min(f0c, int(visit["start_frame"]) + 5)
    f1 = _visit_f1(visit)
    cluster_start = int(cluster["start_f"])
    cluster_end = int(cluster.get("end_f", cluster_start))

    t_choices = sorted({cluster_start - k for k in offsets if f0c + 1 <= cluster_start - k <= f1 - 2})
    res: Dict[str, Any] = {"visit": visit.get("visit"), "course": visit.get("course"),
                           "start_frame": int(visit["start_frame"]), "end_frame": f1,
                           "cluster_start_f": cluster_start, "cluster_end_f": cluster_end,
                           "cluster_extra_vis": cluster.get("extra_vis"), "cluster_course": cluster.get("course"),
                           "injection_frames_tried": t_choices, "candidates": 0, "wasm_exact": 0, "accepted": None}
    if not t_choices:
        res["note"] = "no injection frame inside conversion region 10..40f before cluster"
        res["elapsed_s"] = round(time.time() - t0, 1)
        return res

    hdr, pads = jc.load_m64(m64)
    buttons = [b.strip().upper() for b in buttons]
    buttons = [b for b in buttons if b in CAM_BUTTONS]

    # Single-tap variants: C_UP / C_LEFT / C_RIGHT / R at every chosen injection frame.
    single_buttons = [b for b in buttons if b in ("C_UP", "C_LEFT", "C_RIGHT", "R")] or list(buttons)
    cands = wasm_candidates(m64, rom, visit, 0, single_buttons, verbose=verbose, force_points=t_choices,
                            allow_hub=allow_hub)
    res["candidates"] = len(cands)

    # Multi-tap camera-turn variants (1/2/3 taps to face away): C_LEFT / C_RIGHT x2,x3 at one injection frame.
    if multi_tap:
        mt_t = cluster_start - multi_tap_offset
        mt_t = max(f0c + 1, min(mt_t, f1 - 2))
        for bname in ("C_LEFT", "C_RIGHT"):
            if bname not in buttons and bname not in single_buttons:
                continue
            for n_taps in (1, 2, 3):
                if n_taps == 1:
                    continue  # single-tap already covered
                mc = wasm_candidates_multi(m64, rom, visit, mt_t, bname, n_taps, tmpdir, verbose=verbose)
                res["candidates"] += 1
                if mc is not None:
                    mc["force_points"] = [mt_t + 2 * j for j in range(n_taps)]
                    cands.append(mc)

    exact = [c for c in cands if c.get("exact")]
    res["wasm_exact"] = len(exact)
    if not exact:
        res["note"] = "no bit-exact camera-only candidate"
        res["elapsed_s"] = round(time.time() - t0, 1)
        return res

    paths = []
    labels = []
    for i, c in enumerate(exact):
        t = int(c["t"])
        new = list(pads[:t]) + c["pads"] + list(pads[f1:])
        assert len(new) == len(pads)
        pth = os.path.join(tmpdir, f"{visit.get('visit','V')}_h{i}_{c['button']}_{t}.m64")
        _save_m64(pth, hdr, new)
        paths.append(pth)
        labels.append({"t": t, "button": c["button"], "n_taps": c.get("n_taps", 1),
                       "changed_frames": c.get("changed_frames")})

    f0_visit, _ = int(visit["start_frame"]), None
    with ProcessPoolExecutor(max(1, workers)) as ex:
        fut_base = ex.submit(_vi_visit, m64, rom, int(visit["start_frame"]), f1, tmpdir)
        futs = [ex.submit(_vi_visit, p, rom, int(visit["start_frame"]), f1, tmpdir) for p in paths]
        base_vis = fut_base.result()
        vis = [f.result() for f in futs]
    res["base_dur_vis"] = base_vis
    res["tested"] = [dict(lab, dur_vis=v, delta_vis=v - base_vis) for lab, v in zip(labels, vis)]

    order = sorted(range(len(exact)), key=lambda i: vis[i])
    base_v = frame0_verify(m64, rom)
    for i in order:
        if vis[i] >= base_vis:
            break
        fv = frame0_verify(paths[i], rom)
        if (fv["stars"], fv["max_stars"], fv["rng"], fv["gt"], fv["cf"]) == \
           (base_v["stars"], base_v["max_stars"], base_v["rng"], base_v["gt"], base_v["cf"]):
            res["accepted"] = {"path": paths[i], **labels[i], "dur_vis": vis[i], "delta_vis": vis[i] - base_vis,
                               "frame0": fv, "cf": fv["cf"], "cf_unchanged": fv["cf"] == base_v["cf"]}
            break
    res["elapsed_s"] = round(time.time() - t0, 1)
    return res


def load_visits(m64: str, rom: str, vi_json: Optional[str]) -> List[Dict[str, Any]]:
    if vi_json:
        d = json.loads(Path(vi_json).read_text())
        if os.path.abspath(d.get("movie", m64)) != os.path.abspath(m64):
            print(f"WARNING: {vi_json} was scored on {d.get('movie')} not {m64}; using its visit table anyway", file=sys.stderr)
        return d["visits"]
    return vi_scorer.score_movie(m64, rom)["visits"]


def run_hotspots(args) -> Dict[str, Any]:
    """`--hotspots`: target exactly the real N64 `vi_delta >= 3` gameplay clusters from `vi_scorer.lag_spikes`
    (Top-N by `extra_vis`; injection frames 10..40f BEFORE each cluster; C_UP / C_LEFT / C_RIGHT / R [+1-3 taps]
    camera-only variants; bit-exact; strictly lower real-N64 `dur_vis`; `cf` unchanged; Frame-0 verified)."""
    import shutil
    m64 = args.in_m64
    rom = args.rom
    top = int(args.top)
    buttons = [b.strip().upper() for b in args.buttons.split(",")]

    clusters: List[Dict[str, Any]] = []
    if args.vi_json:
        d = json.loads(Path(args.vi_json).read_text())
        if d.get("clusters") or d.get("top") or d.get("clusters_chronological"):
            # output of `vi_scorer.py score --lag-spikes`
            pool = d.get("top") or sorted(d.get("clusters_chronological") or d.get("clusters") or [],
                                          key=lambda c: -c.get("extra_vis", 0))
            clusters = pool[:top]
        else:
            clusters = []   # score_movie JSON: recompute clusters
    if not clusters:
        sp = vi_scorer.lag_spikes(m64, rom, top=top)
        clusters = sp["top"][:top]

    visits = vi_scorer.score_movie(m64, rom)["visits"]
    cur = m64
    report: Dict[str, Any] = {"in": os.path.abspath(m64), "rom": rom, "mode": "hotspots", "visits": [],
                              "clusters_selected": clusters}
    with tempfile.TemporaryDirectory(prefix="lagpost_hotspots_") as td:
        for ci, cluster in enumerate(clusters):
            cluster_start = int(cluster.get("start_f", cluster.get("start_frame", 0)))
            cluster_n = cluster.get("n_frames")
            print(f"[lag-post --hotspots] cluster {cluster.get('rank_by_extra_vis', ci + 1)} "
                  f"{cluster.get('course', '?')} [{cluster_start}..{cluster.get('end_f', cluster_start)}] "
                  f"extra_vis={cluster.get('extra_vis')}", flush=True)
            v = find_containing_visit(visits, cluster_start)
            if v is None:
                print("  -> no containing visit; skipped", flush=True)
                report["visits"].append({"cluster": cluster, "note": "no containing visit", "accepted": None})
                continue
            cluster_in = {"start_f": cluster_start, "end_f": int(cluster.get("end_f", cluster_start)),
                          "extra_vis": cluster.get("extra_vis"), "course": cluster.get("course")}
            r = process_cluster(cur, rom, v, cluster_in, buttons=buttons, workers=args.workers, verbose=args.verbose,
                                tmpdir=td, multi_tap=getattr(args, "multi_tap", False), offsets=(10, 20, 30, 40),
                                allow_hub=getattr(args, "allow_hub", False))
            print(f"  -> cands={r['candidates']} exact={r['wasm_exact']} base_vis={r.get('base_dur_vis')} "
                  f"accepted={(r['accepted'] or {}).get('delta_vis')} ({r['elapsed_s']}s)", flush=True)
            r["cluster"] = cluster
            if r["accepted"]:
                keep = os.path.join(td, f"accepted_h{ci}.m64")
                shutil.copy(r["accepted"]["path"], keep)
                cur = keep
                r["accepted"]["path"] = None
            report["visits"].append(r)
        report["total_delta_vis"] = sum((r.get("accepted") or {}).get("delta_vis", 0) for r in report["visits"])
        if args.out:
            shutil.copy(cur, args.out)
            report["out"] = os.path.abspath(args.out)
            report["out_changed"] = cur != m64
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=1, default=str))
    return report


def run(args) -> Dict[str, Any]:
    import shutil
    if getattr(args, "hotspots", False):
        return run_hotspots(args)
    visits = load_visits(args.in_m64, args.rom, args.vi_json)
    if args.all_laggy:
        targets = sorted((v for v in visits if v.get("lag_vis", 0) > 0), key=lambda v: -v["lag_vis"])[: args.top]
    else:
        targets = [v for v in visits if v["visit"] == args.visit.upper()]
        if not targets:
            raise SystemExit(f"visit {args.visit} not found")
    buttons = [b.strip().upper() for b in args.buttons.split(",")]
    cur = args.in_m64
    report: Dict[str, Any] = {"in": os.path.abspath(args.in_m64), "rom": args.rom, "visits": []}
    with tempfile.TemporaryDirectory(prefix="lagpost_") as td:
        for v in targets:
            print(f"[lag-post] {v['visit']} {v.get('course')} f={v['start_frame']}..{v['end_frame']} "
                  f"dur_vis={v.get('dur_vis')} lag_vis={v.get('lag_vis')}", flush=True)
            r = process_visit(cur, args.rom, v, points=args.points, buttons=buttons, workers=args.workers,
                              measure_vi=not args.no_vi, verbose=args.verbose, tmpdir=td,
                              require_path_exact=args.require_path_exact)
            print(f"  -> cands={r['candidates']} exact={r['wasm_exact']} base_vis={r.get('base_dur_vis')} "
                  f"accepted={(r['accepted'] or {}).get('delta_vis')} ({r['elapsed_s']}s)", flush=True)
            if r["accepted"]:
                keep = os.path.join(td, f"accepted_{v['visit']}.m64")
                shutil.copy(r["accepted"]["path"], keep)
                cur = keep
                r["accepted"]["path"] = None
            report["visits"].append(r)
        report["total_delta_vis"] = sum((r["accepted"] or {}).get("delta_vis", 0) for r in report["visits"])
        if args.out:
            shutil.copy(cur, args.out)
            report["out"] = os.path.abspath(args.out)
            report["out_changed"] = cur != args.in_m64
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=1))
    return report


def self_test() -> int:
    """Smoke: V098 (WMotR) of the US WR -- 1 injection point x {C_LEFT,C_RIGHT}, WASM exactness + VI measure."""
    m64 = "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/master_us_120star_wr_128787.m64"
    vj = os.environ.get("LAGPOST_VI_JSON")
    if vj and os.path.exists(vj):
        visits = json.loads(Path(vj).read_text())["visits"]
        v = next(x for x in visits if x["visit"] == "V098")
    else:
        import segment_db as sdb
        vs, _ = sdb.extract_visit_boundaries("us", m64)
        x = next(x for x in vs if x["visit_id"] == "V098")
        v = {"visit": "V098", "course": x["course"], "start_frame": x["start_f"], "end_frame": x["end_f"], "course_entry_f": x["course_entry_f"]}
    with tempfile.TemporaryDirectory() as td:
        r = process_visit(m64, "us", v, points=1, buttons=["C_LEFT", "C_RIGHT"], workers=3,
                          measure_vi=True, verbose=True, tmpdir=td)
    ok = r["candidates"] >= 1 and ("base_dur_vis" in r or r["wasm_exact"] == 0)
    print(json.dumps({k: r[k] for k in r if k != "candidates_detail"}, indent=1, default=str))
    print(f"[lag_postprocess self-test] {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


def main(argv=None) -> int:
    if argv is None:
        argv = sys.argv[1:]
    if argv[:1] == ["self-test"]:
        return self_test()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--in", "--m64", action=ConsistentValue, dest="in_m64", required=True)
    ap.add_argument("--rom", choices=("us", "jp"), required=True)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--visit", help="e.g. V098")
    g.add_argument("--all-laggy", action="store_true", help="process the --top N visits by lag_vis")
    g.add_argument("--hotspots", action="store_true",
                   help="target Top-N real N64 vi_delta>=3 gameplay clusters (vi_scorer --lag-spikes); "
                        "injection frames 10..40f BEFORE each cluster; C_UP / C_LEFT / C_RIGHT / R "
                        "(+1-3 tap camera turns with --multi-tap); bit-exact; strictly lower real-N64 VIs; "
                        "cf unchanged; Frame-0 verified. `--vi-json` may be a vi_scorer --lag-spikes JSON.")
    ap.add_argument("--top", type=int, default=3)
    ap.add_argument("--out", help="output .m64 (copied input if nothing accepted)")
    ap.add_argument("--vi-json", help="pre-computed `vi_scorer.py score --out` JSON for --in (skips a full mupen pass)")
    ap.add_argument("--points", type=int, default=3, help="injection frames per visit")
    ap.add_argument("--buttons", default="C_LEFT,C_RIGHT,C_DOWN,C_UP,R")
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--no-vi", action="store_true", help="WASM exactness only (no mupen VI measurement)")
    ap.add_argument("--report", "--report-json", action=ConsistentValue, help="write JSON report")
    ap.add_argument("--require-path-exact", action="store_true",
                    help="also require Mario's position to match the reference on EVERY frame (max_dp == 0), "
                         "not just the bit-exact visit end state (rng/gt/pos/stars/coins/cf)")
    ap.add_argument("--multi-tap", action="store_true",
                    help="--hotspots: also test C_LEFT / C_RIGHT runs of 2 and 3 taps at one injection frame per cluster")
    ap.add_argument("--allow-hub", action="store_true",
                    help="v87: allow castle-hub (L6/L16/L26) injection before course_entry_f; requires bit-exact "
                         "pos/vel/rng/gt/stars/coins/cf at course_entry_f AND visit end")
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args(argv)
    r = run(a)
    print(f"[lag-post] total accepted ΔVIs = {r['total_delta_vis']} -> {r.get('out')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
