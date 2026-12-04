#!/usr/bin/env python3
"""Finish V091 WDW:100c+S5 from v091_highc_ckpt.m64[:141953] (JP A2 +390f, c=74, df=+10f!):
  At A2 +390f, 101 total coins are alive in L11A2:
    - 6 bounced Skeeter coins (s=1,10,11 on -2559 floor; s=26,39,95 on stairs) -> grab FIRST!
    - 8 plaza ring coins (s=2 at (-772,-2320,772)) -> dynamic scan!
    - 5 church ring coins (s=55 at (100,-1791,-2100))
    - 2 permanent wall coins (s=0,30 at (1089,-1279,648..968)) -> reachable from -1791 church terrace!
    - 3 remaining Red Coins (s=145, s=112, s=57 -> +6c)
  -> 100c star (89* wdw=0x69, dismiss 0x1307 with A!) -> wait for S5 spawn -> grab S5 (-770,-1600,3600) (90* wdw=0x79) -> Save Menu -> L6A2 act=0x1926!
  Full Frame-0 continuous JP verification + 10/10 GT-only & RNG+GT invariance check!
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
STAR5 = (-770.0, -1600.0, 3600.0)
STAR6 = (2180.0, -840.0, 3720.0)
PLAZA_RING = (-772.0, -2320.0, 772.0)
CHURCH_CF = (100.0, -1791.0, -2100.0)


def clamp_s(v):
    return max(-127, min(127, int(round(v))))


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return clamp_s(mag * math.sin(rel)), clamp_s(-mag * math.cos(rel))


def coin_slot_pos(sj, slot, want_red=False):
    oa = sj.A["gObjectPool"] + slot * 0x260
    if not (jc.read_u16(sj.base, oa + 0x74) & 1):
        return None
    it = jc.read_u32(sj.base, oa + 0x130)
    bhv = jc.read_u32(sj.base, oa + 0x20C)
    if want_red:
        if bhv != RED_BHV: return None
    else:
        if it != 0x10 or bhv == RED_BHV: return None
    ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
    oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
    oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
    return (ox, oy, oz)


def scan_a2(sj):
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
            full_mask = 0xFF if (bp & 0x10) else 0x1F
            rem = bin(full_mask & (~f4 & full_mask)).count("1")
            if rem > 0:
                cfs.append((d, (ox, oy, oz), i, rem))
    for lst in (ycoins, rcoins, stars, cfs):
        lst.sort(key=lambda t: t[0])
    return ycoins, rcoins, stars, cfs


def run_macro(gj, sj, tgt, kind, n_f=6):
    pads = []
    tx, ty, tz = tgt
    for k in range(n_f):
        mx, my, mz = sj.pos
        dx, dy, dz = tx - mx, ty - my, tz - mz
        ang = math.atan2(dx, dz)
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
        elif kind == "wallkick":
            if k in (0, 2, 4): btn = 0x8000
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
    hdr90, v90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
    _, highc = jc.load_m64(str(OUT_TOOLS / "v091_highc_ckpt.m64"))

    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(109300): gu.step_game(up[f])
    u91_0 = u91_1 = None
    for f in range(109300, 111800):
        gu.step_game(up[f])
        if u91_0 is None and su.level == 6 and su.area == 2 and su.action == 0x1926: u91_0 = f
        if u91_0 is not None and f > u91_0 + 1000 and su.level == 6 and su.area == 2 and su.action == 0x1926:
            u91_1 = f; break
    us_dur = u91_1 - u91_0
    print(f"US V091: {u91_0}..{u91_1} ({us_dur}f)", flush=True)

    CUT = 141563 + 390
    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for idx in range(CUT): gj.step_game(highc[idx])
    snap_cur = jc.dump_mutable(jg, gj)
    all_pads = list(highc[:CUT])
    print(f"Start A2 +390f (len={len(all_pads)}): c={sj.coins} st={sj.stars} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    macros = ["run", "run_l40", "run_r40", "run_l85", "run_r85", "jump", "jump_l45", "jump_r45", "longjump", "dive", "sideflip", "wallkick", "backflip"]

    def grab_100c_star_if_ready(cur_snap):
        jc.restore_mutable(jg, gj, cur_snap)
        if sj.coins < 100 or (sj.course_stars[10] & 0x40):
            return cur_snap, []
        cut_p = []
        # If 8th red coin also triggered cutscene simultaneously, wait for stars to appear!
        jc.restore_mutable(jg, gj, cur_snap)
        if not (sj.course_stars[10] & 0x40):
            beam = [(0.0, cur_snap, [])]
            got = None
            for step in range(30):
                cands = []; seen_g = set()
                for _, sn, pa in beam:
                    jc.restore_mutable(jg, gj, sn)
                    _, _, sts, _ = scan_a2(sj)
                    c100 = [s for s in sts if math.dist(s[1], STAR6) > 300 and math.dist(s[1], STAR5) > 300]
                    tgt = c100[0][1] if c100 else (sj.pos[0], sj.pos[1]+150.0, sj.pos[2])
                    for mk in ("run", "jump", "sideflip", "dive", "longjump", "backflip"):
                        jc.restore_mutable(jg, gj, sn)
                        ps = run_macro(gj, sj, tgt, mk, n_f=5)
                        if sj.level != 11 or sj.area != 2: continue
                        if sj.course_stars[10] & 0x40:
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
            if got is None:
                # Wait out possible S5 spawn cutscene first, then retry!
                jc.restore_mutable(jg, gj, cur_snap)
                for _ in range(110):
                    p0 = GamePad(0, 0, 0); gj.step_game(p0); cut_p.append(p0)
                    if sj.course_stars[10] & 0x40: break
                cur_s = jc.dump_mutable(jg, gj)
                if not (sj.course_stars[10] & 0x40):
                    beam = [(0.0, cur_s, [])]
                    for step in range(30):
                        cands = []; seen_g = set()
                        for _, sn, pa in beam:
                            jc.restore_mutable(jg, gj, sn)
                            _, _, sts, _ = scan_a2(sj)
                            c100 = [s for s in sts if math.dist(s[1], STAR6) > 300 and math.dist(s[1], STAR5) > 300]
                            tgt = c100[0][1] if c100 else (sj.pos[0], sj.pos[1]+150.0, sj.pos[2])
                            for mk in ("run", "jump", "sideflip", "dive", "longjump", "backflip"):
                                jc.restore_mutable(jg, gj, sn)
                                ps = run_macro(gj, sj, tgt, mk, n_f=5)
                                if sj.level != 11 or sj.area != 2: continue
                                if sj.course_stars[10] & 0x40:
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
            else:
                cur_s, ps_g = got; cut_p.extend(ps_g)
        else:
            cur_s = cur_snap
        jc.restore_mutable(jg, gj, cur_s)
        for k in range(110):
            if sj.action not in (0x1307, 0x1904, 0x1302, 0x1303, 0x00001307, 0x30001307):
                break
            p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
            gj.step_game(p); cut_p.append(p)
        print(f"  [100c STAR GRABBED!] st={sj.stars} wdw={sj.course_stars[10]:#04x} act={sj.action:#x} pos={tuple(round(x) for x in sj.pos)}", flush=True)
        return jc.dump_mutable(jg, gj), cut_p

    def beam_collect_slot(cur_snap, slot, want_red=False, max_steps=35, step_f=6, label="slot"):
        jc.restore_mutable(jg, gj, cur_snap)
        c0 = sj.coins
        if coin_slot_pos(sj, slot, want_red=want_red) is None:
            return None, None
        beam = [(0.0, cur_snap, [])]
        for step in range(max_steps):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                jc.restore_mutable(jg, gj, sn)
                tgt = coin_slot_pos(sj, slot, want_red=want_red)
                if tgt is None: continue
                for mk in macros:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_macro(gj, sj, tgt, mk, n_f=step_f)
                    if sj.level != 11 or sj.area != 2: continue
                    tp = coin_slot_pos(sj, slot, want_red=want_red)
                    if tp is None and sj.coins > c0:
                        print(f"  [{label}] s={slot} c={c0}->{sj.coins} (+{(step+1)*step_f}f) pos={tuple(round(x) for x in sj.pos)}", flush=True)
                        return jc.dump_mutable(jg, gj), pa + ps
                    if tp is None: continue  # despawned!
                    d = math.sqrt((sj.pos[0]-tp[0])**2 + 1.5*(sj.pos[1]-tp[1])**2 + (sj.pos[2]-tp[2])**2) - 250.0 * (sj.coins - c0)
                    gk = (int(sj.pos[0]//140), int(sj.pos[1]//140), int(sj.pos[2]//140), sj.coins)
                    cands.append((d, gk, jc.dump_mutable(jg, gj), pa + ps))
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= 24: break
            if not beam: break
        return None, None

    def beam_to_pos_for_coin(cur_snap, tgt_xyz, max_steps=50, step_f=6, label="cf"):
        jc.restore_mutable(jg, gj, cur_snap)
        c0 = sj.coins
        beam = [(0.0, cur_snap, [])]
        for step in range(max_steps):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                jc.restore_mutable(jg, gj, sn)
                for mk in macros:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_macro(gj, sj, tgt_xyz, mk, n_f=step_f)
                    if sj.level != 11 or sj.area != 2: continue
                    if sj.coins > c0:
                        print(f"  [{label}] c={c0}->{sj.coins} (+{(step+1)*step_f}f) pos={tuple(round(x) for x in sj.pos)}", flush=True)
                        return jc.dump_mutable(jg, gj), pa + ps
                    d = math.sqrt((sj.pos[0]-tgt_xyz[0])**2 + 1.5*(sj.pos[1]-tgt_xyz[1])**2 + (sj.pos[2]-tgt_xyz[2])**2)
                    gk = (int(sj.pos[0]//150), int(sj.pos[1]//140), int(sj.pos[2]//150))
                    cands.append((d, gk, jc.dump_mutable(jg, gj), pa + ps))
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= 24: break
            if not beam: break
        return None, None

    # PHASE 1: Grab all 6 live bounced Skeeter coins in one clean flat-floor arc [1, 95, 39, 11, 26, 10]!
    for s_best in (1, 95, 39, 11, 26, 10):
        jc.restore_mutable(jg, gj, snap_cur)
        if coin_slot_pos(sj, s_best, want_red=False) is None:
            continue
        sn_n, ps_n = beam_collect_slot(snap_cur, s_best, want_red=False, max_steps=32, step_f=5, label="SKEETER")
        if sn_n is None:
            print(f"  [SKEETER] s={s_best} despawned/missed", flush=True)
            continue
        snap_cur = sn_n; all_pads.extend(ps_n)
        snap_cur, ps100 = grab_100c_star_if_ready(snap_cur); all_pads.extend(ps100)

    # PHASE 2: Dynamically sweep ALL remaining Plaza Ring (s=2) coins!
    for _ in range(10):
        jc.restore_mutable(jg, gj, snap_cur)
        yc, _, _, cfs = scan_a2(sj)
        ring_yc = [c for c in yc if math.dist(c[1], PLAZA_RING) < 600.0]
        if not ring_yc: break
        sn_n, ps_n = beam_to_pos_for_coin(snap_cur, ring_yc[0][1], max_steps=30, step_f=5, label="RING")
        if sn_n is None: break
        snap_cur = sn_n; all_pads.extend(ps_n)
        snap_cur, ps100 = grab_100c_star_if_ready(snap_cur); all_pads.extend(ps100)

    # PHASE 3: Climb onto the y=-1791 terrace via Red Coin s=112 (-370,-1795,-180), then grab s=145 (100,-1771,-1500)!
    for s_r in (112, 145):
        jc.restore_mutable(jg, gj, snap_cur)
        if coin_slot_pos(sj, s_r, want_red=True) is None: continue
        sn_n, ps_n = beam_collect_slot(snap_cur, s_r, want_red=True, max_steps=70, step_f=6, label="RED")
        assert sn_n is not None, f"Could not collect red s={s_r}!"
        snap_cur = sn_n; all_pads.extend(ps_n)
        snap_cur, ps100 = grab_100c_star_if_ready(snap_cur); all_pads.extend(ps100)

    # PHASE 4: Sweep Church 5-coin line s=55 (100, -1791, -2100) right behind s=145 on the same y=-1791 rooftop!
    for _ in range(8):
        jc.restore_mutable(jg, gj, snap_cur)
        yc, rcs, _, cfs = scan_a2(sj)
        if sj.coins + 2 * len(rcs) >= 100: break
        near_c = [c for c in yc if math.dist(c[1], CHURCH_CF) < 900.0]
        cf55 = [cf for cf in cfs if cf[2] == 55]
        if not near_c and not cf55: break
        tgt = near_c[0][1] if near_c else CHURCH_CF
        sn_n, ps_n = beam_to_pos_for_coin(snap_cur, tgt, max_steps=50, step_f=6, label="CHURCH")
        if sn_n is None: break
        snap_cur = sn_n; all_pads.extend(ps_n)
        snap_cur, ps100 = grab_100c_star_if_ready(snap_cur); all_pads.extend(ps100)

    # PHASE 5: If c + 2*len(rcs) < 100, grab permanent wall coin(s) at (1089, -1279, 648..968) from y=-1791!
    for _ in range(3):
        jc.restore_mutable(jg, gj, snap_cur)
        yc, rcs, _, cfs = scan_a2(sj)
        if sj.coins + 2 * len(rcs) >= 100: break
        wall_yc = [c for c in yc if c[1][0] > 700.0 and c[1][1] > -1500.0]
        tgt = wall_yc[0][1] if wall_yc else (1089.0, -1279.0, 648.0)
        print(f"Need extra wall coin: c={sj.coins}, reds={len(rcs)} -> climbing to {tuple(round(x) for x in tgt)} from {tuple(round(x) for x in sj.pos)}", flush=True)
        sn_n, ps_n = beam_to_pos_for_coin(snap_cur, tgt, max_steps=85, step_f=7, label="WALL")
        if sn_n is None:
            print("  [WALL] failed!", flush=True)
            break
        snap_cur = sn_n; all_pads.extend(ps_n)
        snap_cur, ps100 = grab_100c_star_if_ready(snap_cur); all_pads.extend(ps100)

    # PHASE 6: Grab final Red Coin(s) (s=57 at (-780,-2155,2860))!
    while True:
        jc.restore_mutable(jg, gj, snap_cur)
        _, rcs, _, _ = scan_a2(sj)
        if not rcs: break
        s_r = rcs[0][2]
        print(f"Targeting final Red Coin s={s_r} at {tuple(round(x) for x in rcs[0][1])} (c={sj.coins})...", flush=True)
        sn_n, ps_n = beam_collect_slot(snap_cur, s_r, want_red=True, max_steps=65, step_f=6, label="RED_FINAL")
        assert sn_n is not None, f"Could not collect final red s={s_r}!"
        snap_cur = sn_n; all_pads.extend(ps_n)
        snap_cur, ps100 = grab_100c_star_if_ready(snap_cur); all_pads.extend(ps100)

    # Wait until S5 spawns near (-770, -1600, 3600) AND cutscene finishes!
    jc.restore_mutable(jg, gj, snap_cur)
    s5_seen = False
    for k in range(180):
        p = GamePad(0, 0, 0); gj.step_game(p); all_pads.append(p)
        _, _, sts, _ = scan_a2(sj)
        if any(math.dist(s[1], STAR5) < 400.0 for s in sts):
            s5_seen = True
        if s5_seen and k > 20:
            break
    for _ in range(40):
        p = GamePad(0, 0, 0); gj.step_game(p); all_pads.append(p)
    snap_cur = jc.dump_mutable(jg, gj)
    snap_cur, ps100 = grab_100c_star_if_ready(snap_cur); all_pads.extend(ps100)

    # Grab S5 (-770, -1600, 3600) -> 90* wdw=0x79!
    jc.restore_mutable(jg, gj, snap_cur)
    _, _, sts, _ = scan_a2(sj)
    print(f"Stars in L11A2: {[(round(s[0]), tuple(round(x) for x in s[1])) for s in sts]} c={sj.coins} st={sj.stars}", flush=True)
    beam = [(0.0, snap_cur, [])]
    got_s5 = None
    for step in range(55):
        cands = []; seen_g = set()
        for _, sn, pa in beam:
            for mk in macros:
                jc.restore_mutable(jg, gj, sn)
                ps = run_macro(gj, sj, STAR5, mk, n_f=6)
                if sj.level != 11 or sj.area != 2: continue
                if sj.stars == 90 and sj.course_stars[10] == 0x79:
                    got_s5 = (jc.dump_mutable(jg, gj), pa + ps)
                    print(f"  [S5 GRABBED!] (+{(step+1)*6}f) st={sj.stars} wdw={sj.course_stars[10]:#04x}", flush=True)
                    break
                d = math.sqrt((sj.pos[0]-STAR5[0])**2 + 1.5*(sj.pos[1]-STAR5[1])**2 + (sj.pos[2]-STAR5[2])**2)
                gk = (int(sj.pos[0]//120), int(sj.pos[1]//120), int(sj.pos[2]//120))
                cands.append((d, gk, jc.dump_mutable(jg, gj), pa + ps))
            if got_s5: break
        if got_s5: break
        cands.sort(key=lambda t: t[0])
        beam = []
        for sc, gk, sn, pa in cands:
            if gk in seen_g: continue
            seen_g.add(gk); beam.append((sc, sn, pa))
            if len(beam) >= 24: break
    assert got_s5 is not None, "Could not grab S5!"
    snap_cur, ps_s5 = got_s5; all_pads.extend(ps_s5)

    # Save Menu exit to L6A2 act=0x1926!
    jc.restore_mutable(jg, gj, snap_cur)
    for k in range(450):
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926:
            break
    assert sj.level == 6 and sj.area == 2 and sj.stars == 90 and sj.course_stars[10] == 0x79

    out_path = OUT_RUNS / "v091_wdw_100c_s5_opt.m64"
    jc.save_m64(str(out_path), hdr90, all_pads)

    # Full Frame-0 continuous JP verification!
    gv = jg.create_game(); sv = jc.FastState(gv, jc.JP)
    mc = 0
    for i, p in enumerate(all_pads):
        gv.step_game(p)
        if i >= len(v90) and sv.coins > mc: mc = sv.coins
    pref_ok = all(all_pads[i].button == v90[i].button and all_pads[i].stick_x == v90[i].stick_x and all_pads[i].stick_y == v90[i].stick_y for i in range(len(v90)))
    hdr_crc = struct.unpack_from("<I", out_path.read_bytes(), 0xE4)[0]
    hdr_cc = struct.unpack_from("<H", out_path.read_bytes(), 0xE8)[0]
    dur = len(all_pads) - len(v90)
    print("============================================================", flush=True)
    print(f"*** [V091_WDW] FRAME-0 VERIFIED: {out_path.name} ***", flush=True)
    print(f"  len={len(all_pads)} dur={dur}f vs US {us_dur}f -> DELTA = {dur-us_dur:+d}f!! pref({len(v90)})={pref_ok}", flush=True)
    print(f"  hdr=({hdr_crc:#010x},{hdr_cc:#06x}) max_c={mc} exit: lv={sv.level}.{sv.area} st={sv.stars} wdw={sv.course_stars[10]:#04x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
    print("============================================================", flush=True)
    assert pref_ok and sv.level == 6 and sv.area == 2 and sv.stars == 90 and sv.course_stars[10] == 0x79 and mc >= 100

    # 10/10 GT-only and Random (RNG+GT) invariance check at v090 end!
    gj0 = jg.create_game(); sj0 = jc.FastState(gj0, jc.JP)
    for p in v90: gj0.step_game(p)
    sn_v90 = jc.dump_mutable(jg, gj0)
    tail = all_pads[len(v90):]
    rr = random.Random(9191)
    for mode in ("GT-only", "Random(RNG+GT)"):
        ok_cnt = 0
        for _ in range(10):
            jc.restore_mutable(jg, gj0, sn_v90)
            ctypes.c_uint32.from_address(sj0.base + sj0.A["gGlobalTimer"]).value = rr.randint(1000, 500000)
            if mode != "GT-only":
                ctypes.c_uint16.from_address(sj0.base + sj0.A["gRandomSeed16"]).value = rr.randint(0, 65535)
            for p in tail: gj0.step_game(p)
            if sj0.level == 6 and sj0.area == 2 and sj0.stars == 90 and sj0.course_stars[10] == 0x79:
                ok_cnt += 1
        print(f"Invariance {mode}: {ok_cnt}/10", flush=True)


if __name__ == "__main__":
    main()
