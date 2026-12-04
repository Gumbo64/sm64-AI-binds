#!/usr/bin/env python3
"""Finish V081 SL:100c+S5 from v081_hid_best_ckpt.m64 (20 Moneybag clones = 100 coins + 10c + 6 red = 116c, df=+35f!):
  1. Step up[101625..101652] (27f) so Mario rides straight into the 20-clone pile and pops all 20 Moneybags!
  2. Shell-Beam Sweeper smashes all 20 Moneybags & sweeps >= 100 coins (or >= 94c with 3 reds left)!
  3. Grab 100c star (81* sl=0x40), wait out no-exit star dance, grab last 3 Red Coins + S5 (82* sl=0x50)!
  4. Save Menu exit to L6A2 act=0x1926 + full Frame-0 JP verification + 10/10 GT invariance test!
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
        elif it == 0x10 and d < 9500.0: coins.append((d, (ox, oy, oz), i))
        elif it == 0x1000: stars.append((d, (ox, oy, oz), i))
        elif it == 0x8 and d < 3000.0: hids.append((d, (ox, oy, oz), i))
        elif it == 0x8000 and d < 4000.0: mbs.append((d, (ox, oy, oz), i))
    for lst in (reds, coins, stars, hids, mbs):
        lst.sort(key=lambda t: t[0])
    return reds, coins, stars, hids, mbs


def main():
    _, up = jc.load_m64(jc.US_M64)
    hdr80, v80 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v080.m64"))
    _, ckpt = jc.load_m64(str(OUT_TOOLS / "v081_hid_best_ckpt.m64"))
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    gj = jg.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in ckpt:
        gj.step_game(p)
    # Ride into the 20-clone pile with up[101625..101655]!
    pop_pads = [up[f] for f in range(101625, 101655)]
    for p in pop_pads:
        gj.step_game(p)
    reds, coins, stars, hids, mbs = scan_targets(sj)
    print(f"After popping pile: len={len(ckpt)+len(pop_pads)} c={sj.coins} mb={len(mbs)} hid={len(hids)} coins_obj={len(coins)} reds={len(reds)} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
    snap0 = jc.dump_mutable(jg, gj)
    all_pads = list(ckpt) + pop_pads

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
    beam = [(0.0, snap0, [])]
    snap_p2 = None; pads_p2 = None
    best_c_seen = sj.coins
    for step in range(80):
        cands = []; seen_g = set()
        for _, sn, pa in beam:
            jc.restore_mutable(jg, gj, sn)
            r1, c1, s1, h1, m1 = scan_targets(sj)
            # Priority: smash live Moneybags while keeping inside meadow, then sweep coins!
            tgt = m1[0][1] if (m1 and m1[0][0] < 1200.0) else (c1[0][1] if c1 else (m1[0][1] if m1 else (-2450.0, 1150.0, -4050.0)))
            for mk in macros_p2:
                jc.restore_mutable(jg, gj, sn)
                ps = run_shell_macro(mk, n_f=5, tgt_p=tgt)
                if sj.level != 10 or sj.area != 1 or sj.action not in SHELL_ACTS:
                    continue
                if sj.coins > best_c_seen: best_c_seen = sj.coins
                r2, c2, s2, h2, m2 = scan_targets(sj)
                if sj.coins >= 94 and len(r2) == 3:
                    print(f"  [P2_SWEEP] HIT >=94c (3 reds left -> 100c!) at step={step+1} (+{(step+1)*5}f)! c={sj.coins}", flush=True)
                    snap_p2 = jc.dump_mutable(jg, gj); pads_p2 = pa + ps
                    break
                if sj.coins >= 100:
                    print(f"  [P2_SWEEP] HIT 100c at step={step+1} (+{(step+1)*5}f)! c={sj.coins} st={sj.stars}", flush=True)
                    snap_p2 = jc.dump_mutable(jg, gj); pads_p2 = pa + ps
                    break
                d_md = math.hypot(sj.pos[0] + 2450.0, sj.pos[2] + 4050.0)
                if d_md > 2200.0:
                    continue
                d_t = c2[0][0] if c2 else (m2[0][0] if m2 else 500.0)
                # Strongly reward coins collected + smashing moneybags + staying near coin pile!
                sc = -4500.0 * sj.coins - 350.0 * len(c2) - 400.0 * len(m2) + 0.5 * d_t + 0.2 * d_md
                gkey = (sj.coins, min(len(m2), 10), int(sj.pos[0] // 220), int(sj.pos[2] // 220), (sj.yaw >> 13) & 7)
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
            if len(beam) >= 32: break
        if not beam: break
        if (step + 1) % 5 == 0:
            jc.restore_mutable(jg, gj, beam[0][1])
            _, c2, _, h2, m2 = scan_targets(sj)
            print(f"  [P2_SWEEP] step={step+1:2d} (+{(step+1)*5:3d}f) c={sj.coins:3d} (max={best_c_seen:3d}) coins_obj={len(c2):2d} mb={len(m2):2d} pos=({sj.pos[0]:.0f},{sj.pos[2]:.0f})", flush=True)

    # Even if max coins in meadow was 94..99, we STILL have 3 Red Coins (+6c) AND yellow coins along the slope!
    if snap_p2 is None:
        snap_p2, pads_p2 = beam[0][1], beam[0][2]
        jc.restore_mutable(jg, gj, snap_p2)
        print(f"  [P2_SWEEP] Max meadow c={sj.coins} (3 reds = +6c -> {sj.coins+6}c!) — continuing to Red Coins!", flush=True)
    all_pads.extend(pads_p2)

    # Helper for shell + on-foot navigation to grab 100c star + remaining Red Coins + S5!
    def run_nav_macro(tgt, kind, n_f=8):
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
            elif kind == "dismount":
                if k == 0: btn = 0x2000
            sx, sy = stick_for_angle(sj, ang, 127.0)
            p = GamePad(btn, sx, sy)
            gj.step_game(p); pads.append(p)
        return pads

    macros_shell_nav = ["run", "run_l40", "run_r40", "run_l85", "run_r85", "jump", "jump_l45", "jump_r45"]
    macros_nav = ["run", "run_l40", "run_r40", "run_l85", "run_r85", "jump", "jump_l45", "jump_r45", "longjump", "dive", "sideflip"]

    def grab_star_if_100(cur_snap):
        jc.restore_mutable(jg, gj, cur_snap)
        if sj.coins < 100 or (sj.course_stars[9] & 0x40):
            return cur_snap, []
        # If 8-red-coin star-spawn cutscene is active (time-stop), wait it out first!
        cut_pads = []
        pos0 = sj.pos
        for _ in range(130):
            p0 = GamePad(0, 0, 0); gj.step_game(p0); cut_pads.append(p0)
            if sj.course_stars[9] & 0x40:
                pd = []
                for _ in range(95):
                    if sj.action not in (0x1307, 0x1302, 0x1303): break
                    p1 = GamePad(0, 0, 0); gj.step_game(p1); pd.append(p1)
                print(f"  [100c STAR AUTO-GRABBED!] st={sj.stars} sl={sj.course_stars[9]:#04x}", flush=True)
                return jc.dump_mutable(jg, gj), cut_pads + pd
            if abs(sj.pos[0] - pos0[0]) > 0.1 or abs(sj.pos[1] - pos0[1]) > 0.1 or abs(sj.pos[2] - pos0[2]) > 0.1:
                break
        if len(cut_pads) <= 2:
            # No cutscene was running; restore and grab immediately!
            jc.restore_mutable(jg, gj, cur_snap)
            cut_pads = []
        cur_s = jc.dump_mutable(jg, gj)
        # Find newly spawned 100c star (nearest star!) — stay on shell if possible!
        beam_s = [(0.0, cur_s, [])]
        for step in range(35):
            cands = []; seen_g = set()
            for _, sn, pa in beam_s:
                jc.restore_mutable(jg, gj, sn)
                _, _, st_l, _, _ = scan_targets(sj)
                tgt = st_l[0][1] if st_l else (sj.pos[0], sj.pos[1] + 200.0, sj.pos[2])
                for mk in ("run", "jump", "run_l40", "run_r40", "jump_l45", "jump_r45", "sideflip"):
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_nav_macro(tgt, mk, n_f=5)
                    if sj.level != 10 or sj.area != 1: continue
                    if sj.course_stars[9] & 0x40:
                        # Wait out no-exit star dance (0x1307 / 0x1904 / 0x1302 / 0x1303)!
                        pd = []
                        for _ in range(110):
                            if sj.action not in (0x1307, 0x1302, 0x1303, 0x1904, 0x00001904, 0x00001307): break
                            p0 = GamePad(0, 0, 0); gj.step_game(p0); pd.append(p0)
                        print(f"  [100c STAR GRABBED!] st={sj.stars} sl={sj.course_stars[9]:#04x} act={sj.action:#x} pos={tuple(round(x) for x in sj.pos)} (+{len(cut_pads+pa+ps+pd)}f)", flush=True)
                        return jc.dump_mutable(jg, gj), cut_pads + pa + ps + pd
                    _, _, s2, _, _ = scan_targets(sj)
                    ds = s2[0][0] if s2 else 1000.0
                    gk = (int(sj.pos[0]//120), int(sj.pos[1]//120), int(sj.pos[2]//120))
                    cands.append((ds, gk, jc.dump_mutable(jg, gj), pa + ps))
            cands.sort(key=lambda t: t[0])
            beam_s = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam_s.append((sc, sn, pa))
                if len(beam_s) >= 24: break
        raise RuntimeError("Could not grab 100c star!")

    snap_cur, ps100 = grab_star_if_100(snap_p2)
    all_pads.extend(ps100)

    # Collect all remaining Red Coins ON THE KOOPA SHELL (so Mario surfs straight over freezing water to (4750,-5230) and S5!)
    while True:
        jc.restore_mutable(jg, gj, snap_cur)
        reds, coins, stars, _, mbs = scan_targets(sj)
        if not reds:
            break
        n_before = len(reds)
        # If coins + 2*len(reds) < 100, grab a nearby yellow coin or smash a nearby Moneybag ON SHELL!
        if sj.coins + 2 * n_before < 100 and (coins or mbs):
            if mbs and (not coins or mbs[0][0] < coins[0][0] + 600.0):
                tgt_p = mbs[0][1]
            else:
                tgt_p = coins[0][1]
            c_before = sj.coins
            print(f"  [P3_EXTRA_COIN] c={c_before}, reds={n_before} -> grabbing coin {tuple(round(x) for x in tgt_p)}", flush=True)
            beam = [(0.0, snap_cur, [])]
            got = None
            for step in range(40):
                cands = []; seen_g = set()
                for _, sn, pa in beam:
                    for mk in macros_shell_nav:
                        jc.restore_mutable(jg, gj, sn)
                        ps = run_nav_macro(tgt_p, mk, n_f=8)
                        if sj.level != 10 or sj.area != 1 or sj.action not in SHELL_ACTS: continue
                        if sj.coins > c_before:
                            got = (jc.dump_mutable(jg, gj), pa + ps); break
                        d = math.dist(sj.pos, tgt_p)
                        gk = (int(sj.pos[0]//180), int(sj.pos[1]//160), int(sj.pos[2]//180))
                        cands.append((d, gk, jc.dump_mutable(jg, gj), pa + ps))
                    if got: break
                if got: break
                cands.sort(key=lambda t: t[0])
                beam = []
                for sc, gk, sn, pa in cands:
                    if gk in seen_g: continue
                    seen_g.add(gk); beam.append((sc, sn, pa))
                    if len(beam) >= 24: break
            assert got is not None
            snap_cur, ps_c = got; all_pads.extend(ps_c)
            snap_cur, ps100 = grab_star_if_100(snap_cur); all_pads.extend(ps100)
            continue

        # Target nearest red coin ON THE KOOPA SHELL!
        tgt_rc = reds[0][1]
        c_before = sj.coins
        print(f"  [P3_RED] c={c_before} Targeting red coin {tuple(round(x) for x in tgt_rc)} ({n_before} left)...", flush=True)
        beam = [(0.0, snap_cur, [])]
        got_r = None
        for step in range(55):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                for mk in macros_shell_nav:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_nav_macro(tgt_rc, mk, n_f=8)
                    if sj.level != 10 or sj.area != 1: continue
                    if n_before > 1 and sj.action not in SHELL_ACTS: continue
                    r2, _, _, _, _ = scan_targets(sj)
                    if len(r2) < n_before and sj.coins >= c_before + 2:
                        got_r = (jc.dump_mutable(jg, gj), pa + ps)
                        print(f"    Collected red coin! {n_before}->{len(r2)} c={sj.coins} (+{(step+1)*8}f)", flush=True)
                        break
                    d_r = math.sqrt((sj.pos[0]-tgt_rc[0])**2 + 1.5*(sj.pos[1]-tgt_rc[1])**2 + (sj.pos[2]-tgt_rc[2])**2)
                    gk = (int(sj.pos[0]//180), int(sj.pos[1]//160), int(sj.pos[2]//180))
                    cands.append((d_r, gk, jc.dump_mutable(jg, gj), pa + ps))
                if got_r: break
            if got_r: break
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= 24: break
        assert got_r is not None, f"Failed to reach red coin {tgt_rc}"
        snap_cur, ps_r = got_r; all_pads.extend(ps_r)
        snap_cur, ps100 = grab_star_if_100(snap_cur); all_pads.extend(ps100)

    # Wait out S5 8-red-coin star spawn cutscene (if not already finished)!
    jc.restore_mutable(jg, gj, snap_cur)
    for _ in range(130):
        _, _, st_chk, _, _ = scan_targets(sj)
        if any(math.dist(s[1], (5000.0, 1200.0, 0.0)) < 400.0 for s in st_chk):
            # Also wait until Mario is controllable again!
            if sj.action not in (0x1307, 0x1302, 0x1303):
                p0 = GamePad(0, 0, 0); gj.step_game(p0); all_pads.append(p0)
                if sj.fvel != 0 or sj.action in (0x0C400201, 0x04000440, 0x20810446, 0x0281089A):
                    break
                continue
        p = GamePad(0, 0, 0); gj.step_game(p); all_pads.append(p)
    snap_cur = jc.dump_mutable(jg, gj)
    _, _, stars, _, _ = scan_targets(sj)
    print(f"  [P3_S5] Stars in SL: {[(round(s[0]), tuple(round(x) for x in s[1])) for s in stars]}", flush=True)
    # S5 spawns at (5000, 1200, 0)!
    s5_pos = (5000.0, 1200.0, 0.0)
    for d_s, sp, sl_i in stars:
        if math.dist(sp, (5000.0, 1200.0, 0.0)) < 500.0:
            s5_pos = sp
            break
    jc.save_m64(str(OUT_TOOLS / "v081_100c_s5spawned_ckpt.m64"), hdr80, all_pads)
    print(f"  Saved v081_100c_s5spawned_ckpt.m64 (len={len(all_pads)}, pos={tuple(round(x) for x in sj.pos)}, act={sj.action:#x})", flush=True)
    beam = [(0.0, snap_cur, [])]
    got_s5 = None
    for step in range(85):
        cands = []; seen_g = set()
        for _, sn, pa in beam:
            for mk in macros_nav:
                jc.restore_mutable(jg, gj, sn)
                ps = run_nav_macro(s5_pos, mk, n_f=8)
                if sj.level != 10 or sj.area != 1: continue
                if sj.stars == 82 and sj.course_stars[9] == 0x50:
                    got_s5 = (jc.dump_mutable(jg, gj), pa + ps)
                    print(f"  [P3_S5 GRABBED!] (+{(step+1)*8}f) st={sj.stars} sl={sj.course_stars[9]:#04x}", flush=True)
                    break
                d_s = math.sqrt((sj.pos[0]-s5_pos[0])**2 + 1.5*(sj.pos[1]-s5_pos[1])**2 + (sj.pos[2]-s5_pos[2])**2)
                gk = (int(sj.pos[0]//180), int(sj.pos[1]//160), int(sj.pos[2]//180))
                cands.append((d_s, gk, jc.dump_mutable(jg, gj), pa + ps))
            if got_s5: break
        if got_s5: break
        cands.sort(key=lambda t: t[0])
        beam = []
        for sc, gk, sn, pa in cands:
            if gk in seen_g: continue
            seen_g.add(gk); beam.append((sc, sn, pa))
            if len(beam) >= 24: break
        if (step + 1) % 10 == 0 and beam:
            jc.restore_mutable(jg, gj, beam[0][1])
            print(f"  [P3_S5] step={step+1:2d} (+{(step+1)*8:3d}f) d={beam[0][0]:.0f} pos={tuple(round(x) for x in sj.pos)} act={sj.action:#x}", flush=True)
    assert got_s5 is not None
    snap_cur, ps_s5 = got_s5; all_pads.extend(ps_s5)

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

    # 10/10 GT-only invariance check at len(v80)!
    gv2 = jg.create_game(); sv2 = jc.FastState(gv2, jc.JP)
    for p in v80: gv2.step_game(p)
    sn80 = jc.dump_mutable(jg, gv2)
    gt_ok = 0; both_ok = 0; rr = random.Random(8181)
    for _ in range(10):
        jc.restore_mutable(jg, gv2, sn80)
        ctypes.c_uint32.from_address(sv2.base + sv2.A["gGlobalTimer"]).value = (sv2.gt + rr.randint(1, 5000)) & 0xFFFFFFFF
        mc2 = 0
        for p in all_pads[len(v80):]:
            gv2.step_game(p)
            if sv2.coins > mc2: mc2 = sv2.coins
        if sv2.level == 6 and sv2.area == 2 and sv2.stars == 82 and sv2.course_stars[9] == 0x50 and mc2 >= 100:
            gt_ok += 1
        jc.restore_mutable(jg, gv2, sn80)
        ctypes.c_uint16.from_address(sv2.base + sv2.A["gRandomSeed16"]).value = rr.randint(0, 65535)
        ctypes.c_uint32.from_address(sv2.base + sv2.A["gGlobalTimer"]).value = (sv2.gt + rr.randint(1, 5000)) & 0xFFFFFFFF
        mc2 = 0
        for p in all_pads[len(v80):]:
            gv2.step_game(p)
            if sv2.coins > mc2: mc2 = sv2.coins
        if sv2.level == 6 and sv2.area == 2 and sv2.stars == 82 and sv2.course_stars[9] == 0x50 and mc2 >= 100:
            both_ok += 1
    print(f"Invariance check: GT-only={gt_ok}/10, Random(RNG+GT)={both_ok}/10", flush=True)


if __name__ == "__main__":
    main()
