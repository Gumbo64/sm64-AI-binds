#!/usr/bin/env python3
"""Propose toggle sets by additive MITM and verify zero-frame hits in live WASM.

Nonlinear banks use direct replay of singles, pairs and triples. Exact hits
preserve the endpoint and reach a requested seed. Nearest proposals are
reported separately for diagnosis.
"""

from __future__ import annotations

import argparse
from bisect import bisect_left
from itertools import combinations, product, zip_longest
import random
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict, dataclass, field
import json
import math
import multiprocessing
import os
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(THIS_DIR)
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

from rng_edits import CAMERA_COOLDOWN, Endpoint, InputEdit, apply_edits
from tas120_explore.rng_toggles.mine_toggle_bank import (
    RNG_CYCLE_LEN, RNG_INDEX, camera_probe_allowed, mario_pose,
)

RNG_FROM_INDEX = tuple(RNG_INDEX)


def _core():
    sys.path.insert(0, os.path.join(TOOLS_DIR, "jp_port"))
    import jp_core as jc
    from sm64_binds import SM64GameGenerator
    return jc, SM64GameGenerator


# ---------------------------------------------------------------------------
# Normalized Toggle Site Representation
# ---------------------------------------------------------------------------

@dataclass
class ToggleOption:
    label: str
    cost_frames: int
    delta_rng: int
    start_frame: int = 0
    replace_len: int = 0
    new_pads: List[Tuple[int, int, int]] = field(default_factory=list)
    end_dist: float = 0.0
    nonlinear: bool = False
    base_pads: Optional[Tuple[Tuple[int, int, int], ...]] = None
    kind: str = ""
    viewer_penalty: int = 0

    def edit(self):
        return InputEdit(self.start_frame, self.replace_len, tuple(self.new_pads),
                         self.base_pads, self.kind == "cam_toggle", self.viewer_penalty)


@dataclass
class ToggleSite:
    site_id: str
    visit_idx: int
    frame: int
    kind: str
    options: List[ToggleOption]  # options[0] is always baseline (cost=0, delta_rng=0)

    @property
    def min_nonzero_cost(self) -> int:
        nz = [o.cost_frames for o in self.options[1:]]
        return min(nz) if nz else 999


@dataclass
class ComposerSolution:
    target_rng: int
    target_rng_idx: int
    achieved_rng: int
    achieved_rng_idx: int
    residual_steps: int
    total_cost_frames: int
    n_flips: int
    choices: Dict[str, int]
    selected_sites: List[Dict[str, Any]] = field(default_factory=list)
    viewer_penalty: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _parse_pad_tuple(p: Any) -> Tuple[int, int, int]:
    if isinstance(p, (list, tuple)) and len(p) == 3:
        return (int(p[0]) & 0xFFFF, int(p[1]), int(p[2]))
    if isinstance(p, dict):
        return (
            int(p.get("button", p.get("btn", 0))) & 0xFFFF,
            int(p.get("stick_x", p.get("sx", 0))),
            int(p.get("stick_y", p.get("sy", 0))),
        )
    raise ValueError(f"Unsupported pad spec: {p}")


