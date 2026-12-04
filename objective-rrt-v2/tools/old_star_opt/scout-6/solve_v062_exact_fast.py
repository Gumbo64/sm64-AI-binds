#!/usr/bin/env python3
"""Crush V062 JRB:100c+S4 from +2,488f down to <= +40f (exact 7310M reconvergence!) by scanning
L6A1 waits (0..80f) + short dust-burns (skid/crouch/dive/GP) + fine wait padding (0..20f) to hit
BOTH the winning gGlobalTimer phase AND RNG for c=100 at u=79527 -> exact LockstepSession finish to L6A1!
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


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr61, v61 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v061.m64"))

    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(77471): gu.step_game(up[f])
    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in v61: gj.step_game(p)

    # Lockstep to controllable wakeup in L6A1
    ls0 = jc.LockstepSession(gu, 77471, gj, up, jp_pads_out=[], jp_gen=jg)
    while sj.action not in (0x0C400201, 0x04000440, 0x04000470, 0x04000471) and ls0.u_idx < 77750:
        ls0.step_once()
    pre_wake = list(ls0.jp_pads); u_wake = ls0.u_idx
    snap_wake = jc.dump_mutable(jg, gj)

    ls_b = jc.LockstepSession(gu, u_wake, gj, up, jp_pads_out=[], jp_gen=jg)
    paint_xyz = None
    while sj.level == 6:
        ls_b.step_once()
        if paint_xyz is None and sj.action == 0x1300: paint_xyz = sj.pos
    pads_to_as = list(ls_b.jp_pads)
    while not (sj.level == 12 and sj.area == 1): ls_b.step_once()
    base_as_pads = list(ls_b.jp_pads)[len(pads_to_as):]
    u_jrb = ls_b.u_idx
    base_ent = len(pre_wake) + len(ls_b.jp_pads)
    print(f"V062 wakeup u={u_wake} (+{len(pre_wake)}f), base_ent={base_ent}f, u_jrb={u_jrb}", flush=True)

    # Wait: check exact US visit end (L6A1 act=0x1926 after V062)
    gu_e = ug.create_game(); su_e = jc.FastState(gu_e, jc.US)
    for f in range(80100):
        gu_e.step_game(up[f])
        if f > 79800 and su_e.level == 6 and su_e.area == 1 and su_e.action == 0x1926:
            u62_end = f + 1; break
    print(f"US V062: 77471..{u62_end} (dur={u62_end-77471}f)", flush=True)

    u_seg_box = [up[f] for f in range(u_jrb, 77970)]   # after 3-coin box (k=232 -> c==3!)
    u_seg_cav = [up[f] for f in range(77970, 78430)]   # after underwater cave (k=694 -> c==57!)
    u_seg_shp = [up[f] for f in range(78430, 79535)]   # up to 100c on ship deck!

    px, py, pz = paint_xyz
    def enter_jrb(seq, use_base_walk=False, wait_as=0):
        jc.restore_mutable(jg, gj, snap_wake)
        pads = list(pre_wake)
        for p in seq:
            gj.step_game(p); pads.append(p)
            if sj.level != 6: return None
        if use_base_walk:
            for p in pads_to_as:
                gj.step_game(p); pads.append(p)
                if sj.level == 12: break
        else:
            for _ in range(55):
                if sj.action == 0x1300: break
                dx = px - sj.pos[0]; dz = pz - sj.pos[2]
                cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
                cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
                rel = math.atan2(dx, dz) - cy
                sx = max(-127, min(127, int(round(127.0 * math.sin(rel)))))
                sy = max(-127, min(127, int(round(-127.0 * math.cos(rel)))))
                p = GamePad(0x8000 if math.hypot(dx, dz) < 160 else 0, sx, sy)
                gj.step_game(p); pads.append(p)
            if sj.action != 0x1300: return None
            for _ in range(95):
                p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p)
                if sj.level == 12: break
        if sj.level != 12: return None
        # Optional Act Select wait (pure GT shift, ZERO pos/RNG drift!)
        for _ in range(wait_as):
            p = GamePad(0, 0, 0); gj.step_game(p); pads.append(p)
            if sj.level == 12 and sj.area == 1: break
        for p in base_as_pads:
            gj.step_game(p); pads.append(p)
            if sj.level == 12 and sj.area == 1: break
        if not (sj.level == 12 and sj.area == 1): return None
        return pads

    # Phase 1: Test pure L6A1 wait (0..60f) x ActSelect wait (0..25f) -- wait: ActSelect wait ONLY shifts GT!
    # Wait: test L6A1 wait 0..80f first (fast!)
    hits = []  # (df, name, pads, r_ent, gt_ent)
    seen = set()

    def eval_cand(name, pads):
        df = len(pads) - base_ent
        if df > 160: return False
        gt_e = ctypes.c_uint32.from_address(sj.base + sj.A["gGlobalTimer"]).value
        r_e = sj.rng
        key = (r_e, gt_e % 120)
        if key in seen: return False
        seen.add(key)
        for p in u_seg_box: gj.step_game(p)
        c_box = sj.coins
        if c_box < 3: return False
        for p in u_seg_cav: gj.step_game(p)
        c_cav = sj.coins
        if c_cav < 57: return False
        for p in u_seg_shp: gj.step_game(p)
        c_shp = sj.coins
        print(f"  *** [V062 HIT!!] {name:20s} df={df:+3d}f c_box={c_box} c_cav={c_cav} c_shp={c_shp} rng={r_e:#06x} gt={gt_e} ***", flush=True)
        if c_shp >= 100:
            hits.append((df, name, pads, r_e, gt_e))
            return True
        return False

    print("1. Scanning pure L6A1 wait (0..150)...", flush=True)
    for w_l6 in range(0, 151):
        pads = enter_jrb([GamePad(0, 0, 0)] * w_l6, use_base_walk=True, wait_as=0)
        if pads is not None and eval_cand(f"w{w_l6}", pads):
            if min(h[0] for h in hits) <= 35: break

    # Phase 2: Short dust-burns (skid/crouch/dive/hop) + fine wait (0..25) to independently hit BOTH box=3 AND cave=57!
    if not hits or min(h[0] for h in hits) > 35:
        print(f"2. Scanning short dust-burns + L6A1 wait (current hits={len(hits)})...", flush=True)
        rr = random.Random(622026)
        dirs = [(127,0),(-127,0),(0,127),(0,-127),(90,90),(-90,90),(90,-90),(-90,-90)]
        for att in range(600):
            w0 = rr.randint(0, 20)
            sx, sy = rr.choice(dirs)
            kind = rr.choice(["crouch", "skid", "dive", "hop", "gp"])
            if kind == "crouch": seq = [GamePad(0,0,0)]*w0 + [GamePad(0,sx,sy)]*rr.randint(3,7) + [GamePad(0x2000,sx,sy)]*rr.randint(2,9)
            elif kind == "skid": seq = [GamePad(0,0,0)]*w0 + [GamePad(0,sx,sy)]*rr.randint(4,8) + [GamePad(0,-sx,-sy)]*rr.randint(2,7)
            elif kind == "dive": seq = [GamePad(0,0,0)]*w0 + [GamePad(0,sx,sy)]*rr.randint(3,6) + [GamePad(0x4000,sx,sy)] + [GamePad(0,0,0)]*rr.randint(2,9)
            elif kind == "hop": seq = [GamePad(0,0,0)]*w0 + [GamePad(0x8000,sx,sy)]*rr.randint(2,4) + [GamePad(0,sx,sy)]*rr.randint(3,6)
            else: seq = [GamePad(0,0,0)]*w0 + [GamePad(0x8000,0,0)]*3 + [GamePad(0x2000,0,0)]*2 + [GamePad(0,0,0)]*20
            pads = enter_jrb(seq, use_base_walk=False, wait_as=0)
            if pads is not None and eval_cand(f"{kind}{att}", pads):
                if min(h[0] for h in hits) <= 35: break

    assert hits, "No c=100 hit found in V062 scan!"
    hits.sort(key=lambda t: t[0])
    df_b, name_b, ent_pads, r_b, gt_b = hits[0]
    print(f"\nBest V062 100c hit: {name_b} df={df_b:+d}f rng={r_b:#06x} gt={gt_b}", flush=True)

    # Now finish from u_jrb to L6A1 act=0x1926 using LockstepSession (handles 1-2f JP/US star-dance diff!)
    gu_f = ug.create_game(); su_f = jc.FastState(gu_f, jc.US)
    for f in range(u_jrb): gu_f.step_game(up[f])
    gj_f = jg.create_game(); sj_f = jc.FastState(gj_f, jc.JP)
    for p in list(v61) + ent_pads: gj_f.step_game(p)
    ls_f = jc.LockstepSession(gu_f, u_jrb, gj_f, up, jp_pads_out=[], jp_gen=jg)
    while ls_f.u_idx < u62_end + 80:
        ls_f.step_once()
        if sj_f.stars >= 67 and sj_f.level == 6 and sj_f.area == 1 and sj_f.action == 0x1926:
            break
    full_pads = list(v61) + ent_pads + list(ls_f.jp_pads)
    dur = len(full_pads) - len(v61)
    print(f"V062 Lockstep finish: len={len(full_pads)} dur={dur}f vs US {u62_end-77471}f -> DELTA={dur-(u62_end-77471):+d}f lv={sj_f.level}.{sj_f.area} st={sj_f.stars} jrb={sj_f.course_stars[2]:#04x} act={sj_f.action:#x} rng={sj_f.rng:#06x}", flush=True)
    assert sj_f.level == 6 and sj_f.area == 1 and sj_f.action == 0x1926 and sj_f.stars == 67 and sj_f.course_stars[2] == 0x49

    out_m64 = OUT_RUNS / "v062_jrb_100c_s4_fast.m64"
    jc.save_m64(str(out_m64), hdr61, full_pads)
    print(f"SAVED {out_m64}!!", flush=True)


if __name__ == "__main__":
    main()
