#!/usr/bin/env python3
"""Milestone-1 (`V000..V028`, 33*) Compiler via V005 ANZ Snow-Dial -> Exact 0xBA8D V027_exact -> V028.

Architecture:
1. Starts from Frame-0 verified `runs/jp120_pass2/prefix_29star_no_v005.m64` (35,205f, 29*, BoB=0x7f, WF=0x7f, CCM=0x6f, BBH=0x2d, L26A1).
2. Walk 2: L26A1 -> L6A1 -> Main Lobby -> CCM 3-star door -> CCM painting -> L5A1 Act 5 (Snowman).
3. V005 (`CCM S5`): replays `a21[9348:10427]` (through Snowman Head landing & star spawn), then cancels velocity
   via `[A, N, Z, Z]` (`ANZ`) to land `ACT_IDLE` (`fvel=0`) directly underneath the spawned star at `(-4696, -1433, 1757)`
   where CCM snow ticks at **~171 ticks/frame**!
   - Coarse wheel: `ws = 0..400` neutral frames covers all 65,114 SM64 RNG states!
   - Fine zero-extra-frame micro-dial: `c_btn` (`C-Left`/`C-Right`/`C-Down` for `k` frames during wait) + `ws0` (`0..10` at `ins=140`)
     nudges the snow frustum by exact 1..171 ticks to hit **EXACT `rng = 0xBA8D`** at `L4A1`!
   - Grab star: Backflip from `ACT_CROUCHING` -> 155f fixed grab+exit to `L6A1` (`30*, ccm=0x7f`).
4. Walk 3: L6A1 CCM -> Main Lobby -> Courtyard door -> L26A1 -> `f30[30618:30866]` (248f) -> L4A2 -> `act2_pads` (44f) -> L4A1 (`0xBA8D`).
5. V027_exact (`pkg27["course_pads"]`, 2,474f, 32/32 All-GT) -> 32*, BBH=0x6f, L26A1 `exit_rng = 0x58b1`.
6. V028 (`1,208f`, verbatim after `0x58b1`) -> 33*, BoB/WF/CCM/BBH=0x7f, VC+WC=True, L26A1!
"""
from __future__ import annotations

import json
import math
import multiprocessing as mp
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(ROOT, "tools"))
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.compile_3f_bits import select_act_and_enter
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import RNG_CYCLE_LEN, RNG_INDEX, load_snapshot, save_snapshot
from jp120_pass2.compile_m1_master import extract_bbh_parts, verify_m1_frame0

N = jp_core.NEUTRAL_PAD
A = jp_core.GamePad(0x8000, 0, 0)
B = jp_core.GamePad(0x4000, 0, 0)
Z = jp_core.GamePad(0x2000, 0, 0)
TARGET_RNG = 0xBA8D


def rdist(a: int, b: int) -> int:
    return int((RNG_INDEX[b & 0xFFFF] - RNG_INDEX[a & 0xFFFF]) % RNG_CYCLE_LEN)


def steer_pad(s, tx: float, tz: float, btn: int = 0) -> jp_core.GamePad:
    fwd = (s.lakitu_yaw / 32768.0) * math.pi + math.pi
    rel = math.atan2(tx - s.pos[0], tz - s.pos[2]) - fwd
    sx = max(-127, min(127, int(round(-127 * math.sin(rel)))))
    sy = max(-127, min(127, int(round(127 * math.cos(rel)))))
    return jp_core.GamePad(btn, sx, sy)


def run_star_grab_and_exit(g, s):
    """From ACT_IDLE at (-4696, -1433, 1757), backflip into Snowman Star and exit to L6A1."""
    grab = []
    for _ in range(3):
        p = steer_pad(s, -4760, 1700)
        g.step_game(p)
        grab.append(p)
    for _ in range(12):
        g.step_game(Z)
        grab.append(Z)
        if s.action == 0x0C008220:
            break
    for f in range(45):
        if s.stars == 30:
            break
        btn = 0xA000 if f < 10 else 0
        p = steer_pad(s, -4631, 1812, btn) if f >= 2 else jp_core.GamePad(0xA000, 0, 0)
        g.step_game(p)
        grab.append(p)
    if s.stars != 30:
        return False, grab
    for _ in range(160):
        if s.level == 6:
            break
        g.step_game(N)
        grab.append(N)
    return (s.level == 6 and s.stars == 30 and s.course_stars[3] == 0x7F), grab


