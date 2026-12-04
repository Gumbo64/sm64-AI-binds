#!/usr/bin/env python3
"""1T (nice -n 10) Build 100% REAL ZERO-RAM-EDIT .m64 entering L4A1 with EXACT US rng=0xba8d!
Stands in place at L26A1 spawn (0, 0, -1000), burns RNG via in-place Ground Pounds + idle waits until
replaying base_court[k_land:] lands on EXACT L4A1 rng == 0xba8d!
Then replays exact 1,405f bbh_1405 (c=68/68) + tightened East Yard -> East MGR Door (c=75)!
"""
from __future__ import annotations

import ctypes
import math
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/scout-3"))
import jp_core as C
from build_mgr_c70_seed import stick_toward
from sm64_binds import SM64GameGenerator, GamePad

OUT_DIR = os.path.join(BASE, "runs/old_star_opt/scout-3/v027_exact_rng")
os.makedirs(OUT_DIR, exist_ok=True)
A, B, Z = 0x8000, 0x4000, 0x2000


def rng_next(x: int) -> int:
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    x = (0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
    return x & 0xFFFF


R2I = {}
_x = 0
for _i in range(65114):
    R2I[_x] = _i; _x = rng_next(_x)


def rdist(a: int, b: int) -> int:
    return (R2I[b & 0xFFFF] - R2I[a & 0xFFFF]) % 65114


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    hdr_jp, _ = C.load_m64(os.path.join(BASE, "tools/jp_port/chain/v056.m64"))
    _, p26 = C.load_m64(os.path.join(BASE, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    _, p_ey = C.load_m64(os.path.join(BASE, "runs/old_star_opt/scout-3/v027_bbh_100c/seed_v2_after_obj78_c63.m64"))
    _, us_all = C.load_m64(C.US_M64)

    # 1. Extract exact base_court and bbh_1405 (using US 0x0e25 -> 0xba8d reference)
    g_us = us_gen.create_game(); su = C.FastState(g_us, C.US)
    for i in range(34685): g_us.step_game(us_all[i])
    g_jp = jp_gen.create_game(); sj = C.FastState(g_jp, C.JP)
    for p in p26: g_jp.step_game(p)
    snap_p26 = C.dump_mutable(jp_gen, g_jp)
    ctypes.c_uint16.from_address(sj.base + C.JP["gRandomSeed16"]).value = su.rng
    ref_pads = []
    sess = C.LockstepSession(g_us, 34685, g_jp, us_all, jp_pads_out=ref_pads, prev_jp_btn=p26[-1].button, jp_gen=jp_gen)
    while sess.u_idx < 35167: sess.step_once()
    base_court = list(ref_pads)
    while sess.u_idx < 36572: sess.step_once()
    bbh_1405 = ref_pads[len(base_court):]
    ref_572 = tuple(sj.pos)

    # Find first controllable ACT_IDLE frame in base_court
    C.restore_mutable(jp_gen, g_jp, snap_p26); sj.refresh_base()
    k_ctrl = None
    for k, p in enumerate(base_court):
        if sj.action == 0x0C400201:
            k_ctrl = k
            break
        g_jp.step_game(p)
    # Wait: base_court might start moving before ACT_IDLE; check first non-zero pad in base_court!
    k_move = next(k for k, p in enumerate(base_court) if p.button != 0 or p.stick_x != 0 or p.stick_y != 0)
    print(f"base_court={len(base_court)}f, k_ctrl={k_ctrl}, k_move={k_move}, bbh_1405={len(bbh_1405)}f", flush=True)

    # Restore p26 and step to k=241 (exact frame right before ACT_IDLE / movement in base_court!)
    C.restore_mutable(jp_gen, g_jp, snap_p26); sj.refresh_base()
    court_pads = list(base_court[:242])
    for p in court_pads: g_jp.step_game(p)
    idle_pos = tuple(sj.pos)
    bc_tail = base_court[242:]
    print(f"At k=242: f={len(court_pads)} act=0x{sj.action:08x} pos={idle_pos} rng=0x{sj.rng:04x} dist(0xba8d)={rdist(sj.rng, 0xba8d)}", flush=True)

    # Clean camera-independent BBH Act 2 entry from (0,0,-172): walk NW to Boo30 -> kill Boo30 -> touch Cage32 -> Act 2!
    def enter_bbh_act2(gj, st, w_cage=0):
        seq = []
        for tx, tz, tol, mf in [(-300.0, -620.0, 140.0, 60), (-1040.0, -1690.0, 180.0, 90), (-1520.0, -2250.0, 160.0, 90)]:
            for _ in range(mf):
                if st.level != 26 or math.hypot(st.pos[0]-tx, st.pos[2]-tz) < tol: break
                sx, sy = stick_toward(st, tx, tz)
                p = GamePad(0, sx, sy); gj.step_game(p); seq.append(p)
        act_sel_f = 0
        cage_w = 0
        for f in range(360):
            if st.level == 4 and st.area == 1:
                return seq, True
            if st.level == 4 and st.area == 2:
                act_sel_f += 1
                if act_sel_f in (16, 17): p = GamePad(0, 127, 0)
                elif act_sel_f in (22, 24, 26, 28, 32, 36, 40): p = GamePad(A, 0, 0)
                else: p = GamePad(0, 0, 0)
            elif st.action in (0x00001535, 0x00001536):
                p = GamePad(0, 0, 0)
            else:
                a30 = st.base + C.JP["gObjectPool"] + 30 * 0x260
                af30 = ctypes.c_uint16.from_address(a30 + 0x74).value
                a32 = st.base + C.JP["gObjectPool"] + 32 * 0x260
                af32 = ctypes.c_uint16.from_address(a32 + 0x74).value
                if af30 & 1:
                    bx = ctypes.c_float.from_address(a30 + 0xA0).value
                    by = ctypes.c_float.from_address(a30 + 0xA4).value
                    bz = ctypes.c_float.from_address(a30 + 0xA8).value
                    d = math.hypot(bx - st.pos[0], bz - st.pos[2])
                    sx, sy = stick_toward(st, bx, bz)
                    if d < 180 and st.pos[1] < by - 20 and st.action in (0x04000440, 0x0C400201, 0x04000443, 0x04000442):
                        p = GamePad(A, sx, sy)
                    elif st.pos[1] > by - 35 and d < 180 and (st.action & 0x800) and st.action != 0x008008a9:
                        p = GamePad(Z, 0, 0)
                    else:
                        p = GamePad(A if st.action == 0x00880456 else 0, sx, sy)
                elif af32 & 1:
                    if cage_w < w_cage:
                        cage_w += 1
                        p = GamePad(0, 0, 0)
                    else:
                        cx = ctypes.c_float.from_address(a32 + 0xA0).value
                        cz = ctypes.c_float.from_address(a32 + 0xA8).value
                        sx, sy = stick_toward(st, cx, cz)
                        p = GamePad(A if st.action == 0x00880456 else 0, sx, sy)
                else:
                    p = GamePad(0, 0, 0)
            gj.step_game(p); seq.append(p)
        return seq, False

    # Probe enter_bbh_act2 directly from snap_idle0!
    snap_idle0 = C.dump_mutable(jp_gen, g_jp)
    r_before = sj.rng
    seq_p, ok_p = enter_bbh_act2(g_jp, sj)
    ticks_walk = rdist(r_before, sj.rng) if ok_p else 999
    print(f"Probe enter_bbh_act2: ok={ok_p} len={len(seq_p)} L{sj.level}A{sj.area} rng=0x{sj.rng:04x} ticks_used={ticks_walk}", flush=True)
    if not ok_p:
        return

    # Burn in place at (0, 0, -172) via GP cycles (80 ticks/GP!) until d_ba8d in [ticks_walk + 10 .. ticks_walk + 200]
    C.restore_mutable(jp_gen, g_jp, snap_idle0); sj.refresh_base()
    # Wait until we catch one +2 mod 4 ambient tick (or 150f), flipping d_ba8d parity to 0 mod 4!
    for _ in range(150):
        p = GamePad(0, 0, 0); g_jp.step_game(p); court_pads.append(p)
        if rdist(sj.rng, 0xBA8D) % 4 == 2:
            break
    gp_seq = [GamePad(A, 0, 0), GamePad(A, 0, 0), GamePad(0, 0, 0), GamePad(0, 0, 0), GamePad(Z, 0, 0)]
    for cyc in range(600):
        d_ba8d = rdist(sj.rng, 0xBA8D)
        if ticks_walk + 10 <= d_ba8d <= ticks_walk + 140:
            print(f"Reached fine-dial window at cyc={cyc} f={len(court_pads)}: rng=0x{sj.rng:04x} d_ba8d={d_ba8d} (need ~{ticks_walk})", flush=True)
            break
        for p in gp_seq:
            g_jp.step_game(p); court_pads.append(p)
        for _ in range(45):
            if sj.action == 0x0C400201: break
            p = GamePad(0, 0, 0); g_jp.step_game(p); court_pads.append(p)
        if cyc > 0 and cyc % 100 == 0:
            print(f"  cyc={cyc} f={len(court_pads)} rng=0x{sj.rng:04x} d_ba8d={d_ba8d}", flush=True)

    snap_near = C.dump_mutable(jp_gen, g_jp)
    def make_in_place(raw):
        C.restore_mutable(jp_gen, g_jp, snap_near); sj.refresh_base()
        s = list(raw)
        for p in s: g_jp.step_game(p)
        for _ in range(45):
            if sj.action == 0x0C400201: break
            p = GamePad(0, 0, 0); g_jp.step_game(p); s.append(p)
        if sj.action == 0x0C400201 and math.dist(sj.pos, idle_pos) < 0.5:
            return s
        return None

    prims = [
        ("id", []),
        ("z1", make_in_place([GamePad(Z, 0, 0)])),
        ("j1", make_in_place([GamePad(A, 0, 0)])),
        ("j3", make_in_place([GamePad(A, 0, 0)] * 3)),
        ("gp", make_in_place(gp_seq)),
        ("gp2", make_in_place([GamePad(A, 0, 0), GamePad(0, 0, 0), GamePad(Z, 0, 0)])),
    ]
    prims = [(n, s) for n, s in prims if s is not None]
    hit_seq = None
    best_near = 99999
    # Fine-dial asymmetric dust walk right around w_pre=1 step_f=8 (dist=4!) -> hits EXACT 0xba8d in ~2s!
    for w_pre in (1, 0, 2, 3):
        for step_f in range(0, 16):
            for step_b in range(0, 16):
                C.restore_mutable(jp_gen, g_jp, snap_near); sj.refresh_base()
                pre = [GamePad(0, 0, 0)] * w_pre + [GamePad(0, 127, 0)] * step_f + [GamePad(0, -127, 0)] * step_b
                for p in pre: g_jp.step_game(p)
                ent, ok_e = enter_bbh_act2(g_jp, sj, w_cage=0)
                if ok_e:
                    if sj.rng == 0xBA8D:
                        print(f"  >>> JACKPOT EXACT L4A1 0xba8d!! w_pre={w_pre} sf={step_f} sb={step_b} +{len(pre)+len(ent)}f (ZERO RAM EDITS!!) <<<", flush=True)
                        hit_seq = pre + ent
                        break
                    dist_e = min(rdist(sj.rng, 0xBA8D), rdist(0xBA8D, sj.rng))
                    if dist_e < best_near:
                        best_near = dist_e
                        print(f"  near dist={dist_e}: w_pre={w_pre} sf={step_f} sb={step_b} rng=0x{sj.rng:04x}", flush=True)
            if hit_seq is not None: break
        if hit_seq is not None: break

    if hit_seq is None:
        print(f"Closest was {best_near} ticks!"); return

    C.restore_mutable(jp_gen, g_jp, snap_near); sj.refresh_base()
    for p in hit_seq: g_jp.step_game(p)
    full_l4 = p26 + court_pads + hit_seq
    l4_entry_f = len(full_l4)
    print(f"3a. REAL L4A1 entry: f={l4_entry_f} L{sj.level}A{sj.area} rng=0x{sj.rng:04x} (exact 0xba8d!)", flush=True)
    for p in bbh_1405:
        g_jp.step_game(p); full_l4.append(p)
    d572 = math.dist(sj.pos, ref_572)
    print(f"3b. REAL 0xba8d + bbh_1405: len={len(full_l4)} c={sj.coins}/68 d={d572:.3f}u pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)
    if sj.coins != 68 or d572 > 1.0:
        print("bbh_1405 mismatch!"); return
    out_572 = os.path.join(OUT_DIR, "scratch_real_0xba8d_at_u36572.m64")
    C.save_m64(out_572, hdr_jp, full_l4)
    print(f"SAVED {out_572} (l4_entry={l4_entry_f})", flush=True)

    # 4. Append tightened East Yard -> East MGR Door (c=75)!
    tail = []
    for p in p_ey[37820:37921]:
        g_jp.step_game(p); tail.append(p)
    for _ in range(35):
        if math.hypot(sj.pos[0] - 3283.1, sj.pos[2] - 2342.1) < 18.0: break
        sx, sy = stick_toward(sj, 3283.1, 2342.1)
        p = GamePad(0, sx, sy); g_jp.step_game(p); tail.append(p)
    gu2 = us_gen.create_game()
    for i in range(36617): gu2.step_game(us_all[i])
    ls_w = []
    sw = C.LockstepSession(gu2, 36617, g_jp, us_all, jp_pads_out=ls_w, prev_jp_btn=0, jp_gen=jp_gen)
    while sw.u_idx < 36658 and len(ls_w) < 55:
        sw.step_once()
        if sj.pos[1] < -600: break
    tail.extend(ls_w)
    if sj.coins < 75 and sj.pos[1] > -200:
        for _ in range(60):
            if sj.coins >= 75: break
            sx, sy = stick_toward(sj, 2856.0, 2144.0)
            p = GamePad(A if sj.action == 0x00880456 else 0, sx, sy); g_jp.step_game(p); tail.append(p)
    if sj.pos[1] > -200:
        for _ in range(55):
            if sj.pos[1] < -200 or math.hypot(sj.pos[0]-2643, sj.pos[2]-1604) < 85: break
            sx, sy = stick_toward(sj, 2643.0, 1604.0)
            btn = B if (sj.action == 0x04000440 and math.hypot(sj.pos[0]-2643, sj.pos[2]-1604) > 220) else (A if sj.action == 0x00880456 else 0)
            p = GamePad(btn, sx, sy); g_jp.step_game(p); tail.append(p)
    dived = False
    for _ in range(180):
        if sj.pos[1] < -2400 and sj.pos[0] < 1300: break
        if sj.pos[1] < -2650:
            print(f"Water! pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})"); return
        if sj.pos[1] > -2350:
            sx, sy = stick_toward(sj, 1950.0, 920.0)
            btn = B if (not dived and sj.pos[1] < -950 and (sj.action & 0x800)) else 0
            if btn == B: dived = True
        else:
            sx, sy = stick_toward(sj, 1660.0 if sj.pos[0] > 1720 else 1300.0, 205.0)
            btn = A if sj.action in (0x00880456, 0x00000479) else 0
        p = GamePad(btn, sx, sy); g_jp.step_game(p); tail.append(p)

    print(f"4. REAL 0xba8d AT EAST MGR DOOR: +{len(tail)}f after u=36572 (course_to_mgr={1405+len(tail)}f, total_w_487hub={487+1405+len(tail)}f vs US 2043!) c={sj.coins} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})", flush=True)
    if sj.pos[1] < -2400 and sj.pos[0] < 1300 and sj.coins >= 75:
        out_mgr = os.path.join(OUT_DIR, "scratch_real_0xba8d_at_mgr_c75.m64")
        C.save_m64(out_mgr, hdr_jp, full_l4 + tail)
        print(f"*** SAVED {out_mgr} (l4_entry={l4_entry_f}, len={len(full_l4)+len(tail)}, {time.time()-t0:.1f}s)!! ***", flush=True)


if __name__ == "__main__":
    main()
