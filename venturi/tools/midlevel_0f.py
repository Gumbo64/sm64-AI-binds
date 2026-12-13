#!/usr/bin/env python3
"""Turnkey 0f mid-level RNG manip & Class-C divergence absorption tool (`venturi_cli.py midlevel-0f`).

Implements the measured high-yield 0f mid-level perturbation hierarchy (from `midlevel_0f_survey.json`
and our TTC / HMC:100c Class-C breakthroughs):
  - `stick1`:  1-frame stick micro-nudges (+-1, +-2, +-3, +-8) — 70%+ trajectory preservation,
               highest yield on non-snow courses where buttons produce 0 shifts.
  - `wiggle2`: 2-frame zero-net-impulse stick wiggles ((+d,0),(-d,0) etc. for d in {2,4,8,16}) —
               highest mid-level RNG shift yield while keeping net velocity/position intact.
  - `cam`:     1-frame camera taps (C-up/C-down/C-left/C-right/R) — highest yield in snow zones
               (CCM L5A1, SL L10A1 via envfx_snow.c), checked for camera_selection_flags (`cf`) safety.
  - `btn`:     1-frame action button taps (A/B/Z) — e.g. BitFS Z-tap / dust triggers.

Subcommands:
  mine    Scan a frame span [F0..F1] for 0f mid-level perturbations that preserve (level, area, stars,
          cf) and position within `--max-dist` while shifting gRandomSeed16 (mod 65114). Outputs a
          reusable JSON toggle bank compatible with `solve` and `gpu_0f_mitm.py`.
  solve   Meet-in-the-middle (1-site & 2-site) exact RNG target/basin solver over a mined bank (or
          inline span), verifying every hit via real WASM replay and writing a zero-RAM-edit `.m64`.
  absorb  Class-C mid-level divergence absorber: given a spliced/diverging movie and reference movie,
          sweeps 0f perturbations in `[F_div - window .. F_div]` to absorb a mid-level divergence
          (e.g. Bomp knockback, gt-1 drift, coin scatter) and keep tracking the reference.

Always uses `multiprocessing.get_context("spawn")` (never `fork`, which deadlocks WASM) and
absolute paths inside worker initializers. Zero RAM edits in any exported `.m64`.
"""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing as mp
import os
import struct
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
JP_PORT_DIR = os.path.join(THIS_DIR, "jp_port")
GPU_MATRIX_DIR = os.path.join(THIS_DIR, "gpu_matrix")
for _d in (THIS_DIR, JP_PORT_DIR, GPU_MATRIX_DIR):
    if _d not in sys.path:
        sys.path.insert(0, _d)

RNG_CYCLE_LEN = 65114

CAM_BUTTONS: Tuple[Tuple[str, int], ...] = (
    ("cu", 0x0008),
    ("cd", 0x0004),
    ("cl", 0x0002),
    ("cr", 0x0001),
    ("r", 0x0010),
)

ACT_BUTTONS: Tuple[Tuple[str, int], ...] = (
    ("a", 0x8000),
    ("b", 0x4000),
    ("z", 0x2000),
)

STICK1_DELTAS: Tuple[Tuple[int, int], ...] = (
    (1, 0), (-1, 0), (0, 1), (0, -1),
    (2, 0), (-2, 0), (0, 2), (0, -2),
    (3, 0), (-3, 0), (0, 3), (0, -3),
    (8, 0), (-8, 0), (0, 8), (0, -8),
)

WIGGLE2_DELTAS: Tuple[Tuple[int, int], ...] = (
    (2, 0), (-2, 0), (0, 2), (0, -2),
    (4, 0), (-4, 0), (0, 4), (0, -4),
    (8, 0), (-8, 0), (0, 8), (0, -8),
    (16, 0), (-16, 0), (0, 16), (0, -16),
)

DEFAULT_MODES = ("stick1", "wiggle2", "cam")
ALL_MODES = ("stick1", "wiggle2", "cam", "btn")
# Opt-in modes (never part of 'all' so legacy banks stay byte-identical): `walkdust` needs live Mario state.
EXTRA_MODES = ("walkdust",)
KNOWN_MODES = ALL_MODES + EXTRA_MODES

# walkdust (REPORT_fable_propagation_review_v114 §1.2): act_walking sets PARTICLE_DUST when
# `intendedMag - forwardVel > 16` (mario_actions_moving.c:830); one dust frame = 2 white puffs x
# obj_translate_xz_random = exactly 4 RNG calls. Eligible only while forwardVel < 16 (intendedMag <= 32).
ACT_WALKING = 0x04000440
WALKDUST_THRESHOLD = 16.0
WALKDUST_MAX_FVEL = 16.0


def clamp_stick(v: int) -> int:
    return max(-128, min(127, int(v)))


def build_rng_index() -> Dict[int, int]:
    """Map every reachable SM64 gRandomSeed16 value to its index in the 65,114-state LFSR cycle."""
    idx: Dict[int, int] = {}
    r = 0
    for i in range(RNG_CYCLE_LEN):
        idx[r] = i
        if r == 0x560A:
            r = 0
        s0 = (r & 0xFF) << 8
        s0 = s0 ^ r
        r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = ((s0 & 0xFF) << 1) ^ r
        s1 = (s0 >> 1) ^ 0xFF80
        if (s0 & 1) == 0:
            r = 0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
        else:
            r = s1 ^ 0x8180
        r &= 0xFFFF
    return idx


def parse_modes(modes_str: str) -> Tuple[str, ...]:
    if not modes_str or modes_str.strip().lower() == "all":
        return ALL_MODES
    out: List[str] = []
    for tok in modes_str.split(","):
        t = tok.strip().lower()
        if not t:
            continue
        if t not in KNOWN_MODES:
            raise ValueError(f"unknown perturbation mode {t!r}; choose from {KNOWN_MODES} or 'all'")
        if t not in out:
            out.append(t)
    if not out:
        raise ValueError("at least one perturbation mode is required")
    return tuple(out)


