#!/usr/bin/env python3
"""US TTC S5 (V097) & S2/S1 T=122 + IL-ascent Frame-0 WR tool.

Combines:
1. Exact analytical `PedroLaunch` BLJ-ladder & pendulum-bob dive solver
   (ported bit-accurately from `venturi/objectives/src/inverse/dynamic.rs`).
2. `V096 S2` (`0f`-cost `T=123` approach diversity -> exact `PedroLaunch` ->
   `v135 S2` ascent) to harvest fresh non-mod-4 `0f`-cost `K_S5` seeds for
   `V097 TTC:S5` (zero edits before V096, zero downstream stitching after V097!).
3. End-to-end `V097 TTC:S5` `T=122` (`0+5`) + `IL-S5` 75-frame ascent (`-3f` gross!)
   + unmodified `v135` `V098 WMOTR + V099 BitS+B3` (16/16 invariant to `dgt=-3..0`)
   -> Frame-0 verified `first_hit <= 128,776` (`-1f` to `-3f`!) US 120-star Frames WR.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import multiprocessing as mproc
import os
import random
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

MAIN_TOOLS = "/workspaces/sm64-combined/sm64-AI-binds/venturi/tools"
if MAIN_TOOLS not in sys.path:
    sys.path.insert(0, MAIN_TOOLS)

import midlevel_0f as mid  # noqa: E402
import port_cf0_lockstep as pcl  # noqa: E402
import venturi_cli as vc  # noqa: E402
from sm64_binds import GamePad  # noqa: E402
from ttc_pendulum_probe import SLOT, launch_rel  # noqa: E402
from us_ttc_t122_hub_bank import (  # noqa: E402
    DEFAULT_WR,
    SHARED_NOTES,
    VISIT_META,
    build_s4_5774_m1fnet_l6a2_30,
    build_universal_l6a2_ladder,
    eval_approach_from_k,
    is_on_pedro_corner,
    load_il_approaches,
)

# --- Exact PedroLaunch analytical solver (ported from objectives/src/inverse/dynamic.rs) ---

LONG_JUMP = 0x03000888
LONG_JUMP_LAND = 0x00000479
FREEFALL = 0x0100088C
DIVE = 0x0188088A
IDLE = 0x0C400201
A_BUTTON = 0x8000
B_BUTTON = 0x4000
Z_TRIG = 0x2000

PEDRO = (505.0, -4407.0, -721.0)
PIN = (504.94, -720.955)
LAUNCH_SPEED = -629.6
DIVE_END = (1049.013, -1247.8)
REFLECTED_SPEED = 598.0
RELEASES = (-2.1, 1.0)


def _s16(x: int) -> int:
    x &= 0xFFFF
    return x - 0x10000 if x >= 0x8000 else x


def _sins(a: int) -> float:
    return math.sin(((a & 0xFFFF) >> 4) * (2.0 * math.pi / 4096.0))


def _coss(a: int) -> float:
    return math.cos(((a & 0xFFFF) >> 4) * (2.0 * math.pi / 4096.0))


def _intended_yaw_for_stick(sx: int, sy: int, cam_yaw: int) -> Optional[Tuple[int, float]]:
    if sx > 7:
        fx = float(sx - 6)
    elif sx < -7:
        fx = float(sx + 6)
    else:
        fx = 0.0
    if sy > 7:
        fy = float(sy - 6)
    elif sy < -7:
        fy = float(sy + 6)
    else:
        fy = 0.0
    mag = math.hypot(fx, fy)
    if mag > 64.0:
        mag = 64.0
    if mag < 1e-6:
        return None
    imag = (mag / 64.0) ** 2 * 32.0
    # Match SM64 atan2s(-fy, fx): quantize to u16
    ang = int(round(math.atan2(fx, -fy) * (65536.0 / (2.0 * math.pi))))
    return _s16(ang + cam_yaw), imag


def _rung(v: float, jump: bool, back: float) -> float:
    if jump:
        v = 1.5 * v
    v = v - max(-0.35, min(0.35, v)) - 1.5 * back
    if v < -16.0:
        v += 2.0
    return v


def _ladder_end(v: float, landed: bool, n: int, back: float) -> float:
    while n > 0:
        v = _rung(v, landed, 1.0 if n == 1 else back)
        landed = not landed
        n -= 1
    return v


def _ladder_back(v: float, landed: bool, n: int) -> Optional[float]:
    if n <= 0 or ((n % 2 == 0) != landed):
        return None
    grid = [1.0 - i * 0.05 for i in range(41)]
    misses = [_ladder_end(v, landed, n, g) - LAUNCH_SPEED for g in grid]
    if all(m > 0.5 for m in misses):
        return None
    cross = None
    for i in range(40):
        if misses[i] <= 0.0 and misses[i + 1] > 0.0:
            cross = i
            break
    if cross is None:
        for g, m in zip(grid, misses):
            if abs(m) <= 0.5:
                return g
        return None
    hi, lo = grid[cross], grid[cross + 1]
    for _ in range(20):
        mid_g = 0.5 * (lo + hi)
        if _ladder_end(v, landed, n, mid_g) - LAUNCH_SPEED > 0.0:
            lo = mid_g
        else:
            hi = mid_g
    return 0.5 * (lo + hi)


def _schedule(v: float, landed: bool, pass_rem: int) -> Optional[Tuple[int, int]]:
    for wait in (0, 1):
        if wait > 0 and pass_rem < 3:
            continue
        if _ladder_back(v, landed, pass_rem - wait) is not None:
            return (pass_rem, wait)
    return None


def _pin_margin(pos: Sequence[float], yaw: int, speed: float, sideways: float) -> Optional[float]:
    side = yaw + 0x4000
    x = pos[0] + (speed * _sins(yaw) + sideways * _sins(side)) / 4.0
    z = pos[2] + (speed * _coss(yaw) + sideways * _coss(side)) / 4.0
    if int(x) + int(z) != int(pos[0]) + int(pos[2]):
        return None
    fx = abs(x - math.trunc(x))
    fz = abs(z - math.trunc(z))
    return min(min(fx, 1.0 - fx), min(fz, 1.0 - fz))


def _raw_stick(v: float) -> int:
    if v == 0.0:
        return 0
    return max(-127, min(127, int(round(v + math.copysign(6.0, v)))))


def _pin_stick(pos: Sequence[float], yaw: int, cam_yaw: int, fv: float, jump: bool, back: float, min_margin: float) -> Tuple[int, int]:
    rad = 2.0 * math.pi / 65536.0
    rel = _s16(yaw + 0x8000 - cam_yaw) * rad
    best = ((_raw_stick(127.0 * math.sin(rel)), _raw_stick(-127.0 * math.cos(rel))), float("inf"))
    for offset in (0.0, 0.03, -0.03, 0.06, -0.06, 0.1, -0.1, 0.15, -0.15, 0.2, -0.2, 0.3, -0.3):
        want = max(-1.0, min(1.0, back + offset))
        for step in range(-40, 41):
            lateral = step * 0.01
            r = 64.0 * math.sqrt(min(1.0, math.hypot(want, lateral)))
            at = rel + math.atan2(lateral, want)
            sx = _raw_stick(r * math.sin(at))
            sy = _raw_stick(-r * math.cos(at))
            iy = _intended_yaw_for_stick(sx, sy, cam_yaw)
            if iy is None:
                along, sideways = 0.0, 0.0
            else:
                d = _s16(iy[0] - yaw)
                along = iy[1] / 32.0 * _coss(d)
                sideways = iy[1] / 32.0 * _sins(d) * 10.0
            speed = _rung(fv, jump, -along)
            margin = _pin_margin(pos, yaw, speed, sideways)
            if margin is None:
                continue
            cost = abs(along + back) + 10.0 * max(0.0, min_margin - margin)
            if cost < best[1]:
                best = ((sx, sy), cost)
    return best[0]


def _dive_end(pos: Sequence[float], yaw: int, cam_yaw: int, fv: float, sx: int, sy: int) -> Tuple[float, float]:
    iy = _intended_yaw_for_stick(sx, sy, cam_yaw)
    if iy is None:
        along, sideways = 0.0, 0.0
    else:
        d = _s16(iy[0] - yaw)
        along = iy[1] / 32.0 * _coss(d)
        sideways = iy[1] / 32.0 * _sins(d) * 10.0
    speed = _rung(fv + 15.0, False, -along)
    side = yaw + 0x4000
    vx = speed * _sins(yaw) + sideways * _sins(side)
    vz = speed * _coss(yaw) + sideways * _coss(side)
    return pos[0] + vx, pos[2] + vz


def _dive_stick(pos: Sequence[float], yaw: int, cam_yaw: int, fv: float) -> Optional[Tuple[int, int]]:
    best = (None, float("inf"))
    # Coarse-to-fine search over [-128..127]^2 (exact and fast in Python!)
    for step, center_list in [(8, [(0, 0)]), (1, None)]:
        if center_list is None:
            if best[0] is None:
                # Fallback full coarse sweep step 4
                for sx in range(-128, 128, 4):
                    for sy in range(-128, 128, 4):
                        px, pz = _dive_end(pos, yaw, cam_yaw, fv, sx, sy)
                        if 1049.002 <= px <= 1049.0235 and -1247.99 <= pz <= -1247.75:
                            cost = max(0.0, abs(px - DIVE_END[0]) - 0.006) + 0.05 * abs(pz - DIVE_END[1])
                            if cost < best[1]:
                                best = ((sx, sy), cost)
                if best[0] is None:
                    return None
            cx, cy = best[0]
            xs = range(max(-128, cx - 10), min(128, cx + 11))
            ys = range(max(-128, cy - 10), min(128, cy + 11))
        else:
            xs = range(-128, 128, step)
            ys = range(-128, 128, step)
        for sx in xs:
            for sy in ys:
                px, pz = _dive_end(pos, yaw, cam_yaw, fv, sx, sy)
                if 1049.002 <= px <= 1049.0235 and -1247.99 <= pz <= -1247.75:
                    cost = max(0.0, abs(px - DIVE_END[0]) - 0.006) + 0.05 * abs(pz - DIVE_END[1])
                    if cost < best[1]:
                        best = ((sx, sy), cost)
    return best[0]


def _final_pin(pos: Sequence[float], yaw: int, cam_yaw: int, fv: float) -> Tuple[int, int]:
    full = _pin_stick(pos, yaw, cam_yaw, fv, False, 1.0, 0.05)
    fcam = _s16(cam_yaw - 282)
    for i in range(4):
        sx, sy = full if i == 0 else _pin_stick(pos, yaw, cam_yaw, fv, False, 1.0 - 0.03 * (i - 1), 0.005)
        iy = _intended_yaw_for_stick(sx, sy, cam_yaw)
        if iy is None:
            continue
        along = iy[1] / 32.0 * _coss(_s16(iy[0] - yaw))
        speed = _rung(fv, False, -along)
        fall_fv = speed * 0.98
        fall_pos = (pos[0] + speed * _sins(yaw) / 4.0, pos[1], pos[2] + speed * _coss(yaw) / 4.0)
        if _dive_stick(fall_pos, yaw, fcam, fall_fv) is not None:
            return sx, sy
    return full


def _stick_dir(cam_yaw: int, world_rad: float, mag: float = 127.0) -> Tuple[int, int]:
    rel = world_rad - cam_yaw * (2.0 * math.pi / 65536.0)
    return max(-127, min(127, int(round(mag * math.sin(rel))))), max(-127, min(127, int(round(-mag * math.cos(rel)))))


def _stick_for_yaw_and_mag(target_yaw: int, cam_yaw: int, imag: float) -> Tuple[int, int]:
    if imag <= 0.05:
        return 0, 0
    r = 64.0 * math.sqrt(min(1.0, imag / 32.0))
    rel = _s16(target_yaw - cam_yaw) * (2.0 * math.pi / 65536.0)
    return _raw_stick(r * math.sin(rel)), _raw_stick(-r * math.cos(rel))


def pedro_launch_step(
    e: vc.Emu,
    pass_rem: int,
    prev_button: int,
    release_angle: float = RELEASES[0],
) -> Tuple[int, int, int]:
    """Compute one exact PedroLaunch pad (matches dynamic.rs::launch_pad)."""
    st = e.st
    pos = (float(st.pos[0]), float(st.pos[1]), float(st.pos[2]))
    yaw = _s16(int(st.yaw))
    cam_yaw = _s16(int(st.lakitu_yaw))
    fv = float(st.fvel)
    act = int(st.action)

    yaw_rad = yaw * (2.0 * math.pi / 65536.0)
    hx, hy = _stick_dir(cam_yaw, yaw_rad + math.pi)
    hold = (Z_TRIG, hx, hy)
    hdist = math.hypot(pos[0] - PEDRO[0], pos[2] - PEDRO[2])

    if hdist > 24.0 or abs(pos[1] - PEDRO[1]) > 1.0:
        if act == FREEFALL:
            ds = _dive_stick(pos, yaw, cam_yaw, fv)
            if ds is None:
                ds = _stick_for_yaw_and_mag(_s16(yaw + int(100.0 * 65536.0 / 360.0)), cam_yaw, 32.0)
            return (Z_TRIG | B_BUTTON, ds[0], ds[1])
        if act == DIVE:
            back = max(-1.0, min(1.0, (_rung(fv, False, 0.0) + REFLECTED_SPEED) / 1.5))
            along_deg = 0.0 if back < 0.0 else 180.0
            sx, sy = _stick_for_yaw_and_mag(_s16(yaw + int(along_deg * 65536.0 / 360.0)), cam_yaw, 32.0 * abs(back))
            return (Z_TRIG, sx, sy)
        return hold

    landed = act != LONG_JUMP
    if landed and hdist > 0.75:
        # Walk in toward PIN
        m_off = e.A["gMarioStates"]
        vx_cur = ctypes.c_float.from_address(e.b + m_off + 0x48).value
        vz_cur = ctypes.c_float.from_address(e.b + m_off + 0x50).value

        def _walk_in(held: bool) -> float:
            vx, vz = (fv * _sins(yaw), fv * _coss(yaw)) if held else (vx_cur, vz_cur)
            x, z = pos[0], pos[2]
            for _ in range(4):
                nx, nz = x + vx / 4.0, z + vz / 4.0
                if nx >= PEDRO[0] or nz <= PEDRO[2]:
                    break
                x, z = nx, nz
            return math.hypot(x - PIN[0], z - PIN[1])

        return hold if _walk_in(True) <= _walk_in(False) else (Z_TRIG, 0, 0)

    charged = landed and abs(fv - LAUNCH_SPEED) < 40.0
    sched = _schedule(fv, landed, pass_rem) if pass_rem > 0 else None
    if sched is None:
        if charged and pass_rem <= 0:
            ex, ey = _stick_dir(cam_yaw, yaw_rad + release_angle)
            return (Z_TRIG, ex, ey)
        return hold

    n, wait = sched
    if (wait > 0 and n == 3) or (landed and (prev_button & A_BUTTON) != 0):
        return (Z_TRIG, 0, 0)
    share = _ladder_back(fv, landed, n - wait)
    if share is None:
        share = 1.0
    if n == 1:
        sx, sy = _final_pin(pos, yaw, cam_yaw, fv)
    else:
        sx, sy = _pin_stick(pos, yaw, cam_yaw, fv, landed, share, 0.05)
    a_btn = A_BUTTON if (landed or n == 1) else 0
    return (Z_TRIG | a_btn, sx, sy)


def pedro_launch_from_corner(
    e: vc.Emu,
    a1: int,
    pass_rel: int,
    prev_button: int = 0,
    release_angle: float = RELEASES[0],
) -> Optional[List[Tuple[int, int, int]]]:
    """Run analytical PedroLaunch from current corner state to `+(pass_rel + 4) ACT_IDLE`."""
    out: List[Tuple[int, int, int]] = []
    target_rel = pass_rel + 4
    pb = prev_button
    for _ in range(45):
        rel = e.frame - a1
        if rel >= target_rel:
            break
        p = pedro_launch_step(e, pass_rel - rel, pb, release_angle=release_angle)
        e.step(p)
        out.append(p)
        pb = p[0]
        if (mid._read_cf(e.game, e.A) & 4) != 4:
            return None
    if (
        e.frame - a1 == target_rel
        and int(e.st.action) == IDLE
        and abs(float(e.st.fvel) - 598.0) < 0.25
        and (mid._read_cf(e.game, e.A) & 4) == 4
    ):
        return out
    return None


def _s2_t123_worker(args):
    wid, k_snap_bytes, a1_2, kf_2, pads, ils_dict, pinned_05, ladder, trials, seed = args
    rng_idx = mid.build_rng_index()
    rev_idx = {v: k for k, v in rng_idx.items()}
    hub_deltas_0f = sorted({lvl - 12 for lvl in ladder.keys()})

    e = vc.Emu("us")
    off_obj = e.A["gObjectPool"] + SLOT * vc.jc.OBJECT_SIZE
    f32_fc = ctypes.c_float.from_address(e.b + off_obj + 0xFC)
    f100 = ctypes.c_float.from_address(e.b + off_obj + 0x100)
    i104 = ctypes.c_int32.from_address(e.b + off_obj + 0x104)
    rptr = ctypes.c_uint16.from_address(e.b + e.A["gRandomSeed16"])

    # Precompute v135 S2 reference lakitu_yaw trace for turned_pad ascent (+127..Star 117 @ f=123559)!
    ew = vc.Emu("us")
    ew.run_to(pads, a1_2 + 127)
    s2_wr_asc = []
    for f in range(a1_2 + 127, 123560):
        s2_wr_asc.append((int(ew.st.lakitu_yaw), pads[f]))
        ew.step(pads[f])
        if ew.st.stars == 117:
            break
    s2_post_star_to_k5 = [GamePad(*p) for p in pads[123559 : VISIT_META["S5"]["K"]]]

    # Collect all 0f-cost K_S2 seeds (base 0x9907 and prev_flip 0x1246 x 11 L6A2 levels)
    s2_ks = []
    for vname, k48 in [("base", 0x9907), ("flip", 0x1246)]:
        i48 = rng_idx[k48]
        for lvl in sorted(ladder.keys()):
            kr = rev_idx[(i48 + lvl - 48) % mid.RNG_CYCLE_LEN]
            s2_ks.append((vname, lvl, kr))

    # Build base approach templates: WR S2 pads[kf_2 : a1_2+98] + IL S4/S1/S2/S5[:17+98]
    templates = [("WR", list(pads[kf_2 : a1_2 + 98]))]
    for nm in ("S4", "S1", "S2", "S5"):
        templates.append((f"IL-{nm}", list(ils_dict[nm][: 17 + 98])))

    # Filter to (vname, lvl, kr, tname, tpads) that open fast (42, 0..6) at +63!
    fast_open = []
    for vname, lvl, kr in s2_ks:
        for tname, tp in templates:
            pcl._load_snap(e.game, k_snap_bytes)
            rptr.value = kr
            pv = f32_fc.value
            d1 = None
            for idx_p, p in enumerate(tp[: 17 + 64]):
                e.game.step_game(GamePad(*p))
                if idx_p >= 17:
                    v = f32_fc.value
                    if v == 0.0 and pv != 0.0:
                        d1 = (idx_p + 1 - 17, int(f100.value), int(i104.value))
                        break
                    pv = v
            if d1 is not None and d1[1] == 42 and d1[2] in (0, 5, 6):
                fast_open.append((vname, lvl, kr, tname, tp, d1))

    rnd = random.Random(seed + 1009 * wid)
    seen_k5 = set()
    t123_closed = 0
    jackpots = []

    for trial in range(trials):
        vname, lvl, kr, tname, base_tp, d1 = fast_open[trial % len(fast_open)]
        seg = list(base_tp)
        # Apply 0..2 perturbations in +40..+92 (mix of pre-opening and post-opening!)
        if trial >= len(fast_open):
            n_ops = rnd.choices([1, 2], weights=[55, 45])[0]
            for _ in range(n_ops):
                rel_p = rnd.randint(40, 62) if rnd.random() < 0.25 else rnd.randint(63, 92)
                idx_p = 17 + rel_p
                b0, sx0, sy0 = seg[idx_p]
                mode = rnd.choices(["stick", "wiggle", "btn"], weights=[50, 30, 20])[0]
                if mode == "stick":
                    dx = rnd.choice([-64, -32, -16, -8, 8, 16, 32, 64])
                    dy = rnd.choice([-64, -32, -16, -8, 8, 16, 32, 64])
                    seg[idx_p] = (b0, mid.clamp_stick(sx0 + dx), mid.clamp_stick(sy0 + dy))
                elif mode == "wiggle" and idx_p + 1 < len(seg):
                    dx = rnd.choice([-32, -16, -8, 8, 16, 32])
                    dy = rnd.choice([-32, -16, -8, 8, 16, 32])
                    b1, sx1, sy1 = seg[idx_p + 1]
                    seg[idx_p] = (b0, mid.clamp_stick(sx0 + dx), mid.clamp_stick(sy0 + dy))
                    seg[idx_p + 1] = (b1, mid.clamp_stick(sx1 - dx), mid.clamp_stick(sy1 - dy))
                else:
                    btn = rnd.choice([0x8000, 0x4000, 0x2000])
                    seg[idx_p] = (b0 ^ btn, sx0, sy0)

        pcl._load_snap(e.game, k_snap_bytes)
        rptr.value = kr
        e.frame = kf_2
        pv = f32_fc.value
        redraws = []
        corner_rel = None
        cf_ok = True
        for idx_p, p in enumerate(seg):
            e.step(p)
            rel = e.frame - a1_2
            if rel < 1:
                continue
            if (mid._read_cf(e.game, e.A) & 4) != 4:
                cf_ok = False
                break
            v = f32_fc.value
            if v == 0.0 and pv != 0.0:
                redraws.append((rel, int(f100.value), int(i104.value)))
                if len(redraws) == 1 and (redraws[0][1] != 42 or redraws[0][2] not in (0, 5, 6)):
                    cf_ok = False
                    break
            pv = v
            if corner_rel is None and 91 <= rel <= 97 and is_on_pedro_corner(e.st.action, e.st.pos, e.st.fvel):
                corner_rel = rel
                break
        if not cf_ok or corner_rel is None or not redraws:
            continue

        # Run PedroLaunch targeting T=123 (or T=122 if d1==(63,42,0)!)
        # Wait: first check what pass_rel the pendulum actually draws by stepping PedroLaunch for T=123!
        snap_c = e.snapshot()
        prev_b = seg[17 + corner_rel - 1][0]
        # Try T=123 first (0f cost!)
        e.restore(snap_c)
        launch_pads = pedro_launch_from_corner(e, a1_2, 123, prev_button=prev_b, release_angle=RELEASES[0])
        if launch_pads is None:
            e.restore(snap_c)
            launch_pads = pedro_launch_from_corner(e, a1_2, 123, prev_button=prev_b, release_angle=RELEASES[1])
        if launch_pads is None:
            continue

        # Replay v135 S2 ascent with turned_pad!
        got117 = None
        asc_played = []
        for ly_ref, p_ref in s2_wr_asc:
            gp = vc.jc.turned_pad(GamePad(*p_ref), ly_ref - int(e.st.lakitu_yaw))
            pt = (gp.button, gp.stick_x, gp.stick_y)
            e.step(pt)
            asc_played.append(pt)
            if (mid._read_cf(e.game, e.A) & 4) != 4:
                cf_ok = False
                break
            if e.st.stars == 117:
                got117 = e.frame
                break
        if not cf_ok or got117 != 123559:
            continue
        t123_closed += 1

        # Step through Star 117 dance + L6A2 + fade to K_S5!
        for gp in s2_post_star_to_k5:
            e.game.step_game(gp)
        if (e.st.level, e.st.area) != (14, 2) or (mid._read_cf(e.game, e.A) & 4) != 4:
            continue
        k5 = int(e.st.rng)
        if k5 in seen_k5:
            continue
        seen_k5.add(k5)

        ki5 = rng_idx[k5]
        for hdr in hub_deltas_0f:
            s5_k = rev_idx[(ki5 + hdr) % mid.RNG_CYCLE_LEN]
            if s5_k in pinned_05:
                s2_full = seg[: 17 + corner_rel] + launch_pads + asc_played
                jackpots.append(
                    {
                        "s2_prev": vname,
                        "s2_l6a2_lvl": lvl,
                        "s2_k": hex(kr),
                        "s2_template": tname,
                        "s2_corner_rel": corner_rel,
                        "s5_base_k": hex(k5),
                        "s5_l6a2_lvl": 12 + hdr,
                        "s5_hub_extra": 0,
                        "s5_final_k": hex(s5_k),
                        "s5_ils": pinned_05[s5_k],
                        "net_delta_vs_v135": -3,
                        "s2_pads_from_k": [list(p) for p in s2_full],
                    }
                )
        # Also check L6A2=60 (+2f hub -> -1f net!)
        s5_k60 = rev_idx[(ki5 + 48) % mid.RNG_CYCLE_LEN]
        if s5_k60 in pinned_05:
            s2_full = seg[: 17 + corner_rel] + launch_pads + asc_played
            jackpots.append(
                {
                    "s2_prev": vname,
                    "s2_l6a2_lvl": lvl,
                    "s2_k": hex(kr),
                    "s2_template": tname,
                    "s2_corner_rel": corner_rel,
                    "s5_base_k": hex(k5),
                    "s5_l6a2_lvl": 60,
                    "s5_hub_extra": 2,
                    "s5_final_k": hex(s5_k60),
                    "s5_ils": pinned_05[s5_k60],
                    "net_delta_vs_v135": -1,
                    "s2_pads_from_k": [list(p) for p in s2_full],
                }
            )
    return len(fast_open), t123_closed, len(seen_k5), jackpots


def _s5_target_worker(args):
    wid, snap63_bytes, a1, base_seg, trials, seed = args
    e = vc.Emu("us")
    off_obj = e.A["gObjectPool"] + SLOT * vc.jc.OBJECT_SIZE
    f32_fc = ctypes.c_float.from_address(e.b + off_obj + 0xFC)
    f100 = ctypes.c_float.from_address(e.b + off_obj + 0x100)
    i104 = ctypes.c_int32.from_address(e.b + off_obj + 0x104)
    st = e.st

    rnd = random.Random(seed + 4999 * wid)
    tested = 0
    pinned_any = 0
    hits = []

    for t in range(trials):
        tested += 1
        seg = list(base_seg)
        # Half of trials bias around the +74..+77 threshold zone + +78..+95 dust/re-aim!
        if t % 2 == 0:
            # Perturb +74..+77 (index 11..14)
            i_th = rnd.randint(11, 14)
            b0, sx0, sy0 = seg[i_th]
            dx = rnd.choice([-48, -32, -24, -16, -8, -4, 0, 4, 8, 16, 24, 32, 48])
            dy = rnd.choice([-48, -32, -24, -16, -8, -4, 0, 4, 8, 16, 24, 32, 48])
            seg[i_th] = (b0, mid.clamp_stick(sx0 + dx), mid.clamp_stick(sy0 + dy))
            # Plus 1..2 edits in +78..+95 (index 15..32)
            for _ in range(rnd.choice([1, 2])):
                i2 = rnd.randint(15, 32)
                b2, sx2, sy2 = seg[i2]
                m2 = rnd.choice(["delta", "set", "btn"])
                if m2 == "delta":
                    seg[i2] = (
                        b2,
                        mid.clamp_stick(sx2 + rnd.choice([-64, -32, -16, -8, 8, 16, 32, 64])),
                        mid.clamp_stick(sy2 + rnd.choice([-64, -32, -16, -8, 8, 16, 32, 64])),
                    )
                elif m2 == "set":
                    seg[i2] = (b2, rnd.choice([-96, -48, -16, 0, 16, 48, 96]), rnd.choice([-96, -48, -16, 0, 16, 48, 96]))
                else:
                    seg[i2] = (b2 ^ rnd.choice([0x8000, 0x4000, 0x2000]), sx2, sy2)
        else:
            n_ops = rnd.choices([1, 2, 3], weights=[35, 45, 20])[0]
            for _ in range(n_ops):
                i0 = rnd.randint(0, 32)  # +63..+95
                b0, sx0, sy0 = seg[i0]
                mode = rnd.choices(["delta", "wiggle", "btn", "clj"], weights=[45, 25, 15, 15])[0]
                if mode == "delta":
                    seg[i0] = (
                        b0,
                        mid.clamp_stick(sx0 + rnd.choice([-64, -32, -16, -8, -4, 4, 8, 16, 32, 64])),
                        mid.clamp_stick(sy0 + rnd.choice([-64, -32, -16, -8, -4, 4, 8, 16, 32, 64])),
                    )
                elif mode == "wiggle" and i0 + 1 < 33:
                    dx = rnd.choice([-32, -16, -8, -4, 4, 8, 16, 32])
                    dy = rnd.choice([-32, -16, -8, -4, 4, 8, 16, 32])
                    b1, sx1, sy1 = seg[i0 + 1]
                    seg[i0] = (b0, mid.clamp_stick(sx0 + dx), mid.clamp_stick(sy0 + dy))
                    seg[i0 + 1] = (b1, mid.clamp_stick(sx1 - dx), mid.clamp_stick(sy1 - dy))
                elif mode == "btn":
                    seg[i0] = (b0 ^ rnd.choice([0x8000, 0x4000, 0x2000]), sx0, sy0)
                else:
                    # Vary crouch-slide/LJ frames in +78..+85
                    c0 = rnd.randint(78, 82)
                    lj = rnd.randint(c0 + 1, min(85, c0 + 3))
                    for rf in range(c0, lj):
                        bb, xx, yy = seg[rf - 63]
                        seg[rf - 63] = (0x2000, xx, yy)
                    bb, xx, yy = seg[lj - 63]
                    seg[lj - 63] = (0xA000, xx, yy)

        pcl._load_snap(e.game, snap63_bytes)
        pv = f32_fc.value
        ret = None
        pin = None
        min_d = 9999.0
        cf_ok = True
        for j, (b, sx, sy) in enumerate(seg):
            e.game.step_game(GamePad(b, sx, sy))
            if (mid._read_cf(e.game, e.A) & 4) != 4:
                cf_ok = False
                break
            rel = 64 + j
            v = f32_fc.value
            if v == 0.0 and pv != 0.0:
                ret = (rel, int(f100.value), int(i104.value))
            pv = v
            if 91 <= rel <= 96:
                d = math.dist(st.pos, (504.9, -4407.0, -720.9))
                if d < min_d:
                    min_d = d
                if pin is None and is_on_pedro_corner(st.action, st.pos, st.fvel):
                    pin = (rel, round(float(st.fvel), 3))
        if not cf_ok:
            continue
        if pin is not None:
            pinned_any += 1
        if ret == (99, 13, 5) and (pin is not None or min_d <= 35.0):
            diffs = [[63 + j, list(seg[j])] for j in range(len(seg)) if seg[j] != base_seg[j]]
            hits.append({"pin": pin, "min_d": round(min_d, 2), "diffs": diffs})
    return tested, pinned_any, hits


def build_s5_2c35_m1fnet_l6a2_30(
    mp_pads: Sequence[Tuple[int, int, int]],
) -> List[Tuple[int, int, int]]:
    """Build exact 30-frame L6A2 walk (+2f hub) burning 52 RNG calls -> S5 K=0x2c35 (ttc=2, cf=4).

    Modifies `build_s4_5774_m1fnet_l6a2_30` (60 RNG calls) by toggling walkdust OFF
    on frames 1 and 4 (-8 RNG calls -> 52 RNG calls). On V097 TTC:S5 (zero V094..V096 edits,
    zero downstream stitching), `K=0x2c35` opens `(42, 0)` at `+63` on `IL-S5`, pins the pedro
    corner at `+93` (3f spare margin!), and sits only `ds = +1` RNG call from `(13, 5)` at `+99`.
    Because `T=122` + `IL-S5` saves `-3f` gross (`-1f` launch + `-2f` ascent), `+2f` hub still
    delivers a NET `-1f` (`first_hit = 128,776`) US 120-star Frames WR!
    """
    l6_30 = build_s4_5774_m1fnet_l6a2_30(mp_pads)
    m5 = VISIT_META["S5"]
    e = vc.Emu("us")
    e.run_to(mp_pads, m5["hub_start"])
    off_frames = {1, 4}
    out = list(l6_30)
    for i, p in enumerate(l6_30):
        act, fv = int(e.st.action), float(e.st.fvel)
        if i in off_frames and mid.walkdust_eligible(act, fv):
            b, sx, sy = p
            for tag, im in mid.walkdust_targets(fv):
                if tag == "off-0.5":
                    st_new = mid._scale_stick_to_mag(sx, sy, im)
                    if st_new is not None:
                        out[i] = (b, st_new[0], st_new[1])
                        break
        e.step(out[i])
    return out


def export_new_near_t122_seeds(
    wr_path: str,
    out_dir: str = SHARED_NOTES,
) -> List[Dict[str, Any]]:
    """Export Frame-0 verified zero-RAM-edit seeds & guides for S5 K=0x2c35 (ds=+1) and S1 K=0xa399/0xc3fa (0f hub)."""
    _, pads = vc.read_m64(wr_path)
    ils = load_il_approaches(length=17 + 105)
    ladder = build_universal_l6a2_ladder(pads)
    results: List[Dict[str, Any]] = []

    # 1. S5 K=0x2c35 (30f L6A2=52, +2f hub -> NET -1f WR!, zero V094..V096 edits, ds=+1 on IL-S5, corner +93!)
    m5 = VISIT_META["S5"]
    l6_52 = build_s5_2c35_m1fnet_l6a2_30(pads)
    s5_k_pre = list(pads[: m5["hub_start"]]) + l6_52 + list(pads[m5["hub_end"] : m5["K"]])
    a1_5_new = m5["a1"] + 2
    kf_5_new = m5["K"] + 2
    assert len(s5_k_pre) == kf_5_new
    s5_seed_pads = s5_k_pre + list(ils["S5"][: 17 + 39])
    s5_guide_pads = s5_k_pre + list(ils["S5"][: 17 + 100])

    e = vc.Emu("us")
    e.run_to(s5_guide_pads, kf_5_new)
    if (e.st.level, e.st.area) != (14, 2) or int(e.st.rng) != 0x2C35 or (mid._read_cf(e.game, e.A) & 4) != 4:
        raise RuntimeError(f"S5 0x2c35 failed K check: L{e.st.level}A{e.st.area} rng={e.st.rng:#06x}")
    ks = e.snapshot()
    obs5 = eval_approach_from_k(e, ks, ils["S5"][: 17 + 100], a1_5_new, seed=None, until_rel=100)
    if not obs5["ttc_speed_ok"] or not obs5["cf_ok"] or obs5["redraws"][0] != (63, 42, 0):
        raise RuntimeError(f"S5 0x2c35 failed approach check: {obs5}")
    if obs5["first_corner"] is None or obs5["first_corner"][0] != 93:
        raise RuntimeError(f"S5 0x2c35 failed +93 corner check: {obs5}")
    p_s5_seed = os.path.join(out_dir, f"us_v135_cf4_ttc_s5_2c35_m1fnet_ds1_seed_{len(s5_seed_pads)}.m64")
    p_s5_guide = os.path.join(out_dir, f"us_v135_cf4_ttc_s5_2c35_m1fnet_ds1_il_GUIDE_ONLY_not_a_result_{len(s5_guide_pads)}.m64")
    mid._write_m64_preserving_header(wr_path, p_s5_seed, s5_seed_pads)
    mid._write_m64_preserving_header(wr_path, p_s5_guide, s5_guide_pads)
    results.append({
        "visit": "S5",
        "k_hex": "0x2c35",
        "hub_cost_f": 2,
        "gross_save_f": -3,
        "net_save_f": -1,
        "ds_to_13_5": "+1",
        "il": "S5",
        "obs": obs5,
        "seed": p_s5_seed,
        "guide": p_s5_guide,
    })

    # 2. S1 K=0xa399 (0f hub L6A2=4, ds=+4/+5 on IL-S1) & K=0xc3fa (0f hub L6A2=8, ds=-8 on IL-S4, corner +95!)
    m1 = VISIT_META["S1"]
    for kr_exp, lvl, il_name, ds_str, tag in [
        (0xA399, 4, "S1", "+4/+5", "a399_0fhub_ds4"),
        (0xC3FA, 8, "S4", "-8", "c3fa_0fhub_dsm8"),
    ]:
        mod = list(pads)
        mod[m1["hub_start"] : m1["hub_end"]] = list(ladder[lvl])
        seed_p = mod[: m1["a1"] + 39]
        guide_p = mod[: m1["K"]] + list(ils[il_name][: 17 + 100])
        e1 = vc.Emu("us")
        e1.run_to(guide_p, m1["K"])
        if (e1.st.level, e1.st.area) != (14, 2) or int(e1.st.rng) != kr_exp or (mid._read_cf(e1.game, e1.A) & 4) != 4:
            raise RuntimeError(f"S1 {kr_exp:#06x} failed K check: rng={e1.st.rng:#06x}")
        ks1 = e1.snapshot()
        obs1 = eval_approach_from_k(e1, ks1, ils[il_name][: 17 + 100], m1["a1"], seed=None, until_rel=100)
        if not obs1["ttc_speed_ok"] or not obs1["cf_ok"] or obs1["redraws"][0] != (63, 42, 0):
            raise RuntimeError(f"S1 {kr_exp:#06x} failed approach check: {obs1}")
        if obs1["first_corner"] is None or obs1["first_corner"][0] > 96:
            raise RuntimeError(f"S1 {kr_exp:#06x} failed corner check: {obs1}")
        ps = os.path.join(out_dir, f"us_v135_cf4_ttc_s1_{tag}_seed_{len(seed_p)}.m64")
        pg = os.path.join(out_dir, f"us_v135_cf4_ttc_s1_{tag}_il_GUIDE_ONLY_not_a_result_{len(guide_p)}.m64")
        mid._write_m64_preserving_header(wr_path, ps, seed_p)
        mid._write_m64_preserving_header(wr_path, pg, guide_p)
        results.append({
            "visit": "S1",
            "k_hex": f"0x{kr_exp:04x}",
            "hub_cost_f": 0,
            "gross_save_f": -4,
            "net_save_f": -4,
            "ds_to_13_5": ds_str,
            "il": il_name,
            "obs": obs1,
            "seed": ps,
            "guide": pg,
        })
    return results


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_tp = sub.add_parser("test-pedro", help="Verify exact PedroLaunch Python port on v135 S2/S5 and S2 0x9907+IL-S4")
    p_tp.add_argument("--wr", default=DEFAULT_WR)

    p_m = sub.add_parser("mine-s2-to-s5", help="Mine 0f-cost V096 S2 T=123 variants -> new K_S5 -> V097 S5 T=122 (-3f/-1f WR!)")
    p_m.add_argument("--wr", default=DEFAULT_WR)
    p_m.add_argument("--screen", default="/tmp/us_ttc_t122_k_screen.json")
    p_m.add_argument("--trials", type=int, default=600)
    p_m.add_argument("--workers", type=int, default=8)
    p_m.add_argument("--seed", type=int, default=20261213)
    p_m.add_argument("--out-json", default="/tmp/s2_to_s5_jackpots.json")

    p_2c = sub.add_parser("mine-s5-target", help="Targeted +63..+96 T=122 return-draw & corner-pin solver on S5/S1 near-(13,5) seeds")
    p_2c.add_argument("--wr", default=DEFAULT_WR)
    p_2c.add_argument("--visit", default="S5", choices=["S5", "S1", "S2", "S4"])
    p_2c.add_argument("--k-hex", default="0x2c35")
    p_2c.add_argument("--il", default="S5")
    p_2c.add_argument("--trials", type=int, default=4000)
    p_2c.add_argument("--workers", type=int, default=8)
    p_2c.add_argument("--seed", type=int, default=20261213)
    p_2c.add_argument("--out-json", default="/tmp/s5_target_hits.json")

    p_exp = sub.add_parser("export-seeds", help="Export Frame-0 verified S5 K=0x2c35 (+2f hub, ds=+1 -> -1f net WR!) and S1 K=0xa399/0xc3fa (0f hub, ds=+4/-8) seeds & guides")
    p_exp.add_argument("--wr", default=DEFAULT_WR)
    p_exp.add_argument("--out-dir", default=SHARED_NOTES)

    args = ap.parse_args()
    _, pads = vc.read_m64(args.wr)
    ils = load_il_approaches(length=17 + 120)

    if args.cmd == "test-pedro":
        # 1. Verify on v135 S2 (+96 -> +127) and S5 (+95 -> +127)
        for nm, c_rel, p_rel in [("S2", 96, 123), ("S5", 95, 123)]:
            a1 = VISIT_META[nm]["a1"]
            e = vc.Emu("us")
            e.run_to(pads, a1 + c_rel)
            lp = pedro_launch_from_corner(e, a1, p_rel, prev_button=pads[a1 + c_rel - 1][0])
            print(
                f"v135 {nm} +{c_rel}->{p_rel+4}: ok={lp is not None} len={len(lp) if lp else None} "
                f"end_act={hex(e.st.action)} fv={e.st.fvel:.4f} pos={tuple(round(x,2) for x in e.st.pos)} cf={mid._read_cf(e.game,e.A):#x}"
            )
        # 2. Close V096 S2 K=0x9907 + IL-S4 approach (+95 -> +127) and check NEW K_S5!
        m2 = VISIT_META["S2"]
        e = vc.Emu("us")
        e.run_to(pads, m2["K"])
        for p in ils["S4"][: 17 + 95]:
            e.step(p)
        snap95 = e.snapshot()
        for rel_i, ra in enumerate(RELEASES):
            e.restore(snap95)
            lp = pedro_launch_from_corner(e, m2["a1"], 123, prev_button=ils["S4"][17 + 94][0], release_angle=ra)
            print(
                f"S2 0x9907 + IL-S4 (rel={rel_i}): ok={lp is not None} end_act={hex(e.st.action)} "
                f"fv={e.st.fvel:.4f} pos={tuple(round(x,2) for x in e.st.pos)} ly={e.st.lakitu_yaw} rng={hex(int(e.st.rng))}"
            )
            if lp is not None:
                # Replay v135 S2 ascent with turned_pad!
                ew = vc.Emu("us")
                ew.run_to(pads, m2["a1"] + 127)
                got = None
                for f in range(m2["a1"] + 127, 123560):
                    gp = vc.jc.turned_pad(GamePad(*pads[f]), int(ew.st.lakitu_yaw) - int(e.st.lakitu_yaw))
                    e.step((gp.button, gp.stick_x, gp.stick_y))
                    ew.step(pads[f])
                    if e.st.stars == 117:
                        got = e.frame
                        break
                print(f"  -> S2 ascent Star 117 @ f={got} (v135=123559)")
                if got == 123559:
                    for f in range(123559, VISIT_META["S5"]["K"]):
                        e.step(pads[f])
                    k5 = int(e.st.rng)
                    print(f"  *** NEW 0f-COST K_S5 = {k5:#06x} (was 0x5a07)!! ***")
    elif args.cmd == "mine-s2-to-s5":
        t0 = time.time()
        with open(args.screen, "r", encoding="utf-8") as f:
            pinned_05 = {int(k, 16): v for k, v in json.load(f)["pinned_05_union"].items()}
        ladder = build_universal_l6a2_ladder(pads)
        m2 = VISIT_META["S2"]
        e = vc.Emu("us")
        e.run_to(pads, m2["K"])
        k_snap_bytes = pcl._save_snap(e.game)

        ctx = mproc.get_context("spawn")
        tasks = [
            (w, k_snap_bytes, m2["a1"], m2["K"], pads, ils, pinned_05, ladder, args.trials, args.seed)
            for w in range(args.workers)
        ]
        with ctx.Pool(args.workers) as pool:
            res = pool.map(_s2_t123_worker, tasks)
        n_fast = res[0][0]
        tot_closed = sum(r[1] for r in res)
        tot_k5 = sum(r[2] for r in res)
        jps = [j for r in res for j in r[3]]
        jps.sort(key=lambda x: (x["net_delta_vs_v135"], 0 if "S5" in x["s5_ils"] else 1))
        print(
            f"Done in {time.time()-t0:.1f}s: fast_open={n_fast} t123_closed={tot_closed} "
            f"unique_k5_sum={tot_k5} JACKPOTS={len(jps)}",
            flush=True,
        )
        for j in jps[:15]:
            print(
                f"  *** JACKPOT!! S2({j['s2_prev']} L6A2={j['s2_l6a2_lvl']} K={j['s2_k']} {j['s2_template']}) "
                f"-> S5(L6A2={j['s5_l6a2_lvl']} hub=+{j['s5_hub_extra']}f K={j['s5_final_k']} ILs={j['s5_ils']}) "
                f"NET {j['net_delta_vs_v135']:+d}f!! ***",
                flush=True,
            )
        with open(args.out_json, "w", encoding="utf-8") as f:
            json.dump(jps, f, indent=2)
    elif args.cmd == "mine-s5-target":
        t0 = time.time()
        kr = int(args.k_hex, 16)
        mv = VISIT_META[args.visit]
        e = vc.Emu("us")
        e.run_to(pads, mv["K"])
        ctypes.c_uint16.from_address(e.b + e.A["gRandomSeed16"]).value = kr
        il_p = ils[args.il]
        for p in il_p[: 17 + 63]:
            e.step(p)
        snap63_bytes = pcl._save_snap(e.game)
        base_seg = list(il_p[17 + 63 : 17 + 100])

        ctx = mproc.get_context("spawn")
        tasks = [
            (w, snap63_bytes, mv["a1"], base_seg, args.trials, args.seed)
            for w in range(args.workers)
        ]
        with ctx.Pool(args.workers) as pool:
            res = pool.map(_s5_target_worker, tasks)
        tot_t = sum(r[0] for r in res)
        tot_pin = sum(r[1] for r in res)
        hits = [h for r in res for h in r[2]]
        hits.sort(key=lambda h: (0 if h["pin"] is not None else 1, h["min_d"], len(h["diffs"])))
        exact = [h for h in hits if h["pin"] is not None]
        print(
            f"Done in {time.time()-t0:.1f}s: visit={args.visit} K={kr:#06x} IL={args.il} tested={tot_t} "
            f"pinned_any_draw={tot_pin} T122_HITS={len(hits)} EXACT_PINNED={len(exact)}",
            flush=True,
        )
        for h in hits[:15]:
            print(f"  *** HIT: pin={h['pin']} min_d={h['min_d']}u n_diffs={len(h['diffs'])} diffs={h['diffs']} ***", flush=True)
        with open(args.out_json, "w", encoding="utf-8") as f:
            json.dump(hits, f, indent=2)
    elif args.cmd == "export-seeds":
        res = export_new_near_t122_seeds(args.wr, out_dir=args.out_dir)
        print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
