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
    # Fixed per-lane snapshots. Keep the v139 random update sequence.
    gains = (10000 + rng.random(len(rows)) * 12000).astype("<u4")
    rows["prog"].view("<u4")[:] = 0x51400000 | gains[ids // 6250 * 128 + rows["lane_hash"] % 128]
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
    captures = engine._ts_sessions[138].get("captures")
    if captures is not None:
        print(f"growth captures {captures}")
        assert 1 <= captures <= 4, captures
    return median, p95


def frontier(engine, stages, active_cost):
    """Compare fixed snapshots with the same history in different temporal orders."""
    rng = np.random.default_rng(140)
    lanes, width = 256, 128
    rows = np.zeros(lanes * width, dtype=new.OP10_DELTA_DTYPE)
    ids = np.arange(len(rows))
    lane = ids // width
    visited = ids % width < 32
    rows["cell_id"] = rows["frames"] = ids
    rows["lane_hash"] = (lane % stages << 16) + lane // stages
    rows["a"] = rows["b"] = rows["flags"] = 1
    rows["visits"][visited] = 16
    totals = np.zeros((3, 5))
    for phase in range(4):
        # Rotate which quarter is productive. Each lane saw 256 productive
        # and 256 exhausted outcomes. Only the order distinguishes them.
        active = np.arange(lanes) % 4 == phase
        hot = active[lane]
        u = rng.random((lanes, 512))
        productive = (np.arange(512) >= 256) == active[:, None]
        improved = u < np.where(productive, .50, .06)
        discovered = ~improved & (u < np.where(productive, .75, .08))
        hits = (improved + .35 * discovered).reshape(lanes, 16, 32).sum(axis=1).ravel()
        rows["a"][visited] = 1 + hits
        rows["b"][visited] = 17 - hits
        frames = np.where(hot, active_cost, 800)
        rows["flags"][visited] = 1 | (16 << 2) | (frames[visited] << 7)
        succ, visits = np.zeros(lanes), 0.
        for reward in (improved + .25 * discovered).T:
            discount = .985 if visits >= 32 else 1.
            succ = discount * succ + reward
            visits = discount * visits + 1
        gain = np.sqrt(2 * (succ + 4) / (visits + 8)).clip(.6, 1.4)
        for variant in range(3):
            if variant == 2:
                gain = gain.clip(max=1.15)
            word = rows["prog"].view("<u4")
            word[:] = 0 if not variant else 0x51400000 | np.rint(gain[lane] * 16384).astype("<u4")
            n = len(rows)
            hdr = struct.pack(new.OP10_HDR_FMT, 140, 1, n, n, 0, 0, 64, 0, 0)
            engine.handle_op10(hdr + rows.tobytes())
            for i in range(48):
                hdr = struct.pack(new.OP10_HDR_FMT, 140, 0, n, 0, 0, 0, 64, i % 3, i)
                picks = np.frombuffer(engine.handle_op10(hdr), "<u4", offset=12)
                if variant == 2:
                    # Each of the last four lanes has fresh cells. For these
                    # layouts their groups are all distinct or all identical.
                    queue = picks.tolist()
                    reserved = list(range(n - 1, n - 4 * width, -width))
                    for cid in reserved:
                        if cid in queue:
                            queue.remove(cid)
                    while len(queue) + len(reserved) > len(picks):
                        queue.pop(-2 if succ[lane[queue[-2]]] < succ[lane[queue[-1]]] else -1)
                    picks = np.asarray(reserved + queue)
                count = hot[picks].sum()
                totals[variant] += (count, len(picks), .50 * count + .06 * (len(picks) - count),
                                    frames[picks].sum(), (picks >= n - 1024).sum())
    count, draws, improvements, frames, recent = totals.T
    discovery = 1e6 * .25 * count / frames
    rate = 1e6 * improvements / frames
    for i in range(3):
        print(f"{stages=} {active_cost=} v{139+i} active {count[i]/draws[i]:.1%}, "
              f"recent {recent[i]/draws[i]:.1%}, frames/draw {frames[i]/draws[i]:.1f}, frontier discoveries/Mf {discovery[i]:.1f}, improvements/Mf {rate[i]:.1f}")
    assert recent[2] >= draws[2] / 16
    return discovery, rate


if __name__ == "__main__":
    torch.cuda.manual_seed(140)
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
    assert latency[0] <= .70 and latency[1] < 1., latency
    assert max(results) <= 1.2, results
    for layout in [(1, 1400), (4, 1400), (4, 800)]:
        frontier(engines[-1], *layout)
