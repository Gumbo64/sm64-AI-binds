#!/usr/bin/env python3
"""Boost L11A1 coins from 57 -> 60..65 via BOX54 (+3c) + high-water diamond s=78 (y=2560 -> water=2816!)
+ optional CF57 (+5c -> 65c), then water-jump over the NE Downtown Enclosure wall (x=3482, y=3072, z=-3327)
into the vertical water shaft (4100, -1100, -3327) and swim west to SURFACE_INSTANT_WARP_1C (350, -1100, -3327)
-> L11A2! Saves v091_a2_65c_ckpt.m64!
"""
import math
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"


def clamp_s(v):
    return max(-127, min(127, int(round(v))))


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return clamp_s(mag * math.sin(rel)), clamp_s(-mag * math.cos(rel))


def slot_alive(sj, slot):
    oa = sj.A["gObjectPool"] + slot * 0x260
    flags = jc.read_u16(sj.base, oa + 0x74)
    act = jc.read_u32(sj.base, oa + 0x14C)
    return bool(flags & 1) and act == 2


def scan_coins_a1(sj):
    pool = sj.A["gObjectPool"]
    mx, my, mz = sj.pos
    yc = []
    for i in range(240):
        oa = pool + i * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        it = jc.read_u32(sj.base, oa + 0x130)
        if it == 0x10:
            ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
            oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
            oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
            yc.append((math.dist((mx, my, mz), (ox, oy, oz)), (ox, oy, oz), i))
    yc.sort(key=lambda t: t[0])
    return yc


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
            btn = 0x8000 if (k in (0, 3, 6)) else 0
            if kind in ("jump", "sideflip", "backflip"):
                # Water-jump out of surface toward target!
                sy = -127; btn = 0x8000 if k < 4 else 0
            elif kind == "swim_jump_out":
                # Surface water-jump in camera direction!
                sx, sy = stick_for_angle(sj, tgt_yaw, 127.0)
                btn = 0x8000 if k < 4 else 0
            elif kind == "wk_nw_corner":
                # Swim/jump into north wall z=-3839 then press A to wall-kick SE over x=3482!
                sx, sy = stick_for_angle(sj, math.atan2(0.35, -0.94), 127.0)
                btn = 0x8000 if (k in (0, 2, 4)) else 0
            elif kind in ("dive", "longjump"):
                sy = 127; btn = 0x8000 if (k in (0, 2, 4, 6)) else 0
            elif kind == "run_l40":
                sx = -127
            elif kind == "run_r40":
                sx = 127
            p = GamePad(btn, sx, sy)
        else:
            ang = math.atan2(dx, dz)
            btn = 0
            if kind == "run": pass
            elif kind == "run_l40": ang += 0.7
            elif kind == "run_r40": ang -= 0.7
            elif kind == "run_l85": ang += 1.48
            elif kind == "run_r85": ang -= 1.48
            elif kind in ("jump", "swim_jump_out"):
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
            elif kind == "wk_nw_corner":
                # Airborne toward z=-3839 (north wall) then press A every 2f to wall-kick SE over x=3482!
                ang = math.atan2(0.35, -0.94)
                if k in (0, 1, 2, 3, 4): btn = 0x8000 if (k % 2 == 0) else 0
            elif kind == "backflip":
                if k == 0: btn = 0x2000
                elif k < 5: btn = 0xA000
                ang += math.pi
            sx, sy = stick_for_angle(sj, ang, 127.0)
            p = GamePad(btn, sx, sy)
        gj.step_game(p); pads.append(p)
    return pads


