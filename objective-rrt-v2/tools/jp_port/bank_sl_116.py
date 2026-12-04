#!/usr/bin/env python3
"""Bank 116★ SL:100c (SL 7/7!!) from ckpt_115star_sl_s5.m64 (already standing right at SL painting!).
Strategy:
  1. Walk 0.5s into SL painting with gp=0..8, test BOTH verified JP donors:
       - runs/old_star_opt/scout-6/v081_sl_100c_s5_opt.m64
       - runs/coin100_sl_jp_v8/best.m64
  2. If partial >= 70c, close immediately with coin100_sl_jp.json (2.5m)!
  3. Otherwise: 2-Stage Igloo-first (`stars:115@10.2` -> `coin100_sl_jp.json` with `RedCoin::* = 0.0`!)
     so RedCoin::Next NEVER steals rollouts (since SL:S5 is already collected!).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jp_core as C
import castle_nav as CN
import pass1_helpers as H
from splice_pass1_109_to_120 import extract_donor_course_slice, try_splice_on_entry, make_gp_pads

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CLEANUP = os.path.join(ROOT, "runs/jp120_cleanup")


def enter_sl_local(jp_gen, hdr, base_pads, want_act, gp=0):
    tr = list(base_pads) + make_gp_pads(gp)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in tr: g.step_game(p)
    # SL exit is at (3538, 1408, 48); SL painting is directly straight ahead (-Z) at x~3538, z=-221!
    for i in range(120):
        if sj.level == 10 or sj.act_select: break
        sx, sy = CN.steer_stick(sj, 3538.0, -400.0)
        btn = C.A_BTN if (i % 18 < 4) else 0
        p = C.GamePad(btn, sx, sy)
        g.step_game(p); tr.append(p)
    if not (sj.level == 10 or sj.act_select):
        print(f"  [enter_sl miss] pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
        return None
    ok = CN.finish_act_select_in_place(g, sj, tr, 10, want_act, goal_area=1, jp_gen=jp_gen)
    return tr if ok else None


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    cur = os.path.join(CLEANUP, "ckpt_115star_sl_s5.m64")
    hdr, pads = C.load_m64(cur)
    _, _, st0, lvl0, *_, miss0 = H.inspect_m64(jp_gen, cur)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    print(f"START SL:100c: {cur} -> {st0}★ at {lvl0} pos={tuple(round(x,1) for x in sj.pos)}, missing={miss0}", flush=True)

    w = os.path.join(CLEANUP, "sl_116_close")
    os.makedirs(w, exist_ok=True)

    # 1. Test BOTH JP donors across gp=0..8!
    donors = [
        ("v081_opt", "runs/old_star_opt/scout-6/v081_sl_100c_s5_opt.m64"),
        ("sl_v8", "runs/coin100_sl_jp_v8/best.m64"),
    ]
    best_partial = (0, None, "")
    ep0 = None
    for name, rel in donors:
        dpath = os.path.join(ROOT, rel)
        meta, dslice = extract_donor_course_slice(jp_gen, dpath, 10, target_bit_mask=0x40)
        print(f"\n=== TRY {name}: act={meta['act']} slice={meta['slice_len']}f max_c={meta['max_coins']} ===", flush=True)
        for gp in range(0, 8):
            ep = enter_sl_local(jp_gen, hdr, pads, meta["act"], gp=gp)
            if not ep:
                print(f"  gp={gp} enter fail", flush=True); continue
            if ep0 is None: ep0 = ep
            won, res, info = try_splice_on_entry(
                jp_gen, ep, 10, dslice, 0x40,
                try_waits=(0, 1, 2, 3, 4, 6, 8, 12), try_r_trig=(False,),
                allow_stay_in_course=True,
            )
            mc = info.get("max_coins", 0)
            if won:
                tmp_w = os.path.join(w, f"win_{name}_gp{gp}.m64")
                C.save_m64(tmp_w, hdr, res)
                out, st1, lvl1 = H.settle_state(jp_gen, hdr, tmp_w, want_exit_course=(info["exit"][0] != 6))
                ckpt = os.path.join(CLEANUP, f"ckpt_{st1}star_sl_100c.m64")
                C.save_m64(ckpt, hdr, out)
                print(f"[WIN!! DIRECT {name} gp={gp}] {st1}★ SL:100c (SL 7/7!!) lvl={lvl1} -> {ckpt}", flush=True)
                return
            if mc > best_partial[0]:
                best_partial = (mc, res, f"{name}_gp{gp}")
            if gp == 0 or mc >= 40:
                print(f"  gp={gp} max_c={mc} info={info}", flush=True)

    # Zero out RedCoin distractions since SL:S5 is ALREADY owned!
    dw_sl = {
        "RedCoin::Next": 0.0,
        "RedCoin::Chain2": 0.0,
        "WarpHole::Enter": 120.0,
        "Moneybag::Stomp": 140.0,
        "Coin::Collect": 90.0,
        "Coins::ClusterTour": 110.0,
    }
    a_sl100 = H.build_coin100_atlas(
        os.path.join(ROOT, "oss2/atlases/coin100_sl_jp.json"),
        os.path.join(w, "atlas_sl_100c_nored.json"), st0, st0 + 1, hub=(6, 2), dw_extra=dw_sl,
    )

    # 2. If partial >= 65c, close directly!
    if best_partial[0] >= 65 and best_partial[1] is not None:
        p_m64 = os.path.join(w, f"partial_{best_partial[2]}_{best_partial[0]}c.m64")
        C.save_m64(p_m64, hdr, best_partial[1])
        print(f"\n=== CLOSING SL PARTIAL {best_partial[0]}c ({best_partial[2]}) ===", flush=True)
        best = H.run_atlas_v2(p_m64, a_sl100, os.path.join(w, "solve_partial"), f"stars:{st0 + 1}", 3.0, use_gpu=True, use_geo=True)
        if best:
            out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=True)
            ckpt = os.path.join(CLEANUP, f"ckpt_{st1}star_sl_100c.m64")
            C.save_m64(ckpt, hdr, out)
            print(f"[WIN!! PARTIAL] {st1}★ SL:100c (SL 7/7!!) lvl={lvl1} -> {ckpt}", flush=True)
            return

    # 3. 2-Stage Igloo-first: Stage A -> enter 10.2 Igloo! Stage B -> grab Igloo + outside coins to 100c!
    assert ep0 is not None
    ep_m64 = os.path.join(w, "sl_entry.m64")
    C.save_m64(ep_m64, hdr, ep0)
    ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "sl_ready.m64"))
    print("\n=== STAGE A: Enter 10.2 Igloo (goal=stars:115@10.2) ===", flush=True)
    a_igloo = H.build_coin100_atlas(
        os.path.join(ROOT, "oss2/atlases/coin100_sl_jp.json"),
        os.path.join(w, "atlas_igloo.json"), st0, st0 + 1, hub=(6, 2),
        dw_extra={"WarpHole::Enter": 250.0, "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0},
    )
    ig_m64 = H.run_atlas_v2(ready_m64, a_igloo, os.path.join(w, "solve_igloo"), f"stars:{st0}@10.2", 1.5, use_gpu=True, use_geo=True)
    seed_b = H.ready_for_atlas(jp_gen, hdr, ig_m64, os.path.join(w, "igloo_ready.m64")) if ig_m64 else ready_m64

    print("\n=== STAGE B: Bank 116★ SL:100c from 10.2 Igloo (4.5m + 3.5m warm!) ===", flush=True)
    best = H.run_atlas_v2(seed_b, a_sl100, os.path.join(w, "solve_b1"), f"stars:{st0 + 1}", 4.5, use_gpu=True, use_geo=True)
    if not best:
        best = H.run_atlas_v2(seed_b, a_sl100, os.path.join(w, "solve_b2"), f"stars:{st0 + 1}", 3.5, use_gpu=True, use_geo=True, load_run=os.path.join(w, "solve_b1"))
    if best:
        out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=True)
        ckpt = os.path.join(CLEANUP, f"ckpt_{st1}star_sl_100c.m64")
        C.save_m64(ckpt, hdr, out)
        print(f"[WIN!! 2-STAGE] {st1}★ SL:100c (SL 7/7!!) lvl={lvl1} -> {ckpt}", flush=True)


if __name__ == "__main__":
    main()