def load_toggle_bank(
    json_path: str,
    max_frame: Optional[int] = None,
    min_frame: int = 0,
    max_site_cost: int = 2,
    max_end_dist: float = 1.0,
    *,
    max_edit_frame: Optional[int] = None,
) -> Tuple[List[ToggleSite], Dict[str, Any]]:
    """Load empirically verified toggle sites from `@tas120-explorer` JSON."""
    with open(json_path) as f:
        raw = json.load(f)

    meta = {k: v for k, v in raw.items() if k not in ("sites", "toggles", "bank")} if isinstance(raw, dict) else {}
    items = raw if isinstance(raw, list) else (raw.get("sites") or raw.get("toggles") or raw.get("bank") or [])
    sites: List[ToggleSite] = []

    for idx, it in enumerate(items):
        frame = int(it.get("frame", it.get("start_frame", it.get("frame_idx", 0))))
        if frame < min_frame or (max_frame is not None and frame >= max_frame):
            continue
        visit_idx = int(it.get("visit_idx", it.get("visit", -1)))
        site_id = str(it.get("site_id", it.get("id", f"site_{idx:04d}_f{frame}")))
        kind = str(it.get("kind", it.get("type", it.get("mech", "toggle"))))

        opts: List[ToggleOption] = [ToggleOption(label="base", cost_frames=0, delta_rng=0)]
        raw_opts = it.get("options") or it.get("choices") or [it]
        for oi, o in enumerate(raw_opts):
            cost = int(o.get("cost_frames", o.get("frame_cost", o.get("cost", 0))))
            drng = int(o.get("delta_rng", o.get("delta_rng_steps", o.get("drng", 0)))) % RNG_CYCLE_LEN
            ed = float(o.get("end_dist", 0.0))
            if not (0 <= cost <= max_site_cost and 0 <= ed <= max_end_dist) or drng == 0:
                continue
            sf = int(o.get("start_frame", o.get("frame", frame)))
            new_p = [_parse_pad_tuple(p) for p in (o.get("new_pads") or o.get("pads") or [])]
            rlen = int(o.get("replace_len", len(new_p) - cost if new_p else 0))
            op_kind = str(o.get("kind", "cam_toggle" if o.get("label") in ("btn_CL", "btn_CR", "btn_R") else kind))
            if (sf < min_frame or rlen < 0 or (max_edit_frame is not None and not rlen and not new_p)
                    or (max_edit_frame is not None and (sf >= max_edit_frame or sf + rlen > max_edit_frame))
                    or (op_kind == "cam_toggle" and "base_pads" not in o)):
                continue
            opts.append(ToggleOption(
                label=str(o.get("label", f"opt{oi}")),
                cost_frames=cost,
                delta_rng=drng,
                start_frame=sf,
                replace_len=max(0, rlen),
                new_pads=new_p,
                end_dist=ed,
                nonlinear=bool(o.get("nonlinear", False)),
                base_pads=tuple(map(_parse_pad_tuple, o["base_pads"])) if "base_pads" in o else None,
                kind=op_kind,
                viewer_penalty=max(10 if op_kind == "cam_toggle" else 0, int(o.get("viewer_penalty", 0))),
            ))

        if len(opts) > 1:
            sites.append(ToggleSite(site_id=site_id, visit_idx=visit_idx, frame=frame, kind=kind, options=opts))

    sites.sort(key=lambda s: (s.frame, s.min_nonzero_cost))
    non_overlap: List[ToggleSite] = []
    last_end = -1
    for s in sites:
        s_start = min(o.start_frame for o in s.options[1:])
        s_end = max(o.start_frame + max(1, o.replace_len) for o in s.options[1:])
        if s_start >= last_end:
            non_overlap.append(s)
            last_end = s_end
    return non_overlap, meta


# ---------------------------------------------------------------------------
# Exact Meet-in-the-Middle (MITM) Subset-Sum Solver mod 65,114
# ---------------------------------------------------------------------------

def _enumerate_half_table(
    sites: Sequence[ToggleSite],
    max_total_cost: int,
    max_states: int = 200_000,
) -> Dict[int, Tuple[int, int, int, Tuple[int, ...]]]:
    dp: Dict[int, Tuple[int, int, int, Tuple[int, ...]]] = {0: (0, 0, 0, ())}
    for s in sites:
        nxt: Dict[int, Tuple[int, int, int, Tuple[int, ...]]] = {}
        for res, (c0, p0, f0, ch0) in dp.items():
            for oi, opt in enumerate(s.options):
                nc = c0 + opt.cost_frames
                if nc > max_total_cost:
                    continue
                nf = f0 + (1 if oi != 0 else 0)
                nr = (res + opt.delta_rng) % RNG_CYCLE_LEN
                prev = nxt.get(nr)
                rank = nc, p0 + opt.viewer_penalty, nf
                if prev is None or rank < prev[:3]:
                    nxt[nr] = (*rank, ch0 + (oi,))
        if len(nxt) > max_states:
            ranked = sorted(nxt.items(), key=lambda kv: kv[1][:3])[:max_states]
            dp = dict(ranked)
        else:
            dp = nxt
    return dp


