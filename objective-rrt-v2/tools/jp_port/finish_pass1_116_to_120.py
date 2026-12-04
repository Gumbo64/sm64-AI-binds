#!/usr/bin/env python3
"""Bank 117★ THI:100c + 118★ THI:S3 (THI 7/7!!) cleanly from ckpt_116star_2f_floor.m64!

1. THI:100c (117★):
   - Fresh 13.1 Act 1 entry (right next to the Huge Goombas & NW pipe!).
   - UNMODIFIED proven oss2/atlases/coin100_thi_jp.json (ONLY updating min_stars=116, max_stars=117,
     coin_step=6 — keeping ALL proven directive_rules, key_supply_sig, key_coin_pareto, and Pipe/WarpHole!).
   - Run 4.5m pure explore (GPU+geo), and if needed warm --load-run continuation (3.5m) so ALL
     13.1 / 13.2 / 13.3 frontier cells stay alive together!
2. THI:S3 (118★, THI 7/7!!):
   - Fresh 13.1 Act 3 entry -> pure explore Course_THI_Huge (THIKoopaTalk + THIKoopaRace + THIKoopaClaim
     + THIHugeStar, Tech::ThiBlj=0.0 so Mario walks straight up to Koopa, races to flag, grabs S3!).
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jp_core as C
import pass1_helpers as H
from bank_thi_117_118 import enter_thi_huge_2f
from clear_upstairs_2f import ensure_upstairs_2f

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CLEANUP = os.path.join(ROOT, "runs/jp120_cleanup")


def build_clean_coin100_thi_atlas(out_json, st0, tgt, coin_step=6):
    """EXACT proven coin100_thi_jp.json — ONLY update min_stars/max_stars and coin_step!"""
    d = json.load(open(os.path.join(ROOT, "oss2/atlases/coin100_thi_jp.json")))
    for ch in d["atlas"]["children"]:
        if ch.get("kind") == "Stage":
            p = ch["params"]
            if ch["name"].startswith("Hub") or p.get("level") == 6:
                p["min_stars"] = tgt
                p.pop("max_stars", None)
            else:
                p["min_stars"] = st0
                p["max_stars"] = tgt
                p["coin_step"] = coin_step
    os.makedirs(os.path.dirname(out_json), exist_ok=True)
    json.dump(d, open(out_json, "w"))
    return out_json


def verified_win(jp_gen, m64_path, want_stars):
    if not m64_path or not os.path.exists(m64_path):
        return False
    _, pads = C.load_m64(m64_path)
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pads:
        g.step_game(p)
    return sj.stars >= want_stars


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(CLEANUP, "ckpt_116star_2f_floor.m64")
    hdr, _ = C.load_m64(cur)
    _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
    print(f"START CLEAN THI 7/7: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. 117★ THI:100c (Unmodified proven coin100_thi_jp.json from fresh 13.1!)
    # =========================================================================
    if "100c" in miss.get("THI", []):
        print("\n=== 1. THI:100c (Proven coin100_thi_jp.json fresh from 13.1 Act 1!) ===", flush=True)
        w = os.path.join(CLEANUP, "thi_117_clean")
        os.makedirs(w, exist_ok=True)
        ep, ep_m64 = enter_thi_huge_2f(jp_gen, hdr, cur, 1, os.path.join(w, "thi_entry_act1.m64"))
        assert ep, "Failed to enter 13.1!"
        ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
        atlas = build_clean_coin100_thi_atlas(os.path.join(w, "atlas_thi_100c.json"), st, st + 1, coin_step=6)

        r1 = os.path.join(w, "solve_r1")
        best = H.run_atlas_v2(ready_m64, atlas, r1, f"stars:{st + 1}", 4.5, use_gpu=True, use_geo=True)
        if not verified_win(jp_gen, best, st + 1):
            r2 = os.path.join(w, "solve_r2_cont")
            best = H.run_atlas_v2(ready_m64, atlas, r2, f"stars:{st + 1}", 4.0, use_gpu=True, use_geo=True, load_run=r1)
        if verified_win(jp_gen, best, st + 1):
            out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=True)
            cur = os.path.join(CLEANUP, f"ckpt_{st1}star_thi_100c.m64")
            C.save_m64(cur, hdr, out)
            cur = ensure_upstairs_2f(jp_gen, hdr, cur)
            _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
            print(f"[WIN!! 117★ THI:100c] {st}★ lvl={lvl} missing={miss} -> {cur}", flush=True)

    # =========================================================================
    # 2. 118★ THI:S3 (THI 7/7!! Pure Explore Koopa Race Act 3, NO BLJ!)
    # =========================================================================
    if "S3" in miss.get("THI", []):
        print("\n=== 2. THI:S3 (THI 7/7!! Pure Explore Koopa Race Act 3!) ===", flush=True)
        w = os.path.join(CLEANUP, "thi_118_s3_explore")
        os.makedirs(w, exist_ok=True)
        cur = ensure_upstairs_2f(jp_gen, hdr, cur)
        ep, ep_m64 = enter_thi_huge_2f(jp_gen, hdr, cur, 3, os.path.join(w, "thi_entry_act3.m64"))
        if ep:
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
            a_s3 = H.build_visit_atlas(
                ["Course_THI_Huge"], os.path.join(w, "atlas_thi_s3.json"), st, st + 1, hub=(6, 2),
                dw_extra={
                    "Npc::Talk": 160.0,
                    "KoopaRace::ReachFlag": 240.0,
                    "KoopaRace::Claim": 260.0,
                    "KoopaRace::Await": 120.0,
                    "Star::Collect": 260.0,
                    "Tech::ThiBlj": 0.0,
                    "Tech::HyperWalk": 20.0,
                    "Coin::Collect": 0.0,
                    "CoinFormation::Sweep": 0.0,
                    "Coins::*": 0.0,
                    "Enemy::Defeat": 0.0,
                    "FirePiranha::*": 0.0,
                    "Pipe::*": 0.0,
                    "WarpHole::Enter": 0.0,
                    "Object::Break": 0.0,
                    "SecretTrigger::Touch": 0.0,
                    "Secrets::Tour": 0.0,
                },
            )
            r1 = os.path.join(w, "solve_r1")
            best = H.run_atlas_v2(ready_m64, a_s3, r1, f"stars:{st + 1}", 3.5, use_gpu=True, use_geo=True)
            if not verified_win(jp_gen, best, st + 1):
                r2 = os.path.join(w, "solve_r2")
                best = H.run_atlas_v2(ready_m64, a_s3, r2, f"stars:{st + 1}", 3.5, use_gpu=True, use_geo=True, load_run=r1)
            if verified_win(jp_gen, best, st + 1):
                out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=False)
                cur = os.path.join(CLEANUP, f"ckpt_{st1}star_thi_s3.m64")
                C.save_m64(cur, hdr, out)
                _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
                print(f"[WIN!! 118★ THI:S3 (THI 7/7!!)] {st}★ lvl={lvl} missing={miss} -> {cur}", flush=True)

    print(f"\n=== CLEAN THI 7/7 DONE: {cur} -> {st}★ at {lvl}, missing={miss} ===", flush=True)


if __name__ == "__main__":
    main()
