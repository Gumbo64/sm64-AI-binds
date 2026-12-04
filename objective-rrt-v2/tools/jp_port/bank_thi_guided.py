#!/usr/bin/env python3
"""Bank 117★ THI:100c (JP-guided coin100_thi_jp_v2 + coin_step=1 ratchet!)
and 118★ THI:S3 (THI 7/7!! US 7310M V077 Koopa Race guided!)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jp_core as C
import pass1_helpers as H
from clear_upstairs_2f import ensure_upstairs_2f
from bank_thi_117_118 import enter_thi_huge_2f, build_thi_ratchet_atlas, export_safe_highest_coin

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CLEANUP = os.path.join(ROOT, "runs/jp120_cleanup")


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(CLEANUP, "ckpt_116star_2f_floor.m64")
    hdr, _ = C.load_m64(cur)
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
    print(f"START THI GUIDED: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. 117★ THI:100c (JP-Guided coin100_thi_jp_v2 + coin_step=1 finisher!)
    # =========================================================================
    if "100c" in miss.get("THI", []):
        print("\n=== 1. THI:100c (JP-Guided coin100_thi_jp_v2[127223:142050]!) ===", flush=True)
        w = os.path.join(CLEANUP, "thi_117_guided")
        os.makedirs(w, exist_ok=True)
        donor = os.path.join(ROOT, "runs/coin100_thi_jp_v2/best.m64")
        ep_m64 = os.path.join(CLEANUP, "thi_117_100c/thi_entry_act1.m64")
        if not os.path.exists(ep_m64) or st != 116:
            ep, ep_m64 = enter_thi_huge_2f(jp_gen, hdr, cur, 1, os.path.join(w, "thi_entry_act1.m64"))
            assert ep
        ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
        # Boost WarpPipe + WarpHole + Enemy + BlueCoinSwitch so it follows thi_v2 through 13.1 -> 13.2 -> 13.3 -> 13.1!
        a1 = build_thi_ratchet_atlas(os.path.join(w, "atlas_g1.json"), st, st + 1, coin_step=2)
        d = json.load(open(a1))
        d["config"]["directive_weights"]["Pipe::*"] = 45.0
        d["config"]["directive_weights"]["WarpPipe::*"] = 45.0
        d["config"]["directive_weights"]["WarpHole::Enter"] = 45.0
        d["config"]["directive_weights"]["Warp::*"] = 45.0
        d["config"]["directive_weights"]["RedCoin::Next"] = 95.0
        d["config"]["directive_weights"]["RedCoin::Chain2"] = 80.0
        json.dump(d, open(a1, "w"))

        # Stage 1: Guide full 13.1 -> 13.2 -> 13.3 -> 103c (4.0m)
        best = H.run_atlas_guided(
            ready_m64, a1, os.path.join(w, "solve_g1"),
            f"stars:{st + 1}", 4.0,
            guide_m64=donor, guide_rom=C.JP_ROM,
            guide_from=127223, guide_to=142050,
        )
        if not best:
            # Stage 2: Export highest-coin safe node from solve_g1 and close with coin_step=1!
            n_seed = (os.path.getsize(ready_m64) - 1024) // 4
            mid_p, mc = export_safe_highest_coin(jp_gen, hdr, os.path.join(w, "solve_g1"), n_seed, os.path.join(w, "seed_mid.m64"))
            print(f"  [THI G1 -> {mc}c] {mid_p}", flush=True)
            if mid_p and mc > 0:
                a2 = build_thi_ratchet_atlas(os.path.join(w, "atlas_g2.json"), st, st + 1, coin_step=1)
                d2 = json.load(open(a2))
                d2["config"]["directive_weights"]["Pipe::*"] = 45.0
                d2["config"]["directive_weights"]["WarpPipe::*"] = 45.0
                d2["config"]["directive_weights"]["WarpHole::Enter"] = 45.0
                d2["config"]["directive_weights"]["RedCoin::Next"] = 110.0
                json.dump(d2, open(a2, "w"))
                best = H.run_atlas_guided(
                    mid_p, a2, os.path.join(w, "solve_g2"),
                    f"stars:{st + 1}", 3.5,
                    guide_m64=donor, guide_rom=C.JP_ROM,
                    guide_from=133000, guide_to=142050,
                )
                if not best:
                    mid2, mc2 = export_safe_highest_coin(jp_gen, hdr, os.path.join(w, "solve_g2"), (os.path.getsize(mid_p)-1024)//4, os.path.join(w, "seed_mid2.m64"))
                    print(f"  [THI G2 -> {mc2}c] {mid2}", flush=True)
                    if mid2 and mc2 >= mc:
                        best = H.run_atlas_v2(mid2, a2, os.path.join(w, "solve_g3"), f"stars:{st + 1}", 3.0, use_gpu=True, use_geo=True)

        if best:
            out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=True)
            cur = os.path.join(CLEANUP, f"ckpt_{st1}star_thi_100c.m64")
            C.save_m64(cur, hdr, out)
            cur = ensure_upstairs_2f(jp_gen, hdr, cur)
            _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
            print(f"[WIN!!] {st}★ THI:100c -> {cur}", flush=True)

    # =========================================================================
    # 2. 118★ THI:S3 (THI 7/7!! US 7310M V077 Koopa the Quick Guided!)
    # =========================================================================
    if "S3" in miss.get("THI", []):
        print("\n=== 2. THI:S3 (THI 7/7!! US 7310M V077 Koopa the Quick Guided!) ===", flush=True)
        w = os.path.join(CLEANUP, "thi_118_s3_guided")
        os.makedirs(w, exist_ok=True)
        ep, ep_m64 = enter_thi_huge_2f(jp_gen, hdr, cur, 3, os.path.join(w, "thi_entry_act3.m64"))
        if ep:
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
            a_s3 = H.build_visit_atlas(
                ["Course_THI_Huge"], os.path.join(w, "atlas_thi_s3.json"), st, st + 1, hub=(6, 2),
                dw_extra={
                    "Npc::Talk": 28.0,
                    "KoopaRace::ReachFlag": 180.0,
                    "KoopaRace::Claim": 220.0,
                    "Tech::ThiBlj": 45.0,
                    "Tech::HyperWalk": 45.0,
                    "Star::Collect": 220.0,
                },
            )
            rt = json.load(open(C.ROUTE_JSON))
            v77 = rt["visits"][77]
            best = H.run_atlas_guided(
                ready_m64, a_s3, os.path.join(w, "solve_guided"),
                f"stars:{st + 1}", 3.5,
                guide_m64=C.US_M64, guide_rom=C.US_ROM,
                guide_from=v77["entry_frame"], guide_to=v77["exit_frame"],
            )
            if best:
                out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=False)
                cur = os.path.join(CLEANUP, f"ckpt_{st1}star_thi_s3.m64")
                C.save_m64(cur, hdr, out)
                _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
                print(f"[WIN!!] {st}★ THI:S3 (THI 7/7!!) lvl={lvl} missing={miss} -> {cur}", flush=True)

    print(f"\n=== THI GUIDED DONE: {cur} -> {st}★ at {lvl}, missing={miss} ===", flush=True)


if __name__ == "__main__":
    main()
