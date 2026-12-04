#!/usr/bin/env python3
"""Blitz 99★ -> 103★: Complete ALL Basement (HMC:S2, SSL:S6) & Lobby (JRB:S4, JRB:S2)!"""
import json, os, shutil, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jp_core as C
import castle_nav as N
from blitz_basement_lobby import apply_7310m_prefix, make_course_atlas, run_atlas, settle_to_hub, inspect_m64, ALWAYS_KEEP, STAR120_JP, OUT_DIR
from sm64_binds import SM64GameGenerator, GamePad


def reach_zone_via_atlas(jp_gen, hdr, seed_m64, keep_stages, bonus_map, goal, work_dir, mins=1.0, dw_map=None, prog_map=None):
    _, pads, st0, lvl0, _, _, _, _, _ = inspect_m64(jp_gen, seed_m64)
    d = json.load(open(STAR120_JP))
    d["atlas"]["children"] = [ch for ch in d["atlas"]["children"] if ch["name"] in (ALWAYS_KEEP | keep_stages)]
    d["config"]["directive_weights"]["Door::Enter"] = 2.0
    d["config"]["directive_weights"]["StarDoor::*"] = 0.0
    d["config"]["directive_weights"]["BowserStage::*"] = 0.0
    d["config"]["directive_weights"]["Pillar::Pound"] = 0.0
    d["config"]["directive_weights"]["SecretEntrance::*"] = 95.0
    d["config"]["directive_weights"]["WarpFloor::*"] = 95.0
    d["config"]["directive_weights"]["Painting::*"] = 25.0
    d["config"]["directive_weights"]["Warp::*"] = 90.0
    def patch(n):
        p = n.get("params")
        nm = n.get("name", "")
        if isinstance(p, dict):
            if n.get("kind") == "Stage":
                p["min_stars"] = st0; p["max_stars"] = st0
            if nm in bonus_map:
                p["stage_bonus"] = bonus_map[nm]
            if dw_map and nm in dw_map:
                p.setdefault("directive_weights", {}).update(dw_map[nm])
            if prog_map and nm in prog_map:
                p["progress"] = prog_map[nm]
            if nm.startswith("Course_"):
                p["directive_rules"] = []
        for ch in n.get("children", []): patch(ch)
    patch(d["atlas"])
    os.makedirs(work_dir, exist_ok=True)
    aj = os.path.join(work_dir, "atlas.json")
    json.dump(d, open(aj, "w"))
    return run_atlas(seed_m64, aj, os.path.join(work_dir, "run"), goal, mins)


