#!/usr/bin/env python3
"""Scan L6A2 WDW-room dust-burns from chain/v090.m64 (100% GT-independent!) to:
  1. Hit 100c verbatim (DELTA <= +35f!) if any unique RNG hits 100c!
  2. Otherwise save the highest-coin (c >= 95..99!) L11A2 checkpoint (v091_highc_ckpt.m64) where
     permanent uncollected coins s=76 (+2c @ (1089,-1279,648..968)), s=18 (+1c @ (-770,-306,3140)) +
     bounced coins easily push Mario to 100c -> 89* -> S5 (-770,-1600,3600) -> 90* wdw=0x79!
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


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr90, v90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))

    # Find exact US V091 start & end & WDW entry
    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(109300): gu.step_game(up[f])
    u91_0 = u91_1 = u_wdw_ent = None
    for f in range(109300, 111600):
        gu.step_game(up[f])
        if u91_0 is None and su.level == 6 and su.area == 2 and su.action == 0x1926: u91_0 = f
        if u91_0 is not None and u_wdw_ent is None and su.level == 11 and su.area == 1: u_wdw_ent = f + 1
        if u_wdw_ent is not None and f > u_wdw_ent + 1000 and su.level == 6 and su.area == 2 and su.action == 0x1926:
            u91_1 = f; break
    print(f"US V091: {u91_0}..{u91_1} (dur={u91_1-u91_0}f), u_wdw_ent={u_wdw_ent}", flush=True)

    # Replay v90 -> LockstepSession into WDW painting & Act Select to get exact anchor & Act Select pads!
    gj = jg.create_game(); sj = jc.FastState(gj, jc.JP)
    for p in v90: gj.step_game(p)
    gu0 = ug.create_game()
    for f in range(u91_0): gu0.step_game(up[f])
    ls0 = jc.LockstepSession(gu0, u91_0, gj, up, jp_pads_out=[], jp_gen=jg)
    while sj.action not in (0x0C400201, 0x04000440) and ls0.u_idx < u91_0 + 200:
        ls0.step_once()
    pre_wake = list(ls0.jp_pads)
    u_wake = ls0.u_idx
    snap_wake = jc.dump_mutable(jg, gj)
    print(f"L6A2 wakeup: u_wake={u_wake} (+{len(pre_wake)}f) pos={tuple(round(x,1) for x in sj.pos)} act={sj.action:#x} rng={sj.rng:#06x}", flush=True)

    ls_b = jc.LockstepSession(gu0, u_wake, gj, up, jp_pads_out=[], jp_gen=jg)
    paint_xyz = None
    k_paint = None
    while sj.level == 6:
        ls_b.step_once()
        if paint_xyz is None and sj.action == 0x1300:
            paint_xyz = sj.pos
            k_paint = len(ls_b.jp_pads)
    pads_to_as = list(ls_b.jp_pads)
    while not (sj.level == 11 and sj.area == 1):
        ls_b.step_once()
    base_as_pads = list(ls_b.jp_pads)[len(pads_to_as):]
    base_ent_len = len(pre_wake) + len(ls_b.jp_pads)
    u_wdw_after_ls = ls_b.u_idx
    print(f"Baseline WDW entry: len={base_ent_len}f (k_paint={k_paint}, to_as={len(pads_to_as)}, as={len(base_as_pads)}) paint_xyz={tuple(round(x,1) for x in paint_xyz)} wdw_pos={tuple(round(x,1) for x in sj.pos)} rng={sj.rng:#06x}", flush=True)

    # Check if Mario is on the floor right in front of WDW painting (y=1203, near (-659, 1203, -350))!
    jc.restore_mutable(jg, gj, snap_wake)
    # Wait: print wakeup -> painting trajectory briefly to know exact water-level entry height!
    k_anchor = 0
    for idx_k in range(min(k_paint, len(pads_to_as))):
        if idx_k % 15 == 0 or idx_k >= k_paint - 10:
            print(f"  l6 k={idx_k:3d} pos=({sj.pos[0]:7.1f},{sj.pos[1]:6.1f},{sj.pos[2]:7.1f}) fv={sj.fvel:5.1f} act={sj.action:#010x}")
        gj.step_game(pads_to_as[idx_k])

    # Note: WDW painting water level depends on ENTRY Y! Check paint_xyz[1] and match that exact Y!
    # Look at wakeup pos: v090 exited WDW painting, so Mario is ALREADY standing right in front of WDW painting!!
    # So we burn dust RIGHT AT snap_wake (standing right in front of WDW painting!), then walk back to wakeup_pos
    # OR steer straight into paint_xyz at matching Y!
    gu_wdw = ug.create_game()
    for f in range(u_wdw_after_ls): gu_wdw.step_game(up[f])
    snap_u_wdw = jc.dump_mutable(ug, gu_wdw)
    wdw_to_a2 = [up[f] for f in range(u_wdw_after_ls, 110275)]   # Area 1 Box1+Box2 -> check c >= 57!
    wdw_to_end = [up[f] for f in range(110275, 111085)]          # Area 2 -> check c at u=111085!

    # Wait: since Mario wakes up right in front of WDW painting at (-659, 1203, -350),
    # let's steer into WDW painting at the exact height of paint_xyz!
    px, py, pz = paint_xyz
    def enter_wdw_painting(max_f=42):
        pads = []; jumped = False
        for k in range(max_f):
            if sj.action == 0x1300: return pads, True
            dx = px - sj.pos[0]; dz = pz - sj.pos[2]
            dist = math.hypot(dx, dz)
            cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
            cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
            rel = math.atan2(dx, dz) - cy
            sx = max(-127, min(127, int(round(127.0 * math.sin(rel)))))
            sy = max(-127, min(127, int(round(-127.0 * math.cos(rel)))))
            btn = 0
            # Match low/mid/high entry height!
            if py > 1420.0:
                if dist < 240.0 and sj.pos[1] < py - 20.0:
                    btn = 0x8000
            else:
                if dist < 160.0 and sj.pos[1] < py - 15.0:
                    btn = 0x8000
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
        return pads, (sj.action == 0x1300)

    rr = random.Random(91001)
    dirs = [(127, 0), (-127, 0), (0, 127), (0, -127), (90, 90), (-90, 90), (90, -90), (-90, -90)]
    prefixes = [[GamePad(0, 0, 0)] * w for w in range(8)]
    # Structured dive-slide / GP / skid burns at wakeup!
    for d in dirs[:4]:
        for slf in range(2, 18):
            prefixes.append([GamePad(0, d[0], d[1])] * 4 + [GamePad(0x4000, d[0], d[1])] + [GamePad(0, 0, 0)] * slf)
        for gph in range(2, 8):
            prefixes.append([GamePad(0x8000, d[0], d[1])] * gph + [GamePad(0x2000, 0, 0)] * 2 + [GamePad(0, 0, 0)] * 14)
    for _ in range(1400):
        seq = [GamePad(0, 0, 0)] * rr.randint(0, 4)
        for _s in range(rr.choice([1, 2, 3])):
            if len(seq) >= 34: break
            kind = rr.choice(["walk_skid", "dive_slide", "crouch_slide", "gp", "hop"])
            sx, sy = rr.choice(dirs)
            if kind == "walk_skid":
                seq.extend([GamePad(0, sx, sy)] * rr.randint(4, 10))
                seq.extend([GamePad(0, -sx, -sy)] * rr.randint(3, 8))
            elif kind == "dive_slide":
                seq.extend([GamePad(0, sx, sy)] * rr.randint(3, 7))
                seq.append(GamePad(0x4000, sx, sy))
                seq.extend([GamePad(0, 0, 0)] * rr.randint(3, 12))
            elif kind == "crouch_slide":
                seq.extend([GamePad(0, sx, sy)] * rr.randint(4, 8))
                seq.extend([GamePad(0x2000, sx, sy)] * rr.randint(4, 10))
            elif kind == "gp":
                seq.extend([GamePad(0x8000, sx, sy)] * rr.randint(2, 6))
                seq.extend([GamePad(0x2000, 0, 0)] * 2)
                seq.extend([GamePad(0, 0, 0)] * rr.randint(10, 16))
            elif kind == "hop":
                seq.extend([GamePad(0x8000, sx, sy)] * rr.randint(2, 5))
                seq.extend([GamePad(0, sx, sy)] * rr.randint(6, 10))
        if len(seq) <= 36:
            prefixes.append(seq)
    prefixes.sort(key=len)

    seen_rng = set()
    best_cand = None  # (c_end, -df, entry_pads, r_ent)
    tried = 0; entered_cnt = 0; c58_cnt = 0

    for seq in prefixes:
        jc.restore_mutable(jg, gj, snap_wake)
        pads_l6 = []; ok_w = False
        for p in seq:
            gj.step_game(p); pads_l6.append(p)
            if sj.action == 0x1300: ok_w = True; break
            if sj.level != 6: break
        if sj.level != 6: continue
        if not ok_w:
            stp, ok_w = enter_wdw_painting(max_f=42)
            if not ok_w: continue
            pads_l6.extend(stp)
        for _ in range(95):
            gj.step_game(GamePad(0, 0, 0)); pads_l6.append(GamePad(0, 0, 0))
            if sj.level == 11: break
        if sj.level != 11 or sj.area != 2: continue
        pads_as = []
        for p in base_as_pads:
            gj.step_game(p); pads_as.append(p)
            if sj.level == 11 and sj.area == 1: break
        if not (sj.level == 11 and sj.area == 1): continue
        entered_cnt += 1
        entry_pads = pre_wake + pads_l6 + pads_as
        df_e = len(entry_pads) - base_ent_len
        if df_e > 60: continue
        r_ent = sj.rng
        if r_ent in seen_rng: continue
        seen_rng.add(r_ent)
        tried += 1

        # Stage 1: Check Area 1 coins (fast! ~620f)
        for p in wdw_to_a2: gj.step_game(p)
        c_a1 = sj.coins
        if c_a1 < 55:
            continue
        if c_a1 >= 57: c58_cnt += 1
        # Stage 2: Check Area 2 end coins!
        for p in wdw_to_end: gj.step_game(p)
        c_end = sj.coins
        if sj.level == 11 and sj.area == 2:
            if best_cand is None or (c_end, -df_e) > (best_cand[0], best_cand[1]):
                best_cand = (c_end, -df_e, entry_pads, r_ent)
                print(f"  [NEW BEST!] tried={tried} (entered={entered_cnt}) df={df_e:+d}f rng={r_ent:#06x} c_a1={c_a1} c_end={c_end}", flush=True)
            if c_end >= 100:
                print("  *** HIT 100c VERBATIM!! ***", flush=True)
                break
        if tried >= 250 and best_cand and best_cand[0] >= 96:
            break

    print(f"\nDone: entered={entered_cnt} tried={tried} unique WDW RNGs, c_a1>=57: {c58_cnt}, best={best_cand[0] if best_cand else None}", flush=True)
    if best_cand is not None:
        ce, ndf, ep, re = best_cand
        ckpt_path = OUT_TOOLS / "v091_highc_ckpt.m64"
        jc.save_m64(str(ckpt_path), hdr90, list(v90) + ep + wdw_to_a2 + wdw_to_end)
        print(f"Saved {ckpt_path.name}! c_end={ce} df={-ndf:+d}f rng={re:#06x} len={len(v90)+len(ep)+len(wdw_to_a2)+len(wdw_to_end)}", flush=True)


if __name__ == "__main__":
    main()
