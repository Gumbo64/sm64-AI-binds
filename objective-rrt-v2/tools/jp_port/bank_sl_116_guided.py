#!/usr/bin/env python3
"""Bank 116★ SL:100c (SL 7/7!!) cleanly:
  1. Guide with runs/old_star_opt/scout-6/v081_sl_100c_s5_opt.m64 (2,337f, 101c purely in 10.1!)
     with directive_rules=[] (removing the <30c Coin::Collect=8.0 throttle!).
  2. Fallback: Guide Stage A into 10.2 Igloo via sl_v8[131058:132200] (1,112f!), then close 100c!
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jp_core as C
import pass1_helpers as H

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CLEANUP = os.path.join(ROOT, "runs/jp120_cleanup")


def make_uncapped_sl_atlas(out_json, st0, tgt):
    d = json.load(open(os.path.join(ROOT, "oss2/atlases/coin100_sl_jp.json")))
    dw = d["config"]["directive_weights"]
    dw["RedCoin::Next"] = 0.0
    dw["RedCoin::Chain2"] = 0.0
    dw["Coin::Collect"] = 85.0
    dw["CoinFormation::Sweep"] = 75.0
    dw["Coins::ClusterTour"] = 70.0
    dw["Moneybag::Reveal"] = 90.0
    dw["Moneybag::Stomp"] = 95.0
    dw["Enemy::Defeat"] = 80.0
    dw["Shell::*"] = 60.0
    dw["Star::Collect"] = 140.0
    for ch in d["atlas"]["children"]:
        if ch.get("kind") == "Stage":
            p = ch["params"]
            if ch["name"] == "Course_SL":
                p["min_stars"] = st0
                p["max_stars"] = tgt
                p["directive_rules"] = []  # REMOVE the <30c Coin::Collect=8.0 cap!
            elif ch["name"].startswith("Hub") or p.get("level") == 6:
                p["min_stars"] = tgt
                p.pop("max_stars", None)
            else:
                p["min_stars"] = st0
                p["max_stars"] = tgt
    os.makedirs(os.path.dirname(out_json), exist_ok=True)
    json.dump(d, open(out_json, "w"))
    return out_json


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    ready_m64 = os.path.join(CLEANUP, "sl_116_close/sl_ready.m64")
    hdr, _ = C.load_m64(ready_m64)
    _, _, st0, lvl0, *_, miss0 = H.inspect_m64(jp_gen, ready_m64)
    print(f"START SL:100c GUIDED: {ready_m64} -> {st0}★ at {lvl0}, missing={miss0}", flush=True)

    w = os.path.join(CLEANUP, "sl_116_guided")
    os.makedirs(w, exist_ok=True)
    a_uncap = make_uncapped_sl_atlas(os.path.join(w, "atlas_sl_uncap.json"), st0, st0 + 1)

    # Attempt 1: v081_sl_100c_s5_opt.m64 (ONLY 2,337f, 101c PURELY in 10.1, ZERO Igloo needed!)
    donor_v81 = os.path.join(ROOT, "runs/old_star_opt/scout-6/v081_sl_100c_s5_opt.m64")
    best = H.run_atlas_guided(
        ready_m64, a_uncap, os.path.join(w, "solve_v81"),
        f"stars:{st0 + 1}", 3.5,
        guide_m64=donor_v81, guide_rom=C.JP_ROM,
        guide_from=134804, guide_to=137141,
    )
    if best:
        out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=True)
        ckpt = os.path.join(CLEANUP, f"ckpt_{st1}star_sl_100c.m64")
        C.save_m64(ckpt, hdr, out)
        print(f"[WIN!! V081 GUIDED] {st1}★ SL:100c (SL 7/7!!) lvl={lvl1} -> {ckpt}", flush=True)
        return

    # Attempt 2: Guide Stage A into 10.2 Igloo via sl_v8[131058:132200] (1,112f!) -> then unmodified coin100_sl_jp.json!
    donor_v8 = os.path.join(ROOT, "runs/coin100_sl_jp_v8/best.m64")
    a_ig = H.build_coin100_atlas(
        os.path.join(ROOT, "oss2/atlases/coin100_sl_jp.json"),
        os.path.join(w, "atlas_ig.json"), st0, st0 + 1, hub=(6, 2),
        dw_extra={"RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0, "WarpHole::Enter": 150.0},
    )
    ig_best = H.run_atlas_guided(
        ready_m64, a_ig, os.path.join(w, "solve_igloo_guided"),
        f"stars:{st0}@10.2", 2.0,
        guide_m64=donor_v8, guide_rom=C.JP_ROM,
        guide_from=131058, guide_to=132200,
    )
    if ig_best:
        print(f"[ENTERED 10.2 IGLOO!!] {ig_best}", flush=True)
        ig_ready = H.ready_for_atlas(jp_gen, hdr, ig_best, os.path.join(w, "igloo_ready.m64"))
        best = H.run_atlas_v2(ig_ready, a_uncap, os.path.join(w, "solve_from_igloo1"), f"stars:{st0 + 1}", 4.5, use_gpu=True, use_geo=True)
        if not best:
            best = H.run_atlas_v2(ig_ready, a_uncap, os.path.join(w, "solve_from_igloo2"), f"stars:{st0 + 1}", 3.5, use_gpu=True, use_geo=True, load_run=os.path.join(w, "solve_from_igloo1"))
    else:
        # Pure uncapped explore in 10.1 (no <30c throttle!)
        best = H.run_atlas_v2(ready_m64, a_uncap, os.path.join(w, "solve_uncap_exp"), f"stars:{st0 + 1}", 4.5, use_gpu=True, use_geo=True)

    if best:
        out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=True)
        ckpt = os.path.join(CLEANUP, f"ckpt_{st1}star_sl_100c.m64")
        C.save_m64(ckpt, hdr, out)
        print(f"[WIN!! SL:100c] {st1}★ SL:100c (SL 7/7!!) lvl={lvl1} -> {ckpt}", flush=True)


if __name__ == "__main__":
    main()
