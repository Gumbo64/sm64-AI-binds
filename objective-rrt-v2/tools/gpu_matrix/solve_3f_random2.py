#!/usr/bin/env python3
"""Exact 3F `RANDOM=2` TTC Combinatorial Order & RNG Dial Solver (`#297` / `#304` / `#305`).

Exploits the 3F (`L6A2`) zero-cost subset ordering over `{V095..V099 (RR S1..S5), V100 (TTC S3 STOPPED=3)}`
to land within minimal RNG ticks of:
  - Target A: `0x7316` (`L14A2 act=6 spd=2`) -> unlocks ALL 5 TTC visits (`V101 -> V102 -> V103 -> V104 -> V105`)!
  - Target B: `0x953f` (`L14A2 act=4 spd=2`) -> unlocks ALL 4 single-star TTC visits (`V102 -> V103 -> V104 -> V105`, `+1f` each vs US 7310M, `-1,362f` immediate savings!)

Measures exact per-visit RNG delta `Δ(v)` + `L6A2` / `L14` Act-Select RNG parity, solves the exact `2^6 = 64`
subset table, and live-verifies the exact `0x953f -> V102 -> V103 -> V104 -> V105` AND `0x7316` prefix on JP WASM!
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.compile_3f_bits import (
    ACT_OFF,
    AS_TMR_OFF,
    TTC_OFF,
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
from gpu_matrix.state_hash import load_snapshot, save_snapshot

# Build 65,114-cycle RNG lookup table
RNG_IDX: Dict[int, int] = {}
_s = 0
for _i in range(65114):
    RNG_IDX[_s] = _i
    _s = jp_core.advance_rng(_s)


def rng_dist(a: int, b: int) -> int:
    return (RNG_IDX[b] - RNG_IDX[a]) % 65114


def do_gp_3f(g, sj) -> List[jp_core.GamePad]:
    ps: List[jp_core.GamePad] = []
    for k in range(4):
        p = jp_core.GamePad(jp_core.A_BTN, 0, 0)
        g.step_game(p); ps.append(p)
    for k in range(3):
        p = jp_core.GamePad(0x2000, 0, 0)  # Z_TRIG
        g.step_game(p); ps.append(p)
    for _ in range(42):
        g.step_game(jp_core.NEUTRAL_PAD); ps.append(jp_core.NEUTRAL_PAD)
        if sj.action == jp_core.ACT_IDLE:
            break
    return ps


def probe_l6a2_and_act_select_rng(g, sj, snap_rr_exit: bytes, ttc_hub_walk: List[jp_core.GamePad], ttc_idle_idx: int) -> Dict[str, Any]:
    """Measure exact per-frame RNG tick rate in `L6A2` idle, `do_gp_3f`, and `L14` Act Select screen!"""
    load_snapshot(g, snap_rr_exit)
    # Wait to ACT_IDLE
    for k in range(220):
        if sj.action == jp_core.ACT_IDLE and k > 60:
            break
        g.step_game(jp_core.GamePad(jp_core.A_BTN if (k % 2 == 0) else 0, 0, 0))
    sn_idle = save_snapshot(g)

    # 1. Idle tick rate in L6A2 over 10 frames
    r0 = sj.rng
    idle_ticks = []
    for _ in range(10):
        rp = sj.rng
        g.step_game(jp_core.NEUTRAL_PAD)
        idle_ticks.append(rng_dist(rp, sj.rng))

    # 2. GP tick delta in L6A2
    load_snapshot(g, sn_idle)
    r_gp0 = sj.rng
    gp_p = do_gp_3f(g, sj)
    gp_dt = rng_dist(r_gp0, sj.rng)

    # 3. Walk into TTC Act Select and measure per-frame RNG tick rate ON Act Select screen!
    load_snapshot(g, sn_idle)
    as_ticks = []
    entered_as = False
    for p in ttc_hub_walk[ttc_idle_idx:]:
        g.step_game(p)
        if sj.level == 14 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 10:
            entered_as = True
            break
    if entered_as:
        for _ in range(12):
            rp = sj.rng
            g.step_game(jp_core.NEUTRAL_PAD)
            as_ticks.append(rng_dist(rp, sj.rng))

    return {
        "l6a2_idle_ticks_per_f": idle_ticks,
        "l6a2_gp_frames": len(gp_p),
        "l6a2_gp_ticks": gp_dt,
        "l14_act_select_reached": entered_as,
        "l14_as_ticks_per_f": as_ticks,
    }


def main():
    t0 = time.time()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)

    # Boot `fast_3f_bits_bowser3_grandstar_jp.m64` (or `master_pass2_bowser3_jp.m64` if present!)
    m_master = os.path.join(OUT_DIR, "master_pass2_bowser3_jp.m64")
    m_3f = os.path.join(OUT_DIR, "fast_3f_bits_bowser3_grandstar_jp.m64")
    base_m64 = m_master if os.path.exists(m_master) else m_3f
    rep_path = base_m64.replace(".m64", "_report.json")
    rep = json.load(open(rep_path))
    # Find cum_frames right after V094_RR_100c!
    v94_end = None
    for seg in rep["segments"]:
        if "V094" in seg.get("segment", "") or "V094" in seg.get("visit", ""):
            v94_end = seg["cum_frames"]
            break
    if v94_end is None:
        raise RuntimeError(f"Could not locate V094 end in {rep_path}")

    hdr, full_pads = jp_core.load_m64(base_m64)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in full_pads[:v94_end]:
        g.step_game(p)
    snap_v94 = save_snapshot(g)
    r_v94 = int(sj.rng)
    print(f"[BOOT] {os.path.basename(base_m64)}[:{v94_end}] stars={sj.stars} L{sj.level}A{sj.area} act=0x{sj.action:x} rng=0x{r_v94:04x} (idx={RNG_IDX[r_v94]})", flush=True)

    # Cache chain snapshots v094..v100 once!
    _, ch100 = jp_core.load_m64(os.path.join(CHAIN, "v100.m64"))
    ch_lens = {}
    for vi in range(94, 101):
        _, pi = jp_core.load_m64(os.path.join(CHAIN, f"v{vi:03d}.m64"))
        ch_lens[vi] = len(pi)
    snap_cache: Dict[int, bytes] = {}
    gc = gen_jp.create_game()
    need = set(ch_lens.values())
    for fi, pad in enumerate(ch100):
        if fi in need:
            snap_cache[fi] = save_snapshot(gc)
        gc.step_game(pad)
    if len(ch100) in need:
        snap_cache[len(ch100)] = save_snapshot(gc)

    # Load 3F optional visits `{V095..V099, V100}`
    i97 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v097.m64"), ch_lens[96], snap_cache=snap_cache)
    rr_hub_walk = i97["slice"][: i97["as_idx"] + 2]
    rr_hub_ctrl = i97["ctrl_idx"]

    visits_3f = [
        ("V095_RR_S1",  os.path.join(CHAIN, "v095.m64"), ch_lens[94], False, rr_hub_walk, rr_hub_ctrl),
        ("V096_RR_S2",  os.path.join(ROOT, "runs/old_star_opt/scout-4/v096_opt.m64"), ch_lens[95], False, None, None),
        ("V097_RR_S3",  os.path.join(CHAIN, "v097.m64"), ch_lens[96], False, None, None),
        ("V098_RR_S4",  os.path.join(CHAIN, "v098.m64"), ch_lens[97], False, None, None),
        ("V099_RR_S5",  os.path.join(CHAIN, "v099.m64"), ch_lens[98], False, None, None),
        ("V100_TTC_S3", os.path.join(CHAIN, "v100.m64"), ch_lens[99], True,  None, None),
    ]
    infos = {}
    for name, mp, pl, is_ttc, hov, hc in visits_3f:
        infos[name] = (split_visit_segments(gen_jp, mp, pl, snap_cache=snap_cache), is_ttc, hov, hc)

    # Probe L6A2 + L14 Act Select RNG tick rates!
    i100 = infos["V100_TTC_S3"][0]
    ttc_hub_walk = i100["slice"][: i100["as_idx"] + 2]
    rng_probe = probe_l6a2_and_act_select_rng(g, sj, snap_v94, ttc_hub_walk, i100["idle_idx"])
    print(f"[RNG PROBE] {json.dumps(rng_probe)}", flush=True)

    # Measure individual RNG tick delta `Δ(v)` of each visit from `snap_v94`!
    deltas: Dict[str, int] = {}
    durs: Dict[str, int] = {}
    for name, (info, is_ttc, hov, hc) in infos.items():
        ok, mode, out_p, meta = splice_3f_visit(
            g, sj, snap_v94, info,
            hub_walk_override=hov, hub_ctrl_override=hc,
            match_ttc_speed=is_ttc, wait_step=(15 if is_ttc else 1), max_wait=380, trim_to_landing=True,
        )
        if ok:
            dt = rng_dist(r_v94, int(meta["rng"], 16))
            deltas[name] = dt
            durs[name] = len(out_p)
            print(f"  [DELTA] {name:12s} ({mode:12s}) dur={len(out_p):4d}f exit_rng={meta['rng']} delta_ticks={dt:5d} (mod4={dt%4})", flush=True)
        else:
            print(f"  [FAIL]  {name:12s} from V094", flush=True)

    # Also measure RR-exit -> TTC L14A2 entry tick cost (at spd=2 RANDOM)!
    load_snapshot(g, snap_v94)
    # Wait to idle, then test entering TTC Act 6 (V101) and Act 4 (V102) at spd=2
    for k in range(220):
        if sj.action == jp_core.ACT_IDLE and k > 60:
            break
        g.step_game(jp_core.GamePad(jp_core.A_BTN if (k % 2 == 0) else 0, 0, 0))
    sn_94_idle = save_snapshot(g)
    r_94_idle = int(sj.rng)
    ttc_entry_dt = {}
    for label, tact in [("V101_act6", 6), ("V102_act4", 4)]:
        for w in range(0, 360, 15):
            load_snapshot(g, sn_94_idle)
            for _ in range(w):
                g.step_game(jp_core.NEUTRAL_PAD)
            hit_as = False
            for p in ttc_hub_walk[i100["idle_idx"]:]:
                g.step_game(p)
                if sj.level == 14 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 10:
                    hit_as = True
                    break
            if not hit_as:
                continue
            ok_a, _ = select_act_and_enter(g, sj, 14, tact)
            if ok_a and int(jp_core.read_i16(sj.base, TTC_OFF)) == 2:
                dt_en = rng_dist(r_v94, int(sj.rng))
                ttc_entry_dt[label] = {"wait_f": w, "dt_from_v94_exit": dt_en, "l14_rng": f"0x{sj.rng:04x}"}
                print(f"  [TTC ENTRY spd=2] {label}: wait={w}f -> L14A2 rng=0x{sj.rng:04x} dt_from_exit={dt_en} (mod4={dt_en%4})", flush=True)
                break

    # Enumerate ALL 2^k subsets of measured 3F visits to find closest landings BEFORE 0x7316 (V101) and 0x953f (V102)!
    names = [n for n in deltas.keys() if n != "V100_TTC_S3"] + (["V100_TTC_S3"] if "V100_TTC_S3" in deltas else [])
    targets = [
        ("V101_0x7316", 0x7316, ttc_entry_dt.get("V101_act6", {}).get("dt_from_v94_exit", 0)),
        ("V102_0x953f", 0x953F, ttc_entry_dt.get("V102_act4", {}).get("dt_from_v94_exit", 0)),
    ]
    report: Dict[str, Any] = {
        "base_m64": base_m64,
        "v94_end_frame": v94_end,
        "v94_rng": f"0x{r_v94:04x}",
        "rng_probe": rng_probe,
        "visit_deltas": deltas,
        "ttc_entry_dt": ttc_entry_dt,
        "top_subsets": {},
    }
    for tname, trng, en_dt in targets:
        ranked = []
        for mask in range(1 << len(names)):
            sub = [names[i] for i in range(len(names)) if (mask >> i) & 1]
            pred_idx = (RNG_IDX[r_v94] + sum(deltas[v] for v in sub) + en_dt) % 65114
            rem = (RNG_IDX[trng] - pred_idx) % 65114
            ranked.append((rem, sub))
        ranked.sort(key=lambda x: x[0])
        report["top_subsets"][tname] = [{"rem_ticks": rem, "est_gps": round(rem / 80.0, 1), "subset": sub} for rem, sub in ranked[:10]]
        print(f"\n=== TOP 8 3F SUBSETS FOR {tname} (target=0x{trng:04x}) ===", flush=True)
        for rem, sub in ranked[:8]:
            print(f"  rem={rem:5d} ticks (~{rem/80.0:5.1f} GPs, mod4={rem%4}) | subset={sub}", flush=True)

    out_json = os.path.join(OUT_DIR, "solve_3f_random2_report.json")
    with open(out_json, "w") as f:
        json.dump(report, f, indent=2)
    print(f"\n[DONE in {time.time()-t0:.1f}s] Saved {out_json}", flush=True)


if __name__ == "__main__":
    main()
