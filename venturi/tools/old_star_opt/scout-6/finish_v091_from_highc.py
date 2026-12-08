#!/usr/bin/env python3
"""Finish V091 WDW:100c+S5 from v091_highc_ckpt.m64[:-10] (c=91, 7/8 red coins, df=+10f, 100% GT-independent!):
  1. Sweep all 6 flat-floor yellow coins (y=-2559) before any despawn -> 97c!
  2. Grab permanent CoinFormation s=76 coins at (1089, -1279, 648..968) -> 99c!
  3. Grab Red Coin #8 s=57 (-780, -2155, 2860) -> 101c! (Triggers 100c star + S5 spawn simultaneously!)
  4. Wait out S5 spawn cutscene, grab 100c star (89* wdw=0x69), dismiss 0x1307 dialog with A presses!
  5. Grab S5 (-770, -1600, 3600) -> 90* wdw=0x79 -> Save Menu exit to L6A2 act=0x1926!
  6. Full Frame-0 continuous JP verification + 10/10 GT-only invariance check!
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
STAR5 = (-770.0, -1600.0, 3600.0)
CF76 = (1089.0, -1279.0, 808.0)


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return max(-127, min(127, int(round(mag * math.sin(rel))))), max(-127, min(127, int(round(-mag * math.cos(rel)))))


def scan_wdw(sj):
    pool = sj.A["gObjectPool"]
    mx, my, mz = sj.pos
    ycoins, rcoins, stars = [], [], []
    for i in range(240):
        oa = pool + i * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        bhv = jc.read_u32(sj.base, oa + 0x20C)
        it = jc.read_u32(sj.base, oa + 0x130)
        ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
        oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
        oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
        d = math.dist((mx, my, mz), (ox, oy, oz))
        if bhv == RED_BHV:
            rcoins.append((d, (ox, oy, oz), i))
        elif it == 0x10:
            ycoins.append((d, (ox, oy, oz), i))
        elif it == 0x1000:
            stars.append((d, (ox, oy, oz), i))
    ycoins.sort(key=lambda t: t[0])
    rcoins.sort(key=lambda t: t[0])
    stars.sort(key=lambda t: t[0])
    return ycoins, rcoins, stars


def run_macro(gj, sj, tgt, kind, n_f=7):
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
        elif kind == "wallkick":
            if k in (0, 2, 4, 6): btn = 0x8000
        sx, sy = stick_for_angle(sj, ang, 127.0)
        p = GamePad(btn, sx, sy)
        gj.step_game(p); pads.append(p)
    return pads


def main():
    hdr90, v90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
    _, ckpt_full = jc.load_m64(str(OUT_TOOLS / "v091_highc_ckpt.m64"))
    ckpt = list(ckpt_full[:-65])
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    gj = jg.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in ckpt:
        gj.step_game(p)
    print(f"Start ckpt[:-65]: len={len(ckpt)} lv={sj.level}.{sj.area} c={sj.coins} st={sj.stars} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
    snap_cur = jc.dump_mutable(jg, gj)
    all_pads = list(ckpt)

    macros_nav = ["run", "run_l40", "run_r40", "run_l85", "run_r85", "jump", "jump_l45", "jump_r45", "longjump", "dive", "sideflip", "wallkick"]

    def reach_and_gain_coin(cur_snap, tgt_xyz, max_steps=35, step_f=7, label="coin"):
        jc.restore_mutable(jg, gj, cur_snap)
        c0 = sj.coins
        beam = [(0.0, cur_snap, [])]
        for step in range(max_steps):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                for mk in macros_nav:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_macro(gj, sj, tgt_xyz, mk, n_f=step_f)
                    if sj.level != 11 or sj.area != 2: continue
                    # Avoid accidentally grabbing Red Coin #8 too early if label != 'red8'
                    if label != "red8":
                        _, rc2, _ = scan_wdw(sj)
                        if not rc2: continue
                    if sj.coins > c0:
                        print(f"  [{label}] c={c0}->{sj.coins} (+{(step+1)*step_f}f) pos={tuple(round(x) for x in sj.pos)}", flush=True)
                        return jc.dump_mutable(jg, gj), pa + ps
                    d = math.sqrt((sj.pos[0]-tgt_xyz[0])**2 + 1.8*(sj.pos[1]-tgt_xyz[1])**2 + (sj.pos[2]-tgt_xyz[2])**2)
                    gk = (int(sj.pos[0]//160), int(sj.pos[1]//150), int(sj.pos[2]//160))
                    cands.append((d, gk, jc.dump_mutable(jg, gj), pa + ps))
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= 24: break
            if not beam: break
        return None, None

    # Step 1: Sweep all nearby flat-floor yellow coins (y < -2000) while c < 98!
    while True:
        jc.restore_mutable(jg, gj, snap_cur)
        if sj.coins >= 98:
            break
        ycoins, rcoins, _ = scan_wdw(sj)
        floor_c = [c for c in ycoins if c[1][1] < -2000.0]
        if not floor_c:
            break
        tgt = floor_c[0][1]
        sn_n, ps_n = reach_and_gain_coin(snap_cur, tgt, max_steps=30, step_f=7, label=f"FLOOR_{sj.coins}")
        if sn_n is None:
            break
        snap_cur = sn_n; all_pads.extend(ps_n)

    # Step 2: If c < 98, climb up to permanent CoinFormation s=76 at (1089, -1279, 648..968) (+2c)!
    while True:
        jc.restore_mutable(jg, gj, snap_cur)
        if sj.coins >= 98:
            break
        ycoins, _, _ = scan_wdw(sj)
        # Prefer any spawned coin near CF76, else approach CF76 directly so it spawns!
        cf_c = [c for c in ycoins if c[1][0] > 500.0 and c[1][1] > -1600.0]
        tgt = cf_c[0][1] if cf_c else CF76
        sn_n, ps_n = reach_and_gain_coin(snap_cur, tgt, max_steps=50, step_f=8, label=f"CF76_{sj.coins}")
        if sn_n is None:
            # Try s=117 (-770, -306, 3140) if needed!
            sn_n, ps_n = reach_and_gain_coin(snap_cur, (-770.0, -306.0, 3140.0), max_steps=50, step_f=8, label=f"HIGH117_{sj.coins}")
            assert sn_n is not None, f"Could not reach 98c (stuck at c={sj.coins})!"
        snap_cur = sn_n; all_pads.extend(ps_n)

    jc.restore_mutable(jg, gj, snap_cur)
    print(f"Ready for Red Coin #8! c={sj.coins} st={sj.stars} pos={tuple(round(x) for x in sj.pos)}", flush=True)

    # Step 3: Grab Red Coin #8 s=57 (-780, -2155, 2860) -> hits >= 100c AND spawns S5!
    _, rcoins, _ = scan_wdw(sj)
    assert rcoins, "Red Coin #8 missing!"
    tgt_r8 = rcoins[0][1]
    sn_n, ps_n = reach_and_gain_coin(snap_cur, tgt_r8, max_steps=55, step_f=8, label="red8")
    assert sn_n is not None
    snap_cur = sn_n; all_pads.extend(ps_n)

    # Wait out S5 spawn cutscene, then grab 100c star (89* wdw=0x69) & dismiss 0x1307 dialog!
    jc.restore_mutable(jg, gj, snap_cur)
    pos0 = sj.pos
    for _ in range(130):
        p = GamePad(0, 0, 0); gj.step_game(p); all_pads.append(p)
        if sj.course_stars[10] & 0x40:
            break
        if abs(sj.pos[0] - pos0[0]) > 0.1 or abs(sj.pos[1] - pos0[1]) > 0.1:
            break
    snap_cur = jc.dump_mutable(jg, gj)
    if not (sj.course_stars[10] & 0x40):
        beam = [(0.0, snap_cur, [])]
        got100 = None
        for step in range(30):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                jc.restore_mutable(jg, gj, sn)
                _, _, st_l = scan_wdw(sj)
                # Nearest star that is NOT S5 (-770,-1600,3600) and NOT S6 (2180,-840,3720)
                c100 = [s for s in st_l if math.dist(s[1], STAR5) > 250.0 and math.dist(s[1], (2180.0, -840.0, 3720.0)) > 250.0]
                tgt = c100[0][1] if c100 else (sj.pos[0], sj.pos[1] + 200.0, sj.pos[2])
                for mk in ("run", "jump", "run_l40", "run_r40", "jump_l45", "jump_r45", "sideflip"):
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_macro(gj, sj, tgt, mk, n_f=5)
                    if sj.level != 11 or sj.area != 2: continue
                    if sj.course_stars[10] & 0x40:
                        got100 = (jc.dump_mutable(jg, gj), pa + ps); break
                    d = math.dist(sj.pos, tgt)
                    gk = (int(sj.pos[0]//120), int(sj.pos[1]//120), int(sj.pos[2]//120))
                    cands.append((d, gk, jc.dump_mutable(jg, gj), pa + ps))
                if got100: break
            if got100: break
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= 24: break
        assert got100 is not None, "Could not grab 100c star!"
        snap_cur, ps100 = got100; all_pads.extend(ps100)

    # Dismiss 100c star no-exit dialog (0x1307 / 0x1904) with A presses!
    jc.restore_mutable(jg, gj, snap_cur)
    for k in range(110):
        if sj.action not in (0x1307, 0x1904, 0x1302, 0x1303):
            break
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"After 100c star + dialog: c={sj.coins} st={sj.stars} wdw={sj.course_stars[10]:#04x} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    # Step 4: Grab S5 (-770, -1600, 3600) -> 90* wdw=0x79!
    beam = [(0.0, snap_cur, [])]
    got_s5 = None
    for step in range(45):
        cands = []; seen_g = set()
        for _, sn, pa in beam:
            for mk in macros_nav:
                jc.restore_mutable(jg, gj, sn)
                ps = run_macro(gj, sj, STAR5, mk, n_f=8)
                if sj.level != 11 or sj.area != 2: continue
                if sj.stars == 90 and sj.course_stars[10] == 0x79:
                    got_s5 = (jc.dump_mutable(jg, gj), pa + ps)
                    print(f"  [S5 GRABBED!] (+{(step+1)*8}f) st={sj.stars} wdw={sj.course_stars[10]:#04x}", flush=True)
                    break
                d = math.sqrt((sj.pos[0]-STAR5[0])**2 + 1.8*(sj.pos[1]-STAR5[1])**2 + (sj.pos[2]-STAR5[2])**2)
                gk = (int(sj.pos[0]//150), int(sj.pos[1]//140), int(sj.pos[2]//150))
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

    # Step 5: Save Menu exit to L6A2 act=0x1926!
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
    print(f"*** FRAME-0 VERIFIED: {out_path.name} ***", flush=True)
    print(f"  len={len(all_pads)} dur={dur}f vs US 2089f -> DELTA = {dur-2089:+d}f!! pref({len(v90)})={pref_ok}", flush=True)
    print(f"  hdr=({hdr_crc:#010x},{hdr_cc:#06x}) max_c={mc} exit: lv={sv.level}.{sv.area} st={sv.stars} wdw={sv.course_stars[10]:#04x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
    print("============================================================", flush=True)
    assert pref_ok and sv.level == 6 and sv.area == 2 and sv.stars == 90 and sv.course_stars[10] == 0x79 and mc >= 100

    # 10/10 GT-only + Random(RNG+GT) invariance check at len(v90)!
    gv2 = jg.create_game(); sv2 = jc.FastState(gv2, jc.JP)
    for p in v90: gv2.step_game(p)
    sn90 = jc.dump_mutable(jg, gv2)
    gt_ok = 0; both_ok = 0; rr = random.Random(9191)
    for _ in range(10):
        jc.restore_mutable(jg, gv2, sn90)
        ctypes.c_uint32.from_address(sv2.base + sv2.A["gGlobalTimer"]).value = (sv2.gt + rr.randint(1, 5000)) & 0xFFFFFFFF
        mc2 = 0
        for p in all_pads[len(v90):]:
            gv2.step_game(p)
            if sv2.coins > mc2: mc2 = sv2.coins
        if sv2.level == 6 and sv2.area == 2 and sv2.stars == 90 and sv2.course_stars[10] == 0x79 and mc2 >= 100:
            gt_ok += 1
        jc.restore_mutable(jg, gv2, sn90)
        ctypes.c_uint16.from_address(sv2.base + sv2.A["gRandomSeed16"]).value = rr.randint(0, 65535)
        ctypes.c_uint32.from_address(sv2.base + sv2.A["gGlobalTimer"]).value = (sv2.gt + rr.randint(1, 5000)) & 0xFFFFFFFF
        mc2 = 0
        for p in all_pads[len(v90):]:
            gv2.step_game(p)
            if sv2.coins > mc2: mc2 = sv2.coins
        if sv2.level == 6 and sv2.area == 2 and sv2.stars == 90 and sv2.course_stars[10] == 0x79 and mc2 >= 100:
            both_ok += 1
    print(f"Invariance check: GT-only={gt_ok}/10, Random(RNG+GT)={both_ok}/10", flush=True)


if __name__ == "__main__":
    main()
