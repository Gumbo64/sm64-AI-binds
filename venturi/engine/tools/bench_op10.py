"""Offline Op 10 handler latency. Optionally pass a trusted baseline sidecar .py.

v142 adds two scenarios built from `runs/us_k42_2stage_red6_95c` (v141
`--ts-frontier --ts-arrivals`): `live`, a fresh sidecar process (warmup=True,
like `serve`) replaying 145 refills while the archive grows 6k -> 98.5k cells
with 618 lanes and ~1,072 dirty rows per refill (optionally beside 12 Op 9 GA
threads), and `steady`, a 100k archive with a 65,536-cell window. `live` mean
is exactly what Rust logs as `gpu_op10=<calls>calls/<mean>us`.
"""
import importlib.util
import json
import os
import statistics
import struct
import subprocess
import sys
import threading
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
        # v142 graphs are shared across sessions, so an earlier session (or
        # the startup warmup) may already own every graph this one needs.
        assert captures <= 4, captures
    return median, p95


def _lane_words(rng, lanes):
    # v141 `lane_gain_word` with --ts-arrivals: 0x5140 tag + Q14 gain in [.6, 1.4].
    return (0x51400000 | rng.integers(9830, 22938, lanes)).astype("<u4")


def live_traffic(mod, calls=145, n0=6000, n1=98536, lanes=618, dirty=1072, seed=142):
    """us_k42_2stage_red6_95c-shaped refill stream: growth, revisits, 3 trial-cap tightenings."""
    rng = np.random.default_rng(seed)
    rows = np.zeros(n1, dtype=mod.OP10_DELTA_DTYPE)
    ids = np.arange(n1)
    rows["cell_id"] = ids
    rows["frames"] = 101628 + rng.integers(0, 700, n1)
    rows["a"] = rows["b"] = 1
    rows["flags"] = 1 | (rng.integers(0, 2, n1) << 1).astype("<u4")
    # New lanes open as the archive grows; half the rows revisit older lanes.
    newest = np.minimum((ids / n1 * lanes * 1.3).astype(int), lanes - 1)
    lane = np.where(rng.random(n1) < .5, rng.integers(0, newest + 1), newest)
    rows["lane_hash"] = (263 << 16) ^ lane
    words = _lane_words(rng, lanes)
    rows["prog"].view("<u4")[:] = words[lane]
    reqs, n, hi = [], n0, 0xFFFFFFFF
    reqs.append(struct.pack(mod.OP10_HDR_FMT, 142, 1, n, n, 101628, hi, 64, 0, 0) + rows[:n].tobytes())
    new = (n1 - n0) // calls
    for i in range(1, calls):
        old = rng.choice(n, max(0, dirty - new), replace=False)
        rows["visits"][old] += 1
        rows["a"][old] += rng.random(old.size) < .4
        rows["b"][old] += 1
        samples = np.minimum(rows["visits"][old], 31).astype("<u4")
        rows["flags"][old] = (rows["flags"][old] & 3) | (samples << 2) | (rng.integers(300, 2000, old.size).astype("<u4") << 7)
        words = _lane_words(rng, lanes)
        delta = np.concatenate((rows[old], rows[n:n + new]))
        delta.sort(order="cell_id")
        delta["prog"].view("<u4")[:] = words[delta["lane_hash"] & 0xFFFF]
        n += new
        if i in (40, 75, 104):
            hi = 102328 - i  # trial_cap tightening: full window rebuild
        reqs.append(struct.pack(mod.OP10_HDR_FMT, 142, 0, n, len(delta), 101628, hi, 64, i % 3, i) + delta.tobytes())
    return reqs


def _op9_load(engine, stop, count):
    req = struct.pack("<13f4I", 0, 0, 0, 1, 0, 1, 500, 0, 500, -4600, 8192, 0, 120, 65536, 64, 8, 1)
    while not stop.is_set():
        engine.handle_op9(req)
        count[0] += 1


def live(mod, load_threads=0):
    """Fresh-process replay. Returns per-refill handler latencies in ms."""
    t = time.perf_counter()
    engine = mod.TritonComputeSidecar(warmup=True)
    startup = time.perf_counter() - t
    if load_threads:
        import multiprocessing
        from concurrent.futures import ProcessPoolExecutor
        engine.pad_pool = ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn"))
        engine.pad_pool.submit(os.getpid).result()
    reqs = live_traffic(mod)
    stop, count = threading.Event(), [0]
    threads = [threading.Thread(target=_op9_load, args=(engine, stop, count), daemon=True) for _ in range(load_threads)]
    for th in threads:
        th.start()
    lat = []
    for req in reqs:
        t = time.perf_counter_ns()
        reply = engine.handle_op10(req)
        lat.append((time.perf_counter_ns() - t) / 1e6)
        assert struct.unpack_from("<I", reply, 4)[0] == 64
        time.sleep(.002)  # Rust refills between rollouts
    stop.set()
    for th in threads:
        th.join()
    if engine.pad_pool:
        engine.pad_pool.shutdown()
    return {"startup_s": startup, "lat": lat, "op9": count[0],
            "captures": engine._ts_sessions[142].get("captures")}


