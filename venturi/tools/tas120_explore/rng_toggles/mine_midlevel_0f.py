#!/usr/bin/env python3
"""Mid-Level 0f Manip Miner & gt-1 Phase Absorber (Classes A, B, C + Passing-Basin Scanner).

Scans INSIDE the middle of RNG-critical and GT-critical SM64 levels on JP and US:
  - Class A: Mid-level 0f RNG manips BEFORE a critical RNG event (1-frame C-L/R/U/D/R,
             airborne/cutscene/star-dance/swim/slide A/B/Z taps, 1-3u & 4-12u stick
             micro-wiggles / 2f zero-net wiggles) that shift `gRandomSeed16` MID-LEVEL
             and at level exit while preserving exact star grab & exit frame (`0f` cost,
             `end_dist <= 0.5u` or warp-reset `0.0u`).
  - Class B: Mid-level 0f RNG manips AFTER the critical event (before Star Grab warp reset),
             harvesting huge untapped 0f toggle banks from long 1,000-3,000f levels to dial
             subsequent gates!
  - Class C: Mid-level 0f `gt`-phase absorbers inside `gt-1`-fragile visits: pinpoints the
             exact divergence frame & offending live objects under `gGlobalTimer + dgt`,
             then searches targeted mid-level 0f micro-adjustments (1f button timing shift,
             stick micro-nudges, camera taps) so the visit survives `gt-1` at `0f` cost!
  - Basin Scanner (`--mode scan-basin`): Fast 4-worker `spawn` passing-basin mapper for ANY
             visit (at course entry OR at a mid-level checkpoint frame), emitting exact
             `target_seeds` and ready-to-drop `RngLens` JSON blocks!

Run with WASM venv (`nice -n 10`, <=4 workers, `spawn` context):
  nice -n 10 /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python \
      tools/tas120_explore/rng_toggles/mine_midlevel_0f.py ...
"""

from __future__ import annotations

import argparse
import ctypes
import json
import math
import multiprocessing as mp
import os
import struct
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

BASE = str(Path(__file__).resolve().parents[3])
TOOLS = os.path.join(BASE, "tools")
sys.path.insert(0, os.path.join(TOOLS, "jp_port"))
sys.path.insert(0, TOOLS)

import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator


def _mem_base(game: Any) -> int:
    return int(ctypes.cast(game.memory.data_ptr(game.store), ctypes.c_void_p).value)


def save_snapshot(game: Any) -> Tuple[bytes, bytes, int]:
    ro = game.read_only
    total = game.memory.data_len(game.store)
    base = _mem_base(game)
    stack_len = ro.start if ro.stop > ro.start else 0
    heap_start = ro.stop if ro.stop > ro.start else 0
    heap_len = total - heap_start
    stack = ctypes.string_at(base, stack_len) if stack_len > 0 else b""
    heap = ctypes.string_at(base + heap_start, heap_len)
    return (stack, heap, heap_start)


def load_snapshot(game: Any, snap: Tuple[bytes, bytes, int]) -> None:
    stack, heap, heap_start = snap
    base = _mem_base(game)
    if stack:
        ctypes.memmove(base, stack, len(stack))
    if heap:
        ctypes.memmove(base + heap_start, heap, len(heap))


def read_mem(game: Any, addr: int, length: int) -> bytes:
    return ctypes.string_at(_mem_base(game) + addr, length)


def write_mem(game: Any, addr: int, data: bytes) -> None:
    ctypes.memmove(_mem_base(game) + addr, data, len(data))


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
_cur = 0
while _cur not in RNG_INDEX:
    RNG_INDEX[_cur] = len(RNG_FROM_INDEX)
    RNG_FROM_INDEX.append(_cur)
    _cur = _rng_step(_cur)
RNG_CYCLE_LEN = len(RNG_FROM_INDEX)


def rng_distance(src: int, dst: int) -> Optional[int]:
    i0 = RNG_INDEX.get(src & 0xFFFF)
    i1 = RNG_INDEX.get(dst & 0xFFFF)
    if i0 is None or i1 is None:
        return None
    return (i1 - i0) % RNG_CYCLE_LEN


def clamp_s8(v: int) -> int:
    return max(-128, min(127, int(v)))


# ---------------------------------------------------------------------------
# Comprehensive Mid-Level 0f Perturbation Generator
# ---------------------------------------------------------------------------

