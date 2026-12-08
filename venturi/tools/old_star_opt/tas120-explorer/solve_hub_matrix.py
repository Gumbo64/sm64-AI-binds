#!/usr/bin/env python3
"""Solve + --mode speedup-polish Tier-1 3F (Batch A) & Basement (Batch B) Hub Matrix Edges (#195).
Strictly RAYON_NUM_THREADS=1, nice -n 10, JP 0x400 headers (0x4eaa3d0e/0x004a),
continuous Frame-0 JP WASM verification, and structured summary in:
  runs/hub_matrix/tas120-explorer/edges.json
"""
import copy
import ctypes
import json
import os
import shutil
import struct
import subprocess
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

ATLAS_BIN = os.path.join(BASE, "target/release/atlas_search")
STAR120_JP = os.path.join(BASE, "oss2/atlases/star120_jp.json")
CHAIN_DIR = os.path.join(BASE, "tools/jp_port/chain")
OUT_ROOT = os.path.join(BASE, "runs/hub_matrix/tas120-explorer")
ALWAYS_KEEP = {"Busy", "Dialog", "SaveMenu", "ActSelect"}

TTC_SPEED_NAMES = {0: "SLOW", 1: "FAST", 2: "RANDOM", 3: "STOPPED"}

W_RR = {
    "Painting::Enter": 90.0,
    "WarpHole::*": 80.0,
    "WallKick::Climb": 55.0,
    "TripleJumpWallKick::Climb": 55.0,
    "TtcClock::*": 0.0,
    "TtcClock::EnterAt": 0.0,
    "Npc::Talk": 0.0,
    "Star::Collect": 0.0,
}
W_TTC = {
    "TtcClock::*": 95.0,
    "TtcClock::EnterAt": 95.0,
    "Painting::Enter": 90.0,
    "WarpHole::*": 0.0,
    "SecretEntrance::*": 0.0,
    "Npc::Talk": 0.0,
    "Star::Collect": 0.0,
}
W_WMOTR = {
    "WarpHole::*": 95.0,
    "SecretEntrance::*": 95.0,
    "Warp::*": 80.0,
    "WallKick::Climb": 65.0,
    "TripleJumpWallKick::Climb": 65.0,
    "Painting::Enter": 0.0,
    "TtcClock::*": 0.0,
    "TtcClock::EnterAt": 0.0,
    "Npc::Talk": 0.0,
    "Star::Collect": 0.0,
}
W_BSMT_PAINT = {
    "Painting::Enter": 95.0,
    "Warp::*": 60.0,
    "Mips::Catch": 0.0,
    "Npc::Talk": 0.0,
    "Star::Collect": 0.0,
    "Tech::ToadHmcKnockback": 0.0,
}
W_BSMT_HMC = {
    "Painting::Enter": 95.0,
    "WarpFloor::*": 95.0,
    "Warp::*": 70.0,
    "Mips::Catch": 0.0,
    "Npc::Talk": 0.0,
    "Star::Collect": 0.0,
    "Tech::ToadHmcKnockback": 0.0,
}

# (edge, batch, start_m64, hub_facet, course_facet, target_L, target_A, kind, extra_weights)
EDGES = [
    # Batch A — Full 3F Clock-Room Triangle (L6A2)
    ("3f_ttc_to_rr",    "A", "v100.m64", "Upstairs_74to118", "Course_RR",    15, 1, "portal", W_RR),
    ("3f_rr_to_ttc",    "A", "v097.m64", "Upstairs_74to118", "Course_TTC",   14, 1, "portal", W_TTC),
    ("3f_ttc_to_wmotr", "A", "v100.m64", "Upstairs_74to118", "Course_WMotR", 31, 1, "portal", W_WMOTR),
    ("3f_wmotr_to_ttc", "A", "v106.m64", "Upstairs_74to118", "Course_TTC",   14, 1, "portal", W_TTC),
    ("3f_rr_to_wmotr",  "A", "v097.m64", "Upstairs_74to118", "Course_WMotR", 31, 1, "portal", W_WMOTR),
    ("3f_wmotr_to_rr",  "A", "v106.m64", "Upstairs_74to118", "Course_RR",    15, 1, "portal", W_RR),
    # Batch B — Basement Reorder Edges (L6A3)
    ("bsmt_hmc_to_ssl",   "B", "v045.m64", "Basement_33to74", "Course_SSL",  8, 1, "portal", W_BSMT_PAINT),
    ("bsmt_ssl_to_lll",   "B", "v058.m64", "Basement_33to74", "Course_LLL", 22, 1, "portal", W_BSMT_PAINT),
    ("bsmt_lll_to_lobby", "B", "v052.m64", "Basement_33to74", "Course_LLL", 22, 1, "lll_pause_exit", W_BSMT_PAINT),
    ("bsmt_hmc_to_lll",   "B", "v045.m64", "Basement_33to74", "Course_LLL", 22, 1, "portal", W_BSMT_PAINT),
    ("bsmt_lll_to_hmc",   "B", "v052.m64", "Basement_33to74", "Course_HMC",  7, 1, "portal", W_BSMT_HMC),
]


