#!/usr/bin/env python3
"""Exact RNG/GT `7310M` Transplant, Cross-Seed Survival Scorer & Multi-Run Portfolio (`rng_transplant.py`).

Production tool wired to live RTX 4080 Triton GPU Sidecar (`127.0.0.1:18099`, Op 8 `GPU_RNG_SCREEN`):
  1. Strict `--max-manip-frames` budget (default `40f`): never burns more hub-manip frames
     than a splice saves; searches ONLY the contiguous last Castle Hub block before course entry
     so `(gRandomSeed16, gGlobalTimer, gTTCSpeedSetting)` shift BEFORE course level-load!
  2. Exact SM64 65,114-cycle `random_u16()` distance + live RTX 4080 Op 8 screening.
  3. Parallel (<=4 cores `spawn`) early-abort `jp_core.LockstepSession` verbatim transplant
     verifier with exact `first_play_f` alignment + Frame-0 JP WASM verification.
  4. **Cross-Seed Survival Coverage Scorer & Multi-Run Portfolio (`--score-coverage`)**:
     Tests any candidate `.m64` (verbatim `7310M` transplant OR `atlas_search` explore/speedup run)
     across `K` shifted `(gRandomSeed16, gGlobalTimer)` entry seeds so a `+5f` route surviving
     50–100% of upstream seeds beats a brittle 1-seed TAS, and stores a multi-run basin portfolio.
  5. **`--export-matrix-seeds <dir>`**: exports GPU-ranked Frame-0 `.m64` seeds + `manifest.json`
     directly for `atlas_search --matrix-seeds <dir>` (e.g. `V101 TTC_SPEED_RANDOM`).
"""

from __future__ import annotations

import argparse
from concurrent.futures import ProcessPoolExecutor
import json
import math
import multiprocessing
import os
import socket
import struct
import sys
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple
import numpy as np

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(THIS_DIR)
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

from gpu_matrix import COURSE_PROFILES, ensure_paths  # noqa: E402
from gpu_matrix.matrix_runner import MatrixRunner  # noqa: E402
from gpu_matrix.state_hash import (  # noqa: E402
    RNG_INDEX,
    extract_state_hash,
    load_snapshot,
    read_mem,
    rng_distance,
    save_snapshot,
    write_mem,
)

ensure_paths()
import jp_core as jc  # noqa: E402
from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402

LEVEL_TO_COURSE_NAME = {p.level_id: name for name, p in COURSE_PROFILES.items()}


# ---------------------------------------------------------------------------
# Live GPU Sidecar Client (Op 8 GPU_RNG_SCREEN)
# ---------------------------------------------------------------------------

def gpu_sidecar_op8_screen(
    addr: str,
    course_id: int,
    horizon: int,
    seeds: Sequence[int],
    top_k: int = 0,
) -> Tuple[Optional[Dict[int, Tuple[int, int, Tuple[float, ...]]]], float]:
    """Query live `venturi_gpu_sidecar.py` Op 8 (`GPU_RNG_SCREEN`) over TCP."""
    host, port_s = addr.rsplit(":", 1)
    port = int(port_s)
    seeds_u32 = [int(s) & 0xFFFF for s in seeds]
    payload = struct.pack("<IIII", course_id, horizon, top_k, len(seeds_u32))
    if seeds_u32:
        payload += struct.pack(f"<{len(seeds_u32)}I", *seeds_u32)

    t0 = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=5.0) as s:
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            s.sendall(struct.pack("<II", 8, len(payload)) + payload)
            hdr = s.recv(4)
            if len(hdr) < 4:
                return None, 0.0
            (rlen,) = struct.unpack("<I", hdr)
            buf = bytearray()
            while len(buf) < rlen:
                chunk = s.recv(rlen - len(buf))
                if not chunk:
                    break
                buf.extend(chunk)
        rtt_ms = (time.perf_counter() - t0) * 1000.0
        gpu_us, m_out = struct.unpack_from("<II", buf, 0)
        out: Dict[int, Tuple[int, int, Tuple[float, ...]]] = {}
        for i in range(m_out):
            off = 8 + i * 32
            sr, er, sig, s0, s1, s2, s3, s4 = struct.unpack_from("<III5f", buf, off)
            out[int(sr)] = (int(er), int(sig), (s0, s1, s2, s3, s4))
        return out, rtt_ms
    except Exception:
        return None, 0.0


# ---------------------------------------------------------------------------
# US 7310M Exact First-Playable-Frame Anchor
# ---------------------------------------------------------------------------

