"""Exact stick inversion with stable enumeration and first-match tie breaking."""
import bisect
import math
import struct
from functools import cached_property
from typing import Any, Dict, List, Optional, Tuple

ARCTAN_TABLE = {"us": 0x7B9890, "jp": 0x7B76D0}


def _s16(v: int) -> int:
    v &= 0xFFFF
    return v - 0x10000 if v >= 0x8000 else v


def _angle_diff(a: int, b: int) -> int:
    return _s16(a - b)


def _raw_stick_adjusted(sx: int, sy: int) -> Tuple[int, int]:
    """Exact SM64 `adjust_analog_stick` deadzone adjustment."""
    ax = sx + 6 if sx <= -8 else (sx - 6 if sx >= 8 else 0)
    ay = sy + 6 if sy <= -8 else (sy - 6 if sy >= 8 else 0)
    return ax, ay


def _raw_stick_imag(p: Any) -> float:
    """Exact unscaled SM64 stick intendedMag (0..32) before action-specific scaling."""
    ax, ay = _raw_stick_adjusted(int(p.stick_x), int(p.stick_y))
    if ax == 0 and ay == 0:
        return 0.0
    mag = min(64.0, math.hypot(ax, ay))
    return ((mag / 64.0) ** 2) * 32.0


class ExactStickInverter:
    """Bit-exact inverse of SM64's `adjust_analog_stick` + `atan2s(-ay, ax)`."""

    def __init__(self, g: Any, rom: str = "us") -> None:
        atan_addr = ARCTAN_TABLE[rom]
        raw_atan = bytes(g.read_memory(atan_addr, 1025 * 2))
        self.atan_tbl = struct.unpack("<1025H", raw_atan)
        full_by_yaw: Dict[int, Tuple[int, int, float]] = {}
        partial_by_mag: Dict[int, List[Tuple[int, float, int, int]]] = {}

        for sx in range(-128, 128):
            for sy in range(-128, 128):
                ax, ay = _raw_stick_adjusted(sx, sy)
                if ax == 0 and ay == 0:
                    continue
                mag = math.hypot(ax, ay)
                yaw = self.atan2s(-ay, ax)
                if mag >= 64.0:
                    prev = full_by_yaw.get(yaw)
                    score = abs(mag - 104.0)
                    if prev is None or score < prev[2]:
                        full_by_yaw[yaw] = (sx, sy, score)
                else:
                    imag = ((mag / 64.0) ** 2) * 32.0
                    mb = int(round(imag * 4.0))
                    partial_by_mag.setdefault(mb, []).append((yaw, imag, sx, sy))

        self.full_yaws = sorted(full_by_yaw.keys())
        self.full_sticks = [(full_by_yaw[y][0], full_by_yaw[y][1]) for y in self.full_yaws]
        self.partial_by_mag = partial_by_mag

    @cached_property
    def all_intents(self):
        # Full (rel_yaw, imag, sx, sy) table of every distinct-intent integer stick for
        # sub-quantum forwardVel / sideways-speed matching (`intent_candidates`).
        seen: Dict[Tuple[int, int], Tuple[int, float, int, int]] = {}
        for sx in range(-128, 128):
            for sy in range(-128, 128):
                ax, ay = _raw_stick_adjusted(sx, sy)
                if ax == 0 and ay == 0:
                    continue
                mag = min(64.0, math.hypot(ax, ay))
                imag = ((mag / 64.0) ** 2) * 32.0
                yaw = self.atan2s(-ay, ax)
                key = (yaw, int(round(imag * 65536.0)))
                if key not in seen:
                    seen[key] = (yaw, imag, sx, sy)
        return list(seen.values())

    @cached_property
    def by_yaw(self):
        by_yaw: Dict[int, List[Tuple[float, int, int]]] = {}
        for yaw, imag, sx, sy in self.all_intents:
            by_yaw.setdefault(yaw, []).append((imag, sx, sy))
        return by_yaw

    @cached_property
    def yaw_keys(self):
        return sorted(self.by_yaw)

    def yaw_candidates(self, target_wyaw: int, target_imag: float, cur_cam_yaw: int, k: int = 12, nbr: int = 2) -> List[Tuple[int, int]]:
        """Sticks whose world intendedYaw (under `cur_cam_yaw`) equals `target_wyaw` exactly (or the
        `nbr` nearest atan2 quanta on each side), best-`k` by |imag - target_imag| per yaw. Exact
        intendedYaw is what PU/high-speed walking needs (faceYaw error of 3u breaks a PU walk)."""
        rel = _s16(target_wyaw - cur_cam_yaw)
        arr = self.yaw_keys
        n = len(arr)
        i = bisect.bisect_left(arr, rel)
        idxs = sorted({(i + d) % n for d in range(-nbr, nbr + 1)}, key=lambda j: abs(_angle_diff(arr[j], rel)))
        out: List[Tuple[int, int]] = []
        for j in idxs:
            lst = sorted(self.by_yaw[arr[j]], key=lambda t: abs(t[0] - target_imag))
            out.extend((sx, sy) for _, sx, sy in lst[:k])
        return out

    def intent_candidates(self, ref_rel_wyaw: int, ref_imag: float, fyaw: int, cur_cam_yaw: int, k: int = 24) -> List[Tuple[int, int]]:
        """Top-`k` sticks (under `cur_cam_yaw`) whose (imag*cos(dYaw), imag*sin(dYaw)) w.r.t. Mario's
        faceYaw best reproduce the reference intent's forward/sideways components (SM64 coss/sins
        4096-entry quantization). Used for exact BLJ / air / slide forwardVel matching."""
        def cs(d: int) -> Tuple[float, float]:
            a = ((d & 0xFFFF) >> 4) * (2.0 * math.pi / 4096.0)
            return math.cos(a), math.sin(a)
        rc, rs = cs(ref_rel_wyaw - fyaw)
        tf = ref_imag * rc
        ts = ref_imag * rs
        scored = []
        for yaw, imag, sx, sy in self.all_intents:
            c, sn = cs(yaw + cur_cam_yaw - fyaw)
            scored.append((abs(imag * c - tf) * 8.0 + abs(imag * sn - ts), sx, sy))
        scored.sort()
        return [(sx, sy) for _, sx, sy in scored[:k]]

    def _atan2_lookup(self, y: float, x: float) -> int:
        if x == 0.0:
            return self.atan_tbl[0]
        idx = int(y / x * 1024.0 + 0.5)
        return self.atan_tbl[0 if idx < 0 else (1024 if idx > 1024 else idx)]

    def atan2s(self, y: float, x: float) -> int:
        if x >= 0.0:
            if y >= 0.0:
                r = self._atan2_lookup(x, y) if y >= x else (0x4000 - self._atan2_lookup(y, x))
            else:
                ny = -y
                r = (0x4000 + self._atan2_lookup(ny, x)) if ny < x else (0x8000 - self._atan2_lookup(x, ny))
        else:
            nx = -x
            if y < 0.0:
                ny = -y
                r = (0x8000 + self._atan2_lookup(nx, ny)) if ny >= nx else (0xC000 - self._atan2_lookup(ny, nx))
            else:
                r = (0xC000 + self._atan2_lookup(y, nx)) if y < nx else (0x10000 - self._atan2_lookup(nx, y))
        return _s16(r)

    def _best_full(self, rel: int) -> Tuple[int, int]:
        arr = self.full_yaws
        n = len(arr)
        i = bisect.bisect_left(arr, rel)
        cands = [i % n, (i - 1) % n, (i + 1) % n]
        best_idx = min(cands, key=lambda idx: abs(_angle_diff(arr[idx], rel)))
        return self.full_sticks[best_idx]

    def invert(self, target_wyaw: int, target_imag: float, cur_cam_yaw: int) -> Tuple[int, int]:
        if target_imag <= 1e-6:
            return 0, 0
        rel = _s16(target_wyaw - cur_cam_yaw)
        if target_imag >= 31.999:
            return self._best_full(rel)
        mb = int(round(target_imag * 4.0))
        best: Optional[Tuple[int, int]] = None
        best_cost = 1e18
        for dm in (0, -1, 1, -2, 2, -3, 3):
            bucket = self.partial_by_mag.get(mb + dm)
            if not bucket:
                continue
            for yaw, imag, sx, sy in bucket:
                cost = abs(imag - target_imag) * 400.0 + abs(_angle_diff(yaw, rel))
                if cost < best_cost:
                    best_cost = cost
                    best = (sx, sy)
        return best if best is not None else self._best_full(rel)
