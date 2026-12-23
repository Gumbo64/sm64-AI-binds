#!/usr/bin/env python3
"""Compare US power-on movies against TASVideos 7310M at every camera switch and star.

Run with the Venturi Python environment. Frame F is the state after F inputs.
Visit IDs and cuts come from the same replay loop as vi_scorer. A visit owns
post-input states (start_f, end_f]. Compare offsets within each visit so a
faster earlier course cannot move a switch to a different gameplay frame.
Use --exact-windows to require the same absolute switch frames as well.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from venturi_lib.m64 import CliError, detect_rom, read_m64

REFERENCE_SHA256 = "15ad73b1334634632f08712b0f3d7a706971067b8e11e5ae1c212af04d29f1f4"


class _Trace:
    """Observe segment_db's single continuous replay, including non-scoring warps."""

    def __init__(self):
        from venturi_cli import Emu

        self.emu = Emu("us")
        self.masks = self.emu.course_masks()
        self.stars = []
        self.switches = []
        self.levels = []
        self.cf4 = bytearray([self.emu.st.camera_selection_flags & 4])

    def step_game(self, pad):
        self.emu.step(pad)
        st, f = self.emu.st, self.emu.frame
        mode = st.camera_selection_flags & 4
        if mode != self.cf4[-1]:
            self.switches.append(dict(frame=f, cf4=mode, level=st.level, area=st.area, stars=st.stars))
        self.cf4.append(mode)
        if not self.levels or self.levels[-1][1] != st.level:
            self.levels.append((f, st.level))
        if st.stars != len(self.stars):
            masks = self.emu.course_masks()
            added = [(course, bit + 1) for course, mask in masks.items()
                     for bit in range(7) if mask & ~self.masks[course] & (1 << bit)]
            if len(added) != 1 or st.stars != len(self.stars) + 1:
                raise ValueError(f"unexpected save change at f{f}: {added}")
            course, bit = added[0]
            self.stars.append(dict(number=st.stars, frame=f, course=course, bit=bit,
                                   level=st.level, area=st.area, cf4=mode))
            self.masks = masks


def trace(path: Path) -> dict:
    from gpu_matrix import segment_db

    header, pads = read_m64(path)
    _, info, problems = detect_rom(header, len(pads), "us")
    if problems or info["controllers"] != 1 or path.stat().st_size != 1024 + 4 * len(pads):
        raise ValueError(f"invalid single-controller US movie {path}: {problems}")
    obs = _Trace()
    bounds = list(segment_db.iter_boundaries(obs, obs.emu.st, pads))
    if len(obs.stars) != 120 or not bounds[-1]["grand_star_f"] or not obs.switches:
        raise ValueError(f"{path}: missing stars, Grand Star or camera initialization")
    boot = obs.switches[0]["frame"]
    if obs.cf4[0] != 0 or obs.switches[0]["cf4"] != 4 or obs.stars[0]["frame"] < boot:
        raise ValueError(f"{path}: unexpected boot camera sequence")

    # Include both edges of every interval explicitly, including a mode held
    # through the last input. The initial zero before camera setup is separate.
    edges = [s["frame"] for s in obs.switches] + [len(pads) + 1]
    windows = [[a, b - 1] for a, b in zip(edges, edges[1:]) if obs.cf4[a] == 0]
    visits = []
    for i, (left, right) in enumerate(zip(bounds, bounds[1:])):
        a, b = left["frame"], right["frame"]
        vid = f"V{i:03d}"
        if right["course_entry_f"] is None:
            raise ValueError(f"{path}: missing course entry at {vid}")
        stars = [s for s in obs.stars if a < s["frame"] <= b]
        for s in stars:
            s["visit"] = vid
        levels = [segment_db.LEVEL_NAMES.get(lv, f"L{lv}") for f, lv in obs.levels
                  if a < f <= b and lv not in (*segment_db.HUB_LEVELS, 1)]
        visits.append(dict(
            visit=vid, levels=levels, start_f=a, end_f=b, entry_f=right["course_entry_f"],
            cf4_in=obs.cf4[a], cf4_entry=obs.cf4[right["course_entry_f"]], cf4_out=obs.cf4[b],
            switches=[{**s, "offset": s["frame"] - a} for s in obs.switches if a < s["frame"] <= b],
            fixed_offsets=[[max(lo, a + 1) - a, min(hi, b) - a] for lo, hi in windows if lo <= b and hi > a],
            stars=[s["number"] for s in stars],
        ))
    data = path.read_bytes()
    grand = bounds[-1]["grand_star_f"]
    return dict(file=path.name, sha256=hashlib.sha256(data).hexdigest(), inputs=len(pads),
                grand_star_first_hit=grand, grand_star_cf4=obs.cf4[grand], boot_zero=[0, boot - 1],
                fixed_windows=windows, fixed_input_sha256=[
                    hashlib.sha256(data[1024 + 4 * (a - 1):1024 + 4 * b]).hexdigest() for a, b in windows],
                switches=obs.switches, visits=visits, stars=obs.stars)


def visit_signature(v):
    return (v["visit"], v["levels"], v["stars"], v["cf4_in"], v["cf4_entry"], v["cf4_out"],
            v["fixed_offsets"], [(s["offset"], s["cf4"], s["level"], s["area"], s["stars"])
                                 for s in v["switches"]])


def star_signature(s):
    return tuple(s[k] for k in ("number", "visit", "course", "bit", "level", "area", "cf4"))


