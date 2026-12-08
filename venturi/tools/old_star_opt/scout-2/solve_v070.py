#!/usr/bin/env python3
"""Solve #9 V070 TTM:100c+S3 (+444f -> ~+40f, saving ~400f!) continuously from tools/jp_port/chain/v069.m64."""
import math
import os
import sys

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_DIR = os.path.join(ROOT, "runs/old_star_opt/scout-2")
os.makedirs(OUT_DIR, exist_ok=True)
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

A_BTN, B_BTN = 0x8000, 0x4000

def steer_towards(sj, target_pos, jump=False):
    dx = target_pos[0] - sj.pos[0]
    dz = target_pos[2] - sj.pos[2]
    # Read Mario/camera yaw: let's compute target world angle (SM64: +Z = 0, +X = +pi/2)
    target_yaw = math.atan2(dx, dz)
    # Camera yaw from RAM if available, else test or read gLakituState.yaw
    cam_yaw_u16 = jc.read_u16(sj.base, jc.JP["gLakituState"] + 0x56) if "gLakituState" in jc.JP else 0
    # Wait: check camera yaw via gCamera or simple yaw! Let's read camera yaw from gMarioState.area->camera->yaw or lakitu
    return target_yaw

def main():
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, jp_prev = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v069.m64"))
    _, jp_v70 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v070.m64"))
    _, us_pads = jc.load_m64(jc.US_M64)

    # First check how fast we can enter TTM Act 3 from v069.m64 (currently 293f in chain/v070!)
    # Notice in trace_v070_coin: rel=140 was 0x1327, rel=160 was 0x4000440, rel=175 was 0x1300 (painting warp!)
    # So chain/v070 ALREADY entered the painting in ~165f + 128f warp/act-select = 293f (near-optimal for 0x1926!)
    # Let's check exact controllable frame & painting entry frame in chain/v070 hub (125106..125399)
    jg = jp_gen.create_game(); sj = jc.FastState(jg, jc.JP)
    for p in jp_prev: jg.step_game(p)
    sj.refresh_base()
    hub_snap = jc.dump_mutable(jp_gen, jg)

    hub_pads = jp_v70[len(jp_prev):125399] # 293f
    # Find idle/walk frames in hub_pads (around rel 150..175) where we can insert wait=0..15f!
    ctrl_rel = None
    for idx, p in enumerate(hub_pads):
        jg.step_game(p)
        if ctrl_rel is None and sj.action in (0x0C400201, 0x04000440):
            ctrl_rel = idx + 1
    print(f"chain/v070 hub: len={len(hub_pads)}f ctrl_rel={ctrl_rel} end=L{sj.level}A{sj.area} act={sj.act} rng={hex(sj.rng)}")

    # Prepare US state at f=87566 (exact L36A1 entry)
    ug = us_gen.create_game(); su = jc.FastState(ug, jc.US)
    for p in us_pads[:87566]: ug.step_game(p)
    su.refresh_base()
    us_snap = jc.dump_mutable(us_gen, ug)

    # Sweep hub wait w in 0..24 inserted right at ctrl_rel-1 (while Mario just finished 0x1327 save dialog!)
    # Also try 1f button/stick taps during 0x1327 or ctrl_rel to vary RNG at 0f cost!
    best_hit = None
    for w in range(0, 25):
        jc.restore_mutable(jp_gen, jg, hub_snap); sj.refresh_base()
        # Step prefix up to ctrl_rel, insert w neutral frames, then rest of hub_pads until L36A1!
        h_pads = list(hub_pads[:ctrl_rel]) + [GamePad(0, 0, 0)] * w + list(hub_pads[ctrl_rel:])
        entered = False
        used_h = []
        for p in h_pads:
            jg.step_game(p)
            used_h.append(p)
            if sj.level == 36 and sj.area == 1:
                entered = True
                break
        if not entered or sj.act != 3:
            continue

        jc.restore_mutable(us_gen, ug, us_snap); su.refresh_base()
        sess = jc.LockstepSession(ug, 87566, jg, us_pads, jp_gen=jp_gen)
        c2215 = None
        for step in range(2560):
            if sess.u_idx >= 90117: break
            sess.step_once()
            if step == 2215:
                c2215 = sj.coins
                if c2215 < 100:
                    break
        if c2215 and c2215 >= 100:
            print(f"  [HIT w={w:2d}f] hub={len(used_h)}f c@2215={c2215} END course_dur={len(sess.jp_pads)}f total={len(used_h)+len(sess.jp_pads)}f stars={sj.stars} (gain=+{sj.stars-71}) L{sj.level}A{sj.area} act={hex(sj.action)} pos={tuple(round(v,1) for v in sj.pos)}")
            if best_hit is None or sj.stars > best_hit[0]:
                best_hit = (sj.stars, w, used_h, list(sess.jp_pads))
            if sj.stars >= 73 and sj.level == 6:
                break
        else:
            if w < 10:
                print(f"  [miss w={w:2d}f] hub={len(used_h)}f c@2215={c2215}")

    # Inspect what happened after 100c star grab on best_hit!
    if best_hit:
        st, w, used_h, cpads = best_hit
        print(f"\nInspecting best_hit w={w}f (stars={st}) around rel=2310..2550...")
        jc.restore_mutable(jp_gen, jg, hub_snap); sj.refresh_base()
        for p in used_h: jg.step_game(p)
        jc.restore_mutable(us_gen, ug, us_snap); su.refresh_base()
        sess = jc.LockstepSession(ug, 87566, jg, us_pads, jp_gen=jp_gen)
        for step in range(2560):
            if sess.u_idx >= 90117: break
            sess.step_once()
            if 2310 <= step <= 2460 and (step % 5 == 0 or sj.stars != 71 or sj.action != su.action):
                print(f"  step={step:4d} u={sess.u_idx-87566:4d} jp_st={sj.stars} us_st={su.stars} jp_c={sj.coins} jp_act={hex(sj.action)} us_act={hex(su.action)} jp_pos={tuple(round(v,1) for v in sj.pos)} us_pos={tuple(round(v,1) for v in su.pos)}")

if __name__ == "__main__":
    main()
