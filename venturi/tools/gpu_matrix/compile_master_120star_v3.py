#!/usr/bin/env python3
"""Compile & Independently Frame-0 Verify Pass-2 Master 120/120★ v3 atop #393 Basement+JRB v3 (87,304f)!

1. Boots #393 `fast_basement_jrb_onpace_v3.m64` (87,304f, -1,100f vs v2, 72★, L6A1 act=0x1926 sf=4 rng=0x18ae).
2. Runs L6A1 JRB-aquarium idle dial (w in 150..185) + V066..V069 + hub201 (or tiny L6A2 trim) ->
   EXACT L36A2 entry rng = 0x8ecc (IDX=39,518) -> V070 S3->slot-60 clone -> V071 -> V072 -> V073
   exiting at EXACT BIT-IDENTICAL 0x7703 (IDX=63,680).
3. Aligns `gt % 64` to #387 (`97686 % 64 == 22`) either by:
   (a) shrinking `V081`'s zero-RNG `L10A2` act-select wait inside `#388` `2F v5` (if `V081` waits enough!), OR
   (b) adding minimal `0..63f` zero-RNG `L36A2` act-select confirm delay on `V073` ->
   100% VERBATIM splice of `#388` `2F v5` + `#344` ZERO-DIAL `V093+V094` + `#374` `3F v4` (`38,465f`)!
4. Independently verifies BOTH `unified_v000_v073_81star_v3_0x8ecc_jp.m64` and
   `master_pass2_120star_jp.m64` continuously from Frame 0 on `baserom.jp.z64` (ZERO RAM edits, JP 0x400 header)!
"""
from __future__ import annotations

import json
import os
import struct
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools"))
from gpu_matrix import ensure_paths
ensure_paths()
sys.path.insert(0, os.path.join(ROOT, "runs/old_star_opt/scout-1/v066_v073_bridge"))
import jp_core as C
import apply_v070_exact as V70
from gpu_matrix.pass2_compiler import OUT_DIR, read_save_stars_bytes
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from sm64_binds import SM64GameGenerator, GamePad

BASE72_V3 = os.path.join(ROOT, "runs/old_star_opt/scout-5/exact_rng_packages/fast_basement_jrb_onpace_v3.m64")
V5_2F_M64 = os.path.join(ROOT, "runs/old_star_opt/scout-6/2f_onpace/fast_2f_all4_onpace_v5.m64")
PREV_MASTER = os.path.join(OUT_DIR, "master_pass2_120star_jp.m64")
OUT_V073 = os.path.join(OUT_DIR, "unified_v000_v073_81star_v3_0x8ecc_jp.m64")
OUT_MASTER = os.path.join(OUT_DIR, "master_pass2_120star_jp.m64")
OUT_REPORT = os.path.join(OUT_DIR, "master_pass2_120star_jp_report.json")


def rng_step(r: int) -> int:
    if r == 0x560A:
        r = 0
    s0 = ((r & 0xFF) << 8) ^ r
    r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xFF80
    return (0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)


IDX = {}
_v = 0
for _i in range(65114):
    IDX[_v] = _i
    _v = rng_step(_v)


def rdist(a: int, b: int) -> int:
    return (IDX[b] - IDX[a]) % 65114


