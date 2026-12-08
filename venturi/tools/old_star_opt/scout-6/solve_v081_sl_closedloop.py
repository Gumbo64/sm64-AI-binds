#!/usr/bin/env python3
"""Solve V081 SL:100c+S5 from chain/v080.m64 via Closed-Loop d=800.0u Moneybag Dupe!
Discovery:
  At u=101560 (dp=0.000u exact on JP!), Moneybag slot 100 oscillates between:
    - act=2 (MOVE_AROUND) when dist(mario, mb) < 800.0
    - act=3 (DISAPPEAR -> spawns a new bhvMoneybagHidden clone!) when dist(mario, mb) >= 800.0
  By tracking the live Moneybag's exact (ox, oz) on every frame and picking the shell stick angle that
  crosses d=800.0u on EVERY alternating frame, we deterministically spawn 30+ Moneybag clones (150+ coins!)
  right at u=101620, then pop & sweep 94..100+ coins, grab the last 3 Red Coins + 100c + S5 -> L6A2!
"""
import ctypes
import math
import random
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"
OUT_RUNS = ROOT / "runs/old_star_opt/scout-6"
OUT_RUNS.mkdir(parents=True, exist_ok=True)

SHELL_ACTS = (0x20810446, 0x20810447, 0x0281089A, 0x02810899, 0x20810448)
RED_BHV = 0x007F8A90


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def get_mb_state(sj, slot):
    oa = sj.A["gObjectPool"] + slot * 0x260
    alive = bool(jc.read_u16(sj.base, oa + 0x74) & 1)
    ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
    oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
    oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
    act = jc.read_u32(sj.base, oa + 0x14C)
    d = math.dist(sj.pos, (ox, oy, oz))
    return alive, (ox, oy, oz), act, d


def count_hid_and_mb(sj):
    pool = sj.A["gObjectPool"]
    mb = hid = coins = 0
    for i in range(240):
        oa = pool + i * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        it = jc.read_u32(sj.base, oa + 0x130)
        if it == 0x8000: mb += 1
        elif it == 0x8: hid += 1
        elif it == 0x10: coins += 1
    return mb, hid, coins


def scan_targets(sj):
    pool = sj.A["gObjectPool"]
    mx, my, mz = sj.pos
    reds, coins, stars, hids, mbs = [], [], [], [], []
    for i in range(240):
        oa = pool + i * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        bhv = jc.read_u32(sj.base, oa + 0x20C)
        it = jc.read_u32(sj.base, oa + 0x130)
        ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
        oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
        oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
        d = math.dist((mx, my, mz), (ox, oy, oz))
        if bhv == RED_BHV: reds.append((d, (ox, oy, oz), i))
        elif it == 0x10 and d < 2200.0: coins.append((d, (ox, oy, oz), i))
        elif it == 0x1000: stars.append((d, (ox, oy, oz), i))
        elif it == 0x8 and d < 2000.0: hids.append((d, (ox, oy, oz), i))
        elif it == 0x8000 and d < 2000.0: mbs.append((d, (ox, oy, oz), i))
    for lst in (reds, coins, stars, hids, mbs):
        lst.sort(key=lambda t: t[0])
    return reds, coins, stars, hids, mbs