def solve_mitm_rng(
    base_rng: int,
    target_rngs: Sequence[int],
    sites: Sequence[ToggleSite],
    max_total_cost: int = 4,
    top_k: int = 16,
) -> List[ComposerSolution]:
    base_idx = RNG_INDEX.get(base_rng & 0xFFFF, -1)
    if base_idx < 0:
        raise ValueError(f"base_rng 0x{base_rng:04x} off 65,114 cycle")

    tgt_pairs: List[Tuple[int, int, int]] = []
    for tr in target_rngs:
        ti = RNG_INDEX.get(int(tr) & 0xFFFF, -1)
        if ti >= 0:
            tgt_pairs.append((int(tr) & 0xFFFF, ti, (ti - base_idx) % RNG_CYCLE_LEN))
    if not tgt_pairs:
        return []

    ordered = sorted(sites, key=lambda s: (s.min_nonzero_cost, s.frame))
    mid = len(ordered) // 2
    left_tbl = _enumerate_half_table(ordered[:mid], max_total_cost=max_total_cost)
    right_tbl = _enumerate_half_table(ordered[mid:], max_total_cost=max_total_cost)

    exact_hits: List[ComposerSolution] = []
    seen: Set[Tuple[int, ...]] = set()
    for r_res, (rc, rp, rf, rch) in right_tbl.items():
        for tr, ti, need in tgt_pairs:
            l_entry = left_tbl.get((need - r_res) % RNG_CYCLE_LEN)
            if l_entry is None:
                continue
            lc, lp, lf, lch = l_entry
            if lc + rc > max_total_cost:
                continue
            full_ch = lch + rch
            if full_ch in seen:
                continue
            seen.add(full_ch)
            choices_dict = {s.site_id: oi for s, oi in zip(ordered, full_ch) if oi != 0}
            sel_meta = [
                {"site_id": s.site_id, "visit_idx": s.visit_idx, "frame": s.frame, "kind": s.kind,
                 "option": s.options[oi].label, "cost_frames": s.options[oi].cost_frames, "delta_rng": s.options[oi].delta_rng}
                for s, oi in zip(ordered, full_ch) if oi != 0
            ]
            exact_hits.append(ComposerSolution(tr, ti, tr, ti, 0, lc + rc, lf + rf, choices_dict, sel_meta, lp + rp))

    if exact_hits:
        exact_hits.sort(key=lambda sol: (sol.total_cost_frames, sol.viewer_penalty, sol.n_flips, sol.target_rng_idx))
        return exact_hits[:top_k]

    l_res_arr = sorted(left_tbl)
    approx: List[Tuple[int, int, int, int, int, int, int, int]] = []
    for r_res, (rc, rp, rf, _) in right_tbl.items():
        for tr, ti, need in tgt_pairs:
            want_l = (need - r_res) % RNG_CYCLE_LEN
            pos = bisect_left(l_res_arr, want_l)
            for cp in (pos % len(l_res_arr), (pos - 1) % len(l_res_arr)):
                lr = int(l_res_arr[cp])
                lc, lp, lf, _ = left_tbl[lr]
                if lc + rc > max_total_cost:
                    continue
                d = (want_l - lr) % RNG_CYCLE_LEN
                approx.append((min(d, RNG_CYCLE_LEN - d), lc + rc, lp + rp, lf + rf, tr, ti, lr, r_res))

    approx.sort()
    out: List[ComposerSolution] = []
    for dist, tc, penalty, tf, tr, ti, lr, r_res in approx[:top_k]:
        full_ch = left_tbl[lr][3] + right_tbl[r_res][3]
        ach_idx = (base_idx + lr + r_res) % RNG_CYCLE_LEN
        ach_rng = int(RNG_FROM_INDEX[ach_idx])
        choices_dict = {s.site_id: oi for s, oi in zip(ordered, full_ch) if oi != 0}
        sel_meta = [
            {"site_id": s.site_id, "visit_idx": s.visit_idx, "frame": s.frame, "kind": s.kind,
             "option": s.options[oi].label, "cost_frames": s.options[oi].cost_frames, "delta_rng": s.options[oi].delta_rng}
            for s, oi in zip(ordered, full_ch) if oi != 0
        ]
        out.append(ComposerSolution(tr, ti, ach_rng, ach_idx, dist, tc, tf, choices_dict, sel_meta, penalty))
    return out


