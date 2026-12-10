#!/usr/bin/env python3
"""Fast per-frame VI-lag proxy from SM64 RAM (`venturi_cli.py vi-proxy`, v91).

Replays a `.m64` on the WASM `SM64Game` (no mupen/ares; thousands of fps) and extracts per-frame
render-load features that mirror what the real game's graph walker does in
`rendering_graph_node.c:geo_process_object -> obj_is_in_view`:

  * camera from `gLakituState.curPos/curFocus` (+ `sSelectionFlags` cf bit 2: Mario/Lakitu cam)
  * per-object view test = SM64's own frustum math: object in camera space, `z` must lie in
    (-20000 - r, -100 + r) and `|x| <= -z * tan(fov/2 + 1deg) + r` (r = culling radius; the game uses the
    graph node's `cullingRadius`, default 300 -> we use 300 for every object, honest approximation)
  * features: active objs, visible objs, visible billboards (coins/particles/sparkles/smoke = GRAPH_RENDER_BILLBOARD),
    visible dynamic-collision objs, camera pitch, cf, `water_in_frustum` (heavy-transparency course x fraction of
    the frustum pointing below horizon -- crude stand-in for water-box overdraw, see REPORT_v91).

Then a ridge regression (numpy closed form; PyTorch batched on CUDA when available, CPU otherwise) is calibrated
against the exact per-frame deterministic VI deltas of `vi_scorer` (mupen) or `vis_ares` traces, reporting R^2 and
Spearman rank correlation on a held-out split.

`suggest_lag_edits` = Usamune-style candidate generator: finds the highest predicted-lag windows and ranks camera
steer edits (C_UP / C_DOWN / C_LEFT / C_RIGHT / R) that move the frustum AWAY from the visible-object centroid.
These are CANDIDATES ONLY -- every edit must then be scored with `vi-score` (mupen/ares) and Frame-0 verified.
Snow courses (SL, CCM) are always excluded (envfx_snow.c burns RNG vs camera, AGENTS.md rule 6).

Usage:
  gpu_vi_proxy.py features  --m64 F.m64 --rom us [--from 0 --to 40000] --out feats.npz
  gpu_vi_proxy.py calibrate --feats feats.npz --trace mupen.json [--lead 1] [--out model.json]
  gpu_vi_proxy.py suggest   --feats feats.npz --model model.json [--top 10] [--window 30]
  gpu_vi_proxy.py self-test
"""
from __future__ import annotations

import argparse
import json
import math
import os
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

try:
    import numpy as np
except ModuleNotFoundError:  # project venv (sm64_binds/wasmtime) ships without numpy; reuse the same-ABI system copy
    import glob as _glob
    _sys_dist = "/usr/lib/python3/dist-packages"
    _abi = f"cpython-{sys.version_info[0]}{sys.version_info[1]}"
    if not _glob.glob(f"{_sys_dist}/numpy/_core/_multiarray_umath.{_abi}-*.so"):
        raise SystemExit(f"gpu_vi_proxy: numpy unavailable for {sys.executable} ({_abi}); run with "
                         f"/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python or `venturi_cli.py vi-proxy`")
    sys.path.append(_sys_dist)
    import numpy as np

