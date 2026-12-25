#!/usr/bin/env python3
"""Batched Triton GPU Compute Sidecar for `venturi` (Ops 8 & 9 + Ops 1/6/7 protocol).

Uses the EXACT same binary TCP framing as `engine/src/bin/atlas_gpu_bench.rs` and
`backbone/venturi_gpu_sidecar.py` (`127.0.0.1:18099` by default):
  Request:  `<II` `(op: u32, payload_len: u32)` + `payload[payload_len]`
  Response: `<I`  `(reply_len: u32)` + `reply[reply_len]`

Supported Ops:
  Op 1 INFO                  () -> JSON bytes
  Op 6 STATS                 () -> JSON bytes
  Op 7 SHUTDOWN              () -> b"OK"
  Op 8 GPU_RNG_SCREEN        Batched RTX 4080 Triton exact SM64 `random_u16()` + TTC 6-mech
                             screening (`26.7B obj-fps`, `0.76 ms` for all 65,536 seeds).
                             Req (`16 + 4*N` B):
                               `<IIII` `(course_id, horizon, top_k, n_seeds)` + `seeds: [u32; N]`
                               (If `n_seeds == 0`, sweeps all 65,536 `gRandomSeed16` values `[0..65535]`.)
                             Rep (`8 + 32*M` B):
                               `<II` `(gpu_us, m_out)` + `M * <III5f`
                               `(start_rng: u32, end_rng: u32, obj_sig: u32, scores: [f32; 5])`
  Op 9 GPU_MARIO_SCATTERSHOT Batched RTX 4080 Triton 64B SoA Mario 3D kinematic scattershot
                             (`106.7B Mario-fps`, `0.44 ms` for 262k x 180f) returning top-K
                             ready-to-step packed N64 `GamePad` sequences for Rust `SeedSource`!
                             Req (`68` B):
                               `<13f4I` `(init_pos[3], init_vel[3], goal_pos[3], floor_y, wall_lim,
                                         cam_yaw_rad, goal_radius, n_trajectories, horizon, top_k, seed)`
                             Rep (`12 + K * (12 + 4*H)` B):
                               `<III` `(gpu_us, k_out, horizon)` +
                               `K * (<fII (best_dist, best_frame, prng_seed) + pads: [u32; H])`
                               where each pad `u32` = `(button:u16 << 16) | ((sx:i8 & 0xFF) << 8) | (sy:i8 & 0xFF)`.
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import os
import socket
import struct
import sys
import threading
import time
from collections import OrderedDict, defaultdict
from concurrent.futures import ProcessPoolExecutor
from itertools import count
from typing import Any, Dict, Tuple

import numpy as np

# Ensure `tools/gpu_matrix` is importable regardless of cwd
_THIS_DIR = os.path.dirname(os.path.abspath(__file__))
_OBRRT_V2_DIR = os.path.abspath(os.path.join(_THIS_DIR, "..", ".."))
_TOOLS_DIR = os.path.join(_OBRRT_V2_DIR, "tools")
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

from gpu_matrix.gpu_kernels import (  # noqa: E402
    HAS_GPU,
    OP11_HDR_BYTES,
    OP11_HDR_FMT,
    gpu_mario_scattershot,
    gpu_qstep_geo_screen,
    gpu_rng_ttc_screen,
    reconstruct_mario_pads,
    verify_gpu_rng_bit_exact,
)

OP_INFO = 1
OP_STATS = 6
OP_SHUTDOWN = 7
OP_GPU_RNG_SCREEN = 8
OP_GPU_MARIO_SCATTERSHOT = 9
OP_GPU_THOMPSON_BATCH = 10
OP_GPU_QSTEP_GEO_SCREEN = 11

OP8_HDR_FMT = "<IIII"
OP8_HDR_BYTES = struct.calcsize(OP8_HDR_FMT)  # 16
OP8_REC_FMT = "<III5f"
OP8_REC_BYTES = struct.calcsize(OP8_REC_FMT)  # 32

OP9_REQ_FMT = "<13f4I"
OP9_REQ_BYTES = struct.calcsize(OP9_REQ_FMT)  # 68

MAX_SESSIONS = 4
# Reserved handler time with zero picks and zero eligible rows. Legacy
# clients see an empty batch and safely fall back to the CPU.
OP10_NEED_FULL = struct.pack("<III", 0xFFFFFFFF, 0, 0)
OP10_HDR_FMT = "<QIIIIIIII"
OP10_HDR_BYTES = struct.calcsize(OP10_HDR_FMT)  # 40
OP10_DELTA_DTYPE = np.dtype(
    [
        ("cell_id", "<u4"),
        ("a", "<f4"),
        ("b", "<f4"),
        ("visits", "<f4"),
        ("frames", "<u4"),
        ("lane_hash", "<u4"),
        ("flags", "<u4"),
        ("prog", "<f4"),
    ]
)
OP10_DELTA_BYTES = OP10_DELTA_DTYPE.itemsize  # 32


def _recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise EOFError("client disconnected")
        buf.extend(chunk)
    return bytes(buf)


def _group_winners(scores, groups, counts, draws):
    """Honor sampled stage quotas, redistributing overflow to the best remaining lanes."""
    import torch

    quotas = torch.zeros_like(counts).scatter_add_(0, draws, torch.ones_like(draws))
    order = torch.argsort(scores, descending=True)
    by_group = torch.argsort(groups.index_select(0, order).int(), stable=True)
    starts = counts.cumsum(0) - counts
    ranked = order.index_select(0, by_group)
    groups = groups.index_select(0, ranked)
    rank = torch.arange(order.numel(), device=order.device) - starts.index_select(0, groups)
    # Fixed shape, even if a small stage draws more slots than it has lanes.
    priority = scores.index_select(0, ranked) + 2.0 * (rank < quotas.index_select(0, groups))
    return ranked.index_select(0, priority.topk(min(draws.numel(), order.numel())).indices)


if HAS_GPU:
    import triton
    import triton.language as tl

    @triton.jit
    def _visit_blocks(score, mean, visits, active, arms, sums, n, BLOCK: tl.constexpr):
        # One pass over the cell vectors for both masked scores and all five
        # quota statistics. Only block totals need another reduction.
        block = tl.program_id(0)
        i = block * BLOCK + tl.arange(0, BLOCK)
        valid = i < n
        live = tl.load(active + i, valid, other=0).to(tl.int1)
        v = tl.load(visits + i, valid, other=0.)
        m = tl.load(mean + i, valid, other=0.)
        x = tl.load(score + i, valid, other=0.)
        fresh = live & (v == 0.)
        repeat = live & (v != 0.)
        tl.store(arms + i, tl.where(fresh, x, -1.), valid)
        tl.store(arms + n + i, tl.where(repeat, x, -1.), valid)
        tl.store(sums + block * 5, tl.sum(fresh.to(tl.float32), 0))
        tl.store(sums + block * 5 + 1, tl.sum(repeat.to(tl.float32), 0))
        tl.store(sums + block * 5 + 2, tl.sum(tl.where(fresh, m, 0.), 0))
        tl.store(sums + block * 5 + 3, tl.sum(tl.where(repeat, m, 0.), 0))
        tl.store(sums + block * 5 + 4, tl.sum(v, 0))


def _visit_topk(score, mean, visits, k, active=None):
    """Budget discovery and revisits before comparing any extreme draws."""
    import torch

    if active is None:
        active = torch.ones_like(visits, dtype=torch.bool)
    blocks = triton.cdiv(score.numel(), 512)
    sums = score.new_empty((blocks, 5))
    arms = score.new_empty((2, score.numel()))
    _visit_blocks[(blocks,)](score, mean, visits, active, arms, sums, score.numel(), BLOCK=512)
    n, repeats, new_sum, old_sum, total = sums.sum(0).unbind()
    gap = new_sum / n.clamp_min(1) - old_sum / repeats.clamp_min(1)
    cold = 2.0 / (1.0 + total / 256.0)
    share = 0.15 + 0.70 * torch.sigmoid(10.0 * gap + cold)
    # Stochastic rounding also works for a one-pick request.
    quota = (k * share + torch.rand((), device=score.device)).long()
    quota = quota.clamp(min=k - repeats.long(), max=n.long())
    discovery, repeat = arms.topk(k).indices.unbind()
    return torch.where(torch.arange(k, device=score.device) < quota, discovery, repeat.flip(0))


def _sample_cells(buf, k, lane_k):
    """Pure device sampler over a graph pool's static buffers.

    v142: the mode bonus is a device scalar staged with the request, so one
    captured graph serves modes 0/1/2 (v141 captured one graph per mode).
    """
    import torch

    rows = buf["rows_view"]
    values = rows.view(torch.float32)
    active = rows[:, 7] != 0
    a = values[:, 1].clamp_min(1e-3)
    b = values[:, 2].clamp_min(1e-3)
    visits = torch.where(active, values[:, 3], 0.)
    mean = a / (a + b)
    # Spread padding across lanes to avoid atomics serializing on lane zero.
    inv_lane = torch.where(active, rows[:, 5].long(), buf["padding"])
    lane_counts, inv_grp, word = buf["lanes"].long().unbind()
    # v140: Rust snapshots Archive::credit's discounted lane yield into
    # the reserved word (tag + Q14 gain). Legacy progress has no weight.
    recent = torch.where(word >> 16 == 0x5140,
                         ((word & 65535).float() / 16384.).clamp_(.6, 1.4), 1.)
    n_lanes = lane_counts.numel()
    n_groups = buf["group_cap"]

    # v139: bits 2..6 carry effective observations, bits 7..30 the cell
    # mean in simulated frames. Old clients have zero evidence. Pool only
    # active observations, independently of inherited success priors.
    flags = rows[:, 6]
    samples = torch.where(active, (flags >> 2) & 31, 0).float()
    spent = samples * (flags >> 7).float()

    # Pool lane evidence from visited cells only (visits * mean weights
    # posterior means so fresh priors contribute no lane evidence).
    def pool(size, index, *fields):
        data = torch.stack(fields)
        return data.new_zeros((len(fields), size)).scatter_add_(1, index.expand_as(data), data).unbind()

    lane_tot, lane_succ, lane_n, lane_spent = pool(n_lanes, inv_lane, visits, visits * mean, samples, spent)
    lane_fail = (lane_tot - lane_succ).clamp_min_(0.)
    disc = 200. / lane_tot.clamp_min(200.)
    la, lb = 1. + lane_succ * disc, 1. + lane_fail * disc
    # v145: Replace baked-in CPU prior with live lane-calibrated prior.
    # Approximate observed successes by stripping the prior component:
    # obs_succ = visits * mean, obs_fail = visits * (1-mean).
    # Exact for 0-visit cells (obs_succ=0) and asymptotically exact for
    # many-visit cells where the 2-count prior is negligible.
    obs_succ = visits * mean
    obs_fail = visits - obs_succ
    lane_rate = (la / (la + lb)).clamp(0.02, 0.98).index_select(0, inv_lane)
    a_eb = (2.0 * lane_rate + obs_succ).clamp_min_(1e-3)
    b_eb = (2.0 * (1 - lane_rate) + obs_fail).clamp_min_(1e-3)
    mean_eb = a_eb / (a_eb + b_eb)

    typical = (lane_spent.sum() / lane_n.sum().clamp_min(1.)).clamp_min(1.)
    lane_cost = (lane_spent + 4. * typical) / (lane_n + 4.)
    cell_cost = (spent + 3. * lane_cost.index_select(0, inv_lane)) / (samples + 3.)

    # Leave one in eight batches cost-neutral in expectation, even for a
    # single lane. Draw on device so graph replay resamples the decision.
    exploit = torch.rand((), device="cuda") >= .125

    def gain(cost, reward=1.):
        # Cap at 2 so even the off-route bonus fits the signed packed key.
        return torch.where(exploit, ((typical / cost).sqrt() * reward).clamp_(.5, 2.), 1.)

    # Independent draws for both halves. Blend in the posterior mean to
    # retain yield information even when many Beta samples saturate near 1.
    ga = torch._standard_gamma(a_eb.expand(2, -1))
    gb = torch._standard_gamma(b_eb.expand(2, -1))
    scores = 0.65 * ga / (ga + gb + 1e-12) + 0.35 * (a_eb / (a_eb + b_eb))
    # Mode 0 stages 0.0 (exact no-op), modes 1/2 stage 0.15/0.25 as in v141.
    scores += buf["mode_bonus"] * ((flags & 2) != 0)
    scores *= gain(cell_cost, recent.index_select(0, inv_lane))
    score, score2 = scores.unbind()
    k1 = max(1, k // 2)
    k2 = k - k1
    picks = _visit_topk(score, mean_eb, visits, k1, active)
    if lane_k:
        local_ids = torch.arange(rows.size(0), device="cuda")
        packed = ((score2 * 8.e8).long() << 32) | local_ids
        lane_best = torch.full_like(lane_counts, -1)
        lane_best.scatter_reduce_(0, inv_lane, packed.masked_fill(~active, -1), reduce="amax")
        lga = torch._standard_gamma(la)
        lane_ts = lga / (lga + torch._standard_gamma(lb) + 1e-12)
        lane_scores = lane_ts + 0.20 / (1. + torch.log1p(lane_counts.float()))
        # Exponential race samples lanes without replacement, proportional
        # to squared yield. Keep keys bounded for the stage quota priority.
        weight = (lane_scores * gain(lane_cost, recent)).square()
        lane_scores = weight / (weight + torch.empty_like(weight).exponential_())
        live = lane_counts > 0
        lane_scores.masked_fill_(~live, -4.)
        # Keep padding after every live group so ranks use live prefix sums.
        inv_grp.masked_fill_(~live, n_groups - 1)
        grp_lane_counts = torch.zeros(n_groups, dtype=torch.long, device="cuda").scatter_add_(0, inv_grp, live.long())
        succ, fail, group_n, group_spent = pool(n_groups, inv_grp, lane_succ, lane_fail, lane_n, lane_spent)
        disc = 200. / (succ + fail).clamp_min(200.)
        gga = torch._standard_gamma(1. + succ * disc)
        grp_ts = gga / (gga + torch._standard_gamma(1. + fail * disc) + 1e-12)
        group_cost = (group_spent + 4. * typical) / (group_n + 4.)
        cdf = (((grp_ts + 0.05) * gain(group_cost)).square() * (grp_lane_counts > 0)).cumsum(0)
        draws = torch.searchsorted(cdf, (1. - torch.rand(k2, device="cuda")) * cdf[-1])
        winners = _group_winners(lane_scores, inv_grp, grp_lane_counts, draws)[:lane_k]
        local = lane_best.index_select(0, winners) & 0xFFFFFFFF
        picks = torch.cat((picks, local))
        k2 -= winners.numel()
    if k2:
        picks = torch.cat((picks, _visit_topk(score2, mean_eb, visits, k2, active)))
    perm = torch.rand(k, device="cuda").argsort()
    return picks.index_select(0, perm).int()


# v142: dirty rows staged per request inside the fused graph. Larger deltas
# (rare: v141 live mean 1,072, max burst ~1.4k) take one eager scatter first.
OP10_STAGE_ROWS = 4096
OP10_MODE_BONUS = (0.0, 0.15, 0.25)
_NO_ROWS = np.empty((0, 8), dtype="<i4")


def _ts_step(pool, k, lane_k):
    """One fused Op 10 step: staged row scatter -> sampling -> pinned D2H.

    Identical when run eagerly or replayed from a CUDA graph. The caller
    issues the pinned H2D staging copy just before: as a graph memcpy node it
    costs one extra time slice whenever another CUDA context owns the GPU
    (5.1 vs 2.8 ms under a foreign matmul loop, 0.44 vs 0.41 ms idle).
    """
    staged = pool["stage_rows"]
    # Padding rows carry cell_id == cap and land in the trailing scratch row.
    pool["rows"].index_copy_(0, staged[:, 0].long(), staged)
    picks = _sample_cells(pool, k, lane_k)
    pool["out"][:k].copy_(picks, non_blocking=True)
    return picks


class TritonComputeSidecar:
    """Thread-safe RTX 4080 Triton compute engine serving Ops 8, 9 and 10."""

    def __init__(self, warmup: bool = True):
        self.gpu_lock = threading.Lock()
        self.ts_lock = threading.Lock()
        self.pad_pool = None
        self.stats_lock = threading.Lock()
        self.start_time = time.perf_counter()
        self.op_stats: Dict[str, Dict[str, float]] = {
            "op8_rng_screen": {"calls": 0, "total_timelines": 0, "total_frames": 0, "total_gpu_ms": 0.0},
            "op9_mario_scattershot": {"calls": 0, "total_trajectories": 0, "total_frames": 0, "total_gpu_ms": 0.0},
            "op10_thompson_batch": {"calls": 0, "total_cells_scored": 0, "total_picks": 0, "total_gpu_ms": 0.0},
            "op11_qstep_geo_screen": {"calls": 0, "total_candidates": 0, "total_hits": 0, "total_gpu_ms": 0.0},
        }
        self._ts_sessions: Dict[int, Dict[str, Any]] = {}
        # v142: CUDA graphs live in shape-keyed pools shared by every session,
        # so new searches (and new modes) replay instead of re-capturing.
        self._ts_pools: "OrderedDict[Tuple[int, int, int], Dict[str, Any]]" = OrderedDict()
        self.op10_captures = 0
        self._ts_tokens = count(1)
        self.rng_verified, _ = verify_gpu_rng_bit_exact()
        self.device_name = "cpu_numpy_fallback"
        if HAS_GPU:
            import torch
            self.device_name = torch.cuda.get_device_name(0)
            self.ts_stream = torch.cuda.Stream(priority=-1)
        if warmup:
            # Pre-compile common horizons so first live Rust SeedSource call is sub-millisecond!
            gpu_rng_ttc_screen(np.arange(1024, dtype=np.int32), horizon=310)
            gpu_mario_scattershot((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (500.0, 0.0, 500.0), n_trajectories=4096, horizon=64)
            z = np.zeros(1024, dtype=np.float32)
            gpu_qstep_geo_screen(z, z, z, z, z, z, np.zeros(1024, dtype=np.int32))
            if HAS_GPU:
                self._warm_op10()

    def info(self) -> Dict[str, Any]:
        return {
            "service": "venturi_gpu_sidecar_triton",
            "has_gpu": HAS_GPU,
            "op10_discounted_lane_gain": True,
            "op10_graph_pool": True,
            "op10_need_full": True,
            "device": self.device_name,
            "rng_bit_exact_65536": self.rng_verified,
            "ops": [
                OP_INFO,
                OP_STATS,
                OP_SHUTDOWN,
                OP_GPU_RNG_SCREEN,
                OP_GPU_MARIO_SCATTERSHOT,
                OP_GPU_THOMPSON_BATCH,
                OP_GPU_QSTEP_GEO_SCREEN,
            ],
            "wire_spec": {
                "op8_req_hdr": OP8_HDR_FMT,
                "op8_rec_fmt": OP8_REC_FMT,
                "op8_rec_bytes": OP8_REC_BYTES,
                "op9_req_fmt": OP9_REQ_FMT,
                "op9_req_bytes": OP9_REQ_BYTES,
                "op11_req_hdr": OP11_HDR_FMT,
                "op11_req_bytes": OP11_HDR_BYTES,
            },
        }

    def stats(self) -> Dict[str, Any]:
        with self.stats_lock:
            out = {k: dict(v) for k, v in self.op_stats.items()}
        out["uptime_s"] = round(time.perf_counter() - self.start_time, 2)
        return out

    def handle_op8(self, payload: bytes) -> bytes:
        if len(payload) < OP8_HDR_BYTES:
            raise ValueError(f"Op 8 payload too short: {len(payload)} < {OP8_HDR_BYTES}")
        course_id, horizon, top_k, n_seeds = struct.unpack_from(OP8_HDR_FMT, payload, 0)
        horizon = max(1, min(int(horizon), 1024))
        if n_seeds == 0:
            seeds = np.arange(65536, dtype=np.int32)
        else:
            expected = OP8_HDR_BYTES + n_seeds * 4
            if len(payload) < expected:
                raise ValueError(f"Op 8 seeds truncated: {len(payload)} < {expected}")
            seeds = (np.frombuffer(payload, dtype="<u4", count=n_seeds, offset=OP8_HDR_BYTES) & 0xFFFF).astype(np.int32)

        with self.gpu_lock:
            end_rng, obj_sig, scores, perf = gpu_rng_ttc_screen(seeds, horizon=horizon)

        gpu_ms = perf["elapsed_s"] * 1000.0
        gpu_us = int(round(gpu_ms * 1000.0))

        n_eff = len(seeds)
        if 0 < top_k < n_eff:
            s_norm = (scores - scores.mean(axis=0, keepdims=True)) / (scores.std(axis=0, keepdims=True) + 1e-6)
            order = np.argsort(-s_norm.mean(axis=1))[:top_k]
        else:
            order = np.arange(n_eff, dtype=np.int64)

        m_out = int(order.shape[0])
        # Vectorized pack into contiguous structured array (zero Python loop overhead!)
        rec_dt = np.dtype([
            ("start_rng", "<u4"),
            ("end_rng", "<u4"),
            ("obj_sig", "<u4"),
            ("scores", "<f4", (5,)),
        ])
        assert rec_dt.itemsize == OP8_REC_BYTES
        arr = np.empty(m_out, dtype=rec_dt)
        arr["start_rng"] = seeds[order].astype(np.uint32) & 0xFFFF
        arr["end_rng"] = end_rng[order].astype(np.uint32) & 0xFFFF
        arr["obj_sig"] = obj_sig[order].astype(np.uint32)
        arr["scores"] = scores[order].astype(np.float32)

        with self.stats_lock:
            st = self.op_stats["op8_rng_screen"]
            st["calls"] += 1
            st["total_timelines"] += n_eff
            st["total_frames"] += n_eff * horizon
            st["total_gpu_ms"] += gpu_ms

        return struct.pack("<II", gpu_us, m_out) + arr.tobytes()

    def handle_op9(self, payload: bytes) -> bytes:
        if len(payload) < OP9_REQ_BYTES:
            raise ValueError(f"Op 9 payload too short: {len(payload)} < {OP9_REQ_BYTES}")
        vals = struct.unpack_from(OP9_REQ_FMT, payload, 0)
        init_pos = (vals[0], vals[1], vals[2])
        init_vel = (vals[3], vals[4], vals[5])
        goal_pos = (vals[6], vals[7], vals[8])
        floor_y = float(vals[9])
        wall_lim = float(vals[10])
        cam_yaw_rad = float(vals[11])
        goal_radius = float(vals[12])
        n_traj = max(256, min(int(vals[13]), 524288))
        horizon = max(1, min(int(vals[14]), 256))
        top_k = max(1, min(int(vals[15]), 64, n_traj))
        seed = int(vals[16])

        with self.gpu_lock:
            best_d, best_f, prng, perf = gpu_mario_scattershot(
                init_pos=init_pos,
                init_vel=init_vel,
                goal_pos=goal_pos,
                n_trajectories=n_traj,
                horizon=horizon,
                goal_radius=goal_radius,
                floor_y=floor_y,
                wall_lim=wall_lim,
                seed=seed,
            )

        gpu_ms = perf["elapsed_s"] * 1000.0
        gpu_us = int(round(gpu_ms * 1000.0))

        # Rank hits: trajectories reaching within `goal_radius` first (fastest frame), then min distance
        hit = best_d <= goal_radius
        rank_key = np.where(hit, best_f.astype(np.float64), 1e6 + best_d.astype(np.float64))
        top_idx = np.argpartition(rank_key, top_k - 1)[:top_k]
        top_idx = top_idx[np.argsort(rank_key[top_idx])]

        top_seeds = prng[top_idx]
        # The per-frame NumPy loop holds the GIL across many small operations.
        # In TCP service keep it off the interpreter that submits Op 10.
        pad_args = dict(
            init_pos=init_pos,
            init_vel=init_vel,
            goal_pos=goal_pos,
            prng_seeds=top_seeds,
            horizon=horizon,
            cam_yaw_rad=cam_yaw_rad,
            floor_y=floor_y,
            wall_lim=wall_lim,
        )

        if self.pad_pool is None:
            pads = reconstruct_mario_pads(**pad_args)
        else:
            pads = self.pad_pool.submit(reconstruct_mario_pads, **pad_args).result()

        out = bytearray(struct.pack("<III", gpu_us, top_k, horizon))
        for j, idx in enumerate(top_idx):
            out.extend(struct.pack("<fII", float(best_d[idx]), int(best_f[idx]), int(prng[idx])))
            out.extend(np.ascontiguousarray(pads[j], dtype="<u4").tobytes())

        with self.stats_lock:
            st = self.op_stats["op9_mario_scattershot"]
            st["calls"] += 1
            st["total_trajectories"] += n_traj
            st["total_frames"] += n_traj * horizon
            st["total_gpu_ms"] += gpu_ms

        return bytes(out)

    def handle_op11(self, payload: bytes) -> bytes:
        """Op 11: Unrolled 4-quarter-step geometry screen (`qstep_geo_screen`).

        Req: `<2I20f` (`n_candidates, check_mask, pu_ix[2], pu_iz[2], floor_y,
             pocket[4], gap[4], seam[4], cliff[3]`) + SoA `(px, py, pz, vx, vy, vz: f32[N], yaw: i32[N])`.
        Rep: `<III` `(gpu_us, n_out, n_hits)` + `hit_mask: u32[N]` + `hit_q: i32[N]`.
        """
        if len(payload) < OP11_HDR_BYTES:
            raise ValueError(f"Op 11 payload too short: {len(payload)} < {OP11_HDR_BYTES}")
        hdr = struct.unpack_from(OP11_HDR_FMT, payload, 0)
        n_cand = int(hdr[0])
        check_mask = int(hdr[1])
        expect_len = OP11_HDR_BYTES + n_cand * 28
        if len(payload) < expect_len:
            raise ValueError(f"Op 11 body truncated: {len(payload)} < {expect_len}")
        if n_cand == 0:
            return struct.pack("<III", 0, 0, 0)

        off = OP11_HDR_BYTES
        stride = n_cand * 4
        px = np.frombuffer(payload, dtype="<f4", count=n_cand, offset=off)
        py = np.frombuffer(payload, dtype="<f4", count=n_cand, offset=off + stride)
        pz = np.frombuffer(payload, dtype="<f4", count=n_cand, offset=off + 2 * stride)
        vx = np.frombuffer(payload, dtype="<f4", count=n_cand, offset=off + 3 * stride)
        vy = np.frombuffer(payload, dtype="<f4", count=n_cand, offset=off + 4 * stride)
        vz = np.frombuffer(payload, dtype="<f4", count=n_cand, offset=off + 5 * stride)
        yaw = np.frombuffer(payload, dtype="<i4", count=n_cand, offset=off + 6 * stride)

        with self.gpu_lock:
            hit_mask, hit_q, perf = gpu_qstep_geo_screen(
                px, py, pz, vx, vy, vz, yaw,
                check_mask=check_mask,
                pu_ix_bounds=(hdr[2], hdr[3]),
                pu_iz_bounds=(hdr[4], hdr[5]),
                floor_y=hdr[6],
                pocket_bounds=(hdr[7], hdr[8], hdr[9], hdr[10]),
                gap_target=(hdr[11], hdr[12], hdr[13], hdr[14]),
                seam_target=(hdr[15], hdr[16], hdr[17], hdr[18]),
                cliff_plane=(hdr[19], hdr[20], hdr[21]),
            )

        gpu_ms = perf["elapsed_s"] * 1000.0
        gpu_us = int(round(gpu_ms * 1000.0))
        n_hits = int(np.count_nonzero(hit_q >= 0))

        with self.stats_lock:
            st = self.op_stats["op11_qstep_geo_screen"]
            st["calls"] += 1
            st["total_candidates"] += n_cand
            st["total_hits"] += n_hits
            st["total_gpu_ms"] += gpu_ms

        return (
            struct.pack("<III", gpu_us, n_cand, n_hits)
            + np.ascontiguousarray(hit_mask, dtype="<u4").tobytes()
            + np.ascontiguousarray(hit_q, dtype="<i4").tobytes()
        )

    def _ensure_ts_session(self, session_id: int, need_cap: int, reset: bool) -> Dict[str, Any]:
        import torch

        sess = self._ts_sessions.get(session_id)
        if reset or sess is None:
            # Keep at most 4 live sessions (evict oldest if a stale process died).
            if len(self._ts_sessions) >= MAX_SESSIONS and session_id not in self._ts_sessions:
                oldest = min(self._ts_sessions.items(), key=lambda kv: kv[1]["last_t"])[0]
                del self._ts_sessions[oldest]
            sess = {"cap": 0, "lanes": defaultdict(count().__next__), "groups": {}, "group_cap": 64,
                    "lane_data": np.zeros((3, 2048), dtype="<i4"), "captures": 0,
                    # Pools remember their owner by token so retired sessions free pinned rows.
                    "token": next(self._ts_tokens)}
            self._ts_sessions[session_id] = sess
        if need_cap > sess["cap"] or not sess["cap"]:
            # Keep one stable shape through 100k without sampling 31k extra padding rows.
            cap = 102400 if need_cap <= 102400 else 1 << (need_cap - 1).bit_length()
            # v142: the host mirror is the source of truth and lives in pinned
            # memory, so binding a session to a graph pool is one async DMA.
            host = torch.zeros((cap, 8), dtype=torch.int32, pin_memory=True)
            rows = host.numpy()
            if sess["cap"]:
                rows[:sess["cap"]] = sess["rows"]
            rows[sess["cap"]:, 1:3].view("<f4")[:] = 1.0  # neutral Beta(1,1)
            sess.update(cap=cap, rows=rows, host_rows=host)
            sess.pop("window", None)
        sess["last_t"] = time.perf_counter()
        return sess

    @staticmethod
    def _update_ts(sess, deltas, n, lo, hi):
        """Apply deltas to the pinned host mirror. Words 5 and 7 become dense lane and active bit.

        Returns the dirty rows the device copy still needs, or ``None`` when a
        window change or resize rebuilt every row (full upload required).
        """
        rows = sess["rows"]
        lanes, groups = sess["lanes"], sess["groups"]
        counts = sess["lane_data"][0]
        old_n = sess.get("n", 0)
        # A shrink or re-exposure of previously hidden rows changes membership
        # even without deltas. Ordinary growth only exposes empty slots.
        resize = n < old_n or (n > old_n and old_n < sess.get("written", 0))
        rebuild = sess.get("window") != (lo, hi) or resize
        if deltas is not None:
            ids = deltas["cell_id"]
            raw = np.frombuffer(deltas, dtype="<i4").reshape(-1, 8).copy()
            # Stable lane ordinals allow new stages to arrive in any order.
            first_new = len(lanes)
            hashes = deltas["lane_hash"].tolist()
            raw[:, 5] = list(map(lanes.__getitem__, hashes))
            if len(lanes) > counts.size:
                data = np.zeros((3, 1 << (len(lanes) - 1).bit_length()), dtype="<i4")
                data[:, :counts.size] = sess["lane_data"]
                sess["lane_data"] = data
                counts = data[0]
            # Update all siblings, even fresh ones absent from this delta.
            # Equal lane IDs have identical snapshots within a request.
            sess["lane_data"][2, raw[:, 5]] = raw[:, 7]
            if len(lanes) != first_new:
                # dict preserves insertion order. Only newly interned lanes
                # need a group, even on a full archive upload.
                for h in reversed(lanes):
                    lane = lanes[h]
                    if lane < first_new:
                        break
                    sess["lane_data"][1, lane] = groups.setdefault(h >> 16, len(groups))
            if len(groups) > sess["group_cap"]:
                sess["group_cap"] = max(64, 1 << (len(groups) - 1).bit_length())
            if rebuild:
                raw[:, 7] = 0
                rows[ids] = raw
            else:
                # Archive::take_dirty_gpu emits unique IDs, including appends.
                np.add.at(counts, rows[ids, 5], -rows[ids, 7])
            sess["written"] = max(sess.get("written", 0), int(ids.max()) + 1)
        if rebuild:
            counts.fill(0)
            raw = rows[:max(n, old_n)]
            raw[n:, 7] = 0
            dirty = raw[:n]
        elif deltas is not None:
            dirty = raw
        else:
            sess["n"] = n
            return _NO_ROWS
        frames = dirty[:, 4].view("<u4")
        active = (dirty[:, 6] & 1) != 0
        if lo:
            active &= frames >= lo
        if 0 < hi < 0xFFFFFFFF:
            active &= frames < hi
        if not rebuild and sess["written"] > n:
            active &= ids < n
        dirty[:, 7] = active
        np.add.at(counts, dirty[:, 5], dirty[:, 7])
        if not rebuild:
            rows[ids] = raw
        sess.update(n=n, window=(lo, hi), eligible=int(counts.sum()), live=int(np.count_nonzero(counts)))
        return None if rebuild else raw

    def _ts_pool(self, sess) -> Dict[str, Any]:
        """Static device buffers + CUDA graphs for one (cap, lanes, groups) shape, shared by sessions."""
        import torch

        key = (sess["cap"], sess["lane_data"].shape[1], sess["group_cap"])
        pool = self._ts_pools.get(key)
        if pool is not None:
            self._ts_pools.move_to_end(key)
            return pool
        if len(self._ts_pools) >= 4:
            self._ts_pools.popitem(last=False)
            import gc
            gc.collect()
            torch.cuda.empty_cache()
        cap, n_lanes, n_groups = key
        s = OP10_STAGE_ROWS
        size = s * 8 + 3 * n_lanes + 1
        host = torch.zeros(size, dtype=torch.int32, pin_memory=True)
        stage = torch.zeros(size, dtype=torch.int32, device="cuda")
        # One trailing scratch row absorbs the padding of the staged scatter.
        rows = torch.zeros((cap + 1, 8), dtype=torch.int32, device="cuda")
        out = torch.zeros(512, dtype=torch.int32, pin_memory=True)
        pool = {
            "key": key, "cap": cap, "group_cap": n_groups, "rows": rows, "rows_view": rows[:cap],
            "padding": torch.arange(cap, device="cuda") % n_lanes,
            "host": host, "host_np": host.numpy(), "stage": stage,
            "stage_rows": stage[:s * 8].view(s, 8),
            "lanes": stage[s * 8:s * 8 + 3 * n_lanes].view(3, n_lanes),
            "mode_bonus": stage[-1:].view(torch.float32)[0],
            "out": out, "out_np": out.numpy(), "owner": None, "graphs": OrderedDict(),
        }
        pool["host_np"][:s * 8].reshape(s, 8)[:, 0] = cap
        self._ts_pools[key] = pool
        return pool

    def _ts_run(self, pool, sess, signature):
        """Eager on first sight of a signature, capture on its second, replay afterwards."""
        import torch

        graphs = pool["graphs"]
        if signature not in graphs:
            # Transient signatures (ramping lane count) stay eager-only.
            evicted = False
            while len(graphs) >= 4:
                graphs.popitem(last=False)
                evicted = True
            if evicted:
                import gc
                gc.collect()
                torch.cuda.empty_cache()
            graphs[signature] = None
            _ts_step(pool, *signature)
            return
        graphs.move_to_end(signature)
        graph = graphs[signature]
        if graph is None:
            graph = torch.cuda.CUDAGraph()
            # Capture on a private stream without a device-wide barrier.
            stream = torch.cuda.Stream()
            stream.wait_stream(torch.cuda.current_stream())
            with torch.cuda.stream(stream):
                graph.capture_begin(capture_error_mode="thread_local")
                try:
                    _ts_step(pool, *signature)
                finally:
                    graph.capture_end()
            torch.cuda.current_stream().wait_stream(stream)
            sess["captures"] += 1
            self.op10_captures += 1
            graphs[signature] = graph
        graph.replay()

    def _warm_op10(self) -> None:
        """Compile Triton/cuRAND paths and capture the standard live graph before any client."""
        rows = np.zeros(4096, dtype=OP10_DELTA_DTYPE)
        ids = np.arange(rows.size)
        rows["cell_id"] = rows["frames"] = ids
        rows["a"] = rows["b"] = 1
        rows["flags"] = 1
        rows["lane_hash"] = ids % 64
        sid = (1 << 64) - 1
        for i in range(3):
            body = rows.tobytes() if not i else b""
            hdr = struct.pack(OP10_HDR_FMT, sid, not i, rows.size, len(body) // OP10_DELTA_BYTES, 0, 0, 64, i % 3, 0)
            self.handle_op10(hdr + body)
        del self._ts_sessions[sid]
        with self.stats_lock:
            self.op_stats["op10_thompson_batch"] = {"calls": 0, "total_cells_scored": 0, "total_picks": 0, "total_gpu_ms": 0.0}

    def handle_op10(self, payload: bytes) -> bytes:
        """Op 10: Adaptive GPU Thompson sampling over eligible archive cells."""
        import torch

        if len(payload) < OP10_HDR_BYTES:
            raise ValueError(f"Op 10 payload too short: {len(payload)} < {OP10_HDR_BYTES}")
        (
            session_id,
            reset,
            n_total,
            n_deltas,
            from_frame,
            to_frame,
            batch_k,
            mode,
            _seed,
        ) = struct.unpack_from(OP10_HDR_FMT, payload, 0)
        expect_len = OP10_HDR_BYTES + n_deltas * OP10_DELTA_BYTES
        if len(payload) < expect_len:
            raise ValueError(f"Op 10 truncated: {len(payload)} < {expect_len}")

        batch_k = max(1, min(int(batch_k), 512))
        deltas = None
        max_cid = n_total
        if n_deltas > 0:
            deltas = np.frombuffer(payload, dtype=OP10_DELTA_DTYPE, count=n_deltas, offset=OP10_HDR_BYTES)
            if deltas.size > 0:
                max_cid = max(max_cid, int(deltas["cell_id"].max()) + 1)

        # Serialize session mutation and graph replay independently of Ops 8/9.
        queued = time.perf_counter()
        with self.ts_lock, torch.cuda.stream(self.ts_stream):
            t0 = time.perf_counter()
            # Check under the mutation lock. A miss must neither score a
            # partial mirror nor evict another session before the reset.
            if not reset and session_id not in self._ts_sessions:
                return OP10_NEED_FULL
            sess = self._ensure_ts_session(session_id, max_cid, bool(reset))
            staged = self._update_ts(sess, deltas, n_total, from_frame, to_frame)
            pool = self._ts_pool(sess)
            if staged is None or pool["owner"] != sess["token"]:
                # New owner, rebuild or resize: one async DMA of the pinned mirror.
                pool["rows_view"].copy_(sess["host_rows"], non_blocking=True)
                pool["owner"] = sess["token"]
                staged = _NO_ROWS
            elif len(staged) > OP10_STAGE_ROWS:
                update = torch.from_numpy(staged).to("cuda", non_blocking=True)
                pool["rows"].index_copy_(0, update[:, 0].long(), update)
                staged = _NO_ROWS
            updated = time.perf_counter()
            n_elig = sess["eligible"]
            if not n_elig:
                if len(staged):
                    pool["owner"] = None  # device copy is behind; re-bind next call
                # Never let the next request rewrite pinned rows under a live DMA.
                self.ts_stream.synchronize()
                return struct.pack("<III", 0, 0, 0)
            k = min(batch_k, n_elig)
            lane_k = min(k - max(1, k // 2), sess["live"]) if sess["live"] > 1 else 0
            # Stage dirty rows, lane snapshot and mode bonus into one pinned buffer.
            host = pool["host_np"]
            m, s = len(staged), OP10_STAGE_ROWS
            stage_rows = host[:s * 8].reshape(s, 8)
            stage_rows[:m] = staged
            stage_rows[m:pool.get("staged_m", s), 0] = pool["cap"]
            pool["staged_m"] = m
            host[s * 8:-1] = sess["lane_data"].ravel()
            host[-1:].view("<f4")[0] = OP10_MODE_BONUS[mode] if mode < 3 else 0.0
            pool["stage"].copy_(pool["host"], non_blocking=True)
            self._ts_run(pool, sess, (k, lane_k))
            self.ts_stream.synchronize()
            picks_np = pool["out_np"][:k].astype("<u4")
            gpu_ms = (time.perf_counter() - t0) * 1000.0
            gpu_us = int(round(gpu_ms * 1000.0))

        with self.stats_lock:
            st = self.op_stats["op10_thompson_batch"]
            st["calls"] += 1
            st["total_queue_ms"] = st.get("total_queue_ms", 0.) + (t0 - queued) * 1000.
            st["total_update_ms"] = st.get("total_update_ms", 0.) + (updated - t0) * 1000.
            st["total_cells_scored"] += n_elig
            st["total_picks"] += int(picks_np.size)
            st["total_gpu_ms"] += gpu_ms
            st["captures"] = self.op10_captures

        return struct.pack("<III", gpu_us, int(picks_np.size), n_elig) + picks_np.tobytes()


def serve(host: str = "127.0.0.1", port: int = 18099, no_warmup: bool = False) -> None:
    eng = TritonComputeSidecar(warmup=not no_warmup)
    stop_flag = threading.Event()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    # Never fork a live CUDA context. Bound CPU parallelism across clients.
    eng.pad_pool = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
    if not no_warmup:
        eng.pad_pool.submit(os.getpid).result()
    srv.listen(64)
    srv.settimeout(0.5)
    print(f"[venturi_gpu_sidecar] Listening on {host}:{port} (device={eng.device_name}, ops=[1,6,7,8,9,10,11])", flush=True)

    def handle_conn(conn: socket.socket) -> None:
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            while not stop_flag.is_set():
                hdr = _recv_exact(conn, 8)
                op, plen = struct.unpack("<II", hdr)
                payload = _recv_exact(conn, plen) if plen > 0 else b""
                if op == OP_INFO:
                    rep = json.dumps(eng.info()).encode()
                elif op == OP_STATS:
                    rep = json.dumps(eng.stats()).encode()
                elif op == OP_SHUTDOWN:
                    rep = b"OK"
                    conn.sendall(struct.pack("<I", len(rep)) + rep)
                    stop_flag.set()
                    break
                elif op == OP_GPU_RNG_SCREEN:
                    rep = eng.handle_op8(payload)
                elif op == OP_GPU_MARIO_SCATTERSHOT:
                    rep = eng.handle_op9(payload)
                elif op == OP_GPU_THOMPSON_BATCH:
                    rep = eng.handle_op10(payload)
                elif op == OP_GPU_QSTEP_GEO_SCREEN:
                    rep = eng.handle_op11(payload)
                else:
                    raise ValueError(f"unsupported op {op}")
                conn.sendall(struct.pack("<I", len(rep)) + rep)
        except EOFError:
            pass
        except Exception as ex:
            print(f"[venturi_gpu_sidecar] client error: {ex}", flush=True)
        finally:
            conn.close()

    try:
        while not stop_flag.is_set():
            try:
                conn, _ = srv.accept()
            except socket.timeout:
                continue
            threading.Thread(target=handle_conn, args=(conn,), daemon=True).start()
    except KeyboardInterrupt:
        pass
    finally:
        srv.close()
        eng.pad_pool.shutdown()
        print("[venturi_gpu_sidecar] Shut down cleanly.", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Batched Triton GPU Compute Sidecar for venturi (Ops 8 & 9)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=18099)
    ap.add_argument("--no-warmup", action="store_true")
    args = ap.parse_args()
    serve(args.host, args.port, args.no_warmup)