def make_edge_atlas(out_path, hub_facet, course_facet, start_stars, extra_weights):
    d = json.load(open(STAR120_JP))
    kept = []
    for ch in d["atlas"]["children"]:
        nm = ch["name"]
        if nm in ALWAYS_KEEP:
            kept.append(ch)
        elif nm == hub_facet:
            c = copy.deepcopy(ch)
            # Lock strictly to start_stars so NO earlier visit in the 120* prefix is loaded/expanded!
            c["params"]["min_stars"] = start_stars
            c["params"]["max_stars"] = start_stars
            c["params"]["stage_bonus"] = 50
            dw_h = c["params"].setdefault("directive_weights", {})
            dw_h.update(extra_weights)
            # Strip irrelevant sub-facets (e.g. Toads/MIPS/BLJ stairs) so search stays focused
            keep_subs = set()
            if course_facet == "Course_TTC":
                keep_subs = {"TTCClockHand", "PreTTCPaintingRng"}
            elif course_facet == "Course_RR":
                keep_subs = {"PreRRPaintingRng"}
            elif course_facet == "Course_SSL":
                keep_subs = {"PreSSLPaintingRng"}
            c["children"] = [sub for sub in c.get("children", []) if sub["name"] in keep_subs]
            kept.append(c)
        elif nm == course_facet:
            c = copy.deepcopy(ch)
            c["params"]["min_stars"] = start_stars
            c["params"]["max_stars"] = start_stars
            c["params"]["stage_bonus"] = 500
            c["children"] = []
            kept.append(c)
    d["atlas"]["children"] = kept
    dw = d["config"].setdefault("directive_weights", {})
    for k, v in extra_weights.items():
        dw[k] = v
    with open(out_path, "w") as f:
        json.dump(d, f, indent=2)


def read_ttc_speed(sj):
    return int(ctypes.c_int16.from_address(sj.base + jc.JP["gTTCSpeedSetting"]).value)


def get_checkpoint_state(jp_gen, pads):
    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    for p in pads:
        g.step_game(p)
    return sj.stars, sj.level, sj.area, [round(float(x), 1) for x in sj.pos]


def append_lll_pause_exit(jp_gen, pads_into_lll):
    """From first L22A1 frame (post Act-1), land on ACT_IDLE, Pause -> Exit Course -> L6A1 Lobby."""
    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    out = list(pads_into_lll)
    for p in out:
        g.step_game(p)
    for k in range(180):
        if sj.level == 22 and not sj.act_select and sj.action == 0x0C400201:
            break
        if sj.act_select:
            p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        else:
            p = GamePad(0, 0, 0)
        g.step_game(p)
        out.append(p)
    pause_step = 0
    for k in range(220):
        if sj.level == 6 and sj.area == 1 and not sj.in_save_menu():
            return out, True
        mm = int(ctypes.c_int16.from_address(sj.base + jc.JP["gMenuMode"]).value)
        if mm < 0:
            p = GamePad(0x1000 if (k % 4 == 0) else 0, 0, 0)
            pause_step = 0
        else:
            if pause_step < 2:
                p = GamePad(0, 0, -127)
            elif pause_step == 3 or (pause_step > 3 and pause_step % 6 == 0):
                p = GamePad(0x8000, 0, 0)
            else:
                p = GamePad(0, 0, 0)
            pause_step += 1
        g.step_game(p)
        out.append(p)
    return out, False


def trim_to_target(jp_gen, raw_pads, start_f, target_L, target_A):
    """Trim to exact first frame reaching (target_L, target_A) after start_f."""
    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    for f, p in enumerate(raw_pads):
        g.step_game(p)
        if f >= start_f and sj.level == target_L and sj.area == target_A:
            return raw_pads[: f + 1], f + 1
    return None, None


