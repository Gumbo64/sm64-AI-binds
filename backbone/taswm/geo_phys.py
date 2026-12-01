"""Fast GPU differentiable collision queries (with 5-point local terrain/slope/ledge probe)
and NaN-free SM64 quarter-step + slide physics for HyperMarioWM."""
import numpy as np
import torch

CELL = 256.0
LO = -8192.0
NC = 64
WALL_R = 150.0
NW = 2

SLIDE_ACTIONS = (
    0x00840452, 0x008C0453, 0x00840454, 0x008C0455,
    0x00880456, 0x04808459, 0x0080045A,
)
NOT_SLIP = (0x15, 0x37, 0x7A)
SLIP = (0x14, 0x2A, 0x35, 0x79)
VERY_SLIP = (0x13, 0x2E, 0x36, 0x73, 0x74, 0x75, 0x78)


class ZoneGeo:
    def __init__(self, tris: np.ndarray, device):
        self.device = device
        t = torch.tensor(tris, dtype=torch.float32, device=device)
        v = t[:, :9].view(-1, 3, 3)
        n = t[:, 9:12]
        d = -(n * v[:, 0]).sum(-1)
        self.kind = t[:, 12].long()
        lst = t[:, 13].long()
        self.v, self.n, self.d = v, n, d
        self.ymin = v[:, :, 1].min(1).values
        self.ymax = v[:, :, 1].max(1).values
        self.tables = {}
        for li, pad in ((0, 0.0), (1, 0.0), (2, WALL_R)):
            idx = torch.nonzero(lst == li).squeeze(1)
            self.tables[li] = self._grid(idx, pad)

    def _grid(self, idx, pad):
        if len(idx) == 0:
            return torch.full((NC * NC, 1), -1, dtype=torch.long, device=self.device)
        v = self.v[idx].cpu().numpy()
        lo = np.floor((v[:, :, [0, 2]].min(1) - pad - LO) / CELL).astype(int).clip(0, NC - 1)
        hi = np.floor((v[:, :, [0, 2]].max(1) + pad - LO) / CELL).astype(int).clip(0, NC - 1)
        cells = [[] for _ in range(NC * NC)]
        for k in range(len(idx)):
            for cx in range(lo[k, 0], hi[k, 0] + 1):
                for cz in range(lo[k, 1], hi[k, 1] + 1):
                    cells[cx * NC + cz].append(int(idx[k]))
        K = max(1, max(len(c) for c in cells))
        tab = np.full((NC * NC, K), -1, np.int64)
        for c, l in enumerate(cells):
            tab[c, : len(l)] = l
        return torch.tensor(tab, device=self.device)


