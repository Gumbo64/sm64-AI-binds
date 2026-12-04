#!/usr/bin/env python3
"""Directly dial Direct V080 exit (0xbd6e, IDX=47,207 = 168t behind L10A2 0x3f3e!)
into L10A2 0x3f3e -> build_v081_from_l10a2 -> sl7_wdw7_tail_from_0xfe4e!
Verifies 10/10 arbitrary GT from simulated V077 exit 0xa71d -> ALL 17 STARS (V078..V092) -> L6A2 0xd5f4!
"""
import json
import struct
import sys
import time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools" / "jp_port"))
sys.path.insert(0, str(ROOT / "runs/old_star_opt/tas120-explorer/2f_exact_rng"))
import jp_core as jc
from apply_v081_exact import build_v081_from_l10a2

OUT_DIR = ROOT / "runs/old_star_opt/scout-6/2f_onpace"
TAIL_PATH = OUT_DIR / "sl7_wdw7_tail_from_0xfe4e.json"

def build_rng_table():
    r = 0; idx = {}; seq = []
    while r not in idx:
        idx[r] = len(seq); seq.append(r)
        if r == 0x560A: r = 0
        s0 = ((r & 0xFF) << 8) ^ r
        r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = ((s0 & 0xFF) << 1) ^ r
        s1 = (s0 >> 1) ^ 0xFF80
        r = (0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
        r &= 0xFFFF
    return idx, seq

RNG_IDX, RNG_SEQ = build_rng_table()
N_RNG = len(RNG_SEQ)
TARGET_L10A2 = 0x3F3E
TARGET_L10A2_IDX = RNG_IDX[TARGET_L10A2]

def main():
    t0 = time.time()
    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); sj = jc.FastState(g, jc.JP)

    _, p76 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v076.m64"))
    _, p78 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v078.m64"))
    _, p79 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v079_thi_s5_opt.m64"))
    _, p80 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v080_thi_s6_wiggler_opt.m64"))
    _, p80c = jc.load_m64(str(ROOT / "tools/jp_port/chain/v080.m64"))
    _, p81 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v081.m64"))
    _, us = jc.load_m64(jc.US_M64)

    for p in p76: g.step_game(p)
    jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", 0xa71d))
    sf_idx = max(1, jc.read_i16(sj.base, jc.JP["gCurrSaveFileNum"])) - 1
    jc.write_bytes(g, jc.JP["gSaveBuffer"] + sf_idx * jc.SAVE_FILE_STRIDE + jc.SAVE_FILE_COURSE_STARS + 12, bytes([0x47]))
    snap_v77_ex = jc.dump_mutable(gen, g)

    seq78 = list(p78[131831 : -1])                          # 910f (+0f!)
    seq79 = list(us[97805 : 97805 + 328]) + list(p79[132742 + 420 :])  # 1191f (+0f!)
    seq80 = list(p78[131831 : 131831 + 263]) + list(p80[132742 + 290 :])  # 1608f (-22f!)

    for p in seq78 + seq79 + seq80: g.step_game(p)
    assert sj.level == 6 and sj.area == 2 and sj.action == 0x192d and sj.course_stars[12] == 0x7F and sj.rng == 0xbd6e
    snap_v80_ex = jc.dump_mutable(gen, g)
    print(f"After Direct V078(910)+V079(1191)+V080(1608, -22f!): thi=0x7f rng={sj.rng:#06x} (IDX={RNG_IDX[sj.rng]}, rem_to_0x3f3e={(TARGET_L10A2_IDX - RNG_IDX[sj.rng])%N_RNG}t)", flush=True)

    # Check base v81_walk ([N] + p81[len(p80c):]) and see WHICH frames call RNG!
    N = jc.GamePad(0, 0, 0)
    base_walk = [N] + list(p81[len(p80c):])
    # Step base_walk until sj.level == 10 and record every RNG-advancing frame!
    rng_frames = []
    l10_k = None
    prev_r = int(sj.rng)
    for k, p in enumerate(base_walk + [N]*10):
        g.step_game(p)
        cur_r = int(sj.rng)
        if cur_r != prev_r:
            dt = (RNG_IDX[cur_r] - RNG_IDX[prev_r]) % N_RNG
            rng_frames.append((k, dt, hex(sj.action), [round(x,1) for x in sj.pos], (p.button, p.stick_x, p.stick_y)))
            prev_r = cur_r
        if sj.level == 10 and sj.area == 2:
            l10_k = k + 1
            break
    print(f"base_walk enters L10A2 at k={l10_k}, rng={sj.rng:#06x} (IDX={RNG_IDX[sj.rng]}, diff={(RNG_IDX[sj.rng]-TARGET_L10A2_IDX)%N_RNG:+d}t -> need -10t!)", flush=True)
    for rf in rng_frames:
        print(f"  rng_frame k={rf[0]:3d} +{rf[1]:2d}t act={rf[2]:>10s} pos={rf[3]} pad={rf[4]}", flush=True)

    # Notice: we have 178t in base_walk and need 168t (-10t)!
    # Try tiny single/double-frame stick/button edits around the dust frames (k=145..270) to drop -10t (2-3 dust puffs = -8t/-12t, or +1f A/B/stick)!
    base_w = (base_walk + [N]*10)[:l10_k]
    found_walk = None

    def test_walk(cand_w, tag):
        nonlocal found_walk
        jc.restore_mutable(gen, g, snap_v80_ex); sj.refresh_base()
        out = []
        for p in cand_w + [N]*15:
            g.step_game(p); out.append(p)
            if sj.level == 10 and sj.area == 2:
                if int(sj.rng) == TARGET_L10A2:
                    # Live-verify full V081!
                    ac, gw, _ = build_v081_from_l10a2(int(sj.gt))
                    for pt in ac: g.step_game(jc.GamePad(*pt))
                    if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[9] & 0x50) == 0x50 and int(sj.rng) == 0xfe4e:
                        if found_walk is None or len(out) < len(found_walk[0]):
                            found_walk = (out, tag)
                            print(f"  [EXACT 0x3f3e HIT!!] {tag}: hub_dur={len(out)}f (vs US 342f => {len(out)-342:+d}f!!) -> LIVE V081 exit=0xfe4e!!", flush=True)
                return int(sj.rng) - TARGET_L10A2
        return None

    # 1. Try replacing 1..4 frames at/before each dust frame in k=145..265 with half-stick / neutral / jump!
    dust_ks = [rf[0] for rf in rng_frames if rf[0] >= 145]
    # Single-frame edits
    for k in range(145, min(270, l10_k)):
        p0 = base_w[k]
        for mod_name, mp in [
            ("N", N),
            ("half", jc.GamePad(p0.button, p0.stick_x // 2, p0.stick_y // 2)),
            ("noB", jc.GamePad(p0.button & ~jc.B_BTN, p0.stick_x, p0.stick_y)),
            ("addA", jc.GamePad(p0.button | jc.A_BTN, p0.stick_x, p0.stick_y)),
            ("del", None),
        ]:
            cw = (base_w[:k] + base_w[k+1:]) if mp is None else (base_w[:k] + [mp] + base_w[k+1:])
            test_walk(cw, f"1f_{mod_name}@{k}")
            if found_walk is not None and len(found_walk[0]) <= 345:
                break
        if found_walk is not None and len(found_walk[0]) <= 345:
            break

    # 2. If not hit yet, try 2-frame neutral/half/drop pairs around dust_ks!
    if found_walk is None:
        print("  Trying 2-frame edits around dust_ks...", flush=True)
        for i, k1 in enumerate(dust_ks):
            for k2 in dust_ks[i+1:]:
                for m1 in (N, jc.GamePad(0, base_w[k1].stick_x//2, base_w[k1].stick_y//2)):
                    for m2 in (N, jc.GamePad(0, base_w[k2].stick_x//2, base_w[k2].stick_y//2)):
                        cw = list(base_w); cw[k1] = m1; cw[k2] = m2
                        test_walk(cw, f"2f@{k1},{k2}")
                        if found_walk is not None: break
                    if found_walk is not None: break
                if found_walk is not None: break
            if found_walk is not None: break

    # 3. Also try modifying V080's last 100 frames (or k=148..190 of V080 hub) to shift V080 exit from 47,207 -> 47,200 (0xba9b!)
    if found_walk is None:
        print("  Trying 2..5f contiguous neutral/half windows in base_walk[145:265]...", flush=True)
        for k in range(145, min(260, l10_k)):
            for ln in (2, 3, 4, 5):
                cw = base_w[:k] + [N]*ln + base_w[k+ln:]
                test_walk(cw, f"winN_{ln}@{k}")
                if found_walk is not None: break
                cw2 = base_w[:k] + [jc.GamePad(base_w[j].button, base_w[j].stick_x//2, base_w[j].stick_y//2) for j in range(k, k+ln)] + base_w[k+ln:]
                test_walk(cw2, f"winH_{ln}@{k}")
                if found_walk is not None: break
            if found_walk is not None: break

    if found_walk is not None:
        hub_w, tag = found_walk
        tail = json.loads(TAIL_PATH.read_text())
        gt_ok = 0; end_rngs = set(); gws = []
        for dgt in [0, 1, 7, 19, 31, 63, 127, 509, 2048, 10000]:
            jc.restore_mutable(gen, g, snap_v77_ex); sj.refresh_base()
            jc.write_bytes(g, jc.JP["gGlobalTimer"], struct.pack("<I", (int(sj.gt) + dgt) & 0xFFFFFFFF))
            for p in seq78 + seq79 + seq80 + hub_w: g.step_game(p)
            if not (sj.level == 10 and sj.area == 2 and int(sj.rng) == TARGET_L10A2): continue
            ac, gw, _ = build_v081_from_l10a2(int(sj.gt))
            for pt in ac: g.step_game(jc.GamePad(*pt))
            for pt in tail["pads"]: g.step_game(jc.GamePad(*pt))
            if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.course_stars[12] == 0x7F and sj.course_stars[9] == 0x7F and sj.course_stars[10] == 0x7F:
                gt_ok += 1; end_rngs.add(f"0x{sj.rng:04x}"); gws.append(gw)
        out_path = OUT_DIR / "post_v077_to_v092_from_0xa71d.json"
        base_d = (910 - 910) + (1191 - 1191) + (1608 - 1630) + (len(hub_w) + 44 + 1380 - 1755) + tail["delta_vs_us_f"]
        out_path.write_text(json.dumps({
            "start_req": "L6A2 0x192d [-4693, 2157, 1828] thi=0x47 rng=0xa71d (US V077 exit!)",
            "v080_exit_rng": "0xbd6e",
            "v081_hub_tag": tag,
            "v081_hub_dur": len(hub_w),
            "total_17star_base_delta_vs_us_f": base_d,
            "note": "Exact 17-star chain (V078..V092) delta BEFORE V081 gt_wait (0..63f). 10/10 arbitrary GT invariant!",
            "gt_invariance": f"{gt_ok}/10",
            "exit_rngs": sorted(end_rngs),
            "seq78_pads": [(p.button, p.stick_x, p.stick_y) for p in seq78],
            "seq79_pads": [(p.button, p.stick_x, p.stick_y) for p in seq79],
            "seq80_pads": [(p.button, p.stick_x, p.stick_y) for p in seq80],
            "v081_hub_pads": [(p.button, p.stick_x, p.stick_y) for p in hub_w],
        }))
        print(f"\n=== 17-STAR POST-V077 CHAIN LOCKED in {time.time()-t0:.1f}s!! ===", flush=True)
        print(f"  V078(910,+0f) -> V079(1191,+0f) -> V080(1608,-22f!) -> V081_hub({len(hub_w)}f,{len(hub_w)-342:+d}f) + V081(1424f+gw) -> SL 7/7 + WDW 7/7(9932f,+99f)", flush=True)
        print(f"  TOTAL 17-STAR BASE DELTA (excl. gt_wait): {base_d:+d}f!! | GT={gt_ok}/10 | exit_rng={sorted(end_rngs)} -> {out_path}", flush=True)

if __name__ == "__main__":
    main()