def live_report(path, load_threads, label):
    """Run `live` in a fresh interpreter so module/kernels are as cold as a new sidecar."""
    out = subprocess.run([sys.executable, __file__, "--live-child", path, str(load_threads)],
                         check=True, capture_output=True, text=True).stdout
    res = json.loads(out.strip().splitlines()[-1])
    lat = np.array(res["lat"])
    print(f"live {label} op9_threads={load_threads}: Rust-visible mean {lat.mean():.3f} ms over {lat.size} refills "
          f"(first {lat[0]:.1f}, next5 max {lat[1:6].max():.2f}), median {np.median(lat):.3f}, p95 {np.percentile(lat, 95):.3f}, "
          f"max {lat.max():.2f}, session captures {res['captures']}, startup {res['startup_s']:.1f}s, op9 calls {res['op9']}")
    return lat


def steady(engine, n=100_000, window=65_536, lanes=618, dirty=1072, calls=200):
    """win=65k, lanes=618, dirty=1,072, frontier/arrivals gain words: per-refill handler ms."""
    rng = np.random.default_rng(65)
    rows = np.zeros(n, dtype=new.OP10_DELTA_DTYPE)
    ids = np.arange(n)
    rows["cell_id"] = rows["frames"] = ids
    rows["a"], rows["b"] = rng.uniform(1, 9, (2, n))
    rows["visits"] = np.where(ids % 10 == 0, rows["a"] + rows["b"] - 2, 0)
    rows["flags"] = 1 | (2 * rng.integers(0, 2, n)).astype("<u4")
    rows["lane_hash"] = (263 << 16) ^ (ids % lanes)
    rows["prog"].view("<u4")[:] = _lane_words(rng, lanes)[ids % lanes]
    engine.handle_op10(struct.pack(new.OP10_HDR_FMT, 65, 1, n, n, 0, window, 64, 0, 0) + rows.tobytes())
    lat = []
    for i in range(calls):
        delta = rows[np.sort(rng.choice(n, dirty, replace=False))].copy()
        delta["a"] += 1
        delta["visits"] += 1
        delta["flags"] = (delta["flags"] & 3) | (np.uint32(8) << 2) | (rng.integers(300, 2000, dirty).astype("<u4") << 7)
        delta["prog"].view("<u4")[:] = _lane_words(rng, lanes)[delta["lane_hash"] & 0xFFFF]
        req = struct.pack(new.OP10_HDR_FMT, 65, 0, n, dirty, 0, window, 64, i % 3, i) + delta.tobytes()
        t = time.perf_counter_ns()
        reply = engine.handle_op10(req)
        lat.append((time.perf_counter_ns() - t) / 1e6)
        assert struct.unpack_from("<II", reply, 4) == (64, window)
    lat = np.array(lat[20:])
    print(f"steady n={n} win={window} lanes={lanes} dirty={dirty}: median {np.median(lat):.3f} ms, "
          f"p95 {np.percentile(lat, 95):.3f} ms, mean {lat.mean():.3f} ms")
    return float(np.median(lat))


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


if __name__ == "__main__" and sys.argv[1:2] == ["--live-child"]:
    spec = importlib.util.spec_from_file_location("live_mod", sys.argv[2])
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    torch.cuda.manual_seed(142)
    print(json.dumps(live(mod, int(sys.argv[3]))))
elif __name__ == "__main__":
    torch.cuda.manual_seed(140)
    print(torch.cuda.get_device_name())
    modules = [new]
    paths = [os.path.abspath(new.__file__)]
    if len(sys.argv) > 1:
        paths.insert(0, os.path.abspath(sys.argv[1]))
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
    medians = [steady(engine) for engine in engines]
    assert medians[-1] < 1.0, medians
    for load_threads in (0, 12):
        labels = ["baseline", "new"][-len(paths):]
        lat = [live_report(path, load_threads, label) for path, label in zip(paths, labels)][-1]
        assert lat.mean() < 1.0 and np.median(lat) < 1.0, (lat.mean(), np.median(lat))
