#!/usr/bin/env python3
"""Finish V062 JRB:100c+S4 + verbatim V063 JRB:S2 (+0f!) from v062_c57_ckpt.m64 (c=57, exact chain/v061.m64 prefix!):
  Remaining 47 deterministic coins (zero RNG!):
    - s=1  (5060, -4420,  720): 6 underwater coins -> 63c
    - s=44 (  51,   960, 2744): 5 bay coins        -> 68c
    - s=3  (-1780, -650, 4200): 8 bay coins        -> 76c
    - s=43 ( 255,  1160, 7633): 5 surface coins    -> 81c
    - s=51/53/54 (3200..4220, 1536, 5700..6720): 15 platform coins -> 96c
    - 4 remaining Red Coins (s=19, 20, 25, 26): +8c -> 104c! (100c star + S4!)
  Then Save Menu -> L6A1 67* jrb=0x49 -> append verbatim LockstepSession V063 JRB:S2 (+0f!) -> 68* jrb=0x4b!
  Full Frame-0 continuous JP verification on both v062_jrb_100c_s4_opt.m64 and v063_jrb_s2_opt.m64!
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

RED_BHV = 0x007F8A90
CF_BHV = 0x007F5350


def clamp_s(v):
    return max(-127, min(127, int(round(v))))


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return clamp_s(mag * math.sin(rel)), clamp_s(-mag * math.cos(rel))


def is_water_act(act):
    return (act & 0x00002000) != 0 and (act & 0x000000C0) != 0x00000040


def scan_jrb(sj):
    pool = sj.A["gObjectPool"]
    mx, my, mz = sj.pos
    ycoins, rcoins, stars, cfs = [], [], [], []
    for i in range(240):
        oa = pool + i * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        bhv = jc.read_u32(sj.base, oa + 0x20C)
        it = jc.read_u32(sj.base, oa + 0x130)
        ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
        oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
        oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
        d = math.dist((mx, my, mz), (ox, oy, oz))
        if bhv == RED_BHV: rcoins.append((d, (ox, oy, oz), i))
        elif it == 0x10: ycoins.append((d, (ox, oy, oz), i))
        elif it == 0x1000: stars.append((d, (ox, oy, oz), i))
        elif bhv == CF_BHV:
            f4 = jc.read_u32(sj.base, oa + 0xF4)
            bp = jc.read_u32(sj.base, oa + 0x144)
            # 5-coin or 8-coin formation
            full_mask = 0xFF if (bp & 0x10) else 0x1F
            rem = bin(full_mask & (~f4 & full_mask)).count("1")
            if rem > 0:
                cfs.append((d, (ox, oy, oz), i, rem))
    for lst in (ycoins, rcoins, stars, cfs):
        lst.sort(key=lambda t: t[0])
    return ycoins, rcoins, stars, cfs


def run_macro(gj, sj, tgt, kind, n_f=8):
    pads = []
    tx, ty, tz = tgt
    for k in range(n_f):
        mx, my, mz = sj.pos
        dx, dy, dz = tx - mx, ty - my, tz - mz
        act = sj.action
        # Underwater swimming control!
        if (act & 0x00002000) != 0 and act not in (0x04000440, 0x04000470, 0x04000471):
            tgt_yaw = math.atan2(dx, dz)
            myaw = (sj.yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
            dyaw = math.atan2(math.sin(tgt_yaw - myaw), math.cos(tgt_yaw - myaw))
            # In SM64 swimming: sx < 0 turns +yaw (left), sx > 0 turns -yaw (right); sy > 0 dives (-y), sy < 0 rises (+y)
            sx = clamp_s(-dyaw * 160.0)
            sy = clamp_s(-dy * 0.45)
            btn = 0x8000 if (k in (0, 4)) else 0
            if kind == "swim_fast":
                btn = 0x8000 if (k in (0, 1, 4, 5)) else 0
            elif kind == "swim_up":
                sy = -127; btn = 0x8000 if (k in (0, 3, 6)) else 0
            elif kind == "swim_down":
                sy = 127; btn = 0x8000 if (k in (0, 3, 6)) else 0
            elif kind == "swim_left":
                sx = -127; btn = 0x8000 if (k in (0, 4)) else 0
            elif kind == "swim_right":
                sx = 127; btn = 0x8000 if (k in (0, 4)) else 0
            elif kind == "swim_jump_out":
                sy = -127; btn = 0x8000 if (k in (0, 1, 2, 3)) else 0
            p = GamePad(btn, sx, sy)
        else:
            ang = math.atan2(dx, dz)
            btn = 0
            if kind == "run" or kind == "swim_fast": pass
            elif kind == "run_l40" or kind == "swim_left": ang += 0.7
            elif kind == "run_r40" or kind == "swim_right": ang -= 0.7
            elif kind == "run_l85": ang += 1.48
            elif kind == "run_r85": ang -= 1.48
            elif kind == "jump" or kind == "swim_up" or kind == "swim_jump_out":
                if k < 4: btn = 0x8000
            elif kind == "jump_l45":
                ang += 0.78
                if k < 4: btn = 0x8000
            elif kind == "jump_r45":
                ang -= 0.78
                if k < 4: btn = 0x8000
            elif kind == "longjump" or kind == "swim_down":
                if k == 0: btn = 0x2000
                elif k in (1, 2): btn = 0xA000
            elif kind == "dive":
                if k == 0: btn = 0x4000
                elif k == 4: btn = 0x8000
            elif kind == "sideflip":
                if k < 2: ang += math.pi
                elif k < 6: btn = 0x8000
            elif kind == "wallkick":
                if k in (0, 2, 4, 6): btn = 0x8000
            elif kind == "backflip":
                if k == 0: btn = 0x2000
                elif k < 5: btn = 0xA000
                ang += math.pi
            sx, sy = stick_for_angle(sj, ang, 127.0)
            p = GamePad(btn, sx, sy)
        gj.step_game(p); pads.append(p)
    return pads


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr61, v61 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v061.m64"))
    bay_path = OUT_TOOLS / "v062_c57_bay_ckpt.m64"
    c81_path = OUT_TOOLS / "v062_c81_ckpt.m64"
    if c81_path.exists():
        _, ckpt = jc.load_m64(str(c81_path))
        start_stage = "c81"
    elif bay_path.exists():
        _, ckpt = jc.load_m64(str(bay_path))
        start_stage = "bay"
    else:
        _, ckpt = jc.load_m64(str(OUT_TOOLS / "v062_c57_ckpt.m64"))
        start_stage = "c57"

    # Find US V062 & V063 exact frames
    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(77400): gu.step_game(up[f])
    u62_0 = u62_1 = u63_1 = None
    for f in range(77400, 81300):
        gu.step_game(up[f])
        if u62_0 is None and su.level == 6 and su.area == 1 and su.action == 0x1926: u62_0 = f
        if u62_0 is not None and u62_1 is None and f > u62_0 + 1500 and su.level == 6 and su.area == 1 and su.action == 0x1926: u62_1 = f
        if u62_1 is not None and u63_1 is None and f > u62_1 + 500 and su.level == 6 and su.area == 1 and su.action == 0x1926: u63_1 = f; break
    print(f"US V062: {u62_0}..{u62_1} ({u62_1-u62_0}f), V063: {u62_1}..{u63_1} ({u63_1-u62_1}f)", flush=True)

    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in ckpt: gj.step_game(p)
    snap_cur = jc.dump_mutable(jg, gj)
    all_pads = list(ckpt)
    print(f"Start v062_c57_ckpt: len={len(ckpt)} c={sj.coins} st={sj.stars} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    macros_all = [
        "swim_fast", "swim_up", "swim_down", "swim_left", "swim_right", "swim_jump_out",
        "run", "run_l40", "run_r40", "run_l85", "run_r85", "jump", "jump_l45", "jump_r45", "longjump", "dive", "sideflip", "wallkick", "backflip",
    ]
    macros_swim = ["swim_fast", "swim_up", "swim_down", "swim_left", "swim_right", "swim_jump_out", "run", "run_l40", "run_r40", "jump", "longjump"]

    def grab_100c_star_if_ready(cur_snap):
        jc.restore_mutable(jg, gj, cur_snap)
        if sj.coins < 100 or (sj.course_stars[2] & 0x40):
            return cur_snap, []
        # Wait out any S4 spawn cutscene first if active
        cut_p = []
        pos0 = sj.pos
        for _ in range(130):
            p0 = GamePad(0, 0, 0); gj.step_game(p0); cut_p.append(p0)
            if sj.course_stars[2] & 0x40: break
            if math.dist(sj.pos, pos0) > 0.2: break
        if len(cut_p) <= 2:
            jc.restore_mutable(jg, gj, cur_snap); cut_p = []
        cur_s = jc.dump_mutable(jg, gj)
        if not (sj.course_stars[2] & 0x40):
            beam = [(0.0, cur_s, [])]
            got = None
            for step in range(30):
                cands = []; seen_g = set()
                for _, sn, pa in beam:
                    jc.restore_mutable(jg, gj, sn)
                    _, _, sts, _ = scan_jrb(sj)
                    # Nearest star not S5/S6 ((5000,-4800,2500), (1540,2160,2130))
                    c100 = [s for s in sts if math.dist(s[1], (5000.0,-4800.0,2500.0)) > 300 and math.dist(s[1], (1540.0,2160.0,2130.0)) > 300]
                    tgt = c100[0][1] if c100 else (sj.pos[0], sj.pos[1]+150.0, sj.pos[2])
                    for mk in ("swim_fast", "swim_up", "swim_down", "run", "jump", "sideflip"):
                        jc.restore_mutable(jg, gj, sn)
                        ps = run_macro(gj, sj, tgt, mk, n_f=5)
                        if sj.level != 12 or sj.area != 1: continue
                        if sj.course_stars[2] & 0x40:
                            got = (jc.dump_mutable(jg, gj), pa + ps); break
                        d = math.dist(sj.pos, tgt)
                        gk = (int(sj.pos[0]//120), int(sj.pos[1]//120), int(sj.pos[2]//120))
                        cands.append((d, gk, jc.dump_mutable(jg, gj), pa + ps))
                    if got: break
                if got: break
                cands.sort(key=lambda t: t[0])
                beam = []
                for sc, gk, sn, pa in cands:
                    if gk in seen_g: continue
                    seen_g.add(gk); beam.append((sc, sn, pa))
                    if len(beam) >= 20: break
            assert got is not None, "Could not grab 100c star!"
            cur_s, ps_g = got; cut_p.extend(ps_g)
        # Dismiss 100c star dialog (0x1307 / 0x1904 / water star dance 0x30001307)!
        jc.restore_mutable(jg, gj, cur_s)
        for k in range(110):
            if sj.action not in (0x1307, 0x1904, 0x1302, 0x1303, 0x00001307, 0x30001307, 0x00001302):
                break
            p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
            gj.step_game(p); cut_p.append(p)
        print(f"  [100c STAR GRABBED!] st={sj.stars} jrb={sj.course_stars[2]:#04x} act={sj.action:#x} pos={tuple(round(x) for x in sj.pos)}", flush=True)
        return jc.dump_mutable(jg, gj), cut_p

    def goto_target_for_coin(cur_snap, tgt_xyz, want_red=False, max_steps=65, step_f=8, label="tgt"):
        jc.restore_mutable(jg, gj, cur_snap)
        c0 = sj.coins
        _, rc0, _, _ = scan_jrb(sj)
        n_rc0 = len(rc0)
        beam = [(0.0, cur_snap, [])]
        for step in range(max_steps):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                jc.restore_mutable(jg, gj, sn)
                # Use swim macros underwater, all macros near/above surface!
                mks = macros_swim if sj.pos[1] < 900.0 else macros_all
                for mk in mks:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_macro(gj, sj, tgt_xyz, mk, n_f=step_f)
                    if sj.level != 12 or sj.area != 1: continue
                    if sj.health < 0x180: continue  # stay healthy!
                    if want_red:
                        _, rc2, _, _ = scan_jrb(sj)
                        if len(rc2) < n_rc0 and sj.coins >= c0 + 2:
                            print(f"  [{label}] RED COIN {n_rc0}->{len(rc2)} c={sj.coins} (+{(step+1)*step_f}f)", flush=True)
                            return jc.dump_mutable(jg, gj), pa + ps
                    else:
                        if sj.coins > c0:
                            print(f"  [{label}] c={c0}->{sj.coins} (+{(step+1)*step_f}f) pos={tuple(round(x) for x in sj.pos)}", flush=True)
                            return jc.dump_mutable(jg, gj), pa + ps
                    d = math.sqrt((sj.pos[0]-tgt_xyz[0])**2 + 1.4*(sj.pos[1]-tgt_xyz[1])**2 + (sj.pos[2]-tgt_xyz[2])**2)
                    gk = (int(sj.pos[0]//200), int(sj.pos[1]//180), int(sj.pos[2]//200))
                    cands.append((d, gk, jc.dump_mutable(jg, gj), pa + ps))
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= 24: break
            if not beam: break
        return None, None

    # Step 0: Walk/swim out of the sunken-ship canyon mouth (5290, -2966, -4740) -> open bay (5060, -3500, -1500)!
    def goto_waypoint(cur_snap, wp_xyz, done_fn, max_steps=65, step_f=8, label="wp"):
        jc.restore_mutable(jg, gj, cur_snap)
        beam = [(0.0, cur_snap, [])]
        for step in range(max_steps):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                jc.restore_mutable(jg, gj, sn)
                mks = macros_swim if sj.pos[1] < 900.0 else macros_all
                for mk in mks:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_macro(gj, sj, wp_xyz, mk, n_f=step_f)
                    if sj.level != 12 or sj.area != 1 or sj.health < 0x180: continue
                    if done_fn(sj):
                        print(f"  [{label}] DONE (+{(step+1)*step_f}f) c={sj.coins} pos={tuple(round(x) for x in sj.pos)} act={sj.action:#x}", flush=True)
                        return jc.dump_mutable(jg, gj), pa + ps
                    d = math.dist(sj.pos, wp_xyz)
                    gk = (int(sj.pos[0]//220), int(sj.pos[1]//200), int(sj.pos[2]//220))
                    cands.append((d, gk, jc.dump_mutable(jg, gj), pa + ps))
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= 24: break
            if not beam: break
        return None, None

    if start_stage == "c57":
        sn_w, ps_w = goto_waypoint(
            snap_cur, (5290.0, -2966.0, -4740.0),
            done_fn=lambda st: st.pos[0] > 4750.0 and st.pos[2] > -5050.0,
            max_steps=65, step_f=8, label="GORGE_MOUTH",
        )
        assert sn_w is not None, "Could not exit gorge mouth!"
        snap_cur = sn_w; all_pads.extend(ps_w)

        sn_w, ps_w = goto_waypoint(
            snap_cur, (5060.0, -3800.0, -1200.0),
            done_fn=lambda st: st.pos[2] > -1800.0,
            max_steps=75, step_f=8, label="OPEN_BAY",
        )
        assert sn_w is not None, "Could not reach open bay!"
        snap_cur = sn_w; all_pads.extend(ps_w)
        jc.save_m64(str(bay_path), hdr61, all_pads)
        print(f"Saved v062_c57_bay_ckpt.m64! len={len(all_pads)}", flush=True)

    # Sweep deterministic underwater & bay coins first (57 -> 81c), then Purple Switch -> platform coins (81 -> 96c)!
    cf_water = [
        (1,  (5060.0, -4420.0,  720.0), "CF1_DEEP"),
        (3,  (-1780.0, -650.0, 4200.0), "CF3_BAY"),
        (44, (   51.0,  960.0, 2744.0), "CF44_SURF"),
        (43, (  255.0, 1160.0, 7633.0), "CF43_SHALLOW"),
    ]
    cf_plat = [
        (54, ( 3200.0, 1536.0, 6720.0), "CF54_PLAT"),
        (53, ( 3280.0, 1536.0, 5940.0), "CF53_PLAT"),
        (51, ( 4220.0, 1536.0, 5700.0), "CF51_PLAT"),
    ]

    def sweep_cf_list(cf_list):
        nonlocal snap_cur
        for cf_slot, cf_pos, lbl in cf_list:
            while True:
                jc.restore_mutable(jg, gj, snap_cur)
                ycoins, rcoins, _, cfs = scan_jrb(sj)
                if sj.coins + 2 * len(rcoins) >= 100:
                    break
                near_yc = [c for c in ycoins if math.dist(c[1], cf_pos) < 1600.0]
                cf_rem = [cf for cf in cfs if cf[2] == cf_slot]
                if not near_yc and not cf_rem:
                    break
                tgt = near_yc[0][1] if near_yc else cf_pos
                sn_n, ps_n = goto_target_for_coin(snap_cur, tgt, want_red=False, max_steps=75, step_f=8, label=lbl)
                if sn_n is None:
                    print(f"  [{lbl}] skipped/done at c={sj.coins}", flush=True)
                    break
                snap_cur = sn_n; all_pads.extend(ps_n)
                snap_cur, ps100 = grab_100c_star_if_ready(snap_cur); all_pads.extend(ps100)

    if start_stage != "c81":
        sweep_cf_list(cf_water)
        jc.save_m64(str(c81_path), hdr61, all_pads)
        print(f"Saved v062_c81_ckpt.m64! len={len(all_pads)} c={sj.coins}", flush=True)

    # Press Purple Switch (2260, 1536, 6854) so hidden stepping boxes spawn to CF51 & Ship Deck!
    sn_sw, ps_sw = goto_waypoint(
        snap_cur, (2260.0, 1536.0, 6854.0),
        done_fn=lambda st: math.dist(st.pos, (2260.0, 1536.0, 6854.0)) < 110.0,
        max_steps=75, step_f=8, label="PURPLE_SW",
    )
    if sn_sw is not None:
        snap_cur = sn_sw; all_pads.extend(ps_sw)
    sweep_cf_list(cf_plat)
    jc.save_m64(str(OUT_TOOLS / "v062_c96_ckpt.m64"), hdr61, all_pads)
    jc.restore_mutable(jg, gj, snap_cur)
    print(f"Saved v062_c96_ckpt.m64! len={len(all_pads)} c={sj.coins} pos={tuple(round(x) for x in sj.pos)}", flush=True)

    # Now collect all remaining Red Coins (always grabbing 100c star immediately when c >= 100!)
    while True:
        jc.restore_mutable(jg, gj, snap_cur)
        _, rcoins, _, _ = scan_jrb(sj)
        if not rcoins:
            break
        tgt_r = rcoins[0][1]
        print(f"Targeting Red Coin {tuple(round(x) for x in tgt_r)} (c={sj.coins}, {len(rcoins)} left)...", flush=True)
        sn_n, ps_n = goto_target_for_coin(snap_cur, tgt_r, want_red=True, max_steps=95, step_f=8, label="RED")
        assert sn_n is not None, f"Failed to reach red coin {tgt_r}"
        snap_cur = sn_n; all_pads.extend(ps_n)
        snap_cur, ps100 = grab_100c_star_if_ready(snap_cur); all_pads.extend(ps100)

    # Wait out S4 8-red-coin spawn cutscene and grab S4 (jrb == 0x49, stars == 67)!
    jc.restore_mutable(jg, gj, snap_cur)
    s4_seen = False
    for k in range(180):
        p = GamePad(0, 0, 0); gj.step_game(p); all_pads.append(p)
        _, _, sts, _ = scan_jrb(sj)
        if any(math.dist(s[1], (5000.0,-4800.0,2500.0)) > 300 and math.dist(s[1], (1540.0,2160.0,2130.0)) > 300 for s in sts):
            s4_seen = True
        if s4_seen and k > 20: break
    for _ in range(40):
        p = GamePad(0, 0, 0); gj.step_game(p); all_pads.append(p)
    snap_cur = jc.dump_mutable(jg, gj)
    snap_cur, ps100 = grab_100c_star_if_ready(snap_cur); all_pads.extend(ps100)
    jc.restore_mutable(jg, gj, snap_cur)
    _, _, sts, _ = scan_jrb(sj)
    print(f"Stars in JRB after 8 reds: {[(round(s[0]), tuple(round(x) for x in s[1])) for s in sts]}", flush=True)
    # S4 spawns at (3150, 1450, 5600) or nearest star NOT (5000,-4800,2500) and NOT (1540,2160,2130)!
    s4_cands = [s for s in sts if math.dist(s[1], (5000.0,-4800.0,2500.0)) > 300 and math.dist(s[1], (1540.0,2160.0,2130.0)) > 300]
    s4_pos = s4_cands[0][1] if s4_cands else sts[0][1]
    print(f"Targeting S4 at {tuple(round(x) for x in s4_pos)}...", flush=True)
    beam = [(0.0, snap_cur, [])]
    got_s4 = None
    for step in range(60):
        cands = []; seen_g = set()
        for _, sn, pa in beam:
            for mk in macros_all:
                jc.restore_mutable(jg, gj, sn)
                ps = run_macro(gj, sj, s4_pos, mk, n_f=8)
                if sj.level != 12 or sj.area != 1: continue
                if sj.stars == 67 and sj.course_stars[2] == 0x49:
                    got_s4 = (jc.dump_mutable(jg, gj), pa + ps)
                    print(f"  [S4 GRABBED!] (+{(step+1)*8}f) st={sj.stars} jrb={sj.course_stars[2]:#04x}", flush=True)
                    break
                d = math.dist(sj.pos, s4_pos)
                gk = (int(sj.pos[0]//160), int(sj.pos[1]//150), int(sj.pos[2]//160))
                cands.append((d, gk, jc.dump_mutable(jg, gj), pa + ps))
            if got_s4: break
        if got_s4: break
        cands.sort(key=lambda t: t[0])
        beam = []
        for sc, gk, sn, pa in cands:
            if gk in seen_g: continue
            seen_g.add(gk); beam.append((sc, sn, pa))
            if len(beam) >= 24: break
    assert got_s4 is not None, "Could not grab S4!"
    snap_cur, ps_s4 = got_s4; all_pads.extend(ps_s4)

    # Save Menu exit to L6A1 act=0x1926!
    jc.restore_mutable(jg, gj, snap_cur)
    for k in range(450):
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
        if sj.level == 6 and sj.area == 1 and sj.action == 0x1926:
            break
    assert sj.level == 6 and sj.area == 1 and sj.stars == 67 and sj.course_stars[2] == 0x49
    v62_pads = all_pads[len(v61):]

    # Append verbatim LockstepSession V063 JRB:S2 (+0f!) -> 68* jrb=0x4b!
    gu63 = ug.create_game()
    for f in range(u62_1): gu63.step_game(up[f])
    ls63 = jc.LockstepSession(gu63, u62_1, gj, up, jp_pads_out=[], jp_gen=jg)
    for _ in range(1300):
        ls63.step_once()
        if ls63.u_idx > u62_1 + 600 and sj.level == 6 and sj.area == 1 and sj.action == 0x1926:
            break
    v63_ok = (sj.level == 6 and sj.area == 1 and sj.stars == 68 and sj.course_stars[2] == 0x4b)
    v63_pads = list(ls63.jp_pads)
    print(f"V063 Lockstep: ok={v63_ok} dur={len(v63_pads)}f ({len(v63_pads)-(u63_1-u62_1):+d}f) st={sj.stars} jrb={sj.course_stars[2]:#04x}", flush=True)

    def save_and_verify(path: Path, pads_seg, exp_st, exp_jrb, label, us_dur):
        full = list(v61) + pads_seg
        jc.save_m64(str(path), hdr61, full)
        gv = jg.create_game(); sv = jc.FastState(gv, jc.JP)
        mc = 0
        for i, p in enumerate(full):
            gv.step_game(p)
            if i >= len(v61) and sv.coins > mc: mc = sv.coins
        pref_ok = all(full[i].button == v61[i].button and full[i].stick_x == v61[i].stick_x and full[i].stick_y == v61[i].stick_y for i in range(len(v61)))
        hdr_crc = struct.unpack_from("<I", path.read_bytes(), 0xE4)[0]
        hdr_cc = struct.unpack_from("<H", path.read_bytes(), 0xE8)[0]
        print("============================================================", flush=True)
        print(f"*** [{label}] FRAME-0 VERIFIED: {path.name} ***", flush=True)
        print(f"  len={len(full)} dur={len(pads_seg)}f vs US {us_dur}f -> DELTA = {len(pads_seg)-us_dur:+d}f!! pref({len(v61)})={pref_ok}", flush=True)
        print(f"  hdr=({hdr_crc:#010x},{hdr_cc:#06x}) max_c={mc} exit: lv={sv.level}.{sv.area} st={sv.stars} jrb={sv.course_stars[2]:#04x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
        print("============================================================", flush=True)
        assert pref_ok and sv.level == 6 and sv.area == 1 and sv.stars == exp_st and sv.course_stars[2] == exp_jrb and mc >= 100

    save_and_verify(OUT_RUNS / "v062_jrb_100c_s4_opt.m64", v62_pads, 67, 0x49, "V062_JRB", u62_1 - u62_0)
    if v63_ok:
        save_and_verify(OUT_RUNS / "v063_jrb_s2_opt.m64", v62_pads + v63_pads, 68, 0x4b, "V062+V063_CONT", u63_1 - u62_0)


if __name__ == "__main__":
    main()
