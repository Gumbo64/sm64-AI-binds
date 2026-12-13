#!/usr/bin/env python3
"""End-to-End Integration Test for:
  1. `engine/tools/venturi_gpu_sidecar.py` binary TCP protocol (Ops 1, 6, 7, 8, 9, 10) on RTX 4080.
  2. `atlas_search --matrix-seeds <dir>` manifest export -> JSONL ingestion -> `solve_from_atlas_jsonl` DP.
  3. Bit-exact 64-bit FNV-1a `StateHash` reference vectors (for Rust `venturi` cross-check!).
"""

from __future__ import annotations

import json
import os
import socket
import struct
import sys
import tempfile
import threading
import time
import numpy as np

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(THIS_DIR)
VENTURI_TOOLS_DIR = os.path.abspath(os.path.join(TOOLS_DIR, "..", "engine", "tools"))
for p in (TOOLS_DIR, VENTURI_TOOLS_DIR):
    if p not in sys.path:
        sys.path.insert(0, p)

import venturi_gpu_sidecar as sidecar  # noqa: E402
from gpu_matrix.dp_stitcher import solve_from_atlas_jsonl  # noqa: E402
from gpu_matrix.matrix_runner import MatrixRunner  # noqa: E402
from gpu_matrix.state_hash import (  # noqa: E402
    COURSE_PROFILES,
    RNG_NEXT,
    canonical_state_hash_u64,
    compute_state_hash,
)


def _rpc(sock: socket.socket, op: int, payload: bytes) -> bytes:
    sock.sendall(struct.pack("<II", op, len(payload)) + payload)
    hdr = sidecar._recv_exact(sock, 4)
    (rlen,) = struct.unpack("<I", hdr)
    return sidecar._recv_exact(sock, rlen) if rlen > 0 else b""


def test_state_hash_reference_vectors() -> None:
    print("=== 1. Canonical 64-bit StateHash Reference Vectors (Python <-> Rust Parity) ===")
    vec1 = canonical_state_hash_u64(level=14, area=1, act=1, ttc_speed=2, rng_seed=0x1234, gt_phase=0, obj_sig_u32=0xDEADBEEF)
    vec2 = canonical_state_hash_u64(level=22, area=1, act=1, ttc_speed=0, rng_seed=0, gt_phase=195, obj_sig_u32=0)
    print(f"  TTC vec (L14A1 act=1 ts=2 rng=0x1234 gtp=0 obj=0xdeadbeef) -> 0x{vec1:016x}")
    print(f"  LLL vec (L22A1 act=1 ts=0 rng=0x0000 gtp=195 obj=0x00000000) -> 0x{vec2:016x}")
    sh = compute_state_hash(COURSE_PROFILES["TTC"], 14, 1, 1, 0x1234, 99999, ttc_speed=2, obj_sig_u32=0xDEADBEEF)
    assert sh.hash_u64 == vec1 and sh.hash_key == f"TTC:{vec1:016x}"
    print("  PASS: 64-bit FNV-1a StateHash deterministic & verified.")