def main():
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr90, v90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
    _, highc = jc.load_m64(str(OUT_TOOLS / "v091_highc_ckpt.m64"))

    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    j_cut = 141416
    for idx in range(j_cut):
        gj.step_game(highc[idx])
    print(f"L11A1 cut at j={j_cut}: c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)} act={sj.action:#x}", flush=True)
    snap_cur = jc.dump_mutable(jg, gj)
    all_pads = list(highc[:j_cut])

    macros = ["run", "run_l40", "run_r40", "run_l85", "run_r85", "jump", "jump_l45", "jump_r45", "longjump", "dive", "sideflip", "wallkick", "backflip", "swim_jump_out", "wk_nw_corner"]

    def beam_to(cur_snap, tgt_fn, score_fn, done_fn, max_steps=60, step_f=8, beam_w=24, area_req=1, label="b"):
        jc.restore_mutable(jg, gj, cur_snap)
        beam = [(score_fn(sj), cur_snap, [])]
        for step in range(max_steps):
            cands = []; seen_g = set()
            for _, sn, pa in beam:
                jc.restore_mutable(jg, gj, sn)
                tgt = tgt_fn(sj)
                for mk in macros:
                    jc.restore_mutable(jg, gj, sn)
                    ps = run_macro(gj, sj, tgt, mk, n_f=step_f)
                    if sj.level != 11 or (area_req is not None and sj.area != area_req): continue
                    if done_fn(sj):
                        print(f"  [{label}] DONE at step={step+1} (+{(step+1)*step_f}f)! lv={sj.level}.{sj.area} c={sj.coins} pos={tuple(round(x) for x in sj.pos)}", flush=True)
                        return jc.dump_mutable(jg, gj), pa + ps
                    sc = score_fn(sj)
                    gk = (int(sj.pos[0]//180), int(sj.pos[1]//160), int(sj.pos[2]//180), sj.coins)
                    cands.append((sc, gk, jc.dump_mutable(jg, gj), pa + ps))
            cands.sort(key=lambda t: t[0])
            beam = []
            for sc, gk, sn, pa in cands:
                if gk in seen_g: continue
                seen_g.add(gk); beam.append((sc, sn, pa))
                if len(beam) >= beam_w: break
            if not beam: break
            if (step + 1) % 10 == 0:
                jc.restore_mutable(jg, gj, beam[0][1])
                print(f"  [{label}] step={step+1:2d} (+{(step+1)*step_f:3d}f) c={sj.coins} pos={tuple(round(x) for x in sj.pos)} act={sj.action:#x}", flush=True)
        return None, None

    # 1. Break 3-coin ! box s=54 (-2200, 3060, -3700) + wait 18f + sweep its 3 coins (57 -> 60c)!
    BOX54 = (-2200.0, 3060.0, -3700.0)
    sn_n, ps_n = beam_to(
        snap_cur,
        tgt_fn=lambda st: BOX54,
        score_fn=lambda st: (-8000.0 if not slot_alive(st, 54) else 0.0) - 500.0 * st.coins + math.dist(st.pos, BOX54),
        done_fn=lambda st: not slot_alive(st, 54),
        max_steps=45, step_f=8, beam_w=24, area_req=1, label="BOX54",
    )
    assert sn_n is not None
    snap_cur = sn_n; all_pads.extend(ps_n)
    jc.restore_mutable(jg, gj, snap_cur)
    for _ in range(18):
        p0 = GamePad(0, 0, 0); gj.step_game(p0); all_pads.append(p0)
    snap_cur = jc.dump_mutable(jg, gj)
    for _ in range(4):
        jc.restore_mutable(jg, gj, snap_cur)
        yc = [c for c in scan_coins_a1(sj) if c[0] < 900.0]
        if not yc: break
        cb = sj.coins
        sn_c, ps_c = beam_to(
            snap_cur,
            tgt_fn=lambda st, p0=yc[0][1]: p0,
            score_fn=lambda st, p0=yc[0][1]: -2000.0 * st.coins + math.dist(st.pos, p0),
            done_fn=lambda st, c0=cb: st.coins > c0,
            max_steps=20, step_f=6, beam_w=20, area_req=1, label=f"B54_C{cb}",
        )
        if sn_c is None: break
        snap_cur = sn_c; all_pads.extend(ps_c)

    # 2. Touch high water-level diamond s=78 (1920, 2560, -3583) to raise water to y=2816!
    DIAM78 = (1920.0, 2560.0, -3583.0)
    def diam78_active(st):
        return jc.read_u32(st.base, st.A["gObjectPool"] + 78 * 0x260 + 0x14C) == 2
    sn_n, ps_n = beam_to(
        snap_cur,
        tgt_fn=lambda st: DIAM78,
        score_fn=lambda st: (-10000.0 if diam78_active(st) else 0.0) + math.dist(st.pos, DIAM78),
        done_fn=diam78_active,
        max_steps=55, step_f=8, beam_w=24, area_req=1, label="DIAM78",
    )
    assert sn_n is not None, "Could not reach water diamond s=78!"
    snap_cur = sn_n; all_pads.extend(ps_n)
    # Wait 60 frames for water level to rise all the way up to y=2816!
    jc.restore_mutable(jg, gj, snap_cur)
    for _ in range(65):
        p0 = GamePad(0, 0, 0); gj.step_game(p0); all_pads.append(p0)
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"After DIAM78 rise: c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)} act={sj.action:#x}", flush=True)

    # 3. Sweep 5-coin line s=57 (740, 3072, -3560) now that water is at y=2816 (60 -> 65c)!
    CF57 = (740.0, 3072.0, -3560.0)
    for _ in range(6):
        jc.restore_mutable(jg, gj, snap_cur)
        if sj.coins >= 65: break
        yc = [c for c in scan_coins_a1(sj) if math.dist(c[1], CF57) < 900.0]
        tgt = yc[0][1] if yc else CF57
        cb = sj.coins
        sn_c, ps_c = beam_to(
            snap_cur,
            tgt_fn=lambda st, p0=tgt: p0,
            score_fn=lambda st, p0=tgt: -2000.0 * st.coins + math.dist(st.pos, p0),
            done_fn=lambda st, c0=cb: st.coins > c0,
            max_steps=40, step_f=8, beam_w=24, area_req=1, label=f"CF57_C{cb}",
        )
        if sn_c is None: break
        snap_cur = sn_c; all_pads.extend(ps_c)

    jc.restore_mutable(jg, gj, snap_cur)
    jc.save_m64(str(OUT_TOOLS / "v091_a1_65c_ckpt.m64"), hdr90, all_pads)
    print(f"Saved v091_a1_65c_ckpt.m64! len={len(all_pads)} c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    # 4a. Swim to NW corner of NE Downtown Enclosure (x=3400, y=2600, z=-3790) right against north wall z=-3839!
    sn_n, ps_n = beam_to(
        snap_cur,
        tgt_fn=lambda st: (3380.0, 2650.0, -3790.0),
        score_fn=lambda st: math.dist(st.pos, (3380.0, 2650.0, -3790.0)),
        done_fn=lambda st: st.pos[0] > 3250.0 and st.pos[2] < -3650.0 and st.pos[1] > 2450.0,
        max_steps=65, step_f=8, beam_w=24, area_req=1, label="NW_CORNER",
    )
    assert sn_n is not None, "Could not reach NW corner!"
    snap_cur = sn_n; all_pads.extend(ps_n)

    # 4b. Water-jump into north wall z=-3839 & wall-kick SE over x=3482, y=3072 wall into x > 3620!
    sn_n, ps_n = beam_to(
        snap_cur,
        tgt_fn=lambda st: (3750.0, 3200.0, -3650.0),
        score_fn=lambda st: (-20000.0 if (st.pos[0] > 3620.0 and -3839.0 < st.pos[2] < -2815.0) else 0.0)
            - 2.5 * st.pos[1] + 0.8 * max(0.0, 3650.0 - st.pos[0]) + 0.5 * abs(st.pos[2] - (-3740.0)),
        done_fn=lambda st: st.area == 2 or (st.pos[0] > 3620.0 and -3839.0 < st.pos[2] < -2815.0),
        max_steps=60, step_f=5, beam_w=32, area_req=None, label="OVER_CAGE_WALL",
    )
    assert sn_n is not None, "Could not jump over NE cage wall!"
    snap_cur = sn_n; all_pads.extend(ps_n)

    # 5. Inside the NE Downtown Enclosure (x in [3623..4569], z in [-3800..-2854]), swim DOWN to y=-1100
    #    then WEST through the tunnel to SURFACE_INSTANT_WARP_1C (350, -1100, -3327) -> L11A2!
    jc.restore_mutable(jg, gj, snap_cur)
    if sj.area != 2:
        sn_n, ps_n = beam_to(
            snap_cur,
            tgt_fn=lambda st: (4100.0, -1100.0, -3327.0) if st.pos[1] > -700.0 else (350.0, -1100.0, -3327.0),
            score_fn=lambda st: (-30000.0 if st.area == 2 else 0.0)
                + (math.dist(st.pos, (4100.0, -1100.0, -3327.0)) + 4000.0 if st.pos[1] > -700.0 else math.dist(st.pos, (350.0, -1100.0, -3327.0))),
            done_fn=lambda st: st.area == 2,
            max_steps=110, step_f=8, beam_w=24, area_req=None, label="TUNNEL_WARP",
        )
        assert sn_n is not None, "Could not swim through NE tunnel warp!"
        snap_cur = sn_n; all_pads.extend(ps_n)

    jc.restore_mutable(jg, gj, snap_cur)
    print(f"ARRIVED IN L11A2!! len={len(all_pads)} c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)} act={sj.action:#x}", flush=True)
    jc.save_m64(str(OUT_TOOLS / "v091_a2_65c_ckpt.m64"), hdr90, all_pads)
    print("Saved v091_a2_65c_ckpt.m64!", flush=True)


if __name__ == "__main__":
    main()
