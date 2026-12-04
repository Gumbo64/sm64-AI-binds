#!/usr/bin/env python3
"""
Compile Frame-0 Verified On-Pace Basement + JRB v4 (`V000..V065` -> `72*`)!

Anchored on `#397` upgraded `runs/jp120_pass2/m1_to_v040_fast.m64` (`56,416f`, `-653f` vs `#391`, `-1,391f` vs v2, `rng=0x5241`)!
Exploits the 3-trip `0x5241 -> 0x6c64 (63,422t)` RNG jackpot:
  1. m1_to_v040_fast (`56,416f`, `44*`, `sf=4`, `rng=0x5241`).
  2. V043 (`sf:4->0`, `hmc_blk[80071:80858]`) -> V044 (`761f`) -> V045 (`766f`) (`47*`, `hmc=0x1c`, `sf=0`).
  3. `basement_hmc_de_to_lll` (`479f`!) + V048 (`525f`) = `1,004f` -> V049..V052 (`52*`, `V052` native `sf:0->4`, `lll=0x2f`) -> V053 (`54*`, `lll=0x7f`).
  4. `LLL->HMC_Balc` (`305f`) -> V046 (`Act 6`, `sf:4->0`, `55*`) -> V047 MIPS2 (`verbatim_from_v046`, `56*`, exits in L6A3 shallow water!).
  5. V047 -> tiny shallow-water fine-tune (`~0..100f`!) -> HMC_Balc -> V042 (`Act 1`, `sf:0->4 @ k=39`, `57*`) -> V041 (`0x6c64`, `0` bulk GPs!, `hmc=0x7f`, `59*`, exits `0x20e3`!).
  6. `HMC->SSL` (`LJ@720 + LJ@-1200`) + V054 (`60*`) -> V058 -> V056 -> V057 (`0x01af`, `1 GP`!) -> V055 -> V059 (`66*`, `ssl=0x7f`, `sf=4`, IDENTICAL to v3!).
  7. `SSL -> Lobby` (step into SSL -> single Pause Exit Course, already `sf=4`!, `~230f`!) -> JRB (`V061` before `V062`, best of `J_61` / `J_61_64`) -> `72*`, `L6A1`, `sf=4`!

Outputs (leaving v1..v4 untouched!):
  - `runs/old_star_opt/scout-5/exact_rng_packages/fast_basement_jrb_onpace_v5.m64`
  - `runs/old_star_opt/scout-5/exact_rng_packages/fast_basement_jrb_onpace_v5_report.json`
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
    walk_water_to_hmc_balc,
)
from compile_basement_jrb_onpace_v3 import enter_course_from_edge

_B = jp_core.GamePad(jp_core.B_BTN, 0, 0)
HUB_TEX = os.path.join(ROOT, "runs/hub_matrix/tas120-explorer")


def main() -> None:
    t0 = time.time()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)

    # 1. Boot `#397` m1_to_v040_fast.m64 (56,416f, 44*, L6A3, sf=4, rng=0x5241)!
    anchor_path = os.path.join(ROOT, "runs/jp120_pass2/m1_to_v040_fast.m64")
    hdr, pads_v40 = jp_core.load_m64(anchor_path)
    v040_end_f = len(pads_v40)
    compiled: List[jp_core.GamePad] = list(pads_v40)
    for pk in compiled:
        g.step_game(pk)
    assert sj.stars == 44 and sj.level == 6 and sj.area == 3 and jp_core.read_u16(sj.base, SF_OFF) == 4
    print(f"[BOOT] #397 m1_to_v040_fast Anchor: {v040_end_f:,}f stars={sj.stars} L{sj.level}A{sj.area} rng=0x{sj.rng:04x} sf=4", flush=True)

    logs: List[Dict[str, Any]] = [{
        "segment": "V000..V040_ANCHOR", "mode": "m1_to_v040_fast_56416f", "dur_f": v040_end_f,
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
    _, ch54 = jp_core.load_m64(os.path.join(CHAIN, "v054.m64"))
    _, ch60 = jp_core.load_m64(os.path.join(CHAIN, "v060.m64"))
    _, ch61 = jp_core.load_m64(os.path.join(CHAIN, "v061.m64"))
    _, ch63 = jp_core.load_m64(os.path.join(CHAIN, "v063.m64"))
    _, ch64 = jp_core.load_m64(os.path.join(CHAIN, "v064.m64"))
    _, ch65 = jp_core.load_m64(os.path.join(CHAIN, "v065.m64"))
    _, pads_v1 = jp_core.load_m64(os.path.join(OUT_DIR, "fast_basement_jrb_onpace.m64"))
    _, hmc_blk = jp_core.load_m64(os.path.join(PASS2_DIR, "hmc_v041_v046_all7_block.m64"))
    _, hmc_de_lll = jp_core.load_m64(os.path.join(ROOT, "runs/hub_matrix/scout-3/basement_hmc_de_to_lll.m64"))
    _, sh_full = jp_core.load_m64(os.path.join(ROOT, "runs/hub_matrix/scout-3/basement_ssl_to_hmc.m64"))
    sh_edge = sh_full[-531:]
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

    # 2. V043 (sf:4->0) -> V044 (sf=0) -> V045 (sf=0) (44->47*, hmc=0x1c, 0f extra walking!)
    sn40 = save_snapshot(g)
    p43_ok = None
    for off43 in (0, -1, 1, -2, 2):
        load_snapshot(g, sn40)
        sl43 = ([_N] * off43 + list(hmc_blk[80071:80858])) if off43 >= 0 else list(hmc_blk[80071 - off43 : 80858])
        c43: List[jp_core.GamePad] = []
        for pk in sl43:
            g.step_game(pk); c43.append(pk)
            if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[6] & 0x04) and sj.action_timer >= 2:
                p43_ok = c43; break
        if p43_ok is not None:
            break
    assert p43_ok is not None and jp_core.read_u16(sj.base, SF_OFF) == 0, "V043 failed!"
    log_seg("V043_HMC_S3", "hmc_blk_sf4->0", p43_ok)

    hmc_pool_hub = list(hmc_blk[80855:81078]) + [_N] * 40
    for nm, act_n, crs_s, bit_r in [
        ("V044_HMC_S4", 4, list(hmc_blk[81122:81590]), 0x08),
    ]:
        sn_h = save_snapshot(g)
        ok_h, ph = run_hmc_single_from_pool_exit(g, sj, sn_h, hmc_pool_hub, act_n, crs_s, bit_r)
        assert ok_h, f"{nm} failed!"
        load_snapshot(g, sn_h)
        for pk in ph:
            g.step_game(pk)
        log_seg(nm, f"hmc_act{act_n}_sf0", ph)
    assert read_save_stars_bytes(sj)[6] == 0x0C and sj.stars == 46 and jp_core.read_u16(sj.base, SF_OFF) == 0

    # 3. basement_hmc_de_to_lll (479f!) + V048 -> V049..V052 (sf:0->4 native!) -> V053 (lll=0x7f, 54*!)
    sn45 = save_snapshot(g)
    p_lll48_ok = None
    for off_l in (0, 1, -1, 2, -2):
        load_snapshot(g, sn45)
        sl_l = ([_N] * off_l + list(hmc_de_lll[89416:])) if off_l >= 0 else list(hmc_de_lll[89416 - off_l :])
        c_l: List[jp_core.GamePad] = []
        hit_as22 = False
        for pk in sl_l:
            g.step_game(pk); c_l.append(pk)
            if sj.level == 22 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                hit_as22 = True; break
        if not hit_as22:
            continue
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
            g.step_game(_N); c_l.append(_N)
        sn_as22 = save_snapshot(g)
        for w48 in range(0, 16):
            load_snapshot(g, sn_as22)
            c_w = list(c_l) + [_N] * w48
            for _ in range(w48): g.step_game(_N)
            ok_a48, ap48 = press_a_to_enter(g, sj, 22)
            if not ok_a48:
                continue
            c_w.extend(ap48)
            sn_l22 = save_snapshot(g)
            for oc48 in (-1, 0, 1, -2, 2):
                load_snapshot(g, sn_l22)
                c48 = list(c_w)
                for pk in ch48[len(ch47) + 47 + oc48 :] + [_N] * 6:
                    g.step_game(pk); c48.append(pk)
                    if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[7] & 0x04) and sj.action_timer >= 2:
                        p_lll48_ok = c48; break
                if p_lll48_ok is not None: break
            if p_lll48_ok is not None: break
        if p_lll48_ok is not None: break
    assert p_lll48_ok is not None, "hmc_de_lll + V048 failed!"
    log_seg("HMC_DE->LLL+V048", "hmc_de_lll_1004f", p_lll48_ok)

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
                    hit_as = True; break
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
    assert read_save_stars_bytes(sj)[7] == 0x2F and sj.stars == 51 and jp_core.read_u16(sj.base, SF_OFF) == 4

    # V053 (52->54*, lll=0x7f, sf=4!)
    sn_after_52 = save_snapshot(g)
    v53_pkg = json.load(open(os.path.join(OUT_DIR, "v053_exact_rng_package.json")))
    v53_course = [jp_core.GamePad(*t) for t in v53_pkg["course_pads"]]
    load_snapshot(g, sn_after_52)
    v53_pre_idle = dismiss_to_idle(g, sj)
    sn_53_idle = save_snapshot(g)

    v53_cands: List[Tuple[str, List[jp_core.GamePad]]] = [("direct", [])]
    for w in range(1, 8):
        v53_cands.append((f"w{w}", [_N] * w))
    rnd53 = random.Random(2026)
    ACTS53 = [_N, _RT, _LT, _UP, _DN, jp_core.GamePad(0, 90, 90), jp_core.GamePad(0, -90, 90), _A, _B, _Z]
    for i_r in range(220):
        L_r = rnd53.randint(2, 24)
        seq_r: List[jp_core.GamePad] = []
        while len(seq_r) < L_r:
            a_r = rnd53.choice(ACTS53)
            h_r = rnd53.randint(1, 3)
            seq_r.extend([a_r] * min(h_r, L_r - len(seq_r)))
        v53_cands.append((f"mc{i_r}", seq_r))

    seen_r53 = set()
    best_53 = None
    for ntag, npads in v53_cands:
        load_snapshot(g, sn_53_idle)
        p_ent = list(npads)
        for pk in npads: g.step_game(pk)
        hit_as = False
        for k in range(210):
            if sj.level == 22 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                hit_as = True; break
            p = _N if (sj.level == 22 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, -1382.0, -4600.0, jp_core.A_BTN if (k % 16 < 5) else 0)
            g.step_game(p); p_ent.append(p)
        if not hit_as: continue
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
            g.step_game(_N); p_ent.append(_N)
        sn_as53 = save_snapshot(g)
        ok_m, _ = press_a_to_enter(g, sj, 22)
        if not ok_m or sj.rng in seen_r53: continue
        r53_ce = sj.rng; seen_r53.add(r53_ce)
        nw = (4 - (get_gt(sj) % 8)) % 8
        load_snapshot(g, sn_as53)
        ap53 = [_N] * nw
        for _ in range(nw): g.step_game(_N)
        ok_a, ent_a = press_a_to_enter(g, sj, 22)
        if not ok_a: continue
        c53: List[jp_core.GamePad] = []
        passed53 = False
        for pk in v53_course + [_N] * 12:
            g.step_game(pk); c53.append(pk)
            if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and read_save_stars_bytes(sj)[7] == 0x7F:
                passed53 = True; break
        if not passed53: continue
        full53 = v53_pre_idle + p_ent + ap53 + ent_a + c53
        rem41_53 = int(rng_dist(sj.rng, 0x6C64))
        print(f"  [V053 PASS] {ntag}_gt{nw} dur={len(full53)}f rem41_to_6c64={rem41_53}t", flush=True)
        # Want rem41_53 >= 14000t (with V045 deferred after V041, rem41_53 ~ 18,000t -> ~350f water!)
        if 13800 <= rem41_53 <= 22000:
            sc53 = len(full53) + max(0, rem41_53 - 14000) // 9
            if best_53 is None or sc53 < best_53[0]:
                best_53 = (sc53, f"{ntag}_gt{nw}_r{r53_ce:04x}", full53, rem41_53)
            if len(seen_r53) >= 15:
                break
        elif best_53 is None:
            best_53 = (999999, f"{ntag}_gt{nw}_r{r53_ce:04x}", full53, rem41_53)
    assert best_53 is not None, "V053 failed!"
    load_snapshot(g, sn_after_52)
    for pk in best_53[2]:
        g.step_game(pk)
    log_seg("V053_LLL_100c", best_53[1], best_53[2])

    # 4. LLL->HMC_Balc (LJ@-650 ~305f!) -> V046 (Act 6, sf:4->0!) -> V047 MIPS2 (verbatim_from_v046!)
    sn_53 = save_snapshot(g)
    hmc_wps = [(-1382.0, -3250.0, 200.0), (-200.0, -3150.0, 250.0), (750.0, -2670.0, 200.0), (1300.0, -2580.0, 120.0)]
    p_l2h_ok = None
    for lj_thr in (-650.0, None):
        load_snapshot(g, sn_53)
        p_l2h = dismiss_to_idle(g, sj)
        hwi = 0; lj_st = 0; ok_b = False
        for k in range(420):
            if 1150.0 <= sj.pos[0] <= 1440.0 and sj.pos[1] > -1100.0 and -2700.0 <= sj.pos[2] <= -2200.0:
                ok_b = True; break
            if (sj.action & 0xFFFF) in (0x1300, 0x1320, 0x1321): p = _N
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
        if ok_b:
            p_l2h_ok = p_l2h; break
    assert p_l2h_ok is not None, "LLL->HMC_Balc failed!"
    log_seg("LLL->HMC_Balc", "fast_balc_sf4", p_l2h_ok)

    # V046 (Act 6, sf:4->0 via run_course_with_pause_sf!)
    ok_j46, jp46 = jump_balcony_into_hmc_pool(g, sj)
    assert ok_j46
    while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
        g.step_game(_N); jp46.append(_N)
    ia46 = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
    if ia46 < 1 or ia46 > 6: ia46 = 1
    sel46: List[jp_core.GamePad] = []
    for _ in range(abs(6 - ia46)):
        bd = _RT if (6 - ia46) > 0 else _LT
        g.step_game(bd); sel46.append(bd)
        for _ in range(12): g.step_game(_N); sel46.append(_N)
    ok_a46, ap46 = press_a_to_enter(g, sj, 7)
    assert ok_a46
    sn_ce46 = save_snapshot(g)
    v46_crs = list(hmc_blk[82615:83080])
    p46_crs = None
    for ksf in (38, 40, 36, 42, 44, 46, 34, 48):
        load_snapshot(g, sn_ce46)
        r46 = run_course_with_pause_sf(g, sj, v46_crs, ksf, 0, 6, 3, 6, 0x20)
        if r46 is not None and jp_core.read_u16(sj.base, SF_OFF) == 0:
            p46_crs = r46; break
    assert p46_crs is not None and jp_core.read_u16(sj.base, SF_OFF) == 0, "V046 + sf:4->0 failed!"
    log_seg("V046_HMC_S6", "balc_sf4->0", jp46 + sel46 + ap46 + p46_crs)

    # V047 MIPS2 verbatim from V046 exit (past 0x1307 ACT_STAR_DANCE_NO_EXIT -> shallow water!)
    sn_46 = save_snapshot(g)
    v47_sl = list(ch47[len(ch46) :])
    p47_done = None
    for off47 in (0, 1, -1, 2, -2, 3, -3):
        load_snapshot(g, sn_46)
        sl47 = ([_N] * off47 + v47_sl) if off47 >= 0 else v47_sl[-off47:]
        c47: List[jp_core.GamePad] = []
        for pk in sl47:
            g.step_game(pk); c47.append(pk)
            if (read_save_stars_bytes(sj)[0] & 0x10) and sj.level == 6 and sj.area == 3 and not sj.in_save_menu() and (sj.action & 0x00001000) == 0 and sj.action != 0:
                p47_done = c47; break
        if p47_done is not None: break
    assert p47_done is not None, "V047 MIPS2 failed!"
    load_snapshot(g, sn_46)
    for pk in p47_done: g.step_game(pk)
    log_seg("V047_MIPS2", "verbatim_from_v046", p47_done)

    # 5. V047 -> tiny shallow-water fine-tune -> HMC_Balc -> V042 (Act 1, sf:0->4 @ k=39) -> V041 (0x6c64, 0 bulk GPs!, exits 0x20e3!)
    p64_dir = os.path.join(ROOT, "runs/old_star_opt/scout-2/v041_phase64_trial")
    v41_manifest = json.load(open(os.path.join(p64_dir, "phase_tails_64.json")))
    v41_pref = bytes_to_pads(open(os.path.join(p64_dir, v41_manifest["shared_prefix_file"]), "rb").read())
    v41_tails = {cid: bytes_to_pads(open(os.path.join(p64_dir, info["file"]), "rb").read()) for cid, info in v41_manifest["class_summary"].items()}
    v42_crs_sf4 = list(pads_v1[58124:58528])
    v42_seq_sf4 = v42_crs_sf4[:39] + pause_toggle_sf_pads(4) + v42_crs_sf4[39:]

    def walk_pool_floor_to_l7a2() -> Tuple[bool, List[jp_core.GamePad]]:
        ps_pf: List[jp_core.GamePad] = []
        for kp in range(130):
            if sj.level == 7 and sj.area == 2:
                return True, ps_pf
            p_pf = _N if (sj.level == 7 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, 2050.0, -2660.0, jp_core.A_BTN if (kp % 16 < 5) else 0)
            g.step_game(p_pf); ps_pf.append(p_pf)
        return False, ps_pf

    def run_v42_from_balc_to_pool_idle() -> Tuple[bool, List[jp_core.GamePad]]:
        ok_j, jp = jump_balcony_into_hmc_pool(g, sj)
        if not ok_j: return False, []
        ps42 = list(jp)
        while jp_core.read_i16(sj.base, AS_TMR_OFF) > 10 and len(ps42) < len(jp) + 35:
            g.step_game(_N); ps42.append(_N)
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11 and len(ps42) < len(jp) + 60:
            g.step_game(_N); ps42.append(_N)
        ia42 = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
        if ia42 < 1 or ia42 > 6: ia42 = 1
        d42 = 1 - ia42
        bd42 = _RT if d42 > 0 else _LT
        for _ in range(abs(d42)):
            g.step_game(bd42); ps42.append(bd42)
            for _ in range(12): g.step_game(_N); ps42.append(_N)
        ok_a, ap = press_a_to_enter(g, sj, 7)
        if not ok_a: return False, []
        ps42.extend(ap)
        sn_ce42 = save_snapshot(g)
        for oc42 in (0, 1, -1):
            load_snapshot(g, sn_ce42)
            c42 = list(ps42)
            sl42 = v42_seq_sf4[oc42:] if oc42 >= 0 else ([_N] * (-oc42) + v42_seq_sf4)
            for pk in sl42 + [_N] * 15:
                g.step_game(pk); c42.append(pk)
                if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192c, 0x192d) and sj.action_timer >= 2 and (read_save_stars_bytes(sj)[6] & 0x01) and jp_core.read_u16(sj.base, SF_OFF) == 4:
                    return True, c42
        return False, []

    sn_v47 = save_snapshot(g)
    load_snapshot(g, sn_v47)
    pre41: List[jp_core.GamePad] = []
    for kw in range(60):
        if sj.pos[1] <= -1275.0: break
        p = steer_to(sj, -950.0, -3050.0, 0)
        g.step_game(p); pre41.append(p)
    TARGET_L7A2 = 0x6C64
    rem41_w0 = int(rng_dist(sj.rng, TARGET_L7A2))
    v42_block_dt = 4550
    rem_need_water = (rem41_w0 - v42_block_dt) % 65114
    print(f"\n=== V047 -> WATER (~{rem_need_water}t) -> V042 (sf:0->4) -> V041 (0x6c64) | rem41_w0={rem41_w0}t ===", flush=True)

    def dry_walk_water_to_hmc_balc() -> Optional[List[jp_core.GamePad]]:
        """Walk out of shallow water WITHOUT mid-water splashes (only jump at x > 360 onto east ledge!), saving ~700t!"""
        wps_h = [(450.0, -2740.0, 180.0), (1036.0, -2655.0, 80.0), (1380.0, -2655.0, 80.0)]
        wi = 0; ps_w: List[jp_core.GamePad] = []
        for kw in range(320):
            if sj.level == 6 and sj.area == 3 and 1280.0 <= sj.pos[0] <= 1460.0 and sj.pos[1] > -1100.0 and (sj.action & 0xFFFF) not in (0x1320, 0x1321, 0x1300):
                return ps_w
            if (sj.action & 0xFFFF) in (0x1320, 0x1321, 0x1300):
                p = _N
            else:
                tx, tz, rad = wps_h[wi]
                if wi < len(wps_h) - 1 and ((tx - sj.pos[0]) ** 2 + (tz - sj.pos[2]) ** 2) ** 0.5 < rad:
                    wi += 1; tx, tz, rad = wps_h[wi]
                btn = jp_core.A_BTN if (sj.pos[0] > 360.0 and sj.pos[1] < -1120.0 and kw % 16 < 5) else 0
                p = steer_to(sj, tx, tz, btn)
            g.step_game(p); ps_w.append(p)
        return None

    v41_cands = []
    dr_p: List[jp_core.GamePad] = []
    min_dr = max(0, (rem_need_water - 2200) // 10)
    max_dr = min(1400, max(260, (rem_need_water + 1800) // 7))
    for n_dr in range(0, max_dr + 1):
        if n_dr >= min_dr and (n_dr % 2 == 0 or n_dr < 120):
            sn_cw = save_snapshot(g)
            pw = dry_walk_water_to_hmc_balc()
            if pw is not None:
                ok_42t, p42t = run_v42_from_balc_to_pool_idle()
                if ok_42t:
                    p_dis = dismiss_to_idle(g, sj)
                    sn_pidle = save_snapshot(g)
                    ok_pf, _ = walk_pool_floor_to_l7a2()
                    if ok_pf:
                        rem_p = int(rng_dist(sj.rng, TARGET_L7A2))
                        if n_dr == min_dr:
                            print(f"  [water probe n_dr={n_dr}] rem41={rem_p}t (mod4={rem_p%4})", flush=True)
                        if rem_p % 4 == 0 and rem_p <= 700:
                            full_pre41 = pre41 + list(dr_p) + pw + p42t
                            est = len(full_pre41) + (rem_p * 54) // 80
                            print(f"  [V047->V042->0x6c64 HIT dr{n_dr}] pre={len(full_pre41)}f rem41={rem_p:4d} est={est}f", flush=True)
                            v41_cands.append((est, f"dr{n_dr}", rem_p, full_pre41, p_dis, sn_pidle))
                            if rem_p <= 160: break
                        elif 4 <= rem_p <= 280:
                            for w_wat in range(1, 6):
                                load_snapshot(g, sn_cw)
                                for _ in range(w_wat): g.step_game(_N)
                                pw_w = dry_walk_water_to_hmc_balc()
                                if pw_w is None: continue
                                ok_42w, p42w = run_v42_from_balc_to_pool_idle()
                                if not ok_42w: continue
                                p_dis_w = dismiss_to_idle(g, sj)
                                sn_pidle_w = save_snapshot(g)
                                ok_pf_w, _ = walk_pool_floor_to_l7a2()
                                if not ok_pf_w: continue
                                rem_w = int(rng_dist(sj.rng, TARGET_L7A2))
                                if rem_w % 4 == 0 and rem_w <= 220:
                                    full_pre41 = pre41 + list(dr_p) + [_N] * w_wat + pw_w + p42w
                                    est = len(full_pre41) + (rem_w * 54) // 80
                                    print(f"  [V047->V042->0x6c64 HIT dr{n_dr}_w{w_wat}] pre={len(full_pre41)}f rem41={rem_w:4d} est={est}f", flush=True)
                                    v41_cands.append((est, f"dr{n_dr}_w{w_wat}", rem_w, full_pre41, p_dis_w, sn_pidle_w))
                                    if rem_w <= 120: break
                            if any(c[2] <= 120 for c in v41_cands): break
                        if rem_p > 60000 and v41_cands:
                            break
            load_snapshot(g, sn_cw)
        if sj.pos[0] > -500.0: sx = -127
        elif sj.pos[0] < -1800.0: sx = 127
        else: sx = 127 if (n_dr // 15) % 2 == 0 else -127
        btn = jp_core.B_BTN if (n_dr % 15 == 0) else (jp_core.A_BTN if (n_dr % 15 == 6) else 0)
        p_dr = jp_core.GamePad(btn, sx, 0)
        g.step_game(p_dr); dr_p.append(p_dr)

    v41_cands.sort(key=lambda x: x[0])
    assert v41_cands, f"No V047->V042->0x6c64 candidate found! (rem_need_water={rem_need_water})"

    def run_v41_from_pool_idle_sf4(sn_pidle: bytes) -> Tuple[bool, List[jp_core.GamePad], Dict[str, Any]]:
        load_snapshot(g, sn_pidle)
        ok0, _ = walk_pool_floor_to_l7a2()
        if not ok0: return False, [], {"err": "pool_walk0_fail"}
        rem0 = int(rng_dist(sj.rng, TARGET_L7A2))
        if rem0 % 4 != 0 or rem0 > 1000: return False, [], {"err": f"rem0={rem0}"}
        load_snapshot(g, sn_pidle)
        x0_p, y0_p, z0_p = float(sj.pos[0]), float(sj.pos[1]), float(sj.pos[2])
        bulk_p: List[jp_core.GamePad] = [_N]
        g.step_game(_N)
        ngp_b = max(0, (rem0 - 220) // 80)
        for _ in range(ngp_b): bulk_p.extend(do_gp(g, sj))
        sn_ab = save_snapshot(g)
        ok_b, jp_b = walk_pool_floor_to_l7a2()
        if not ok_b: return False, [], {"err": "post_bulk_walk_fail"}
        rem_b = int(rng_dist(sj.rng, TARGET_L7A2))
        print(f"    [v41_pool_dial] after {ngp_b} GPs ({len(bulk_p)}f): L7A2 rng=0x{sj.rng:04x} rem={rem_b}", flush=True)

        def apply_prim_pool(kind: str) -> List[jp_core.GamePad]:
            ps: List[jp_core.GamePad] = []
            if kind == "gp": return do_gp(g, sj)
            elif kind.startswith("wb_"):
                for _ in range(int(kind[3:])): p = steer_to(sj, x0_p + 180.0, z0_p); g.step_game(p); ps.append(p)
                for _ in range(10): g.step_game(_N); ps.append(_N)
            elif kind.startswith("wf_"):
                for _ in range(int(kind[3:])): p = steer_to(sj, x0_p - 180.0, z0_p); g.step_game(p); ps.append(p)
                for _ in range(10): g.step_game(_N); ps.append(_N)
            elif kind.startswith("wl_"):
                for _ in range(int(kind[3:])): p = steer_to(sj, x0_p, z0_p - 180.0); g.step_game(p); ps.append(p)
                for _ in range(10): g.step_game(_N); ps.append(_N)
            elif kind.startswith("wr_"):
                for _ in range(int(kind[3:])): p = steer_to(sj, x0_p, z0_p + 180.0); g.step_game(p); ps.append(p)
                for _ in range(10): g.step_game(_N); ps.append(_N)
            elif kind == "skid_b":
                for _ in range(8): p = steer_to(sj, x0_p + 180.0, z0_p); g.step_game(p); ps.append(p)
                for _ in range(5): p = steer_to(sj, x0_p - 180.0, z0_p); g.step_game(p); ps.append(p)
                for _ in range(10): g.step_game(_N); ps.append(_N)
            elif kind == "dive_b":
                for k in range(3): p = steer_to(sj, x0_p + 180.0, z0_p, jp_core.B_BTN if k == 0 else 0); g.step_game(p); ps.append(p)
                for _ in range(20): g.step_game(_N); ps.append(_N)
            elif kind == "cslide":
                for k in range(4): p = steer_to(sj, x0_p + 150.0, z0_p, (0x2000 | jp_core.B_BTN) if k == 1 else 0); g.step_game(p); ps.append(p)
                for _ in range(16): g.step_game(_N); ps.append(_N)
            elif kind == "jhop_b":
                for k in range(4): p = steer_to(sj, x0_p + 150.0, z0_p, jp_core.A_BTN if k in (1, 2) else 0); g.step_game(p); ps.append(p)
                for _ in range(22): g.step_game(_N); ps.append(_N)
            elif kind == "punch":
                g.step_game(_B); ps.append(_B)
                for _ in range(16): g.step_game(_N); ps.append(_N)
            return ps

        prims = ["gp", "skid_b", "dive_b", "cslide", "jhop_b", "punch", "wb_2", "wb_4", "wb_6", "wf_2", "wf_4", "wf_6", "wl_2", "wl_3", "wl_5", "wr_2", "wr_3", "wr_5"]
        hit_pads: Optional[List[jp_core.GamePad]] = (bulk_p + jp_b) if rem_b == 0 else None
        if hit_pads is None:
            pq = [(rem_b, 0, sn_ab, [])]
            vis = {rem_b}; uid = 0; exps = 0
            while pq and exps < 600:
                cur_rem, _, sn_cur, cur_p = heapq.heappop(pq)
                exps += 1
                if len(cur_p) > 360: continue
                for pr in prims:
                    if pr == "gp" and cur_rem < 84: continue
                    load_snapshot(g, sn_cur)
                    pp = apply_prim_pool(pr)
                    if sj.level != 6 or sj.area != 3 or sj.pos[1] < y0_p - 60.0 or abs(sj.pos[0] - x0_p) > 350.0 or abs(sj.pos[2] - z0_p) > 350.0:
                        continue
                    sn_nxt = save_snapshot(g)
                    ok_t, jp_t = walk_pool_floor_to_l7a2()
                    if not ok_t: continue
                    nr = int(rng_dist(sj.rng, TARGET_L7A2))
                    if nr == 0:
                        hit_pads = bulk_p + cur_p + pp + jp_t
                        print(f"    [v41_pool_dial] HIT EXACT 0x6c64 in {exps} exps, {len(hit_pads)}f total!", flush=True)
                        break
                    if nr <= cur_rem + 4 and nr < 500 and nr not in vis:
                        vis.add(nr); uid += 1
                        heapq.heappush(pq, (nr, uid, sn_nxt, cur_p + pp))
                if hit_pads is not None: break
        if hit_pads is None: return False, [], {"err": "bfs_missed"}
        load_snapshot(g, sn_pidle)
        for pk in hit_pads: g.step_game(pk)
        if not (sj.level == 7 and sj.area == 2 and sj.rng == TARGET_L7A2): return False, [], {"err": "l7a2_mismatch"}
        pre_as41: List[jp_core.GamePad] = []
        while jp_core.read_i16(sj.base, AS_TMR_OFF) > 10 and len(pre_as41) < 35:
            g.step_game(_N); pre_as41.append(_N)
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11 and len(pre_as41) < 60:
            g.step_game(_N); pre_as41.append(_N)
        sn_l7 = save_snapshot(g)
        init_a41 = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
        if init_a41 < 1 or init_a41 > 6: init_a41 = 2
        delta41 = 2 - init_a41
        sel41: List[jp_core.GamePad] = []
        bdir41 = _RT if delta41 > 0 else _LT
        for _ in range(abs(delta41)):
            sel41.append(bdir41); sel41.extend([_N] * 12)
        tail_order = ["cls_01_late49_p1f"] + [c for c in v41_tails.keys() if c != "cls_01_late49_p1f"]
        for want_cid in tail_order:
            tail_p = v41_tails[want_cid]
            for w_l7 in range(0, 64):
                load_snapshot(g, sn_l7)
                ap41 = [_N] * w_l7 + sel41
                for pk in ap41: g.step_game(pk)
                if sj.rng != TARGET_L7A2: continue
                ok_e41, ent41 = press_a_to_enter(g, sj, 7)
                if not ok_e41 or sj.rng != 0x6C64: continue
                gt_m = sj.gt % 64
                if v41_manifest["phases"][str(gt_m)]["tail_class"] != want_cid and v41_manifest["phases"][str((gt_m - 1) % 64)]["tail_class"] != want_cid:
                    continue
                sn_ce41 = save_snapshot(g)
                for oc41 in (0, 1, -1):
                    load_snapshot(g, sn_ce41)
                    pref_use = v41_pref[oc41:] if oc41 >= 0 else ([_N] * (-oc41) + list(v41_pref))
                    st0 = int(sj.stars)
                    for pk in pref_use: g.step_game(pk)
                    for pk in tail_p: g.step_game(pk)
                    sb = read_save_stars_bytes(sj)
                    if int(sj.stars) == st0 + 2 and (sb[6] & 0x42) == 0x42 and sj.level == 6 and sj.area == 3 and jp_core.read_u16(sj.base, SF_OFF) == 4:
                        full_b = hit_pads + pre_as41 + ap41 + ent41 + list(pref_use) + list(tail_p)
                        return True, full_b, {"dial_f": len(hit_pads) + len(pre_as41) + w_l7, "tail_class": want_cid}
        return False, [], {"err": "phase_fail"}

    v41_win = None
    for est, tag_dr, rem_p, full_pre41, p_dis, sn_pidle in v41_cands[:6]:
        ok41, p41, m41 = run_v41_from_pool_idle_sf4(sn_pidle)
        if ok41:
            v41_win = (tag_dr, full_pre41, p_dis + p41, m41); break
    assert v41_win is not None, "V041 pool dial failed on all V047->V042 candidates!"
    tag_dr, p_pre41, p41_all, m41 = v41_win
    load_snapshot(g, sn_v47)
    for pk in p_pre41: g.step_game(pk)
    log_seg("V047->Water+V042", f"{tag_dr}_sf0->4", p_pre41)
    for pk in p41_all: g.step_game(pk)
    assert read_save_stars_bytes(sj)[6] == 0x6F and sj.stars == 58 and jp_core.read_u16(sj.base, SF_OFF) == 4
    log_seg("V041_HMC_100c", f"0x6c64_{m41['tail_class']}", p41_all)

    # 6. HMC -> SSL (LJ@720 + LJ@-1200) + V054 -> V058 -> V056 -> V057 (0x01af, 1 GP!) -> V055 -> V059 (SSL 7/7, 65*, IDENTICAL TO V3!)
    sn_after_41 = save_snapshot(g)
    i54 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v054.m64"), ch_lens[53], snap_cache=snap_cache)
    i55 = split_visit_segments(gen_jp, os.path.join(ROOT, "runs/old_star_opt/scout-2/v055_opt.m64"), ch_lens[54], snap_cache=snap_cache)
    i56 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v056.m64"), ch_lens[55], snap_cache=snap_cache)
    i58 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v058.m64"), ch_lens[57], snap_cache=snap_cache)
    _, f59_pads = jp_core.load_m64(os.path.join(PASS2_DIR, "fast_v059_66star_ssl7.m64"))
    v59_course = list(f59_pads[94515 + 608 : 96515])

    v54_crs = list(i54["slice"][i54["ce_idx"] :])
    r_hs = enter_course_from_edge(
        g, sj, sn_after_41, e_hmc_ssl, 8, 1, k_idle=117,
        fallback_wps=[
            (3380.0, -2662.0, 120.0, False), (3380.0, -1650.0, 180.0, False), (2400.0, -1650.0, 200.0, False),
            (1530.0, -1780.0, 200.0, False), (1420.0, -2580.0, 160.0, False), (750.0, -2670.0, 220.0, False),
            (-200.0, -3100.0, 250.0, False), (-1100.0, -3180.0, 240.0, False), (-2150.0, -2990.0, 240.0, False),
            (-3160.0, -2450.0, 220.0, False), (-3000.0, -1600.0, 200.0, False), (-2994.0, -800.0, 120.0, True),
        ],
        lj_x=720.0,
        lj2_x=-1200.0,
    )
    assert r_hs is not None, "HMC->SSL failed!"
    p_hs_as, sn_as54 = r_hs
    p_hs54_ok = None
    for w54 in range(0, 6):
        load_snapshot(g, sn_as54)
        p_pre = list(p_hs_as) + [_N] * w54
        for _ in range(w54): g.step_game(_N)
        ok_a54, ap54 = press_a_to_enter(g, sj, 8)
        if not ok_a54: continue
        sn_ce54 = save_snapshot(g)
        for oc54 in (0, 1, -1, 2, -2):
            load_snapshot(g, sn_ce54)
            sl54 = v54_crs[oc54:] if oc54 >= 0 else ([_N] * (-oc54) + v54_crs)
            c54: List[jp_core.GamePad] = []
            for pk in sl54 + [_N] * 10:
                g.step_game(pk); c54.append(pk)
                if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[8] & 0x01) and sj.action_timer >= 2:
                    p_hs54_ok = p_pre + ap54 + c54; break
            if p_hs54_ok is not None: break
        if p_hs54_ok is not None: break
    assert p_hs54_ok is not None, "HMC->SSL+V054 failed!"
    load_snapshot(g, sn_after_41)
    for pk in p_hs54_ok: g.step_game(pk)
    log_seg("HMC->SSL+V054", "lj2_hmc_ssl", p_hs54_ok)

    v57_pkg = json.load(open(os.path.join(ROOT, "runs/old_star_opt/scout-5/v057_exact_rng/v057_exact_rng_package.json")))
    v57_course = [jp_core.GamePad(*t) for t in v57_pkg["course_pads"]]
    v57_slots = {int(k): v for k, v in v57_pkg["dials_by_ticks"].items()}
    v57_req_rng = int(v57_pkg["target_l8a1_rng"], 16)
    v57_f_ins = int(v57_pkg["idle_wait_splice_frame"])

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
            for pk in pre_w: g.step_game(pk); ps.append(pk)
            hit_as = False
            for k in range(180):
                if sj.level == 8 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                    hit_as = True; break
                p = _N if (sj.level == 8 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, -2920.0, -560.0, jp_core.A_BTN if (k % 16 < 5) else 0)
                g.step_game(p); ps.append(p)
            if not hit_as: continue
            while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
                g.step_game(_N); ps.append(_N)
            ia_s = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
            if ia_s < 1 or ia_s > 6: ia_s = 1
            d_s = target_act - ia_s
            bd_s = _RT if d_s > 0 else _LT
            for _ in range(abs(d_s)):
                g.step_game(bd_s); ps.append(bd_s)
                for _ in range(12): g.step_game(_N); ps.append(_N)
            ok_a, ap = press_a_to_enter(g, sj, 8)
            if not ok_a: continue
            ps.extend(ap)
            sn_ce = save_snapshot(g)
            found = None
            for oc in (0, 1, -1, 2, -2):
                load_snapshot(g, sn_ce)
                sl = crs_pads[oc:] if oc >= 0 else ([_N] * (-oc) + crs_pads)
                c_p = list(ps)
                for pk in sl + [_N] * 10:
                    g.step_game(pk); c_p.append(pk)
                    if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[8] & bit_req) == bit_req and sj.action_timer >= 2:
                        found = (c_p, int(rng_dist(sj.rng, v57_req_rng))); break
                if found is not None: break
            if found is None: continue
            c_p, rem_at2 = found
            if not match_v57_slot:
                best_res = (0, c_p); break
            for ngp in range(0, 26):
                s_need = rem_at2 - 80 * ngp
                if s_need in v57_slots:
                    sc = len(c_p) + ngp * 52 + int(v57_slots[s_need].get("extra_frames", 0))
                    if best_res is None or sc < best_res[0]: best_res = (sc, c_p)
                    break
            if best_res is not None and best_res[0] <= len(c_p) + 120:
                break
        assert best_res is not None, f"{seg_name} failed!"
        load_snapshot(g, sn_in)
        for pk in best_res[1]: g.step_game(pk)
        log_seg(seg_name, mode_lbl, best_res[1])

    # Run proven v3 SSL order: V058 -> V056 -> V057 (1 GP!) -> V055 -> V059!
    for sk, m_slot in [("V058", False), ("V056", True)]:
        snm, mlbl, tact, cpd, breq = ssl_specs[sk]
        run_ssl_from_exit(snm, mlbl, tact, cpd, breq, match_v57_slot=m_slot)

    sn_pre57 = save_snapshot(g)
    rem_at2 = int(rng_dist(sj.rng, v57_req_rng))
    v57_win = None
    for ngp57 in range(0, 26):
        s_need = rem_at2 - 80 * ngp57
        if s_need not in v57_slots: continue
        hp = [jp_core.GamePad(*t) for t in v57_slots[s_need]["hub_pads"]]
        load_snapshot(g, sn_pre57)
        pre_p = list(hp[:v57_f_ins])
        for pk in pre_p: g.step_game(pk)
        gp_p: List[jp_core.GamePad] = []
        for _ in range(ngp57): gp_p.extend(do_gp(g, sj))
        ent_as: List[jp_core.GamePad] = []
        for pk in hp[v57_f_ins:] + [_N] * 25:
            g.step_game(pk); ent_as.append(pk)
            if sj.level == 8 and sj.area == 2 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
                break
        ia57 = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
        if ia57 < 1 or ia57 > 6: ia57 = 1
        d57 = 2 - ia57
        bd57 = _RT if d57 > 0 else _LT
        for _ in range(abs(d57)):
            g.step_game(bd57); ent_as.append(bd57)
            for _ in range(12): g.step_game(_N); ent_as.append(_N)
        sn_as57 = save_snapshot(g)
        for w57 in range(0, 12):
            load_snapshot(g, sn_as57)
            wp = [_N] * w57
            for _ in range(w57): g.step_game(_N)
            ok_a57, ap57 = press_a_to_enter(g, sj, 8)
            if not ok_a57 or sj.rng != 0x01AF: continue
            sn_ce57 = save_snapshot(g)
            for oc57 in (0, 1, -1):
                load_snapshot(g, sn_ce57)
                sl57 = v57_course[oc57:] if oc57 >= 0 else ([_N] * (-oc57) + v57_course)
                c57: List[jp_core.GamePad] = []
                for pk in sl57 + [_N] * 12:
                    g.step_game(pk); c57.append(pk)
                    if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[8] & 0x60) == 0x60 and sj.action_timer >= 2:
                        v57_win = (pre_p + gp_p + ent_as + wp + ap57 + c57, f"pkg_slot{s_need}_gp{ngp57}_w{w57}"); break
                if v57_win is not None: break
            if v57_win is not None: break
        if v57_win is not None: break
    assert v57_win is not None, f"V057 exact package failed (rem_at2={rem_at2})!"
    load_snapshot(g, sn_pre57)
    for pk in v57_win[0]: g.step_game(pk)
    log_seg("V057_SSL_100c", v57_win[1], v57_win[0])

    for sk in ("V055", "V059"):
        snm, mlbl, tact, cpd, breq = ssl_specs[sk]
        run_ssl_from_exit(snm, mlbl, tact, cpd, breq)
    assert read_save_stars_bytes(sj)[8] == 0x7F and sj.stars == 65 and jp_core.read_u16(sj.base, SF_OFF) == 4

    # 6b. SSL -> HMC (sh_edge) + V045 (balc_sf4->0, 1,050f -> hmc=0x7f, 66*!)
    sn_ssl7 = save_snapshot(g)
    balc_p = None
    for offb in [18, -1, 19, 17, 20, 16, 21, 15, 0]:
        load_snapshot(g, sn_ssl7)
        tp = dismiss_to_idle(g, sj) if offb == -1 else [_N] * offb
        if offb >= 0:
            for _ in range(offb): g.step_game(_N)
        for pk in sh_edge[:372]: g.step_game(pk)
        if sj.level == 6 and sj.area == 3 and 1150.0 <= sj.pos[0] <= 1440.0 and sj.pos[1] > -1100.0:
            balc_p = tp + list(sh_edge[:372]); break
    assert balc_p is not None, "SSL->HMC balcony failed!"
    load_snapshot(g, sn_ssl7)
    for pk in balc_p: g.step_game(pk)
    ok_j45, jp45 = jump_balcony_into_hmc_pool(g, sj)
    assert ok_j45
    while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
        g.step_game(_N); jp45.append(_N)
    ia45 = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
    if ia45 < 1 or ia45 > 6: ia45 = 5
    sel45: List[jp_core.GamePad] = []
    for _ in range(abs(5 - ia45)):
        bd = _RT if (5 - ia45) > 0 else _LT
        g.step_game(bd); sel45.append(bd)
        for _ in range(12): g.step_game(_N); sel45.append(_N)
    ok_a45, ap45 = press_a_to_enter(g, sj, 7)
    assert ok_a45
    sn_ce45 = save_snapshot(g)
    v45_crs = list(hmc_blk[81854:82321])
    p45_crs = None
    for ksf in (38, 40, 36, 42, 44):
        load_snapshot(g, sn_ce45)
        r45 = run_course_with_pause_sf(g, sj, v45_crs, ksf, 0, 6, 3, 6, 0x10)
        if r45 is not None and jp_core.read_u16(sj.base, SF_OFF) == 0:
            p45_crs = r45; break
    assert p45_crs is not None and read_save_stars_bytes(sj)[6] == 0x7F and sj.stars == 66, "SSL->HMC+V045 failed!"
    log_seg("SSL->HMC+V045", "balc_sf4->0", balc_p + jp45 + sel45 + ap45 + p45_crs)

    # 7. HMC -> Lobby (hmc_pool_hub verbatim into L7A2 -> L7A1 -> single Pause sf:0->4 + Exit Course -> 1f before L6A1!)
    sn_after_45 = save_snapshot(g)
    p_hl = None
    for off_hl in (0, 1, -1, 2, -2):
        load_snapshot(g, sn_after_45)
        sl_hl = ([_N] * off_hl + hmc_pool_hub) if off_hl >= 0 else hmc_pool_hub[-off_hl:]
        c_hl: List[jp_core.GamePad] = []
        for pk in sl_hl:
            g.step_game(pk); c_hl.append(pk)
            if sj.level == 7 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                p_hl = c_hl; break
        if p_hl is not None: break
    assert p_hl is not None, "HMC->Lobby hmc_pool_hub failed!"
    while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
        g.step_game(_N); p_hl.append(_N)
    ok_ah, aph = press_a_to_enter(g, sj, 7)
    assert ok_ah, "HMC->Lobby enter L7A1 failed!"
    p_hl.extend(aph)
    for _ in range(70):
        g.step_game(_N); p_hl.append(_N)
        if sj.action == jp_core.ACT_IDLE: break
    sn_l7_idle = save_snapshot(g)
    hit_lob = False
    p_exit_ok: List[jp_core.GamePad] = []
    for dir_sf in (_LT, _RT):
        for pw in (1, 2, 3, 4):
            load_snapshot(g, sn_l7_idle)
            pp_try: List[jp_core.GamePad] = []
            for pk in [_ST] + [_N] * pw + [_DN, _N, _DN, _N, dir_sf, _N, _UP, _N, _A]:
                g.step_game(pk); pp_try.append(pk)
            for _ in range(60):
                sn_pre = save_snapshot(g)
                g.step_game(_N)
                if sj.level == 6 and sj.area == 1:
                    load_snapshot(g, sn_pre)
                    if jp_core.read_u16(sj.base, SF_OFF) == 4:
                        hit_lob = True; p_exit_ok = pp_try
                    break
                pp_try.append(_N)
            if hit_lob: break
        if hit_lob: break
    assert hit_lob and jp_core.read_u16(sj.base, SF_OFF) == 4, "HMC->Lobby single Pause Exit failed!"
    p_hl.extend(p_exit_ok)
    log_seg("HMC->Lobby_Fast", "single_pause_sf4", p_hl)

    # 8. JRB BLOCK (66* -> 72*): Best of J_61 vs J_61_64 (V061 before V062 so sunken ship is afloat!)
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

    g_tmp = gen_jp.create_game()
    s_tmp = jp_core.FastState(g_tmp, jp_core.JP)
    for pk in ch64:
        g_tmp.step_game(pk)
    k65_ce = 0
    for k, pk in enumerate(v65_sl):
        g_tmp.step_game(pk)
        if s_tmp.level == 12 and s_tmp.area == 1 and s_tmp.action == 0x1924:
            k65_ce = k
            break
    v65_crs = v65_sl[k65_ce:]

    v62_pkg = json.load(open(os.path.join(OUT_DIR, "v062_exact_rng_package.json")))
    v62_course = [jp_core.GamePad(*t) for t in v62_pkg["course_pads"]]
    v62_hub_base = [jp_core.GamePad(*t) for t in v62_pkg["dials_by_gt_parity"]["1"]["7668"]["hub_pads"]]
    v62_f_ins = int(v62_pkg["idle_wait_splice_frame"])
    _, p62_s6 = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-6/v062_jrb_100c_s4_fast.m64"))
    _, p63_s6 = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-6/v063_jrb_s2_fast_chain.m64"))
    v63_pads = list(p63_s6[len(p62_s6) :])

    g63 = gen_jp.create_game()
    s63 = jp_core.FastState(g63, jp_core.JP)
    for pk in p62_s6: g63.step_game(pk)
    v63_ce = 0
    for ki63, pk in enumerate(v63_pads):
        g63.step_game(pk)
        if s63.level == 12 and s63.area == 1 and s63.action == 0x1924:
            v63_ce = ki63; break

    def enter_jrb_ci(sn_start: bytes, record: bool = False):
        load_snapshot(g, sn_start)
        ps = [] if record else None
        hit_as = False
        for k in range(180):
            if sj.level == 12 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                hit_as = True; break
            p = _N if (sj.level == 12 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, 4850.0, -430.0, jp_core.A_BTN if (sj.pos[0] > 4100.0 and k % 16 < 5) else 0)
            g.step_game(p)
            if record: ps.append(p)
        if not hit_as: return None
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
            g.step_game(_N)
            if record: ps.append(_N)
        init_a = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
        if init_a < 1 or init_a > 6: init_a = 2
        delta = int(os.environ.get("TA_ACT", "2")) - init_a
        btn_dir = _RT if delta > 0 else _LT
        for _ in range(abs(delta)):
            g.step_game(btn_dir)
            if record: ps.append(btn_dir)
            for _ in range(12):
                g.step_game(_N)
                if record: ps.append(_N)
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
            for _ in range(gt_w): g.step_game(_N)
            g.step_game(_A)
            ok_e = False; n_w = 0
            for _ in range(40):
                if sj.level == 12 and sj.area == 1 and sj.action == 0x1924:
                    ok_e = True; break
                g.step_game(_N); n_w += 1
            if ok_e and (sj.gt % 2) == 0:
                ps.extend([_N] * gt_w + [_A] + [_N] * n_w)
                return sj.rng, 0, ps
        return None

    def measure_v62_rem(sn_l6a1: bytes) -> Optional[int]:
        load_snapshot(g, sn_l6a1)
        for pk in v62_hub_base[:v62_f_ins]: g.step_game(pk)
        for _ in range(15):
            if sj.action == jp_core.ACT_IDLE: break
            g.step_game(_N)
        rr = enter_jrb_ci(save_snapshot(g))
        return None if rr is None else int(rng_dist(rr[0], 0x4D55))

    def dial_v62_mc(sn_l6a1: bytes) -> Optional[Tuple[int, List[jp_core.GamePad], str]]:
        load_snapshot(g, sn_l6a1)
        pre_idle = list(v62_hub_base[:v62_f_ins])
        for pk in pre_idle: g.step_game(pk)
        while sj.action != jp_core.ACT_IDLE and len(pre_idle) < v62_f_ins + 15:
            g.step_game(_N); pre_idle.append(_N)
        sn_ins0 = save_snapshot(g)
        if enter_jrb_ci(sn_ins0) is None: return None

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
        hit_full_pre = None; hit_meta = ""
        v62_valid = {}
        def _validate_62(hfp):
            load_snapshot(g, sn_l6a1)
            for pk in hfp: g.step_game(pk)
            rec_ = enter_jrb_ci(save_snapshot(g), record=True)
            if rec_ is None or rec_[0] != 0x4D55 or rec_[1] != 0: return None
            load_snapshot(g, sn_l6a1)
            for pk in hfp + rec_[2]: g.step_game(pk)
            f62 = hfp + rec_[2]
            for pk in v62_course:
                n_st = 0
                while sj.level == 12 and (sj.action & 0xFFFFFFFF) == 0x20001305 and n_st < 120:
                    g.step_game(_N); f62.append(_N); n_st += 1
                g.step_game(pk); f62.append(pk)
            if (read_save_stars_bytes(sj)[3] & 0x48) == 0x48 and sj.level == 6 and sj.area == 1:
                return f62
            print(f"      [diag] end lv={sj.level} ar={sj.area} act=0x{sj.action:x} jrb=0x{read_save_stars_bytes(sj)[3]:02x} gt={sj.gt} gt%64={sj.gt%64} f62={len(f62)}", flush=True)
            return None
        for k_idx, kick in enumerate(KICKS):
            load_snapshot(g, sn_ins0)
            bulk_p: List[jp_core.GamePad] = list(kick)
            ok_k = True
            for pk in bulk_p:
                g.step_game(pk)
                if sj.level != 6: ok_k = False; break
            if not ok_k: continue
            rr_k = enter_jrb_ci(save_snapshot(g))
            if rr_k is None: continue
            rem_cur = int(rng_dist(rr_k[0], 0x4D55))
            if rem_cur == 0:
                hit_full_pre = pre_idle + bulk_p; hit_meta = f"mc_k{k_idx}_direct"; break
            if rem_cur > 48000: continue
            while rem_cur > 2450 and len(bulk_p) < 560:
                step_n = max(1, (rem_cur - 2100) // 78)
                load_snapshot(g, sn_ins0)
                for pk in bulk_p: g.step_game(pk)
                for _ in range(step_n):
                    pk_b = _Z if (len(bulk_p) > 0 and len(bulk_p) % 200 == 180) else _N
                    g.step_game(pk_b); bulk_p.append(pk_b)
                rr = enter_jrb_ci(save_snapshot(g))
                if rr is None: rem_cur = 99999; break
                rem_cur = int(rng_dist(rr[0], 0x4D55))
            if rem_cur > 4000: continue
            load_snapshot(g, sn_ins0)
            for pk in bulk_p: g.step_game(pk)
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
                    if sj.pos[0] > 4100.0: act = _LT
                    elif sj.pos[0] < 3300.0: act = _RT
                    for _ in range(rnd_py.randint(1, 3)):
                        if len(seq) >= L: break
                        g.step_game(act); seq.append(act)
                        if sj.level != 6: break
                    if sj.level != 6: break
                if sj.level != 6: continue
                sn_e = save_snapshot(g)
                for nw in range(7):
                    if nw > 0:
                        load_snapshot(g, sn_e)
                        for _ in range(nw): g.step_game(_N)
                        sn_t = save_snapshot(g)
                    else: sn_t = sn_e
                    rr_t = enter_jrb_ci(sn_t)
                    if rr_t is None: break
                    d_t = int(rng_dist(rr_t[0], 0x4D55))
                    if d_t == 0:
                        cand_h = pre_idle + bulk_p + seq + [_N] * nw
                        print(f"    [v62_mc] rng HIT 0x4d55 kick={k_idx} tr={trial} (bulk={len(bulk_p)}f walk={len(seq)+nw}f)", flush=True)
                        f62_ = _validate_62(cand_h)
                        if f62_ is None:
                            print("      course validation FAILED, continuing search", flush=True)
                            continue
                        hit_full_pre = cand_h; v62_valid['f62'] = f62_
                        hit_meta = f"mc_k{k_idx}_b{len(bulk_p)}_w{len(seq)+nw}_t{trial}"
                        print("      course validated *** HIT ***", flush=True)
                        break
                    if d_t > 540: break
                if hit_full_pre is not None: break
            if hit_full_pre is not None: break
        if hit_full_pre is None: return None
        load_snapshot(g, sn_l6a1)
        for pk in hit_full_pre: g.step_game(pk)
        rec = enter_jrb_ci(save_snapshot(g), record=True)
        if rec is None or rec[0] != 0x4D55 or rec[1] != 0: return None
        full62 = v62_valid['f62']
        load_snapshot(g, sn_l6a1)
        for pk in full62: g.step_game(pk)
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
                g.step_game(pk); c_p.append(pk)
                if sj.level == 6 and sj.area == 1 and (read_save_stars_bytes(sj)[3] & bit_req) == bit_req and sj.action_timer >= 2:
                    return c_p, save_snapshot(g)
        return None

    def try_jrb_by_act_dry(sn_in: bytes, target_act: int, crs_pads: List[jp_core.GamePad], bit_req: int, include_trans_frame: bool = True) -> Optional[Tuple[List[jp_core.GamePad], bytes]]:
        load_snapshot(g, sn_in)
        ps = dismiss_to_idle(g, sj)
        hit_a = False
        for k in range(180):
            if sj.level == 12 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                hit_a = True; break
            p = _N if (sj.level == 12 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, 4850.0, -430.0, jp_core.A_BTN if (sj.pos[0] > 4100.0 and k % 16 < 5) else 0)
            g.step_game(p); ps.append(p)
        if not hit_a: return None
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11: g.step_game(_N); ps.append(_N)
        ia = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
        if ia < 1 or ia > 6: ia = 1
        delta = target_act - ia
        bd = _RT if delta > 0 else _LT
        for _ in range(abs(delta)):
            g.step_game(bd); ps.append(bd)
            for _ in range(12): g.step_game(_N); ps.append(_N)
        sn_as = save_snapshot(g)
        for w_gt in (0, 1, 2, 3):
            load_snapshot(g, sn_as)
            psw = list(ps)
            for _ in range(w_gt): g.step_game(_N); psw.append(_N)
            g.step_game(_A); psw.append(_A)
            ok_e = False
            for _ in range(60):
                sn_prev = save_snapshot(g); g.step_game(_N)
                if sj.level == 12 and sj.area == 1 and sj.action == 0x1924:
                    if include_trans_frame: load_snapshot(g, sn_prev)
                    else: psw.append(_N)
                    ok_e = True; break
                psw.append(_N)
            if not ok_e: continue
            sn_ce = save_snapshot(g)
            for oc in (0, 1, -1, 2, -2):
                load_snapshot(g, sn_ce)
                sl = crs_pads[oc:] if oc >= 0 else ([_N] * (-oc) + crs_pads)
                cp = list(psw)
                for pk in sl + [_N] * 12:
                    g.step_game(pk); cp.append(pk)
                    if (read_save_stars_bytes(sj)[3] & bit_req) == bit_req and sj.level == 6 and sj.area == 1 and sj.action_timer >= 2:
                        return cp, save_snapshot(g)
        return None

    print("\n=== JRB SEARCH (J_61 / J_61_64 / J_61_63 / J_61_64_63, V061 first so sunken ship is afloat!) ===", flush=True)
    jrb_cands = []
    load_snapshot(g, sn_lob_pre)
    p61_1: List[jp_core.GamePad] = []
    ok61_1 = False
    for pk in v61_blj_full + [_N] * 10:
        g.step_game(pk); p61_1.append(pk)
        if sj.level == 6 and sj.area == 1 and (read_save_stars_bytes(sj)[3] & 0x01) and sj.action_timer >= 2:
            ok61_1 = True; break
    assert ok61_1, "V061 first failed!"
    sn61_1 = save_snapshot(g)
    rem_61 = measure_v62_rem(sn61_1)
    if rem_61 is not None:
        jrb_cands.append((rem_61 // 75, rem_61, "J_61", sn61_1, [("V061_JRB_S1", "blj_1222f", p61_1)], ["V063", "V064", "V065"]))
    r63_2 = try_jrb_by_act_dry(sn61_1, 2, v63_pads[v63_ce:], 0x02, True)
    if r63_2 is not None:
        p63_2, sn63_2 = r63_2
        rem_6163 = measure_v62_rem(sn63_2)
        if rem_6163 is not None:
            jrb_cands.append((rem_6163 // 75, rem_6163, "J_61_63", sn63_2, [("V061_JRB_S1", "blj_1222f", p61_1), ("V063_JRB_S2", "act2_k295_cleft", p63_2)], ["V064", "V065"]))
    r64_2 = run_jrb_chain_slice(sn61_1, v64_sl, 0x04)
    if r64_2 is not None:
        p64_2, sn64_2 = r64_2
        rem_6164 = measure_v62_rem(sn64_2)
        if rem_6164 is not None:
            jrb_cands.append((rem_6164 // 75, rem_6164, "J_61_64", sn64_2, [("V061_JRB_S1", "blj_1222f", p61_1), ("V064_JRB_S3", "chain_936f", p64_2)], ["V063", "V065"]))
        r63_3 = try_jrb_by_act_dry(sn64_2, 2, v63_pads[v63_ce:], 0x02, True)
        if r63_3 is not None:
            p63_3, sn63_3 = r63_3
            rem_616463 = measure_v62_rem(sn63_3)
            if rem_616463 is not None:
                jrb_cands.append((rem_616463 // 75, rem_616463, "J_61_64_63", sn63_3, [("V061_JRB_S1", "blj_1222f", p61_1), ("V064_JRB_S3", "chain_936f", p64_2), ("V063_JRB_S2", "act2_k295_cleft", p63_3)], ["V065"]))

    # v5: V064-first 179f BLJ candidates (from v3)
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


    # v5: also try V065 (and V063) BEFORE V062 so no RNG-fragile chain slice is needed after V062.
    def _add_chain(tag, sn_in, pre, remaining):
        for nm_c, sl_c, bit_c, lbl_c in (("V064", v64_sl, 0x04, "chain_936f"), ("V065", v65_sl, 0x10, "chain_v65")):
            if nm_c not in remaining:
                continue
            rr = run_jrb_chain_slice(sn_in, sl_c, bit_c)
            if rr is None:
                continue
            p_c, sn_c = rr
            rem_c = [x for x in remaining if x != nm_c]
            pre_c = pre + [(nm_c + "_JRB", lbl_c, p_c)]
            tag_c = tag + "_" + nm_c[1:]
            rm = measure_v62_rem(sn_c)
            if rm is not None:
                jrb_cands.append((rm // 75, rm, tag_c, sn_c, pre_c, rem_c))
            if "V063" in rem_c:
                r3 = try_jrb_by_act_dry(sn_c, 2, v63_pads[v63_ce:], 0x02, True)
                if r3 is not None:
                    p3, sn3 = r3
                    rm3 = measure_v62_rem(sn3)
                    if rm3 is not None:
                        jrb_cands.append((rm3 // 75, rm3, tag_c + "_63", sn3, pre_c + [("V063_JRB_S2", "act2_k295_cleft", p3)], [x for x in rem_c if x != "V063"]))
            _add_chain(tag_c, sn_c, pre_c, rem_c)
    _add_chain("J_61", sn61_1, [("V061_JRB_S1", "blj_1222f", p61_1)], ["V063", "V064", "V065"])
    def post_star(sn_in: bytes, nm_p: str):
        sl_p, crs_p, bit_p, act_p = (v64_sl, v64_crs, 0x04, 3) if nm_p == "V064" else (v65_sl, v65_crs, 0x10, 5)
        rr_p = run_jrb_chain_slice(sn_in, sl_p, bit_p)
        if rr_p is not None:
            return rr_p[0], rr_p[1], f"chain_{len(rr_p[0])}f"
        rr_p = try_jrb_by_act_dry(sn_in, act_p, crs_p, bit_p, True)
        if rr_p is not None:
            return rr_p[0], rr_p[1], f"act{act_p}_dry_{len(rr_p[0])}f"
        return None

    jrb_cands.sort(key=lambda x: (1 if x[1] > 48000 else 0, x[0]))
    if not os.environ.get("TA_ONLY"):
        jrb_cands = [c_ for c_ in jrb_cands if c_[2].startswith("J_61")]
    if os.environ.get("TA_ONLY"):
        _only = os.environ["TA_ONLY"].split(",")
        jrb_cands = [c_ for c_ in jrb_cands if c_[2] in _only]
    print(f"  [JRB] candidates: {[(x[0], x[1], x[2]) for x in jrb_cands]}", flush=True)

    jrb_win = None
    for est_f, rem_s, ord_tag, sn_pre62, pre_segs, post_names in jrb_cands:
        hit62 = dial_v62_mc(sn_pre62)
        if hit62 is not None:
            ef62, p62, tag62 = hit62
            if any(n_ in ("V064", "V065") for n_ in post_names):
                load_snapshot(g, sn_pre62)
                for pk in p62: g.step_game(pk)
                sn_t = save_snapshot(g); okp = True
                for n_ in post_names:
                    if n_ in ("V064", "V065"):
                        rr_ = post_star(sn_t, n_)
                        if rr_ is None: okp = False; break
                        sn_t = rr_[1]
                if not okp:
                    print(f"    [JRB] {ord_tag}: V062 hit but post chain fails, next candidate", flush=True)
                    continue
            jrb_win = (ef62, ord_tag, pre_segs + [("V062_JRB_100c", tag62, p62)], post_names)
            break
    assert jrb_win is not None, "No JRB V062 exact 0x4d55 hit found!"
    ef_j, ord_tag, pre_v62_segs, post_v62_names = jrb_win
    print(f"*** CHOSEN JRB ORDER: {ord_tag} (V062 extra={ef_j:+d}f!) ***", flush=True)

    load_snapshot(g, sn_lob_pre)
    for seg_name, seg_mode, seg_pads in pre_v62_segs:
        for pk in seg_pads: g.step_game(pk)
        log_seg(seg_name, seg_mode, seg_pads)

    def run_jrb_star_by_act(seg_name: str, mode_lbl: str, target_act: int, crs_pads: List[jp_core.GamePad], bit_req: int, include_trans_frame: bool = False) -> None:
        sn_p = save_snapshot(g)
        ps = dismiss_to_idle(g, sj)
        for k in range(180):
            if sj.level == 12 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10: break
            p = _N if (sj.level == 12 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, 4850.0, -430.0, jp_core.A_BTN if (sj.pos[0] > 4100.0 and k % 16 < 5) else 0)
            g.step_game(p); ps.append(p)
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11: g.step_game(_N); ps.append(_N)
        ia = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
        if ia < 1 or ia > 6: ia = 1
        delta = target_act - ia
        bd = _RT if delta > 0 else _LT
        for _ in range(abs(delta)):
            g.step_game(bd); ps.append(bd)
            for _ in range(12): g.step_game(_N); ps.append(_N)
        sn_as = save_snapshot(g)
        p_ok = None
        for w_gt in (0, 1, 2, 3):
            load_snapshot(g, sn_as)
            psw = list(ps)
            for _ in range(w_gt): g.step_game(_N); psw.append(_N)
            g.step_game(_A); psw.append(_A)
            ok_e = False
            for _ in range(60):
                sn_prev = save_snapshot(g); g.step_game(_N)
                if sj.level == 12 and sj.area == 1 and sj.action == 0x1924:
                    if include_trans_frame: load_snapshot(g, sn_prev)
                    else: psw.append(_N)
                    ok_e = True; break
                psw.append(_N)
            if not ok_e: continue
            sn_ce = save_snapshot(g)
            for oc in (0, 1, -1, 2, -2):
                load_snapshot(g, sn_ce)
                sl = crs_pads[oc:] if oc >= 0 else ([_N] * (-oc) + crs_pads)
                cp = list(psw)
                for pk in sl + [_N] * 12:
                    g.step_game(pk); cp.append(pk)
                    if (read_save_stars_bytes(sj)[3] & bit_req) == bit_req and sj.level == 6 and sj.area == 1 and sj.action_timer >= 2:
                        p_ok = cp; break
                if p_ok is not None: break
            if p_ok is not None: break
        assert p_ok is not None, f"{seg_name} failed!"
        load_snapshot(g, sn_p)
        for pk in p_ok: g.step_game(pk)
        log_seg(seg_name, mode_lbl, p_ok)

    for nm in post_v62_names:
        if nm == "V063":
            sn_pre63 = save_snapshot(g)
            p63_ok = None
            for off63 in (0, 1, -1, 2, -2):
                load_snapshot(g, sn_pre63)
                sl63 = ([_N] * off63 + v63_pads) if off63 >= 0 else v63_pads[-off63:]
                for pk in sl63: g.step_game(pk)
                if (read_save_stars_bytes(sj)[3] & 0x02) == 0x02 and sj.level == 6 and sj.area == 1:
                    p63_ok = sl63; break
            if p63_ok is not None:
                load_snapshot(g, sn_pre63)
                for pk in p63_ok: g.step_game(pk)
                log_seg("V063_JRB_S2", "chained_+0f", p63_ok)
            else:
                load_snapshot(g, sn_pre63)
                run_jrb_star_by_act("V063_JRB_S2", "act2_k295_cleft", 2, v63_pads[v63_ce:], 0x02, include_trans_frame=True)
        elif nm == "V061":
            run_jrb_star_by_act("V061_JRB_S1", "act1_from_jrb", 1, v61_crs, 0x01, include_trans_frame=True)
        elif nm == "V064":
            r64 = post_star(save_snapshot(g), "V064")
            assert r64 is not None
            log_seg("V064_JRB_S3", r64[2], r64[0])
        elif nm == "V065":
            r65 = post_star(save_snapshot(g), "V065")
            assert r65 is not None
            log_seg("V065_JRB_S5", r65[2], r65[0])

    if sj.in_save_menu():
        p_dis = dismiss_to_idle(g, sj)
        log_seg("L6A1_Clean_Exit", "dismiss_save_menu", p_dis)

    # 9. STRICT INDEPENDENT CONTINUOUS FRAME-0 JP WASM VERIFICATION!
    out_m64 = os.path.join(OUT_DIR, "fast_basement_jrb_onpace_v5b.m64")
    jp_core.save_m64(out_m64, hdr, compiled)
    fix_jp_m64_header(out_m64)

    hdr_v, pads_v = jp_core.load_m64(out_m64)
    crc_v, cc_v = struct.unpack_from("<IH", hdr_v, 0xE4)
    gv = gen_jp.create_game()
    sv = jp_core.FastState(gv, jp_core.JP)
    for pk in pads_v: gv.step_game(pk)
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
        "anchor": "runs/jp120_pass2/m1_to_v040_fast.m64 (#397 56,416f)",
        "total_frames": len(pads_v),
        "v040_end_frame": v040_end_f,
        "v041_v065_block_frames": block_dur,
        "us_v041_v065_frames": us_block_dur,
        "v041_v065_delta_vs_us": block_dur - us_block_dur,
        "saved_vs_v3_frames": 87304 - len(pads_v),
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
    rep_path = os.path.join(OUT_DIR, "fast_basement_jrb_onpace_v5b_report.json")
    json.dump(rep, open(rep_path, "w"), indent=2)
    print("\n================ FINAL FRAME-0 VERIFIED BASEMENT + JRB V4 ================", flush=True)
    print(f"  Frame-0 Verified : {passed_f0} | crc={hex(crc_v)} cc={hex(cc_v)} sf={sf_v}", flush=True)
    print(f"  Total V000..V065 : {len(pads_v):,}f (v3=87,304f -> SAVED {87304-len(pads_v):,}f!! | v2=88,404f -> SAVED {88404-len(pads_v):,}f!!)", flush=True)
    print(f"  V041..V065 Block : {block_dur:,}f vs US {us_block_dur:,}f (delta = {block_dur - us_block_dur:+d}f!!) | saved vs chain = {chain_block_dur - block_dur:,}f", flush=True)
    print(f"  Stars & Masks    : {sv.stars}* | BBH={rep['bbh_mask']} HMC={rep['hmc_mask']} LLL={rep['lll_mask']} SSL={rep['ssl_mask']} JRB={rep['jrb_mask']}", flush=True)
    print(f"  End State        : L{sv.level}A{sv.area} act=0x{sv.action:x} at={sv.action_timer} sf={sf_v} rng=0x{sv.rng:04x}", flush=True)
    print(f"  Report Saved     : {rep_path}", flush=True)
    if not passed_f0:
        raise RuntimeError("Frame-0 verification FAILED!")


if __name__ == "__main__":
    main()
