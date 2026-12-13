"""Triton SL normal snow, one independent timeline per warp."""
import numpy as np
import torch
import triton
import triton.language as tl

if __package__:
    from .state_hash import RNG_NEXT
else:
    from state_hash import RNG_NEXT


@triton.jit
def _snow(initial, last, frames, seeds, jumps, rng, history,
          F: tl.constexpr, N: tl.constexpr, B: tl.constexpr,
          STRIDE: tl.constexpr, TRACE: tl.constexpr):
    row = tl.program_id(0)
    i = tl.arange(0, B)
    x = tl.load(initial + 3*i, i < N, 0)
    y = tl.load(initial + 3*i+1, i < N, 0)
    z = tl.load(initial + 3*i+2, i < N, 0)
    px = tl.load(last)
    py = tl.load(last+1)
    pz = tl.load(last+2)
    seed = tl.load(seeds + row)
    for f in range(F):
        ptr = frames + (row*F+f)*5
        pre = tl.load(ptr)
        cx = tl.load(ptr+1)
        cy = tl.load(ptr+2)
        cz = tl.load(ptr+3)
        count = tl.load(ptr+4)
        dx = cx-px
        dy = cy-py
        dz = cz-pz
        active = i < count
        dead = active & (((x-cx)*(x-cx)+(z-cz)*(z-cz) > 90000) |
                         (y < cy-201) | (y > cy+201))
        # Inclusive prefix minus this lane's death gives prior respawns.
        extra = tl.cumsum(dead.to(tl.int32), 0)
        offset = pre + 2*i + extra - dead.to(tl.int32)
        table = jumps + seed*STRIDE
        a = tl.load(table + offset+1, active, 0).to(tl.float32)
        b = tl.load(table + offset+2, active, 0).to(tl.float32)
        c = tl.load(table + offset+3, dead, 0).to(tl.float32)
        seed = tl.load(table + pre + count*2 + tl.sum(dead.to(tl.int32), 0)).to(tl.int32)
        tl.store(rng + row*F+f, seed)
        # Signed integer quotients truncate towards zero as in C.
        nx = tl.where(dead, (a*(400./65536)-200.+cx)+2*dx,
                      x + ((a*(2./65536)-1.) + (dx*5)//6))
        nz = tl.where(dead, (b*(400./65536)-200.+cz)+2*dz,
                      z + ((b*(2./65536)-1.) + (dz*5)//6))
        ny = tl.where(dead, c*(200./65536)+cy, y-2+(dy*4)//5)
        x = tl.where(active, nx.to(tl.int32), x)
        y = tl.where(active, ny.to(tl.int32), y)
        z = tl.where(active, nz.to(tl.int32), z)
        px = cx
        py = cy
        pz = cz
        if TRACE:
            dest = history + ((row*F+f)*N+i)*3
            tl.store(dest, x, i < N)
            tl.store(dest+1, y, i < N)
            tl.store(dest+2, z, i < N)


class Snow:
    def __init__(self, initial, frames, seeds, trace=False):
        """frames[row, tick] = pre, cx, cy, cz, count. No post-snow calls."""
        def tensor(a):
            return torch.as_tensor(a, dtype=torch.int32, device="cuda").contiguous()

        self.rows, self.f, width = frames.shape
        assert width == 5 and len(seeds) == self.rows and initial["mode"] == 1
        self.n = int(frames[..., 4].max())
        assert 0 < self.n <= len(initial["particles"])
        assert frames[..., 0].min() >= 0 and frames[..., 4].min() >= 0
        # Bound the SL domain where s16 movement terms cannot wrap.
        assert np.abs(frames[..., 1:4]).max() < 8192
        assert max(map(abs, initial["last"])) < 8192
        assert min(seeds) >= 0 and max(seeds) < 65536
        stride = int((frames[..., 0]+3*frames[..., 4]).max())+1
        lut = np.empty((stride, 65536), np.uint16)
        lut[0] = np.arange(65536)
        for i in range(1, stride):
            lut[i] = RNG_NEXT[lut[i-1]]
        self.jumps = torch.from_numpy(lut.T.copy()).cuda()
        self.inputs = tensor(initial["particles"]), tensor(initial["last"]), tensor(frames), tensor(seeds)
        self.rng = torch.empty((self.rows, self.f), dtype=torch.int32, device="cuda")
        self.history = self.rng.new_empty((self.rows, self.f, self.n, 3)) if trace else None

    def run(self):
        _snow[(self.rows,)](*self.inputs, self.jumps, self.rng, self.history,
                           self.f, self.n, triton.next_power_of_2(self.n),
                           self.jumps.shape[1], self.history is not None,
                           num_warps=1, enable_fp_fusion=False)
        return self.rng


def verify(rows):
    for start, end in [(0, 628), (628, 741)]:
        reference = rows[start+1:end+1]
        frames = np.array([[r["pre"], *r["last"], r["count"]] for r in reference])
        model = Snow(rows[start], frames[None], [rows[start]["rng"]], trace=True)
        result = model.run()[0].cpu().numpy()
        np.testing.assert_array_equal(result, [r["rng"] for r in reference])
        np.testing.assert_array_equal(model.history[0].cpu().numpy(),
                                      [r["particles"][:model.n] for r in reference])
        print("GPU particle and RNG parity", start+101000, end+101000)
