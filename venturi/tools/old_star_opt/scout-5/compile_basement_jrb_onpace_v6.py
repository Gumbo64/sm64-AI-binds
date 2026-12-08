#!/usr/bin/env python3
"""
Compile Frame-0 Verified On-Pace Basement + JRB v3 (`V000..V065` -> `72*`)!

Anchored on `#391` `runs/jp120_pass2/m1_to_v040_fast.m64` (`57,069f`, `-738f` vs v2!).
Uses globally optimal F1 topology (ZERO water burn on V041, ZERO water burn on V057,
ZERO 50* cutscene on V052, V047->LLL->Lobby single-Pause exit, V064+V065 before V062 -> ~3..25f JRB dial!):
  1. m1_to_v040_fast (`57,069f`, `44*`, `sf=4`, `rng=0x35aa`).
  2. bsmt_hmc_to_lll + V048 -> V049..V052 (`49*`, NO 50* cutscene!) -> V053 (`49*->51*`, `lll=0x7f`).
  3. bsmt_lll_to_hmc + V042 (`Act 1`, Room 6 != 4, `sf=4`, `52*`) -> V041 (`0x6c64`, ZERO water burn!, `54*`, exits `0x20e3`).
  4. bsmt_hmc_to_ssl + V054 (`55*`) -> V059 (slot-matched) -> V057 (`0x01af`, ZERO water detour!, `58*`, exits `0x6bce`) -> V055/56/58 (`ssl=0x7f`, `61*`).
  5. SSL->HMC + V045 (`sf:4->0`) -> V043 -> V044 -> V046 (`hmc=0x7f`, `65*`) -> V047 MIPS2 (`66*`).
  6. V047 -> LLL -> Lobby (single Pause `sf:0->4` + Exit Course -> 1f before `L6A1`).
  7. JRB (`66*->72*`): V064 (`179f` Lobby BLJ Act 1, `867f`!) -> V065 (`612f`) -> V062 (`0x4d55`, ~3..25f dial!) -> V063 (`k=295 C-LEFT` aligned) -> V061 (Act 1) -> `72*`, `L6A1`, `sf=4`!

Outputs (leaving v1 and v2 untouched!):
  - `runs/old_star_opt/scout-5/exact_rng_packages/fast_basement_jrb_onpace_v6.m64`
  - `runs/old_star_opt/scout-5/exact_rng_packages/fast_basement_jrb_onpace_v6_report.json`
"""
from __future__ import annotations

import heapq
import json
import os
import random
import struct
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
sys.path.insert(0, os.path.join(ROOT, "tools/old_star_opt/scout-5"))
sys.path.insert(0, os.path.join(ROOT, "runs/old_star_opt/scout-5/exact_rng_packages"))

import jp_core
from compile_basement_jrb_onpace import (
    AS_TMR_OFF,
    CHAIN,
    OUT_DIR,
    PASS2_DIR,
    bytes_to_pads,
    dial_exact_0x6c64_and_run_v041_any_hmc,
    dismiss_to_idle,
    do_gp,
    fix_jp_m64_header,
    get_gt,
    jump_balcony_into_hmc_pool,
    load_snapshot,
    read_save_stars_bytes,
    rng_dist,
    save_snapshot,
    select_act_and_enter,
    splice_3f_visit,
    split_visit_segments,
    star_mask_superset,
    steer_to,
)
from compile_basement_jrb_onpace_v2 import (
    AS_INIT_OFF,
    SF_OFF,
    _A,
    _DN,
    _LT,
    _N,
    _RT,
    _ST,
    _UP,
    _Z,
    pause_toggle_sf_pads,
    press_a_to_enter,
    run_course_with_pause_sf,
    run_hmc_single_from_pool_exit,
)

_B = jp_core.GamePad(jp_core.B_BTN, 0, 0)
HUB_TEX = os.path.join(ROOT, "runs/hub_matrix/tas120-explorer")


def walk_waypoints_to_level(
    g, sj: jp_core.FastState, waypoints: List[Tuple[float, float, float, bool]], target_lv: int, max_f: int = 900,
    lj_x: Optional[float] = None, lj2_x: Optional[float] = None,
) -> Optional[List[jp_core.GamePad]]:
    """Camera-invariant waypoint runner in L6A3 (works from any sf=0/4 or exit animation!)."""
    ps = dismiss_to_idle(g, sj)
    wi = 0
    last_k = None
    lj_st = 0
    lj2_st = 0
    for k in range(max_f):
        if sj.level == target_lv and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
            while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
                g.step_game(_N); ps.append(_N)
            return ps
        if sj.level == target_lv or (sj.action & 0xFFFF) in (0x1300, 0x1320, 0x1321):
            p = _N
        else:
            tx, tz, rad, allow_j = waypoints[wi]
            dx, dz = tx - sj.pos[0], tz - sj.pos[2]
            if (dx * dx + dz * dz) ** 0.5 < rad and wi + 1 < len(waypoints):
                wi += 1
                if wi == len(waypoints) - 1:
                    last_k = k
                tx, tz, rad, allow_j = waypoints[wi]
            if wi == len(waypoints) - 1 and last_k is not None:
                btn = jp_core.A_BTN if (6 <= ((k - last_k) % 30) < 20) else 0
            elif lj_x is not None and lj_st == 0 and wi >= 5 and sj.pos[0] < lj_x:
                btn = jp_core.Z_TRIG; lj_st = 1
            elif lj_st == 1:
                btn = jp_core.Z_TRIG | jp_core.A_BTN; lj_st = 2
            elif lj2_x is not None and lj2_st == 0 and sj.pos[0] < lj2_x and sj.action == 0x04000440:
                btn = jp_core.Z_TRIG; lj2_st = 1
            elif lj2_st == 1:
                btn = jp_core.Z_TRIG | jp_core.A_BTN; lj2_st = 2
            elif allow_j and sj.pos[0] < -450.0 and sj.pos[1] < -1185.0 and (k % 14 < 4):
                btn = jp_core.A_BTN
            else:
                btn = 0
            p = steer_to(sj, tx, tz, btn)
        g.step_game(p)
        ps.append(p)
    return None


def enter_course_from_edge(
    g, sj: jp_core.FastState, sn_start: bytes, edge_pads: List[jp_core.GamePad],
    target_lv: int, want_act: int, k_idle: int = 0,
    fallback_wps: Optional[List[Tuple[float, float, float]]] = None,
    offsets=(0, 1, -1, 2, -2, 3, -3, 4, -4),
    lj_x: Optional[float] = None,
    lj2_x: Optional[float] = None,
) -> Optional[Tuple[List[jp_core.GamePad], bytes]]:
    """Replay a pre-recorded hub_matrix edge (direct or from ACT_IDLE k_idle, with waypoint fallback) up to L{target_lv}A2."""
    ps_hit = None
    for off in offsets:
        load_snapshot(g, sn_start)
        sl = ([_N] * off + edge_pads) if off >= 0 else edge_pads[-off:]
        ps: List[jp_core.GamePad] = []
        hit_as = False
        for pk in sl:
            g.step_game(pk)
            ps.append(pk)
            if sj.level == target_lv and sj.area == 2 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
                hit_as = True
                break
        if hit_as:
            ps_hit = ps
            break
    if ps_hit is None and k_idle > 0:
        for d_k in (0, 1, -1, 2, -2, 3, -3):
            load_snapshot(g, sn_start)
            ps = dismiss_to_idle(g, sj)
            hit_as = False
            for pk in edge_pads[max(0, k_idle + d_k) :] + [_N] * 25:
                g.step_game(pk)
                ps.append(pk)
                if sj.level == target_lv and sj.area == 2 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
                    hit_as = True
                    break
            if hit_as:
                ps_hit = ps
                break
    if ps_hit is None and fallback_wps is not None:
        load_snapshot(g, sn_start)
        ps_hit = walk_waypoints_to_level(g, sj, fallback_wps, target_lv, lj_x=lj_x, lj2_x=lj2_x)
    if ps_hit is None:
        return None
    ia = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
    if ia < 1 or ia > 6:
        ia = 1
    delta = want_act - ia
    if delta != 0:
        bdir = _RT if delta > 0 else _LT
        for _ in range(abs(delta)):
            g.step_game(bdir)
            ps_hit.append(bdir)
            for _ in range(12):
                g.step_game(_N)
                ps_hit.append(_N)
    return ps_hit, save_snapshot(g)


