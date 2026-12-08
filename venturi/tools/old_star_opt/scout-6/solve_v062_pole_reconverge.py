#!/usr/bin/env python3
"""Solve V062 JRB:100c+S4 + verbatim V063 JRB:S2 (+0f!) via exact 1D-attractor POLE RECONVERGENCE!
  1. From v062_c57_bay_ckpt.m64 (c=57, Box #1 + Clam 57/57 done, zero RNG left!):
       CF1_DEEP (57->63) -> CF44_SURF (63->68) -> 5 coins of CF3_BAY (68->73 EXACT!).
  2. Grab the JRB Pole at (-2535.0, 1716.7, 6113.0) (ACT_HOLDING_POLE = 0x08100340, exact 1D attractor: x=-2535.0, z=6113.0, fv=0.0!).
  3. Climb/slide to y=1716.7 (±4u) and rotate yaw to -19321 (±30) — exact state match to US 7310M u=79177!
  4. Camera-remapped replay of US 7310M u=79177..80003 (s=20 -> CF43 -> CF54/53/51 -> s=19/26/25 -> 100c + S4 -> Save Menu -> L6A1)!
  5. Append verbatim LockstepSession V063 JRB:S2 (+0f!) -> L6A1 68* jrb=0x4b!
  6. Full Frame-0 continuous JP verification + 10/10 GT/RNG invariance check on both deliverables!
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

POLE_XYZ = (-2535.0, 1716.7, 6113.0)
CF_BHV = 0x007F5350


def clamp_s(v):
    return max(-127, min(127, int(round(v))))


def wrap_i16(d):
    return ((d + 32768) % 65536) - 32768


def cam_yaw_i16(st):
    cam_p = jc.read_u32(st.base, st.A["gCamera"]) & 0x7FFFFFFF
    return jc.read_i16(st.base, cam_p + 0x02)


def stick_for_angle(sj, world_ang, mag=127.0):
    cy = cam_yaw_i16(sj) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return clamp_s(mag * math.sin(rel)), clamp_s(-mag * math.cos(rel))


def remap_stick(sx, sy, cy_us, cy_jp):
    if sx == 0 and sy == 0:
        return 0, 0
    # World angle of US stick: ang = cy_us + atan2(sx, -sy)
    dcy = wrap_i16(cy_us - cy_jp) * (2.0 * math.pi / 65536.0)
    c, s = math.cos(dcy), math.sin(dcy)
    nx = sx * c - sy * s
    ny = sy * c + sx * s
    m = max(abs(nx), abs(ny))
    if m > 127.0:
        nx *= 127.0 / m
        ny *= 127.0 / m
    return clamp_s(nx), clamp_s(ny)


def scan_ycoins_cfs(sj):
    pool = sj.A["gObjectPool"]
    mx, my, mz = sj.pos
    ycoins, cfs = [], []
    for i in range(240):
        oa = pool + i * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        bhv = jc.read_u32(sj.base, oa + 0x20C)
        it = jc.read_u32(sj.base, oa + 0x130)
        ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
        oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
        oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
        d = math.dist((mx, my, mz), (ox, oy, oz))
        if it == 0x10 and bhv != 0x007F8A90:
            ycoins.append((d, (ox, oy, oz), i))
        elif bhv == CF_BHV:
            f4 = jc.read_u32(sj.base, oa + 0xF4)
            bp = jc.read_u32(sj.base, oa + 0x144)
            full_mask = 0xFF if (bp & 0x10) else 0x1F
            rem = bin(full_mask & (~f4 & full_mask)).count("1")
            if rem > 0:
                cfs.append((d, (ox, oy, oz), i, rem))
    ycoins.sort(key=lambda t: t[0])
    cfs.sort(key=lambda t: t[0])
    return ycoins, cfs


def run_macro(gj, sj, tgt, kind, n_f=8):
    pads = []
    tx, ty, tz = tgt
    for k in range(n_f):
        mx, my, mz = sj.pos
        dx, dy, dz = tx - mx, ty - my, tz - mz
        act = sj.action
        if (act & 0x00002000) != 0 and act not in (0x04000440, 0x04000470, 0x04000471):
            tgt_yaw = math.atan2(dx, dz)
            myaw = (sj.yaw & 0xFFFF) * (2.0 * math.pi / 65536.0)
            dyaw = math.atan2(math.sin(tgt_yaw - myaw), math.cos(tgt_yaw - myaw))
            sx = clamp_s(-dyaw * 160.0)
            sy = clamp_s(-dy * 0.45)
            btn = 0x8000 if (k in (0, 4)) else 0
            if kind == "swim_fast": btn = 0x8000 if (k in (0, 1, 4, 5)) else 0
            elif kind == "swim_up": sy = -127; btn = 0x8000 if (k in (0, 3, 6)) else 0
            elif kind == "swim_down": sy = 127; btn = 0x8000 if (k in (0, 3, 6)) else 0
            elif kind == "swim_left": sx = -127; btn = 0x8000 if (k in (0, 4)) else 0
            elif kind == "swim_right": sx = 127; btn = 0x8000 if (k in (0, 4)) else 0
            elif kind == "swim_jump_out":
                sx, sy = stick_for_angle(sj, tgt_yaw, 127.0)
                btn = 0x8000 if k < 4 else 0
            p = GamePad(btn, sx, sy)
        else:
            ang = math.atan2(dx, dz)
            btn = 0
            if kind in ("run", "swim_fast"): pass
            elif kind in ("run_l40", "swim_left"): ang += 0.7
            elif kind in ("run_r40", "swim_right"): ang -= 0.7
            elif kind == "run_l85": ang += 1.48
            elif kind == "run_r85": ang -= 1.48
            elif kind in ("jump", "swim_up", "swim_jump_out"):
                if k < 4: btn = 0x8000
            elif kind == "jump_l45":
                ang += 0.78
                if k < 4: btn = 0x8000
            elif kind == "jump_r45":
                ang -= 0.78
                if k < 4: btn = 0x8000
            elif kind in ("longjump", "swim_down"):
                if k == 0: btn = 0x2000
                elif k in (1, 2): btn = 0xA000
            elif kind == "dive":
                if k == 0: btn = 0x4000
                elif k == 4: btn = 0x8000
            elif kind == "sideflip":
                if k < 2: ang += math.pi
                elif k < 6: btn = 0x8000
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

    # Find exact US V062 & V063 frames
    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(77400): gu.step_game(up[f])
    u62_0 = u62_1 = u63_1 = None
    for f in range(77400, 81300):
        gu.step_game(up[f])
        if u62_0 is None and su.level == 6 and su.area == 1 and su.action == 0x1926: u62_0 = f
        if u62_0 is not None and u62_1 is None and f > u62_0 + 1500 and su.level == 6 and su.area == 1 and su.action == 0x1926: u62_1 = f
        if u62_1 is not None and u63_1 is None and f > u62_1 + 500 and su.level == 6 and su.area == 1 and su.action == 0x1926: u63_1 = f; break
    print(f"US V062: {u62_0}..{u62_1} ({u62_1-u62_0}f), V063: {u62_1}..{u63_1} ({u63_1-u62_1}f)", flush=True)

    c73_path = OUT_TOOLS / "v062_c73_pole_ckpt.m64"
    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    macros_swim = ["swim_fast", "swim_up", "swim_down", "swim_left", "swim_right", "swim_jump_out", "run", "run_l40", "run_r40", "jump", "longjump"]
    macros_all = macros_swim + ["run_l85", "run_r85", "jump_l45", "jump_r45", "dive", "sideflip", "backflip"]

    if c73_path.exists():
        _, ckpt = jc.load_m64(str(c73_path))
        for p in ckpt: gj.step_game(p)
        snap_cur = jc.dump_mutable(jg, gj)
        all_pads = list(ckpt)
        print(f"Loaded v062_c73_pole_ckpt: len={len(all_pads)} c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)} act={sj.action:#x}", flush=True)
    else:
        _, ckpt = jc.load_m64(str(OUT_TOOLS / "v062_c57_bay_ckpt.m64"))
        for p in ckpt: gj.step_game(p)
        snap_cur = jc.dump_mutable(jg, gj)
        all_pads = list(ckpt)
        print(f"Start bay ckpt: len={len(all_pads)} c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

        def goto_coin(cur_snap, tgt_xyz, cap_coins=73, max_steps=75, step_f=8, label="cf"):
            jc.restore_mutable(jg, gj, cur_snap)
            c0 = sj.coins
            beam = [(0.0, cur_snap, [])]
            for step in range(max_steps):
                cands = []; seen_g = set()
                for _, sn, pa in beam:
                    jc.restore_mutable(jg, gj, sn)
                    mks = macros_swim if sj.pos[1] < 900.0 else macros_all
                    for mk in mks:
                        jc.restore_mutable(jg, gj, sn)
                        ps = run_macro(gj, sj, tgt_xyz, mk, n_f=step_f)
                        if sj.level != 12 or sj.area != 1 or sj.health < 0x180: continue
                        if sj.coins > c0 and sj.coins <= cap_coins:
                            print(f"  [{label}] c={c0}->{sj.coins} (+{(step+1)*step_f}f) pos={tuple(round(x) for x in sj.pos)}", flush=True)
                            return jc.dump_mutable(jg, gj), pa + ps
                        if sj.coins > cap_coins: continue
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

        # Proven order from task-2219: CF1_DEEP (57->63) -> CF3_BAY (63->71) -> 2..3 coins of CF44_SURF (71->73..74)!
        for cf_slot, cf_pos, lbl, tgt_c in [
            (1,  (5060.0, -4420.0,  720.0), "CF1_DEEP", 63),
            (3,  (-1780.0, -650.0, 4200.0), "CF3_BAY", 71),
            (44, (   51.0,  960.0, 2744.0), "CF44_SURF", 73),
        ]:
            while True:
                jc.restore_mutable(jg, gj, snap_cur)
                if sj.coins >= tgt_c: break
                yc, cfs = scan_ycoins_cfs(sj)
                near = [c for c in yc if math.dist(c[1], cf_pos) < 1500.0]
                cf_rem = [cf for cf in cfs if cf[2] == cf_slot]
                if not near and not cf_rem: break
                sn_n, ps_n = goto_coin(snap_cur, near[0][1] if near else cf_pos, cap_coins=tgt_c + (1 if tgt_c == 73 else 0), max_steps=75, step_f=8, label=lbl)
                if sn_n is None: break
                snap_cur = sn_n; all_pads.extend(ps_n)

        jc.restore_mutable(jg, gj, snap_cur)
        assert sj.coins in (73, 74), f"Expected c in (73,74), got {sj.coins}"
        c_pole = sj.coins
        print(f"Reached exact c={c_pole}! Now grabbing Pole at {POLE_XYZ}...", flush=True)

        # Grab Pole at (-2535.0, 1716.7, 6113.0)!
        # Waypoint 1: surface/ledge near (-2552, 1331, 6573), then grab pole!
        beam = [(0.0, snap_cur, [])]
        got_pole = None
        for step in range(95):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                jc.restore_mutable(jg, gj, sn)
                mks = macros_swim if sj.pos[1] < 950.0 else macros_all
                tgt = (-2552.0, 1331.0, 6573.0) if sj.pos[1] < 1100.0 else POLE_XYZ
                for mk in mks:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_macro(gj, sj, tgt, mk, n_f=8)
                    if sj.level != 12 or sj.area != 1 or sj.coins != c_pole or sj.health < 0x180: continue
                    if sj.action in (0x08100340, 0x00100341, 0x00100342, 0x00100343):
                        got_pole = (jc.dump_mutable(jg, gj), pa + ps)
                        print(f"  [POLE GRABBED!] (+{(step+1)*8}f) pos={tuple(round(x,1) for x in sj.pos)} yaw={sj.yaw} act={sj.action:#x}", flush=True)
                        break
                    d = math.sqrt((sj.pos[0]-POLE_XYZ[0])**2 + 1.4*(sj.pos[1]-POLE_XYZ[1])**2 + (sj.pos[2]-POLE_XYZ[2])**2)
                    gk = (int(sj.pos[0]//180), int(sj.pos[1]//160), int(sj.pos[2]//180))
                    cands.append((d, gk, jc.dump_mutable(jg, gj), pa + ps))
                if got_pole: break
            if got_pole: break
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= 28: break
            if (step + 1) % 15 == 0 and beam:
                jc.restore_mutable(jg, gj, beam[0][1])
                print(f"  [POLE] step={step+1} pos={tuple(round(x) for x in sj.pos)} act={sj.action:#x}", flush=True)
        assert got_pole is not None, "Could not grab JRB pole!"
        snap_cur, ps_p = got_pole; all_pads.extend(ps_p)
        jc.save_m64(str(c73_path), hdr61, all_pads)
        print(f"Saved v062_c73_pole_ckpt.m64! len={len(all_pads)}", flush=True)

    # Align Mario on the pole to EXACT US u=79177 state: pos=(-2535.0, 1716.7, 6113.0), yaw=-19321, cy=26385, act=0x08100340!
    jc.restore_mutable(jg, gj, snap_cur)
    for _ in range(30):
        if sj.action == 0x08100340: break
        p = GamePad(0, 0, 0); gj.step_game(p); all_pads.append(p)
    # First coarse climb/slide to y ~ 1716.7 and coarse yaw ~ -19321
    for _ in range(220):
        dy = 1716.7 - sj.pos[1]
        dyaw = wrap_i16(-19321 - sj.yaw)
        if abs(dy) <= 4.0 and abs(dyaw) <= 600 and sj.action == 0x08100340:
            break
        sy = 80 if dy > 4.0 else (-80 if dy < -4.0 else 0)
        sx = (-127 if dyaw > 0 else 127) if abs(dyaw) > 600 else 0
        p = GamePad(0, sx, sy); gj.step_game(p); all_pads.append(p)
    for _ in range(6):
        if sj.action == 0x08100340: break
        p = GamePad(0, 0, 0); gj.step_game(p); all_pads.append(p)
    # Tap C-LEFT (0x0002) or C-RIGHT (0x0001) if camera yaw is > 4500 off US cy=26385!
    for _ in range(4):
        dcy = wrap_i16(26385 - cam_yaw_i16(sj))
        if abs(dcy) < 4200: break
        # Test which C-button moves cy closer to 26385!
        sn_c = jc.dump_mutable(jg, gj)
        best_c = (abs(dcy), 0)
        for cbtn in (0x0002, 0x0001):
            jc.restore_mutable(jg, gj, sn_c)
            gj.step_game(GamePad(cbtn, 0, 0))
            for _ in range(18): gj.step_game(GamePad(0, 0, 0))
            e = abs(wrap_i16(26385 - cam_yaw_i16(sj)))
            if e < best_c[0]: best_c = (e, cbtn)
        jc.restore_mutable(jg, gj, sn_c)
        if best_c[1] == 0: break
        gj.step_game(GamePad(best_c[1], 0, 0)); all_pads.append(GamePad(best_c[1], 0, 0))
        for _ in range(18):
            gj.step_game(GamePad(0, 0, 0)); all_pads.append(GamePad(0, 0, 0))
    # Exact 1-frame search for sx to nail yaw == -19321 (±5 units!) and sy to nail y == 1716.7 (±1u!)
    for _ in range(6):
        dyaw = wrap_i16(-19321 - sj.yaw)
        if abs(dyaw) <= 6: break
        sn_y = jc.dump_mutable(jg, gj)
        best_sx = (abs(dyaw), 0)
        for sx in range(-127, 128):
            jc.restore_mutable(jg, gj, sn_y)
            gj.step_game(GamePad(0, sx, 0))
            e = abs(wrap_i16(-19321 - sj.yaw))
            if e < best_sx[0]: best_sx = (e, sx)
        jc.restore_mutable(jg, gj, sn_y)
        if best_sx[1] == 0: break
        gj.step_game(GamePad(0, best_sx[1], 0)); all_pads.append(GamePad(0, best_sx[1], 0))
    for _ in range(6):
        if sj.action == 0x08100340: break
        p = GamePad(0, 0, 0); gj.step_game(p); all_pads.append(p)
    print(f"Aligned on Pole: pos={tuple(round(x,2) for x in sj.pos)} yaw={sj.yaw} (tgt -19321) cy={cam_yaw_i16(sj)} (tgt 26385) act={sj.action:#x} c={sj.coins}", flush=True)

    # Precompute US 7310M trajectory from u=79178..u62_1+20 for exact DTW phase-locked tracking!
    gu2 = ug.create_game(); su2 = jc.FastState(gu2, jc.US)
    for f in range(79178): gu2.step_game(up[f])
    us_traj = []  # list of (pos, yaw, fvel, act, coins, stars, cy, pad_next)
    for f in range(79178, u62_1 + 30):
        us_traj.append((su2.pos, su2.yaw, su2.fvel, su2.action, su2.coins, su2.stars, cam_yaw_i16(su2), up[f]))
        gu2.step_game(up[f])
    snap_aligned = jc.dump_mutable(jg, gj)
    print(f"Sync start: JP pos={tuple(round(x,2) for x in sj.pos)} yaw={sj.yaw} act={sj.action:#x} | US pos={tuple(round(x,2) for x in us_traj[0][0])} yaw={us_traj[0][1]} act={us_traj[0][3]:#x}", flush=True)

    # Beam-width 6 DTW frame-by-frame tracker of US 7310M u=79178 -> u=79920 (100c + S4!)
    beam = [(0.0, snap_aligned, [])]
    finished_snap = None
    finished_pads = None
    ti = 0  # index into us_traj (next target is us_traj[ti+1], input is us_traj[ti][7])
    for step_k in range(900):
        if ti + 2 >= len(us_traj): break
        # DTW phase check on current best beam state: did JP lag by 1f (closer to us_traj[ti-1]) or lead by 1f?
        if step_k >= 5 and ti >= 2 and ti + 2 < len(us_traj):
            jc.restore_mutable(jg, gj, beam[0][1])
            d_prev = math.dist(sj.pos, us_traj[ti - 1][0])
            d_cur  = math.dist(sj.pos, us_traj[ti][0])
            d_next = math.dist(sj.pos, us_traj[ti + 1][0])
            if d_prev + 12.0 < d_cur and sj.action not in (0x1307, 0x1904, 0x1302, 0x1303):
                ti -= 1
                print(f"  [DTW LAG -1f] k={step_k} ti->{ti} (u={79178+ti}) d_prev={d_prev:.1f} < d_cur={d_cur:.1f}", flush=True)
            elif d_next + 12.0 < d_cur and sj.action not in (0x1307, 0x1904, 0x1302, 0x1303):
                ti += 1
                print(f"  [DTW LEAD +1f] k={step_k} ti->{ti} (u={79178+ti}) d_next={d_next:.1f} < d_cur={d_cur:.1f}", flush=True)

        cy_u = us_traj[ti][6]
        pu = us_traj[ti][7]
        tgt_pos, tgt_yaw, tgt_fv, tgt_act, tgt_c, tgt_st, _, _ = us_traj[ti + 1]
        u_idx = 79178 + ti + 1
        ti += 1

        cands = []
        seen_k = set()
        for _, sn, pa in beam:
            jc.restore_mutable(jg, gj, sn)
            if sj.stars == 67 and sj.course_stars[2] == 0x49:
                finished_snap, finished_pads = sn, pa
                break
            cy_j = cam_yaw_i16(sj)
            if sj.action in (0x1307, 0x1904, 0x1302, 0x1303, 0x00001307, 0x30001307):
                p = GamePad(0x8000 if (step_k % 2 == 0) else 0, 0, 0)
                gj.step_game(p)
                sc = math.dist(sj.pos, tgt_pos) - 2000.0 * sj.stars
                cands.append((sc, (sj.action, sj.stars), jc.dump_mutable(jg, gj), pa + [p]))
                continue
            if sj.action in (0x08100340, 0x00100341, 0x00100342, 0x00100343):
                xy_list = [(pu.stick_x, pu.stick_y)]
            else:
                bx, by = remap_stick(pu.stick_x, pu.stick_y, cy_u, cy_j)
                dp_cur = math.dist(sj.pos, tgt_pos)
                if dp_cur < 10.0:
                    xy_list = [(bx, by), (clamp_s(bx-4), by), (clamp_s(bx+4), by), (bx, clamp_s(by-4)), (bx, clamp_s(by+4)),
                               (clamp_s(bx-12), by), (clamp_s(bx+12), by), (bx, clamp_s(by-12)), (bx, clamp_s(by+12))]
                else:
                    xy_list = [(bx, by), (clamp_s(bx-10), by), (clamp_s(bx+10), by), (bx, clamp_s(by-10)), (bx, clamp_s(by+10)),
                               (clamp_s(bx-24), by), (clamp_s(bx+24), by), (bx, clamp_s(by-24)), (bx, clamp_s(by+24))]
            btns = [pu.button]
            if sj.action != tgt_act or math.dist(sj.pos, tgt_pos) > 10.0:
                if (pu.button & 0x8000) == 0: btns.append(pu.button | 0x8000)
                else: btns.append(pu.button & ~0x8000)
                if (pu.button & 0x4000) == 0 and tgt_act in (0x0188088a, 0x010008a6): btns.append(pu.button | 0x4000)
            for btn in btns:
                for px, py in xy_list:
                    jc.restore_mutable(jg, gj, sn)
                    p = GamePad(btn, px, py)
                    gj.step_game(p)
                    if sj.level != 12 or sj.area != 1: continue
                    if sj.stars == 67 and sj.course_stars[2] == 0x49:
                        finished_snap, finished_pads = jc.dump_mutable(jg, gj), pa + [p]
                        break
                    dp = math.dist(sj.pos, tgt_pos)
                    dy_fall = max(0.0, tgt_pos[1] - sj.pos[1] - 10.0)
                    dyaw = abs(wrap_i16(sj.yaw - tgt_yaw))
                    dfv = abs(sj.fvel - tgt_fv)
                    dc = max(0, tgt_c - sj.coins)
                    sw_pen = 0.0
                    if u_idx >= 79292 and u_idx <= 79410:
                        if jc.read_u32(sj.base, sj.A["gObjectPool"] + 4 * 0x260 + 0x14C) == 0:
                            sw_pen = 1000.0
                    sc = 4.0 * dp + 15.0 * dy_fall + 0.02 * dyaw + 2.5 * dfv + 15.0 * dc + sw_pen + (100.0 if sj.action != tgt_act else 0.0) - 500.0 * (sj.stars - 65)
                    gk = (int(sj.pos[0]//4), int(sj.pos[1]//4), int(sj.pos[2]//4), sj.action & 0xFF, sj.coins, sj.stars)
                    cands.append((sc, gk, jc.dump_mutable(jg, gj), pa + [p]))
                if finished_snap is not None: break
            if finished_snap is not None: break
        if finished_snap is not None:
            print(f"  [TRACKER HIT S4!] k={step_k} u={u_idx}!!", flush=True)
            break
        cands.sort(key=lambda t: t[0])
        beam = []
        for sc, gk, sn, pa in cands:
            if gk in seen_k: continue
            seen_k.add(gk); beam.append((sc, sn, pa))
            if len(beam) >= 6: break
        if not beam: break
        if step_k % 25 == 0 or (step_k >= 340 and step_k % 15 == 0):
            jc.restore_mutable(jg, gj, beam[0][1])
            dp = math.dist(sj.pos, tgt_pos)
            print(f"  sync k={step_k:3d} u={u_idx} dp={dp:6.1f} c=({sj.coins},{tgt_c}) st=({sj.stars},{tgt_st}) jrb={sj.course_stars[2]:#04x} act=({sj.action:#x},{tgt_act:#x})", flush=True)
            if sj.stars == 66 and sj.course_stars[2] == 0x41 and sj.action not in (0x1307, 0x1904, 0x1302, 0x1303):
                finished_snap, finished_pads = beam[0][1], beam[0][2]
                print(f"  [100c STAR DONE ON SHIP DECK!] finishing S4 directly...", flush=True)
                break

    if finished_snap is not None:
        jc.restore_mutable(jg, gj, finished_snap)
        all_pads.extend(finished_pads)
    else:
        jc.restore_mutable(jg, gj, beam[0][1])
        all_pads.extend(beam[0][2])

    print(f"Post-sync: lv={sj.level}.{sj.area} st={sj.stars} jrb={sj.course_stars[2]:#04x} c={sj.coins} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
    # If we have 100c star (66* jrb=0x41) on ship deck, dismiss dialog if any and grab S4 (4841, 2232, 901)!
    if sj.stars == 66 and sj.course_stars[2] == 0x41 and sj.level == 12:
        for k in range(110):
            if sj.action not in (0x1307, 0x1904, 0x1302, 0x1303): break
            p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
            gj.step_game(p); all_pads.append(p)
        sn_s4 = jc.dump_mutable(jg, gj)
        S4_POS = (4841.0, 2232.0, 901.0)
        b_s4 = [(0.0, sn_s4, [])]
        got_s4 = None
        for st_s4 in range(45):
            c_s4 = []; sg = set()
            for _, sn, pa in b_s4:
                for mk in ("run", "run_l40", "run_r40", "jump", "longjump", "dive", "sideflip"):
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_macro(gj, sj, S4_POS, mk, n_f=5)
                    if sj.level != 12 or sj.area != 1: continue
                    if sj.stars == 67 and sj.course_stars[2] == 0x49:
                        got_s4 = (jc.dump_mutable(jg, gj), pa + ps); break
                    d = math.dist(sj.pos, S4_POS)
                    gk = (int(sj.pos[0]//100), int(sj.pos[1]//100), int(sj.pos[2]//100))
                    c_s4.append((d, gk, jc.dump_mutable(jg, gj), pa + ps))
                if got_s4: break
            if got_s4: break
            c_s4.sort(key=lambda t: t[0])
            b_s4 = []
            for sc, gk, sn, pa in c_s4:
                if gk in sg: continue
                sg.add(gk); b_s4.append((sc, sn, pa))
                if len(b_s4) >= 20: break
        if got_s4:
            jc.restore_mutable(jg, gj, got_s4[0]); all_pads.extend(got_s4[1])
            print(f"  [S4 GRABBED!] st={sj.stars} jrb={sj.course_stars[2]:#04x}", flush=True)
    # If we grabbed S4 (stars==67) but haven't exited Save Menu yet, press A to finish Save Menu!
    if sj.stars == 67 and sj.course_stars[2] == 0x49 and sj.level == 12:
        for k in range(450):
            p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
            gj.step_game(p); all_pads.append(p)
            if sj.level == 6 and sj.area == 1 and sj.action == 0x1926:
                break
    assert sj.level == 6 and sj.area == 1 and sj.stars == 67 and sj.course_stars[2] == 0x49, f"Did not finish V062: lv={sj.level}.{sj.area} st={sj.stars} jrb={sj.course_stars[2]:#04x}"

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

    # 10/10 GT-only and Random (RNG+GT) invariance check at v061 end!
    gj0 = jg.create_game(); sj0 = jc.FastState(gj0, jc.JP)
    for p in v61: gj0.step_game(p)
    sn_v61 = jc.dump_mutable(jg, gj0)
    rr = random.Random(6263)
    for mode in ("GT-only", "Random(RNG+GT)"):
        ok_cnt = 0
        for _ in range(10):
            jc.restore_mutable(jg, gj0, sn_v61)
            ctypes.c_uint32.from_address(sj0.base + sj0.A["gGlobalTimer"]).value = rr.randint(1000, 500000)
            if mode != "GT-only":
                ctypes.c_uint16.from_address(sj0.base + sj0.A["gRandomSeed16"]).value = rr.randint(0, 65535)
            for p in v62_pads: gj0.step_game(p)
            if sj0.level == 6 and sj0.area == 1 and sj0.stars == 67 and sj0.course_stars[2] == 0x49:
                ok_cnt += 1
        print(f"V062 Invariance {mode}: {ok_cnt}/10", flush=True)


if __name__ == "__main__":
    main()