def build_walk2_and_walk3(gen_jp, p29, v005_course, f30_l26_to_l4, act2_pads):
    g = gen_jp.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    for p in p29:
        g.step_game(p)

    # Walk 2a: L26A1 -> L6A1
    w2 = []
    for f in range(400):
        if s.level == 6:
            break
        p = (A if (f % 2 == 0) else N) if (s.in_save_menu() or s.action in (0x20001305, 0x20001306)) else steer_pad(s, 0, 600)
        g.step_game(p)
        w2.append(p)
    assert s.level == 6

    # Walk 2b: L6A1 -> Main Lobby -> CCM 3-star door -> L-corridor -> CCM painting -> L5A2
    wps2 = [
        (-1024, -1200), (-300, -1000), (-300, 400), (-2240, 400),
        (-2240, -100), (-2240, -2500), (-2850, -2600), (-2850, -3900),
        (-2240, -4000), (-2240, -4900),
    ]
    wi = 0
    for f in range(1200):
        if s.level == 5:
            break
        if s.in_save_menu() or s.action in (0x20001305, 0x20001306):
            p = A if (f % 2 == 0) else N
        else:
            tx, tz = wps2[wi]
            dist = math.hypot(tx - s.pos[0], tz - s.pos[2])
            if wi < len(wps2) - 1 and dist < 200:
                wi += 1
                tx, tz = wps2[wi]
            btn = 0x8000 if (wi == len(wps2) - 1 and dist < 750 and (f % 12 < 6)) else 0
            p = steer_pad(s, tx, tz, btn)
        g.step_game(p)
        w2.append(p)
    assert s.level == 5 and s.area == 2
    while jp_core.read_i16(s.base, jp_core.JP["sActSelectorMenuTimer"]) < 11:
        g.step_game(N)
        w2.append(N)
    ok_a, sel5 = select_act_and_enter(g, s, 5, 5)
    assert ok_a
    w2.extend(sel5)
    while not (s.level == 5 and s.area == 1 and s.action == 0x1924):
        g.step_game(N)
        w2.append(N)
    sn_l5 = save_snapshot(g)

    # Step v005[:1079] + ANZ -> ACT_IDLE
    anz_pads = [A, N, Z, Z]
    for p in v005_course[:1079] + anz_pads:
        g.step_game(p)
    while s.action != 0x0C400201:
        g.step_game(N)
        anz_pads.append(N)
    sn_idle = save_snapshot(g)

    ok_g, grab0 = run_star_grab_and_exit(g, s)
    assert ok_g

    # Record Walk 3 L6A1 -> L26A1
    w3_l6 = []
    wps3 = [
        (-2240, -4000), (-2850, -3900), (-2850, -2600), (-2240, -2500),
        (-2240, -100), (-2240, 400), (-300, 400), (-300, -1000),
        (-1024, -1200), (-1024, -4600), (-1004, -5300),
    ]
    wi = 0
    for f in range(1200):
        if s.level == 26:
            break
        if s.in_save_menu() or s.action in (0x20001305, 0x20001306):
            p = A if (f % 2 == 0) else N
        else:
            tx, tz = wps3[wi]
            dist = math.hypot(tx - s.pos[0], tz - s.pos[2])
            if wi < len(wps3) - 1 and dist < 200:
                wi += 1
                tx, tz = wps3[wi]
            p = steer_pad(s, tx, tz)
        g.step_game(p)
        w3_l6.append(p)
    assert s.level == 26
    return w2, sn_l5, anz_pads, sn_idle, w3_l6


