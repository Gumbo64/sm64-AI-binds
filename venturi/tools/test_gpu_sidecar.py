"""In-process Op 10 coverage. No socket, daemon or live session required."""
import struct
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "engine" / "tools"))
import venturi_gpu_sidecar as gpu


@pytest.mark.skipif(not gpu.HAS_GPU, reason="requires CUDA and Triton")
def test_op10_rare_lane_and_graph_reuse():
    engine = gpu.TritonComputeSidecar(warmup=False)
    # 49k plain cells, 21 intermediate signatures and 12 recent arrivals.
    n = 49306
    rows = np.zeros(n, dtype=gpu.OP10_DELTA_DTYPE)
    rows["cell_id"] = np.arange(n)
    rows["flags"] = 1
    rows["frames"] = 209
    rows["lane_hash"][49000:-12] = 1 + np.arange(n - 49012) % 21
    rows["lane_hash"][-12:] = 22
    rows["frames"][-12:] = 800
    rows["a"], rows["b"] = 1, 1
    rows["visits"][:3500] = 25
    rows["a"][:3500], rows["b"][:3500] = 3, 24
    rows["prog"].view("<u4")[:] = 0x51404000

    def batch(reset=False, session=1):
        dirty = rows if reset else rows[:1024]
        header = struct.pack(gpu.OP10_HDR_FMT, session, reset, n, len(dirty), 0, 1000, 64, 0, 1)
        reply = engine.handle_op10(header + dirty.tobytes())
        us, k, active = struct.unpack_from("<III", reply)
        assert (k, active) == (64, n)
        ids = np.frombuffer(reply, dtype="<u4", offset=12)
        assert len(ids) == k and np.all(ids < n)
        assert len(np.unique(rows["lane_hash"][ids])) == 23
        return us, ids

    batch(True)
    batch()
    assert engine.op10_captures == 1
    times, picks = zip(*(batch() for _ in range(200)))
    assert engine.op10_captures == 1
    batch(True, session=2)
    batch()
    assert engine.op10_captures == 1
    ids = np.stack(picks)
    fresh = np.mean(rows["visits"][ids] == 0)
    late = np.mean(rows["frames"][ids] >= 750)
    assert fresh > 0.5 and late >= 1 / 64
    print("Op 10 fresh and Q4 fractions", fresh, late)
    print("Op 10 warm handler us p50/p95", np.percentile(times, [50, 95]))


@pytest.mark.skipif(not gpu.HAS_GPU, reason="requires CUDA and Triton")
def test_v145_lane_calibrated_prior_stops_q4_starvation():
    """Reproduce the Q4 starvation regime and verify v145 EB replacement fix.

    Setup mirrors the live telemetry: Q1 has 50% of cells (many unvisited,
    26% observed improvement), Q4 has 25% of cells (fewer unvisited, 42%
    observed improvement). v144 starved Q4 to 5.3% of picks; v145 must
    allocate proportionally to empirical yield.
    """
    rng = np.random.RandomState(145)
    engine = gpu.TritonComputeSidecar(warmup=False)
    n = 100_000
    rows = np.zeros(n, dtype=gpu.OP10_DELTA_DTYPE)
    rows["cell_id"] = np.arange(n, dtype="<u4")
    rows["flags"] = 1
    rows["prog"].view("<u4")[:] = 0x51404000

    q1_end, q4_start = 50000, 75000
    rows["frames"][:q1_end] = rng.randint(0, 250, q1_end).astype("<u4")
    rows["frames"][q1_end:q4_start] = rng.randint(250, 750, q4_start - q1_end).astype("<u4")
    rows["frames"][q4_start:] = rng.randint(750, 1000, n - q4_start).astype("<u4")

    rows["lane_hash"][:q1_end] = 0
    rows["lane_hash"][q1_end:q4_start] = 1 + np.arange(q4_start - q1_end, dtype="<u4") % 5
    rows["lane_hash"][q4_start:] = 6 + np.arange(n - q4_start, dtype="<u4") % 5

    # Q1: 70% unvisited with lane-calibrated prior (a0=0.52, b0=1.48 for 26% lane)
    q1_fresh = int(q1_end * 0.7)
    rows["a"][:q1_fresh] = np.float32(0.52)
    rows["b"][:q1_fresh] = np.float32(1.48)
    rows["visits"][:q1_fresh] = 0
    rows["a"][q1_fresh:q1_end] = np.float32(0.52 + 1.3)
    rows["b"][q1_fresh:q1_end] = np.float32(1.48 + 3.7)
    rows["visits"][q1_fresh:q1_end] = 5

    # Q2-Q3: all visited
    rows["a"][q1_end:q4_start] = np.float32(0.60 + 1.5)
    rows["b"][q1_end:q4_start] = np.float32(1.40 + 3.5)
    rows["visits"][q1_end:q4_start] = 5

    # Q4: 30% unvisited with 42% lane prior (a0=0.84, b0=1.16)
    q4_fresh = q4_start + int((n - q4_start) * 0.3)
    rows["a"][q4_start:q4_fresh] = np.float32(0.84)
    rows["b"][q4_start:q4_fresh] = np.float32(1.16)
    rows["visits"][q4_start:q4_fresh] = 0
    rows["a"][q4_fresh:] = np.float32(0.84 + 2.1)
    rows["b"][q4_fresh:] = np.float32(1.16 + 2.9)
    rows["visits"][q4_fresh:] = 5

    header = struct.pack(gpu.OP10_HDR_FMT, 42, True, n, n, 0, 1000, 64, 0, 7)
    reply = engine.handle_op10(header + rows.tobytes())
    us, k, active = struct.unpack_from("<III", reply)
    assert k == 64

    q4_picks, q1_picks, total = 0, 0, 0
    for _ in range(200):
        header = struct.pack(gpu.OP10_HDR_FMT, 42, False, n, 0, 0, 1000, 64, 0, 7)
        reply = engine.handle_op10(header + b"")
        us, k, _ = struct.unpack_from("<III", reply)
        ids = np.frombuffer(reply, dtype="<u4", offset=12)
        frames = rows["frames"][ids]
        q4_picks += int(np.sum(frames >= 750))
        q1_picks += int(np.sum(frames < 250))
        total += len(ids)

    q4_share = q4_picks / total
    q1_share = q1_picks / total
    print(f"v145 Q4 share: {q4_share:.3f} (expect > 0.10), Q1 share: {q1_share:.3f}")
    assert q4_share > 0.10, f"Q4 starvation not fixed: share={q4_share:.3f}"
    assert q1_share < 0.65, f"Q1 still dominates: share={q1_share:.3f}"
