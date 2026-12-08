#!/usr/bin/env python3
"""Crush V062 JRB:100c+S4 from +2,488f down to <= +50f!
Strategy:
  1. From chain/v061.m64 + wait_14 (+14f in L6A1) -> exact 7310M replay (dp=0.00!) up to u=79397 (c=93, pos=(4279,1536,5708))!
  2. Grab s=186 (4446, 1536, 5926) (+1c -> c=94, ~12f detour right on the flat y=1536 cliff!).
  3. Re-converge onto US 7310M's ship trajectory (u=79400..79530) via camera-guided beam to grab:
       - Red Coin #6 (4833, 1647, 4725) -> c=96
       - Red Coin #7 (5303, 2087, 1403) -> c=98
       - Red Coin #8 (4495, 2155, 1185) -> c=100! (100c star spawns right on Mario!)
     Collect 100c star (66*, jrb=0x41) -> grab S4 (4900, 2400, 800) (67*, jrb=0x49) -> Save Menu -> L6A1 act=0x1926!
  4. Standalone Frame-0 continuous JP verification + #211 GT/RNG invariance check!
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


def clamp_s(v):
    return max(-127, min(127, int(round(v))))


def stick_for_angle(sj, world_ang, mag=127.0):
    cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
    cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
    rel = world_ang - cy
    return clamp_s(mag * math.sin(rel)), clamp_s(-mag * math.cos(rel))


def find_100c_star(sj):
    pool = sj.A["gObjectPool"]
    for s in range(240):
        oa = pool + s * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        if jc.read_u32(sj.base, oa + 0x130) == 0x1000:
            bp = jc.read_u32(sj.base, oa + 0x188)
            if (bp >> 24) == 6:
                return tuple(struct.unpack("<f", struct.pack("<I", jc.read_u32(sj.base, oa + 0xA0 + 4 * k)))[0] for k in range(3))
    return None


def find_s4_star(sj):
    pool = sj.A["gObjectPool"]
    for s in range(240):
        oa = pool + s * 0x260
        if not (jc.read_u16(sj.base, oa + 0x74) & 1): continue
        if jc.read_u32(sj.base, oa + 0x130) == 0x1000:
            bp = jc.read_u32(sj.base, oa + 0x188)
            if (bp >> 24) == 3:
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
        elif kind == "run_l35": ang += 0.6
        elif kind == "run_r35": ang -= 0.6
        elif kind == "run_l75": ang += 1.3
        elif kind == "run_r75": ang -= 1.3
        elif kind == "jump":
            if k < 4: btn = 0x8000
        elif kind == "jump_l40":
            ang += 0.7
            if k < 4: btn = 0x8000
        elif kind == "jump_r40":
            ang -= 0.7
            if k < 4: btn = 0x8000
        elif kind == "longjump":
            if k == 0: btn = 0x2000
            elif k in (1, 2): btn = 0xA000
        elif kind == "dive":
            if k == 0: btn = 0x4000
            elif k == 4: btn = 0x8000
        elif kind == "sideflip":
            if k < 2: ang += math.pi
            elif k < 5: btn = 0x8000
        elif kind == "backflip":
            if k == 0: btn = 0x2000
            elif k < 4: btn = 0xA000
            ang += math.pi
        elif kind == "wait":
            p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p); continue
        sx, sy = stick_for_angle(sj, ang, 127.0)
        p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
    return pads


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr61, v61 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v061.m64"))

    # Get US reference states at u=79397..79535 for exact guidance!
    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(77471): gu.step_game(up[f])
    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in v61: gj.step_game(p)

    ls0 = jc.LockstepSession(gu, 77471, gj, up, jp_pads_out=[], jp_gen=jg)
    while sj.action not in (0x0C400201, 0x04000440): ls0.step_once()
    pre_wake = list(ls0.jp_pads); u_wake = ls0.u_idx
    snap_wake = jc.dump_mutable(jg, gj)

    ls_b = jc.LockstepSession(gu, u_wake, gj, up, jp_pads_out=[], jp_gen=jg)
    while sj.level == 6: ls_b.step_once()
    pads_to_as = list(ls_b.jp_pads)
    while not (sj.level == 12 and sj.area == 1): ls_b.step_once()
    base_as_pads = list(ls_b.jp_pads)[len(pads_to_as):]
    u_jrb = ls_b.u_idx

    # Build wait_14 up to u=79397 (c=93, right beside s=186!)
    jc.restore_mutable(jg, gj, snap_wake)
    all_pads = list(v61) + list(pre_wake) + [GamePad(0, 0, 0)] * 14
    for _ in range(14): gj.step_game(GamePad(0, 0, 0))
    for p in pads_to_as:
        gj.step_game(p); all_pads.append(p)
        if sj.level == 12: break
    for p in base_as_pads:
        gj.step_game(p); all_pads.append(p)
        if sj.level == 12 and sj.area == 1: break

    for f in range(u_jrb, 79398):
        p = up[f]; gj.step_game(p); all_pads.append(p)
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"At u=79398 (wait_14): len={len(all_pads)} c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)} yaw={sj.yaw} fv={sj.fvel:.1f} act={sj.action:#x}", flush=True)

    # First check: what happens if we just grab s=186 (4446, 1536, 5926) and re-latch (4342, 1536, 5638) -> replay up[79400:]?!
    # Print US trajectory u=79398..79460 briefly to know exact re-latch state!
    gu2 = ug.create_game(); su2 = jc.FastState(gu2, jc.US)
    for f in range(79398): gu2.step_game(up[f])
    us_traj = {}
    for f in range(79398, 79540):
        gu2.step_game(up[f])
        us_traj[f] = (su2.pos, su2.yaw, su2.fvel, su2.action, su2.coins)
        if f in (79400, 79410, 79421, 79440, 79460, 79480, 79496, 79515, 79526):
            print(f"  US u={f}: c={su2.coins} pos={tuple(round(x,1) for x in su2.pos)} yaw={su2.yaw} fv={su2.fvel:.1f} act={su2.action:#x}", flush=True)

    macros = ["run", "run_l35", "run_r35", "run_l75", "run_r75", "jump", "jump_l40", "jump_r40", "longjump", "dive", "sideflip", "backflip", "wait"]

    def beam_to(cur_snap, tgt_fn, score_fn, done_fn, max_steps=45, step_f=5, beam_w=28, label="b"):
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
                    if sj.level != 12 or sj.area != 1 or sj.pos[1] < 1200.0: continue
                    if done_fn(sj):
                        print(f"  [{label}] DONE at step={step+1} (+{(step+1)*step_f}f)! c={sj.coins} st={sj.stars} jrb={sj.course_stars[2]:#04x} pos={tuple(round(x,1) for x in sj.pos)} act={sj.action:#x}", flush=True)
                        return jc.dump_mutable(jg, gj), pa + ps
                    sc = score_fn(sj)
                    gk = (int(sj.pos[0]//90), int(sj.pos[1]//90), int(sj.pos[2]//90), sj.coins, sj.stars)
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
                print(f"  [{label}] step={step+1:2d} (+{(step+1)*step_f:3d}f) c={sj.coins} st={sj.stars} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
        return None, None

    # Step 1: Grab s=186 (4446, 1536, 5926) -> c=94!
    S186 = (4446.0, 1536.0, 5926.0)
    sn_n, ps_n = beam_to(
        snap_cur,
        tgt_fn=lambda st: S186,
        score_fn=lambda st: -5000.0 * (st.coins - 93) + math.dist(st.pos, S186),
        done_fn=lambda st: st.coins >= 94,
        max_steps=16, step_f=3, beam_w=24, label="GRAB_S186",
    )
    assert sn_n is not None, "Failed GRAB_S186!"
    snap_cur = sn_n; all_pads.extend(ps_n)

    # Step 2: Grab Red Coin #6 (4900, 1800, 4700) -> c=96!
    RC6 = (4900.0, 1800.0, 4700.0)
    sn_n, ps_n = beam_to(
        snap_cur,
        tgt_fn=lambda st: RC6,
        score_fn=lambda st: -8000.0 * (st.coins - 94) + math.dist(st.pos, RC6),
        done_fn=lambda st: st.coins >= 96,
        max_steps=35, step_f=4, beam_w=28, label="RC6",
    )
    assert sn_n is not None, "Failed RC6!"
    snap_cur = sn_n; all_pads.extend(ps_n)

    # Step 3: Jump/long-jump up the east ship stern ramp (US path: (5580,1566,2854) -> (5598,2036,1926)) -> RC7!
    RC7 = (5303.0, 2087.0, 1403.0)
    def tgt_rc7(st):
        if st.pos[2] > 3200.0: return (5450.0, 1560.0, 2850.0)
        if st.pos[2] > 2050.0: return (5580.0, 2040.0, 1920.0)
        return RC7
    def sc_rc7(st):
        if st.pos[2] > 3200.0: return -10000.0 * (st.coins - 96) + math.dist(st.pos, (5450.0, 1560.0, 2850.0)) + 2000.0
        if st.pos[2] > 2050.0: return -10000.0 * (st.coins - 96) + math.dist(st.pos, (5580.0, 2040.0, 1920.0)) + 1000.0
        return -10000.0 * (st.coins - 96) + math.dist(st.pos, RC7)
    sn_n, ps_n = beam_to(
        snap_cur,
        tgt_fn=tgt_rc7,
        score_fn=sc_rc7,
        done_fn=lambda st: st.coins >= 98,
        max_steps=50, step_f=4, beam_w=32, label="RC7",
    )
    assert sn_n is not None, "Failed RC7!"
    snap_cur = sn_n; all_pads.extend(ps_n)

    # Step 4+5 COMBINED: Grab RC#8 (4495, 2155, 1185) -> c=100, wait out the FIRST cutscene (~98f),
    # and grab star100 BEFORE the 2nd cutscene starts!
    # Check EVERY c==100 arrival candidate by simulating +118f forward (steering into star100 with A held):
    # if stars==66 within 118f, we CANCELED the 100f S4 spawn cutscene (-100f FREE)!!
    RC8 = (4495.0, 2155.0, 1185.0)
    jc.restore_mutable(jg, gj, snap_cur)
    beam = [(math.dist(sj.pos, RC8), snap_cur, [])]
    best_cancel = None  # (total_f, snap_66, pads_to_66)
    best_fallback = None
    for step in range(38):
        cands = []; seen_g = set()
        for _, sn, pa in beam:
            jc.restore_mutable(jg, gj, sn)
            tgt = (4560.0, 1840.0, 1185.0) if sj.pos[0] > 4660.0 else RC8
            for mk in macros:
                jc.restore_mutable(jg, gj, sn)
                ps = run_macro(gj, sj, tgt, mk, n_f=3)
                if sj.level != 12 or sj.area != 1 or sj.pos[1] < 1400.0: continue
                if sj.coins >= 100:
                    # Probe +120f forward to see if star100 is grabbed BEFORE S4's 2nd cutscene (<= 118f)!
                    ps_w = []; hit66 = False
                    for kf in range(122):
                        if sj.stars >= 66: hit66 = True; break
                        s100 = find_100c_star(sj)
                        if s100 is not None:
                            sx, sy = stick_for_angle(sj, math.atan2(s100[0] - sj.pos[0], s100[2] - sj.pos[2]), 127.0)
                            pw = GamePad(0x8000, sx, sy)
                        else:
                            pw = GamePad(0x8000, 0, 0)
                        gj.step_game(pw); ps_w.append(pw)
                    if hit66:
                        tot = len(pa) + len(ps) + len(ps_w)
                        if best_cancel is None or tot < best_cancel[0]:
                            best_cancel = (tot, jc.dump_mutable(jg, gj), pa + ps + ps_w)
                            print(f"  *** [CUTSCENE CANCEL!!] step={step+1} (+{len(pa)+len(ps)}f to RC8, +{len(ps_w)}f to 100c = {tot}f total!) pos={tuple(round(x,1) for x in sj.pos)} ***", flush=True)
                    elif best_fallback is None:
                        best_fallback = (len(pa) + len(ps), jc.dump_mutable(jg, gj), pa + ps)
                    continue
                sc = math.dist(sj.pos, tgt) + 3.0 * max(0.0, 4490.0 - sj.pos[0]) + 3.0 * max(0.0, sj.pos[2] - 1220.0)
                gk = (int(sj.pos[0]//70), int(sj.pos[1]//70), int(sj.pos[2]//70), sj.action & 0xFF)
                cands.append((sc, gk, jc.dump_mutable(jg, gj), pa + ps))
        if best_cancel is not None and (step >= 26 or best_cancel[0] <= 170):
            break
        cands.sort(key=lambda t: t[0])
        beam = []
        for sc, gk, sn, pa in cands:
            if gk in seen_g: continue
            seen_g.add(gk); beam.append((sc, sn, pa))
            if len(beam) >= 36: break
        if not beam: break

    assert best_cancel is not None, "Could not trigger 100c/S4 cutscene cancel!"
    _, snap_cur, ps_c = best_cancel
    all_pads.extend(ps_c)
    jc.restore_mutable(jg, gj, snap_cur)
    print(f"After CUTSCENE-CANCELED 100c grab: len={len(all_pads)} st={sj.stars} jrb={sj.course_stars[2]:#04x} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    # Wait out 100c star dance + dismiss DIALOG_013 by alternating A (on first legal frame after landing)!
    jc.restore_mutable(jg, gj, snap_cur)
    for k_d in range(280):
        p = GamePad(0x8000 if (k_d >= 10 and k_d % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
        if sj.action in (0x0C400201, 0x04000440, 0x0100088C):
            break
    snap_cur = jc.dump_mutable(jg, gj)
    print(f"After 100c dance+DIALOG_013: len={len(all_pads)} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    # Step 6: Grab S4 (4900, 2400, 800) -> stars==67, jrb==0x49!
    S4 = (4900.0, 2400.0, 800.0)
    sn_n, ps_n = beam_to(
        snap_cur,
        tgt_fn=lambda st: find_s4_star(st) or S4,
        score_fn=lambda st: -30000.0 * (1 if st.stars >= 67 else 0) + math.dist(st.pos, find_s4_star(st) or S4),
        done_fn=lambda st: st.stars >= 67,
        max_steps=45, step_f=4, beam_w=28, label="STAR_S4",
    )
    assert sn_n is not None, "Failed STAR_S4!"
    snap_cur = sn_n; all_pads.extend(ps_n)

    # Step 7: Star dance + Save Menu -> L6A1 act=0x1926!
    jc.restore_mutable(jg, gj, snap_cur)
    for k in range(520):
        p = GamePad(0x8000 if (k % 2 == 0) else 0, 0, 0)
        gj.step_game(p); all_pads.append(p)
        if sj.level == 6 and sj.area == 1 and sj.action == 0x1926:
            break

    dur = len(all_pads) - len(v61)
    print(f"\nV062 FAST DONE!! len={len(all_pads)} dur={dur}f vs US 2533f -> DELTA={dur-2533:+d}f (SAVED {5021-dur}f vs #279!)", flush=True)
    print(f"  exit: lv={sj.level}.{sj.area} st={sj.stars} jrb={sj.course_stars[2]:#04x} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)} rng={sj.rng:#06x}", flush=True)
    assert sj.level == 6 and sj.area == 1 and sj.action == 0x1926 and sj.stars == 67 and sj.course_stars[2] == 0x49

    out_m64 = OUT_RUNS / "v062_jrb_100c_s4_fast.m64"
    jc.save_m64(str(out_m64), hdr61, all_pads)

    # Standalone Frame-0 continuous verification + #211 invariance check!
    raw = out_m64.read_bytes()
    crc1, cc = struct.unpack_from("<IH", raw, 0xE4)
    _, opads = jc.load_m64(str(out_m64))
    pref_ok = len(opads) >= len(v61) and all(
        (opads[i].button, opads[i].stick_x, opads[i].stick_y) == (v61[i].button, v61[i].stick_x, v61[i].stick_y)
        for i in range(len(v61))
    )
    gj2 = jg.create_game(); sj2 = jc.FastState(gj2, jc.JP)
    max_c = 0
    for i, p in enumerate(opads):
        gj2.step_game(p)
        if i >= len(v61) and sj2.coins > max_c: max_c = sj2.coins
    print(f"FRAME-0 VERIFY: hdr=({crc1:#010x},{cc:#06x}) pref({len(v61)})={pref_ok} max_c={max_c} st={sj2.stars} jrb={sj2.course_stars[2]:#04x} act={sj2.action:#x} rng={sj2.rng:#06x}", flush=True)
    assert crc1 == 0x4eaa3d0e and cc == 0x004a and pref_ok and max_c >= 100 and sj2.stars == 67 and sj2.course_stars[2] == 0x49

    # #211 Invariance check at V062 start (frame 118879)
    gj3 = jg.create_game(); sj3 = jc.FastState(gj3, jc.JP)
    for p in v61: gj3.step_game(p)
    sn_v62 = jc.dump_mutable(jg, gj3)
    base_rng = sj3.rng; base_gt = ctypes.c_uint32.from_address(sj3.base + sj3.A["gGlobalTimer"]).value
    tail = opads[len(v61):]
    def chk(rv, gv):
        jc.restore_mutable(jg, gj3, sn_v62)
        ctypes.c_uint16.from_address(sj3.base + sj3.A["gRandomSeed16"]).value = rv
        ctypes.c_uint32.from_address(sj3.base + sj3.A["gGlobalTimer"]).value = gv
        for p in tail: gj3.step_game(p)
        return sj3.level == 6 and sj3.area == 1 and sj3.action == 0x1926 and sj3.stars == 67 and sj3.course_stars[2] == 0x49
    gt_ok = sum(chk(base_rng, base_gt + d) for d in range(1, 11))
    rr = random.Random(211062)
    rg_ok = sum(chk(rr.randint(0, 65535), base_gt + rr.randint(1, 5000)) for _ in range(10))
    print(f"#211 Invariance @ V062 start: GT-only={gt_ok}/10, Random(RNG+GT)={rg_ok}/10", flush=True)


if __name__ == "__main__":
    main()