def compare(ref, movie, *, exact_windows=False):
    """Fail closed on missing/extra visits, star reordering or even a one-frame bit change."""
    rv, mv = ref["visits"], movie["visits"]
    rs, ms = ref["stars"], movie["stars"]
    bad_visits = [v["visit"] for i, v in enumerate(rv)
                  if i >= len(mv) or visit_signature(v) != visit_signature(mv[i])]
    bad_stars = [s["number"] for i, s in enumerate(rs)
                 if i >= len(ms) or star_signature(s) != star_signature(ms[i])]
    fixed_visits = [v["visit"] for v in rv if v["fixed_offsets"]]
    fixed_stars = [s["number"] for s in rs if s["cf4"] == 0]
    n_fixed = sum(b - a + 1 for a, b in ref["fixed_windows"])
    matched = sum(min(b, d) - max(a, c) + 1
                  for v, w in zip(rv, mv) if v["visit"] == w["visit"]
                  for a, b in v["fixed_offsets"] for c, d in w["fixed_offsets"]
                  if max(a, c) <= min(b, d))
    checks = dict(
        reference_7310m=ref["sha256"] == REFERENCE_SHA256,
        boot=ref["boot_zero"] == movie["boot_zero"],
        visits=len(rv) == len(mv) == 100 and not bad_visits,
        stars=len(rs) == len(ms) == 120 and not bad_stars,
        grand_star=ref["grand_star_cf4"] == movie["grand_star_cf4"],
        fixed_frames=n_fixed > 0 and matched == n_fixed,
    )
    same_windows = ref["fixed_windows"] == movie["fixed_windows"]
    if exact_windows:
        checks["absolute_windows"] = same_windows
    return {"pass": all(checks.values()), "checks": checks,
            "fixed_frames": n_fixed, "matched_fixed_frames": matched,
            "fixed_visits": fixed_visits, "matched_fixed_visits": len(set(fixed_visits) - set(bad_visits)),
            "fixed_stars": fixed_stars, "matched_fixed_stars": len(set(fixed_stars) - set(bad_stars)),
            "mismatched_visits": bad_visits, "mismatched_stars": bad_stars,
            "identical_absolute_windows": same_windows,
            "identical_fixed_inputs": ref["fixed_input_sha256"] == movie["fixed_input_sha256"]}


def audit(reference, candidate, *, exact_windows=False, **controls):
    ref = trace(Path(reference))
    if ref["sha256"] != REFERENCE_SHA256:
        raise ValueError("expected the original US TASVideos 7310M replay")
    test = trace(Path(candidate))
    result = compare(ref, test, exact_windows=exact_windows)
    result.update(reference=ref, candidate=test, controls={}, zero_ram_edits=True,
                  convention="Post-input frames, inclusive ranges. Gameplay starts at camera initialization. "
                             "Compare cf & 4 at every visit-relative offset and every saved star.")
    for role, path in controls.items():
        if path:
            control = trace(Path(path))
            result["controls"][role] = {"comparison": compare(ref, control, exact_windows=exact_windows),
                                        "movie": control}
    return result


def print_table(result):
    movies = {"7310M": result["reference"], **{k: v["movie"] for k, v in result["controls"].items()},
              "candidate": result["candidate"]}
    print("cf & 4   0 Fixed   4 Mario   V000 begins before camera initialization")
    print("Visit  Route         " + " ".join(f"{k:>10}" for k in movies) +
          "  Pickup # course:star @7310M-frame [cf4 in column order]")
    for i, visit in enumerate(result["reference"]["visits"]):
        modes = []
        for m in movies.values():
            if i >= len(m["visits"]):
                modes.append("-")
                continue
            v = m["visits"][i]
            modes.append(">".join(map(str, [v["cf4_in"]] + [s["cf4"] for s in v["switches"]])))
        pickups = []
        for n in visit["stars"]:
            s = result["reference"]["stars"][n - 1]
            label = "100c" if s["bit"] == 7 else f"S{s['bit']}"
            bits = "/".join(str(m["stars"][n - 1]["cf4"]) for m in movies.values())
            pickups.append(f"{n:03d} {s['course']}:{label}@{s['frame']} [{bits}]")
        print(f"{visit['visit']:<6} {'>'.join(visit['levels']):<13} " +
              " ".join(f"{c:>10}" for c in modes) + "  " + "  ".join(pickups))
    grand = " ".join(f"{m['grand_star_cf4']:>10}" for m in movies.values())
    print(f"V099   Grand Star    {grand}  first_hit " +
          " ".join(f"{k}={m['grand_star_first_hit']}" for k, m in movies.items()))
    for k, m in movies.items():
        print(f"{k}  boot={m['boot_zero']}  fixed={m['fixed_windows']}")
    print(f"pass={result['pass']}  fixed_frames={result['matched_fixed_frames']}/{result['fixed_frames']}  "
          f"visits={result['matched_fixed_visits']}/{len(result['fixed_visits'])}  "
          f"stars={result['matched_fixed_stars']}/{len(result['fixed_stars'])}  "
          f"absolute_windows={result['identical_absolute_windows']}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--us-frames", type=Path)
    parser.add_argument("--us-vi", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--exact-windows", action="store_true",
                        help="also require all switches at the reference's absolute input frames")
    args = parser.parse_args()
    try:
        result = audit(args.reference, args.candidate, exact_windows=args.exact_windows,
                       us_frames=args.us_frames, us_vi=args.us_vi)
    except (CliError, OSError, ValueError) as exc:
        parser.error(str(exc))
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print_table(result)
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