def load_visit_info(visit_idx: int) -> Dict[str, Any]:
    with open(jc.ROUTE_JSON) as f:
        return json.load(f)["visits"][visit_idx]


def find_us_visit_playable_anchor(visit_idx: int) -> Dict[str, Any]:
    """Replay US `7310M` to the exact FIRST playable frame (`!busy()`, `area==1`) of `visit_idx`."""
    vi = load_visit_info(visit_idx)
    _, us_pads = jc.load_m64(jc.US_M64)
    g_us = SM64GameGenerator.from_file(jc.US_ROM).create_game()
    su = jc.FastState(g_us, jc.US)

    entry_f = int(vi["entry_frame"])
    exit_f = int(vi["exit_frame"])
    target_lv = int(vi["level"])
    for i in range(entry_f):
        g_us.step_game(us_pads[i])
    us_load_rng = su.rng
    us_load_gt = su.gt

    u_play = entry_f
    while u_play < exit_f:
        if su.level == target_lv and su.area == 1 and not su.busy():
            break
        g_us.step_game(us_pads[u_play])
        u_play += 1

    return {
        "visit": vi,
        "us_entry_frame": entry_f,
        "us_play_frame": u_play,
        "us_exit_frame": exit_f,
        "duration": exit_f - entry_f,
        "play_duration": exit_f - u_play,
        "level": su.level,
        "area": su.area,
        "act": su.act,
        "load_rng": us_load_rng,
        "load_gt": us_load_gt,
        "rng": su.rng,
        "rng_idx": int(RNG_INDEX[su.rng]),
        "gt": su.gt,
        "ttc_speed": su.ttc_speed,
        "pos": su.pos,
        "stars": su.stars,
        "stars_collected": vi["stars_collected"],
    }


# ---------------------------------------------------------------------------
# Contiguous Last-Hub-Block Entry Harvester (Strict `<= max_manip_frames`)
# ---------------------------------------------------------------------------

def _advance_to_playable(
    game: Any,
    sj: Any,
    target_level: int,
    target_act: int,
    max_frames: int = 160,
) -> Tuple[bool, List[Tuple[int, int, int]]]:
    """Step through painting transition & Act Select (`target_act`) to exact first playable frame."""
    pads_out: List[Tuple[int, int, int]] = []
    act_cursor = 1
    prev_btn = 0
    for k in range(max_frames):
        if sj.level == target_level and sj.area == 1 and not sj.busy():
            return True, pads_out
        if sj.act_select:
            if act_cursor < target_act and (k % 3 == 0):
                p = GamePad(0, 80, 0)
                act_cursor += 1
            else:
                p = GamePad(jc.A_BTN if not (prev_btn & jc.A_BTN) else 0, 0, 0)
        elif sj.in_save_menu():
            p = GamePad(jc.A_BTN if not (prev_btn & jc.A_BTN) else 0, 0, 0)
        else:
            p = jc.NEUTRAL_PAD
        game.step_game(p)
        pads_out.append((p.button, p.stick_x, p.stick_y))
        prev_btn = p.button
    return (sj.level == target_level and sj.area == 1 and not sj.busy()), pads_out


# Short, budget-safe hub dust/RNG macros (all <= 28f so they fit inside <= 40f budget!)
HUB_DUST_MACROS: List[Tuple[str, List[Tuple[int, int, int]]]] = [
    ("wait", []),
    ("cr", [(0x0001, 0, 0)]),
    ("cl", [(0x0002, 0, 0)]),
    ("z1", [(0x2000, 0, 0)]),
    ("z2", [(0x2000, 0, 0), (0x2000, 0, 0)]),
    ("z4", [(0x2000, 0, 0)] * 4),
    ("pause", [(0x1000, 0, 0), (0, 0, 0), (0, 0, 0), (0x1000, 0, 0), (0, 0, 0)]),
    ("punch", [(0x4000, 0, 0)] + [(0, 0, 0)] * 14),
    ("hop", [(0x8000, 0, 0)] + [(0, 0, 0)] * 26),
]


