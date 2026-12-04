#!/usr/bin/env python3
"""PROVE & BUILD THE JP V101 @ 0x7316 (+20f vs US 7310M!!) S6 BOB-OMB CLONE FIX!
On JP, rel=1087 spawns 1 extra bhvOrangeNumber ('8', 0x7f6e70), popping s91 at rel=1089 (2f early).
At rel=1093, slot=130 (0x7f6e70 from the Bob-omb explosion at rel=1060) frees automatically onto
gFreeObjectList — pushing s91 down to depth 4!
So delaying the 8th Red Coin (800,-4400,1900) by just ~7 frames (from rel=1087 -> rel>=1094)
while still holding ghost s91 (heldObj=0x00b2cff0) makes S6 allocate s91 -> TELEPORT straight to
Mario's face on Ground Pound -> 100c (96*) + S6 (97*) -> L6A2 in ~1,758f (+20f vs US 1,738f!!)!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")
V100_M64 = os.path.join(BASE, "tools/jp_port/chain/v100.m64")


def steer(s, tx, tz, btn=0, mag=127):
    diff = math.atan2(tx - s.pos[0], tz - s.pos[2]) - s.lakitu_yaw * (math.pi / 32768.0)
    return GamePad(btn, max(-127, min(127, int(round(mag * math.sin(diff))))), max(-127, min(127, int(round(-mag * math.cos(diff))))))


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, jp_v100 = jc.load_m64(V100_M64)
    _, us_pads = jc.load_m64(jc.US_M64)

    g = jp_gen.create_game(); s = jc.FastState(g, jc.JP)
    for p in jp_v100: g.step_game(p)
    for k in range(310): g.step_game(us_pads[120038 + k])
    ctypes.c_uint16.from_address(s.base + jc.JP["gRandomSeed16"]).value = 0x7316
    g.step_game(us_pads[120348])

    # Replay verbatim US V101 up to rel=1074 (Mario is on top of ledge holding ghost s91!)
    for rel in range(1, 1075):
        g.step_game(us_pads[120349 + rel - 1])
    pool = jc.JP["gObjectPool"]
    a91 = pool + 91 * 0x260
    h_off = jc.JP["gMarioStates"] + 0x7C
    h0 = ctypes.c_uint32.from_address(s.base + h_off).value
    # Also find the Bob-omb's yellow coin coordinates!
    ycoins = []
    for sl in range(240):
        a = s.base + pool + sl * 0x260
        if not ctypes.c_int16.from_address(a + 0x74).value: continue
        if (ctypes.c_uint32.from_address(a + 0x130).value & 0x0010) and ctypes.c_uint32.from_address(a + 0x20C).value != 0x7F8A90:
            y = ctypes.c_float.from_address(a + 0xA4).value
            if -5000 < y < -4200:
                ycoins.append((sl, round(ctypes.c_float.from_address(a + 0xA0).value, 1), round(y, 1), round(ctypes.c_float.from_address(a + 0xA8).value, 1)))
    print(f"@ rel=1074: pos={tuple(round(v,1) for v in s.pos)} c={s.coins} act=0x{s.action:x} held=0x{h0:08x} ycoins={ycoins}", flush=True)
    sn0 = jc.dump_mutable(jp_gen, g)

    # Beam search rel=1075..1115 (40 frames!):
    # Stay on platform & DO NOT grab 8th Red Coin (800,-4400,1900) until rel >= 1094 (after slot 130 frees at rel=1093!)
    # AND keep heldObj == h0 (do NOT drop ghost s91!) AND grab 8th RC + Bob-omb yellow coin -> S6 CLONES INTO s91!!
    beam = [(0.0, sn0, [], 1074, s.coins, tuple(round(v, 1) for v in s.pos))]
    cloned = None
    for step in range(16):
        nxt = {}
        for _, sn_b, ps_b, r_b, _, _ in beam:
            jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
            # Target: wait near (780, -4580, 1780) until rel=1092, then jump into RC#8 (800,-4400,1900) -> coin (630,-4585,1836)!
            if r_b < 1091:
                tx, tz = 760.0, 1770.0
            elif s.coins < 99:
                tx, tz = 800.0, 1900.0
            else:
                tx, tz = 630.0, 1836.0
            ang0 = math.atan2(tx - s.pos[0], tz - s.pos[2])
            rads = [ang0, ang0 + 0.5, ang0 - 0.5, ang0 + 1.2, ang0 - 1.2, ang0 + math.pi]
            # NOTE: NEVER press B (0x4000) or Z (0x2000) while airborne — that drops heldObj! Only neutral / stick / A (0x8000)!
            for rad in rads:
                for btn0, mag in [(0, 0), (0, 60), (0, 127), (0x8000, 127), (0x8000, 60)]:
                    jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                    chunk = []; ok = True
                    for j in range(3):
                        rel_now = r_b + j + 1
                        ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                        p = GamePad(btn0, 0, 0) if mag == 0 else steer(s, ax, az, btn0, mag)
                        g.step_game(p); chunk.append(p)
                        h_cur = ctypes.c_uint32.from_address(s.base + h_off).value
                        if h_cur != h0 or s.pos[1] < -4850 or s.level != 14:
                            ok = False; break
                        # Reject grabbing RC#8 BEFORE rel=1094!
                        if rel_now < 1094 and s.coins >= 99:
                            ok = False; break
                        bhv91 = ctypes.c_uint32.from_address(s.base + a91 + 0x20C).value
                        af91 = ctypes.c_int16.from_address(s.base + a91 + 0x74).value
                        if af91 and bhv91 == 0x007F8A40 and s.coins >= 100:
                            # Verify Mario stays ON the upper platform (y >= -4750) after the 105f cutscene!
                            sn_chk = jc.dump_mutable(jp_gen, g)
                            ok_plat = True
                            for _ck in range(118):
                                g.step_game(steer(s, 620.0, 1850.0, 0, 90))
                                if s.pos[1] < -4780.0:
                                    ok_plat = False; break
                            if ok_plat:
                                cloned = (rel_now, s.coins, ps_b + chunk, sn_chk, tuple(round(v, 1) for v in s.pos))
                                break
                            else:
                                jc.restore_mutable(jp_gen, g, sn_chk); s.refresh_base()
                                ok = False; break
                    if cloned and cloned[1] >= 100: break
                    if not ok: continue
                    # Score: stay near platform until 1093, then grab RC#8 (c=99) -> coin #100!
                    d_rc = math.hypot(s.pos[0] - 800.0, s.pos[2] - 1900.0)
                    d_yc = math.hypot(s.pos[0] - 630.0, s.pos[2] - 1836.0)
                    sc = -s.coins * 1000.0 + (d_yc if s.coins >= 99 else d_rc)
                    key = (s.coins, int(s.pos[0] // 50), int(s.pos[1] // 60), int(s.pos[2] // 50))
                    if key not in nxt or sc < nxt[key][0]:
                        nxt[key] = (sc, jc.dump_mutable(jp_gen, g), ps_b + chunk, r_b + 3, s.coins, tuple(round(v, 1) for v in s.pos))
                if cloned and cloned[1] >= 100: break
            if cloned and cloned[1] >= 100: break
        if cloned and cloned[1] >= 100: break
        beam = sorted(nxt.values(), key=lambda x: x[0])[:48]
        if step % 3 == 0 and beam:
            print(f"  step={step:2d} rel={beam[0][3]} c={beam[0][4]} pos={beam[0][5]}", flush=True)

    assert cloned is not None, "Did not clone S6 into s91!"
    rel_cl, c_cl, ps_cl, sn_cl, pos_cl = cloned
    print(f"\n>>> BOOOOOOOOOOOM!! S6 CLONED INTO s91 ON JP @ rel={rel_cl} c={c_cl} pos={pos_cl} (dt={time.time()-t0:.1f}s) <<<", flush=True)

    # Now finish: wait out S6/100c spawn cutscene, Ground Pound -> S6 teleports to Mario's face -> grab 100c (96*) -> DIALOG_13 -> grab S6 (97*) -> L6A2!
    jc.restore_mutable(jp_gen, g, sn_cl); s.refresh_base()
    # If c==99, grab the 100th coin right after S6 cutscene finishes (or during the 4f window!)
    tail = []
    # Wait until S6 oAct==3 AND Mario is unfrozen!
    for k in range(150):
        # Steer toward (630, 1836) if c<100 else (560, 1860)
        p = steer(s, 620.0, 1850.0, 0, 90)
        g.step_game(p); tail.append(p)
        oact91 = ctypes.c_int32.from_address(s.base + a91 + 0x14C).value
        if oact91 == 3 and s.coins >= 100:
            # Check if 100c star is also oact==3!
            c100_live = False
            for sl in range(240):
                a = s.base + pool + sl * 0x260
                if ctypes.c_int16.from_address(a + 0x74).value and ctypes.c_uint32.from_address(a + 0x20C).value == 0x7F5250 and ctypes.c_int32.from_address(a + 0x14C).value == 3:
                    c100_live = True; break
            if c100_live:
                print(f"  Both S6 (in s91!) and 100c live @ rel={rel_cl+len(tail)} pos={tuple(round(v,1) for v in s.pos)} held=0x{ctypes.c_uint32.from_address(s.base+h_off).value:08x}", flush=True)
                break
    # Find 100c star (0x7f5250) exact position!
    c100_pos = None
    for sl in range(240):
        a = s.base + pool + sl * 0x260
        if ctypes.c_int16.from_address(a + 0x74).value and ctypes.c_uint32.from_address(a + 0x20C).value == 0x7F5250:
            c100_pos = (ctypes.c_float.from_address(a + 0xA0).value, ctypes.c_float.from_address(a + 0xA4).value, ctypes.c_float.from_address(a + 0xA8).value)
            break
    print(f"  100c star @ {tuple(round(v,1) for v in c100_pos)} vs Mario {tuple(round(v,1) for v in s.pos)}", flush=True)
    sn_live = jc.dump_mutable(jp_gen, g)
    cs_addr = jc.JP["gSaveBuffer"] + 0x0C + 13
    # Step A: Wait until Mario is actually unfrozen after both cutscenes, then jump + Z GP to drop S6 safely 55u in front of Mario (WITHOUT touching S6!)
    # Step B: Now heldObj == 0! Walk under 100c (759,-4260,1783) and Backflip (Z+A, +315u!) straight into 100c (cs=0x44, 96*)!
    gp_hit = None
    # First advance any remaining freeze frames after oact==3
    jc.restore_mutable(jp_gen, g, sn_live); s.refresh_base()
    for unfr in range(25):
        p_before = s.pos
        g.step_game(GamePad(0, 0, 0)); tail.append(GamePad(0, 0, 0))
        if s.pos != p_before or (s.action & 0x800) == 0:
            break
    sn_free = jc.dump_mutable(jp_gen, g)
    print(f"  Unfrozen @ rel={rel_cl+len(tail)}: pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:x} held=0x{ctypes.c_uint32.from_address(s.base+h_off).value:08x}", flush=True)

    # Land first so Mario is grounded!
    for _ in range(20):
        if (s.action & 0x800) == 0: break
        p = steer(s, 620.0, 1850.0, 0, 90); g.step_game(p); tail.append(p)
    sn_free = jc.dump_mutable(jp_gen, g)
    print(f"  Grounded @ rel={rel_cl+len(tail)}: pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:x} held=0x{ctypes.c_uint32.from_address(s.base+h_off).value:08x}", flush=True)

    # Sweep: first try exact 7310M style (jump up into 100c + Z GP near apex -> grabs 100c FIRST while dropping S6 55u away!),
    # otherwise step away, press B/Z to drop S6 facing AWAY from 100c, then backflip into 100c!
    gp_hit = None
    for w_f in range(0, 14, 2):
        for j_f in range(1, 14):
            for steer_dir in (1, -1, 0):
                jc.restore_mutable(jp_gen, g, sn_free); s.refresh_base()
                td = []
                for _ in range(w_f):
                    p = steer(s, c100_pos[0], c100_pos[2], 0, 127); g.step_game(p); td.append(p)
                for _ in range(j_f):
                    p = steer(s, c100_pos[0], c100_pos[2], 0x8000, 127 if steer_dir != 0 else 0); g.step_game(p); td.append(p)
                # Tap Z to GP & drop S6 right here!
                p = GamePad(0x2000, 0, 0); g.step_game(p); td.append(p)
                for _ in range(12):
                    g.step_game(GamePad(0, 0, 0)); td.append(GamePad(0, 0, 0))
                    cs_v = ctypes.c_uint8.from_address(s.base + cs_addr).value
                    if s.stars >= 96:
                        if cs_v == 0x44 and ctypes.c_uint32.from_address(s.base + h_off).value == 0:
                            gp_hit = (td, jc.dump_mutable(jp_gen, g))
                        break
                if gp_hit: break
            if gp_hit: break
        if gp_hit: break
    if gp_hit is None:
        # Fallback: drop S6 while facing AWAY, then backflip into 100c!
        dropped_sn = None
        for mode_d in ("B", "GP"):
            for w_f in (0, 3, 6, 9):
                for ang_deg in (0, 90, 180, 270):
                    jc.restore_mutable(jp_gen, g, sn_free); s.refresh_base()
                    td = []
                    rad = math.radians(ang_deg)
                    for _ in range(w_f):
                        p = steer(s, s.pos[0] + 500*math.sin(rad), s.pos[2] + 500*math.cos(rad), 0, 127); g.step_game(p); td.append(p)
                    if mode_d == "B":
                        p = GamePad(0x4000, 0, 0); g.step_game(p); td.append(p)
                        for _ in range(10):
                            p = steer(s, s.pos[0] - 500*math.sin(rad), s.pos[2] - 500*math.cos(rad), 0, 127); g.step_game(p); td.append(p)
                    else:
                        for _ in range(6):
                            p = GamePad(0x8000, 0, 0); g.step_game(p); td.append(p)
                        p = GamePad(0x2000, 0, 0); g.step_game(p); td.append(p)
                        for _ in range(25):
                            p = GamePad(0, 0, 0); g.step_game(p); td.append(p)
                            if (s.action & 0x800) == 0 and s.action in (0x0C400201, 0x04000440): break
                    cs_v = ctypes.c_uint8.from_address(s.base + cs_addr).value
                    h_v = ctypes.c_uint32.from_address(s.base + h_off).value
                    x91 = ctypes.c_float.from_address(s.base + a91 + 0xA0).value
                    z91 = ctypes.c_float.from_address(s.base + a91 + 0xA8).value
                    if cs_v == 0x04 and h_v == 0 and s.pos[1] >= -4800.0 and math.hypot(x91 - s.pos[0], z91 - s.pos[2]) < 450.0:
                        print(f"  >>> SAFELY DROPPED S6 ({mode_d}) @ ({x91:.1f},{z91:.1f}) Mario @ {tuple(round(v,1) for v in s.pos)} (+{len(td)}f)!! <<<", flush=True)
                        dropped_sn = (td, jc.dump_mutable(jp_gen, g))
                        break
                if dropped_sn: break
            if dropped_sn: break
        assert dropped_sn is not None, "Could not drop S6 safely without touching it!"
        tail += dropped_sn[0]
        # Beam backflip into 100c (cs==0x44)!
        b2 = [(9999.0, dropped_sn[1], [], tuple(round(v, 1) for v in s.pos))]
        for step in range(25):
            nxt2 = {}
            for _, sn_b, ps_b, _ in b2:
                jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                ang0 = math.atan2(c100_pos[0] - s.pos[0], c100_pos[2] - s.pos[2])
                for rad in (ang0, ang0 + 0.8, ang0 - 0.8, ang0 + math.pi):
                    for mode in ("walk", "jump", "backflip"):
                        jc.restore_mutable(jp_gen, g, sn_b); s.refresh_base()
                        chunk = []; ok = True
                        for j in range(10):
                            ax = s.pos[0] + 1000 * math.sin(rad); az = s.pos[2] + 1000 * math.cos(rad)
                            if mode == "walk": p = steer(s, ax, az, 0, 127)
                            elif mode == "jump": p = steer(s, ax, az, 0x8000 if j < 8 else 0, 127)
                            else: p = GamePad(0x2000 if j < 2 else (0xA000 if j < 8 else 0), 0, 0)
                            g.step_game(p); chunk.append(p)
                            cs_v = ctypes.c_uint8.from_address(s.base + cs_addr).value
                            if s.level != 14 or s.pos[1] < -4900 or (s.stars >= 96 and cs_v != 0x44):
                                ok = False; break
                            if s.stars >= 96 and cs_v == 0x44:
                                gp_hit = (ps_b + chunk, jc.dump_mutable(jp_gen, g))
                                break
                        if gp_hit: break
                        if not ok: continue
                        d3 = math.sqrt((s.pos[0] - c100_pos[0]) ** 2 + ((s.pos[1] - c100_pos[1]) * 1.4) ** 2 + (s.pos[2] - c100_pos[2]) ** 2)
                        key = (int(s.pos[0] // 70), int(s.pos[1] // 70), int(s.pos[2] // 70))
                        if key not in nxt2 or d3 < nxt2[key][0]:
                            nxt2[key] = (d3, jc.dump_mutable(jp_gen, g), ps_b + chunk, tuple(round(v, 1) for v in s.pos))
                    if gp_hit: break
                if gp_hit: break
            if gp_hit: break
            b2 = sorted(nxt2.values(), key=lambda x: x[0])[:36]
    assert gp_hit is not None, "Could not grab 100c FIRST after dropping S6!"
    tail += gp_hit[0]
    jc.restore_mutable(jp_gen, g, gp_hit[1]); s.refresh_base()
    x91 = ctypes.c_float.from_address(s.base + a91 + 0xA0).value
    y91 = ctypes.c_float.from_address(s.base + a91 + 0xA4).value
    z91 = ctypes.c_float.from_address(s.base + a91 + 0xA8).value
    print(f"  >>> GRABBED 100c FIRST (96*, cs=0x44) @ rel={rel_cl+len(tail)}!! S6 DROPPED RIGHT AT ({x91:.1f}, {y91:.1f}, {z91:.1f})!! <<<", flush=True)
    # Close DIALOG_13!
    for k in range(160):
        p = GamePad(0x8000 if (s.dialog >= 0 and k % 2 == 0) else 0, 0, 0)
        g.step_game(p); tail.append(p)
        if s.dialog < 0 and s.action in (0x0C400201, 0x0C400202, 0x0C400203):
            break
    x91 = ctypes.c_float.from_address(s.base + a91 + 0xA0).value
    y91 = ctypes.c_float.from_address(s.base + a91 + 0xA4).value
    z91 = ctypes.c_float.from_address(s.base + a91 + 0xA8).value
    print(f"  Free after 100c @ rel={rel_cl+len(tail)}: Mario={tuple(round(v,1) for v in s.pos)} S6=({x91:.1f},{y91:.1f},{z91:.1f})", flush=True)
    # Walk/jump straight into S6 -> Save & Continue -> L6A2!
    for k in range(240):
        if s.stars < 97:
            p = steer(s, x91, z91, 0x8000 if (k % 10 in (2, 3, 4)) else 0, 127)
        else:
            p = GamePad(0x8000 if k % 2 == 0 else 0, 0, 0)
        g.step_game(p); tail.append(p)
        if s.stars == 97 and s.level == 6 and s.area == 2 and not s.in_save_menu():
            cs = ctypes.c_uint8.from_address(s.base + jc.JP["gSaveBuffer"] + 0x0C + 13).value
            def rng_step(x):
                if x == 0x560A: x = 0
                s0 = (x & 0xFF) << 8
                s0 ^= x
                x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
                s0 = ((s0 & 0xFF) << 1) ^ x
                s1 = (s0 >> 1) ^ 0xFF80
                if (s0 & 1) == 0:
                    x = 0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
                else:
                    x = s1 ^ 0x8180
                return x & 0xFFFF
            # Also advance to exact L6A2 act=0x1926 at=1 (matching @scout-1's V102 micro-dial alignment!)
            at1_pads = []
            at_off = jc.JP["gMarioStates"] + 0x1A
            for _ak in range(10):
                at_v = ctypes.c_uint16.from_address(s.base + at_off).value
                if s.action == 0x1926 and at_v == 1:
                    break
                g.step_game(GamePad(0, 0, 0)); at1_pads.append(GamePad(0, 0, 0))
            tot_course = rel_cl + len(tail)
            at1_course = tot_course + len(at1_pads)
            r = s.rng; dist = None
            for step in range(65114):
                if r == 0x953f: dist = step; break
                r = rng_step(r)
            print(f"\n**********************************************************************", flush=True)
            print(f"*** HISTORIC JP V101 @ 0x7316 COMPLETE WITH S6 BOB-OMB CLONE!! ***", flush=True)
            print(f"    course={tot_course}f (US=1427f, delta={tot_course-1427:+d}f!!) total={311+tot_course}f (US=1738f)", flush=True)
            print(f"    st={s.stars} cs_ttc=0x{cs:02x} exit_act=0x{s.action:x} at={ctypes.c_uint16.from_address(s.base+at_off).value} exit_rng=0x{s.rng:04x} dist_to_V102(0x953f)={dist} (mod4={dist%4 if dist is not None else None})", flush=True)
            print(f"**********************************************************************", flush=True)
            import json
            course_pads = [(p.button, p.stick_x, p.stick_y) for p in (list(us_pads[120349:120349+1074]) + ps_cl + tail + at1_pads)]
            pkg = {
                "visit": "V101", "course": "TTC:100c+S6", "l14a2_rng": "0x7316", "spd": 2,
                "course_frames_raw": tot_course, "course_frames_at1": at1_course,
                "us_course_frames": 1427, "delta_vs_us": tot_course - 1427,
                "exit_rng_at1": f"0x{s.rng:04x}", "exit_act": f"0x{s.action:x}",
                "dist_to_v102_0x953f": dist, "dist_mod4": (dist % 4) if dist is not None else None,
                "s6_bobomb_clone_rel": rel_cl, "course_pads": course_pads,
            }
            out_json = os.path.join(OUT_DIR, "v101_random2_0x7316_package.json")
            json.dump(pkg, open(out_json, "w"))
            print(f">>> SAVED {out_json} ({len(course_pads)} course frames to L6A2 at=1) <<<", flush=True)
            break


if __name__ == "__main__":
    main()
