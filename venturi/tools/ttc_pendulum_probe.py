#!/usr/bin/env python3
"""TTC pendulum-launch probe (US): the measurements behind docs/FABLE_BEYOND_7310M_PLAYBOOK.md.

Every post-100c TTC star (S4/S1/S2/S5) opens with the same line: dive onto pendulum obj[11]
(pivot 937,-3867,-1041), long-jump to the pedro spot (505,-4407,-721), build fv -630 with a
27f BLJ ladder, then launch backwards INTO THE PENDULUM BOB, which reflects Mario
(ACT_BACKWARD_AIR_KB at (1049,-4411,-1248), fv -617 -> +598) into the hyperspeed ascent.
The bob is only in the reflecting position when its first return swing is back at roll 4573,
so the launch frame is fixed by two random draws (bhv_ttc_pendulum_update, TTC_SPEED_RANDOM):

    launch oTimer = 118 + delay1 + delay2   (first swing 42.0, return swing 13.0)
                  = 110 + delay1 + delay2   (42.0 / 42.0)

Subcommands (all read-only WASM replays; pokes are DIAGNOSTIC ONLY and never written out):
  milestones  WR vs the four 2026 ILs: draws, pedro-spot arrival, launch, star (per visit)
  reflect     IL pads + the return-swing draw poked: shows the launch is input-chosen but the
              reflection (and so the star) needs the bob at roll ~4573
  force       IL pads at the LIVE seed with only the two obj[11] draws forced: where it diverges
  census      N random entry seeds: distribution of the predicted launch frame, and whether
              Mario's own inputs (WR pads vs neutral) change the draws

Run with the SM64 WASM venv, from anywhere:
  /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python tools/ttc_pendulum_probe.py milestones
"""
import argparse
import collections
import ctypes
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import venturi_cli as vc  # noqa: E402

jc = vc.jc
MAIN = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
WR = MAIN + "/runs/ds_swarm/shared_notes/us_v115_cf4_120star_128778_VERIFIED_WR.m64"
REFS = MAIN + "/runs/ds_swarm/tas_archive_refs/"
# (star, IL movie, IL gRandomSeed16 (= its filename's RNG index), a frame inside the WR's L14A2 fade)
ILS = [
    ("S4", "ttc36581.sott947.n64_251210.m64", 0xF926, 122035),
    ("S1", "ttc60370.ritc533.n64_251209.m64", 0x1C38, 122748),
    ("S2", "ttc39301.patp577.n64_251210.m64", 0x012D, 123337),
    ("S5", "ttc35153.tjmb677.n64_251211.m64", 0x8783, 123939),
]
SPOT = (505.0, -4407.0, -721.0)
SLOT = 11  # bhvTTCPendulum (0x7fc140) next to the spawn


class Probe:
    def __init__(self, wr):
        _, self.mp = vc.read_m64(wr)
        self.e = vc.Emu("us")
        self.b = self.e.b
        self.off = self.e.A["gObjectPool"] + SLOT * jc.OBJECT_SIZE

    def f32(self, o):
        return ctypes.c_float.from_address(self.b + self.off + o)

    def i32(self, o):
        return ctypes.c_int32.from_address(self.b + self.off + o)

    def visit(self, entry):
        """K = splice frame (IL input i <-> WR frame K + i - 3), a1 = first L14A1 frame."""
        f19 = next(f for f in range(entry, entry + 200) if self.mp[f] == (4, 0, 0))
        return f19 - 16, f19 + 1

    def run(self, snap, pads, a1, seed=None, force=None, poke=None, until=330):
        """Replay `pads` from `snap`. force = [(accel, delay), ...] overrides the k-th redraw of
        obj[11]; poke = (rel, accel, delay) overwrites the fields at that frame. Returns a dict."""
        e = self.e
        e.restore(snap)
        if seed is not None:
            ctypes.c_uint16.from_address(self.b + e.A["gRandomSeed16"]).value = seed
        s0 = e.st.stars
        out = dict(redraws=[], arrive=None, launch=None, star=None, trace=[], rng={})
        pv = None
        for p in pads:
            e.step(p)
            rel = e.frame - a1
            if rel < 1:
                continue
            v = self.f32(0xFC).value
            if v == 0 and pv not in (0, None):
                k = len(out["redraws"])
                if force and k < len(force):
                    self.f32(0x100).value, self.i32(0x104).value = float(force[k][0]), force[k][1]
                out["redraws"].append((rel, int(self.f32(0x100).value), self.i32(0x104).value))
            if poke and rel == poke[0]:
                self.f32(0x100).value, self.i32(0x104).value = float(poke[1]), poke[2]
            pv = v
            s = e.st
            if all(abs(a - b) < 3 for a, b in zip(s.pos, SPOT)):
                out["arrive"] = out["arrive"] or rel
                out["launch"] = rel
            if rel in (40, 62, 98):
                out["rng"][rel] = s.rng
            out["trace"].append((rel, s.action, tuple(round(x) for x in s.pos), round(s.fvel)))
            if s.stars > s0:
                out["star"] = rel
                break
            if rel > until:
                break
        return out


