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

OP8_HDR_FMT = "<IIII"
OP8_HDR_BYTES = struct.calcsize(OP8_HDR_FMT)  # 16
OP8_REC_FMT = "<III5f"
OP8_REC_BYTES = struct.calcsize(OP8_REC_FMT)  # 32

OP9_REQ_FMT = "<13f4I"
OP9_REQ_BYTES = struct.calcsize(OP9_REQ_FMT)  # 68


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
        }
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
            "ops": [OP_INFO, OP_STATS, OP_SHUTDOWN, OP_GPU_RNG_SCREEN, OP_GPU_MARIO_SCATTERSHOT],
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


def serve(host: str = "127.0.0.1", port: int = 18099, no_warmup: bool = False) -> None:
    eng = TritonComputeSidecar(warmup=not no_warmup)
    stop_flag = threading.Event()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(64)
    srv.settimeout(0.5)
    print(f"[venturi_gpu_sidecar] Listening on {host}:{port} (device={eng.device_name}, ops=[1,6,7,8,9])", flush=True)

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
