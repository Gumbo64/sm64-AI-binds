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
import os
import socket
import struct
import sys
import threading
import time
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
    gpu_mario_scattershot,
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

OP8_HDR_FMT = "<IIII"
OP8_HDR_BYTES = struct.calcsize(OP8_HDR_FMT)  # 16
OP8_REC_FMT = "<III5f"
OP8_REC_BYTES = struct.calcsize(OP8_REC_FMT)  # 32

OP9_REQ_FMT = "<13f4I"
OP9_REQ_BYTES = struct.calcsize(OP9_REQ_FMT)  # 68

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


class TritonComputeSidecar:
    """Thread-safe RTX 4080 Triton compute engine serving Ops 8 & 9."""

    def __init__(self, warmup: bool = True):
        self.gpu_lock = threading.Lock()
        self.stats_lock = threading.Lock()
        self.start_time = time.perf_counter()
        self.op_stats: Dict[str, Dict[str, float]] = {
            "op8_rng_screen": {"calls": 0, "total_timelines": 0, "total_frames": 0, "total_gpu_ms": 0.0},
            "op9_mario_scattershot": {"calls": 0, "total_trajectories": 0, "total_frames": 0, "total_gpu_ms": 0.0},
            "op10_thompson_batch": {"calls": 0, "total_cells_scored": 0, "total_picks": 0, "total_gpu_ms": 0.0},
        }
        self._ts_sessions: Dict[int, Dict[str, Any]] = {}
        self.rng_verified, _ = verify_gpu_rng_bit_exact()
        self.device_name = "cpu_numpy_fallback"
        if HAS_GPU:
            import torch
            self.device_name = torch.cuda.get_device_name(0)
        if warmup:
            # Pre-compile common horizons so first live Rust SeedSource call is sub-millisecond!
            gpu_rng_ttc_screen(np.arange(1024, dtype=np.int32), horizon=310)
            gpu_mario_scattershot((0.0, 0.0, 0.0), (0.0, 0.0, 0.0), (500.0, 0.0, 500.0), n_trajectories=4096, horizon=64)

    def info(self) -> Dict[str, Any]:
        return {
            "service": "venturi_gpu_sidecar_triton",
            "has_gpu": HAS_GPU,
            "device": self.device_name,
            "rng_bit_exact_65536": self.rng_verified,
            "ops": [OP_INFO, OP_STATS, OP_SHUTDOWN, OP_GPU_RNG_SCREEN, OP_GPU_MARIO_SCATTERSHOT, OP_GPU_THOMPSON_BATCH],
            "wire_spec": {
                "op8_req_hdr": OP8_HDR_FMT,
                "op8_rec_fmt": OP8_REC_FMT,
                "op8_rec_bytes": OP8_REC_BYTES,
                "op9_req_fmt": OP9_REQ_FMT,
                "op9_req_bytes": OP9_REQ_BYTES,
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
        pads = reconstruct_mario_pads(
            init_pos=init_pos,
            init_vel=init_vel,
            goal_pos=goal_pos,
            prng_seeds=top_seeds,
            horizon=horizon,
            cam_yaw_rad=cam_yaw_rad,
            floor_y=floor_y,
            wall_lim=wall_lim,
        )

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

    def _ensure_ts_session(self, session_id: int, need_cap: int, reset: bool) -> Dict[str, Any]:
        import torch

        sess = self._ts_sessions.get(session_id)
        if reset or sess is None:
            # Keep at most 4 live sessions in VRAM (evict oldest if a stale process died).
            if len(self._ts_sessions) >= 4 and session_id not in self._ts_sessions:
                oldest = min(self._ts_sessions.items(), key=lambda kv: kv[1]["last_t"])[0]
                del self._ts_sessions[oldest]
            cap = max(65536, 1 << (max(1, need_cap) - 1).bit_length())
            dev = "cuda"
            sess = {
                "cap": cap,
                "a": torch.ones(cap, dtype=torch.float32, device=dev),
                "b": torch.ones(cap, dtype=torch.float32, device=dev),
                "visits": torch.zeros(cap, dtype=torch.float32, device=dev),
                "frames": torch.zeros(cap, dtype=torch.int64, device=dev),
                "lane": torch.zeros(cap, dtype=torch.int64, device=dev),
                "flags": torch.zeros(cap, dtype=torch.int32, device=dev),
                "prog": torch.zeros(cap, dtype=torch.float32, device=dev),
                "last_t": time.perf_counter(),
            }
            self._ts_sessions[session_id] = sess
            return sess

        if need_cap > sess["cap"]:
            new_cap = max(sess["cap"] * 2, 1 << (need_cap - 1).bit_length())
            old_cap = sess["cap"]
            dev = "cuda"
            for key, fill, dt in (
                ("a", 1.0, torch.float32),
                ("b", 1.0, torch.float32),
                ("visits", 0.0, torch.float32),
                ("frames", 0, torch.int64),
                ("lane", 0, torch.int64),
                ("flags", 0, torch.int32),
                ("prog", 0.0, torch.float32),
            ):
                t = torch.full((new_cap,), fill, dtype=dt, device=dev)
                t[:old_cap].copy_(sess[key])
                sess[key] = t
            sess["cap"] = new_cap
        sess["last_t"] = time.perf_counter()
        return sess

    def handle_op10(self, payload: bytes) -> bytes:
        """Op 10: Full-Archive Exact GPU Thompson Sampling (Global Top-K + Lens-Stratified)."""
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

        with self.gpu_lock:
            t0 = time.perf_counter()
            sess = self._ensure_ts_session(session_id, max_cid, bool(reset))
            if deltas is not None and deltas.size > 0:
                idx = torch.from_numpy(deltas["cell_id"].astype(np.int64, copy=False)).to("cuda", non_blocking=True)
                sess["a"].index_copy_(0, idx, torch.from_numpy(deltas["a"].copy()).to("cuda", non_blocking=True).clamp_(min=1e-3))
                sess["b"].index_copy_(0, idx, torch.from_numpy(deltas["b"].copy()).to("cuda", non_blocking=True).clamp_(min=1e-3))
                sess["visits"].index_copy_(0, idx, torch.from_numpy(deltas["visits"].copy()).to("cuda", non_blocking=True))
                sess["frames"].index_copy_(0, idx, torch.from_numpy(deltas["frames"].astype(np.int64, copy=False)).to("cuda", non_blocking=True))
                sess["lane"].index_copy_(0, idx, torch.from_numpy(deltas["lane_hash"].astype(np.int64, copy=False)).to("cuda", non_blocking=True))
                sess["flags"].index_copy_(0, idx, torch.from_numpy(deltas["flags"].astype(np.int32, copy=False)).to("cuda", non_blocking=True))
                sess["prog"].index_copy_(0, idx, torch.from_numpy(deltas["prog"].copy()).to("cuda", non_blocking=True).clamp_(0.0, 1.0))

            n = min(int(n_total), sess["cap"])
            if n <= 0:
                return struct.pack("<III", 0, 0, 0)

            flags_v = sess["flags"][:n]
            frames_v = sess["frames"][:n]
            mask = (flags_v & 1) != 0
            if from_frame > 0:
                mask = mask & (frames_v >= from_frame)
            if to_frame > 0 and to_frame < 0xFFFFFFFF:
                mask = mask & (frames_v < to_frame)

            elig_idx = torch.nonzero(mask, as_tuple=False).squeeze(1)
            n_elig = int(elig_idx.numel())
            if n_elig == 0:
                return struct.pack("<III", 0, 0, 0)

            a_e = sess["a"].index_select(0, elig_idx)
            b_e = sess["b"].index_select(0, elig_idx)
            v_e = sess["visits"].index_select(0, elig_idx)
            f_e = flags_v.index_select(0, elig_idx)
            l_e = sess["lane"].index_select(0, elig_idx)
            p_e = sess["prog"].index_select(0, elig_idx)

            # v132: Lens-Respecting Empirical Bayes + 2-Level Hierarchical GPU Lens Thompson!
            # Compute each Lens lane's discounted empirical posterior (la, lb) ONCE on GPU,
            # then shrink each cell's prior toward its OWN Lens lane's empirical yield
            # (zero spatial/holonomic assumptions; brand-new lanes with lane_tot=0 keep Beta(1,1)).
            _, inv_lane, lane_counts = torch.unique(l_e, return_inverse=True, return_counts=True)
            n_lanes = int(lane_counts.numel())
            lane_succ = torch.zeros(n_lanes, dtype=torch.float32, device="cuda")
            lane_fail = torch.zeros(n_lanes, dtype=torch.float32, device="cuda")
            lane_succ.scatter_add_(0, inv_lane, (a_e - 1.0).clamp(min=0.0))
            lane_fail.scatter_add_(0, inv_lane, (b_e - 1.0).clamp(min=0.0))
            lane_tot = lane_succ + lane_fail
            disc = 200.0 / lane_tot.clamp(min=200.0)
            la = (1.0 + lane_succ * disc).clamp(min=1e-3)
            lb = (1.0 + lane_fail * disc).clamp(min=1e-3)

            # Empirical Bayes shrinkage prior (w up to 2.0 pseudo-counts from same Lens lane)
            p_lane = la / (la + lb)
            w_lane = 2.0 * (lane_tot / (lane_tot + 8.0))
            p_cell_lane = p_lane.index_select(0, inv_lane)
            w_cell_lane = w_lane.index_select(0, inv_lane)
            a_eb = (a_e + w_cell_lane * p_cell_lane).clamp(min=1e-3)
            b_eb = (b_e + w_cell_lane * (1.0 - p_cell_lane)).clamp(min=1e-3)

            # Exact CUDA Beta sampling across 100% of eligible cells simultaneously!
            ga = torch._standard_gamma(a_eb)
            gb = torch._standard_gamma(b_eb)
            score = ga / (ga + gb + 1e-12)
            off_route = ((f_e & 2) != 0).to(torch.float32)
            if mode == 1:  # explore
                score = score + (0.25 / (1.0 + v_e)) + 0.15 * off_route + 0.08 * p_e
            elif mode == 2:  # escape
                score = score + (0.20 / (1.0 + v_e)) + 0.25 * off_route
            else:  # main thorough mode: unvisited nudge + frontier/guide progress prior
                score = score + (0.12 / (1.0 + v_e)) + 0.18 * p_e

            k_out = min(batch_k, n_elig)
            k1 = max(1, k_out // 2)
            k2 = k_out - k1

            # Half 1: Exact global top-k1 across 100% of eligible cells (zero needle-blindness!).
            _, top_local = torch.topk(score, k1, largest=True, sorted=False)
            picks_global = elig_idx.index_select(0, top_local)

            # Half 2: TRUE 2-Level Hierarchical GPU Lens Thompson Sampling!
            # Level 1: ONE Beta(la, lb) draw per Lens lane (ZERO extreme-value max_N bias).
            # Level 2: pick the winning cell inside each selected lane from cell-level EB Beta!
            if k2 > 0:
                ga2 = torch._standard_gamma(a_eb)
                gb2 = torch._standard_gamma(b_eb)
                score2 = ga2 / (ga2 + gb2 + 1e-12)
                if mode == 1:
                    score2 = score2 + (0.25 / (1.0 + v_e)) + 0.15 * off_route + 0.08 * p_e
                elif mode == 2:
                    score2 = score2 + (0.20 / (1.0 + v_e)) + 0.25 * off_route
                else:
                    score2 = score2 + (0.12 / (1.0 + v_e)) + 0.18 * p_e
                if n_lanes > 1:
                    # Level 2 cell-winner per lane: pack (score_q << 24) | local_idx
                    score_q = (score2.clamp(0.0, 2.5) * 8.0e8).to(torch.int64)
                    local_ids = torch.arange(n_elig, device="cuda", dtype=torch.int64)
                    packed = (score_q << 24) | (local_ids & 0xFFFFFF)
                    lane_best = torch.full((n_lanes,), -1, device="cuda", dtype=torch.int64)
                    lane_best.scatter_reduce_(0, inv_lane, packed, reduce="amax", include_self=False)

                    # Level 1 true Lens-level posterior Beta(la, lb)
                    lga = torch._standard_gamma(la)
                    lgb = torch._standard_gamma(lb)
                    lane_ts = lga / (lga + lgb + 1e-12)

                    lane_prog = torch.zeros(n_lanes, dtype=torch.float32, device="cuda")
                    lane_prog.scatter_reduce_(0, inv_lane, p_e, reduce="amax", include_self=False)
                    lane_prog_w = 0.22 if mode == 0 else (0.10 if mode == 1 else 0.0)
                    rarity = 0.20 / (1.0 + torch.log1p(lane_counts.to(torch.float32)))
                    lane_scores = lane_ts + lane_prog_w * lane_prog + rarity

                    # v133 Level 0 (Group / Stage stratification): prevent a 2,800-lane course
                    # (e.g. Course_SL) from starving a 16-lane hub stage (e.g. PreSLPaintingRng,
                    # 180:1 ratio -> only 1.1% Q1 picks in v132 whole-SL!). When n_groups == 1,
                    # this reduces identically to v132 2-level Lane -> Cell Thompson.
                    lane_group_raw = torch.zeros(n_lanes, dtype=torch.int64, device="cuda")
                    lane_group_raw.scatter_(0, inv_lane, l_e >> 16)
                    _, inv_grp, grp_lane_counts = torch.unique(
                        lane_group_raw, return_inverse=True, return_counts=True
                    )
                    n_groups = int(grp_lane_counts.numel())
                    if n_groups > 1:
                        # Group-level discounted Beta posterior from aggregated lane stats
                        grp_succ = torch.zeros(n_groups, dtype=torch.float32, device="cuda")
                        grp_fail = torch.zeros(n_groups, dtype=torch.float32, device="cuda")
                        grp_succ.scatter_add_(0, inv_grp, lane_succ)
                        grp_fail.scatter_add_(0, inv_grp, lane_fail)
                        grp_tot = grp_succ + grp_fail
                        gdisc = 200.0 / grp_tot.clamp(min=200.0)
                        gga = torch._standard_gamma((1.0 + grp_succ * gdisc).clamp(min=1e-3))
                        ggb = torch._standard_gamma((1.0 + grp_fail * gdisc).clamp(min=1e-3))
                        grp_ts = gga / (gga + ggb + 1e-12)
                        # Sample k2 group slots via Gumbel/multinomial proportional to grp_ts^2
                        # (smooth Thompson allocation across ALL active Stages/Groups!), then
                        # take the top lanes inside each Group!
                        grp_w = (grp_ts + 0.05).pow(2)
                        grp_draws = torch.multinomial(grp_w, k2, replacement=True)
                        grp_quota = torch.bincount(grp_draws, minlength=n_groups)
                        grp_quota_cpu = grp_quota.cpu().tolist()
                        # Sort all lanes once by -lane_scores and slice top quota per group
                        order = torch.argsort(lane_scores, descending=True)
                        order_grp = inv_grp.index_select(0, order)
                        win_lane_chunks = [
                            order[order_grp == gi][:q_g]
                            for gi, q_g in enumerate(grp_quota_cpu)
                            if q_g > 0
                        ]
                        if win_lane_chunks:
                            win_lanes = torch.cat(win_lane_chunks, dim=0)
                        else:
                            _, win_lanes = torch.topk(lane_scores, min(k2, n_lanes), largest=True, sorted=False)
                        n_pick_lanes = int(win_lanes.numel())
                    else:
                        n_pick_lanes = min(k2, n_lanes)
                        _, win_lanes = torch.topk(lane_scores, n_pick_lanes, largest=True, sorted=False)
                    win_local = lane_best.index_select(0, win_lanes) & 0xFFFFFF
                    picks_lens = elig_idx.index_select(0, win_local)
                    if n_pick_lanes < k2:
                        _, extra = torch.topk(score2, k2 - n_pick_lanes, largest=True, sorted=False)
                        picks_lens = torch.cat([picks_lens, elig_idx.index_select(0, extra)], dim=0)
                else:
                    _, top_local2 = torch.topk(score2, k2, largest=True, sorted=False)
                    picks_lens = elig_idx.index_select(0, top_local2)
                picks = torch.cat([picks_global, picks_lens], dim=0)
            else:
                picks = picks_global

            # Shuffle combined picks so global + lens-stratified interleave smoothly
            perm = torch.randperm(int(picks.numel()), device="cuda")
            picks_np = picks.index_select(0, perm).to(torch.int32).cpu().numpy().astype("<u4", copy=False)
            torch.cuda.synchronize()
            gpu_ms = (time.perf_counter() - t0) * 1000.0
            gpu_us = int(round(gpu_ms * 1000.0))

        with self.stats_lock:
            st = self.op_stats["op10_thompson_batch"]
            st["calls"] += 1
            st["total_cells_scored"] += n_elig
            st["total_picks"] += int(picks_np.size)
            st["total_gpu_ms"] += gpu_ms

        return struct.pack("<III", gpu_us, int(picks_np.size), n_elig) + picks_np.tobytes()


def serve(host: str = "127.0.0.1", port: int = 18099, no_warmup: bool = False) -> None:
    eng = TritonComputeSidecar(warmup=not no_warmup)
    stop_flag = threading.Event()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(64)
    srv.settimeout(0.5)
    print(f"[venturi_gpu_sidecar] Listening on {host}:{port} (device={eng.device_name}, ops=[1,6,7,8,9,10])", flush=True)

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
        print("[venturi_gpu_sidecar] Shut down cleanly.", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Batched Triton GPU Compute Sidecar for venturi (Ops 8 & 9)")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=18099)
    ap.add_argument("--no-warmup", action="store_true")
    args = ap.parse_args()
    serve(args.host, args.port, args.no_warmup)