def main():
    _, up = jc.load_m64(jc.US_M64)
    hdr80, v80 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v080.m64"))
    _, ckpt = jc.load_m64(str(OUT_TOOLS / "v081_ckpt_101655.m64"))
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    gj = jg.create_game()
    sj = jc.FastState(gj, jc.JP)

    # Replay exact 0.000u prefix up to u=101560!
    j_1560 = len(ckpt) - (101655 - 101560)
    prefix_pads = list(ckpt[:j_1560])
    for p in prefix_pads:
        gj.step_game(p)
    alive, mbp, mba, mbd = get_mb_state(sj, 100)
    mb, hid, _ = count_hid_and_mb(sj)
    print(f"At u=101560 (len={len(prefix_pads)}): c={sj.coins} mb={mb} hid={hid} mb100=({alive}, act={mba}, d={mbd:.1f}, pos={tuple(round(v) for v in mbp)})", flush=True)

    # Phase 1: Closed-loop d=800.0u Moneybag clone generator using 2-frame Beam Search!
    # Crosses d=800.0u every 2 frames (act=2 <-> act=3, NEVER act=4!) -> spawns +1 hid clone every 2 frames -> hid >= 34!
    snap_1560 = jc.dump_mutable(jg, gj)
    beam1 = [(0.0, snap_1560, [])]
    best_p1 = None
    for step in range(48):  # 48 * 2 = 96 frames max
        cands = []; seen_g = set()
        for _, sn, pa in beam1:
            jc.restore_mutable(jg, gj, sn)
            al0, mbp0, mba0, mbd0 = get_mb_state(sj, 100)
            _, hid0, _ = count_hid_and_mb(sj)
            yaw_rad = (sj.yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
            # Test 15 stick angles around current yaw + tangent to mb100!
            ang_to_mb = math.atan2(mbp0[0] - sj.pos[0], mbp0[2] - sj.pos[2])
            ang_tan_ccw = ang_to_mb + math.pi / 2.0
            test_angs = [ang_tan_ccw + d for d in (-0.75, -0.50, -0.32, -0.18, -0.08, 0.0, 0.08, 0.18, 0.32, 0.50, 0.75)]
            test_angs += [yaw_rad - 0.6, yaw_rad, yaw_rad + 0.6]
            for ang in test_angs:
                jc.restore_mutable(jg, gj, sn)
                ps2 = []
                dead = False
                for sub in range(2):
                    sx, sy = stick_for_angle(sj, ang, 127.0)
                    p = GamePad(0, sx, sy)
                    gj.step_game(p); ps2.append(p)
                    al2, mbp2, mba2, mbd2 = get_mb_state(sj, 100)
                    if sj.action not in SHELL_ACTS or not al2 or mba2 == 4:
                        dead = True; break
                if dead:
                    continue
                _, hid2, _ = count_hid_and_mb(sj)
                if hid2 >= 34:
                    print(f"  [DUPED!] step={step+1} (+{(step+1)*2}f) hid={hid2} pos={tuple(round(v,1) for v in sj.pos)}", flush=True)
                    best_p1 = (hid2, jc.dump_mutable(jg, gj), pa + ps2)
                    break
                sc = -5000.0 * hid2 + abs(mbd2 - 799.5) + (15.0 if mba2 == 3 else 0.0)
                gkey = (hid2, mba2, int(mbd2 // 4.0), (sj.yaw >> 11) & 31)
                cands.append((sc, gkey, jc.dump_mutable(jg, gj), pa + ps2))
            if best_p1 is not None:
                break
        if best_p1 is not None:
            break
        cands.sort(key=lambda t: t[0])
        beam1 = []
        for sc, gk, sn, pa in cands:
            if gk in seen_g: continue
            seen_g.add(gk); beam1.append((sc, sn, pa))
            if len(beam1) >= 24: break
        if not beam1:
            print(f"  [Clone] DEAD at step={step+1}!", flush=True)
            break
        if (step + 1) % 5 == 0:
            jc.restore_mutable(jg, gj, beam1[0][1])
            mb, hid, _ = count_hid_and_mb(sj)
            _, _, mba, mbd = get_mb_state(sj, 100)
            print(f"  [Clone step={step+1:2d} (+{(step+1)*2:2d}f)] hid={hid:2d} mb={mb:2d} mb100_act={mba} d={mbd:.1f}u pos=({sj.pos[0]:.0f},{sj.pos[2]:.0f})", flush=True)

    if best_p1 is not None:
        _, snap_p1, dupe_pads = best_p1
    else:
        snap_p1, dupe_pads = beam1[0][1], beam1[0][2]
    jc.restore_mutable(jg, gj, snap_p1)
    mb, hid, _ = count_hid_and_mb(sj)
    print(f"After Phase 1 (+{len(dupe_pads)}f): hid={hid} mb={mb} c={sj.coins} pos={tuple(round(v,1) for v in sj.pos)}", flush=True)

    # Phase 2: Dive into the clone pile & sweep 100 coins (or >=94c while keeping all 3 reds)!
    # Use fast Shell Beam Search!
    def run_shell_macro(kind, n_f=5, tgt_p=None):
        pads = []
        for k in range(n_f):
            yaw_rad = (sj.yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
            btn = 0; ang = yaw_rad
            if kind == "to_tgt" and tgt_p is not None:
                ang = math.atan2(tgt_p[0] - sj.pos[0], tgt_p[2] - sj.pos[2])
            elif kind == "to_tgt_jump" and tgt_p is not None:
                ang = math.atan2(tgt_p[0] - sj.pos[0], tgt_p[2] - sj.pos[2])
                if k < 2: btn = 0x8000
            elif kind == "left_hard": ang = yaw_rad + 1.5
            elif kind == "left_soft": ang = yaw_rad + 0.7
            elif kind == "right_hard": ang = yaw_rad - 1.5
            elif kind == "right_soft": ang = yaw_rad - 0.7
            elif kind == "straight": pass
            elif kind == "reverse": ang = yaw_rad + math.pi
            elif kind == "jump":
                if k < 2: btn = 0x8000
            sx, sy = stick_for_angle(sj, ang, 127.0)
            p = GamePad(btn, sx, sy)
            gj.step_game(p); pads.append(p)
        return pads

    macros_p2 = ["to_tgt", "to_tgt_jump", "left_hard", "left_soft", "right_hard", "right_soft", "straight", "reverse", "jump"]
    beam = [(0.0, snap_p1, [])]
    snap_p2 = None; pads_p2 = None
    for step in range(45):
        cands = []; seen_g = set()
        for _, sn, pa in beam:
            jc.restore_mutable(jg, gj, sn)
            reds, coins, stars, hids, mbs = scan_targets(sj)
            # Pick target: nearest hid if hid>5, else nearest mb, else nearest coin
            tgt = hids[0][1] if len(hids) > 5 else (mbs[0][1] if (mbs and len(coins) < 40) else (coins[0][1] if coins else (-2400.0, 1170.0, -4100.0)))
            for mk in macros_p2:
                jc.restore_mutable(jg, gj, sn)
                ps = run_shell_macro(mk, n_f=5, tgt_p=tgt)
                if sj.level != 10 or sj.area != 1 or sj.action not in SHELL_ACTS:
                    continue
                if sj.coins >= 100:
                    print(f"  [P2_SWEEP] HIT 100c at step={step+1} (+{(step+1)*5}f)! c={sj.coins} st={sj.stars}", flush=True)
                    snap_p2 = jc.dump_mutable(jg, gj); pads_p2 = pa + ps
                    break
                r2, c2, s2, h2, m2 = scan_targets(sj)
                d_t = c2[0][0] if c2 else (m2[0][0] if m2 else 500.0)
                sc = -4000.0 * sj.coins - 60.0 * len(c2) + 0.5 * d_t
                gkey = (sj.coins, int(sj.pos[0] // 220), int(sj.pos[2] // 220), (sj.yaw >> 13) & 7)
                cands.append((sc, gkey, jc.dump_mutable(jg, gj), pa + ps))
            if snap_p2 is not None:
                break
        if snap_p2 is not None:
            break
        cands.sort(key=lambda t: t[0])
        beam = []
        for sc, gk, sn, pa in cands:
            if gk in seen_g: continue
            seen_g.add(gk); beam.append((sc, sn, pa))
            if len(beam) >= 28: break
        if not beam: break
        if (step + 1) % 5 == 0:
            jc.restore_mutable(jg, gj, beam[0][1])
            _, c2, _, h2, m2 = scan_targets(sj)
            print(f"  [P2_SWEEP] step={step+1:2d} (+{(step+1)*5:3d}f) c={sj.coins:3d} coins_obj={len(c2):2d} mb={len(m2):2d} hid={len(h2):2d} pos=({sj.pos[0]:.0f},{sj.pos[2]:.0f})", flush=True)

    assert snap_p2 is not None, "Failed to hit 100c!"

    # Grab 100c star (81* sl=0x40) right where it spawned!
    jc.restore_mutable(jg, gj, snap_p2)
    pads_100s = []
    if sj.stars == 80:
        beam = [(0.0, snap_p2, [])]
        got_100s = None
        for step in range(25):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                jc.restore_mutable(jg, gj, sn)
                _, _, stars, _, _ = scan_targets(sj)
                tgt = stars[0][1] if stars else (sj.pos[0], sj.pos[1] + 200.0, sj.pos[2])
                for mk in ("to_tgt", "to_tgt_jump", "left_soft", "right_soft", "reverse", "jump"):
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_shell_macro(mk, n_f=5, tgt_p=tgt)
                    if sj.level != 10 or sj.area != 1: continue
                    if sj.stars >= 81 and (sj.course_stars[9] & 0x40):
                        got_100s = (jc.dump_mutable(jg, gj), pa + ps)
                        break
                    _, _, s2, _, _ = scan_targets(sj)
                    d_s = s2[0][0] if s2 else 1000.0
                    gkey = (int(sj.pos[0] // 120), int(sj.pos[1] // 120), int(sj.pos[2] // 120))
                    cands.append((d_s, gkey, jc.dump_mutable(jg, gj), pa + ps))
                if got_100s: break
            if got_100s: break
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= 20: break
        assert got_100s is not None
        snap_p2, pads_100s = got_100s
        print(f"  [100c STAR GRABBED!] +{len(pads_100s)}f", flush=True)

    # Wait out 100c no-exit star dance!
    jc.restore_mutable(jg, gj, snap_p2)
    pads_dance = []
    for _ in range(95):
        if sj.action not in (0x1307, 0x1302, 0x1303):
            break
        p = GamePad(0, 0, 0); gj.step_game(p); pads_dance.append(p)
    snap_after100 = jc.dump_mutable(jg, gj)
    reds, _, _, _, _ = scan_targets(sj)
    print(f"After 100c dance (+{len(pads_dance)}f): c={sj.coins} st={sj.stars} sl={sj.course_stars[9]:#04x} act={sj.action:#x} reds_left={len(reds)} {[tuple(round(x) for x in r[1]) for r in reds]}", flush=True)

    # Save 100c+81* checkpoint!
    all_pads = prefix_pads + dupe_pads + pads_p2 + pads_100s + pads_dance
    jc.save_m64(str(OUT_TOOLS / "v081_100c_81s_ckpt.m64"), hdr80, all_pads)
    print(f"Saved v081_100c_81s_ckpt.m64! len={len(all_pads)} (+{len(all_pads)-len(v80)}f into V081!)", flush=True)

    # Phase 3: Grab remaining Red Coins + S5 (82* sl=0x50) via general Mario/Shell Beam Search!
    def run_mario_macro(tgt, kind, n_f=8):
        pads = []
        for k in range(n_f):
            ang = math.atan2(tgt[0] - sj.pos[0], tgt[2] - sj.pos[2])
            btn = 0
            if kind == "run": pass
            elif kind == "run_l40": ang += 0.7
            elif kind == "run_r40": ang -= 0.7
            elif kind == "run_l85": ang += 1.48
            elif kind == "run_r85": ang -= 1.48
            elif kind == "jump":
                if k < 4: btn = 0x8000
            elif kind == "jump_l45":
                ang += 0.78
                if k < 4: btn = 0x8000
            elif kind == "jump_r45":
                ang -= 0.78
                if k < 4: btn = 0x8000
            elif kind == "longjump":
                if k == 0: btn = 0x2000
                elif k in (1, 2): btn = 0xA000
            elif kind == "dive":
                if k == 0: btn = 0x4000
                elif k == 4: btn = 0x8000
            elif kind == "sideflip":
                if k < 2: ang += math.pi
                elif k < 6: btn = 0x8000
            sx, sy = stick_for_angle(sj, ang, 127.0)
            p = GamePad(btn, sx, sy)
            gj.step_game(p); pads.append(p)
        return pads

    macros_p3 = ["run", "run_l40", "run_r40", "run_l85", "run_r85", "jump", "jump_l45", "jump_r45", "longjump", "dive", "sideflip"]
    # Wait: if Mario is still on shell, keep shell or jump off!
    snap_cur = snap_after100
    while True:
        jc.restore_mutable(jg, gj, snap_cur)
        reds, _, stars, _, _ = scan_targets(sj)
        if not reds:
            break
        n_before = len(reds)
        tgt_rc = reds[0][1]
        print(f"  [P3_RED] Targeting red coin {tgt_rc} ({n_before} left)...", flush=True)
        beam = [(0.0, snap_cur, [])]
        got_r = None
        for step in range(45):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                for mk in macros_p3:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_mario_macro(tgt_rc, mk, n_f=8)
                    if sj.level != 10 or sj.area != 1: continue
                    r2, _, _, _, _ = scan_targets(sj)
                    if len(r2) < n_before:
                        got_r = (jc.dump_mutable(jg, gj), pa + ps)
                        print(f"    Collected red coin! {n_before}->{len(r2)} (+{(step+1)*8}f)", flush=True)
                        break
                    d_r = math.sqrt((sj.pos[0]-tgt_rc[0])**2 + 1.5*(sj.pos[1]-tgt_rc[1])**2 + (sj.pos[2]-tgt_rc[2])**2)
                    gkey = (int(sj.pos[0]//180), int(sj.pos[1]//160), int(sj.pos[2]//180))
                    cands.append((d_r, gkey, jc.dump_mutable(jg, gj), pa + ps))
                if got_r: break
            if got_r: break
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= 24: break
            if not beam: break
        assert got_r is not None, f"Failed to reach red coin {tgt_rc}"
        snap_cur, ps_r = got_r
        all_pads.extend(ps_r)

    # Wait out S5 8-red-coin star spawn cutscene!
    jc.restore_mutable(jg, gj, snap_cur)
    pos0 = sj.pos
    for _ in range(130):
        p = GamePad(0, 0, 0); gj.step_game(p); all_pads.append(p)
        if abs(sj.pos[0] - pos0[0]) > 0.1 or abs(sj.pos[1] - pos0[1]) > 0.1:
            break
    snap_cur = jc.dump_mutable(jg, gj)
    _, _, stars, _, _ = scan_targets(sj)
    print(f"  [P3_S5] Stars in SL: {[(round(s[0]), tuple(round(x) for x in s[1])) for s in stars]}", flush=True)
    # Grab S5 (sl == 0x50, stars == 82)!
    s5_pos = stars[0][1]
    beam = [(0.0, snap_cur, [])]
    got_s5 = None
    for step in range(45):
        cands = []; seen_g = set()
        for _, sn, pa in beam:
            for mk in macros_p3:
                jc.restore_mutable(jg, gj, sn)
                ps = run_mario_macro(s5_pos, mk, n_f=8)
                if sj.level != 10 or sj.area != 1: continue
                if sj.stars == 82 and sj.course_stars[9] == 0x50:
                    got_s5 = (jc.dump_mutable(jg, gj), pa + ps)
                    print(f"  [P3_S5 GRABBED!] (+{(step+1)*8}f) st={sj.stars} sl={sj.course_stars[9]:#04x}", flush=True)
                    break
                d_s = math.sqrt((sj.pos[0]-s5_pos[0])**2 + 1.8*(sj.pos[1]-s5_pos[1])**2 + (sj.pos[2]-s5_pos[2])**2)
                gkey = (int(sj.pos[0]//160), int(sj.pos[1]//150), int(sj.pos[2]//160))
                cands.append((d_s, gkey, jc.dump_mutable(jg, gj), pa + ps))
            if got_s5: break
        if got_s5: break
        cands.sort(key=lambda t: t[0])
        beam = []
        for sc, gk, sn, pa in cands:
            if gk in seen_g: continue
            seen_g.add(gk); beam.append((sc, sn, pa))
            if len(beam) >= 24: break
        if not beam: break
    assert got_s5 is not None
    snap_cur, ps_s5 = got_s5
    all_pads.extend(ps_s5)

    # Save Menu exit to L6A2 act=0x1926!
    jc.restore_mutable(jg, gj, snap_cur)
    for k in range(450):
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926:
            break
    assert sj.level == 6 and sj.area == 2 and sj.stars == 82 and sj.course_stars[9] == 0x50

    out_path = OUT_RUNS / "v081_sl_100c_s5_opt.m64"
    jc.save_m64(str(out_path), hdr80, all_pads)

    # Full Frame-0 continuous JP verification!
    gv = jg.create_game(); sv = jc.FastState(gv, jc.JP)
    mc = 0
    for i, p in enumerate(all_pads):
        gv.step_game(p)
        if i >= len(v80) and sv.coins > mc: mc = sv.coins
    pref_ok = all(all_pads[i].button == v80[i].button and all_pads[i].stick_x == v80[i].stick_x and all_pads[i].stick_y == v80[i].stick_y for i in range(len(v80)))
    hdr_crc = struct.unpack_from("<I", out_path.read_bytes(), 0xE4)[0]
    hdr_cc = struct.unpack_from("<H", out_path.read_bytes(), 0xE8)[0]
    dur = len(all_pads) - len(v80)
    print("============================================================", flush=True)
    print(f"*** FRAME-0 VERIFIED: {out_path.name} ***", flush=True)
    print(f"  len={len(all_pads)} dur={dur}f vs US 1755f -> DELTA = {dur-1755:+d}f!! pref({len(v80)})={pref_ok}", flush=True)
    print(f"  hdr=({hdr_crc:#010x},{hdr_cc:#06x}) max_c={mc} exit: lv={sv.level}.{sv.area} st={sv.stars} sl={sv.course_stars[9]:#04x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
    print("============================================================", flush=True)
    assert pref_ok and sv.level == 6 and sv.area == 2 and sv.stars == 82 and sv.course_stars[9] == 0x50 and mc >= 100


if __name__ == "__main__":
    main()