def gen_midlevel_0f_variants(
    p0: Tuple[int, int, int],
    p1: Tuple[int, int, int],
    *,
    include_micro: bool = True,
    include_buttons: bool = True,
    include_camera: bool = True,
) -> List[Tuple[str, str, int, List[Tuple[int, int, int]], int]]:
    """Return list of `(label, kind, replace_len, new_pads, viewer_penalty)` at 0f cost."""
    b, sx, sy = p0
    b1, sx1, sy1 = p1
    out: List[Tuple[str, str, int, List[Tuple[int, int, int]], int]] = []

    if include_micro:
        # 1-3 unit stick micro-wiggles (dust/smoke/splash particle toggles, invisible to viewers)
        for dx, dy in [(1, 0), (-1, 0), (0, 1), (2, 0), (0, -2), (3, 0), (-3, 0), (0, 3)]:
            nsx, nsy = clamp_s8(sx + dx), clamp_s8(sy + dy)
            if (nsx, nsy) != (sx, sy):
                out.append((f"micro_{dx:+d}_{dy:+d}", "stick_micro_1_3u", 1, [(b, nsx, nsy)], 0))
        # Medium 1f stick nudges (4-12u)
        for dx, dy in [(6, 0), (-6, 0), (0, 6), (12, 0), (0, -12)]:
            nsx, nsy = clamp_s8(sx + dx), clamp_s8(sy + dy)
            if (nsx, nsy) != (sx, sy):
                out.append((f"stick_{dx:+d}_{dy:+d}", "stick_wiggle", 1, [(b, nsx, nsy)], 0))
        # 2-frame zero-net-impulse stick wiggles (+d, -d)
        for dx, dy in [(4, 0), (0, 4), (16, 0), (0, 16)]:
            nsx0, nsy0 = clamp_s8(sx + dx), clamp_s8(sy + dy)
            nsx1, nsy1 = clamp_s8(sx1 - dx), clamp_s8(sy1 - dy)
            if (nsx0, nsy0) != (sx, sy) or (nsx1, nsy1) != (sx1, sy1):
                out.append((f"wiggle2_{dx:+d}_{dy:+d}", "stick_wiggle_2f", 2, [(b, nsx0, nsy0), (b1, nsx1, nsy1)], 1))

    if include_buttons:
        # Non-camera button toggles (airborne/cutscene/star-dance/swim/slide button taps)
        for name, bit in (("A", 0x8000), ("B", 0x4000), ("Z", 0x2000)):
            out.append((f"btn_{name}", f"btn_{name}", 1, [(b ^ bit, sx, sy)], 2))

    if include_camera:
        # 1-frame C-left/right/up/down/R camera taps
        for name, bit in (("CL", 0x0002), ("CR", 0x0001), ("CU", 0x0008), ("CD", 0x0004), ("R", 0x0010)):
            out.append((f"btn_{name}", f"cam_{name}", 1, [(b ^ bit, sx, sy)], 10))

    return out


# ---------------------------------------------------------------------------
# Worker Pool State (spawn-safe)
# ---------------------------------------------------------------------------

_W: Dict[str, Any] = {}


def _init_worker(rom_path: str, rom_tag: str, pads_tup: List[Tuple[int, int, int]]):
    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    addr = jc.JP if rom_tag == "jp" else jc.US
    st = jc.FastState(g, addr)
    pads = [GamePad(b, sx, sy) for (b, sx, sy) in pads_tup]
    _W["gen"] = gen
    _W["g"] = g
    _W["st"] = st
    _W["addr"] = addr
    _W["pads"] = pads
    _W["tup"] = pads_tup


# ---------------------------------------------------------------------------
# Class A & B: Mid-Level 0f RNG Manip Miner
# ---------------------------------------------------------------------------

def _mine_midlevel_chunk(job):
    (
        snap_f,
        snap_data,
        test_frames,
        mid_f,
        end_f,
        ref_mid,
        ref_end,
        max_end_dist,
        seg_tag,
        visit_idx,
    ) = job
    g = _W["g"]
    st = _W["st"]
    pads = _W["pads"]
    tup = _W["tup"]

    load_snapshot(g, snap_data)
    cur_f = snap_f
    hits = []
    kind_stats: Dict[str, Dict[str, int]] = {}

    for f in test_frames:
        while cur_f < f:
            g.step_game(pads[cur_f])
            cur_f += 1
        site_snap = save_snapshot(g)
        act = st.action
        lv, ar = st.level, st.area
        coins_here = st.coins
        pos_here = tuple(round(x, 1) for x in st.pos)
        p0 = tup[f]
        p1 = tup[f + 1] if (f + 1) < len(tup) else (0, 0, 0)

        found_opts = []
        seen_pair = set()
        for label, kind, rlen, new_p, vp in gen_midlevel_0f_variants(p0, p1):
            if f + rlen > end_f:
                continue
            ks = kind_stats.setdefault(kind, {"tested": 0, "preserved": 0, "shifted_exit": 0, "shifted_mid": 0})
            ks["tested"] += 1

            load_snapshot(g, site_snap)
            for b, sx, sy in new_p:
                g.step_game(GamePad(b, sx, sy))

            mid_rng_val = None
            mid_pos_dist = None
            sim_f = f + rlen
            # Step to mid_f (if f < mid_f <= end_f)
            if mid_f is not None and sim_f <= mid_f <= end_f:
                while sim_f < mid_f:
                    g.step_game(pads[sim_f])
                    sim_f += 1
                mid_rng_val = st.rng
                mp = st.pos
                rmp = ref_mid["pos"]
                mid_pos_dist = math.dist(mp, rmp)

            # Step remaining frames to end_f
            while sim_f < end_f:
                g.step_game(pads[sim_f])
                sim_f += 1

            # Check exact preservation at end_f (stars, save_flags, course_stars, level, area, pos)
            if (
                st.level != ref_end["level"]
                or st.area != ref_end["area"]
                or st.stars != ref_end["stars"]
                or st.save_flags != ref_end["sf"]
                or st.course_stars != ref_end["cs"]
            ):
                continue
            ed = math.dist(st.pos, ref_end["pos"])
            if ed > max_end_dist:
                continue
            ks["preserved"] += 1

            dr_exit = rng_distance(ref_end["rng"], st.rng)
            dr_mid = rng_distance(ref_mid["rng"], mid_rng_val) if (mid_rng_val is not None and ref_mid is not None) else 0
            if dr_exit is None or dr_exit < 0:
                dr_exit = 0
            if dr_mid is None or dr_mid < 0:
                dr_mid = 0
            if dr_exit > 0:
                ks["shifted_exit"] += 1
            if dr_mid > 0:
                ks["shifted_mid"] += 1

            if dr_exit == 0 and dr_mid == 0:
                continue
            key = (dr_mid, dr_exit)
            if key in seen_pair:
                continue
            seen_pair.add(key)

            found_opts.append(
                {
                    "label": label,
                    "kind": kind,
                    "viewer_penalty": vp,
                    "base_pads": [list(x) for x in tup[f : f + rlen]],
                    "cost_frames": 0,
                    "delta_rng": int(dr_exit),
                    "delta_rng_mid": int(dr_mid),
                    "mid_pos_dist": round(mid_pos_dist, 3) if mid_pos_dist is not None else None,
                    "start_frame": int(f),
                    "replace_len": int(rlen),
                    "new_pads": [list(x) for x in new_p],
                    "end_dist": round(ed, 4),
                    "nonlinear": False,
                }
            )

        load_snapshot(g, site_snap)
        if found_opts:
            found_opts.sort(key=lambda o: (o["viewer_penalty"], o["end_dist"], 0 if o["delta_rng_mid"] > 0 else 1))
            cls_tag = "class_A_pre_event" if (mid_f is not None and f < mid_f) else "class_B_post_event"
            hits.append(
                {
                    "site_id": f"{seg_tag}_f{f}",
                    "visit_idx": visit_idx,
                    "segment": seg_tag,
                    "manip_class": cls_tag,
                    "frame": int(f),
                    "level": lv,
                    "area": ar,
                    "coins": coins_here,
                    "pos": list(pos_here),
                    "action": hex(act),
                    "kind": found_opts[0]["kind"],
                    "options": found_opts[:6],
                }
            )
    return hits, kind_stats