def verify_edge_frame0(jp_gen, pre_pads, m64_path, target_L, target_A, is_ttc=False):
    hdr, pads = jc.load_m64(m64_path)
    crc, cty = struct.unpack_from("<IH", hdr, 0xE4)
    start_f = len(pre_pads)
    pref_ok = len(pads) >= start_f and all(
        (a.button, a.stick_x, a.stick_y) == (b.button, b.stick_x, b.stick_y)
        for a, b in zip(pads[:start_f], pre_pads)
    )
    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    act_select_f = None
    portal_touch_f = None
    for f, p in enumerate(pads):
        g.step_game(p)
        if f >= start_f:
            if portal_touch_f is None and sj.action == 0x1300 and sj.level == 6:
                portal_touch_f = f + 1
            if act_select_f is None and sj.level == target_L and sj.act_select:
                act_select_f = f + 1
    ok = (
        pref_ok
        and crc == 0x4EAA3D0E
        and cty == 0x004A
        and sj.level == target_L
        and sj.area == target_A
        and not sj.in_save_menu()
    )
    ttc_speed = read_ttc_speed(sj) if (is_ttc and ok) else None
    return ok, {
        "pref_ok": pref_ok,
        "crc": f"0x{crc:08x}",
        "country": f"0x{cty:04x}",
        "start_f": start_f,
        "end_f": len(pads),
        "dur_f": len(pads) - start_f,
        "portal_touch_dt": (portal_touch_f - start_f) if portal_touch_f else None,
        "act_select_dt": (act_select_f - start_f) if act_select_f else None,
        "target_zone": f"{target_L}.{target_A}",
        "end_zone": f"{sj.level}.{sj.area}",
        "ttc_speed": ttc_speed,
        "ttc_speed_name": TTC_SPEED_NAMES.get(ttc_speed) if ttc_speed is not None else None,
        "end_pos": [round(float(x), 1) for x in sj.pos],
        "end_act": f"0x{sj.action:x}",
        "rng": f"0x{sj.rng:04x}",
    }


