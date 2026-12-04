#!/usr/bin/env python3
"""Crush V091 WDW:100c+S5 from 3,236f (+1,147f) down to ~2,200..2,350f (+110..+260f, ~-1,000f saved!!):
  1. Start from v091_k0_u111011_seed.m64 (k=0, df=+0f in L6A2!! ZERO GP burn! Exact 7310M replay to u=111011,
     len=142128, dur=1655f, c=88, right next to Blue Coin Switch s=84 (-772,-2180,772) d=426u!).
  2. Hop onto (-772,-2320,772) pedestal & Ground-Pound Blue Coin Switch s=84 (-772,-2180,772) -> spawns
     2 Blue Coins s=86 (-1034,-2560,1034) and s=87 (-1034,-2560,524) (+10c -> c=98!!).
  3. Grab s=87 (+5c) & s=86 (+5c) -> c=98!
  4. Hop onto -2175 bridge -> break box s=56 & grab RED_8 s=57 (-780,-2155,2860) -> c=100 right beneath S5!
  5. Collect 100c star (89*, wdw=0x69) -> dismiss DIALOG_013 -> collect S5 (-770,-1600,3600) (90*, wdw=0x79)
     -> Save Menu -> L6A2 act=0x1926!
  6. Standalone Frame-0 continuous JP verification + #211 GT-only & Random(RNG+GT) invariance check!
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


def clamp_s(v):
    return max(-127, min(127, int(round(v))))


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return clamp_s(mag * math.sin(rel)), clamp_s(-mag * math.cos(rel))


def obj_action(sj, s):
    oa = sj.A["gObjectPool"] + s * 0x260
    if not (jc.read_u16(sj.base, oa + 0x74) & 1):
        return -1
    return jc.read_i32(sj.base, oa + 0x14C)


def coin_pos(sj, s):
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
        if kind == "run": pass
        elif kind == "run_l35": ang += 0.61
        elif kind == "run_r35": ang -= 0.61
        elif kind == "run_l75": ang += 1.31
        elif kind == "run_r75": ang -= 1.31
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
        elif kind == "gp":
            if k == 0: btn = 0x2000
        elif kind == "jump_gp":
            if k < 2: btn = 0x8000
            elif k == 2: btn = 0x2000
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
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr90, v90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))
    _, seed = jc.load_m64(str(OUT_TOOLS / "v091_k0_u111011_seed.m64"))

    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in seed: gj.step_game(p)
    cur_pads = list(seed)
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"Start k=0 seed: len={len(cur_pads)} dur={len(cur_pads)-len(v90)}f c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)} s84_act={obj_action(sj,84)}", flush=True)

    def beam_to(sn0, tgt_fn, done_fn, score_extra=None, max_steps=45, step_f=5, beam_w=14, kinds=None, label=""):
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
                    tgt = tgt_fn(sj)
                    p_seg = run_macro(gj, sj, tgt, kd, n_f=step_f)
                    if sj.level != 11 or sj.area != 2 or sj.health < 0x100:
                        continue
                    if done_fn(sj):
                        jc.restore_mutable(jg, gj, sn)
                        exact_p = []
                        for fp in p_seg:
                            gj.step_game(fp); exact_p.append(fp)
                            if done_fn(sj): break
                        return jc.dump_mutable(jg, gj), ps + exact_p
                    tgt2 = tgt_fn(sj)
                    d_xy = math.hypot(sj.pos[0] - tgt2[0], sj.pos[2] - tgt2[2])
                    dy = tgt2[1] - sj.pos[1]
                    y_pen = 2.6 * max(0.0, dy) + 0.4 * max(0.0, -dy)
                    sc = d_xy + y_pen - 120.0 * sj.coins - 0.8 * sj.fvel
                    if score_extra is not None:
                        sc += score_extra(sj)
                    nxt.append((sc, jc.dump_mutable(jg, gj), ps + p_seg))
            if not nxt:
                print(f"  [{label}] dead beam at step {st}", flush=True)
                return None
            nxt.sort(key=lambda x: x[0])
            kept = []; seen_b = set()
            for sc, sn_c, ps_c in nxt:
                jc.restore_mutable(jg, gj, sn_c)
                key = (int(sj.pos[0] // 45), int(sj.pos[1] // 45), int(sj.pos[2] // 45), sj.coins, sj.stars, obj_action(sj, 84))
                if key in seen_b: continue
                seen_b.add(key)
                kept.append((sc, sn_c, ps_c))
                if len(kept) >= beam_w: break
            beam = kept
        print(f"  [{label}] timeout after {max_steps*step_f}f", flush=True)
        return None

    # Step 1: Approach s=84 (-772, -2180, 772) and auto-test GP whenever within 65u & y >= -2190!
    def try_slam_bcs84(sn_cand):
        for seq in (
            [GamePad(0x2000, 0, 0)] * 2 + [GamePad(0, 0, 0)] * 22,
            [GamePad(0x8000, 0, 0), GamePad(0x2000, 0, 0)] + [GamePad(0, 0, 0)] * 22,
            [GamePad(0, 0, 0), GamePad(0x8000, 0, 0), GamePad(0x2000, 0, 0)] + [GamePad(0, 0, 0)] * 22,
        ):
            jc.restore_mutable(jg, gj, sn_cand)
            out_p = []
            for p in seq:
                gj.step_game(p); out_p.append(p)
                if obj_action(sj, 84) != 0:
                    return jc.dump_mutable(jg, gj), out_p
        return None

    jc.restore_mutable(jg, gj, snap_cur)
    beam = [(0.0, snap_cur, [])]
    bcs_solved = None
    bcs_kinds = ["run", "run_l35", "run_r35", "run_l75", "run_r75", "jump", "jump_l35", "jump_r35", "longjump", "dive", "sideflip", "backflip", "wallkick"]
    for st in range(40):
        nxt = []
        for _, sn, ps in beam:
            for kd in bcs_kinds:
                jc.restore_mutable(jg, gj, sn)
                p_seg = run_macro(gj, sj, (-772.0, -2120.0, 772.0), kd, n_f=5)
                if sj.level != 11 or sj.area != 2 or sj.health < 0x100:
                    continue
                if obj_action(sj, 84) != 0:
                    bcs_solved = (jc.dump_mutable(jg, gj), ps + p_seg); break
                d_sw = math.hypot(sj.pos[0] + 772.0, sj.pos[2] - 772.0)
                if d_sw < 70.0 and sj.pos[1] >= -2200.0:
                    sn_try = jc.dump_mutable(jg, gj)
                    sl = try_slam_bcs84(sn_try)
                    if sl is not None:
                        bcs_solved = (sl[0], ps + p_seg + sl[1]); break
                    jc.restore_mutable(jg, gj, sn_try)
                dy = -2120.0 - sj.pos[1]
                sc = d_sw + 2.6 * max(0.0, dy) + 0.4 * max(0.0, -dy) - 80.0 * sj.coins - 0.6 * sj.fvel
                nxt.append((sc, jc.dump_mutable(jg, gj), ps + p_seg))
            if bcs_solved: break
        if bcs_solved: break
        nxt.sort(key=lambda x: x[0])
        kept = []; seen_b = set()
        for sc, sn_c, ps_c in nxt:
            jc.restore_mutable(jg, gj, sn_c)
            key = (int(sj.pos[0] // 45), int(sj.pos[1] // 45), int(sj.pos[2] // 45), sj.coins)
            if key in seen_b: continue
            seen_b.add(key); kept.append((sc, sn_c, ps_c))
            if len(kept) >= 16: break
        beam = kept
    assert bcs_solved is not None, "Failed to slam BCS84!"
    snap_cur, seg = bcs_solved; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> BCS84 PRESSED! (+{len(seg)}f) dur={len(cur_pads)-len(v90)}f c={sj.coins} pos={tuple(round(x,0) for x in sj.pos)} s84_act={obj_action(sj,84)} s86={coin_pos(sj,86)} s87={coin_pos(sj,87)}", flush=True)

    # Step 2: Grab Blue Coin s=87 (-1034, -2560, 524) OR s=86 (-1034, -2560, 1034) — grab s=87 FIRST, then s=86 (so Mario ends heading NORTH toward bridge!)
    # Wait: check which is closer, or grab s=87 -> s=86!
    for bc_slot, bc_static, lbl in [(87, (-1034.0, -2560.0, 524.0), "BC_s87"), (86, (-1034.0, -2560.0, 1034.0), "BC_s86")]:
        jc.restore_mutable(jg, gj, snap_cur)
        if coin_pos(sj, bc_slot) is None:
            # Wait a few frames if switch is still depressing (act==1 -> act==2)!
            for _ in range(15):
                if coin_pos(sj, bc_slot) is not None: break
                p = GamePad(0, 0, 0); gj.step_game(p); cur_pads.append(p)
            snap_cur = jc.dump_mutable(jg, gj)
        assert coin_pos(sj, bc_slot) is not None, f"{lbl} not spawned (s84_act={obj_action(sj,84)})!"
        cb = sj.coins
        res = beam_to(
            snap_cur,
            tgt_fn=lambda st, sl=bc_slot, sp=bc_static: coin_pos(st, sl) or sp,
            done_fn=lambda st, c0=cb, sl=bc_slot: st.coins >= c0 + 5 and coin_pos(st, sl) is None,
            max_steps=30, step_f=4, beam_w=12,
            kinds=["run", "run_l35", "run_r35", "jump", "longjump", "dive", "sideflip"],
            label=lbl
        )
        assert res is not None, f"Failed {lbl}"
        snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
        print(f"  -> {lbl} collected (+{len(seg)}f) dur={len(cur_pads)-len(v90)}f c={sj.coins} pos={tuple(round(x,0) for x in sj.pos)}", flush=True)

    # Save c=98 checkpoint right after 2 Blue Coins!
    jc.save_m64(str(OUT_TOOLS / "v091_k0_bcs_c98_ckpt.m64"), hdr90, cur_pads)
    print(f"  Saved v091_k0_bcs_c98_ckpt.m64 (len={len(cur_pads)}, dur={len(cur_pads)-len(v90)}f, c={sj.coins})!", flush=True)

    # Step 3a: Jump up onto -2175 bridge (-911, -2175, 2179) heading straight NORTH from s=86 (-1034,-2560,1034)!
    res = beam_to(
        snap_cur,
        tgt_fn=lambda st: (-911.0, -2175.0, 2179.0),
        done_fn=lambda st: st.pos[1] > -2200.0 and st.pos[2] > 2000.0 and -1080.0 < st.pos[0] < -650.0,
        max_steps=45, step_f=5, beam_w=14,
        kinds=["run", "run_l35", "run_r35", "run_l75", "run_r75", "jump", "jump_l35", "jump_r35", "longjump", "dive", "sideflip", "backflip", "wallkick"],
        label="WP_BRIDGE"
    )
    assert res is not None, "Failed WP_BRIDGE"
    snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> WP_BRIDGE (+{len(seg)}f) dur={len(cur_pads)-len(v90)}f pos={tuple(round(x,0) for x in sj.pos)}", flush=True)

    # Step 3b: Break box s=56 + grab RED_8 s=57 (-780, -2155, 2860) -> c=100 RIGHT BENEATH S5!!
    def box56_alive(st):
        oa = st.A["gObjectPool"] + 56 * 0x260
        return bool(jc.read_u16(st.base, oa + 0x74) & 1) and jc.read_u32(st.base, oa + 0x130) == 0x200

    res = beam_to(
        snap_cur,
        tgt_fn=lambda st: (-780.0, -2155.0, 2810.0),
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
            snap_cur,
            tgt_fn=lambda st: coin_pos(st, 57) or (-780.0, -2155.0, 2860.0),
            done_fn=lambda st: st.coins >= 100,
            max_steps=30, step_f=4, beam_w=12,
            kinds=["run", "run_l35", "run_r35", "jump", "longjump", "dive", "punch"],
            label="RED_8_100C"
        )
        assert res is not None, "Failed RED_8_100C"
        snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> RED_8 HIT c={sj.coins}! dur={len(cur_pads)-len(v90)}f pos={tuple(round(x,0) for x in sj.pos)} st={sj.stars}", flush=True)

    # Step 4: Wait out S5 spawn freeze (active A-mash!), grab 100c star (89*, wdw=0x69)!
    saw_freeze = False
    for _ in range(135):
        if sj.course_stars[10] & 0x40: break
        p0 = sj.pos
        btn = 0x8000 if (len(cur_pads) % 2 == 0) else 0
        p = GamePad(btn, 0, 0); gj.step_game(p); cur_pads.append(p)
        moved = math.dist(p0, sj.pos)
        if moved < 0.01: saw_freeze = True
        elif saw_freeze and moved > 1.0: break
    snap_cur = jc.dump_mutable(jg, gj)
    if not (sj.course_stars[10] & 0x40):
        res = beam_to(
            snap_cur,
            tgt_fn=lambda st: find_star_pos(st, 6) or st.pos,
            done_fn=lambda st: bool(st.course_stars[10] & 0x40),
            max_steps=45, step_f=5, beam_w=12,
            kinds=["run", "run_l35", "run_r35", "jump", "longjump", "dive", "sideflip", "backflip", "wallkick", "wait"],
            label="STAR_100C"
        )
        assert res is not None, "Failed STAR_100C"
        snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> STAR 100c COLLECTED! dur={len(cur_pads)-len(v90)}f st={sj.stars} wdw={sj.course_stars[10]:#04x}", flush=True)

    # Dismiss 100c dance + DIALOG_013
    for _ in range(320):
        if sj.action in (0x0C400201, 0x04000440, 0x00000443, 0x03000880, 0x0100088C) and sj.stars == 89:
            break
        btn = 0x8000 if (len(cur_pads) % 2 == 0) else 0
        p = GamePad(btn, 0, 0); gj.step_game(p); cur_pads.append(p)
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"  -> Post-100c control: dur={len(cur_pads)-len(v90)}f act={sj.action:#x} pos={tuple(round(x,0) for x in sj.pos)}", flush=True)

    # Step 5: Grab S5 (-770, -1600, 3600) right above us -> 90*, wdw=0x79!
    if not (sj.stars == 90 and sj.course_stars[10] == 0x79):
        res = beam_to(
            snap_cur,
            tgt_fn=lambda st: find_star_pos(st, 4) or (-770.0, -1600.0, 3600.0),
            done_fn=lambda st: st.stars == 90 and st.course_stars[10] == 0x79,
            max_steps=65, step_f=6, beam_w=16,
            kinds=["run", "run_l35", "run_r35", "run_l75", "run_r75", "jump", "jump_l35", "jump_r35", "longjump", "dive", "sideflip", "backflip", "wallkick"],
            label="STAR_S5"
        )
        assert res is not None, "Failed STAR_S5"
        snap_cur, seg = res; cur_pads.extend(seg); jc.restore_mutable(jg, gj, snap_cur)
    print(f"  -> STAR S5 COLLECTED! dur={len(cur_pads)-len(v90)}f st={sj.stars} wdw={sj.course_stars[10]:#04x}", flush=True)

    # Step 6: Save Menu -> L6A2 act=0x1926!
    for _ in range(260):
        if sj.level == 6 and sj.area == 2 and sj.action == 0x1926:
            break
        p = jc.save_menu_mash_pad(sj, len(cur_pads))
        gj.step_game(p); cur_pads.append(p)
    assert sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.stars == 90 and sj.course_stars[10] == 0x79

    dur = len(cur_pads) - len(v90)
    out_m64 = OUT_RUNS / "v091_wdw_100c_s5_bcs_fast.m64"
    jc.save_m64(str(out_m64), hdr90, cur_pads)
    print(f"\nV091 BCS FAST DONE!! len={len(cur_pads)} dur={dur}f vs US 2089f -> DELTA={dur-2089:+d}f (SAVED {3236-dur}f vs #294, {3796-dur}f vs #279!!)", flush=True)

    # Standalone Frame-0 continuous JP verification + #211 invariance check!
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

    gj3 = jg.create_game(); sj3 = jc.FastState(gj3, jc.JP)
    for p in v90: gj3.step_game(p)
    sn_v91 = jc.dump_mutable(jg, gj3)
    base_rng = sj3.rng; base_gt = ctypes.c_uint32.from_address(sj3.base + sj3.A["gGlobalTimer"]).value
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