def build_tiny_l6a2_trim(gen, snap69: bytes, h_base):
    g = gen.create_game()
    sj = C.FastState(g, C.JP)
    g.memory.write(g.store, snap69, 0)
    pre107 = list(h_base[:107])
    for p in pre107:
        g.step_game(p)
    snap107 = bytes(g.memory.read(g.store, 0, g.memory.data_len(g.store)))
    best = None
    for n_dives in (0, 1, 2):
        for dive_run_f in (2, 3, 4):
            for dive_slide_f in (4, 6, 8, 10, 12, 15, 18):
                g.memory.write(g.store, snap107, 0)
                dial = []
                for di in range(n_dives):
                    sy = 127 if (di % 2 == 0) else -127
                    for _ in range(dive_run_f):
                        if rdist(sj.rng, 0x8ECC) <= 20:
                            break
                        p = GamePad(0, 0, sy); g.step_game(p); dial.append(p)
                    if rdist(sj.rng, 0x8ECC) > 20:
                        p = GamePad(0x4000, 0, sy); g.step_game(p); dial.append(p)
                        for sf in range(dive_slide_f):
                            if rdist(sj.rng, 0x8ECC) <= 20:
                                break
                            btn = 0x8000 if (sf == dive_slide_f - 1) else 0
                            p = GamePad(btn, 0, 0); g.step_game(p); dial.append(p)
                        for _ in range(16):
                            if sj.action in (0xC400201, 0x4000440, 0x4000443):
                                break
                            p = GamePad(0, 0, 0); g.step_game(p); dial.append(p)
                rem = rdist(sj.rng, 0x8ECC)
                if rem > 64 or rem % 4 != 0:
                    continue
                entered = False
                for _ in range(140):
                    if sj.level == 36 and sj.area == 2:
                        entered = True
                        break
                    rem = rdist(sj.rng, 0x8ECC)
                    if rem > 60000:
                        break
                    dx = -675.0 - sj.pos[0]
                    dz = 4100.0 - sj.pos[2]
                    if rem > 0:
                        if sj.pos[2] > 3580 and rem >= 8:
                            sx, sy = V70._aim_stick(-dx, -dz, sj.lakitu_yaw, 127)
                            p = GamePad(0, sx, sy)
                        else:
                            sx, sy = V70._aim_stick(dx, dz, sj.lakitu_yaw, 127)
                            p = GamePad(0, sx, sy)
                    else:
                        if sj.pos[1] > 1205:
                            sx, sy = V70._aim_stick(dx, dz, sj.lakitu_yaw, 127)
                            p = GamePad(0, sx, sy)
                        elif sj.pos[2] > 3580:
                            sx, sy = V70._aim_stick(dx, dz, sj.lakitu_yaw, 50)
                            p = GamePad(0x8000, sx, sy)
                        else:
                            sx, sy = V70._aim_stick(dx, dz, sj.lakitu_yaw, 50)
                            p = GamePad(0, sx, sy)
                    g.step_game(p); dial.append(p)
                if entered and sj.rng == 0x8ECC:
                    tot = len(pre107) + len(dial)
                    if best is None or tot < best[0]:
                        best = (tot, pre107 + dial, sj.gt)
    return best


def delay_v73_act_select(v73_pads, gen, snap_before_73, delay_f: int):
    """Insert `delay_f` neutral frames on V073's zero-RNG L36A2 Act Select screen (before A press)."""
    if delay_f == 0:
        return list(v73_pads)
    g = gen.create_game()
    sj = C.FastState(g, C.JP)
    g.memory.write(g.store, snap_before_73, 0)
    ins_idx = None
    for i, p in enumerate(v73_pads):
        if sj.level == 36 and sj.area == 2 and (p.button & 0x8000):
            ins_idx = i
            break
        g.step_game(p)
    assert ins_idx is not None, "Could not find L36A2 A-press in V073!"
    return list(v73_pads[:ins_idx]) + [GamePad(0, 0, 0)] * delay_f + list(v73_pads[ins_idx:])


