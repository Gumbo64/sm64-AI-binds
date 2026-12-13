"""Hybrid k42 screen. Feed WASM object schedules to GPU snow and coin physics."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import time

import numpy as np
import torch

from sl_moneybag_gpu_screen import Meadow, floor_patch, pop_seeds, rng_step
from snow_rng_kernel import Snow, verify


def schedules(directory):
    frames = np.empty((65536, 113, 6), np.int32)
    pops = np.zeros((65536, 30), dtype=[("frame","u1"),("offset","<i4"),("xyz","<3f4")])
    seen = set()
    for path in directory.glob("*.bin"):
        raw = path.read_bytes()
        pos = 0
        while pos < len(raw):
            seed, n = struct.unpack_from("<HB", raw, pos)
            assert seed not in seen
            seen.add(seed)
            pos += 3
            record = np.frombuffer(raw, "<u2,i4,i4,i4,u2,u2", 113, pos)
            for j, key in enumerate(record.dtype.names):
                frames[seed, :, j] = record[key]
            pos += 113*18
            pops[seed, :n] = np.frombuffer(raw, pops.dtype, n, pos)
            pos += n*17
    assert len(seen) == 65536
    return frames, pops


class DynamicMeadow(Meadow):
    def __init__(self, data, pops):
        def tensor(a, dtype=torch.float32):
            return torch.as_tensor(a.copy(), dtype=dtype, device="cuda")

        self.seeds = torch.arange(65536, device="cuda", dtype=torch.int32)
        self.nxt = rng_step(self.seeds)
        self.sine = tensor(np.asarray(data["sine"]))
        self.atan = tensor(np.asarray(data["atan"]), torch.int32)
        self.frames = tensor(pops["frame"], torch.int32)
        self.offsets = tensor(pops["offset"], torch.int32)
        self.valid = (self.frames > 0).repeat_interleave(5, dim=1)
        xyz = pops["xyz"].copy()
        xyz[pops["frame"] == 0] = xyz[0, 0]
        self.xyz = tensor(xyz).repeat_interleave(5, dim=1)
        # Tile the dry meadow to reuse height and acceleration at each
        # integer XZ. All parents are above this single layer of ground.
        lo = xyz.min((0, 1)).astype(int) - 21
        hi = xyz.max((0, 1)).astype(int) + 21
        self.x0, _, self.z0 = map(int, lo)
        tiles = []
        for x in range(self.x0, hi[0]+1, 129):
            tiles.append(np.concatenate([
                floor_patch(data["floors"], (x+64, hi[1], z+64), 64)
                for z in range(self.z0, hi[2]+1, 129)], axis=1))
        self.patch = tensor(np.concatenate(tiles))

    def floor(self, x, z, vx, vz):
        return self.patch[(x+vx).int()-self.x0, (z+vz).int()-self.z0].unbind(-1)

    def predict(self, rng):
        # Bursts precede snow, so advance from the previous frame boundary.
        before = torch.cat((self.seeds[:, None], rng), 1)
        states = before.gather(1, (self.frames-1).clamp_min(0).long())
        states = pop_seeds(states, self.offsets, self.nxt, bits=8)
        live, vx, vz = self.spawn(states)
        projected = live[..., :3:2] + 19*torch.stack((vx, vz), -1)
        valid = self.valid[..., None]
        center = (projected*valid).sum(1, keepdim=True)/valid.sum(1, keepdim=True)
        r2 = (projected-center).square().sum(-1).masked_fill(~self.valid, torch.inf)
        score = r2.topk(78, largest=False).values.mean(1).sqrt()
        return live, score


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("directory", type=Path)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("--top", type=int, default=50)
    args = parser.parse_args()
    assert 1 <= args.top <= 65536
    data = json.loads(args.reference.read_text())
    verify(data["rows"])
    frames, pops = schedules(args.directory)
    active = pops["frame"] > 0
    at = np.maximum(pops["frame"].astype(int)-1, 0)
    pre = np.take_along_axis(frames[:, :, 0], at, axis=1)
    assert np.all((pops["offset"] + 15 <= pre) | ~active)
    assert 0 <= pops["offset"].min() <= pops["offset"].max() < 256
    snow = Snow(data["rows"][628], frames[:, :, :5], np.arange(65536))
    meadow = DynamicMeadow(data, pops)
    for _ in range(3):
        torch.cuda.synchronize()
        start = time.perf_counter()
        rng = snow.run()
        torch.cuda.synchronize()
        mid = time.perf_counter()
        live, score = meadow.predict(rng)
        order = score.argsort(stable=True).cpu().tolist()
        print(f"snow {(mid-start)*1000:.2f} ms, combined {(time.perf_counter()-start)*1000:.2f} ms")
    np.testing.assert_array_equal(rng.cpu().numpy(), frames[:, :, 5])
    assert torch.isfinite(live).all() and torch.isfinite(score).all()
    print("RNG parity", rng.numel(), "baseline rank", order.index(0xbce3)+1, score[0xbce3].item())
    selected = list(dict.fromkeys(order[:args.top] + [0xbce3]))
    traced = Snow(data["rows"][628], frames[selected, :, :5], selected, trace=True)
    assert torch.equal(traced.run(), rng[selected])
    particles = traced.history.cpu().numpy()
    predictions = []
    for index, seed in enumerate(selected):
        coins = live[seed].reshape(-1, 5, 5).cpu().tolist()
        predictions.append(dict(seed=seed, particle_count=traced.n,
                                xyz_digest=hashlib.sha256(particles[index].tobytes()).hexdigest(),
                                score=score[seed].item(), rng=rng[seed].tolist(),
                                pops=[(int(f), c) for f, c in zip(pops[seed]["frame"], coins) if f]))
    print([(hex(p["seed"]), p["score"], len(p["pops"])) for p in predictions[:5]])
    args.predictions.write_text(json.dumps(predictions))


if __name__ == "__main__":
    main()