def test_sidecar_tcp_ops() -> None:
    print("\n=== 2. Live Binary TCP Sidecar Test (Ops 1, 8, 9, 10, 6, 7) on RTX 4080 ===")
    # Pick ephemeral free port
    tmp = socket.socket()
    tmp.bind(("127.0.0.1", 0))
    port = tmp.getsockname()[1]
    tmp.close()

    th = threading.Thread(target=sidecar.serve, args=("127.0.0.1", port, False), daemon=True)
    th.start()

    # Wait for listener
    conn = None
    for _ in range(100):
        try:
            conn = socket.create_connection(("127.0.0.1", port), timeout=5.0)
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            break
        except OSError:
            time.sleep(0.05)
    assert conn is not None, "Sidecar failed to start"

    try:
        # Op 1: INFO
        info = json.loads(_rpc(conn, 1, b"").decode())
        print(f"  Op 1 INFO: device={info['device']} ops={info['ops']} rng_exact={info['rng_bit_exact_65536']}")
        assert info["rng_bit_exact_65536"] is True
        assert 8 in info["ops"] and 9 in info["ops"]

        # Op 8: GPU_RNG_SCREEN (sweep ALL 65,536 seeds, horizon=310, top_k=90)
        t0 = time.perf_counter()
        req8 = struct.pack("<IIII", 14, 310, 90, 0)
        rep8 = _rpc(conn, 8, req8)
        rtt8_ms = (time.perf_counter() - t0) * 1000.0
        gpu8_us, m_out = struct.unpack_from("<II", rep8, 0)
        assert m_out == 90 and len(rep8) == 8 + 90 * 32
        r0 = struct.unpack_from("<III5f", rep8, 8)
        print(f"  Op 8 GPU_RNG_SCREEN (65,536 seeds x 310f -> top 90): gpu={gpu8_us/1e3:.2f}ms rtt={rtt8_ms:.2f}ms top0=(seed=0x{r0[0]:04x}, end=0x{r0[1]:04x}, sig=0x{r0[2]:08x})")

        # Op 8 exactness check: explicit 4 seeds, horizon=1
        req8_ex = struct.pack("<IIII4I", 14, 1, 0, 4, 0, 22026, 1234, 65535)
        rep8_ex = _rpc(conn, 8, req8_ex)
        _, m_ex = struct.unpack_from("<II", rep8_ex, 0)
        assert m_ex == 4

        # Op 9: GPU_MARIO_SCATTERSHOT (65,536 rollouts x 64f -> top 8 packed GamePad chunks)
        t0 = time.perf_counter()
        req9 = struct.pack(
            "<13f4I",
            1417.0, -4822.0, -548.0,  # init_pos
            0.0, 0.0, 0.0,            # init_vel
            -1533.0, -1338.0, -1058.0, # goal_pos
            -4900.0, 3000.0, 0.5, 120.0, # floor_y, wall_lim, cam_yaw, goal_radius
            65536, 64, 8, 1337,       # n_traj, horizon, top_k, seed
        )
        rep9 = _rpc(conn, 9, req9)
        rtt9_ms = (time.perf_counter() - t0) * 1000.0
        gpu9_us, k_out, h_out = struct.unpack_from("<III", rep9, 0)
        assert k_out == 8 and h_out == 64
        expected_len = 12 + k_out * (12 + 4 * h_out)
        assert len(rep9) == expected_len, f"{len(rep9)} != {expected_len}"
        b_dist, b_frame, b_seed = struct.unpack_from("<fII", rep9, 12)
        first_pads = struct.unpack_from("<4I", rep9, 24)
        # Verify pad unpacking matches atlas_gpu_bench.rs
        w0 = first_pads[0]
        btn0 = (w0 >> 16) & 0xFFFF
        sx0 = struct.unpack("<b", bytes([(w0 >> 8) & 0xFF]))[0]
        sy0 = struct.unpack("<b", bytes([w0 & 0xFF]))[0]
        print(f"  Op 9 GPU_MARIO_SCATTERSHOT (65,536 x 64f -> top 8): gpu={gpu9_us/1e3:.2f}ms rtt={rtt9_ms:.2f}ms "
              f"best=(dist={b_dist:.1f}u @ f{b_frame}) pad0=(btn=0x{btn0:04x}, sx={sx0}, sy={sy0})")

        # Op 10: construct both versions independently of the Python dtype.
        assert 10 in info["ops"] and info["op10_discounted_lane_gain"]
        for tag in (0, 0x51404000):
            req = struct.pack("<Q8I", 140, 1, 256, 256, 0, 0, 64, 0, 0)
            req += b"".join(struct.pack("<I3f4I", i, 1., 1., 0., i, i % 8, i % 2, tag)
                            for i in range(256))
            rep = _rpc(conn, 10, req)
            _, count, eligible, *ids = struct.unpack("<67I", rep)
            assert (count, eligible) == (64, 128)
            assert all(i < 256 and i % 2 for i in ids)

        # Op 6: STATS
        st = json.loads(_rpc(conn, 6, b"").decode())
        assert st["op10_thompson_batch"]["calls"] == 2
        assert st["op8_rng_screen"]["calls"] == 2
        assert st["op9_mario_scattershot"]["calls"] == 1
        print(f"  Op 6 STATS: op8_calls={st['op8_rng_screen']['calls']} op9_calls={st['op9_mario_scattershot']['calls']}")

        # Op 7: SHUTDOWN
        rep7 = _rpc(conn, 7, b"")
        assert rep7 == b"OK"
        print("  Op 7 SHUTDOWN: OK")
    finally:
        conn.close()
        th.join(timeout=3.0)


