"""Offline Op 10 handler latency. Optionally pass a trusted baseline sidecar .py."""
import importlib.util
import statistics
import struct
import sys
import time

import numpy as np
import torch
import venturi_gpu_sidecar as new


def run(engines, groups, dirty, batch, relane):
    n = 150_000
    rng = np.random.default_rng(42)
    cells = np.zeros(n, dtype=new.OP10_DELTA_DTYPE)
    cells["cell_id"] = np.arange(n)
    cells["a"], cells["b"] = rng.integers(1, 40, (2, n))
    cells["visits"] = cells["a"] + cells["b"] - 2
    cells["a"][:100000] = cells["b"][:100000] = 1
    cells["visits"][:100000] = 0
    cells["frames"] = np.arange(n)
    cells["lane_hash"] = rng.integers(0, groups, n) * 65536 + rng.integers(0, 128, n)
    cells["flags"] = 1 + 2 * rng.integers(0, 2, n)
    cells["prog"] = rng.random(n)
    init = struct.pack(new.OP10_HDR_FMT, 1, 1, n, n, 0, n, batch, 0, 0) + cells.tobytes()
    for engine in engines:
        engine.handle_op10(init)
    timings = [[] for engine in engines]
    for i in range(120):
        delta = cells[i * dirty:(i + 1) * dirty].copy()
        delta["a"] += 1
        delta["visits"] += 1
        if relane:
            delta["lane_hash"] ^= 1
        req = struct.pack(new.OP10_HDR_FMT, 1, 0, n, dirty, 0, n, batch, i % 3, 0) + delta.tobytes()
        for j in range(len(engines)):
            index = (i + j) % len(engines)
            t = time.perf_counter_ns()
            reply = engines[index].handle_op10(req)
            elapsed = (time.perf_counter_ns() - t) / 1e6
            if i >= 21:
                timings[index].append(elapsed)
            assert struct.unpack_from("<II", reply, 4) == (batch, n)
            ids = np.frombuffer(reply, "<u4", offset=12)
            assert ids.size == batch and ids.max() < n
    medians = " -> ".join(f"{statistics.median(t):.3f}" for t in timings)
    print(f"{n=} {groups=} {dirty=} {batch=} {relane=} median {medians} ms, new p95 {np.percentile(timings[-1], 95):.3f} ms")
    return statistics.median(timings[-1])


def growing(engine):
    """Time all 198 appends, including new stages and changes to existing cells."""
    rng = np.random.default_rng(138)
    rows = np.zeros(100_000, dtype=new.OP10_DELTA_DTYPE)
    ids = np.arange(len(rows))
    rows["cell_id"] = rows["frames"] = ids
    rows["flags"] = 1 + 2 * rng.integers(0, 2, len(rows))
    rows["lane_hash"] = (ids // 6250 << 16) + rng.integers(0, 128, len(rows))
    rows["a"], rows["b"] = rng.uniform(.5, 1.5, (2, len(rows)))
    rows["prog"] = rng.random(len(rows))
    timings = []
    for i, n in enumerate(range(1000, 100001, 500)):
        start = n - 500 if i else 0
        delta = rows[start:n]
        if i:
            old = rng.choice(start, 64, replace=False)
            rows["visits"][old] += 1
            rows["a"][old] += 1
            # Include observed costs in incremental updates without changing
            # the seeded growth sequence or low eligibility / route bits.
            samples = np.minimum(rows["visits"][old], 16).astype(np.uint32)
            rows["flags"][old] = (rows["flags"][old] & 3) | (samples << 2) | (
                np.where(old % 2, 1600, 500).astype(np.uint32) << 7)
            delta = np.concatenate((delta, rows[old]))
        req = struct.pack(new.OP10_HDR_FMT, 138, not i, n, len(delta), 0, 0, 64, i % 3, i) + delta.tobytes()
        t = time.perf_counter_ns()
        reply = engine.handle_op10(req)
        elapsed = (time.perf_counter_ns() - t) / 1e6
        if i:
            timings.append(elapsed)
        assert struct.unpack_from("<II", reply, 4) == (64, n)
        picks = np.frombuffer(reply, "<u4", offset=12)
        assert len(picks) == 64 and picks.max() < n
    median, p95 = np.percentile(timings, [50, 95])
    print(f"growth 1k..100k +500, 64 updates, median {median:.3f} ms, p95 {p95:.3f} ms")
    return median, p95


if __name__ == "__main__":
    print(torch.cuda.get_device_name())
    modules = [new]
    if len(sys.argv) > 1:
        spec = importlib.util.spec_from_file_location("baseline", sys.argv[1])
        baseline = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(baseline)
        modules.insert(0, baseline)
    engines = [m.TritonComputeSidecar(warmup=False) for m in modules]
    results = [run(engines, groups, dirty, batch, relane)
               for dirty, batch, relane in [(0, 512, False), (64, 64, False), (64, 64, True)]
               for groups in (1, 2, 32)]
    for engine in engines:
        latency = growing(engine)
    assert max(latency) < 1., latency
    assert max(results) <= 1.2, results
