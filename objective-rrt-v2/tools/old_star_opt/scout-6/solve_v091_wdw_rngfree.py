#!/usr/bin/env python3
"""Solve V091 WDW:100c+S5 (100% GT-independent, wide-basin #211!) from chain/v090.m64
via v091_ckpt_111085.m64 (91c, 8/8 red coins, S5 spawned at (-770, -1600, 3600)):
  Wait out S5 spawn cutscene, then beam-search:
  1. s=163 yellow coin (-700, -2559, 1970) -> 92c
  2. s=63 3-coin cork box (-1180, -1945, -180) -> 95c
  3. s=64 3-coin cork box (-3690, -1151, 520) -> 98c
  4. s=65 3-coin cork box (-2930, -1000, 2560) -> 100c+ -> grab 100c star (89*, wdw=0x69)!
  5. S5 (-770, -1600, 3600) -> 90* wdw=0x79 -> Save Menu exit to L6A2 act=0x1926!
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

COIN163 = (-700.0, -2559.0, 1970.0)
COIN34  = (427.0, -2559.0, 1824.0)
BOX63   = (-1180.0, -1945.0, -180.0)
BOX64   = (-3690.0, -1151.0, 520.0)
BOX65   = (-2930.0, -1000.0, 2560.0)
STAR5   = (-770.0, -1600.0, 3600.0)


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def slot_alive(sj, slot):
    oa = sj.A["gObjectPool"] + slot * 0x260
    return bool(jc.read_u16(sj.base, oa + 0x74) & 1)


def slot_pos(sj, slot):
    oa = sj.A["gObjectPool"] + slot * 0x260
    ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
    oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
    oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
    return (ox, oy, oz)


def find_nearest_coin(sj, max_d=1200.0):
    pool = sj.A["gObjectPool"]
    best_d = max_d
    best_p = None
    mx, my, mz = sj.pos
    for i in range(240):
        oa = pool + i * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1):
            continue
        if jc.read_u32(sj.base, oa + 0x130) != 0x10:
            continue
        ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
        oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
        oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
        d = math.sqrt((ox - mx) ** 2 + (oy - my) ** 2 + (oz - mz) ** 2)
        if d < best_d:
            best_d = d
            best_p = (ox, oy, oz)
    return best_p, best_d


def find_nearest_star(sj, max_d=1600.0):
    pool = sj.A["gObjectPool"]
    best_d = max_d
    best_p = None
    mx, my, mz = sj.pos
    for i in range(240):
        oa = pool + i * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1):
            continue
        if jc.read_u32(sj.base, oa + 0x130) != 0x1000:
            continue
        ox = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0)))[0]
        oy = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA4)))[0]
        oz = struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA8)))[0]
        d = math.sqrt((ox - mx) ** 2 + (oy - my) ** 2 + (oz - mz) ** 2)
        if d < best_d:
            best_d = d
            best_p = (ox, oy, oz)
    return best_p, best_d


def run_macro(gj, sj, target, kind, n_frames=8):
    pads = []
    tx, ty, tz = target
    for k in range(n_frames):
        mx, my, mz = sj.pos
        dx, dz = tx - mx, tz - mz
        base_ang = math.atan2(dx, dz)
        btn = 0
        ang = base_ang
        mag = 127.0
        if kind == "run":
            pass
        elif kind == "run_l35":
            ang += 0.62
        elif kind == "run_r35":
            ang -= 0.62
        elif kind == "run_l75":
            ang += 1.31
        elif kind == "run_r75":
            ang -= 1.31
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
        elif kind == "lj_l30":
            ang += 0.52
            if k == 0: btn = 0x2000
            elif k in (1, 2): btn = 0xA000
        elif kind == "lj_r30":
            ang -= 0.52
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
        elif kind == "grab_throw":
            if k in (0, 4): btn = 0x4000
        elif kind == "punch":
            if k in (0, 3): btn = 0x4000
        elif kind == "jump_throw":
            if k < 2: btn = 0x8000
            elif k == 3: btn = 0x4000
        elif kind == "gp":
            if k < 2: btn = 0x8000
            elif k == 3: btn = 0x2000
        elif kind == "neutral_b":
            mag = 0.0
            if k in (0, 4): btn = 0x4000
        sx, sy = stick_for_angle(sj, ang, mag) if mag > 0 else (0, 0)
        p = GamePad(btn, sx, sy)
        gj.step_game(p)
        pads.append(p)
    return pads


def beam_search(jg, gj, sj, start_snap, target_fn, score_fn, done_fn, macros,
                max_steps=50, beam_w=24, step_f=8, grid_q=200.0, label="beam"):
    jc.restore_mutable(jg, gj, start_snap)
    beam = [(score_fn(sj), start_snap, [])]
    for step in range(max_steps):
        cands = []
        seen_grid = set()
        for _, snap, path in beam:
            jc.restore_mutable(jg, gj, snap)
            tgt = target_fn(sj)
            for mk in macros:
                jc.restore_mutable(jg, gj, snap)
                pads = run_macro(gj, sj, tgt, mk, n_frames=step_f)
                if sj.level != 11 or sj.area != 2:
                    continue
                if done_fn(sj):
                    print(f"  [{label}] DONE at step={step+1} (+{(step+1)*step_f}f)! c={sj.coins} st={sj.stars} pos={tuple(round(v,1) for v in sj.pos)}", flush=True)
                    return jc.dump_mutable(jg, gj), path + pads
                sc = score_fn(sj)
                gkey = (int(sj.pos[0] // grid_q), int(sj.pos[1] // 180.0), int(sj.pos[2] // grid_q), sj.coins, sj.stars, 1 if (sj.action & 0x00800000) else 0)
                cands.append((sc, gkey, jc.dump_mutable(jg, gj), path + pads))
        cands.sort(key=lambda t: t[0])
        next_beam = []
        for sc, gkey, sn, pa in cands:
            if gkey in seen_grid:
                continue
            seen_grid.add(gkey)
            next_beam.append((sc, sn, pa))
            if len(next_beam) >= beam_w:
                break
        if not next_beam:
            print(f"  [{label}] DEAD at step={step+1}!", flush=True)
            return None, None
        beam = next_beam
        if (step + 1) % 5 == 0:
            jc.restore_mutable(jg, gj, beam[0][1])
            print(f"  [{label}] step={step+1:2d} (+{(step+1)*step_f:3d}f) best_sc={beam[0][0]:8.1f} c={sj.coins} st={sj.stars} pos={tuple(round(v,0) for v in sj.pos)} act={sj.action:#x}", flush=True)
    jc.restore_mutable(jg, gj, beam[0][1])
    print(f"  [{label}] max_steps reached: c={sj.coins} st={sj.stars} pos={tuple(round(v,0) for v in sj.pos)}", flush=True)
    return beam[0][1], beam[0][2]


def main():
    hdr90, v90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
    _, ckpt = jc.load_m64(str(OUT_TOOLS / "v091_ckpt_111085.m64"))
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    gj = jg.create_game()
    sj = jc.FastState(gj, jc.JP)
    for p in ckpt:
        gj.step_game(p)

    # Wait out the 8-red-coin star spawn time-stop cutscene!
    pads_cut = []
    pos0 = sj.pos
    for _ in range(130):
        p = GamePad(0, 0, 0)
        gj.step_game(p); pads_cut.append(p)
        if abs(sj.pos[0] - pos0[0]) > 0.1 or abs(sj.pos[1] - pos0[1]) > 0.1:
            break
    print(f"After S5 spawn cutscene (+{len(pads_cut)}f): c={sj.coins} st={sj.stars} pos={tuple(round(v,1) for v in sj.pos)} act={sj.action:#x}", flush=True)
    snap = jc.dump_mutable(jg, gj)
    all_pads = list(ckpt) + pads_cut

    macros_nav = [
        "run", "run_l35", "run_r35", "run_l75", "run_r75",
        "jump", "jump_l45", "jump_r45", "longjump", "lj_l30", "lj_r30",
        "dive", "sideflip", "wallkick", "grab_throw", "punch", "jump_throw",
    ]
    macros_box = [
        "run", "run_l35", "run_r35", "jump", "longjump",
        "dive", "sideflip", "grab_throw", "punch", "jump_throw", "gp", "neutral_b",
    ]

    # Step 1: Grab yellow coin s=163 (-700, -2559, 1970) -> 92c!
    snap, p_s = beam_search(
        jg, gj, sj, snap,
        target_fn=lambda st: COIN163,
        score_fn=lambda st: (20000.0 if st.stars >= 89 else 0.0) - 2000.0 * st.coins + math.dist(st.pos, COIN163),
        done_fn=lambda st: st.coins >= 92 and st.stars == 88,
        macros=macros_nav, max_steps=25, beam_w=20, step_f=6, grid_q=180.0, label="S1_C163",
    )
    assert snap is not None
    all_pads.extend(p_s)

    # Step 2..4: Break cork boxes s=63, s=64, s=65 (3 coins each -> 95c -> 98c -> 101c!)
    for box_slot, box_xyz, target_c, lbl in [
        (63, BOX63, 95, "S2_BOX63"),
        (64, BOX64, 98, "S3_BOX64"),
        (65, BOX65, 100, "S4_BOX65"),
    ]:
        # First reach & shatter the cork box (or hit target_c directly)
        def mk_tgt(sl, bxyz):
            def _t(st):
                if not slot_alive(st, sl):
                    cp, _ = find_nearest_coin(st, max_d=1400.0)
                    return cp if cp is not None else bxyz
                return slot_pos(st, sl)
            return _t

        def mk_sc(sl, bxyz):
            def _s(st):
                pen = 20000.0 if (st.stars >= 89 and st.coins < 100) else 0.0
                alive = slot_alive(st, sl)
                if not alive:
                    cp, cd = find_nearest_coin(st, max_d=1400.0)
                    return pen - 3000.0 - 1500.0 * st.coins + (cd if cp is not None else 0.0)
                bp = slot_pos(st, sl)
                d = math.sqrt((st.pos[0] - bp[0]) ** 2 + 1.8 * (st.pos[1] - bp[1]) ** 2 + (st.pos[2] - bp[2]) ** 2)
                hold_bonus = -500.0 if (st.action & 0x00800000) else 0.0
                return pen - 1500.0 * st.coins + d + hold_bonus
            return _s

        snap, p_s = beam_search(
            jg, gj, sj, snap,
            target_fn=mk_tgt(box_slot, box_xyz),
            score_fn=mk_sc(box_slot, box_xyz),
            done_fn=(lambda tc: lambda st: st.coins >= tc and st.stars == 88)(target_c),
            macros=macros_nav, max_steps=55, beam_w=24, step_f=8, grid_q=180.0, label=lbl,
        )
        assert snap is not None
        all_pads.extend(p_s)

    # Grab 100c star right where it spawned!
    def tgt_100star(st):
        sp, _ = find_nearest_star(st, max_d=1800.0)
        return sp if sp is not None else (st.pos[0], st.pos[1] + 200.0, st.pos[2])

    def sc_100star(st):
        if st.stars >= 89 and (st.course_stars[10] & 0x40):
            return -100000.0
        sp, sd = find_nearest_star(st, max_d=1800.0)
        return sd if sp is not None else 5000.0

    snap, p_s = beam_search(
        jg, gj, sj, snap,
        target_fn=tgt_100star,
        score_fn=sc_100star,
        done_fn=lambda st: st.stars == 89 and (st.course_stars[10] & 0x40) != 0,
        macros=macros_box, max_steps=25, beam_w=20, step_f=6, grid_q=100.0, label="S5_GRAB100",
    )
    assert snap is not None
    all_pads.extend(p_s)

    # Wait out 100c no-exit star dance
    jc.restore_mutable(jg, gj, snap)
    pads_dance = []
    for _ in range(95):
        if sj.action not in (0x1307, 0x1302, 0x1303):
            break
        p = GamePad(0, 0, 0)
        gj.step_game(p); pads_dance.append(p)
    all_pads.extend(pads_dance)
    snap = jc.dump_mutable(jg, gj)
    print(f"After 100c dance (+{len(pads_dance)}f): c={sj.coins} st={sj.stars} wdw={sj.course_stars[10]:#04x} act={sj.action:#x} pos={tuple(round(v,1) for v in sj.pos)}", flush=True)

    # Grab S5 (-770, -1600, 3600)!
    snap, p_s = beam_search(
        jg, gj, sj, snap,
        target_fn=lambda st: STAR5,
        score_fn=lambda st: -100000.0 if (st.stars == 90 and st.course_stars[10] == 0x79) else math.sqrt((st.pos[0] - STAR5[0]) ** 2 + 1.8 * (st.pos[1] - STAR5[1]) ** 2 + (st.pos[2] - STAR5[2]) ** 2),
        done_fn=lambda st: st.stars == 90 and st.course_stars[10] == 0x79,
        macros=macros_nav, max_steps=50, beam_w=24, step_f=8, grid_q=180.0, label="S6_STAR5",
    )
    assert snap is not None
    all_pads.extend(p_s)

    # Save Menu exit to L6A2 act=0x1926!
    jc.restore_mutable(jg, gj, snap)
    pads_exit = []
    for k in range(450):
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        gj.step_game(p); pads_exit.append(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926:
            break
    all_pads.extend(pads_exit)
    assert sj.level == 6 and sj.area == 2 and sj.stars == 90 and sj.course_stars[10] == 0x79

    out_path = OUT_RUNS / "v091_wdw_100c_s5_opt.m64"
    jc.save_m64(str(out_path), hdr90, all_pads)

    # Full Frame-0 continuous verification!
    gv = jg.create_game(); sv = jc.FastState(gv, jc.JP)
    mc = 0
    for i, p in enumerate(all_pads):
        gv.step_game(p)
        if i >= len(v90) and sv.coins > mc:
            mc = sv.coins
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

    # Invariance test: 10 GT-only + 10 random (RNG+GT) at len(v90)
    gt_ok = 0; both_ok = 0
    gv2 = jg.create_game(); sv2 = jc.FastState(gv2, jc.JP)
    for p in v90: gv2.step_game(p)
    snap_v90 = jc.dump_mutable(jg, gv2)
    rr = random.Random(9191)
    for _ in range(10):
        jc.restore_mutable(jg, gv2, snap_v90)
        ctypes.c_uint32.from_address(sv2.base + sv2.A["gGlobalTimer"]).value = (sv2.gt + rr.randint(1, 5000)) & 0xFFFFFFFF
        mc2 = 0
        for p in all_pads[len(v90):]:
            gv2.step_game(p)
            if sv2.coins > mc2: mc2 = sv2.coins
        if sv2.level == 6 and sv2.area == 2 and sv2.stars == 90 and sv2.course_stars[10] == 0x79 and mc2 >= 100:
            gt_ok += 1
        jc.restore_mutable(jg, gv2, snap_v90)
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