def mine_midlevel_ab(
    rom_tag: str,
    m64_path: str,
    start_f: int,
    end_f: int,
    *,
    mid_f: Optional[int] = None,
    step: int = 8,
    max_end_dist: float = 0.5,
    workers: int = 4,
    visit_idx: int = -1,
    seg_tag: str = "midlevel",
    out_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Mine Class A (pre-event) and Class B (post-event) 0f toggles inside `[start_f, end_f]`."""
    t0 = time.perf_counter()
    rom_path = jc.JP_ROM if rom_tag == "jp" else jc.US_ROM
    addr = jc.JP if rom_tag == "jp" else jc.US
    _, pads = jc.load_m64(m64_path)
    end_f = min(end_f, len(pads))
    pads_tup = [(p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in pads[: end_f + 32]]

    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, addr)
    for f in range(start_f):
        g.step_game(pads[f])
    start_snap = save_snapshot(g)
    start_state = {"level": st.level, "area": st.area, "stars": st.stars, "rng": st.rng, "gt": st.gt}

    ref_mid = None
    for f in range(start_f, end_f):
        if mid_f is not None and f == mid_f:
            ref_mid = {
                "frame": f, "level": st.level, "area": st.area, "stars": st.stars,
                "coins": st.coins, "pos": st.pos, "rng": st.rng, "gt": st.gt,
            }
        g.step_game(pads[f])
    ref_end = {
        "frame": end_f, "level": st.level, "area": st.area, "stars": st.stars,
        "sf": st.save_flags, "cs": st.course_stars, "pos": st.pos, "rng": st.rng, "gt": st.gt,
    }

    frames = list(range(start_f, end_f - 2, step))
    workers = max(1, min(4, workers))
    chunk_sz = max(8, (len(frames) + workers * 2 - 1) // (workers * 2))
    jobs = [
        (start_f, start_snap, frames[i : i + chunk_sz], mid_f, end_f, ref_mid, ref_end, max_end_dist, seg_tag, visit_idx)
        for i in range(0, len(frames), chunk_sz)
    ]

    with mp.get_context("spawn").Pool(workers, initializer=_init_worker, initargs=(rom_path, rom_tag, pads_tup)) as pool:
        res_list = pool.map(_mine_midlevel_chunk, jobs)

    all_hits = sorted([h for hits, _ in res_list for h in hits], key=lambda s: s["frame"])
    merged_kinds: Dict[str, Dict[str, int]] = {}
    for _, ks in res_list:
        for k, v in ks.items():
            dst = merged_kinds.setdefault(k, {"tested": 0, "preserved": 0, "shifted_exit": 0, "shifted_mid": 0})
            for fld in ("tested", "preserved", "shifted_exit", "shifted_mid"):
                dst[fld] += v[fld]

    class_a = [s for s in all_hits if s["manip_class"] == "class_A_pre_event" and any(o["delta_rng_mid"] > 0 for o in s["options"])]
    class_b = [s for s in all_hits if s["manip_class"] == "class_B_post_event" and any(o["delta_rng"] > 0 for o in s["options"])]
    any_exit = [s for s in all_hits if any(o["delta_rng"] > 0 for o in s["options"])]

    payload = {
        "rom": rom_tag,
        "seed_m64": os.path.abspath(m64_path),
        "segment": seg_tag,
        "visit_idx": visit_idx,
        "start_frame": start_f,
        "mid_frame": mid_f,
        "target_frame": end_f,
        "start_state": start_state,
        "mid_state": ref_mid,
        "base_rng": ref_end["rng"],
        "base_rng_hex": f"0x{ref_end['rng']:04x}",
        "base_rng_idx": int(RNG_INDEX.get(ref_end["rng"], -1)),
        "base_gt": ref_end["gt"],
        "stats": {
            "frames_probed": len(frames),
            "total_0f_sites": len(all_hits),
            "class_A_mid_shift_sites": len(class_a),
            "class_B_post_event_sites": len(class_b),
            "exit_shift_sites": len(any_exit),
            "unique_exit_deltas": len({o["delta_rng"] for s in all_hits for o in s["options"] if o["delta_rng"] > 0}),
            "unique_mid_deltas": len({o["delta_rng_mid"] for s in all_hits for o in s["options"] if o["delta_rng_mid"] > 0}),
            "by_perturbation_kind": merged_kinds,
            "elapsed_s": round(time.perf_counter() - t0, 2),
        },
        "sites": all_hits,
    }
    if out_path:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w") as fp:
            json.dump(payload, fp, indent=2)
    return payload


# ---------------------------------------------------------------------------
# Class C: Mid-Level 0f gt-1 Divergence Pinpointer & Phase Absorber
# ---------------------------------------------------------------------------

def _read_active_objects(g, addr_map: Dict[str, int], mario_pos: Tuple[float, float, float], radius: float = 2500.0):
    """Read nearby active objects from gObjectPool (240 slots, stride 0x260)."""
    pool_base = addr_map.get("gObjectPool")
    if pool_base is None:
        return []
    raw = read_mem(g, pool_base, 240 * 0x260)
    mx, my, mz = mario_pos
    objs = []
    for slot in range(240):
        off = slot * 0x260
        active_flags = struct.unpack_from("<H", raw, off + 0x74)[0]
        if not (active_flags & 1):
            continue
        ox, oy, oz = struct.unpack_from("<fff", raw, off + 0xA0)
        dist = math.sqrt((ox - mx) ** 2 + (oy - my) ** 2 + (oz - mz) ** 2)
        if dist > radius:
            continue
        o_action = struct.unpack_from("<i", raw, off + 0x14C)[0]
        o_timer = struct.unpack_from("<i", raw, off + 0x154)[0]
        beh = struct.unpack_from("<I", raw, off + 0x20C)[0]
        objs.append((slot, beh, o_action, o_timer, round(ox, 1), round(oy, 1), round(oz, 1), round(dist, 1)))
    objs.sort(key=lambda x: x[7])
    return objs[:16]


def diagnose_gt_divergence(
    rom_tag: str,
    m64_path: str,
    entry_f: int,
    exit_f: int,
    dgt: int = -1,
    *,
    rng_override: Optional[int] = None,
) -> Dict[str, Any]:
    """Pinpoint the exact frame & offending objects where `gt + dgt` diverges inside a visit."""
    rom_path = jc.JP_ROM if rom_tag == "jp" else jc.US_ROM
    addr = jc.JP if rom_tag == "jp" else jc.US
    _, pads = jc.load_m64(m64_path)
    exit_f = min(exit_f, len(pads))

    gen = SM64GameGenerator.from_file(rom_path)
    g_ref = gen.create_game()
    g_mod = gen.create_game()
    s_ref = jc.FastState(g_ref, addr)
    s_mod = jc.FastState(g_mod, addr)

    for f in range(entry_f):
        g_ref.step_game(pads[f])
    snap = save_snapshot(g_ref)
    load_snapshot(g_mod, snap)

    # Inject dgt (and optional rng) right at entry_f
    write_mem(g_mod, addr["gGlobalTimer"], struct.pack("<I", (s_mod.gt + dgt) & 0xFFFFFFFF))
    if rng_override is not None:
        write_mem(g_mod, addr["gRandomSeed16"], struct.pack("<H", rng_override & 0xFFFF))

    first_div = None
    for f in range(entry_f, exit_f):
        p = pads[f]
        g_ref.step_game(p)
        g_mod.step_game(p)
        d = math.dist(s_ref.pos, s_mod.pos)
        if first_div is None and (
            d > 0.5
            or s_ref.coins != s_mod.coins
            or s_ref.stars != s_mod.stars
            or s_ref.action != s_mod.action
            or s_ref.level != s_mod.level
            or s_ref.area != s_mod.area
        ):
            objs_ref = _read_active_objects(g_ref, addr, s_ref.pos)
            objs_mod = _read_active_objects(g_mod, addr, s_mod.pos)
            # Diff objects by slot
            rmap = {o[0]: o for o in objs_ref}
            mmap = {o[0]: o for o in objs_mod}
            diff_objs = []
            for sl in sorted(set(rmap) | set(mmap)):
                ro, mo = rmap.get(sl), mmap.get(sl)
                if ro != mo:
                    diff_objs.append({"slot": sl, "ref": ro, "mod": mo})
            first_div = {
                "frame": f + 1,
                "rel_frame": (f + 1) - entry_f,
                "pos_dist": round(d, 3),
                "ref": {
                    "level": s_ref.level, "area": s_ref.area, "stars": s_ref.stars,
                    "coins": s_ref.coins, "action": hex(s_ref.action),
                    "pos": [round(x, 2) for x in s_ref.pos], "rng": hex(s_ref.rng), "gt": s_ref.gt,
                },
                "mod": {
                    "level": s_mod.level, "area": s_mod.area, "stars": s_mod.stars,
                    "coins": s_mod.coins, "action": hex(s_mod.action),
                    "pos": [round(x, 2) for x in s_mod.pos], "rng": hex(s_mod.rng), "gt": s_mod.gt,
                },
                "diff_objects": diff_objs[:8],
            }

    end_dist = math.dist(s_ref.pos, s_mod.pos)
    survived = (
        s_ref.level == s_mod.level
        and s_ref.area == s_mod.area
        and s_ref.stars == s_mod.stars
        and s_ref.save_flags == s_mod.save_flags
        and s_ref.course_stars == s_mod.course_stars
        and end_dist <= 1.0
    )
    return {
        "entry_f": entry_f,
        "exit_f": exit_f,
        "dgt": dgt,
        "survived_raw": survived,
        "end_dist": round(end_dist, 3),
        "end_stars_ref": s_ref.stars,
        "end_stars_mod": s_mod.stars,
        "end_coins_ref": s_ref.coins,
        "end_coins_mod": s_mod.coins,
        "first_div": first_div,
    }


def _absorb_gt_chunk(job):
    snap_f, snap_data, cands, exit_f, ref_end, max_end_dist = job
    g = _W["g"]
    st = _W["st"]
    pads = _W["pads"]
    hits = []
    for label, start_f, rlen, new_p in cands:
        load_snapshot(g, snap_data)
        for k in range(snap_f, start_f):
            g.step_game(pads[k])
        for b, sx, sy in new_p:
            g.step_game(GamePad(b, sx, sy))
        for k in range(start_f + rlen, exit_f):
            g.step_game(pads[k])
        if (
            st.level == ref_end["level"]
            and st.area == ref_end["area"]
            and st.stars == ref_end["stars"]
            and st.save_flags == ref_end["sf"]
            and st.course_stars == ref_end["cs"]
        ):
            ed = math.dist(st.pos, ref_end["pos"])
            if ed <= max_end_dist:
                hits.append({
                    "label": label,
                    "start_frame": start_f,
                    "replace_len": rlen,
                    "new_pads": [list(x) for x in new_p],
                    "end_dist": round(ed, 4),
                    "end_rng": hex(st.rng),
                    "end_gt": st.gt,
                })
    return hits


def search_gt_absorber_0f(
    rom_tag: str,
    m64_path: str,
    entry_f: int,
    exit_f: int,
    dgt: int = -1,
    *,
    lookback_before_div: int = 80,
    max_end_dist: float = 1.0,
    workers: int = 4,
    rng_override: Optional[int] = None,
) -> Dict[str, Any]:
    """Class C: Pinpoint `gt + dgt` divergence and search targeted 0f mid-level absorbers."""
    t0 = time.perf_counter()
    diag = diagnose_gt_divergence(rom_tag, m64_path, entry_f, exit_f, dgt=dgt, rng_override=rng_override)
    if diag["survived_raw"] or diag["first_div"] is None:
        return {"diag": diag, "absorbers": [], "note": "already_survives_raw"}

    div_f = diag["first_div"]["frame"]
    rom_path = jc.JP_ROM if rom_tag == "jp" else jc.US_ROM
    addr = jc.JP if rom_tag == "jp" else jc.US
    _, pads = jc.load_m64(m64_path)
    exit_f = min(exit_f, len(pads))
    pads_tup = [(p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in pads[: exit_f + 32]]

    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, addr)
    for f in range(entry_f):
        g.step_game(pads[f])
    entry_snap = save_snapshot(g)
    # Get ref_end
    for f in range(entry_f, exit_f):
        g.step_game(pads[f])
    ref_end = {
        "level": st.level, "area": st.area, "stars": st.stars,
        "sf": st.save_flags, "cs": st.course_stars, "pos": st.pos,
    }

    # Build snapshot at win_start with dgt applied at entry_f!
    win_start = max(entry_f, div_f - lookback_before_div)
    win_end = min(exit_f - 2, div_f + 8)
    load_snapshot(g, entry_snap)
    write_mem(g, addr["gGlobalTimer"], struct.pack("<I", (st.gt + dgt) & 0xFFFFFFFF))
    if rng_override is not None:
        write_mem(g, addr["gRandomSeed16"], struct.pack("<H", rng_override & 0xFFFF))
    for f in range(entry_f, win_start):
        g.step_game(pads[f])
    win_snap = save_snapshot(g)

    # Generate targeted 0f absorber candidates around [win_start..win_end]:
    # 1) 1f earlier/later button press shifts (A/B/Z)
    # 2) Stick magnitude/angle micro-tweaks (1f and 2f)
    # 3) Camera button taps (CL/CR/R)
    cands = []
    for f in range(win_start, win_end):
        b0, sx0, sy0 = pads_tup[f]
        b1, sx1, sy1 = pads_tup[f + 1]
        # Shift button rising edge 1f earlier or 1f later
        for name, bit in (("A", 0x8000), ("B", 0x4000), ("Z", 0x2000)):
            if not (b0 & bit) and (b1 & bit):
                # 1f earlier
                cands.append((f"early1f_{name}_f{f}", f, 2, [(b0 | bit, sx0, sy0), (b1 & ~bit, sx1, sy1)]))
                # hold 1f extra early
                cands.append((f"hold_early_{name}_f{f}", f, 1, [(b0 | bit, sx0, sy0)]))
                # 1f later
                if f + 2 < exit_f:
                    b2, sx2, sy2 = pads_tup[f + 2]
                    cands.append((f"late1f_{name}_f{f+1}", f + 1, 2, [(b1 & ~bit, sx1, sy1), (b2 | bit, sx2, sy2)]))
        # Stick micro & medium tweaks (every 2f, dense near div_f)
        if f >= div_f - 24 or (f - win_start) % 3 == 0:
            for dx, dy in [(2, 0), (-2, 0), (0, 2), (0, -2), (8, 0), (-8, 0), (0, 8), (0, -8), (20, 0), (-20, 0), (0, 20), (0, -20)]:
                nsx, nsy = clamp_s8(sx0 + dx), clamp_s8(sy0 + dy)
                if (nsx, nsy) != (sx0, sy0):
                    cands.append((f"stick_{dx:+d}_{dy:+d}_f{f}", f, 1, [(b0, nsx, nsy)]))
            # 2f stick nudge
            for dx, dy in [(12, 0), (-12, 0), (0, 12), (0, -12)]:
                cands.append((f"stick2f_{dx:+d}_{dy:+d}_f{f}", f, 2,
                              [(b0, clamp_s8(sx0 + dx), clamp_s8(sy0 + dy)),
                               (b1, clamp_s8(sx1 + dx), clamp_s8(sy1 + dy))]))
            # Camera taps
            for name, bit in (("CL", 0x0002), ("CR", 0x0001), ("R", 0x0010)):
                cands.append((f"cam_{name}_f{f}", f, 1, [(b0 ^ bit, sx0, sy0)]))

    w = max(1, min(4, workers))
    jobs = [(win_start, win_snap, cands[i::w], exit_f, ref_end, max_end_dist) for i in range(w) if cands[i::w]]
    with mp.get_context("spawn").Pool(w, initializer=_init_worker, initargs=(rom_path, rom_tag, pads_tup)) as pool:
        res = [h for lst in pool.map(_absorb_gt_chunk, jobs) for h in lst]
    res.sort(key=lambda h: (h["end_dist"], h["start_frame"]))
    return {
        "diag": diag,
        "window": [win_start, win_end],
        "candidates_tested": len(cands),
        "absorbers_found": len(res),
        "absorbers": res[:32],
        "elapsed_s": round(time.perf_counter() - t0, 2),
    }


# ---------------------------------------------------------------------------
# Generic Multi-Seed Passing-Basin Scanner (Entry or Mid-Level Checkpoint!)
# ---------------------------------------------------------------------------

def _basin_worker(job):
    probe_f, snap_data, exit_f, ref_end, seeds_chunk, dgt_list, check_milestones, max_end_dist = job
    g = _W["g"]
    st = _W["st"]
    addr = _W["addr"]
    pads = _W["pads"]
    rng_addr = addr["gRandomSeed16"]
    gt_addr = addr["gGlobalTimer"]

    load_snapshot(g, snap_data)
    base_gt = st.gt
    hits = []
    near = []

    for rng_val in seeds_chunk:
        for dgt in dgt_list:
            load_snapshot(g, snap_data)
            write_mem(g, rng_addr, struct.pack("<H", rng_val & 0xFFFF))
            if dgt != 0:
                write_mem(g, gt_addr, struct.pack("<I", (base_gt + dgt) & 0xFFFFFFFF))
            aborted = False
            max_c = 0
            for f in range(probe_f, exit_f):
                g.step_game(pads[f])
                c = st.coins
                if c > max_c:
                    max_c = c
                # Staged early-abort checks: `(check_frame, expected_level, min_coins, min_stars, ref_pos, max_pos_err)`
                if check_milestones:
                    for cf, exp_lv, min_c, min_s, rpos, mperr in check_milestones:
                        if f == cf:
                            if (
                                (exp_lv is not None and st.level != exp_lv)
                                or max_c < min_c
                                or st.stars < min_s
                                or (rpos is not None and math.dist(st.pos, rpos) > mperr)
                            ):
                                aborted = True
                                break
                    if aborted:
                        break
            if aborted:
                continue
            ok_state = (
                st.level == ref_end["level"]
                and st.area == ref_end["area"]
                and st.stars == ref_end["stars"]
                and st.save_flags == ref_end["sf"]
                and st.course_stars == ref_end["cs"]
            )
            ed = math.dist(st.pos, ref_end["pos"]) if ok_state else 9999.0
            if ok_state and ed <= max_end_dist:
                hits.append({
                    "rng": f"0x{rng_val:04x}",
                    "rng_int": int(rng_val),
                    "rng_idx": int(RNG_INDEX.get(rng_val, -1)),
                    "dgt": int(dgt),
                    "end_dist": round(ed, 4),
                    "end_rng": f"0x{st.rng:04x}",
                    "max_coins": int(max_c),
                })
            elif ok_state or st.stars >= ref_end["stars"] - 1:
                near.append({
                    "rng": f"0x{rng_val:04x}",
                    "rng_int": int(rng_val),
                    "dgt": int(dgt),
                    "stars": int(st.stars),
                    "max_coins": int(max_c),
                    "end_dist": round(ed, 2),
                })
    return hits, near


def scan_passing_basin(
    rom_tag: str,
    m64_path: str,
    probe_f: int,
    exit_f: int,
    *,
    n_seeds: int = 2048,
    dgt_list: Sequence[int] = (0,),
    max_end_dist: float = 1.0,
    workers: int = 4,
    lens_name: Optional[str] = None,
    around_seed: Optional[int] = None,
    around_radius: int = 0,
    out_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Map the multi-seed passing basin at `probe_f` (course entry OR mid-level) and build RngLens JSON."""
    t0 = time.perf_counter()
    rom_path = jc.JP_ROM if rom_tag == "jp" else jc.US_ROM
    addr = jc.JP if rom_tag == "jp" else jc.US
    _, pads = jc.load_m64(m64_path)
    exit_f = min(exit_f, len(pads))
    pads_tup = [(p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in pads[: exit_f + 4]]

    gen = SM64GameGenerator.from_file(rom_path)
    g = gen.create_game()
    st = jc.FastState(g, addr)
    for f in range(probe_f):
        g.step_game(pads[f])
    probe_snap = save_snapshot(g)
    probe_state = {
        "frame": probe_f,
        "level": st.level,
        "area": st.area,
        "stars": st.stars,
        "coins": st.coins,
        "pos": [round(x, 2) for x in st.pos],
        "rng": st.rng,
        "rng_hex": f"0x{st.rng:04x}",
        "gt": st.gt,
        "action": hex(st.action),
    }

    # Record automatic early-abort checkpoints at 12%, 25%, 45%, 65%, 80% of the segment!
    dur = exit_f - probe_f
    cp_frames = sorted({probe_f + int(dur * frac) for frac in (0.12, 0.25, 0.45, 0.65, 0.80) if int(dur * frac) > 20})
    milestones = []
    max_c_ref = 0
    for f in range(probe_f, exit_f):
        g.step_game(pads[f])
        if st.coins > max_c_ref:
            max_c_ref = st.coins
        if f in cp_frames:
            min_c = max(0, max_c_ref - 10) if max_c_ref >= 15 else 0
            milestones.append((f, st.level if st.level not in (6, 16, 26) else None, min_c, max(0, st.stars - 1), st.pos, 35.0))

    ref_end = {
        "frame": exit_f, "level": st.level, "area": st.area, "stars": st.stars,
        "sf": st.save_flags, "cs": st.course_stars, "pos": st.pos, "rng": st.rng, "gt": st.gt,
    }

    # Always include baseline seed + optional neighborhood around around_seed + n_seeds evenly spaced across 65,114!
    seeds = [int(probe_state["rng"])]
    seen_s = {int(probe_state["rng"])}
    if around_seed is not None and around_radius > 0:
        c_idx = RNG_INDEX.get(around_seed & 0xFFFF)
        if c_idx is not None:
            for off in range(-around_radius, around_radius + 1):
                s = int(RNG_FROM_INDEX[(c_idx + off) % RNG_CYCLE_LEN])
                if s not in seen_s:
                    seen_s.add(s)
                    seeds.append(s)
    stride = max(1, RNG_CYCLE_LEN // max(1, n_seeds))
    for i in range(n_seeds):
        s = int(RNG_FROM_INDEX[(i * stride) % RNG_CYCLE_LEN])
        if s not in seen_s:
            seen_s.add(s)
            seeds.append(s)

    w = max(1, min(4, workers))
    jobs = [
        (probe_f, probe_snap, exit_f, ref_end, seeds[i::w], list(dgt_list), milestones, max_end_dist)
        for i in range(w)
    ]
    with mp.get_context("spawn").Pool(w, initializer=_init_worker, initargs=(rom_path, rom_tag, pads_tup)) as pool:
        res_list = pool.map(_basin_worker, jobs)

    hits = [h for hs, _ in res_list for h in hs]
    near = [n for _, ns in res_list for n in ns]
    hits.sort(key=lambda h: (abs(h["dgt"]), h["end_dist"], h["rng_idx"]))

    passing_seeds_sorted = sorted({h["rng_int"] for h in hits})
    # Construct ready-to-paste RngLens JSON block!
    rng_lens_block = {
        "kind": "RngLens",
        "name": lens_name or f"AutoBasin_L{probe_state['level']}A{probe_state['area']}_f{probe_f}",
        "doc": (
            f"GPU/WASM precomputed passing basin ({len(passing_seeds_sorted)}/{len(seeds)} seeds = "
            f"{100.0 * len(passing_seeds_sorted) / max(1, len(seeds)):.2f}%) at f{probe_f} "
            f"(L{probe_state['level']}A{probe_state['area']}, {probe_state['stars']}*, {probe_state['coins']}c)."
        ),
        "params": {
            "level": probe_state["level"],
            "area": probe_state["area"],
            "center": [round(probe_state["pos"][0], 1), round(probe_state["pos"][1], 1), round(probe_state["pos"][2], 1)],
            "radius": 350.0,
            "min_stars": probe_state["stars"],
            "max_stars": probe_state["stars"],
            "min_coins": max(0, probe_state["coins"] - 5),
            "max_coins": probe_state["coins"] + 5,
            "controllable_only": True,
            "rng_buckets": 12,
            "gt_mod": 0,
            "target_seeds": passing_seeds_sorted,
        },
    }

    payload = {
        "rom": rom_tag,
        "m64": os.path.abspath(m64_path),
        "probe_state": probe_state,
        "exit_frame": exit_f,
        "dgt_list": list(dgt_list),
        "screened_seeds": len(seeds),
        "total_trials": len(seeds) * len(dgt_list),
        "passing_hits": len(hits),
        "unique_passing_seeds": len(passing_seeds_sorted),
        "pass_rate_pct": round(100.0 * len(passing_seeds_sorted) / max(1, len(seeds)), 3),
        "elapsed_s": round(time.perf_counter() - t0, 2),
        "target_seeds": passing_seeds_sorted,
        "rng_lens": rng_lens_block,
        "hits": hits[:256],
        "near_count": len(near),
    }
    if out_path:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w") as fp:
            json.dump(payload, fp, indent=2)
    return payload


def main() -> None:
    ap = argparse.ArgumentParser(description="Mid-Level 0f Manip Miner (Classes A/B/C) & Passing-Basin Scanner")
    ap.add_argument("--mode", required=True, choices=("class-ab", "class-c", "scan-basin"))
    ap.add_argument("--rom", required=True, choices=("jp", "us"))
    ap.add_argument("--m64", required=True)
    ap.add_argument("--start-f", type=int, required=True, help="Start frame (or probe_f for scan-basin)")
    ap.add_argument("--end-f", type=int, required=True, help="Exit/target frame")
    ap.add_argument("--mid-f", type=int, default=None, help="Mid-level critical event frame for Class A")
    ap.add_argument("--step", type=int, default=8)
    ap.add_argument("--dgt", default="-1", help="Comma-separated dgt values (e.g. '0' or '-1,-2,-4')")
    ap.add_argument("--n-seeds", type=int, default=2048)
    ap.add_argument("--around-seed", default=None, help="Center seed hex for dense neighborhood basin scan")
    ap.add_argument("--around-radius", type=int, default=0, help="Neighborhood radius (+/- RNG steps) around --around-seed")
    ap.add_argument("--max-end-dist", type=float, default=0.5)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--tag", default="midlevel")
    ap.add_argument("--lens-name", default=None)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    if args.mode == "class-ab":
        res = mine_midlevel_ab(
            args.rom, args.m64, args.start_f, args.end_f,
            mid_f=args.mid_f, step=args.step, max_end_dist=args.max_end_dist,
            workers=args.workers, seg_tag=args.tag, out_path=args.out,
        )
        print(json.dumps(res["stats"], indent=2), flush=True)
    elif args.mode == "class-c":
        dgt = int(args.dgt.split(",")[0])
        res = search_gt_absorber_0f(
            args.rom, args.m64, args.start_f, args.end_f,
            dgt=dgt, max_end_dist=max(args.max_end_dist, 1.0), workers=args.workers,
        )
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        with open(args.out, "w") as fp:
            json.dump(res, fp, indent=2)
        print(json.dumps({
            "survived_raw": res["diag"]["survived_raw"],
            "first_div": res["diag"]["first_div"]["frame"] if res["diag"]["first_div"] else None,
            "absorbers_found": res.get("absorbers_found", 0),
            "top_absorber": res["absorbers"][0] if res.get("absorbers") else None,
            "elapsed_s": res.get("elapsed_s", 0),
        }, indent=2), flush=True)
    elif args.mode == "scan-basin":
        dgt_list = [int(x) for x in args.dgt.split(",") if x.strip()]
        res = scan_passing_basin(
            args.rom, args.m64, args.start_f, args.end_f,
            n_seeds=args.n_seeds, dgt_list=dgt_list, max_end_dist=max(args.max_end_dist, 1.0),
            workers=args.workers, lens_name=args.lens_name,
            around_seed=int(args.around_seed, 0) if args.around_seed else None,
            around_radius=args.around_radius,
            out_path=args.out,
        )
        print(json.dumps({
            "probe_state": res["probe_state"],
            "screened_seeds": res["screened_seeds"],
            "unique_passing_seeds": res["unique_passing_seeds"],
            "pass_rate_pct": res["pass_rate_pct"],
            "elapsed_s": res["elapsed_s"],
        }, indent=2), flush=True)


if __name__ == "__main__":
    main()