def _eval_from_idle(g, s, sn_idle, wait_pads, w3_l6, f30_c, act2):
    load_snapshot(g, sn_idle)
    for p in wait_pads:
        g.step_game(p)
    ok_g, grab = run_star_grab_and_exit(g, s)
    if not ok_g:
        return None
    for p in w3_l6:
        g.step_game(p)
    if s.level != 26:
        return None
    for p in f30_c:
        g.step_game(p)
        if s.level == 4:
            break
    if s.level != 4 or s.area != 2:
        return None
    for p in act2:
        g.step_game(p)
        if s.level == 4 and s.area == 1:
            break
    if s.level == 4 and s.area == 1 and s.act == 2:
        return int(s.rng), grab
    return None


def _worker_coarse(args):
    ws_list, sn_idle, w3_l6_t, f30_c_t, act2_t = args
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    g = gen_jp.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    w3_l6 = [jp_core.GamePad(*t) for t in w3_l6_t]
    f30_c = [jp_core.GamePad(*t) for t in f30_c_t]
    act2 = [jp_core.GamePad(*t) for t in act2_t]

    rows = []
    for ws in ws_list:
        res = _eval_from_idle(g, s, sn_idle, [N] * ws, w3_l6, f30_c, act2)
        if res is not None:
            r, _ = res
            d = rdist(r, TARGET_RNG)
            rows.append((d, ws, r))
    return rows


def _worker_micro(args):
    """Try zero-extra-frame & tiny-extra-frame camera/action micro-tweaks around best ws values!"""
    cand_ws, sn_idle, w3_l6_t, f30_c_t, act2_t = args
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    g = gen_jp.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    w3_l6 = [jp_core.GamePad(*t) for t in w3_l6_t]
    f30_c = [jp_core.GamePad(*t) for t in f30_c_t]
    act2 = [jp_core.GamePad(*t) for t in act2_t]

    C_L = jp_core.GamePad(0x0002, 0, 0)  # C-Left
    C_R = jp_core.GamePad(0x0001, 0, 0)  # C-Right
    C_D = jp_core.GamePad(0x0004, 0, 0)  # C-Down
    C_U = jp_core.GamePad(0x0008, 0, 0)  # C-Up

    # Rich family of micro-perturbation prefixes inside the ws wait!
    # Every sequence keeps Mario at ACT_IDLE at the exact same spot, shifting snow frustum & timing!
    micros = [[]]
    # 1. Single C-button taps at various offsets (0 extra frames!)
    for btn_name, bp in (("cl", C_L), ("cr", C_R), ("cd", C_D), ("cu", C_U)):
        for dur in (1, 2, 3, 5, 8):
            micros.append([bp] * dur)
        for off in (1, 2, 4, 8, 15, 25, 40, 70, 110, 160, 220):
            micros.append([N] * off + [bp])
            micros.append([N] * off + [bp, bp])
    # 2. Two C-button taps at different offsets (huge combinatorial coverage of all mod-171 residues!)
    for bp1 in (C_L, C_R):
        for bp2 in (C_L, C_R, C_D):
            for o1 in (0, 3, 8, 16, 30, 55, 90, 140):
                for o2 in (2, 5, 11, 20, 35, 60):
                    micros.append([N] * o1 + [bp1] + [N] * o2 + [bp2])
    # 3. Single punch B or crouch Z or small jump A at offset (burns Mario dust/RNG differently!)
    for off in (0, 5, 15, 35, 70, 120):
        micros.append([N] * off + [B])
        micros.append([N] * off + [Z] * 4)
        micros.append([N] * off + [A] + [N] * 25)

    hits = []
    best = (999999, None)
    for ws in cand_ws:
        for seq in micros:
            if len(seq) > ws:
                continue
            wp = seq + [N] * (ws - len(seq))
            res = _eval_from_idle(g, s, sn_idle, wp, w3_l6, f30_c, act2)
            if res is None:
                continue
            r, _ = res
            d = rdist(r, TARGET_RNG)
            if d < best[0]:
                best = (d, ws, f"0x{r:04x}")
            if d == 0:
                hits.append((ws, [(p.button, p.stick_x, p.stick_y) for p in wp]))
                return hits, best
    return hits, best


