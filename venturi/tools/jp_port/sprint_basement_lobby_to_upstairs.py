#!/usr/bin/env python3
"""Tree-ratcheting #149 Basement + Lobby Sprint (99★ -> 103★ -> 6.2 Upstairs!):
  1. SSL:S6 (99 -> 100★): Export 4/5-secrets cell from p1_01d_ssl_s6_clean/solve/tree.bin -> 15s final secret + S6!
  2. HMC:S2 (100 -> 101★): Walk SSL exit -> HMC Act 2 -> #149 Course_HMC (stripped HMCCap) with red-coin tree ratcheting!
  3. Teleport 6.3 -> 6.1 Lobby: Step into HMC pool -> Pause -> Exit Course -> 6.1 Lobby (1s)!
  4. JRB:S2 (101 -> 102★): #149 hub bridge Lobby -> JRB Act 2 -> @scout-5 verified 45s Eel recipe!
  5. JRB:S4 (102 -> 103★): Re-enter JRB Act 4 -> #149 Course_JRB with red-coin tree ratcheting!
  6. Walk/bridge 6.1 Lobby -> 6.2 Upstairs (103★ ready for 2F + 3F + Finale)!
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator
import jp_core as C
from blitz_basement_lobby import apply_7310m_prefix
from pass1_helpers import (
    OBRRT_ROOT, OUT_DIR, STAR120_JP,
    inspect_m64, run_atlas_v2, build_visit_atlas, settle_state,
    walk_and_enter, enter_course_hub_bridge, export_best_cell_from_run,
)
from clear_basement_lobby import WPS_TO_HMC_FROM_DOOR62, WPS_TO_HMC_FROM_SSL_EXIT


def ratchet_red_coin_star(jp_gen, hdr, seed_m64, atlas_json, work_dir, st, hub, *, course_stage, max_rounds=3, mins_per_round=1.5, use_gpu=True, use_geo=True):
    """Run atlas_search up to max_rounds, automatically exporting the highest red_coins cell
    from tree.bin after each round so partial progress (e.g. 4/8 -> 7/8 -> 8/8+Star) ratchets monotonically!"""
    cur_seed = seed_m64
    best_rc_seen = -1
    for rd in range(1, max_rounds + 1):
        rdir = os.path.join(work_dir, f"round_{rd}")
        n_seed = (os.path.getsize(cur_seed) - 1024) // 4
        out = run_atlas_v2(cur_seed, atlas_json, rdir, f"stars:{st+1}", mins_per_round, use_gpu=use_gpu, use_geo=use_geo)
        if out:
            fp, st_n, lvl_n = settle_state(jp_gen, hdr, out)
            if st_n >= st + 1 and lvl_n == hub:
                return fp, st_n, lvl_n
        # Ratchet: export highest red_coins cell (field 4 on course_stage) strictly >= n_seed!
        def rc_score(c, objs):
            rc = 0
            in_stage = False
            for o, fi, v in c.get("key", []):
                nm = objs.get(o, "")
                if nm == course_stage:
                    in_stage = True
                    if fi == 4:
                        rc = max(rc, v)
            return rc if (in_stage and rc > best_rc_seen) else -1

        ratchet_m64 = os.path.join(work_dir, f"ratchet_r{rd}.m64")
        rpads, rscore = export_best_cell_from_run(rdir, hdr, ratchet_m64, rc_score, min_frames=n_seed)
        if rpads is not None and rscore is not None and rscore > best_rc_seen:
            best_rc_seen = rscore
            cur_seed = ratchet_m64
            print(f"  [RATCHET R{rd}] Advanced {course_stage} to {rscore}/8 red coins ({len(rpads)}f)!", flush=True)
        else:
            print(f"  [RATCHET R{rd}] No new red-coin high-water mark (stuck at {best_rc_seen}/8); stopping.", flush=True)
            break
    return None, st, None


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, us_pads = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    cur = os.path.join(OUT_DIR, "b103_unlocked_basement_99star.m64")
    for cand in ["ckpt_100star_ssls6.m64", "ckpt_101star_hmcs2.m64", "ckpt_102star_jrbs2.m64", "ckpt_103star_jrbs4.m64"]:
        p = os.path.join(OUT_DIR, cand)
        if os.path.exists(p):
            cur = p
    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"START: {cur} -> {st}★ at {lvl}, missing={miss}", flush=True)

    # =========================================================================
    # 1. SSL:S6 (99 -> 100★, SSL 7/7!) — Export 4/5-secrets cell from p1_01d_ssl_s6_clean!
    # =========================================================================
    if "S6" in miss.get("SSL", []):
        print("\n=== 1. SSL:S6 (Tree-export 4/5 secrets -> final 1 secret + S6!) ===", flush=True)
        w1 = os.path.join(OUT_DIR, "p1_01e_ssl_s6_ratchet")
        os.makedirs(w1, exist_ok=True)
        prev_run = os.path.join(OUT_DIR, "p1_01d_ssl_s6_clean/solve")
        seed_4of5 = os.path.join(w1, "ssl_4of5_secrets.m64")
        def sec_score(c, objs):
            left = None
            for o, fi, v in c.get("key", []):
                if objs.get(o) == "SSLPyramidSecrets" and fi == 2:
                    left = v
            return (5 - left) if left is not None else -1
        export_best_cell_from_run(prev_run, hdr, seed_4of5, sec_score, min_frames=165411)
        a1 = build_visit_atlas(
            {"Course_SSL_Pyramid"}, os.path.join(w1, "atlas.json"),
            st, st + 1, hub=(6, 3),
            star_collect=90.0, mission_star=0.0,
            dw_extra={
                "Secrets::Tour": 90.0,
                "SecretTrigger::Touch": 85.0,
                "Mission::ReachHiddenStar": 95.0,
                "WarpFloor::Enter": 0.0,
                "WarpHole::Enter": 0.0,
                "Coin::Collect": 0.0,
                "Object::Break": 0.0,
            },
            keep_children={"Course_SSL_Pyramid": {"SSLSecrets", "SSLPyramidSecrets", "SSLPyramidStar"}},
        )
        out1 = run_atlas_v2(seed_4of5, a1, os.path.join(w1, "solve"), f"stars:{st+1}", 1.5, use_gpu=True, use_geo=True)
        if out1:
            fp, st1, lvl1 = settle_state(jp_gen, hdr, out1)
            if st1 >= st + 1 and lvl1 == (6, 3):
                cur = os.path.join(OUT_DIR, f"ckpt_{st1}star_ssls6.m64")
                C.save_m64(cur, hdr, fp)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!!] SSL:S6 -> {st}★ at {lvl} ({len(fp)}f)! SSL 7/7 COMPLETE -> {cur}", flush=True)

    # =========================================================================
    # 2. HMC:S2 (100 -> 101★, HMC 7/7!) — Stripped HMCCap + automatic red-coin tree ratcheting!
    # =========================================================================
    if "S2" in miss.get("HMC", []) and lvl == (6, 3):
        print("\n=== 2. HMC:S2 (Stripped HMCCap + Automatic Red-Coin Tree Ratcheting!) ===", flush=True)
        w2 = os.path.join(OUT_DIR, "p1_02d_hmc_s2_ratchet")
        os.makedirs(w2, exist_ok=True)
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in pads: g.step_game(p)
        wps_hmc = WPS_TO_HMC_FROM_DOOR62 if sj.pos[2] > 0 else WPS_TO_HMC_FROM_SSL_EXIT
        hmc_pads, _, _ = walk_and_enter(jp_gen, hdr, pads, wps_hmc, 7, 2, goal_area=1)
        if hmc_pads:
            hmc_in = os.path.join(w2, "hmc_act2.m64")
            C.save_m64(hmc_in, hdr, hmc_pads)
            a2 = build_visit_atlas(
                {"Course_HMC"}, os.path.join(w2, "atlas.json"),
                st, st + 1, hub=(6, 3),
                star_collect=4.0, mission_star=0.0,
                dw_extra={
                    "Tech::FastExit": 0.0, "Cap::*": 0.0, "Object::Break": 0.0, "Hmc::MetalSwitch": 0.0,
                    "Hmc::DriveCoin": 80.0, "RedCoin::Ride": 70.0, "RedCoin::Next": 70.0,
                    "RedCoin::Chain2": 45.0, "Mission::ReachRedCoinStar": 95.0, "Pole::Climb": 20.0,
                },
                stage_patch={
                    "Course_HMC": {
                        "directive_weights": {"Tech::FastExit": 0.0, "Star::Collect": 4.0},
                        "key_red_coins": True, "key_red_coin_mask": True, "red_coin_star": 1,
                    },
                },
                keep_children={"Course_HMC": {"HMCStar"}},
            )
            fp2, st2, lvl2 = ratchet_red_coin_star(jp_gen, hdr, hmc_in, a2, w2, st, (6, 3), course_stage="Course_HMC", max_rounds=3, mins_per_round=1.5, use_gpu=True, use_geo=True)
            if fp2 is not None:
                cur = os.path.join(OUT_DIR, f"ckpt_{st2}star_hmcs2.m64")
                C.save_m64(cur, hdr, fp2)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!!] HMC:S2 -> {st}★ at {lvl} ({len(fp2)}f)! HMC 7/7 COMPLETE -> {cur}", flush=True)

    # =========================================================================
    # 3. Teleport 6.3 Basement -> 6.1 Lobby (via HMC pool + Exit Course!)
    # =========================================================================
    if lvl == (6, 3):
        print("\n=== 3. Teleport 6.3 Basement -> 6.1 Lobby ===", flush=True)
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in pads: g.step_game(p)
        if sj.pos[0] > 1500:
            wps_hmc = [(2671, -1689, -2662)]
        else:
            wps_hmc = WPS_TO_HMC_FROM_DOOR62 if sj.pos[2] > 0 else WPS_TO_HMC_FROM_SSL_EXIT
        tmp_pads, _, _ = walk_and_enter(jp_gen, hdr, pads, wps_hmc, 7, 1, goal_area=1, tol=160.0)
        assert tmp_pads is not None
        tmp_path = os.path.join(OUT_DIR, "tmp_hmc_for_lobby.m64")
        C.save_m64(tmp_path, hdr, tmp_pads)
        lpads, st_l, lvl_l = settle_state(jp_gen, hdr, tmp_path, want_exit_course=True)
        assert lvl_l == (6, 1)
        cur = os.path.join(OUT_DIR, f"ckpt_{st_l}star_lobby.m64")
        C.save_m64(cur, hdr, lpads)
        _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
        print(f"  [TELEPORT OK] {st}★ in 6.1 Lobby ({len(lpads)}f) -> {cur}", flush=True)

    # =========================================================================
    # 4. JRB:S2 (Eel — @scout-5 verified 45s PASS!) via #149 hub bridge Lobby -> JRB!
    # =========================================================================
    if lvl == (6, 1) and "S2" in miss.get("JRB", []):
        print("\n=== 4. JRB:S2 (Eel — #149 hub bridge -> @scout-5 45s PASS!) ===", flush=True)
        w4 = os.path.join(OUT_DIR, "p1_04b_jrb_s2")
        jrb2_pads, jrb2_in = enter_course_hub_bridge(jp_gen, hdr, cur, "Lobby_0to33", "Course_JRB", 12, 2, w4, goal_area=1, minutes=0.75)
        if jrb2_pads:
            a4 = build_visit_atlas(
                {"Course_JRB"}, os.path.join(w4, "atlas.json"),
                st, st + 1, hub=(6, 1),
                star_collect=70.0, mission_star=0.0,
                dw_extra={"Eel::TouchTail": 70.0, "RedCoin::Next": 0.0, "RedCoin::Chain2": 0.0, "Mission::ReachRedCoinStar": 0.0, "Cannon::*": 0.0, "Npc::Talk": 0.0},
            )
            out4 = run_atlas_v2(jrb2_in, a4, os.path.join(w4, "solve"), f"stars:{st+1}", 1.5, use_gpu=False, use_geo=False)
            if out4:
                fp, st4, lvl4 = settle_state(jp_gen, hdr, out4)
                if st4 >= st + 1 and lvl4 == (6, 1):
                    cur = os.path.join(OUT_DIR, f"ckpt_{st4}star_jrbs2.m64")
                    C.save_m64(cur, hdr, fp)
                    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                    print(f"  [WIN!!] JRB:S2 -> {st}★ at {lvl} ({len(fp)}f) -> {cur}", flush=True)

    # =========================================================================
    # 5. JRB:S4 (Ship Red Coins — #149 ship waypoints + automatic red-coin tree ratcheting!)
    # =========================================================================
    if lvl == (6, 1) and "S4" in miss.get("JRB", []):
        print("\n=== 5. JRB:S4 (Ship Red Coins — #149 ship waypoints + red-coin tree ratcheting!) ===", flush=True)
        w5 = os.path.join(OUT_DIR, "p1_05b_jrb_s4")
        jrb4_pads, jrb4_in = enter_course_hub_bridge(jp_gen, hdr, cur, "Lobby_0to33", "Course_JRB", 12, 4, w5, goal_area=1, minutes=0.75)
        if jrb4_pads:
            p62_path = os.path.join(w5, "jrb_v062_prefix.m64")
            _, _, _, rc62 = apply_7310m_prefix(jp_gen, hdr, jrb4_pads, us_pads, visits[62], stop_on_max_rc=True, out_path=p62_path)
            seed5 = p62_path if rc62 >= 2 else jrb4_in
            a5 = build_visit_atlas(
                {"Course_JRB", "Course_JRB_Ship"}, os.path.join(w5, "atlas.json"),
                st, st + 1, hub=(6, 1),
                star_collect=4.0, mission_star=0.0,
                dw_extra={"RedCoin::Next": 75.0, "RedCoin::Chain2": 50.0, "Mission::ReachRedCoinStar": 95.0, "Eel::TouchTail": 0.0, "Cannon::Enter": 45.0, "Cannon::Fire": 60.0},
                stage_patch={"Course_JRB": {"key_red_coins": True, "key_red_coin_mask": True, "red_coin_star": 3}},
            )
            fp5, st5, lvl5 = ratchet_red_coin_star(jp_gen, hdr, seed5, a5, w5, st, (6, 1), course_stage="Course_JRB", max_rounds=3, mins_per_round=1.5, use_gpu=False, use_geo=True)
            if fp5 is not None:
                cur = os.path.join(OUT_DIR, f"ckpt_{st5}star_jrbs4.m64")
                C.save_m64(cur, hdr, fp5)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [WIN!!] JRB:S4 -> {st}★ at {lvl} ({len(fp5)}f) JRB 7/7 COMPLETE -> {cur}", flush=True)

    # =========================================================================
    # 6. Bridge 6.1 Lobby -> 6.2 Upstairs (15s #149 atlas bridge!)
    # =========================================================================
    if lvl == (6, 1):
        print("\n=== 6. Bridge 6.1 Lobby -> 6.2 Upstairs ===", flush=True)
        w6 = os.path.join(OUT_DIR, "p1_06_to_upstairs")
        d = json.load(open(STAR120_JP))
        d["atlas"]["children"] = [ch for ch in d["atlas"]["children"] if ch["name"] in {"Busy", "Dialog", "SaveMenu", "ActSelect", "Lobby_0to33", "Upstairs_74to118"}]
        d["config"]["directive_weights"]["KeyDoor::*"] = 95.0
        d["config"]["directive_weights"]["Door::Enter"] = 12.0
        for ch in d["atlas"]["children"]:
            if ch.get("kind") == "Stage":
                ch["params"]["min_stars"] = st
                ch["params"]["max_stars"] = st
                if ch["name"] == "Upstairs_74to118":
                    ch["params"]["stage_bonus"] = 400
        os.makedirs(w6, exist_ok=True)
        a6 = os.path.join(w6, "atlas.json"); json.dump(d, open(a6, "w"))
        out6 = run_atlas_v2(cur, a6, os.path.join(w6, "solve"), f"stars:{st}@6.2", 0.75, use_gpu=False, use_geo=False)
        if out6:
            fp6, st6, lvl6 = settle_state(jp_gen, hdr, out6)
            if lvl6 == (6, 2):
                cur = os.path.join(OUT_DIR, f"ckpt_{st6}star_upstairs_ready.m64")
                C.save_m64(cur, hdr, fp6)
                _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
                print(f"  [UPSTAIRS READY!!] {st}★ in 6.2 Upstairs ({len(fp6)}f) -> {cur}", flush=True)

    print(f"\n=== SPRINT SUMMARY: {cur} -> {st}★ at {lvl}, remaining={miss} ===", flush=True)


if __name__ == "__main__":
    main()