def solve_one_edge(jp_gen, hdr_jp, spec, explore_min=1.00, speedup_min=0.75):
    edge, batch, start_m64, hub_facet, course_facet, target_L, target_A, kind, extra_w = spec
    pre_path = os.path.join(CHAIN_DIR, start_m64)
    _, pre_pads = jc.load_m64(pre_path)
    start_f = len(pre_pads)
    start_stars, sL, sA, spos = get_checkpoint_state(jp_gen, pre_pads)

    print(
        f"\n================ [{edge}] ({start_m64} {start_f}f {start_stars}* L{sL}A{sA} {spos} -> L{target_L}A{target_A}) ================",
        flush=True,
    )
    work = os.path.join(OUT_ROOT, f"_work_{edge}")
    if os.path.exists(work):
        shutil.rmtree(work, ignore_errors=True)
    os.makedirs(work, exist_ok=True)

    seed_m64 = os.path.join(work, "seed.m64")
    atlas_path = os.path.join(work, "atlas.json")
    jc.save_m64(seed_m64, hdr_jp, pre_pads)
    make_edge_atlas(atlas_path, hub_facet, course_facet, start_stars, extra_w)

    # Phase 1: Explore -> zone:target_L.target_A (strictly min_stars=start_stars!)
    dir1 = os.path.join(work, "p1")
    os.makedirs(dir1, exist_ok=True)
    best1 = os.path.join(dir1, "best.m64")
    env1 = dict(os.environ)
    env1["RAYON_NUM_THREADS"] = "1"
    env1["OSS_MAX_SAVE_MB"] = "512"
    env1["OSS_SAVE_BUDGET_MB"] = "512"
    env1["OSS_ROM"] = jc.JP_ROM
    env1["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env1["OSS_TRIAL_FROM"] = str(start_f)
    env1["OSS_TRIAL_GOAL"] = f"zone:{target_L}.{target_A}"

    t0 = time.time()
    p1_proc = subprocess.run(
        [
            "nice", "-n", "10",
            ATLAS_BIN, atlas_path, f"{explore_min:.2f}", "1",
            "--mode", "explore",
            "--seed", seed_m64,
            "--out", dir1,
            "--export-m64", best1,
        ],
        cwd=BASE, env=env1, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    if not os.path.exists(best1):
        print(f"  [{edge}] P1 NO best.m64! tail:\n" + "\n".join(p1_proc.stdout.splitlines()[-8:]), flush=True)
        return None
    _, p1_raw = jc.load_m64(best1)
    p1_trim, p1_end = trim_to_target(jp_gen, p1_raw, start_f, target_L, target_A)
    if p1_trim is None:
        print(f"  [{edge}] P1 did not reach L{target_L}A{target_A} (raw len={len(p1_raw)}) tail:\n" + "\n".join(p1_proc.stdout.splitlines()[-6:]), flush=True)
        return None
    print(f"  [{edge}] P1 HIT L{target_L}A{target_A}: dur={p1_end - start_f}f (raw={len(p1_raw) - start_f}f) in {time.time()-t0:.1f}s", flush=True)

    # Phase 2: --mode speedup polish strictly over [start_f..len(p1_raw)]
    dir2 = os.path.join(work, "p2")
    os.makedirs(dir2, exist_ok=True)
    best2 = os.path.join(dir2, "best.m64")
    env2 = dict(os.environ)
    env2["RAYON_NUM_THREADS"] = "1"
    env2["OSS_MAX_SAVE_MB"] = "512"
    env2["OSS_SAVE_BUDGET_MB"] = "512"
    env2["OSS_ROM"] = jc.JP_ROM
    env2["OSS_GPU_SIDECAR"] = "127.0.0.1:18099"
    env2["OSS_SPEED_FROM"] = str(start_f)
    env2["OSS_SPEED_TO"] = str(len(p1_raw))
    env2["OSS_TRIAL_GOAL"] = f"zone:{target_L}.{target_A}"

    t1 = time.time()
    p2_proc = subprocess.run(
        [
            "nice", "-n", "10",
            ATLAS_BIN, atlas_path, f"{speedup_min:.2f}", "1",
            "--mode", "speedup",
            "--seed", best1,
            "--out", dir2,
            "--export-m64", best2,
        ],
        cwd=BASE, env=env2, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
    )
    best_pads = p1_trim
    if os.path.exists(best2):
        _, p2_raw = jc.load_m64(best2)
        p2_trim, p2_end = trim_to_target(jp_gen, p2_raw, start_f, target_L, target_A)
        if p2_trim is not None and len(p2_trim) < len(best_pads):
            print(f"  [{edge}] P2 SPEEDUP: {len(best_pads)-start_f}f -> {len(p2_trim)-start_f}f (saved {len(best_pads)-len(p2_trim)}f!) in {time.time()-t1:.1f}s", flush=True)
            best_pads = p2_trim
        else:
            print(f"  [{edge}] P2 speedup kept P1 ({len(best_pads)-start_f}f) in {time.time()-t1:.1f}s", flush=True)
    else:
        print(f"  [{edge}] P2 no best2 ({time.time()-t1:.1f}s), keeping P1 ({len(best_pads)-start_f}f)", flush=True)

    # For bsmt_lll_to_lobby, append optimal Act-1 + Pause -> Exit Course -> L6A1 Lobby!
    final_L, final_A = target_L, target_A
    if kind == "lll_pause_exit":
        best_pads, ok_exit = append_lll_pause_exit(jp_gen, best_pads)
        if not ok_exit:
            print(f"  [{edge}] FAILED LLL Pause->Exit Course!", flush=True)
            return None
        final_L, final_A = 6, 1

    out_m64 = os.path.join(OUT_ROOT, f"{edge}.m64")
    jc.save_m64(out_m64, hdr_jp, best_pads)
    ok, info = verify_edge_frame0(jp_gen, pre_pads, out_m64, final_L, final_A, is_ttc=(final_L == 14))
    shutil.rmtree(work, ignore_errors=True)
    rec = {
        "edge": edge,
        "batch": batch,
        "m64": f"runs/hub_matrix/tas120-explorer/{edge}.m64",
        "start_m64": f"tools/jp_port/chain/{start_m64}",
        "start_stars": start_stars,
        "start_pos": spos,
        "verified": ok,
        **info,
    }
    print(
        f"  [{edge}] FRAME-0 VERIFY: ok={ok} dur={info['dur_f']}f (portal_dt={info['portal_touch_dt']}, as_dt={info['act_select_dt']}) "
        f"zone={info['end_zone']} ttc={info['ttc_speed']}({info['ttc_speed_name']}) pos={info['end_pos']} rng={info['rng']}",
        flush=True,
    )
    assert ok, f"Verification failed for {edge}: {info}"
    return rec


def main():
    os.makedirs(OUT_ROOT, exist_ok=True)
    batch_filter = sys.argv[1] if len(sys.argv) > 1 else "ALL"
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, _ = jc.load_m64(os.path.join(CHAIN_DIR, "v056.m64"))

    edges_json = os.path.join(OUT_ROOT, "edges.json")
    existing = {}
    if os.path.exists(edges_json):
        for r in json.load(open(edges_json)).get("edges", []):
            existing[r["edge"]] = r

    for spec in EDGES:
        edge, batch = spec[0], spec[1]
        if batch_filter != "ALL" and batch != batch_filter and edge != batch_filter:
            continue
        rec = solve_one_edge(jp_gen, hdr_jp, spec)
        if rec is not None:
            existing[edge] = rec
            ordered = [existing[s[0]] for s in EDGES if s[0] in existing]
            with open(edges_json, "w") as f:
                json.dump({"edges": ordered}, f, indent=2)

    print(f"\nSaved {len(existing)} edges to {edges_json}", flush=True)


if __name__ == "__main__":
    main()
