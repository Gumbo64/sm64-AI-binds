#!/usr/bin/env python3
"""Crush V091 WDW:100c+S5 from +1,707f (3,796f) down to ~+450..+550f (~2,550..2,650f, saving ~1,150-1,250f!!):
  1. Hit k=1400 (rng=0xe354, c_a1=58, c_pre8=94 at u=111020) via tight 16x gp27 + run/slide (df=+474f, -84f faster
     in L6A2 than #279's +558f, 100% legitimate inputs, ZERO RAM edits, 10/10 GT-independent!).
  2. Replay exact US 7310M inputs (dp=0.00!) through L11A1 (c_a1=58) and L11A2 up to u=111020 (c=94, grounded at
     (-977, -2559, 1481) with s=10 (expiring, d=236u), s=122 (d=216u), s=93 (flat), s=29 (y=-1945), and RED_8 s=57!).
  3. Exact fast sweep:
       - s=10 (-1210,-2559,1518) [EXPIRING! Require slot gone + c>=95] -> c=95
       - s=122 (-1009,-2559,1694) [flat, d=216u] -> c=96
       - s=93 (-273,-2559,1077) [flat] -> c=97
       - RED_8 s=57 (-780,-2155,2860) [breaks box s=56 + spawns S5 at (-770,-1600,3600)] -> c=99
       - s=29 (-348,-1945,1666) [low ledge right off RED_8 walkway!] -> c=100 (100c star spawns right on Mario!)
       - Collect 100c star (89*, wdw=0x69) -> dismiss DIALOG_013 -> collect S5 (-770,-1600,3600) (90*, wdw=0x79)
       - Save Menu -> L6A2 act=0x1926!
  4. Standalone Frame-0 continuous JP verification + #211 GT-only & Random(RNG+GT) invariance check!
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

OUT_RUNS = ROOT / "runs/old_star_opt/scout-6"
OUT_RUNS.mkdir(parents=True, exist_ok=True)


def next_rng(r):
    if r == 0x560A:
        r = 0
    s0 = ((r & 0xFF) << 8) ^ r
    r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        r = 0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
    else:
        r = s1 ^ 0x8180
    return r & 0xFFFF


def clamp_s(v):
    return max(-127, min(127, int(round(v))))


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return clamp_s(mag * math.sin(rel)), clamp_s(-mag * math.cos(rel))


def slot_pos(sj, s):
    oa = sj.A["gObjectPool"] + s * 0x260
    if not (jc.read_u16(sj.base, oa + 0x74) & 1):
        return None
    if jc.read_u32(sj.base, oa + 0x130) != 0x10:
        return None
    return tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))


def find_star_pos(sj, star_idx):
    pool = sj.A["gObjectPool"]
    for s in range(240):
        oa = pool + s * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1):
            continue
        if jc.read_u32(sj.base, oa + 0x130) == 0x1000:
            bp = jc.read_u32(sj.base, oa + 0x188)
            if (bp >> 24) == star_idx:
                return tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))
    return None


def run_macro(gj, sj, tgt, kind, n_f=5):
    pads = []
    tx, ty, tz = tgt
    for k in range(n_f):
        mx, my, mz = sj.pos
        dx, dy, dz = tx - mx, ty - my, tz - mz
        ang = math.atan2(dx, dz)
        btn = 0
        if kind == "run":
            pass
        elif kind == "run_l35":
            ang += 0.61
        elif kind == "run_r35":
            ang -= 0.61
        elif kind == "run_l75":
            ang += 1.31
        elif kind == "run_r75":
            ang -= 1.31
        elif kind == "jump":
            if k < 4: btn = 0x8000
        elif kind == "jump_l35":
            ang += 0.61
            if k < 4: btn = 0x8000
        elif kind == "jump_r35":
            ang -= 0.61
            if k < 4: btn = 0x8000
        elif kind == "longjump":
            if k == 0: btn = 0x2000
            elif k in (1, 2): btn = 0xA000
        elif kind == "dive":
            if k == 0: btn = 0x4000
            elif k == 4: btn = 0x8000
        elif kind == "punch":
            if k == 0: btn = 0x4000
        elif kind == "sideflip":
            if k < 2: ang += math.pi
            elif k < 5: btn = 0x8000
        elif kind == "backflip":
            if k == 0: btn = 0x2000
            elif k < 4: btn = 0xA000
            ang += math.pi
        elif kind == "wallkick":
            if k in (0, 2, 4): btn = 0x8000
        elif kind == "wait":
            p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p); continue
        sx, sy = stick_for_angle(sj, ang, 127.0)
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    return pads


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr90, v90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))

    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(109300): gu.step_game(up[f])
    u91_0 = None
    for f in range(109300, 111600):
        gu.step_game(up[f])
        if u91_0 is None and su.level == 6 and su.area == 2 and su.action == 0x1926:
            u91_0 = f; break

    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in v90: gj.step_game(p)
    gu0 = ug.create_game()
    for f in range(u91_0): gu0.step_game(up[f])
    ls0 = jc.LockstepSession(gu0, u91_0, gj, up, jp_pads_out=[], jp_gen=jg)
    while sj.action not in (0x0C400201, 0x04000440) and ls0.u_idx < u91_0 + 200:
        ls0.step_once()
    pre_wake = list(ls0.jp_pads); u_wake = ls0.u_idx
    snap_wake = jc.dump_mutable(jg, gj)

    ls_b = jc.LockstepSession(gu0, u_wake, gj, up, jp_pads_out=[], jp_gen=jg)
    paint_xyz = None
    while sj.level == 6:
        ls_b.step_once()
        if paint_xyz is None and sj.action == 0x1300: paint_xyz = sj.pos
    pads_to_as = list(ls_b.jp_pads)
    while not (sj.level == 11 and sj.area == 1): ls_b.step_once()
    base_as_pads = list(ls_b.jp_pads)[len(pads_to_as):]
    base_ent_len = len(pre_wake) + len(ls_b.jp_pads)
    u_wdw_after_ls = ls_b.u_idx
    r_base = sj.rng

    # Compute exact k=1400 target RNG (0xe354)
    r1400 = r_base
    for _ in range(1400): r1400 = next_rng(r1400)

    wdw_to_a2 = [up[f] for f in range(u_wdw_after_ls, 110275)]
    wdw_to_pre8 = [up[f] for f in range(110275, 111020)]

    # Build exact L6A2 entry for k=1400: 16x gp27 + 7f (0,127) + 17f Z(0,127) + low-water short-hop (df=+474f!)
    px, py, pz = paint_xyz
    gp27 = [GamePad(0x8000, 0, 0), GamePad(0x2000, 0, 0)] + [GamePad(0, 0, 0)] * 25
    seq = gp27 * 16 + [GamePad(0, 0, 127)] * 7 + [GamePad(0x2000, 0, 127)] * 17
    jc.restore_mutable(jg, gj, snap_wake)
    pads_l6 = []
    for p in seq:
        gj.step_game(p); pads_l6.append(p)
    a_used = 0
    for _ in range(55):
        if sj.action == 0x1300: break
        dx, dz = px - sj.pos[0], pz - sj.pos[2]
        dist = math.hypot(dx, dz)
        cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
        cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
        rel = math.atan2(dx, dz) - cy
        sx, sy = clamp_s(127.0 * math.sin(rel)), clamp_s(-127.0 * math.cos(rel))
        btn = 0
        if dist < 110.0 and a_used < 1 and sj.pos[1] < 1250.0:
            btn = 0x8000; a_used += 1
        p = GamePad(btn, sx, sy); gj.step_game(p); pads_l6.append(p)
    assert sj.action == 0x1300 and sj.pos[1] <= 1385.0
    for _ in range(95):
        p = GamePad(0, 0, 0); gj.step_game(p); pads_l6.append(p)
        if sj.level == 11: break
    pads_as = []
    for p in base_as_pads:
        gj.step_game(p); pads_as.append(p)
        if sj.level == 11 and sj.area == 1: break
    assert sj.level == 11 and sj.area == 1 and sj.rng == r1400, f"got rng={sj.rng:#06x} vs {r1400:#06x}"
    ep = pre_wake + pads_l6 + pads_as
    print(f"L6A2 entry ready: df={len(ep)-base_ent_len:+d}f rng={sj.rng:#06x}", flush=True)

    for p in wdw_to_a2: gj.step_game(p)
    assert sj.coins == 58, f"c_a1={sj.coins}"
    for p in wdw_to_pre8: gj.step_game(p)
    assert sj.level == 11 and sj.area == 2 and sj.coins == 94, f"c_pre8={sj.coins}"

    cur_pads = list(v90) + ep + wdw_to_a2 + wdw_to_pre8
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"At u=111020: len={len(cur_pads)} dur={len(cur_pads)-len(v90)}f c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
    for s in (10, 122, 93, 29, 57):
        print(f"  slot {s:3d}: {slot_pos(sj, s)}", flush=True)

    def beam_to(sn0, target_slot, static_tgt, done_fn, max_steps=45, step_f=5, beam_w=12, kinds=None, forbid_slots=None, label=""):
        if kinds is None:
            kinds = ["run", "run_l35", "run_r35", "jump", "longjump", "dive", "sideflip", "backflip", "wallkick"]
        jc.restore_mutable(jg, gj, sn0)
        if done_fn(sj):
            return sn0, []
        beam = [(0.0, sn0, [])]
        for st in range(max_steps):
            nxt = []
            for _, sn, ps in beam:
                for kd in kinds:
                    jc.restore_mutable(jg, gj, sn)
                    tgt = slot_pos(sj, target_slot) if target_slot is not None else static_tgt
                    if tgt is None:
                        tgt = static_tgt
                    p_seg = run_macro(gj, sj, tgt, kd, n_f=step_f)
                    if sj.level != 11 or sj.area != 2 or sj.health < 0x100:
                        continue
                    if forbid_slots and any(slot_pos(sj, fs) is None for fs in forbid_slots):
                        continue
                    if done_fn(sj):
                        jc.restore_mutable(jg, gj, sn)
                        exact_p = []
                        for fp in p_seg:
                            gj.step_game(fp); exact_p.append(fp)
                            if done_fn(sj):
                                break
                        return jc.dump_mutable(jg, gj), ps + exact_p
                    tgt2 = slot_pos(sj, target_slot) if target_slot is not None else static_tgt
                    if tgt2 is None:
                        tgt2 = static_tgt
                    d_xy = math.hypot(sj.pos[0] - tgt2[0], sj.pos[2] - tgt2[2])
                    dy = tgt2[1] - sj.pos[1]
                    y_pen = 2.6 * max(0.0, dy) + 0.4 * max(0.0, -dy)
                    sc = d_xy + y_pen - 140.0 * sj.coins - 0.9 * sj.fvel
                    nxt.append((sc, jc.dump_mutable(jg, gj), ps + p_seg))
            if not nxt:
                print(f"  [{label}] dead beam at step {st}", flush=True)
                return None
            nxt.sort(key=lambda x: x[0])
            kept = []; seen_b = set()
            for sc, sn_c, ps_c in nxt:
                jc.restore_mutable(jg, gj, sn_c)
                key = (int(sj.pos[0] // 45), int(sj.pos[1] // 45), int(sj.pos[2] // 45), sj.coins, sj.stars)
                if key in seen_b: continue
                seen_b.add(key)
                kept.append((sc, sn_c, ps_c))
                if len(kept) >= beam_w: break
            beam = kept
        print(f"  [{label}] timeout after {max_steps*step_f}f", flush=True)
        return None

    # Step 1: Grab EXPIRING s=10 (and s=122 right next to it!) -> c=96 in +44f!
    res = beam_to(
        snap_cur, 10, (-1210.0, -2559.0, 1518.0),
        done_fn=lambda st: slot_pos(st, 10) is None and st.coins >= 95,
        max_steps=15, step_f=4, beam_w=12,
        kinds=["run", "run_l35", "run_r35", "jump", "longjump", "dive", "sideflip", "backflip"],
        label="EXP_s10"
    )
    assert res is not None, "Failed EXP_s10"
    snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> s=10 collected (+{len(seg)}f) c={sj.coins} pos={tuple(round(x,0) for x in sj.pos)} s122={slot_pos(sj,122)}", flush=True)

    # Step 2: Grab s=122 if still live
    if slot_pos(sj, 122) is not None:
        cb = sj.coins
        res = beam_to(
            snap_cur, 122, (-1009.0, -2559.0, 1694.0),
            done_fn=lambda st, c0=cb: slot_pos(st, 122) is None and st.coins > c0,
            max_steps=18, step_f=4, beam_w=12,
            kinds=["run", "run_l35", "run_r35", "jump", "longjump", "dive", "sideflip"],
            label="FLAT_s122"
        )
        assert res is not None, "Failed s122"
        snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
        print(f"  -> s=122 collected (+{len(seg)}f) c={sj.coins} pos={tuple(round(x,0) for x in sj.pos)}", flush=True)

    # Step 3a0: Quick 10f step EAST to (-950, -2559, 1700) — exact US 7310M bridge jump spot!
    res = beam_to(
        snap_cur, None, (-940.0, -2559.0, 1700.0),
        done_fn=lambda st: st.pos[0] > -990.0 and st.pos[2] > 1620.0,
        max_steps=15, step_f=4, beam_w=12,
        kinds=["run", "run_l35", "run_r35", "jump", "longjump", "dive"],
        label="WP_EAST"
    )
    assert res is not None, "Failed WP_EAST"
    snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> WP_EAST (+{len(seg)}f) c={sj.coins} pos={tuple(round(x,0) for x in sj.pos)}", flush=True)

    # Step 3a: Jump straight NORTH up onto -2175 bridge (-911, -2175, 2179)!
    res = beam_to(
        snap_cur, None, (-911.0, -2175.0, 2179.0),
        done_fn=lambda st: st.pos[1] > -2200.0 and st.pos[2] > 2050.0 and -1050.0 < st.pos[0] < -650.0,
        max_steps=30, step_f=4, beam_w=16,
        kinds=["run", "run_l35", "run_r35", "jump", "jump_l35", "jump_r35", "longjump", "dive", "sideflip", "backflip", "wallkick"],
        label="WP_BRIDGE"
    )
    assert res is not None, "Failed WP_BRIDGE"
    snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> WP_BRIDGE (+{len(seg)}f) c={sj.coins} pos={tuple(round(x,0) for x in sj.pos)} s29={slot_pos(sj,29)} s93={slot_pos(sj,93)}", flush=True)

    # Step 3b: Hop solidly onto -1791 roof (-362, -1791, 2650) BEFORE touching box/RED_8!
    res = beam_to(
        snap_cur, None, (-362.0, -1791.0, 2650.0),
        done_fn=lambda st: (slot_pos(st, 29) is None and st.coins >= 97) or (st.pos[1] >= -1795.0 and st.pos[0] > -500.0),
        max_steps=35, step_f=4, beam_w=16,
        kinds=["run", "run_l35", "run_r35", "run_l75", "run_r75", "jump", "jump_l35", "jump_r35", "longjump", "dive", "sideflip", "backflip", "wallkick"],
        label="WP_ROOF"
    )
    assert res is not None, "Failed WP_ROOF"
    snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> WP_ROOF (+{len(seg)}f) c={sj.coins} pos={tuple(round(x,0) for x in sj.pos)} s29={slot_pos(sj,29)} s93={slot_pos(sj,93)}", flush=True)

    # Step 4: Run south off roof onto s=29 (-348, -1945, 1666) -> c=97!
    if sj.coins < 97:
        assert slot_pos(sj, 29) is not None, "s=29 despawned!"
        cb = sj.coins
        res = beam_to(
            snap_cur, 29, (-348.0, -1945.0, 1666.0),
            done_fn=lambda st, c0=cb: slot_pos(st, 29) is None and st.coins > c0,
            max_steps=35, step_f=4, beam_w=14,
            kinds=["run", "run_l35", "run_r35", "jump", "longjump", "dive", "sideflip"],
            label="LEDGE_s29"
        )
        assert res is not None, "Failed s=29"
        snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> s=29 collected c={sj.coins} pos={tuple(round(x,0) for x in sj.pos)} s93={slot_pos(sj,93)} dur={len(cur_pads)-len(v90)}f", flush=True)

    # Step 5: Drop straight south onto s=93 (flat y=-2559) -> c=98!
    assert slot_pos(sj, 93) is not None, "s=93 despawned!"
    cb = sj.coins
    res = beam_to(
        snap_cur, 93, (-280.0, -2559.0, 600.0),
        done_fn=lambda st, c0=cb: slot_pos(st, 93) is None and st.coins > c0,
        max_steps=35, step_f=4, beam_w=14,
        kinds=["run", "run_l35", "run_r35", "jump", "longjump", "dive", "sideflip"],
        label="FLAT_s93"
    )
    assert res is not None, "Failed s=93"
    snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> s=93 collected (+{len(seg)}f) c={sj.coins} pos={tuple(round(x,0) for x in sj.pos)} dur={len(cur_pads)-len(v90)}f", flush=True)

    # Step 6a: Climb onto -2175 bridge (-911, -2175, 2179) toward PERMANENT RED_8 (c=98 -> 100!) + S5!
    res = beam_to(
        snap_cur, None, (-911.0, -2175.0, 2179.0),
        done_fn=lambda st: st.pos[1] > -2210.0 and st.pos[2] > 2000.0 and -1100.0 < st.pos[0] < -650.0,
        max_steps=65, step_f=5, beam_w=14,
        kinds=["run", "run_l35", "run_r35", "run_l75", "run_r75", "jump", "jump_l35", "jump_r35", "longjump", "dive", "sideflip", "backflip", "wallkick"],
        label="WP_BRIDGE2"
    )
    assert res is not None, "Failed WP_BRIDGE2"
    snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> WP_BRIDGE2 (+{len(seg)}f) pos={tuple(round(x,0) for x in sj.pos)} dur={len(cur_pads)-len(v90)}f", flush=True)

    # Step 6b: Break box s=56 + grab RED_8 s=57 -> c=100! (spawns 100c star AND S5 RIGHT NEXT TO EACH OTHER!)
    def box56_alive(st):
        oa = st.A["gObjectPool"] + 56 * 0x260
        return bool(jc.read_u16(st.base, oa + 0x74) & 1) and jc.read_u32(st.base, oa + 0x130) == 0x200

    res = beam_to(
        snap_cur, None, (-780.0, -2155.0, 2810.0),
        done_fn=lambda st: (not box56_alive(st)) or st.coins >= 100,
        max_steps=40, step_f=5, beam_w=14,
        kinds=["run", "run_l35", "run_r35", "jump", "longjump", "dive", "punch", "sideflip"],
        label="BREAK_BOX56"
    )
    assert res is not None, "Failed BREAK_BOX56"
    snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> BOX56 broken (+{len(seg)}f) c={sj.coins} pos={tuple(round(x,0) for x in sj.pos)}", flush=True)

    if sj.coins < 100:
        res = beam_to(
            snap_cur, 57, (-780.0, -2155.0, 2860.0),
            done_fn=lambda st: st.coins >= 100,
            max_steps=30, step_f=4, beam_w=12,
            kinds=["run", "run_l35", "run_r35", "jump", "longjump", "dive", "punch"],
            label="RED_8_100C"
        )
        assert res is not None, "Failed RED_8_100C"
        snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> RED_8 HIT c={sj.coins}! pos={tuple(round(x,0) for x in sj.pos)} st={sj.stars} dur={len(cur_pads)-len(v90)}f", flush=True)

    # Step 7: Wait out S5 spawn freeze (active A-mash in case 100c auto-grabs!), collect 100c star (89*, wdw=0x69)!
    saw_freeze = False
    for k_w in range(135):
        if sj.course_stars[10] & 0x40:
            break
        p0 = sj.pos
        btn = 0x8000 if (len(cur_pads) % 2 == 0) else 0
        p = GamePad(btn, 0, 127); gj.step_game(p); cur_pads.append(p)
        moved = math.dist(p0, sj.pos)
        if moved < 0.01:
            saw_freeze = True
        elif saw_freeze and moved > 1.0:
            break
    snap_cur = jc.dump_mutable(jg, gj)
    if not (sj.course_stars[10] & 0x40):
        tgt100 = find_star_pos(sj, 6) or sj.pos
        res = beam_to(
            snap_cur, None, tgt100,
            done_fn=lambda st: bool(st.course_stars[10] & 0x40),
            max_steps=45, step_f=5, beam_w=12,
            kinds=["run", "run_l35", "run_r35", "jump", "longjump", "dive", "sideflip", "backflip", "wallkick", "wait"],
            label="STAR_100C"
        )
        assert res is not None, "Failed STAR_100C"
        snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> STAR 100c COLLECTED! st={sj.stars} wdw={sj.course_stars[10]:#04x} dur={len(cur_pads)-len(v90)}f", flush=True)

    # Dismiss 100c dance + DIALOG_013
    for _ in range(320):
        if sj.action in (0x0C400201, 0x04000440, 0x00000443, 0x03000880, 0x0100088C) and sj.stars == 89:
            break
        btn = 0x8000 if (len(cur_pads) % 2 == 0) else 0
        p = GamePad(btn, 0, 0); gj.step_game(p); cur_pads.append(p)
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"  -> Post-100c control: act={sj.action:#x} pos={tuple(round(x,0) for x in sj.pos)} dur={len(cur_pads)-len(v90)}f", flush=True)

    # Step 8: Mario is ALREADY right below S5 (-770, -1600, 3600) on the -2175 ledge! Grab S5 -> 90*, wdw=0x79!
    if not (sj.stars == 90 and sj.course_stars[10] == 0x79):
        tgt_s5 = find_star_pos(sj, 4) or (-770.0, -1600.0, 3600.0)
        res = beam_to(
            snap_cur, None, tgt_s5,
            done_fn=lambda st: st.stars == 90 and st.course_stars[10] == 0x79,
            max_steps=65, step_f=6, beam_w=16,
            kinds=["run", "run_l35", "run_r35", "run_l75", "run_r75", "jump", "jump_l35", "jump_r35", "longjump", "dive", "sideflip", "backflip", "wallkick"],
            label="STAR_S5"
        )
        assert res is not None, "Failed STAR_S5"
        snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> STAR S5 COLLECTED! (+{len(seg)}f) st={sj.stars} wdw={sj.course_stars[10]:#04x} dur={len(cur_pads)-len(v90)}f", flush=True)

    # Step 8: Save Menu -> L6A2 act=0x1926
    for _ in range(260):
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926:
            break
        p = jc.save_menu_mash_pad(sj, len(cur_pads))
        gj.step_game(p); cur_pads.append(p)
    assert sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.stars == 90 and sj.course_stars[10] == 0x79

    dur = len(cur_pads) - len(v90)
    out_m64 = OUT_RUNS / "v091_wdw_100c_s5_fast.m64"
    jc.save_m64(str(out_m64), hdr90, cur_pads)
    print(f"\nV091 FAST DONE!! len={len(cur_pads)} dur={dur}f vs US 2089f -> DELTA={dur-2089:+d}f (SAVED {3796-dur}f vs #279!!)", flush=True)

    # Standalone Frame-0 continuous JP verification!
    raw = out_m64.read_bytes()
    crc1, cc = struct.unpack_from("<IH", raw, 0xE4)
    _, opads = jc.load_m64(str(out_m64))
    pref_ok = len(opads) >= len(v90) and all(
        (opads[i].button, opads[i].stick_x, opads[i].stick_y) == (v90[i].button, v90[i].stick_x, v90[i].stick_y)
        for i in range(len(v90))
    )
    gj2 = jg.create_game(); sj2 = jc.FastState(gj2, jc.JP)
    max_c = 0
    for i, p in enumerate(opads):
        gj2.step_game(p)
        if i >= len(v90) and sj2.coins > max_c: max_c = sj2.coins
    print(f"FRAME-0 VERIFY: hdr=({crc1:#010x},{cc:#06x}) pref({len(v90)})={pref_ok} max_c={max_c} lv={sj2.level}.{sj2.area} st={sj2.stars} wdw={sj2.course_stars[10]:#04x} act={sj2.action:#x} pos={tuple(round(x,1) for x in sj2.pos)} rng={sj2.rng:#06x}", flush=True)
    assert crc1 == 0x4eaa3d0e and cc == 0x004a and pref_ok and max_c >= 100 and sj2.level == 6 and sj2.area == 2 and sj2.action == 0x1926 and sj2.stars == 90 and sj2.course_stars[10] == 0x79

    # #211 Invariance check @ V091 start (frame 140473)
    gj3 = jg.create_game(); sj3 = jc.FastState(gj3, jc.JP)
    for p in v90: gj3.step_game(p)
    sn_v91 = jc.dump_mutable(jg, gj3)
    base_rng = sj3.rng
    base_gt = ctypes.c_uint32.from_address(sj3.base + sj3.A["gGlobalTimer"]).value
    tail = opads[len(v90):]
    def chk(rv, gv):
        jc.restore_mutable(jg, gj3, sn_v91)
        ctypes.c_uint16.from_address(sj3.base + sj3.A["gRandomSeed16"]).value = rv
        ctypes.c_uint32.from_address(sj3.base + sj3.A["gGlobalTimer"]).value = gv
        for p in tail: gj3.step_game(p)
        return sj3.level == 6 and sj3.area == 2 and sj3.action == 0x1926 and sj3.stars == 90 and sj3.course_stars[10] == 0x79
    gt_ok = sum(chk(base_rng, base_gt + d) for d in range(1, 11))
    rr2 = random.Random(211091)
    rg_ok = sum(chk(rr2.randint(0, 65535), base_gt + rr2.randint(1, 5000)) for _ in range(10))
    print(f"#211 Invariance @ V091 start: GT-only={gt_ok}/10, Random(RNG+GT)={rg_ok}/10", flush=True)


if __name__ == "__main__":
    main()