class FastGeo:
    """Merged multi-zone static triangle tables on GPU with batched center + 5-point local probe."""

    def __init__(self, zone_tris: dict, device, zones=None):
        keys = sorted(k for k in zone_tris if zones is None or k in zones)
        self.keys = keys
        zg = [ZoneGeo(zone_tris[k], device) for k in keys]
        off = np.cumsum([0] + [len(z.v) for z in zg])
        self.v = torch.cat([z.v for z in zg])
        self.n = torch.cat([z.n for z in zg])
        self.d = torch.cat([z.d for z in zg])
        self.kind = torch.cat([z.kind for z in zg])
        self.ymin = torch.cat([z.ymin for z in zg])
        self.ymax = torch.cat([z.ymax for z in zg])
        self.tables = {}
        for li in (0, 1, 2):
            K = max(z.tables[li].shape[1] for z in zg)
            tab = torch.full((len(zg) + 1, NC * NC, K), -1, dtype=torch.long, device=device)
            for zi, z in enumerate(zg):
                t = z.tables[li]
                tab[zi, :, : t.shape[1]] = torch.where(t >= 0, t + int(off[zi]), t)
            self.tables[li] = tab
        lut = torch.full((1024,), len(zg), dtype=torch.long, device=device)
        for zi, k in enumerate(keys):
            lut[k[0] * 16 + k[1]] = zi
        self.lut = lut
        self.device = device

    def _cand(self, li, p, zi):
        cx = ((p[:, 0] - LO) / CELL).floor().long().clamp(0, NC - 1)
        cz = ((p[:, 2] - LO) / CELL).floor().long().clamp(0, NC - 1)
        c = self.tables[li][zi, cx * NC + cz]
        return c, c >= 0

    def _inside_xz(self, ti, p):
        v = self.v[ti.clamp(min=0)]
        x, z = p[:, None, 0], p[:, None, 2]
        s0 = (v[..., 1, 0] - v[..., 0, 0]) * (z - v[..., 0, 2]) - (v[..., 1, 2] - v[..., 0, 2]) * (x - v[..., 0, 0])
        s1 = (v[..., 2, 0] - v[..., 1, 0]) * (z - v[..., 1, 2]) - (v[..., 2, 2] - v[..., 1, 2]) * (x - v[..., 1, 0])
        s2 = (v[..., 0, 0] - v[..., 2, 0]) * (z - v[..., 2, 2]) - (v[..., 0, 2] - v[..., 2, 2]) * (x - v[..., 2, 0])
        pos_in = (s0 >= -1e-3) & (s1 >= -1e-3) & (s2 >= -1e-3)
        neg_in = (s0 <= 1e-3) & (s1 <= 1e-3) & (s2 <= 1e-3)
        return pos_in | neg_in

    def _plane_h(self, ti, p):
        n, d = self.n[ti.clamp(min=0)], self.d[ti.clamp(min=0)]
        ny = torch.where(n[..., 1].abs() < 1e-4, torch.full_like(n[..., 1], 1e-4), n[..., 1])
        return -(n[..., 0] * p[:, None, 0] + n[..., 2] * p[:, None, 2] + d) / ny

    def query_floor(self, p, zone_keys):
        """Lightweight floor-only query (used for 4 directional probe points)."""
        zi = self.lut[zone_keys.clamp(0, 1023)]
        y = p[:, 1]
        ti, ok = self._cand(0, p, zi)
        h = self._plane_h(ti, p)
        good = ok & self._inside_xz(ti, p) & (h <= y[:, None] + 78.0)
        hm = torch.where(good, h, torch.full_like(h, -1e5))
        best = hm.argmax(1)
        fh = hm.gather(1, best[:, None]).squeeze(1)
        has_floor = fh > -1e4
        ft = ti.gather(1, best[:, None]).squeeze(1).clamp(min=0)
        floor_dy = torch.where(has_floor, fh - y, torch.full_like(y, -2000.0))
        floor_n = torch.where(has_floor[:, None], self.n[ft], torch.zeros(p.shape[0], 3, device=p.device))
        return floor_dy, floor_n, has_floor

    def query(self, p, zone_keys):
        """Full center query: floor, ceil, nearest 2 walls."""
        zi = self.lut[zone_keys.clamp(0, 1023)]
        B = p.shape[0]
        y = p[:, 1]
        # floor
        ti, ok = self._cand(0, p, zi)
        h = self._plane_h(ti, p)
        good = ok & self._inside_xz(ti, p) & (h <= y[:, None] + 78.0)
        hm = torch.where(good, h, torch.full_like(h, -1e5))
        best = hm.argmax(1)
        fh = hm.gather(1, best[:, None]).squeeze(1)
        has_floor = fh > -1e4
        ft = ti.gather(1, best[:, None]).squeeze(1).clamp(min=0)
        floor_dy = torch.where(has_floor, fh - y, torch.full_like(y, -2000.0))
        floor_n = torch.where(has_floor[:, None], self.n[ft], torch.zeros(B, 3, device=p.device))
        floor_kind = torch.where(has_floor, self.kind[ft], torch.full_like(ft, -1))
        # ceiling
        ti, ok = self._cand(1, p, zi)
        h = self._plane_h(ti, p)
        yref = torch.where(has_floor, fh, y).detach()
        good = ok & self._inside_xz(ti, p) & (h >= yref[:, None] + 2.0)
        hm = torch.where(good, h, torch.full_like(h, 1e5))
        ch = hm.min(1).values
        ceil_dy = torch.where(ch < 1e4, ch - y, torch.full_like(y, 2000.0))
        # walls
        ti, ok = self._cand(2, p, zi)
        t = ti.clamp(min=0)
        n, d = self.n[t], self.d[t]
        dist = (n * p[:, None, :]).sum(-1) + d
        yspan = (self.ymin[t] <= y[:, None] + 60.0) & (self.ymax[t] >= y[:, None] + 30.0)
        v = self.v[t]
        tang = torch.stack([-n[..., 2], n[..., 0]], -1)
        tang = tang / tang.norm(dim=-1, keepdim=True).clamp(min=1e-4)
        proj_v = (v[..., [0, 2]] * tang[..., None, :]).sum(-1)
        proj_p = (p[:, None, [0, 2]] * tang).sum(-1)
        inside = (proj_p >= proj_v.min(-1).values - 50) & (proj_p <= proj_v.max(-1).values + 50)
        good = ok & yspan & inside & (dist.abs() < WALL_R) & (n[..., 1].abs() < 0.1)
        score = torch.where(good, dist.abs(), torch.full_like(dist, 1e5))
        k = min(NW, score.shape[1])
        sel = score.topk(k, dim=1, largest=False).indices
        wd = dist.gather(1, sel)
        wm = score.gather(1, sel) < 1e4
        wn = n.gather(1, sel[..., None].expand(-1, -1, 3))
        walls = torch.stack([
            torch.where(wm, wd, torch.full_like(wd, WALL_R)) / WALL_R,
            torch.where(wm, wn[..., 0], 0 * wd),
            torch.where(wm, wn[..., 2], 0 * wd),
        ], -1)
        if k < NW:
            walls = torch.cat([walls, torch.zeros(B, NW - k, 3, device=p.device)], 1)
            wm = torch.cat([wm, torch.zeros(B, NW - k, dtype=torch.bool, device=p.device)], 1)
        return dict(
            floor_dy=floor_dy, floor_n=floor_n, floor_kind=floor_kind,
            has_floor=has_floor, ceil_dy=ceil_dy, walls=walls, wall_mask=wm,
        )

    def query_with_probes(self, p, sin_yaw, cos_yaw, zone_keys, dist: float = 80.0):
        """Center full query + 4 directional floor probes (+fwd, -back, +right, -left)
        giving immediate slope/stair/cliff/ledge visibility for BLJ & steep-slope superjumps."""
        g = self.query(p, zone_keys)
        B = p.shape[0]
        # SM64 yaw: +sin(yaw) is +X, +cos(yaw) is +Z
        fx, fz = sin_yaw * dist, cos_yaw * dist
        rx, rz = cos_yaw * dist, -sin_yaw * dist
        zeros = torch.zeros_like(fx)
        offs = torch.stack([
            torch.stack([fx, zeros, fz], -1),
            torch.stack([-fx, zeros, -fz], -1),
            torch.stack([rx, zeros, rz], -1),
            torch.stack([-rx, zeros, -rz], -1),
        ], 1)  # [B, 4, 3]
        pts = (p[:, None, :] + offs).reshape(B * 4, 3)
        zk4 = zone_keys[:, None].expand(B, 4).reshape(B * 4)
        pdy, pn, phas = self.query_floor(pts, zk4)
        g["probe_dy"] = pdy.view(B, 4)
        g["probe_ny"] = pn[:, 1].view(B, 4)
        g["probe_has"] = phas.view(B, 4)
        return g


