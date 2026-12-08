#!/usr/bin/env python3
"""Compile Milestone 1 (`V000..V028`, `33★`, `BBH=0x7f (7/7)`) by splicing `V028 BBH:S5`
onto `v027_fast30_32star.m64` (built atop our `fast_30star_v026_v2.m64` `35,836f`).

Uses live Courtyard `bhvBooWithCage` (`0x7f7300`) + `bhvBbhCage` (`0x7f61a0`) tracking
so the splice is 100% camera-yaw & RNG invariant, then enters BBH Act Select (`L4A2`),
navigates `sInitSelectedActNum & 0xFF` to `target_act`, and replays `V028` verbatim.
"""
from __future__ import annotations

import json
import math
import os
import sys
import time
from typing import List

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools")
from gpu_matrix import ensure_paths
ensure_paths()
import jp_core
from gpu_matrix.pass2_compiler import OUT_DIR, ROOT, read_save_stars_bytes, star_mask_superset
from gpu_matrix.solve_hub_edges import fix_jp_m64_header
from gpu_matrix.state_hash import load_snapshot, save_snapshot


def find_obj(s: jp_core.FastState, bhv_val: int):
    pool = jp_core.JP["gObjectPool"]
    for i in range(240):
        off = pool + i * jp_core.OBJECT_SIZE
        af = jp_core.read_i16(s.base, off + 0x74)
        if not (af & 1):
            continue
        if jp_core.read_u32(s.base, off + 0x20C) == bhv_val:
            return (
                jp_core.read_f32(s.base, off + 0xA0),
                jp_core.read_f32(s.base, off + 0xA4),
                jp_core.read_f32(s.base, off + 0xA8),
                jp_core.read_i32(s.base, off + 0x14C),
            )
    return None


