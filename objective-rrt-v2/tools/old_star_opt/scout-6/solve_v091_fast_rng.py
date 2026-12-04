#!/usr/bin/env python3
"""Build v091_c58_a2_ckpt.m64 (or finish V091 verbatim if c_end==100!) using 100% legitimate
L6A2 dust-burn inputs (ZERO memory patching!) so L11A1 gets 10/10 from Box #2 (c_a1=58)
and arrives in L11A2 at u=111085 with c_end >= 95 + S5 ALREADY SPAWNED + >=6 permanent coins!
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


def next_rng(r):
    if r == 0x560A:
        r = 0
    s0 = ((r & 0xFF) << 8) ^ r
    r = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ r
    s1 = (s0 >> 1) ^ 0xFF80
    if (s0 & 1) == 0:
        if s1 == 0xAA55:
            r = 0
        else:
            r = s1 ^ 0x1FF4
    else:
        r = s1 ^ 0x8180
    return r & 0xFFFF


def main():
    _, up = jc.load_m64(jc.US_M64)
    ug = SM64GameGenerator.from_file(jc.US_ROM)
    jg = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr90, v90 = jc.load_m64(str(ROOT / "tools/jp_port/chain/v090.m64"))

    # Find exact US V091 start/end
    gu = ug.create_game(); su = jc.FastState(gu, jc.US)
    for f in range(109300): gu.step_game(up[f])
    u91_0 = u91_1 = u_wdw_ent = None
    for f in range(109300, 111600):
        gu.step_game(up[f])
        if u91_0 is None and su.level == 6 and su.area == 2 and su.action == 0x1926: u91_0 = f
        if u91_0 is not None and u_wdw_ent is None and su.level == 11 and su.area == 1: u_wdw_ent = f + 1
        if u_wdw_ent is not None and f > u_wdw_ent + 1000 and su.level == 6 and su.area == 2 and su.action == 0x1926:
            u91_1 = f; break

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
    snap_ent_base = jc.dump_mutable(jg, gj)
    r_base = sj.rng

    wdw_to_a2 = [up[f] for f in range(u_wdw_after_ls, 110275)]
    wdw_to_end = [up[f] for f in range(110275, 111085)]
    print(f"Baseline L11A1 entry: base_ent={base_ent_len}f rng={r_base:#06x} paint_xyz={tuple(round(x,1) for x in paint_xyz)}", flush=True)

    # Phase 1: Read-only diagnostic map of RNG cycle k=0..1500 from r_base!
    # Map every rng -> its k index, and find all targets with c_a1 >= 58!
    rng_to_k = {}
    targets = {}  # rng -> (c_end, c_a1, k)
    r = r_base
    best_diag = (0, 0, 0)
    for k in range(1500):
        rng_to_k[r] = k
        jc.restore_mutable(jg, gj, snap_ent_base)
        ctypes.c_uint16.from_address(sj.base + sj.A["gRandomSeed16"]).value = r
        for p in wdw_to_a2: gj.step_game(p)
        if sj.coins >= 58:
            ca1 = sj.coins
            for p in wdw_to_end: gj.step_game(p)
            if sj.level == 11 and sj.area == 2:
                targets[r] = (sj.coins, ca1, k)
                if (sj.coins, -k) > (best_diag[0], -best_diag[2]):
                    best_diag = (sj.coins, ca1, k)
                if sj.coins >= 97:
                    print(f"  [DIAG HIGH!] k={k:4d} rng={r:#06x} c_a1={ca1} c_end={sj.coins} st={sj.stars}", flush=True)
        r = next_rng(r)
    print(f"Phase 1 done: {len(targets)} targets with c_a1>=58 in k=0..1499! Best diag: c_end={best_diag[0]} c_a1={best_diag[1]} k={best_diag[2]}", flush=True)
    # Also print lowest-k targets with c_end >= 95
    low_t = sorted([(k, ce, ca1, rv) for rv, (ce, ca1, k) in targets.items() if ce >= 94])
    for t in low_t[:15]:
        print(f"  target k={t[0]:4d} c_end={t[1]} c_a1={t[2]} rng={t[3]:#06x}", flush=True)
    assert targets, "No c_a1>=58 targets found!"

    # Phase 2: 100% legitimate L6A2 dust-burns (NO RNG PATCHING!) to land on any target RNG!
    px, py, pz = paint_xyz
    def enter_wdw_painting(max_f=48):
        pads = []
        for k in range(max_f):
            if sj.action == 0x1300: return pads, True
            dx = px - sj.pos[0]; dz = pz - sj.pos[2]
            dist = math.hypot(dx, dz)
            cam_p = jc.read_u32(sj.base, sj.A["gCamera"]) & 0x7FFFFFFF
            cy = jc.read_i16(sj.base, cam_p + 0x02) * (2.0 * math.pi / 65536.0)
            rel = math.atan2(dx, dz) - cy
            sx = max(-127, min(127, int(round(127.0 * math.sin(rel)))))
            sy = max(-127, min(127, int(round(-127.0 * math.cos(rel)))))
            btn = 0x8000 if (dist < 165.0 and sj.pos[1] < py - 15.0) else 0
            p = GamePad(btn, sx, sy); gj.step_game(p); pads.append(p)
        return pads, (sj.action == 0x1300)

    def try_enter(seq):
        jc.restore_mutable(jg, gj, snap_wake)
        pads_l6 = []; ok_w = False
        for p in seq:
            gj.step_game(p); pads_l6.append(p)
            if sj.action == 0x1300: ok_w = True; break
            if sj.level != 6: return None
        if sj.level != 6: return None
        if not ok_w:
            stp, ok_w = enter_wdw_painting(48)
            if not ok_w: return None
            pads_l6.extend(stp)
        for _ in range(95):
            gj.step_game(GamePad(0, 0, 0)); pads_l6.append(GamePad(0, 0, 0))
            if sj.level == 11: break
        if sj.level != 11 or sj.area != 2: return None
        pads_as = []
        for p in base_as_pads:
            gj.step_game(p); pads_as.append(p)
            if sj.level == 11 and sj.area == 1: break
        if not (sj.level == 11 and sj.area == 1): return None
        return pre_wake + pads_l6 + pads_as, sj.rng

    # Build a small library of L6A2 dust-burning macro moves (GP burns ~30-45 RNG, dive-slide ~15-25, skid ~8-15)
    # Keep Mario near the painting room (-659, 1203, -350)!
    rr = random.Random(912026)
    gp_move = [GamePad(0x8000, 0, 0)] * 4 + [GamePad(0x2000, 0, 0)] * 2 + [GamePad(0, 0, 0)] * 16
    skid_l = [GamePad(0, -127, 0)] * 8 + [GamePad(0, 127, 0)] * 7
    skid_r = [GamePad(0, 127, 0)] * 8 + [GamePad(0, -127, 0)] * 7
    skid_f = [GamePad(0, 0, 127)] * 7 + [GamePad(0, 0, -127)] * 6
    dive_l = [GamePad(0, -127, 0)] * 5 + [GamePad(0x4000, -127, 0)] + [GamePad(0, 0, 0)] * 10
    dive_r = [GamePad(0, 127, 0)] * 5 + [GamePad(0x4000, 127, 0)] + [GamePad(0, 0, 0)] * 10
    crouch_l = [GamePad(0, -127, 0)] * 6 + [GamePad(0x2000, -127, 0)] * 7
    crouch_r = [GamePad(0, 127, 0)] * 6 + [GamePad(0x2000, 127, 0)] * 7

    # First check how many RNG steps 1..15 GPs burn!
    print("Calibrating GP RNG burn:", flush=True)
    for n_gp in range(1, 12):
        res = try_enter(gp_move * n_gp)
        if res is not None:
            ep, re = res
            k_hit = rng_to_k.get(re, -1)
            print(f"  {n_gp:2d}x GP -> df={len(ep)-base_ent_len:+4d}f rng={re:#06x} k={k_hit}", flush=True)

    # Search around target k values by combining n_gp GPs + fine-tuning skid/dive/crouch/wait moves!
    best_real = None  # (c_end, -df, entry_pads, r_ent, c_a1, k)
    seen_real_rng = set()
    fine_moves = [
        [],
        [GamePad(0, 0, 0)] * 2,
        [GamePad(0, 0, 0)] * 5,
        skid_l, skid_r, skid_f, dive_l, dive_r, crouch_l, crouch_r,
        [GamePad(0, -127, 0)] * 4,
        [GamePad(0, 127, 0)] * 4,
        [GamePad(0, 0, -127)] * 4,
        [GamePad(0, -127, 0)] * 6 + [GamePad(0, 127, 0)] * 4,
        [GamePad(0, 127, 0)] * 6 + [GamePad(0, -127, 0)] * 4,
        [GamePad(0x8000, 0, 0)] * 3 + [GamePad(0, 0, 0)] * 10,
        [GamePad(0x8000, -90, 0)] * 3 + [GamePad(0x2000, 0, 0)] * 2 + [GamePad(0, 0, 0)] * 15,
        [GamePad(0x8000, 90, 0)] * 3 + [GamePad(0x2000, 0, 0)] * 2 + [GamePad(0, 0, 0)] * 15,
    ]

    for attempt in range(4000):
        n_gp = rr.randint(1, 14)
        seq = list(gp_move) * n_gp
        for _ in range(rr.randint(1, 3)):
            m = rr.choice(fine_moves)
            if m:
                cut = rr.randint(max(1, len(m)//2), len(m))
                seq.extend(m[:cut])
        # Optional tiny tail wait/turn
        if rr.random() < 0.6:
            sx = rr.choice([-127, -80, 0, 80, 127])
            sy = rr.choice([-127, -80, 0, 80, 127])
            seq.extend([GamePad(0, sx, sy)] * rr.randint(1, 6))
        res = try_enter(seq)
        if res is None: continue
        ep, re = res
        if re in seen_real_rng: continue
        seen_real_rng.add(re)
        if re in targets:
            # Verify 100% REAL gameplay replay (zero memory edits!)
            df_e = len(ep) - base_ent_len
            for p in wdw_to_a2: gj.step_game(p)
            ca1 = sj.coins
            for p in wdw_to_end: gj.step_game(p)
            cend = sj.coins
            if sj.level == 11 and sj.area == 2 and ca1 >= 58:
                k_hit = rng_to_k.get(re, -1)
                if best_real is None or (cend, -df_e) > (best_real[0], best_real[1]):
                    best_real = (cend, -df_e, ep, re, ca1, k_hit)
                    print(f"  *** [REAL LEGIT HIT!] att={attempt} uniq={len(seen_real_rng)} df={df_e:+d}f k={k_hit} rng={re:#06x} c_a1={ca1} c_end={cend} st={sj.stars} ***", flush=True)
                if cend >= 97 or (best_real[0] >= 95 and attempt >= 600):
                    break
        if (attempt + 1) % 500 == 0:
            print(f"  [search] att={attempt+1} uniq_rng={len(seen_real_rng)} best={best_real[0] if best_real else None}", flush=True)
        if best_real is not None and best_real[0] >= 95 and attempt >= 900:
            break

    assert best_real is not None, "Did not hit any target RNG with legitimate L6A2 inputs!"
    ce, ndf, ep, re, ca1, kh = best_real
    ckpt_path = OUT_TOOLS / "v091_c58_a2_ckpt.m64"
    full_pads = list(v90) + ep + wdw_to_a2 + wdw_to_end
    jc.save_m64(str(ckpt_path), hdr90, full_pads)
    print(f"Saved {ckpt_path.name}! len={len(full_pads)} c_a1={ca1} c_end={ce} df={-ndf:+d}f k={kh} rng={re:#06x}", flush=True)


if __name__ == "__main__":
    main()