def main():
    t0 = time.time()
    gen_jp = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    hdr, p29 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/prefix_29star_no_v005.m64"))
    _, a21 = jp_core.load_m64(os.path.join(ROOT, "runs/jp120_pass2/anchor_21star_v018_fast.m64"))
    _, f30 = jp_core.load_m64(os.path.join(ROOT, "runs/pass2_compile/fast_30star_v026_v2.m64"))
    _, us_pads = jp_core.load_m64("/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64")
    pkg27 = json.load(open(os.path.join(ROOT, "runs/old_star_opt/scout-3/v027_exact_rng/v027_exact_rng_package.json")))

    v005_course = list(a21[9348:10549])
    f30_l26_to_l4 = list(f30[30618:30866])  # 248f!
    act2_pads = [jp_core.GamePad(*t) for t in pkg27["act_select_pads"]]
    course27_pads = [jp_core.GamePad(*t) for t in pkg27["course_pads"]]

    w2, sn_l5, anz_pads, sn_idle, w3_l6 = build_walk2_and_walk3(gen_jp, p29, v005_course, f30_l26_to_l4, act2_pads)
    print(f"[{time.time()-t0:.1f}s] Built Walk 2 ({len(w2)}f), ANZ ({len(anz_pads)}f), Walk 3 L6 ({len(w3_l6)}f)", flush=True)

    w3_l6_t = [(p.button, p.stick_x, p.stick_y) for p in w3_l6]
    f30_c_t = [(p.button, p.stick_x, p.stick_y) for p in f30_l26_to_l4]
    act2_t = [(p.button, p.stick_x, p.stick_y) for p in act2_pads]

    # Stage 1: Coarse scan ws = 0..410 on 4 cores!
    all_ws = list(range(0, 410))
    chunks = [(all_ws[i::4], sn_idle, w3_l6_t, f30_c_t, act2_t) for i in range(4)]
    ctx = mp.get_context("spawn")
    with ctx.Pool(4) as pool:
        res = pool.map(_worker_coarse, chunks)
    rows = [x for sub in res for x in sub]
    rows.sort(key=lambda x: min(x[0], RNG_CYCLE_LEN - x[0]))
    print(f"[{time.time()-t0:.1f}s] Stage 1 coarse ({len(rows)} valid): closest={rows[:8]}", flush=True)

    best_wp = None
    if rows and rows[0][0] == 0:
        best_wp = [N] * rows[0][1]
    else:
        # Stage 2: Micro-dial around the top 16 closest ws values (including ws-2..ws+2)!
        cand_set = set()
        for d, ws, _ in rows[:12]:
            for dw in range(-2, 3):
                if ws + dw >= 0:
                    cand_set.add(ws + dw)
        cand_ws = sorted(cand_set)
        print(f"[{time.time()-t0:.1f}s] Stage 2 micro-dial across {len(cand_ws)} ws candidates: {cand_ws[:10]}...", flush=True)
        mchunks = [(cand_ws[i::4], sn_idle, w3_l6_t, f30_c_t, act2_t) for i in range(4)]
        with ctx.Pool(4) as pool:
            mres = pool.map(_worker_micro, mchunks)
        mhits = []
        mbest = (999999, None)
        for h, b in mres:
            mhits.extend(h)
            if b[0] < mbest[0]:
                mbest = b
        mhits.sort(key=lambda x: x[0])
        print(f"[{time.time()-t0:.1f}s] Stage 2 done: EXACT HITS={len(mhits)} best_near={mbest}", flush=True)
        if mhits:
            best_wp = [jp_core.GamePad(*t) for t in mhits[0][1]]

    assert best_wp is not None, "No exact 0xBA8D hit found!"
    print(f"SELECTED EXACT 0xBA8D DIAL: wait_len={len(best_wp)}f", flush=True)

    # Assemble full pads through V027_exact + V028!
    g = gen_jp.create_game()
    s = jp_core.FastState(g, jp_core.JP)
    pads = list(p29) + w2 + list(v005_course[:1079]) + anz_pads + best_wp
    for p in pads:
        g.step_game(p)
    ok_g, grab = run_star_grab_and_exit(g, s)
    assert ok_g
    pads.extend(grab)
    for p in w3_l6:
        g.step_game(p)
        pads.append(p)
    assert s.level == 26 and s.stars == 30 and s.course_stars[3] == 0x7F
    for p in f30_l26_to_l4:
        g.step_game(p)
        pads.append(p)
        if s.level == 4:
            break
    assert s.level == 4 and s.area == 2
    for p in act2_pads:
        g.step_game(p)
        pads.append(p)
        if s.level == 4 and s.area == 1:
            break
    print(f"L4A1 ENTRY CHECK: f={len(pads)} lv={s.level} ar={s.area} act={s.act} rng=0x{s.rng:04x}", flush=True)
    assert int(s.rng) == TARGET_RNG and s.act == 2

    # Append V027_exact (2,474f)!
    for p in course27_pads:
        g.step_game(p)
        pads.append(p)
    print(f"AFTER V027_exact: f={len(pads)} lv={s.level} st={s.stars} bbh=0x{s.course_stars[4]:02x} rng=0x{s.rng:04x}", flush=True)
    assert s.level == 26 and s.stars == 32 and s.course_stars[4] == 0x6F and int(s.rng) == 0x58B1

    # Append V028 (verbatim after 0x58b1!)
    _, v28_m64 = jp_core.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v028.m64"))
    plen27 = (os.path.getsize(os.path.join(ROOT, "tools/jp_port/chain/v027.m64")) - 1024) // 4
    v28_raw = list(v28_m64[plen27:])
    sn27 = save_snapshot(g)
    ok28 = False
    for sh in range(0, 6):
        load_snapshot(g, sn27)
        sl28 = v28_raw[sh:]
        for p in sl28:
            g.step_game(p)
        if s.level == 26 and s.stars == 33 and s.course_stars[4] == 0x7F:
            print(f"V028 VERBATIM PASS! sh={sh} dur={len(sl28)}f -> f={len(pads)+len(sl28)} st={s.stars} bbh=0x{s.course_stars[4]:02x} rng=0x{s.rng:04x}", flush=True)
            pads.extend(sl28)
            ok28 = True
            break
    if not ok28:
        parts, _ = extract_bbh_parts(gen_jp, us_pads)
        load_snapshot(g, sn27)
        hub28 = []
        for p in parts[28][1]:
            g.step_game(p)
            hub28.append(p)
            if s.level == 4:
                break
        while jp_core.read_i16(s.base, jp_core.JP["sActSelectorMenuTimer"]) < 11:
            g.step_game(N)
            hub28.append(N)
        ok_a, sel28 = select_act_and_enter(g, s, 4, 5)
        assert ok_a
        for p in parts[28][2]:
            g.step_game(p)
        assert s.level == 26 and s.stars == 33 and s.course_stars[4] == 0x7F
        pads.extend(hub28 + list(sel28) + list(parts[28][2]))
        print(f"V028 FALLBACK PASS! total={len(pads)}f", flush=True)

    out_p = os.path.join(ROOT, "runs/jp120_pass2/m1_33star_v27_exact.m64")
    jp_core.save_m64(out_p, hdr, pads)
    fix_jp_m64_header(out_p)
    ver = verify_m1_frame0(gen_jp, out_p)
    print(f"[{time.time()-t0:.1f}s] FRAME-0 VERIFY: {json.dumps(ver, indent=2)}", flush=True)
    assert ver["passed"], "Frame-0 verification FAILED!"


if __name__ == "__main__":
    main()
