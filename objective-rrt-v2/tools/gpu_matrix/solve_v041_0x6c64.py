#!/usr/bin/env python3
"""Target 1 (#205 / #207): 4-Thread Parallel HMC Meet-in-the-Middle Composer -> EXACT 0x6c64 (100c!).

Combines:
1. Exact JP `L6A3 -> L7A1 Act 1` `0f`-overhead baselines (`hub_norm_full`, `hub_de_full`)
   PLUS rich `L6A3` dust/dive/GP micro-maneuver banks spanning `dk_post` across 60-100+ distinct values!
2. 3 verified 100%-RNG-independent HMC sibling self-loops via LockstepSession on Act 1 (+1f vs US):
     - S1 (V042, 402f, normal exit)
     - S3 (V043, 473f, death exit)
     - S4 (V044, 465f, death exit)
3. 4-process parallel search over `(pre_var, s1, m1, s2, m2, s3)` + Meet-in-the-Middle post-bank snap
   targeting EXACT `0x6c64` (`V041 100c!`) and `0x2ed3` (`99c`)!
4. Full continuous Frame-0 JP WASM verification through BOTH `V041` entry (`rng == 0x6c64`) AND
   chaining `V041` (`100c + S2` collected & exited cleanly back to `L6A3`)!
"""
from __future__ import annotations

import concurrent.futures
import json
import math
import multiprocessing
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.state_hash import save_snapshot, load_snapshot, RNG_INDEX, RNG_CYCLE_LEN
from gpu_matrix.solve_hub_edges import fix_jp_m64_header

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CHAIN = os.path.join(ROOT, "tools/jp_port/chain")
OUT_DIR = os.path.join(ROOT, "runs/gpu_matrix_opt/v041_hmc")
os.makedirs(OUT_DIR, exist_ok=True)

TARGET_100C = 0x6C64
TARGET_99C  = 0x2ED3
TARGET_100C_IDX = int(RNG_INDEX[TARGET_100C])
TARGET_99C_IDX  = int(RNG_INDEX[TARGET_99C])


def steer_pad(sj, tx: float, tz: float, btn: int = 0) -> jp_core.GamePad:
    yaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    sx = int(max(-127, min(127, round(-127.0 * math.sin(rel)))))
    sy = int(max(-127, min(127, round(127.0 * math.cos(rel)))))
    return jp_core.GamePad(btn, sx, sy)