def harvest_entry_candidates(
    seed_m64: str,
    target_level: int,
    target_act: int,
    max_manip_frames: int = 40,
) -> Dict[str, Any]:
    """Harvest deduplicated `(rng, gt, ttc_speed)` course-entry snapshots strictly within `<= max_manip_frames`.

    Locates the **LAST contiguous Castle Hub `L6` block** before entering `target_level`
    (never leaking back into a prior course!) and perturbs on its clean `ACT_IDLE` frame so
    `(gRandomSeed16, gGlobalTimer, gTTCSpeedSetting)` shift BEFORE course level-load!
    """
    hdr, jp_pads = jc.load_m64(seed_m64)
    gen_jp = SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen_jp.create_game()
    sj = jc.FastState(g, jc.JP)
    n = len(jp_pads)

    # Pass 1: find LAST contiguous Castle Hub block in tail 700 frames
    scan_start = max(0, n - 700)
    hub_frames: List[Tuple[int, int, bool]] = []  # (pad_idx, action, busy)
    for i, pad in enumerate(jp_pads):
        if i >= scan_start and sj.level == 6:
            hub_frames.append((i, sj.action, sj.busy()))
        g.step_game(pad)

    last_block: List[Tuple[int, int, bool]] = []
    for item in reversed(hub_frames):
        if not last_block or last_block[-1][0] - item[0] <= 2:
            last_block.append(item)
        else:
            break
    last_block.reverse()

    last_hub_idx = last_block[-1][0] if last_block else n - 1
    idle_in_block = [x[0] for x in last_block if x[1] == jc.ACT_IDLE and not x[2]]
    ctrl_in_block = [x[0] for x in last_block if not x[2] and (x[1] & jc.ACT_GROUP_MASK) != jc.ACT_GROUP_CUTSCENE]
    hub_anchor_idx = idle_in_block[0] if idle_in_block else (ctrl_in_block[0] if ctrl_in_block else None)

    # Pass 2: replay to exact `hub_anchor_idx` AND exact `first_play_f` AFTER `last_hub_idx`
    g2 = gen_jp.create_game()
    sj2 = jc.FastState(g2, jc.JP)
    hub_snap = None
    play_prefix_pads: List[GamePad] = []

    for i in range(n):
        if hub_anchor_idx is not None and i == hub_anchor_idx:
            hub_snap = save_snapshot(g2)
        g2.step_game(jp_pads[i])
        play_prefix_pads.append(jp_pads[i])
        if i > last_hub_idx and sj2.level == target_level and sj2.area == 1 and not sj2.busy():
            break

    if not (sj2.level == target_level and sj2.area == 1 and not sj2.busy()):
        _, extra_p = _advance_to_playable(g2, sj2, target_level, target_act, max_frames=160)
        play_prefix_pads.extend(jc.tuples_to_pads(extra_p))

    play_snap = save_snapshot(g2)
    base_len = len(play_prefix_pads)
    base_tups = jc.pads_to_tuples(play_prefix_pads)
    stop_at = min(n, base_len)

    base_play_info = {
        "play_len": base_len,
        "level": sj2.level,
        "area": sj2.area,
        "act": sj2.act,
        "rng": sj2.rng,
        "gt": sj2.gt,
        "ttc_speed": sj2.ttc_speed,
        "stars": sj2.stars,
        "pos": sj2.pos,
        "last_hub_block": (last_block[0][0], last_block[-1][0]) if last_block else None,
        "hub_anchor_idx": hub_anchor_idx,
        "hub_anchor_is_idle": bool(idle_in_block),
    }

    course_name = LEVEL_TO_COURSE_NAME.get(target_level, "TTC")
    profile = COURSE_PROFILES[course_name]
    candidates: Dict[Tuple[int, int, int], Dict[str, Any]] = {}

    def _register(tag: str, extra_frames: int, full_entry_pads: List[Tuple[int, int, int]]) -> None:
        if extra_frames > max_manip_frames:
            return
        if not (sj2.level == target_level and sj2.area == 1 and not sj2.busy()):
            return
        sh = extract_state_hash(g2, jc.JP, profile, include_obj_sig=False, canonical_act=target_act)
        key = (sj2.rng, sh.gt_phase if profile.use_gt else 0, sj2.ttc_speed if profile.use_ttc_speed else 0)
        prev = candidates.get(key)
        if prev is None or extra_frames < prev["extra_frames"]:
            candidates[key] = {
                "tag": tag,
                "extra_frames": extra_frames,
                "entry_pads_tups": full_entry_pads,
                "rng": sj2.rng,
                "rng_idx": int(RNG_INDEX[sj2.rng]),
                "gt": sj2.gt,
                "gt_phase": sh.gt_phase,
                "ttc_speed": sj2.ttc_speed,
                "state_hash": sh.hash_key,
                "state_hash_u64": sh.hash_u64,
                "pos": sj2.pos,
                "snap": save_snapshot(g2),
            }

    load_snapshot(g2, play_snap)
    _register("base_0f", 0, base_tups)

    # Strategy A: Pre-entry Castle Hub wait + dust/pause/punch/hop strictly within `max_manip_frames`!
    if hub_snap is not None and hub_anchor_idx is not None:
        hub_prefix = jc.pads_to_tuples(jp_pads[:hub_anchor_idx])
        hub_tail = jp_pads[hub_anchor_idx:stop_at]
        hub_tail_tups = jc.pads_to_tuples(hub_tail)

        for w in range(0, max_manip_frames + 1):
            for mname, mpads in HUB_DUST_MACROS:
                if w == 0 and mname == "wait":
                    continue
                if w + len(mpads) > max_manip_frames:
                    continue
                load_snapshot(g2, hub_snap)
                ins = [(0, 0, 0)] * w + list(mpads)
                for b, sx, sy in ins:
                    g2.step_game(GamePad(b, sx, sy))
                for p in hub_tail:
                    g2.step_game(p)
                ok_p, extra_p = _advance_to_playable(g2, sj2, target_level, target_act, max_frames=160)
                if ok_p:
                    full_t = hub_prefix + ins + hub_tail_tups + extra_p
                    delta_f = max(0, len(full_t) - base_len)
                    _register(f"hub_w{w}_{mname}", delta_f, full_t)

    # Strategy B: Spawn-platform wait (`1..min(max_manip_frames, 30)`)
    load_snapshot(g2, play_snap)
    spawn_ins: List[Tuple[int, int, int]] = []
    for w in range(1, min(max_manip_frames, 30) + 1):
        g2.step_game(jc.NEUTRAL_PAD)
        spawn_ins.append((0, 0, 0))
        _register(f"spawn_w{w}", w, base_tups + list(spawn_ins))

    return {
        "hdr": hdr,
        "base_play_info": base_play_info,
        "candidates": list(candidates.values()),
    }