# ---------------------------------------------------------------------------
# Fast Checkpointed 4-Core Parallel Live WASM Composer (Additive + Nonlinear)
# ---------------------------------------------------------------------------

def apply_edits_slice(
    base_slice_tups: Sequence[Tuple[int, int, int]],
    slice_offset: int,
    edits: Sequence[Tuple[int, int, List[Tuple[int, int, int]]]],
) -> List[Tuple[int, int, int]]:
    """Apply edits expressed in absolute movie input coordinates."""
    return apply_edits(base_slice_tups, slice_offset,
                       [InputEdit(f, length, tuple(pads)) for f, length, pads in edits])


def assess_endpoint(base, end, delta_frames, end_rng, target_rngs, max_end_dist):
    """Use measured replay values even when the individual RNG shifts looked additive."""
    end_dist = math.dist(base.pos, end.pos)
    accepted = base.matches(end, delta_frames, max_end_dist)
    end_idx = RNG_INDEX.get(end_rng)
    residual = RNG_CYCLE_LEN
    if end_idx is not None:
        for target in target_rngs:
            target_idx = RNG_INDEX.get(target)
            if target_idx is not None:
                d = (end_idx - target_idx) % RNG_CYCLE_LEN
                residual = min(residual, d, RNG_CYCLE_LEN - d)
    return {
        "delta_frames": delta_frames, "end_dist": end_dist,
        "end_level": end.level, "end_area": end.area,
        "end_save_mask": [end.save_mask[0], end.save_mask[1].hex()],
        "end_rng": end_rng, "endpoint_preserved": accepted,
        "hit_target": accepted and end_rng in target_rngs, "min_residual": residual,
    }


def _compose_worker_eval(args):
    rom, snapshot, baseline, target_rngs, tolerance, offset, base, trailing, items = args
    jc, generator = _core()
    gen = generator.from_file(jc.JP_ROM if rom == "jp" else jc.US_ROM)
    game = gen.create_game()
    st = jc.FastState(game, jc.JP if rom == "jp" else jc.US)
    results = []
    for combo_id, choices, penalty, edits in items:
        jc.restore_mutable(gen, game, snapshot)
        st.refresh_base()
        pads = apply_edits(base, offset, edits, trailing)
        camera_frames = {edit.frame - offset for edit in edits if edit.camera}
        for i, pad in enumerate(jc.tuples_to_pads(pads)):
            if i not in camera_frames:
                game.step_game(pad)
                continue
            if not camera_probe_allowed(st.level, st.area, st.action, base + trailing, i):
                break
            tap_snapshot = jc.dump_mutable(gen, game)
            game.step_game(jc.tuples_to_pads([base[i]])[0])
            unmodified = mario_pose(st)
            jc.restore_mutable(gen, game, tap_snapshot)
            st.refresh_base()
            game.step_game(pad)
            if mario_pose(st) != unmodified:
                break
        else:
            results.append({
                "combo_id": combo_id, "cost_frames": 0, "choices": choices,
                "viewer_penalty": penalty, "n_flips": len(choices), "end_gt": st.gt,
                "ttc_speed": st.ttc_speed,
                **assess_endpoint(baseline, Endpoint.read(st), len(pads) - len(base),
                                  st.rng, target_rngs, tolerance),
            })
    return results


