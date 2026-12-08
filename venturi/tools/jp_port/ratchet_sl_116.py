#!/usr/bin/env python3
"""Iterative Max-Coin Ratchet for 116★ SL:100c (SL 7/7!!) from partial_sl_ig2.m64 (49c in 10.1!).

Each round (2.5m, 4T):
  - Runs uncapped Course_SL (WarpHole::Enter=0.0 so it never re-enters empty Igloo!, coin_step=4,
    RedCoin::Next=85 + Moneybag::Stomp=120 + Coin::Collect=100 + Enemy::Defeat=100).
  - If it wins -> saves ckpt_116star_sl_100c.m64 and exits!
  - If not -> exports the EXACT highest-coin node from tree.bin and ratchets the next round from THERE!
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jp_core as C
import pass1_helpers as H

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CLEANUP = os.path.join(ROOT, "runs/jp120_cleanup")


def build_sl_ratchet_atlas(out_json, st0, tgt):
    d = json.load(open(os.path.join(ROOT, "oss2/atlases/coin100_sl_jp.json")))
    dw = d["config"]["directive_weights"]
    dw["WarpHole::Enter"] = 0.0
    dw["Warp::*"] = 0.0
    dw["RedCoin::Next"] = 85.0
    dw["RedCoin::Chain2"] = 70.0
    dw["Coin::Collect"] = 100.0
    dw["CoinFormation::Sweep"] = 90.0
    dw["Coins::ClusterTour"] = 85.0
    dw["Moneybag::Reveal"] = 110.0
    dw["Moneybag::Stomp"] = 125.0
    dw["Enemy::Defeat"] = 100.0
    dw["Object::Break"] = 80.0
    dw["Shell::*"] = 70.0
    dw["Star::Collect"] = 160.0
    for ch in d["atlas"]["children"]:
        if ch.get("kind") == "Stage":
            p = ch["params"]
            if ch["name"] == "Course_SL":
                p["min_stars"] = st0
                p["max_stars"] = tgt
                p["coin_step"] = 4
                p["directive_rules"] = []
            elif ch["name"].startswith("Hub") or p.get("level") == 6:
                p["min_stars"] = tgt
                p.pop("max_stars", None)
            else:
                p["min_stars"] = st0
                p["max_stars"] = tgt
    os.makedirs(os.path.dirname(out_json), exist_ok=True)
    json.dump(d, open(out_json, "w"))
    return out_json


def export_highest_coin_node(jp_gen, hdr, run_dir, min_f, out_m64):
    best = (-1, -1, None)
    for ln in open(os.path.join(run_dir, "cells.jsonl")):
        c = json.loads(ln)
        if c["frames"] < min_f:
            continue
        co = -1
        for k in c["key"]:
            if k[0] == 5 and k[1] == 9:
                co = max(co, k[2])
        if (co, -c["frames"]) > (best[0], best[1]):
            best = (co, -c["frames"], c["node"])
    if best[2] is None:
        return None, 0
    pads = H.export_tree_node_m64(run_dir, best[2], hdr, out_m64)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    return out_m64, int(sj.coins)


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    seed = os.path.join(CLEANUP, "partial_sl_ig2.m64")
    hdr, _ = C.load_m64(seed)
    _, _, st0, lvl0, *_, miss0 = H.inspect_m64(jp_gen, seed)
    print(f"START SL RATCHET: {seed} -> {st0}★ at {lvl0}, missing={miss0}", flush=True)

    w = os.path.join(CLEANUP, "sl_116_ratchet")
    os.makedirs(w, exist_ok=True)
    atlas = build_sl_ratchet_atlas(os.path.join(w, "atlas_ratchet.json"), st0, st0 + 1)

    cur_seed = seed
    for r in range(1, 5):
        n_seed = (os.path.getsize(cur_seed) - 1024) // 4
        rdir = os.path.join(w, f"round_{r}")
        best = H.run_atlas_v2(cur_seed, atlas, rdir, f"stars:{st0 + 1}", 2.5, use_gpu=True, use_geo=True)
        if best:
            out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=True)
            ckpt = os.path.join(CLEANUP, f"ckpt_{st1}star_sl_100c.m64")
            C.save_m64(ckpt, hdr, out)
            print(f"[WIN!! RATCHET R{r}] {st1}★ SL:100c (SL 7/7!!) lvl={lvl1} f={len(out)} -> {ckpt}", flush=True)
            return
        nxt = os.path.join(w, f"seed_after_r{r}.m64")
        nxt_p, mc = export_highest_coin_node(jp_gen, hdr, rdir, n_seed, nxt)
        print(f"  [RATCHET R{r} -> {mc}c] {nxt_p}", flush=True)
        if nxt_p and mc > 0:
            cur_seed = nxt_p
        else:
            break


if __name__ == "__main__":
    main()