def steer_to(s: jp_core.FastState, tx: float, tz: float, btn: int = 0) -> jp_core.GamePad:
    yaw = math.atan2(tx - s.pos[0], tz - s.pos[2])
    cam_rad = (s.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    sx = int(max(-127, min(127, round(-127.0 * math.sin(rel)))))
    sy = int(max(-127, min(127, round(127.0 * math.cos(rel)))))
    return jp_core.GamePad(btn, sx, sy)


def main():
    t0 = time.time()
    gen = jp_core.SM64GameGenerator.from_file(jp_core.JP_ROM)
    _, p27 = jp_core.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v027.m64"))
    hdr, p28 = jp_core.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v028.m64"))
    sl28 = p28[len(p27):]

    f27_path = os.path.join(ROOT, "runs/old_star_opt/tas120-explorer/v027_m1/v027_fast30_32star.m64")
    _, f27 = jp_core.load_m64(f27_path)

    # Extract V028 Act-Select confirm index, target_act, and delta_mask from chain/v028
    g0 = gen.create_game()
    s0 = jp_core.FastState(g0, jp_core.JP)
    for p in p27:
        g0.step_game(p)
    m_before = read_save_stars_bytes(s0)
    as_idx = None
    target_act = 2
    for idx, p in enumerate(sl28):
        if as_idx is None and s0.level == 4 and jp_core.read_i16(s0.base, jp_core.JP["sActSelectorMenuTimer"]) >= 11:
            as_idx = idx
        g0.step_game(p)
        if as_idx is not None and idx == as_idx + 4:
            target_act = jp_core.read_i16(s0.base, jp_core.JP["sLoadedActNum"]) or 2
    m_after = read_save_stars_bytes(s0)
    dm28 = [a & ~b for a, b in zip(m_after, m_before)]
    print(f"chain/v028: as_idx={as_idx} target_act={target_act} tail={len(sl28)-as_idx-1}f dm_bbh={dm28[5]:#04x}", flush=True)

    # Boot v027_fast30_32star.m64 (`45,016f`, `32★`, `L26A1 ACT_IDLE`)
    g = gen.create_game()
    sj = jp_core.FastState(g, jp_core.JP)
    for p in f27:
        g.step_game(p)

    # Steer Courtyard -> hit Big Boo (`0x7f7300`) -> enter dropped BBH Cage (`0x7f61a0`) -> `L4A2`
    walk_pads: List[jp_core.GamePad] = []
    for k in range(420):
        if sj.level == 4:
            break
        boo = find_obj(sj, 0x7F7300)
        cage = find_obj(sj, 0x7F61A0)
        if sj.pos[2] > -1500.0 and sj.pos[0] > -900.0:
            tx, tz = -1500.0, -1900.0
            btn = jp_core.A_BTN if (k % 25 in (0, 1)) else 0
        elif boo is not None:
            tx, tz = boo[0], boo[2]
            dist = math.hypot(tx - sj.pos[0], tz - sj.pos[2])
            if dist < 260.0:
                btn = jp_core.B_BTN if (k % 6 in (0, 1)) else (jp_core.A_BTN if (k % 6 == 3) else 0)
            else:
                btn = jp_core.A_BTN if (k % 22 in (0, 1)) else 0
        elif cage is not None:
            tx, tz = cage[0], cage[2]
            btn = jp_core.A_BTN if (k % 14 in (0, 1)) else 0
        else:
            tx, tz, btn = -1444.6, -2343.1, 0
        p = steer_to(sj, tx, tz, btn)
        g.step_game(p)
        walk_pads.append(p)
    if sj.level != 4:
        raise RuntimeError(f"Failed entering L4 from Courtyard: L{sj.level}A{sj.area} pos={sj.pos}")
    print(f"Entered L4A2 in {len(walk_pads)}f!", flush=True)

    # Act Select: wait for timer >= 1, read 1-byte `sInitSelectedActNum` (`read_u8`), navigate to `target_act`
    as_pads: List[jp_core.GamePad] = []
    while jp_core.read_i16(sj.base, jp_core.JP["sActSelectorMenuTimer"]) < 1 and len(as_pads) < 40:
        g.step_game(jp_core.NEUTRAL_PAD)
        as_pads.append(jp_core.NEUTRAL_PAD)
    init_act = jp_core.read_i8(sj.base, jp_core.JP["sInitSelectedActNum"])
    diff = target_act - init_act
    print(f"L4 Act Select: init_act={init_act} target_act={target_act} diff={diff}", flush=True)
    for _ in range(abs(diff)):
        sx = 127 if diff > 0 else -128
        for p in (jp_core.GamePad(0, sx, 0), jp_core.NEUTRAL_PAD):
            g.step_game(p)
            as_pads.append(p)
    while jp_core.read_i16(sj.base, jp_core.JP["sActSelectorMenuTimer"]) < 11 and len(as_pads) < 60:
        g.step_game(jp_core.NEUTRAL_PAD)
        as_pads.append(jp_core.NEUTRAL_PAD)

    sn_as = save_snapshot(g)
    for w_as in range(0, 16):
        load_snapshot(g, sn_as)
        wp = [jp_core.NEUTRAL_PAD] * w_as + [jp_core.GamePad(jp_core.A_BTN, 0, 0)]
        for p in wp:
            g.step_game(p)
        for p in sl28[as_idx + 1:]:
            g.step_game(p)
        m = read_save_stars_bytes(sj)
        if sj.level == 26 and sj.area == 1 and star_mask_superset(m, dm28):
            out = list(f27) + walk_pads + as_pads + wp + list(sl28[as_idx + 1:])
            out_m64 = os.path.join(OUT_DIR, "milestone1_33star_jp.m64")
            jp_core.save_m64(out_m64, hdr, out)
            fix_jp_m64_header(out_m64)

            # Independent continuous Frame-0 JP WASM verification!
            gv = gen.create_game()
            sv = jp_core.FastState(gv, jp_core.JP)
            for p in out:
                gv.step_game(p)
            mv = read_save_stars_bytes(sv)
            passed = (int(sv.stars) == 33 and mv[5] == 0x7F and int(sv.level) == 26 and int(sv.area) == 1)
            rep = {
                "out_m64": out_m64,
                "passed_frame0": passed,
                "total_frames": len(out),
                "chain_v028_frames": len(p28),
                "saved_vs_chain_frames": len(p28) - len(out),
                "stars": int(sv.stars),
                "bbh_mask": f"0x{mv[5]:02x}",
                "v028_mode": f"boo_chase_w{w_as}",
                "v028_dur_f": len(out) - len(f27),
                "v028_walk_f": len(walk_pads),
                "end_state": {
                    "lv": int(sv.level),
                    "ar": int(sv.area),
                    "act": f"0x{sv.action:x}",
                    "at": int(sv.action_timer),
                    "rng": f"0x{sv.rng:04x}",
                },
                "elapsed_s": round(time.time() - t0, 1),
            }
            rep_path = os.path.join(OUT_DIR, "milestone1_33star_jp_report.json")
            with open(rep_path, "w") as f:
                json.dump(rep, f, indent=2)
            print(f"\n=== MILESTONE 1 (`V000..V028`, 33*) RESULT ===", flush=True)
            print(f"  Frame-0 Verified: {passed} | stars={sv.stars} | BBH=0x{mv[5]:02x} (7/7!)", flush=True)
            print(f"  Total Frames    : {len(out):,}f vs chain/v028 {len(p28):,}f => SAVED {len(p28)-len(out):,}f ({(len(p28)-len(out))/30:.1f}s!!)", flush=True)
            print(f"  End State       : L{sv.level}A{sv.area} act=0x{sv.action:x} at={sv.action_timer} rng=0x{sv.rng:04x}", flush=True)
            print(f"  Outputs         : {out_m64} | {rep_path}", flush=True)
            return
    raise RuntimeError("Failed splicing V028 across w_as=0..15")


if __name__ == "__main__":
    main()
