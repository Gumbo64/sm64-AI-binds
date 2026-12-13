"""GPU regression tests for Op 10, including a private loopback server."""
import struct
import unittest

import numpy as np
import torch
import venturi_gpu_sidecar as gpu


def archive(n, lanes=128):
    rows = np.zeros(n, dtype=gpu.OP10_DELTA_DTYPE)
    ids = np.arange(n)
    rows["cell_id"] = rows["frames"] = ids
    rows["flags"] = 1
    rows["lane_hash"] = ids % lanes
    rows["prog"] = ids / n
    rows["a"] = rows["b"] = 1
    return rows


def posterior(rows, visits, mean):
    rows["visits"] = visits
    rows["a"] = (2 + visits) * mean
    rows["b"] = (2 + visits) * (1 - mean)


def cost(rows, frames, samples=16):
    rows["flags"] = (rows["flags"] & 3) | (samples << 2) | (frames << 7)


@unittest.skipUnless(torch.cuda.is_available(), "Op 10 requires CUDA")
class Thompson(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.cuda.manual_seed(137)
        cls.engine = gpu.TritonComputeSidecar(warmup=False)

    def request(self, n, rows=None, reset=False, k=64, mode=0, lo=0, hi=0):
        data = b"" if rows is None else rows.tobytes()
        hdr = struct.pack(gpu.OP10_HDR_FMT, 137, reset, n, len(data) // 32, lo, hi, k, mode, 0)
        reply = self.engine.handle_op10(hdr + data)
        _, count, eligible = struct.unpack_from("<III", reply)
        ids = np.frombuffer(reply, "<u4", offset=12)
        self.assertEqual(ids.size, count)
        self.assertEqual(count, min(k, eligible))
        return ids

    def graph(self, signature, sid=137):
        graph = self.engine._ts_pool(self.engine._ts_sessions[sid])["graphs"][signature]
        self.assertIsNotNone(graph)
        return graph

    def sample(self, rows, mode=0):
        n = len(rows)
        self.request(n, rows, True, mode=mode)
        samples = np.stack([self.request(n, mode=mode) for _ in range(96)])
        self.assertGreater(len(np.unique(np.sort(samples, axis=1), axis=0)), 90)
        return samples.ravel()

    def test_bang_per_frame(self):
        for layout in ("single", "mixed", "lanes", "stages"):
            rows = archive(8192, 1 if layout == "single" else 128)
            a, b = np.split(rows, 2)
            if layout == "lanes":
                b["lane_hash"] += 128
            elif layout == "stages":
                b["lane_hash"] += 65536
            posterior(a, 16, .50)
            posterior(b, 16, .35)
            baseline = np.mean(self.sample(rows) < len(a))
            cost(a, 1600)
            cost(b, 500)
            share = np.mean(self.sample(rows) < len(a))

            def rate(p):
                return 1e6 * (.50 * p + .35 * (1 - p)) / (1600 * p + 500 * (1 - p))

            print(f"{layout}: A {baseline:.1%} -> {share:.1%}, "
                  f"expected imp/Mframe {rate(baseline):.1f} -> {rate(share):.1f}")
            self.assertTrue(.02 < share < .45)
            self.assertGreater(rate(share), 1.20 * rate(baseline))

    def test_cost_reversal_on_graph_replay(self):
        rows = archive(4096, 1)
        posterior(rows, 8, .5)
        rows["flags"] |= 2
        self.request(len(rows), rows, True, mode=2)
        self.request(len(rows), mode=2)
        graph = self.graph((64, 0))
        for cheap in (0, 1):
            cost(rows[cheap::2], 50)
            cost(rows[1 - cheap::2], 10000)
            self.request(len(rows), rows, mode=2)
            ids = np.concatenate([self.request(len(rows), mode=2) for _ in range(64)])
            self.assertGreater(np.mean(ids % 2 == cheap), .8)
            self.assertIs(self.graph((64, 0)), graph)

    def test_fresh_inherits_active_lane_cost(self):
        rows = archive(8192, 128)
        a, b = np.split(rows, 2)
        b["lane_hash"] += 128
        for part, frames in ((a, 1600), (b, 500)):
            posterior(part[:512], 8, .5)
            cost(part[:512], frames, 1)
        ids = self.sample(rows)
        fresh = ids[rows["visits"][ids] == 0]
        self.assertGreater(len(fresh), 1000)
        self.assertGreater(np.mean(fresh >= len(a)), .70)
        rows["flags"][rows["visits"] > 0] &= np.uint32(0xfffffffe)
        ids = self.sample(rows)
        self.assertTrue((rows["visits"][ids] == 0).all())
        self.assertTrue(.45 < np.mean(ids >= len(a)) < .55)

    def test_yield_can_outweigh_cost(self):
        rows = archive(8192)
        a, b = np.split(rows, 2)
        posterior(a, 16, .75)
        posterior(b, 16, .08)
        cost(a, 1600)
        cost(b, 500)
        self.assertGreater(np.mean(self.sample(rows) < len(a)), .8)

    def test_equal_cost_is_neutral(self):
        rows = archive(8192)
        posterior(rows, 8, .5)
        cost(rows[:4096], 500, 1)
        cost(rows[4096:], 500)
        self.assertTrue(.45 < np.mean(self.sample(rows) >= 4096) < .55)

    def test_growing(self):
        from bench_op10 import growing
        median, p95 = growing(self.engine)
        self.assertLessEqual(median, .75)
        self.assertLess(p95, 1.)

    def test_discounted_frontier(self):
        from bench_op10 import frontier
        for layout in [(1, 1400), (4, 1400), (4, 800)]:
            with self.subTest(layout=layout):
                discovery, rate = frontier(self.engine, *layout)
                self.assertGreater(discovery[1], discovery[0])
                self.assertGreaterEqual(rate[1], rate[0])
                self.assertGreater(discovery[2], discovery[0])
                self.assertGreater(rate[2], rate[0])

    def test_lane_snapshot_follows_one_dirty_sibling(self):
        rows = archive(4096, 2)
        self.request(len(rows), rows, True)
        self.request(len(rows))
        graph = self.graph((64, 2))
        dirty = rows[:2].copy()
        posterior(dirty, 4, .5)
        for hot in (0, 1):
            dirty["prog"].view("<u4")[:] = 0x51402666
            dirty["prog"].view("<u4")[hot] = 0x51405000
            self.request(len(rows), dirty)
            ids = np.concatenate([self.request(len(rows)) for _ in range(96)])
            fresh = ids[ids >= 2]
            self.assertGreater(len(fresh), 5000)
            self.assertGreater(np.mean(fresh % 2 == hot), .78)
            self.assertIs(self.graph((64, 2)), graph)
        # Legacy clients still get symmetric draws on a new session.
        rows["prog"][::2] = 1.
        rows["prog"][1::2] = 0.
        self.assertTrue(.45 < np.mean(self.sample(rows) % 2) < .55)

    def test_neutral_tag_matches_legacy(self):
        rows = archive(4096, 128)
        posterior(rows, 8, .5)
        cost(rows[::2], 500)
        cost(rows[1::2], 1600)
        rows["prog"].view("<u4")[::2] = 0x51404000
        rows["prog"][1::2] = 0.
        self.assertGreater(np.mean(self.sample(rows) % 2 == 0), .80)

    def test_lane_buffer_growth_preserves_snapshot(self):
        rows = archive(5000, 5000)
        rows["prog"].view("<u4")[0] = 0x51405000
        self.request(1024, rows[:1024], True)
        self.request(5000, rows[1024:])
        sess = self.engine._ts_sessions[137]
        self.assertEqual(self.engine._ts_pool(sess)["lanes"][2, 0].item(), 0x51405000)
        self.assertEqual(sess["eligible"], 5000)

    def test_growth_reuses_graph_and_masks_retired_lanes(self):
        rows = archive(4096, 256)
        rows["lane_hash"] += (np.arange(len(rows), dtype=np.uint32) % 3) << 16
        self.request(1024, rows[:1024], True)
        self.request(1024)
        sess = self.engine._ts_sessions[137]
        graph = self.graph((64, 32))
        rows["flags"][:1024] = 0
        rows["lane_hash"][1024:] += 0x80000000
        picks = self.request(len(rows), rows)
        self.assertTrue((picks >= 1024).all())
        self.assertEqual(sess["eligible"], 3072)
        self.assertIs(self.graph((64, 32)), graph)
        self.assertEqual(len(self.request(512)), 0)
        self.assertTrue((self.request(4096) >= 1024).all())
        # Cross a real buffer boundary and introduce a high unsigned stage.
        tail = archive(128)
        tail["cell_id"] += 131072
        tail["lane_hash"] |= 0xFFFF0000
        ids = self.request(131200, tail, hi=128)
        self.assertTrue((ids >= 131072).all())

    def test_cold(self):
        rows = archive(2048)
        posterior(rows[:1536], 0, .65)
        posterior(rows[1536:], 1, .35)
        for mode in range(3):
            share = np.mean(self.sample(rows, mode) < 1536)
            print(f"cold {mode=} fresh {share:.1%}")
            self.assertGreater(share, .75)

    def test_loaded(self):
        rows = archive(150000)
        posterior(rows[:140000], 0, .35)
        posterior(rows[140000:], 8, .65)
        for mode in range(3):
            share = np.mean(self.sample(rows, mode) >= 140000)
            print(f"loaded {mode=} visited {share:.1%}")
            self.assertGreater(share, .50)
            self.assertLess(share, .95)

    def test_neutral_prior(self):
        rows = archive(150000)
        posterior(rows[140000:], 16, .65)
        share = np.mean(self.sample(rows) >= 140000)
        print(f"neutral fresh prior, visited {share:.1%}")
        self.assertGreater(share, .33)

    def test_single_lane(self):
        rows = archive(4096, 1)
        posterior(rows[:4000], 0, .35)
        posterior(rows[4000:], 8, .65)
        share = np.mean(self.sample(rows) >= 4000)
        self.assertTrue(.78 < share < .85)

    def test_stages(self):
        rows = archive(2816 * 32, 2816)
        hub = rows["lane_hash"] < 16
        rows["lane_hash"][~hub] += 0xFFFF0000
        posterior(rows, 4, .5)
        share = np.mean(hub[self.sample(rows)])
        print(f"16 vs 2800 lanes, hub {share:.1%}")
        self.assertTrue(.18 < share < .31)

    def test_quartiles(self):
        rows = archive(150000)
        for q, part in enumerate(np.split(rows, 4)):
            part["lane_hash"] += q * 128
            posterior(part, 5, [.50, .48, .39, .17][q])
        for mode in range(3):
            shares = np.bincount(self.sample(rows, mode) // 37500, minlength=4) / (96 * 64)
            print(f"{mode=} quartiles {shares.round(3)}")
            self.assertGreater(min(shares[:2]), .20)
            self.assertLess(shares[3], .1)
            self.assertGreater(min(shares[2:]), .005)

    def test_visit_blocks_partial_and_inactive(self):
        visits = torch.arange(519, device="cuda").float() % 2
        live = torch.arange(519, device="cuda") % 3 != 0
        ids = gpu._visit_topk(torch.rand_like(visits), 1 - visits, visits, 346, live)
        self.assertEqual(sorted(ids.tolist()), live.nonzero().flatten().tolist())

    def test_arm_capacity(self):
        for count in (0, 1, 7, 8, 16, 17):
            visits = (torch.arange(17, device="cuda") >= count).float()
            for k in (1, 8, 17):
                ids = gpu._visit_topk(torch.rand_like(visits), 1 - visits, visits, k)
                self.assertEqual(len(ids.unique()), k)
                self.assertTrue((ids < 17).all())

    def test_group_overflow(self):
        counts = torch.tensor([1, 1, 4], device="cuda")
        groups = torch.tensor([0, 1, 2, 2, 2, 2], device="cuda")
        scores = torch.tensor([.1, .2, .4, .5, .5, .9], device="cuda")
        draws = torch.tensor([0, 0, 0, 1, 1], device="cuda")
        ids = gpu._group_winners(scores, groups, counts, draws)
        self.assertEqual(set(ids.tolist()), {0, 1, 3, 4, 5})

    def test_replay_updates(self):
        rows = archive(2048)
        for i in range(6):
            # Once captured, reverse the advantage without changing membership.
            posterior(rows[:1024], 8, .9 if i < 3 else .1)
            posterior(rows[1024:], 8, .1 if i < 3 else .9)
            ids = self.request(len(rows), rows, reset=i == 0)
            self.assertGreater(np.mean((ids < 1024) == (i < 3)), .90)

    def test_progress_alone(self):
        rows = archive(16384)
        posterior(rows, 4, .5)
        share = np.mean(self.sample(rows) >= 12288)
        self.assertTrue(.21 < share < .29)

    def test_cache_refresh(self):
        rows = archive(100, 2)
        for i in range(4):
            ids = self.request(100, rows if not i else None, not i, lo=1, hi=41)
            self.assertTrue(((ids >= 1) & (ids < 41)).all())
        ids = self.request(100, lo=50, hi=90)
        self.assertTrue(((ids >= 50) & (ids < 90)).all())
        rows["flags"][:50] = 0
        rows["frames"] += 0x80000000
        self.assertEqual(len(self.request(100, rows, hi=90)), 0)
        self.assertTrue((self.request(100, lo=0x80000000) >= 50).all())
        self.assertEqual(len(self.request(70000, k=1)), 1)
        self.assertEqual(len(self.request(100, reset=True)), 0)

    def test_v143_unknown_delta_neither_scores_nor_allocates(self):
        sessions = set(self.engine._ts_sessions)
        calls = self.engine.op_stats["op10_thompson_batch"]["calls"]
        for n in (0, 1):
            hdr = struct.pack(gpu.OP10_HDR_FMT, 93331, 0, 256, n, 0, 0, 64, 0, 0)
            reply = self.engine.handle_op10(hdr + archive(256)[:n].tobytes())
            self.assertEqual(struct.unpack("<III", reply), (0xFFFFFFFF, 0, 0))
        self.assertEqual(set(self.engine._ts_sessions), sessions)
        self.assertEqual(self.engine.op_stats["op10_thompson_batch"]["calls"], calls)

    def test_v143_eviction_rpc(self):
        import socket
        from bench_op10_rpc import rpc, run

        def measure(addr):
            with socket.create_connection(addr, timeout=10) as sock:
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
                def batch(sid, reset, rows):
                    hdr = struct.pack(gpu.OP10_HDR_FMT, sid, reset, 512, len(rows), 0, 0, 64, 0, 42)
                    return rpc(sock, 10, hdr + rows.tobytes())

                a, b = archive(512), archive(512)
                a["flags"][256:] = b["flags"][:256] = 0
                batch(1, True, a)
                for sid in range(2, gpu.MAX_SESSIONS + 2):
                    batch(sid, True, b)
                a["flags"][0] = 0
                reply = batch(1, False, a[:1])
                self.assertEqual(reply, gpu.OP10_NEED_FULL)
                for reset, rows in [(True, a), (False, a[:0])]:
                    reply = batch(1, reset, rows)
                    self.assertEqual(struct.unpack_from("<III", reply)[1:], (64, 255))
                    ids = np.frombuffer(reply, "<u4", offset=12)
                    self.assertEqual(len(ids), 64)
                    self.assertTrue(((ids > 0) & (ids < 256)).all())
                rpc(sock, 7, b"")

        run(gpu.__file__, measure)

    def test_v142_graph_pool_shared_across_sessions_and_modes(self):
        rows = archive(8192, 64)
        posterior(rows, 8, .5)
        rows["flags"][1::2] |= 2  # route bonus only on odd cells
        self.request(len(rows), rows, True)
        self.request(len(rows))
        graph = self.graph((64, 32))
        before = self.engine.op10_captures
        # A brand-new session and every mode replay the same captured graph.
        hdr = struct.pack(gpu.OP10_HDR_FMT, 990, 1, len(rows), len(rows), 0, 0, 64, 0, 0)
        self.engine.handle_op10(hdr + rows.tobytes())
        shares = {}
        for mode in (0, 2):
            ids = np.concatenate([np.frombuffer(self.engine.handle_op10(
                struct.pack(gpu.OP10_HDR_FMT, 990, 0, len(rows), 0, 0, 0, 64, mode, i)), "<u4", offset=12)
                for i in range(48)])
            shares[mode] = np.mean(ids % 2 == 1)
        self.assertEqual(self.engine.op10_captures, before)
        self.assertIs(self.graph((64, 32), sid=990), graph)
        print(f"v142 shared graph: flagged share mode0 {shares[0]:.1%} mode2 {shares[2]:.1%}")
        self.assertTrue(.4 < shares[0] < .6)
        self.assertGreater(shares[2], shares[0] + .15)

    def test_v142_interleaved_sessions_keep_their_own_rows(self):
        rows = archive(4096, 64)
        posterior(rows, 4, .5)
        a, b = rows.copy(), rows.copy()
        a["flags"][2048:] = 0  # A: only low half eligible
        b["flags"][:2048] = 0  # B: only high half eligible

        def call(sid, n, data=None, reset=False):
            body = b"" if data is None else data.tobytes()
            hdr = struct.pack(gpu.OP10_HDR_FMT, sid, reset, n, len(body) // 32, 0, 0, 64, 0, 0)
            return np.frombuffer(self.engine.handle_op10(hdr + body), "<u4", offset=12)

        call(201, 4096, a, True)
        call(202, 4096, b, True)
        for i in range(6):
            self.assertTrue((call(201, 4096) < 2048).all())
            self.assertTrue((call(202, 4096) >= 2048).all())
        # Dirty rows land in A's host mirror while B owns the device rows.
        flip = a[:2048].copy()
        flip["flags"] = 0
        flip2 = a[2048:3072].copy()
        flip2["flags"] = 1
        call(202, 4096)
        ids = call(201, 4096, np.concatenate((flip, flip2)))
        self.assertTrue(((ids >= 2048) & (ids < 3072)).all())
        self.assertTrue((call(202, 4096) >= 2048).all())
        self.assertTrue(((call(201, 4096) >= 2048) & (call(201, 4096) < 3072)).all())

    def test_v142_empty_window_and_oversized_delta_stay_consistent(self):
        rows = archive(3000, 64)
        posterior(rows, 4, .5)
        self.request(len(rows), rows, True)
        self.request(len(rows))
        # Every cell turns ineligible: the staged delta is skipped and the pool
        # re-binds from the pinned host mirror on the next request.
        dead = rows.copy()
        dead["flags"] = 0
        self.assertEqual(len(self.request(len(rows), dead)), 0)
        self.assertIsNone(self.engine._ts_pool(self.engine._ts_sessions[137])["owner"])
        alive = rows[1000:1500].copy()
        ids = np.concatenate([self.request(len(rows), alive if not i else None) for i in range(8)])
        self.assertTrue(((ids >= 1000) & (ids < 1500)).all())
        # A delta larger than the staging buffer takes the eager scatter.
        rows = archive(12000, 64)
        posterior(rows, 4, .5)
        self.request(len(rows), rows, True)
        self.request(len(rows))
        self.assertLess(gpu.OP10_STAGE_ROWS, 6000)
        revive = rows.copy()
        revive["flags"][6000:] = 0
        ids = np.concatenate([self.request(len(rows), revive if not i else None) for i in range(8)])
        self.assertTrue((ids < 6000).all())

    def test_v142_warmup_captures_standard_graph_and_clears_stats(self):
        engine = gpu.TritonComputeSidecar(warmup=True)
        pool = engine._ts_pools[(102400, 2048, 64)]
        self.assertIsNotNone(pool["graphs"][(64, 32)])
        self.assertEqual(engine.op_stats["op10_thompson_batch"]["calls"], 0)
        self.assertEqual(engine._ts_sessions, {})
        rows = archive(30000, 618)
        hdr = struct.pack(gpu.OP10_HDR_FMT, 7, 1, len(rows), len(rows), 0, 0, 64, 1, 0)
        engine.handle_op10(hdr + rows.tobytes())
        for i in range(3):
            engine.handle_op10(struct.pack(gpu.OP10_HDR_FMT, 7, 0, len(rows), 0, 0, 0, 64, i, i))
        self.assertEqual(engine._ts_sessions[7]["captures"], 0)


if __name__ == "__main__":
    unittest.main()