THIS_DIR = Path(__file__).resolve().parent
for _p in (THIS_DIR / "jp_port", THIS_DIR / "gpu_matrix", THIS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

FEATURES = ("active", "visible", "visible_bill", "visible_coll", "cam_pitch", "cf_lakitu",
            "water_in_frustum", "cam_dist", "visible_near")
FAIR_VI_PER_FRAME = 2
FOV_DEG = 45.0          # sFOVState default (camera.c); geo_process_object uses fov/2 + 1 deg
CULL_RADIUS = 300.0     # default GraphNodeObject cullingRadius
# Levels (gCurrLevelNum) with large LAYER_TRANSPARENT water/lava/fog surfaces (RDP fill-rate killers).
HEAVY_FILL_LEVELS = {23: "DDD", 12: "JRB", 11: "WDW", 7: "HMC", 8: "SSL", 22: "LLL", 13: "THI", 36: "TTM",
                     5: "CCM", 10: "SL", 6: "CASTLE", 26: "GROUNDS"}
SNOW_LEVELS = {5, 10}   # CCM, SL: NEVER camera-edit (envfx_snow.c RNG)
LAKITU_CUR_FOCUS, LAKITU_CUR_POS = 0x00, 0x0C
CAM_STEER = ("C_UP", "C_DOWN", "C_LEFT", "C_RIGHT", "R")


# ----------------------------------------------------------------------------- frustum math (pure, testable)
def camera_basis(pos: Sequence[float], focus: Sequence[float]):
    """Return (forward, right, up) unit vectors like SM64's guLookAtF (world up = +Y)."""
    f = np.asarray(focus, dtype=np.float64) - np.asarray(pos, dtype=np.float64)
    n = np.linalg.norm(f)
    f = f / n if n > 1e-6 else np.array([0.0, 0.0, -1.0])
    r = np.cross(f, [0.0, 1.0, 0.0])
    rn = np.linalg.norm(r)
    r = r / rn if rn > 1e-6 else np.array([1.0, 0.0, 0.0])
    u = np.cross(r, f)
    return f, r, u


def in_view_mask(obj_pos: np.ndarray, pos, focus, fov_deg: float = FOV_DEG, radius: float = CULL_RADIUS) -> np.ndarray:
    """Vectorised `obj_is_in_view` (rendering_graph_node.c). obj_pos: (N,3). Returns bool (N,)."""
    if len(obj_pos) == 0:
        return np.zeros(0, dtype=bool)
    f, r, u = camera_basis(pos, focus)
    d = obj_pos - np.asarray(pos, dtype=np.float64)
    z = -(d @ f)                      # camera space: forward is -z
    x = d @ r
    half = math.radians(fov_deg / 2.0 + 1.0)
    edge = -z * math.tan(half)
    ok = (z <= -100.0 + radius) & (z >= -20000.0 - radius) & (np.abs(x) <= edge + radius)
    return ok


def steer_suggestion(centroid_cam_x: float, centroid_cam_z: float, n_visible: int, cam_pitch: float,
                     cf_lakitu: int) -> List[Dict[str, Any]]:
    """Rank camera edits that push the visible-object centroid out of the frustum (Usamune lag heuristics).

    centroid_cam_x > 0 -> load sits right of screen centre -> rotate camera left of it (C_LEFT orbits Lakitu so the
    view swings right->left... we rank BOTH orbit directions by how far they move the centroid off-axis)."""
    out = []
    off = abs(centroid_cam_x) / max(1.0, abs(centroid_cam_z))
    # C-left/C-right orbit Lakitu 45 deg (cf=0x4) -- moving the centroid AWAY means orbiting toward its side.
    away = "C_RIGHT" if centroid_cam_x < 0 else "C_LEFT"
    toward = "C_LEFT" if away == "C_RIGHT" else "C_RIGHT"
    base = float(n_visible)
    out.append({"edit": away, "score": base * (1.0 + off), "why": "orbit camera so the object centroid leaves the frustum"})
    out.append({"edit": toward, "score": base * 0.25, "why": "opposite orbit (usually brings load INTO view)"})
    # C_UP: Mario-cam look/zoom in -> narrower world slice, fewer objects; strongest when the load is far.
    out.append({"edit": "C_UP", "score": base * (0.6 + min(1.0, abs(centroid_cam_z) / 4000.0)),
                "why": "zoom in / first-person-style narrow view culls distant actors"})
    # C_DOWN zooms OUT (more visible) unless pitched down at floor (then it can hide the horizon/water).
    out.append({"edit": "C_DOWN", "score": base * (0.3 if cam_pitch < -0.35 else 0.1),
                "why": "zoom out; only helps when already pitched at the floor"})
    out.append({"edit": "R", "score": base * (0.5 if cf_lakitu else 0.3),
                "why": "toggle Mario/Lakitu cam (cf bit 2) -- changes framing distance; VI-safe track needs cf&4==4"})
    return sorted(out, key=lambda e: -e["score"])


# ----------------------------------------------------------------------------- feature extraction (WASM)
def extract_features(m64: str, rom: str, f_from: int = 0, f_to: Optional[int] = None) -> Dict[str, Any]:
    import ctypes
    import jp_core as jc
    from sm64_binds import SM64GameGenerator
    A = jc.JP if rom == "jp" else jc.US
    _, pads = jc.load_m64(m64)
    f_to = len(pads) if f_to is None else min(f_to, len(pads))
    g = SM64GameGenerator.from_file(jc.JP_ROM if rom == "jp" else jc.US_ROM).create_game()
    st = jc.FastState(g, A)
    pool, OS = A["gObjectPool"], jc.OBJECT_SIZE
    lak = A["gLakituState"]
    n = f_to - f_from
    X = np.zeros((n, len(FEATURES)), dtype=np.float32)
    levels = np.zeros(n, dtype=np.int16)
    centroid = np.zeros((n, 2), dtype=np.float32)
    u32 = struct.Struct("<I")
    fl3 = struct.Struct("<3f")
    for f, p in enumerate(pads[:f_to]):
        g.step_game(p)
        if f == 0 or f % 4096 == 0:
            st.refresh_base()
        if f < f_from:
            continue
        i = f - f_from
        blob = ctypes.string_at(st.base + pool, 240 * OS)
        lk = ctypes.string_at(st.base + lak, 0x18)
        focus = fl3.unpack_from(lk, LAKITU_CUR_FOCUS)
        cpos = fl3.unpack_from(lk, LAKITU_CUR_POS)
        pos = []; bill = []; coll = []
        for o in range(0, 240 * OS, OS):
            if blob[o + 116] or blob[o + 117]:
                pos.append(fl3.unpack_from(blob, o + jc.OBJ_oPosX))
                bill.append(bool(blob[o + 2] & 4))
                coll.append(bool(u32.unpack_from(blob, o + 0x218)[0]))
        P = np.asarray(pos, dtype=np.float64).reshape(-1, 3)
        m = in_view_mask(P, cpos, focus)
        bill_a, coll_a = np.asarray(bill, dtype=bool), np.asarray(coll, dtype=bool)
        fwd, right, _ = camera_basis(cpos, focus)
        pitch = math.asin(max(-1.0, min(1.0, float(fwd[1]))))
        lv = st.level
        heavy = 1.0 if lv in HEAVY_FILL_LEVELS else 0.0
        below = max(0.0, min(1.0, 0.5 - pitch / math.radians(FOV_DEG)))  # frac of frustum under horizon
        near = 0
        if m.any():
            d = P[m] - np.asarray(cpos)
            near = int((np.linalg.norm(d, axis=1) < 1500).sum())
            centroid[i] = (float(d.mean(0) @ right), float(-(d.mean(0) @ fwd)))
        X[i] = (len(pos), m.sum(), (m & bill_a).sum(), (m & coll_a).sum(), pitch,
                1.0 if st.camera_selection_flags & 4 else 0.0, heavy * below,
                float(np.linalg.norm(np.asarray(cpos) - np.asarray(focus))), near)
        levels[i] = lv
    return {"X": X, "level": levels, "centroid": centroid, "f_from": f_from, "f_to": f_to, "rom": rom,
            "features": list(FEATURES)}


# ----------------------------------------------------------------------------- calibration
def lag_targets(trace: Dict[str, Any], f_from: int, f_to: int, lead: Optional[int] = None) -> np.ndarray:
    """Per input frame f: extra VIs = vi[f+1+lead] - vi[f+lead] - 2 (SM64 = 30 fps = 2 VI/frame)."""
    lead = int(trace.get("lead", 1) if lead is None else lead)
    vi = np.asarray(trace["vi"], dtype=np.int64)
    idx = np.arange(f_from, f_to) + lead
    idx = np.clip(idx, 0, len(vi) - 2)
    return (vi[idx + 1] - vi[idx] - FAIR_VI_PER_FRAME).astype(np.float64)


def spearman(a: np.ndarray, b: np.ndarray) -> float:
    def rank(v):
        order = np.argsort(v, kind="mergesort")
        r = np.empty(len(v), dtype=np.float64)
        r[order] = np.arange(len(v))
        # average ties
        vs = v[order]
        i = 0
        while i < len(v):
            j = i
            while j + 1 < len(v) and vs[j + 1] == vs[i]:
                j += 1
            if j > i:
                r[order[i:j + 1]] = (i + j) / 2.0
            i = j + 1
        return r
    ra, rb = rank(np.asarray(a, float)), rank(np.asarray(b, float))
    if ra.std() == 0 or rb.std() == 0:
        return float("nan")
    return float(np.corrcoef(ra, rb)[0, 1])


def _device():
    try:
        import torch  # noqa: F401
        return "cuda" if torch.cuda.is_available() else "cpu"
    except Exception:
        return None


def ridge_fit(X: np.ndarray, y: np.ndarray, lam: float = 1.0) -> Dict[str, Any]:
    """Standardised ridge regression. Uses torch (CUDA if present) for the normal equations, numpy otherwise."""
    mu, sd = X.mean(0), X.std(0)
    sd[sd == 0] = 1.0
    Z = np.hstack([(X - mu) / sd, np.ones((len(X), 1))])
    reg = lam * np.eye(Z.shape[1]); reg[-1, -1] = 0.0
    dev = _device()
    if dev:
        import torch
        Zt = torch.as_tensor(Z, dtype=torch.float64, device=dev)
        yt = torch.as_tensor(y, dtype=torch.float64, device=dev)
        w = torch.linalg.solve(Zt.T @ Zt + torch.as_tensor(reg, device=dev), Zt.T @ yt).cpu().numpy()
    else:
        w = np.linalg.solve(Z.T @ Z + reg, Z.T @ y)
    return {"mu": mu.tolist(), "sd": sd.tolist(), "w": w.tolist(), "lam": lam, "device": dev or "numpy",
            "features": list(FEATURES)}


def ridge_predict(model: Dict[str, Any], X: np.ndarray) -> np.ndarray:
    mu, sd, w = (np.asarray(model[k]) for k in ("mu", "sd", "w"))
    return ((X - mu) / sd) @ w[:-1] + w[-1]


def r2(y: np.ndarray, p: np.ndarray) -> float:
    ss = ((y - y.mean()) ** 2).sum()
    return float(1.0 - ((y - p) ** 2).sum() / ss) if ss > 0 else float("nan")


def calibrate(feats: Dict[str, Any], trace: Dict[str, Any], *, lead: Optional[int] = None, lam: float = 1.0,
              holdout: float = 0.3, gameplay_only: bool = True, window: int = 1) -> Dict[str, Any]:
    """Fit on the first (1-holdout) of frames, report R^2 / Spearman on the chronological held-out tail.
    `window` > 1 sums features/targets over non-overlapping windows (lag is bursty per frame)."""
    X = np.asarray(feats["X"], dtype=np.float64)
    y = lag_targets(trace, int(feats["f_from"]), int(feats["f_to"]), lead)
    lv = np.asarray(feats["level"])
    mask = (lv > 3) if gameplay_only else np.ones(len(y), bool)   # drop boot/intro/file-select (levels 1..3)
    X, y = X[mask], y[mask]
    if window > 1:
        k = len(y) // window
        X = X[: k * window].reshape(k, window, -1).mean(1)
        y = y[: k * window].reshape(k, window).sum(1)
    cut = int(len(y) * (1.0 - holdout))
    model = ridge_fit(X[:cut], y[:cut], lam)
    pt, pv = ridge_predict(model, X[:cut]), ridge_predict(model, X[cut:])
    model.update({
        "n_train": int(cut), "n_test": int(len(y) - cut), "window": window,
        "r2_train": r2(y[:cut], pt), "r2_test": r2(y[cut:], pv),
        "spearman_train": spearman(y[:cut], pt), "spearman_test": spearman(y[cut:], pv),
        "lag_rate_test": float((y[cut:] > 0).mean()) if len(y) > cut else float("nan"),
        "corr_per_feature": {f: (float(np.corrcoef(X[:, j], y)[0, 1]) if X[:, j].std() > 0 else float("nan"))
                             for j, f in enumerate(FEATURES)},
    })
    return model


# ----------------------------------------------------------------------------- candidate generator
def suggest_lag_edits(feats: Dict[str, Any], model: Optional[Dict[str, Any]] = None, *, top: int = 10,
                      window: int = 30) -> List[Dict[str, Any]]:
    X = np.asarray(feats["X"], dtype=np.float64)
    lv = np.asarray(feats["level"])
    cen = np.asarray(feats["centroid"], dtype=np.float64)
    if model is not None:
        score = ridge_predict(model, X)
    else:  # uncalibrated fallback: visible load + billboards + water
        j = {f: i for i, f in enumerate(FEATURES)}
        score = X[:, j["visible"]] + 2.0 * X[:, j["visible_bill"]] + 30.0 * X[:, j["water_in_frustum"]]
    j = {f: i for i, f in enumerate(FEATURES)}
    out = []
    n = len(score)
    for s in range(0, max(0, n - window + 1), max(1, window // 2)):
        seg = slice(s, s + window)
        if np.isin(lv[seg], list(SNOW_LEVELS)).any() or (lv[seg] <= 3).all():
            continue
        mid = s + window // 2
        out.append({
            "f_start": int(feats["f_from"]) + s, "f_end": int(feats["f_from"]) + s + window - 1,
            "level": int(lv[mid]), "course": HEAVY_FILL_LEVELS.get(int(lv[mid]), str(int(lv[mid]))),
            "pred_lag": float(score[seg].sum()), "visible_mean": float(X[seg, j["visible"]].mean()),
            "bill_mean": float(X[seg, j["visible_bill"]].mean()),
            "water_mean": float(X[seg, j["water_in_frustum"]].mean()),
            "edits": steer_suggestion(float(cen[mid, 0]), float(cen[mid, 1]), int(X[mid, j["visible"]]),
                                      float(X[mid, j["cam_pitch"]]), int(X[mid, j["cf_lakitu"]]))[:3],
        })
    out.sort(key=lambda r: -r["pred_lag"])
    picked: List[Dict[str, Any]] = []
    for r in out:  # non-overlapping
        if all(r["f_end"] < p["f_start"] or r["f_start"] > p["f_end"] for p in picked):
            picked.append(r)
        if len(picked) >= top:
            break
    return picked


# ----------------------------------------------------------------------------- IO / CLI
def save_feats(path: str, feats: Dict[str, Any]) -> None:
    np.savez_compressed(path, X=feats["X"], level=feats["level"], centroid=feats["centroid"],
                        meta=json.dumps({k: feats[k] for k in ("f_from", "f_to", "rom", "features")}))


def load_feats(path: str) -> Dict[str, Any]:
    z = np.load(path, allow_pickle=False)
    d = json.loads(str(z["meta"]))
    d.update(X=z["X"], level=z["level"], centroid=z["centroid"])
    return d


def self_test() -> int:
    # frustum: object straight ahead is visible, behind is not, far off-axis is not
    P = np.array([[0, 0, -1000.0], [0, 0, 1000.0], [5000, 0, -1000.0], [0, 0, -30000.0]])
    m = in_view_mask(P, (0, 0, 0), (0, 0, -1))
    assert m.tolist() == [True, False, False, False], m
    s = steer_suggestion(800.0, 2000.0, 40, 0.0, 1)
    assert s[0]["edit"] == "C_LEFT", s
    rng = np.random.default_rng(0)
    X = rng.normal(size=(400, len(FEATURES)))
    y = 3 * X[:, 1] - 2 * X[:, 6] + rng.normal(scale=0.1, size=400)
    mdl = ridge_fit(X, y, 0.1)
    assert r2(y, ridge_predict(mdl, X)) > 0.99
    assert abs(spearman(np.arange(10.0), np.arange(10.0) ** 3) - 1.0) < 1e-9
    tr = {"vi": [0, 2, 4, 7, 9, 11], "lead": 1}
    assert lag_targets(tr, 0, 4).tolist() == [0.0, 1.0, 0.0, 0.0]
    print("gpu_vi_proxy self-test OK")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("features"); f.add_argument("--m64", required=True); f.add_argument("--rom", choices=("us", "jp"), required=True)
    f.add_argument("--from", dest="f_from", type=int, default=0); f.add_argument("--to", dest="f_to", type=int)
    f.add_argument("--out", required=True)
    c = sub.add_parser("calibrate"); c.add_argument("--feats", required=True); c.add_argument("--trace", required=True,
                                                                                         help="vi_scorer/vis_ares trace json (poll/vi/gt/level/lead)")
    c.add_argument("--lead", type=int); c.add_argument("--lam", type=float, default=1.0)
    c.add_argument("--window", type=int, default=1); c.add_argument("--holdout", type=float, default=0.3)
    c.add_argument("--out")
    s = sub.add_parser("suggest"); s.add_argument("--feats", required=True); s.add_argument("--model")
    s.add_argument("--top", type=int, default=10); s.add_argument("--window", type=int, default=30); s.add_argument("--out")
    sub.add_parser("self-test")
    a = ap.parse_args(argv)
    if a.cmd == "self-test":
        return self_test()
    if a.cmd == "features":
        import time
        t0 = time.time()
        feats = extract_features(a.m64, a.rom, a.f_from, a.f_to)
        save_feats(a.out, feats)
        el = time.time() - t0
        print(f"features: {feats['f_to'] - feats['f_from']} frames in {el:.1f}s "
              f"({(feats['f_to'] - feats['f_from']) / max(el, 1e-9):.0f} fps) -> {a.out}")
        return 0
    if a.cmd == "calibrate":
        mdl = calibrate(load_feats(a.feats), json.loads(Path(a.trace).read_text()), lead=a.lead, lam=a.lam,
                        holdout=a.holdout, window=a.window)
        if a.out:
            Path(a.out).write_text(json.dumps(mdl, indent=1))
        print(json.dumps({k: mdl[k] for k in ("n_train", "n_test", "window", "r2_train", "r2_test",
                                               "spearman_train", "spearman_test", "lag_rate_test", "device",
                                               "corr_per_feature")}, indent=1))
        return 0
    if a.cmd == "suggest":
        mdl = json.loads(Path(a.model).read_text()) if a.model else None
        r = suggest_lag_edits(load_feats(a.feats), mdl, top=a.top, window=a.window)
        if a.out:
            Path(a.out).write_text(json.dumps(r, indent=1))
        for w in r:
            ed = ", ".join(f"{e['edit']}({e['score']:.0f})" for e in w["edits"])
            print(f"f{w['f_start']}-{w['f_end']} {w['course']:>6s} pred_lag={w['pred_lag']:.1f} vis={w['visible_mean']:.0f} "
                  f"bill={w['bill_mean']:.0f} water={w['water_mean']:.2f} -> {ed}")
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