class FastPhys:
    """NaN-free differentiable SM64 quarter-step physics."""

    def __init__(self, geo: FastGeo):
        self.g = geo
        v = geo.v
        self.lowY = v[:, :, 1].min(1).values - 5.0
        self.upY = v[:, :, 1].max(1).values + 5.0
        self.xproj = (geo.n[:, 0] < -0.707) | (geo.n[:, 0] > 0.707)

    def resolve_walls(self, p, zi, offsetY, radius):
        g = self.g
        ti, ok = g._cand(2, p, zi)
        t = ti.clamp(min=0)
        n, d = g.n[t], g.d[t]
        x, z = p[:, None, 0], p[:, None, 2]
        y = p[:, None, 1] + offsetY
        inY = (y >= self.lowY[t]) & (y <= self.upY[t])
        off = n[..., 0] * x + n[..., 1] * y + n[..., 2] * z + d
        inR = (off >= -radius) & (off <= radius)
        vx = g.v[t]
        xp = self.xproj[t]
        w = torch.where(xp[..., None], -vx[..., 2], vx[..., 0])
        yy = vx[..., 1]
        sgn_pos = torch.where(xp, n[..., 0] > 0, n[..., 2] > 0)
        pv = torch.where(xp, -z, x)
        e1 = (yy[..., 0] - y) * (w[..., 1] - w[..., 0]) - (w[..., 0] - pv) * (yy[..., 1] - yy[..., 0])
        e2 = (yy[..., 1] - y) * (w[..., 2] - w[..., 1]) - (w[..., 1] - pv) * (yy[..., 2] - yy[..., 1])
        e3 = (yy[..., 2] - y) * (w[..., 0] - w[..., 2]) - (w[..., 2] - pv) * (yy[..., 0] - yy[..., 2])
        inside = torch.where(sgn_pos, (e1 <= 0) & (e2 <= 0) & (e3 <= 0), (e1 >= 0) & (e2 >= 0) & (e3 >= 0))
        hit = ok & inY & inR & inside & (g.kind[t] != 0x72)
        push = (radius - off) * hit
        dx = (n[..., 0] * push).sum(1)
        dz = (n[..., 2] * push).sum(1)
        q = torch.stack([p[:, 0] + dx, p[:, 1], p[:, 2] + dz], -1)
        return q, hit.any(1)

    def _floor_ceil(self, p, zi):
        g = self.g
        y = p[:, 1]
        ti, ok = g._cand(0, p, zi)
        h = g._plane_h(ti, p)
        good = ok & g._inside_xz(ti, p) & (h <= y[:, None] + 78.0)
        hm = torch.where(good, h, torch.full_like(h, -1e5))
        best = hm.argmax(1)
        fh = hm.gather(1, best[:, None]).squeeze(1)
        hasf = fh > -1e4
        ft = ti.gather(1, best[:, None]).squeeze(1).clamp(min=0)
        fn = torch.where(hasf[:, None], g.n[ft], torch.zeros(p.shape[0], 3, device=p.device))
        ti, ok = g._cand(1, p, zi)
        h = g._plane_h(ti, p)
        yref = torch.where(hasf, fh, y).detach()
        good = ok & g._inside_xz(ti, p) & (h >= yref[:, None] + 2.0)
        hm = torch.where(good, h, torch.full_like(h, 1e5))
        ch = hm.min(1).values
        ch = torch.where(ch < 1e4, ch, y + 2000.0)
        return fh, hasf, fn, ch

    def ground_step(self, pos, vel, floor_ny, zone_keys):
        zi = self.g.lut[zone_keys.clamp(0, 1023)]
        active = torch.ones(pos.shape[0], dtype=torch.bool, device=pos.device)
        left = torch.zeros_like(active)
        for _ in range(4):
            ip = torch.stack([pos[:, 0] + floor_ny * vel[:, 0] * 0.25, pos[:, 1], pos[:, 2] + floor_ny * vel[:, 2] * 0.25], -1)
            np_, _ = self.resolve_walls(ip, zi, 30.0, 24.0)
            np_, _ = self.resolve_walls(np_, zi, 60.0, 50.0)
            fh, hasf, fn, ch = self._floor_ceil(np_, zi)
            stop = ~hasf
            leave = hasf & (np_[:, 1] > fh + 100.0)
            stop = stop | (leave & (np_[:, 1] + 160.0 >= ch)) | (~leave & hasf & (fh + 160.0 >= ch))
            leave = leave & ~stop
            snapped = torch.stack([np_[:, 0], fh, np_[:, 2]], -1)
            new = torch.where(leave[:, None], np_, snapped)
            upd = active & ~stop
            pos = torch.where(upd[:, None], new, pos)
            floor_ny = torch.where(upd & ~leave, fn[:, 1].clamp(min=0.01), floor_ny)
            left = left | (upd & leave)
            active = active & ~stop & ~leave
        return pos, left

    def air_step(self, pos, vel, floor_h, zone_keys):
        zi = self.g.lut[zone_keys.clamp(0, 1023)]
        active = torch.ones(pos.shape[0], dtype=torch.bool, device=pos.device)
        landed = torch.zeros_like(active)
        vy = vel[:, 1].clone()
        for _ in range(4):
            ip = pos + torch.stack([vel[:, 0], vy, vel[:, 2]], -1) * 0.25
            np_, _ = self.resolve_walls(ip, zi, 150.0, 50.0)
            np_, _ = self.resolve_walls(np_, zi, 30.0, 50.0)
            fh, hasf, _, ch = self._floor_ceil(np_, zi)
            oob_land = ~hasf & (np_[:, 1] <= floor_h)
            oob_wall = ~hasf & ~oob_land
            land = hasf & (np_[:, 1] <= fh)
            land_move = land & (ch - fh > 160.0)
            ceil_hit = hasf & ~land & (np_[:, 1] + 160.0 > ch)
            ceil_up = ceil_hit & (vy >= 0)
            ceil_down_land = ceil_hit & ~ceil_up & (np_[:, 1] <= floor_h)
            ceil_down = ceil_hit & ~ceil_up & ~ceil_down_land
            normal = hasf & ~land & ~ceil_hit
            new = pos.clone()
            new = torch.where(normal[:, None], np_, new)
            new = torch.where(land_move[:, None], torch.stack([np_[:, 0], fh, np_[:, 2]], -1), new)
            new = torch.where((land & ~land_move)[:, None], torch.stack([pos[:, 0], fh, pos[:, 2]], -1), new)
            new = torch.where(oob_land[:, None], torch.stack([pos[:, 0], floor_h, pos[:, 2]], -1), new)
            new = torch.where((oob_wall | ceil_down)[:, None], torch.stack([pos[:, 0], np_[:, 1], pos[:, 2]], -1), new)
            new = torch.where(ceil_down_land[:, None], torch.stack([pos[:, 0], floor_h, pos[:, 2]], -1), new)
            pos = torch.where(active[:, None], new, pos)
            floor_h = torch.where(active & (normal | land_move), fh, floor_h)
            vy = torch.where(active & ceil_up, torch.zeros_like(vy), vy)
            stop = land | oob_land | ceil_down_land
            landed = landed | (active & stop)
            active = active & ~stop
        return pos, landed


