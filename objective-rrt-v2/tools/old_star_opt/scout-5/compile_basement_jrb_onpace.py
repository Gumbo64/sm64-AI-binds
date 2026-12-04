#!/usr/bin/env python3
"""#330 Final Basement + JRB On-Pace Compiler (1T nice -n 10, sole owner: scout-5).

Builds a Frame-0 continuous JP .m64 (`V000..V065`, 72*, BBH/HMC/LLL/SSL ALL 7/7 + JRB 6/7 `0x5f`!):
  runs/old_star_opt/scout-5/exact_rng_packages/fast_basement_jrb_onpace.m64
  runs/old_star_opt/scout-5/exact_rng_packages/fast_basement_jrb_onpace_report.json

Anchored on @jp120-pace's Frame-0 verified NEW M1 (`runs/jp120_pass2/m1_33star_v27s3.m64`, `41,208f`, `-5,006f`!)
+ `V029..V040` (`scout-1/v040_opt.m64`, `-107f`) = `57,807f` (`44*`), chaining ALL FOUR giants at on-pace speed
+ ALL FOUR sub-US stars (`V055 -39f`, `V059 -78f`, `V064 -46f`, `V065 -105f` = `-268f`):
  1. V042 (HMC:S1, 0f extra walk!) -> HMC->LLL -> V048..V052 (LLL 5/7, 50*, sf==4)
  2. LLL->SSL -> V054, V055 (-39f), V056, V059 (-78f) -> SSL->HMC exact 0x6c64 -> V041 (+1f, cls_01) -> V043
  3. HMC->SSL (bsmt_hmc_to_ssl 605f) -> V058 -> V057 (+11f, #312 exact 0x01af All-GT, SSL 7/7!)
  4. SSL->LLL (bsmt_ssl_to_lll 436f) -> V053 (+46f, #328 All-GT, LLL 7/7!) -> V047 (MIPS2) -> LLL->HMC
  5. V044..V046 (HMC 7/7!) -> HMC->Lobby (Pause->Exit Course ~355f)
  6. JRB: V061/V064/V065 -> #327 V062 (+11f, exact 0x4d55 All-GT+All-mod-4) + V063 (+0f) + V064 (-46f) + V065 (-105f) -> 72*!
"""
from __future__ import annotations

import heapq
import json
import math
import os
import struct
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5/exact_rng_packages")
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools"))

from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.compile_3f_bits import (
    AS_TMR_OFF,
    select_act_and_enter,
    splice_3f_visit,
    split_visit_segments,
)
from gpu_matrix.compile_unified_v073 import (
    bytes_to_pads,
    dismiss_to_idle,
    do_gp,
    jump_balcony_into_hmc_pool,
    rng_dist,
    steer_to,
)
from gpu_matrix.pass2_compiler import (
    CHAIN,
    OUT_DIR as PASS2_DIR,
    ROOT,
    read_save_stars_bytes,
    star_mask_superset,
)
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import load_snapshot, save_snapshot

sys.path.insert(0, OUT_DIR)
import apply_v062_exact as A62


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


def get_gt(sj: jp_core.FastState) -> int:
    return jp_core.read_u32(sj.base, jp_core.JP["gGlobalTimer"])


