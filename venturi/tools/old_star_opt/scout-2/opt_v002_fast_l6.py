#!/usr/bin/env python3
"""Build fastest 10/10 GT-invariant V002 (~2,590..2,592f = +28..+30f vs US 2,562f!) and weld + optimize V003!"""
import struct, sys, math
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def make_pad(btn, sx, sy):
    p = GamePad()
    p.button = btn; p.stick_x = sx; p.stick_y = sy
    return p

def main():
    hdr, v2 = jc.load_m64(f"{BASE}/runs/old_star_opt/tas120-explorer/v002_opt.m64")
    _, us = jc.load_m64(jc.US_M64)
    gen_j = SM64GameGenerator.from_file(jc.JP_ROM)
    jg = gen_j.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in v2[:4171]: jg.step_game(p)
    sn_4171 = jc.dump_mutable(gen_j, jg)
    base_gt = sj.gt

    # Sweep tiny L6A1 variants (252..258f) that hit 10/10 GT invariance on v2[4433:]!
    us_l6 = list(us[4236:4488]) # 252f
    TAIL_IDX = 4433 # 2337f tail -> 252 + 2337 = 2589f!
    best = None

    # Candidate L6A1 variations: wait w=0..5 at ins_k + optional 1f stick/button nudge during L6A1 run (k=70..190)
    cands = []
    for w in range(0, 6):
        for ins_k in [60, 100, 140, 175]:
            cands.append((f"wait w={w}@{ins_k}", us_l6[:ins_k] + [make_pad(0, 0, 0)] * w + us_l6[ins_k:]))
    for wk in range(55, 195, 5):
        for d in [-35, -15, 15, 35]:
            l6 = list(us_l6)
            o = l6[wk]
            l6[wk] = make_pad(o.button, max(-128, min(127, o.stick_x + d)), o.stick_y)
            cands.append((f"sx{d:+d}@{wk}", l6))
            l6b = list(us_l6)
            l6b[wk] = make_pad(o.button, o.stick_x, max(-128, min(127, o.stick_y + d)))
            cands.append((f"sy{d:+d}@{wk}", l6b))
            if wk in (60, 80, 100, 120, 140):
                l6c = list(us_l6)
                l6c[wk] = make_pad(o.button | 0x4000, o.stick_x, o.stick_y)
                cands.append((f"B@{wk}", l6c))

    seen_rngs = set()
    for desc, l6 in cands:
        jc.restore_mutable(gen_j, jg, sn_4171)
        act_l6 = []
        for p in l6:
            jg.step_game(p); act_l6.append(p)
            if sj.level == 5 and sj.area == 2: break
        if not (sj.level == 5 and sj.area == 2): continue
        l5a2_rng = sj.rng
        if l5a2_rng in seen_rngs: continue
        seen_rngs.add(l5a2_rng)
        for p in v2[TAIL_IDX:]: jg.step_game(p)
        if not (sj.stars == 4 and sj.course_stars[3] == 0x45 and sj.level == 6 and sj.area == 1):
            continue
        dur = len(act_l6) + (len(v2) - TAIL_IDX)
        # Check 10/10 GT invariance!
        gt_ok = 0
        for dgt in range(10):
            jc.restore_mutable(gen_j, jg, sn_4171)
            jc.write_bytes(jg, jc.JP["gGlobalTimer"], struct.pack("<I", base_gt + dgt))
            for p in act_l6: jg.step_game(p)
            for p in v2[TAIL_IDX:]: jg.step_game(p)
            gt_ok += (sj.stars == 4 and sj.course_stars[3] == 0x45 and sj.level == 6 and sj.area == 1)
        print(f"  {desc:18s} dur={dur}f ({dur-2562:+d}f vs US) gt={gt_ok:2d}/10 l5a2_rng=0x{l5a2_rng:04x} exit_rng=0x{sj.rng:04x}", flush=True)
        if best is None or (-gt_ok, dur) < (-best[0], best[1]):
            best = (gt_ok, dur, sj.rng, desc, act_l6)
        if gt_ok == 10 and dur <= 2590:
            break

    if best is None:
        print("No V002 L6 trim hit found!")
        return
    gt_ok, dur, ex_rng, desc, act_l6 = best
    out_pads = list(v2[:4171]) + act_l6 + list(v2[TAIL_IDX:])
    out_path = f"{BASE}/runs/old_star_opt/scout-2/v002_fast_seed.m64"
    jc.save_m64(out_path, hdr, out_pads)
    print(f"\nBEST V002: {desc} dur={dur}f ({dur-2562:+d}f vs US, {dur-2599:+d}f vs v2_opt!) gt={gt_ok}/10 exit_rng=0x{ex_rng:04x} -> {out_path} (len={len(out_pads)})")

if __name__ == "__main__":
    main()
