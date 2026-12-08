#!/usr/bin/env python3
"""Batched GPU sidecar for venturi neural extensions prototype (port 18099).

Strictly standalone & opt-in:
- TRUE dynamic micro-batching across concurrent worker connections (coalescing
  requests arriving within `batch_wait_ms` up to `max_batch` into ONE GPU pass,
  PLUS multi-sample `K` batching within each request — NO batch=1 serialization!).
- Serves 3 checkpoints on CUDA (RTX 4080):
  1. `ExploreGoalCVAE` (`explore_goal_cvae.pt`): 16-frame action-chunk CVAE
     conditioned on Mario state + 16-ray obstacle radar + single distant 3D goal.
  2. `WRChunkCVAEv2` (`wr_chunk_cvae_v2.pt`): 16-frame autoregressive causal-GRU
     action-chunk CVAE conditioned on 4 local trajectory waypoints (+4,+10,+18,+32f).
  3. `TiedWorldCRL` (`world_crl_v5_true_qmet.pt`): Exact tied-encoder IQE
     quasimetric `d*(s, g)` in real frames with cached zone geometry tokens.

Binary framing over TCP (`127.0.0.1:18099`), little-endian `<II` header `(op, len)`:
  Op 1 INFO            () -> JSON bytes
  Op 2 EXPLORE_CVAE    (N:u32, K:u32, z_scale:f32, temp:f32, N * 192B state+goal)
                       -> (gpu_us:u32, batch_n:u32, N*K*16 u32 packed pads)
  Op 3 WR_CVAE         (N:u32, K:u32, z_scale:f32, temp:f32, N * 228B state+4wps)
                       -> (gpu_us:u32, batch_n:u32, N*K*16 u32 packed pads)
  Op 4 QMET_SET_GOALS  (M:u32, mask_bits:u8, pad[3], M * FULL_STATE_BYTES)
                       -> (M:u32, gpu_us:u32)
  Op 5 QMET_SCORE      (N:u32, goal_idx:i32, N * FULL_STATE_BYTES)
                       -> (gpu_us:u32, batch_n:u32, N f32 distances in frames)
  Op 6 STATS           () -> JSON bytes
  Op 7 SHUTDOWN        () -> b"OK"
"""

import argparse
import json
import math
import os
import queue
import socket
import struct
import sys
import threading
import time
import numpy as np
import torch