def parse_target_rngs(spec: Optional[str], target_json: Optional[str] = None) -> List[int]:
    """Parse comma-separated hex/dec RNG seeds and/or a JSON file with `target_seeds` / `passing_seeds`."""
    seeds: List[int] = []
    seen = set()

    def _add(val: Any) -> None:
        if isinstance(val, str):
            v = int(val.strip(), 0) & 0xFFFF
        else:
            v = int(val) & 0xFFFF
        if v not in seen:
            seen.add(v)
            seeds.append(v)

    if spec:
        for tok in spec.split(","):
            t = tok.strip()
            if t:
                _add(t)

    if target_json:
        with open(target_json, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            for x in data:
                _add(x)
        elif isinstance(data, dict):
            for key in ("target_seeds", "passing_seeds", "seeds", "top_seeds"):
                if key in data and isinstance(data[key], list):
                    for x in data[key]:
                        _add(x)
            if "passing_edges" in data and isinstance(data["passing_edges"], list):
                for e in data["passing_edges"]:
                    if isinstance(e, dict) and "rng_in" in e:
                        _add(e["rng_in"])
            # seed_census.py output: "passing": [{"seed": ..}, ...]
            if "passing" in data and isinstance(data["passing"], list):
                for e in data["passing"]:
                    if isinstance(e, dict) and "seed" in e:
                        _add(e["seed"])
    return seeds


def parse_target_set(spec: Optional[str], target_json: Optional[str] = None) -> List[int]:
    """`--target-seeds` accepts an inline list OR a file (JSON as in parse_target_rngs, or plain text seeds)."""
    if spec and os.path.isfile(spec):
        with open(spec, "r", encoding="utf-8") as f:
            raw = f.read()
        try:
            json.loads(raw)
            out = parse_target_rngs(None, spec)
        except ValueError:
            out = parse_target_rngs(",".join(raw.replace(",", " ").split()), None)
        extra = parse_target_rngs(None, target_json) if target_json else []
        return out + [x for x in extra if x not in set(out)]
    return parse_target_rngs(spec, target_json)


def stick_to_intended_mag(sx: int, sy: int) -> float:
    """SM64 adjust_analog_stick + update_mario_joystick_inputs: raw stick -> MarioState.intendedMag."""
    def _adj(v: int) -> int:
        if v <= -8:
            return v + 6
        if v >= 8:
            return v - 6
        return 0
    ax, ay = _adj(int(sx)), int(_adj(int(sy)))
    mag = math.sqrt(ax * ax + ay * ay)
    if mag > 64.0:
        mag = 64.0
    return (mag / 64.0) * (mag / 64.0) * 64.0 / 2.0


def _scale_stick_to_mag(sx: int, sy: int, target_im: float) -> Optional[Tuple[int, int]]:
    """Raw stick on the same heading whose intendedMag is as close as possible to `target_im`."""
    def _adj(v: int) -> int:
        return v + 6 if v <= -8 else (v - 6 if v >= 8 else 0)
    ax, ay = _adj(int(sx)), _adj(int(sy))
    cur = math.hypot(ax, ay)
    if cur <= 0.0 or target_im <= 0.0:
        return None
    want = math.sqrt(max(0.0, min(32.0, target_im)) * 128.0)
    k = want / cur
    best = None
    for rx in (math.floor(ax * k), math.ceil(ax * k)):
        for ry in (math.floor(ay * k), math.ceil(ay * k)):
            if rx == 0 and ry == 0:
                continue
            nx = clamp_stick(rx + (6 if rx > 0 else -6 if rx < 0 else 0))
            ny = clamp_stick(ry + (6 if ry > 0 else -6 if ry < 0 else 0))
            im = stick_to_intended_mag(nx, ny)
            err = abs(im - target_im)
            if best is None or err < best[0]:
                best = (err, nx, ny)
    return None if best is None else (best[1], best[2])


def walkdust_targets(fvel: float) -> List[Tuple[str, float]]:
    """Target intendedMag values that put `im - fv'` just below / above the 16.0 dust threshold.

    fv' (post update_walking_speed) is estimated as `fv + 1.1 - fv/43` while accelerating; the real
    replay decides, the ladder brackets the estimate on both sides."""
    fv_est = fvel + 1.1 - fvel / 43.0
    out = []
    for tag, off in (("off", -1.5), ("off", -0.5), ("on", 0.5), ("on", 1.5)):
        im = fv_est + WALKDUST_THRESHOLD + off
        if fv_est < im <= 32.0:
            out.append((f"{tag}{off:+.1f}", im))
    return out


def walkdust_eligible(action: Optional[int], fvel: Optional[float]) -> bool:
    return action is not None and fvel is not None and int(action) == ACT_WALKING and 0.0 <= float(fvel) < WALKDUST_MAX_FVEL


def generate_candidates_for_frame(
    pads_raw: Sequence[Tuple[int, int, int]],
    rel_idx: int,
    modes: Sequence[str],
    extra_stick_deltas: Sequence[Tuple[int, int]] = (),
    walk_state: Optional[Tuple[int, float]] = None,
) -> List[Tuple[str, str, List[Tuple[int, int, int]]]]:
    """Generate `(kind, label, new_pads_raw)` 0f candidates anchored at `rel_idx`.

    Each candidate replaces `len(new_pads_raw)` frames in-place (0f cost).
    """
    b0, sx0, sy0 = pads_raw[rel_idx]
    cands: List[Tuple[str, str, List[Tuple[int, int, int]]]] = []
    seen_seqs = set()

    def _push(kind: str, label: str, seq: List[Tuple[int, int, int]]) -> None:
        key = tuple(seq)
        orig = tuple(pads_raw[rel_idx : rel_idx + len(seq)])
        if key == orig or key in seen_seqs:
            return
        seen_seqs.add(key)
        cands.append((kind, label, seq))

    if "stick1" in modes:
        for dx, dy in tuple(STICK1_DELTAS) + tuple(extra_stick_deltas):
            nx, ny = clamp_stick(sx0 + dx), clamp_stick(sy0 + dy)
            if (nx, ny) != (sx0, sy0):
                _push("stick1", f"stk1_{dx:+d}_{dy:+d}", [(b0, nx, ny)])

    if "wiggle2" in modes and rel_idx + 1 < len(pads_raw):
        b1, sx1, sy1 = pads_raw[rel_idx + 1]
        for dx, dy in WIGGLE2_DELTAS:
            nx0, ny0 = clamp_stick(sx0 + dx), clamp_stick(sy0 + dy)
            nx1, ny1 = clamp_stick(sx1 - dx), clamp_stick(sy1 - dy)
            # Keep true zero-net-impulse pairs when unclamped.
            if (nx0 - sx0) == -(nx1 - sx1) and (ny0 - sy0) == -(ny1 - sy1):
                if (nx0, ny0) != (sx0, sy0):
                    _push("wiggle2", f"wig2_{dx:+d}_{dy:+d}", [(b0, nx0, ny0), (b1, nx1, ny1)])

    if "cam" in modes:
        for name, bit in CAM_BUTTONS:
            _push("cam", f"cam_{name}", [(b0 ^ bit, sx0, sy0)])

    if "btn" in modes:
        for name, bit in ACT_BUTTONS:
            _push("btn", f"btn_{name}", [(b0 ^ bit, sx0, sy0)])

    if "walkdust" in modes and walk_state is not None and walkdust_eligible(*walk_state):
        # Same heading, magnitude moved across the `im - fv > 16` dust threshold (0f, accel preserved).
        for tag, im in walkdust_targets(float(walk_state[1])):
            st = _scale_stick_to_mag(sx0, sy0, im)
            if st is not None:
                _push("walkdust", f"dust_{tag}_m{st[0]:+d}_{st[1]:+d}", [(b0, st[0], st[1])])

    return cands


def _write_m64_preserving_header(src_m64: str, dst_m64: str, pads_raw: Sequence[Tuple[int, int, int]]) -> None:
    """Write a canonical `.m64` preserving the source's exact 0x400 header with updated frame/VI counts."""
    with open(src_m64, "rb") as f:
        hdr = bytearray(f.read(0x400))
    if len(hdr) < 0x400:
        raise ValueError(f"source m64 header too short ({len(hdr)} bytes): {src_m64}")
    n = len(pads_raw)
    struct.pack_into("<I", hdr, 0x18, n)  # input sample count
    struct.pack_into("<I", hdr, 0x0C, n * 2)  # VI count estimate
    os.makedirs(os.path.dirname(os.path.abspath(dst_m64)), exist_ok=True)
    with open(dst_m64, "wb") as f:
        f.write(hdr)
        buf = bytearray(4 * n)
        for i, (btn, sx, sy) in enumerate(pads_raw):
            struct.pack_into(">Hbb", buf, 4 * i, int(btn) & 0xFFFF, int(sx), int(sy))
        f.write(buf)


def apply_options_to_pads(
    pads_raw: Sequence[Tuple[int, int, int]],
    options: Sequence[Dict[str, Any]],
) -> List[Tuple[int, int, int]]:
    out = list(pads_raw)
    for opt in options:
        sf = int(opt["start_frame"])
        npads = opt["new_pads"]
        for j, p in enumerate(npads):
            out[sf + j] = (int(p[0]), int(p[1]), int(p[2]))
    return out


def find_mitm_candidates(
    sites: Sequence[Dict[str, Any]],
    base_rng: int,
    target_rngs: Sequence[int],
    rng_index: Dict[int, int],
    max_sites: int = 2,
    max_results: int = 64,
) -> List[Tuple[int, List[Dict[str, Any]]]]:
    """Find 1-site and 2-site additive MITM combos `(pred_rng, [opt, ...])` modulo 65,114."""
    if base_rng not in rng_index:
        return []
    base_idx = rng_index[base_rng]
    target_idx_to_seed: Dict[int, int] = {}
    for s in target_rngs:
        if s in rng_index:
            target_idx_to_seed[rng_index[s]] = s
    if not target_idx_to_seed:
        return []

    flat: List[Tuple[int, int, Dict[str, Any]]] = []
    for s_idx, site in enumerate(sites):
        for opt in site.get("options", []):
            dr = int(opt["delta_rng"]) % RNG_CYCLE_LEN
            if dr != 0:
                flat.append((s_idx, dr, opt))

    hits: List[Tuple[int, List[Dict[str, Any]]]] = []
    seen_keys = set()

    # 1-site exact hits
    for s_idx, dr, opt in flat:
        idx = (base_idx + dr) % RNG_CYCLE_LEN
        if idx in target_idx_to_seed:
            key = (s_idx, opt["label"])
            if key not in seen_keys:
                seen_keys.add(key)
                hits.append((target_idx_to_seed[idx], [opt]))
                if len(hits) >= max_results:
                    return hits

    if max_sites < 2 or not flat:
        return hits

    # 2-site MITM: group by delta_rng for O(N * |targets|) lookup
    by_dr: Dict[int, List[Tuple[int, Dict[str, Any]]]] = {}
    for s_idx, dr, opt in flat:
        by_dr.setdefault(dr, []).append((s_idx, opt))

    def _overlaps(o1: Dict[str, Any], o2: Dict[str, Any]) -> bool:
        a0 = int(o1["start_frame"])
        a1 = a0 + int(o1.get("replace_len", len(o1["new_pads"])))
        b0 = int(o2["start_frame"])
        b1 = b0 + int(o2.get("replace_len", len(o2["new_pads"])))
        return not (a1 <= b0 or b1 <= a0)

    for i, (s1, dr1, o1) in enumerate(flat):
        for t_idx, t_seed in target_idx_to_seed.items():
            need = (t_idx - base_idx - dr1) % RNG_CYCLE_LEN
            partners = by_dr.get(need)
            if not partners:
                continue
            for s2, o2 in partners:
                if s2 <= s1 or _overlaps(o1, o2):
                    continue
                key = (s1, o1["label"], s2, o2["label"])
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                hits.append((t_seed, [o1, o2]))
                if len(hits) >= max_results:
                    return hits

    return hits


def _load_rom_and_pads(m64_path: str, rom: str):
    import jp_core as jc
    from sm64_binds import SM64GameGenerator

    m64_abs = os.path.abspath(m64_path)
    _, pads = jc.load_m64(m64_abs)
    rom_path = jc.JP_ROM if rom == "jp" else jc.US_ROM
    addr = jc.JP if rom == "jp" else jc.US
    gen = SM64GameGenerator.from_file(rom_path)
    return jc, gen, addr, pads


def _read_cf(g: Any, addr: Dict[str, int]) -> int:
    cf_addr = addr.get("camera_selection_flags")
    if cf_addr is not None:
        return int(g.read_u8(cf_addr))
    # jp_core address maps name it `sSelectionFlags` (read via FastState, same as seed_census/inspect).
    # Before v115 this returned -1 for every jp_core map, silently disabling the cf bit-2 guard.
    if "sSelectionFlags" in addr:
        import jp_core as jc
        return int(jc.FastState(g, addr).camera_selection_flags)
    return -1


def _mine_worker(args):
    (
        rom,
        f_start,
        f_eval,
        f_mid,
        chunk_frames,
        base_snap,
        pads_raw,
        base_end_rng,
        base_mid_rng,
        base_end_pos,
        exp_level,
        exp_area,
        exp_stars,
        exp_cf,
        preserve_cf,
        max_dist,
        modes,
        max_opts_per_site,
    ) = args[:18]
    transfer = bool(args[18]) if len(args) > 18 else False
    base_entry_rng = int(args[19]) if len(args) > 19 else None

    import jp_core as jc
    import port_cf0_lockstep as pcl
    from sm64_binds import GamePad, SM64GameGenerator

    rng_index = build_rng_index()
    rom_path = jc.JP_ROM if rom == "jp" else jc.US_ROM
    addr = jc.JP if rom == "jp" else jc.US
    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, addr)
    pads_slice = [GamePad(b, sx, sy) for (b, sx, sy) in pads_raw]

    pcl._load_snap(g, base_snap)
    f0 = chunk_frames[0]
    f_last = chunk_frames[-1]
    for k in range(f0 - f_start):
        g.step_game(pads_slice[k])
    snaps = {}
    chunk_set = set(chunk_frames)
    for f in range(f0, f_last + 1):
        if f in chunk_set:
            snaps[f] = pcl._save_snap(g)
        g.step_game(pads_slice[f - f_start])

    base_end_idx = rng_index[base_end_rng]
    base_mid_idx = rng_index[base_mid_rng] if (f_mid is not None and base_mid_rng in rng_index) else None
    sites = []
    tested = 0
    preserved = 0
    transfer_rows: List[Dict[str, Any]] = []

    for f in chunk_frames:
        rel = f - f_start
        walk_state = None
        if "walkdust" in modes:
            pcl._load_snap(g, snaps[f])
            walk_state = (int(st.action), float(st.fvel))
        cands = generate_candidates_for_frame(pads_raw, rel, modes, walk_state=walk_state)
        opts = []
        seen_dr = {0}
        for kind, label, npads_raw in cands:
            if rel + len(npads_raw) > len(pads_slice):
                continue
            tested += 1
            pcl._load_snap(g, snaps[f])
            mid_rng = None
            cur_f = f
            for b, sx, sy in npads_raw:
                g.step_game(GamePad(b, sx, sy))
                cur_f += 1
                if f_mid is not None and cur_f == f_mid:
                    mid_rng = int(st.rng)
            for k in range(rel + len(npads_raw), f_eval - f_start):
                g.step_game(pads_slice[k])
                cur_f += 1
                if f_mid is not None and cur_f == f_mid:
                    mid_rng = int(st.rng)
            if st.level != exp_level or st.area != exp_area or st.stars != exp_stars:
                continue
            cf_now = _read_cf(g, addr)
            if preserve_cf and exp_cf >= 0 and (cf_now & 4) != (exp_cf & 4):
                continue
            ed = math.dist(st.pos, base_end_pos)
            if ed > max_dist:
                continue
            preserved += 1
            end_rng = int(st.rng)
            if end_rng not in rng_index:
                continue
            dr = (rng_index[end_rng] - base_end_idx) % RNG_CYCLE_LEN
            dr_mid = 0
            if base_mid_idx is not None and mid_rng is not None and mid_rng in rng_index:
                dr_mid = (rng_index[mid_rng] - base_mid_idx) % RNG_CYCLE_LEN
            if transfer and dr != 0:
                transfer_rows.append(
                    {
                        "entry_rng": base_entry_rng,
                        "exit_rng": end_rng,
                        "exit_rng_hex": f"0x{end_rng:04x}",
                        "delta_rng": int(dr),
                        "frame": f,
                        "mode": kind,
                        "label": label,
                        "end_dist": round(ed, 4),
                        "cf": cf_now,
                        "start_frame": f,
                        "replace_len": len(npads_raw),
                        "pad_edits": [[int(b), int(sx), int(sy)] for (b, sx, sy) in npads_raw],
                        "new_pads": [[int(b), int(sx), int(sy)] for (b, sx, sy) in npads_raw],
                    }
                )
            if dr == 0 and dr_mid == 0:
                continue
            if dr in seen_dr and dr_mid == 0:
                continue
            seen_dr.add(dr)
            opts.append(
                {
                    "label": label,
                    "kind": kind,
                    "cost_frames": 0,
                    "delta_rng": int(dr),
                    "delta_mid_rng": int(dr_mid),
                    "end_rng": end_rng,
                    "end_rng_hex": f"0x{end_rng:04x}",
                    "end_dist": round(ed, 4),
                    "cf": cf_now,
                    "start_frame": f,
                    "replace_len": len(npads_raw),
                    "new_pads": [[int(b), int(sx), int(sy)] for (b, sx, sy) in npads_raw],
                    "base_pads": [
                        [int(pads_raw[rel + j][0]), int(pads_raw[rel + j][1]), int(pads_raw[rel + j][2])]
                        for j in range(len(npads_raw))
                    ],
                }
            )
        if opts:
            opts.sort(key=lambda o: (o["end_dist"], 0 if o["kind"] == "wiggle2" else 1, o["label"]))
            sites.append(
                {
                    "site_id": f"mid0f_f{f}",
                    "visit_idx": -1,
                    "frame": f,
                    "kind": "mid_0f",
                    "options": opts[:max_opts_per_site],
                }
            )
    if transfer:
        return sites, tested, preserved, transfer_rows
    return sites, tested, preserved