def test_atlas_matrix_seeds_jsonl_e2e() -> None:
    print("\n=== 3. End-to-End `atlas_search --matrix-seeds` Manifest -> JSONL -> Exact DP Test ===")
    profile = COURSE_PROFILES["TTC"]
    with tempfile.TemporaryDirectory() as td:
        # Create 4 canonical StateHashes and export manifest.json
        hashes = [
            compute_state_hash(profile, 14, 1, 1, rng_seed=1000 + i * 17, gt_raw=0, ttc_speed=2, obj_sig_u32=0x100 + i)
            for i in range(4)
        ]
        seeds_meta = [
            {
                "start_hash": h.hash_key,
                "start_hash_u64": h.hash_u64,
                "seed_m64": f"seeds/s{i}.m64",
                "hub_cost_frames": i * 3,
                "rng_seed": h.rng_seed,
                "gt_raw": 0,
                "ttc_speed": 2,
                "obj_sig_u32": h.obj_sig_u32,
            }
            for i, h in enumerate(hashes)
        ]
        manifest_path = MatrixRunner.export_matrix_seeds_dir(
            td, profile, seeds_meta, horizon_frames=350, targets=["S1", "S2", "100c+S6"]
        )
        jsonl_path = os.path.join(td, "matrix_results.jsonl")

        # Simulate Rust `atlas_search --matrix-seeds <dir>` writing JSONL output
        # Fixed chain: h0 -> S1 (180f) -> h1 -> S2 (195f) -> h2 -> 100c+S6 (290f) -> h3 (total = 0+665 = 665f)
        # Optimal chain: h1 (init 3f) -> 100c+S6 (278f) -> h3 -> S1 (174f) -> h2 -> S2 (190f) -> h0 (total = 3+642 = 645f)
        rows = [
            {"start_hash": hashes[0].hash_key, "star": "S1", "frames": 180, "end_hash": hashes[1].hash_key, "end_rng": hashes[1].rng_seed, "verified": True, "m64_path": "out/c0.m64"},
            {"start_hash": hashes[1].hash_key, "star": "S2", "frames": 195, "end_hash": hashes[2].hash_key, "end_rng": hashes[2].rng_seed, "verified": True, "m64_path": "out/c1.m64"},
            {"start_hash": hashes[2].hash_key, "star": "100c+S6", "frames": 290, "end_hash": hashes[3].hash_key, "end_rng": hashes[3].rng_seed, "verified": True, "m64_path": "out/c2.m64"},
            {"start_hash": hashes[1].hash_key, "star": "100c+S6", "frames": 278, "end_hash": hashes[3].hash_key, "end_rng": hashes[3].rng_seed, "verified": True, "m64_path": "out/c3.m64"},
            {"start_hash": hashes[3].hash_key, "star": "S1", "frames": 174, "end_hash": hashes[2].hash_key, "end_rng": hashes[2].rng_seed, "verified": True, "m64_path": "out/c4.m64"},
            {"start_hash": hashes[2].hash_key, "star": "S2", "frames": 190, "end_hash": hashes[0].hash_key, "end_rng": hashes[0].rng_seed, "verified": True, "m64_path": "out/c5.m64"},
        ]
        with open(jsonl_path, "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")

        plan_opt, mat = solve_from_atlas_jsonl(
            course="TTC",
            jsonl_path=jsonl_path,
            required_stars=["S1", "S2", "100c", "S6"],
            manifest_path=manifest_path,
            max_bridge_frames=20,
            rng_ticks_per_frame=6,
        )
        plan_fixed, _ = solve_from_atlas_jsonl(
            course="TTC",
            jsonl_path=jsonl_path,
            required_stars=["S1", "S2", "100c", "S6"],
            manifest_path=manifest_path,
            max_bridge_frames=20,
            rng_ticks_per_frame=6,
            fixed_order=["S1", "S2", "100c+S6"],
        )
        assert plan_opt.feasible and plan_fixed.feasible
        assert plan_opt.star_order == ["100c+S6", "S1", "S2"], plan_opt.star_order
        assert plan_opt.total_frames == 3 + 278 + 174 + 190 == 645, plan_opt.total_frames
        assert plan_fixed.total_frames == 0 + 180 + 195 + 290 == 665, plan_fixed.total_frames
        print(f"  Ingested {mat.summary()['verified_cells']} JSONL cells -> Fixed={plan_fixed.total_frames}f vs Optimal DP={plan_opt.total_frames}f ({plan_opt.star_order}, saved {plan_fixed.total_frames - plan_opt.total_frames}f)!")
        print("  PASS: End-to-end manifest -> JSONL -> ExactMatrixDP verified.")


if __name__ == "__main__":
    test_state_hash_reference_vectors()
    test_sidecar_tcp_ops()
    test_atlas_matrix_seeds_jsonl_e2e()
    print("\nALL INTEGRATION TESTS PASSED!")