def main() -> None:
    t0 = time.time()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)

    # 1. Boot `#391` m1_to_v040_fast.m64 (57,069f, 44*, L6A3, sf=4, rng=0x35aa)!
    anchor_path = os.path.join(ROOT, "runs/jp120_pass2/m1_to_v040_fast.m64")
    hdr, pads_v40 = jp_core.load_m64(anchor_path)
    v040_end_f = len(pads_v40)
    compiled: List[jp_core.GamePad] = list(pads_v40)
    for pk in compiled:
        g.step_game(pk)
    assert sj.stars == 44 and sj.level == 6 and sj.area == 3 and jp_core.read_u16(sj.base, SF_OFF) == 4
    print(f"[BOOT] m1_to_v040_fast Anchor: {v040_end_f:,}f stars={sj.stars} L{sj.level}A{sj.area} rng=0x{sj.rng:04x} sf=4", flush=True)

    logs: List[Dict[str, Any]] = [{
        "segment": "V000..V040_ANCHOR", "mode": "m1_to_v040_fast_-738f", "dur_f": v040_end_f,
        "cum_frames": v040_end_f, "stars": int(sj.stars),
        "hmc": "0x00", "lll": "0x00", "ssl": "0x00", "jrb": "0x00", "sf": 4, "rng": f"0x{sj.rng:04x}",
    }]

    def log_seg(name: str, mode: str, pads: List[jp_core.GamePad]) -> None:
        compiled.extend(pads)
        sb = read_save_stars_bytes(sj)
        sf_now = int(jp_core.read_u16(sj.base, SF_OFF))
        logs.append({
            "segment": name, "mode": mode, "dur_f": len(pads), "cum_frames": len(compiled),
            "stars": int(sj.stars), "hmc": f"0x{sb[6]:02x}", "lll": f"0x{sb[7]:02x}",
            "ssl": f"0x{sb[8]:02x}", "jrb": f"0x{sb[3]:02x}", "sf": sf_now, "rng": f"0x{sj.rng:04x}",
        })
        print(
            f"  [OK] {name:20s} ({mode:24s}) dur={len(pads):4d}f cum={len(compiled):6d}f "
            f"stars={sj.stars:2d} hmc=0x{sb[6]:02x} lll=0x{sb[7]:02x} ssl=0x{sb[8]:02x} jrb=0x{sb[3]:02x} sf={sf_now} rng=0x{sj.rng:04x}",
            flush=True,
        )

    # Load reference assets
    ch_lens: Dict[int, int] = {}
    for vn in range(40, 66):
        cp = os.path.join(CHAIN, f"v{vn:03d}.m64")
        if os.path.exists(cp):
            _, pp = jp_core.load_m64(cp)
            ch_lens[vn] = len(pp)
    _, ch46 = jp_core.load_m64(os.path.join(CHAIN, "v046.m64"))
    _, ch47 = jp_core.load_m64(os.path.join(CHAIN, "v047.m64"))
    _, ch48 = jp_core.load_m64(os.path.join(CHAIN, "v048.m64"))
    _, ch53 = jp_core.load_m64(os.path.join(CHAIN, "v053.m64"))
    _, ch54 = jp_core.load_m64(os.path.join(CHAIN, "v054.m64"))
    _, ch60 = jp_core.load_m64(os.path.join(CHAIN, "v060.m64"))
    _, ch61 = jp_core.load_m64(os.path.join(CHAIN, "v061.m64"))
    _, ch63 = jp_core.load_m64(os.path.join(CHAIN, "v063.m64"))
    _, ch64 = jp_core.load_m64(os.path.join(CHAIN, "v064.m64"))
    _, ch65 = jp_core.load_m64(os.path.join(CHAIN, "v065.m64"))
    _, pads42 = jp_core.load_m64(os.path.join(CHAIN, "v042.m64"))
    _, pads_v1 = jp_core.load_m64(os.path.join(OUT_DIR, "fast_basement_jrb_onpace.m64"))
    _, hmc_blk = jp_core.load_m64(os.path.join(PASS2_DIR, "hmc_v041_v046_all7_block.m64"))
    _, sh_full = jp_core.load_m64(os.path.join(ROOT, "runs/hub_matrix/scout-3/basement_ssl_to_hmc.m64"))
    sh_edge = sh_full[-531:]
    _, e_hmc_lll = jp_core.load_m64(os.path.join(HUB_TEX, "bsmt_hmc_to_lll.m64"))
    e_hmc_lll = list(e_hmc_lll[89416:])
    _, e_lll_hmc = jp_core.load_m64(os.path.join(HUB_TEX, "bsmt_lll_to_hmc.m64"))
    e_lll_hmc = list(e_lll_hmc[94371:])
    _, e_hmc_ssl = jp_core.load_m64(os.path.join(HUB_TEX, "bsmt_hmc_to_ssl.m64"))
    e_hmc_ssl = list(e_hmc_ssl[89416:])

    snap_cache: Dict[int, bytes] = {}
    g_c = gen_jp.create_game()
    cur_c = 0
    for vn in sorted(ch_lens.keys()):
        if vn in (48, 49, 50, 51, 54, 55, 57, 63, 64):
            L = ch_lens[vn]
            for pk in ch65[cur_c:L]:
                g_c.step_game(pk)
            cur_c = L
            snap_cache[L] = save_snapshot(g_c)

    # 2. V042 (HMC:S1, 721f, 0f extra walk!, 44->45*, hmc=0x01, sf=4!) -> HMC->LLL + V048..V052 (50*, lll=0x2f!)
    p42_init: List[jp_core.GamePad] = []
    for pk in hmc_blk[79348:79635]:
        g.step_game(pk); p42_init.append(pk)
        if sj.level == 7 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
            break
    ok_a42, ap42 = select_act_and_enter(g, sj, 7, 1)
    assert ok_a42
    p42_init.extend(ap42)
    sn_v42_ce = save_snapshot(g)
    p42_full = None
    for off42 in (1, 0, -1, 2, -2, 3, -3):
        load_snapshot(g, sn_v42_ce)
        c42 = list(p42_init)
        for pk in hmc_blk[79668 + off42 : 80080]:
            g.step_game(pk); c42.append(pk)
            if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[6] & 0x01) and sj.action_timer >= 2:
                p42_full = c42; break
        if p42_full is not None:
            break
    assert p42_full is not None and jp_core.read_u16(sj.base, SF_OFF) == 4, "V042_HMC_S1 failed!"
    log_seg("V042_HMC_S1", "hmc_s1_direct_721f", p42_full)

    sn42 = save_snapshot(g)
    r_hl = enter_course_from_edge(
        g, sj, sn42, e_hmc_lll, 22, 1, k_idle=117,
        fallback_wps=[
            (3380.0, -2662.0, 120.0, False),
            (3380.0, -1650.0, 180.0, False),
            (2400.0, -1650.0, 200.0, False),
            (1530.0, -1780.0, 200.0, False),
            (1420.0, -2580.0, 160.0, False),
            (750.0, -2670.0, 220.0, False),
            (-200.0, -3200.0, 250.0, True),
            (-1382.0, -3450.0, 120.0, True),
            (-1382.0, -3702.0, 70.0, False),
            (-1367.0, -4020.0, 80.0, True),
        ],
        lj_x=720.0,
    )
    assert r_hl is not None, "HMC->LLL failed after V042!"
    p_hl_as, sn_as48 = r_hl
    p_lll48_ok = None
    for w48 in range(0, 16):
        load_snapshot(g, sn_as48)
        c_w = list(p_hl_as)
        for _ in range(w48):
            g.step_game(_N)
            c_w.append(_N)
        ok_a48, ap48 = press_a_to_enter(g, sj, 22)
        if not ok_a48:
            continue
        c_w.extend(ap48)
        sn_l22 = save_snapshot(g)
        for oc48 in (-1, 0, 1, -2, 2):
            load_snapshot(g, sn_l22)
            c48 = list(c_w)
            for pk in ch48[len(ch47) + 47 + oc48 :] + [_N] * 8:
                g.step_game(pk)
                c48.append(pk)
                if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[7] & 0x04) and sj.action_timer >= 2:
                    p_lll48_ok = c48
                    break
            if p_lll48_ok is not None:
                break
        if p_lll48_ok is not None:
            break
    assert p_lll48_ok is not None, "HMC->LLL+V048 failed!"
    log_seg("HMC->LLL+V048", "cam_inv_lll_sf4", p_lll48_ok)

    for vi in (49, 50, 51, 52):
        inf = split_visit_segments(gen_jp, os.path.join(CHAIN, f"v{vi:03d}.m64"), ch_lens[vi - 1], snap_cache=snap_cache)
        sn_vi = save_snapshot(g)
        ok_s, m_s, p_s, _ = splice_3f_visit(g, sj, sn_vi, inf, match_ttc_speed=False, wait_step=1, max_wait=24, trim_to_landing=True)
        if not ok_s:
            load_snapshot(g, sn_vi)
            ps = dismiss_to_idle(g, sj)
            hit_as = False
            for kw in range(210):
                if sj.level == 22 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                    hit_as = True
                    break
                p = _N if (sj.level == 22 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, -1382.0, -4600.0, jp_core.A_BTN if (kw % 16 < 5) else 0)
                g.step_game(p); ps.append(p)
            if hit_as:
                while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
                    g.step_game(_N); ps.append(_N)
                ok_a, ap = select_act_and_enter(g, sj, 22, inf["target_act"] or 2)
                if ok_a:
                    ps.extend(ap)
                    sn_ce = save_snapshot(g)
                    for oc in (0, 1, -1, 2, -2):
                        load_snapshot(g, sn_ce)
                        c_p = list(ps)
                        for pk in inf["slice"][max(0, (inf["ce_idx"] or 0) + oc) :] + [_N] * 10:
                            g.step_game(pk); c_p.append(pk)
                            if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and star_mask_superset(read_save_stars_bytes(sj), inf["delta_mask"]):
                                ok_s = True; m_s = f"ci_50*_oc{oc:+d}"; p_s = c_p; break
                        if ok_s: break
        assert ok_s, f"V{vi:03d} failed"
        log_seg(f"V{vi:03d}_LLL", m_s, p_s)
    assert read_save_stars_bytes(sj)[7] == 0x2F and sj.stars == 50 and jp_core.read_u16(sj.base, SF_OFF) == 4

    # 3. V053 (50*->52*, lll=0x7f, Room=0 != 4!) -> LLL->HMC_Balc (~280f!) -> dial_exact_0x6c64_and_run_v041_any_hmc (ZERO WATER BURN!)
    sn_after_52 = save_snapshot(g)
    v53_pkg = json.load(open(os.path.join(OUT_DIR, "v053_exact_rng_package.json")))
    v53_course = [jp_core.GamePad(*t) for t in v53_pkg["course_pads"]]
    p64_dir = os.path.join(ROOT, "runs/old_star_opt/scout-2/v041_phase64_trial")
    v41_manifest = json.load(open(os.path.join(p64_dir, "phase_tails_64.json")))
    v41_pref = bytes_to_pads(open(os.path.join(p64_dir, v41_manifest["shared_prefix_file"]), "rb").read())
    v41_tails = {cid: bytes_to_pads(open(os.path.join(p64_dir, info["file"]), "rb").read()) for cid, info in v41_manifest["class_summary"].items()}

    def walk_lll_to_hmc_balc(sn_53_ex: bytes) -> Optional[Tuple[List[jp_core.GamePad], bytes, int]]:
        hmc_wps = [(-1382.0, -3250.0, 200.0), (-200.0, -3150.0, 250.0), (750.0, -2670.0, 200.0), (1300.0, -2580.0, 120.0)]
        best_r = None
        for lj_thr in (-650.0, -600.0, -900.0, None):
            load_snapshot(g, sn_53_ex)
            p_l2h = dismiss_to_idle(g, sj)
            hwi = 0; lj_st = 0; ok_b = False
            for k in range(420):
                if 1150.0 <= sj.pos[0] <= 1440.0 and sj.pos[1] > -1100.0 and -2700.0 <= sj.pos[2] <= -2200.0:
                    ok_b = True
                    break
                if (sj.action & 0xFFFF) in (0x1300, 0x1320, 0x1321):
                    p = _N
                else:
                    tx, tz, rad = hmc_wps[hwi]
                    if hwi < len(hmc_wps) - 1 and ((tx - sj.pos[0]) ** 2 + (tz - sj.pos[2]) ** 2) ** 0.5 < rad:
                        hwi += 1; tx, tz, rad = hmc_wps[hwi]
                    if lj_thr is not None and lj_st == 0 and hwi >= 1 and sj.pos[0] > lj_thr:
                        btn = jp_core.Z_TRIG; lj_st = 1
                    elif lj_st == 1:
                        btn = jp_core.Z_TRIG | jp_core.A_BTN; lj_st = 2
                    elif hwi >= 2 and sj.pos[1] < -1120.0 and k % 14 < 4:
                        btn = jp_core.A_BTN
                    else:
                        btn = 0
                    p = steer_to(sj, tx, tz, btn)
                g.step_game(p); p_l2h.append(p)
            if not ok_b:
                continue
            sn_balc = save_snapshot(g)
            ok_jh, _ = jump_balcony_into_hmc_pool(g, sj)
            if not ok_jh:
                continue
            rem41 = int(rng_dist(sj.rng, 0x6C64))
            if best_r is None or ((rem41 % 4 == 0 and rem41 <= 1600) and not (best_r[2] % 4 == 0 and best_r[2] <= 1600)):
                best_r = (p_l2h, sn_balc, rem41)
            if rem41 % 4 == 0 and rem41 <= 400:
                return best_r
        return best_r

    load_snapshot(g, sn_after_52)
    v53_pre_idle = dismiss_to_idle(g, sj)
    sn_53_idle = save_snapshot(g)

    v53_cands: List[Tuple[str, int, List[jp_core.GamePad]]] = []
    SEED_T = int(os.environ.get('TA_SEED', '2026')); MULT_T = int(os.environ.get('TA_MULT', '1'))
    rnd53 = random.Random(SEED_T)
    ACTS53 = [_N, _RT, _LT, _UP, _DN, jp_core.GamePad(0, 90, 90), jp_core.GamePad(0, -90, 90), _A, _B, _Z]
    for ngp53 in range(0, 4):
        v53_cands.append((f"gp{ngp53}_direct", ngp53, []))
        for i_r in range((85 if ngp53 == 0 else 45) * MULT_T):
            L_r = rnd53.randint(2, 26)
            seq_r: List[jp_core.GamePad] = []
            while len(seq_r) < L_r:
                a_r = rnd53.choice(ACTS53)
                h_r = rnd53.randint(1, 3)
                seq_r.extend([a_r] * min(h_r, L_r - len(seq_r)))
            v53_cands.append((f"gp{ngp53}_mc{i_r}", ngp53, seq_r))

    seen_r53 = set()
    v53_balc_wins = []
    n_p53 = 0
    print("\n=== V053 (50*->52*, Room=0!) + LLL->HMC_Balc (~280f!) -> 0x6c64 SEARCH ===", flush=True)
    sn_53_gps: Dict[int, Tuple[bytes, List[jp_core.GamePad]]] = {}
    load_snapshot(g, sn_53_idle)
    gp_acc: List[jp_core.GamePad] = []
    for ngp53 in range(0, 6):
        sn_53_gps[ngp53] = (save_snapshot(g), list(gp_acc))
        gp_acc.extend(do_gp(g, sj))

    for ntag, ngp53, npads in v53_cands:
        sn_g0, gp_pre = sn_53_gps[ngp53]
        load_snapshot(g, sn_g0)
        p_ent = list(gp_pre) + list(npads)
        for pk in npads:
            g.step_game(pk)
        hit_as = False
        for k in range(210):
            if sj.level == 22 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                hit_as = True
                break
            p = _N if (sj.level == 22 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, -1382.0, -4600.0, jp_core.A_BTN if (k % 16 < 5) else 0)
            g.step_game(p)
            p_ent.append(p)
        if not hit_as:
            continue
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
            g.step_game(_N)
            p_ent.append(_N)
        sn_as53 = save_snapshot(g)
        ok_m, _ = press_a_to_enter(g, sj, 22)
        if not ok_m or sj.rng in seen_r53:
            continue
        r53_ce = sj.rng
        seen_r53.add(r53_ce)
        nw = (4 - (get_gt(sj) % 8)) % 8
        load_snapshot(g, sn_as53)
        ap53 = [_N] * nw
        for _ in range(nw):
            g.step_game(_N)
        ok_a, ent_a = press_a_to_enter(g, sj, 22)
        if not ok_a:
            continue
        c53: List[jp_core.GamePad] = []
        passed53 = False
        for pk in v53_course + [_N] * 12:
            g.step_game(pk)
            c53.append(pk)
            if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and read_save_stars_bytes(sj)[7] == 0x7F:
                passed53 = True
                break
        if not passed53:
            continue
        n_p53 += 1
        full53 = v53_pre_idle + p_ent + ap53 + ent_a + c53
        sn53 = save_snapshot(g)
        rb = walk_lll_to_hmc_balc(sn53)
        if rb is None:
            continue
        p_l2h, sn_balc, rem41 = rb
        print(f"  [V053+Balc PASS] {ntag}_gt{nw} v53={len(full53)}f balc={len(p_l2h)}f rem41={rem41:5d}t (mod4={rem41%4})", flush=True)
        if (rem41 % 4) == 0 and rem41 <= 1600:
            est = len(full53) + len(p_l2h) + (rem41 * 54) // 80
            v53_balc_wins.append((est, f"{ntag}_gt{nw}_r{r53_ce:04x}", full53, p_l2h, sn_balc, rem41))
            if len(v53_balc_wins) >= (4 if MULT_T == 1 else 1) and min(x[5] for x in v53_balc_wins) <= 400:
                break
    print(f"  [V053 search counts] seen_r53={len(seen_r53)} n_p53={n_p53} wins={len(v53_balc_wins)}", flush=True)
    assert v53_balc_wins, "No V053+Balc -> 0x6c64 candidate found!"
    v53_balc_wins.sort(key=lambda x: x[0])

    v41_done = None
    for est, tag53, full53, p_l2h, sn_balc, rem41 in v53_balc_wins[:6]:
        ok41_t, p41_t, m41_t = dial_exact_0x6c64_and_run_v041_any_hmc(
            g, sj, sn_balc, pads42, v41_pref, v41_tails, v41_manifest, want_cid="cls_01_late49_p1f"
        )
        if ok41_t:
            v41_done = (tag53, full53, p_l2h, p41_t, m41_t)
            break
    assert v41_done is not None, "V041 exact 0x6c64 dial failed on all V053+Balc candidates!"
    tag53_ch, full53_ch, p_l2h_ch, p41_ch, m41_ch = v41_done
    load_snapshot(g, sn_after_52)
    for pk in full53_ch:
        g.step_game(pk)
    log_seg("V053_LLL_100c", tag53_ch, full53_ch)
    for pk in p_l2h_ch:
        g.step_game(pk)
    log_seg("LLL->HMC_Balc", "fast_balc_sf4", p_l2h_ch)
    for pk in p41_ch:
        g.step_game(pk)
    assert (read_save_stars_bytes(sj)[6] & 0x43) == 0x43 and sj.stars == 54 and jp_core.read_u16(sj.base, SF_OFF) == 4
    log_seg("V041_HMC_100c", f"0x6c64_{m41_ch.get('tail_class', 'cls01')}", p41_ch)

    # 5. HMC -> SSL (bsmt_hmc_to_ssl 622f!) + V054 (55*) -> V059 (slot-matched!) -> V057 (0x01af, ZERO WATER!) -> V055/56/58 (ssl=0x7f, 61*)
    sn_after_41 = save_snapshot(g)
    i54 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v054.m64"), ch_lens[53], snap_cache=snap_cache)
    v54_crs = list(i54["slice"][i54["ce_idx"] :])
    r_hs = enter_course_from_edge(
        g, sj, sn_after_41, e_hmc_ssl, 8, 1, k_idle=117,
        fallback_wps=[
            (3380.0, -2662.0, 120.0, False),
            (3380.0, -1650.0, 180.0, False),
            (2400.0, -1650.0, 200.0, False),
            (1530.0, -1780.0, 200.0, False),
            (1420.0, -2580.0, 160.0, False),
            (750.0, -2670.0, 220.0, False),
            (-200.0, -3100.0, 250.0, False),
            (-1100.0, -3180.0, 240.0, False),
            (-2150.0, -2990.0, 240.0, False),
            (-3160.0, -2450.0, 220.0, False),
            (-3000.0, -1600.0, 200.0, False),
            (-2994.0, -800.0, 120.0, True),
        ],
        lj_x=720.0,
        lj2_x=-1200.0,
    )
    assert r_hs is not None, "bsmt_hmc_to_ssl failed from V041 exit!"
    p_hs_as, sn_as54 = r_hs
    p_hs54_ok = None
    for w54 in range(0, 6):
        load_snapshot(g, sn_as54)
        p_pre = list(p_hs_as) + [_N] * w54
        for _ in range(w54):
            g.step_game(_N)
        ok_a54, ap54 = press_a_to_enter(g, sj, 8)
        if not ok_a54:
            continue
        sn_ce54 = save_snapshot(g)
        for oc54 in (0, 1, -1, 2, -2):
            load_snapshot(g, sn_ce54)
            sl54 = v54_crs[oc54:] if oc54 >= 0 else ([_N] * (-oc54) + v54_crs)
            c54: List[jp_core.GamePad] = []
            for pk in sl54 + [_N] * 10:
                g.step_game(pk)
                c54.append(pk)
                if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[8] & 0x01) and sj.action_timer >= 2:
                    p_hs54_ok = p_pre + ap54 + c54
                    break
            if p_hs54_ok is not None:
                break
        if p_hs54_ok is not None:
            break
    assert p_hs54_ok is not None, "HMC->SSL+V054 failed!"
    load_snapshot(g, sn_after_41)
    for pk in p_hs54_ok:
        g.step_game(pk)
    log_seg("HMC->SSL+V054", "bsmt_hmc_ssl_622f", p_hs54_ok)

    # SSL 7/7 with exact V057 package (ZERO WATER DETOUR!)
    v57_pkg = json.load(open(os.path.join(ROOT, "runs/old_star_opt/scout-5/v057_exact_rng/v057_exact_rng_package.json")))
    v57_course = [jp_core.GamePad(*t) for t in v57_pkg["course_pads"]]
    v57_slots = {int(k): v for k, v in v57_pkg["dials_by_ticks"].items()}
    v57_req_rng = int(v57_pkg["target_l8a1_rng"], 16)
    v57_f_ins = int(v57_pkg["idle_wait_splice_frame"])

    i55 = split_visit_segments(gen_jp, os.path.join(ROOT, "runs/old_star_opt/scout-2/v055_opt.m64"), ch_lens[54], snap_cache=snap_cache)
    i56 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v056.m64"), ch_lens[55], snap_cache=snap_cache)
    i58 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v058.m64"), ch_lens[57], snap_cache=snap_cache)
    _, f59_pads = jp_core.load_m64(os.path.join(PASS2_DIR, "fast_v059_66star_ssl7.m64"))
    v59_course = list(f59_pads[94515 + 608 : 96515])

    ssl_specs = {
        "V055": ("V055_SSL_S5", "opt_-39f", 5, i55["slice"][i55["ce_idx"] :], 0x10),
        "V056": ("V056_SSL_S3", "chain", 3, i56["slice"][i56["ce_idx"] :], 0x04),
        "V058": ("V058_SSL_S2", "direct_572f", 2, i58["slice"][i58["ce_idx"] :], 0x02),
        "V059": ("V059_SSL_S4", "opt_-78f", 2, v59_course, 0x08),
    }

    def run_ssl_from_exit(seg_name: str, mode_lbl: str, target_act: int, crs_pads: List[jp_core.GamePad], bit_req: int, match_v57_slot: bool = False) -> None:
        sn_in = save_snapshot(g)
        pre_opts = [[]]
        if match_v57_slot:
            for d_p in (_UP, _DN, _RT, _LT):
                for h_p in (1, 2, 3, 4, 5, 6, 8, 10, 12):
                    pre_opts.append([d_p] * h_p + [_N] * 6)
            for h_p in (2, 4, 6):
                pre_opts.append([_A] + [_N] * (18 + h_p))
                pre_opts.append([_B] + [_N] * (10 + h_p))
                pre_opts.append([_Z] * h_p + [_N] * 6)
        best_res = None
        for pre_w in pre_opts:
            load_snapshot(g, sn_in)
            ps = dismiss_to_idle(g, sj)
            for pk in pre_w:
                g.step_game(pk)
                ps.append(pk)
            hit_as = False
            for k in range(180):
                if sj.level == 8 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                    hit_as = True
                    break
                p = _N if (sj.level == 8 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, -2920.0, -560.0, jp_core.A_BTN if (k % 16 < 5) else 0)
                g.step_game(p)
                ps.append(p)
            if not hit_as:
                continue
            while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
                g.step_game(_N)
                ps.append(_N)
            ia_s = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
            if ia_s < 1 or ia_s > 6:
                ia_s = 1
            d_s = target_act - ia_s
            bd_s = _RT if d_s > 0 else _LT
            for _ in range(abs(d_s)):
                g.step_game(bd_s); ps.append(bd_s)
                for _ in range(12):
                    g.step_game(_N); ps.append(_N)
            ok_a, ap = press_a_to_enter(g, sj, 8)
            if not ok_a:
                continue
            ps.extend(ap)
            sn_ce = save_snapshot(g)
            found = None
            for oc in (0, 1, -1, 2, -2):
                load_snapshot(g, sn_ce)
                sl = crs_pads[oc:] if oc >= 0 else ([_N] * (-oc) + crs_pads)
                c_p = list(ps)
                for pk in sl + [_N] * 10:
                    g.step_game(pk)
                    c_p.append(pk)
                    if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[8] & bit_req) == bit_req and sj.action_timer >= 2:
                        found = (c_p, int(rng_dist(sj.rng, v57_req_rng)))
                        break
                if found is not None:
                    break
            if found is None:
                continue
            c_p, rem_at2 = found
            if not match_v57_slot:
                best_res = (0, c_p)
                break
            # Check exact match with v57_slots + 80*ngp!
            if not pre_w:
                print(f"    [{seg_name} base] rem_at2={rem_at2}t (mod4={rem_at2%4})", flush=True)
            for ngp in range(0, 26):
                s_need = rem_at2 - 80 * ngp
                if s_need in v57_slots:
                    sc = len(c_p) + ngp * 52 + int(v57_slots[s_need].get("extra_frames", 0))
                    print(f"    [v57_slot_match {seg_name} pre={len(pre_w)}f] rem_at2={rem_at2} = slot {s_need} + {ngp} GPs!!", flush=True)
                    if best_res is None or sc < best_res[0]:
                        best_res = (sc, c_p)
                    break
            if best_res is not None and best_res[0] <= len(c_p) + 120:
                break
        assert best_res is not None, f"{seg_name} failed!"
        load_snapshot(g, sn_in)
        for pk in best_res[1]:
            g.step_game(pk)
        log_seg(seg_name, mode_lbl, best_res[1])

    # Dynamically dry-run candidate pre_V057 subsets to pick minimum non-wrapping rem_at2!
    rem57_now = int(rng_dist(sj.rng, v57_req_rng))
    print(f"  [SSL] after V054: rng=0x{sj.rng:04x} rem57_to_01af={rem57_now}t", flush=True)
    sn_after_54 = save_snapshot(g)
    all_ssl_keys = ["V055", "V056", "V058", "V059"]

    def dry_run_ssl_seq(seq_keys: List[str]) -> Optional[int]:
        load_snapshot(g, sn_after_54)
        for sk in seq_keys:
            _, _, tact, cpd, breq = ssl_specs[sk]
            ps = dismiss_to_idle(g, sj)
            hit_as = False
            for k in range(180):
                if sj.level == 8 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                    hit_as = True; break
                p = _N if (sj.level == 8 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, -2920.0, -560.0, jp_core.A_BTN if (k % 16 < 5) else 0)
                g.step_game(p)
            if not hit_as:
                return None
            while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
                g.step_game(_N)
            ia_s = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
            if ia_s < 1 or ia_s > 6: ia_s = 1
            d_s = tact - ia_s
            bd_s = _RT if d_s > 0 else _LT
            for _ in range(abs(d_s)):
                g.step_game(bd_s)
                for _ in range(12): g.step_game(_N)
            ok_a, _ = press_a_to_enter(g, sj, 8)
            if not ok_a:
                return None
            sn_ce = save_snapshot(g)
            ok_c = False
            for oc in (0, 1, -1, 2, -2):
                load_snapshot(g, sn_ce)
                sl = cpd[oc:] if oc >= 0 else ([_N] * (-oc) + cpd)
                for pk in sl + [_N] * 10:
                    g.step_game(pk)
                    if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[8] & breq) == breq and sj.action_timer >= 2:
                        ok_c = True; break
                if ok_c: break
            if not ok_c:
                return None
        return int(rng_dist(sj.rng, v57_req_rng))

    ssl_cands = []
    for seq_k in [["V059"], ["V056", "V058"], ["V058", "V056"], ["V058"], ["V056"]]:
        r_d = dry_run_ssl_seq(seq_k)
        print(f"    [SSL dry_run {seq_k}] rem_to_01af={r_d}t", flush=True)
        if r_d is not None and 100 <= r_d <= 2200:
            ssl_cands.append((r_d, seq_k))
    load_snapshot(g, sn_after_54)
    assert ssl_cands, "No non-wrapping pre_V057 subset found!"
    ssl_cands.sort(key=lambda x: x[0])
    pre_ssl = ssl_cands[0][1]
    post_ssl = [k for k in all_ssl_keys if k not in pre_ssl]
    print(f"  [SSL] CHOSEN pre_ssl={pre_ssl} (rem={ssl_cands[0][0]}t!) post_ssl={post_ssl}", flush=True)
    for idx_s, sk in enumerate(pre_ssl):
        snm, mlbl, tact, cpd, breq = ssl_specs[sk]
        run_ssl_from_exit(snm, mlbl, tact, cpd, breq, match_v57_slot=(idx_s == len(pre_ssl) - 1))

    # V057 exact package splice (ZERO WATER DETOUR!)
    sn_pre57 = save_snapshot(g)
    rem_at2 = int(rng_dist(sj.rng, v57_req_rng))
    v57_win = None
    for ngp57 in range(0, 26):
        s_need = rem_at2 - 80 * ngp57
        if s_need not in v57_slots:
            continue
        hp = [jp_core.GamePad(*t) for t in v57_slots[s_need]["hub_pads"]]
        load_snapshot(g, sn_pre57)
        pre_p = list(hp[:v57_f_ins])
        for pk in pre_p:
            g.step_game(pk)
        gp_p: List[jp_core.GamePad] = []
        for _ in range(ngp57):
            gp_p.extend(do_gp(g, sj))
        rest_hp = list(hp[v57_f_ins:])
        # Step rest_hp until L8A2 AS_TMR >= 11, align gt % 2, then press A -> 0x01af!
        ent_p: List[jp_core.GamePad] = []
        for pk in rest_hp:
            g.step_game(pk)
            ent_p.append(pk)
            if sj.level == 8 and sj.area == 1 and sj.action == 0x1924:
                break
        if sj.level == 8 and sj.area == 1 and sj.rng == 0x01AF:
            sn_ce57 = save_snapshot(g)
            for oc57 in (0, 1, -1):
                load_snapshot(g, sn_ce57)
                sl57 = v57_course[oc57:] if oc57 >= 0 else ([_N] * (-oc57) + v57_course)
                c57: List[jp_core.GamePad] = []
                for pk in sl57 + [_N] * 12:
                    g.step_game(pk)
                    c57.append(pk)
                    if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[8] & 0x60) == 0x60 and sj.action_timer >= 2:
                        v57_win = (pre_p + gp_p + ent_p + c57, f"pkg_slot{s_need}_gp{ngp57}")
                        break
                if v57_win is not None:
                    break
        if v57_win is not None:
            break
    # Fallback: align L8A2 gt parity explicitly if direct rest_hp missed gt parity
    if v57_win is None:
        for ngp57 in range(0, 26):
            s_need = rem_at2 - 80 * ngp57
            if s_need not in v57_slots:
                continue
            hp = [jp_core.GamePad(*t) for t in v57_slots[s_need]["hub_pads"]]
            load_snapshot(g, sn_pre57)
            pre_p = list(hp[:v57_f_ins])
            for pk in pre_p:
                g.step_game(pk)
            gp_p = []
            for _ in range(ngp57):
                gp_p.extend(do_gp(g, sj))
            ent_as = []
            for pk in hp[v57_f_ins:]:
                g.step_game(pk)
                ent_as.append(pk)
                if sj.level == 8 and sj.area == 2 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
                    break
            ia57 = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
            if ia57 < 1 or ia57 > 6:
                ia57 = 1
            d57 = 2 - ia57
            bd57 = _RT if d57 > 0 else _LT
            for _ in range(abs(d57)):
                g.step_game(bd57); ent_as.append(bd57)
                for _ in range(12):
                    g.step_game(_N); ent_as.append(_N)
            sn_as57 = save_snapshot(g)
            for w57 in range(0, 12):
                load_snapshot(g, sn_as57)
                wp = [_N] * w57
                for _ in range(w57):
                    g.step_game(_N)
                ok_a57, ap57 = press_a_to_enter(g, sj, 8)
                if not ok_a57 or sj.rng != 0x01AF:
                    continue
                sn_ce57 = save_snapshot(g)
                for oc57 in (0, 1, -1):
                    load_snapshot(g, sn_ce57)
                    sl57 = v57_course[oc57:] if oc57 >= 0 else ([_N] * (-oc57) + v57_course)
                    c57 = []
                    for pk in sl57 + [_N] * 12:
                        g.step_game(pk)
                        c57.append(pk)
                        if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[8] & 0x60) == 0x60 and sj.action_timer >= 2:
                            v57_win = (pre_p + gp_p + ent_as + wp + ap57 + c57, f"pkg_slot{s_need}_gp{ngp57}_w{w57}")
                            break
                    if v57_win is not None:
                        break
                if v57_win is not None:
                    break
            if v57_win is not None:
                break
    assert v57_win is not None, f"V057 exact package failed (rem_at2={rem_at2})!"
    load_snapshot(g, sn_pre57)
    for pk in v57_win[0]:
        g.step_game(pk)
    log_seg("V057_SSL_100c", v57_win[1], v57_win[0])

    for sk in post_ssl:
        snm, mlbl, tact, cpd, breq = ssl_specs[sk]
        run_ssl_from_exit(snm, mlbl, tact, cpd, breq)
    assert read_save_stars_bytes(sj)[8] == 0x7F and sj.stars == 61

    # 6. SSL -> HMC (sh_edge) + V045 (sf:4->0) -> V043 -> V044 -> V046 (hmc=0x7f, 65*) -> V047 MIPS2 (66*)!
    sn_ssl7 = save_snapshot(g)
    balc_p = None
    for offb in [18, -1, 19, 17, 20, 16, 21, 15, 0]:
        load_snapshot(g, sn_ssl7)
        tp = dismiss_to_idle(g, sj) if offb == -1 else [_N] * offb
        if offb >= 0:
            for _ in range(offb):
                g.step_game(_N)
        for pk in sh_edge[:372]:
            g.step_game(pk)
        if sj.level == 6 and sj.area == 3 and 1150.0 <= sj.pos[0] <= 1440.0 and sj.pos[1] > -1100.0:
            balc_p = tp + list(sh_edge[:372])
            break
    assert balc_p is not None, "SSL->HMC balcony failed"
    load_snapshot(g, sn_ssl7)
    for pk in balc_p:
        g.step_game(pk)

    ok_j43, jp43 = jump_balcony_into_hmc_pool(g, sj)
    assert ok_j43
    while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
        g.step_game(_N)
        jp43.append(_N)
    ia43 = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
    if ia43 < 1 or ia43 > 6:
        ia43 = 3
    sel43: List[jp_core.GamePad] = []
    for _ in range(abs(3 - ia43)):
        bd = _RT if (3 - ia43) > 0 else _LT
        g.step_game(bd); sel43.append(bd)
        for _ in range(12):
            g.step_game(_N); sel43.append(_N)
    sn_as43 = save_snapshot(g)
    v43_raw = list(hmc_blk[80382:80858])
    v43_crs = v43_raw[:244] + [_ST, _N, _DN, _N, _DN, _N, _RT, _N, _ST] + v43_raw[249:]
    p43_tail = None
    for w_gt43 in (0, 1, 2, 3):
        load_snapshot(g, sn_as43)
        wp43 = [_N] * w_gt43
        for _ in range(w_gt43):
            g.step_game(_N)
        ok_a43, ap43 = press_a_to_enter(g, sj, 7)
        if not ok_a43:
            continue
        sn_ce43 = save_snapshot(g)
        for oc43 in (0, 1, -1, 2, -2):
            load_snapshot(g, sn_ce43)
            sl43 = v43_crs[oc43:] if oc43 >= 0 else ([_N] * (-oc43) + v43_crs)
            c43: List[jp_core.GamePad] = []
            for pk in sl43 + [_N] * 12:
                g.step_game(pk); c43.append(pk)
                if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[6] & 0x04) == 0x04 and sj.action_timer >= 2 and jp_core.read_u16(sj.base, SF_OFF) == 0:
                    p43_tail = wp43 + ap43 + c43
                    break
            if p43_tail is not None:
                break
        if p43_tail is not None:
            break
    assert p43_tail is not None and jp_core.read_u16(sj.base, SF_OFF) == 0, "V043 (native sf:4->0) failed!"
    log_seg("SSL->HMC+V043", "balc_native_sf4->0", balc_p + jp43 + sel43 + p43_tail)

    hmc_pool_hub = list(hmc_blk[80855:81078]) + [_N] * 40
    for nm, act_n, crs_s, bit_r in [
        ("V044_HMC_S4", 4, list(hmc_blk[81122:81590]), 0x08),
        ("V045_HMC_S5", 5, list(hmc_blk[81854:82321]), 0x10),
        ("V046_HMC_S6", 6, list(hmc_blk[82615:83082]), 0x20),
    ]:
        sn_h = save_snapshot(g)
        ok_h, ph = run_hmc_single_from_pool_exit(g, sj, sn_h, hmc_pool_hub, act_n, crs_s, bit_r)
        assert ok_h, f"{nm} failed!"
        load_snapshot(g, sn_h)
        for pk in ph:
            g.step_game(pk)
        log_seg(nm, f"hmc_act{act_n}_sf0", ph)
    assert read_save_stars_bytes(sj)[6] == 0x7F and sj.stars == 65

    # V047 MIPS2 verbatim from V046 exit (`816f`, `65 -> 66*`)!
    sn_46 = save_snapshot(g)
    v47_sl = list(ch47[len(ch46) :])
    p47_done = None
    for off47 in (0, 1, -1, 2, -2, 3, -3):
        load_snapshot(g, sn_46)
        sl47 = ([_N] * off47 + v47_sl) if off47 >= 0 else v47_sl[-off47:]
        c47: List[jp_core.GamePad] = []
        for pk in sl47:
            g.step_game(pk)
            c47.append(pk)
            if (read_save_stars_bytes(sj)[0] & 0x10) and sj.level == 6 and sj.area == 3 and not sj.in_save_menu() and (sj.action & 0x00001000) == 0 and sj.action != 0x00000000:
                p47_done = c47
                break
        if p47_done is not None:
            break
    assert p47_done is not None, "V047 MIPS2 failed!"
    load_snapshot(g, sn_46)
    for pk in p47_done:
        g.step_game(pk)
    log_seg("V047_MIPS2", "verbatim_from_v046", p47_done)

    # 7. V047 -> L22A2 -> L22A1 -> single Pause sf:0->4 + Exit Course -> 1f before L6A1!
    p_ll = walk_waypoints_to_level(
        g, sj,
        [
            (-850.0, -3300.0, 200.0, True),
            (-1382.0, -3450.0, 120.0, True),
            (-1382.0, -3702.0, 70.0, False),
            (-1367.0, -4020.0, 80.0, True),
        ],
        22,
        max_f=360,
    )
    assert p_ll is not None, f"V047->LLL failed: L{sj.level}A{sj.area} act=0x{sj.action:x} pos={[round(x,0) for x in sj.pos]}"
    ok_al, apl = press_a_to_enter(g, sj, 22)
    assert ok_al
    p_ll.extend(apl)
    for _ in range(70):
        g.step_game(_N)
        p_ll.append(_N)
        if sj.action == jp_core.ACT_IDLE:
            break
    # Single Pause: DOWN -> DOWN -> RIGHT (sf:0->4) -> UP (Exit Course) -> A!
    sn_l22_idle = save_snapshot(g)
    hit_lob = False
    p_pause_ok: List[jp_core.GamePad] = []
    for dir_sf in (_LT, _RT):
        for pw in (1, 2, 3, 4):
            load_snapshot(g, sn_l22_idle)
            pp_try: List[jp_core.GamePad] = []
            seq_p = [_ST] + [_N] * pw + [_DN, _N, _DN, _N, dir_sf, _N, _UP, _N, _A]
            for pk in seq_p:
                g.step_game(pk)
                pp_try.append(pk)
            for _ in range(60):
                sn_pre = save_snapshot(g)
                g.step_game(_N)
                if sj.level == 6 and sj.area == 1:
                    load_snapshot(g, sn_pre)
                    if jp_core.read_u16(sj.base, SF_OFF) == 4:
                        hit_lob = True
                        p_pause_ok = pp_try
                    break
                pp_try.append(_N)
            if hit_lob:
                break
        if hit_lob:
            break
    p_ll.extend(p_pause_ok)
    assert hit_lob and jp_core.read_u16(sj.base, SF_OFF) == 4, f"V047->LLL->Lobby Pause Exit failed! sf={jp_core.read_u16(sj.base, SF_OFF)}"
    log_seg("L22A2->Lobby_Exit", "single_pause_sf4", p_ll)

    # 8. JRB BLOCK (66* -> 72*): Test V064+V065 -> V062 (~3..25f dial!!), V064 -> V062, and V061 -> V062!
    sn_lob_pre = save_snapshot(g)
    v61_blj_full = list(ch60[-2:]) + list(ch61[len(ch60) :])
    v64_sl = list(ch64[len(ch63) :])
    v65_sl = list(ch65[len(ch64) :])

    # Extract V061, V064 course pads
    g_tmp = gen_jp.create_game()
    s_tmp = jp_core.FastState(g_tmp, jp_core.JP)
    for pk in ch60[:-2]:
        g_tmp.step_game(pk)
    k61_ce = 0
    for k, pk in enumerate(v61_blj_full):
        g_tmp.step_game(pk)
        if s_tmp.level == 12 and s_tmp.area == 1 and s_tmp.action == 0x1924:
            k61_ce = k
            break
    v61_crs = v61_blj_full[k61_ce:]

    g_tmp = gen_jp.create_game()
    s_tmp = jp_core.FastState(g_tmp, jp_core.JP)
    for pk in ch63:
        g_tmp.step_game(pk)
    k64_ce = 0
    for k, pk in enumerate(v64_sl):
        g_tmp.step_game(pk)
        if s_tmp.level == 12 and s_tmp.area == 1 and s_tmp.action == 0x1924:
            k64_ce = k
            break
    v64_crs = v64_sl[k64_ce:]

    v62_pkg = json.load(open(os.path.join(OUT_DIR, "v062_exact_rng_package.json")))
    v62_course = [jp_core.GamePad(*t) for t in v62_pkg["course_pads"]]
    v62_hub_base = [jp_core.GamePad(*t) for t in v62_pkg["dials_by_gt_parity"]["1"]["7668"]["hub_pads"]]
    v62_f_ins = int(v62_pkg["idle_wait_splice_frame"])
    _, p62_s6 = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-6/v062_jrb_100c_s4_fast.m64"))
    _, p63_s6 = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-6/v063_jrb_s2_fast_chain.m64"))
    v63_pads = list(p63_s6[len(p62_s6) :])

    def enter_jrb_ci(sn_start: bytes, record: bool = False):
        load_snapshot(g, sn_start)
        ps = [] if record else None
        hit_as = False
        for k in range(180):
            if sj.level == 12 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                hit_as = True
                break
            p = _N if (sj.level == 12 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, 4850.0, -430.0, jp_core.A_BTN if (sj.pos[0] > 4100.0 and k % 16 < 5) else 0)
            g.step_game(p)
            if record:
                ps.append(p)
        if not hit_as:
            return None
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
            g.step_game(_N)
            if record:
                ps.append(_N)
        init_a = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
        if init_a < 1 or init_a > 6:
            init_a = 2
        delta = 2 - init_a
        btn_dir = _RT if delta > 0 else _LT
        for _ in range(abs(delta)):
            g.step_game(btn_dir)
            if record:
                ps.append(btn_dir)
            for _ in range(12):
                g.step_game(_N)
                if record:
                    ps.append(_N)
        sn_as = save_snapshot(g)
        if not record:
            g.step_game(_A)
            for _ in range(40):
                if sj.level == 12 and sj.area == 1 and sj.action == 0x1924:
                    return sj.rng, get_gt(sj) % 2
                g.step_game(_N)
            return None
        for gt_w in (0, 1):
            load_snapshot(g, sn_as)
            for _ in range(gt_w):
                g.step_game(_N)
            g.step_game(_A)
            ok_e = False
            n_w = 0
            for _ in range(40):
                if sj.level == 12 and sj.area == 1 and sj.action == 0x1924:
                    ok_e = True
                    break
                g.step_game(_N)
                n_w += 1
            if ok_e and (sj.gt % 2) == 0:
                ps.extend([_N] * gt_w + [_A] + [_N] * n_w)
                return sj.rng, 0, ps
        return None

    def measure_v62_rem(sn_l6a1: bytes) -> Optional[int]:
        load_snapshot(g, sn_l6a1)
        for pk in v62_hub_base[:v62_f_ins]:
            g.step_game(pk)
        for _ in range(15):
            if sj.action == jp_core.ACT_IDLE:
                break
            g.step_game(_N)
        rr = enter_jrb_ci(save_snapshot(g))
        return None if rr is None else int(rng_dist(rr[0], 0x4D55))

    def dial_v62_mc(sn_l6a1: bytes) -> Optional[Tuple[int, List[jp_core.GamePad], str]]:
        """Multi-trajectory L6A1 -> L12A1 exact 0x4d55 solver (handles tiny ~200t OR large ~20,000t rems!)."""
        load_snapshot(g, sn_l6a1)
        pre_idle = list(v62_hub_base[:v62_f_ins])
        for pk in pre_idle:
            g.step_game(pk)
        while sj.action != jp_core.ACT_IDLE and len(pre_idle) < v62_f_ins + 15:
            g.step_game(_N)
            pre_idle.append(_N)
        sn_ins0 = save_snapshot(g)
        rr0 = enter_jrb_ci(sn_ins0)
        if rr0 is None:
            return None

        KICKS = [
            [], [_DN] * 4, [_UP, _UP], [_DN, _DN], [_RT, _RT], [_LT, _LT],
            [_A, _N], [_B, _N], [_Z, _Z], [_UP] * 4, [_A, _N, _N, _N, _N, _N, _Z], [_B, _B, _B, _N],
            [_N] * 3, [_N] * 7, [_N] * 11, [_RT] * 4, [_LT] * 4, [_Z] * 4,
        ]
        ACTS = [
            _N, _N, _UP, _DN, _RT, _LT,
            jp_core.GamePad(0, 90, 90), jp_core.GamePad(0, -90, 90),
            jp_core.GamePad(0, 90, -90), jp_core.GamePad(0, -90, -90),
            _A, _B, _Z,
        ]

        hit_full_pre = None
        hit_meta = ""
        best_d = 99999
        for k_idx, kick in enumerate(KICKS):
            load_snapshot(g, sn_ins0)
            bulk_p: List[jp_core.GamePad] = list(kick)
            ok_k = True
            for pk in bulk_p:
                g.step_game(pk)
                if sj.level != 6:
                    ok_k = False
                    break
            if not ok_k:
                continue
            rr_k = enter_jrb_ci(save_snapshot(g))
            if rr_k is None:
                continue
            rem_cur = int(rng_dist(rr_k[0], 0x4D55))
            if rem_cur == 0:
                hit_full_pre = pre_idle + bulk_p
                hit_meta = f"mc_k{k_idx}_direct"
                break
            if rem_cur > 40000:
                continue
            while rem_cur > 2450 and len(bulk_p) < 360:
                step_n = max(1, (rem_cur - 2100) // 78)
                load_snapshot(g, sn_ins0)
                for pk in bulk_p:
                    g.step_game(pk)
                for _ in range(step_n):
                    pk_b = _Z if (len(bulk_p) > 0 and len(bulk_p) % 200 == 180) else _N
                    g.step_game(pk_b)
                    bulk_p.append(pk_b)
                rr = enter_jrb_ci(save_snapshot(g))
                if rr is None:
                    rem_cur = 99999
                    break
                rem_cur = int(rng_dist(rr[0], 0x4D55))
            if rem_cur > 4000:
                continue
            load_snapshot(g, sn_ins0)
            for pk in bulk_p:
                g.step_game(pk)
            sn_b = save_snapshot(g)

            lo_L = max(1, int(rem_cur // 86) - 4)
            hi_L = max(lo_L + 8, int(rem_cur // 72) + 3)
            rnd_py = random.Random(1337 + k_idx * 97)
            for trial in range(700):
                load_snapshot(g, sn_b)
                seq: List[jp_core.GamePad] = []
                L = rnd_py.randint(lo_L, hi_L)
                while len(seq) < L:
                    act = rnd_py.choice(ACTS)
                    if sj.pos[0] > 4100.0:
                        act = _LT
                    elif sj.pos[0] < 3300.0:
                        act = _RT
                    h = rnd_py.randint(1, 3)
                    for _ in range(h):
                        if len(seq) >= L:
                            break
                        g.step_game(act)
                        seq.append(act)
                        if sj.level != 6:
                            break
                    if sj.level != 6:
                        break
                if sj.level != 6:
                    continue
                sn_e = save_snapshot(g)
                for nw in range(7):
                    if nw > 0:
                        load_snapshot(g, sn_e)
                        for _ in range(nw):
                            g.step_game(_N)
                        sn_t = save_snapshot(g)
                    else:
                        sn_t = sn_e
                    rr_t = enter_jrb_ci(sn_t)
                    if rr_t is None:
                        break
                    d_t = int(rng_dist(rr_t[0], 0x4D55))
                    sd_t = d_t if d_t <= 32557 else 65114 - d_t
                    if sd_t < best_d:
                        best_d = sd_t
                    if d_t == 0:
                        hit_full_pre = pre_idle + bulk_p + seq + [_N] * nw
                        hit_meta = f"mc_k{k_idx}_b{len(bulk_p)}_w{len(seq)+nw}_t{trial}"
                        print(f"    [v62_mc] *** HIT EXACT 0x4d55 kick={k_idx} tr={trial} (bulk={len(bulk_p)}f walk={len(seq)+nw}f)! ***", flush=True)
                        break
                    if sd_t <= 20 and nw == 0 and len(seq) >= 4:
                        # Micro-polish last 6 frames of seq to collapse small residual (<=20t) straight to 0x4d55!
                        for pos_m in range(max(0, len(seq) - 6), len(seq)):
                            for act_m in (_N, _UP, _DN, _RT, _LT, _A, _B, _Z):
                                if act_m == seq[pos_m]:
                                    continue
                                seq_m = list(seq)
                                seq_m[pos_m] = act_m
                                load_snapshot(g, sn_b)
                                ok_m = True
                                for pk_m in seq_m:
                                    g.step_game(pk_m)
                                    if sj.level != 6:
                                        ok_m = False; break
                                if not ok_m:
                                    continue
                                sn_em = save_snapshot(g)
                                for nwm in range(7):
                                    if nwm > 0:
                                        load_snapshot(g, sn_em)
                                        for _ in range(nwm): g.step_game(_N)
                                        sn_tm = save_snapshot(g)
                                    else:
                                        sn_tm = sn_em
                                    rr_m = enter_jrb_ci(sn_tm)
                                    if rr_m is None:
                                        break
                                    dm = int(rng_dist(rr_m[0], 0x4D55))
                                    if dm == 0:
                                        hit_full_pre = pre_idle + bulk_p + seq_m + [_N] * nwm
                                        hit_meta = f"mc_k{k_idx}_b{len(bulk_p)}_w{len(seq_m)+nwm}_p{pos_m}"
                                        print(f"    [v62_mc] *** POLISH HIT EXACT 0x4d55 kick={k_idx} tr={trial} pos={pos_m} (bulk={len(bulk_p)}f walk={len(seq_m)+nwm}f)! ***", flush=True)
                                        break
                                    if dm > 540:
                                        break
                                if hit_full_pre is not None:
                                    break
                            if hit_full_pre is not None:
                                break
                        if hit_full_pre is not None:
                            break
                    if d_t > 540:
                        break
                if hit_full_pre is not None:
                    break
            if hit_full_pre is not None:
                break
        if hit_full_pre is None:
            print(f"    [v62_mc] missed all 12 kicks (best_d={best_d})", flush=True)
            return None
        load_snapshot(g, sn_l6a1)
        for pk in hit_full_pre:
            g.step_game(pk)
        rec = enter_jrb_ci(save_snapshot(g), record=True)
        if rec is None or rec[0] != 0x4D55 or rec[1] != 0:
            return None
        full62 = hit_full_pre + rec[2] + v62_course
        load_snapshot(g, sn_l6a1)
        for pk in full62:
            g.step_game(pk)
        if (read_save_stars_bytes(sj)[3] & 0x48) == 0x48 and sj.level == 6 and sj.area == 1:
            ef = len(full62) - 2544
            return ef, full62, f"{hit_meta}_ef{ef:+d}"
        return None

    def run_jrb_chain_slice(sn_in: bytes, sl_ch: List[jp_core.GamePad], bit_req: int) -> Optional[Tuple[List[jp_core.GamePad], bytes]]:
        for off in (0, 1, -1, 2, -2, 3, -3):
            load_snapshot(g, sn_in)
            sl = ([_N] * off + sl_ch) if off >= 0 else sl_ch[-off:]
            c_p: List[jp_core.GamePad] = []
            for pk in sl + [_N] * 8:
                g.step_game(pk)
                c_p.append(pk)
                if sj.level == 6 and sj.area == 1 and (read_save_stars_bytes(sj)[3] & bit_req) == bit_req and sj.action_timer >= 2:
                    return c_p, save_snapshot(g)
        return None

    # Build candidate JRB orders from sn_lob_pre (179f BLJ into Act 1 -> V064 first OR V061 first!)
    print("\n=== JRB SEARCH (179f BLJ V064+V065 -> ~3..30f V062 MC! vs V061 orders) ===", flush=True)
    jrb_cands = []

    # Candidate 1: V064 FIRST via 179f BLJ into Act 1 (`867f`!), then optional V065 (`612f`)!
    load_snapshot(g, sn_lob_pre)
    p_blj_ent: List[jp_core.GamePad] = []
    for pk in v61_blj_full:
        sn_prev = save_snapshot(g)
        g.step_game(pk)
        if sj.level == 12 and sj.area == 1 and sj.action == 0x1924:
            load_snapshot(g, sn_prev)
            break
        p_blj_ent.append(pk)
    p64_first: List[jp_core.GamePad] = list(p_blj_ent)
    ok64_1 = False
    for pk in v64_crs + [_N] * 12:
        g.step_game(pk)
        p64_first.append(pk)
        if sj.level == 6 and sj.area == 1 and (read_save_stars_bytes(sj)[3] & 0x04) and sj.action_timer >= 2:
            ok64_1 = True
            break
    if ok64_1:
        sn64_1 = save_snapshot(g)
        rem_64 = measure_v62_rem(sn64_1)
        if rem_64 is not None:
            jrb_cands.append((rem_64 // 75, rem_64, "J_64", sn64_1, [("V064_JRB_S3", "blj_act1_867f", p64_first)], ["V063", "V061", "V065"]))
        r65_2 = run_jrb_chain_slice(sn64_1, v65_sl, 0x10)
        if r65_2 is not None:
            p65_2, sn65_2 = r65_2
            rem_6465 = measure_v62_rem(sn65_2)
            if rem_6465 is not None:
                jrb_cands.append((rem_6465 // 75, rem_6465, "J_64_65", sn65_2, [("V064_JRB_S3", "blj_act1_867f", p64_first), ("V065_JRB_S5", "chain_612f", p65_2)], ["V063", "V061"]))

    # Candidate 2: V061 FIRST via 179f BLJ (`1,222f`), then optional V064 / V065
    load_snapshot(g, sn_lob_pre)
    p61_1: List[jp_core.GamePad] = []
    ok61_1 = False
    for pk in v61_blj_full + [_N] * 10:
        g.step_game(pk)
        p61_1.append(pk)
        if sj.level == 6 and sj.area == 1 and (read_save_stars_bytes(sj)[3] & 0x01) and sj.action_timer >= 2:
            ok61_1 = True
            break
    if ok61_1:
        sn61_1 = save_snapshot(g)
        rem_61 = measure_v62_rem(sn61_1)
        if rem_61 is not None:
            jrb_cands.append((rem_61 // 75, rem_61, "J_61", sn61_1, [("V061_JRB_S1", "blj_1222f", p61_1)], ["V063", "V064", "V065"]))
        r64_2 = run_jrb_chain_slice(sn61_1, v64_sl, 0x04)
        if r64_2 is not None:
            p64_2, sn64_2 = r64_2
            rem_6164 = measure_v62_rem(sn64_2)
            if rem_6164 is not None:
                jrb_cands.append((rem_6164 // 75, rem_6164, "J_61_64", sn64_2, [("V061_JRB_S1", "blj_1222f", p61_1), ("V064_JRB_S3", "chain_936f", p64_2)], ["V063", "V065"]))

    # Filter out wrapped (>40,000t) candidates first, sort by shortest wait!
    jrb_cands.sort(key=lambda x: (1 if x[1] > 35000 else 0, x[0]))
    print(f"  [JRB] candidates: {[(x[0], x[1], x[2]) for x in jrb_cands]}", flush=True)

    jrb_win = None
    for est_f, rem_s, ord_tag, sn_pre62, pre_segs, post_names in jrb_cands:
        if rem_s > 35000:
            continue
        hit62 = dial_v62_mc(sn_pre62)
        if hit62 is not None:
            ef62, p62, tag62 = hit62
            jrb_win = (ef62, ord_tag, pre_segs + [("V062_JRB_100c", tag62, p62)], post_names)
            break
    assert jrb_win is not None, "No JRB V062 exact 0x4d55 hit found!"
    ef_j, ord_tag, pre_v62_segs, post_v62_names = jrb_win
    print(f"*** CHOSEN JRB ORDER: {ord_tag} (V062 extra={ef_j:+d}f!) ***", flush=True)

    load_snapshot(g, sn_lob_pre)
    for seg_name, seg_mode, seg_pads in pre_v62_segs:
        for pk in seg_pads:
            g.step_game(pk)
        log_seg(seg_name, seg_mode, seg_pads)

    # Post-V062 JRB stars (V063 k=295 C-LEFT aligned, V061 Act 1, V064/V065)
    g63 = gen_jp.create_game()
    s63 = jp_core.FastState(g63, jp_core.JP)
    for pk in p62_s6:
        g63.step_game(pk)
    v63_ce = 0
    for ki63, pk in enumerate(v63_pads):
        g63.step_game(pk)
        if s63.level == 12 and s63.area == 1 and s63.action == 0x1924:
            v63_ce = ki63  # includes transition frame k=295 (C-LEFT 0x2!)
            break

    def run_jrb_star_by_act(seg_name: str, mode_lbl: str, target_act: int, crs_pads: List[jp_core.GamePad], bit_req: int, include_trans_frame: bool = False) -> None:
        sn_p = save_snapshot(g)
        load_snapshot(g, sn_p)
        ps = dismiss_to_idle(g, sj)
        for k in range(180):
            if sj.level == 12 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                break
            p = _N if (sj.level == 12 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, 4850.0, -430.0, jp_core.A_BTN if (sj.pos[0] > 4100.0 and k % 16 < 5) else 0)
            g.step_game(p)
            ps.append(p)
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
            g.step_game(_N)
            ps.append(_N)
        ia = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
        if ia < 1 or ia > 6:
            ia = 1
        delta = target_act - ia
        bd = _RT if delta > 0 else _LT
        for _ in range(abs(delta)):
            g.step_game(bd); ps.append(bd)
            for _ in range(12):
                g.step_game(_N); ps.append(_N)
        sn_as = save_snapshot(g)
        p_ok = None
        for w_gt in (0, 1, 2, 3):
            load_snapshot(g, sn_as)
            psw = list(ps)
            for _ in range(w_gt):
                g.step_game(_N); psw.append(_N)
            g.step_game(_A); psw.append(_A)
            ok_e = False
            for _ in range(60):
                sn_prev = save_snapshot(g)
                g.step_game(_N)
                if sj.level == 12 and sj.area == 1 and sj.action == 0x1924:
                    if include_trans_frame:
                        load_snapshot(g, sn_prev)
                    else:
                        psw.append(_N)
                    ok_e = True
                    break
                psw.append(_N)
            if not ok_e:
                continue
            sn_ce = save_snapshot(g)
            for oc in (0, 1, -1, 2, -2):
                load_snapshot(g, sn_ce)
                sl = crs_pads[oc:] if oc >= 0 else ([_N] * (-oc) + crs_pads)
                cp = list(psw)
                for pk in sl + [_N] * 12:
                    g.step_game(pk); cp.append(pk)
                    if (read_save_stars_bytes(sj)[3] & bit_req) == bit_req and sj.level == 6 and sj.area == 1 and sj.action_timer >= 2:
                        p_ok = cp
                        break
                if p_ok is not None:
                    break
            if p_ok is not None:
                break
        assert p_ok is not None, f"{seg_name} failed!"
        load_snapshot(g, sn_p)
        for pk in p_ok:
            g.step_game(pk)
        log_seg(seg_name, mode_lbl, p_ok)

    for nm in post_v62_names:
        if nm == "V063":
            sn_pre63 = save_snapshot(g)
            p63_ok = None
            for off63 in (0, 1, -1, 2, -2):
                load_snapshot(g, sn_pre63)
                sl63 = ([_N] * off63 + v63_pads) if off63 >= 0 else v63_pads[-off63:]
                for pk in sl63:
                    g.step_game(pk)
                if (read_save_stars_bytes(sj)[3] & 0x02) == 0x02 and sj.level == 6 and sj.area == 1:
                    p63_ok = sl63
                    break
            if p63_ok is not None:
                load_snapshot(g, sn_pre63)
                for pk in p63_ok:
                    g.step_game(pk)
                log_seg("V063_JRB_S2", "chained_+0f", p63_ok)
            else:
                load_snapshot(g, sn_pre63)
                run_jrb_star_by_act("V063_JRB_S2", "act2_k295_cleft", 2, v63_pads[v63_ce:], 0x02, include_trans_frame=True)
        elif nm == "V061":
            run_jrb_star_by_act("V061_JRB_S1", "act1_from_jrb", 1, v61_crs, 0x01, include_trans_frame=True)
        elif nm == "V064":
            r64 = run_jrb_chain_slice(save_snapshot(g), v64_sl, 0x04)
            assert r64 is not None
            log_seg("V064_JRB_S3", f"chain_{len(r64[0])}f", r64[0])
        elif nm == "V065":
            r65 = run_jrb_chain_slice(save_snapshot(g), v65_sl, 0x10)
            assert r65 is not None
            log_seg("V065_JRB_S5", f"chain_{len(r65[0])}f", r65[0])

    if sj.in_save_menu():
        p_dis = dismiss_to_idle(g, sj)
        log_seg("L6A1_Clean_Exit", "dismiss_save_menu", p_dis)

    # 9. STRICT INDEPENDENT CONTINUOUS FRAME-0 JP WASM VERIFICATION!
    out_m64 = os.path.join(OUT_DIR, f"fast_basement_jrb_onpace_v6{os.environ.get('TA_TAG', '')}.m64")
    jp_core.save_m64(out_m64, hdr, compiled)
    fix_jp_m64_header(out_m64)

    hdr_v, pads_v = jp_core.load_m64(out_m64)
    crc_v, cc_v = struct.unpack_from("<IH", hdr_v, 0xE4)
    gv = gen_jp.create_game()
    sv = jp_core.FastState(gv, jp_core.JP)
    for pk in pads_v:
        gv.step_game(pk)
    mv = read_save_stars_bytes(sv)
    sf_v = int(jp_core.read_u16(sv.base, SF_OFF))

    block_dur = len(pads_v) - v040_end_f
    us_block_dur = 28061
    chain_block_dur = len(ch65) - ch_lens[40]
    passed_f0 = (
        crc_v == 0x4EAA3D0E
        and cc_v == 0x004A
        and int(sv.stars) == 72
        and mv[5] == 0x7F
        and mv[6] == 0x7F
        and mv[7] == 0x7F
        and mv[8] == 0x7F
        and mv[3] == 0x5F
        and int(sv.level) == 6
        and int(sv.area) == 1
        and sf_v == 4
        and (not sv.busy() or sv.action in (0x1926, 0x192b, 0x192d))
        and not sv.in_save_menu()
    )

    rep = {
        "out_m64": out_m64,
        "passed_frame0": passed_f0,
        "header_crc": hex(crc_v),
        "header_country": hex(cc_v),
        "anchor": "runs/jp120_pass2/m1_to_v040_fast.m64",
        "total_frames": len(pads_v),
        "v040_end_frame": v040_end_f,
        "v041_v065_block_frames": block_dur,
        "us_v041_v065_frames": us_block_dur,
        "v041_v065_delta_vs_us": block_dur - us_block_dur,
        "saved_vs_v2_frames": 88404 - len(pads_v),
        "saved_vs_v1_frames": 89322 - len(pads_v),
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
            "lv": int(sv.level), "ar": int(sv.area), "act": f"0x{sv.action:x}",
            "at": int(sv.action_timer), "sf": sf_v,
            "pos": [round(x, 1) for x in sv.pos], "rng": f"0x{sv.rng:04x}",
        },
        "elapsed_s": round(time.time() - t0, 1),
        "segments": logs,
    }
    rep_path = os.path.join(OUT_DIR, f"fast_basement_jrb_onpace_v6{os.environ.get('TA_TAG', '')}_report.json")
    json.dump(rep, open(rep_path, "w"), indent=2)
    print("\n================ FINAL FRAME-0 VERIFIED BASEMENT + JRB V3 ================", flush=True)
    print(f"  Frame-0 Verified : {passed_f0} | crc={hex(crc_v)} cc={hex(cc_v)} sf={sf_v}", flush=True)
    print(f"  Total V000..V065 : {len(pads_v):,}f (v2=88,404f -> SAVED {88404-len(pads_v):,}f!! | v1=89,322f -> SAVED {89322-len(pads_v):,}f!!)", flush=True)
    print(f"  V041..V065 Block : {block_dur:,}f vs US {us_block_dur:,}f (delta = {block_dur - us_block_dur:+d}f!!) | saved vs chain = {chain_block_dur - block_dur:,}f", flush=True)
    print(f"  Stars & Masks    : {sv.stars}* | BBH={rep['bbh_mask']} HMC={rep['hmc_mask']} LLL={rep['lll_mask']} SSL={rep['ssl_mask']} JRB={rep['jrb_mask']}", flush=True)
    print(f"  End State        : L{sv.level}A{sv.area} act=0x{sv.action:x} at={sv.action_timer} sf={sf_v} rng=0x{sv.rng:04x}", flush=True)
    print(f"  Report Saved     : {rep_path}", flush=True)
    if not passed_f0:
        raise RuntimeError("Frame-0 verification FAILED!")


if __name__ == "__main__":
    main()