def try_splice_tail_with_act_adjust(gen, v073_pads, tail_38465):
    """Try verbatim splice of `tail_38465` (`2F v5` + `V093+V094` + `3F v4`), or adjust zero-RNG
    act-select waits inside `V077` (`L13A2`, 0..3f) and `V081` (`L10A2`, shrink or add) to minimize total frames!
    """
    # First inspect where V077 (L13A2) and V081 (L10A2) act-select screens live in `tail_38465` off #389 master!
    _, prev_m = C.load_m64(PREV_MASTER)
    assert len(prev_m) == 136150, f"Expected #389 master 136,150f, got {len(prev_m)}"
    # Verify tail_38465 matches prev_m[97685:]
    g = gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in prev_m[:97685]:
        g.step_game(p)
    assert sj.rng == 0x7703 and sj.gt == 97686

    # Record L13A2 (V077) and L10A2 (V081) neutral wait windows in prev_m[97685:]!
    v77_as = None
    v81_as = None
    in_l13a2_start = None
    in_l10a2_start = None
    for i, p in enumerate(tail_38465):
        g.step_game(p)
        if sj.level == 13 and sj.area == 2 and sj.stars == 85:
            if in_l13a2_start is None:
                in_l13a2_start = i
            if (p.button & 0x8000) and v77_as is None and i > in_l13a2_start + 15:
                v77_as = (in_l13a2_start, i)
        if sj.level == 10 and sj.area == 2 and sj.stars == 89:
            if in_l10a2_start is None:
                in_l10a2_start = i
            if (p.button & 0x8000) and v81_as is None and i > in_l10a2_start + 15:
                v81_as = (in_l10a2_start, i)
    print(f"  [TAIL_INFO] V077 L13A2={v77_as} (wait={v77_as[1]-v77_as[0] if v77_as else None}f), V081 L10A2={v81_as} (wait={v81_as[1]-v81_as[0] if v81_as else None}f)", flush=True)

    # Now replay v073_pads and compute delta_gt = (len(v073_pads) - 97685)
    g2 = gen.create_game()
    sj2 = C.FastState(g2, C.JP)
    for p in v073_pads:
        g2.step_game(p)
    assert sj2.rng == 0x7703 and sj2.stars == 81 and sj2.level == 6 and sj2.area == 2
    snap_73 = bytes(g2.memory.read(g2.store, 0, g2.memory.data_len(g2.store)))

    # Desired shifts:
    # At V077 (L13A2): need `(new_gt_at_77 - old_gt_at_77) % 4 == 0` -> d77 in 0..3f
    # At V081 (L10A2): need `(new_gt_at_81 - old_gt_at_81) % 64 == 0` -> d81 = (old_gt_at_81 - (new_gt_at_81_pre + d77)) % 64
    # If V081's existing wait in tail_38465 has slack `slack = (v81_as[1] - v81_as[0]) - 20` frames, we can ALSO test `d81 - 64` (shrinking wait!)
    base_shift = (97685 - len(v073_pads)) % 64
    d77_cands = [(97685 - len(v073_pads)) % 4]
    if v77_as and (v77_as[1] - v77_as[0]) >= 20:
        pass
    # Try d77 in range(-3, 4) where (len(v073_pads) + d77 - 97685) % 4 == 0
    best_tail = None
    for d77 in range(-3, 4):
        if (len(v073_pads) + d77 - 97685) % 4 != 0:
            continue
        rem81 = (97685 - (len(v073_pads) + d77)) % 64
        for d81 in (rem81 - 64, rem81):
            if v77_as is None or v81_as is None:
                continue
            i77 = v77_as[1]
            i81 = v81_as[1]
            # Validate we don't delete non-neutral frames
            if d77 < 0 and any(p.button != 0 or p.stick_x != 0 or p.stick_y != 0 for p in tail_38465[i77 + d77 : i77]):
                continue
            if d81 < 0 and any(p.button != 0 or p.stick_x != 0 or p.stick_y != 0 for p in tail_38465[i81 + d81 : i81]):
                continue
            if d77 < 0 and (i77 + d77) < v77_as[0] + 15:
                continue
            if d81 < 0 and (i81 + d81) < v81_as[0] + 15:
                continue
            # Build adjusted tail
            p1 = list(tail_38465[:i77])
            if d77 > 0:
                p1 += [GamePad(0, 0, 0)] * d77
            elif d77 < 0:
                p1 = p1[:d77]
            p2 = list(tail_38465[i77:i81])
            if d81 > 0:
                p2 += [GamePad(0, 0, 0)] * d81
            elif d81 < 0:
                p2 = p2[:d81]
            p3 = list(tail_38465[i81:])
            cand_tail = p1 + p2 + p3
            g2.memory.write(g2.store, snap_73, 0)
            for p in cand_tail:
                g2.step_game(p)
            sb = read_save_stars_bytes(sj2)
            ok = (sj2.stars == 120 and sj2.level == 34 and sj2.area == 1 and sj2.action == 0x1909
                  and all(sb[c] == 0x7F for c in range(1, 16)))
            print(f"  [TRY tail_adj d77={d77:+d} d81={d81:+d}] len={len(v073_pads)+len(cand_tail)}f ok={ok} st={sj2.stars} L{sj2.level}A{sj2.area} act=0x{sj2.action:x}", flush=True)
            if ok and (best_tail is None or len(cand_tail) < len(best_tail[0])):
                best_tail = (cand_tail, d77, d81)
    return best_tail


