#!/usr/bin/env python3
"""Bank 117★ THI:S3 (with Course_THI_Cave included!) + 118★ THI:100c (4-stage chunked JP-guided thi_v2!)."""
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


def verified_win(jp_gen, m64_path, want_stars):
    if not m64_path or not os.path.exists(m64_path):
        return False
    _, _, st_v, *_ = H.inspect_m64(jp_gen, m64_path)
    return st_v >= want_stars


def export_furthest_frame_node(run_dir, min_f, hdr, out_m64):
    best = (0, None)
    for ln in open(os.path.join(run_dir, "cells.jsonl")):
        c = json.loads(ln)
        if c["frames"] > min_f and c["frames"] > best[0]:
            best = (c["frames"], c["node"])
    if best[1] is None:
        return None
    H.export_tree_node_m64(run_dir, best[1], hdr, out_m64)
    return out_m64


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(CLEANUP, "ckpt_116star_2f_floor.m64")
    hdr, _ = C.load_m64(cur)
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
    print(f"START THI CHUNKED: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. 117★ THI:S3 — INCLUDE Course_THI_Cave + 2-Stage US 7310M V077 Guided!
    # =========================================================================
    if "S3" in miss.get("THI", []):
        print("\n=== 1. THI:S3 (Course_THI_Huge + Course_THI_Cave, 2-Stage V077 Guided!) ===", flush=True)
        w = os.path.join(CLEANUP, "thi_chunk_s3")
        os.makedirs(w, exist_ok=True)
        ep, ep_m64 = enter_thi_huge_2f(jp_gen, hdr, cur, 3, os.path.join(w, "thi_entry_act3.m64"))
        assert ep
        ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
        a_s3 = H.build_visit_atlas(
            ["Course_THI_Huge", "Course_THI_Cave"], os.path.join(w, "atlas_thi_s3.json"), st, st + 1, hub=(6, 2),
            dw_extra={
                "Npc::Talk": 35.0,
                "KoopaRace::ReachFlag": 200.0,
                "KoopaRace::Claim": 240.0,
                "Tech::ThiBlj": 55.0,
                "Tech::HyperWalk": 55.0,
                "Star::Collect": 240.0,
            },
        )
        # Stage 1: Full V077 (94629..96894) with Course_THI_Cave enabled!
        best = H.run_atlas_guided(
            ready_m64, a_s3, os.path.join(w, "solve_s1"),
            f"stars:{st + 1}", 3.5,
            guide_m64=C.US_M64, guide_rom=C.US_ROM,
            guide_from=94629, guide_to=96894,
        )
        if not verified_win(jp_gen, best, st + 1):
            # Stage 2: Export furthest cell (near Koopa at 95754!) and finish 95400..96894!
            n_s = (os.path.getsize(ready_m64) - 1024) // 4
            mid = export_furthest_frame_node(os.path.join(w, "solve_s1"), n_s, hdr, os.path.join(w, "seed_s2.m64"))
            if mid:
                best = H.run_atlas_guided(
                    mid, a_s3, os.path.join(w, "solve_s2"),
                    f"stars:{st + 1}", 3.5,
                    guide_m64=C.US_M64, guide_rom=C.US_ROM,
                    guide_from=95400, guide_to=96894,
                )
        if verified_win(jp_gen, best, st + 1):
            out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=False)
            cur = os.path.join(CLEANUP, f"ckpt_{st1}star_thi_s3.m64")
            C.save_m64(cur, hdr, out)
            cur = ensure_upstairs_2f(jp_gen, hdr, cur)
            _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
            print(f"[WIN!!] {st}★ THI:S3 -> {cur} (missing={miss})", flush=True)

    # =========================================================================
    # 2. 118★ THI:100c (THI 7/7!! 4-Stage Chunked JP-Guided coin100_thi_jp_v2!)
    # =========================================================================
    if "100c" in miss.get("THI", []):
        print("\n=== 2. THI:100c (THI 7/7!! 4-Stage Chunked JP-Guided thi_v2!) ===", flush=True)
        w = os.path.join(CLEANUP, "thi_chunk_100c")
        os.makedirs(w, exist_ok=True)
        donor = os.path.join(ROOT, "runs/coin100_thi_jp_v2/best.m64")
        ep, ep_m64 = enter_thi_huge_2f(jp_gen, hdr, cur, 1, os.path.join(w, "thi_entry_act1.m64"))
        assert ep
        cur_seed = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))

        chunks = [
            # (name, g_from, g_to, mins, coin_step)
            ("c1_0_to_30c", 127223, 131400, 2.5, 2),
            ("c2_30_to_55c", 131200, 136800, 2.5, 2),
            ("c3_55_to_80c", 136500, 140500, 2.5, 2),
            ("c4_80_to_100c", 139300, 142050, 3.0, 1),
        ]
        mc = 0
        won_100 = False
        for cname, gf, gt, mins, cstep in chunks:
            a_c = build_thi_ratchet_atlas(os.path.join(w, f"atlas_{cname}.json"), st, st + 1, coin_step=cstep)
            d = json.load(open(a_c))
            dw = d["config"]["directive_weights"]
            dw["Pipe::*"] = 45.0
            dw["WarpPipe::*"] = 45.0
            dw["WarpHole::Enter"] = 45.0
            dw["Warp::*"] = 45.0
            dw["RedCoin::Next"] = 100.0
            dw["RedCoin::Chain2"] = 85.0
            json.dump(d, open(a_c, "w"))

            rdir = os.path.join(w, f"solve_{cname}")
            best = H.run_atlas_guided(
                cur_seed, a_c, rdir,
                f"stars:{st + 1}", mins,
                guide_m64=donor, guide_rom=C.JP_ROM,
                guide_from=gf, guide_to=gt,
            )
            if verified_win(jp_gen, best, st + 1):
                out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=True)
                cur = os.path.join(CLEANUP, f"ckpt_{st1}star_thi_100c.m64")
                C.save_m64(cur, hdr, out)
                cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
                print(f"[WIN!! {cname}] {st}★ THI:100c (THI 7/7!!) -> {cur}", flush=True)
                won_100 = True
                break
            n_s = (os.path.getsize(cur_seed) - 1024) // 4
            nxt = os.path.join(w, f"seed_after_{cname}.m64")
            nxt_p, mc_new = export_safe_highest_coin(jp_gen, hdr, rdir, n_s, nxt)
            print(f"  [CHUNK {cname} -> {mc_new}c (prev {mc}c)] {nxt_p}", flush=True)
            if nxt_p and mc_new > mc:
                cur_seed = nxt_p
                mc = mc_new

        if not won_100 and mc >= 70:
            # Final coin_step=1 pure explore finisher from highest coin seed!
            a_fin = build_thi_ratchet_atlas(os.path.join(w, "atlas_fin.json"), st, st + 1, coin_step=1)
            best = H.run_atlas_v2(cur_seed, a_fin, os.path.join(w, "solve_fin"), f"stars:{st + 1}", 3.5, use_gpu=True, use_geo=True)
            if verified_win(jp_gen, best, st + 1):
                out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=True)
                cur = os.path.join(CLEANUP, f"ckpt_{st1}star_thi_100c.m64")
                C.save_m64(cur, hdr, out)
                cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
                print(f"[WIN!! FINISHER] {st}★ THI:100c (THI 7/7!!) -> {cur}", flush=True)

    print(f"\n=== THI CHUNKED DONE: {cur} -> {st}★ at {lvl}, missing={miss} ===", flush=True)


if __name__ == "__main__":
    main()
