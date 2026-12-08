#!/usr/bin/env python3
"""1T (nice -n 10) SOLVE V104 TTC:S2 (The Pit and the Pendulums, star @ (-1766.9, 221.6, -867.6))
100% RNG+GT-FREE ON FAST=1 FROM THE PING-PONG CYLINDER WALL-KICK ELEVATOR!!
At wk=6 (f=146597, rel=358), Mario is ALREADY at (-1148.7, -8.5, 709.4), fv=+288.5 —
just 130u from US V104 S2's r=167 (-1280.2, -7.3, 684.5) wall-kick straight into S2!!"""
from __future__ import annotations

import math
import os
import struct
import sys

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3")


def steer_yaw(sj, target_fyaw, btn=0, mag=127.0):
    diff = target_fyaw * (math.pi / 32768.0) - sj.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def find_s2_pos(g):
    """Verify exact S2 star object position in JP L14A1!"""
    pool = jc.JP["gObjectPool"]
    stars = []
    for i in range(240):
        b = pool + i * 0x260
        af = struct.unpack_from("<H", g.read_memory(b + 0x74, 2))[0]
        if not (af & 1): continue
        ox, oy, oz = struct.unpack_from("<fff", g.read_memory(b + 0xA0, 12))
        bp = struct.unpack_from("<I", g.read_memory(b + 0x144, 4))[0]
        if math.hypot(ox - (-1766.9), oz - (-867.6)) < 250 and abs(oy - 221.6) < 250:
            stars.append((i, ox, oy, oz, bp))
        if math.hypot(ox - (-1034.1), oz - (-695.4)) < 250 and abs(oy - 2193.0) < 250:
            stars.append((i, ox, oy, oz, bp))
    return stars


