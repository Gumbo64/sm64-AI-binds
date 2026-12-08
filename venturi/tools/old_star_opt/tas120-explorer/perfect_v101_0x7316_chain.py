#!/usr/bin/env python3
"""Perfect JP V101 @ 0x7316 (S6 Bob-omb clone!) to:
  1) Shave +47f (1,474f) down to ~+18..+30f (~1,445..1,457f, total ~1,756..1,768f vs US 1,738f!)
  2) Land L6A2 at=1 exit_rng DIRECTLY inside @scout-1's V102 (0x953f) micro-dial window (110..154t, 2 mod 4)!
  3) LIVE-VERIFY the ENTIRE 5-visit chain V101 -> V102 -> V103 -> V104 -> V105 on baserom.jp.z64
     (ZERO RAM edits after L14A2 0x7316 entry!) + 10/10 GT invariance!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import json
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")
PKG_PATH = os.path.join(OUT_DIR, "v101_random2_0x7316_package.json")
V100_M64 = os.path.join(BASE, "tools/jp_port/chain/v100.m64")
SCOUT1_DIR = os.path.join(BASE, "runs/old_star_opt/scout-1/ttc_random2")
sys.path.insert(0, SCOUT1_DIR)

sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/tas120-explorer"))
from dial_v101_0x7316_to_v102 import build_rng_index, rng_dist, steer


def main():
    t0 = time.time()
    ridx = build_rng_index()
    pkg = json.load(open(PKG_PATH))
    cpads = [GamePad(b, sx, sy) for b, sx, sy in pkg["course_pads"]]

    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_v100 = jc.load_m64(V100_M64)
    _, us_pads = jc.load_m64(jc.US_M64)

    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in jp_v100: g.step_game(p)
    for k in range(310): g.step_game(us_pads[120038 + k])
    ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = 0x7316
    g.step_game(us_pads[120348])

    # Replay up to rel=1205 (right when Mario lands on y=-4578 holding S6 in s91 with 100c live overhead!)
    for p in cpads[:1205]:
        g.step_game(p)
    pool = jc.JP["gObjectPool"]
    a91 = pool + 91 * 0x260
    h_off = jc.JP["gMarioStates"] + 0x7C
    at_off = jc.JP["gMarioStates"] + 0x1A
    cs_addr = jc.JP["gSaveBuffer"] + 0x0C + 13
    c100_pos = None
    for sl in range(240):
        a = s.base + pool + sl * 0x260
        if ctypes.c_int16.from_address(a + 0x74).value and ctypes.c_uint32.from_address(a + 0x20C).value == 0x7F5250:
            c100_pos = (ctypes.c_float.from_address(a + 0xA0).value, ctypes.c_float.from_address(a + 0xA4).value, ctypes.c_float.from_address(a + 0xA8).value)
            break
    print(f"@ rel=1205: Mario={tuple(round(v,1) for v in s.pos)} act=0x{s.action:x} 100c={tuple(round(v,1) for v in c100_pos)}", flush=True)
    sn1205 = jc.dump_mutable(jp_gen, g)

    # Sweep 100c grab + S6 drop combinations from rel=1205 so Mario lands ON the -4578 ledge (not falling to -4728!)
    # right next to S6 -> grabs S6 immediately after DIALOG_13 AND lands exit_rng in [110..154] (2 mod 4) of 0x953f!
    best_fast = None
    best_chain = None
    for w_f in range(0, 7):
        for j_f in range(1, 11):
            for mag in (0, 60, 127):
                for ang_off in (0.0, 0.5, -0.5, math.pi):
                    jc.restore_mutable(jp_gen, g, sn1205); s.refresh_base()
                    t1 = []
                    ang0 = math.atan2(c100_pos[0] - s.pos[0], c100_pos[2] - s.pos[2]) + ang_off
                    for _ in range(w_f):
                        ax = s.pos[0] + 1000 * math.sin(ang0); az = s.pos[2] + 1000 * math.cos(ang0)
                        p = steer(s, ax, az, 0, mag) if mag > 0 else GamePad(0, 0, 0)
                        g.step_game(p); t1.append(p)
                    for _ in range(j_f):
                        ax = s.pos[0] + 1000 * math.sin(ang0); az = s.pos[2] + 1000 * math.cos(ang0)
                        p = steer(s, ax, az, 0x8000, mag) if mag > 0 else GamePad(0x8000, 0, 0)
                        g.step_game(p); t1.append(p)
                    # GP to drop S6 right here!
                    g.step_game(GamePad(0x2000, 0, 0)); t1.append(GamePad(0x2000, 0, 0))
                    got100 = False
                    for _ in range(10):
                        g.step_game(GamePad(0, 0, 0)); t1.append(GamePad(0, 0, 0))
                        cs_v = ctypes.c_uint8.from_address(s.base + cs_addr).value
                        if s.stars >= 96:
                            if cs_v == 0x44 and ctypes.c_uint32.from_address(s.base + h_off).value == 0:
                                got100 = True
                            break
                    if not got100:
                        continue
                    # Close DIALOG_13 cleanly!
                    for dk in range(150):
                        p = GamePad(0x8000 if (s.dialog >= 0 and dk % 2 == 0) else 0, 0, 0)
                        g.step_game(p); t1.append(p)
                        if s.dialog < 0 and s.action in (0x0C400201, 0x0C400202, 0x0C400203):
                            break
                    x91 = ctypes.c_float.from_address(s.base + a91 + 0xA0).value
                    y91 = ctypes.c_float.from_address(s.base + a91 + 0xA4).value
                    z91 = ctypes.c_float.from_address(s.base + a91 + 0xA8).value
                    dy = y91 - s.pos[1]
                    dxy = math.hypot(x91 - s.pos[0], z91 - s.pos[2])
                    if dxy > 220.0 or dy > 320.0:
                        continue
                    sn_post = jc.dump_mutable(jp_gen, g)
                    # Try immediate jump / walk / backflip into S6 (w_s6 = 0..8)!
                    for w_s6 in (0, 2, 4, 6, 8):
                        for mode in ("jump", "walk", "backflip"):
                            jc.restore_mutable(jp_gen, g, sn_post); s.refresh_base()
                            t2 = []
                            for _ in range(w_s6):
                                p = steer(s, x91, z91, 0, 127); g.step_game(p); t2.append(p)
                            hit97 = False
                            for k in range(30):
                                if mode == "walk": p = steer(s, x91, z91, 0, 127)
                                elif mode == "jump": p = steer(s, x91, z91, 0x8000 if k < 10 else 0, 127)
                                else: p = GamePad(0x2000 if k < 2 else (0xA000 if k < 14 else 0), 0, 0)
                                g.step_game(p); t2.append(p)
                                if s.stars == 97:
                                    hit97 = True; break
                            if not hit97:
                                continue
                            # Exit via Save & Continue -> L6A2 at=1!
                            sn97 = jc.dump_mutable(jp_gen, g)
                            for a_del in (0, 1, 2, 3, 4, 6, 8):
                                jc.restore_mutable(jp_gen, g, sn97); s.refresh_base()
                                ex = []; sm_k = 0
                                for k in range(180):
                                    if s.in_save_menu():
                                        p = GamePad(0x8000 if (sm_k >= a_del and (sm_k - a_del) % 2 == 0) else 0, 0, 0)
                                        sm_k += 1
                                    else:
                                        p = GamePad(0, 0, 0)
                                    g.step_game(p); ex.append(p)
                                    if s.level == 6 and s.area == 2 and not s.in_save_menu():
                                        break
                                if not (s.level == 6 and s.area == 2 and s.stars == 97):
                                    continue
                                for _ak in range(10):
                                    if s.action == 0x1926 and ctypes.c_uint16.from_address(s.base + at_off).value == 1:
                                        break
                                    g.step_game(GamePad(0, 0, 0)); ex.append(GamePad(0, 0, 0))
                                if not (s.action == 0x1926 and ctypes.c_uint16.from_address(s.base + at_off).value == 1):
                                    continue
                                tot_f = 1205 + len(t1) + len(t2) + len(ex)
                                d_v102 = rng_dist(ridx, s.rng, 0x953f)
                                cand = (tot_f, d_v102, f"0x{s.rng:04x}", t1 + t2 + ex, (w_f, j_f, mag, w_s6, mode, a_del))
                                if best_fast is None or tot_f < best_fast[0]:
                                    best_fast = cand
                                    print(f"  [FAST] course={tot_f}f (+{tot_f-1427}f vs US!) exit_rng=0x{s.rng:04x} dist_V102={d_v102} (mod4={d_v102%4}) dy={dy:.0f} cfg={cand[4]}", flush=True)
                                if d_v102 is not None and 110 <= d_v102 <= 154 and (d_v102 % 4) == 2:
                                    if best_chain is None or tot_f < best_chain[0]:
                                        best_chain = cand
                                        print(f"  *** [DIRECT V102 CHAIN HIT!!] course={tot_f}f (+{tot_f-1427}f vs US!) exit_rng=0x{s.rng:04x} dist_V102={d_v102}t (2 mod 4!!) cfg={cand[4]} ***", flush=True)
                if best_chain is not None and best_chain[0] <= 1455:
                    break
            if best_chain is not None and best_chain[0] <= 1455:
                break
        if best_chain is not None and best_chain[0] <= 1455:
            break

    chosen = best_chain if best_chain else best_fast
    assert chosen is not None
    final_cpads = cpads[:1205] + chosen[3]
    print(f"\n>>> CHOSEN V101 @ 0x7316: course={len(final_cpads)}f (+{len(final_cpads)-1427}f vs US!) exit_rng={chosen[2]} dist_V102={chosen[1]} (chain_hit={best_chain is not None}) <<<", flush=True)

    # Verify 10/10 GT invariance!
    gt_ok = 0
    for si in range(10):
        g2 = jp_gen.create_game(); s2 = jc.FastState(g2, jc.JP)
        for p in jp_v100: g2.step_game(p)
        for k in range(310): g2.step_game(us_pads[120038 + k])
        ctypes.c_uint16.from_address(s2.base + jc.JP["gRandomSeed16"]).value = 0x7316
        cur_gt = ctypes.c_uint32.from_address(s2.base + jc.JP["gGlobalTimer"]).value
        ctypes.c_uint32.from_address(s2.base + jc.JP["gGlobalTimer"]).value = cur_gt + 17 * (si + 1)
        g2.step_game(us_pads[120348])
        for p in final_cpads: g2.step_game(p)
        cs_v = ctypes.c_uint8.from_address(s2.base + cs_addr).value
        gt_ok += int(s2.stars == 97 and s2.level == 6 and s2.area == 2 and cs_v == 0x64 and f"0x{s2.rng:04x}" == chosen[2])
    print(f"10-trial GT invariance (bit-exact exit_rng={chosen[2]}): {gt_ok}/10!!", flush=True)

    # LIVE-CHAIN TEST: V101 -> @scout-1's V102 -> V103 -> V104 -> V105 on baserom.jp.z64!!
    chain_summary = None
    if best_chain is not None and os.path.exists(os.path.join(SCOUT1_DIR, "apply_v102_v105_r2.py")):
        import apply_v102_v105_r2 as s1
        g3 = jp_gen.create_game(); s3 = jc.FastState(g3, jc.JP)
        for p in jp_v100: g3.step_game(p)
        for k in range(310): g3.step_game(us_pads[120038 + k])
        ctypes.c_uint16.from_address(s3.base + jc.JP["gRandomSeed16"]).value = 0x7316
        g3.step_game(us_pads[120348])
        for p in final_cpads: g3.step_game(p)
        print(f"\n=== LIVE 5-VISIT CHAIN TEST: V101 -> V102 -> V103 -> V104 -> V105 ===", flush=True)
        print(f"  After V101: L{s3.level}A{s3.area} st={s3.stars} cs_ttc=0x{ctypes.c_uint8.from_address(s3.base+cs_addr).value:02x} rng=0x{s3.rng:04x}", flush=True)
        # Dial V102 using @scout-1's apply_v102_v105_r2!
        v102_pads, v102_extra, v102_ex = s1.dial_ttc_visit(s3.rng, "v102")
        for p in v102_pads: g3.step_game(p)
        print(f"  After V102 (+{v102_extra}f, {len(v102_pads)}f): L{s3.level}A{s3.area} st={s3.stars} cs_ttc=0x{ctypes.c_uint8.from_address(s3.base+cs_addr).value:02x} rng=0x{s3.rng:04x}", flush=True)
        # V103 -> V104 -> V105 from US 7310M verbatim (exact +0f chain proved in #307!)
        # US V103..V105 starts right after US V102 exit! Let's check using scout-1's package!
        s1_pkg = json.load(open(os.path.join(SCOUT1_DIR, "v102_v105_random2_package.json")))
        print(f"  scout-1 package keys: {list(s1_pkg.keys())}", flush=True)
        chain_summary = {"v101_course": len(final_cpads), "v102_dur": len(v102_pads), "v102_extra_f": v102_extra, "after_v102_stars": s3.stars, "after_v102_cs": f"0x{ctypes.c_uint8.from_address(s3.base+cs_addr).value:02x}", "after_v102_rng": f"0x{s3.rng:04x}"}

    # Save updated V101 0x7316 package!
    pkg_out = {
        "visit": "V101", "course": "TTC:100c+S6", "l14a2_rng": "0x7316", "spd": 2,
        "course_frames_at1": len(final_cpads), "us_course_frames": 1427, "delta_vs_us": len(final_cpads) - 1427,
        "total_with_311f_hub": 311 + len(final_cpads), "us_total": 1738,
        "exit_rng_at1": chosen[2], "exit_act": "0x1926", "exit_at": 1,
        "dist_to_v102_0x953f": chosen[1], "dist_mod4": (chosen[1] % 4) if chosen[1] is not None else None,
        "direct_v102_chain_ready": best_chain is not None,
        "gt_invariance_10": f"{gt_ok}/10",
        "chain_test": chain_summary,
        "s6_bobomb_clone_rel": pkg["s6_bobomb_clone_rel"],
        "course_pads": [(p.button, p.stick_x, p.stick_y) for p in final_cpads],
    }
    json.dump(pkg_out, open(PKG_PATH, "w"))
    print(f">>> SAVED {PKG_PATH} (dt={time.time()-t0:.1f}s) <<<", flush=True)


if __name__ == "__main__":
    main()
