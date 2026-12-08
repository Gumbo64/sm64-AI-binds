#!/usr/bin/env python3
"""Scan 7310M (US) for free (0f / <=2f) RNG toggle sites.

For every sampled controllable frame f inside the RNG-independent visits (us_control_109.json,
us_inplace_class == RNG_GT_Insensitive) we replace the pad at f with a micro-variant (stick +-k,
irrelevant/camera buttons, or insert 1-2 delay frames), replay the ORIGINAL inputs for H frames and test:
  converged : Mario state bytes identical to the reference at the same logical frame
  rng_delta : exact random_u16 step distance between trial and reference seeds
Converged + rng_delta != 0 candidates are then validated by replaying to the visit exit:
  end_dist (Mario pos), star bits, exit-frame preserved; and whether rng_delta is additive (constant)
  or amplified (nonlinear actor calls).
Usage: scan_toggles.py --workers 4 --step 8 [--visits 17,18] [--horizon 40]
"""
import argparse, ctypes, json, multiprocessing as mp, os, struct, sys, time

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(BASE, "tools/tas120_explore/rng_toggles")

# ---- exact SM64 random_u16 ----
def rng_step(s):
    if s == 22026:
        s = 0
    s0 = ((s & 0x00FF) << 8) ^ s
    s = ((s0 & 0x00FF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0x00FF) << 1) ^ s
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        s = 0 if s1 == 43605 else (s1 ^ 0x1FF4)
    else:
        s = s1 ^ 0x8180
    return s & 0xFFFF

_IDX = None
def rng_index():
    global _IDX
    if _IDX is None:
        _IDX = {}
        s = 0
        for i in range(70000):
            if s in _IDX:
                break
            _IDX[s] = i
            s = rng_step(s)
        _IDX["_n"] = len(_IDX)
    return _IDX

def rng_delta(a, b):
    """signed minimal steps b-a on the 65114 cycle (None if not on cycle)."""
    idx = rng_index()
    n = idx["_n"] - 1
    if a not in idx or b not in idx:
        return None
    d = (idx[b] - idx[a]) % n
    return d if d <= n // 2 else d - n

STICK = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1),
         (2, 0), (-2, 0), (0, 2), (0, -2), (4, 0), (-4, 0), (0, 4), (0, -4)]
BTNS = [("L", 0x0020), ("R", 0x0010), ("DU", 0x0800), ("DD", 0x0400), ("DL", 0x0200), ("DR", 0x0100),
        ("CU", 0x0008), ("CD", 0x0004), ("CL", 0x0002), ("CR", 0x0001), ("Z", 0x2000), ("B", 0x4000), ("A", 0x8000)]

def clamp(v):
    return max(-128, min(127, v))

def variants(p, prev):
    out = []
    for dx, dy in STICK:
        out.append((f"stick{dx:+d}{dy:+d}", 0, [GamePad(p[0], clamp(p[1] + dx), clamp(p[2] + dy))]))
    for nm, bit in BTNS:
        out.append((f"btn_{nm}", 0, [GamePad(p[0] ^ bit, p[1], p[2])]))
    out.append(("delay1_neutral", 1, [GamePad(0, 0, 0), GamePad(*p)]))
    out.append(("delay1_repeat", 1, [GamePad(*prev), GamePad(*p)]))
    out.append(("delay2_neutral", 2, [GamePad(0, 0, 0), GamePad(0, 0, 0), GamePad(*p)]))
    return out

class Ctx:
    def __init__(self):
        self.us_gen = SM64GameGenerator.from_file(jc.US_ROM)
        _, self.pads = jc.load_m64(jc.US_M64)
        self.tup = [(x.button & 0xFFFF, int(x.stick_x), int(x.stick_y)) for x in self.pads]
        self.g = self.us_gen.create_game()
        self.su = jc.FastState(self.g, jc.US)
        self.gt = self.us_gen.create_game()
        self.st = jc.FastState(self.gt, jc.US)
    def mario(self, st):
        return ctypes.string_at(st.base + jc.US["gMarioStates"] + 4, 176)

def run_site(cx, snap, f, H, rec_cb=None):
    """returns reference list of (mario_bytes, rng) after each of H frames from f."""
    jc.restore_mutable(cx.us_gen, cx.gt, snap); cx.st.refresh_base()
    ref = []
    for k in range(H):
        cx.gt.step_game(cx.pads[f + k])
        ref.append((cx.mario(cx.st), cx.st.rng))
    return ref

