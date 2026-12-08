#!/usr/bin/env python3
"""Bank 117★ THI:100c + 118★ THI:S3 (THI 7/7!!) from ckpt_116star_sl_100c.m64!

Strategy:
  1. Walk 6.1 -> 6.2 Upstairs -> enter Course_THI_Huge (13.1, Act 1) via Upstairs_74to118.
  2. THI:100c (117★):
     - Try direct splice of runs/coin100_thi_jp_v2/best.m64 (103c, r_trig=0).
     - Iterative Max-Coin Ratchet (coin_step=4 -> coin_step=1 once >=78c, safe dry-land cuts!).
  3. THI:S3 (118★, THI 7/7!!):
     - Enter 13.1 Act 3, talk to Koopa the Quick to start race (or let THIKoopaTalk + KoopaRace::ReachFlag/Claim win!),
       with Npc::Talk kept sensible (18.0) and KoopaRace::ReachFlag=180.0, KoopaRace::Claim=220.0, Tech::ThiBlj=60.0!
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jp_core as C
import castle_nav as CN
import pass1_helpers as H
from clear_upstairs_2f import ensure_upstairs_2f
from splice_pass1_109_to_120 import extract_donor_course_slice, try_splice_on_entry

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CLEANUP = os.path.join(ROOT, "runs/jp120_cleanup")

DW_2F_THI = {
    "Door::Enter": 60.0,
    "Painting::Enter": 95.0,
    "StarDoor::*": 0.0,
    "Tech::Climb3F": 0.0,
    "TtcClock::EnterAt": 0.0,
    "BowserStage::*": 0.0,
}


def build_thi_ratchet_atlas(out_json, st0, tgt, coin_step=4):
    d = json.load(open(os.path.join(ROOT, "oss2/atlases/coin100_thi_jp.json")))
    dw = d["config"]["directive_weights"]
    dw["Coin::Collect"] = 100.0
    dw["CoinFormation::Sweep"] = 95.0
    dw["Coins::ClusterTour"] = 90.0
    dw["Coins::Reach100"] = 120.0
    dw["Enemy::Defeat"] = 125.0
    dw["BlueCoinSwitch::Pound"] = 110.0
    dw["BlueCoinSwitch::Press"] = 110.0
    dw["BlueCoinSwitch::Run"] = 110.0
    dw["HiddenBlueCoin::Collect"] = 110.0
    dw["Star::Collect"] = 180.0
    dw["Npc::Talk"] = 0.0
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
                p["directive_rules"] = []
    os.makedirs(os.path.dirname(out_json), exist_ok=True)
    json.dump(d, open(out_json, "w"))
    return out_json


def export_safe_highest_coin(jp_gen, hdr, run_dir, min_f, out_m64):
    """Find highest-coin cell in run_dir (any stage id k[1]==9!) and pick a safe non-KB node!"""
    cands = []
    for ln in open(os.path.join(run_dir, "cells.jsonl")):
        c = json.loads(ln)
        if c["frames"] < min_f:
            continue
        co = -1
        for k in c["key"]:
            if k[1] == 9 and k[0] >= 4:
                co = max(co, k[2])
        if co >= 0:
            cands.append((co, -c["frames"], c["node"]))
    if not cands:
        return None, 0
    cands.sort(reverse=True)
    BAD_ACTS = {0x010208B7, 0x010208B6, 0x00020462, 0x00020463, 0x00021312, 0x00021317}
    best_any = None
    for co, neg_f, nid in cands[:12]:
        pads = H.export_tree_node_m64(run_dir, nid, hdr, out_m64)
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in pads: g.step_game(p)
        if best_any is None or sj.coins > best_any[0]:
            best_any = (int(sj.coins), pads)
        if sj.level == 13 and sj.action not in BAD_ACTS and sj.pos[1] > -3500:
            C.save_m64(out_m64, hdr, pads)
            return out_m64, int(sj.coins)
    if best_any is not None:
        C.save_m64(out_m64, hdr, best_any[1])
        return out_m64, best_any[0]
    return None, 0


def enter_thi_huge_2f(jp_gen, hdr, cur_m64, want_act, out_m64):
    """Deterministic 2-second walk from ANYWHERE on 6.2 (stairs, 2F floor, or THI hallway!) into 13.1 THI_Huge!"""
    _, pads = C.load_m64(cur_m64)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    tr = list(pads)
    if sj.level == 6 and sj.area == 2 and sj.pos[1] < 1150:
        _, p_climb = C.load_m64(os.path.join(CLEANUP, "c1_wdw_s3/hub_gp0/enter/best.m64"))
        for p in p_climb[228161:228455]:
            g.step_game(p); tr.append(p)
            if sj.level == 6 and sj.area == 2 and 1190 <= sj.pos[1] <= 1220 and sj.pos[2] < 1000:
                break
        for _ in range(40):
            if sj.action == C.ACT_IDLE: break
            g.step_game(C.NEUTRAL_PAD); tr.append(C.NEUTRAL_PAD)
    # If outside THI hallway (x > -2850), walk through THI door at (-2846, 1203, 1810)!
    if sj.pos[0] > -2900:
        for tx, ty, tz in [
            (-1600.0, 1203.0, 1810.0),
            (-2650.0, 1203.0, 1810.0),
            (-3100.0, 1203.0, 1810.0),  # opens & crosses THI door!
        ]:
            if sj.level == 13 or sj.act_select: break
            CN.steer_to_point(g, sj, tr, tx, ty, tz, tol=110.0, max_frames=260, jump_if_high=False, stop_level=13)
    # Inside THI hallway (x < -2900): walk to THI Huge painting on north wall (-4705, 1306, -3241)!
    for tx, ty, tz in [
        (-4750.0, 1350.0, 1400.0),
        (-4850.0, 1326.0, -300.0),
        (-4750.0, 1326.0, -2000.0),
        (-4705.0, 1306.0, -2950.0),
    ]:
        if sj.level == 13 or sj.act_select: break
        CN.steer_to_point(g, sj, tr, tx, ty, tz, tol=140.0, max_frames=260, jump_if_high=True, stop_level=13)
    # Jump straight -Z into the THI Huge painting at (-4705, 1550, -3241) holding A 12f for full height!
    for i in range(160):
        if sj.level == 13 or sj.act_select: break
        # First 20f step slightly back if glued to wall, then full-height jump -Z into painting!
        if i < 20 and sj.pos[2] < -3150:
            sx, sy = CN.steer_stick(sj, -4705.0, -2800.0)
            btn = 0
        else:
            sx, sy = CN.steer_stick(sj, -4705.0, -3600.0)
            btn = C.A_BTN if ((i - 20) % 28 < 14) else 0
        p = C.GamePad(btn, sx, sy)
        g.step_game(p); tr.append(p)
    if not (sj.level == 13 or sj.act_select):
        print(f"  [THI ENTER MISS] pos={tuple(round(x,1) for x in sj.pos)} lv={sj.level}.{sj.area}", flush=True)
        return None, None
    ok = CN.finish_act_select_in_place(g, sj, tr, 13, want_act, goal_area=1, jp_gen=jp_gen)
    print(f"  [THI ENTER OK={ok}] lv={sj.level}.{sj.area} act={sj.act} (want {want_act}) f={len(tr)}", flush=True)
    if not ok:
        return None, None
    os.makedirs(os.path.dirname(out_m64), exist_ok=True)
    C.save_m64(out_m64, hdr, tr)
    return tr, out_m64


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    cur = sys.argv[1] if len(sys.argv) > 1 else os.path.join(CLEANUP, "ckpt_116star_2f_floor.m64")
    hdr, _ = C.load_m64(cur)
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
    print(f"START THI CLOSER: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. 117★ THI:100c (Resume from round_1 highest-coin node -> Ratchet to 100c!)
    # =========================================================================
    if "100c" in miss.get("THI", []):
        print("\n=== 1. THI:100c (Ratchet from round_1 -> 100c!) ===", flush=True)
        w = os.path.join(CLEANUP, "thi_117_100c")
        os.makedirs(w, exist_ok=True)
        r1_dir = os.path.join(w, "round_1")
        cur_seed, mc = None, 0
        if os.path.exists(os.path.join(r1_dir, "cells.jsonl")) and st == 116:
            cur_seed, mc = export_safe_highest_coin(jp_gen, hdr, r1_dir, 261500, os.path.join(w, "seed_from_r1.m64"))
            print(f"  [RESUMED FROM ROUND 1 -> {mc}c] {cur_seed}", flush=True)
        if not cur_seed:
            ep, ep_m64 = enter_thi_huge_2f(jp_gen, hdr, cur, 1, os.path.join(w, "thi_entry_act1.m64"))
            assert ep, "Failed to enter 13.1 THI_Huge!"
            cur_seed = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w, "seed_ready.m64"))
            mc = 0

        for r in range(2, 7):
            cstep = 1 if mc >= 72 else 4
            atlas = build_thi_ratchet_atlas(os.path.join(w, f"atlas_r{r}.json"), st, st + 1, coin_step=cstep)
            n_seed = (os.path.getsize(cur_seed) - 1024) // 4
            rdir = os.path.join(w, f"round_{r}")
            best = H.run_atlas_v2(cur_seed, atlas, rdir, f"stars:{st + 1}", 2.5, use_gpu=True, use_geo=True)
            if best:
                out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=True)
                cur = os.path.join(CLEANUP, f"ckpt_{st1}star_thi_100c.m64")
                C.save_m64(cur, hdr, out)
                cur = ensure_upstairs_2f(jp_gen, hdr, cur)
                _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
                print(f"[WIN!! RATCHET R{r}] {st}★ THI:100c -> {cur}", flush=True)
                break
            nxt = os.path.join(w, f"seed_after_r{r}.m64")
            nxt_p, mc = export_safe_highest_coin(jp_gen, hdr, rdir, n_seed, nxt)
            print(f"  [THI RATCHET R{r} -> {mc}c] {nxt_p}", flush=True)
            if nxt_p and mc > 0:
                cur_seed = nxt_p
            else:
                break

    # =========================================================================
    # 2. 118★ THI:S3 (THI 7/7!! Koopa the Quick Act 3 — US 7310M V077 Guided!)
    # =========================================================================
    if "S3" in miss.get("THI", []):
        print("\n=== 2. THI:S3 (THI 7/7!! Koopa the Quick Act 3 — US 7310M V077 Guided!) ===", flush=True)
        w = os.path.join(CLEANUP, "thi_118_s3")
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
            if not best:
                best = H.run_atlas_v2(ready_m64, a_s3, os.path.join(w, "solve_exp"), f"stars:{st + 1}", 3.0, use_gpu=True, use_geo=True, load_run=os.path.join(w, "solve_guided"))
            if best:
                out, st1, lvl1 = H.settle_state(jp_gen, hdr, best, want_exit_course=False)
                cur = os.path.join(CLEANUP, f"ckpt_{st1}star_thi_s3.m64")
                C.save_m64(cur, hdr, out)
                _, _, st, lvl, *_, miss = H.inspect_m64(jp_gen, cur)
                print(f"[WIN!!] {st}★ THI:S3 (THI 7/7!!) lvl={lvl} missing={miss} -> {cur}", flush=True)

    print(f"\n=== THI CLOSER DONE: {cur} -> {st}★ at {lvl}, missing={miss} ===", flush=True)


if __name__ == "__main__":
    main()