def launch_rel(redraws):
    """Predicted launch (rel frame = pendulum oTimer - 1) from the first two redraws."""
    if len(redraws) < 2 or redraws[0][1] != 42:
        return None  # slow first swing: the return extreme is ~63f later, never competitive
    (_, _, _), (t2, a2, d2) = redraws[0], redraws[1]
    return t2 + d2 + (18 if a2 == 13 else 10)


def fmt(r):
    return f"draws={[(a, d) for _, a, d in r['redraws'][:2]]} arrive=+{r['arrive']} launch=+{r['launch']} star=+{r['star']}"


def first_div(ref, run):
    for x, y in zip(ref["trace"], run["trace"]):
        if x[1:] != y[1:]:
            return f"+{x[0]} ref act={x[1]:#x} pos={x[2]} | run act={y[1]:#x} pos={y[2]}"
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["milestones", "reflect", "force", "census"])
    ap.add_argument("--wr", default=WR)
    ap.add_argument("--refs", default=REFS)
    ap.add_argument("--stars", default="S4,S1,S2,S5")
    ap.add_argument("--seeds", type=int, default=400, help="census sample size")
    a = ap.parse_args()
    pr = Probe(a.wr)
    for name, il, seed, entry in ILS:
        if name not in a.stars.split(","):
            continue
        K, a1 = pr.visit(entry)
        pr.e.run_to(pr.mp, K)
        snap = pr.e.snapshot()
        wr_pads = pr.mp[K : K + 720]
        if a.cmd == "census":
            neutral = pr.mp[K : a1 + 39] + [(0, 0, 0)] * 200
            rnd = random.Random(7)
            hist, same, rsame = collections.Counter(), 0, collections.Counter()
            for s in rnd.sample(range(1, 65536), a.seeds):
                w = pr.run(snap, wr_pads, a1, seed=s, until=175)
                n = pr.run(snap, neutral, a1, seed=s, until=175)
                same += w["redraws"][:2] == n["redraws"][:2]
                for k in w["rng"]:
                    rsame[k] += w["rng"][k] == n["rng"].get(k)
                hist[launch_rel(w["redraws"])] += 1
            p = lambda t: sum(v for k, v in hist.items() if k is not None and k <= t) / a.seeds
            print(f"{name} a1=f{a1} N={a.seeds}: draws identical WR-pads vs neutral {same}/{a.seeds}; rng equal at rel {dict(rsame)}")
            print(f"   P(launch<=+117)={p(117):.3f} P(<=+119)={p(119):.3f} P(<=+122)={p(122):.3f} P(<=+125)={p(125):.3f} slow-first-swing={hist[None] / a.seeds:.3f}")
            print("   launch histogram:", sorted((k, v) for k, v in hist.items() if k is not None)[:14])
            pr.e.restore(snap)
            continue
        _, ip0 = vc.read_m64(a.refs + il)
        ip = ip0[3:]
        ref = pr.run(snap, ip, a1, seed=seed)
        if a.cmd == "milestones":
            w = pr.run(snap, wr_pads, a1)
            print(f"{name} a1=f{a1} WR {fmt(w)}")
            print(f"{name}            IL {fmt(ref)}   (IL seed {seed:#06x} poked: DIAGNOSTIC)")
        elif a.cmd == "reflect":
            print(f"{name} IL ref: {fmt(ref)}")
            for acc, d in ((13, 0), (13, 2), (13, 3), (13, 10), (42, 0), (42, 12)):
                r = pr.run(snap, ip, a1, seed=seed, poke=(99, acc, d))
                print(f"   return swing := {acc}.0/delay {d:>2}: launch=+{r['launch']} star=+{r['star']} first divergence {first_div(ref, r)}")
        elif a.cmd == "force":
            live = pr.run(snap, ip, a1)
            forced = pr.run(snap, ip, a1, force=[(42, 0), (13, 5)])
            print(f"{name} IL ref           : {fmt(ref)}")
            print(f"{name} IL pads @ live   : {fmt(live)}")
            print(f"{name} live + 2 forced  : {fmt(forced)}\n      first divergence vs ref: {first_div(ref, forced)}")
        pr.e.restore(snap)


if __name__ == "__main__":
    main()