def dedupe_transfer_rows(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Keep ONE row per distinct exit seed (closest end_dist, then earliest frame, then label)."""
    best: Dict[int, Dict[str, Any]] = {}
    for r in rows:
        k = int(r["exit_rng"])
        cur = best.get(k)
        key = (float(r.get("end_dist", 0.0)), int(r["frame"]), str(r["label"]))
        if cur is None or key < (float(cur.get("end_dist", 0.0)), int(cur["frame"]), str(cur["label"])):
            best[k] = dict(r)
    return sorted(best.values(), key=lambda r: (int(r["frame"]), int(r["delta_rng"])))


def absorb_rank(hit, coin_first, tolerance):
    """Use the same order before worker truncation and after merging."""
    rank = (not hit["same_stars"], not hit["same_zone"])
    if coin_first:
        rank += (hit["end_dist"] > tolerance, -hit["coins"])
    return rank + (-hit["furthest_ok"], hit["end_dist"], -hit["coins"])


def absorb_success(best, base_dist, tolerance, coin_first):
    if best is None:
        return False
    tracking = best["same_stars"] and best["end_dist"] <= tolerance
    if coin_first:
        return tracking and best["same_zone"] and best["coin_diff"] >= 0
    return best["end_dist"] < base_dist or tracking


def _absorb_worker(args):
    (
        rom,
        f_start,
        f_check,
        chunk_frames,
        base_snap,
        pads_raw,
        ref_trace,  # dict[frame -> (level, area, stars, coins, pos, act)]
        exp_cf,
        preserve_cf,
        modes,
        extra_deltas,
        track_tol,
        coin_first,
    ) = args

    import jp_core as jc
    import port_cf0_lockstep as pcl
    from sm64_binds import GamePad, SM64GameGenerator

    rom_path = jc.JP_ROM if rom == "jp" else jc.US_ROM
    addr = jc.JP if rom == "jp" else jc.US
    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, addr)
    pads_slice = [GamePad(b, sx, sy) for (b, sx, sy) in pads_raw]

    pcl._load_snap(g, base_snap)
    f0 = chunk_frames[0]
    f_last = chunk_frames[-1]
    for k in range(f0 - f_start):
        g.step_game(pads_slice[k])
    snaps = {}
    chunk_set = set(chunk_frames)
    for f in range(f0, f_last + 1):
        if f in chunk_set:
            snaps[f] = pcl._save_snap(g)
        g.step_game(pads_slice[f - f_start])

    ref_end = ref_trace[f_check]
    check_frames = sorted(ref_trace.keys())
    best_hits = []
    tested = 0

    for f in chunk_frames:
        rel = f - f_start
        cands = generate_candidates_for_frame(pads_raw, rel, modes, extra_stick_deltas=extra_deltas)
        for kind, label, npads_raw in cands:
            if rel + len(npads_raw) > len(pads_slice):
                continue
            tested += 1
            pcl._load_snap(g, snaps[f])
            cur_f = f
            furthest_ok = f
            for b, sx, sy in npads_raw:
                g.step_game(GamePad(b, sx, sy))
                cur_f += 1
            for k in range(rel + len(npads_raw), f_check - f_start):
                g.step_game(pads_slice[k])
                cur_f += 1
                rt = ref_trace.get(cur_f)
                if rt is not None:
                    if st.level == rt[0] and st.area == rt[1] and math.dist(st.pos, rt[4]) <= track_tol:
                        furthest_ok = cur_f
            cf_now = _read_cf(g, addr)
            if preserve_cf and exp_cf >= 0 and (cf_now & 4) != (exp_cf & 4):
                continue
            same_zone = (st.level == ref_end[0] and st.area == ref_end[1])
            same_stars = (st.stars >= ref_end[2])
            end_dist = math.dist(st.pos, ref_end[4]) if same_zone else 1e9
            coin_diff = int(st.coins) - int(ref_end[3])
            best_hits.append(
                {
                    "start_frame": f,
                    "kind": kind,
                    "label": label,
                    "replace_len": len(npads_raw),
                    "new_pads": [[int(b), int(sx), int(sy)] for (b, sx, sy) in npads_raw],
                    "same_zone": bool(same_zone),
                    "same_stars": bool(same_stars),
                    "stars": int(st.stars),
                    "coins": int(st.coins),
                    "coin_diff": coin_diff,
                    "end_dist": round(end_dist, 4),
                    "furthest_ok": int(furthest_ok),
                    "end_rng": int(st.rng),
                    "end_rng_hex": f"0x{int(st.rng):04x}",
                    "cf": cf_now,
                }
            )
    best_hits.sort(key=lambda h: absorb_rank(h, coin_first, track_tol))
    return best_hits[:32], tested


def cmd_mine(args: argparse.Namespace) -> int:
    import port_cf0_lockstep as pcl

    t0 = time.perf_counter()
    modes = parse_modes(args.modes)
    m64_abs = os.path.abspath(args.m64)
    jc, gen, addr, pads = _load_rom_and_pads(m64_abs, args.rom)

    f_start = int(args.f_start)
    f_end = int(args.f_end)
    f_eval = int(args.eval_at) if args.eval_at is not None else f_end
    f_mid = int(args.mid_at) if args.mid_at is not None else None
    if not (0 <= f_start < f_end <= f_eval <= len(pads)):
        print(f"ERROR: invalid frame bounds: 0 <= {f_start} < {f_end} <= {f_eval} <= {len(pads)}", file=sys.stderr)
        return 2

    g = gen.create_game()
    st = jc.FastState(g, addr)
    for p in pads[:f_start]:
        g.step_game(p)
    base_snap = pcl._save_snap(g)
    base_entry_rng = int(st.rng)
    pads_slice = list(pads[f_start:f_eval])
    base_mid_rng = None
    for idx, p in enumerate(pads_slice):
        g.step_game(p)
        if f_mid is not None and (f_start + idx + 1) == f_mid:
            base_mid_rng = int(st.rng)
    base_end_rng = int(st.rng)
    base_end_pos = tuple(float(x) for x in st.pos)
    exp_level, exp_area, exp_stars = int(st.level), int(st.area), int(st.stars)
    exp_cf = _read_cf(g, addr)

    pads_raw = [(int(p.button), int(p.stick_x), int(p.stick_y)) for p in pads_slice]
    all_frames = list(range(f_start, f_end, max(1, int(args.step))))
    n_workers = max(1, min(int(args.workers), len(all_frames)))
    chunks = [sorted(all_frames[i::n_workers]) for i in range(n_workers)]
    chunks = [c for c in chunks if c]

    ctx = mp.get_context("spawn")
    with ctx.Pool(len(chunks)) as pool:
        results = pool.map(
            _mine_worker,
            [
                (
                    args.rom,
                    f_start,
                    f_eval,
                    f_mid,
                    c,
                    base_snap,
                    pads_raw,
                    base_end_rng,
                    base_mid_rng,
                    base_end_pos,
                    exp_level,
                    exp_area,
                    exp_stars,
                    exp_cf,
                    not args.allow_cf_flip,
                    float(args.max_dist),
                    modes,
                    int(args.max_opts_per_site),
                )
                + ((True, base_entry_rng) if getattr(args, "transfer", False) else ())
                for c in chunks
            ],
        )

    sites: List[Dict[str, Any]] = []
    tested = 0
    preserved = 0
    transfer_raw: List[Dict[str, Any]] = []
    for res in results:
        s_list, t_cnt, p_cnt = res[:3]
        if len(res) > 3:
            transfer_raw.extend(res[3])
        sites.extend(s_list)
        tested += t_cnt
        preserved += p_cnt
    sites.sort(key=lambda s: s["frame"])
    uniq_deltas = sorted({o["delta_rng"] for s in sites for o in s["options"] if o["delta_rng"] != 0})
    total_opts = sum(len(s["options"]) for s in sites)
    elapsed = round(time.perf_counter() - t0, 2)

    bank = {
        "tool": "venturi_midlevel_0f",
        "rom": args.rom,
        "seed_m64": m64_abs,
        "f_start": f_start,
        "f_end": f_end,
        "target_frame": f_eval,
        "mid_frame": f_mid,
        "modes": list(modes),
        "max_dist": float(args.max_dist),
        "preserve_cf": not args.allow_cf_flip,
        "base_level": exp_level,
        "base_area": exp_area,
        "base_stars": exp_stars,
        "base_cf": exp_cf,
        "base_rng": base_end_rng,
        "base_rng_hex": f"0x{base_end_rng:04x}",
        "base_pos": list(base_end_pos),  # solve compares these coordinates even at zero tolerance
        "stats": {
            "frames_scanned": len(all_frames),
            "candidates_tested": tested,
            "candidates_preserved": preserved,
            "sites": len(sites),
            "total_options": total_opts,
            "unique_delta_rng": len(uniq_deltas),
            "elapsed_sec": elapsed,
        },
        "sites": sites,
    }
    if getattr(args, "transfer", False):
        transfer = dedupe_transfer_rows(transfer_raw)
        bank["entry_rng"] = base_entry_rng
        bank["entry_rng_hex"] = f"0x{base_entry_rng:04x}"
        bank["transfer"] = transfer
        bank["stats"]["transfer_rows_raw"] = len(transfer_raw)
        bank["stats"]["distinct_exit_seeds"] = len(transfer)

    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            json.dump(bank, f, indent=2)

    if args.json:
        print(json.dumps({k: v for k, v in bank.items() if k not in ("sites", "transfer")}, indent=2))
    else:
        print(
            f"MIDLEVEL-0F MINE ({args.rom.upper()}) | [{f_start}..{f_end}] -> eval@{f_eval} "
            f"L{exp_level}A{exp_area} {exp_stars}* cf=0x{exp_cf:x} base_rng=0x{base_end_rng:04x}"
        )
        print(
            f"  tested={tested} preserved={preserved} ({100.0 * preserved / max(1, tested):.1f}%) "
            f"| sites={len(sites)} opts={total_opts} unique_delta_rng={len(uniq_deltas)} | {elapsed:.1f}s"
        )
        for s in sites[:12]:
            top = ", ".join(
                f"{o['label']}(dr={o['delta_rng']},d={o['end_dist']}u)" for o in s["options"][:3]
            )
            print(f"  f{s['frame']}: {top}")
        if len(sites) > 12:
            print(f"  ... ({len(sites) - 12} more sites)")
        if args.out:
            print(f"SAVED: {os.path.abspath(args.out)}")
            print(
                f"NEXT:  python3 tools/venturi_cli.py midlevel-0f solve --bank {args.out} "
                f"--target-rng <0xHEX,...> --out runs/midlevel_solved.m64"
            )
    return 0


def cmd_solve(args: argparse.Namespace) -> int:
    if getattr(args, "compose", "mitm") == "replay":
        return cmd_solve_compose(args)
    if getattr(args, "min_coins", None) is not None:
        print("ERROR: --min-coins requires --compose replay", file=sys.stderr)
        return 2
    import jp_core as jc
    import port_cf0_lockstep as pcl
    from sm64_binds import GamePad, SM64GameGenerator

    t0 = time.perf_counter()
    if isinstance(args.bank, list):
        if len(args.bank) != 1:
            print("ERROR: multiple --bank values need --compose replay", file=sys.stderr)
            return 2
        args.bank = args.bank[0]
    if not args.bank:
        print("ERROR: --bank is required", file=sys.stderr)
        return 2
    if not args.target_rng and getattr(args, "target_seeds", None):
        args.target_rng = ",".join(f"0x{x:04x}" for x in parse_target_set(args.target_seeds))
    with open(args.bank, "r", encoding="utf-8") as f:
        bank = json.load(f)

    rom = args.rom or bank["rom"]
    m64_abs = os.path.abspath(args.m64 or bank["seed_m64"])
    f_start = int(bank["f_start"])
    f_eval = int(bank["target_frame"])
    base_rng = int(bank["base_rng"])
    base_pos = tuple(float(x) for x in bank["base_pos"])
    exp_level = int(bank["base_level"])
    exp_area = int(bank["base_area"])
    exp_stars = int(bank["base_stars"])
    exp_cf = int(bank.get("base_cf", -1))
    preserve_cf = bool(bank.get("preserve_cf", True)) and (not args.allow_cf_flip)
    max_dist = float(args.max_dist if args.max_dist is not None else bank.get("max_dist", 20.0))

    targets = parse_target_rngs(args.target_rng, args.target_json)
    if not targets:
        print("ERROR: provide --target-rng 0xHEX,... and/or --target-json FILE", file=sys.stderr)
        return 2
    target_set = set(targets)

    rng_index = build_rng_index()
    cands = find_mitm_candidates(
        bank.get("sites", []),
        base_rng=base_rng,
        target_rngs=targets,
        rng_index=rng_index,
        max_sites=int(args.max_sites),
        max_results=int(args.max_verify),
    )

    _, pads = jc.load_m64(m64_abs)
    pads_all_raw = [(int(p.button), int(p.stick_x), int(p.stick_y)) for p in pads]
    rom_path = jc.JP_ROM if rom == "jp" else jc.US_ROM
    addr = jc.JP if rom == "jp" else jc.US
    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, addr)
    for p in pads[:f_start]:
        g.step_game(p)
    snap0 = pcl._save_snap(g)

    verified: List[Dict[str, Any]] = []
    for pred_rng, opts in cands:
        mod_pads = apply_options_to_pads(pads_all_raw, opts)
        pcl._load_snap(g, snap0)
        for b, sx, sy in mod_pads[f_start:f_eval]:
            g.step_game(GamePad(b, sx, sy))
        if st.level != exp_level or st.area != exp_area or st.stars != exp_stars:
            continue
        cf_now = _read_cf(g, addr)
        if preserve_cf and exp_cf >= 0 and (cf_now & 4) != (exp_cf & 4):
            continue
        ed = math.dist(st.pos, base_pos)
        actual_rng = int(st.rng)
        if ed <= max_dist and actual_rng in target_set:
            verified.append(
                {
                    "actual_rng": actual_rng,
                    "actual_rng_hex": f"0x{actual_rng:04x}",
                    "pred_rng_hex": f"0x{pred_rng:04x}",
                    "end_dist": round(ed, 4),
                    "cf": cf_now,
                    "num_sites": len(opts),
                    "edits": [
                        {
                            "start_frame": int(o["start_frame"]),
                            "label": o["label"],
                            "kind": o.get("kind", "mid_0f"),
                            "delta_rng": int(o["delta_rng"]),
                            "new_pads": o["new_pads"],
                        }
                        for o in opts
                    ],
                }
            )
            if args.stop_first:
                break

    verified.sort(key=lambda v: (v["num_sites"], v["end_dist"]))
    saved_path = None
    if verified and args.out:
        best_opts = verified[0]["edits"]
        mod_pads = apply_options_to_pads(pads_all_raw, best_opts)
        _write_m64_preserving_header(m64_abs, args.out, mod_pads)
        saved_path = os.path.abspath(args.out)

    elapsed = round(time.perf_counter() - t0, 2)
    out_obj = {
        "rom": rom,
        "bank": os.path.abspath(args.bank),
        "target_count": len(targets),
        "mitm_candidates": len(cands),
        "verified_hits": len(verified),
        "saved_m64": saved_path,
        "elapsed_sec": elapsed,
        "best": verified[0] if verified else None,
        "hits": verified[:10],
    }

    if args.json:
        print(json.dumps(out_obj, indent=2))
    else:
        print(
            f"MIDLEVEL-0F SOLVE ({rom.upper()}) | targets={len(targets)} "
            f"mitm_cands={len(cands)} verified_hits={len(verified)} | {elapsed:.1f}s"
        )
        for v in verified[:5]:
            ed_str = " + ".join(f"f{e['start_frame']}:{e['label']}" for e in v["edits"])
            print(f"  PASS rng={v['actual_rng_hex']} dist={v['end_dist']}u cf=0x{v['cf']:x} | {ed_str}")
        if saved_path:
            print(f"WRITTEN: {saved_path}")
            print(
                f"NEXT:    python3 tools/venturi_cli.py verify {saved_path} --rom {rom} "
                f"--expect-stars {exp_stars}"
            )
        elif not verified:
            print("NO EXACT HIT — widen --from/--to span, add --modes all, or use midlevel-0f absorb.")
    return 0 if verified else 1


def bank_levers(bank: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Lever rows of a bank: `transfer` rows (mine --transfer) or, for legacy banks, every site option."""
    rows = bank.get("transfer")
    if rows:
        return [dict(r) for r in rows]
    out = []
    for site in bank.get("sites", []):
        for o in site.get("options", []):
            r = dict(o)
            r.setdefault("frame", int(o["start_frame"]))
            r.setdefault("mode", o.get("kind", "mid_0f"))
            out.append(r)
    return out


def beam_select(cands: Sequence[Dict[str, Any]], beam: int) -> List[Dict[str, Any]]:
    """Keep up to `beam` candidates with DISTINCT seeds, preferring fewer edits, then smaller drift."""
    best: Dict[int, Dict[str, Any]] = {}
    for c in cands:
        k = int(c["seed"])
        key = (len(c["edits"]), float(c.get("dist", 0.0)))
        cur = best.get(k)
        if cur is None or key < (len(cur["edits"]), float(cur.get("dist", 0.0))):
            best[k] = c
    out = sorted(best.values(), key=lambda c: (len(c["edits"]), float(c.get("dist", 0.0)), int(c["seed"])))
    return out[: max(1, int(beam))]


def load_banks(spec: Sequence[str]) -> List[Dict[str, Any]]:
    paths: List[str] = []
    for item in spec:
        paths.extend([p for p in str(item).split(",") if p.strip()])
    banks = []
    for pth in paths:
        with open(pth, "r", encoding="utf-8") as f:
            b = json.load(f)
        b["_path"] = os.path.abspath(pth)
        banks.append(b)
    banks.sort(key=lambda b: int(b["f_start"]))
    for a, b in zip(banks, banks[1:]):
        if int(a["target_frame"]) > int(b["f_start"]):
            raise ValueError(
                f"banks overlap: {a['_path']} evaluates at f{a['target_frame']} after "
                f"{b['_path']} starts at f{b['f_start']}; compose needs ordered, non-overlapping windows"
            )
    return banks


def compose_replay(
    g: Any,
    st: Any,
    addr: Dict[str, int],
    pads_all_raw: Sequence[Tuple[int, int, int]],
    banks: Sequence[Dict[str, Any]],
    snap0: Any,
    snap0_frame: int,
    targets: Optional[set],
    beam: int = 32,
    check_at: Optional[int] = None,
    max_dist: Optional[float] = None,
    preserve_cf: bool = True,
    log=None,
) -> Dict[str, Any]:
    """Chain window banks by REAL replay with a beam of distinct seeds (no additive assumption).

    Beam member = {seed, edits, dist, snap (state at its last eval frame), frame}. For each bank window,
    every member first replays (with its edits) up to the window's f_start, then tries the baseline AND
    every lever row, replaying to the window's eval frame; survivors must keep (level, area, stars, cf bit 2)
    and stay within max_dist of the bank's base_pos. The next beam keeps distinct exit seeds only.
    """
    import port_cf0_lockstep as pcl
    from sm64_binds import GamePad

    def _apply(edits):
        return apply_options_to_pads(pads_all_raw, edits)

    members = [{"seed": None, "edits": [], "dist": 0.0, "snap": snap0, "frame": snap0_frame}]
    layers = []
    for bi, bank in enumerate(banks):
        f0, fe = int(bank["f_start"]), int(bank["target_frame"])
        md = float(max_dist if max_dist is not None else bank.get("max_dist", 20.0))
        base_pos = tuple(float(x) for x in bank["base_pos"])
        exp = (int(bank["base_level"]), int(bank["base_area"]), int(bank["base_stars"]))
        exp_cf = int(bank.get("base_cf", -1))
        levers = bank_levers(bank)
        cands: List[Dict[str, Any]] = []
        tried = 0
        coin_counts = {}
        for m in members:
            mp_ = _apply(m["edits"])
            pcl._load_snap(g, m["snap"])
            for fr in range(m["frame"], f0):
                b, sx, sy = mp_[fr]
                g.step_game(GamePad(b, sx, sy))
            snap_f0 = pcl._save_snap(g)
            for lev in [None] + levers:
                edits = list(m["edits"]) + ([lev] if lev is not None else [])
                pads_try = _apply(edits) if lev is not None else mp_
                pcl._load_snap(g, snap_f0)
                for fr in range(f0, fe):
                    b, sx, sy = pads_try[fr]
                    g.step_game(GamePad(b, sx, sy))
                tried += 1
                if (int(st.level), int(st.area), int(st.stars)) != exp:
                    continue
                cf_now = _read_cf(g, addr)
                if preserve_cf and exp_cf >= 0 and (cf_now & 4) != (exp_cf & 4):
                    continue
                ed = math.dist(st.pos, base_pos)
                if ed > md:
                    continue
                coins = int(st.coins)
                coin_counts[coins] = coin_counts.get(coins, 0) + 1
                if "min_coins" in bank and coins < bank["min_coins"]:
                    continue
                cands.append({"seed": int(st.rng), "edits": edits, "dist": max(float(m["dist"]), ed),
                              "snap": None, "frame": fe, "_lev": lev, "_parent": m})
        nxt = beam_select(cands, beam)
        # materialize snapshots only for survivors (memory: beam x ~8 MiB)
        for c in nxt:
            par = c.pop("_parent")
            c.pop("_lev", None)
            pads_c = _apply(c["edits"])
            pcl._load_snap(g, par["snap"])
            for fr in range(par["frame"], fe):
                b, sx, sy = pads_c[fr]
                g.step_game(GamePad(b, sx, sy))
            c["snap"] = pcl._save_snap(g)
        for c in cands:
            c.pop("_parent", None)
        members = nxt
        layer = {"bank": bank.get("_path"), "f_start": f0, "eval": fe, "levers": len(levers), "tried": tried,
                 "survivors": len(cands), "distinct_seeds": len(members)}
        layer["coins_before_filter"] = coin_counts
        if "min_coins" in bank:
            layer["min_coins"] = bank["min_coins"]
        layers.append(layer)
        if log:
            log(f"  [compose] window {bi + 1}/{len(banks)} [{f0}..{fe}) levers={len(levers)} tried={tried} "
                f"survivors={len(cands)} beam={len(members)}")
        if not members:
            break

    hits = []
    for m in members:
        seed_final = m["seed"]
        if check_at is not None and m["frame"] < check_at:
            pads_c = _apply(m["edits"])
            pcl._load_snap(g, m["snap"])
            for fr in range(m["frame"], check_at):
                b, sx, sy = pads_c[fr]
                g.step_game(GamePad(b, sx, sy))
            seed_final = int(st.rng)
        m["final_seed"] = seed_final
        if targets is None or seed_final in targets:
            hits.append(m)
    final_seeds = sorted({int(m["final_seed"]) for m in members if m.get("final_seed") is not None})
    return {"layers": layers, "beam": members, "hits": hits, "final_seeds": final_seeds}


def cmd_solve_compose(args: argparse.Namespace) -> int:
    import jp_core as jc
    import port_cf0_lockstep as pcl
    from sm64_binds import SM64GameGenerator

    t0 = time.perf_counter()
    bank_specs = list(args.bank or []) + list(args.banks or [])
    banks = load_banks(bank_specs)
    if not banks:
        print("ERROR: --compose replay needs at least one --bank", file=sys.stderr)
        return 2
    if args.min_coins is not None:
        banks[-1]["min_coins"] = args.min_coins
    rom = args.rom or banks[0]["rom"]
    m64_abs = os.path.abspath(args.m64 or banks[0]["seed_m64"])
    targets = parse_target_set(args.target_seeds or args.target_rng, args.target_json)
    target_set = set(targets) if targets else None
    _, pads = jc.load_m64(m64_abs)
    pads_all_raw = [(int(p.button), int(p.stick_x), int(p.stick_y)) for p in pads]
    addr = jc.JP if rom == "jp" else jc.US
    g = SM64GameGenerator.from_file(jc.JP_ROM if rom == "jp" else jc.US_ROM).create_game()
    st = jc.FastState(g, addr)
    f_first = int(banks[0]["f_start"])
    for p in pads[:f_first]:
        g.step_game(p)
    snap0 = pcl._save_snap(g)
    log = (lambda msg: None) if args.json else (lambda msg: print(msg, flush=True))
    res = compose_replay(
        g, st, addr, pads_all_raw, banks, snap0, f_first, target_set,
        beam=int(args.beam), check_at=args.check_at, max_dist=args.max_dist,
        preserve_cf=not args.allow_cf_flip, log=log,
    )
    hits = sorted(res["hits"], key=lambda m: (len(m["edits"]), m["dist"]))
    saved = None
    if hits and args.out and target_set is not None:
        _write_m64_preserving_header(m64_abs, args.out, apply_options_to_pads(pads_all_raw, hits[0]["edits"]))
        saved = os.path.abspath(args.out)

    def _edit_view(e):
        return {"start_frame": int(e["start_frame"]), "label": e["label"], "mode": e.get("mode", e.get("kind")),
                "delta_rng": int(e.get("delta_rng", 0)), "new_pads": e["new_pads"]}

    out_obj = {
        "mode": "compose_replay",
        "rom": rom,
        "banks": [b["_path"] for b in banks],
        "beam": int(args.beam),
        "check_at": args.check_at,
        "target_count": len(targets),
        "layers": res["layers"],
        "final_distinct_seeds": len(res["final_seeds"]),
        "final_seeds_hex": [f"0x{x:04x}" for x in res["final_seeds"][:256]],
        "verified_hits": len(hits) if target_set is not None else 0,
        "saved_m64": saved,
        "hits": [{"final_seed": f"0x{int(m['final_seed']):04x}", "dist": round(m["dist"], 4),
                  "edits": [_edit_view(e) for e in m["edits"]]} for m in hits[:10]] if target_set is not None else [],
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }
    if args.json:
        print(json.dumps(out_obj, indent=2))
    else:
        print(
            f"MIDLEVEL-0F SOLVE --compose replay ({rom.upper()}) | windows={len(banks)} beam={args.beam} "
            f"final_distinct_seeds={out_obj['final_distinct_seeds']} targets={len(targets)} "
            f"hits={out_obj['verified_hits']} | {out_obj['elapsed_sec']:.1f}s"
        )
        for h in out_obj["hits"][:5]:
            print(f"  PASS {h['final_seed']} dist={h['dist']}u | "
                  + " + ".join(f"f{e['start_frame']}:{e['label']}" for e in h["edits"]) or "baseline")
        if saved:
            print(f"WRITTEN: {saved}")
            print(f"NEXT:    python3 tools/venturi_cli.py verify {saved} --rom {rom} --expect-stars <N>")
    if target_set is None:
        return 0
    return 0 if hits else 1


def cmd_absorb(args: argparse.Namespace) -> int:
    import port_cf0_lockstep as pcl

    t0 = time.perf_counter()
    modes = parse_modes(args.modes)
    m64_abs = os.path.abspath(args.m64)
    ref_abs = os.path.abspath(args.ref)
    jc, gen, addr, pads = _load_rom_and_pads(m64_abs, args.rom)
    _, ref_pads = jc.load_m64(ref_abs)

    f_div = int(args.at)
    f_start = max(0, f_div - int(args.window))
    f_check = int(args.check_to) if args.check_to is not None else min(len(pads), f_div + 250)
    offset = (int(args.ref_at) - f_div) if args.ref_at is not None else int(args.offset)

    if not (0 <= f_start < f_div <= f_check <= len(pads)):
        print(f"ERROR: invalid absorb bounds: {f_start} < {f_div} <= {f_check} <= {len(pads)}", file=sys.stderr)
        return 2
    if f_check + offset > len(ref_pads) or f_start + offset < 0:
        print(
            f"ERROR: reference range [{f_start + offset}..{f_check + offset}] outside ref length {len(ref_pads)}",
            file=sys.stderr,
        )
        return 2

    # Record reference checkpoints every 10f + exact f_check
    g_ref = gen.create_game()
    st_ref = jc.FastState(g_ref, addr)
    for p in ref_pads[: f_start + offset]:
        g_ref.step_game(p)
    ref_trace: Dict[int, Tuple[int, int, int, int, Tuple[float, float, float], int]] = {}
    for f in range(f_start, f_check):
        g_ref.step_game(ref_pads[f + offset])
        cf_f = f + 1
        if cf_f == f_check or (cf_f >= f_div and (cf_f - f_div) % 10 == 0):
            ref_trace[cf_f] = (
                int(st_ref.level),
                int(st_ref.area),
                int(st_ref.stars),
                int(st_ref.coins),
                tuple(float(x) for x in st_ref.pos),
                int(st_ref.action),
            )

    # Snapshot broken movie at f_start and measure baseline
    g = gen.create_game()
    st = jc.FastState(g, addr)
    for p in pads[:f_start]:
        g.step_game(p)
    base_snap = pcl._save_snap(g)
    pads_slice = list(pads[f_start:f_check])
    for p in pads_slice:
        g.step_game(p)
    ref_end = ref_trace[f_check]
    base_dist = math.dist(st.pos, ref_end[4]) if (st.level == ref_end[0] and st.area == ref_end[1]) else 1e9
    exp_cf = _read_cf(g, addr)

    pads_raw = [(int(p.button), int(p.stick_x), int(p.stick_y)) for p in pads_slice]
    all_frames = list(range(f_start, f_div + 1, max(1, int(args.step))))
    n_workers = max(1, min(int(args.workers), len(all_frames)))
    chunks = [sorted(all_frames[i::n_workers]) for i in range(n_workers)]
    chunks = [c for c in chunks if c]
    extra_deltas = ((16, 0), (-16, 0), (0, 16), (0, -16)) if args.wide else ()

    ctx = mp.get_context("spawn")
    with ctx.Pool(len(chunks)) as pool:
        results = pool.map(
            _absorb_worker,
            [
                (
                    args.rom,
                    f_start,
                    f_check,
                    c,
                    base_snap,
                    pads_raw,
                    ref_trace,
                    exp_cf,
                    not args.allow_cf_flip,
                    modes,
                    extra_deltas,
                    float(args.track_tol),
                    args.coin_first,
                )
                for c in chunks
            ],
        )

    hits: List[Dict[str, Any]] = []
    tested = 0
    for h_list, t_cnt in results:
        hits.extend(h_list)
        tested += t_cnt
    hits.sort(key=lambda h: absorb_rank(h, args.coin_first, args.track_tol))

    best = hits[0] if hits else None
    saved_path = None
    improved = absorb_success(best, base_dist, args.track_tol, args.coin_first)
    if best is not None and args.out and (improved or args.write_best):
        pads_all_raw = [(int(p.button), int(p.stick_x), int(p.stick_y)) for p in pads]
        mod_pads = apply_options_to_pads(pads_all_raw, [best])
        _write_m64_preserving_header(m64_abs, args.out, mod_pads)
        saved_path = os.path.abspath(args.out)

    elapsed = round(time.perf_counter() - t0, 2)
    out_obj = {
        "rom": args.rom,
        "m64": m64_abs,
        "ref": ref_abs,
        "window": [f_start, f_div],
        "check_to": f_check,
        "offset": offset,
        "baseline_end_dist": round(base_dist, 4),
        "ref_end": {"level": ref_end[0], "area": ref_end[1], "stars": ref_end[2], "coins": ref_end[3]},
        "tested": tested,
        "improved": bool(improved),
        "saved_m64": saved_path,
        "elapsed_sec": elapsed,
        "best": best,
        "top": hits[:10],
    }

    if args.json:
        print(json.dumps(out_obj, indent=2))
    else:
        print(
            f"MIDLEVEL-0F ABSORB ({args.rom.upper()}) | window=[{f_start}..{f_div}] check@{f_check} "
            f"(ref@{f_check + offset}, L{ref_end[0]}A{ref_end[1]} {ref_end[2]}* {ref_end[3]}c)"
        )
        print(f"  baseline_end_dist={base_dist:.2f}u | tested={tested} | {elapsed:.1f}s")
        for h in hits[:8]:
            print(
                f"  f{h['start_frame']} {h['label']:14s} | ok_to={h['furthest_ok']} "
                f"dist={h['end_dist']:7.2f}u {h['stars']}* {h['coins']}c rng={h['end_rng_hex']}"
            )
        if saved_path:
            print(f"WRITTEN: {saved_path}")
            print(
                f"NEXT:    python3 tools/venturi_cli.py diff {saved_path} {ref_abs} "
                f"--rom {args.rom} --from-a {f_check} --from-b {f_check + offset}"
            )
    return 0 if improved else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="venturi_cli.py midlevel-0f",
        description="0f mid-level RNG manip & Class-C divergence absorption tool (stick1, wiggle2, snow cam, btn).",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("mine", help="Mine 0f mid-level RNG toggle sites across [F0..F1] into a reusable JSON bank.")
    sp.add_argument("m64", help="Input .m64 file")
    sp.add_argument("--rom", choices=("jp", "us"), required=True)
    sp.add_argument("--from", dest="f_start", type=int, required=True, help="Start frame of perturbation window")
    sp.add_argument("--to", dest="f_end", type=int, required=True, help="End frame (exclusive) of perturbation window")
    sp.add_argument("--eval-at", type=int, default=None, help="Checkpoint frame to evaluate RNG & drift (default: --to)")
    sp.add_argument("--mid-at", type=int, default=None, help="Optional mid-window frame to also measure mid-level RNG delta")
    sp.add_argument("--step", type=int, default=2, help="Frame stride across [from..to) (default: 2)")
    sp.add_argument("--modes", default=",".join(DEFAULT_MODES), help="Comma-separated modes: stick1,wiggle2,cam,btn,walkdust or 'all' (= stick1..btn; walkdust is opt-in)")
    sp.add_argument("--max-dist", type=float, default=15.0, help="Max Mario position drift at --eval-at (default: 15.0u)")
    sp.add_argument("--max-opts-per-site", type=int, default=6, help="Keep up to K distinct-delta options per frame")
    sp.add_argument("--allow-cf-flip", action="store_true", help="Allow camera_selection_flags bit-2 flips (default: forbidden)")
    sp.add_argument("--workers", type=int, default=6, help="Spawn WASM workers (default: 6)")
    sp.add_argument("--out", help="Write JSON toggle bank to FILE")
    sp.add_argument("--transfer", action="store_true",
                    help="Also store full (entry_rng, exit_rng, delta_rng, pad_edits, frame, mode) transfer rows, "
                         "one per DISTINCT exit seed (for `solve --compose replay`)")
    sp.add_argument("--json", action="store_true", help="Emit JSON summary to stdout")
    sp.set_defaults(fn=cmd_mine)

    sp = sub.add_parser("solve", help="1-site & 2-site MITM solver over a mined bank to hit target RNG seed(s) at 0f cost.")
    sp.add_argument("--bank", action="append", default=None,
                    help="JSON bank produced by `midlevel-0f mine` (repeat or comma-list with --compose replay)")
    sp.add_argument("--banks", action="append", default=[], help="Extra banks for --compose replay (comma list)")
    sp.add_argument("--compose", choices=("mitm", "replay"), default="mitm",
                    help="mitm = legacy additive 1/2-site MITM (default); replay = chain windows by REAL WASM "
                         "replay with a beam of distinct seeds (no additivity assumption)")
    sp.add_argument("--target-seeds", default=None,
                    help="Target SET of passing seeds: comma hex/dec list or a file (JSON target_seeds/"
                         "passing_seeds/passing_edges, or whitespace-separated seeds)")
    sp.add_argument("--min-coins", type=int, help="Require at least this many coins at the last bank checkpoint "
                    "before seed deduplication (--compose replay only, before --check-at)")
    sp.add_argument("--beam", type=int, default=32, help="--compose replay: distinct seeds kept per window")
    sp.add_argument("--check-at", type=int, default=None,
                    help="--compose replay: replay each beam member on to this frame and test the target set there")
    sp.add_argument("--m64", default=None, help="Override seed .m64 path (default: bank's seed_m64)")
    sp.add_argument("--rom", choices=("jp", "us"), default=None, help="Override ROM (default: bank's rom)")
    sp.add_argument("--target-rng", default=None, help="Comma-separated target gRandomSeed16 hex/dec values (e.g. 0x3f3e)")
    sp.add_argument("--target-json", default=None, help="JSON file with target_seeds / passing_seeds / passing_edges")
    sp.add_argument("--max-sites", type=int, choices=(1, 2), default=2, help="Max toggle sites combined in MITM (default: 2)")
    sp.add_argument("--max-verify", type=int, default=64, help="Max MITM candidates to replay-verify in WASM")
    sp.add_argument("--max-dist", type=float, default=None, help="Override max drift tolerance (default: bank's max_dist)")
    sp.add_argument("--allow-cf-flip", action="store_true", help="Allow cf bit-2 flips")
    sp.add_argument("--stop-first", action="store_true", help="Stop after the first verified hit")
    sp.add_argument("--out", help="Write verified zero-RAM-edit .m64 to FILE")
    sp.add_argument("--json", action="store_true", help="Emit JSON summary to stdout")
    sp.set_defaults(fn=cmd_solve)

    sp = sub.add_parser("absorb", help="Class-C mid-level divergence absorber: sweep 0f nudges before --at F_DIV to keep tracking --ref.")
    sp.add_argument("m64", help="Diverging/spliced .m64 file")
    sp.add_argument("--ref", required=True, help="Reference .m64 file to stay synced with")
    sp.add_argument("--rom", choices=("jp", "us"), required=True)
    sp.add_argument("--at", type=int, required=True, help="First divergence frame in m64")
    sp.add_argument("--ref-at", type=int, default=None, help="Corresponding frame in --ref (mutually exclusive with --offset)")
    sp.add_argument("--offset", type=int, default=0, help="Frame offset ref_frame - m64_frame (e.g. +31 for -31f prefix)")
    sp.add_argument("--window", type=int, default=100, help="Lookback frames before --at to sweep (default: 100)")
    sp.add_argument("--check-to", type=int, default=None, help="Evaluation frame in m64 after --at (default: at + 250)")
    sp.add_argument("--step", type=int, default=1, help="Frame stride across lookback window (default: 1)")
    sp.add_argument("--modes", default=",".join(DEFAULT_MODES), help="Comma-separated modes: stick1,wiggle2,cam,btn,walkdust or 'all' (= stick1..btn; walkdust is opt-in)")
    sp.add_argument("--wide", action="store_true", help="Also try +-16 1f stick nudges")
    sp.add_argument("--coin-first", action="store_true",
                    help="Prefer more coins within tracking tolerance and require the reference coin count for success")
    sp.add_argument("--track-tol", type=float, default=25.0, help="Position tolerance (units) for tracking --ref")
    sp.add_argument("--allow-cf-flip", action="store_true", help="Allow cf bit-2 flips")
    sp.add_argument("--write-best", action="store_true", help="Write best candidate even if it did not beat baseline")
    sp.add_argument("--workers", type=int, default=6, help="Spawn WASM workers (default: 6)")
    sp.add_argument("--out", help="Write best absorbed zero-RAM-edit .m64 to FILE")
    sp.add_argument("--json", action="store_true", help="Emit JSON summary to stdout")
    sp.set_defaults(fn=cmd_absorb)

    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    p = build_parser()
    args = p.parse_args(list(argv) if argv is not None else None)
    return int(args.fn(args))


if __name__ == "__main__":
    raise SystemExit(main())