# ---------------------------------------------------------------------------
# Parallel Early-Abort Lockstep Verifier (<=4 cores `spawn`)
# ---------------------------------------------------------------------------

def _lockstep_worker_batch(args: Tuple[Any, ...]) -> List[Dict[str, Any]]:
    (
        us_play_f,
        us_exit_f,
        course_num,
        req_star_mask,
        req_star_count,
        batch_cands,
    ) = args
    ensure_paths()
    import jp_core as _jc
    from sm64_binds import SM64GameGenerator as _Gen

    _, us_pads = _jc.load_m64(_jc.US_M64)
    g_us = _Gen.from_file(_jc.US_ROM).create_game()
    for i in range(us_play_f):
        g_us.step_game(us_pads[i])
    us_snap = save_snapshot(g_us)

    jp_gen = _Gen.from_file(_jc.JP_ROM)
    g_jp = jp_gen.create_game()
    max_steps = (us_exit_f - us_play_f) + 260
    results = []

    for cand_idx, tag, extra_frames, rng, gt, ttc_speed, jp_snap in batch_cands:
        load_snapshot(g_us, us_snap)
        load_snapshot(g_jp, jp_snap)
        sess = _jc.LockstepSession(g_us, us_play_f, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
        su, sj = sess.su, sess.sj

        stars_before = sj.stars
        bits_before = sj.course_stars[course_num - 1]
        got_all_stars = False
        exited = False
        max_dist = 0.0
        abort_reason = ""
        saw_100c = False
        coin_100_first = False
        steps_synced = 0

        for step in range(max_steps):
            sess.step_once()
            steps_synced = step + 1
            bits_now = sj.course_stars[course_num - 1]
            gained_bits = (bits_now ^ bits_before) & 0x7F
            if (gained_bits & 0x40) and not saw_100c:
                saw_100c = True
                if (req_star_mask & 0x40) and ((gained_bits & ~0x40) == 0):
                    coin_100_first = True

            if (gained_bits & req_star_mask) == req_star_mask or (sj.stars - stars_before >= req_star_count):
                got_all_stars = True

            if got_all_stars and sj.level in _jc.HUB_LEVELS and not sj.busy():
                exited = True
                break

            if su.level == sj.level and not su.busy() and not sj.busy():
                d = su.pos_dist(sj)
                if d > max_dist:
                    max_dist = d
                if d > 220.0 and not got_all_stars:
                    abort_reason = f"diverge_s{step}_d{d:.0f}"
                    break
            if sj.health <= 0xFF and not got_all_stars:
                abort_reason = f"death_s{step}"
                break
            if sess.u_idx >= us_exit_f + 160 and not got_all_stars:
                abort_reason = f"timeout_stars{sj.stars - stars_before}_c{sj.coins}"
                break

        ok = got_all_stars and exited and ((not (req_star_mask & 0x40)) or coin_100_first)
        results.append({
            "cand_idx": cand_idx,
            "tag": tag,
            "ok": ok,
            "got_all_stars": got_all_stars,
            "exited": exited,
            "coin_100_first": coin_100_first,
            "extra_frames": extra_frames,
            "visit_frames": len(sess.jp_pads),
            "total_cost": extra_frames + len(sess.jp_pads),
            "steps_synced": steps_synced,
            "max_dist": round(max_dist, 1),
            "end_stars": sj.stars,
            "end_coins": sj.coins,
            "end_level": sj.level,
            "end_area": sj.area,
            "end_rng": sj.rng,
            "end_gt": sj.gt,
            "abort_reason": abort_reason,
            "pads_tups": _jc.pads_to_tuples(sess.jp_pads) if ok else None,
        })
    return results


# ---------------------------------------------------------------------------
# Cross-Seed Survival Coverage Scorer & Multi-Run Basin Portfolio (#102)
# ---------------------------------------------------------------------------

def _coverage_worker(args: Tuple[Any, ...]) -> List[Tuple[int, int, bool, int, int]]:
    (entry_snap, tail_tups, course_num, req_star_count, req_100c_first, shifts) = args
    ensure_paths()
    import jp_core as _jc
    from sm64_binds import SM64GameGenerator as _Gen

    g = _Gen.from_file(_jc.JP_ROM).create_game()
    sj = _jc.FastState(g, _jc.JP)
    rng_addr = _jc.JP["gRandomSeed16"]
    gt_addr = _jc.JP["gGlobalTimer"]
    tail_pads = _jc.tuples_to_pads(tail_tups)

    out = []
    for rng_shift, gt_shift in shifts:
        load_snapshot(g, entry_snap)
        base_rng = struct.unpack("<H", read_mem(g, rng_addr, 2))[0]
        base_gt = struct.unpack("<I", read_mem(g, gt_addr, 4))[0]
        new_rng = (base_rng + rng_shift) & 0xFFFF
        new_gt = (base_gt + gt_shift) & 0xFFFFFFFF
        write_mem(g, rng_addr, struct.pack("<H", new_rng))
        write_mem(g, gt_addr, struct.pack("<I", new_gt))

        s0 = sj.stars
        b0 = sj.course_stars[course_num - 1]
        saw_100c = False
        c100_first = False
        passed = False
        for p in tail_pads:
            g.step_game(p)
            gained = (sj.course_stars[course_num - 1] ^ b0) & 0x7F
            if (gained & 0x40) and not saw_100c:
                saw_100c = True
                if (gained & ~0x40) == 0:
                    c100_first = True
            if (sj.stars - s0 >= req_star_count) and (sj.level in _jc.HUB_LEVELS):
                passed = (not req_100c_first) or c100_first
                break
        out.append((new_rng, new_gt, passed, sj.stars - s0, sj.coins))
    return out


def score_m64_survival_coverage(
    m64_path: str,
    course: str,
    entry_frame_hint: Optional[int] = None,
    req_star_count: int = 2,
    req_100c_first: bool = True,
    n_seeds: int = 16,
    max_manip_frames: int = 40,
    workers: int = 4,
) -> Dict[str, Any]:
    """Measure cross-seed `(gRandomSeed16, gGlobalTimer)` survival coverage of ANY JP `.m64` route.

    Returns survival rate `p in [0, 1]`, visit frame length, and Pass-2 expected composite score:
      `expected_cost = visit_frames + expected_manip_frames(p, max_manip_frames)`
    so a robust route (+5..+200f, 80–100% survival) beats a brittle 1-seed TAS in Pass 2!
    """
    profile = COURSE_PROFILES[course]
    _, pads = jc.load_m64(m64_path)
    g = SM64GameGenerator.from_file(jc.JP_ROM).create_game()
    sj = jc.FastState(g, jc.JP)

    # Locate course entry frame (transition into `profile.level_id` near `entry_frame_hint` or last visit)
    entry_idx = entry_frame_hint
    if entry_idx is None:
        last_lv_enter = 0
        prev_lv = -1
        for i, p in enumerate(pads):
            g.step_game(p)
            if sj.level == profile.level_id and prev_lv != profile.level_id:
                last_lv_enter = i + 1
            prev_lv = sj.level
        entry_idx = last_lv_enter
        g = SM64GameGenerator.from_file(jc.JP_ROM).create_game()
        sj = jc.FastState(g, jc.JP)

    for i in range(entry_idx):
        g.step_game(pads[i])
    entry_snap = save_snapshot(g)
    tail_tups = jc.pads_to_tuples(pads[entry_idx:])
    visit_frames = len(tail_tups)

    # Deterministic diverse `(rng_shift, gt_shift)` test grid (includes (0,0) baseline!)
    rng_gen = np.random.default_rng(2026)
    shifts = [(0, 0)] + [
        (int(rng_gen.integers(1, 65535)), int(rng_gen.integers(1, 359)))
        for _ in range(n_seeds - 1)
    ]
    n_w = min(workers, 4, len(shifts))
    chunks = [shifts[i::n_w] for i in range(n_w)]
    w_args = [
        (entry_snap, tail_tups, profile.course_num, req_star_count, req_100c_first, ch)
        for ch in chunks
        if ch
    ]
    all_out: List[Tuple[int, int, bool, int, int]] = []
    ctx = multiprocessing.get_context("spawn")
    with ProcessPoolExecutor(max_workers=len(w_args), mp_context=ctx) as ex:
        for sub in ex.map(_coverage_worker, w_args):
            all_out.extend(sub)

    n_pass = sum(1 for r in all_out if r[2])
    surv = n_pass / float(len(all_out)) if all_out else 0.0
    # Expected hub-manip frames needed to hit a surviving basin (geometric expectation clamped to budget penalty)
    if surv >= 0.999:
        exp_manip = 0.0
    elif surv > 0.0:
        exp_manip = min(float(max_manip_frames), (1.0 / surv) - 1.0)
    else:
        exp_manip = float(max_manip_frames * 5)  # Heavy brittleness penalty for 0% shifted survival

    return {
        "m64_path": m64_path,
        "course": course,
        "entry_frame": entry_idx,
        "visit_frames": visit_frames,
        "seeds_tested": len(all_out),
        "seeds_passed": n_pass,
        "survival_rate": round(surv, 4),
        "expected_manip_frames": round(exp_manip, 1),
        "composite_score_frames": round(visit_frames + exp_manip, 1),
    }


def run_transplant(
    visit_idx: int,
    seed_m64: str,
    out_m64: Optional[str] = None,
    gpu_sidecar: Optional[str] = "127.0.0.1:18099",
    max_manip_frames: int = 40,
    max_workers: int = 4,
    export_matrix_dir: Optional[str] = None,
) -> Dict[str, Any]:
    t0 = time.perf_counter()
    ue = find_us_visit_playable_anchor(visit_idx)
    vi = ue["visit"]
    target_level = int(vi["level"])
    target_act = int(vi["act"])
    course_name = LEVEL_TO_COURSE_NAME.get(target_level, "TTC")
    profile = COURSE_PROFILES[course_name]

    req_star_mask = 0
    for st in vi["stars_collected"]:
        req_star_mask |= 1 << int(st["star_idx"])
    req_star_count = len(vi["stars_collected"])

    print(
        f"=== RNG/GT Transplant V{visit_idx:03d} ({course_name} L{target_level}A{target_act}, "
        f"budget<={max_manip_frames}f, stars={[s['star_label'] for s in vi['stars_collected']]}, "
        f"US play_dur={ue['play_duration']}f, US rng=0x{ue['rng']:04x}) ==="
    )

    harv = harvest_entry_candidates(
        seed_m64=seed_m64,
        target_level=target_level,
        target_act=target_act,
        max_manip_frames=max_manip_frames,
    )
    cands = harv["candidates"]
    bi = harv["base_play_info"]
    ttc_counts: Dict[int, int] = {}
    for c in cands:
        ttc_counts[c["ttc_speed"]] = ttc_counts.get(c["ttc_speed"], 0) + 1
    print(
        f"  Harvested {len(cands)} unique <= {max_manip_frames}f StateHashes "
        f"(last_hub={bi['last_hub_block']}, anchor={bi['hub_anchor_idx']} idle={bi['hub_anchor_is_idle']}, "
        f"base_rng=0x{bi['rng']:04x}, ttc_speeds={ttc_counts})"
    )

    # Live RTX 4080 GPU Op 8 screening
    gpu_scores = None
    gpu_rtt_ms = 0.0
    if gpu_sidecar and cands:
        uniq_rngs = sorted({c["rng"] for c in cands})
        gpu_scores, gpu_rtt_ms = gpu_sidecar_op8_screen(
            gpu_sidecar, course_id=target_level, horizon=min(310, ue["play_duration"]), seeds=uniq_rngs
        )
        if gpu_scores is not None:
            print(f"  RTX 4080 Op 8 GPU_RNG_SCREEN scored {len(uniq_rngs)} seeds in {gpu_rtt_ms:.2f} ms")

    for c in cands:
        d_fwd = rng_distance(c["rng"], ue["rng"])
        d_bwd = rng_distance(ue["rng"], c["rng"])
        c["rng_dist_us"] = min(d_fwd, d_bwd) if (d_fwd >= 0 and d_bwd >= 0) else 65114
        if gpu_scores and c["rng"] in gpu_scores:
            er, sig, sc = gpu_scores[c["rng"]]
            c["gpu_end_rng"] = er
            c["gpu_obj_sig"] = sig
            c["gpu_score_mean"] = float(sum(sc) / 5.0)
        else:
            c["gpu_score_mean"] = 0.0

    if course_name == "TTC":
        cands.sort(key=lambda c: (0 if c["rng_dist_us"] == 0 else 1, 0 if c["ttc_speed"] == 2 else 1, -c["gpu_score_mean"], c["extra_frames"]))
    else:
        cands.sort(key=lambda c: (c["rng_dist_us"], c["extra_frames"]))

    exported_manifest = None
    if export_matrix_dir:
        os.makedirs(os.path.join(export_matrix_dir, "seeds"), exist_ok=True)
        seeds_meta = []
        top_export = cands[: min(90, len(cands))]
        for idx_e, c in enumerate(top_export):
            rel_m64 = f"seeds/s{idx_e:03d}_{c['tag']}.m64"
            full_m64 = os.path.join(export_matrix_dir, rel_m64)
            jc.save_m64(full_m64, harv["hdr"], jc.tuples_to_pads(c["entry_pads_tups"]))
            seeds_meta.append({
                "start_hash": c["state_hash"],
                "start_hash_u64": c["state_hash_u64"],
                "seed_m64": rel_m64,
                "hub_cost_frames": c["extra_frames"],
                "rng_seed": c["rng"],
                "gt_raw": c["gt"],
                "ttc_speed": c["ttc_speed"],
                "obj_sig_u32": 0,
                "gpu_score": round(c["gpu_score_mean"], 4),
            })
        exported_manifest = MatrixRunner.export_matrix_seeds_dir(
            export_matrix_dir,
            profile,
            seeds_meta,
            horizon_frames=min(400, ue["play_duration"] + 40),
            targets=[s["star_label"] for s in vi["stars_collected"]],
        )
        print(f"  Exported {len(seeds_meta)} GPU-ranked Frame-0 seeds -> {exported_manifest}")

    n_workers = min(max_workers, 4, max(1, len(cands)))
    work_items = [
        (idx, c["tag"], c["extra_frames"], c["rng"], c["gt"], c["ttc_speed"], c["snap"])
        for idx, c in enumerate(cands)
    ]
    chunks = [work_items[i::n_workers] for i in range(n_workers)]
    worker_args = [
        (ue["us_play_frame"], ue["us_exit_frame"], profile.course_num, req_star_mask, req_star_count, ch)
        for ch in chunks
        if ch
    ]

    all_res: List[Dict[str, Any]] = []
    if len(worker_args) == 1:
        all_res.extend(_lockstep_worker_batch(worker_args[0]))
    else:
        ctx = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(max_workers=len(worker_args), mp_context=ctx) as ex:
            for sub in ex.map(_lockstep_worker_batch, worker_args):
                all_res.extend(sub)

    winners = [r for r in all_res if r["ok"]]
    winners.sort(key=lambda r: (r["total_cost"], r["max_dist"]))
    dt = time.perf_counter() - t0

    summary: Dict[str, Any] = {
        "visit_idx": visit_idx,
        "course": course_name,
        "max_manip_frames": max_manip_frames,
        "us_play_duration": ue["play_duration"],
        "us_play_rng": ue["rng"],
        "candidates_tested": len(all_res),
        "winners_count": len(winners),
        "empirical_survival_rate": round(len(winners) / max(1, len(all_res)), 4),
        "wall_s": round(dt, 2),
        "gpu_rtt_ms": round(gpu_rtt_ms, 2),
        "ttc_speed_counts": ttc_counts,
        "exported_manifest": exported_manifest,
    }

    if winners:
        best = winners[0]
        bc = cands[best["cand_idx"]]
        print(
            f"  SUCCESS ({len(winners)}/{len(all_res)} passed within <={max_manip_frames}f in {dt:.2f}s)! "
            f"Best: tag={best['tag']} extra={best['extra_frames']}f visit={best['visit_frames']}f "
            f"(US={ue['play_duration']}f, delta={best['total_cost'] - ue['play_duration']:+d}f) "
            f"max_dist={best['max_dist']}u stars={best['end_stars']} 100c_first={best['coin_100_first']}"
        )
        summary["best"] = {k: v for k, v in best.items() if k != "pads_tups"}

        if out_m64:
            full_pads = jc.tuples_to_pads(bc["entry_pads_tups"]) + jc.tuples_to_pads(best["pads_tups"])
            jc.save_m64(out_m64, harv["hdr"], full_pads)

            g_ver = SM64GameGenerator.from_file(jc.JP_ROM).create_game()
            sv = jc.FastState(g_ver, jc.JP)
            bits_log = []
            prev_b = 0
            entry_len = len(bc["entry_pads_tups"])
            for fi, p in enumerate(full_pads):
                g_ver.step_game(p)
                if fi == entry_len - 1:
                    prev_b = sv.course_stars[profile.course_num - 1]
                elif fi >= entry_len:
                    bn = sv.course_stars[profile.course_num - 1]
                    if bn != prev_b:
                        bits_log.append((fi + 1, hex(bn), sv.stars, sv.coins, sv.level, sv.area))
                        prev_b = bn
            ver_ok = (sv.level in jc.HUB_LEVELS) and (sv.stars == best["end_stars"])
            print(
                f"  Frame-0 JP WASM Verify ({out_m64}, {len(full_pads)}f): ok={ver_ok} "
                f"end=L{sv.level}A{sv.area} stars={sv.stars} cs={hex(sv.course_stars[profile.course_num - 1])} "
                f"events={bits_log}"
            )
            summary["out_m64"] = out_m64
            summary["frame0_verified"] = ver_ok
            summary["frame0_frames"] = len(full_pads)
            summary["frame0_events"] = bits_log
    else:
        all_res.sort(key=lambda r: (-int(r["got_all_stars"]), -r["end_coins"], -r["steps_synced"]))
        top3 = [{k: v for k, v in r.items() if k != "pads_tups"} for r in all_res[:3]]
        print(f"  0/{len(all_res)} exact lockstep wins within <={max_manip_frames}f in {dt:.2f}s. Top-3 deepest:")
        for r in top3:
            print(f"    tag={r['tag']} extra={r['extra_frames']}f synced={r['steps_synced']}f coins={r['end_coins']} stars={r['end_stars']} max_d={r['max_dist']}u ({r['abort_reason']})")
        summary["top3_closest"] = top3

    return summary


def main() -> None:
    ap = argparse.ArgumentParser(description="Exact RNG/GT 7310M Transplant + Survival Coverage + Portfolio")
    ap.add_argument("--visit", type=int, default=None, help="7310M visit index (e.g. 57, 94, 101)")
    ap.add_argument("--seed", default=None, help="JP seed .m64 path")
    ap.add_argument("--out", default=None, help="Output Frame-0 verified JP .m64 path")
    ap.add_argument("--gpu-sidecar", default="127.0.0.1:18099", help="Live GPU sidecar host:port")
    ap.add_argument("--max-manip-frames", type=int, default=40, help="Strict max hub-manip frame budget (default 40f)")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--export-matrix-seeds", default=None, help="Export GPU-screened --matrix-seeds dir")
    ap.add_argument("--score-coverage", default=None, help="Measure cross-seed (RNG,GT) survival coverage of an existing .m64")
    ap.add_argument("--course", default=None, help="Course name for --score-coverage (e.g. SSL, WDW, RR, TTC)")
    ap.add_argument("--entry-frame", type=int, default=None, help="Optional entry frame hint for --score-coverage")
    ap.add_argument("--coverage-seeds", type=int, default=16, help="Number of shifted (RNG,GT) seeds to test")
    ap.add_argument("--summary-json", default=None)
    args = ap.parse_args()

    if args.score_coverage:
        assert args.course, "--course required with --score-coverage"
        res = score_m64_survival_coverage(
            m64_path=args.score_coverage,
            course=args.course,
            entry_frame_hint=args.entry_frame,
            n_seeds=args.coverage_seeds,
            max_manip_frames=args.max_manip_frames,
            workers=args.workers,
        )
        print(json.dumps(res, indent=2))
    else:
        assert args.visit is not None and args.seed is not None, "--visit and --seed required"
        res = run_transplant(
            visit_idx=args.visit,
            seed_m64=args.seed,
            out_m64=args.out,
            gpu_sidecar=args.gpu_sidecar,
            max_manip_frames=args.max_manip_frames,
            max_workers=args.workers,
            export_matrix_dir=args.export_matrix_seeds,
        )
    if args.summary_json:
        with open(args.summary_json, "w") as f:
            json.dump(res, f, indent=2)


if __name__ == "__main__":
    main()
