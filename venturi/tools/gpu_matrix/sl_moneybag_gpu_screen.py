"""Replay-conditioned SL Moneybag screen. Generate input with sl_moneybag_trace.py.

Exact through object_step on the first tick in the dry SL meadow. Alternate
seeds reuse observed bag origins and consumption offsets. Snow, object AI,
pickups and later bounces are not simulated, so rankings are diagnostic.
"""
import argparse
import json
from pathlib import Path
import time

import numpy as np
import torch

if __package__:
    from .state_hash import RNG_NEXT, rng_distance
else:
    from state_hash import RNG_NEXT, rng_distance


def schedule(trace):
    """Locate each 15-draw burst using only the first coin's vertical kick."""
    offsets = []
    seed = trace["seed"]
    for pop in trace["pops"]:
        i = pop["frame"] - trace["start"]
        before, after = trace["rng"][i-1:i+1]
        second = round((pop["live"][0][3] - 17) * 65536 / 40)
        offset = rng_distance(seed, second) - 2
        assert rng_distance(seed, before) <= offset <= rng_distance(seed, after) - 15
        offsets.append(offset)
    return offsets


def floor_patch(floors, origin, radius=20):
    """Rasterize integer find_floor coordinates around a bag or meadow tile."""
    x, y, z = map(int, origin)
    dx, dz = np.mgrid[-radius:radius+1, -radius:radius+1]
    xx, zz = dx + x, dz + z
    patch = np.full((*xx.shape, 3), np.nan, np.float32)
    for vertices, plane in floors:
        v = np.array(vertices).reshape(3, 3)
        if (v[:, 0].min() > x+radius or v[:, 0].max() < x-radius or
                v[:, 2].min() > z+radius or v[:, 2].max() < z-radius):
            continue
        inside = np.isnan(patch[..., 0])
        for (a, _, b), (c, _, d) in zip(v, np.roll(v, -1, axis=0)):
            inside &= (b-zz)*(c-a) >= (a-xx)*(d-b)
        nx, ny, nz, oo = np.asarray(plane, np.float32)
        height = -(xx.astype(np.float32)*nx + nz*zz.astype(np.float32) + oo) / ny
        inside &= height <= y + 78
        # calc_new_obj_vel_and_pos_y, gravity 3 and friction 1
        ratio = (nx*nx + nz*nz)
        norm = nx*nx + ny*ny + nz*nz
        patch[inside, 0] = height[inside]
        for j, component in enumerate((nx, nz), 1):
            patch[inside, j] = component * ratio / norm * np.float32(6)
    assert np.isfinite(patch).all(), origin
    return patch


def rng_step(s):
    s = torch.where(s == 22026, 0, s)
    t = ((s & 255) << 8) ^ s
    a = ((t & 255) << 1) ^ (((t & 255) << 8) | (t >> 8))
    b = (a >> 1) ^ 0xff80
    return torch.where((a & 1) != 0, b ^ 0x8180, torch.where(b == 43605, 0, b ^ 0x1ff4))


def pop_seeds(seeds, offsets, nxt, bits=16):
    # Binary lifting works even for seeds outside the main 65114-cycle.
    state = seeds[:, None] if seeds.ndim == 1 else seeds
    jump = nxt
    for bit in range(bits):
        state = torch.where((offsets & (1 << bit)) != 0, jump[state], state)
        jump = jump[jump]
    return state


def draws(state, nxt):
    """One seed per bag immediately before the first random_float()."""
    burst = []
    for _ in range(15):
        state = nxt[state]
        burst.append(state)
    return torch.stack(burst, -1).reshape(len(state), -1, 3).unbind(-1)


def check_draws(device):
    """Compare all seeds, including short cycles, against the scalar CPU LUT."""
    seeds = torch.arange(65536, device=device, dtype=torch.int32)
    nxt = rng_step(seeds)
    offsets = [0, 1, 493, 12000]
    starts = pop_seeds(seeds, torch.tensor(offsets, device=device), nxt)
    actual = torch.stack(draws(starts, nxt), -1).reshape(65536, -1, 15).cpu().numpy()
    state = np.arange(65536, dtype=np.uint16)
    tick = 0
    for i, offset in enumerate(offsets):
        while tick < offset:
            state = RNG_NEXT[state]
            tick += 1
        coin = state
        for j in range(15):
            coin = RNG_NEXT[coin]
            np.testing.assert_array_equal(actual[:, i, j], coin)


def angle(x, z, atan):
    a, b = x.abs(), z.abs()
    index = (a.minimum(b) / a.maximum(b).clamp_min(1e-12) * 1024 + 0.5).long()
    yaw = torch.where(a <= b, atan[index], 16384 - atan[index])
    yaw = torch.where(z < 0, 32768 - yaw, yaw)
    return torch.where(x < 0, -yaw, yaw) & 65535