def select_act_from_m64(jp_gen, hdr, m64_path, seed_len, target_level, target_act, out_path, goal_area=1):
    _, epads = C.load_m64(m64_path)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    cut = None
    for i, p in enumerate(epads):
        g.step_game(p)
        if i >= seed_len:
            if sj.act_select:
                cut = i + 1; break
            if sj.level == target_level and cut is None:
                cut = i + 1
    out = list(epads[:cut]) if cut else list(epads)
    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
    for p in out: g.step_game(p)
    N.finish_act_select_in_place(g, sj, out, target_level, target_act, goal_area=goal_area)
    C.save_m64(out_path, hdr, out)
    print(f"  [ACT SELECT] lvl={sj.level}.{sj.area} act={sj.act} (want {target_act}) act_code=0x{sj.action:x} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) f={len(out)}", flush=True)
    return out_path, out


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, us_pads = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]
    cur = os.path.join(OUT_DIR, "b103_unlocked_basement_99star.m64")

    # STEP 1: Mario already has Key 1 (keys=2) in 6.1 Lobby! Unlock BasementKeyDoor -> 6.3 Basement (~15s)!
    _, p0, st0, lvl0, _, _, _, _, _ = inspect_m64(jp_gen, cur)
    if lvl0 != (6, 3):
        print(f"\n=== STEP 1: Unlock BasementKeyDoor (Key 1 in hand!) -> 6.3 Basement from {lvl0} ({st0}★) ===", flush=True)
        w1 = os.path.join(OUT_DIR, "b103_01_unlock_basement")
        os.makedirs(w1, exist_ok=True)
        s16 = json.load(open(os.path.join(os.path.dirname(STAR120_JP), "star16_1trip_jp.json")))
        keep_s16 = ALWAYS_KEEP | {"Lobby_Key1_ToBasement"}
        s16["atlas"]["children"] = [ch for ch in s16["atlas"]["children"] if ch["name"] in keep_s16]
        s16["atlas"]["children"].append({
            "kind": "Stage", "name": "Basement_Arrived",
            "params": {"level": 6, "area": 3, "min_stars": st0, "grid_log2": 9, "stage_bonus": 300},
            "children": [],
        })
        for ch in s16["atlas"]["children"]:
            p = ch.get("params")
            if isinstance(p, dict) and ch.get("kind") == "Stage":
                p["min_stars"] = st0
                p["max_stars"] = st0
                p.pop("min_keys", None); p.pop("max_keys", None)
                if ch["name"] == "Lobby_Key1_ToBasement":
                    p["stage_bonus"] = 60
                    p.setdefault("directive_weights", {})["Door::Open"] = 95.0
                elif ch["name"] == "Basement_Arrived":
                    p["stage_bonus"] = 300
        aj1 = os.path.join(w1, "unlock_atlas.json")
        json.dump(s16, open(aj1, "w"))
        b_m64 = run_atlas(cur, aj1, os.path.join(w1, "run"), f"stars:{st0}@6.3", 1.2, use_gpu=True)
        if b_m64:
            fp, stb, lvlb = settle_to_hub(jp_gen, hdr, b_m64)
            if lvlb == (6, 3):
                cur_b = os.path.join(OUT_DIR, f"b103_unlocked_basement_{stb}star.m64")
                C.save_m64(cur_b, hdr, fp)
                print(f"  [IN BASEMENT 6.3!!] lvl={lvlb} st={stb} ({len(fp)}f) -> {cur_b}", flush=True)
                cur = cur_b

    # STEP 2: HMC:S2 (8 Red Coins in Work Elevator, Act 2, 7310M V046 5/8 RC prefix!) -> 100★ (HMC 7/7!)
    _, p0, st0, lvl0, _, _, _, _, miss0 = inspect_m64(jp_gen, cur)
    if lvl0 == (6, 3) and "S2" in miss0.get("HMC", []):
        print(f"\n=== STEP 2: HMC:S2 ({st0} -> {st0+1}★) ===", flush=True)
        w2 = os.path.join(OUT_DIR, "b103_02_hmc_s2")
        ent = reach_zone_via_atlas(
            jp_gen, hdr, cur,
            {"Basement_33to74", "Course_HMC"},
            {"Basement_33to74": 40, "Course_HMC": 200},
            f"stars:{st0}@7.1", w2, mins=1.0,
            dw_map={"Basement_33to74": {"Door::Enter": 2.0, "StarDoor::Enter": 0.0, "Painting::Enter": 0.0, "WarpFloor::*": 95.0, "SecretEntrance::*": 0.0, "Warp::*": 95.0}},
            prog_map={"Basement_33to74": {"kind": "axis", "axis": "z", "offset": 3000.0, "step": -350.0, "weight": 8}},
        )
        if ent:
            hmc_in, ep = select_act_from_m64(jp_gen, hdr, ent, len(p0), 7, 2, os.path.join(w2, "hmc_act2.m64"))
            pref = os.path.join(w2, "hmc_5rc.m64")
            _, st_p, _, rc_p = apply_7310m_prefix(jp_gen, hdr, ep, us_pads, visits[41], stop_on_max_rc=True, out_path=pref)
            a2 = os.path.join(w2, "solve_atlas.json")
            make_course_atlas({"Course_HMC"}, a2, st0, st0 + 1, (6, 3), is_100c=False, dw_extra={
                "Object::Break": 0.0, "Pole::Climb": 36.0, "Hmc::DriveCoin": 48.0,
                "RedCoin::Next": 65.0, "RedCoin::Chain2": 55.0, "Mission::ReachRedCoinStar": 70.0,
            })
            out2 = run_atlas(pref if rc_p >= 2 else hmc_in, a2, os.path.join(w2, "solve"), f"stars:{st0+1}@6.3", 2.5, use_gpu=True)
            if out2:
                fp, st2, lvl2 = settle_to_hub(jp_gen, hdr, out2)
                if st2 >= st0 + 1 and lvl2 == (6, 3):
                    cur = os.path.join(OUT_DIR, f"b103_ckpt_hmcs2_{st2}star.m64")
                    C.save_m64(cur, hdr, fp)
                    print(f"  [WIN!!] HMC:S2 -> {st2}★ at {lvl2} ({len(fp)}f)! HMC 7/7 DONE!", flush=True)

    # STEP 3: SSL:S6 (Pyramid Puzzle, Act 6, right across 6.3 Basement!) -> 101★ (SSL 7/7!)
    _, p0, st0, lvl0, _, _, _, _, miss0 = inspect_m64(jp_gen, cur)
    if lvl0 == (6, 3) and "S6" in miss0.get("SSL", []):
        print(f"\n=== STEP 3: SSL:S6 ({st0} -> {st0+1}★) ===", flush=True)
        w3 = os.path.join(OUT_DIR, "b103_03_ssl_s6")
        ent = reach_zone_via_atlas(
            jp_gen, hdr, cur,
            {"Basement_33to74", "Course_SSL", "Course_SSL_Pyramid"},
            {"Basement_33to74": 40, "Course_SSL": 200, "Course_SSL_Pyramid": 220},
            f"stars:{st0}@8.1", w3, mins=1.0,
            dw_map={"Basement_33to74": {"Door::Enter": 2.0, "StarDoor::Enter": 0.0, "Painting::Enter": 0.0, "WarpFloor::*": 0.0, "SecretEntrance::*": 95.0, "Warp::*": 95.0}},
            prog_map={"Basement_33to74": {"kind": "axis", "axis": "z", "offset": 3000.0, "step": -350.0, "weight": 8}},
        )
        if ent:
            ssl_in, _ = select_act_from_m64(jp_gen, hdr, ent, len(p0), 8, 6, os.path.join(w3, "ssl_act6.m64"))
            a3 = os.path.join(w3, "solve_atlas.json")
            make_course_atlas({"Course_SSL", "Course_SSL_Pyramid"}, a3, st0, st0 + 1, (6, 3), is_100c=False, dw_extra={
                "WarpHole::Enter": 55.0, "Warp::*": 55.0, "SecretTrigger::Touch": 65.0, "Secrets::Tour": 65.0,
            })
            out3 = run_atlas(ssl_in, a3, os.path.join(w3, "solve"), f"stars:{st0+1}@6.3", 2.5, use_gpu=True)
            if out3:
                fp, st3, lvl3 = settle_to_hub(jp_gen, hdr, out3)
                if st3 >= st0 + 1 and lvl3 == (6, 3):
                    cur = os.path.join(OUT_DIR, f"b103_ckpt_ssls6_{st3}star.m64")
                    C.save_m64(cur, hdr, fp)
                    print(f"  [WIN!!] SSL:S6 -> {st3}★ at {lvl3} ({len(fp)}f)! SSL 7/7 DONE!", flush=True)

    # STEP 4: Return to 6.1 Lobby (via Exit Course from SSL or Basement->Lobby door) and finish JRB:S4 + JRB:S2!
    _, p0, st0, lvl0, _, _, _, _, miss0 = inspect_m64(jp_gen, cur)
    if lvl0 == (6, 3) and (miss0.get("JRB")):
        # Quick enter SSL + Exit Course = instant teleport to 6.1 Lobby (-1024, -50, 717)!
        w_lob = os.path.join(OUT_DIR, "b103_04_to_lobby")
        ent_s = reach_zone_via_atlas(
            jp_gen, hdr, cur, {"Basement_33to74", "Course_SSL"},
            {"Basement_33to74": 40, "Course_SSL": 200}, f"stars:{st0}@8.1", w_lob, mins=0.8,
        )
        if ent_s:
            ssl_tmp, _ = select_act_from_m64(jp_gen, hdr, ent_s, len(p0), 8, 1, os.path.join(w_lob, "ssl_tmp.m64"))
            lp, stl, lvll = settle_to_hub(jp_gen, hdr, ssl_tmp, want_exit_course=True)
            if lvll == (6, 1):
                cur = os.path.join(OUT_DIR, f"b103_back_lobby_{stl}star.m64")
                C.save_m64(cur, hdr, lp)
                print(f"  [BACK IN 6.1 LOBBY!] st={stl} ({len(lp)}f)", flush=True)

    # STEP 5: JRB:S4 (Act 4, 7310M V062 prefix!) + JRB:S2 (Act 2!)
    for tag, act, vi_us, miss_lbl in [("jrb_s4", 4, 62, "S4"), ("jrb_s2", 2, 63, "S2")]:
        _, p0, st0, lvl0, _, _, _, _, miss0 = inspect_m64(jp_gen, cur)
        if lvl0 == (6, 1) and miss_lbl in miss0.get("JRB", []) and st0 > 99:
            print(f"\n=== STEP 5 [{tag}]: JRB:{miss_lbl} ({st0} -> {st0+1}★) ===", flush=True)
            wj = os.path.join(OUT_DIR, f"b103_05_{tag}")
            ent = reach_zone_via_atlas(
                jp_gen, hdr, cur, {"Lobby_33to74", "Course_JRB", "Course_JRB_Ship"},
                {"Lobby_33to74": 40, "Course_JRB": 200}, f"stars:{st0}@12.1", wj, mins=1.0,
                dw_map={"Lobby_33to74": {"Painting::Enter": 95.0, "Door::Open": 0.0}},
                prog_map={"Lobby_33to74": {"kind": "axis", "axis": "x", "offset": 2000.0, "step": 350.0, "weight": 8}},
            )
            if ent:
                j_in, ep = select_act_from_m64(jp_gen, hdr, ent, len(p0), 12, act, os.path.join(wj, f"{tag}_in.m64"))
                seed_use = j_in
                if miss_lbl == "S4":
                    pref = os.path.join(wj, "jrb_s4_rc.m64")
                    _, _, _, rc_j = apply_7310m_prefix(jp_gen, hdr, ep, us_pads, visits[62], stop_on_max_rc=True, out_path=pref)
                    if rc_j >= 4:
                        seed_use = pref
                aj = os.path.join(wj, "solve_atlas.json")
                make_course_atlas({"Course_JRB", "Course_JRB_Ship"}, aj, st0, st0 + 1, (6, 1), is_100c=False)
                outj = run_atlas(seed_use, aj, os.path.join(wj, "solve"), f"stars:{st0+1}@6.1", 2.0, use_gpu=False)
                if outj:
                    fp, stj, lvlj = settle_to_hub(jp_gen, hdr, outj)
                    if stj >= st0 + 1 and lvlj == (6, 1):
                        cur = os.path.join(OUT_DIR, f"b103_ckpt_{tag}_{stj}star.m64")
                        C.save_m64(cur, hdr, fp)
                        print(f"  [WIN!!] JRB:{miss_lbl} -> {stj}★ at {lvlj} ({len(fp)}f)!", flush=True)

    _, pads, st, lvl, _, _, _, _, miss = inspect_m64(jp_gen, cur)
    print(f"\n=== B103 SUMMARY: {cur} | {st}/120★ at {lvl} ({len(pads)}f) ===", flush=True)
    for k, v in miss.items():
        print(f"  MISSING {k:4s}: {v}", flush=True)


if __name__ == "__main__":
    main()
