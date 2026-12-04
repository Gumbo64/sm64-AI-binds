#!/usr/bin/env python3
"""
Compile Frame-0 Verified On-Pace Basement + JRB v2 (`V000..V065` -> `72*`, 3-Trip Route!).

Upgrades over v1 (`31,515f` block / `89,322f` total):
  - Cuts Basement cross-trips from 6 down to 3 (`HMC -> LLL 7/7 -> SSL 7/7 -> HMC 7/7 + MIPS2`):
    1. V000..V040 Anchor (`57,807f`, `44*`, `sf=4`, `rng=0xa475`).
    2. V042 (`721f`, `sf=4`) -> V043 (`785f`, `sf:4->0`, `hmc=0x05`, `46*`).
    3. `basement_hmc_de_to_lll` (`479f`!) + V048 (`525f`) = `1,004f` (`-464f` vs v1!) -> V049..V052 (`3,247f`, `51*`, `sf:0->4`!).
    4. V053 (`+46f`, RIGHT AT LLL — `0f` extra trip, `53*`, `lll=0x7f 7/7`, ZERO 50* dialog bug!).
    5. `chain/v054` (`864f`, `-389f` vs v1!) -> V057 (`0x01af +11f` via fast SSL shallow-water/GP dial!) ->
       V055 (`-39f`), V056, V058 (`572f`), V059 (`-78f`) (`ssl=0x7f 7/7`, `60*`, `sf=4`).
    6. `SSL->HMC` (`sh_edge` `390f`) -> V044 (`sf:4->0`), V045, V046 (`hmc=0x3d`, `63*`, `sf=0`) ->
       V047 MIPS2 (`verbatim_from_v046`, `817f`, `64*`, lands `[-375,-1151,-3028]` right next to shallow water!).
    7. V047 exit -> shallow-water dive-roll (`8.7 t/f`) -> HMC balcony -> V041 (`0x6c64 cls_01 +1f`, `0` bulk GPs!, `hmc=0x7f 7/7`, `66*`, `sf=0`).
    8. `basement_hmc_de_pause_lobby` + single-Pause `sf:0->4` (`~339f`, `-166f` vs v1!) ->
       `chain/v061` VERBATIM `179f` Lobby BLJ (`1,222f`, `-369f` vs v1!) ->
       V062 (`0x4d55` <= +35f MC across A/B/C/D + `w_as61`) -> V063 (`+0f`) -> `chain/v064 (936f)` -> `chain/v065 (612f)` -> `72*`, `L6A1`, `sf=4`!

Outputs (leaving v1 untouched!):
  - `runs/old_star_opt/scout-5/exact_rng_packages/fast_basement_jrb_onpace_v2.m64`
  - `runs/old_star_opt/scout-5/exact_rng_packages/fast_basement_jrb_onpace_v2_report.json`
"""
import json
import math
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

SF_OFF = jp_core.JP["sSelectionFlags"]
AS_INIT_OFF = jp_core.JP["sInitSelectedActNum"]
_N = jp_core.NEUTRAL_PAD
_A = jp_core.GamePad(jp_core.A_BTN, 0, 0)
_Z = jp_core.GamePad(jp_core.Z_TRIG, 0, 0)
_ST = jp_core.GamePad(jp_core.START_BTN, 0, 0)
_DN = jp_core.GamePad(0, 0, -128)
_UP = jp_core.GamePad(0, 0, 127)
_LT = jp_core.GamePad(0, -128, 0)
_RT = jp_core.GamePad(0, 127, 0)


def press_a_to_enter(g, sj: jp_core.FastState, target_lv: int) -> Tuple[bool, List[jp_core.GamePad]]:
    ps: List[jp_core.GamePad] = [_A]
    g.step_game(_A)
    for _ in range(45):
        if sj.level == target_lv and sj.area == 1 and sj.action == 0x1924:
            return True, ps
        g.step_game(_N)
        ps.append(_N)
    return False, ps


def pause_toggle_sf_pads(target_sf: int) -> List[jp_core.GamePad]:
    lr = _LT if target_sf == 4 else _RT
    return [_ST, _N, _DN, _N, _DN, _N, lr, _ST]


def run_course_with_pause_sf(
    g, sj: jp_core.FastState, course_pads: List[jp_core.GamePad],
    insert_at: int, target_sf: int, want_lv: int, want_ar: int, mask_idx: int, mask_bit: int,
) -> Optional[List[jp_core.GamePad]]:
    tog = pause_toggle_sf_pads(target_sf)
    seq = list(course_pads[:insert_at]) + tog + list(course_pads[insert_at:]) + [_N] * 12
    out: List[jp_core.GamePad] = []
    for pk in seq:
        g.step_game(pk)
        out.append(pk)
        if (
            sj.level == want_lv and sj.area == want_ar
            and sj.action in (0x1926, 0x192b, 0x192c, 0x192d)
            and sj.action_timer >= 2
            and (read_save_stars_bytes(sj)[mask_idx] & mask_bit) == mask_bit
        ):
            return out
    return None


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
            p = _N
        else:
            tx, tz, rad = wps_h[wi]
            if wi < len(wps_h) - 1 and math.hypot(tx - s_sim.pos[0], tz - s_sim.pos[2]) < rad:
                wi += 1
                tx, tz, rad = wps_h[wi]
            btn = jp_core.A_BTN if (s_sim.pos[0] > -220.0 and s_sim.pos[1] < -1120.0 and kw % 16 < 5) else 0
            p = steer_to(s_sim, tx, tz, btn)
        g_sim.step_game(p)
        ps_w.append(p)
    return None


def walk_water_to_ssl_as(g_sim, s_sim) -> Optional[List[jp_core.GamePad]]:
    """Steer Mario from L6A3 shallow water (near [-2700,-1279,-3300]) back into the SSL wall -> L8A2 AS_TMR==11."""
    wps_s = [
        (-2850.0, -2600.0, 220.0),
        (-2918.0, -1600.0, 220.0),
        (-2918.0, -1000.0, 120.0),
        (-2918.0, -600.0, 80.0),
    ]
    wi = 0
    ps: List[jp_core.GamePad] = []
    for k in range(280):
        if s_sim.level == 8 and s_sim.area == 2 and 1 <= jp_core.read_i16(s_sim.base, AS_TMR_OFF) <= 10:
            while jp_core.read_i16(s_sim.base, AS_TMR_OFF) < 11:
                g_sim.step_game(_N)
                ps.append(_N)
            return ps
        if s_sim.level == 8 or (s_sim.action & 0xFFFF) == 0x1300:
            p = _N
        else:
            tx, tz, rad = wps_s[wi]
            if wi < len(wps_s) - 1 and math.hypot(tx - s_sim.pos[0], tz - s_sim.pos[2]) < rad:
                wi += 1
                tx, tz, rad = wps_s[wi]
            btn = jp_core.A_BTN if ((wi == 0 and s_sim.pos[1] < -1200.0 and k % 16 < 5) or (wi >= 2 and k % 16 < 5)) else 0
            p = steer_to(s_sim, tx, tz, btn)
        g_sim.step_game(p)
        ps.append(p)
    return None


def run_hmc_single_from_pool_exit(
    g, sj: jp_core.FastState, sn_exit: bytes, walk_to_l7a2: List[jp_core.GamePad],
    act_num: int, course_pads: List[jp_core.GamePad], star_bit: int,
) -> Tuple[bool, List[jp_core.GamePad]]:
    for off_w in (0, 1, -1, 2, -2):
        load_snapshot(g, sn_exit)
        ps: List[jp_core.GamePad] = []
        w_sl = ([_N] * off_w + walk_to_l7a2) if off_w >= 0 else walk_to_l7a2[-off_w:]
        hit_as = False
        for pk in w_sl:
            g.step_game(pk)
            ps.append(pk)
            if sj.level == 7 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                hit_as = True
                break
        if not hit_as:
            continue
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
            g.step_game(_N)
            ps.append(_N)
        init_a = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
        if init_a < 1 or init_a > 6:
            init_a = 1
        delta = act_num - init_a
        btn_dir = _RT if delta > 0 else _LT
        for _ in range(abs(delta)):
            g.step_game(btn_dir)
            ps.append(btn_dir)
            for _ in range(4):
                g.step_game(_N)
                ps.append(_N)
        ok_a, ap = press_a_to_enter(g, sj, 7)
        if not ok_a:
            continue
        ps.extend(ap)
        sn_ce = save_snapshot(g)
        for oc in (0, 1, -1, 2, -2):
            load_snapshot(g, sn_ce)
            c_p = list(ps)
            c_sl = course_pads[oc:] if oc >= 0 else ([_N] * (-oc) + course_pads)
            for pk in c_sl + [_N] * 12:
                g.step_game(pk)
                c_p.append(pk)
                if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192c, 0x192d) and sj.action_timer >= 2 and (read_save_stars_bytes(sj)[6] & star_bit) == star_bit:
                    return True, c_p
    return False, []


