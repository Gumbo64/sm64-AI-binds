#!/usr/bin/env python3
"""RTX 4080 GPU-Accelerated 2^24..2^28 0f-Toggle MITM & Multi-Basin Solver.

Uses Triton + PyTorch on CUDA (`cuda:0`, NVIDIA GeForce RTX 4080) to solve exact
modular `RNG_INDEX` (`mod 65,114`) subset-sum / meet-in-the-middle across
20-32 zero-frame toggle sites in < 10 ms against an ENTIRE passing-basin target
set `S_pass` (`|S_pass| = 1..5,000+`), with:

1. Custom Triton kernel `_triton_expand_half_kernel`:
   Expands all `P_L` (left half) and `P_R` (right half) combinations in GPU
   registers, computing exact modular `RNG_INDEX` sums (`mod 65,114`), flip count,
   viewer penalty, endpoint distance penalty, and optional quadratic pairwise
   non-additivity / cooldown interaction penalties `W[i, j]`, then scatters the
   minimum-cost combination per residue into dense 65,114-entry L2-resident
   tables (`left_best_key[65114]`, `right_best_key[65114]`).
2. Custom Triton kernel `_triton_mitm_multibasin_kernel`:
   Tests every active right-half residue `r_R` against every target basin seed
   `s in S_pass` (plus optional per-target basin priority cost `target_cost[t]`)
   in parallel (`n_active_R x |S_pass|` probes straight out of RTX 4080 L2 cache),
   emitting exact 0f-cost matches into a GPU output ring buffer for top-K sorting
   and optional near-miss fallback when no exact hit exists.
3. Optional WASM verification handoff (`--verify-wasm`):
   Automatically hands top-K GPU proposals to a `nice -n 10` 2-4 worker `spawn`
   WASM verifier (`/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python`)
   to verify exact endpoint preservation and Frame-0 replay.

Usage:
  GPU_PY=/workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python
  "$GPU_PY" tools/gpu_matrix/gpu_0f_mitm.py --bench
  "$GPU_PY" tools/gpu_matrix/gpu_0f_mitm.py --bank bank.json --targets targets.json --top-k 64 --out proposals.json
"""

from __future__ import annotations

import argparse
import json
import math
import os
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(THIS_DIR)
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

from gpu_matrix.state_hash import RNG_CYCLE_LEN, RNG_FROM_INDEX, RNG_INDEX

try:
    import torch
    import triton
    import triton.language as tl

    HAS_GPU = torch.cuda.is_available()
except Exception:  # pragma: no cover
    torch = None
    triton = None
    tl = None
    HAS_GPU = False

WASM_PY = "/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python"
BASE_DIR = os.path.dirname(TOOLS_DIR)

# ---------------------------------------------------------------------------
# Triton GPU Kernels (RTX 4080 L2-Resident 2^24..2^28 Multi-Basin MITM)
# ---------------------------------------------------------------------------

