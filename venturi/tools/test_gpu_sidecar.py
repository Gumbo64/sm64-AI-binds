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
