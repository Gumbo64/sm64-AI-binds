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
    assert max(results) <= 1.2, results