if HAS_GPU:

    @triton.jit
    def _triton_expand_half_kernel(
        radices_ptr,        # int32[M] number of options per site in this half
        strides_ptr,        # int32[M] mixed-radix stride per site
        deltas_ptr,         # int32[M * MAX_OPTS] delta_rng mod 65114
        opt_costs_ptr,      # int32[M * MAX_OPTS] packed per-option cost
        pair_pen_ptr,       # int32[M * M] optional pairwise nonlinear/cooldown penalty
        out_res_ptr,        # int32[N_COMBOS] resulting residue mod 65114
        out_score_ptr,      # int32[N_COMBOS] total combination score
        out_valid_ptr,      # int32[N_COMBOS] 1 if valid (within max_flips & no hard conflict)
        N_COMBOS,
        M: tl.constexpr,
        MAX_OPTS: tl.constexpr,
        MAX_FLIPS: tl.constexpr,
        HAS_PAIR_PEN: tl.constexpr,
        BLOCK_SIZE: tl.constexpr,
    ):
        """Expand all mixed-radix combinations of one half in parallel GPU registers."""
        pid = tl.program_id(0)
        offs = pid * BLOCK_SIZE + tl.arange(0, BLOCK_SIZE)
        mask = offs < N_COMBOS

        rem = tl.where(mask, offs, 0)
        acc_res = tl.zeros((BLOCK_SIZE,), dtype=tl.int32)
        acc_score = tl.zeros((BLOCK_SIZE,), dtype=tl.int32)
        acc_flips = tl.zeros((BLOCK_SIZE,), dtype=tl.int32)
        active_bits = tl.zeros((BLOCK_SIZE,), dtype=tl.int32)

        for i in tl.static_range(M):
            rad = tl.load(radices_ptr + i)
            strd = tl.load(strides_ptr + i)
            choice = (rem // strd) % rad
            flat_idx = i * MAX_OPTS + choice
            dr = tl.load(deltas_ptr + flat_idx)
            sc = tl.load(opt_costs_ptr + flat_idx)
            acc_res = acc_res + dr
            acc_score = acc_score + sc
            is_nz = choice != 0
            acc_flips = acc_flips + tl.where(is_nz, 1, 0)
            active_bits = active_bits | tl.where(is_nz, 1 << i, 0)

        # Reduce mod 65,114 (acc_res < M * 65114 <= 16 * 65114 < 2^20, safe in int32)
        acc_res = acc_res % 65114

        if HAS_PAIR_PEN:
            # Quadratic interaction penalty for non-additive / nearby site pairs
            for i in tl.static_range(M):
                bi = (active_bits >> i) & 1
                for j in tl.static_range(i + 1, M):
                    bj = (active_bits >> j) & 1
                    pen = tl.load(pair_pen_ptr + i * M + j)
                    acc_score = acc_score + tl.where((bi & bj) != 0, pen, 0)

        valid = (acc_flips <= MAX_FLIPS) & (acc_score < 100000000)
        # Pack flip count into secondary bits so score strictly prefers fewer flips on ties
        final_score = acc_score * 64 + acc_flips
        tl.store(out_res_ptr + offs, acc_res, mask=mask)
        tl.store(out_score_ptr + offs, final_score, mask=mask)
        tl.store(out_valid_ptr + offs, tl.where(valid, 1, 0), mask=mask)

    @triton.jit
    def _triton_mitm_multibasin_kernel(
        r_res_ptr,          # int32[N_R] active right-half residues
        r_score_ptr,        # int32[N_R] right-half score
        r_combo_ptr,        # int32[N_R] right-half combo index
        left_best_score_ptr,# int32[65114] min left-half score per residue (INF if absent)
        left_best_combo_ptr,# int32[65114] best left-half combo index per residue (-1 if absent)
        tgt_need_ptr,       # int32[N_T] required delta = (target_idx - base_idx) % 65114
        tgt_cost_ptr,       # int32[N_T] target priority cost (0 = best)
        out_count_ptr,      # int32[1] atomic hit counter
        out_score_ptr,      # int32[MAX_HITS]
        out_lcombo_ptr,     # int32[MAX_HITS]
        out_rcombo_ptr,     # int32[MAX_HITS]
        out_tidx_ptr,       # int32[MAX_HITS]
        N_R,
        N_T,
        MAX_HITS,
        INF_SCORE: tl.constexpr,
        BLOCK_R: tl.constexpr,
        BLOCK_T: tl.constexpr,
    ):
        """2D tiled MITM probe over (active_right x target_basin) entirely in GPU L2 cache."""
        pid_r = tl.program_id(0)
        pid_t = tl.program_id(1)

        r_offs = pid_r * BLOCK_R + tl.arange(0, BLOCK_R)
        r_mask = r_offs < N_R
        r_res = tl.load(r_res_ptr + r_offs, mask=r_mask, other=0)
        r_sc = tl.load(r_score_ptr + r_offs, mask=r_mask, other=INF_SCORE)
        r_cid = tl.load(r_combo_ptr + r_offs, mask=r_mask, other=-1)

        t_start = pid_t * BLOCK_T
        t_end = tl.minimum(t_start + BLOCK_T, N_T)

        for ti in range(t_start, t_end):
            need = tl.load(tgt_need_ptr + ti)
            t_cost = tl.load(tgt_cost_ptr + ti)
            want_l = need - r_res
            want_l = tl.where(want_l < 0, want_l + 65114, want_l)
            l_sc = tl.load(left_best_score_ptr + want_l, mask=r_mask, other=INF_SCORE)
            hit = r_mask & (l_sc < INF_SCORE)
            # Only threads with exact hit perform atomic append
            if tl.sum(hit.to(tl.int32), axis=0) > 0:
                l_cid = tl.load(left_best_combo_ptr + want_l, mask=hit, other=-1)
                tot_sc = l_sc + r_sc + t_cost
                # Compute compact local offsets inside block for coalesced atomic_add
                hit_i32 = hit.to(tl.int32)
                n_block_hits = tl.sum(hit_i32, axis=0)
                base_slot = tl.atomic_add(out_count_ptr, n_block_hits)
                local_rank = tl.cumsum(hit_i32, axis=0) - 1
                slot = base_slot + local_rank
                store_mask = hit & (slot < MAX_HITS)
                tl.store(out_score_ptr + slot, tot_sc, mask=store_mask)
                tl.store(out_lcombo_ptr + slot, l_cid, mask=store_mask)
                tl.store(out_rcombo_ptr + slot, r_cid, mask=store_mask)
                tl.store(out_tidx_ptr + slot, ti, mask=store_mask)


# ---------------------------------------------------------------------------
# Site Loading & Normalization
# ---------------------------------------------------------------------------

def normalize_sites(
    raw_sites: Sequence[Dict[str, Any]],
    max_site_cost: int = 0,
    max_end_dist: float = 1.0,
    max_opts_per_site: int = 4,
    max_sites: int = 28,
    min_frame: int = 0,
    max_frame: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Filter, deduplicate, and non-overlap-pack toggle sites for GPU MITM."""
    cleaned: List[Dict[str, Any]] = []
    for idx, it in enumerate(raw_sites):
        frame = int(it.get("frame", it.get("start_frame", 0)))
        if frame < min_frame or (max_frame is not None and frame >= max_frame):
            continue
        raw_opts = it.get("options") or it.get("choices") or [it]
        opts = [
            {
                "label": "base",
                "cost_frames": 0,
                "delta_rng": 0,
                "viewer_penalty": 0,
                "end_dist": 0.0,
                "nonlinear": False,
                "start_frame": frame,
                "replace_len": 0,
                "new_pads": [],
                "base_pads": None,
                "kind": "base",
            }
        ]
        seen_dr = {0}
        # Rank options cleanest-first
        cand_opts = []
        for oi, o in enumerate(raw_opts):
            cost = int(o.get("cost_frames", o.get("frame_cost", o.get("cost", 0))))
            dr = int(o.get("delta_rng", o.get("delta_rng_steps", o.get("drng", 0)))) % RNG_CYCLE_LEN
            ed = float(o.get("end_dist", o.get("local_end_dist", 0.0)))
            if cost < 0 or cost > max_site_cost or ed > max_end_dist or dr == 0:
                continue
            vp = int(o.get("viewer_penalty", 0))
            nl = bool(o.get("nonlinear", False))
            cand_opts.append((cost, vp, 1 if nl else 0, ed, oi, dr, o))
        cand_opts.sort()
        for cost, vp, _, ed, oi, dr, o in cand_opts:
            if dr in seen_dr:
                continue
            seen_dr.add(dr)
            sf = int(o.get("start_frame", o.get("frame", frame)))
            npads = o.get("new_pads") or o.get("pads") or []
            rlen = int(o.get("replace_len", len(npads) - cost if npads else 1))
            opts.append(
                {
                    "label": str(o.get("label", f"opt{oi}")),
                    "cost_frames": cost,
                    "delta_rng": dr,
                    "viewer_penalty": vp,
                    "end_dist": ed,
                    "nonlinear": bool(o.get("nonlinear", False)),
                    "start_frame": sf,
                    "replace_len": max(0, rlen),
                    "new_pads": npads,
                    "base_pads": o.get("base_pads"),
                    "kind": str(o.get("kind", it.get("kind", "toggle"))),
                }
            )
            if len(opts) >= max_opts_per_site:
                break
        if len(opts) > 1:
            cleaned.append(
                {
                    "site_id": str(it.get("site_id", it.get("id", f"site_{idx:04d}_f{frame}"))),
                    "visit_idx": int(it.get("visit_idx", -1)),
                    "frame": frame,
                    "kind": str(it.get("kind", opts[1]["kind"])),
                    "options": opts,
                }
            )

    # Sort by cleanest first, then pack non-overlapping sites
    cleaned.sort(
        key=lambda s: (
            s["options"][1]["cost_frames"],
            s["options"][1]["viewer_penalty"],
            1 if s["options"][1]["nonlinear"] else 0,
            s["frame"],
        )
    )
    packed: List[Dict[str, Any]] = []
    intervals: List[Tuple[int, int]] = []
    for s in cleaned:
        s0 = min(o["start_frame"] for o in s["options"][1:])
        s1 = max(o["start_frame"] + max(1, o["replace_len"]) for o in s["options"][1:])
        if any(not (s1 <= a or s0 >= b) for a, b in intervals):
            continue
        packed.append(s)
        intervals.append((s0, s1))
        if len(packed) >= max_sites:
            break
    packed.sort(key=lambda s: s["frame"])
    return packed


def _split_balanced_halves(
    sites: Sequence[Dict[str, Any]],
    max_half_combos: int = 262_144,
    max_half_sites: int = 16,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """Split sites into Left and Right halves maximizing product P_L * P_R under GPU cap.

    Interleaves sites across halves so both halves span the full time window and
    achieve balanced cardinality (e.g., 12+12 binary -> 4096 x 4096 = 2^24 combos,
    or 14+14 binary -> 16384 x 16384 = 2^28 combos).
    """
    left: List[Dict[str, Any]] = []
    right: List[Dict[str, Any]] = []
    pl = 1
    pr = 1
    for s in sites:
        k = len(s["options"])
        # Assign to whichever half has smaller product so far (respecting caps)
        can_l = len(left) < max_half_sites and pl * k <= max_half_combos
        can_r = len(right) < max_half_sites and pr * k <= max_half_combos
        if can_l and (not can_r or pl <= pr):
            left.append(s)
            pl *= k
        elif can_r:
            right.append(s)
            pr *= k
        else:
            # Try trimming site to binary (2 options) if it still fits
            if k > 2:
                s2 = dict(s)
                s2["options"] = s["options"][:2]
                if len(left) < max_half_sites and pl * 2 <= max_half_combos and (pl <= pr or not (len(right) < max_half_sites and pr * 2 <= max_half_combos)):
                    left.append(s2)
                    pl *= 2
                elif len(right) < max_half_sites and pr * 2 <= max_half_combos:
                    right.append(s2)
                    pr *= 2
    return left, right


def _build_half_tensors(
    half_sites: Sequence[Dict[str, Any]],
    pair_penalties: Optional[Dict[Tuple[str, str], int]] = None,
    device: str = "cuda",
) -> Tuple[int, int, "torch.Tensor", "torch.Tensor", "torch.Tensor", "torch.Tensor", "torch.Tensor", bool]:
    """Pack one half's mixed-radix tables onto GPU."""
    m = len(half_sites)
    if m == 0:
        rad = torch.ones((1,), dtype=torch.int32, device=device)
        strd = torch.ones((1,), dtype=torch.int32, device=device)
        dl = torch.zeros((1,), dtype=torch.int32, device=device)
        cs = torch.zeros((1,), dtype=torch.int32, device=device)
        pp = torch.zeros((1,), dtype=torch.int32, device=device)
        return 1, 1, rad, strd, dl, cs, pp, False

    max_opts = max(len(s["options"]) for s in half_sites)
    radices = np.array([len(s["options"]) for s in half_sites], dtype=np.int32)
    strides = np.ones(m, dtype=np.int32)
    total = 1
    for i in range(m):
        strides[i] = total
        total *= int(radices[i])

    deltas = np.zeros((m, max_opts), dtype=np.int32)
    costs = np.zeros((m, max_opts), dtype=np.int32)
    for i, s in enumerate(half_sites):
        for oi, o in enumerate(s["options"]):
            deltas[i, oi] = int(o["delta_rng"]) % RNG_CYCLE_LEN
            if oi == 0:
                costs[i, oi] = 0
            else:
                vp = int(o.get("viewer_penalty", 0))
                ed_pen = int(round(float(o.get("end_dist", 0.0)) * 20.0))
                nl_pen = 40 if o.get("nonlinear", False) else 0
                frame_pen = int(o.get("cost_frames", 0)) * 10000
                costs[i, oi] = frame_pen + vp * 10 + nl_pen + ed_pen

    pp_arr = np.zeros((m, m), dtype=np.int32)
    has_pp = False
    if pair_penalties:
        for i in range(m):
            idi = half_sites[i]["site_id"]
            for j in range(i + 1, m):
                idj = half_sites[j]["site_id"]
                p = pair_penalties.get((idi, idj), pair_penalties.get((idj, idi), 0))
                if p:
                    pp_arr[i, j] = int(p)
                    pp_arr[j, i] = int(p)
                    has_pp = True
    # Also enforce camera cooldown penalty within the half (30f)
    for i in range(m):
        if half_sites[i]["kind"] != "cam_toggle":
            continue
        for j in range(i + 1, m):
            if half_sites[j]["kind"] == "cam_toggle" and abs(half_sites[i]["frame"] - half_sites[j]["frame"]) < 30:
                pp_arr[i, j] = 200_000_000
                pp_arr[j, i] = 200_000_000
                has_pp = True

    return (
        total,
        max_opts,
        torch.from_numpy(radices).to(device),
        torch.from_numpy(strides).to(device),
        torch.from_numpy(deltas.reshape(-1)).to(device),
        torch.from_numpy(costs.reshape(-1)).to(device),
        torch.from_numpy(pp_arr.reshape(-1)).to(device),
        has_pp,
    )


def _decode_combo(combo_idx: int, half_sites: Sequence[Dict[str, Any]]) -> Dict[str, int]:
    choices: Dict[str, int] = {}
    rem = int(combo_idx)
    for s in half_sites:
        rad = len(s["options"])
        ch = rem % rad
        rem //= rad
        if ch != 0:
            choices[s["site_id"]] = ch
    return choices


def _expand_half_gpu(
    half_sites: Sequence[Dict[str, Any]],
    max_flips: int,
    pair_penalties: Optional[Dict[Tuple[str, str], int]] = None,
) -> Tuple["torch.Tensor", "torch.Tensor", "torch.Tensor", int]:
    """Expand one half on RTX 4080 and return `(res[N], score[N], valid[N], total_combos)`."""
    if not half_sites:
        return (
            torch.zeros((1,), dtype=torch.int32, device="cuda"),
            torch.zeros((1,), dtype=torch.int32, device="cuda"),
            torch.ones((1,), dtype=torch.int32, device="cuda"),
            1,
        )
    total, max_opts, t_rad, t_strd, t_dl, t_cs, t_pp, has_pp = _build_half_tensors(
        half_sites, pair_penalties=pair_penalties, device="cuda"
    )
    out_res = torch.empty((total,), dtype=torch.int32, device="cuda")
    out_score = torch.empty((total,), dtype=torch.int32, device="cuda")
    out_valid = torch.empty((total,), dtype=torch.int32, device="cuda")

    block = 256
    grid = ((total + block - 1) // block,)
    _triton_expand_half_kernel[grid](
        t_rad, t_strd, t_dl, t_cs, t_pp,
        out_res, out_score, out_valid,
        total,
        M=len(half_sites),
        MAX_OPTS=max_opts,
        MAX_FLIPS=max_flips,
        HAS_PAIR_PEN=has_pp,
        BLOCK_SIZE=block,
    )
    return out_res, out_score, out_valid, total


def _reduce_best_per_residue_gpu(
    res: "torch.Tensor",
    score: "torch.Tensor",
    valid: "torch.Tensor",
) -> Tuple["torch.Tensor", "torch.Tensor"]:
    """Compute minimum-score combo per residue in [0..65113] using int64 scatter_reduce_."""
    INF_SC = 1_000_000_000
    n = res.shape[0]
    v_mask = valid != 0
    v_idx = torch.nonzero(v_mask, as_tuple=False).squeeze(1)
    best_packed = torch.full((RNG_CYCLE_LEN,), (INF_SC << 32) | 0x7FFFFFFF, dtype=torch.int64, device="cuda")
    if v_idx.numel() > 0:
        v_res = res[v_idx].to(torch.int64)
        v_sc = score[v_idx].to(torch.int64)
        packed = (v_sc << 32) | v_idx.to(torch.int64)
        best_packed.scatter_reduce_(0, v_res, packed, reduce="amin", include_self=True)
    best_score = (best_packed >> 32).to(torch.int32)
    best_combo = (best_packed & 0x7FFFFFFF).to(torch.int32)
    best_combo = torch.where(best_score < INF_SC, best_combo, torch.full_like(best_combo, -1))
    return best_score, best_combo


def solve_gpu_0f_mitm(
    base_rng: int,
    target_rngs: Sequence[int],
    sites: Sequence[Dict[str, Any]],
    *,
    target_costs: Optional[Sequence[int]] = None,
    pair_penalties: Optional[Dict[Tuple[str, str], int]] = None,
    max_flips_per_half: int = 12,
    max_total_flips: int = 20,
    max_half_combos: int = 262_144,
    max_hits_buf: int = 262_144,
    top_k: int = 64,
    dedup_by_target: bool = False,
    allow_near_miss: bool = True,
) -> Dict[str, Any]:
    """Solve 2^24..2^28 0f-toggle MITM against a multi-seed passing basin on RTX 4080.

    Returns a dictionary containing `exact_hits`, `near_misses`, timing breakdown
    (`gpu_ms`, `total_ms`, `search_space`, `left_combos`, `right_combos`,
    `left_coverage`, `right_coverage`, `exact_hit_count`), ready for WASM verification.
    """
    t_total0 = time.perf_counter()
    base_idx = int(RNG_INDEX[int(base_rng) & 0xFFFF])
    if base_idx < 0:
        raise ValueError(f"base_rng 0x{base_rng:04x} is off the 65,114 main RNG cycle")

    # Deduplicate valid target seeds on the 65,114 cycle
    t_rngs_clean: List[int] = []
    t_idxs_clean: List[int] = []
    t_needs_clean: List[int] = []
    t_costs_clean: List[int] = []
    seen_t = set()
    for i, tr in enumerate(target_rngs):
        tr16 = int(tr) & 0xFFFF
        if tr16 in seen_t:
            continue
        ti = int(RNG_INDEX[tr16])
        if ti < 0:
            continue
        seen_t.add(tr16)
        t_rngs_clean.append(tr16)
        t_idxs_clean.append(ti)
        t_needs_clean.append((ti - base_idx) % RNG_CYCLE_LEN)
        t_costs_clean.append(int(target_costs[i]) if target_costs is not None else 0)

    if not t_rngs_clean:
        return {"exact_hits": [], "near_misses": [], "error": "no valid target_rngs on 65114 cycle"}

    left_sites, right_sites = _split_balanced_halves(sites, max_half_combos=max_half_combos)
    if not HAS_GPU:
        raise RuntimeError("RTX 4080 CUDA/Triton required — run with backbone/.venv/bin/python")

    INF_SC = 1_000_000_000

    # Ensure CUDA event timing captures exact GPU execution time
    ev_start = torch.cuda.Event(enable_timing=True)
    ev_end = torch.cuda.Event(enable_timing=True)

    torch.cuda.synchronize()
    ev_start.record()

    # 1. Expand Left and Right halves in parallel GPU registers
    l_res, l_score, l_valid, p_l = _expand_half_gpu(left_sites, max_flips_per_half, pair_penalties)
    r_res, r_score, r_valid, p_r = _expand_half_gpu(right_sites, max_flips_per_half, pair_penalties)

    # 2. Reduce both halves to dense 65,114-entry L2-resident best-per-residue tables
    l_best_sc, l_best_cid = _reduce_best_per_residue_gpu(l_res, l_score, l_valid)
    r_best_sc, r_best_cid = _reduce_best_per_residue_gpu(r_res, r_score, r_valid)

    # Active right residues (compact list for 2D Triton MITM kernel)
    r_active_res = torch.nonzero(r_best_sc < INF_SC, as_tuple=False).squeeze(1).to(torch.int32)
    r_active_sc = r_best_sc[r_active_res]
    r_active_cid = r_best_cid[r_active_res]
    n_r_active = int(r_active_res.numel())
    n_l_active = int((l_best_sc < INF_SC).sum().item())

    # 3. Launch 2D tiled Triton MITM multi-basin probe
    t_need = torch.tensor(t_needs_clean, dtype=torch.int32, device="cuda")
    t_cost = torch.tensor(t_costs_clean, dtype=torch.int32, device="cuda")
    n_t = len(t_needs_clean)

    out_count = torch.zeros((1,), dtype=torch.int32, device="cuda")
    out_score = torch.empty((max_hits_buf,), dtype=torch.int32, device="cuda")
    out_lcid = torch.empty((max_hits_buf,), dtype=torch.int32, device="cuda")
    out_rcid = torch.empty((max_hits_buf,), dtype=torch.int32, device="cuda")
    out_tidx = torch.empty((max_hits_buf,), dtype=torch.int32, device="cuda")

    if n_r_active > 0 and n_l_active > 0:
        block_r = 128
        block_t = 64 if n_t >= 64 else max(1, n_t)
        grid = ((n_r_active + block_r - 1) // block_r, (n_t + block_t - 1) // block_t)
        _triton_mitm_multibasin_kernel[grid](
            r_active_res, r_active_sc, r_active_cid,
            l_best_sc, l_best_cid,
            t_need, t_cost,
            out_count, out_score, out_lcid, out_rcid, out_tidx,
            n_r_active, n_t, max_hits_buf,
            INF_SCORE=INF_SC,
            BLOCK_R=block_r,
            BLOCK_T=block_t,
        )

    total_hits_found = int(out_count.item())
    n_stored = min(total_hits_found, max_hits_buf)

    # 4. GPU top-K selection (only copy top-K*4 hits back to CPU!)
    exact_hits: List[Dict[str, Any]] = []
    if n_stored > 0:
        k_pull = min(n_stored, max(top_k * 8, 256))
        top_vals, top_pos = torch.topk(out_score[:n_stored], k=k_pull, largest=False, sorted=True)
        h_scores = top_vals.cpu().numpy()
        h_lcid = out_lcid[top_pos].cpu().numpy()
        h_rcid = out_rcid[top_pos].cpu().numpy()
        h_tidx = out_tidx[top_pos].cpu().numpy()
    else:
        h_scores = h_lcid = h_rcid = h_tidx = np.empty((0,), dtype=np.int32)

    ev_end.record()
    torch.cuda.synchronize()
    gpu_ms = float(ev_start.elapsed_time(ev_end))

    # Decode top hits & apply cross-half camera cooldown / flip-cap / pair-penalty checks
    site_map = {s["site_id"]: s for s in (left_sites + right_sites)}
    seen_targets = set()
    seen_combos = set()
    for sc, lc, rc, ti in zip(h_scores, h_lcid, h_rcid, h_tidx):
        ch = _decode_combo(int(lc), left_sites)
        ch.update(_decode_combo(int(rc), right_sites))
        if len(ch) > max_total_flips:
            continue
        key = tuple(sorted(ch.items()))
        if key in seen_combos:
            continue
        # Cross-half camera cooldown check
        cam_frames = sorted(site_map[sid]["frame"] for sid in ch if site_map[sid]["kind"] == "cam_toggle")
        if any(cam_frames[i + 1] - cam_frames[i] < 30 for i in range(len(cam_frames) - 1)):
            continue
        # Cross-half nonlinear pair penalty adjustment
        extra_pen = 0
        if pair_penalties:
            sids = list(ch.keys())
            for i in range(len(sids)):
                for j in range(i + 1, len(sids)):
                    extra_pen += pair_penalties.get((sids[i], sids[j]), pair_penalties.get((sids[j], sids[i]), 0))
        tr = t_rngs_clean[int(ti)]
        if dedup_by_target and tr in seen_targets:
            continue
        seen_combos.add(key)
        seen_targets.add(tr)

        # Verify exact modular sum on CPU as sanity assertion
        acc_dr = sum(site_map[sid]["options"][oi]["delta_rng"] for sid, oi in ch.items()) % RNG_CYCLE_LEN
        ach_idx = (base_idx + acc_dr) % RNG_CYCLE_LEN
        ach_rng = int(RNG_FROM_INDEX[ach_idx])
        assert ach_rng == tr, f"MITM mismatch: got 0x{ach_rng:04x}, expected 0x{tr:04x}"

        total_cost_f = sum(site_map[sid]["options"][oi]["cost_frames"] for sid, oi in ch.items())
        total_vp = sum(site_map[sid]["options"][oi]["viewer_penalty"] for sid, oi in ch.items())
        selected_sites = [
            {
                "site_id": sid,
                "frame": site_map[sid]["frame"],
                "kind": site_map[sid]["kind"],
                "option_idx": oi,
                "option": site_map[sid]["options"][oi]["label"],
                "delta_rng": site_map[sid]["options"][oi]["delta_rng"],
                "cost_frames": site_map[sid]["options"][oi]["cost_frames"],
                "start_frame": site_map[sid]["options"][oi]["start_frame"],
                "replace_len": site_map[sid]["options"][oi]["replace_len"],
                "new_pads": site_map[sid]["options"][oi]["new_pads"],
                "base_pads": site_map[sid]["options"][oi].get("base_pads"),
            }
            for sid, oi in sorted(ch.items(), key=lambda kv: site_map[kv[0]]["frame"])
        ]
        exact_hits.append(
            {
                "target_rng": tr,
                "target_rng_hex": f"0x{tr:04x}",
                "target_rng_idx": t_idxs_clean[int(ti)],
                "residual_steps": 0,
                "total_cost_frames": total_cost_f,
                "viewer_penalty": total_vp,
                "n_flips": len(ch),
                "gpu_score": int(sc) + extra_pen * 64,
                "choices": ch,
                "selected_sites": selected_sites,
            }
        )
        if len(exact_hits) >= top_k:
            break

    exact_hits.sort(key=lambda h: (h["total_cost_frames"], h["gpu_score"], h["n_flips"]))

    # Optional near-miss fallback on GPU if exact_hits is empty
    near_misses: List[Dict[str, Any]] = []
    if allow_near_miss and not exact_hits and n_r_active > 0 and n_l_active > 0:
        l_active_res = torch.nonzero(l_best_sc < INF_SC, as_tuple=False).squeeze(1).to(torch.int32)
        # Check nearest left residue for each (r_active, first 64 targets) using torch.searchsorted
        t_sub = t_need[: min(n_t, 64)]
        want_l = (t_sub[:, None] - r_active_res[None, :]) % RNG_CYCLE_LEN  # [T, NR]
        pos = torch.searchsorted(l_active_res, want_l)
        n_la = l_active_res.numel()
        p_hi = pos % n_la
        p_lo = (pos - 1) % n_la
        d_hi = (l_active_res[p_hi] - want_l) % RNG_CYCLE_LEN
        d_hi = torch.minimum(d_hi, RNG_CYCLE_LEN - d_hi)
        d_lo = (want_l - l_active_res[p_lo]) % RNG_CYCLE_LEN
        d_lo = torch.minimum(d_lo, RNG_CYCLE_LEN - d_lo)
        use_hi = d_hi <= d_lo
        best_d = torch.where(use_hi, d_hi, d_lo)
        best_l_res = torch.where(use_hi, l_active_res[p_hi], l_active_res[p_lo])
        flat_d = best_d.reshape(-1)
        k_nm = min(int(flat_d.numel()), min(top_k, 32))
        nm_vals, nm_pos = torch.topk(flat_d, k=k_nm, largest=False, sorted=True)
        nr_len = r_active_res.numel()
        for dv, fp in zip(nm_vals.cpu().tolist(), nm_pos.cpu().tolist()):
            ti = fp // nr_len
            ri = fp % nr_len
            lr = int(best_l_res[ti, ri].item())
            lc = int(l_best_cid[lr].item())
            rc = int(r_active_cid[ri].item())
            ch = _decode_combo(lc, left_sites)
            ch.update(_decode_combo(rc, right_sites))
            acc_dr = sum(site_map[sid]["options"][oi]["delta_rng"] for sid, oi in ch.items()) % RNG_CYCLE_LEN
            ach_idx = (base_idx + acc_dr) % RNG_CYCLE_LEN
            ach_rng = int(RNG_FROM_INDEX[ach_idx])
            near_misses.append(
                {
                    "target_rng": t_rngs_clean[ti],
                    "target_rng_hex": f"0x{t_rngs_clean[ti]:04x}",
                    "achieved_rng": ach_rng,
                    "achieved_rng_hex": f"0x{ach_rng:04x}",
                    "residual_steps": int(dv),
                    "n_flips": len(ch),
                    "choices": ch,
                }
            )

    total_ms = (time.perf_counter() - t_total0) * 1000.0
    return {
        "backend": f"triton_cuda_{torch.cuda.get_device_name(0)}",
        "base_rng": int(base_rng) & 0xFFFF,
        "base_rng_hex": f"0x{int(base_rng) & 0xFFFF:04x}",
        "n_sites_used": len(left_sites) + len(right_sites),
        "left_sites": len(left_sites),
        "right_sites": len(right_sites),
        "left_combos": p_l,
        "right_combos": p_r,
        "search_space": p_l * p_r,
        "left_active_residues": n_l_active,
        "right_active_residues": n_r_active,
        "n_targets": n_t,
        "exact_hit_count_total": total_hits_found,
        "exact_hits_returned": len(exact_hits),
        "gpu_ms": round(gpu_ms, 3),
        "total_ms": round(total_ms, 3),
        "exact_hits": exact_hits,
        "near_misses": near_misses,
    }


# ---------------------------------------------------------------------------
# WASM Top-K Verification Handoff (runs in sm64-binds venv, nice -n 10, <=4T)
# ---------------------------------------------------------------------------

def verify_proposals_wasm(
    seed_m64: str,
    rom_version: str,
    target_frame: int,
    target_rngs: Sequence[int],
    proposals: Sequence[Dict[str, Any]],
    *,
    workers: int = 4,
    max_end_dist: float = 1.0,
    out_m64: Optional[str] = None,
) -> Dict[str, Any]:
    """Invoke `nice -n 10` 2-4T spawn WASM verifier on GPU MITM proposals."""
    payload = {
        "seed_m64": os.path.abspath(seed_m64),
        "rom": rom_version,
        "target_frame": int(target_frame),
        "target_rngs": [int(x) & 0xFFFF for x in target_rngs],
        "max_end_dist": float(max_end_dist),
        "workers": max(1, min(4, int(workers))),
        "out_m64": os.path.abspath(out_m64) if out_m64 else None,
        "proposals": list(proposals),
    }
    worker_script = os.path.join(THIS_DIR, "_wasm_verify_worker.py")
    proc = subprocess.run(
        ["nice", "-n", "10", WASM_PY, worker_script],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"WASM verifier failed (rc={proc.returncode}):\n{proc.stderr}\n{proc.stdout}")
    return json.loads(proc.stdout)


# ---------------------------------------------------------------------------
# Benchmark & Self-Test
# ---------------------------------------------------------------------------

def run_benchmark() -> Dict[str, Any]:
    import random

    print("=== RTX 4080 GPU 0f-Toggle Multi-Basin MITM Benchmark ===", flush=True)
    print(f"  Device: {torch.cuda.get_device_name(0)} | Triton {triton.__version__} | PyTorch {torch.__version__}", flush=True)

    rng = random.Random(2026)
    configs = [
        ("2^20 (20 binary) x |S|=1",    20, 2, 1),
        ("2^24 (24 binary) x |S|=1",    24, 2, 1),
        ("2^24 (24 binary) x |S|=100",  24, 2, 100),
        ("2^24 (24 binary) x |S|=1000", 24, 2, 1000),
        ("2^24 (24 binary) x |S|=5000", 24, 2, 5000),
        ("2^28 (28 binary) x |S|=1000", 28, 2, 1000),
        ("3^16 (16 ternary) x |S|=500", 16, 3, 500),
    ]

    # Warmup JIT compilation for binary and ternary kernels
    warm_sites = [
        {
            "site_id": f"w{i:02d}",
            "frame": 1000 + i * 50,
            "kind": "stick_wiggle",
            "options": [
                {"label": "base", "cost_frames": 0, "delta_rng": 0, "viewer_penalty": 0, "end_dist": 0.0, "start_frame": 1000 + i * 50, "replace_len": 1, "new_pads": []},
                {"label": "f1", "cost_frames": 0, "delta_rng": int(rng.randrange(1, RNG_CYCLE_LEN)), "viewer_penalty": 0, "end_dist": 0.0, "start_frame": 1000 + i * 50, "replace_len": 1, "new_pads": [[0, 6, 0]]},
            ],
        }
        for i in range(24)
    ]
    _ = solve_gpu_0f_mitm(0x1AC6, [0xD103], warm_sites, top_k=16)

    bench_rows = []
    for label, n_sites, n_opts, n_targets in configs:
        sites = []
        for i in range(n_sites):
            opts = [{"label": "base", "cost_frames": 0, "delta_rng": 0, "viewer_penalty": 0, "end_dist": 0.0, "start_frame": 1000 + i * 40, "replace_len": 1, "new_pads": []}]
            for oi in range(1, n_opts):
                opts.append({
                    "label": f"opt{oi}",
                    "cost_frames": 0,
                    "delta_rng": int(rng.randrange(1, RNG_CYCLE_LEN)),
                    "viewer_penalty": oi - 1,
                    "end_dist": 0.0,
                    "start_frame": 1000 + i * 40,
                    "replace_len": 1,
                    "new_pads": [[0, 6 * oi, 0]],
                })
            sites.append({"site_id": f"s{i:02d}", "frame": 1000 + i * 40, "kind": "stick_wiggle", "options": opts})

        targets = [int(RNG_FROM_INDEX[rng.randrange(RNG_CYCLE_LEN)]) for _ in range(n_targets)]
        # Warmup unique M
        _ = solve_gpu_0f_mitm(0x1AC6, targets, sites, top_k=32)
        res = solve_gpu_0f_mitm(0x1AC6, targets, sites, top_k=32)
        assert res["exact_hits_returned"] > 0, f"Expected exact hits for {label}"
        row = {
            "case": label,
            "search_space": res["search_space"],
            "n_targets": res["n_targets"],
            "gpu_ms": res["gpu_ms"],
            "total_ms": res["total_ms"],
            "exact_hits_total": res["exact_hit_count_total"],
            "best_flips": res["exact_hits"][0]["n_flips"],
            "best_target": res["exact_hits"][0]["target_rng_hex"],
        }
        bench_rows.append(row)
        print(
            f"  [PASS] {label:30s} | space={row['search_space']:>11,d} | "
            f"gpu={row['gpu_ms']:6.3f} ms | total={row['total_ms']:6.2f} ms | "
            f"hits={row['exact_hits_total']:>8,d} | best_flips={row['best_flips']}",
            flush=True,
        )
    return {"passed": True, "device": torch.cuda.get_device_name(0), "benchmarks": bench_rows}


def main() -> None:
    ap = argparse.ArgumentParser(description="RTX 4080 GPU 2^24..2^28 0f-Toggle Multi-Basin MITM Solver")
    ap.add_argument("--bench", action="store_true", help="Run RTX 4080 multi-basin MITM benchmarks")
    ap.add_argument("--bank", help="Toggle bank JSON (compatible with mine_toggle_bank / mine_midlevel_0f)")
    ap.add_argument("--base-rng", help="Override base gRandomSeed16 (hex or int)")
    ap.add_argument("--targets", help="Comma-separated hex RNG targets OR path to JSON passing-basin file")
    ap.add_argument("--top-k", type=int, default=64)
    ap.add_argument("--max-sites", type=int, default=28)
    ap.add_argument("--max-opts", type=int, default=3)
    ap.add_argument("--max-flips", type=int, default=16)
    ap.add_argument("--out", help="Output JSON path for GPU proposals")
    ap.add_argument("--verify-wasm", action="store_true", help="Verify top-K GPU proposals in live WASM (nice -n 10, <=4T)")
    ap.add_argument("--seed-m64", help="Seed .m64 path for --verify-wasm (defaults to bank's seed_m64)")
    ap.add_argument("--rom", choices=("jp", "us"), default=None)
    ap.add_argument("--target-frame", type=int, default=None)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out-m64", help="Write best WASM-verified .m64 here")
    args = ap.parse_args()

    if args.bench:
        res = run_benchmark()
        if args.out:
            os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
            with open(args.out, "w") as f:
                json.dump(res, f, indent=2)
        return

    if not args.bank or not args.targets:
        ap.error("Specify --bench OR both --bank and --targets")

    with open(args.bank) as f:
        bank = json.load(f)
    raw_sites = bank.get("sites", bank) if isinstance(bank, dict) else bank
    base_rng = int(args.base_rng, 0) if args.base_rng else int(bank["base_rng"])
    sites = normalize_sites(raw_sites, max_site_cost=0, max_opts_per_site=args.max_opts, max_sites=args.max_sites)

    # Parse targets from JSON file or comma-separated hex list
    target_costs = None
    if os.path.exists(args.targets):
        with open(args.targets) as f:
            tdata = json.load(f)
        if isinstance(tdata, list):
            targets = [int(x, 0) if isinstance(x, str) else int(x) for x in tdata]
        elif "target_seeds" in tdata:
            targets = [int(x, 0) if isinstance(x, str) else int(x) for x in tdata["target_seeds"]]
        elif "hits" in tdata:
            targets = [int(h["rng"], 0) if isinstance(h["rng"], str) else int(h["rng"]) for h in tdata["hits"]]
            if all("cost" in h for h in tdata["hits"]):
                target_costs = [int(h["cost"]) for h in tdata["hits"]]
        else:
            raise ValueError(f"Unrecognized targets JSON structure in {args.targets}")
    else:
        targets = [int(x.strip(), 0) for x in args.targets.split(",") if x.strip()]

    res = solve_gpu_0f_mitm(
        base_rng=base_rng,
        target_rngs=targets,
        sites=sites,
        target_costs=target_costs,
        max_total_flips=args.max_flips,
        top_k=args.top_k,
    )
    print(
        f"[GPU MITM] space={res['search_space']:,d} ({res['left_sites']}+{res['right_sites']} sites) | "
        f"|S_pass|={res['n_targets']} | gpu={res['gpu_ms']:.3f} ms | "
        f"exact_hits={res['exact_hit_count_total']:,d} (returned {res['exact_hits_returned']})",
        flush=True,
    )

    if args.verify_wasm and res["exact_hits"]:
        seed_m64 = args.seed_m64 or bank["seed_m64"]
        rom = args.rom or bank.get("rom", "jp")
        tf = args.target_frame or bank["target_frame"]
        vres = verify_proposals_wasm(
            seed_m64=seed_m64,
            rom_version=rom,
            target_frame=tf,
            target_rngs=targets,
            proposals=res["exact_hits"],
            workers=args.workers,
            out_m64=args.out_m64,
        )
        res["wasm_verification"] = vres
        print(
            f"[WASM VERIFY] tested={vres['tested']} preserved={vres['preserved']} "
            f"exact_pred={vres['exact_predicted']} target_hits={vres['target_hits']} "
            f"wall={vres['wall_s']}s out={vres.get('out_m64')}",
            flush=True,
        )

    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w") as f:
            json.dump(res, f, indent=2)


if __name__ == "__main__":
    main()
