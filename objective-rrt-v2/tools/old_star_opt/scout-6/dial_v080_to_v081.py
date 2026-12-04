#!/usr/bin/env python3
"""Test tiny 0..30f Act-Select / L13A3-entry waits in V080 (and V078/V079) from simulated V077 exit (0xa71d)
to land V080 exit DIRECTLY on one of apply_v081_exact.py's 15 verified THI-exit slots (especially 0xba9b +26f)!
Then verify 10/10 arbitrary GT end-to-end across ALL 17 STARS (V078..V092) -> L6A2 0xd5f4!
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
from apply_v081_exact import dial_v081_exact, get_v081_req_rngs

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

def main():
    t0 = time.time()
    gen = jc.SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); sj = jc.FastState(g, jc.JP)

    _, p76 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v076.m64"))
    _, p78 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v078.m64"))
    _, p79 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v079_thi_s5_opt.m64"))
    _, p80 = jc.load_m64(str(ROOT / "runs/old_star_opt/scout-3/v080_thi_s6_wiggler_opt.m64"))
    _, us = jc.load_m64(jc.US_M64)

    for p in p76: g.step_game(p)
    jc.write_bytes(g, jc.JP["gRandomSeed16"], struct.pack("<H", 0xa71d))
    sf_idx = max(1, jc.read_i16(sj.base, jc.JP["gCurrSaveFileNum"])) - 1
    jc.write_bytes(g, jc.JP["gSaveBuffer"] + sf_idx * jc.SAVE_FILE_STRIDE + jc.SAVE_FILE_COURSE_STARS + 12, bytes([0x47]))
    snap_v77_ex = jc.dump_mutable(gen, g)

    seq78 = list(p78[131831 : -1])
    seq79 = list(us[97805 : 97805 + 328]) + list(p79[132742 + 420 :])
    v80_hub = list(p78[131831 : 131831 + 263])
    v80_c = list(p80[132742 + 290 :])
    N = jc.GamePad(0, 0, 0)

    v81_reqs = {r: (t, ef, btot) for r, t, ef, btot in get_v081_req_rngs()}

    for p in seq78 + seq79: g.step_game(p)
    snap79 = jc.dump_mutable(gen, g)

    # Find exact frame inside v80_c where Wiggler dialog / Act Select / L13A3 load happens!
    as_k = None; a3_k = None; dial_ks = []
    for k, p in enumerate(v80_hub + v80_c):
        g.step_game(p)
        if as_k is None and sj.level == 13 and sj.action == 0x1300 and k >= 263:
            as_k = k + 5  # safely inside Act Select neutral window
        if a3_k is None and sj.level == 13 and sj.area == 3:
            a3_k = k
        if sj.dialog >= 0 and (not dial_ks or k - dial_ks[-1] > 40):
            dial_ks.append(k)
    print(f"V080 landmarks: as_k={as_k}, a3_k={a3_k}, dialogs={dial_ks}", flush=True)

    v80_base = v80_hub + v80_c
    best = None  # (tot_delta, seq80, req_rng, tag, hub_ef)

    def try_v80(cand80, tag):
        nonlocal best
        jc.restore_mutable(gen, g, snap79); sj.refresh_base()
        for p in cand80: g.step_game(p)
        if not ((sj.course_stars[12] & 0x20) and sj.level == 6 and sj.action == 0x192d):
            return
        # Test 0f and +1f ([N]) to align y=2157 -> 2153 for dial_v081_exact!
        sn80 = jc.dump_mutable(gen, g)
        for lead in (0, 1):
            jc.restore_mutable(gen, g, sn80); sj.refresh_base()
            if lead: g.step_game(N)
            r = int(sj.rng)
            if r in v81_reqs:
                res = dial_v081_exact(r, int(sj.gt))
                if res is None: continue
                for pt in res["pads"]: g.step_game(jc.GamePad(*pt))
                if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (sj.course_stars[9] & 0x50) == 0x50 and int(sj.rng) == 0xfe4e:
                    tot_d = (len(cand80) + lead - 1630) + res["hub_extra_f"]
                    if best is None or tot_d < best[0]:
                        best = (tot_d, cand80 + [N]*lead, r, f"{tag},lead={lead}", res["hub_extra_f"])
                        print(f"  [HIT V081!!] {tag} lead={lead}: V080={len(cand80)+lead}f ({len(cand80)+lead-1630:+d}f) -> req={r:#06x} (hub_ef=+{res['hub_extra_f']}f) => net_base={tot_d:+d}f!!", flush=True)

    # 1. Try 1..30f wait inside V080 Act Select, AND 1..20f wait inside each Wiggler dialog (dialogs in V080 are FREE RNG ticks or pause Wiggler!)
    seen_exits = []
    for pos_name, ins_k in [("as", as_k)] + [(f"dlg{i}", dk + 10) for i, dk in enumerate(dial_ks)]:
        if ins_k is None: continue
        for w in range(1, 25):
            cand = v80_base[:ins_k] + [N]*w + v80_base[ins_k:]
            # Wait: check exit RNG quickly
            jc.restore_mutable(gen, g, snap79); sj.refresh_base()
            for p in cand: g.step_game(p)
            if (sj.course_stars[12] & 0x20) and sj.level == 6 and sj.action == 0x192d:
                r = int(sj.rng)
                seen_exits.append((f"{pos_name}+{w}", len(cand), hex(r), RNG_IDX[r]))
                if r in v81_reqs or (RNG_SEQ[(RNG_IDX[r] + 3) % len(RNG_SEQ)] in v81_reqs):
                    try_v80(cand, f"{pos_name}+{w}")
            # Also try deleting 1..4f in dialog/act-select?
    # 2. Try 1..40f idle wait in L6A2 right at V080 ACT_IDLE (k=148)!
    for w in range(1, 35):
        cand = v80_base[:148] + [N]*w + v80_base[148:]
        jc.restore_mutable(gen, g, snap79); sj.refresh_base()
        for p in cand: g.step_game(p)
        if (sj.course_stars[12] & 0x20) and sj.level == 6 and sj.action == 0x192d:
            r = int(sj.rng)
            seen_exits.append((f"l6+{w}", len(cand), hex(r), RNG_IDX[r]))
            if r in v81_reqs or (RNG_SEQ[(RNG_IDX[r] + 3) % len(RNG_SEQ)] in v81_reqs):
                try_v80(cand, f"l6+{w}")

    # 3. Tweak 1 frame in V080 L13A2 exterior (k=308..689) to drop -7..-11t onto 0xba9b (47,200, +26f!) or 0xca69/0x11dd/0x9d05!
    near_exits = []
    for k in range(308, a3_k, 3):
        p0 = v80_base[k]
        for mod_nm, mp in [("N", N), ("h", jc.GamePad(p0.button, p0.stick_x//2, p0.stick_y//2)), ("q", jc.GamePad(p0.button, p0.stick_x//4, p0.stick_y//4))]:
            cand = v80_base[:k] + [mp] + v80_base[k+1:]
            jc.restore_mutable(gen, g, snap79); sj.refresh_base()
            for p in cand: g.step_game(p)
            if (sj.course_stars[12] & 0x20) and sj.level == 6 and sj.action == 0x192d:
                r = int(sj.rng)
                if r != 0xbd6e:
                    near_exits.append((f"ext_{mod_nm}@{k}", hex(r), RNG_IDX[r]))
                if r in v81_reqs or (RNG_SEQ[(RNG_IDX[r] + 3) % len(RNG_SEQ)] in v81_reqs):
                    try_v80(cand, f"ext_{mod_nm}@{k}")
                    if best is not None and best[0] <= 10:
                        break
        if best is not None and best[0] <= 10:
            break
    print(f"Exterior V080 distinct exits ({len(near_exits)}): {sorted(near_exits, key=lambda x: abs(x[2]-47200))[:12]}", flush=True)

    print(f"Sample V080 exits (out of {len(seen_exits)}): {sorted(seen_exits, key=lambda x: abs(x[3]-47200))[:10]}", flush=True)

    if best is not None:
        tot_d, best80, r80, tag, hub_ef = best
        tail = json.loads(TAIL_PATH.read_text())
        gt_ok = 0; end_rngs = set()
        for dgt in [0, 1, 7, 19, 31, 63, 127, 509, 2048, 10000]:
            jc.restore_mutable(gen, g, snap_v77_ex); sj.refresh_base()
            jc.write_bytes(g, jc.JP["gGlobalTimer"], struct.pack("<I", (int(sj.gt) + dgt) & 0xFFFFFFFF))
            for p in seq78 + seq79 + best80: g.step_game(p)
            res81 = dial_v081_exact(int(sj.rng), int(sj.gt))
            if res81 is None: continue
            for pt in res81["pads"]: g.step_game(jc.GamePad(*pt))
            for pt in tail["pads"]: g.step_game(jc.GamePad(*pt))
            if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.course_stars[12] == 0x7F and sj.course_stars[9] == 0x7F and sj.course_stars[10] == 0x7F:
                gt_ok += 1; end_rngs.add(f"0x{sj.rng:04x}")
        out_path = OUT_DIR / "post_v077_to_v092_from_0xa71d.json"
        full_17_base = tot_d + 10 + tail["delta_vs_us_f"]  # +10f is V081 base (36-26=10)
        out_path.write_text(json.dumps({
            "start_req": "L6A2 0x192d [-4693, 2157, 1828] thi=0x47 rng=0xa71d (US V077 exit!)",
            "v080_tag": tag,
            "v080_dur": len(best80),
            "v081_req_rng": f"0x{r80:04x}",
            "v081_hub_ef": hub_ef,
            "thi_plus_v081_hub_delta_f": tot_d,
            "total_17star_base_delta_excl_gtwait_f": full_17_base,
            "gt_invariance": f"{gt_ok}/10",
            "exit_rngs": sorted(end_rngs),
            "seq78_pads": [(p.button, p.stick_x, p.stick_y) for p in seq78],
            "seq79_pads": [(p.button, p.stick_x, p.stick_y) for p in seq79],
            "seq80_pads": [(p.button, p.stick_x, p.stick_y) for p in best80],
        }))
        print(f"\n=== 17-STAR POST-V077 CHAIN LOCKED in {time.time()-t0:.1f}s!! ===", flush=True)
        print(f"  V078(910,+0f) -> V079(1191,+0f) -> V080({len(best80)}f,{len(best80)-1630:+d}f) -> V081(req={r80:#06x},hub_ef=+{hub_ef}f) -> SL 7/7 + WDW 7/7 (+99f)", flush=True)
        print(f"  TOTAL 17-STAR BASE DELTA (excl. V081 gt_wait): {full_17_base:+d}f!! | GT={gt_ok}/10 | exit={sorted(end_rngs)} -> {out_path}", flush=True)

if __name__ == "__main__":
    main()