def _candidate_edits(sites, base, offset, proposals, budget, trailing=()):
    """Schedule bounded singles and direct live pairs/triples independently of MITM."""
    candidates = {}
    options = {site.site_id: site.options for site in sites}
    baseline = {}

    def add(choices):
        key = tuple(sorted(choices.items()))
        if key in candidates or len(candidates) >= budget:
            return
        edits = [options[site][choice].edit() for site, choice in key]
        delta = sum(len(edit.pads) - edit.length for edit in edits)
        if delta != 0:
            return
        try:
            apply_edits(base, offset, edits, trailing)
        except ValueError:
            return
        candidates[key] = (len(candidates), dict(key), sum(e.penalty for e in edits), edits)

    # Validate each option against the same original movie before composing it.
    for site in sites:
        valid = []
        for i, option in enumerate(site.options[1:], start=1):
            edit = option.edit()
            if option.cost_frames or len(edit.pads) != edit.length:
                continue
            try:
                apply_edits(base, offset, [edit], trailing)
            except ValueError:
                continue
            valid.append(i)
        if valid:
            baseline[site.site_id] = sorted(valid, key=lambda i: site.options[i].viewer_penalty)

    add({})
    for proposal in proposals[:budget // 4]:
        add(proposal.choices)
    # Leave at least half the budget for direct pair/triple replay. Try one
    # option per site before trying secondary options at the same site.
    for row in zip_longest(*baseline.values()):
        if len(candidates) >= max(1, budget // 2):
            break
        for site, i in zip(baseline, row):
            if i is not None and len(candidates) < max(1, budget // 2):
                add({site: i})

    def ensembles(size, site_ids):
        groups = list(combinations(site_ids, size))
        random.Random(2026 + size).shuffle(groups)
        # Give each placement a trial with its cleanest edits before spending
        # the remaining budget on secondary options at the same placements.
        for group in groups:
            yield dict(zip(group, (baseline[site][0] for site in group)))
        for group in groups:
            variants = product(*(baseline[site] for site in group))
            next(variants)
            for variant in variants:
                yield dict(zip(group, variant))

    for pair, triple in zip_longest(ensembles(2, baseline), ensembles(3, baseline)):
        if len(candidates) >= budget:
            break
        for choices in (pair, triple):
            if choices is not None and len(candidates) < budget:
                add(choices)
    return list(candidates.values())


def compose_live_checkpointed(
    seed_m64: str,
    toggle_bank_json: str,
    target_rngs: Sequence[int],
    rom_version: str = "jp",
    target_frame: Optional[int] = None,
    max_total_cost: int = 0,
    max_end_dist: float = 1.0,
    n_nonlinear_samples: int = 400,
    max_workers: int = 4,
    out_m64: Optional[str] = None,
    *,
    min_frame: int = 0,
) -> Dict[str, Any]:
    """Replay scoped zero-frame candidates against an exact passing-seed set."""
    if rom_version not in ("jp", "us") or not 0 <= max_end_dist <= 1.0:
        raise ValueError("expected jp/us ROM and 0..1u endpoint tolerance")
    if min(n_nonlinear_samples, max_workers) < 1 or max_total_cost < 0:
        raise ValueError("expected a positive candidate and worker budget")
    target_set = set(target_rngs)
    if not target_set or any(not 0 <= seed <= 0xFFFF for seed in target_set):
        raise ValueError("expected one or more 16-bit target seeds")
    started = time.perf_counter()
    jc, generator = _core()
    hdr, full_pads = jc.load_m64(seed_m64)
    with open(toggle_bank_json) as f:
        raw = json.load(f)
    meta = raw if isinstance(raw, dict) else {}
    eval_end = target_frame if target_frame is not None else int(meta.get("target_frame", len(full_pads)))
    if not 0 <= min_frame < eval_end <= len(full_pads):
        raise ValueError("invalid composition window")
    if meta.get("rom", rom_version) != rom_version or meta.get("target_frame", eval_end) != eval_end:
        raise ValueError("toggle bank ROM or endpoint does not match the composition")
    sites, _ = load_toggle_bank(toggle_bank_json, min_frame=min_frame, max_frame=eval_end,
                                max_site_cost=0, max_end_dist=max_end_dist, max_edit_frame=eval_end)
    if len({site.site_id for site in sites}) != len(sites):
        raise ValueError("duplicate toggle bank site IDs")
    earliest = min((o.start_frame for site in sites for o in site.options[1:]), default=eval_end)
    # Include context before the earliest edit so the cooldown sees existing taps.
    offset = max(0, earliest - CAMERA_COOLDOWN)
    gen = generator.from_file(jc.JP_ROM if rom_version == "jp" else jc.US_ROM)
    game = gen.create_game()
    st = jc.FastState(game, jc.JP if rom_version == "jp" else jc.US)
    for pad in full_pads[:offset]:
        game.step_game(pad)
    snapshot = jc.dump_mutable(gen, game)
    for pad in full_pads[offset:eval_end]:
        game.step_game(pad)
    baseline = Endpoint.read(st)
    base_rng = st.rng
    base = jc.pads_to_tuples(full_pads[offset:eval_end])
    trailing = jc.pads_to_tuples(full_pads[eval_end:eval_end + CAMERA_COOLDOWN])
    stats = meta.get("stats", {})
    nonlinear = stats.get("pairwise_tested", 0) and not stats.get("pairwise_exact_additive", 0)
    proposals = []
    if sites and not nonlinear and base_rng in RNG_INDEX:
        proposals = solve_mitm_rng(base_rng, sorted(target_set), sites, max_total_cost=0, top_k=32)
    items = _candidate_edits(sites, base, offset, proposals, n_nonlinear_samples, trailing)
    workers = min(max_workers, 4, len(items))
    args = [(rom_version, snapshot, baseline, target_set, max_end_dist, offset, base, trailing, items[i::workers])
            for i in range(workers)]
    if workers == 1:
        results = _compose_worker_eval(args[0])
    else:
        with ProcessPoolExecutor(max_workers=workers, mp_context=multiprocessing.get_context("spawn")) as pool:
            results = [result for batch in pool.map(_compose_worker_eval, args) for result in batch]

    clean_order = lambda e: (e["viewer_penalty"], e["n_flips"], e["end_dist"], e["combo_id"])
    preserved = [result for result in results if result["endpoint_preserved"]]
    hits = sorted((e for e in preserved if e["hit_target"]), key=clean_order)
    nearest = sorted((e for e in preserved if not e["hit_target"]),
                     key=lambda e: (e["min_residual"], *clean_order(e)))
    evaluated = {tuple(sorted(e["choices"].items())): e for e in results}
    accuracy = [evaluated[tuple(sorted(p.choices.items()))]["end_rng"] == p.achieved_rng
                for p in proposals if tuple(sorted(p.choices.items())) in evaluated]
    out = {
        "rom": rom_version, "seed_m64": str(seed_m64), "toggle_bank": str(toggle_bank_json),
        "sites_loaded": len(sites), "zero_f_sites": len(sites), "slice_frames": eval_end - offset,
        "base_end_rng": f"0x{base_rng:04x}", "n_targets": len(target_set),
        "combos_evaluated": len(results), "combos_preserved_pos": len(preserved),
        "distinct_end_rngs_achieved": len({e["end_rng"] for e in preserved}),
        "mitm_exact_additive_rate": f"{sum(accuracy)}/{len(accuracy)}", "target_hits": len(hits),
        "exact_hits": hits, "nearest_proposals": nearest[:16],
        "wall_s": round(time.perf_counter() - started, 2),
    }
    if hits:
        out["best"] = hits[0]
        if out_m64:
            pads = (list(full_pads[:offset]) + jc.tuples_to_pads(apply_edits(base, offset, items[hits[0]["combo_id"]][-1], trailing))
                    + list(full_pads[eval_end:]))
            check = gen.create_game()
            for pad in pads[:eval_end]:
                check.step_game(pad)
            st = jc.FastState(check, jc.JP if rom_version == "jp" else jc.US)
            if not baseline.matches(Endpoint.read(st), tolerance=max_end_dist) or st.rng != hits[0]["end_rng"]:
                raise ValueError("power-on replay failed to reproduce the exact hit")
            if eval_end < len(full_pads):
                for original, modified in zip(full_pads[eval_end:], pads[eval_end:]):
                    game.step_game(original)
                    check.step_game(modified)
                original_end = jc.FastState(game, jc.JP if rom_version == "jp" else jc.US)
                if not Endpoint.read(original_end).matches(Endpoint.read(st)) or original_end.action != st.action:
                    raise ValueError("original suffix diverged after the exact hit")
            jc.save_m64(out_m64, hdr, pads, rom=rom_version)
            out["out_m64"] = str(out_m64)
    return out


def run_self_test() -> Dict[str, Any]:
    print("=== 2^k MITM RNG Composer Self-Test (20 Binary 0f Toggles -> 99.99999% 65,114 Cycle Coverage) ===")
    rng = random.Random(1337)
    sites = [
        ToggleSite(
            site_id=f"s{i:02d}", visit_idx=90 + (i // 6), frame=10000 + i * 50, kind="0f_dust",
            options=[ToggleOption("base", 0, 0), ToggleOption("flip", 0, int(rng.randrange(1, RNG_CYCLE_LEN)), 10000 + i * 50, 1, [(0, 64, 0)])],
        )
        for i in range(20)
    ]
    base_rng = 0x9573
    t0 = time.perf_counter()
    for _ in range(10):
        tgt = int(RNG_FROM_INDEX[int(rng.randrange(RNG_CYCLE_LEN))])
        sols = solve_mitm_rng(base_rng, [tgt], sites, max_total_cost=0, top_k=1)
        assert sols and sols[0].residual_steps == 0 and sols[0].total_cost_frames == 0
    dt = (time.perf_counter() - t0) * 1000.0
    print(f"  PASS: 10/10 exact 0f targets hit in {dt:.2f} ms ({dt/10:.2f} ms/query)!")
    return {"passed": True, "ms_per_query": round(dt / 10, 2)}


def main() -> None:
    ap = argparse.ArgumentParser(description="Exponential 2^k Multi-Toggle RNG Composer")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--seed", default=None)
    ap.add_argument("--toggles", default=None)
    ap.add_argument("--rom", default="jp", choices=["jp", "us"])
    ap.add_argument("--visit", type=int, default=None)
    ap.add_argument("--target-rng", default=None, help="Explicit hex target gRandomSeed16 (e.g. 0x38ae)")
    ap.add_argument("--gpu-top-k", type=int, default=0, help="Target top-K seeds from live RTX 4080 Op 8")
    ap.add_argument("--gpu-sidecar", default="127.0.0.1:18099")
    ap.add_argument("--max-cost", type=int, default=0, help="Compatibility option; live composition requires 0f")
    ap.add_argument("--samples", type=int, default=300)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default=None)
    ap.add_argument("--summary-json", default=None)
    args = ap.parse_args()

    if args.self_test:
        res = run_self_test()
    else:
        assert args.seed and args.toggles
        targets: List[int] = []
        if args.gpu_top_k > 0:
            from gpu_matrix.rng_transplant import gpu_sidecar_op8_screen
            gpu_res, rtt = gpu_sidecar_op8_screen(args.gpu_sidecar, 14, 310, [], top_k=args.gpu_top_k)
            assert gpu_res, "GPU sidecar Op 8 unreachable"
            targets = list(gpu_res.keys())
        elif args.target_rng:
            targets = [int(x, 0) & 0xFFFF for x in args.target_rng.split(",")]
        elif args.visit is not None:
            from gpu_matrix.rng_transplant import find_us_visit_playable_anchor
            ue = find_us_visit_playable_anchor(args.visit)
            targets = [ue["load_rng"], ue["rng"]]
        else:
            raise ValueError("Specify --target-rng, --visit, or --gpu-top-k")

        res = compose_live_checkpointed(
            seed_m64=args.seed,
            toggle_bank_json=args.toggles,
            target_rngs=targets,
            rom_version=args.rom,
            max_total_cost=args.max_cost,
            n_nonlinear_samples=args.samples,
            max_workers=args.workers,
            out_m64=args.out,
        )
        print(json.dumps(res, indent=2))
    if args.summary_json:
        with open(args.summary_json, "w") as f:
            json.dump(res, f, indent=2)


if __name__ == "__main__":
    main()