def main():
    t0 = time.time()
    pkg = V70.load_package()
    hdr_b3, b3 = C.load_m64(BASE72_V3)
    assert len(b3) == 87304, f"Expected b3=87304, got {len(b3)}"
    _, prev_m = C.load_m64(PREV_MASTER)
    assert len(prev_m) == 136150, f"Expected prev_m=136150, got {len(prev_m)}"
    tail_38465 = list(prev_m[97685:])

    v66 = V70._to_pads(pkg["visits"]["V066"])
    v67 = V70._to_pads(pkg["visits"]["V067"])
    v68 = V70._to_pads(pkg["visits"]["V068"])
    v69 = V70._to_pads(pkg["visits"]["V069"])
    v71 = V70._to_pads(pkg["visits"]["V071"])
    v72 = V70._to_pads(pkg["visits"]["V072"])
    v73 = V70._to_pads(pkg["visits"]["V073"])
    h_vars = [(k, V70._to_pads(v)) for k, v in pkg["hub201_variants"].items()]
    v69_vars = [V70.apply_hub_dust_count(v69, k) for k in range(9)]
    crs_2255 = V70._to_pads(pkg["crs_prefix_2255"])
    us_s4 = V70._to_pads(pkg["us_s4"])
    tail_pads = V70._to_pads(pkg["tail_pads"])

    gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in b3 + v66[:157]:
        g.step_game(p)
    mem_len = g.memory.data_len(g.store)
    snap_i66 = bytes(g.memory.read(g.store, 0, mem_len))
    v66_crs = v66[252:]

    def run_jrb_entry_after_wait(w):
        g.memory.write(g.store, snap_i66, 0)
        pads = [GamePad(0, 0, 0)] * w
        for p in pads:
            g.step_game(p)
        for _ in range(130):
            sx, sy = V70._aim_stick(4550.0 - sj.pos[0], -232.0 - sj.pos[2], sj.lakitu_yaw, 127)
            btn = 0x8000 if (sj.pos[0] > 4160 and sj.pos[1] < 310) else 0
            p = GamePad(btn, sx, sy)
            g.step_game(p); pads.append(p)
            if sj.level == 12 and sj.area == 2:
                return pads
        return None

    exact_hits = []
    near_mod4 = []
    for w in range(155, 185):
        ep = run_jrb_entry_after_wait(w)
        if ep is None:
            continue
        for p in v66_crs + v67 + v68:
            g.step_game(p)
        if not (sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.stars == 75
                and sj.course_stars[2] == 0x7F and sj.course_stars[23] == 1 and sj.course_stars[11] == 1):
            continue
        snap68_w = bytes(g.memory.read(g.store, 0, mem_len))
        for p in v69_vars[0] + h_vars[0][1]:
            g.step_game(p)
        d0 = rdist(sj.rng, 0x8ECC)
        if d0 <= 240 or d0 >= 64900:
            for k69 in range(9):
                g.memory.write(g.store, snap68_w, 0)
                for p in v69_vars[k69]:
                    g.step_game(p)
                if not (sj.level == 6 and sj.action == 0x1928):
                    continue
                snap69_w = bytes(g.memory.read(g.store, 0, mem_len))
                for hn, hp in h_vars:
                    g.memory.write(g.store, snap69_w, 0)
                    for p in hp:
                        g.step_game(p)
                    if (sj.level, sj.area) != (36, 2):
                        continue
                    dd = rdist(sj.rng, 0x8ECC)
                    if dd == 0:
                        ad = 0 if (sj.gt % 2 == 1) else 1
                        tot_extra = (len(ep) - 95) + ad
                        print(f"*** EXACT 0x8ecc w={w} k69={k69} {hn} ad={ad} extra={tot_extra:+d}f gt={sj.gt} ***", flush=True)
                        exact_hits.append((tot_extra, w, ep, k69, hn, hp, snap69_w, ad))
                    elif dd <= 140 and (dd % 4 == 0):
                        est = (len(ep) - 95) + dd // 4
                        near_mod4.append((est, dd, w, ep, k69, snap69_w))

    if exact_hits:
        exact_hits.sort(key=lambda x: x[0])
        _, w, ep, k69, hn, hp, snap69_w, ad = exact_hits[0]
        mode_tag = "EXACT_ZERO_L6A2"
    else:
        assert near_mod4, "No near mod-4 0x8ecc candidates!"
        near_mod4.sort(key=lambda x: x[0])
        best_trim = None
        seen_wk = set()
        for est, dd, w, ep, k69, snap69_w in near_mod4[:15]:
            if (w, k69) in seen_wk:
                continue
            seen_wk.add((w, k69))
            tr = build_tiny_l6a2_trim(gen, snap69_w, h_vars[0][1])
            if tr is not None:
                hub_len, hp, egt = tr
                ad = 0 if (egt % 2 == 1) else 1
                tot_extra = (len(ep) - 95) + (hub_len - 201) + ad
                print(f"  Trim HIT! w={w} k69={k69} rem={dd}t hub={hub_len}f ad={ad} extra={tot_extra:+d}f", flush=True)
                if best_trim is None or tot_extra < best_trim[0]:
                    best_trim = (tot_extra, w, ep, k69, f"trim_{hub_len}f", hp, snap69_w)
        assert best_trim is not None, "All tiny trims failed!"
        _, w, ep, k69, hn, hp, snap69_w = best_trim
        mode_tag = "TINY_L6A2_TRIM"

    v66_new = v66[:157] + ep + v66_crs
    v69_use = v69_vars[k69]

    g.memory.write(g.store, snap69_w, 0)
    for p in hp:
        g.step_game(p)
    assert (sj.level, sj.area) == (36, 2) and sj.rng == 0x8ECC
    entry_gt = sj.gt
    act_delay = 0 if (entry_gt % 2 == 1) else 1
    snap_entry = bytes(g.memory.read(g.store, 0, mem_len))
    res = V70._find_s4_for_entry(gen, g, sj, snap_entry, crs_2255, us_s4, tail_pads, act_delay=act_delay)
    assert res is not None, "0x8ecc S3==60 clone failed!"
    mname, s4_pads, crs_len, einfo = res
    crs_use = V70.delay_crs_act_select(crs_2255, act_delay)
    v70_pads = hp + crs_use + s4_pads + tail_pads[: crs_len - len(crs_use) - 4]

    v073_pads = b3 + v66_new + v67 + v68 + v69_use + v70_pads + v71 + v72 + v73
    print(f"\n[BRIDGE] V000..V073 = {len(v073_pads):,}f (mode={mode_tag} w={w} k69={k69} {hn} ad={act_delay}, {-len(v073_pads)+97685:+d}f vs #387!)", flush=True)

    # Save unified V000..V073 v3
    C.save_m64(OUT_V073, hdr_b3, v073_pads)
    fix_jp_m64_header(OUT_V073)

    # Splice 2F v5 + V093+V094 + 3F v4 with optimal zero-RNG act-select alignment!
    best_tail = try_splice_tail_with_act_adjust(gen, v073_pads, tail_38465)
    assert best_tail is not None, "Tail splice failed!"
    adj_tail, d77, d81 = best_tail
    master_pads = list(v073_pads) + list(adj_tail)
    C.save_m64(OUT_MASTER, hdr_b3, master_pads)
    fix_jp_m64_header(OUT_MASTER)

    # INDEPENDENT CONTINUOUS FRAME-0 JP WASM PROOF (ZERO RAM WRITES!)
    print(f"\nRunning independent continuous Frame-0 JP WASM replay on {OUT_MASTER} ({len(master_pads):,}f)...", flush=True)
    hdr_chk, chk_pads = C.load_m64(OUT_MASTER)
    assert len(hdr_chk) == 0x400
    crc1 = struct.unpack_from("<I", hdr_chk, 0xE4)[0]
    cc = struct.unpack_from("<H", hdr_chk, 0xE8)[0]
    assert crc1 == 0x4EAA3D0E and cc == 0x004A
    assert len(chk_pads) == len(master_pads)

    gv = gen.create_game()
    sv = C.FastState(gv, C.JP)
    v73_state = None
    for fi, p in enumerate(chk_pads, 1):
        gv.step_game(p)
        if fi == len(v073_pads):
            v73_state = {
                "frames": fi, "stars": int(sv.stars), "lv": int(sv.level), "ar": int(sv.area),
                "act": f"0x{sv.action:x}", "rng": f"0x{sv.rng:04x}", "gt": int(sv.gt),
                "in_save_menu": bool(sv.in_save_menu()),
            }
    sb = read_save_stars_bytes(sv)
    main15_ok = all(sb[c] == 0x7F for c in range(1, 16))
    passed = (sv.stars == 120 and main15_ok and sv.level == 34 and sv.area == 1 and sv.action == 0x1909)
    assert passed, f"Frame-0 verification FAILED! st={sv.stars} main15={main15_ok} L{sv.level}A{sv.area} act=0x{sv.action:x}"

    report = {
        "out_m64": OUT_MASTER,
        "unified_v073_m64": OUT_V073,
        "base72_v3": os.path.basename(BASE72_V3),
        "passed_frame0": True,
        "total_frames": len(master_pads),
        "pass1_frames": 284582,
        "saved_vs_pass1_frames": 284582 - len(master_pads),
        "us_7310m_frames": 128808,
        "delta_vs_us_7310m_frames": len(master_pads) - 128808,
        "delta_vs_prev_master_389": len(master_pads) - 136150,
        "stars": int(sv.stars),
        "main15_all_7of7": main15_ok,
        "grand_star_cutscene": True,
        "bridge_v066_v073": {
            "mode": mode_tag, "w": w, "k69": k69, "hub": hn, "act_delay": act_delay,
            "v073_end": v73_state,
        },
        "tail_2f_3f_adjust": {"d77": d77, "d81": d81, "tail_frames": len(adj_tail)},
        "save_masks": {
            "castle": f"0x{sb[0]:02x}",
            **{nm: f"0x{sb[i]:02x}" for i, nm in enumerate(
                ["bob","wf","jrb","ccm","bbh","hmc","lll","ssl","ddd","sl","wdw","ttm","thi","ttc","rr"], 1)},
            "bitdw": f"0x{sb[16]:02x}", "bitfs": f"0x{sb[17]:02x}", "bits": f"0x{sb[18]:02x}",
            "pss": f"0x{sb[19]:02x}", "cotmc": f"0x{sb[20]:02x}", "totwc": f"0x{sb[21]:02x}",
            "vcutm": f"0x{sb[22]:02x}", "wmotr": f"0x{sb[23]:02x}", "sa": f"0x{sb[24]:02x}",
        },
        "end_state": {"lv": int(sv.level), "ar": int(sv.area), "act": f"0x{sv.action:x}", "rng": f"0x{sv.rng:04x}"},
        "elapsed_s": round(time.time() - t0, 1),
    }
    with open(OUT_REPORT, "w") as f:
        json.dump(report, f, indent=2)
    print(f"\n=== MASTER PASS-2 v3 CONTINUOUS FRAME-0 120/120* (`V000..V108` -> GRAND STAR 0x1909) ===")
    print(f"  Frame-0 Verified: True | stars={sv.stars}/120 | main15_7of7={main15_ok} | L34A1 act=0x{sv.action:x}")
    print(f"  V000..V073 (81*): {len(v073_pads):,}f (exit rng={v73_state['rng']} gt={v73_state['gt']})")
    print(f"  TOTAL FRAMES    : {len(master_pads):,}f ({len(master_pads)/30:.1f}s) | SAVED {284582-len(master_pads):,}f vs Pass 1! ({len(master_pads)-136150:+d}f vs #389!)")
    print(f"  vs US 7310M     : {len(master_pads)-128808:+d}f (US=128,808f)")


if __name__ == "__main__":
    main()