def main():
    t0 = time.time()
    os.makedirs(OUT_DIR, exist_ok=True)
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)

    # 1. Boot verified V000..V040 anchor (57,807f, 44*, sf=4, rng=0xa475)
    v1_path = os.path.join(OUT_DIR, "fast_basement_jrb_onpace.m64")
    hdr, pads_v1 = jp_core.load_m64(v1_path)
    g = gen_jp.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    anchor_pads = list(pads_v1[:57807])
    for pk in anchor_pads:
        g.step_game(pk)
    v040_end_f = len(anchor_pads)
    assert int(sj.stars) == 44 and sj.level == 6 and sj.area == 3 and jp_core.read_u16(sj.base, SF_OFF) == 4
    print(f"[BOOT] V000..V040 Anchor: {v040_end_f:,}f stars={sj.stars} L{sj.level}A{sj.area} rng=0x{sj.rng:04x} sf=4", flush=True)

    compiled: List[jp_core.GamePad] = list(anchor_pads)
    logs: List[Dict[str, Any]] = [
        {"segment": "V000..V040_ANCHOR", "mode": "m1_v27s3+v029..v040", "dur_f": v040_end_f, "cum_frames": v040_end_f, "stars": int(sj.stars), "rng": f"0x{sj.rng:04x}"}
    ]

    def log_seg(name: str, mode: str, pads: List[jp_core.GamePad]):
        compiled.extend(pads)
        sb = read_save_stars_bytes(sj)
        sf_now = int(jp_core.read_u16(sj.base, SF_OFF))
        logs.append({
            "segment": name, "mode": mode, "dur_f": len(pads), "cum_frames": len(compiled),
            "stars": int(sj.stars), "hmc": f"0x{sb[6]:02x}", "lll": f"0x{sb[7]:02x}",
            "ssl": f"0x{sb[8]:02x}", "jrb": f"0x{sb[3]:02x}", "sf": sf_now, "rng": f"0x{sj.rng:04x}",
        })
        print(f"  [OK] {name:20s} ({mode:24s}) dur={len(pads):4d}f cum={len(compiled):6d}f stars={sj.stars:2d} hmc=0x{sb[6]:02x} lll=0x{sb[7]:02x} ssl=0x{sb[8]:02x} jrb=0x{sb[3]:02x} sf={sf_now} rng=0x{sj.rng:04x}", flush=True)

    ch_lens: Dict[int, int] = {}
    for vn in range(40, 66):
        cp = os.path.join(CHAIN, f"v{vn:03d}.m64")
        if os.path.exists(cp):
            _, pp = jp_core.load_m64(cp)
            ch_lens[vn] = len(pp)
    _, ch46 = jp_core.load_m64(os.path.join(CHAIN, "v046.m64"))
    _, ch47 = jp_core.load_m64(os.path.join(CHAIN, "v047.m64"))
    _, ch48 = jp_core.load_m64(os.path.join(CHAIN, "v048.m64"))
    _, ch52 = jp_core.load_m64(os.path.join(CHAIN, "v052.m64"))
    _, ch53 = jp_core.load_m64(os.path.join(CHAIN, "v053.m64"))
    _, ch54 = jp_core.load_m64(os.path.join(CHAIN, "v054.m64"))
    _, ch60 = jp_core.load_m64(os.path.join(CHAIN, "v060.m64"))
    _, ch61 = jp_core.load_m64(os.path.join(CHAIN, "v061.m64"))
    _, ch64 = jp_core.load_m64(os.path.join(CHAIN, "v064.m64"))
    _, ch65 = jp_core.load_m64(os.path.join(CHAIN, "v065.m64"))
    _, pads42 = jp_core.load_m64(os.path.join(CHAIN, "v042.m64"))
    _, hmc_blk = jp_core.load_m64(os.path.join(PASS2_DIR, "hmc_v041_v046_all7_block.m64"))
    _, hmc_de_lll = jp_core.load_m64(os.path.join(ROOT, "runs/hub_matrix/scout-3/basement_hmc_de_to_lll.m64"))
    _, hmc_de_lob = jp_core.load_m64(os.path.join(ROOT, "runs/hub_matrix/scout-3/basement_hmc_de_pause_lobby.m64"))
    _, sh_full = jp_core.load_m64(os.path.join(ROOT, "runs/hub_matrix/scout-3/basement_ssl_to_hmc.m64"))
    sh_edge = sh_full[-531:]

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

    # 2. H1: V043 (785f, sf:4->0, hmc=0x04) -> V044 (733f, sf=0 native!, hmc=0x0c, 46*) -> hmc_de_lll + V048 (1,004f!) -> V049..V052!
    sn40 = save_snapshot(g)
    p43_h1_ok = None
    for off43 in (0, -1, 1, -2, 2):
        load_snapshot(g, sn40)
        sl43 = ([_N] * off43 + list(hmc_blk[80071:80858])) if off43 >= 0 else list(hmc_blk[80071 - off43 : 80858])
        c43: List[jp_core.GamePad] = []
        for pk in sl43:
            g.step_game(pk)
            c43.append(pk)
            if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[6] & 0x04) and sj.action_timer >= 2:
                p43_h1_ok = c43
                break
        if p43_h1_ok is not None:
            break
    assert p43_h1_ok is not None and jp_core.read_u16(sj.base, SF_OFF) == 0, "V043 at hmc=0x00 failed!"
    log_seg("V043_HMC_S3", "hmc_blk_sf4->0", p43_h1_ok)

    sn43_h1 = save_snapshot(g)
    p44_h1_ok = None
    for off44 in (0, 1, -1, 2, -2):
        load_snapshot(g, sn43_h1)
        sl44 = ([_N] * off44 + list(hmc_blk[80856:81595])) if off44 >= 0 else list(hmc_blk[80856 - off44 : 81595])
        c44: List[jp_core.GamePad] = []
        for pk in sl44:
            g.step_game(pk)
            c44.append(pk)
            if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[6] & 0x08) and sj.action == 0x192c and sj.action_timer >= 2:
                p44_h1_ok = c44
                break
        if p44_h1_ok is not None:
            break
    assert p44_h1_ok is not None and jp_core.read_u16(sj.base, SF_OFF) == 0, "V044 in H1 (sf=0 native) failed!"
    load_snapshot(g, sn43_h1)
    for pk in p44_h1_ok:
        g.step_game(pk)
    log_seg("V044_HMC_S4", "hmc_h1_sf0_native", p44_h1_ok)

    sn43 = save_snapshot(g)
    p_lll48_ok = None
    for off_l in (0, 1, -1, 2, -2):
        load_snapshot(g, sn43)
        sl_l = ([_N] * off_l + list(hmc_de_lll[89416:])) if off_l >= 0 else list(hmc_de_lll[89416 - off_l :])
        c_l: List[jp_core.GamePad] = []
        hit_as22 = False
        for pk in sl_l:
            g.step_game(pk)
            c_l.append(pk)
            if sj.level == 22 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                hit_as22 = True
                break
        if not hit_as22:
            continue
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
            g.step_game(_N); c_l.append(_N)
        sn_as22 = save_snapshot(g)
        for w48 in range(0, 16):
            load_snapshot(g, sn_as22)
            c_w = list(c_l) + [_N] * w48
            for _ in range(w48):
                g.step_game(_N)
            ok_a48, ap48 = press_a_to_enter(g, sj, 22)
            if not ok_a48:
                continue
            c_w.extend(ap48)
            sn_l22 = save_snapshot(g)
            for oc48 in (-1, 0, 1, -2, 2):
                load_snapshot(g, sn_l22)
                c48 = list(c_w)
                for pk in ch48[len(ch47) + 47 + oc48 :] + [_N] * 6:
                    g.step_game(pk)
                    c48.append(pk)
                    if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[7] & 0x04) and sj.action_timer >= 2:
                        p_lll48_ok = c48
                        break
                if p_lll48_ok is not None:
                    break
            if p_lll48_ok is not None:
                break
        if p_lll48_ok is not None:
            break
    assert p_lll48_ok is not None, "hmc_de_lll + V048 failed!"
    log_seg("HMC_DE->LLL+V048", "hmc_de_lll_-464f", p_lll48_ok)

    for vi in (49, 50, 51, 52):
        inf = split_visit_segments(gen_jp, os.path.join(CHAIN, f"v{vi:03d}.m64"), ch_lens[vi - 1], snap_cache=snap_cache)
        sn_vi = save_snapshot(g)
        ok_s, m_s, p_s, _ = splice_3f_visit(g, sj, sn_vi, inf, match_ttc_speed=False, wait_step=1, max_wait=24, trim_to_landing=True)
        if not ok_s:
            # Handle 50* dialog cleanly via dismiss_to_idle -> steer into LLL -> select_act -> ce_idx!
            load_snapshot(g, sn_vi)
            ps = dismiss_to_idle(g, sj)
            hit_as = False
            for kw in range(210):
                if sj.level == 22 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                    hit_as = True
                    break
                p = _N if (sj.level == 22 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, -1382.0, -4600.0, jp_core.A_BTN if (kw % 16 < 5) else 0)
                g.step_game(p)
                ps.append(p)
            if hit_as:
                while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
                    g.step_game(_N)
                    ps.append(_N)
                ok_a, ap = select_act_and_enter(g, sj, 22, inf["target_act"] or 2)
                if ok_a:
                    ps.extend(ap)
                    sn_ce = save_snapshot(g)
                    for oc in (0, 1, -1, 2, -2):
                        load_snapshot(g, sn_ce)
                        c_p = list(ps)
                        for pk in inf["slice"][max(0, (inf["ce_idx"] or 0) + oc) :] + [_N] * 10:
                            g.step_game(pk)
                            c_p.append(pk)
                            if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and star_mask_superset(read_save_stars_bytes(sj), inf["delta_mask"]):
                                ok_s = True
                                m_s = f"ci_50*_oc{oc:+d}"
                                p_s = c_p
                                break
                        if ok_s:
                            break
        assert ok_s, f"V{vi:03d} failed"
        log_seg(f"V{vi:03d}_LLL", m_s, p_s)
    assert read_save_stars_bytes(sj)[7] == 0x2F and jp_core.read_u16(sj.base, SF_OFF) == 4

    # 3. V053 (+46f) RIGHT AT LLL (0f extra trip!, 51* -> 53*, ZERO 50* dialog bug!) -> chain/v054 (864f, -389f!)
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
    ACTS53 = [_N, _RT, _LT, _UP, _DN, jp_core.GamePad(0, 90, 90), jp_core.GamePad(0, -90, 90), _A, jp_core.GamePad(jp_core.B_BTN, 0, 0), _Z]
    for i_r in range(300):
        L_r = rnd53.randint(3, 28)
        seq_r: List[jp_core.GamePad] = []
        while len(seq_r) < L_r:
            a_r = rnd53.choice(ACTS53)
            h_r = rnd53.randint(1, 3)
            seq_r.extend([a_r] * min(h_r, L_r - len(seq_r)))
        v53_cands.append((f"mc{i_r}", seq_r))

    v54_sl = list(ch54[len(ch53) :])
    seen_r53 = set()
    best_53_54 = None  # (score, tag53, full53, p54, rem57_at_54, sn54)
    print("\n=== V053 (0f trip, 51*->53*!) + chain/v054 (864f!) SEARCH ===", flush=True)
    for ntag, npads in v53_cands:
        load_snapshot(g, sn_53_idle)
        p_ent = list(npads)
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
        for pk in v53_course + [_N] * 10:
            g.step_game(pk)
            c53.append(pk)
            if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and read_save_stars_bytes(sj)[7] == 0x7F:
                passed53 = True
                break
        if not passed53:
            continue
        full53 = v53_pre_idle + p_ent + ap53 + ent_a + c53
        sn53 = save_snapshot(g)
        # Chain chain/v054 verbatim (864f!)
        p54_ok = None
        sn54 = None
        for off54 in (0, 1, -1, 2, -2, 3, -3):
            load_snapshot(g, sn53)
            sl54 = ([_N] * off54 + v54_sl) if off54 >= 0 else v54_sl[-off54:]
            c54: List[jp_core.GamePad] = []
            for pk in sl54 + [_N] * 8:
                g.step_game(pk)
                c54.append(pk)
                if sj.level == 6 and sj.area == 3 and (read_save_stars_bytes(sj)[8] & 0x01) and sj.action_timer >= 2:
                    p54_ok = c54
                    sn54 = save_snapshot(g)
                    break
            if p54_ok is not None:
                break
        if p54_ok is None or sn54 is None:
            continue
        rem57 = int(rng_dist(sj.rng, 0x01AF))
        # Exact measured direct SSL tick deltas: V058=1739, V056=2096, V058+V056=3835, V059=3979, V055=6294
        sub_sums = [0, 1739, 2096, 3835, 3979, 5718, 6075, 6294]
        best_res57 = 99999
        for ss in sub_sums:
            rr = (rem57 - ss) % 65114
            if 102 <= rr <= 800 and rr < best_res57:
                best_res57 = rr
        pen57 = (best_res57 - 102) // 3 if best_res57 <= 420 else (best_res57 // 2 if best_res57 <= 800 else (rem57 // 8 if rem57 <= 6000 else 5000))
        score = len(full53) + len(p54_ok) + pen57
        print(f"  [V053+V054 PASS] {ntag}_gt{nw} v53={len(full53)}f v54={len(p54_ok)}f exit=0x{sj.rng:04x} rem57={rem57}t best_res={best_res57}t", flush=True)
        if best_53_54 is None or score < best_53_54[0]:
            best_53_54 = (score, f"{ntag}_gt{nw}_r{r53_ce:04x}", full53, p54_ok, rem57, sn54)
        if best_res57 <= 220 and len(full53) <= 2320:
            break
    assert best_53_54 is not None, f"V053+V054 failed! (seen={len(seen_r53)})"
    _, tag53, full53, p54_ok, rem57_54, sn54 = best_53_54
    load_snapshot(g, sn_after_52)
    for pk in full53:
        g.step_game(pk)
    log_seg("V053_LLL_100c", tag53, full53)
    for pk in p54_ok:
        g.step_game(pk)
    log_seg("LLL->SSL+V054", "chain_864f_-389f", p54_ok)

    # 4 & 5. ZERO-WATER-DETOUR SSL 7/7! Measure true tick deltas of V055/V056/V058/V059 from V054 exit and pick optimal pre-V057 subset!
    v57_pkg = json.load(open(os.path.join(ROOT, "runs/old_star_opt/scout-5/v057_exact_rng/v057_exact_rng_package.json")))
    v57_course = [jp_core.GamePad(*t) for t in v57_pkg["course_pads"]]
    v57_f_ins = int(v57_pkg["idle_wait_splice_frame"])
    v57_slots = sorted(int(k) for k in v57_pkg["dials_by_ticks"].keys())
    ssl_walk_base = [jp_core.GamePad(*t) for t in v57_pkg["dials_by_ticks"]["102"]["hub_pads"][v57_f_ins:]]

    i55 = split_visit_segments(gen_jp, os.path.join(ROOT, "runs/old_star_opt/scout-2/v055_opt.m64"), ch_lens[54], snap_cache=snap_cache)
    i56 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v056.m64"), ch_lens[55], snap_cache=snap_cache)
    i58 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v058.m64"), ch_lens[57], snap_cache=snap_cache)
    _, f59_pads = jp_core.load_m64(os.path.join(PASS2_DIR, "fast_v059_66star_ssl7.m64"))
    v59_course = list(f59_pads[94515 + 608 : 96515])

    ssl_specs = {
        "V055": ("V055_SSL_S5", "opt_-39f", 5, list(i55["slice"][i55["ce_idx"] :]), 0x10),
        "V056": ("V056_SSL_S3", "chain", 3, list(i56["slice"][i56["ce_idx"] :]), 0x04),
        "V058": ("V058_SSL_S2", "direct_572f", 2, list(i58["slice"][i58["ce_idx"] :]), 0x02),
        "V059": ("V059_SSL_S4", "opt_-78f", 2, v59_course, 0x08),
    }

    def run_ssl_from_exit(seg_name: str, mode_lbl: str, target_act: int, course_pads: List[jp_core.GamePad], bit_req: int, dry_run: bool = False, want_mod4_for_v57: bool = False):
        sn_in = save_snapshot(g)
        r_start = int(sj.rng)
        ps = dismiss_to_idle(g, sj)
        g.step_game(_N)
        ps.append(_N)
        hit_as = False
        for pk in ssl_walk_base + [_N] * 35:
            g.step_game(pk)
            ps.append(pk)
            if sj.level == 8 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                hit_as = True
                break
        assert hit_as, f"{seg_name} walk to L8A2 failed"
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
            g.step_game(_N)
            ps.append(_N)
        sn_as_ssl = save_snapshot(g)
        init_a = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
        if init_a < 1 or init_a > 6:
            init_a = 1
        delta = target_act - init_a
        bdir = _RT if delta > 0 else _LT
        sel_pads_ssl: List[jp_core.GamePad] = []
        for _ in range(abs(delta)):
            sel_pads_ssl.append(bdir)
            sel_pads_ssl.extend([_N] * 4)

        # When want_mod4_for_v57 is True, test tiny pre-entry wiggles BEFORE entering SSL so exit at2 rng lands on v57_slots + 80*k!
        pre_cands: List[List[jp_core.GamePad]] = (
            [[]]
            + [[d] * h + [_N] * 6 for h in (1, 2, 3, 4, 5, 6, 7, 8, 9, 10) for d in (_RT, _LT, _UP, _DN)]
            + [[jp_core.GamePad(jp_core.B_BTN, 0, 0)] + [_N] * h for h in (8, 12, 16)]
        ) if want_mod4_for_v57 else [[]]
        p_done = None
        p_fallback = None
        best_v57_k = 999
        for pre_wig in pre_cands:
            load_snapshot(g, sn_in)
            ps_w = dismiss_to_idle(g, sj)
            for pk in pre_wig:
                g.step_game(pk)
                ps_w.append(pk)
            g.step_game(_N)
            ps_w.append(_N)
            hit_as_w = False
            if not pre_wig:
                for pk in ssl_walk_base + [_N] * 35:
                    g.step_game(pk)
                    ps_w.append(pk)
                    if sj.level == 8 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                        hit_as_w = True
                        break
            else:
                for kw_s in range(170):
                    if sj.level == 8 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                        hit_as_w = True
                        break
                    pw_s = _N if (sj.level == 8 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, -2918.0, -600.0, jp_core.A_BTN if (kw_s % 16 < 5) else 0)
                    g.step_game(pw_s)
                    ps_w.append(pw_s)
            if not hit_as_w:
                continue
            while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
                g.step_game(_N)
                ps_w.append(_N)
            init_a = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
            if init_a < 1 or init_a > 6:
                init_a = 1
            delta = target_act - init_a
            bdir = _RT if delta > 0 else _LT
            for _ in range(abs(delta)):
                g.step_game(bdir)
                ps_w.append(bdir)
                for _ in range(4):
                    g.step_game(_N)
                    ps_w.append(_N)
            ok_a, ap = press_a_to_enter(g, sj, 8)
            if not ok_a:
                continue
            ps_w.extend(ap)
            sn_ce = save_snapshot(g)
            cand_p = None
            for oc in (0, 1, -1, 2, -2):
                load_snapshot(g, sn_ce)
                c_p = list(ps_w)
                c_sl = course_pads[oc:] if oc >= 0 else ([_N] * (-oc) + course_pads)
                for pk in c_sl + [_N] * 12:
                    g.step_game(pk)
                    c_p.append(pk)
                    if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and (read_save_stars_bytes(sj)[8] & bit_req) == bit_req:
                        cand_p = c_p
                        break
                if cand_p is not None:
                    break
            if cand_p is None:
                continue
            if not want_mod4_for_v57:
                p_done = cand_p
                break
            if p_fallback is None:
                p_fallback = cand_p
            rem_at2_c = int(rng_dist(sj.rng, 0x01AF))
            for k_gp in range(0, 6):
                sl_t = rem_at2_c - 80 * k_gp
                if sl_t in v57_slots:
                    if k_gp < best_v57_k:
                        best_v57_k = k_gp
                        p_done = cand_p
                        print(f"    [v57_slot_match {seg_name} pre={len(pre_wig)}f] rem_at2={rem_at2_c} = slot {sl_t} + {k_gp} GPs!!", flush=True)
                    break
            if best_v57_k <= 1:
                break
        if p_done is None and want_mod4_for_v57:
            p_done = p_fallback
        assert p_done is not None, f"{seg_name} course failed!"
        dticks = int(rng_dist(r_start, int(sj.rng)))
        if dry_run:
            load_snapshot(g, sn_in)
            return dticks
        load_snapshot(g, sn_in)
        for pk in p_done:
            g.step_game(pk)
        log_seg(seg_name, mode_lbl, p_done)
        return dticks

    # Dynamically measure true direct tick deltas of all 4 SSL stars!
    ssl_dt: Dict[str, int] = {}
    for sk, (snm, mlbl, tact, cpd, breq) in ssl_specs.items():
        ssl_dt[sk] = run_ssl_from_exit(snm, mlbl, tact, cpd, breq, dry_run=True)
    print(f"  [SSL true tick deltas] {ssl_dt} | rem57_54={rem57_54}t", flush=True)

    # Enumerate ALL 16 subsets of {V055,V056,V058,V059} to minimize rem57 >= 102!
    all_ssl_keys = ["V055", "V056", "V058", "V059"]
    pre_ssl_chosen: List[str] = []
    best_pre_err = 999999
    for mask in range(16):
        sub = [all_ssl_keys[i] for i in range(4) if (mask >> i) & 1]
        s_t = sum(ssl_dt[k] for k in sub)
        rr = (rem57_54 - s_t) % 65114
        if 102 <= rr <= 1600 and rr < best_pre_err:
            best_pre_err = rr
            pre_ssl_chosen = sub
    post_ssl_chosen = [k for k in all_ssl_keys if k not in pre_ssl_chosen]
    print(f"\n=== SSL ORDER: pre_V057={pre_ssl_chosen} (est_rem={best_pre_err}t) -> V057 -> post_V057={post_ssl_chosen} ===", flush=True)
    for idx_sk, sk in enumerate(pre_ssl_chosen):
        snm, mlbl, tact, cpd, breq = ssl_specs[sk]
        run_ssl_from_exit(snm, mlbl, tact, cpd, breq, want_mod4_for_v57=(idx_sk == len(pre_ssl_chosen) - 1))

    sn_v54 = save_snapshot(g)
    rem57_now = int(rng_dist(sj.rng, 0x01AF))
    print(f"\n=== V057 (0x01af +11f) DIRECT SSL WALL DIAL (rem57={rem57_now}t) ===", flush=True)
    v57_win = None  # (dur, full_pads, tag)

    # Fast Path 0 (0.01s!): Exact v57_exact_rng_package splice directly from L6A3 at2 (rem57_now == slot + 80*k_gp)!
    for k_gp in range(0, 8):
        sl_t = rem57_now - 80 * k_gp
        if sl_t in v57_slots:
            slot_d = v57_pkg["dials_by_ticks"][str(sl_t)]
            hub_full = [jp_core.GamePad(*t) for t in slot_d["hub_pads"]]
            # Replay hub_full[:v57_f_ins], insert k_gp stationary GPs, then replay hub_full[v57_f_ins:] to L8A2 AS_TMR>=11 + Act 2!
            for off_h in (0, 1, -1):
                load_snapshot(g, sn_v54)
                p_pre = ([_N] * off_h + hub_full[:v57_f_ins]) if off_h >= 0 else hub_full[-off_h:v57_f_ins]
                for pk in p_pre:
                    g.step_game(pk)
                gp_ins: List[jp_core.GamePad] = []
                for _ in range(k_gp):
                    gp_ins.extend(do_gp(g, sj))
                p_tail: List[jp_core.GamePad] = []
                hit_a = False
                for pk in hub_full[v57_f_ins:] + [_N] * 25:
                    g.step_game(pk)
                    p_tail.append(pk)
                    if sj.level == 8 and sj.area == 2 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
                        hit_a = True
                        break
                if not hit_a:
                    continue
                sn_as = save_snapshot(g)
                init_a = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
                if init_a < 1 or init_a > 6:
                    init_a = 1
                d_a = 2 - init_a
                bd = _RT if d_a > 0 else _LT
                sel_a: List[jp_core.GamePad] = []
                for _ in range(abs(d_a)):
                    sel_a.append(bd)
                    sel_a.extend([_N] * 4)
                for gt_w in range(0, 22):
                    load_snapshot(g, sn_as)
                    ap = [_N] * gt_w + sel_a
                    for pk in ap:
                        g.step_game(pk)
                    ok_e, ent = press_a_to_enter(g, sj, 8)
                    if not ok_e or sj.rng != 0x01AF:
                        continue
                    sn_ce = save_snapshot(g)
                    for o57 in (0, 1, -1):
                        load_snapshot(g, sn_ce)
                        sl57 = v57_course[o57:] if o57 >= 0 else ([_N] * (-o57) + v57_course)
                        c57: List[jp_core.GamePad] = []
                        for pk in sl57 + [_N] * 10:
                            g.step_game(pk)
                            c57.append(pk)
                            if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and (read_save_stars_bytes(sj)[8] & 0x60) == 0x60:
                                full = p_pre + gp_ins + p_tail + ap + ent + c57
                                v57_win = (len(full), full, f"pkg_slot{sl_t}_gp{k_gp}_gt{gt_w}")
                                print(f"  *** V057 EXACT PACKAGE HIT! {v57_win[2]} dur={v57_win[0]}f (ZERO WATER DETOUR!) ***", flush=True)
                                break
                        if v57_win is not None:
                            break
                    if v57_win is not None:
                        break
                if v57_win is not None:
                    break
            if v57_win is not None:
                break

    # Fast Path A: Direct SSL wall dial ONLY when rem57_now <= 520 (otherwise water dive-roll at 9t/f is both faster & 100x quicker to find!)
    if v57_win is None and rem57_now <= 520:
        load_snapshot(g, sn_v54)
        pre_i57 = dismiss_to_idle(g, sj)
        sn_i57 = save_snapshot(g)
        rem_i57 = int(rng_dist(sj.rng, 0x01AF))
        print(f"  [V057 direct] ACT_IDLE rem57={rem_i57}t (package slots={v57_slots[0]}..{v57_slots[-1]})", flush=True)

        def try_v57_slot_from_idle(sn_base: bytes, pre_p: List[jp_core.GamePad], tag_p: str):
            load_snapshot(g, sn_base)
            r_cur = int(rng_dist(sj.rng, 0x01AF))
            if r_cur not in v57_slots:
                return None
            slot_d = v57_pkg["dials_by_ticks"][str(r_cur)]
            hub_tail = [jp_core.GamePad(*t) for t in slot_d["hub_pads"][v57_f_ins:]]
            p_walk: List[jp_core.GamePad] = []
            hit_a = False
            for pk in hub_tail:
                g.step_game(pk)
                p_walk.append(pk)
                if sj.level == 8 and sj.area == 2 and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11:
                    hit_a = True
                    break
            if not hit_a:
                return None
            sn_as = save_snapshot(g)
            init_a = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
            if init_a < 1 or init_a > 6:
                init_a = 1
            d_a = 2 - init_a
            bd = _RT if d_a > 0 else _LT
            sel_a: List[jp_core.GamePad] = []
            for _ in range(abs(d_a)):
                sel_a.append(bd)
                sel_a.extend([_N] * 4)
            for gt_w in range(0, 22):
                load_snapshot(g, sn_as)
                ap = [_N] * gt_w + sel_a
                for pk in ap:
                    g.step_game(pk)
                ok_e, ent = press_a_to_enter(g, sj, 8)
                if not ok_e or sj.rng != 0x01AF:
                    continue
                sn_ce = save_snapshot(g)
                for o57 in (0, 1, -1):
                    load_snapshot(g, sn_ce)
                    sl57 = v57_course[o57:] if o57 >= 0 else ([_N] * (-o57) + v57_course)
                    c57: List[jp_core.GamePad] = []
                    for pk in sl57 + [_N] * 10:
                        g.step_game(pk)
                        c57.append(pk)
                        if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and (read_save_stars_bytes(sj)[8] & 0x60) == 0x60:
                            full = pre_p + p_walk + ap + ent + c57
                            return (len(full), full, f"{tag_p}_slot{r_cur}_gt{gt_w}_o{o57}")
            return None

        ngp_min = max(0, (rem_i57 - 480) // 80)
        ngp_max = min(20, max(ngp_min + 4, (rem_i57 - 102) // 80 + 2))
        # Also include clean held-input dust primitives (dive, jump, skid, walk 3..10f) to burn 4..180t in 10..40f!
        SSL_PRIMS: List[List[jp_core.GamePad]] = [
            [_RT] * 2 + [_N] * 6,
            [_LT] * 2 + [_N] * 6,
            [_UP] * 2 + [_N] * 6,
            [_DN] * 2 + [_N] * 6,
            [_RT] * 4 + [_N] * 8,
            [_LT] * 4 + [_N] * 8,
            [_UP] * 4 + [_N] * 8,
            [_DN] * 4 + [_N] * 8,
            [_RT] * 8 + [_LT] * 5 + [_N] * 8,
            [_LT] * 8 + [_RT] * 5 + [_N] * 8,
            [_UP] * 8 + [_DN] * 5 + [_N] * 8,
            [jp_core.GamePad(jp_core.B_BTN, 127, 0)] * 2 + [_RT] * 3 + [_N] * 16,
            [jp_core.GamePad(jp_core.B_BTN, -128, 0)] * 2 + [_LT] * 3 + [_N] * 16,
            [jp_core.GamePad(jp_core.B_BTN, 0, 127)] * 2 + [_UP] * 3 + [_N] * 16,
            [jp_core.GamePad(jp_core.A_BTN, 127, 0)] * 3 + [_N] * 18,
            [jp_core.GamePad(jp_core.A_BTN, -128, 0)] * 3 + [_N] * 18,
            [jp_core.GamePad(jp_core.A_BTN, 0, 0)] * 3 + [_N] * 20,
            [_Z] * 2 + [jp_core.GamePad(jp_core.Z_TRIG | jp_core.B_BTN, 127, 0)] * 2 + [_N] * 14,
            [jp_core.GamePad(jp_core.B_BTN, 0, 0)] + [_N] * 12,
        ]
        # First pass (0.05s!): check ALL ngp in [0..ngp_max] against pre-built v57_slots BEFORE running any slow BFS!
        # Wait 1f neutral after dismiss_to_idle so the very first GP always jumps cleanly (+80t, no wasted no-op GP!).
        load_snapshot(g, sn_i57)
        g.step_game(_N)
        sn_i57_gp = save_snapshot(g)
        pre_i57_gp = pre_i57 + [_N]
        for ngp in range(0, ngp_max + 1):
            load_snapshot(g, sn_i57_gp if ngp > 0 else sn_i57)
            gp_p: List[jp_core.GamePad] = []
            for _ in range(ngp):
                gp_p.extend(do_gp(g, sj))
            sn_g = save_snapshot(g)
            r_g = int(rng_dist(sj.rng, 0x01AF))
            if r_g in v57_slots:
                res = try_v57_slot_from_idle(sn_g, (pre_i57_gp if ngp > 0 else pre_i57) + gp_p, f"ssl_gp{ngp}")
                if res is not None:
                    v57_win = res
                    print(f"  *** V057 ZERO-DETOUR SLOT HIT! {v57_win[2]} dur={v57_win[0]}f (ngp={ngp}, r_g={r_g}) ***", flush=True)
                    break
            if r_g < 100 or r_g > 60000:
                break

        # Second pass (only if no direct v57_slot hit): fast held-primitive BFS
        for ngp in ([] if v57_win is not None else range(ngp_min, ngp_max + 1)):
            load_snapshot(g, sn_i57_gp if ngp > 0 else sn_i57)
            gp_p = []
            for _ in range(ngp):
                gp_p.extend(do_gp(g, sj))
            sn_g = save_snapshot(g)
            r_g = int(rng_dist(sj.rng, 0x01AF))
            if r_g in v57_slots:
                res = try_v57_slot_from_idle(sn_g, (pre_i57_gp if ngp > 0 else pre_i57) + gp_p, f"ssl_gp{ngp}")
                if res is not None:
                    v57_win = res
                    print(f"  *** V057 ZERO-DETOUR HIT! {v57_win[2]} dur={v57_win[0]}f ***", flush=True)
                    break
            if 100 <= r_g <= 480:
                import heapq as _hq57

                def walk_ssl_enter_check() -> Tuple[bool, int, List[jp_core.GamePad], bytes, List[jp_core.GamePad]]:
                    hit_a = False
                    pw_l: List[jp_core.GamePad] = []
                    for k_w in range(170):
                        if sj.level == 8 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                            hit_a = True
                            break
                        pw_p = _N if (sj.level == 8 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, -2918.0, -600.0, jp_core.A_BTN if (k_w % 16 < 5) else 0)
                        g.step_game(pw_p)
                        pw_l.append(pw_p)
                    if not hit_a:
                        return False, 99999, [], b"", []
                    while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
                        g.step_game(_N)
                        pw_l.append(_N)
                    sn_as = save_snapshot(g)
                    init_a = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
                    if init_a < 1 or init_a > 6:
                        init_a = 1
                    d_a = 2 - init_a
                    bd = _RT if d_a > 0 else _LT
                    sel_a: List[jp_core.GamePad] = []
                    for _ in range(abs(d_a)):
                        sel_a.append(bd)
                        sel_a.extend([_N] * 4)
                    for pk in sel_a:
                        g.step_game(pk)
                    ok_e, _ = press_a_to_enter(g, sj, 8)
                    if not ok_e:
                        return False, 99999, [], b"", []
                    return True, int(rng_dist(sj.rng, 0x01AF)), pw_l, sn_as, sel_a

                # Fast greedy BFS over held dust primitives right at SSL wall!
                load_snapshot(g, sn_g)
                ok0_57, d0_57, pw0, sn_as0, sel0 = walk_ssl_enter_check()
                pq57: List[Tuple[int, int, bytes, List[jp_core.GamePad]]] = [(d0_57 if ok0_57 else r_g, 0, sn_g, [])]
                vis57 = {int(sj.rng)}
                uid57 = 0
                best_d57 = d0_57 if ok0_57 else 99999
                hit57_info = (pw0, sn_as0, sel0, []) if (ok0_57 and d0_57 == 0) else None
                exps57 = 0
                while pq57 and exps57 < 160 and hit57_info is None:
                    cur_d, _, sn_c, cur_mp = _hq57.heappop(pq57)
                    exps57 += 1
                    if len(cur_mp) > 120:
                        continue
                    for prim in SSL_PRIMS:
                        load_snapshot(g, sn_c)
                        for pk in prim:
                            g.step_game(pk)
                        if sj.level != 6 or sj.area != 3 or sj.pos[0] > -2400.0 or sj.pos[2] < -1800.0:
                            continue
                        sn_nx = save_snapshot(g)
                        r_nx = int(sj.rng)
                        ok_w, dw, pwl, sn_as, sel_a = walk_ssl_enter_check()
                        if not ok_w:
                            continue
                        if dw < best_d57:
                            best_d57 = dw
                        if dw == 0:
                            hit57_info = (pwl, sn_as, sel_a, cur_mp + prim)
                            break
                        if dw <= cur_d + 24 and dw < 420 and (r_nx, dw % 4) not in vis57:
                            vis57.add((r_nx, dw % 4))
                            uid57 += 1
                            _hq57.heappush(pq57, (dw, uid57, sn_nx, cur_mp + prim))
                    # Also try 1..14f fine stick jitter if cur_d <= 80!
                    if hit57_info is None and cur_d <= 90:
                        rnd_f = random.Random(9000 + exps57)
                        dirs_f = [_RT, _LT, _UP, _DN, jp_core.GamePad(0, 90, 90), jp_core.GamePad(0, -90, 90), _A, jp_core.GamePad(jp_core.B_BTN, 0, 0), _N]
                        for _ in range(120):
                            load_snapshot(g, sn_c)
                            fm: List[jp_core.GamePad] = []
                            for _ in range(rnd_f.randint(1, 5)):
                                dch = rnd_f.choice(dirs_f)
                                hch = rnd_f.randint(1, 4)
                                for _ in range(hch):
                                    g.step_game(dch)
                                    fm.append(dch)
                            ok_w, dw, pwl, sn_as, sel_a = walk_ssl_enter_check()
                            if not ok_w:
                                continue
                            if dw < best_d57:
                                best_d57 = dw
                            if dw == 0:
                                hit57_info = (pwl, sn_as, sel_a, cur_mp + fm)
                                break
                if hit57_info is not None:
                    pwl, sn_as, sel_a, mp_win = hit57_info
                    for gt_w in range(0, 22):
                        load_snapshot(g, sn_as)
                        ap = [_N] * gt_w + sel_a
                        for pk in ap:
                            g.step_game(pk)
                        ok_e, ent = press_a_to_enter(g, sj, 8)
                        if not ok_e or sj.rng != 0x01AF:
                            continue
                        sn_ce = save_snapshot(g)
                        for o57 in (0, 1, -1):
                            load_snapshot(g, sn_ce)
                            sl57 = v57_course[o57:] if o57 >= 0 else ([_N] * (-o57) + v57_course)
                            c57 = []
                            for pk in sl57 + [_N] * 10:
                                g.step_game(pk)
                                c57.append(pk)
                                if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and (read_save_stars_bytes(sj)[8] & 0x60) == 0x60:
                                    full = pre_i57 + gp_p + mp_win + pwl + ap + ent + c57
                                    v57_win = (len(full), full, f"ssl_bfs_gp{ngp}_m{len(mp_win)}_gt{gt_w}")
                                    print(f"  *** V057 ZERO-DETOUR BFS HIT! {v57_win[2]} dur={v57_win[0]}f ***", flush=True)
                                    break
                            if v57_win is not None:
                                break
                        if v57_win is not None:
                            break
                print(f"  [V057 direct ngp={ngp}] r_g={r_g} best_d57={best_d57} exps={exps57}", flush=True)
                if v57_win is not None:
                    break
            if r_g < 100 or r_g > 60000:
                break

    # Fallback Path B: shallow-water dive-roll (try 0..2 pre-GPs if needed so water entry lands in sweet spot 500..700t!)
    if v57_win is None:
        for ngp_w in (0, 1, 2, 3):
            load_snapshot(g, sn_v54)
            if ngp_w == 0:
                pre_w57 = [_N] * 18 + list(sh_edge[:232])
                for pk in pre_w57:
                    g.step_game(pk)
            else:
                pre_w57 = dismiss_to_idle(g, sj) + [_N]
                g.step_game(_N)
                for _ in range(ngp_w):
                    pre_w57.extend(do_gp(g, sj))
                for pk in sh_edge[:232]:
                    g.step_game(pk)
                    pre_w57.append(pk)
            dr57_p: List[jp_core.GamePad] = []
            rem_w0 = int(rng_dist(sj.rng, 0x01AF))
            print(f"  [V057 water fallback ngp={ngp_w}] pos={[round(x,1) for x in sj.pos]} rng=0x{sj.rng:04x} rem57={rem_w0}t", flush=True)
            if rem_w0 > 6000:
                continue
            for n_dr in range(0, 580):
                sn_cw = save_snapshot(g)
                rem_now = int(rng_dist(sj.rng, 0x01AF))
                if rem_now > 60000:
                    break
                if rem_now <= 1800:
                    p_ret = walk_water_to_ssl_as(g, sj)
                    if p_ret is not None:
                        sn_as57 = save_snapshot(g)
                        init_a57 = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
                        if init_a57 < 1 or init_a57 > 6:
                            init_a57 = 1
                        delta57 = 2 - init_a57
                        bdir57 = _RT if delta57 > 0 else _LT
                        sel57: List[jp_core.GamePad] = []
                        for _ in range(abs(delta57)):
                            sel57.append(bdir57)
                            sel57.extend([_N] * 4)
                        for pk in sel57:
                            g.step_game(pk)
                        ok_e57, _ = press_a_to_enter(g, sj, 8)
                        if ok_e57:
                            d_exact = int(rng_dist(sj.rng, 0x01AF))
                            if d_exact <= 180:
                                print(f"    [w_chk ngp={ngp_w} dr={n_dr}] rem_now={rem_now} d_exact={d_exact}", flush=True)
                            if sj.rng == 0x01AF:
                                for gt_w in range(0, 22):
                                    load_snapshot(g, sn_as57)
                                    ap57 = [_N] * gt_w + sel57
                                    for pk in ap57:
                                        g.step_game(pk)
                                    ok_a57, ent57 = press_a_to_enter(g, sj, 8)
                                    if not ok_a57 or sj.rng != 0x01AF:
                                        continue
                                    sn_ce57 = save_snapshot(g)
                                    for o57 in (0, 1, -1):
                                        load_snapshot(g, sn_ce57)
                                        sl57 = v57_course[o57:] if o57 >= 0 else ([_N] * (-o57) + v57_course)
                                        c57 = []
                                        for pk in sl57 + [_N] * 10:
                                            g.step_game(pk)
                                            c57.append(pk)
                                            if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and (read_save_stars_bytes(sj)[8] & 0x60) == 0x60:
                                                full57 = pre_w57 + list(dr57_p) + p_ret + ap57 + ent57 + c57
                                                v57_win = (len(full57), full57, f"water_gp{ngp_w}_dr{n_dr}_gt{gt_w}_o{o57}")
                                                break
                                        if v57_win is not None:
                                            break
                                    if v57_win is not None:
                                        break
                            elif 1 <= d_exact <= 180:
                                rnd57 = random.Random(1000 + ngp_w * 10000 + n_dr)
                                ACTS57 = [_N, _RT, _LT, _UP, _DN, _A, jp_core.GamePad(jp_core.B_BTN, 0, 0), _Z]
                                for _ in range(400):
                                    load_snapshot(g, sn_cw)
                                    m_seq: List[jp_core.GamePad] = []
                                    Lm = rnd57.randint(1, 22)
                                    while len(m_seq) < Lm:
                                        am = rnd57.choice(ACTS57)
                                        hm = rnd57.randint(1, 3)
                                        for _ in range(min(hm, Lm - len(m_seq))):
                                            g.step_game(am)
                                            m_seq.append(am)
                                    pr2 = walk_water_to_ssl_as(g, sj)
                                    if pr2 is None:
                                        continue
                                    sn_as2 = save_snapshot(g)
                                    for pk in sel57:
                                        g.step_game(pk)
                                    ok2, _ = press_a_to_enter(g, sj, 8)
                                    if not ok2 or sj.rng != 0x01AF:
                                        continue
                                    for gt_w in range(0, 22):
                                        load_snapshot(g, sn_as2)
                                        ap57 = [_N] * gt_w + sel57
                                        for pk in ap57:
                                            g.step_game(pk)
                                        ok_a57, ent57 = press_a_to_enter(g, sj, 8)
                                        if not ok_a57 or sj.rng != 0x01AF:
                                            continue
                                        sn_ce57 = save_snapshot(g)
                                        for o57 in (0, 1, -1):
                                            load_snapshot(g, sn_ce57)
                                            sl57 = v57_course[o57:] if o57 >= 0 else ([_N] * (-o57) + v57_course)
                                            c57 = []
                                            for pk in sl57 + [_N] * 10:
                                                g.step_game(pk)
                                                c57.append(pk)
                                                if sj.level == 6 and sj.area == 3 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer >= 2 and (read_save_stars_bytes(sj)[8] & 0x60) == 0x60:
                                                    full57 = pre_w57 + list(dr57_p) + m_seq + pr2 + ap57 + ent57 + c57
                                                    v57_win = (len(full57), full57, f"water_gp{ngp_w}_dr{n_dr}_m{Lm}_gt{gt_w}")
                                                    print(f"  *** V057 EXACT 0x01af WATER HIT! {v57_win[2]} dur={len(full57)}f ***", flush=True)
                                                    break
                                            if v57_win is not None:
                                                break
                                        if v57_win is not None:
                                            break
                                    if v57_win is not None:
                                        break
                if v57_win is not None:
                    break
                load_snapshot(g, sn_cw)
                if sj.pos[0] > -2200.0:
                    sx = -127
                elif sj.pos[0] < -2800.0:
                    sx = 127
                else:
                    sx = 127 if (n_dr // 15) % 2 == 0 else -127
                btn = jp_core.B_BTN if (n_dr % 15 == 0) else (jp_core.A_BTN if (n_dr % 15 == 6) else 0)
                p_dr = jp_core.GamePad(btn, sx, 0)
                g.step_game(p_dr)
                dr57_p.append(p_dr)
            if v57_win is not None:
                break

    assert v57_win is not None, "V057 dial failed!"
    load_snapshot(g, sn_v54)
    for pk in v57_win[1]:
        g.step_game(pk)
    log_seg("V057_SSL_100c", v57_win[2], v57_win[1])

    for sk in post_ssl_chosen:
        snm, mlbl, tact, cpd, breq = ssl_specs[sk]
        run_ssl_from_exit(snm, mlbl, tact, cpd, breq)
    assert read_save_stars_bytes(sj)[8] == 0x7F, f"SSL not 7/7: 0x{read_save_stars_bytes(sj)[8]:02x}"

    # 6. SSL -> HMC (sh_edge 390f) -> V044 (+8f sf:4->0), V045, V046 (`hmc=0x3d, 63*, sf=0`) -> V047 MIPS2 (`817f, 64*`)!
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

    ok_j44, jp44 = jump_balcony_into_hmc_pool(g, sj)
    assert ok_j44, "Balcony jump into HMC pool for V044 failed"
    while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
        g.step_game(_N)
        jp44.append(_N)
    # hmc=0x09 -> init_a=2, select Act 5 (3x RIGHT) for V045 (+sf:4->0)!
    init_a45 = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
    if init_a45 < 1 or init_a45 > 6:
        init_a45 = 2
    sel45: List[jp_core.GamePad] = []
    for _ in range(abs(5 - init_a45)):
        bdir45 = _RT if (5 - init_a45) > 0 else _LT
        g.step_game(bdir45)
        sel45.append(bdir45)
        for _ in range(4):
            g.step_game(_N)
            sel45.append(_N)
    ok_a45, ap45 = press_a_to_enter(g, sj, 7)
    assert ok_a45
    sn_ce45 = save_snapshot(g)
    v45_crs = list(hmc_blk[81854:82321])
    p45_crs = None
    for ksf in (38, 40, 36, 42, 44):
        load_snapshot(g, sn_ce45)
        r45 = run_course_with_pause_sf(g, sj, v45_crs, ksf, 0, 6, 3, 6, 0x10)
        if r45 is not None and jp_core.read_u16(sj.base, SF_OFF) == 0:
            p45_crs = r45
            break
    assert p45_crs is not None, "V045 + sf:4->0 failed!"
    log_seg("SSL->HMC+V045", "balc_sf4->0", balc_p + jp44 + sel45 + ap45 + p45_crs)

    # Run V046 (Act 6, sf=0) -> V047 MIPS2 (verbatim from V046 exit!) -> shallow-water burn -> V042 (Act 1, Room 6 != 4, sf:0->4!) -> V041 (sf=4 native!)
    sn_x46 = save_snapshot(g)
    ok_h46, ph46 = run_hmc_single_from_pool_exit(
        g, sj, sn_x46, list(hmc_blk[82318:82541]) + [_N] * 30, 6, list(hmc_blk[82615:83082]), 0x20
    )
    assert ok_h46, "V046_HMC_S6 failed!"
    load_snapshot(g, sn_x46)
    for pk in ph46:
        g.step_game(pk)
    log_seg("V046_HMC_S6", "hmc_act6", ph46)

    # V047 MIPS2 verbatim from V046 exit (`816f`, `62 -> 63*`, exits [-375,-1151,-3028] right at shallow water!)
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
            if (read_save_stars_bytes(sj)[0] & 0x10) and sj.level == 6 and sj.area == 3 and not sj.busy() and not sj.in_save_menu():
                p47_done = c47
                break
        if p47_done is not None:
            break
    assert p47_done is not None, "V047 MIPS2 failed!"
    load_snapshot(g, sn_46)
    for pk in p47_done:
        g.step_game(pk)
    log_seg("V047_MIPS2", "verbatim_from_v046", p47_done)

    # 7. V047 exit -> shallow-water burn -> HMC balcony -> V042 (Act 1, Room 6 != 4, sf:0->4 @ k=39!) -> HMC pool floor dial -> V041 (0x6c64, sf=4 native!)
    p64_dir = os.path.join(ROOT, "runs/old_star_opt/scout-2/v041_phase64_trial")
    v41_manifest = json.load(open(os.path.join(p64_dir, "phase_tails_64.json")))
    v41_pref = bytes_to_pads(open(os.path.join(p64_dir, v41_manifest["shared_prefix_file"]), "rb").read())
    v41_tails = {cid: bytes_to_pads(open(os.path.join(p64_dir, info["file"]), "rb").read()) for cid, info in v41_manifest["class_summary"].items()}
    v42_crs_sf4 = list(pads_v1[58124:58528])
    tog4_v42 = pause_toggle_sf_pads(4)
    v42_seq_sf4 = v42_crs_sf4[:39] + tog4_v42 + v42_crs_sf4[39:]

    def walk_pool_floor_to_l7a2() -> Tuple[bool, List[jp_core.GamePad]]:
        ps_pf: List[jp_core.GamePad] = []
        for kp in range(130):
            if sj.level == 7 and sj.area == 2:
                return True, ps_pf
            p_pf = _N if (sj.level == 7 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, 2050.0, -2660.0, jp_core.A_BTN if (kp % 16 < 5) else 0)
            g.step_game(p_pf)
            ps_pf.append(p_pf)
        return False, ps_pf

    def run_v42_from_balc_to_pool_idle() -> Tuple[bool, List[jp_core.GamePad]]:
        ok_j, jp = jump_balcony_into_hmc_pool(g, sj)
        if not ok_j:
            return False, []
        ps42 = list(jp)
        while jp_core.read_i16(sj.base, AS_TMR_OFF) > 10 and len(ps42) < len(jp) + 35:
            g.step_game(_N); ps42.append(_N)
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11 and len(ps42) < len(jp) + 60:
            g.step_game(_N); ps42.append(_N)
        ia42 = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
        if ia42 < 1 or ia42 > 6:
            ia42 = 1
        d42 = 1 - ia42
        bd42 = _RT if d42 > 0 else _LT
        for _ in range(abs(d42)):
            g.step_game(bd42); ps42.append(bd42)
            for _ in range(4):
                g.step_game(_N); ps42.append(_N)
        ok_a, ap = press_a_to_enter(g, sj, 7)
        if not ok_a:
            return False, []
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
        if sj.pos[1] <= -1275.0:
            break
        p = steer_to(sj, -950.0, -3050.0, 0)
        g.step_game(p)
        pre41.append(p)
    TARGET_L7A2 = 0x6C64
    rem41_w0 = int(rng_dist(sj.rng, TARGET_L7A2))
    v42_block_dt = 4550  # V042 (4344t) + balcony/pool walks (~206t)
    rem_need_water = (rem41_w0 - v42_block_dt) % 65114
    print(f"\n=== V047 -> WATER (~{rem_need_water}t) -> V042 (Room 6, sf:0->4, ~{v42_block_dt}t) -> V041 (0x6c64, sf=4!) | rem41_w0={rem41_w0}t ===", flush=True)

    v41_cands = []
    dr_p: List[jp_core.GamePad] = []
    min_dr = max(10, (rem_need_water - 2200) // 10)
    max_dr = min(1400, max(250, (rem_need_water + 1800) // 7))
    dbg_once = False
    for n_dr in range(0, max_dr + 1):
        if n_dr >= min_dr and (n_dr % 2 == 0 or n_dr >= 920):
            sn_cw = save_snapshot(g)
            pw = walk_water_to_hmc_balc(g, sj)
            if pw is not None:
                ok_42t, p42t = run_v42_from_balc_to_pool_idle()
                if ok_42t:
                    sn_p42 = save_snapshot(g)
                    p_dis = dismiss_to_idle(g, sj)
                    sn_pidle = save_snapshot(g)
                    ok_pf, _ = walk_pool_floor_to_l7a2()
                    if ok_pf:
                        rem_p = int(rng_dist(sj.rng, TARGET_L7A2))
                        if rem_p % 4 == 0 and rem_p <= 700:
                            full_pre41 = pre41 + list(dr_p) + pw + p42t
                            est = len(full_pre41) + (rem_p * 54) // 80
                            print(f"  [V047->V042->0x6c64 HIT dr{n_dr}] pre={len(full_pre41)}f rem41={rem_p:4d} est={est}f", flush=True)
                            v41_cands.append((est, f"dr{n_dr}", rem_p, full_pre41, p_dis, sn_pidle))
                            if rem_p <= 160:
                                break
                        elif 4 <= rem_p <= 280:
                            # Flip mod-4 residue in shallow water (1..5f neutral splash) to unlock 0-GP <=160t V041 dial (-280f!)
                            for w_wat in range(1, 6):
                                load_snapshot(g, sn_cw)
                                for _ in range(w_wat):
                                    g.step_game(_N)
                                pw_w = walk_water_to_hmc_balc(g, sj)
                                if pw_w is None:
                                    continue
                                ok_42w, p42w = run_v42_from_balc_to_pool_idle()
                                if not ok_42w:
                                    continue
                                p_dis_w = dismiss_to_idle(g, sj)
                                sn_pidle_w = save_snapshot(g)
                                ok_pf_w, _ = walk_pool_floor_to_l7a2()
                                if not ok_pf_w:
                                    continue
                                rem_w = int(rng_dist(sj.rng, TARGET_L7A2))
                                if rem_w % 4 == 0 and rem_w <= 220:
                                    full_pre41 = pre41 + list(dr_p) + [_N] * w_wat + pw_w + p42w
                                    est = len(full_pre41) + (rem_w * 54) // 80
                                    print(f"  [V047->V042->0x6c64 HIT dr{n_dr}_w{w_wat}] pre={len(full_pre41)}f rem41={rem_w:4d} est={est}f", flush=True)
                                    v41_cands.append((est, f"dr{n_dr}_w{w_wat}", rem_w, full_pre41, p_dis_w, sn_pidle_w))
                                    if rem_w <= 120:
                                        break
                            if any(c[2] <= 120 for c in v41_cands):
                                break
                        if rem_p > 60000 and n_dr > 1050 and v41_cands:
                            break
            load_snapshot(g, sn_cw)
        if sj.pos[0] > -500.0:
            sx = -127
        elif sj.pos[0] < -1800.0:
            sx = 127
        else:
            sx = 127 if (n_dr // 15) % 2 == 0 else -127
        btn = jp_core.B_BTN if (n_dr % 15 == 0) else (jp_core.A_BTN if (n_dr % 15 == 6) else 0)
        p_dr = jp_core.GamePad(btn, sx, 0)
        g.step_game(p_dr)
        dr_p.append(p_dr)

    v41_cands.sort(key=lambda x: x[0])
    assert v41_cands, f"No V047->V042->0x6c64 candidate found! (rem_need_water={rem_need_water})"

    def run_v41_from_pool_idle_sf4(sn_pidle: bytes) -> Tuple[bool, List[jp_core.GamePad], Dict[str, Any]]:
        """Dial exact L7A2 rng==0x6c64 from HMC pool exit ACT_IDLE (sf==4, Room 6 != 4!), then run V041 natively (0 pause!)!"""
        import heapq as _hq
        TARGET = 0x6C64
        load_snapshot(g, sn_pidle)
        ok0, _ = walk_pool_floor_to_l7a2()
        if not ok0:
            return False, [], {"err": "pool_walk0_fail"}
        rem0 = int(rng_dist(sj.rng, TARGET))
        if rem0 % 4 != 0 or rem0 > 1000:
            return False, [], {"err": f"rem0={rem0}"}
        load_snapshot(g, sn_pidle)
        x0_p, y0_p, z0_p = float(sj.pos[0]), float(sj.pos[1]), float(sj.pos[2])
        bulk_p: List[jp_core.GamePad] = [_N]
        g.step_game(_N)
        ngp_b = max(0, (rem0 - 220) // 80)
        for _ in range(ngp_b):
            bulk_p.extend(do_gp(g, sj))
        sn_ab = save_snapshot(g)
        ok_b, jp_b = walk_pool_floor_to_l7a2()
        if not ok_b:
            return False, [], {"err": "post_bulk_walk_fail"}
        rem_b = int(rng_dist(sj.rng, TARGET))
        print(f"    [v41_pool_dial] pos0=({x0_p:.0f},{y0_p:.0f},{z0_p:.0f}) after {ngp_b} GPs ({len(bulk_p)}f): L7A2 rng=0x{sj.rng:04x} rem={rem_b}", flush=True)

        def apply_prim_pool(kind: str) -> List[jp_core.GamePad]:
            ps: List[jp_core.GamePad] = []
            if kind == "gp":
                return do_gp(g, sj)
            elif kind.startswith("wb_"):
                n = int(kind[3:])
                for _ in range(n): p = steer_to(sj, x0_p + 180.0, z0_p); g.step_game(p); ps.append(p)
                for _ in range(10): g.step_game(_N); ps.append(_N)
            elif kind.startswith("wf_"):
                n = int(kind[3:])
                for _ in range(n): p = steer_to(sj, x0_p - 180.0, z0_p); g.step_game(p); ps.append(p)
                for _ in range(10): g.step_game(_N); ps.append(_N)
            elif kind.startswith("wl_"):
                n = int(kind[3:])
                for _ in range(n): p = steer_to(sj, x0_p, z0_p - 180.0); g.step_game(p); ps.append(p)
                for _ in range(10): g.step_game(_N); ps.append(_N)
            elif kind.startswith("wr_"):
                n = int(kind[3:])
                for _ in range(n): p = steer_to(sj, x0_p, z0_p + 180.0); g.step_game(p); ps.append(p)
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
                g.step_game(jp_core.GamePad(jp_core.B_BTN, 0, 0)); ps.append(jp_core.GamePad(jp_core.B_BTN, 0, 0))
                for _ in range(16): g.step_game(_N); ps.append(_N)
            return ps

        prims = [
            "gp", "skid_b", "dive_b", "cslide", "jhop_b", "punch",
            "wb_2", "wb_4", "wb_6", "wf_2", "wf_4", "wf_6",
            "wl_2", "wl_3", "wl_5", "wr_2", "wr_3", "wr_5",
        ]
        hit_pads: Optional[List[jp_core.GamePad]] = (bulk_p + jp_b) if rem_b == 0 else None
        if hit_pads is None:
            pq = [(rem_b, 0, sn_ab, [])]
            vis = {rem_b}
            uid = 0
            exps = 0
            best_r = rem_b
            while pq and exps < 600:
                cur_rem, _, sn_cur, cur_p = _hq.heappop(pq)
                exps += 1
                if len(cur_p) > 360:
                    continue
                for pr in prims:
                    if pr == "gp" and cur_rem < 84:
                        continue
                    load_snapshot(g, sn_cur)
                    pp = apply_prim_pool(pr)
                    if sj.level != 6 or sj.area != 3 or sj.pos[1] < y0_p - 60.0 or abs(sj.pos[0] - x0_p) > 350.0 or abs(sj.pos[2] - z0_p) > 350.0:
                        continue
                    sn_nxt = save_snapshot(g)
                    ok_t, jp_t = walk_pool_floor_to_l7a2()
                    if not ok_t:
                        continue
                    nr = int(rng_dist(sj.rng, TARGET))
                    if nr == 0:
                        hit_pads = bulk_p + cur_p + pp + jp_t
                        print(f"    [v41_pool_dial] HIT EXACT 0x6c64 in {exps} exps, {len(hit_pads)}f total!", flush=True)
                        break
                    if nr <= cur_rem + 4 and nr < 500 and nr not in vis:
                        vis.add(nr)
                        if nr < best_r:
                            best_r = nr
                        uid += 1
                        _hq.heappush(pq, (nr, uid, sn_nxt, cur_p + pp))
                if hit_pads is not None:
                    break
        if hit_pads is None:
            print(f"    [v41_pool_dial] BFS missed (best_r={best_r} exps={exps})", flush=True)
            return False, [], {"err": f"bfs_missed best_r={best_r}"}
        load_snapshot(g, sn_pidle)
        for pk in hit_pads:
            g.step_game(pk)
        if not (sj.level == 7 and sj.area == 2 and sj.rng == TARGET):
            return False, [], {"err": "l7a2_mismatch"}
        pre_as41: List[jp_core.GamePad] = []
        while jp_core.read_i16(sj.base, AS_TMR_OFF) > 10 and len(pre_as41) < 35:
            g.step_game(_N); pre_as41.append(_N)
        while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11 and len(pre_as41) < 60:
            g.step_game(_N); pre_as41.append(_N)
        sn_l7 = save_snapshot(g)
        init_a41 = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
        if init_a41 < 1 or init_a41 > 6:
            init_a41 = 2
        delta41 = 2 - init_a41
        sel41: List[jp_core.GamePad] = []
        bdir41 = _RT if delta41 > 0 else _LT
        for _ in range(abs(delta41)):
            sel41.append(bdir41); sel41.extend([_N] * 4)
        # sf == 4 ALREADY SET & Room 6 != 4 -> 100% native V041 (ZERO Pause needed!)
        tail_order = ["cls_01_late49_p1f"] + [c for c in v41_tails.keys() if c != "cls_01_late49_p1f"]
        for want_cid in tail_order:
            tail_p = v41_tails[want_cid]
            for w_l7 in range(0, 64):
                load_snapshot(g, sn_l7)
                ap41 = [_N] * w_l7 + sel41
                for pk in ap41:
                    g.step_game(pk)
                if sj.rng != TARGET:
                    continue
                ok_e41, ent41 = press_a_to_enter(g, sj, 7)
                if not ok_e41 or sj.rng != 0x6C64:
                    continue
                gt_m = sj.gt % 64
                if v41_manifest["phases"][str(gt_m)]["tail_class"] != want_cid and v41_manifest["phases"][str((gt_m - 1) % 64)]["tail_class"] != want_cid:
                    continue
                sn_ce41 = save_snapshot(g)
                for oc41 in (0, 1, -1):
                    load_snapshot(g, sn_ce41)
                    pref_use = v41_pref[oc41:] if oc41 >= 0 else ([_N] * (-oc41) + list(v41_pref))
                    st0 = int(sj.stars)
                    for pk in pref_use:
                        g.step_game(pk)
                    for pk in tail_p:
                        g.step_game(pk)
                    sb = read_save_stars_bytes(sj)
                    if int(sj.stars) == st0 + 2 and (sb[6] & 0x42) == 0x42 and sj.level == 6 and sj.area == 3 and jp_core.read_u16(sj.base, SF_OFF) == 4:
                        full_b = hit_pads + pre_as41 + ap41 + ent41 + list(pref_use) + list(tail_p)
                        return True, full_b, {
                            "dial_f": len(hit_pads) + len(pre_as41) + w_l7, "w_l7": w_l7, "tail_class": want_cid,
                            "oc41": oc41, "v41_course_f": len(pref_use) + len(tail_p), "exit_rng": f"0x{sj.rng:04x}",
                        }
        return False, [], {"err": "v41_course_failed"}

    ok41 = False
    for est, tag41, rem_p, full_pre41, p_dis, sn_pidle in v41_cands:
        ok41_t, p41_t, m41_t = run_v41_from_pool_idle_sf4(sn_pidle)
        if ok41_t:
            ok41 = True
            pre41_ch = full_pre41
            p41_ch = p_dis + p41_t
            m41_ch = m41_t
            tag41_ch = tag41
            break
    assert ok41, "V041 exact 0x6c64 dial (from V042 Room 6 sf=4!) failed!"
    load_snapshot(g, sn_v47)
    for pk in pre41_ch:
        g.step_game(pk)
    log_seg("V047->Water+V042", f"room6_sf4_{tag41_ch}", pre41_ch)
    for pk in p41_ch:
        g.step_game(pk)
    assert read_save_stars_bytes(sj)[6] == 0x7F and sj.stars == 66 and jp_core.read_u16(sj.base, SF_OFF) == 4
    log_seg("V041_HMC_100c", f"0x6c64_{m41_ch['tail_class']}", p41_ch)
    print(f"    -> V041 pool_dial={m41_ch['dial_f']}f (w_l7={m41_ch['w_l7']}) course={m41_ch['v41_course_f']}f sf=4!", flush=True)

    # 8. HMC -> Lobby (sf=4 ALREADY SET! Walk ~40f into HMC pool -> L7A1 -> Pause Exit Course = ~300f, -205f vs v1!)
    p_hl_ok = dismiss_to_idle(g, sj)
    for k in range(150):
        if sj.level == 7 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
            break
        p = _N if (sj.level == 7 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, 2050.0, -2660.0, jp_core.A_BTN if (k % 16 < 5) else 0)
        g.step_game(p)
        p_hl_ok.append(p)
    while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
        g.step_game(_N)
        p_hl_ok.append(_N)
    ok_ah, aph = press_a_to_enter(g, sj, 7)
    assert ok_ah, "HMC->Lobby enter L7A1 failed"
    p_hl_ok.extend(aph)
    for _ in range(70):
        g.step_game(_N)
        p_hl_ok.append(_N)
        if sj.action == jp_core.ACT_IDLE:
            break
    # sf is ALREADY 4 -> just Pause -> DOWN (Exit Course) -> A!
    for pk in [_ST, _N, _DN, _N, _A]:
        g.step_game(pk)
        p_hl_ok.append(pk)
    hit_lob = False
    for _ in range(55):
        sn_pre = save_snapshot(g)
        g.step_game(_N)
        if sj.level == 6 and sj.area == 1:
            load_snapshot(g, sn_pre)
            hit_lob = True
            break
        p_hl_ok.append(_N)
    assert hit_lob and jp_core.read_u16(sj.base, SF_OFF) == 4, "HMC->Lobby fast Pause Exit failed!"
    log_seg("HMC->Lobby_Fast", "pool_pause_sf4_-205f", p_hl_ok)

    # 9. JRB BLOCK: 179f BLJ V061 (1,222f, -369f!) + V062 (<= +35f MC!) + V063 (+0f!) + chain V064 (936f) + chain V065 (612f)!
    sn_lob_pre = save_snapshot(g)
    v61_blj_full = list(ch60[len(ch60) - 2 :]) + list(ch61[len(ch60) :])
    load_snapshot(g, sn_lob_pre)
    as61_k = None
    for k, pk in enumerate(v61_blj_full):
        if sj.level == 12 and sj.area == 2 and as61_k is None and jp_core.read_i16(sj.base, AS_TMR_OFF) >= 11 and (pk.button & jp_core.A_BTN):
            as61_k = k
            break
        g.step_game(pk)
    assert as61_k is not None, "V061 179f BLJ failed to reach L12A2!"

    v62_pkg = json.load(open(os.path.join(OUT_DIR, "v062_exact_rng_package.json")))
    v62_course = [jp_core.GamePad(*t) for t in v62_pkg["course_pads"]]
    v62_hub_base = [jp_core.GamePad(*t) for t in v62_pkg["dials_by_gt_parity"]["1"]["7668"]["hub_pads"]]
    v62_f_ins = int(v62_pkg["idle_wait_splice_frame"])
    _, p62_s6 = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-6/v062_jrb_100c_s4_fast.m64"))
    _, p63_s6 = jp_core.load_m64(os.path.join(ROOT, "runs/old_star_opt/scout-6/v063_jrb_s2_fast_chain.m64"))
    v63_pads = list(p63_s6[len(p62_s6):])
    v64_sl = list(ch64[ch_lens[63] :])
    v65_sl = list(ch65[ch_lens[64] :])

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
        delta = 2 - init_a  # V062 course_pads was recorded in Act 2 (ship raised + Act 2 Eel RNG!)
        btn_dir = _RT if delta > 0 else _LT
        for _ in range(abs(delta)):
            g.step_game(btn_dir)
            if record:
                ps.append(btn_dir)
            for _ in range(4):
                g.step_game(_N)
                if record:
                    ps.append(_N)
        sn_as = save_snapshot(g)
        if not record:
            g.step_game(_A)
            ok_e = False
            for _ in range(40):
                if sj.level == 12 and sj.area == 1 and sj.action == 0x1924:
                    ok_e = True
                    break
                g.step_game(_N)
            if ok_e:
                return sj.rng, get_gt(sj) % 2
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
        """Multi-trajectory L6A1 -> L12A1 exact 0x4d55 solver (~5-15s guaranteed!).
        Single sn_b has aquarium-fish RNG dead zones (~35% holes); kicking off with 12 distinct
        tiny moves at sn_ins0 creates 12 independent aquarium trajectories (500 trials = ~4.5s each)."""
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

        _B = jp_core.GamePad(jp_core.B_BTN, 0, 0)
        KICKS = [
            [],
            [_UP, _UP],
            [_DN, _DN],
            [_RT, _RT],
            [_LT, _LT],
            [_A, _N],
            [_B, _N],
            [_Z, _Z],
            [_UP] * 4,
            [_DN] * 4,
            [_A, _N, _N, _N, _N, _N, _Z],
            [_B, _B, _B, _N],
        ]
        ACTS = [
            _N, _N, _UP, _DN, _RT, _LT,
            jp_core.GamePad(0, 90, 90), jp_core.GamePad(0, -90, 90),
            jp_core.GamePad(0, 90, -90), jp_core.GamePad(0, -90, -90),
            _A, _B, _Z,
        ]

        hit_full_pre: Optional[List[jp_core.GamePad]] = None
        hit_meta = ""
        best_d = 99999

        for k_idx in ([9] + [i for i in range(len(KICKS)) if i != 9]):
            kick = KICKS[k_idx]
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
            if rem_cur > 40000:
                continue
            while rem_cur > 2950 and len(bulk_p) < 360:
                step_n = max(1, (rem_cur - 2600) // 78)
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

            lo_L = max(12, int(rem_cur // 84) - 4)
            hi_L = max(lo_L + 8, int(rem_cur // 74) + 2)
            rnd_py = random.Random(1337 + k_idx * 97)
            for trial in range(600):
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
        print(f"    [v62_mc] course failed: L{sj.level}A{sj.area} jrb={hex(read_save_stars_bytes(sj)[3])} stars={sj.stars} coins={sj.coins}", flush=True)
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

    print("\n=== JRB SEARCH (179f BLJ V061 + w_as61 in 0..16 x Orders A/B/C/D -> <=+35f V062 MC!) ===", flush=True)
    jrb_cands = []
    for w_as61 in range(0, 24):
        load_snapshot(g, sn_lob_pre)
        sl61 = v61_blj_full[:as61_k] + [_N] * w_as61 + v61_blj_full[as61_k:]
        p61: List[jp_core.GamePad] = []
        ok61 = False
        for pk in sl61 + [_N] * 10:
            g.step_game(pk)
            p61.append(pk)
            if sj.level == 6 and sj.area == 1 and (read_save_stars_bytes(sj)[3] & 0x01) and sj.action_timer >= 2:
                ok61 = True
                break
        if not ok61:
            continue
        sn61 = save_snapshot(g)
        rem_a = measure_v62_rem(sn61)
        if rem_a is not None and 0 <= rem_a <= 30000:
            jrb_cands.append((w_as61 + rem_a // 75, rem_a, f"A_w{w_as61}", sn61, [("V061_JRB_S1", f"blj_w{w_as61}", p61)], ["V063", "V064", "V065"]))
        r64 = run_jrb_chain_slice(sn61, v64_sl, 0x04)
        if r64 is not None:
            p64, sn64 = r64
            rem_b = measure_v62_rem(sn64)
            if rem_b is not None and 0 <= rem_b <= 30000:
                jrb_cands.append((w_as61 + rem_b // 75, rem_b, f"B_64_w{w_as61}", sn64, [("V061_JRB_S1", f"blj_w{w_as61}", p61), ("V064_JRB_S3", "chain_936f", p64)], ["V063", "V065"]))
            # Skip Order D (69* before V062 triggers 70* dialog mid-course on the 100-coin star!)
        r65 = run_jrb_chain_slice(sn61, v65_sl, 0x10)
        if r65 is not None:
            p65, sn65 = r65
            rem_c = measure_v62_rem(sn65)
            if rem_c is not None and 0 <= rem_c <= 30000:
                jrb_cands.append((w_as61 + rem_c // 75, rem_c, f"C_65_w{w_as61}", sn65, [("V061_JRB_S1", f"blj_w{w_as61}", p61), ("V065_JRB_S5", "chain_612f", p65)], ["V063", "V064"]))
        if len(jrb_cands) >= 8 and min(x[0] for x in jrb_cands) <= 40:
            break

    jrb_cands.sort(key=lambda x: x[0])
    seen_j = set()
    uniq_j = []
    for item in jrb_cands:
        key = (item[2].split("_")[0], int(item[1]))
        if key not in seen_j:
            seen_j.add(key)
            uniq_j.append(item)
    print(f"  [JRB] {len(uniq_j)} unique candidates; top 5: {[(x[0], x[1], x[2]) for x in uniq_j[:5]]}", flush=True)

    jrb_win = None
    for est_f, rem_s, ord_tag, sn_pre62, pre_segs, post_names in uniq_j[:10]:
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

    i64 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v064.m64"), ch_lens[63], snap_cache=snap_cache)
    i65 = split_visit_segments(gen_jp, os.path.join(CHAIN, "v065.m64"), ch_lens[64], snap_cache=snap_cache)

    def run_jrb_post(seg_name: str, sl_ch: List[jp_core.GamePad], info_v: Dict[str, Any], bit_req: int, pre_btn: int):
        sn_p = save_snapshot(g)
        r_fast = run_jrb_chain_slice(sn_p, sl_ch, bit_req)
        if r_fast is not None:
            p_f, _ = r_fast
            load_snapshot(g, sn_p)
            for pk in p_f:
                g.step_game(pk)
            log_seg(seg_name, f"chain_{len(p_f)}f", p_f)
            return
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
        init_a = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
        if init_a < 1 or init_a > 6:
            init_a = 1
        for _ in range(init_a - 1):
            g.step_game(_LT)
            ps.append(_LT)
            for _ in range(4):
                g.step_game(_N)
                ps.append(_N)
        sn_as = save_snapshot(g)
        g.step_game(_A)
        n_w = 0
        for _ in range(40):
            if sj.level == 12 and sj.area == 1 and sj.action == 0x1924:
                break
            g.step_game(_N)
            n_w += 1
        load_snapshot(g, sn_as)
        ap = [_A] + [_N] * max(0, n_w - 1) + [jp_core.GamePad(pre_btn, 0, 0)]
        for pk in ap:
            g.step_game(pk)
        ps.extend(ap)
        sn_ce = save_snapshot(g)
        ok_v = False
        p_done: List[jp_core.GamePad] = []
        for oc in (0, 1, -1):
            load_snapshot(g, sn_ce)
            c_p = list(ps)
            for pk in info_v["slice"][max(0, (info_v["ce_idx"] or 0) + oc) :] + [_N] * 10:
                g.step_game(pk)
                c_p.append(pk)
                if sj.level == 6 and sj.area == 1 and (read_save_stars_bytes(sj)[3] & bit_req) == bit_req and sj.action_timer >= 2:
                    ok_v = True
                    p_done = c_p
                    break
            if ok_v:
                break
        assert ok_v, f"{seg_name} failed!"
        log_seg(seg_name, f"act1_c{pre_btn}", p_done)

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
            if p63_ok is None:
                # Handle 70* dialog in L6A1 after V062 (when Order B/C hits 70* on 8r star!): dismiss -> steer into JRB Act 2 -> replay V063 course!
                g63 = gen_jp.create_game()
                s63 = jp_core.FastState(g63, jp_core.JP)
                for pk in p62_s6:
                    g63.step_game(pk)
                v63_ce = 0
                for ki63, pk in enumerate(v63_pads):
                    g63.step_game(pk)
                    if s63.level == 12 and s63.area == 1 and s63.action == 0x1924:
                        v63_ce = ki63  # include the exact transition frame (k=295 has C-LEFT 0x2!)
                        break
                load_snapshot(g, sn_pre63)
                ps63 = dismiss_to_idle(g, sj)
                for k63 in range(180):
                    if sj.level == 12 and sj.area == 2 and 1 <= jp_core.read_i16(sj.base, AS_TMR_OFF) <= 10:
                        break
                    p63_w = _N if (sj.level == 12 or (sj.action & 0xFFFF) == 0x1300) else steer_to(sj, 4850.0, -430.0, jp_core.A_BTN if (sj.pos[0] > 4100.0 and k63 % 16 < 5) else 0)
                    g.step_game(p63_w); ps63.append(p63_w)
                while jp_core.read_i16(sj.base, AS_TMR_OFF) < 11:
                    g.step_game(_N); ps63.append(_N)
                ia63 = int(jp_core.read_i8(sj.base, AS_INIT_OFF))
                if ia63 < 1 or ia63 > 6:
                    ia63 = 2
                d63 = 2 - ia63
                bd63 = _RT if d63 > 0 else _LT
                for _ in range(abs(d63)):
                    g.step_game(bd63); ps63.append(bd63)
                    for _ in range(4):
                        g.step_game(_N); ps63.append(_N)
                sn_as63 = save_snapshot(g)
                for w_gt63 in (0, 1, 2, 3):
                    load_snapshot(g, sn_as63)
                    ps63_w = list(ps63)
                    for _ in range(w_gt63):
                        g.step_game(_N); ps63_w.append(_N)
                    g.step_game(_A); ps63_w.append(_A)
                    ok_e63 = False
                    for _ in range(60):
                        sn_prev63 = save_snapshot(g)
                        g.step_game(_N)
                        if sj.level == 12 and sj.area == 1 and sj.action == 0x1924:
                            load_snapshot(g, sn_prev63)
                            ok_e63 = True
                            break
                        ps63_w.append(_N)
                    if not ok_e63:
                        continue
                    sn_ce63 = save_snapshot(g)
                    for oc63 in (0, 1, -1, 2, -2, 3, -3):
                        load_snapshot(g, sn_ce63)
                        c63 = list(ps63_w)
                        for pk in v63_pads[max(0, v63_ce + oc63) :] + [_N] * 12:
                            g.step_game(pk); c63.append(pk)
                            if (read_save_stars_bytes(sj)[3] & 0x02) == 0x02 and sj.level == 6 and sj.area == 1 and sj.action_timer >= 2:
                                p63_ok = c63
                                break
                        if p63_ok is not None:
                            break
                    if p63_ok is not None:
                        break
                if p63_ok is None:
                    print(f"    [V063 debug] end state: L{sj.level}A{sj.area} jrb={hex(read_save_stars_bytes(sj)[3])} act={hex(sj.action)} pos={[round(x,1) for x in sj.pos]} stars={sj.stars}", flush=True)
            assert p63_ok is not None, "V063 chain failed!"
            load_snapshot(g, sn_pre63)
            for pk in p63_ok:
                g.step_game(pk)
            log_seg("V063_JRB_S2", "chained_70*_safe", p63_ok)
        elif nm == "V064":
            run_jrb_post("V064_JRB_S3", v64_sl, i64, 0x04, 0x2)
        elif nm == "V065":
            run_jrb_post("V065_JRB_S5", v65_sl, i65, 0x10, 0x1)

    if sj.in_save_menu():
        p_dis = dismiss_to_idle(g, sj)
        log_seg("L6A1_Clean_Exit", "dismiss_save_menu", p_dis)

    # 10. STRICT INDEPENDENT CONTINUOUS FRAME-0 JP WASM VERIFICATION!
    out_m64 = os.path.join(OUT_DIR, "fast_basement_jrb_onpace_v2.m64")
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
        "m1_anchor": "runs/jp120_pass2/m1_33star_v27s3.m64",
        "total_frames": len(pads_v),
        "v040_end_frame": v040_end_f,
        "v041_v065_block_frames": block_dur,
        "us_v041_v065_frames": us_block_dur,
        "v041_v065_delta_vs_us": block_dur - us_block_dur,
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
    rep_path = os.path.join(OUT_DIR, "fast_basement_jrb_onpace_v2_report.json")
    json.dump(rep, open(rep_path, "w"), indent=2)
    print("\n================ FINAL FRAME-0 VERIFIED BASEMENT + JRB V2 ================", flush=True)
    print(f"  Frame-0 Verified : {passed_f0} | crc={hex(crc_v)} cc={hex(cc_v)} sf={sf_v}", flush=True)
    print(f"  Total V000..V065 : {len(pads_v):,}f (v1=89,322f -> SAVED {89322-len(pads_v):,}f!! | chain=120,427f -> SAVED {len(ch65)-len(pads_v):,}f!!)", flush=True)
    print(f"  V041..V065 Block : {block_dur:,}f vs US {us_block_dur:,}f (delta = {block_dur - us_block_dur:+d}f!!) | saved vs chain = {chain_block_dur - block_dur:,}f", flush=True)
    print(f"  Stars & Masks    : {sv.stars}* | BBH={rep['bbh_mask']} HMC={rep['hmc_mask']} LLL={rep['lll_mask']} SSL={rep['ssl_mask']} JRB={rep['jrb_mask']}", flush=True)
    print(f"  End State        : L{sv.level}A{sv.area} act=0x{sv.action:x} at={sv.action_timer} sf={sf_v} rng=0x{sv.rng:04x}", flush=True)
    print(f"  Report Saved     : {rep_path}", flush=True)
    if not passed_f0:
        raise RuntimeError("Frame-0 verification FAILED!")


if __name__ == "__main__":
    main()
