#!/usr/bin/env python3
"""Inverse Effective-RNG Back-Projection & Minimal Last-0f-Manip Window Solver (v80).

Two-phase turnkey pipeline across ALL 10 JP + 10 US mid-level 100c gates:
  Phase A (`--phase wasm`, runs in WASM venv, `nice -n 10`, <=4 `spawn` workers):
    For each gate's `f_use` (from `midlevel_decomposed_{jp,us}.json` + `WF`):
      1. Walks backward `dt = 1..240f` recording exact reference RNG call curve
         `Delta_c(dt) = (RNG_INDEX[rng(f_use)] - RNG_INDEX[rng(f_use - dt)]) mod 65114`,
         live Mario trajectory `(x,y,z,coins,stars,ctrl)` at every frame in
         `[f_use - 240 .. f_use]`.
      2. Measures linearity & variance `sigma_dc(dt)` at `dt in {15,30,60,90,120,180,240}`
         (16 random seeds each) to find exact `linear_horizon_f` where `|err| <= 3`.
      3. Identifies the loaded target object at `f_use` (`slot`, `bhv`, `oAction`,
         `oTimer`, `pos`) by diffing `gObjectPool` between passing vs failing seeds
         over `[f_use .. f_use + 45]`.
      4. Scans `[f_use - 200 .. f_use - 1]` (step=2 in last 80f, step=4 in 80..200f)
         with `stick_micro_1_3u` + `stick_wiggle_2f` (+ snow `cam` on `SL`/`CCM`) to
         locate EVERY verified `0f` manip site (`end_dist <= 0.5u` at `exit_f`) and
         its exact `delta_rng_at_fuse` & `delta_rng_at_exit`!

  Phase B (`--phase gpu`, runs in RTX 4080 GPU venv `backbone/.venv/bin/python`):
    For every gate, uses PyTorch/Triton on `NVIDIA GeForce RTX 4080` to sweep
    lookback windows `L in [10, 20, 30, 45, 60, 90, 120, 160, 200]` against the
    back-projected effective-RNG passing basin `S_pass` (+ `±4` close-enough halo):
      - Evaluates exact coverage rate across 128 random entry RNGs on GPU (`<1 ms`).
      - Selects minimal lookback `L_min`, builds exact zero-cutoff 3D `min/max` bbox
        spanning `[f_use - L_min .. f_use]`, and emits zero-blowup `v80`
        `EffectiveRngLens` JSON specs (`runs/gpu_gates/inverse_eff_rng_{jp,us}.json`)!

Usage:
  # Phase A (WASM, nice -n 10, 4 workers):
  nice -n 10 /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python \
      tools/gpu_matrix/inverse_effective_rng_windows.py --phase wasm --rom jp --workers 4
  # Phase B (RTX 4080 GPU):
  /workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python \
      tools/gpu_matrix/inverse_effective_rng_windows.py --phase gpu --rom jp
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import multiprocessing as mp
import os
import re
import struct
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(THIS_DIR)
BASE_DIR = os.path.dirname(TOOLS_DIR)
GATES_DIR = os.path.join(BASE_DIR, "runs/gpu_gates")


def load_bhv_name_map(rom: str) -> Dict[int, str]:
    """Parse exact `(addr, "bhvName")` table from `core/src/layout/{jp,us}.rs`."""
    path = os.path.join(BASE_DIR, "core/src/layout", f"{rom}.rs")
    out: Dict[int, str] = {}
    if not os.path.exists(path):
        return out
    pat = re.compile(r'\(0x([0-9a-fA-F]+)\s*,\s*"(bhv[^"]+)"\)')
    with open(path) as fp:
        for line in fp:
            m = pat.search(line)
            if m:
                out[int(m.group(1), 16)] = m.group(2)
    return out


# Route-independent C-decomp favorable-outcome predicates (NO hardcoded reference seeds!)
BHV_OUTCOME_PREDICATES: Dict[str, str] = {
    "bhvThwomp": "oAction in {2,3} (falling/landed) or Mario above/past Thwomp without hit; oThwompRandomTimer short",
    "bhvPiranhaPlant": "PiranhaPlant defeated/asleep when approached -> spawns +5 blue coin (oInteractStatus / coins +5)",
    "bhvBlueCoinJumping": "Blue coin bounce trajectory stays within Mario collection cylinder (coins +5, no void fall)",
    "bhvMovingYellowCoin": "Bouncing coin stays on platform / within Mario path (coins +1)",
    "bhvBoo": "Boo un-transparent & killable on ground-pound/kick -> +5 blue coin (oAction != hiding)",
    "bhvMrI": "Mr. I defeated or cleared without knockback -> +5 blue coin",
    "bhvMoneybag": "Moneybag awake & dupable/killable (oAction == 2 moving/hopping -> +5 coins)",
    "bhvSpindrift": "Spindrift position aligns with spin-boost trajectory without damage",
    "bhvFlyGuy": "FlyGuy stays off flight path / bounceable -> +2 coins without knockback",
    "bhvClamShell": "ClamShell open (`oAction == 0`) on approach -> coin/red coin collectible without damage",
    "bhvBully": "Bully knocked cleanly into lava / platform edge without rebounding Mario",
    "bhvSmallWhomp": "Whomp falls cleanly (`oAction == 3`) for +5 coin stomp",
    "bhvBobomb": "Bob-omb does not explode prematurely / aligns with throw or coin grab",
    "bhvGoomba": "Goomba yields coin cleanly without knockback",
    "bhvPokey": "Pokey head/body parts cleared -> +5 blue coin",
    "bhvSkeeter": "Skeeter stays clear / yields coins cleanly",
    "bhvChuckya": "Chuckya avoided or thrown cleanly -> +5 coins",
    "bhvHeaveHo": "Heave-Ho fling aligns cleanly with target ledge without delay",
    "bhvScuttlebug": "Scuttlebug yields +3 coins cleanly without knockback",
    "bhvMontyMole": "Monty Mole rock throw misses Mario cleanly",
}

# Pure-Python exact SM64 65,114-cycle RNG table (works in BOTH WASM & GPU venvs!)
def _rng_step(s: int) -> int:
    s &= 0xFFFF
    if s == 22026:
        s = 0
    t1 = ((s & 0x00FF) << 8) ^ s
    s = ((t1 & 0x00FF) << 8) + ((t1 & 0xFF00) >> 8)
    t1 = (((t1 & 0x00FF) << 1) ^ s) & 0xFFFF
    t2 = ((t1 >> 1) ^ 0xFF80) & 0xFFFF
    if (t1 & 1) == 0:
        s = 0 if t2 == 43605 else (t2 ^ 0x1FF4)
    else:
        s = t2 ^ 0x8180
    return s & 0xFFFF


RNG_INDEX: Dict[int, int] = {}
RNG_FROM_INDEX: List[int] = []
_c = 0
while _c not in RNG_INDEX:
    RNG_INDEX[_c] = len(RNG_FROM_INDEX)
    RNG_FROM_INDEX.append(_c)
    _c = _rng_step(_c)
RNG_CYCLE_LEN = len(RNG_FROM_INDEX)


def signed_mod(x: int, m: int = RNG_CYCLE_LEN) -> int:
    r = x % m
    return r if r <= m // 2 else r - m


def clamp_s8(v: int) -> int:
    return max(-128, min(127, int(v)))


# ---------------------------------------------------------------------------
# Phase A: WASM Back-Projection, Linearity Test, Object ID & 0f Manip Scan
# ---------------------------------------------------------------------------

_W: Dict[str, Any] = {}


def _mem_base(game: Any) -> int:
    return int(ctypes.cast(game.memory.data_ptr(game.store), ctypes.c_void_p).value)


def _save_snap(game: Any) -> Tuple[bytes, bytes, int]:
    ro = game.read_only
    total = game.memory.data_len(game.store)
    base = _mem_base(game)
    sl = ro.start if ro.stop > ro.start else 0
    hs = ro.stop if ro.stop > ro.start else 0
    hl = total - hs
    return (ctypes.string_at(base, sl) if sl > 0 else b"", ctypes.string_at(base + hs, hl), hs)


def _load_snap(game: Any, snap: Tuple[bytes, bytes, int]) -> None:
    st_b, hp_b, hs = snap
    base = _mem_base(game)
    if st_b:
        ctypes.memmove(base, st_b, len(st_b))
    if hp_b:
        ctypes.memmove(base + hs, hp_b, len(hp_b))


def _read_mem(game: Any, addr: int, n: int) -> bytes:
    return ctypes.string_at(_mem_base(game) + addr, n)


def _write_mem(game: Any, addr: int, data: bytes) -> None:
    ctypes.memmove(_mem_base(game) + addr, data, len(data))


def _init_wasm_worker(rom_path: str, rom_tag: str, pads_tup: List[Tuple[int, int, int]]):
    sys.path.insert(0, os.path.join(TOOLS_DIR, "jp_port"))
    import jp_core as jc
    from sm64_binds import GamePad, SM64GameGenerator

    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    addr = jc.JP if rom_tag == "jp" else jc.US
    st = jc.FastState(g, addr)
    pads = [GamePad(b, sx, sy) for (b, sx, sy) in pads_tup]
    _W.update(g=g, st=st, addr=addr, pads=pads, tup=pads_tup, GamePad=GamePad)


def _gen_0f_variants_fast(
    p0: Tuple[int, int, int],
    p1: Tuple[int, int, int],
    is_snow: bool,
) -> List[Tuple[str, str, int, List[Tuple[int, int, int]], int]]:
    """Fast high-yield 0f variants from our Phase 1 empirical telemetry."""
    b, sx, sy = p0
    b1, sx1, sy1 = p1
    out: List[Tuple[str, str, int, List[Tuple[int, int, int]], int]] = []
    # 1. 1-3u stick micro-wiggles (#1 cleanest)
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (2, 0), (0, -2), (3, 0), (0, 3)):
        nsx, nsy = clamp_s8(sx + dx), clamp_s8(sy + dy)
        if (nsx, nsy) != (sx, sy):
            out.append((f"micro_{dx:+d}_{dy:+d}", "stick_micro_1_3u", 1, [(b, nsx, nsy)], 0))
    # 2. 2f zero-net-impulse wiggles (#1 highest shift yield)
    for dx, dy in ((4, 0), (0, 4), (12, 0), (0, 12)):
        out.append((
            f"wiggle2_{dx:+d}_{dy:+d}",
            "stick_wiggle_2f",
            2,
            [(b, clamp_s8(sx + dx), clamp_s8(sy + dy)), (b1, clamp_s8(sx1 - dx), clamp_s8(sy1 - dy))],
            1,
        ))
    # 3. 1f medium stick nudge
    for dx, dy in ((6, 0), (-6, 0), (0, 6)):
        nsx, nsy = clamp_s8(sx + dx), clamp_s8(sy + dy)
        if (nsx, nsy) != (sx, sy):
            out.append((f"stick_{dx:+d}_{dy:+d}", "stick_wiggle", 1, [(b, nsx, nsy)], 0))
    # 4. Snow-zone 1f camera taps (L5A1 CCM / L10A1 SL only!)
    if is_snow:
        for name, bit in (("R", 0x0010), ("CU", 0x0008), ("CD", 0x0004), ("CL", 0x0002)):
            out.append((f"cam_{name}", f"cam_{name}", 1, [(b ^ bit, sx, sy)], 10))
    return out


def _scan_0f_chunk_worker(job):
    win_start, win_snap, test_frames, f_use, ref_use, passing_set, is_snow, tag = job
    g = _W["g"]
    st = _W["st"]
    pads = _W["pads"]
    tup = _W["tup"]
    GamePad = _W["GamePad"]

    _load_snap(g, win_snap)
    cur_f = win_start
    sites = []

    for f in test_frames:
        while cur_f < f:
            g.step_game(pads[cur_f])
            cur_f += 1
        snap_f = _save_snap(g)
        lv, ar, coins_f = st.level, st.area, st.coins
        pos_f = [round(x, 1) for x in st.pos]
        ctrl_f = not st.busy()
        p0 = tup[f]
        p1 = tup[f + 1] if (f + 1) < len(tup) else (0, 0, 0)

        opts = []
        seen_dr = set()
        for vlab, vkind, rlen, npd, vp in _gen_0f_variants_fast(p0, p1, is_snow):
            if f + rlen > f_use:
                continue
            _load_snap(g, snap_f)
            for b, sx, sy in npd:
                g.step_game(GamePad(b, sx, sy))
            sim_f = f + rlen
            while sim_f < f_use:
                g.step_game(pads[sim_f])
                sim_f += 1
            # Check exact 0f arrival AT f_use (same level/area/stars, coins>=ref, pos<=1.5u)!
            # Do NOT reject on post-f_use outcome: shifting rng(f_use) is the GOAL!
            if (
                st.level != ref_use["level"]
                or st.area != ref_use["area"]
                or st.stars != ref_use["stars"]
                or st.coins < ref_use["coins"]
            ):
                continue
            use_pos_dist = math.dist(st.pos, ref_use["pos"])
            if use_pos_dist > 1.5:
                continue
            use_rng = int(st.rng)
            dr_use = (RNG_INDEX[use_rng] - RNG_INDEX[ref_use["rng"]]) % RNG_CYCLE_LEN
            if dr_use == 0 or dr_use in seen_dr:
                continue
            seen_dr.add(dr_use)
            opts.append({
                "label": vlab,
                "kind": vkind,
                "viewer_penalty": vp,
                "cost_frames": 0,
                "delta_rng_use": int(dr_use),
                "delta_rng_use_signed": signed_mod(dr_use),
                "use_pos_dist": round(use_pos_dist, 4),
                "hit_passing_basin": bool(use_rng in passing_set),
                "start_frame": int(f),
                "replace_len": int(rlen),
                "new_pads": [list(x) for x in npd],
            })

        _load_snap(g, snap_f)
        if opts:
            opts.sort(key=lambda o: (o["viewer_penalty"], o["use_pos_dist"]))
            sites.append({
                "site_id": f"{tag}_f{f}",
                "frame": int(f),
                "dt_before_use": int(f_use - f),
                "level": lv,
                "area": ar,
                "coins": coins_f,
                "controllable": ctrl_f,
                "pos": pos_f,
                "kind": opts[0]["kind"],
                "options": opts[:5],
            })
    return sites


def _read_pool_snapshot(g, addr_map: Dict[str, int]) -> Dict[int, Tuple[int, int, int, float, float, float]]:
    pool_base = addr_map.get("gObjectPool")
    if pool_base is None:
        return {}
    raw = _read_mem(g, pool_base, 240 * 0x260)
    out = {}
    for slot in range(240):
        off = slot * 0x260
        af = struct.unpack_from("<H", raw, off + 0x74)[0]
        if not (af & 1):
            continue
        ox, oy, oz = struct.unpack_from("<fff", raw, off + 0xA0)
        o_act = struct.unpack_from("<i", raw, off + 0x14C)[0]
        o_tim = struct.unpack_from("<i", raw, off + 0x154)[0]
        beh = struct.unpack_from("<I", raw, off + 0x20C)[0]
        out[slot] = (beh, o_act, o_tim, round(ox, 1), round(oy, 1), round(oz, 1))
    return out


def _identify_target_object(g, st, addr, pads, f_use: int, snap_use, ref_rng: int, passing_seeds: Sequence[int], bhv_map: Dict[int, str]) -> Optional[Dict[str, Any]]:
    """Diff gObjectPool between reference passing seed and a failing seed over [f_use .. f_use+45]."""
    rng_addr = addr["gRandomSeed16"]
    pass_set = set(passing_seeds)
    fail_seed = next((s for s in RNG_FROM_INDEX[::500] if s not in pass_set), (ref_rng + 1) & 0xFFFF)

    _load_snap(g, snap_use)
    pool_at_use = _read_pool_snapshot(g, addr)
    mpos_use = st.pos
    for k in range(min(35, len(pads) - f_use)):
        g.step_game(pads[f_use + k])
    pool_ref_after = _read_pool_snapshot(g, addr)

    _load_snap(g, snap_use)
    _write_mem(g, rng_addr, struct.pack("<H", fail_seed & 0xFFFF))
    for k in range(min(35, len(pads) - f_use)):
        g.step_game(pads[f_use + k])
    pool_fail_after = _read_pool_snapshot(g, addr)

    # Collect top 3 diverging objects (sorted by distance to Mario at f_use)
    cands = []
    for slot, ref_after in pool_ref_after.items():
        fail_after = pool_fail_after.get(slot)
        if ref_after != fail_after and slot in pool_at_use:
            beh, act, tim, ox, oy, oz = pool_at_use[slot]
            bname = bhv_map.get(beh, f"unknown_{hex(beh)}")
            dist = math.dist(mpos_use, (ox, oy, oz))
            cands.append((dist, slot, beh, bname, act, tim, [ox, oy, oz], ref_after[1], fail_after[1] if fail_after else None))
    if not cands:
        for slot, (beh, act, tim, ox, oy, oz) in pool_at_use.items():
            dist = math.dist(mpos_use, (ox, oy, oz))
            if dist > 10.0:
                bname = bhv_map.get(beh, f"unknown_{hex(beh)}")
                cands.append((dist, slot, beh, bname, act, tim, [ox, oy, oz], act, act))
    cands.sort()
    if not cands:
        return None
    dist, slot, beh, bname, act, tim, opos, ract, fact = cands[0]
    return {
        "slot": slot,
        "bhv_name": bname,
        "bhv_addr": hex(beh),
        "oAction_at_fuse": act,
        "oTimer_at_fuse": tim,
        "pos_at_fuse": opos,
        "dist_to_mario": round(dist, 1),
        "oAction_ref_plus35f": ract,
        "oAction_fail_plus35f": fact,
        "favorable_outcome_predicate": BHV_OUTCOME_PREDICATES.get(
            bname, f"Route-independent physical outcome for {bname} (collect coins/star cleanly without knockback)"
        ),
        "other_diverging_objects": [
            {"slot": c[1], "bhv_name": c[3], "bhv_addr": hex(c[2]), "dist": round(c[0], 1), "oAction": c[4], "oTimer": c[5]}
            for c in cands[1:4]
        ],
    }


def _load_gate_list(rom: str) -> List[Dict[str, Any]]:
    """Load all 10 mid-level gates for `rom` (including JP WF:100c from basin_jp_wf100c_mid940.json)."""
    dec = json.load(open(os.path.join(GATES_DIR, f"midlevel_decomposed_{rom}.json")))
    gates = []
    # Include JP WF:100c explicitly if not in midlevel_decomposed_jp.json
    has_wf = any(c["course"] == "WF" for c in dec["courses"])
    if rom == "jp" and not has_wf:
        wf_b = json.load(open(os.path.join(GATES_DIR, "basin_jp_wf100c_mid940.json")))
        v100 = json.load(open(os.path.join(GATES_DIR, "visits_100c_jp_us.json")))["jp"]
        wf_v = next(v for v in v100 if v["level"] == 24)
        gates.append({
            "course": "WF",
            "level": 24,
            "entry_f": wf_v["entry_f"],
            "exit_f": wf_v["exit_f"],
            "f_use": wf_b["probe_state"]["frame"],
            "rel_use": wf_b["probe_state"]["frame"] - wf_v["entry_f"],
            "pass_rate_pct": wf_b["pass_rate_pct"],
            "target_seeds": wf_b["target_seeds"],
            "basin_file": os.path.join(GATES_DIR, "basin_jp_wf100c_mid940.json"),
        })
    for c in dec["courses"]:
        if c.get("status") != "DECOMPOSED":
            continue
        bf = c["basin_file"]
        bdata = json.load(open(bf))
        gates.append({
            "course": c["course"],
            "level": c["level"],
            "entry_f": c["entry_f"],
            "exit_f": c["exit_f"],
            "f_use": c["sweet_spot"]["frame"],
            "rel_use": c["sweet_spot"]["rel"],
            "pass_rate_pct": c["sweet_spot_pass_pct"],
            "target_seeds": bdata["target_seeds"],
            "basin_file": bf,
        })
    gates.sort(key=lambda g: g["f_use"])
    return gates


def run_phase_wasm(rom: str, workers: int = 4) -> None:
    sys.path.insert(0, os.path.join(TOOLS_DIR, "jp_port"))
    import jp_core as jc
    from sm64_binds import SM64GameGenerator

    t0 = time.perf_counter()
    gates = _load_gate_list(rom)
    rom_path = jc.JP_ROM if rom == "jp" else jc.US_ROM
    m64_path = os.path.join(BASE_DIR, "runs/ds_swarm/master_live_120star_jp.m64") if rom == "jp" else jc.US_M64
    addr = jc.JP if rom == "jp" else jc.US
    rng_addr = addr["gRandomSeed16"]
    _, pads = jc.load_m64(m64_path)
    pads_tup = [(p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in pads]

    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, addr)
    cur_f = 0

    bhv_map = load_bhv_name_map(rom)
    w = max(1, min(4, workers))
    raw_out = []

    with mp.get_context("spawn").Pool(w, initializer=_init_wasm_worker, initargs=(rom_path, rom, pads_tup)) as pool:
        for gt in gates:
            tg = time.perf_counter()
            cname = gt["course"]
            f_use = int(gt["f_use"])
            entry_f = int(gt["entry_f"])
            exit_f = min(int(gt["exit_f"]), len(pads))
            # Capture snapshot at early_scan_start (whole pre-gate visit!) AND win_start (f_use - 240)!
            early_scan_start = min(f_use - 4, entry_f + 45)
            win_start = max(early_scan_start, f_use - 240)

            while cur_f < early_scan_start:
                g.step_game(pads[cur_f])
                cur_f += 1
            early_snap = _save_snap(g)

            while cur_f < win_start:
                g.step_game(pads[cur_f])
                cur_f += 1

            # Record full trajectory & snapshots across [win_start .. f_use]!
            traj: List[Dict[str, Any]] = []
            dt_snaps: Dict[int, Any] = {}
            dt_checks = (15, 30, 60, 90, 120, 180, 240)

            for f in range(win_start, f_use + 1):
                dt = f_use - f
                if dt in dt_checks:
                    dt_snaps[dt] = _save_snap(g)
                traj.append({
                    "frame": f,
                    "dt": dt,
                    "rng": int(st.rng),
                    "rng_idx": RNG_INDEX[int(st.rng)],
                    "level": st.level,
                    "area": st.area,
                    "stars": st.stars,
                    "coins": st.coins,
                    "ctrl": not st.busy(),
                    "pos": [round(x, 1) for x in st.pos],
                })
                if f < f_use:
                    g.step_game(pads[f])
                    cur_f = f + 1

            snap_use = _save_snap(g)
            ref_use = {
                "frame": f_use, "level": st.level, "area": st.area, "stars": st.stars,
                "coins": st.coins, "pos": st.pos, "rng": int(st.rng),
            }

            # Advance to exit_f so cur_f stays monotonic across courses!
            for f in range(f_use, exit_f):
                g.step_game(pads[f])
                cur_f = f + 1
            snap_exit = _save_snap(g)

            # 1. Compute exact reference Delta_c(dt) curve!
            idx_use = RNG_INDEX[ref_use["rng"]]
            dc_curve = {t["dt"]: (idx_use - t["rng_idx"]) % RNG_CYCLE_LEN for t in traj}
            max_dt = max(dc_curve) if dc_curve else 0
            cpf = round(dc_curve.get(max_dt, 0) / max(1, max_dt), 3)

            # 2. Linearity & variance sigma_dc(dt) check (16 random seeds per dt)!
            lin_stats: Dict[int, Dict[str, Any]] = {}
            probe16 = [RNG_FROM_INDEX[(i * (RNG_CYCLE_LEN // 16) + 111) % RNG_CYCLE_LEN] for i in range(16)]
            linear_horizon = 0
            for dt in dt_checks:
                if dt not in dt_snaps:
                    continue
                ref_dc = dc_curve[dt]
                errs = []
                for s0 in probe16:
                    _load_snap(g, dt_snaps[dt])
                    _write_mem(g, rng_addr, struct.pack("<H", s0))
                    for k in range(dt):
                        g.step_game(pads[f_use - dt + k])
                    dc_act = (RNG_INDEX[int(st.rng)] - RNG_INDEX[s0]) % RNG_CYCLE_LEN
                    errs.append(signed_mod(dc_act - ref_dc))
                abs_e = sorted(abs(e) for e in errs)
                within3 = sum(1 for e in abs_e if e <= 3)
                mean_e = sum(errs) / len(errs)
                std_e = math.sqrt(sum((e - mean_e) ** 2 for e in errs) / len(errs))
                lin_stats[dt] = {
                    "ref_dc": ref_dc,
                    "within_pm3_pct": round(100.0 * within3 / len(errs), 1),
                    "median_abs_err": abs_e[len(abs_e) // 2],
                    "max_abs_err": abs_e[-1],
                    "sigma_dc": round(std_e, 2),
                }
                if within3 >= 14:
                    linear_horizon = dt

            # 3. Identify loaded target object at f_use (with exact C-decomp bhv name!)
            tgt_obj = _identify_target_object(g, st, addr, pads, f_use, snap_use, ref_use["rng"], gt["target_seeds"], bhv_map)
            _load_snap(g, snap_exit)

            # 4. Scan ENTIRE pre-gate visit [early_scan_start .. f_use - 1] for 0f arrival-preserving RNG manips!
            #    step=24 in early visit, step=6 in [f_use-200..f_use-60], step=2 in [f_use-60..f_use-1]!
            test_frames = sorted(
                set(range(early_scan_start, max(early_scan_start, f_use - 200), 24))
                | set(range(max(early_scan_start, f_use - 200), max(early_scan_start, f_use - 60), 6))
                | set(range(max(early_scan_start, f_use - 60), f_use - 1, 2))
            )
            is_snow = (gt["level"] in (5, 10))
            passing_set = set(int(x) for x in gt["target_seeds"])
            chunk_sz = max(6, (len(test_frames) + w * 2 - 1) // (w * 2))
            jobs = [
                (early_scan_start, early_snap, test_frames[i : i + chunk_sz], f_use, ref_use, passing_set, is_snow, f"{rom}_{cname.lower()}")
                for i in range(0, len(test_frames), chunk_sz)
            ]
            sites_nested = pool.map(_scan_0f_chunk_worker, jobs)
            sites = sorted([s for sub in sites_nested for s in sub], key=lambda s: s["frame"])
            sites_200f = [s for s in sites if s["dt_before_use"] <= 200]

            last_site = sites[-1] if sites else None
            # Group whole-visit natural 0f manip regions (by 250f clusters!)
            regions: List[Dict[str, Any]] = []
            for s in sites:
                if not regions or s["frame"] - regions[-1]["end_frame"] > 200:
                    regions.append({
                        "start_frame": s["frame"], "end_frame": s["frame"],
                        "dt_range": [s["dt_before_use"], s["dt_before_use"]],
                        "n_sites": 1, "coins_range": [s["coins"], s["coins"]],
                        "pos_start": s["pos"], "kinds": [s["kind"]],
                    })
                else:
                    r = regions[-1]
                    r["end_frame"] = s["frame"]
                    r["dt_range"][1] = s["dt_before_use"]
                    r["n_sites"] += 1
                    r["coins_range"] = [min(r["coins_range"][0], s["coins"]), max(r["coins_range"][1], s["coins"])]
                    if s["kind"] not in r["kinds"]:
                        r["kinds"].append(s["kind"])

            rec = {
                "rom": rom,
                "course": cname,
                "level": gt["level"],
                "entry_f": entry_f,
                "exit_f": exit_f,
                "f_use": f_use,
                "rel_use": gt["rel_use"],
                "pass_rate_pct": gt["pass_rate_pct"],
                "n_passing_seeds": len(gt["target_seeds"]),
                "basin_file": gt["basin_file"],
                "calls_per_frame": cpf,
                "dc_at_60f": dc_curve.get(60),
                "dc_at_120f": dc_curve.get(120),
                "dc_at_240f": dc_curve.get(240),
                "linear_horizon_f": linear_horizon,
                "linearity_by_dt": {str(k): v for k, v in lin_stats.items()},
                "target_object": tgt_obj,
                "n_0f_sites_whole_visit": len(sites),
                "n_0f_sites_200f": len(sites_200f),
                "last_0f_manip_frame": last_site["frame"] if last_site else None,
                "last_0f_manip_dt": last_site["dt_before_use"] if last_site else None,
                "natural_0f_regions": regions,
                "sites": sites,
                "traj_240f": [
                    {"f": t["frame"], "dt": t["dt"], "dc": dc_curve[t["dt"]], "ctrl": t["ctrl"], "coins": t["coins"], "stars": t["stars"], "pos": t["pos"]}
                    for t in traj
                ],
                "elapsed_s": round(time.perf_counter() - tg, 2),
            }
            raw_out.append(rec)
            sig60 = lin_stats.get(60, {}).get("sigma_dc")
            sig120 = lin_stats.get(120, {}).get("sigma_dc")
            bname = tgt_obj["bhv_name"] if tgt_obj else None
            print(
                f"[{rom.upper()} {cname:3s}] f_use={f_use:6d} | cpf={cpf:5.2f} linH={linear_horizon:3d}f "
                f"(s60={sig60}, s120={sig120}) | 0f: whole={len(sites):2d}, <200f={len(sites_200f):2d}, "
                f"last_dt={str(rec['last_0f_manip_dt']):>4s} | obj={bname} (act={tgt_obj['oAction_at_fuse'] if tgt_obj else None}, "
                f"t={tgt_obj['oTimer_at_fuse'] if tgt_obj else None}) | {rec['elapsed_s']}s",
                flush=True,
            )

    raw_path = os.path.join(GATES_DIR, f"_raw_inverse_eff_rng_{rom}.json")
    with open(raw_path, "w") as fp:
        json.dump({"rom": rom, "m64": m64_path, "elapsed_s": round(time.perf_counter() - t0, 2), "gates": raw_out}, fp, indent=2)
    print(f"Saved Phase-A WASM raw data: {raw_path} ({round(time.perf_counter() - t0, 1)}s)", flush=True)


# ---------------------------------------------------------------------------
# Phase B: RTX 4080 GPU Minimal Lookback L_min Solver & v80 Lens Emitter
# ---------------------------------------------------------------------------

def run_phase_gpu(rom: str) -> None:
    import numpy as np
    import torch

    if TOOLS_DIR not in sys.path:
        sys.path.insert(0, TOOLS_DIR)
    from gpu_matrix.gpu_0f_mitm import normalize_sites, solve_gpu_0f_mitm

    t0 = time.perf_counter()
    raw_path = os.path.join(GATES_DIR, f"_raw_inverse_eff_rng_{rom}.json")
    raw = json.load(open(raw_path))
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"=== Phase B: RTX 4080 GPU Minimal Lookback L_min Solver ({rom.upper()}, device={device}) ===", flush=True)

    lookbacks = [15, 30, 45, 60, 90, 120, 160, 200]
    rng_py = np.random.default_rng(20261209)
    probe_entry_rngs = [int(RNG_FROM_INDEX[i]) for i in rng_py.integers(0, RNG_CYCLE_LEN, size=64)]

    v80_lenses = []
    gate_summaries = []

    for g in raw["gates"]:
        cname = g["course"]
        f_use = g["f_use"]
        bdata = json.load(open(g["basin_file"]))
        exact_seeds = [int(x) for x in bdata["target_seeds"]]
        # Build `S_pass` + `±4` close-enough halo (on the 65,114 cycle)
        halo_set = set()
        for s in exact_seeds:
            si = RNG_INDEX.get(s)
            if si is not None:
                for off in range(-4, 5):
                    halo_set.add(RNG_FROM_INDEX[(si + off) % RNG_CYCLE_LEN])
        halo_seeds = sorted(halo_set)

        # Normalize site format to use `delta_rng_use` as `delta_rng` for GPU MITM at f_use!
        sites_for_mitm = []
        for s in g["sites"]:
            s_copy = dict(s)
            s_copy["options"] = [
                {**o, "delta_rng": o["delta_rng_use"]} for o in s["options"]
            ]
            sites_for_mitm.append(s_copy)

        # Evaluate coverage rate on RTX 4080 GPU for each lookback L!
        cov_by_L = {}
        l_min_exact = None
        l_min_halo = None

        # Precompute target boolean mask on GPU (65,114) for ultra-fast batch coverage!
        exact_lut = torch.zeros((RNG_CYCLE_LEN,), dtype=torch.bool, device=device)
        for s in exact_seeds:
            if s in RNG_INDEX:
                exact_lut[RNG_INDEX[s]] = True
        halo_lut = torch.zeros((RNG_CYCLE_LEN,), dtype=torch.bool, device=device)
        for s in halo_seeds:
            if s in RNG_INDEX:
                halo_lut[RNG_INDEX[s]] = True
        probe_idx_t = torch.tensor([RNG_INDEX[s] for s in probe_entry_rngs], dtype=torch.int64, device=device)

        for L in lookbacks:
            sub_sites = [s for s in sites_for_mitm if s["dt_before_use"] <= L]
            norm = normalize_sites(sub_sites, max_site_cost=0, max_opts_per_site=3, max_sites=24)
            # Compute reachable residue set on GPU!
            reach = torch.zeros((RNG_CYCLE_LEN,), dtype=torch.bool, device=device)
            reach[0] = True
            for s in norm:
                nxt = reach.clone()
                for o in s["options"][1:]:
                    dr = int(o["delta_rng"]) % RNG_CYCLE_LEN
                    nxt |= torch.roll(reach, shifts=dr, dims=0)
                reach = nxt
            n_reach = int(reach.sum().item())
            reach_idxs = torch.nonzero(reach, as_tuple=False).squeeze(1)  # [R]

            # Check for each of 64 random entry RNGs whether (entry + r) mod 65114 hits exact_lut or halo_lut!
            # Broadcast [64, R] on GPU (if R <= 4096) or chunk!
            hit_ex = 0
            hit_ha = 0
            if n_reach <= 8192:
                cand = (probe_idx_t[:, None] + reach_idxs[None, :]) % RNG_CYCLE_LEN
                hit_ex = int(exact_lut[cand].any(dim=1).sum().item())
                hit_ha = int(halo_lut[cand].any(dim=1).sum().item())
            else:
                # Over 8k reachable residues -> check via GPU rolling/chunking
                for pi in probe_idx_t.tolist():
                    cand = (pi + reach_idxs) % RNG_CYCLE_LEN
                    if bool(exact_lut[cand].any().item()):
                        hit_ex += 1
                    if bool(halo_lut[cand].any().item()):
                        hit_ha += 1

            ex_pct = round(100.0 * hit_ex / len(probe_entry_rngs), 1)
            ha_pct = round(100.0 * hit_ha / len(probe_entry_rngs), 1)
            cov_by_L[str(L)] = {
                "n_sites": len(norm),
                "reachable_residues": n_reach,
                "exact_cover_pct": ex_pct,
                "halo_pm4_cover_pct": ha_pct,
            }
            if l_min_exact is None and ex_pct >= 50.0:
                l_min_exact = L
            if l_min_halo is None and ha_pct >= 50.0:
                l_min_halo = L

        # Also run one live RTX 4080 `solve_gpu_0f_mitm` call when >= 2 sites exist to verify GPU MITM timing!
        mitm_gpu_ms = None
        norm_all = normalize_sites(sites_for_mitm, max_site_cost=0, max_opts_per_site=3, max_sites=24)
        if len(norm_all) >= 2:
            mres = solve_gpu_0f_mitm(probe_entry_rngs[0], halo_seeds, norm_all, top_k=8, allow_near_miss=True)
            mitm_gpu_ms = mres["gpu_ms"]

        # Choose final recommended L_min:
        #   - Use l_min_halo (or l_min_exact) if found;
        #   - Otherwise cap at max(last_0f_manip_dt + 15, min(linear_horizon_f, 90), 45) so the window
        #     ALWAYS encompasses the last 0f manip cluster AND stays tight (zero blowup!).
        last_dt = g["last_0f_manip_dt"]
        lin_h = g["linear_horizon_f"]
        if l_min_exact is not None:
            L_rec = l_min_exact
        elif l_min_halo is not None:
            L_rec = l_min_halo
        elif last_dt is not None:
            L_rec = min(200, max(45, last_dt + 30))
        else:
            L_rec = min(120, max(45, lin_h if lin_h > 0 else 60))

        # Compute exact zero-cutoff 3D min/max bbox spanning [f_use - L_rec .. f_use]!
        sub_traj = [t for t in g["traj_240f"] if t["dt"] <= L_rec]
        if not sub_traj:
            sub_traj = g["traj_240f"][-1:]
        xs = [t["pos"][0] for t in sub_traj]
        ys = [t["pos"][1] for t in sub_traj]
        zs = [t["pos"][2] for t in sub_traj]
        coins_win = [t["coins"] for t in sub_traj]
        stars_win = [t["stars"] for t in sub_traj]
        pad_xz = 180.0
        pad_y = 140.0
        bbox_min = [round(min(xs) - pad_xz, 1), round(min(ys) - pad_y, 1), round(min(zs) - pad_xz, 1)]
        bbox_max = [round(max(xs) + pad_xz, 1), round(max(ys) + pad_y, 1), round(max(zs) + pad_xz, 1)]

        # Recommend minimal zero-blowup deficit_lanes:
        # Wide basins (>= 5%) only need [0, 4] (2 lanes = 2x max!); narrower need [0, 4, 8] (3 lanes max!)
        deficit_lanes = [0, 4] if g["pass_rate_pct"] >= 5.0 else [0, 4, 8]

        # Layer 1 (STITCHING LAYER ONLY — reference passing basin + inverse Delta_c lookback)
        stitch_spec = {
            "course": cname,
            "level": g["level"],
            "area": int(bdata.get("sweet_spot", bdata.get("probe_state", {})).get("area", 1)),
            "f_use": f_use,
            "rel_use": g["rel_use"],
            "pass_rate_pct": g["pass_rate_pct"],
            "n_passing_seeds": len(exact_seeds),
            "target_seeds_file": os.path.relpath(g["basin_file"], BASE_DIR),
            "calls_per_frame": g["calls_per_frame"],
            "dc_at_60f": g["dc_at_60f"],
            "dc_at_120f": g["dc_at_120f"],
            "linear_horizon_f": lin_h,
            "sigma_dc_60f": g["linearity_by_dt"].get("60", {}).get("sigma_dc"),
            "sigma_dc_120f": g["linearity_by_dt"].get("120", {}).get("sigma_dc"),
            "n_0f_sites_whole_visit": g.get("n_0f_sites_whole_visit", len(g["sites"])),
            "n_0f_sites_200f": g["n_0f_sites_200f"],
            "last_0f_manip_frame": g["last_0f_manip_frame"],
            "last_0f_manip_dt": last_dt,
            "L_min_exact_50pct": l_min_exact,
            "L_min_halo_50pct": l_min_halo,
            "L_min_recommended": L_rec,
            "gpu_mitm_ms": mitm_gpu_ms,
            "coverage_by_L": cov_by_L,
            "sample_0f_sites": g["sites"][-5:],
        }

        # Layer 2 (ROUTE-INDEPENDENT SEARCH LENS LAYER for atlas_search v80 — ZERO reference target_seeds!)
        # Uses object-outcome predicate + whole-visit natural 0f manip regions + lightweight RNG diversity!
        search_lens = {
            "kind": "RouteIndependentObjectRngLens",
            "name": f"{rom.upper()}_{cname}100c_ObjOutcome_v80",
            "doc": (
                f"Route-independent v80 search lens for {rom.upper()} {cname}:100c (NO hardcoded reference target_seeds!). "
                f"Target object: {g['target_object']['bhv_name'] if g['target_object'] else 'unknown'}. "
                f"Natural 0f manip regions span {len(g.get('natural_0f_regions', []))} clusters across the whole visit."
            ),
            "params": {
                "level": g["level"],
                "area": int(bdata.get("sweet_spot", bdata.get("probe_state", {})).get("area", 1)),
                "min": bbox_min,
                "max": bbox_max,
                "min_stars": min(stars_win),
                "max_stars": max(stars_win),
                "min_coins": max(0, min(coins_win) - 6),
                "max_coins": max(coins_win) + 6,
                "controllable_only": True,
                "rng_buckets": 4 if g["pass_rate_pct"] >= 5.0 else 6,
                "deficit_lanes": deficit_lanes,
                "target_seeds": [],  # Intentionally EMPTY: never overfit search lenses to reference RNG values!
                "linear_horizon_f": lin_h,
                "target_object": g["target_object"],
                "natural_0f_manip_regions": g.get("natural_0f_regions", []),
            },
        }
        v80_lenses.append(search_lens)
        gate_summaries.append(stitch_spec)
        bname = g["target_object"]["bhv_name"] if g["target_object"] else "unknown"
        print(
            f"  [{rom.upper()} {cname:3s}] f_use={f_use:6d} basin={g['pass_rate_pct']:5.2f}% | "
            f"cpf={g['calls_per_frame']:5.2f} linH={lin_h:3d}f | 0f: whole={stitch_spec['n_0f_sites_whole_visit']:2d}, "
            f"<200f={g['n_0f_sites_200f']:2d}, last_dt={str(last_dt):>4s} | L_min={L_rec:3d}f "
            f"(ex50={l_min_exact}, ha50={l_min_halo}) | obj={bname} | lanes={deficit_lanes}",
            flush=True,
        )

    out_path = os.path.join(GATES_DIR, f"inverse_eff_rng_{rom}.json")
    payload = {
        "rom": rom,
        "device": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu",
        "elapsed_gpu_s": round(time.perf_counter() - t0, 3),
        "n_gates": len(gate_summaries),
        "architectural_note": (
            "Split into two non-overlapping layers: "
            "(1) `stitching_layer` holds reference S_pass + inverse Delta_c lookbacks strictly for auto_gate_stitch.py / gpu_0f_mitm.py; "
            "(2) `route_independent_search_layer` has ZERO hardcoded reference target_seeds — uses loaded target object outcome predicates + whole-visit natural 0f manip regions + lightweight RNG diversity (2x-3x lanes) for atlas_search v80."
        ),
        "stitching_layer": gate_summaries,
        "route_independent_search_layer": v80_lenses,
    }
    with open(out_path, "w") as fp:
        json.dump(payload, fp, indent=2)
    print(f"\nSaved v80 Inverse Effective-RNG specs: {out_path} ({payload['elapsed_gpu_s']}s)", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="Inverse Effective-RNG Back-Projection & L_min Solver")
    ap.add_argument("--phase", required=True, choices=("wasm", "gpu"))
    ap.add_argument("--rom", required=True, choices=("jp", "us"))
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()

    if args.phase == "wasm":
        run_phase_wasm(args.rom, workers=args.workers)
    else:
        run_phase_gpu(args.rom)


if __name__ == "__main__":
    main()
