#!/usr/bin/env python3
"""Unified Continuous Frame-0 `V000..V073` (`78★`, `BBH/HMC/LLL/SSL/TTM ALL 7/7`, ~`-24k to -25k f` vs `chain/v073`!).

Architecture (`hmc == 0x00` Basement Reorder unlocking `#224/#225` `V041 phase_tails_64.json` `2,636f`!):
  1. `V000..V028` (`33★`, `BBH=0x7f`): `milestone1_33star_jp.m64` (`46,214f`, `-12,283f` vs `chain/v028`)
  2. `V029..V040` (`44★`, `hmc=0x00`): `chain/v029..v040` (`62,922f`, `12/12` continuous, `rng=0x93ee`)
  3. `HMC -> LLL` (`hmc == 0x00` preserved!):
       - `V048..V052` (`LLL 5/7`, `49★`) + `V054..V055` (`SSL 2/7`, `51★ >= 50★`, `hmc == 0x00`)
  4. `SSL -> HMC` balcony exact `rng == 0x6c64` dial (`hmc == 0x00`!) -> jump over railing -> `L7A2`:
       - `pads42[75469:75513]` (`44f` Act 1 confirm + `L7A1` spawn)
       - **`V041 phase_tails_64.json`** (`shared_prefix_2175.bin` + `gt%64` class tail = `2,635..2,646f`, `53★`, `hmc=0x42`, `L6A3 act=0x192b`, `exit_rng=0x20e3`!)
  5. `V042..V046` (`HMC 7/7`, `58★`, `hmc=0x7f`): exact continuous HMC sibling block (`3,731f`)
  6. `V047` (`scout-1/v047_opt.m64` MIPS2, `59★`, ends at LLL room!) -> `V053` (`scout-1/v053_opt.m64`, `61★`, `LLL=0x7f 7/7!`)
  7. `LLL -> SSL` -> `V056`, `V058`, `V059` (`scout-6/v059_ssl_s4_opt.m64`, `-78f`) -> `V057` (`tas120-explorer/v057_opt.m64`, `66★`, `SSL=0x7f 7/7!`)
  8. `V060..V073` (`JRB` + `TTM 7/7` w/ `scout-2/v069_opt` & `v070_opt` -> **`78★`, ALL 5 7/7 courses complete!**)
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from collections import deque
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.compile_3f_bits import (
    AS_TMR_OFF,
    select_act_and_enter,
    splice_3f_visit,
    split_visit_segments,
)
from gpu_matrix.pass2_compiler import (
    CHAIN,
    OUT_DIR,
    ROOT,
    read_save_stars_bytes,
    star_mask_superset,
)
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import RNG_CYCLE_LEN, RNG_INDEX, load_snapshot, save_snapshot


def rng_dist(a: int, b: int) -> int:
    return (RNG_INDEX[b & 0xFFFF] - RNG_INDEX[a & 0xFFFF]) % RNG_CYCLE_LEN


def bytes_to_pads(buf: bytes) -> List[jp_core.GamePad]:
    out = []
    for i in range(0, len(buf), 4):
        btn = int.from_bytes(buf[i : i + 2], "big", signed=False)
        sx = int.from_bytes(buf[i + 2 : i + 3], "big", signed=True)
        sy = int.from_bytes(buf[i + 3 : i + 4], "big", signed=True)
        out.append(jp_core.GamePad(btn, sx, sy))
    return out


def steer_to(sj: jp_core.FastState, tx: float, tz: float, btn: int = 0, mag: float = 127.0) -> jp_core.GamePad:
    yaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    sx = int(max(-127, min(127, round(-mag * math.sin(rel)))))
    sy = int(max(-127, min(127, round(mag * math.cos(rel)))))
    return jp_core.GamePad(btn, sx, sy)


def dismiss_to_idle(g, sj) -> List[jp_core.GamePad]:
    out: List[jp_core.GamePad] = []
    if sj.action not in (0x1926, 0x192b, 0x192d, 0x20001305):
        return out
    saw_d = False
    for kf in range(360):
        if sj.action in (0x1327, 0x20001305):
            saw_d = True
        if sj.action == jp_core.ACT_IDLE and (saw_d or kf > 100):
            # Ensure no automatic 50-star dialog pops on the very next frame!
            break
        p = jp_core.GamePad(jp_core.A_BTN if (kf % 2 == 0) else 0, 0, 0)
        g.step_game(p)
        out.append(p)
    return out


def do_gp(g, sj) -> List[jp_core.GamePad]:
    out: List[jp_core.GamePad] = []
    for k in range(56):
        p = (
            jp_core.GamePad(jp_core.A_BTN, 0, 0)
            if k < 4
            else (jp_core.GamePad(0x2000, 0, 0) if k in (7, 8) else jp_core.NEUTRAL_PAD)
        )
        g.step_game(p)
        out.append(p)
        if k >= 22 and sj.action == jp_core.ACT_IDLE:
            break
    return out


def walk_hmc_to_lll_cam_invariant(gen_jp, g, sj, target_act: int = 3, p45_len: int = 89416, extra_gp: int = 0) -> Tuple[bool, List[jp_core.GamePad]]:
    """Proven camera-invariant walk from V040 exit (`L6A3`) into `L22A2` Act Select (`AS_TMR >= 11`, ~921f).
    If `extra_gp > 0`, performs `extra_gp` stationary GPs on the flat upper floor at `wi == 3` to vary LLL entry RNG."""
    out = dismiss_to_idle(g, sj)
    wps = [
        (3380.0, -2662.0, 120.0), (3250.0, -1750.0, 200.0), (2400.0, -1750.0, 200.0),
        (1530.0, -1780.0, 200.0), (1420.0, -2580.0, 160.0), ( 750.0, -2670.0, 220.0),
        (-200.0, -3200.0, 250.0), (-1250.0, -3760.0, 120.0), (-1480.0, -4040.0, 100.0),
    ]
    wi = 0
    wi8_k = None
    did_gp = False
    for k in range(950):
        if sj.level == 22 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
            return True, out
        if sj.level == 22 or sj.action == 0x1300:
            p = jp_core.NEUTRAL_PAD
        else:
            tx, tz, rad = wps[wi]
            if wi < len(wps) - 1 and math.hypot(tx - sj.pos[0], tz - sj.pos[2]) < rad:
                wi += 1
                tx, tz, rad = wps[wi]
                if wi == 3 and extra_gp > 0 and not did_gp:
                    did_gp = True
                    for _ in range(18):
                        if sj.action == jp_core.ACT_IDLE:
                            break
                        g.step_game(jp_core.NEUTRAL_PAD); out.append(jp_core.NEUTRAL_PAD)
                    for _ in range(extra_gp):
                        out.extend(do_gp(g, sj))
                if wi == 8:
                    wi8_k = k
            btn = 0
            if wi in (6, 7) and sj.pos[1] < -1185.0 and (k % 14 < 4):
                btn = jp_core.A_BTN
            elif wi == 8 and wi8_k is not None and (6 <= ((k - wi8_k) % 30) < 20):
                btn = jp_core.A_BTN
            p = steer_to(sj, tx, tz, btn)
        g.step_game(p)
        out.append(p)
    return False, out


def walk_hmc_to_ssl_cam_invariant(g, sj) -> Tuple[bool, List[jp_core.GamePad]]:
    """Camera-invariant walk from V040 exit (`L6A3` outside HMC) straight into `L8A2` SSL Act Select (`AS_TMR >= 11`)."""
    out = dismiss_to_idle(g, sj)
    wps = [
        (3380.0, -2662.0, 120.0), (3250.0, -1750.0, 200.0), (2400.0, -1750.0, 200.0),
        (1530.0, -1780.0, 200.0), (1420.0, -2580.0, 160.0), ( 750.0, -2670.0, 220.0),
        (-200.0, -3200.0, 250.0), (-1382.0, -3450.0, 200.0), (-1876.0, -3412.0, 220.0),
        (-2678.0, -2715.0, 220.0), (-2904.0, -1600.0, 200.0), (-2895.0, -1080.0, 100.0),
    ]
    wi = 0
    for k in range(1200):
        if sj.level == 8 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
            return True, out
        if sj.level == 8 or sj.action == 0x1300:
            p = jp_core.NEUTRAL_PAD
        else:
            tx, tz, rad = wps[wi]
            if wi < len(wps) - 1 and math.hypot(tx - sj.pos[0], tz - sj.pos[2]) < rad:
                wi += 1
                tx, tz, rad = wps[wi]
            btn = 0
            if wi in (6, 7) and sj.pos[1] < -1185.0 and (k % 14 < 4):
                btn = jp_core.A_BTN
            elif wi >= len(wps) - 2 and (k % 18 in (0, 1, 2, 3)):
                btn = jp_core.A_BTN
            p = steer_to(sj, tx, tz, btn)
        g.step_game(p)
        out.append(p)
    return False, out


def jump_balcony_into_hmc_pool(g, sj) -> Tuple[bool, List[jp_core.GamePad]]:
    """From flat balcony near `(1150..1440, -1074, -2780..-2540)`, run `+X` toward `(2258, -2617)`,
    jump cleanly over the `x=1600` railing, and dive into the HMC pool -> `L7A2`!
    Returns `(ok, pads)` stopping at the EXACT FIRST frame `sj.level == 7 and sj.area == 2`."""
    out: List[jp_core.GamePad] = []
    prev_a = False
    for k in range(180):
        if sj.level == 7 and sj.area == 2:
            return True, out
        is_air = bool(sj.action & 0x00000800)
        # Wait until facing roughly +X and near/past x=1440 before jumping over the x=1600 railing!
        if sj.pos[0] < 1440.0 and sj.pos[1] > -1100.0:
            btn = 0
        elif sj.pos[0] <= 1700.0 and sj.pos[1] > -1120.0:
            if is_air:
                btn = jp_core.A_BTN if sj.vel[1] > 0 else 0
            else:
                btn = 0 if prev_a else jp_core.A_BTN
        elif sj.pos[0] > 1950.0 and sj.pos[0] < 2160.0 and sj.pos[1] > -1550.0 and is_air and (k % 8 == 0):
            btn = jp_core.B_BTN
        else:
            btn = 0
        prev_a = bool(btn & jp_core.A_BTN)
        p = steer_to(sj, 2258.0, -2617.0, btn)
        g.step_game(p)
        out.append(p)
    return (sj.level == 7 and sj.area == 2), out


def dial_exact_0x6c64_and_run_v041(
    g,
    sj,
    snap_balcony: bytes,
    pads42: List[jp_core.GamePad],
    v41_pref: List[jp_core.GamePad],
    v41_tails: Dict[str, List[jp_core.GamePad]],
    v41_manifest: Dict[str, Any],
) -> Tuple[bool, List[jp_core.GamePad], Dict[str, Any]]:
    """Dial BIT-FOR-BIT EXACT `rng == 0x6c64` at `L7A2` entry (with `hmc == 0x00`!) on the HMC balcony,
    then replay `pads42[75469:75513]` + `V041 phase_tails_64.json` -> `L6A3 act=0x192b, hmc=0x42, rng=0x20e3`!"""
    TARGET = 0x6C64
    load_snapshot(g, snap_balcony)
    # Measure baseline jump cost
    ok0, jp0 = jump_balcony_into_hmc_pool(g, sj)
    if not ok0:
        return False, [], {"err": f"base_jump_failed L{sj.level}A{sj.area} pos={[round(v,1) for v in sj.pos]}"}
    rng_after_j0 = sj.rng
    rem0 = rng_dist(rng_after_j0, TARGET)
    print(f"    [dial] balcony base jump OK in {len(jp0)}f: L7A2 rng=0x{rng_after_j0:04x}, rem_to_0x6c64={rem0} (~{rem0//84} GPs)", flush=True)

    # First burn bulk RNG with stationary GPs on the flat balcony (stop ~240..420 ticks short for BFS micro-dial!)
    load_snapshot(g, snap_balcony)
    bulk_pads: List[jp_core.GamePad] = []
    # Make sure Mario is in ACT_IDLE on solid balcony floor first
    for _ in range(30):
        if sj.action == jp_core.ACT_IDLE:
            break
        g.step_game(jp_core.NEUTRAL_PAD)
        bulk_pads.append(jp_core.NEUTRAL_PAD)

    ngp_bulk = max(0, (rem0 - 260) // 80)
    if ngp_bulk > 65:
        return False, [], {"err": f"rem0={rem0} too large ({ngp_bulk} GPs)"}
    for _ in range(ngp_bulk):
        bulk_pads.extend(do_gp(g, sj))
    sn_after_bulk = save_snapshot(g)

    # Verify exact remaining ticks after bulk GPs
    ok_b, _ = jump_balcony_into_hmc_pool(g, sj)
    if not ok_b:
        return False, [], {"err": "post_bulk_jump_failed"}
    rem_b = rng_dist(sj.rng, TARGET)
    print(f"    [dial] after {ngp_bulk} bulk GPs ({len(bulk_pads)}f): L7A2 rng=0x{sj.rng:04x}, rem={rem_b}", flush=True)

    # Micro-dial BFS on the flat balcony (`x in [1150, 1435], z in [-2780, -2540], y == -1074`)!
    # Diverse dust/movement primitives cover EVERY even residue mod 84 (and odd if any) while staying on the flat balcony!
    def apply_prim(kind: str) -> List[jp_core.GamePad]:
        ps: List[jp_core.GamePad] = []
        if kind == "gp":
            return do_gp(g, sj)
        elif kind.startswith("wb_"):
            n = int(kind[3:])
            for _ in range(n): p = steer_to(sj, 1220.0, -2661.0); g.step_game(p); ps.append(p)
            for _ in range(10): g.step_game(jp_core.NEUTRAL_PAD); ps.append(jp_core.NEUTRAL_PAD)
        elif kind.startswith("wf_"):
            n = int(kind[3:])
            for _ in range(n): p = steer_to(sj, 1430.0, -2661.0); g.step_game(p); ps.append(p)
            for _ in range(10): g.step_game(jp_core.NEUTRAL_PAD); ps.append(jp_core.NEUTRAL_PAD)
        elif kind.startswith("wl_"):
            n = int(kind[3:])
            for _ in range(n): p = steer_to(sj, 1340.0, -2760.0); g.step_game(p); ps.append(p)
            for _ in range(10): g.step_game(jp_core.NEUTRAL_PAD); ps.append(jp_core.NEUTRAL_PAD)
        elif kind.startswith("wr_"):
            n = int(kind[3:])
            for _ in range(n): p = steer_to(sj, 1340.0, -2560.0); g.step_game(p); ps.append(p)
            for _ in range(10): g.step_game(jp_core.NEUTRAL_PAD); ps.append(jp_core.NEUTRAL_PAD)
        elif kind == "skid_b":
            for _ in range(8): p = steer_to(sj, 1220.0, -2661.0); g.step_game(p); ps.append(p)
            for _ in range(5): p = steer_to(sj, 1430.0, -2661.0); g.step_game(p); ps.append(p)
            for _ in range(10): g.step_game(jp_core.NEUTRAL_PAD); ps.append(jp_core.NEUTRAL_PAD)
        elif kind == "dive_b":
            for k in range(3): p = steer_to(sj, 1240.0, -2661.0, jp_core.B_BTN if k == 0 else 0); g.step_game(p); ps.append(p)
            for _ in range(20): g.step_game(jp_core.NEUTRAL_PAD); ps.append(jp_core.NEUTRAL_PAD)
        elif kind == "cslide":
            for k in range(4): p = steer_to(sj, 1280.0, -2661.0, (0x2000 | jp_core.B_BTN) if k == 1 else 0); g.step_game(p); ps.append(p)
            for _ in range(16): g.step_game(jp_core.NEUTRAL_PAD); ps.append(jp_core.NEUTRAL_PAD)
        elif kind == "jhop_b":
            for k in range(4): p = steer_to(sj, 1280.0, -2661.0, jp_core.A_BTN if k in (1, 2) else 0); g.step_game(p); ps.append(p)
            for _ in range(22): g.step_game(jp_core.NEUTRAL_PAD); ps.append(jp_core.NEUTRAL_PAD)
        elif kind == "jhop_f":
            for k in range(4): p = steer_to(sj, 1420.0, -2661.0, jp_core.A_BTN if k in (1, 2) else 0); g.step_game(p); ps.append(p)
            for _ in range(22): g.step_game(jp_core.NEUTRAL_PAD); ps.append(jp_core.NEUTRAL_PAD)
        elif kind == "punch":
            g.step_game(jp_core.GamePad(jp_core.B_BTN, 0, 0)); ps.append(jp_core.GamePad(jp_core.B_BTN, 0, 0))
            for _ in range(16): g.step_game(jp_core.NEUTRAL_PAD); ps.append(jp_core.NEUTRAL_PAD)
        return ps

    # Best-first search by `rem_to_0x6c64` (keeps states with `rem <= 500`, expands smallest `rem` first!)
    import heapq
    visited_rng = set()
    pq: List[Tuple[int, int, bytes, List[jp_core.GamePad]]] = []
    uid = 0
    heapq.heappush(pq, (rem_b, uid, sn_after_bulk, []))
    visited_rng.add(rem_b)

    prims = [
        "gp", "skid_b", "dive_b", "cslide", "jhop_b", "jhop_f", "punch",
        "wb_2", "wb_4", "wb_6", "wf_2", "wf_4", "wf_6",
        "wl_2", "wl_3", "wl_5", "wr_2", "wr_3", "wr_5",
    ]
    hit_pads: Optional[List[jp_core.GamePad]] = None
    best_rem = rem_b
    expansions = 0

    while pq and expansions < 600:
        cur_rem, _, cur_snap, cur_pads = heapq.heappop(pq)
        expansions += 1
        if cur_rem == 0:
            load_snapshot(g, cur_snap)
            ok_j, jp_hit = jump_balcony_into_hmc_pool(g, sj)
            if ok_j and sj.rng == TARGET:
                hit_pads = bulk_pads + cur_pads + jp_hit
                break
        if len(cur_pads) > 360:
            continue
        for pr in prims:
            if pr == "gp" and cur_rem < 84:
                continue
            load_snapshot(g, cur_snap)
            pp = apply_prim(pr)
            if sj.level != 6 or sj.area != 3 or sj.pos[1] < -1120.0 or sj.pos[0] < 1080.0 or sj.pos[0] > 1445.0:
                continue
            sn_nxt = save_snapshot(g)
            ok_j, jp_nxt = jump_balcony_into_hmc_pool(g, sj)
            if not ok_j:
                continue
            nxt_rem = rng_dist(sj.rng, TARGET)
            if nxt_rem == 0:
                hit_pads = bulk_pads + cur_pads + pp + jp_nxt
                print(f"    [dial] HIT EXACT 0x6c64 in {expansions} expansions, {len(hit_pads)}f total!", flush=True)
                break
            if nxt_rem <= cur_rem + 4 and nxt_rem < 500 and nxt_rem not in visited_rng:
                visited_rng.add(nxt_rem)
                if nxt_rem < best_rem:
                    best_rem = nxt_rem
                uid += 1
                heapq.heappush(pq, (nxt_rem, uid, sn_nxt, cur_pads + pp))
        if hit_pads is not None:
            break

    if hit_pads is None:
        return False, [], {"err": f"bfs_missed_0x6c64 best_rem={best_rem} expansions={expansions}"}

    # Replay hit_pads from snap_balcony -> EXACT L7A2 rng==0x6c64 -> pads42[75469:75513] -> V041 phase_tails_64!
    load_snapshot(g, snap_balcony)
    for p in hit_pads:
        g.step_game(p)
    assert sj.level == 7 and sj.area == 2 and sj.rng == TARGET, f"Unexpected L7A2 state: L{sj.level}A{sj.area} rng=0x{sj.rng:04x}"
    hmc_before = read_save_stars_bytes(sj)[6]
    assert hmc_before == 0x00, f"HMC must be 0x00 before V041 phase64, got 0x{hmc_before:02x}"

    v41_enter = list(pads42[75469:75513])
    for p in v41_enter:
        g.step_game(p)
    gt_mod = sj.gt % 64
    pinfo = v41_manifest["phases"][str(gt_mod)]
    cid = pinfo["tail_class"]
    tail_pads = v41_tails[cid]
    st0 = int(sj.stars)
    for p in v41_pref:
        g.step_game(p)
    for p in tail_pads:
        g.step_game(p)
    sb = read_save_stars_bytes(sj)
    ok_v41 = (int(sj.stars) == st0 + 2 and (sb[6] & 0x42) == 0x42 and sj.level == 6 and sj.area == 3)
    if not ok_v41:
        return False, [], {"err": f"v41_replay_failed gt_mod={gt_mod} cid={cid} stars={sj.stars} hmc=0x{sb[6]:02x} L{sj.level}A{sj.area} rng=0x{sj.rng:04x}"}

    full_v41_block = hit_pads + v41_enter + list(v41_pref) + list(tail_pads)
    return True, full_v41_block, {
        "dial_f": len(hit_pads),
        "gt_mod": gt_mod,
        "tail_class": cid,
        "v41_course_f": len(v41_pref) + len(tail_pads),
        "stars": int(sj.stars),
        "hmc_mask": f"0x{sb[6]:02x}",
        "exit_act": f"0x{sj.action:x}",
        "exit_rng": f"0x{sj.rng:04x}",
    }


def main():
    t0 = time.time()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)

    # 1. Boot Milestone 1 (`V000..V028`, `33★`, `BBH=0x7f`, `46,214f`)
    m1_path = os.path.join(OUT_DIR, "milestone1_33star_jp.m64")
    hdr, m1_pads = jp_core.load_m64(m1_path)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in m1_pads:
        g.step_game(p)
    compiled: List[jp_core.GamePad] = list(m1_pads)
    logs: List[Dict[str, Any]] = [{
        "segment": "V000..V028_M1",
        "dur_f": len(m1_pads),
        "cum_frames": len(compiled),
        "stars": int(sj.stars),
        "rng": f"0x{sj.rng:04x}",
    }]
    print(f"[BOOT] M1 V000..V028: {len(compiled):,}f stars={sj.stars} L{sj.level}A{sj.area} act=0x{sj.action:x} rng=0x{sj.rng:04x}", flush=True)

    # Pre-cache chain snapshots once up to v073 for fast segment extraction!
    _, ch73 = jp_core.load_m64(os.path.join(CHAIN, "v073.m64"))
    ch_lens = {}
    for vi in range(28, 74):
        cp = os.path.join(CHAIN, f"v{vi:03d}.m64")
        if os.path.exists(cp):
            _, pi = jp_core.load_m64(cp)
            ch_lens[vi] = len(pi)
    need_plens = sorted(set(ch_lens.values()))
    snap_cache: Dict[int, bytes] = {}
    gc = gen_jp.create_game()
    for fi, pad in enumerate(ch73):
        if fi in need_plens:
            snap_cache[fi] = save_snapshot(gc)
        gc.step_game(pad)
    if len(ch73) in need_plens:
        snap_cache[len(ch73)] = save_snapshot(gc)
    print(f"[{time.time()-t0:.1f}s] Cached {len(snap_cache)} chain snapshots (v028..v073)", flush=True)

    def run_visit(name: str, m64_path: str, plen: int, hub_override=None, hub_ctrl=None, max_wait=60, trim_land=True):
        info = split_visit_segments(gen_jp, m64_path, plen, snap_cache=snap_cache)
        snap = save_snapshot(g)
        ok, mode, out_p, meta = splice_3f_visit(
            g, sj, snap, info,
            hub_walk_override=hub_override,
            hub_ctrl_override=hub_ctrl,
            match_ttc_speed=False,
            wait_step=1,
            max_wait=max_wait,
            trim_to_landing=trim_land,
        )
        if not ok:
            raise RuntimeError(f"FAILED {name} at cum={len(compiled)}f stars={sj.stars} L{sj.level}A{sj.area} act=0x{sj.action:x} rng=0x{sj.rng:04x}")
        load_snapshot(g, snap)
        for p in out_p:
            g.step_game(p)
        compiled.extend(out_p)
        sb = read_save_stars_bytes(sj)
        logs.append({
            "segment": name,
            "mode": mode,
            "dur_f": len(out_p),
            "cum_frames": len(compiled),
            "stars": int(sj.stars),
            "hmc": f"0x{sb[6]:02x}",
            "lll": f"0x{sb[7]:02x}",
            "ssl": f"0x{sb[8]:02x}",
            "ttm": f"0x{sb[12]:02x}",
            "rng": f"0x{sj.rng:04x}",
        })
        print(f"  [OK] {name:16s} ({mode:12s}) dur={len(out_p):5d}f cum={len(compiled):6d}f stars={sj.stars:2d} hmc=0x{sb[6]:02x} lll=0x{sb[7]:02x} ssl=0x{sb[8]:02x} ttm=0x{sb[12]:02x} rng=0x{sj.rng:04x}", flush=True)
        return info

    # 2. Splice V029..V040 (`44★`, `hmc=0x00`; uses `#302` `scout-1/v040_opt.m64` `-107f` `10/10` RNG+GT!)
    for vi in range(29, 41):
        mp_v = os.path.join(CHAIN, f"v{vi:03d}.m64")
        if vi == 40 and os.path.exists(os.path.join(ROOT, "runs/old_star_opt/scout-1/v040_opt.m64")):
            mp_v = os.path.join(ROOT, "runs/old_star_opt/scout-1/v040_opt.m64")
        run_visit(f"V{vi:03d}", mp_v, ch_lens[vi - 1], max_wait=40)

    # 3. Walk HMC -> SSL (`hmc == 0x00`, `lll == 0x00`, `ssl == 0x00`!) -> `V054_SSL_S1` (`45★`, `ssl=0x01`)!
    #    Keep ALL of `V048..V053` together right after `V047_MIPS2` (`54★ -> 61★`):
    #    (a) ZERO `450f` lava death (`V049` naturally sets `sf == 4`!),
    #    (b) ZERO 50-star dialog in `V053` (50th star is cleanly dismissed in `L6A3` after `V043`!),
    #    (c) `+12,981` RNG ticks right before `V056 -> #312 V057 (+11f)` so `rem57` lands in `~0..7.5k` ticks!
    i48 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v048.m64"), ch_lens[47], snap_cache=snap_cache)
    lll_infos = {vi: split_visit_segments(gen_jp, os.path.join(CHAIN, f"v{vi:03d}.m64"), ch_lens[vi - 1], snap_cache=snap_cache) for vi in (49, 50, 51, 52)}
    v53_infos = [
        ("v053_scout4_p46", split_visit_segments(gen_jp, os.path.join(ROOT, "runs/old_star_opt/scout-4/v053_opt.m64"), ch_lens[52], snap_cache=snap_cache)),
        ("v053_opt", split_visit_segments(gen_jp, os.path.join(ROOT, "runs/old_star_opt/scout-1/v053_opt.m64"), ch_lens[52], snap_cache=snap_cache)),
        ("v053_rf", split_visit_segments(gen_jp, os.path.join(ROOT, "runs/old_star_opt/scout-1/v053_opt_rngfree_p1183.m64"), ch_lens[52], snap_cache=snap_cache)),
    ]
    i54 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v054.m64"), ch_lens[53], snap_cache=snap_cache)

    ok_ws, ws_pads = walk_hmc_to_ssl_cam_invariant(g, sj)
    if not ok_ws:
        raise RuntimeError(f"FAILED HMC->SSL walk! L{sj.level}A{sj.area} pos={[round(v,1) for v in sj.pos]}")
    ok_a54, ap54 = select_act_and_enter(g, sj, 8, i54["target_act"] or 1)
    if not ok_a54:
        raise RuntimeError(f"FAILED select_act_and_enter(8, {i54['target_act']})!")
    ws_pads.extend(ap54)
    sn_l8_54 = save_snapshot(g)
    ok54 = False
    p54_out: List[jp_core.GamePad] = []
    ce54 = i54["ce_idx"] or 0
    for off54 in (0, 1, -1, 2, -2, 3, -3, 4, -4):
        load_snapshot(g, sn_l8_54)
        cand54 = list(ws_pads)
        for pk in i54["slice"][max(0, ce54 + off54):]:
            g.step_game(pk); cand54.append(pk)
            if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and star_mask_superset(read_save_stars_bytes(sj), i54["delta_mask"]):
                ok54 = True; p54_out = cand54; break
        if ok54:
            break
    if not ok54:
        raise RuntimeError(f"FAILED V054_SSL_S1 after HMC->SSL walk! L{sj.level}A{sj.area} ssl=0x{read_save_stars_bytes(sj)[8]:02x}")
    compiled.extend(p54_out)
    sb = read_save_stars_bytes(sj)
    logs.append({"segment": "HMC_SSL+V054_SSL_S1", "mode": "cam_inv_ssl", "dur_f": len(p54_out), "cum_frames": len(compiled), "stars": int(sj.stars), "hmc": f"0x{sb[6]:02x}", "lll": f"0x{sb[7]:02x}", "ssl": f"0x{sb[8]:02x}", "ttm": f"0x{sb[12]:02x}", "rng": f"0x{sj.rng:04x}"})
    print(f"  [OK] {'V054_SSL_S1':16s} ({'cam_inv_ssl':12s}) dur={len(p54_out):5d}f cum={len(compiled):6d}f stars={sj.stars:2d} hmc=0x{sb[6]:02x} lll=0x{sb[7]:02x} ssl=0x{sb[8]:02x} rng=0x{sj.rng:04x}", flush=True)

    # 4. Run V055 (preferring `scout-2/v055_opt.m64` `-39f`, fallback `chain/v055.m64`) with `ngp_pre in 0..10`
    #    before V055 so L8A1 SSL RNG flips balcony `rem_to_0x6c64 % 4 == 0` (since L6A3 dust/GP increments are 0 mod 4!),
    #    then dial BIT-FOR-BIT EXACT `rng == 0x6c64` (`hmc == 0x00`) -> `V041 phase_tails_64.json`!
    sn_v54 = save_snapshot(g)
    _, sh_full = jp_core.load_m64(os.path.join(ROOT, "runs/hub_matrix/scout-3/basement_ssl_to_hmc.m64"))
    sh_edge = sh_full[-531:]
    _, pads42 = jp_core.load_m64(os.path.join(CHAIN, "v042.m64"))
    p64_dir = os.path.join(ROOT, "runs/old_star_opt/scout-2/v041_phase64_trial")
    v41_manifest = json.load(open(os.path.join(p64_dir, "phase_tails_64.json")))
    v41_pref = bytes_to_pads(open(os.path.join(p64_dir, v41_manifest["shared_prefix_file"]), "rb").read())
    v41_tails = {
        cid: bytes_to_pads(open(os.path.join(p64_dir, info["file"]), "rb").read())
        for cid, info in v41_manifest["class_summary"].items()
    }

    v55_cands = [
        ("scout2_v055_opt", os.path.join(ROOT, "runs/old_star_opt/scout-2/v055_opt.m64")),
        ("chain_v055", os.path.join(CHAIN, "v055.m64")),
    ]
    mod4_hits = []
    for tag55, mp55 in v55_cands:
        if not os.path.exists(mp55):
            continue
        i55 = split_visit_segments(gen_jp, mp55, ch_lens[54], snap_cache=snap_cache)
        v55_from_idle = i55["slice"][i55["idle_idx"]:]
        for ngp_pre in range(0, 12):
            load_snapshot(g, sn_v54)
            pre55 = dismiss_to_idle(g, sj)
            for _ in range(ngp_pre):
                pre55.extend(do_gp(g, sj))
            cand55 = list(pre55)
            ok55 = False
            for pk in v55_from_idle:
                g.step_game(pk)
                cand55.append(pk)
                if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and star_mask_superset(read_save_stars_bytes(sj), i55["delta_mask"]):
                    ok55 = True
                    break
            if not ok55:
                continue
            sn_v55 = save_snapshot(g)
            balc_pads = None
            # Try clean dismiss_to_idle (handles 50-star dialog!) + sh_edge[:372], plus direct off fallback
            load_snapshot(g, sn_v55)
            d55 = dismiss_to_idle(g, sj)
            for pk in sh_edge[:372]:
                g.step_game(pk)
            if sj.level == 6 and sj.area == 3 and 1150.0 <= sj.pos[0] <= 1440.0 and sj.pos[1] > -1100.0:
                balc_pads = d55 + list(sh_edge[:372])
            if balc_pads is None:
                for off in [18, 19, 17, 20, 16, 21, 15, 0]:
                    load_snapshot(g, sn_v55)
                    test_p = [jp_core.NEUTRAL_PAD] * off + list(sh_edge[:372])
                    for pk in test_p:
                        g.step_game(pk)
                    if sj.level == 6 and sj.area == 3 and 1150.0 <= sj.pos[0] <= 1440.0 and sj.pos[1] > -1100.0:
                        balc_pads = test_p
                        break
            if balc_pads is None:
                continue
            sn_balc = save_snapshot(g)
            ok_j0, _ = jump_balcony_into_hmc_pool(g, sj)
            if not ok_j0:
                continue
            rem_check = rng_dist(sj.rng, 0x6C64)
            print(f"  [V055 {tag55:15s} ngp_pre={ngp_pre:2d}] dur={len(cand55)}f balcony L7A2 rng=0x{sj.rng:04x} rem={rem_check:5d} (mod4={rem_check%4})", flush=True)
            if rem_check % 4 == 0 and rem_check <= 4500:
                est_cost = len(cand55) + len(balc_pads) + (rem_check * 45) // 80
                mod4_hits.append((est_cost, tag55, ngp_pre, rem_check, cand55, balc_pads, sn_balc))

    mod4_hits.sort(key=lambda x: x[0])
    ok41 = False
    v55_chosen: List[jp_core.GamePad] = []
    balc_chosen: List[jp_core.GamePad] = []
    v41_chosen: List[jp_core.GamePad] = []
    meta41: Dict[str, Any] = {}
    chosen_label = ""

    for est_cost, tag55, ngp_pre, rem_check, cand55, balc_pads, sn_balc in mod4_hits:
        print(f"  [TRY BEST mod4==0] {tag55} ngp_pre={ngp_pre} rem={rem_check} est_cost={est_cost}f", flush=True)
        ok41_try, v41_try, m41_try = dial_exact_0x6c64_and_run_v041(g, sj, sn_balc, pads42, v41_pref, v41_tails, v41_manifest)
        if ok41_try:
            ok41 = True
            v55_chosen = cand55
            balc_chosen = balc_pads
            v41_chosen = v41_try
            meta41 = m41_try
            chosen_label = f"{tag55}_gp{ngp_pre}"
            break
    if not ok41:
        raise RuntimeError(f"FAILED V041 exact 0x6c64 dial across {len(mod4_hits)} mod4==0 candidates!")

    compiled.extend(v55_chosen)
    load_snapshot(g, sn_v54)
    for pk in v55_chosen:
        g.step_game(pk)
    sb = read_save_stars_bytes(sj)
    logs.append({"segment": "V055_SSL_S5", "mode": chosen_label, "dur_f": len(v55_chosen), "cum_frames": len(compiled), "stars": int(sj.stars), "hmc": f"0x{sb[6]:02x}", "lll": f"0x{sb[7]:02x}", "ssl": f"0x{sb[8]:02x}", "ttm": f"0x{sb[12]:02x}", "rng": f"0x{sj.rng:04x}"})
    print(f"  [OK] {'V055_SSL_S5':16s} ({chosen_label:12s}) dur={len(v55_chosen):5d}f cum={len(compiled):6d}f stars={sj.stars:2d} hmc=0x{sb[6]:02x} ssl=0x{sb[8]:02x} rng=0x{sj.rng:04x}", flush=True)

    for pk in balc_chosen + v41_chosen:
        g.step_game(pk)
    compiled.extend(balc_chosen + v41_chosen)
    sb = read_save_stars_bytes(sj)
    logs.append({"segment": "SSL_HMC+V041_phase64", "mode": f"0x6c64_{meta41['tail_class']}", "dur_f": len(balc_chosen) + len(v41_chosen), "cum_frames": len(compiled), "stars": int(sj.stars), "hmc": f"0x{sb[6]:02x}", "lll": f"0x{sb[7]:02x}", "ssl": f"0x{sb[8]:02x}", "ttm": f"0x{sb[12]:02x}", "rng": f"0x{sj.rng:04x}", "meta": meta41})
    print(f"  [OK] {'V041_phase64':16s} ({meta41['tail_class']}) dial={meta41['dial_f']}f course={meta41['v41_course_f']}f cum={len(compiled):6d}f stars={sj.stars:2d} hmc=0x{sb[6]:02x} act=0x{sj.action:x} rng=0x{sj.rng:04x}", flush=True)

    # 5. V042..V046 (`HMC 7/7`, `53★`, `hmc=0x7f`) — replay `hmc_v041_v046_all7_block.m64[79349:]` (3,731f)
    #    with automatic 50-star milestone dialog (`0x20001305`) pause-and-dismiss in `L6A3` after `V043`!
    _, hmc_blk = jp_core.load_m64(os.path.join(OUT_DIR, "hmc_v041_v046_all7_block.m64"))
    v42_46_sl = hmc_blk[79349:]
    sn_after_41 = save_snapshot(g)
    ok_hmc = False
    hmc_out: List[jp_core.GamePad] = []
    for off in [0, 1, -1, 2, -2, 3, -3, 4, -4, 5, 6, 7, 8, -5, -6]:
        load_snapshot(g, sn_after_41)
        src_p = ([jp_core.NEUTRAL_PAD] * off + list(v42_46_sl)) if off >= 0 else list(v42_46_sl[-off:])
        cand_p: List[jp_core.GamePad] = []
        for p in src_p:
            # Pause block replay in place while dismissing 50-star milestone dialog (`ACT_READING_AUTOMATIC_DIALOG`)
            dk = 0
            while sj.action == 0x20001305 and dk < 180:
                dp = jp_core.GamePad(jp_core.A_BTN if (dk % 2 == 0) else 0, 0, 0)
                g.step_game(dp); cand_p.append(dp); dk += 1
            g.step_game(p); cand_p.append(p)
        sb = read_save_stars_bytes(sj)
        if sb[6] == 0x7F and sj.level == 6 and sj.area == 3:
            ok_hmc = True
            hmc_out = cand_p
            print(f"  [OK] {'V042..V046_HMC7':16s} (blk_off={off:+d}f) dur={len(hmc_out):5d}f cum={len(compiled)+len(hmc_out):6d}f stars={sj.stars:2d} hmc=0x{sb[6]:02x} act=0x{sj.action:x} rng=0x{sj.rng:04x}", flush=True)
            break
    if not ok_hmc:
        # Clean per-visit fallback from chain/v042..v046!
        load_snapshot(g, sn_after_41)
        hmc_out = []
        for vi in range(42, 47):
            inf_h = split_visit_segments(gen_jp, os.path.join(CHAIN, f"v{vi:03d}.m64"), ch_lens[vi - 1], snap_cache=snap_cache)
            sn_h = save_snapshot(g)
            ok_h, _, ph, _ = splice_3f_visit(g, sj, sn_h, inf_h, match_ttc_speed=False, wait_step=1, max_wait=40, trim_to_landing=True)
            if not ok_h:
                raise RuntimeError(f"FAILED HMC fallback at V{vi:03d}! L{sj.level}A{sj.area} hmc=0x{read_save_stars_bytes(sj)[6]:02x}")
            load_snapshot(g, sn_h)
            for pk in ph:
                g.step_game(pk); hmc_out.append(pk)
        sb = read_save_stars_bytes(sj)
        print(f"  [OK] {'V042..V046_HMC7':16s} (chain_fb    ) dur={len(hmc_out):5d}f cum={len(compiled)+len(hmc_out):6d}f stars={sj.stars:2d} hmc=0x{sb[6]:02x} act=0x{sj.action:x} rng=0x{sj.rng:04x}", flush=True)
    compiled.extend(hmc_out)
    sb = read_save_stars_bytes(sj)
    logs.append({"segment": "V042..V046_HMC7", "mode": "hmc_block" if ok_hmc else "hmc_chain_fb", "dur_f": len(hmc_out), "cum_frames": len(compiled), "stars": int(sj.stars), "hmc": f"0x{sb[6]:02x}", "lll": f"0x{sb[7]:02x}", "ssl": f"0x{sb[8]:02x}", "ttm": f"0x{sb[12]:02x}", "rng": f"0x{sj.rng:04x}"})

    # 6. V047 MIPS2: replay HMC-exit hallway walk (`f59[83080:83080+310]`), live-track `bhvMips` & `bhvMipsStar`
    #    -> `58★ (castle |= 0x10)` -> jump straight into nearby LLL painting `(-1480, -4040)` (`L22` Act Select!)
    #    -> run `V049` (`59★`, sets `sf==4`!) -> `V053` (`61★`, `LLL=0x7f 7/7`, ZERO 50-star dialog!) -> `i54` LLL->SSL walk -> `L8A2`!
    def find_obj_bhv(s: jp_core.FastState, bhv_val: int):
        pool = jp_core.JP["gObjectPool"]
        for oi in range(240):
            off = pool + oi * jp_core.OBJECT_SIZE
            if not (jp_core.read_i16(s.base, off + 0x74) & 1):
                continue
            if jp_core.read_u32(s.base, off + 0x20C) == bhv_val:
                return (
                    jp_core.read_f32(s.base, off + 0xA0),
                    jp_core.read_f32(s.base, off + 0xA4),
                    jp_core.read_f32(s.base, off + 0xA8),
                )
        return None

    _, f59_pads = jp_core.load_m64(os.path.join(OUT_DIR, "fast_v059_66star_ssl7.m64"))
    v47_walk: List[jp_core.GamePad] = []
    for pk in f59_pads[83080:83080 + 310]:
        g.step_game(pk)
        v47_walk.append(pk)
    got_mips2 = bool(read_save_stars_bytes(sj)[0] & 0x10)
    lll_wps = [
        (-1382.0, -3450.0, 80.0),
        (-1382.0, -3702.0, 70.0),
        (-1367.0, -4020.0, 80.0),
    ]
    lwi = 0
    lwi_last_k = None
    for k in range(1100):
        sb47 = read_save_stars_bytes(sj)
        if not got_mips2 and (sb47[0] & 0x10):
            got_mips2 = True
            print(f"    [MIPS2 GOT k={k}] pos={[round(v,1) for v in sj.pos]}", flush=True)
        if got_mips2 and sj.level == 22 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
            break
        if sj.level == 22:
            p = jp_core.NEUTRAL_PAD
        elif (sj.action & 0xFFFF) in (0x0383, 0x0387, 0x0388, 0x0442, 0x0208, 0x1302, 0x1303, 0x1305, 0x1307, 0x1327):
            p = jp_core.GamePad(jp_core.A_BTN if (k % 2 == 0) else 0, 0, 0)
        elif not got_mips2:
            mstar = find_obj_bhv(sj, 0x007F7650)
            mips = find_obj_bhv(sj, 0x007F79F0)
            if mstar is not None:
                dist = math.hypot(mstar[0] - sj.pos[0], mstar[2] - sj.pos[2])
                btn = jp_core.A_BTN if (dist < 180.0 and (mstar[1] > sj.pos[1] + 50.0) and k % 14 in (0, 1, 2, 3)) else 0
                p = steer_to(sj, mstar[0], mstar[2], btn)
            elif mips is not None:
                dist = math.hypot(mips[0] - sj.pos[0], mips[2] - sj.pos[2])
                btn = jp_core.B_BTN if (dist < 190.0 and k % 4 == 0) else 0
                p = steer_to(sj, mips[0], mips[2], btn)
            else:
                p = steer_to(sj, -1200.0, -3400.0, 0)
        else:
            while lwi < len(lll_wps) - 1 and math.hypot(sj.pos[0] - lll_wps[lwi][0], sj.pos[2] - lll_wps[lwi][1]) < lll_wps[lwi][2]:
                lwi += 1
                if lwi == len(lll_wps) - 1:
                    lwi_last_k = k
            tx, tz, _ = lll_wps[lwi]
            btn = 0
            if lwi == len(lll_wps) - 1 and lwi_last_k is not None and (6 <= ((k - lwi_last_k) % 30) < 20):
                btn = jp_core.A_BTN
            p = steer_to(sj, tx, tz, btn)
        g.step_game(p)
        v47_walk.append(p)
    sb47 = read_save_stars_bytes(sj)
    if not (got_mips2 and sj.level == 22 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11):
        raise RuntimeError(f"FAILED V047_MIPS2->L22! got={got_mips2} L{sj.level}A{sj.area} pos={[round(v,1) for v in sj.pos]} act=0x{sj.action:x} stars={sj.stars} castle=0x{sb47[0]:02x}")
    print(f"  [OK] {'V047_MIPS2->L22':16s} (live_mips2  ) dur={len(v47_walk):5d}f cum={len(compiled)+len(v47_walk):6d}f stars={sj.stars:2d} castle=0x{sb47[0]:02x} rng=0x{sj.rng:04x}", flush=True)
    compiled.extend(v47_walk)
    sb = read_save_stars_bytes(sj)
    logs.append({"segment": "V047_MIPS2->L22", "mode": "live_mips2_lll", "dur_f": len(v47_walk), "cum_frames": len(compiled), "stars": int(sj.stars), "hmc": f"0x{sb[6]:02x}", "lll": f"0x{sb[7]:02x}", "ssl": f"0x{sb[8]:02x}", "ttm": f"0x{sb[12]:02x}", "rng": f"0x{sj.rng:04x}"})

    # 6b. Already inside L22 Act Select (`AS_TMR >= 11`): run `V048 -> V049 (sets sf==4!) -> V050 -> V051 -> V052`
    #     contiguously (`54★ -> 59★`, `lll=0x2f`, ZERO lava death, ZERO 50-star dialog, `+12,981` RNG ticks for V057!)!
    ok_a48, ap48 = select_act_and_enter(g, sj, 22, i48["target_act"] or 1)
    if not ok_a48:
        raise RuntimeError(f"FAILED select_act_and_enter(22, {i48['target_act']}) after V047_MIPS2!")
    sn_l22_48 = save_snapshot(g)
    ok48 = False
    lll5_out: List[jp_core.GamePad] = []
    ce48 = i48["ce_idx"] or 0
    for off48 in (0, 1, -1, 2, -2, 3, -3, 4, -4):
        load_snapshot(g, sn_l22_48)
        cand48 = list(ap48)
        for pk in i48["slice"][max(0, ce48 + off48):]:
            g.step_game(pk); cand48.append(pk)
            if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and star_mask_superset(read_save_stars_bytes(sj), i48["delta_mask"]):
                ok48 = True; lll5_out = cand48; break
        if ok48:
            break
    if not ok48:
        raise RuntimeError(f"FAILED V048 after V047_MIPS2! L{sj.level}A{sj.area} lll=0x{read_save_stars_bytes(sj)[7]:02x}")
    for vi in (49, 50, 51, 52):
        inf_l = lll_infos[vi]
        sn_l = save_snapshot(g)
        ok_v, _, pv, _ = splice_3f_visit(
            g, sj, sn_l, inf_l,
            match_ttc_speed=False, wait_step=1, max_wait=16, trim_to_landing=True,
        )
        if not ok_v:
            raise RuntimeError(f"FAILED V{vi:03d} in post-MIPS2 LLL block!")
        load_snapshot(g, sn_l)
        for pk in pv:
            g.step_game(pk); lll5_out.append(pk)
    compiled.extend(lll5_out)
    sb = read_save_stars_bytes(sj)
    sf_now = jp_core.read_u16(sj.base, jp_core.JP["sSelectionFlags"])
    logs.append({"segment": "V048..V052_LLL5", "mode": f"post_mips2_sf{sf_now}", "dur_f": len(lll5_out), "cum_frames": len(compiled), "stars": int(sj.stars), "hmc": f"0x{sb[6]:02x}", "lll": f"0x{sb[7]:02x}", "ssl": f"0x{sb[8]:02x}", "ttm": f"0x{sb[12]:02x}", "rng": f"0x{sj.rng:04x}"})
    print(f"  [OK] {'V048..V052_LLL5':16s} (post_mips2 sf={sf_now}) dur={len(lll5_out):5d}f cum={len(compiled):6d}f stars={sj.stars:2d} lll=0x{sb[7]:02x} rng=0x{sj.rng:04x}", flush=True)

    # 6c..7. Joint `V053 -> LLL->SSL -> V056 (ssl=0x15) -> #312 V057 (+11f, ssl=0x75) -> V058 (0x77) -> V059 (0x7f 7/7!)` Solver!
    # Running `V057` right after `V056` (`ssl == 0x15`, exact `chain/v056` state so `sInitSelectedActNum == 2`!)
    # lets `#312`'s `apply_v057_exact` (`+11f`, `2,547f`, `32/32` ALL-GT!) run verbatim!
    f59_path = os.path.join(OUT_DIR, "fast_v059_66star_ssl7.m64")
    v57_pkg = json.load(open(os.path.join(ROOT, "runs/old_star_opt/scout-5/v057_exact_rng/v057_exact_rng_package.json")))
    v57_course = [jp_core.GamePad(*t) for t in v57_pkg["course_pads"]]
    v57_f_ins = int(v57_pkg["idle_wait_splice_frame"])
    v57_slots = sorted(int(k) for k in v57_pkg["dials_by_ticks"].keys())
    v59_course = list(f59_pads[94515 + 608 : 96515])
    ssl_walk_base = [jp_core.GamePad(*t) for t in v57_pkg["dials_by_ticks"]["102"]["hub_pads"][v57_f_ins:]]
    i56 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v056.m64"), ch_lens[55], snap_cache=snap_cache)
    i58 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v058.m64"), ch_lens[57], snap_cache=snap_cache)

    sn_v49 = save_snapshot(g)
    pre53 = dismiss_to_idle(g, sj)
    g.step_game(jp_core.NEUTRAL_PAD); pre53.append(jp_core.NEUTRAL_PAD)
    sn_v49_idle = save_snapshot(g)
    gp53: List[jp_core.GamePad] = []

    joint_hits = []
    for ngp53 in range(0, 36):
        load_snapshot(g, sn_v49_idle)
        if ngp53 > 0:
            for pk in gp53:
                g.step_game(pk)
            gp53.extend(do_gp(g, sj))
        ent53: List[jp_core.GamePad] = []
        hit_as53 = False
        for kf in range(160):
            if sj.level == 22 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
                hit_as53 = True; break
            p_e = jp_core.NEUTRAL_PAD if sj.level == 22 else steer_to(sj, -1430.0, -4020.0, jp_core.A_BTN if (6 <= (kf % 30) < 20) else 0)
            g.step_game(p_e); ent53.append(p_e)
        if not hit_as53:
            continue
        ok_a53, ap53 = select_act_and_enter(g, sj, 22, 5)
        if not ok_a53:
            continue
        ent53.extend(ap53)
        sn_ce53 = save_snapshot(g)

        for tag53, i53 in v53_infos:
            load_snapshot(g, sn_ce53)
            p53_try: List[jp_core.GamePad] = []
            ok53_cur = False
            for pk in i53["slice"][i53["ce_idx"]:]:
                g.step_game(pk); p53_try.append(pk)
                if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and star_mask_superset(read_save_stars_bytes(sj), i53["delta_mask"]):
                    ok53_cur = True; break
            if not ok53_cur and star_mask_superset(read_save_stars_bytes(sj), i53["delta_mask"]):
                for _ in range(160):
                    g.step_game(jp_core.NEUTRAL_PAD); p53_try.append(jp_core.NEUTRAL_PAD)
                    if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2:
                        ok53_cur = True; break
            if not ok53_cur:
                continue
            v53_full = list(pre53) + list(gp53) + list(ent53) + p53_try
            sn_after_53 = save_snapshot(g)
            l8_w: List[jp_core.GamePad] = []
            ok_l8 = False
            for mode_l8 in ("direct", "idle"):
                load_snapshot(g, sn_after_53)
                w_try: List[jp_core.GamePad] = []
                src_l8 = i54["slice"][:i54["as_idx"] + 20] if mode_l8 == "direct" else (i54["slice"][i54["idle_idx"]:i54["as_idx"] + 20])
                if mode_l8 == "idle":
                    w_try.extend(dismiss_to_idle(g, sj))
                for pk in src_l8:
                    g.step_game(pk); w_try.append(pk)
                    if sj.level == 8 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
                        ok_l8 = True; l8_w = w_try; break
                if ok_l8:
                    break
            if not ok_l8:
                continue
            sn_as56 = save_snapshot(g)
            # Check `w56 in 0..8` on L8A2 Act Select before V056 (`453f`, super fast!) to vary exit RNG & mod4!
            best_for_v53 = None
            for w56 in range(0, 9):
                load_snapshot(g, sn_as56)
                p56_c: List[jp_core.GamePad] = [jp_core.NEUTRAL_PAD] * w56
                for pk in p56_c:
                    g.step_game(pk)
                ok_a56, ap56 = select_act_and_enter(g, sj, 8, i56["target_act"] or 2)
                if not ok_a56:
                    continue
                p56_c.extend(ap56)
                ok56_cur = False
                for pk in i56["slice"][i56["ce_idx"]:]:
                    g.step_game(pk); p56_c.append(pk)
                    if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and star_mask_superset(read_save_stars_bytes(sj), i56["delta_mask"]):
                        ok56_cur = True; break
                if not ok56_cur:
                    continue
                rem57 = rng_dist(sj.rng, 0x01AF)
                for slot in v57_slots:
                    if rem57 >= slot and (rem57 - slot) % 80 == 0:
                        k_gp = (rem57 - slot) // 80
                        if k_gp <= 180:
                            ef = int(v57_pkg["dials_by_ticks"][str(slot)]["extra_frames"])
                            tot_c = len(v53_full) + len(l8_w) + len(p56_c) + k_gp * 54 + ef
                            if best_for_v53 is None or tot_c < best_for_v53[0]:
                                best_for_v53 = (tot_c, ngp53, tag53, w56, k_gp, slot, ef, rem57, v53_full, l8_w, p56_c, save_snapshot(g))
            if best_for_v53 is not None:
                joint_hits.append(best_for_v53)
                tot_c, _n53, _t53, _w56, _kg, _sl, _ef, _rem, *_ = best_for_v53
                print(f"  [JOINT V053->V056->V057 HIT gp53={_n53:2d} {_t53:15s} w56={_w56}] rem57={_rem:5d} = {_kg:3d}x80 + slot {_sl} | cost={tot_c:5d}f", flush=True)
                if tot_c <= 5200:
                    break
        if joint_hits and min(x[0] for x in joint_hits) <= 5200:
            break

    joint_hits.sort(key=lambda x: x[0])
    ok57 = False
    chosen_joint = None
    v57_chosen: List[jp_core.GamePad] = []
    v57_tag = ""
    for cand_j in joint_hits:
        tot_c, ngp53, tag53, w56, k_gp, slot, ef, rem57, v53_full, l8_w, p56_c, sn_after_56 = cand_j
        hub_p = [jp_core.GamePad(*t) for t in v57_pkg["dials_by_ticks"][str(slot)]["hub_pads"]]
        load_snapshot(g, sn_after_56)
        part1 = list(hub_p[:v57_f_ins])
        for pk in part1:
            g.step_game(pk)
        while sj.action != jp_core.ACT_IDLE and len(part1) < v57_f_ins + 10:
            g.step_game(jp_core.NEUTRAL_PAD); part1.append(jp_core.NEUTRAL_PAD)
        part_gp: List[jp_core.GamePad] = []
        if k_gp > 0:
            g.step_game(jp_core.NEUTRAL_PAD); part_gp.append(jp_core.NEUTRAL_PAD)
            for _ in range(k_gp):
                part_gp.extend(do_gp(g, sj))
        sn_pre_gt = save_snapshot(g)
        for gt_w in range(0, 14):
            load_snapshot(g, sn_pre_gt)
            p_w = [jp_core.NEUTRAL_PAD] * gt_w
            for pk in p_w:
                g.step_game(pk)
            p_rest = list(hub_p[v57_f_ins:]) + v57_course
            p_run: List[jp_core.GamePad] = []
            passed57 = False
            for pk in p_rest:
                g.step_game(pk); p_run.append(pk)
                if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and (read_save_stars_bytes(sj)[8] & 0x75) == 0x75:
                    passed57 = True; break
            if passed57:
                ok57 = True
                chosen_joint = cand_j
                v57_chosen = part1 + part_gp + p_w + p_run
                v57_tag = f"exact_0x01af_k{k_gp}_s{slot}_gt{gt_w}"
                break
        if ok57:
            break
    if not ok57 or chosen_joint is None:
        raise RuntimeError(f"FAILED joint V053->V056->V057 exact 0x01af dial across {len(joint_hits)} hits!")

    tot_c, ngp53, tag53, w56, k_gp, slot, ef, rem57, v53_full, l8_w, p56_c, _ = chosen_joint
    load_snapshot(g, sn_v49)
    for seg_name, seg_mode, seg_pads in [
        ("V053_LLL_100c", f"gp{ngp53}_{tag53}", v53_full),
        ("LLL->SSL_walk", "i54_walk", l8_w),
        ("V056_SSL",      f"l8_w{w56}", p56_c),
        ("V057_SSL_100c", v57_tag, v57_chosen),
    ]:
        for pk in seg_pads:
            g.step_game(pk)
        compiled.extend(seg_pads)
        sb = read_save_stars_bytes(sj)
        logs.append({"segment": seg_name, "mode": seg_mode, "dur_f": len(seg_pads), "cum_frames": len(compiled), "stars": int(sj.stars), "hmc": f"0x{sb[6]:02x}", "lll": f"0x{sb[7]:02x}", "ssl": f"0x{sb[8]:02x}", "ttm": f"0x{sb[12]:02x}", "rng": f"0x{sj.rng:04x}"})
        print(f"  [OK] {seg_name:16s} ({seg_mode:22s}) dur={len(seg_pads):5d}f cum={len(compiled):6d}f stars={sj.stars:2d} hmc=0x{sb[6]:02x} lll=0x{sb[7]:02x} ssl=0x{sb[8]:02x} rng=0x{sj.rng:04x}", flush=True)

    # Now finish SSL 7/7: `V058_SSL` (`0x75 -> 0x77`) + `V059_SSL_S4` (`0x77 -> 0x7f 7/7`, `66★`!)!
    run_visit("V058_SSL", os.path.join(CHAIN, "v058.m64"), ch_lens[57], max_wait=60)
    sn_v58_end = save_snapshot(g)
    p59_out: List[jp_core.GamePad] = dismiss_to_idle(g, sj)
    g.step_game(jp_core.NEUTRAL_PAD); p59_out.append(jp_core.NEUTRAL_PAD)
    hit_as59 = False
    for pk in ssl_walk_base:
        g.step_game(pk); p59_out.append(pk)
        if sj.level == 8 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
            hit_as59 = True; break
    if not hit_as59:
        raise RuntimeError("FAILED SSL walk into V059 after V058!")
    ok_a59, ap59 = select_act_and_enter(g, sj, 8, 2)
    if not ok_a59:
        raise RuntimeError("FAILED select_act_and_enter(8, 2) for V059!")
    p59_out.extend(ap59)
    ok59_end = False
    for pk in v59_course:
        g.step_game(pk); p59_out.append(pk)
        if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and read_save_stars_bytes(sj)[8] == 0x7F:
            ok59_end = True; break
    if not ok59_end:
        raise RuntimeError(f"FAILED V059_SSL_S4 after V058! L{sj.level}A{sj.area} ssl=0x{read_save_stars_bytes(sj)[8]:02x}")
    compiled.extend(p59_out)
    sb = read_save_stars_bytes(sj)
    logs.append({"segment": "V059_SSL_S4", "mode": "post_v57_fast", "dur_f": len(p59_out), "cum_frames": len(compiled), "stars": int(sj.stars), "hmc": f"0x{sb[6]:02x}", "lll": f"0x{sb[7]:02x}", "ssl": f"0x{sb[8]:02x}", "ttm": f"0x{sb[12]:02x}", "rng": f"0x{sj.rng:04x}"})
    print(f"  [OK] {'V059_SSL_S4':16s} ({'post_v57_fast':22s}) dur={len(p59_out):5d}f cum={len(compiled):6d}f stars={sj.stars:2d} hmc=0x{sb[6]:02x} lll=0x{sb[7]:02x} ssl=0x{sb[8]:02x} rng=0x{sj.rng:04x}", flush=True)

    # 8. V060..V073 (`JRB` + `TTM 7/7` -> `78★`!): prefer `#294` `V062 (-2,408f)` + `V063 (+0f)` + `V069/V070 (-327f)`!
    sn_after_57 = save_snapshot(g)
    v62_fast = os.path.join(ROOT, "runs/old_star_opt/scout-6/v062_jrb_100c_s4_fast.m64")
    v63_fast = os.path.join(ROOT, "runs/old_star_opt/scout-6/v063_jrb_s2_fast_chain.m64")
    v69_opt = os.path.join(ROOT, "runs/old_star_opt/scout-2/v069_opt.m64")
    v70_opt = os.path.join(ROOT, "runs/old_star_opt/scout-2/v070_opt.m64")
    for vi in range(60, 74):
        if vi == 62 and os.path.exists(v62_fast):
            try:
                run_visit("V062_JRB_100c", v62_fast, ch_lens[61], max_wait=40)
                continue
            except Exception as e:
                print(f"  [WARN] V062_fast failed ({e}), falling back to chain/v062", flush=True)
        elif vi == 63 and os.path.exists(v63_fast):
            try:
                _, p62f = jp_core.load_m64(v62_fast)
                run_visit("V063_JRB_S2", v63_fast, len(p62f), max_wait=40)
                continue
            except Exception as e:
                print(f"  [WARN] V063_fast_chain failed ({e}), falling back to chain/v063", flush=True)
        cand = os.path.join(CHAIN, f"v{vi:03d}.m64")
        if vi == 69 and os.path.exists(v69_opt):
            try:
                run_visit("V069_opt", v69_opt, ch_lens[68], max_wait=40)
                continue
            except Exception as e:
                print(f"  [WARN] V069_opt failed ({e}), falling back to chain/v069", flush=True)
        elif vi == 70 and os.path.exists(v70_opt):
            try:
                run_visit("V070_opt", v70_opt, ch_lens[69], max_wait=40)
                continue
            except Exception as e:
                print(f"  [WARN] V070_opt failed ({e}), falling back to chain/v070", flush=True)
        run_visit(f"V{vi:03d}", cand, ch_lens[vi - 1], max_wait=60)

    # Save & independent continuous Frame-0 JP WASM verification!
    out_m64 = os.path.join(OUT_DIR, "unified_v000_v073_78star_jp.m64")
    jp_core.save_m64(out_m64, hdr, compiled)
    fix_jp_m64_header(out_m64)

    gv = gen_jp.create_game()
    sv = jp_core.FastState(gv, jp_core.JP)
    for p in compiled:
        gv.step_game(p)
    mv = read_save_stars_bytes(sv)
    passed = (int(sv.stars) == 78 and mv[5] == 0x7F and mv[6] == 0x7F and mv[7] == 0x7F and mv[8] == 0x7F and mv[12] == 0x7F)
    rep = {
        "out_m64": out_m64,
        "passed_frame0": passed,
        "total_frames": len(compiled),
        "chain_v073_frames": len(ch73),
        "saved_vs_chain_v073_frames": len(ch73) - len(compiled),
        "stars": int(sv.stars),
        "bbh_mask": f"0x{mv[5]:02x}",
        "hmc_mask": f"0x{mv[6]:02x}",
        "lll_mask": f"0x{mv[7]:02x}",
        "ssl_mask": f"0x{mv[8]:02x}",
        "ttm_mask": f"0x{mv[12]:02x}",
        "end_state": {"lv": int(sv.level), "ar": int(sv.area), "act": f"0x{sv.action:x}", "at": int(sv.action_timer), "rng": f"0x{sv.rng:04x}"},
        "elapsed_s": round(time.time() - t0, 1),
        "segments": logs,
    }
    rep_path = os.path.join(OUT_DIR, "unified_v000_v073_78star_jp_report.json")
    with open(rep_path, "w") as f:
        json.dump(rep, f, indent=2)
    print(f"\n=== UNIFIED V000..V073 (`78*`, ALL 5 7/7!) RESULT ===", flush=True)
    print(f"  Frame-0 Verified: {passed} | stars={sv.stars} | BBH={rep['bbh_mask']} HMC={rep['hmc_mask']} LLL={rep['lll_mask']} SSL={rep['ssl_mask']} TTM={rep['ttm_mask']}", flush=True)
    print(f"  Total Frames    : {len(compiled):,}f vs chain/v073 {len(ch73):,}f => SAVED {len(ch73)-len(compiled):,}f ({(len(ch73)-len(compiled))/30:.1f}s!!)", flush=True)
    if not passed:
        raise RuntimeError("Frame-0 verification FAILED!")


if __name__ == "__main__":
    main()