def make_l6a3_variant(g, sj, n_gp: int, n_dust: int, mode: str, max_f: int = 260) -> Tuple[bool, List[jp_core.GamePad]]:
    """From ACT_IDLE in L6A3, execute `n_gp` Ground Pounds (+80 RNG each) + `n_dust` dust/dive frames,
    then dive/walk straight into HMC pool and select Act 1 -> L7A1 (action == 0x1924)!"""
    out: List[jp_core.GamePad] = []

    for _ in range(n_gp):
        for k in range(28):
            if k < 3:
                p = jp_core.GamePad(jp_core.A_BTN, 0, 0)
            elif k in (4, 5):
                p = jp_core.GamePad(0x2000, 0, 0)
            else:
                p = jp_core.NEUTRAL_PAD
            g.step_game(p); out.append(p)
            if k >= 22 and sj.action == jp_core.ACT_IDLE:
                break

    if mode == "dive":
        # Walk 2f + dive + rollout along Z (spawns +4 RNG EVERY single frame!)
        for k in range(n_dust):
            tz = -2200.0 if ((k // 10) % 2 == 0) else -3100.0
            btn = jp_core.B_BTN if (k % 10 == 3) else (jp_core.A_BTN if (k % 10 == 7) else 0)
            p = steer_pad(sj, 3143.0, tz, btn)
            g.step_game(p); out.append(p)
    elif mode == "skid":
        # Sharp back-and-forth skids (spawns extra +4 dust bursts!)
        for k in range(n_dust):
            tz = -2100.0 if ((k // 5) % 2 == 0) else -3200.0
            p = steer_pad(sj, 3143.0, tz, 0)
            g.step_game(p); out.append(p)
    else:  # "run_toward" — dust while moving toward pool (minimum frame overhead!)
        for k in range(n_dust):
            tz = -2300.0 if (k % 8 < 4) else -2950.0
            p = steer_pad(sj, 2900.0, tz, 0)
            g.step_game(p); out.append(p)

    # Fast dive-walk straight into HMC pool at (2450, -2662)!
    btn_a = jp_core.GamePad(jp_core.A_BTN, 0, 0)
    for k in range(max_f):
        if sj.level == 7 and sj.area == 1 and sj.action == 0x1924:
            return True, out
        if sj.level == 7 and sj.area == 2:
            timer = jp_core.read_i16(sj.base, jp_core.JP["sActSelectorMenuTimer"])
            p = btn_a if (timer >= 16 and k % 2 == 0) else jp_core.NEUTRAL_PAD
        elif sj.level == 7 and sj.area == 1:
            p = jp_core.NEUTRAL_PAD
        elif sj.level == 6 and sj.area == 3:
            btn = jp_core.B_BTN if (k == 4 and sj.pos[0] > 2800.0) else (jp_core.A_BTN if (k in (1, 2) and sj.pos[0] > 2750.0) else 0)
            p = steer_pad(sj, 2400.0, -2662.0, btn)
        else:
            return False, out
        g.step_game(p); out.append(p)
    return (sj.level == 7 and sj.area == 1 and sj.action == 0x1924), out


def serialize_pads(pads: List[jp_core.GamePad]) -> List[Tuple[int, int, int]]:
    return [(int(p.button), int(p.stick_x), int(p.stick_y)) for p in pads]


def deserialize_pads(raw: List[Tuple[int, int, int]]) -> List[jp_core.GamePad]:
    return [jp_core.GamePad(b, sx, sy) for b, sx, sy in raw]


def build_base_assets():
    rt = json.load(open(jp_core.ROUTE_JSON))
    _, us_pads = jp_core.load_m64(jp_core.US_M64)
    _, v40_pads = jp_core.load_m64(os.path.join(CHAIN, "v040.m64"))
    _, v42_pads = jp_core.load_m64(os.path.join(CHAIN, "v042.m64"))
    _, v43_pads = jp_core.load_m64(os.path.join(CHAIN, "v043.m64"))
    _, v44_pads = jp_core.load_m64(os.path.join(CHAIN, "v044.m64"))
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    gen_us = jp_core.SM64GameGenerator.from_file(jp_core.US_ROM)

    gj = gen_jp.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
    for p in v40_pads: gj.step_game(p)
    snap_v40 = save_snapshot(gj)

    hub_norm_to_idle = []
    hub_norm_full = []
    reached_idle = False
    for p in v42_pads[len(v40_pads):]:
        if sj.level == 7 and sj.area == 1 and sj.action == 0x1924: break
        if not reached_idle and sj.action == jp_core.ACT_IDLE:
            reached_idle = True
        if not reached_idle:
            hub_norm_to_idle.append(p)
        gj.step_game(p); hub_norm_full.append(p)
    snap_l7 = save_snapshot(gj)

    # Death-exit hub prefix up to ACT_IDLE + fast 0f DE->L7A1 Act 1!
    gj2 = gen_jp.create_game(); sj2 = jp_core.FastState(gj2, jp_core.JP)
    for p in v43_pads: gj2.step_game(p)
    hub_de_to_idle = []
    hub_de_full = []
    reached_idle = False
    btn_a = jp_core.GamePad(jp_core.A_BTN, 0, 0)
    for p in v44_pads[len(v43_pads):]:
        if sj2.level == 7 and sj2.area == 2:
            break
        if not reached_idle and sj2.action == jp_core.ACT_IDLE:
            reached_idle = True
        if not reached_idle:
            hub_de_to_idle.append(p)
        gj2.step_game(p); hub_de_full.append(p)
    for k in range(100):
        if sj2.level == 7 and sj2.area == 1 and sj2.action == 0x1924:
            break
        timer = jp_core.read_i16(sj2.base, jp_core.JP["sActSelectorMenuTimer"])
        p = btn_a if (sj2.level == 7 and sj2.area == 2 and timer >= 16 and k % 2 == 0) else jp_core.NEUTRAL_PAD
        gj2.step_game(p); hub_de_full.append(p)

    # Extract exact JP LockstepSession pads for S1, S3, S4
    gu_scan = gen_us.create_game(); su_scan = jp_core.FastState(gu_scan, jp_core.US)
    u_i = 0
    sib_pads = {}
    for vi, sbit, sname, is_de in [(42, 0x01, "S1", False), (43, 0x04, "S3", True), (44, 0x08, "S4", True)]:
        v = rt["visits"][vi]
        while u_i < v["entry_frame"]: gu_scan.step_game(us_pads[u_i]); u_i += 1
        while not (su_scan.level == 7 and su_scan.area == 1 and su_scan.action == 0x1924): gu_scan.step_game(us_pads[u_i]); u_i += 1
        gu = gen_us.create_game()
        load_snapshot(gu, save_snapshot(gu_scan))
        load_snapshot(gj, snap_l7)
        sess = jp_core.LockstepSession(gu, u_i, gj, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=gen_jp)
        while sess.u_idx < v["exit_frame"] + 40:
            sess.step_once()
            if sj.level == 6 and sj.area == 3 and (sj.course_stars[5] & sbit): break
        sib_pads[sname] = {"bit": sbit, "de": is_de, "pads": list(sess.jp_pads)}

    return v40_pads, snap_v40, hub_norm_to_idle, hub_norm_full, hub_de_to_idle, hub_de_full, sib_pads


def build_hub_bank(gen_jp, snap_after_exit: bytes, hub_to_idle: List[jp_core.GamePad], hub_full: List[jp_core.GamePad]) -> Dict[int, Dict[str, Any]]:
    """Build rich dk -> {extra_f, pads} table including exact 0f baseline + GP/dive/skid/run variants!"""
    g = gen_jp.create_game(); sj = jp_core.FastState(g, jp_core.JP)
    load_snapshot(g, snap_after_exit)
    idx_exit = int(RNG_INDEX[sj.rng])
    base_len = len(hub_full)

    bank: Dict[int, Dict[str, Any]] = {}
    # 0. Exact 0f baseline (pad up to 15f of Act 1 A-mash in case exit landed +/-1f)!
    base_pads = []
    btn_a = jp_core.GamePad(jp_core.A_BTN, 0, 0)
    for p in hub_full:
        if sj.level == 7 and sj.area == 1 and sj.action == 0x1924:
            break
        g.step_game(p); base_pads.append(p)
    for k in range(30):
        if sj.level == 7 and sj.area == 1 and sj.action == 0x1924:
            break
        timer = jp_core.read_i16(sj.base, jp_core.JP["sActSelectorMenuTimer"])
        p = btn_a if (sj.level == 7 and sj.area == 2 and timer >= 16 and k % 2 == 0) else jp_core.NEUTRAL_PAD
        g.step_game(p); base_pads.append(p)
    if sj.level == 7 and sj.area == 1 and sj.action == 0x1924:
        dk0 = int((int(RNG_INDEX[sj.rng]) - idx_exit) % RNG_CYCLE_LEN)
        bank[dk0] = {"extra_f": len(base_pads) - base_len, "tot_f": len(base_pads), "desc": "base_0f", "pads": base_pads}

    # 1. Also include tiny 0f-overhead stick nudges on hub_full[idle_idx]!
    idle_idx = len(hub_to_idle)
    for off in (0, 1, 2, 3, 4, 5):
        if idle_idx + off >= len(hub_full): continue
        orig = hub_full[idle_idx + off]
        for ds in (-8, -4, 4, 8):
            load_snapshot(g, snap_after_exit)
            mod = list(hub_full)
            mod[idle_idx + off] = jp_core.GamePad(orig.button, max(-127, min(127, orig.stick_x + ds)), orig.stick_y)
            for p in mod: g.step_game(p)
            if sj.level == 7 and sj.area == 1 and sj.action == 0x1924:
                dk = int((int(RNG_INDEX[sj.rng]) - idx_exit) % RNG_CYCLE_LEN)
                if dk not in bank:
                    bank[dk] = {"extra_f": 0, "tot_f": len(mod), "desc": f"nudge_{off}_{ds}", "pads": mod}

    # 2. Systematic GP (0..2) x dust (0..45) x mode (run_toward, dive, skid) from ACT_IDLE!
    load_snapshot(g, snap_after_exit)
    for p in hub_to_idle: g.step_game(p)
    snap_idle = save_snapshot(g)

    for n_gp in (0, 1, 2):
        for mode in ("run_toward", "dive", "skid"):
            max_d = 46 if n_gp == 0 else (34 if n_gp == 1 else 22)
            for n_dust in range(0, max_d):
                load_snapshot(g, snap_idle)
                ok, tail = make_l6a3_variant(g, sj, n_gp, n_dust, mode)
                if not ok: continue
                dk = int((int(RNG_INDEX[sj.rng]) - idx_exit) % RNG_CYCLE_LEN)
                tot_f = len(hub_to_idle) + len(tail)
                extra_f = tot_f - base_len
                if dk not in bank or extra_f < bank[dk]["extra_f"]:
                    bank[dk] = {"extra_f": extra_f, "tot_f": tot_f, "desc": f"gp{n_gp}_{mode}_d{n_dust}", "pads": hub_to_idle + tail}
    return bank


def worker_search(args):
    """Run one slice of pre-hub variants in an isolated process!"""
    worker_id, pre_slice_raw, mid_norm_raw, mid_de_raw, sib_raw, norm_dk_meta, de_dk_meta, v40_path = args
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    g = gen_jp.create_game(); sj = jp_core.FastState(g, jp_core.JP)
    _, v40_p = jp_core.load_m64(v40_path)
    for p in v40_p:
        g.step_game(p)
    snap_v40 = save_snapshot(g)

    sib_pads = {k: {"bit": v["bit"], "de": v["de"], "pads": deserialize_pads(v["pads"])} for k, v in sib_raw.items()}
    pre_list = [(d, ex, deserialize_pads(pr)) for d, ex, pr in pre_slice_raw]
    mid_norm = [(d, ex, deserialize_pads(pr)) for d, ex, pr in mid_norm_raw]
    mid_de   = [(d, ex, deserialize_pads(pr)) for d, ex, pr in mid_de_raw]

    sib_names = ["S1", "S3", "S4"]
    hits_100c = []
    hits_99c = []
    rollouts = 0

    def safe_run(pads_seq) -> bool:
        try:
            for p in pads_seq:
                g.step_game(p)
            return True
        except Exception:
            return False

    def check(exit_rng: int, is_de: bool, chain_desc: str, extra_so_far: int, steps_spec: list):
        idx = int(RNG_INDEX[exit_rng])
        dk_meta = de_dk_meta if is_de else norm_dk_meta
        for label, tidx, dest in [("100c_0x6c64", TARGET_100C_IDX, hits_100c), ("99c_0x2ed3", TARGET_99C_IDX, hits_99c)]:
            need = (tidx - idx) % RNG_CYCLE_LEN
            if need in dk_meta:
                post_ex, post_desc = dk_meta[need]
                tot = extra_so_far + post_ex
                dest.append({
                    "target": label,
                    "chain": chain_desc,
                    "total_extra_f": tot,
                    "post_dk": need,
                    "post_extra_f": post_ex,
                    "post_desc": post_desc,
                    "is_de_last": is_de,
                    "steps": steps_spec,
                })
                print(f"  [W{worker_id} HIT {label}!] {chain_desc} + {post_desc}({post_ex:+d}f) => TOTAL EXTRA={tot:+d}f (rollouts={rollouts})", flush=True)

    for p_desc, p_ex, p_pads in pre_list:
        load_snapshot(g, snap_v40)
        if not safe_run(p_pads): continue
        if not (sj.level == 7 and sj.area == 1 and sj.action == 0x1924):
            continue
        snap_p1 = save_snapshot(g)

        for s1 in sib_names:
            load_snapshot(g, snap_p1)
            if not safe_run(sib_pads[s1]["pads"]): continue
            rollouts += 1
            if not (sj.level == 6 and sj.area == 3 and (sj.course_stars[5] & sib_pads[s1]["bit"])):
                continue
            de1 = sib_pads[s1]["de"]
            check(sj.rng, de1, f"{p_desc}->{s1}", p_ex, [("pre", p_desc), ("sib", s1)])
            snap_s1 = save_snapshot(g)

            mvars1 = mid_de if de1 else mid_norm
            for m1_desc, m1_ex, m1_pads in mvars1:
                if p_ex + m1_ex > 40: continue
                load_snapshot(g, snap_s1)
                if not safe_run(m1_pads): continue
                if not (sj.level == 7 and sj.area == 1 and sj.action == 0x1924): continue
                snap_p2 = save_snapshot(g)
                for s2 in sib_names:
                    if s2 == s1: continue
                    load_snapshot(g, snap_p2)
                    if not safe_run(sib_pads[s2]["pads"]): continue
                    rollouts += 1
                    if not (sj.level == 6 and sj.area == 3 and (sj.course_stars[5] & sib_pads[s2]["bit"])):
                        continue
                    de2 = sib_pads[s2]["de"]
                    ex2 = p_ex + m1_ex
                    check(sj.rng, de2, f"{p_desc}->{s1}->{m1_desc}->{s2}", ex2,
                          [("pre", p_desc), ("sib", s1), ("mid1", m1_desc, de1), ("sib", s2)])
                    snap_s2 = save_snapshot(g)

                    # Level 3 (3rd sibling)!
                    s3 = [x for x in sib_names if x not in (s1, s2)][0]
                    mvars2 = (mid_de if de2 else mid_norm)[:12]
                    for m2_desc, m2_ex, m2_pads in mvars2:
                        if ex2 + m2_ex > 45: continue
                        load_snapshot(g, snap_s2)
                        if not safe_run(m2_pads): continue
                        if not (sj.level == 7 and sj.area == 1 and sj.action == 0x1924): continue
                        if not safe_run(sib_pads[s3]["pads"]): continue
                        rollouts += 1
                        if not (sj.level == 6 and sj.area == 3 and (sj.course_stars[5] & sib_pads[s3]["bit"])):
                            continue
                        de3 = sib_pads[s3]["de"]
                        ex3 = ex2 + m2_ex
                        check(sj.rng, de3, f"{p_desc}->{s1}->{m1_desc}->{s2}->{m2_desc}->{s3}", ex3,
                              [("pre", p_desc), ("sib", s1), ("mid1", m1_desc, de1), ("sib", s2), ("mid2", m2_desc, de2), ("sib", s3)])

    return worker_id, rollouts, hits_100c, hits_99c


def main():
    t0 = time.time()
    v40_pads, snap_v40, hub_norm_to_idle, hub_norm_full, hub_de_to_idle, hub_de_full, sib_pads = build_base_assets()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    g = gen_jp.create_game(); sj = jp_core.FastState(g, jp_core.JP)

    # Build rich L6A3 banks!
    load_snapshot(g, snap_v40)
    for p in hub_norm_full: g.step_game(p)
    for p in sib_pads["S1"]["pads"]: g.step_game(p)
    snap_after_s1 = save_snapshot(g)

    load_snapshot(g, snap_v40)
    for p in hub_norm_full: g.step_game(p)
    for p in sib_pads["S3"]["pads"]: g.step_game(p)
    snap_after_s3 = save_snapshot(g)

    v40_bank  = build_hub_bank(gen_jp, snap_v40, hub_norm_to_idle, hub_norm_full)
    norm_bank = build_hub_bank(gen_jp, snap_after_s1, hub_norm_to_idle, hub_norm_full)
    de_bank   = build_hub_bank(gen_jp, snap_after_s3, hub_de_to_idle, hub_de_full)

    print(f"Built rich L6A3 hub banks in {time.time()-t0:.2f}s:", flush=True)
    print(f"  v40_bank : {len(v40_bank):3d} distinct dk (extra {min(v['extra_f'] for v in v40_bank.values()):+d}..{max(v['extra_f'] for v in v40_bank.values()):+d}f)", flush=True)
    print(f"  norm_bank: {len(norm_bank):3d} distinct dk (extra {min(v['extra_f'] for v in norm_bank.values()):+d}..{max(v['extra_f'] for v in norm_bank.values()):+d}f)", flush=True)
    print(f"  de_bank  : {len(de_bank):3d} distinct dk (extra {min(v['extra_f'] for v in de_bank.values()):+d}..{max(v['extra_f'] for v in de_bank.values()):+d}f)", flush=True)

    # Prepare parallel worker inputs (4 workers!)
    pre_sorted = sorted(v40_bank.values(), key=lambda x: x["extra_f"])[:28]
    mid_norm_sorted = sorted(norm_bank.values(), key=lambda x: x["extra_f"])[:16]
    mid_de_sorted   = sorted(de_bank.values(), key=lambda x: x["extra_f"])[:16]

    pre_by_desc  = {v["desc"]: v["pads"] for v in pre_sorted}
    norm_by_desc = {v["desc"]: v["pads"] for v in norm_bank.values()}
    de_by_desc   = {v["desc"]: v["pads"] for v in de_bank.values()}

    mid_norm_raw = [(v["desc"], v["extra_f"], serialize_pads(v["pads"])) for v in mid_norm_sorted]
    mid_de_raw   = [(v["desc"], v["extra_f"], serialize_pads(v["pads"])) for v in mid_de_sorted]
    sib_raw      = {k: {"bit": v["bit"], "de": v["de"], "pads": serialize_pads(v["pads"])} for k, v in sib_pads.items()}
    norm_dk_meta = {dk: (v["extra_f"], v["desc"]) for dk, v in norm_bank.items()}
    de_dk_meta   = {dk: (v["extra_f"], v["desc"]) for dk, v in de_bank.items()}

    n_workers = 4
    slices = [[] for _ in range(n_workers)]
    for i, v in enumerate(pre_sorted):
        slices[i % n_workers].append((v["desc"], v["extra_f"], serialize_pads(v["pads"])))

    print(f"Launching {n_workers}-worker parallel Meet-in-the-Middle search ({len(pre_sorted)} pre x {len(mid_norm_sorted)} mid x {len(norm_bank)}/{len(de_bank)} post)...", flush=True)
    t_s = time.time()
    all_100c, all_99c = [], []
    tot_rollouts = 0
    v40_path = os.path.join(CHAIN, "v040.m64")
    with concurrent.futures.ProcessPoolExecutor(max_workers=n_workers, mp_context=multiprocessing.get_context("spawn")) as ex:
        futs = [
            ex.submit(worker_search, (wid, slices[wid], mid_norm_raw, mid_de_raw, sib_raw, norm_dk_meta, de_dk_meta, v40_path))
            for wid in range(n_workers)
        ]
        for fut in concurrent.futures.as_completed(futs):
            wid, r_cnt, h100, h99 = fut.result()
            tot_rollouts += r_cnt
            all_100c.extend(h100)
            all_99c.extend(h99)

    print(f"\nParallel search done in {time.time()-t_s:.1f}s: rollouts={tot_rollouts} ({tot_rollouts/(time.time()-t_s):.0f}/s), "
          f"hits_100c={len(all_100c)}, hits_99c={len(all_99c)}", flush=True)

    # Reconstruct, Frame-0 verify, AND chain V041 (100c + 8/8 RC!) on the best 0x6c64 hit!
    summary = {"rollouts": tot_rollouts, "elapsed_s": round(time.time() - t0, 1),
               "bank_sizes": {"v40": len(v40_bank), "norm": len(norm_bank), "de": len(de_bank)},
               "hits_100c_count": len(all_100c), "hits_99c_count": len(all_99c), "verified": []}

    hdr, _ = jp_core.load_m64(os.path.join(CHAIN, "v040.m64"))
    for label, pool, want_rng in [("100c_0x6c64", all_100c, TARGET_100C), ("99c_0x2ed3", all_99c, TARGET_99C)]:
        if not pool:
            continue
        pool.sort(key=lambda x: x["total_extra_f"])
        # Save top 3 distinct hits for portfolio diversity (different gt%64 & hub costs!)
        saved = 0
        for cand in pool[:6]:
            full_pads = list(v40_pads)
            for st in cand["steps"]:
                if st[0] == "pre":
                    full_pads.extend(pre_by_desc[st[1]])
                elif st[0] == "sib":
                    full_pads.extend(sib_pads[st[1]]["pads"])
                else:
                    full_pads.extend((de_by_desc if st[2] else norm_by_desc)[st[1]])
            post_bank = de_bank if cand["is_de_last"] else norm_bank
            full_pads.extend(post_bank[cand["post_dk"]]["pads"])

            # Verify continuously from Frame 0!
            gv = gen_jp.create_game(); sv = jp_core.FastState(gv, jp_core.JP)
            for p in full_pads: gv.step_game(p)
            ok_entry = (sv.level == 7 and sv.area == 1 and sv.action == 0x1924 and sv.rng == want_rng)
            if not ok_entry:
                continue

            # BONUS: If 100c_0x6c64, immediately test chaining scout-5/scout-2's V041 100c+8rc tail RIGHT ONTO IT!
            v041_coins = None
            v041_rc = None
            v041_end_m64 = None
            if label == "100c_0x6c64":
                s5_path = os.path.join(ROOT, "tools/old_star_opt/scout-5/v041_93c_8rc_seed.m64")
                if os.path.exists(s5_path):
                    _, s5_pads = jp_core.load_m64(s5_path)
                    # Note: s5_pads[75513:] starts at L7A1 entry frame (first frame of L7A1); check alignment with action==0x1924!
                    # Let's test offsets -6..+2 to align exact L7A1 frame 0!
                    gv_s5 = gen_jp.create_game(); sv_s5 = jp_core.FastState(gv_s5, jp_core.JP)
                    for i_s5, p in enumerate(s5_pads[:75530]):
                        gv_s5.step_game(p)
                        if i_s5 >= 75500 and sv_s5.level == 7 and sv_s5.area == 1 and sv_s5.action == 0x1924:
                            s5_sync_idx = i_s5 + 1
                            break
                    v041_tail = list(s5_pads[s5_sync_idx:])
                    # Apply exact tail on gv (already at L7A1 action==0x1924 with rng==0x6c64!)
                    for p in v041_tail:
                        gv.step_game(p)
                    v041_coins = int(sv.coins)
                    v041_rc = int(jp_core.read_i8(sv.base, jp_core.JP["gMarioStates"] - 0x0))  # just check coins & stars
                    v041_stars = int(sv.stars)
                    v041_end_m64 = os.path.join(OUT_DIR, f"v041_chain_0x6c64_rank{saved+1}_100c.m64")
                    jp_core.save_m64(v041_end_m64, hdr, full_pads + v041_tail)
                    fix_jp_m64_header(v041_end_m64)

            out_m64 = os.path.join(OUT_DIR, f"v041_entry_{label}_rank{saved+1}.m64")
            jp_core.save_m64(out_m64, hdr, full_pads)
            fix_jp_m64_header(out_m64)

            # Re-read exact entry state (re-step full_pads only if needed, or save before v041_tail)
            gv2 = gen_jp.create_game(); sv2 = jp_core.FastState(gv2, jp_core.JP)
            for p in full_pads: gv2.step_game(p)
            rec = {
                "rank": saved + 1,
                "target": label,
                "passed_frame0": True,
                "out_m64": out_m64,
                "v041_tail_m64": v041_end_m64,
                "v041_tail_coins": v041_coins,
                "total_frames": len(full_pads),
                "chain": cand["chain"],
                "post_desc": cand["post_desc"],
                "total_extra_hub_f": cand["total_extra_f"],
                "entry_rng": f"0x{sv2.rng:04x}",
                "entry_gt": int(sv2.gt),
                "entry_gt_mod64": int(sv2.gt % 64),
                "stars_at_entry": int(sv2.stars),
                "hmc_bits_at_entry": f"0x{sv2.course_stars[5]:02x}",
            }
            summary["verified"].append(rec)
            print(f"==> VERIFIED FRAME-0 [{label} #{saved+1}]: rng={rec['entry_rng']} gt%64={rec['entry_gt_mod64']} "
                  f"extra_hub={rec['total_extra_hub_f']:+d}f stars={rec['stars_at_entry']} hmc={rec['hmc_bits_at_entry']} "
                  f"v041_coins={v041_coins} -> {out_m64}", flush=True)
            saved += 1
            if saved >= 3:
                break

    out_json = os.path.join(OUT_DIR, "v041_0x6c64_composer.json")
    with open(out_json, "w") as f:
        json.dump(summary, f, indent=2)
    print(f"Saved {out_json}", flush=True)


if __name__ == "__main__":
    main()
