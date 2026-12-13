#!/usr/bin/env python3
"""Post-SL US 120-star audit & 0f-hub TTC +117 fast-draw seed builder.

Pure Python/WASM read-only audit + controller-input-only seed export (zero RAM
edits, preserves cf & 4 == 4, Frame-0 verified). Never launches atlas_search.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

import midlevel_0f as mid  # noqa: E402
import venturi_cli as vc  # noqa: E402
from ttc_pendulum_probe import ILS, Probe, REFS, launch_rel  # noqa: E402

Pad = Tuple[int, int, int]

# Verified 0f-hub controller-input edits on us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64
# that preserve L14A1 entry frame (0f cost), ttc_speed == 2 (random), and cf & 4 == 4,
# while landing on fast pendulum draws on the first controllable frame (a1 + 39).
TTC_FASTDRAW_SEEDS: Dict[str, Dict[str, object]] = {
    "s4_9071": {
        "star": "S4",
        "visit": "V094",
        "expect_stars_seed": 114,
        "expect_stars_goal": 115,
        "goal_spec": "stars:115+TTC:4",
        "k_frame": 122062,
        "a1_frame": 122079,
        "seed_frames": 122118,  # a1 + 39 (first controllable frame in L14A1)
        "guide_to": 122366,     # WR Star 115 grab
        "expected_k_rng": 0x9071,
        "expected_il_launch": 117,
        "edits": [
            (121932, (0, -8, 67)),  # stk1_+0_+8 in L6A2 hub walk
        ],
    },
    "s4_d218": {
        "star": "S4",
        "visit": "V094",
        "expect_stars_seed": 114,
        "expect_stars_goal": 115,
        "goal_spec": "stars:115+TTC:4",
        "k_frame": 122062,
        "a1_frame": 122079,
        "seed_frames": 122118,
        "guide_to": 122366,
        "expected_k_rng": 0xD218,
        "expected_il_launch": 117,
        "edits": [
            (121935, (0, -45, -51)),
            (121936, (0, -45, -52)),
            (121938, (0, 28, 64)),
        ],
    },
    "s2_34cf": {
        "star": "S2",
        "visit": "V096",
        "expect_stars_seed": 116,
        "expect_stars_goal": 117,
        "goal_spec": "stars:117+TTC:2",
        "k_frame": 123364,
        "a1_frame": 123381,
        "seed_frames": 123420,  # a1 + 39
        "guide_to": 123559,     # WR Star 117 grab
        "expected_k_rng": 0x34CF,
        "expected_il_launch": 117,
        "edits": [
            (123234, (0, -8, 63)),  # dust_off-1.5 in L6A2 hub walk
        ],
    },
    "s5_b050": {
        "star": "S5",
        "visit": "V097",
        "expect_stars_seed": 117,
        "expect_stars_goal": 118,
        "goal_spec": "stars:118+TTC:5",
        "k_frame": 123966,
        "a1_frame": 123983,
        "seed_frames": 124022,  # a1 + 39
        "guide_to": 124187,     # WR Star 118 grab
        "expected_k_rng": 0xB050,
        "expected_il_launch": 109,  # (42,0),(42,0) on IL pads; first draw (42,0) unlocked!
        "edits": None,  # resolved dynamically via walkdust composer if requested
    },
}

BONK_ACTS = {
    0x010208B0, 0x010208B1, 0x010208B2,
    0x00020462, 0x00020463, 0x00020466,
}
LEDGE_ACTS = {0x0800034B, 0x00000340, 0x00000341}


def apply_pad_edits(pads: Sequence[Pad], edits: Sequence[Tuple[int, Pad]]) -> List[Pad]:
    """Return a copy of `pads` with exact 0-based frame replacements applied."""
    out = list(pads)
    for frame_idx, pad in edits:
        if not (0 <= frame_idx < len(out)):
            raise IndexError(f"Edit frame {frame_idx} out of range [0, {len(out)})")
        out[frame_idx] = (int(pad[0]), int(pad[1]), int(pad[2]))
    return out


def write_us_m64(path: Path, pads: Sequence[Pad], template_hdr: bytes) -> None:
    """Write a canonical v3 US .m64 with updated sample/VI counts."""
    import struct

    hdr = bytearray(template_hdr[:1024])
    if len(hdr) < 1024:
        hdr.extend(b"\x00" * (1024 - len(hdr)))
    n = len(pads)
    struct.pack_into("<I", hdr, 0x0C, n * 2)  # length_vis (canonical 2 VI/sample)
    struct.pack_into("<I", hdr, 0x18, n)      # length_samples
    body = b"".join(struct.pack(">Hbb", b & 0xFFFF, sx, sy) for b, sx, sy in pads)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(hdr) + body)


def build_ttc_seed(
    wr_path: Path,
    seed_key: str,
    out_path: Path,
    *,
    refs_dir: Path = Path(REFS),
    verify_il_draw: bool = True,
) -> Dict[str, object]:
    """Build and Frame-0 verify a 0f-hub TTC fast-draw --seed .m64."""
    spec = TTC_FASTDRAW_SEEDS[seed_key]
    if spec["edits"] is None:
        raise ValueError(f"Seed {seed_key} has no static edits configured")

    hdr, base_pads = vc.read_m64(str(wr_path))
    seed_len = int(spec["seed_frames"])
    k_frame = int(spec["k_frame"])
    a1_frame = int(spec["a1_frame"])
    edits: List[Tuple[int, Pad]] = list(spec["edits"])  # type: ignore[arg-type]

    mod_pads = apply_pad_edits(base_pads[:seed_len], edits)
    write_us_m64(out_path, mod_pads, hdr)

    # Frame-0 WASM verification from power-on, zero RAM edits
    probe = Probe(str(out_path))
    e = probe.e
    e.run_to(probe.mp, k_frame)
    k_rng = e.st.rng
    k_cf = mid._read_cf(e.game, e.A)
    k_zone = (e.st.level, e.st.area)
    k_snap = e.snapshot()

    e.run_to(probe.mp, a1_frame)
    a1_zone = (e.st.level, e.st.area)
    a1_ttc = e.st.ttc_speed
    a1_rng = e.st.rng
    a1_cf = mid._read_cf(e.game, e.A)

    e.run_to(probe.mp, seed_len)
    end_zone = (e.st.level, e.st.area)
    end_stars = e.st.stars
    end_cf = mid._read_cf(e.game, e.A)
    end_act = e.st.action

    assert k_zone == (14, 2), f"{seed_key}: expected L14A2 at K={k_frame}, got {k_zone}"
    assert k_rng == int(spec["expected_k_rng"]), (
        f"{seed_key}: expected K rng {hex(int(spec['expected_k_rng']))}, got {hex(k_rng)}"
    )
    assert k_cf & 4 == 4, f"{seed_key}: cf & 4 != 4 at K ({k_cf})"
    assert a1_zone == (14, 1) and a1_ttc == 2, (
        f"{seed_key}: expected L14A1 ttc_speed=2 at a1={a1_frame}, got {a1_zone} ttc={a1_ttc}"
    )
    assert end_zone == (14, 1) and end_stars == int(spec["expect_stars_seed"]), (
        f"{seed_key}: expected L14A1 stars={spec['expect_stars_seed']} at end, got {end_zone} st={end_stars}"
    )
    assert end_cf & 4 == 4, f"{seed_key}: cf & 4 != 4 at end ({end_cf})"

    il_redraws = None
    il_launch = None
    if verify_il_draw:
        movie = next(m for n, m, _, _ in ILS if n == spec["star"])
        il_pads = vc.read_m64(str(refs_dir / movie))[1][3:]
        obs = probe.run(k_snap, il_pads, a1_frame)
        il_redraws = obs["redraws"][:2]
        il_launch = launch_rel(obs["redraws"])
        assert il_launch == int(spec["expected_il_launch"]), (
            f"{seed_key}: expected IL launch {spec['expected_il_launch']}, got {il_launch} ({il_redraws})"
        )

    return {
        "seed_key": seed_key,
        "out_path": str(out_path),
        "frames": seed_len,
        "k_frame": k_frame,
        "k_rng": f"0x{k_rng:04x}",
        "a1_frame": a1_frame,
        "a1_rng": f"0x{a1_rng:04x}",
        "a1_ttc_speed": a1_ttc,
        "end_stars": end_stars,
        "end_cf": end_cf,
        "end_action": f"0x{end_act:08x}",
        "il_redraws": il_redraws,
        "il_launch": il_launch,
        "edits": [{"frame": f, "pad": list(p)} for f, p in edits],
    }


def audit_postsl_visits(m64_path: Path, start_frame: int = 105828) -> List[Dict[str, object]]:
    """Audit every post-SL visit from `start_frame` through Grand Star."""
    probe = Probe(str(m64_path))
    e = probe.e
    pads = probe.mp
    e.run_to(pads, start_frame)

    prev_z = (e.st.level, e.st.area)
    prev_st = e.st.stars
    visits: List[Dict[str, object]] = []
    cur: Dict[str, object] = {
        "start": start_frame,
        "course_lvl": None,
        "course_entry": None,
        "a1": None,
        "grabs": [],
        "fall_star": 0,
        "idle_in_level": 0,
        "bonk": 0,
        "ledge": 0,
    }

    while e.frame < len(pads):
        f = e.frame
        z = (e.st.level, e.st.area)
        st = e.st.stars
        act = e.st.action
        if z != prev_z:
            if prev_z[0] == 6 and z[0] != 6:
                cur["course_lvl"] = z[0]
                cur["course_entry"] = f
                if z[1] == 1:
                    cur["a1"] = f
            elif z[0] == prev_z[0] and prev_z[1] == 2 and z[1] == 1 and cur["a1"] is None:
                cur["a1"] = f
            elif prev_z[0] != 6 and z[0] == 6:
                cur["end"] = f
                cur["end_rng"] = f"0x{e.st.rng:04x}"
                cur["end_cf"] = mid._read_cf(e.game, e.A)
                visits.append(_finalize_visit(cur))
                cur = {
                    "start": f,
                    "course_lvl": None,
                    "course_entry": None,
                    "a1": None,
                    "grabs": [],
                    "fall_star": 0,
                    "idle_in_level": 0,
                    "bonk": 0,
                    "ledge": 0,
                }
        if st > prev_st:
            cur["grabs"].append({"frame": f, "stars": st, "action": f"0x{act:08x}", "level": z[0], "area": z[1]})  # type: ignore[union-attr]
        if act == 0x00001904:
            cur["fall_star"] = int(cur["fall_star"]) + 1
        if act in BONK_ACTS:
            cur["bonk"] = int(cur["bonk"]) + 1
        if act in LEDGE_ACTS:
            cur["ledge"] = int(cur["ledge"]) + 1
        if act == 0x0C400201 and z[0] != 6:
            cur["idle_in_level"] = int(cur["idle_in_level"]) + 1
        prev_z, prev_st = z, st
        e.step(pads[f])

    cur["end"] = len(pads) - 1
    cur["end_rng"] = f"0x{e.st.rng:04x}"
    cur["end_cf"] = mid._read_cf(e.game, e.A)
    visits.append(_finalize_visit(cur))
    return visits


def _finalize_visit(cur: Dict[str, object]) -> Dict[str, object]:
    start = int(cur["start"])
    ce = int(cur["course_entry"]) if cur["course_entry"] is not None else start
    a1 = int(cur["a1"]) if cur["a1"] is not None else ce
    end = int(cur["end"])
    grabs: List[Dict[str, object]] = cur["grabs"]  # type: ignore[assignment]
    cur["total_frames"] = end - start
    cur["hub_frames"] = ce - start
    cur["sel_frames"] = a1 - ce
    cur["play_frames"] = end - a1
    cur["exit_minus_grab"] = (end - int(grabs[-1]["frame"])) if grabs else -1
    return cur


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_aud = sub.add_parser("audit", help="Audit all post-SL visits of a US 120-star .m64")
    p_aud.add_argument("m64", type=Path)
    p_aud.add_argument("--start", type=int, default=105828)
    p_aud.add_argument("--json-out", type=Path)

    p_seed = sub.add_parser("build-ttc-seeds", help="Build and verify 0f-hub TTC +117 fast-draw seeds")
    p_seed.add_argument("wr", type=Path)
    p_seed.add_argument("--out-dir", type=Path, required=True)
    p_seed.add_argument("--keys", default="s4_9071,s4_d218,s2_34cf")

    args = ap.parse_args()
    if args.cmd == "audit":
        visits = audit_postsl_visits(args.m64, start_frame=args.start)
        if args.json_out:
            args.json_out.write_text(json.dumps(visits, indent=2) + "\n")
        for i, v in enumerate(visits):
            print(
                f"{i:2d} L{v['course_lvl'] or 0:2d} {v['start']:6d}..{v['end']:6d} "
                f"tot={v['total_frames']:4d} hub={v['hub_frames']:3d} sel={v['sel_frames']:2d} "
                f"play={v['play_frames']:4d} ex-g={v['exit_minus_grab']:4d} fall={v['fall_star']:2d} "
                f"idle={v['idle_in_level']:2d} bonk={v['bonk']:2d} cf={v['end_cf']}"
            )
        return 0

    if args.cmd == "build-ttc-seeds":
        results = []
        for key in [k.strip() for k in args.keys.split(",") if k.strip()]:
            spec = TTC_FASTDRAW_SEEDS[key]
            out_name = f"us_v135_cf4_ttc_{key}_0fhub_seed_{spec['seed_frames']}.m64"
            res = build_ttc_seed(args.wr, key, args.out_dir / out_name)
            results.append(res)
            print(
                f"BUILT {key:8s} -> {out_name} (len={res['frames']} K_rng={res['k_rng']} "
                f"a1_ttc={res['a1_ttc_speed']} IL_launch={res['il_launch']} cf={res['end_cf']})"
            )
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