def dial_exact_0x6c64_and_run_v041_any_hmc(
    g,
    sj: jp_core.FastState,
    snap_balcony: bytes,
    pads42: List[jp_core.GamePad],
    v41_pref: List[jp_core.GamePad],
    v41_tails: Dict[str, List[jp_core.GamePad]],
    v41_manifest: Dict[str, Any],
    want_cid: Optional[str] = "cls_01_late49_p1f",
) -> Tuple[bool, List[jp_core.GamePad], Dict[str, Any]]:
    """Dial exact L7A2 rng==0x6c64 from HMC balcony (allows hmc_before in {0x00, 0x01}),
    then optionally waits 0..16f in L7A2 Act Select (0 RNG ticks!) to land on want_cid (`cls_01_late49_p1f`),
    and runs V041 phase_tails_64 (+1f)!"""
    TARGET = 0x6C64
    load_snapshot(g, snap_balcony)
    ok0, jp0 = jump_balcony_into_hmc_pool(g, sj)
    if not ok0:
        return False, [], {"err": "jump_balcony_0_failed"}
    rem0 = rng_dist(sj.rng, TARGET)
    if rem0 % 4 != 0 or rem0 > 4500:
        return False, [], {"err": f"rem0={rem0} mod4={rem0%4}"}

    # First settle to ACT_IDLE on solid balcony floor and burn bulk RNG with stationary GPs!
    load_snapshot(g, snap_balcony)
    bulk_pads: List[jp_core.GamePad] = []
    for _ in range(30):
        if sj.action == jp_core.ACT_IDLE:
            break
        g.step_game(jp_core.NEUTRAL_PAD); bulk_pads.append(jp_core.NEUTRAL_PAD)

    ngp_bulk = max(0, (rem0 - 260) // 80)
    if ngp_bulk > 65:
        return False, [], {"err": f"rem0={rem0} too large"}
    for _ in range(ngp_bulk):
        bulk_pads.extend(do_gp(g, sj))
    sn_after_bulk = save_snapshot(g)

    ok_b, jp_b = jump_balcony_into_hmc_pool(g, sj)
    if not ok_b:
        return False, [], {"err": "post_bulk_jump_failed"}
    rem_b = rng_dist(sj.rng, TARGET)
    print(f"    [dial] after {ngp_bulk} bulk GPs ({len(bulk_pads)}f): L7A2 rng=0x{sj.rng:04x}, rem={rem_b}", flush=True)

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

    prims = [
        "gp", "skid_b", "dive_b", "cslide", "jhop_b", "jhop_f", "punch",
        "wb_2", "wb_4", "wb_6", "wf_2", "wf_4", "wf_6",
        "wl_2", "wl_3", "wl_5", "wr_2", "wr_3", "wr_5",
    ]
    hit_pads = (bulk_pads + jp_b) if rem_b == 0 else None
    if hit_pads is None:
        visited_rng = {rem_b}
        pq: List[Tuple[int, int, bytes, List[jp_core.GamePad]]] = [(rem_b, 0, sn_after_bulk, [])]
        uid = 0; expansions = 0; best_rem = rem_b
        while pq and expansions < 600:
            cur_rem, _, cur_snap, cur_pads = heapq.heappop(pq)
            expansions += 1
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
                    if nxt_rem < best_rem: best_rem = nxt_rem
                    uid += 1
                    heapq.heappush(pq, (nxt_rem, uid, sn_nxt, cur_pads + pp))
            if hit_pads is not None:
                break
        if hit_pads is None:
            return False, [], {"err": f"bfs_missed best_rem={best_rem} exp={expansions}"}

    # Replay hit_pads -> exact L7A2 rng==0x6c64!
    load_snapshot(g, snap_balcony)
    for p in hit_pads:
        g.step_game(p)
    assert sj.level == 7 and sj.area == 2 and sj.rng == TARGET
    sn_l7 = save_snapshot(g)

    # Optional 0..20f wait on L7A2 (0 RNG ticks!) to pick want_cid (`cls_01_late49_p1f`!)
    chosen_w = 0
    for w_l7 in range(0, 64):
        load_snapshot(g, sn_l7)
        for _ in range(w_l7):
            g.step_game(jp_core.NEUTRAL_PAD)
        if sj.rng != TARGET:
            continue
        for p in pads42[75469:75513]:
            g.step_game(p)
        gt_mod = sj.gt % 64
        cid = v41_manifest["phases"][str(gt_mod)]["tail_class"]
        if want_cid is None or cid == want_cid:
            chosen_w = w_l7
            break

    load_snapshot(g, sn_l7)
    w_pads = [jp_core.NEUTRAL_PAD] * chosen_w
    for p in w_pads:
        g.step_game(p)
    v41_enter = list(pads42[75469:75513])
    for p in v41_enter:
        g.step_game(p)
    gt_mod = sj.gt % 64
    cid = v41_manifest["phases"][str(gt_mod)]["tail_class"]
    tail_pads = v41_tails[cid]
    st0 = int(sj.stars)
    for p in v41_pref:
        g.step_game(p)
    for p in tail_pads:
        g.step_game(p)
    sb = read_save_stars_bytes(sj)
    ok_v41 = (int(sj.stars) == st0 + 2 and (sb[6] & 0x42) == 0x42 and sj.level == 6 and sj.area == 3)
    if not ok_v41:
        return False, [], {"err": f"v41_failed gt_mod={gt_mod} cid={cid} hmc=0x{sb[6]:02x}"}
    full_block = hit_pads + w_pads + v41_enter + list(v41_pref) + list(tail_pads)
    return True, full_block, {
        "dial_f": len(hit_pads) + chosen_w,
        "w_l7": chosen_w,
        "gt_mod": gt_mod,
        "tail_class": cid,
        "v41_course_f": len(v41_pref) + len(tail_pads),
        "exit_rng": f"0x{sj.rng:04x}",
    }


def main():
    t0 = time.time()
    os.makedirs(OUT_DIR, exist_ok=True)
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)

    # 1. Boot NEW M1 (`runs/jp120_pass2/m1_33star_v27s3.m64`, 41,208f, -5,006f!)
    m1_path = os.path.join(ROOT, "runs/jp120_pass2/m1_33star_v27s3.m64")
    hdr, m1_pads = jp_core.load_m64(m1_path)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in m1_pads:
        g.step_game(p)
    compiled: List[jp_core.GamePad] = list(m1_pads)
    logs: List[Dict[str, Any]] = [{
        "segment": "V000..V028_NEW_M1",
        "mode": "m1_33star_v27s3",
        "dur_f": len(m1_pads),
        "cum_frames": len(compiled),
        "stars": int(sj.stars),
        "rng": f"0x{sj.rng:04x}",
    }]
    print(f"[BOOT] NEW M1 V000..V028: {len(compiled):,}f stars={sj.stars} L{sj.level}A{sj.area} rng=0x{sj.rng:04x}", flush=True)

    # Cache chain snapshots v028..v065
    _, ch65 = jp_core.load_m64(os.path.join(CHAIN, "v065.m64"))
    ch_lens = {}
    for vi in range(28, 66):
        cp = os.path.join(CHAIN, f"v{vi:03d}.m64")
        if os.path.exists(cp):
            _, pi = jp_core.load_m64(cp)
            ch_lens[vi] = len(pi)
    need_plens = sorted(set(ch_lens.values()))
    snap_cache: Dict[int, bytes] = {}
    gc = gen_jp.create_game()
    for fi, pad in enumerate(ch65):
        if fi in need_plens:
            snap_cache[fi] = save_snapshot(gc)
        gc.step_game(pad)
    if len(ch65) in need_plens:
        snap_cache[len(ch65)] = save_snapshot(gc)
    print(f"[{time.time()-t0:.1f}s] Cached {len(snap_cache)} chain snapshots (v028..v065)", flush=True)

    def log_seg(name: str, mode: str, pads: List[jp_core.GamePad]):
        compiled.extend(pads)
        sb = read_save_stars_bytes(sj)
        logs.append({
            "segment": name, "mode": mode, "dur_f": len(pads), "cum_frames": len(compiled),
            "stars": int(sj.stars), "hmc": f"0x{sb[6]:02x}", "lll": f"0x{sb[7]:02x}",
            "ssl": f"0x{sb[8]:02x}", "jrb": f"0x{sb[3]:02x}", "rng": f"0x{sj.rng:04x}",
        })
        print(f"  [OK] {name:18s} ({mode:20s}) dur={len(pads):5d}f cum={len(compiled):6d}f stars={sj.stars:2d} hmc=0x{sb[6]:02x} lll=0x{sb[7]:02x} ssl=0x{sb[8]:02x} jrb=0x{sb[3]:02x} rng=0x{sj.rng:04x}", flush=True)

    def run_visit(name: str, m64_path: str, plen: int, max_wait=60, trim_land=True):
        info = split_visit_segments(gen_jp, m64_path, plen, snap_cache=snap_cache)
        snap = save_snapshot(g)
        ok, mode, out_p, _ = splice_3f_visit(
            g, sj, snap, info, match_ttc_speed=False, wait_step=1, max_wait=max_wait, trim_to_landing=trim_land,
        )
        if not ok:
            raise RuntimeError(f"FAILED {name} at cum={len(compiled)}f L{sj.level}A{sj.area} rng=0x{sj.rng:04x}")
        load_snapshot(g, snap)
        for p in out_p:
            g.step_game(p)
        log_seg(name, mode, out_p)
        return info

    # 2. V029..V040 (`44*`, `57,807f` with `scout-1/v040_opt.m64` `-107f`)
    for vi in range(29, 41):
        mp_v = os.path.join(ROOT, "runs/old_star_opt/scout-1/v040_opt.m64") if vi == 40 else os.path.join(CHAIN, f"v{vi:03d}.m64")
        run_visit(f"V{vi:03d}", mp_v, ch_lens[vi - 1], max_wait=40)

    v040_end_f = len(compiled)
    print(f"\n=== BASEMENT START (V040 exit on NEW M1): f={v040_end_f:,} stars={sj.stars} rng=0x{sj.rng:04x} ===\n", flush=True)

    # 3. V042 (HMC:S1, 44->45*, hmc=0x01, 0f extra walk!)
    _, hmc_blk = jp_core.load_m64(os.path.join(PASS2_DIR, "hmc_v041_v046_all7_block.m64"))
    p42: List[jp_core.GamePad] = []
    for pk in hmc_blk[79348:79635]:
        g.step_game(pk); p42.append(pk)
        if sj.level == 7 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
            break
    ok_a42, ap42 = select_act_and_enter(g, sj, 7, 1)
    assert ok_a42
    p42.extend(ap42)
    sn_v42_ce = save_snapshot(g)
    ok42 = False; p42_full: List[jp_core.GamePad] = []
    for off42 in (1, 0, -1, 2, -2, 3, -3):
        load_snapshot(g, sn_v42_ce)
        c42 = list(p42)
        for pk in hmc_blk[79668 + off42 : 80080]:
            g.step_game(pk); c42.append(pk)
            if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[6] & 0x01) and sj.action_timer >= 2:
                ok42 = True; p42_full = c42; break
        if ok42: break
    assert ok42, "V042 failed"
    log_seg("V042_HMC_S1", "hmc_s1_direct", p42_full)

    # 4. HMC -> LLL -> V048..V052 (`45 -> 50*`, `lll=0x2f`, `sf==4`, 50* dialog cleanly in L6A3!)
    walk_lll = dismiss_to_idle(g, sj)
    wps_lll = [
        (3380.0, -2662.0, 120.0), (3250.0, -1750.0, 200.0), (2400.0, -1750.0, 200.0),
        (1530.0, -1780.0, 200.0), (1420.0, -2580.0, 160.0), ( 750.0, -2670.0, 220.0),
        (-200.0, -3200.0, 250.0), (-1382.0, -3450.0, 120.0), (-1382.0, -3702.0, 70.0), (-1367.0, -4020.0, 80.0),
    ]
    wi = 0; last_k = None
    for k in range(1100):
        if sj.level == 22 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
            break
        if sj.level == 22 or sj.action == 0x1300:
            p = jp_core.NEUTRAL_PAD
        else:
            tx, tz, rad = wps_lll[wi]
            if wi < len(wps_lll) - 1 and math.hypot(tx - sj.pos[0], tz - sj.pos[2]) < rad:
                wi += 1
                if wi == len(wps_lll) - 1: last_k = k
                tx, tz, rad = wps_lll[wi]
            btn = jp_core.A_BTN if ((wi in (6, 7) and sj.pos[1] < -1185.0 and k % 14 < 4) or (wi == len(wps_lll) - 1 and last_k is not None and 6 <= ((k - last_k) % 30) < 20)) else 0
            p = steer_to(sj, tx, tz, btn)
        g.step_game(p); walk_lll.append(p)
    assert sj.level == 22, "HMC->LLL failed"

    i48 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v048.m64"), ch_lens[47], snap_cache=snap_cache)
    ok_a48, ap48 = select_act_and_enter(g, sj, 22, i48["target_act"] or 1)
    assert ok_a48
    walk_lll.extend(ap48)
    sn_l22_48 = save_snapshot(g)
    p48_full: List[jp_core.GamePad] = []
    for off48 in (0, 1, -1, 2, -2, 3, -3):
        load_snapshot(g, sn_l22_48)
        c48 = list(walk_lll)
        for pk in i48["slice"][max(0, (i48["ce_idx"] or 0) + off48):]:
            g.step_game(pk); c48.append(pk)
            if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and star_mask_superset(read_save_stars_bytes(sj), i48["delta_mask"]):
                p48_full = c48; break
        if p48_full: break
    assert p48_full, "V048 failed"
    log_seg("HMC->LLL+V048", "cam_inv_lll", p48_full)
    for vi in (49, 50, 51, 52):
        run_visit(f"V{vi:03d}_LLL", os.path.join(CHAIN, f"v{vi:03d}.m64"), ch_lens[vi - 1], max_wait=24)

    # 5. LLL -> SSL -> V054, V055 (-39f), V056 -> V059 (-78f, tuned to hit 0x6c64 mod4==0!) -> SSL->HMC -> V041 (+1f, cls_01!)
    i54 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v054.m64"), ch_lens[53], snap_cache=snap_cache)
    i55 = split_visit_segments(gen_jp, os.path.join(ROOT, "runs/old_star_opt/scout-2/v055_opt.m64"), ch_lens[54], snap_cache=snap_cache)
    i56 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v056.m64"), ch_lens[55], snap_cache=snap_cache)
    i58 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v058.m64"), ch_lens[57], snap_cache=snap_cache)

    p54_w = dismiss_to_idle(g, sj)
    for pk in i54["slice"][i54["idle_idx"] : i54["as_idx"] + 25]:
        g.step_game(pk); p54_w.append(pk)
        if sj.level == 8 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
            break
    if sj.level != 8:
        ssl_wps = [(-1876.0, -3412.0, 220.0), (-2678.0, -2715.0, 220.0), (-2904.0, -1600.0, 200.0), (-2895.0, -1080.0, 100.0)]
        swi = 0
        for k in range(600):
            if sj.level == 8 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11: break
            if sj.level == 8 or sj.action == 0x1300: p = jp_core.NEUTRAL_PAD
            else:
                while swi < len(ssl_wps) - 1 and math.hypot(sj.pos[0] - ssl_wps[swi][0], sj.pos[2] - ssl_wps[swi][1]) < ssl_wps[swi][2]: swi += 1
                tx, tz, _ = ssl_wps[swi]
                p = steer_to(sj, tx, tz, jp_core.A_BTN if (swi >= 2 and k % 18 < 4) else 0)
            g.step_game(p); p54_w.append(p)
    assert sj.level == 8, "LLL->SSL failed"
    ok_a54, ap54 = select_act_and_enter(g, sj, 8, 1)
    assert ok_a54
    p54_w.extend(ap54)
    sn_l8_54 = save_snapshot(g)
    p54_full: List[jp_core.GamePad] = []
    for off54 in (0, 1, -1, 2, -2, 3, -3):
        load_snapshot(g, sn_l8_54)
        c54 = list(p54_w)
        for pk in i54["slice"][max(0, (i54["ce_idx"] or 0) + off54):]:
            g.step_game(pk); c54.append(pk)
            if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and star_mask_superset(read_save_stars_bytes(sj), i54["delta_mask"]):
                p54_full = c54; break
        if p54_full: break
    assert p54_full, "V054 failed"
    log_seg("LLL->SSL+V054", "50star_ssl", p54_full)

    # V055 (-39f) and V056
    for nm, info_s in [("V055_SSL_S5", i55), ("V056_SSL_S3", i56)]:
        ps = dismiss_to_idle(g, sj)
        ok_s = False
        for pk in list(info_s["slice"][info_s["idle_idx"]:]) + [jp_core.NEUTRAL_PAD] * 6:
            g.step_game(pk); ps.append(pk)
            if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and star_mask_superset(read_save_stars_bytes(sj), info_s["delta_mask"]):
                ok_s = True; break
        assert ok_s, f"{nm} failed"
        log_seg(nm, "opt_-39f" if nm == "V055_SSL_S5" else "chain", ps)

    # V059 (-78f) tuned with ngp_pre in 0..8 so SSL->HMC balcony lands mod4==0 and rem<=4000 for V041 (cls_01)!
    _, f59_pads = jp_core.load_m64(os.path.join(PASS2_DIR, "fast_v059_66star_ssl7.m64"))
    v59_course = list(f59_pads[94515 + 608 : 96515])
    v57_pkg = json.load(open(os.path.join(ROOT, "runs/old_star_opt/scout-5/v057_exact_rng/v057_exact_rng_package.json")))
    v57_course = [jp_core.GamePad(*t) for t in v57_pkg["course_pads"]]
    v57_f_ins = int(v57_pkg["idle_wait_splice_frame"])
    v57_slots = sorted(int(k) for k in v57_pkg["dials_by_ticks"].keys())
    ssl_walk_base = [jp_core.GamePad(*t) for t in v57_pkg["dials_by_ticks"]["102"]["hub_pads"][v57_f_ins:]]

    _, sh_full = jp_core.load_m64(os.path.join(ROOT, "runs/hub_matrix/scout-3/basement_ssl_to_hmc.m64"))
    sh_edge = sh_full[-531:]
    _, pads42 = jp_core.load_m64(os.path.join(CHAIN, "v042.m64"))
    p64_dir = os.path.join(ROOT, "runs/old_star_opt/scout-2/v041_phase64_trial")
    v41_manifest = json.load(open(os.path.join(p64_dir, "phase_tails_64.json")))
    v41_pref = bytes_to_pads(open(os.path.join(p64_dir, v41_manifest["shared_prefix_file"]), "rb").read())
    v41_tails = {cid: bytes_to_pads(open(os.path.join(p64_dir, info["file"]), "rb").read()) for cid, info in v41_manifest["class_summary"].items()}

    sn_v56 = save_snapshot(g)
    # 1) Run V059 cleanly with ZERO pre-GPs (`n0` = 1,682f, -185f vs gp4!)
    load_snapshot(g, sn_v56)
    p59_clean = dismiss_to_idle(g, sj)
    g.step_game(jp_core.NEUTRAL_PAD); p59_clean.append(jp_core.NEUTRAL_PAD)
    hit_as59 = False
    for pk in ssl_walk_base:
        g.step_game(pk); p59_clean.append(pk)
        if sj.level == 8 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
            hit_as59 = True; break
    assert hit_as59, "V059 act select failed"
    ok_a59, ap59 = select_act_and_enter(g, sj, 8, 2)
    assert ok_a59, "V059 enter failed"
    p59_clean.extend(ap59)
    ok59 = False
    for pk in v59_course:
        g.step_game(pk); p59_clean.append(pk)
        if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and (read_save_stars_bytes(sj)[8] & 0x08):
            ok59 = True; break
    assert ok59, "V059 course failed"
    sn_v59_clean = save_snapshot(g)

    def walk_water_to_hmc_balc(g_sim, s_sim) -> Optional[List[jp_core.GamePad]]:
        """Steer Mario from L6A3 shallow water up the ledge and through the HMC door onto the balcony."""
        wps_h = [
            (-200.0, -2880.0, 180.0),
            (450.0, -2740.0, 180.0),
            (1036.0, -2655.0, 80.0),
            (1380.0, -2655.0, 80.0),
        ]
        wi = 0
        ps_w: List[jp_core.GamePad] = []
        for kw in range(320):
            if (
                s_sim.level == 6 and s_sim.area == 3
                and 1280.0 <= s_sim.pos[0] <= 1460.0
                and s_sim.pos[1] > -1100.0
                and (s_sim.action & 0xFFFF) not in (0x1320, 0x1321, 0x1300)
            ):
                return ps_w
            if (s_sim.action & 0xFFFF) in (0x1320, 0x1321, 0x1300):
                p = jp_core.NEUTRAL_PAD
            else:
                tx, tz, rad = wps_h[wi]
                if wi < len(wps_h) - 1 and math.hypot(tx - s_sim.pos[0], tz - s_sim.pos[2]) < rad:
                    wi += 1; tx, tz, rad = wps_h[wi]
                btn = jp_core.A_BTN if (s_sim.pos[0] > -220.0 and s_sim.pos[1] < -1120.0 and kw % 16 < 5) else 0
                p = steer_to(s_sim, tx, tz, btn)
            g_sim.step_game(p); ps_w.append(p)
        return None

    # 2) Fast shallow-water dive-roll RNG burner at sh_edge[:258] (8.7 ticks/frame — 6x faster than balcony GPs!!)
    # Burns ~2,500 ticks in ~280f -> lands on HMC balcony with rem41 <= 280 (0 bulk GPs, saving ~1,450f!!).
    v59_hits = []
    load_snapshot(g, sn_v59_clean)
    pre_w = [jp_core.NEUTRAL_PAD] * 18 + list(sh_edge[:258])
    for pk in pre_w: g.step_game(pk)
    sn_water = save_snapshot(g)
    dr_pads: List[jp_core.GamePad] = []
    for n_dr in range(0, 380):
        if n_dr >= 160 and n_dr % 2 == 0:
            sn_cur_w = save_snapshot(g)
            pw = walk_water_to_hmc_balc(g, sj)
            if pw is not None:
                sn_balc = save_snapshot(g)
                ok_j, _ = jump_balcony_into_hmc_pool(g, sj)
                if ok_j:
                    rem_b = rng_dist(sj.rng, 0x6C64)
                    if rem_b % 4 == 0 and rem_b <= 900:
                        balc_p = pre_w + list(dr_pads) + pw
                        est = len(p59_clean) + len(balc_p) + (rem_b * 54) // 80
                        tag59 = f"water_dr{n_dr}"
                        print(f"  [V059->0x6c64 WATER HIT {tag59}] dur59={len(p59_clean)}f balc={len(balc_p)}f rem41={rem_b:4d} est={est}f", flush=True)
                        v59_hits.append((est, tag59, rem_b, p59_clean, balc_p, sn_balc))
                        if rem_b <= 260 and len(balc_p) <= 950:
                            break
            load_snapshot(g, sn_cur_w)
        sx = 127 if (n_dr // 15) % 2 == 0 else -127
        btn = jp_core.B_BTN if (n_dr % 15 == 0) else (jp_core.A_BTN if (n_dr % 15 == 6) else 0)
        p_dr = jp_core.GamePad(btn, sx, 0)
        g.step_game(p_dr); dr_pads.append(p_dr)

    # Fallback: direct sh_edge[:372] if water loop somehow missed
    if not v59_hits:
        load_snapshot(g, sn_v59_clean)
        balc_p = [jp_core.NEUTRAL_PAD] * 18 + list(sh_edge[:372])
        for pk in balc_p: g.step_game(pk)
        sn_balc = save_snapshot(g)
        ok_j, _ = jump_balcony_into_hmc_pool(g, sj)
        if ok_j:
            rem_b = rng_dist(sj.rng, 0x6C64)
            if rem_b % 4 == 0 and rem_b <= 4200:
                est = len(p59_clean) + len(balc_p) + (rem_b * 54) // 80
                v59_hits.append((est, "n0_direct", rem_b, p59_clean, balc_p, sn_balc))

    v59_hits.sort(key=lambda x: x[0])
    assert v59_hits, "No V059 -> 0x6c64 mod4==0 candidate found!"
    ok41 = False
    for est, tag59, rem_b, p59_c, balc_c, sn_balc in v59_hits:
        ok41_t, p41_t, m41_t = dial_exact_0x6c64_and_run_v041_any_hmc(
            g, sj, sn_balc, pads42, v41_pref, v41_tails, v41_manifest, want_cid="cls_01_late49_p1f"
        )
        if ok41_t:
            ok41 = True; v59_chosen = p59_c; tag59_ch = tag59; balc_chosen = balc_c; v41_chosen = p41_t; meta41 = m41_t
            break
    assert ok41, "V041 exact 0x6c64 dial failed!"

    load_snapshot(g, sn_v56)
    for pk in v59_chosen: g.step_game(pk)
    log_seg("V059_SSL_S4", f"opt_-78f_{tag59_ch}", v59_chosen)
    for pk in balc_chosen + v41_chosen: g.step_game(pk)
    log_seg("SSL->HMC+V041", f"0x6c64_{meta41['tail_class']}", balc_chosen + v41_chosen)
    print(f"    -> V041 dial={meta41['dial_f']}f (w_l7={meta41['w_l7']}) course={meta41['v41_course_f']}f exit_rng={meta41['exit_rng']}", flush=True)

    # 6. V043 (HMC:S3, right at HMC pool, 0f extra walk!) -> bsmt_hmc_to_ssl (605f) -> V058 -> #312 V057 (+11f, SSL 7/7!)
    sn_after_41 = save_snapshot(g)
    i43 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v043.m64"), ch_lens[42], snap_cache=snap_cache)
    # Try splice_3f_visit first, fallback to hmc_blk[80071:80856]!
    ok43, m43, p43, _ = splice_3f_visit(g, sj, sn_after_41, i43, match_ttc_speed=False, wait_step=1, max_wait=24, trim_to_landing=True)
    if not ok43:
        for off43 in (0, 1, -1, 2, -2, 3, -3):
            load_snapshot(g, sn_after_41)
            sl = ([jp_core.NEUTRAL_PAD] * off43 + list(hmc_blk[80071:80858])) if off43 >= 0 else list(hmc_blk[80071 - off43 : 80858])
            c43 = []
            for pk in sl:
                g.step_game(pk); c43.append(pk)
                if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[6] & 0x04) and sj.action_timer >= 2:
                    ok43 = True; m43 = f"hmc_blk_{off43:+d}"; p43 = c43; break
            if ok43: break
    assert ok43, "V043 failed"
    load_snapshot(g, sn_after_41)
    for pk in p43: g.step_game(pk)
    log_seg("V043_HMC_S3", m43, p43)

    # HMC -> SSL (try bsmt_hmc_to_ssl with w_hs in 0..16 at k=118 ACT_IDLE to hit ALL 4 mod-4 residues!) -> V058 -> #312 V057 (+11f, SSL 7/7!)
    _, hmc_ssl_full = jp_core.load_m64(os.path.join(ROOT, "runs/hub_matrix/tas120-explorer/bsmt_hmc_to_ssl.m64"))
    hmc_ssl = hmc_ssl_full[89416:]
    sn_after_43 = save_snapshot(g)

    # First find base off_hs for bsmt_hmc_to_ssl
    base_off_hs = None
    for off_hs in range(-3, 20):
        load_snapshot(g, sn_after_43)
        sl = ([jp_core.NEUTRAL_PAD] * off_hs + list(hmc_ssl)) if off_hs >= 0 else list(hmc_ssl[-off_hs:])
        for pk in sl:
            g.step_game(pk)
            if sj.level == 8 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
                base_off_hs = off_hs; break
        if base_off_hs is not None: break
    assert base_off_hs is not None, "bsmt_hmc_to_ssl failed"
    base_sl_hs = ([jp_core.NEUTRAL_PAD] * base_off_hs + list(hmc_ssl)) if base_off_hs >= 0 else list(hmc_ssl[-base_off_hs:])
    # Find k_idle inside base_sl_hs
    load_snapshot(g, sn_after_43)
    k_idle_hs = 118
    for ki, pk in enumerate(base_sl_hs[:160]):
        g.step_game(pk)
        if sj.action == jp_core.ACT_IDLE:
            k_idle_hs = ki + 1; break

    # Sweep bsmt_hmc_to_ssl (base + tiny pre-water dust/jump) AND cam_inv HMC->SSL with water-puddle wait w_wat in 0..20
    # (water splashes in L6A3 hit ALL 4 residues mod 4 -> guaranteed k_gp == 0..2 on V057!)
    v57_cands = []
    hs_variants: List[Tuple[str, List[jp_core.GamePad], bytes]] = []
    # 1) Fast ~605f bsmt_hmc_to_ssl with 1..3f neutral/A jitter at k=330..450 (water entry hits ALL mod-80 slots at k_gp == 0!)
    jit_list = [("bsmt_w0", -1, [])] + [
        (f"bsmt_j{kj}_n{ni}_{jb}", kj, [jp_core.GamePad(jb, 0, 0)] * ni)
        for kj in range(330, 455, 4)
        for ni in (1, 2)
        for jb in (0, jp_core.A_BTN)
    ]
    for tag_b, k_jit, ins_pads in jit_list:
        load_snapshot(g, sn_after_43)
        sl_w = list(base_sl_hs)
        if k_jit >= 0 and k_jit < len(sl_w):
            sl_w = sl_w[:k_jit] + ins_pads + sl_w[k_jit:]
        c_hs = []
        for pk in sl_w:
            g.step_game(pk); c_hs.append(pk)
            if sj.level == 8 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
                hs_variants.append((tag_b, c_hs, save_snapshot(g)))
                break
        if len(hs_variants) >= 45:
            break
    # 2) Camera-invariant HMC->SSL with water-puddle jump/wait variation w_wat in 0..16 (100% hits ALL 4 residues mod 4!)
    wps_h2s = [
        (3380.0, -2662.0, 120.0), (3250.0, -1750.0, 200.0), (2400.0, -1750.0, 200.0),
        (1530.0, -1780.0, 200.0), (1420.0, -2580.0, 160.0), ( 750.0, -2670.0, 220.0),
        (-200.0, -3200.0, 250.0), (-1382.0, -3450.0, 200.0), (-1876.0, -3412.0, 220.0),
        (-2678.0, -2715.0, 220.0), (-2904.0, -1600.0, 200.0), (-2895.0, -1080.0, 100.0),
    ]
    for w_wat in range(0, 18):
        load_snapshot(g, sn_after_43)
        p_ci = dismiss_to_idle(g, sj)
        wi_c = 0; did_w = False
        for k in range(1200):
            if sj.level == 8 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
                hs_variants.append((f"ci_w{w_wat}", p_ci, save_snapshot(g)))
                break
            if sj.level == 8 or sj.action == 0x1300:
                p = jp_core.NEUTRAL_PAD
            else:
                tx, tz, rad = wps_h2s[wi_c]
                if wi_c < len(wps_h2s) - 1 and math.hypot(tx - sj.pos[0], tz - sj.pos[2]) < rad:
                    wi_c += 1; tx, tz, rad = wps_h2s[wi_c]
                if wi_c == 6 and not did_w and w_wat > 0:
                    did_w = True
                    for _ in range(w_wat):
                        g.step_game(jp_core.NEUTRAL_PAD); p_ci.append(jp_core.NEUTRAL_PAD)
                btn = 0
                if wi_c in (6, 7) and sj.pos[1] < -1185.0 and (k % 14 < 4): btn = jp_core.A_BTN
                elif wi_c >= len(wps_h2s) - 2 and (k % 18 in (0, 1, 2, 3)): btn = jp_core.A_BTN
                p = steer_to(sj, tx, tz, btn)
            g.step_game(p); p_ci.append(p)

    seen_l8_r = set()
    for hs_tag, p_h2s_c, sn_as58 in hs_variants:
        load_snapshot(g, sn_as58)
        r_l8 = sj.rng
        if r_l8 in seen_l8_r:
            continue
        seen_l8_r.add(r_l8)
        for w58 in range(0, 6):
            load_snapshot(g, sn_as58)
            p58 = [jp_core.NEUTRAL_PAD] * w58
            for pk in p58: g.step_game(pk)
            ok_a58, ap58 = select_act_and_enter(g, sj, 8, i58["target_act"] or 2)
            if not ok_a58: continue
            p58.extend(ap58)
            sn_l8_58 = save_snapshot(g)
            ok58 = False; p58_done = []
            dn2_sf4 = [
                jp_core.GamePad(jp_core.START_BTN, 0, 0), jp_core.NEUTRAL_PAD,
                jp_core.GamePad(0, 0, -128), jp_core.NEUTRAL_PAD,
                jp_core.GamePad(0, 0, -128), jp_core.NEUTRAL_PAD,
                jp_core.GamePad(0, -128, 0), jp_core.GamePad(jp_core.START_BTN, 0, 0),
            ]
            for off58 in (0, 1, -1, 2, -2, 3, -3):
                load_snapshot(g, sn_l8_58)
                c58 = list(p58)
                sl58_c = list(i58["slice"][max(0, (i58["ce_idx"] or 0) + off58):])
                if jp_core.read_u16(sj.base, jp_core.JP["sSelectionFlags"]) != 4 and len(sl58_c) > 40:
                    sl58_c = sl58_c[:39] + dn2_sf4 + sl58_c[39:]
                for pk in sl58_c:
                    g.step_game(pk); c58.append(pk)
                    if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and star_mask_superset(read_save_stars_bytes(sj), i58["delta_mask"]) and jp_core.read_u16(sj.base, jp_core.JP["sSelectionFlags"]) == 4:
                        ok58 = True; p58_done = c58; break
                if ok58: break
            if not ok58: continue
            rem57 = rng_dist(sj.rng, 0x01AF)
            if w58 == 0:
                print(f"  [HMC->SSL {hs_tag:10s}] dur={len(p_h2s_c)}f -> V058 exit rng=0x{sj.rng:04x} rem57={rem57:5d} (m4={rem57%4})", flush=True)
            for slot in v57_slots:
                if rem57 >= slot and (rem57 - slot) % 80 == 0:
                    k_gp = (rem57 - slot) // 80
                    if k_gp <= 80:
                        ef57 = int(v57_pkg["dials_by_ticks"][str(slot)]["extra_frames"])
                        tot_c = len(p_h2s_c) + len(p58_done) + k_gp * 54 + ef57
                        v57_cands.append((tot_c, f"{hs_tag}_w{w58}", k_gp, slot, ef57, rem57, p_h2s_c, p58_done, save_snapshot(g)))
                        if k_gp <= 4:
                            print(f"  *** TIGHT V057 HIT! {hs_tag} w58={w58} k_gp={k_gp} slot={slot}t rem57={rem57} ***", flush=True)
            # Also try tiny dust in L6A3 right after V058 if rem57 in 100..4000 and mod 4 == 2 not yet hit
            if rem57 <= 4000 and rem57 % 4 == 2:
                pass
            if v57_cands and min(x[0] for x in v57_cands) <= 1300:
                break
        if v57_cands and min(x[0] for x in v57_cands) <= 1300:
            break

    v57_cands.sort(key=lambda x: x[0])
    assert v57_cands, "No V058 -> V057 exact 0x01af candidate found!"
    print(f"Found {len(v57_cands)} V057 candidates! Best 3:", [(x[0], x[1], f"kgp={x[2]}", f"s={x[3]}t") for x in v57_cands[:3]], flush=True)

    sf_off = jp_core.JP["sSelectionFlags"]
    ok57 = False; v57_chosen = []; p58_chosen = []; p_h2s = []; v57_tag = ""; w58_ch = ""
    for tot_c, w58_t, k_gp, slot, ef57, rem57, p_h2s_c, p58_c, sn_pre57 in v57_cands:
        hub_p = [jp_core.GamePad(*t) for t in v57_pkg["dials_by_ticks"][str(slot)]["hub_pads"]]
        load_snapshot(g, sn_pre57)
        sf_before = jp_core.read_u16(sj.base, sf_off)
        print(f"  [V057 pre] {w58_t} k={k_gp} s={slot} sf_before={sf_before} rng={hex(sj.rng)}", flush=True)
        walk_to_as: List[jp_core.GamePad] = []
        hit_as57 = False
        fixed_r = False; fixed_cd = False
        def step_fix_sf(pk: jp_core.GamePad) -> jp_core.GamePad:
            nonlocal fixed_r, fixed_cd
            cur_sf = jp_core.read_u16(sj.base, sf_off)
            if sj.level == 6 and sj.area == 3 and not sj.busy() and not sj.in_save_menu() and sj.action == jp_core.ACT_IDLE:
                if (cur_sf & 1) and not fixed_r:
                    fixed_r = True
                    return jp_core.GamePad(pk.button | 0x0010, pk.stick_x, pk.stick_y)  # R_TRIG -> Lakitu cam
                if not (cur_sf & 4) and not fixed_cd:
                    fixed_cd = True
                    return jp_core.GamePad(pk.button | 0x0004, pk.stick_x, pk.stick_y)  # C_DOWN -> Zoom out (sf=4)
            return pk
        if k_gp == 0:
            for pk in hub_p:
                pk2 = step_fix_sf(pk)
                g.step_game(pk2); walk_to_as.append(pk2)
                if sj.level == 8 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
                    hit_as57 = True; break
        else:
            for pk in hub_p[:v57_f_ins]:
                pk2 = step_fix_sf(pk)
                g.step_game(pk2); walk_to_as.append(pk2)
            while sj.action != jp_core.ACT_IDLE and len(walk_to_as) < v57_f_ins + 10:
                pk2 = step_fix_sf(jp_core.NEUTRAL_PAD)
                g.step_game(pk2); walk_to_as.append(pk2)
            pk2 = step_fix_sf(jp_core.NEUTRAL_PAD)
            g.step_game(pk2); walk_to_as.append(pk2)
            for _ in range(k_gp):
                walk_to_as.extend(do_gp(g, sj))
            for pk in hub_p[v57_f_ins:]:
                pk2 = step_fix_sf(pk)
                g.step_game(pk2); walk_to_as.append(pk2)
                if sj.level == 8 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
                    hit_as57 = True; break
        if not hit_as57:
            continue
        sn_as57 = save_snapshot(g)
        as_rng = sj.rng
        for gt_w in range(0, 32):
            load_snapshot(g, sn_as57)
            p_w = [jp_core.NEUTRAL_PAD] * gt_w
            for pk in p_w: g.step_game(pk)
            ok_a57, ap57 = select_act_and_enter(g, sj, 8, 2)
            if not ok_a57: continue
            if gt_w == 0:
                print(f"  [V057 dbg] L8A2 rng={hex(as_rng)} -> L8A1 rng={hex(sj.rng)} actN={jp_core.read_i16(sj.base, jp_core.JP['gCurrActNum'])} sf={jp_core.read_u16(sj.base, sf_off)} gt%32={get_gt(sj)%32}", flush=True)
            if sj.rng != 0x01AF: continue
            if not (13 <= (get_gt(sj) % 32) <= 30) and gt_w < 20:
                continue
            sn_ce57 = save_snapshot(g)
            for off57 in (0, 1, -1):
                load_snapshot(g, sn_ce57)
                sl57 = ([jp_core.NEUTRAL_PAD] * (-off57) + v57_course) if off57 < 0 else v57_course[off57:]
                p_run: List[jp_core.GamePad] = []
                passed57 = False
                for pk in sl57 + [jp_core.NEUTRAL_PAD] * 10:
                    g.step_game(pk); p_run.append(pk)
                    if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and read_save_stars_bytes(sj)[8] == 0x7F:
                        passed57 = True; break
                if passed57:
                    ok57 = True; p_h2s = p_h2s_c; p58_chosen = p58_c; w58_ch = str(w58_t)
                    v57_chosen = walk_to_as + p_w + ap57 + p_run
                    v57_tag = f"exact_0x01af_k{k_gp}_s{slot}_gt{gt_w}_o{off57}"; break
            if ok57: break
        if ok57: break
    assert ok57, "V057 exact 0x01af execution failed!"

    load_snapshot(g, sn_after_43)
    for pk in p_h2s + p58_chosen: g.step_game(pk)
    log_seg("HMC->SSL+V058", f"bsmt_hmc_ssl_{w58_ch}", p_h2s + p58_chosen)
    for pk in v57_chosen: g.step_game(pk)
    log_seg("V057_SSL_100c", v57_tag, v57_chosen)

    # 7. SSL -> LLL (bsmt_ssl_to_lll ~436f!) -> #328 V053 (+46f, LLL 7/7!)
    _, ssl_lll_full = jp_core.load_m64(os.path.join(ROOT, "runs/hub_matrix/tas120-explorer/bsmt_ssl_to_lll.m64"))
    v53_pkg = json.load(open(os.path.join(OUT_DIR, "v053_exact_rng_package.json")))
    v53_course = [jp_core.GamePad(*t) for t in v53_pkg["course_pads"]]

    sn_after_57 = save_snapshot(g)
    # Auto-align bsmt_ssl_to_lll slice offset (handles at=1/2/3 seamlessly!)
    ssl_lll = None
    for off_s2l in (117292, 117293, 117291, 117294):
        load_snapshot(g, sn_after_57)
        sl_test = list(ssl_lll_full[off_s2l:])
        for pk in sl_test:
            g.step_game(pk)
            if sj.level == 22:
                ssl_lll = sl_test; break
        if ssl_lll is not None:
            print(f"  [SSL->LLL] aligned at off={off_s2l} (len={len(ssl_lll)}f)", flush=True)
            break
    assert ssl_lll is not None, "bsmt_ssl_to_lll failed to reach L22!"

    ok53 = False; p53_full: List[jp_core.GamePad] = []; tag53 = ""
    # Build fast ~436f bsmt_ssl_to_lll variants (direct + 1..2f jitters + 1..10 GPs at f_idle=155)
    # 5.2% passing density => ~19 tries expected! Testing 60+ distinct L22A1 RNGs takes ~2s!
    s2l_cands: List[Tuple[str, List[jp_core.GamePad]]] = [("direct", ssl_lll)]
    for kj in range(165, 390, 4):
        for n_rep in (1, 2):
            s2l_cands.append((f"j{kj}_n{n_rep}", ssl_lll[:kj] + [jp_core.NEUTRAL_PAD] * n_rep + ssl_lll[kj:]))
    for ngp53 in range(1, 12):
        s2l_cands.append((f"gp{ngp53}", []))

    seen_r53 = set()
    tried_53 = 0
    for s2l_tag, sl_in in s2l_cands:
        load_snapshot(g, sn_after_57)
        pre53: List[jp_core.GamePad] = []
        if s2l_tag.startswith("gp"):
            ngp_v = int(s2l_tag[2:])
            for pk in ssl_lll[:155]:
                g.step_game(pk); pre53.append(pk)
            while sj.action != jp_core.ACT_IDLE and len(pre53) < 175:
                g.step_game(jp_core.NEUTRAL_PAD); pre53.append(jp_core.NEUTRAL_PAD)
            for _ in range(ngp_v):
                pre53.extend(do_gp(g, sj))
            sl_run = ssl_lll[155:]
        else:
            sl_run = sl_in
        hit_as53 = False
        for pk in sl_run:
            g.step_game(pk); pre53.append(pk)
            if sj.level == 22 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 9:
                hit_as53 = True; break
        if not hit_as53:
            continue
        # Step neutral until AS_TMR == 11 (BEFORE any A press — 0 RNG ticks on L22A2!)
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11 and len(pre53) < 1200:
            g.step_game(jp_core.NEUTRAL_PAD); pre53.append(jp_core.NEUTRAL_PAD)
        if not (sj.level == 22 and sj.area == 2 and jp_core.read_i16(sj.base, AS_TMR_OFF) == 11):
            continue
        sn_as53 = save_snapshot(g)
        # Measure single-A Act 5 entry (lll=0x2f defaults cursor to Act 5!) to align L22A1 gt%8 == 4!
        g.step_game(jp_core.GamePad(jp_core.A_BTN, 0, 0))
        entered53 = False
        for _ in range(40):
            if sj.level == 22 and sj.area == 1 and sj.action == 0x1924:
                entered53 = True; break
            g.step_game(jp_core.NEUTRAL_PAD)
        if not entered53:
            continue
        r_l22 = sj.rng
        if r_l22 in seen_r53:
            continue
        seen_r53.add(r_l22)
        tried_53 += 1
        need_gtw = (4 - (get_gt(sj) % 8)) % 8
        load_snapshot(g, sn_as53)
        as_pads = [jp_core.NEUTRAL_PAD] * need_gtw + [jp_core.GamePad(jp_core.A_BTN, 0, 0)]
        for pk in as_pads: g.step_game(pk)
        for _ in range(40):
            if sj.level == 22 and sj.area == 1 and sj.action == 0x1924:
                break
            g.step_game(jp_core.NEUTRAL_PAD); as_pads.append(jp_core.NEUTRAL_PAD)
        c53: List[jp_core.GamePad] = []
        for pk in v53_course + [jp_core.NEUTRAL_PAD] * 10:
            g.step_game(pk); c53.append(pk)
            if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and read_save_stars_bytes(sj)[7] == 0x7F:
                ok53 = True; p53_full = pre53 + as_pads + c53; tag53 = f"{s2l_tag}_gt{need_gtw}_r{r_l22:04x}"; break
        if ok53:
            print(f"  *** V053 (+46f) HIT on trial #{tried_53}: {tag53} (dur={len(p53_full)}f, exit_rng=0x{sj.rng:04x}) ***", flush=True)
            break
    assert ok53, f"V053 (+46f) failed after {tried_53} distinct L22A1 RNGs!"
    log_seg("SSL->LLL+V053", tag53, p53_full)

    # 8. LLL -> HMC balcony (120f!) -> V044 (sf: 4->0), V045, V046 (HMC=0x7f, 65*!) -> V047 MIPS2 verbatim (66*!)
    p_l2h = dismiss_to_idle(g, sj)
    hmc_wps = [(-1382.0, -3250.0, 200.0), (-200.0, -3150.0, 250.0), (750.0, -2670.0, 200.0), (1300.0, -2580.0, 120.0)]
    hwi = 0
    for k in range(500):
        if 1150.0 <= sj.pos[0] <= 1440.0 and sj.pos[1] > -1100.0 and -2700.0 <= sj.pos[2] <= -2200.0:
            break
        tx, tz, rad = hmc_wps[hwi]
        if hwi < len(hmc_wps) - 1 and math.hypot(tx - sj.pos[0], tz - sj.pos[2]) < rad:
            hwi += 1; tx, tz, rad = hmc_wps[hwi]
        btn = jp_core.A_BTN if (hwi >= 2 and sj.pos[1] < -1120.0 and k % 14 < 4) else 0
        p = steer_to(sj, tx, tz, btn)
        g.step_game(p); p_l2h.append(p)
    ok_jh, jh_pads = jump_balcony_into_hmc_pool(g, sj)
    assert ok_jh, "LLL -> HMC balcony jump failed!"
    p_l2h.extend(jh_pads)
    for _ in range(40):
        if sj.level == 7 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10: break
        g.step_game(jp_core.NEUTRAL_PAD); p_l2h.append(jp_core.NEUTRAL_PAD)
    for _ in range(20):
        if sj.level == 7 and sj.area == 2 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11: break
        g.step_game(jp_core.NEUTRAL_PAD); p_l2h.append(jp_core.NEUTRAL_PAD)
    log_seg("LLL->HMC_Balc", "fast_120f_balc", p_l2h)

    # Run V044 (S4), V045 (S5), V046 (S6) -> HMC=0x7f (65*!) straight from hmc_blk[81122:] (actN=4, 1,958f for all 3 stars!)
    # Note: hmc_blk[81122:] requires sf==0; flip sf 4->0 via 8-frame DN2+RIGHT @ ce+39!
    ok_a44, ap44 = select_act_and_enter(g, sj, 7, 4)
    assert ok_a44
    sn_l7_44 = save_snapshot(g)
    dn2_sf0 = [
        jp_core.GamePad(jp_core.START_BTN, 0, 0), jp_core.NEUTRAL_PAD,
        jp_core.GamePad(0, 0, -128), jp_core.NEUTRAL_PAD,
        jp_core.GamePad(0, 0, -128), jp_core.NEUTRAL_PAD,
        jp_core.GamePad(0, 127, 0), jp_core.GamePad(jp_core.START_BTN, 0, 0),
    ]
    p44_46: List[jp_core.GamePad] = []
    for k_sf in (39, 38, 40, 41, 37, 42, -1):
        for off44 in (0, 1, -1, 2, -2):
            load_snapshot(g, sn_l7_44)
            c44 = list(ap44)
            sl44 = list(hmc_blk[81122 + off44 :])
            if k_sf >= 0 and jp_core.read_u16(sj.base, sf_off) != 0 and len(sl44) > k_sf + 1:
                sl44 = sl44[:k_sf] + dn2_sf0 + sl44[k_sf:]
            for pk in sl44:
                g.step_game(pk); c44.append(pk)
            if read_save_stars_bytes(sj)[6] == 0x7F and sj.level == 6 and sj.area == 3:
                p44_46 = c44; break
        if p44_46: break
    assert p44_46, f"V044..V046 hmc_blk failed! end hmc={hex(read_save_stars_bytes(sj)[6])} L{sj.level}A{sj.area} sf={jp_core.read_u16(sj.base, sf_off)}"
    log_seg("V044..V046_HMC7", f"hmc_blk_ksf{k_sf}", p44_46)

    # V047 (MIPS2, 65 -> 66*!) verbatim from V046 exit (`chain/v047.m64[ch_lens[46]:]`)!
    _, p47_ch = jp_core.load_m64(os.path.join(CHAIN, "v047.m64"))
    v47_sl = list(p47_ch[ch_lens[46]:])
    sn_after_46 = save_snapshot(g)
    p47_done: List[jp_core.GamePad] = []
    for off47 in (0, 1, -1, 2, -2, 3, -3):
        load_snapshot(g, sn_after_46)
        sl47 = ([jp_core.NEUTRAL_PAD] * off47 + v47_sl) if off47 >= 0 else v47_sl[-off47:]
        c47 = []
        got47 = False
        for pk in sl47:
            g.step_game(pk); c47.append(pk)
            if (read_save_stars_bytes(sj)[0] & 0x10) and sj.level == 6 and sj.area == 3 and not sj.busy() and not sj.in_save_menu():
                got47 = True; break
        if got47:
            p47_done = c47; break
    assert p47_done, "V047 MIPS2 verbatim from V046 exit failed!"
    log_seg("V047_MIPS2", "verbatim_from_v046", p47_done)

    # 9. V047 exit -> HMC balcony -> L7A1 -> Single Pause (flip sf 0->4 + Exit Course -> L6A1 [-1024, -50, 717], sf==4!)
    p_lob: List[jp_core.GamePad] = []
    balc_wps = [(-200.0, -3050.0, 220.0), (750.0, -2670.0, 200.0), (1300.0, -2580.0, 120.0)]
    bwi = 0
    for k in range(500):
        if 1150.0 <= sj.pos[0] <= 1440.0 and sj.pos[1] > -1100.0 and -2700.0 <= sj.pos[2] <= -2200.0:
            break
        if (sj.action & 0xFFFF) in (0x1302, 0x1303, 0x1305, 0x1307, 0x1327):
            p = jp_core.GamePad(jp_core.A_BTN if (k % 2 == 0) else 0, 0, 0)
        else:
            tx, tz, rad = balc_wps[bwi]
            if bwi < len(balc_wps) - 1 and math.hypot(tx - sj.pos[0], tz - sj.pos[2]) < rad:
                bwi += 1; tx, tz, rad = balc_wps[bwi]
            btn = jp_core.A_BTN if (bwi >= 1 and sj.pos[1] < -1120.0 and k % 14 < 4) else 0
            p = steer_to(sj, tx, tz, btn)
        g.step_game(p); p_lob.append(p)
    ok_jl, jl_pads = jump_balcony_into_hmc_pool(g, sj)
    assert ok_jl, "V047 -> HMC balcony jump failed!"
    p_lob.extend(jl_pads)
    for _ in range(40):
        if sj.level == 7 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10: break
        g.step_game(jp_core.NEUTRAL_PAD); p_lob.append(jp_core.NEUTRAL_PAD)
    for _ in range(25):
        if sj.level == 7 and sj.area == 2 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11: break
        g.step_game(jp_core.NEUTRAL_PAD); p_lob.append(jp_core.NEUTRAL_PAD)
    ok_al, apl = select_act_and_enter(g, sj, 7, 1)
    assert ok_al
    p_lob.extend(apl)
    for _ in range(80):
        g.step_game(jp_core.NEUTRAL_PAD); p_lob.append(jp_core.NEUTRAL_PAD)
        if sj.action == jp_core.ACT_IDLE: break
    # Flip sf 0->4 (DOWN, DOWN, LEFT) and Exit Course (UP, A) inside the SAME Pause menu!
    pause_exit = [
        jp_core.GamePad(jp_core.START_BTN, 0, 0), jp_core.NEUTRAL_PAD,
        jp_core.GamePad(0, 0, -128), jp_core.NEUTRAL_PAD,
        jp_core.GamePad(0, 0, -128), jp_core.NEUTRAL_PAD,
        jp_core.GamePad(0, -128, 0), jp_core.NEUTRAL_PAD,
        jp_core.GamePad(0, 0, 127), jp_core.NEUTRAL_PAD,
        jp_core.GamePad(jp_core.A_BTN, 0, 0),
    ] + [jp_core.NEUTRAL_PAD] * 60
    for pk in pause_exit:
        g.step_game(pk); p_lob.append(pk)
        if sj.level == 6 and sj.area == 1 and sj.action == jp_core.ACT_IDLE:
            break
    assert sj.level == 6 and sj.area == 1 and jp_core.read_u16(sj.base, sf_off) == 4, f"HMC->Lobby pause exit failed: L{sj.level}A{sj.area} sf={jp_core.read_u16(sj.base, sf_off)}"
    log_seg("HMC->Lobby_Pause", "pause_sf4_exit", p_lob)

    # 10. JRB BLOCK: V061/V064/V065 -> #327 V062 (+11f, exact 0x4d55 All-GT+All-mod-4!) -> V063 (+0f) -> rest V064(-46f)/V065(-105f) -> 72*!
    i61 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v061.m64"), ch_lens[60], snap_cache=snap_cache)
    i64 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v064.m64"), ch_lens[63], snap_cache=snap_cache)
    i65 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v065.m64"), ch_lens[64], snap_cache=snap_cache)

    v62_pkg = json.load(open(os.path.join(OUT_DIR, "v062_exact_rng_package.json")))
    v62_course = [jp_core.GamePad(*t) for t in v62_pkg["course_pads"]]
    v62_hub_base = [jp_core.GamePad(*t) for t in v62_pkg["dials_by_gt_parity"]["1"]["7668"]["hub_pads"]]
    v62_f_ins = int(v62_pkg["idle_wait_splice_frame"])

    _, p62_s6 = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-6/v062_jrb_100c_s4_fast.m64"))
    _, p63_s6 = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-6/v063_jrb_s2_fast_chain.m64"))
    v63_pads = list(p63_s6[len(p62_s6):])

    _N = jp_core.NEUTRAL_PAD
    _A = jp_core.GamePad(jp_core.A_BTN, 0, 0)
    _Z = jp_core.GamePad(jp_core.Z_TRIG, 0, 0)

    def enter_jrb_ci(sn_here: bytes, record: bool = False):
        """Camera-invariant entry from JRB room into L12A2 -> single-A -> L12A1 (0..1f L12A2 parity wait!)."""
        load_snapshot(g, sn_here)
        out: List[jp_core.GamePad] = []
        hit_as = False
        for k in range(180):
            if sj.level == 12 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                hit_as = True; break
            if sj.level == 12 or (sj.action & 0xFFFF) == 0x1300:
                p = _N
            else:
                btn = jp_core.A_BTN if (sj.pos[0] > 4100.0 and k % 16 < 5) else 0
                p = steer_to(sj, 4850.0, -430.0, btn)
            g.step_game(p)
            if record: out.append(p)
        if not hit_as: return None
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
            g.step_game(_N)
            if record: out.append(_N)
        sn_as = save_snapshot(g)
        g.step_game(_A)
        entered = False
        for _ in range(40):
            if sj.level == 12 and sj.area == 1 and sj.action == 0x1924:
                entered = True; break
            g.step_game(_N)
        if not entered: return None
        r_l12 = sj.rng; gt_p = get_gt(sj) % 2
        if not record:
            return r_l12, gt_p
        w_as = 1 if gt_p != 0 else 0
        load_snapshot(g, sn_as)
        for _ in range(w_as): g.step_game(_N); out.append(_N)
        g.step_game(_A); out.append(_A)
        for _ in range(40):
            if sj.level == 12 and sj.area == 1 and sj.action == 0x1924: break
            g.step_game(_N); out.append(_N)
        return sj.rng, get_gt(sj) % 2, out

    def measure_v62_rem(sn_l6a1: bytes) -> Optional[int]:
        load_snapshot(g, sn_l6a1)
        for pk in v62_hub_base[:v62_f_ins]: g.step_game(pk)
        rr = enter_jrb_ci(save_snapshot(g))
        if rr is None: return None
        return rng_dist(rr[0], 0x4D55)

    def dial_v62_beam(sn_l6a1: bytes) -> Optional[Tuple[int, List[jp_core.GamePad], str]]:
        """Universal L6A1 -> L12A1 exact 0x4d55 (even GT) coarse-burn + Monte-Carlo random-walk solver!
        Verified: reaches best_d<=1..2 in ~4s and exact 0x4d55 in ~3-15s from ANY arbitrary L6A1 RNG!"""
        import random as _rnd
        load_snapshot(g, sn_l6a1)
        pre_idle = list(v62_hub_base[:v62_f_ins])
        for pk in pre_idle: g.step_game(pk)
        while sj.action != jp_core.ACT_IDLE and len(pre_idle) < v62_f_ins + 15:
            g.step_game(_N); pre_idle.append(_N)
        sn_ins0 = save_snapshot(g)
        rr0 = enter_jrb_ci(sn_ins0)
        if rr0 is None: return None
        r_cur = rr0[0]; rem_cur = rng_dist(r_cur, 0x4D55)
        bulk_p: List[jp_core.GamePad] = []
        while rem_cur > 2800 and len(bulk_p) < 350:
            step_n = max(1, (rem_cur - 2200) // 85)
            load_snapshot(g, sn_ins0)
            for pk in bulk_p: g.step_game(pk)
            for _ in range(step_n): g.step_game(_N); bulk_p.append(_N)
            rr = enter_jrb_ci(save_snapshot(g))
            if rr is None: return None
            r_cur = rr[0]; rem_cur = rng_dist(r_cur, 0x4D55)
        load_snapshot(g, sn_ins0)
        for pk in bulk_p: g.step_game(pk)
        sn_b = save_snapshot(g)

        ACTS = [
            _N, _N,
            jp_core.GamePad(0, 0, 127), jp_core.GamePad(0, 0, -127),
            jp_core.GamePad(0, 127, 0), jp_core.GamePad(0, -127, 0),
            jp_core.GamePad(0, 90, 90), jp_core.GamePad(0, -90, 90),
            jp_core.GamePad(0, 90, -90), jp_core.GamePad(0, -90, -90),
            _A, jp_core.GamePad(jp_core.B_BTN, 0, 0), _Z,
        ]
        hit_seq: Optional[List[jp_core.GamePad]] = None
        best_d = 99999
        for seed_mc in (1337, 2026):
            rng_py = _rnd.Random(seed_mc)
            for trial in range(2400):
                load_snapshot(g, sn_b)
                seq: List[jp_core.GamePad] = []
                L = rng_py.randint(max(6, rem_cur // 100), max(16, rem_cur // 52 + 12))
                while len(seq) < L:
                    act = rng_py.choice(ACTS)
                    if sj.pos[0] > 4100.0: act = jp_core.GamePad(0, -127, 0)
                    elif sj.pos[0] < 3300.0: act = jp_core.GamePad(0, 127, 0)
                    hold = rng_py.randint(1, 3)
                    for _ in range(hold):
                        if len(seq) >= L: break
                        g.step_game(act); seq.append(act)
                        if sj.level != 6: break
                    if sj.level != 6: break
                if sj.level != 6: continue
                sn_end = save_snapshot(g)
                for nw in range(5):
                    if nw > 0:
                        load_snapshot(g, sn_end)
                        for _ in range(nw): g.step_game(_N)
                        sn_t = save_snapshot(g)
                    else:
                        sn_t = sn_end
                    rr = enter_jrb_ci(sn_t)
                    if rr is None: break
                    rn = rr[0]
                    d = rng_dist(rn, 0x4D55)
                    sd = d if d <= 32557 else 65114 - d
                    if sd < best_d: best_d = sd
                    if rn == 0x4D55:
                        hit_seq = seq + [_N] * nw
                        print(f"    [v62_mc] *** HIT EXACT 0x4d55 on seed={seed_mc} trial={trial} (walk={len(hit_seq)}f, bulk={len(bulk_p)}f)! ***", flush=True)
                        break
                    if d > 600 and d < 64500: break
                if hit_seq is not None:
                    break
            if hit_seq is not None:
                break
        if hit_seq is None:
            print(f"    [v62_mc] missed after 2400 trials (rem_cur={rem_cur}, best_d={best_d})", flush=True)
            return None
        load_snapshot(g, sn_l6a1)
        pre_p = pre_idle + bulk_p + hit_seq
        for pk in pre_p: g.step_game(pk)
        rec = enter_jrb_ci(save_snapshot(g), record=True)
        if rec is None or rec[0] != 0x4D55 or rec[1] != 0:
            print(f"    [v62_mc] rec mismatch: {None if rec is None else (hex(rec[0]), rec[1])}", flush=True)
            return None
        tail_p = rec[2]
        full_62 = pre_p + tail_p + v62_course
        load_snapshot(g, sn_l6a1)
        for pk in full_62: g.step_game(pk)
        if (read_save_stars_bytes(sj)[3] & 0x48) == 0x48 and sj.level == 6 and sj.area == 1:
            ef = len(full_62) - 2544
            return ef, full_62, f"mc_b{len(bulk_p)}_w{len(hit_seq)}_ef{ef:+d}"
        print(f"    [v62_mc] course failed: L{sj.level}A{sj.area} jrb={hex(read_save_stars_bytes(sj)[3])} stars={sj.stars} coins={sj.coins}", flush=True)
        return None

    def run_jrb_sibling(sn_start: bytes, info_v: Dict[str, Any], w_as: int = 0) -> Optional[Tuple[List[jp_core.GamePad], bytes]]:
        load_snapshot(g, sn_start)
        if w_as == 0:
            ok_s, _, ps, _ = splice_3f_visit(g, sj, sn_start, info_v, match_ttc_speed=False, wait_step=1, max_wait=20, trim_to_landing=True)
            if not ok_s: return None
            load_snapshot(g, sn_start)
            for pk in ps: g.step_game(pk)
            return ps, save_snapshot(g)
        return None

    # Walk from L6A1 [-1024, -50, 717] -> V061 (verified 582f walk via right stairs + 3* door dialog dismiss -> L12A2!)
    sn_lob = save_snapshot(g)
    def walk_lob_to_jrb_as(sn_in: bytes, w_lob: int) -> Optional[Tuple[List[jp_core.GamePad], bytes]]:
        load_snapshot(g, sn_in)
        ps = [jp_core.NEUTRAL_PAD] * w_lob
        for pk in ps: g.step_game(pk)
        wps_jrb = [
            (0.0, 440.0, 200.0), (500.0, 320.0, 180.0), (850.0, 120.0, 160.0),
            (920.0, -229.0, 100.0), (1350.0, -229.0, 160.0), (2600.0, -380.0, 250.0),
            (4500.0, -430.0, 160.0), (4850.0, -430.0, 80.0),
        ]
        wj = 0
        for k in range(650):
            if sj.level == 12 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
                    g.step_game(jp_core.NEUTRAL_PAD); ps.append(jp_core.NEUTRAL_PAD)
                return ps, save_snapshot(g)
            if sj.level == 12 or (sj.action & 0xFFFF) in (0x1300, 0x1320, 0x1321, 0x132f):
                p = jp_core.NEUTRAL_PAD
            elif (sj.action & 0xFFFF) in (0x1302, 0x1303, 0x1305, 0x1307, 0x1327):
                p = jp_core.GamePad(jp_core.A_BTN if (k % 2 == 0) else 0, 0, 0)
            else:
                tx, tz, rad = wps_jrb[wj]
                if wj < len(wps_jrb) - 1 and math.hypot(tx - sj.pos[0], tz - sj.pos[2]) < rad:
                    wj += 1; tx, tz, rad = wps_jrb[wj]
                btn = jp_core.A_BTN if ((wj in (1, 2) and sj.pos[1] < 190.0 and k % 16 < 4) or (wj >= 6 and k % 16 < 5)) else 0
                p = steer_to(sj, tx, tz, btn)
            g.step_game(p); ps.append(p)
        return None

    print("\n=== JRB SEARCH (w_lob in 0..20 + Orders A/B/C -> Universal L6A1 Beam -> #327 V062 +11f + V063 +0f) ===", flush=True)
    # Scan w_lob in 0..20 x Orders A/B/C to pick the smallest rem_start in [1500..20000], then beam-solve exact 0x4d55!
    jrb_cands: List[Tuple[int, int, str, bytes, List[Tuple[str, str, List[jp_core.GamePad]]], List[str]]] = []
    for w_lob in range(0, 20, 1):
        rw = walk_lob_to_jrb_as(sn_lob, w_lob)
        if rw is None: continue
        p_wlob, sn_as61 = rw
        load_snapshot(g, sn_as61)
        g.step_game(_A)
        n_w61 = 0
        for _ in range(40):
            if sj.level == 12 and sj.area == 1 and sj.action == 0x1924: break
            g.step_game(_N); n_w61 += 1
        load_snapshot(g, sn_as61)
        ap61 = [_A] + [_N] * max(0, n_w61 - 1) + [jp_core.GamePad(0x2, 0, 0)]
        for pk in ap61: g.step_game(pk)
        p61_done = None
        c61 = list(p_wlob) + list(ap61)
        for pk in i61["slice"][i61["ce_idx"]:] + [_N] * 10:
            g.step_game(pk); c61.append(pk)
            if sj.level == 6 and sj.area == 1 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and star_mask_superset(read_save_stars_bytes(sj), i61["delta_mask"]):
                p61_done = c61; break
        if p61_done is None: continue
        sn61 = save_snapshot(g)

        rem_a = measure_v62_rem(sn61)
        if rem_a is not None and 1200 <= rem_a <= 22000:
            jrb_cands.append((w_lob + rem_a // 75, rem_a, "A_61_62_63_64_65", sn61, [("V061_JRB_S1", f"wlob{w_lob}", p61_done)], ["V063", "V064", "V065"]))
        if w_lob <= 6:
            r64 = run_jrb_sibling(sn61, i64, 0)
            if r64 is not None:
                p64, sn64 = r64
                rem_b = measure_v62_rem(sn64)
                if rem_b is not None and 1200 <= rem_b <= 22000:
                    jrb_cands.append((w_lob + rem_b // 75, rem_b, "B_61_64_62_63_65", sn64, [("V061_JRB_S1", f"wlob{w_lob}", p61_done), ("V064_JRB_S3", "chain_-46f", p64)], ["V063", "V065"]))
            r65 = run_jrb_sibling(sn61, i65, 0)
            if r65 is not None:
                p65, sn65 = r65
                rem_c = measure_v62_rem(sn65)
                if rem_c is not None and 1200 <= rem_c <= 22000:
                    jrb_cands.append((w_lob + rem_c // 75, rem_c, "C_61_65_62_63_64", sn65, [("V061_JRB_S1", f"wlob{w_lob}", p61_done), ("V065_JRB_S5", "chain_-105f", p65)], ["V063", "V064"]))
        if len(jrb_cands) >= 6 and min(x[0] for x in jrb_cands) <= 55:
            break

    jrb_cands.sort(key=lambda x: x[0])
    seen_jc = set(); uniq_jc = []
    for item in jrb_cands:
        key = (item[2], int(item[1]))
        if key not in seen_jc:
            seen_jc.add(key); uniq_jc.append(item)
    print(f"  [JRB] Found {len(uniq_jc)} unique beam candidates; best 4: {[(int(x[0]), int(x[1]), x[2]) for x in uniq_jc[:4]]}", flush=True)
    jrb_winner = None
    for est_f, rem_s, ord_tag, sn_pre62, pre_segs, post_names in uniq_jc[:8]:
        hit62 = dial_v62_beam(sn_pre62)
        if hit62 is not None:
            ef62, p62, tag62 = hit62
            print(f"  *** JRB BEAM HIT ({ord_tag})! rem_start={rem_s} v62={tag62} ***", flush=True)
            jrb_winner = (ef62, ord_tag, pre_segs + [("V062_JRB_100c", tag62, p62)], post_names)
            break

    assert jrb_winner is not None, "No JRB V062 exact 0x4d55 hit found!"
    cost_jrb, ord_tag, pre_v62_segs, post_v62_names = jrb_winner
    print(f"\n*** CHOSEN JRB ORDER: {ord_tag} (extra={cost_jrb}f!) ***", flush=True)

    load_snapshot(g, sn_lob)
    for seg_name, seg_mode, seg_pads in pre_v62_segs:
        for pk in seg_pads: g.step_game(pk)
        log_seg(seg_name, seg_mode, seg_pads)

    def run_jrb_act1_visit(seg_name: str, info_v: Dict[str, Any], pre_btn: int):
        """Enter JRB Act 1 from JRB room exit (camera-invariant!) with exact C_LEFT/C_RIGHT on frame ce-1!"""
        as_init_off = jp_core.JP["sInitSelectedActNum"]
        ps = dismiss_to_idle(g, sj)
        hit_as = False
        for k in range(180):
            if sj.level == 12 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                hit_as = True; break
            if sj.level == 12 or (sj.action & 0xFFFF) == 0x1300:
                p = _N
            else:
                btn = jp_core.A_BTN if (sj.pos[0] > 4100.0 and k % 16 < 5) else 0
                p = steer_to(sj, 4850.0, -430.0, btn)
            g.step_game(p); ps.append(p)
        assert hit_as, f"{seg_name} failed to reach L12A2!"
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
            g.step_game(_N); ps.append(_N)
        init_a = int(jp_core.read_i8(sj.base, as_init_off))
        if init_a < 1 or init_a > 6: init_a = 1
        for _ in range(init_a - 1):
            p_l = jp_core.GamePad(0, -127, 0)
            g.step_game(p_l); ps.append(p_l)
            for _ in range(4):
                g.step_game(_N); ps.append(_N)
        sn_as = save_snapshot(g)
        g.step_game(_A); n_w = 0
        for _ in range(40):
            if sj.level == 12 and sj.area == 1 and sj.action == 0x1924: break
            g.step_game(_N); n_w += 1
        load_snapshot(g, sn_as)
        ap = [_A] + [_N] * max(0, n_w - 1) + [jp_core.GamePad(pre_btn, 0, 0)]
        for pk in ap: g.step_game(pk)
        ps.extend(ap)
        sn_ce = save_snapshot(g)
        ok_v = False; p_done: List[jp_core.GamePad] = []
        for off_c in (0, 1, -1):
            load_snapshot(g, sn_ce)
            c_p = list(ps)
            for pk in info_v["slice"][max(0, (info_v["ce_idx"] or 0) + off_c):] + [_N] * 10:
                g.step_game(pk); c_p.append(pk)
                if sj.level == 6 and sj.area == 1 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and star_mask_superset(read_save_stars_bytes(sj), info_v["delta_mask"]):
                    ok_v = True; p_done = c_p; break
            if ok_v: break
        assert ok_v, f"{seg_name} failed! end L{sj.level}A{sj.area} jrb={hex(read_save_stars_bytes(sj)[3])} act={hex(sj.action)}"
        log_seg(seg_name, f"act1_c{pre_btn}", p_done)

    for nm in post_v62_names:
        if nm == "V063":
            sn_pre63 = save_snapshot(g)
            p63_ok = None
            for off63 in (0, 1, -1, 2, -2):
                load_snapshot(g, sn_pre63)
                sl63 = ([jp_core.NEUTRAL_PAD] * off63 + v63_pads) if off63 >= 0 else v63_pads[-off63:]
                for pk in sl63: g.step_game(pk)
                if (read_save_stars_bytes(sj)[3] & 0x02) == 0x02 and sj.level == 6 and sj.area == 1:
                    p63_ok = sl63; break
            assert p63_ok is not None, "V063 chain failed!"
            log_seg("V063_JRB_S2", "chained_+0f", p63_ok)
        elif nm == "V064":
            run_jrb_act1_visit("V064_JRB_S3", i64, 0x2)
        elif nm == "V065":
            run_jrb_act1_visit("V065_JRB_S5", i65, 0x1)

    # 11. Save to tmp & STRICT INDEPENDENT CONTINUOUS FRAME-0 JP WASM VERIFICATION before replacing!
    out_m64 = os.path.join(OUT_DIR, "fast_basement_jrb_onpace.m64")
    tmp_m64 = os.path.join(OUT_DIR, "fast_basement_jrb_onpace.tmp.m64")
    jp_core.save_m64(tmp_m64, hdr, compiled)
    fix_jp_m64_header(tmp_m64)

    hdr_v, pads_v = jp_core.load_m64(tmp_m64)
    crc_v, cc_v = struct.unpack_from("<IH", hdr_v, 0xE4)
    gv = gen_jp.create_game()
    sv = jp_core.FastState(gv, jp_core.JP)
    for pk in pads_v:
        gv.step_game(pk)
    mv = read_save_stars_bytes(sv)

    block_dur = len(pads_v) - v040_end_f
    us_block_dur = 28061  # US 7310M V041..V065 span (54,771 -> 82,832)
    chain_block_dur = len(ch65) - ch_lens[40]  # 45,224f
    passed_f0 = (
        crc_v == 0x4EAA3D0E
        and cc_v == 0x004A
        and int(sv.stars) == 72
        and mv[5] == 0x7F  # BBH 7/7
        and mv[6] == 0x7F  # HMC 7/7
        and mv[7] == 0x7F  # LLL 7/7
        and mv[8] == 0x7F  # SSL 7/7
        and mv[3] == 0x5F  # JRB 6/7 (S1,S2,S3,S4,S5,100c)
        and int(sv.level) == 6
        and int(sv.area) == 1
        and (not sv.busy() or sv.action in (0x1926, 0x192b, 0x192d))
        and not sv.in_save_menu()
    )

    rep = {
        "out_m64": out_m64,
        "passed_frame0": passed_f0,
        "header_crc": hex(crc_v),
        "header_country": hex(cc_v),
        "m1_anchor": "runs/jp120_pass2/m1_33star_v27s3.m64",
        "total_frames": len(pads_v),
        "v040_end_frame": v040_end_f,
        "v041_v065_block_frames": block_dur,
        "us_v041_v065_frames": us_block_dur,
        "v041_v065_delta_vs_us": block_dur - us_block_dur,
        "chain_v041_v065_frames": chain_block_dur,
        "saved_vs_chain_block_frames": chain_block_dur - block_dur,
        "saved_vs_chain_v065_total": len(ch65) - len(pads_v),
        "stars": int(sv.stars),
        "bbh_mask": f"0x{mv[5]:02x}",
        "hmc_mask": f"0x{mv[6]:02x}",
        "lll_mask": f"0x{mv[7]:02x}",
        "ssl_mask": f"0x{mv[8]:02x}",
        "jrb_mask": f"0x{mv[3]:02x}",
        "end_state": {
            "lv": int(sv.level), "ar": int(sv.area),
            "act": f"0x{sv.action:x}", "at": int(sv.action_timer),
            "pos": [round(x, 1) for x in sv.pos], "rng": f"0x{sv.rng:04x}",
        },
        "elapsed_s": round(time.time() - t0, 1),
        "segments": logs,
    }
    rep_path = os.path.join(OUT_DIR, "fast_basement_jrb_onpace_report.json")
    if not passed_f0:
        os.remove(tmp_m64)
        raise RuntimeError("Frame-0 verification FAILED!")
    prev_total = None
    if os.path.exists(rep_path):
        try:
            prev_total = int(json.load(open(rep_path)).get("total_frames", 9999999))
        except Exception:
            prev_total = None
    if prev_total is None or len(pads_v) <= prev_total:
        os.replace(tmp_m64, out_m64)
        json.dump(rep, open(rep_path, "w"), indent=2)
    else:
        os.remove(tmp_m64)
        print(f"  [KEEP PREVIOUS] new {len(pads_v)}f > prev {prev_total}f — kept verified {prev_total}f file!", flush=True)
    print("\n================ FINAL FRAME-0 VERIFIED BASEMENT + JRB ON-PACE ================", flush=True)
    print(f"  Frame-0 Verified : {passed_f0} | crc={hex(crc_v)} cc={hex(cc_v)}", flush=True)
    print(f"  Total V000..V065 : {len(pads_v):,}f (chain/v065={len(ch65):,}f -> SAVED {len(ch65)-len(pads_v):,}f!!)", flush=True)
    print(f"  V041..V065 Block : {block_dur:,}f vs US {us_block_dur:,}f (delta = {block_dur - us_block_dur:+d}f!!) | saved vs chain = {chain_block_dur - block_dur:,}f", flush=True)
    print(f"  Stars & Masks    : {sv.stars}* | BBH={rep['bbh_mask']} HMC={rep['hmc_mask']} LLL={rep['lll_mask']} SSL={rep['ssl_mask']} JRB={rep['jrb_mask']}", flush=True)
    print(f"  End State        : L{sv.level}A{sv.area} act=0x{sv.action:x} at={sv.action_timer} rng=0x{sv.rng:04x}", flush=True)
    print(f"  Report Saved     : {rep_path}", flush=True)


if __name__ == "__main__":
    main()