def main():
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    p_r = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket/_fast1_rocket_launch.m64")
    hdr, r_pads = jc.load_m64(p_r)

    gj = jp_gen.create_game(); sj = jc.FastState(gj, jc.JP)
    for f in range(146509):
        gj.step_game(r_pads[f])
    out = list(r_pads[:146509])
    # Release A on f=146509 so f=146510 enters 0x8a7 ready to wall-kick!
    p = GamePad(0, 0, 0); gj.step_game(p); out.append(p)
    print(f"Stars S2/S5 in JP L14A1: {find_s2_pos(gj)}", flush=True)

    # Run ping-pong elevator up to wk=5 (f=146585: pos=(1224.6, -488.5, -1646.6), fv=288.2, 0x8a7)!
    prev_a = False
    wk_count = 0
    snap_wk4 = None; pads_wk4 = None
    snap_wk5 = None; pads_wk5 = None
    for step in range(95):
        if sj.action == 0x000008A7:
            if wk_count == 4 and snap_wk4 is None:
                snap_wk4 = jc.dump_mutable(jp_gen, gj); pads_wk4 = list(out)
            if wk_count == 5 and snap_wk5 is None:
                snap_wk5 = jc.dump_mutable(jp_gen, gj); pads_wk5 = list(out)
                break
            if prev_a:
                p = GamePad(0, 0, 0); prev_a = False
            else:
                p = GamePad(0x8000, 0, 0); prev_a = True; wk_count += 1
        elif sj.action == 0x03000886:
            p = steer_yaw(sj, sj.yaw, btn=0x8000 if sj.vel[1] > 10.0 else 0, mag=127.0)
            prev_a = (sj.vel[1] > 10.0)
        else:
            p = GamePad(0, 0, 0); prev_a = False
        gj.step_game(p); out.append(p)

    print(f"At wk=5 f={len(pads_wk5)}: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} fy={sj.yaw} act=0x{sj.action:08x}", flush=True)

    # From wk=5 (y=-488.5), sweep steering during wk=6 flight (ang_off6) + wall-kick off the y~-8 wall ->
    # aim straight into S2 (-1766.9, 221.6, -867.6)!!
    # First check what happens if we just wall-kick at step=86 (releasing A at vy <= 18.0!) and trace wk=6..14!!
    jc.restore_mutable(jp_gen, gj, snap_wk5)
    t_out = list(pads_wk5)
    prev_a = False; wkc = 5
    print("\n=== Tracing elevator past y=-488.5 with release A at vy<=20! ===")
    for step in range(130):
        if sj.action == 0x000008A7:
            if prev_a:
                p = GamePad(0, 0, 0); prev_a = False
            else:
                p = GamePad(0x8000, 0, 0); prev_a = True; wkc += 1
        elif sj.action == 0x03000886:
            p = steer_yaw(sj, sj.yaw, btn=0x8000 if sj.vel[1] > 20.0 else 0, mag=127.0)
            prev_a = (sj.vel[1] > 20.0)
        else:
            p = GamePad(0, 0, 0); prev_a = False
        gj.step_game(p); t_out.append(p)
        if sj.action in (0x000008A7, 0x04000470, 0x010208B0) or step % 12 == 0:
            print(f"  step={step:3d} f={len(t_out)} wk={wkc}: pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:7.1f}) fv={sj.fvel:6.1f} vy={sj.vel[1]:6.1f} fy={sj.yaw:6d} act=0x{sj.action:08x}")
        if sj.pos[1] > 2500.0 or (sj.fvel < 50.0 and step > 3):
            break

    # Now beam-search steering from wk=5 (y=-488.5) -> grab S2 (-1766.9, 221.6, -867.6) (stars == 96, cs_ttc == 0x06)!!
    print("\n=== Solving V104 TTC:S2 (-1766.9, 221.6, -867.6) from wk=5 (f=146585, y=-488.5)!! ===", flush=True)
    tx, ty, tz = -1766.9, 221.6, -867.6
    # Beam over (yaw_steer_off, rel_a_vy) across the next 3 wall-kicks / 60 frames!
    jc.restore_mutable(jp_gen, gj, snap_wk5)
    # First wall-kick at wk=5!
    p5 = GamePad(0x8000, 0, 0); gj.step_game(p5)
    snap_after5 = jc.dump_mutable(jp_gen, gj); pads_after5 = pads_wk5 + [p5]

    # Sweep steering on wk=6 flight (towards left/right of (-1148,-8,709)) -> check wall-kicks -> aim at S2!
    best_s2 = (9999.0,)
    found_s2 = None
    # Try sweeping constant yaw offset during flight 6, then flight 7, then flight 8!
    # Wait: in SM64 ACT_WALL_KICK_AIR, stick rotates velocity slightly (sideways air drag), AND hitting different
    # walls around the octagon/platforms reflects Mario at completely different angles!
    # Let's run a super-fast 1T beam search (40 frames, width=24, 5 actions per step) from snap_after5 -> S2!!
    beam = [(math.hypot(sj.pos[0]-tx, sj.pos[2]-tz) + abs(sj.pos[1]-ty), snap_after5, pads_after5, True)]
    for t in range(55):
        nxt = []
        seen = set()
        for _, sn, ps, pa in beam:
            jc.restore_mutable(jp_gen, gj, sn)
            if sj.stars > 95 and (sj.course_stars[13] & 0x02):
                found_s2 = (len(ps), jc.dump_mutable(jp_gen, gj), ps)
                break
            act = sj.action
            if act == 0x000008A7:
                c_pads = [GamePad(0, 0, 0)] if pa else [GamePad(0x8000, 0, 0), GamePad(0, 0, 0)]
            elif act == 0x03000886:
                # Forward, left, right, back, with A or without A (when vy < 24 or near wall)!
                c_pads = []
                btns = [0x8000, 0] if (sj.vel[1] > -5.0) else [0]
                for b in btns:
                    for off in (0, 8192, -8192, 16384, -16384, 32768):
                        c_pads.append(steer_yaw(sj, sj.yaw + off, btn=b, mag=127.0))
                # Also dive (B=0x4000) when close to S2!
                if math.hypot(sj.pos[0]-tx, sj.pos[2]-tz) < 400.0 and sj.pos[1] > 50.0:
                    c_pads.append(steer_yaw(sj, int(math.atan2(tx-sj.pos[0], tz-sj.pos[2]) * 32768 / math.pi), btn=0x4000, mag=127.0))
            elif act in (0x04000470, 0x04000471, 0x04000472, 0x04000440, 0x0C400201):
                c_pads = [steer_yaw(sj, int(math.atan2(tx-sj.pos[0], tz-sj.pos[2]) * 32768 / math.pi), btn=b, mag=127.0) for b in (0x8000, 0)]
            else:
                c_pads = [steer_yaw(sj, int(math.atan2(tx-sj.pos[0], tz-sj.pos[2]) * 32768 / math.pi), btn=0, mag=127.0), GamePad(0, 0, 0)]

            for p in c_pads:
                jc.restore_mutable(jp_gen, gj, sn)
                gj.step_game(p)
                if sj.stars > 95 and (sj.course_stars[13] & 0x02):
                    found_s2 = (len(ps) + 1, jc.dump_mutable(jp_gen, gj), ps + [p])
                    break
                if sj.pos[1] < -700.0 or (sj.fvel < 20.0 and math.hypot(sj.pos[0]-tx, sj.pos[2]-tz) > 350.0):
                    continue
                d3 = math.hypot(sj.pos[0]-tx, sj.pos[2]-tz) + 2.0 * abs(sj.pos[1]-ty)
                if d3 < best_s2[0]:
                    best_s2 = (d3, len(ps)+1, round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), round(sj.fvel,1), hex(sj.action))
                # Score favors high y (up to +260), high fv, and closeness to S2!
                sc = d3 - (0.8 * sj.fvel if sj.pos[1] < 100.0 else 0.0) - (1.5 * sj.pos[1] if sj.pos[1] < 180.0 else 270.0)
                key = (int(sj.pos[0]//80), int(sj.pos[1]//50), int(sj.pos[2]//80), int(sj.yaw//2048), sj.action == 0x000008A7)
                if key not in seen:
                    seen.add(key)
                    nxt.append((sc, jc.dump_mutable(jp_gen, gj), ps + [p], bool(p.button & 0x8000)))
            if found_s2: break
        if found_s2: break
        nxt.sort(key=lambda x: x[0])
        beam = nxt[:28]
        if t % 10 == 0:
            print(f"  beam t={t:2d}: n={len(beam)} best_s2={best_s2}", flush=True)

    if found_s2:
        star_f, sn_star, ps_star = found_s2
        print(f"\n⭐⭐⭐ GRABBED V104 TTC:S2 AT f={star_f} (rel={star_f-146239})!! Running star dance -> L6A2 exit! ⭐⭐⭐", flush=True)
        jc.restore_mutable(jp_gen, gj, sn_star)
        full = list(ps_star)
        exit_f = None
        for dt in range(250):
            # Alternate A/0 to dismiss star dance cleanly -> L6A2!
            p = GamePad(0x8000 if (dt % 4 == 0) else 0, 0, 0)
            gj.step_game(p); full.append(p)
            if sj.level == 6 and sj.area == 2:
                exit_f = len(full) - 1
                break
        if exit_f is not None:
            for _ in range(5):
                p = GamePad(0, 0, 0); gj.step_game(p); full.append(p)
            out_p = os.path.join(OUT_DIR, "v104_ttc_s2_fast1_rocket_opt.m64")
            jc.save_m64(out_p, hdr, full)
            print(f"🏆🏆🏆 SAVED V104 TTC:S2 FAST=1 ROCKET: {out_p}!! exit_f={exit_f} visit_dur={exit_f-145950} (vs #240 3712f = -{3712-(exit_f-145950)}f SAVED!!) stars={sj.stars} ttc=0x{sj.course_stars[13]:02x} 🏆🏆🏆", flush=True)
    else:
        print(f"S2 beam ended: best_s2={best_s2}", flush=True)


if __name__ == "__main__":
    main()