class Meadow:
    def __init__(self, data, trace, device):
        def tensor(a, dtype=torch.float32):
            return torch.as_tensor(a, dtype=dtype, device=device)

        self.seeds = torch.arange(65536, dtype=torch.int32, device=device)
        self.nxt = rng_step(self.seeds)
        np.testing.assert_array_equal(self.nxt.cpu().numpy(), RNG_NEXT)
        self.offsets = tensor(schedule(trace), torch.int32)
        origins = [p["origin"] for p in trace["pops"]]
        self.xyz = tensor(origins).repeat_interleave(5, dim=0)
        self.patch = tensor(np.stack([floor_patch(data["floors"], p) for p in origins]))
        self.bag = torch.arange(len(origins), device=device).repeat_interleave(5)
        self.sine = tensor(data["sine"])
        self.atan = tensor(data["atan"], torch.int32)

    def spawn(self, state):
        """Input [rows, bags], output [rows, bags*5, (X,Y,Z,VY,yaw)] and XZ velocities."""
        # obj_spawn_yellow_coins -> bhv_moving_yellow_coin_loop -> object_step
        speed, up, yaw = draws(state, self.nxt)
        speed = speed.float() * (20 / 65536)
        vy = up.float() * (40 / 65536) + 17
        x, y, z = self.xyz.unbind(-1)
        vx = speed * self.sine[yaw >> 4]
        vz = speed * self.sine[(yaw >> 4) + 1024]
        floor, ax, az = self.floor(x, z, vx, vz)
        y1 = (y + vy).maximum(floor)
        near = y1.int() < floor.int() + 37
        u, v = vx + ax, vz + az
        u = torch.where(u.abs() < 1e-6, 0., u)
        v = torch.where(v.abs() < 1e-6, 0., v)
        yaw = torch.where(near & ((u != 0) | (v != 0)), angle(u, v, self.atan), yaw)
        speed = torch.where(near, torch.sqrt(u*u + v*v), speed)
        vx = speed * self.sine[yaw >> 4]
        vz = speed * self.sine[(yaw >> 4) + 1024]
        return torch.stack((x + vx, y1, z + vz, vy, yaw), -1), vx, vz

    def floor(self, x, z, vx, vz):
        ix = (x + vx).int() - x.int() + 20
        iz = (z + vz).int() - z.int() + 20
        return self.patch[self.bag, ix, iz].unbind(-1)

    def direct_table(self):
        """Row s contains the newborns for RNG s at each independent bag."""
        return self.spawn(self.seeds[:, None].expand(-1, self.offsets.numel()))[0]

    def screen(self):
        states = pop_seeds(self.seeds, self.offsets, self.nxt)
        live, vx, vz = self.spawn(states)
        # Age-20 tangent projection. RMS distance to the cloud center for
        # the 78 closest coins (10 -> 88), plus RMS displacement from parents.
        x = live[..., 0] + 19 * vx
        z = live[..., 2] + 19 * vz
        radius2 = (x - x.mean(1, keepdim=True)).square() + (z - z.mean(1, keepdim=True)).square()
        nearest, ids = radius2.topk(78, largest=False)
        score = nearest.mean(1).sqrt()
        # Length through eight successive Z bands of the selected cloud.
        # Proxy for one northbound sweep, ignoring vertical reach and timing.
        sx = x.gather(1, ids)
        sz, order = z.gather(1, ids).sort(1)
        sx = sx.gather(1, order)
        centers = torch.stack([band.mean(1) for band in
                               torch.stack((sx, sz), -1).chunk(8, dim=1)], 1)
        tour = centers.diff(dim=1).norm(dim=-1).sum(1)
        scatter = ((vx.square() + vz.square()).mean(1).sqrt() * 20)
        return live, score, scatter, tour, score.argsort(stable=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("trace", type=Path)
    parser.add_argument("--device", default="cuda")
    parser.add_argument("--predictions", type=Path, help="save k42 top 50 for diagnostic WASM checks")
    parser.add_argument("--check-draws", action="store_true", help="run exhaustive CPU/GPU RNG checks")
    args = parser.parse_args()
    if args.check_draws:
        check_draws(args.device)
    data = json.loads(args.trace.read_text())
    for key in ("k42", "wr"):
        trace = data[key]
        meadow = Meadow(data, trace, args.device)
        seed = trace["seed"]
        expected = np.array([p["live"] for p in trace["pops"]], np.float32).reshape(-1, 5)
        # Independent table lookup with the actual pre-pop RNG at each bag.
        indices = []
        state = seed
        tick = 0
        for offset in schedule(trace):
            assert tick <= offset < 65536
            while tick < offset:
                state = int(RNG_NEXT[state])
                tick += 1
            indices.append(state)
        table = meadow.direct_table().reshape(65536, -1, 5, 5)
        sample = table[indices, list(range(len(indices)))].reshape(-1, 5).cpu().numpy()
        np.testing.assert_array_equal(sample.view(np.uint32), expected.view(np.uint32))
        del table
        start = time.perf_counter()
        live, score, scatter, tour, order = meadow.screen()
        ids = order.cpu().tolist()
        elapsed = time.perf_counter() - start
        actual = live[seed].cpu().numpy()
        np.testing.assert_array_equal(actual.view(np.uint32), expected.view(np.uint32))
        print(f"{key} {seed:#06x} parity {len(actual)} coins, {elapsed*1000:.2f} ms, "
              f"RMS78 {score[seed]:.3f}, scatter {scatter[seed]:.3f}, tour {tour[seed]:.3f}, rank {ids.index(seed)+1}")
        print("fixed schedule only:", " ".join(f"{s:04x}" for s in ids[:50]))
        if args.predictions and key == "k42":
            values = live[order[:50]].reshape(50, -1, 5, 5).cpu().tolist()
            args.predictions.write_text(json.dumps(dict(zip(ids[:50], values))))
        del live


if __name__ == "__main__":
    main()