def trial(cx, snap, f, H, vpads, delay):
    jc.restore_mutable(cx.us_gen, cx.gt, snap); cx.st.refresh_base()
    for p in vpads:
        cx.gt.step_game(p)
    # remaining original pads f+1 .. f+H-1 so total logical frames == H
    for k in range(1, H):
        cx.gt.step_game(cx.pads[f + k])
    # compare to reference at logical frame H, which for delay d means we're d frames behind:
    for _ in range(delay):
        pass
    return cx.mario(cx.st), cx.st.rng

def scan_visit(cx, visit, step, H, results, visit_frames):
    ef, xf = visit["entry_frame"], visit["exit_frame"]
    return

def worker(args):
    wid, nworkers, visits, step, H, only = args
    cx = Ctx()
    mine = [v for i, v in enumerate(visits) if (i % nworkers) == wid and (only is None or v["visit_idx"] in only)]
    by_range = sorted(mine, key=lambda v: v["entry_frame"])
    if not by_range:
        return []
    maxf = max(v["exit_frame"] for v in by_range)
    out = []
    vi = 0
    stats = {}
    t0 = time.time()
    for f in range(1, maxf + 1):
        cx.g.step_game(cx.pads[f - 1])
        while vi < len(by_range) and f > by_range[vi]["exit_frame"]:
            vi += 1
        if vi >= len(by_range):
            break
        v = by_range[vi]
        if not (v["entry_frame"] <= f <= v["exit_frame"] - H - 6):
            continue
        if (f - v["entry_frame"]) % step:
            continue
        su = cx.su
        act = su.action
        if su.busy() or (act & 0x1C0) == 0x100:
            continue
        snap = jc.dump_mutable(cx.us_gen, cx.g)
        p = cx.tup[f]
        prev = cx.tup[f - 1]
        ref = run_site(cx, snap, f, H + 3)
        for kind, delay, vp in variants(p, prev):
            m, r = trial(cx, snap, f, H + (0), vp, delay)
            # reference at logical frame index H-1 (+delay for delayed variants shifts original by `delay`)
            # For delayed variants the trial has executed len(vp)+H-1 frames = H+delay frames total,
            # and the original timeline at (H-1+1) frames equals ref[H-1]. Trial after len(vp)+H-1 steps
            # corresponds to logical H frames of original input -> compare with ref[H-1].
            rm, rr = ref[H - 1]
            if m != rm:
                continue
            d = rng_delta(rr, r)
            if not d:
                continue
            out.append({"visit": v["visit_idx"], "level": v["level_name"], "frame": f, "rel": f - v["entry_frame"],
                        "kind": kind, "cost": delay, "rng_delta_H": d, "action": hex(act),
                        "pad": p, "pos": [round(x, 2) for x in su.pos], "fv": round(su.fvel, 2)})
        stats[v["visit_idx"]] = stats.get(v["visit_idx"], 0) + 1
    print(f"[w{wid}] done {len(mine)} visits, {len(out)} converged-rng-changing candidates, {sum(stats.values())} sites, {time.time()-t0:.0f}s", flush=True)
    return out

def validate(cx, cand, visit, us_cache):
    """Full replay to visit exit for one candidate; needs a snapshot at cand.frame."""
    raise NotImplementedError

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--step", type=int, default=8)
    ap.add_argument("--horizon", type=int, default=40)
    ap.add_argument("--visits", default="")
    ap.add_argument("--out", default=os.path.join(OUT_DIR, "candidates_raw.json"))
    a = ap.parse_args()
    ctrl = json.load(open(os.path.join(BASE, "tools/tas120_explore/us_control_109.json")))["visits"]
    indep = {v["visit_idx"] for v in ctrl if v["us_rng_gt_class"] == "RNG_GT_Insensitive"}
    sr = json.load(open(os.path.join(BASE, "tools/jp_port/sync_report.json")))["per_visit_audit"]
    visits = [v for v in sr if v["visit_idx"] in indep]
    only = {int(x) for x in a.visits.split(",") if x} or None
    t0 = time.time()
    jobs = [(w, a.workers, visits, a.step, a.horizon, only) for w in range(a.workers)]
    with mp.get_context("spawn").Pool(a.workers) as pool:
        res = pool.map(worker, jobs)
    allc = [c for r in res for c in r]
    os.makedirs(OUT_DIR, exist_ok=True)
    json.dump({"step": a.step, "horizon": a.horizon, "n_visits": len(visits), "candidates": allc}, open(a.out, "w"))
    print(f"total {len(allc)} candidates in {time.time()-t0:.0f}s -> {a.out}")

if __name__ == "__main__":
    main()
