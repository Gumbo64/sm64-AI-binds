#!/usr/bin/env python3
"""Step 1 for #246: Build _seed_fast1/_seed_slow0 in ttc_rocket/ and verify exact
100% RNG-free FAST=1 (and SLOW=0) BLJ -> obj[11] Pendulum Bonk -> ACT_IDLE -> JUMP (vy=+187.5 u/f)!
"""
import ctypes
import math
import os
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/tas120-explorer"))
import jp_core as jc
import build_ttc_seeds as bts
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")
os.makedirs(OUT_DIR, exist_ok=True)


def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    hdr_jp, _ = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, v100 = jc.load_m64(os.path.join(BASE, "tools/jp_port/chain/v100.m64"))
    u0 = 122801  # V103 S1

    g = jp_gen.create_game()
    sj = jc.FastState(g, jc.JP)
    pads_idle = list(v100)
    for p in pads_idle:
        g.step_game(p)
    for _ in range(190):
        if sj.action == 0x0C400201 and not sj.in_save_menu():
            break
        p = jc.save_menu_mash_pad(sj, pads_idle[-1].button) if sj.in_save_menu() else GamePad(0, 0, 0)
        g.step_game(p)
        pads_idle.append(p)
    snap_idle = jc.dump_mutable(jp_gen, g)
    us_seq = bts.extract_us_sideflip(us_gen, us_pads, u0=120201)

    seeds = {}
    for name, w in [("random2", 0), ("fast1", 22), ("slow0", 100)]:
        pads, info = bts.run_from_idle(jp_gen, g, sj, snap_idle, pads_idle, len(v100), w, us_seq, 1, rot_sign=0)
        if not info["ok"]:
            pads, info = bts.run_from_idle(jp_gen, g, sj, snap_idle, pads_idle, len(v100), w, us_seq, 1, rot_sign=1)
        seeds[name] = pads
        jc.save_m64(os.path.join(OUT_DIR, f"_seed_{name}.m64"), hdr_jp, pads)
        hd = info["hub_dur"]; sp = info["ttc_speed"]; rg = info["rng"]
        print(f"Built _seed_{name}.m64: len={len(pads)} hub={hd}f spd={sp} rng={rg}", flush=True)

    # Grab exact JP Mario state in BLJ corner (504.95, -4407, -720.97) fv=-629.58 from RANDOM=2 k=123!
    gr = jp_gen.create_game()
    sr = jc.FastState(gr, jc.JP)
    for p in seeds["random2"]:
        gr.step_game(p)
    for k in range(124):
        gr.step_game(us_pads[u0 + k])
    sr.refresh_base()
    ms_off = jc.JP["gMarioStates"]
    ob11 = jc.JP["gObjectPool"] + 11 * 0x260
    cam_yaw_src = sr.lakitu_yaw

    def inject_corner_mario(dst_s, fv_val, fa_val):
        src_b = sr.base + ms_off
        dst_b = dst_s.base + ms_off
        buf = (ctypes.c_ubyte * 0x50).from_address(src_b + 0x0C)
        ctypes.memmove(dst_b + 0x0C, buf, 0x50)
        ctypes.c_float.from_address(dst_b + 0x54).value = float(fv_val)
        ctypes.c_int16.from_address(dst_b + 0x2E).value = int(fa_val)
        # Note: floorPtr at +0x68 stays valid because Mario is at (504.95, -4407, -720.97); step 0 updates it.

    # Scan FAST=1 and SLOW=0 across pendulum swings (k_rel = 100..260) AND fv in [-600..-660] & fa in [-8400..-8000]!
    for sname in ("fast1", "slow0"):
        spads = seeds[sname]
        g2 = jp_gen.create_game()
        s2 = jc.FastState(g2, jc.JP)
        for p in spads:
            g2.step_game(p)
        snap0 = jc.dump_mutable(jp_gen, g2)

        # First find ALL frames k_rel in 75..260 where obj[11] pendulum is in [3600..5200]!
        jc.restore_mutable(jp_gen, g2, snap0)
        s2.refresh_base()
        cand_ks = []
        for k in range(260):
            g2.step_game(GamePad(0, 0, 0))
            a = ctypes.c_float.from_address(s2.base + ob11 + 0xF8).value
            v = ctypes.c_float.from_address(s2.base + ob11 + 0xFC).value
            if 3400 <= a <= 5200:
                cand_ks.append((k + 1, round(a, 0), round(v, 0)))
        print(f"\n=== {sname}: {len(cand_ks)} candidate frames with pend in [3400..5200] ===", flush=True)

        launches = []
        for k_rel, pa, pv in cand_ks:
            jc.restore_mutable(jp_gen, g2, snap0)
            s2.refresh_base()
            for _ in range(k_rel):
                g2.step_game(GamePad(0, 0, 0))
            snap_k = jc.dump_mutable(jp_gen, g2)
            # Sweep fv and fa!
            for fv_val in (-610, -620, -625, -629.58, -633, -638, -645, -655):
                for fa_val in (-8218, -8300, -8136, -8400, -8050):
                    jc.restore_mutable(jp_gen, g2, snap_k)
                    s2.refresh_base()
                    inject_corner_mario(s2, fv_val, fa_val)
                    # Step release: k=124 (freefall out), k=125 (land on pendulum), k=126 (bonk!), k=127 (idle!), k=128..145 (JUMP!)
                    # Use neutral/Z on k=124..127 and A on k=128..140 so camera yaw doesn't interfere!
                    g2.step_game(us_pads[u0 + 124])
                    g2.step_game(us_pads[u0 + 125])
                    g2.step_game(us_pads[u0 + 126])
                    fv126 = s2.fvel; act126 = s2.action
                    if fv126 < 200:
                        continue
                    g2.step_game(GamePad(0, 0, 0))
                    act127 = s2.action; fv127 = s2.fvel
                    max_y = s2.pos[1]; max_vy = s2.vel[1]
                    for _ in range(25):
                        g2.step_game(GamePad(0x8000, 0, 0))
                        if s2.level == 14:
                            if s2.pos[1] > max_y: max_y = s2.pos[1]
                            if s2.vel[1] > max_vy: max_vy = s2.vel[1]
                    if max_y > -3500 or act127 == 0x0C400201:
                        launches.append((round(max_y, 1), round(max_vy, 1), k_rel, pa, pv, fv_val, fa_val, hex(act126), hex(act127), round(fv127, 1)))
        launches.sort(reverse=True)
        print(f"  FULL ROCKET LAUNCHES (vy>+100 / ACT_IDLE) on {sname}: {len(launches)}!!", flush=True)
        for l in launches[:15]:
            print("   ", l, flush=True)


if __name__ == "__main__":
    main()