BACKBONE_DIR = os.path.dirname(os.path.abspath(__file__))
TASWM_DIR = os.path.join(BACKBONE_DIR, "taswm")
for p in (BACKBONE_DIR, TASWM_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

from sm64bb.schema import Schema
import env as E
import geo_phys as GP
import hyper_wm as HWM
import wr_chunk_cvae_v2 as WRC2
import explore_goal_cvae as EGC
from world_crl_v5_true_qmet import TiedWorldCRL

# Compact state record layouts:
# Explore record (192 bytes):
#   s[36] f32 (144B) + act:u32, pact:u32, ast:i32, lv:i32, ar:i32 (20B)
#   + pbtn[3] f32 (12B) + goal_xyz[3] f32 (12B) + cam_yaw_rad:f32 (4B) = 192B
EXPLORE_REC_FMT = "<36f2I3i3f3ff"
EXPLORE_REC_BYTES = struct.calcsize(EXPLORE_REC_FMT)
assert EXPLORE_REC_BYTES == 192, EXPLORE_REC_BYTES

# WR record (228 bytes):
#   s[36] f32 (144B) + act:u32, pact:u32, ast:i32, lv:i32, ar:i32 (20B)
#   + pbtn[3] f32 (12B) + wps[12] f32 (48B) + cam_yaw_rad:f32 (4B) = 228B
WR_REC_FMT = "<36f2I3i3f12ff"
WR_REC_BYTES = struct.calcsize(WR_REC_FMT)
assert WR_REC_BYTES == 228, WR_REC_BYTES

# Full WorldCRL state bytes (exact match to sm64bb.schema.Schema):
# gi: 89*4=356, gf: 46*4=184, oi: 64*23*4=5888, of: 64*14*4=3584, om: 64*1=64 -> 10076 bytes
N_GI, N_GF, MAX_OBJ, N_OI, N_OF = 89, 46, 64, 23, 14
FULL_STATE_BYTES = N_GI * 4 + N_GF * 4 + MAX_OBJ * N_OI * 4 + MAX_OBJ * N_OF * 4 + MAX_OBJ


def _recv_exact(conn: socket.socket, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = conn.recv(n - len(buf))
        if not chunk:
            raise EOFError("client disconnected")
        buf.extend(chunk)
    return bytes(buf)


def _unpack_full_states(buf: bytes, n: int):
    """Zero-copy numpy views of N packed full states."""
    rec = np.dtype([
        ("gi", "<i4", (N_GI,)),
        ("gf", "<f4", (N_GF,)),
        ("oi", "<i4", (MAX_OBJ, N_OI)),
        ("of", "<f4", (MAX_OBJ, N_OF)),
        ("om", "u1", (MAX_OBJ,)),
    ])
    assert rec.itemsize == FULL_STATE_BYTES
    arr = np.frombuffer(buf, dtype=rec, count=n)
    return (
        np.ascontiguousarray(arr["gi"]),
        np.ascontiguousarray(arr["gf"]),
        np.ascontiguousarray(arr["oi"]),
        np.ascontiguousarray(arr["of"]),
        np.ascontiguousarray(arr["om"].astype(bool)),
    )


def _world_to_pad_torch(th: torch.Tensor, mag: torch.Tensor, btn: torch.Tensor, cam_yaw_rad: torch.Tensor) -> np.ndarray:
    """Vectorized GPU/CPU conversion from world-frame (th, mag, btn[A,B,Z]) -> N64 packed uint32 pads."""
    rel = th - cam_yaw_rad[:, None]
    r = 64.0 * torch.sqrt(mag.clamp(0.0, 1.0))
    xp = r * torch.sin(rel)
    yp = -r * torch.cos(rel)
    sx = torch.where(xp > 0.5, xp + 6.0, torch.where(xp < -0.5, xp - 6.0, torch.zeros_like(xp)))
    sy = torch.where(yp > 0.5, yp + 6.0, torch.where(yp < -0.5, yp - 6.0, torch.zeros_like(yp)))
    zero_m = mag < 0.02
    sx = torch.where(zero_m, torch.zeros_like(sx), sx).round().clamp(-128.0, 127.0).to(torch.int32) & 0xFF
    sy = torch.where(zero_m, torch.zeros_like(sy), sy).round().clamp(-128.0, 127.0).to(torch.int32) & 0xFF
    b_u = (
        ((btn[..., 0] > 0.5).to(torch.int32) * E.A_BTN)
        | ((btn[..., 1] > 0.5).to(torch.int32) * E.B_BTN)
        | ((btn[..., 2] > 0.5).to(torch.int32) * E.Z_BTN)
    )
    packed = (b_u << 16) | (sx << 8) | sy
    return packed.to(torch.int64).cpu().numpy().astype(np.uint32)


class DynamicBatcher:
    """Coalesces concurrent worker requests of the same op into ONE batched GPU call."""

    def __init__(self, fn, max_wait_ms: float = 0.8, max_batch: int = 128):
        self.fn = fn
        self.max_wait_s = max_wait_ms / 1000.0
        self.max_batch = max_batch
        self.q: queue.Queue = queue.Queue()
        self.stop_ev = threading.Event()
        self.stats_lock = threading.Lock()
        self.total_reqs = 0
        self.total_batches = 0
        self.total_items = 0
        self.total_gpu_ms = 0.0
        self.total_wait_ms = 0.0
        self.th = threading.Thread(target=self._loop, daemon=True)
        self.th.start()

    def submit(self, item, n_items: int):
        ev = threading.Event()
        box = [None, None]
        self.q.put((time.perf_counter(), item, n_items, ev, box))
        ev.wait()
        if box[1] is not None:
            raise box[1]
        return box[0]

    def _loop(self):
        while not self.stop_ev.is_set():
            try:
                first = self.q.get(timeout=0.05)
            except queue.Empty:
                continue
            batch = [first]
            total_n = first[2]
            deadline = time.perf_counter() + self.max_wait_s
            while total_n < self.max_batch:
                rem = deadline - time.perf_counter()
                if rem <= 0:
                    break
                try:
                    nxt = self.q.get(timeout=rem)
                    batch.append(nxt)
                    total_n += nxt[2]
                except queue.Empty:
                    break
            t_start = time.perf_counter()
            waits = [(t_start - b[0]) * 1000.0 for b in batch]
            try:
                results, gpu_ms = self.fn([b[1] for b in batch])
                for b, r in zip(batch, results):
                    b[4][0] = r
                    b[3].set()
                with self.stats_lock:
                    self.total_reqs += len(batch)
                    self.total_batches += 1
                    self.total_items += total_n
                    self.total_gpu_ms += gpu_ms
                    self.total_wait_ms += sum(waits)
            except Exception as ex:
                for b in batch:
                    b[4][1] = ex
                    b[3].set()

    def stats(self):
        with self.stats_lock:
            nb = max(1, self.total_batches)
            nr = max(1, self.total_reqs)
            return {
                "reqs": self.total_reqs,
                "batches": self.total_batches,
                "items": self.total_items,
                "avg_reqs_per_batch": round(self.total_reqs / nb, 2),
                "avg_items_per_batch": round(self.total_items / nb, 2),
                "avg_gpu_ms_per_batch": round(self.total_gpu_ms / nb, 3),
                "avg_wait_ms_per_req": round(self.total_wait_ms / nr, 3),
                "total_gpu_ms": round(self.total_gpu_ms, 1),
            }

    def stop(self):
        self.stop_ev.set()


class GPUEngine:
    def __init__(self, load_qmet: bool = True, batch_wait_ms: float = 0.8):
        self.dev = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        torch.backends.cuda.matmul.allow_tf32 = True
        torch.backends.cudnn.allow_tf32 = True
        t0 = time.perf_counter()

        # 1. FastGeo static triangles on GPU
        zt = E.zone_tris()
        self.geo = GP.FastGeo(zt, self.dev, zones=set(zt))

        # 2. HyperMarioWM (only vocab + stateless encode_state / geo_feats helpers)
        wm_path = os.path.join(E.CKPT_DIR, "hyper_wm_m.pt")
        wm_ck = torch.load(wm_path, map_location="cpu", weights_only=False)
        self.vocab = wm_ck["vocab"]
        self.vocab_lut = {int(a): i for i, a in enumerate(self.vocab)}
        self.wm = HWM.HyperMarioWM(len(self.vocab), d=wm_ck["cfg"]["d"], layers=wm_ck["cfg"]["layers"]).to(self.dev)
        self.wm.eval()

        # 3. ExploreGoalCVAE (~5M)
        eg_path = os.path.join(E.CKPT_DIR, "explore_goal_cvae.pt")
        eg_ck = torch.load(eg_path, map_location=self.dev, weights_only=False)
        ecfg = eg_ck["cfg"]
        self.explore_cvae = EGC.ExploreGoalCVAE(
            ecfg["n_actions"], d=ecfg["d"], layers=ecfg["layers"], H=ecfg["H"], z_dim=ecfg["z_dim"]
        ).to(self.dev)
        self.explore_cvae.load_state_dict(eg_ck["model"])
        self.explore_cvae.eval()

        # 4. WRChunkCVAEv2 (~5.2M, causal GRU)
        wr_path = os.path.join(E.CKPT_DIR, "wr_chunk_cvae_v2.pt")
        self.wr_cvae, _ = WRC2.load_chunk_cvae_v2(wr_path, self.dev)

        # 5. TiedWorldCRL (world_crl_v5_true_qmet.pt)
        self.qmet = None
        self.qmet_goals = None
        self.qmet_lock = threading.Lock()
        if load_qmet:
            qm_path = os.path.join(E.CKPT_DIR, "world_crl_v5_true_qmet.pt")
            qm_ck = torch.load(qm_path, map_location="cpu", weights_only=False)
            qcfg = qm_ck["cfg"]
            sch = Schema()
            self.qmet = TiedWorldCRL(
                sch,
                d=qcfg["d"],
                n_layers=qcfg["n_layers"],
                n_heads=qcfg["n_heads"],
                n_geo_tok=qcfg["n_geo_tok"],
                n_obj_tok=qcfg["n_obj_tok"],
                iqe_k=qcfg["iqe_k"],
                iqe_l=qcfg["iqe_l"],
            ).to(self.dev)
            self.qmet.load_state_dict(qm_ck["model"])
            self.qmet.eval()

        # Warm up CUDA kernels
        self._warmup()
        self.load_s = time.perf_counter() - t0
        self.vram_mb = torch.cuda.memory_allocated(self.dev) / (1024 * 1024) if self.dev.type == "cuda" else 0.0

        # GPU stream/execution lock (ensures clean coalesced GPU passes across the 3 batchers)
        self.gpu_lock = threading.Lock()
        self.b_explore = DynamicBatcher(self._run_explore_batch, max_wait_ms=batch_wait_ms, max_batch=256)
        self.b_wr = DynamicBatcher(self._run_wr_batch, max_wait_ms=batch_wait_ms, max_batch=256)
        self.b_qmet = DynamicBatcher(self._run_qmet_batch, max_wait_ms=batch_wait_ms, max_batch=128)
        print(
            f"[venturi_gpu_sidecar] Ready on {self.dev} in {self.load_s:.2f}s | VRAM={self.vram_mb:.1f} MB | "
            f"ExploreGoalCVAE + WRChunkCVAEv2 + TiedWorldCRL(qmet={'ON' if self.qmet else 'OFF'})",
            flush=True,
        )

    @torch.no_grad()
    def _warmup(self):
        B = 16
        s = torch.zeros((B, HWM.S_DIM), device=self.dev)
        s[:, 12] = 1.0
        act = torch.zeros((B,), dtype=torch.long, device=self.dev)
        zone = torch.full((B,), 16 * 16 + 1, dtype=torch.long, device=self.dev)
        pbtn = torch.zeros((B, 3), device=self.dev)
        goal = torch.zeros((B, 3), device=self.dev)
        wps = torch.zeros((B, 4, 3), device=self.dev)
        self.explore_cvae.sample_chunks(self.wm, self.geo, s, act, act, act, zone, goal, pbtn)
        self.wr_cvae.sample_chunks(self.wm, self.geo, s, act, act, act, zone, wps, pbtn)
        if self.qmet is not None:
            gi = torch.zeros((4, N_GI), dtype=torch.int32, device=self.dev)
            gf = torch.zeros((4, N_GF), dtype=torch.float32, device=self.dev)
            oi = torch.zeros((4, MAX_OBJ, N_OI), dtype=torch.int32, device=self.dev)
            of = torch.zeros((4, MAX_OBJ, N_OF), dtype=torch.float32, device=self.dev)
            om = torch.zeros((4, MAX_OBJ), dtype=torch.bool, device=self.dev)
            with torch.autocast("cuda", torch.bfloat16, enabled=self.dev.type == "cuda"):
                self.qmet.encode_state(gi, gf, oi, of, om, use_geo_cache=True)
        if self.dev.type == "cuda":
            torch.cuda.synchronize()

    def _map_act(self, arr_u32):
        lut = self.vocab_lut
        return [lut.get(int(a), 0) for a in arr_u32]

    @torch.no_grad()
    def _run_explore_batch(self, items):
        # Each item: (N, K, z_scale, temp, s_np, act_np, pact_np, ast_np, zone_np, pbtn_np, goal_np, cam_np)
        # Expand each request's N states by K samples and stack ALL concurrent requests into ONE GPU batch!
        s_l, act_l, pact_l, ast_l, zone_l, pbtn_l, goal_l, cam_l = [], [], [], [], [], [], [], []
        counts = []
        z_scales, temps = [], []
        for (N, K, zs, tp, s_np, act_np, pact_np, ast_np, zone_np, pbtn_np, goal_np, cam_np) in items:
            s_l.append(np.repeat(s_np, K, axis=0))
            act_l.append(np.repeat(act_np, K, axis=0))
            pact_l.append(np.repeat(pact_np, K, axis=0))
            ast_l.append(np.repeat(ast_np, K, axis=0))
            zone_l.append(np.repeat(zone_np, K, axis=0))
            pbtn_l.append(np.repeat(pbtn_np, K, axis=0))
            goal_l.append(np.repeat(goal_np, K, axis=0))
            cam_l.append(np.repeat(cam_np, K, axis=0))
            counts.append(N * K)
            z_scales.append(zs)
            temps.append(tp)

        B = sum(counts)
        zs = float(np.mean(z_scales))
        tp = float(np.mean(temps))

        with self.gpu_lock:
            if self.dev.type == "cuda":
                torch.cuda.synchronize()
            t0 = time.perf_counter()
            s_t = torch.from_numpy(np.concatenate(s_l, 0)).to(self.dev, non_blocking=True)
            act_t = torch.from_numpy(np.concatenate(act_l, 0)).to(self.dev, non_blocking=True)
            pact_t = torch.from_numpy(np.concatenate(pact_l, 0)).to(self.dev, non_blocking=True)
            ast_t = torch.from_numpy(np.concatenate(ast_l, 0)).to(self.dev, non_blocking=True)
            zone_t = torch.from_numpy(np.concatenate(zone_l, 0)).to(self.dev, non_blocking=True)
            pbtn_t = torch.from_numpy(np.concatenate(pbtn_l, 0)).to(self.dev, non_blocking=True)
            goal_t = torch.from_numpy(np.concatenate(goal_l, 0)).to(self.dev, non_blocking=True)
            cam_t = torch.from_numpy(np.concatenate(cam_l, 0)).to(self.dev, non_blocking=True)

            # FastGeo & radar in float32, MLP/conv in bfloat16/tf32
            th, mg, btn = self.explore_cvae.sample_chunks(
                self.wm, self.geo, s_t, act_t, pact_t, ast_t, zone_t, goal_t, pbtn_t,
                z_scale=zs, temp_btn=tp, temp_dir=tp, n_mean_first=1,
            )
            pads_all = _world_to_pad_torch(th, mg, btn, cam_t)  # [B, 16] uint32
            if self.dev.type == "cuda":
                torch.cuda.synchronize()
            gpu_ms = (time.perf_counter() - t0) * 1000.0

        gpu_us = int(round(gpu_ms * 1000.0))
        out = []
        off = 0
        for c in counts:
            chunk = pads_all[off : off + c]
            off += c
            out.append(struct.pack("<II", gpu_us, B) + chunk.tobytes())
        return out, gpu_ms

    @torch.no_grad()
    def _run_wr_batch(self, items):
        s_l, act_l, pact_l, ast_l, zone_l, pbtn_l, wps_l, cam_l = [], [], [], [], [], [], [], []
        counts = []
        z_scales, temps = [], []
        for (N, K, zs, tp, s_np, act_np, pact_np, ast_np, zone_np, pbtn_np, wps_np, cam_np) in items:
            s_l.append(np.repeat(s_np, K, axis=0))
            act_l.append(np.repeat(act_np, K, axis=0))
            pact_l.append(np.repeat(pact_np, K, axis=0))
            ast_l.append(np.repeat(ast_np, K, axis=0))
            zone_l.append(np.repeat(zone_np, K, axis=0))
            pbtn_l.append(np.repeat(pbtn_np, K, axis=0))
            wps_l.append(np.repeat(wps_np, K, axis=0))
            cam_l.append(np.repeat(cam_np, K, axis=0))
            counts.append(N * K)
            z_scales.append(zs)
            temps.append(tp)

        B = sum(counts)
        zs = float(np.mean(z_scales))
        tp = float(np.mean(temps))

        with self.gpu_lock:
            if self.dev.type == "cuda":
                torch.cuda.synchronize()
            t0 = time.perf_counter()
            s_t = torch.from_numpy(np.concatenate(s_l, 0)).to(self.dev, non_blocking=True)
            act_t = torch.from_numpy(np.concatenate(act_l, 0)).to(self.dev, non_blocking=True)
            pact_t = torch.from_numpy(np.concatenate(pact_l, 0)).to(self.dev, non_blocking=True)
            ast_t = torch.from_numpy(np.concatenate(ast_l, 0)).to(self.dev, non_blocking=True)
            zone_t = torch.from_numpy(np.concatenate(zone_l, 0)).to(self.dev, non_blocking=True)
            pbtn_t = torch.from_numpy(np.concatenate(pbtn_l, 0)).to(self.dev, non_blocking=True)
            wps_t = torch.from_numpy(np.concatenate(wps_l, 0)).to(self.dev, non_blocking=True)
            cam_t = torch.from_numpy(np.concatenate(cam_l, 0)).to(self.dev, non_blocking=True)

            th, mg, btn = self.wr_cvae.sample_chunks(
                self.wm, self.geo, s_t, act_t, pact_t, ast_t, zone_t, wps_t, pbtn_t,
                z_scale=zs, temp_btn=tp, temp_dir=tp, n_mean_first=1,
            )
            pads_all = _world_to_pad_torch(th, mg, btn, cam_t)  # [B, 16] uint32
            if self.dev.type == "cuda":
                torch.cuda.synchronize()
            gpu_ms = (time.perf_counter() - t0) * 1000.0

        gpu_us = int(round(gpu_ms * 1000.0))
        out = []
        off = 0
        for c in counts:
            chunk = pads_all[off : off + c]
            off += c
            out.append(struct.pack("<II", gpu_us, B) + chunk.tobytes())
        return out, gpu_ms

    @torch.no_grad()
    def set_qmet_goals(self, gi, gf, oi, of, om, mask_bits: int):
        assert self.qmet is not None, "qmet not loaded"
        M = gi.shape[0]
        m_pos = torch.full((M,), bool(mask_bits & 1), dtype=torch.bool, device=self.dev)
        m_kin = torch.full((M,), bool(mask_bits & 2), dtype=torch.bool, device=self.dev)
        m_flag = torch.full((M,), bool(mask_bits & 4), dtype=torch.bool, device=self.dev)
        m_geo = torch.full((M,), bool(mask_bits & 8), dtype=torch.bool, device=self.dev)
        m_obj = torch.full((M,), bool(mask_bits & 16), dtype=torch.bool, device=self.dev)
        with self.gpu_lock:
            if self.dev.type == "cuda":
                torch.cuda.synchronize()
            t0 = time.perf_counter()
            gi_t = torch.from_numpy(gi).to(self.dev)
            gf_t = torch.from_numpy(gf).to(self.dev)
            oi_t = torch.from_numpy(oi).to(self.dev)
            of_t = torch.from_numpy(of).to(self.dev)
            om_t = torch.from_numpy(om).to(self.dev)
            with torch.autocast("cuda", torch.bfloat16, enabled=self.dev.type == "cuda"):
                psi = self.qmet.encode_goal(
                    gi_t, gf_t, oi_t, of_t, om_t, m_pos, m_kin, m_flag, m_geo, m_obj, use_geo_cache=True
                ).float()
            if self.dev.type == "cuda":
                torch.cuda.synchronize()
            gpu_ms = (time.perf_counter() - t0) * 1000.0
            with self.qmet_lock:
                self.qmet_goals = psi
        return M, int(round(gpu_ms * 1000.0))

    @torch.no_grad()
    def _run_qmet_batch(self, items):
        assert self.qmet is not None, "qmet not loaded"
        gi_l, gf_l, oi_l, of_l, om_l, counts, gidxs = [], [], [], [], [], [], []
        for (N, goal_idx, gi, gf, oi, of, om) in items:
            gi_l.append(gi); gf_l.append(gf); oi_l.append(oi); of_l.append(of); om_l.append(om)
            counts.append(N); gidxs.append(goal_idx)
        B = sum(counts)
        with self.qmet_lock:
            psi = self.qmet_goals
        if psi is None:
            return [struct.pack("<II", 0, B) + np.zeros(c, np.float32).tobytes() for c in counts], 0.0

        with self.gpu_lock:
            if self.dev.type == "cuda":
                torch.cuda.synchronize()
            t0 = time.perf_counter()
            gi_t = torch.from_numpy(np.concatenate(gi_l, 0)).to(self.dev, non_blocking=True)
            gf_t = torch.from_numpy(np.concatenate(gf_l, 0)).to(self.dev, non_blocking=True)
            oi_t = torch.from_numpy(np.concatenate(oi_l, 0)).to(self.dev, non_blocking=True)
            of_t = torch.from_numpy(np.concatenate(of_l, 0)).to(self.dev, non_blocking=True)
            om_t = torch.from_numpy(np.concatenate(om_l, 0)).to(self.dev, non_blocking=True)
            with torch.autocast("cuda", torch.bfloat16, enabled=self.dev.type == "cuda"):
                phi = self.qmet.encode_state(gi_t, gf_t, oi_t, of_t, om_t, use_geo_cache=True).float()
                # [B, M] pairwise IQE quasimetric distance in real frames!
                d_mat = self.qmet.iqe_distance(phi[:, None, :, :], psi[None, :, :, :])
            d_np = d_mat.cpu().numpy().astype(np.float32)  # [B, M]
            if self.dev.type == "cuda":
                torch.cuda.synchronize()
            gpu_ms = (time.perf_counter() - t0) * 1000.0

        gpu_us = int(round(gpu_ms * 1000.0))
        out = []
        off = 0
        M = d_np.shape[1]
        for c, gidx in zip(counts, gidxs):
            sub = d_np[off : off + c]
            off += c
            if 0 <= gidx < M:
                vals = np.ascontiguousarray(sub[:, gidx])
            else:
                vals = np.ascontiguousarray(sub.min(axis=1))
            out.append(struct.pack("<II", gpu_us, B) + vals.tobytes())
        return out, gpu_ms

    def parse_explore_req(self, buf: bytes):
        N, K, zs, tp = struct.unpack_from("<IIff", buf, 0)
        off = 16
        s = np.empty((N, 36), np.float32)
        act = np.empty((N,), np.int64)
        pact = np.empty((N,), np.int64)
        ast = np.empty((N,), np.int64)
        zone = np.empty((N,), np.int64)
        pbtn = np.empty((N, 3), np.float32)
        goal = np.empty((N, 3), np.float32)
        cam = np.empty((N,), np.float32)
        lut = self.vocab_lut
        for i in range(N):
            rec = struct.unpack_from(EXPLORE_REC_FMT, buf, off)
            off += EXPLORE_REC_BYTES
            s[i] = rec[0:36]
            act[i] = lut.get(int(rec[36]), 0)
            pact[i] = lut.get(int(rec[37]), 0)
            ast[i] = max(0, min(HWM.N_AST - 1, int(rec[38])))
            zone[i] = max(0, min(1023, int(rec[39]) * 16 + int(rec[40])))
            pbtn[i] = rec[41:44]
            goal[i] = rec[44:47]
            cam[i] = rec[47]
        return (N, K, zs, tp, s, act, pact, ast, zone, pbtn, goal, cam)

    def parse_wr_req(self, buf: bytes):
        N, K, zs, tp = struct.unpack_from("<IIff", buf, 0)
        off = 16
        s = np.empty((N, 36), np.float32)
        act = np.empty((N,), np.int64)
        pact = np.empty((N,), np.int64)
        ast = np.empty((N,), np.int64)
        zone = np.empty((N,), np.int64)
        pbtn = np.empty((N, 3), np.float32)
        wps = np.empty((N, 4, 3), np.float32)
        cam = np.empty((N,), np.float32)
        lut = self.vocab_lut
        for i in range(N):
            rec = struct.unpack_from(WR_REC_FMT, buf, off)
            off += WR_REC_BYTES
            s[i] = rec[0:36]
            act[i] = lut.get(int(rec[36]), 0)
            pact[i] = lut.get(int(rec[37]), 0)
            ast[i] = max(0, min(HWM.N_AST - 1, int(rec[38])))
            zone[i] = max(0, min(1023, int(rec[39]) * 16 + int(rec[40])))
            pbtn[i] = rec[41:44]
            wps[i] = np.array(rec[44:56], np.float32).reshape(4, 3)
            cam[i] = rec[56]
        return (N, K, zs, tp, s, act, pact, ast, zone, pbtn, wps, cam)

    def info(self):
        return {
            "device": str(self.dev),
            "vram_mb": round(self.vram_mb, 1),
            "load_s": round(self.load_s, 2),
            "models": ["ExploreGoalCVAE", "WRChunkCVAEv2"] + (["TiedWorldCRL_v5"] if self.qmet else []),
            "qmet_goals": 0 if self.qmet_goals is None else int(self.qmet_goals.shape[0]),
        }

    def stats(self):
        return {
            "explore_cvae": self.b_explore.stats(),
            "wr_cvae": self.b_wr.stats(),
            "qmet": self.b_qmet.stats(),
        }

    def stop(self):
        self.b_explore.stop()
        self.b_wr.stop()
        self.b_qmet.stop()


def serve(host: str, port: int, batch_wait_ms: float, no_qmet: bool):
    eng = GPUEngine(load_qmet=not no_qmet, batch_wait_ms=batch_wait_ms)
    stop_flag = threading.Event()

    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(64)
    srv.settimeout(0.5)
    print(f"[venturi_gpu_sidecar] Listening on {host}:{port} (batch_wait={batch_wait_ms}ms)", flush=True)

    def handle_conn(conn: socket.socket):
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        try:
            while not stop_flag.is_set():
                hdr = _recv_exact(conn, 8)
                op, plen = struct.unpack("<II", hdr)
                payload = _recv_exact(conn, plen) if plen > 0 else b""
                if op == 1:
                    rep = json.dumps(eng.info()).encode()
                elif op == 2:
                    item = eng.parse_explore_req(payload)
                    rep = eng.b_explore.submit(item, item[0] * item[1])
                elif op == 3:
                    item = eng.parse_wr_req(payload)
                    rep = eng.b_wr.submit(item, item[0] * item[1])
                elif op == 4:
                    M, mask_bits = struct.unpack_from("<IB", payload, 0)
                    gi, gf, oi, of, om = _unpack_full_states(payload[8:], M)
                    m_set, gpu_us = eng.set_qmet_goals(gi, gf, oi, of, om, mask_bits)
                    rep = struct.pack("<II", m_set, gpu_us)
                elif op == 5:
                    N, goal_idx = struct.unpack_from("<Ii", payload, 0)
                    gi, gf, oi, of, om = _unpack_full_states(payload[8:], N)
                    rep = eng.b_qmet.submit((N, goal_idx, gi, gf, oi, of, om), N)
                elif op == 6:
                    rep = json.dumps(eng.stats()).encode()
                elif op == 7:
                    rep = b"OK"
                    conn.sendall(struct.pack("<I", len(rep)) + rep)
                    stop_flag.set()
                    break
                else:
                    raise ValueError(f"unknown op {op}")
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
        eng.stop()
        print("[venturi_gpu_sidecar] Shut down cleanly.", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=18099)
    ap.add_argument("--batch-wait-ms", type=float, default=0.8)
    ap.add_argument("--no-qmet", action="store_true")
    args = ap.parse_args()
    serve(args.host, args.port, args.batch_wait_ms, args.no_qmet)
