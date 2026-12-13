"""Offline paired Op 10 benchmark. Pass a trusted pre-change sidecar .py as argv[1]."""
import importlib.util
import statistics
import struct
import sys
import time

import numpy as np
import torch
import venturi_gpu_sidecar as new


def check_group_winners():
    # Include equal scores, skipped groups and quotas larger than a group.
    for sizes in ([1, 1, 3], [3, 29, 4000, 1]):
        counts = torch.tensor(sizes, device="cuda")
        groups = torch.arange(len(sizes), device="cuda").repeat_interleave(counts)
        scores = (torch.arange(sum(sizes), device="cuda") % 7).float()
        draws = torch.tensor([0, 2, 2, 0, 2, 2], device="cuda")
        order = torch.argsort(scores, descending=True)
        expected = torch.cat((order[groups[order] == 0][:2], order[groups[order] == 2][:4]))
        assert torch.equal(new._group_winners(scores, groups, counts, draws), expected)


def run(old, n, groups):
    rng = np.random.default_rng(42)
    cells = np.zeros(n, dtype=new.OP10_DELTA_DTYPE)
    cells["cell_id"] = np.arange(n)
    cells["a"], cells["b"] = rng.integers(1, 40, (2, n))
    cells["visits"] = cells["a"] + cells["b"]
    cells["frames"] = np.arange(n)
    cells["lane_hash"] = rng.integers(0, groups, n) * 65536 + rng.integers(0, 128, n)
    cells["flags"] = rng.integers(0, 4, n)
    cells["prog"] = rng.random(n)
    init = struct.pack(new.OP10_HDR_FMT, 1, 1, n, n, 0, n, 512, 0, 0) + cells.tobytes()
    engines = [m.TritonComputeSidecar(warmup=False) for m in (old, new)]
    for engine in engines:
        engine.handle_op10(init)
    timings = [[], []]
    for i in range(60):
        req = struct.pack(new.OP10_HDR_FMT, 1, 0, n, 0, 100, n - 100, 512, i % 3, 0)
        replies = []
        for j in (i % 2, 1 - i % 2):
            torch.cuda.manual_seed(i)
            t = time.perf_counter_ns()
            reply = engines[j].handle_op10(req)
            elapsed = (time.perf_counter_ns() - t) / 1e6
            if i >= 10:
                timings[j].append(elapsed)
            replies.append(reply[4:])  # exclude elapsed microseconds
        assert replies[0] == replies[1], (i, n, groups)
    before, after = map(statistics.median, timings)
    print(f"{n=} {groups=} {before:.3f} -> {after:.3f} ms ({before/after:.2f}x)")
    if groups >= 16:
        assert after < before


if __name__ == "__main__":
    check_group_winners()
    spec = importlib.util.spec_from_file_location("baseline", sys.argv[1])
    baseline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(baseline)
    for size in (20000, 150000):
        for count in (1, 2, 32):
            run(baseline, size, count)
