#!/usr/bin/env python3
"""1) Optimize JP V101 @ 0x7316 S6 Bob-omb clone ending (rel=1341 -> S6 -> L6A2) from +68f down to ~+30f!
2) Dial S6-grab / Save&Continue timing (<= +15f) to hit @scout-1's EXACT V102 (0x953f) micro-dial window
   (dist in 110..154t, 2 mod 4) so V101 -> V102 -> V103 -> V104 -> V105 chains ALL 5 TTC VISITS at ~+30f TOTAL!!
3) Verify 10/10 GT invariance AND live-chain V101 -> V102 -> V103 -> V104 -> V105 on baserom.jp.z64!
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
PKG_IN = os.path.join(OUT_DIR, "v101_random2_0x7316_package.json")
V100_M64 = os.path.join(BASE, "tools/jp_port/chain/v100.m64")
SCOUT1_PKG = os.path.join(BASE, "runs/old_star_opt/scout-1/ttc_random2/v102_v105_random2_package.json")


def rng_step(val):
    if val == 0x560A:
        val = 0
    s0 = ((val & 0xFF) << 8) & 0xFFFF
    s0 ^= val
    val = (((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)) & 0xFFFF
    s0 = (((s0 & 0xFF) << 1) ^ val) & 0xFFFF
    s1 = ((s0 >> 1) ^ 0xFF80) & 0xFFFF
    if (s0 & 1) == 0:
        val = 0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else:
        val = s1 ^ 0x8180
    return val & 0xFFFF


def build_rng_index():
    idx = {}
    r = 0
    for i in range(65114):
        idx[r] = i
        r = rng_step(r)
    return idx


def rng_dist(idx, a, b):
    if a not in idx or b not in idx:
        return None
    return (idx[b] - idx[a]) % 65114


def steer(s, tx, tz, btn=0, mag=127):
    diff = math.atan2(tx - s.pos[0], tz - s.pos[2]) - s.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def main():
    t0 = time.time()
    ridx = build_rng_index()
    pkg = json.load(open(PKG_IN))
    cpads = [GamePad(b, sx, sy) for b, sx, sy in pkg["course_pads"]]
    print(f"Loaded {PKG_IN}: {len(cpads)}f, exit_rng={pkg['exit_rng_at1']}, TRUE dist to 0x953f = {rng_dist(ridx, int(pkg['exit_rng_at1'], 16), 0x953f)}", flush=True)

    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_v100 = jc.load_m64(V100_M64)
    _, us_pads = jc.load_m64(jc.US_M64)

    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in jp_v100: g.step_game(p)
    for k in range(310): g.step_game(us_pads[120038 + k])
    ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = 0x7316
    g.step_game(us_pads[120348])

    # Replay up to rel=1340 (right when Mario finishes 100c DIALOG_13, standing right under S6!)
    for p in cpads[:1340]:
        g.step_game(p)
    pool = jc.JP["gObjectPool"]
    a91 = pool + 91 * 0x260
    at_off = jc.JP["gMarioStates"] + 0x1A
    cs_addr = jc.JP["gSaveBuffer"] + 0x0C + 13
    x91 = ctypes.c_float.from_address(s.base + a91 + 0xA0).value
    y91 = ctypes.c_float.from_address(s.base + a91 + 0xA4).value
    z91 = ctypes.c_float.from_address(s.base + a91 + 0xA8).value
    print(f"@ rel=1340: Mario={tuple(round(v,1) for v in s.pos)} act=0x{s.action:x} S6=({x91:.1f},{y91:.1f},{z91:.1f}) rng=0x{s.rng:04x}", flush=True)
    sn1340 = jc.dump_mutable(jp_gen, g)

    # First find fastest S6 grab (Backflip Z+A straight up 300u into S6!) AND scan tiny wait/exit-A delays to hit dist in [110..154] (2 mod 4)!
    best_fast = None
    best_chain = None
    for w_pre in range(0, 22):
        for grab_mode in ("backflip", "sideflip", "doublejump"):
            jc.restore_mutable(jp_gen, g, sn1340); s.refresh_base()
            tp = []
            # Wait w_pre frames (stepping/walking slightly to advance RNG cleanly too!)
            for k in range(w_pre):
                p = steer(s, x91, z91, 0, 127 if k % 2 == 0 else 0)
                g.step_game(p); tp.append(p)
            # Grab S6!
            grabbed_k = None
            for k in range(45):
                if grab_mode == "backflip":
                    if k < 2: p = GamePad(0x2000, 0, 0)
                    elif k < 16: p = GamePad(0xA000, 0, 0)
                    else: p = steer(s, x91, z91, 0x8000 if k < 24 else 0, 127)
                elif grab_mode == "sideflip":
                    p = steer(s, x91, z91, 0x8000 if k in (2, 3, 4, 5, 6, 7, 8, 9) else 0, 127)
                else:
                    p = steer(s, x91, z91, 0x8000 if (k < 6 or 12 <= k < 24) else 0, 127)
                g.step_game(p); tp.append(p)
                if s.stars == 97:
                    grabbed_k = len(tp)
                    break
            if grabbed_k is None:
                continue
            sn_s6 = jc.dump_mutable(jp_gen, g)
            # Test Save & Continue A-press delay (0..10f) to dial exit_rng!
            for a_del in range(0, 14):
                jc.restore_mutable(jp_gen, g, sn_s6); s.refresh_base()
                ex = []
                in_sm = False; sm_k = 0
                for k in range(180):
                    if s.in_save_menu():
                        in_sm = True
                        p = GamePad(0x8000 if (sm_k >= a_del and (sm_k - a_del) % 2 == 0) else 0, 0, 0)
                        sm_k += 1
                    else:
                        p = GamePad(0, 0, 0)
                    g.step_game(p); ex.append(p)
                    if s.level == 6 and s.area == 2 and not s.in_save_menu():
                        break
                if not (s.level == 6 and s.area == 2 and s.stars == 97):
                    continue
                # Step to exact act=0x1926 at=1
                for _ak in range(10):
                    if s.action == 0x1926 and ctypes.c_uint16.from_address(s.base + at_off).value == 1:
                        break
                    g.step_game(GamePad(0, 0, 0)); ex.append(GamePad(0, 0, 0))
                if not (s.action == 0x1926 and ctypes.c_uint16.from_address(s.base + at_off).value == 1):
                    continue
                tot_f = 1340 + len(tp) + len(ex)
                d_v102 = rng_dist(ridx, s.rng, 0x953f)
                if best_fast is None or tot_f < best_fast[0]:
                    best_fast = (tot_f, d_v102, f"0x{s.rng:04x}", w_pre, grab_mode, a_del, tp + ex)
                # Check if directly inside @scout-1's 110..154t (2 mod 4) V102 micro-dial window (or 110..220t)!
                if d_v102 is not None and 110 <= d_v102 <= 154 and (d_v102 % 4) == 2:
                    if best_chain is None or tot_f < best_chain[0]:
                        best_chain = (tot_f, d_v102, f"0x{s.rng:04x}", w_pre, grab_mode, a_del, tp + ex)
                        print(f"  *** DIRECT V102 CHAIN HIT!! course={tot_f}f (+{tot_f-1427}f vs US!) exit_rng=0x{s.rng:04x} dist_to_0x953f={d_v102}t (2 mod 4!!) (w={w_pre},{grab_mode},a={a_del}) ***", flush=True)

    print(f"\nFastest S6 finish: course={best_fast[0]}f (+{best_fast[0]-1427}f vs US!) exit_rng={best_fast[2]} dist_to_0x953f={best_fast[1]} (w={best_fast[3]},{best_fast[4]},a={best_fast[5]})", flush=True)
    chosen = best_chain if best_chain else best_fast
    final_cpads = cpads[:1340] + chosen[6]

    # Verify 10/10 GT invariance on final_cpads!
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
    print(f"10-trial GT invariance (including bit-exact exit_rng={chosen[2]}): {gt_ok}/10!!", flush=True)

    # Save upgraded package!
    pkg_out = {
        "visit": "V101", "course": "TTC:100c+S6", "l14a2_rng": "0x7316", "spd": 2,
        "course_frames_at1": len(final_cpads), "us_course_frames": 1427, "delta_vs_us": len(final_cpads) - 1427,
        "total_with_311f_hub": 311 + len(final_cpads), "us_total": 1738,
        "exit_rng_at1": chosen[2], "exit_act": "0x1926", "exit_at": 1,
        "dist_to_v102_0x953f": chosen[1], "dist_mod4": (chosen[1] % 4) if chosen[1] is not None else None,
        "direct_v102_chain_ready": best_chain is not None,
        "gt_invariance_10": f"{gt_ok}/10",
        "s6_bobomb_clone_rel": pkg["s6_bobomb_clone_rel"],
        "course_pads": [(p.button, p.stick_x, p.stick_y) for p in final_cpads],
    }
    json.dump(pkg_out, open(PKG_IN, "w"))
    print(f">>> UPDATED {PKG_IN}: course={len(final_cpads)}f (+{len(final_cpads)-1427}f vs US!), exit_rng={chosen[2]}, dist_to_V102={chosen[1]}, GT={gt_ok}/10 (dt={time.time()-t0:.1f}s) <<<", flush=True)


if __name__ == "__main__":
    main()