def floor_class(kind):
    c = torch.zeros_like(kind)
    for v in NOT_SLIP:
        c = torch.where(kind == v, torch.ones_like(c), c)
    for v in SLIP:
        c = torch.where(kind == v, torch.full_like(c, 2), c)
    for v in VERY_SLIP:
        c = torch.where(kind == v, torch.full_like(c, 3), c)
    return c


def update_sliding(svx, svz, fwd_vel, int_mag, int_yaw, floor_n, kind):
    """NaN-free differentiable SM64 slide velocity update."""
    slide_yaw = torch.atan2(svx, svz + torch.where((svx == 0) & (svz == 0), torch.full_like(svz, 1e-6), torch.zeros_like(svz)))
    dyaw = int_yaw - slide_yaw
    forward, side = torch.cos(dyaw), torch.sin(dyaw)
    forward = torch.where((forward < 0) & (fwd_vel >= 0), forward * (0.5 + 0.5 * fwd_vel.clamp(-200, 200) / 100.0), forward)
    c = floor_class(kind)
    accel = torch.where(c == 3, 10.0, torch.where(c == 2, 8.0, torch.where(c == 1, 5.0, 7.0)))
    base = torch.where(c == 3, 0.98, torch.where(c == 2, 0.96, 0.92))
    loss = int_mag / 32.0 * forward * 0.02 + base
    old = torch.sqrt(svx ** 2 + svz ** 2 + 1e-12)
    svx = svx + svz * (int_mag / 32.0) * side * 0.05
    svz = svz - svx * (int_mag / 32.0) * side * 0.05
    new = torch.sqrt(svx ** 2 + svz ** 2 + 1e-12)
    ok = (old > 1e-4) & (new > 1e-4)
    scale = torch.where(ok, old / new.clamp(min=1e-4), torch.ones_like(old))
    svx, svz = svx * scale, svz * scale
    svx = (svx + accel * floor_n[:, 0]) * loss
    svz = (svz + accel * floor_n[:, 2]) * loss
    return svx, svz
