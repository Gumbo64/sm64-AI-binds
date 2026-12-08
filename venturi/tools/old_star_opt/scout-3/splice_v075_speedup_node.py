#!/usr/bin/env python3
"""Extract the fastest THI_BLJSpotStitch cells (frames=131104..131150 -> rel=209..255!) from
runs/old_star_opt/scout-3/v075_speedup_r1/tree.bin, walk cleanly onto exact US rel=198 ACT_IDLE
(-2841.37, -3157.77, 5452.56), and splice straight into the 100% RNG-free Slope BLJ tail (u=92858..93180)
-> crushing V075 THI:S2 from +80f down to <= +25f!!"""
from __future__ import annotations

import json
import math
import os
import sys

sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/old_star_opt/scout-3")
import jp_core
import pass1_helpers as ph
import solve_v087_wdw_s3 as sv87
import solve_v075_thi_s2 as sv75
import solve_v075_ocean_blj as sv75o
import solve_v075_bank_and_opt as sv75b
from sm64_binds.Sm64Game import GamePad

US_ROM = sv87.US_ROM
JP_ROM = sv87.JP_ROM
US_M64 = sv87.US_M64
CHAIN = sv87.CHAIN
OUT_DIR = sv87.OUT_DIR
RUN_DIR = f"{OUT_DIR}/v075_speedup_r1"


def main():
    # Find which group index is THI_BLJSpotStitch in schema.json!
    schema = json.load(open(f"{RUN_DIR}/schema.json"))
    print("Schema groups:", [(i, g.get("name") if isinstance(g, dict) else g) for i, g in enumerate(schema.get("groups", schema if isinstance(schema, list) else []))], flush=True)
    stats = json.load(open(f"{RUN_DIR}/stats.json"))
    for i, g in enumerate(stats.get("groups", [])):
        print(f"  group {i}: {g.get('name')} cells={g.get('cells')} best={g.get('best_frames')}", flush=True)

    # Scan cells.jsonl for THI_BLJSpotStitch (grp == 5) in frames [131090..131185]!
    cands = []
    for line in open(f"{RUN_DIR}/cells.jsonl"):
        c = json.loads(line)
        f = c["frames"]
        if 131090 <= f <= 131185:
            k = c["key"]
            grp = k[-1][0]
            if grp == 5:
                cands.append((f, c["node"], c["id"], grp))
    cands.sort()
    print(f"Found {len(cands)} THI_BLJSpotStitch (grp=5) cells in [131090..131185]; top 15: {cands[:15]}", flush=True)

    gen_us = jp_core.SM64GameGenerator.from_file(US_ROM)
    gen_jp = jp_core.SM64GameGenerator.from_file(JP_ROM)
    _, us_pads = jp_core.load_m64(US_M64)
    seed_m64 = f"{CHAIN}/v074.m64"
    hdr, sp = jp_core.load_m64(seed_m64)

    gu_198 = gen_us.create_game()
    for i in range(92858):
        gu_198.step_game(us_pads[i])
    su_198 = jp_core.FastState(gu_198, jp_core.US)
    tx_idle, ty_idle, tz_idle = su_198.pos
    snap_u198 = jp_core.dump_mutable(gen_us, gu_198)

    # Pre-run chain/v074.m64 ONCE and snapshot! (1000x faster!)
    gj = gen_jp.create_game()
    sj = jp_core.FastState(gj, jp_core.JP)
    for p in sp:
        gj.step_game(p)
    snap_v74 = jp_core.dump_mutable(gen_jp, gj)

    best = None
    tested = 0
    for f, node_id, cid, grp in cands[:60]:
        tmp_m64 = f"/tmp/v075_node_{node_id}.m64"
        ph.export_tree_node_m64(RUN_DIR, node_id, hdr, tmp_m64)
        _, mp = jp_core.load_m64(tmp_m64)
        if len(mp) < len(sp):
            continue
        pref_ok = all((sp[i].button, sp[i].stick_x, sp[i].stick_y) == (mp[i].button, mp[i].stick_x, mp[i].stick_y) for i in range(len(sp)))
        if not pref_ok:
            continue
        jp_core.restore_mutable(gen_jp, gj, snap_v74)
        for p in mp[len(sp):]:
            gj.step_game(p)
        d = math.hypot(sj.pos[0] - tx_idle, sj.pos[2] - tz_idle)
        if d > 250.0 or (sj.action & 0x00002000):
            continue
        tested += 1
        print(f"  [node={node_id} f={f} rel={f-130895} grp={grp}] d={d:.1f}u pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} act=0x{sj.action:x} fyaw={sj.yaw}", flush=True)

        # Fine-walk onto exact (tx_idle, tz_idle) and stop in ACT_IDLE, then run exact_cam_pad(u=92858..92940) + raw(92940..93180)!
        out = list(mp)
        arrived = False
        for t in range(45):
            if sj.action & 0x00002000:
                break
            d_g = math.hypot(sj.pos[0] - tx_idle, sj.pos[2] - tz_idle)
            if d_g <= 1.8 and sj.fvel < 1.2 and not (sj.action & 0x00000800):
                arrived = True
                break
            if sj.action & 0x00000800:
                p = sv75o.steer(sj, tx_idle, tz_idle, btn=0, mag=40.0 if d_g > 15.0 else 0.0)
            elif d_g <= 1.8 or (sj.fvel > 4.0 and d_g < 15.0):
                p = GamePad(0, 0, 0)
            else:
                p = sv75o.steer(sj, tx_idle, tz_idle, btn=0, mag=min(80.0, max(12.0, d_g * 1.1)))
            gj.step_game(p); out.append(p)
        if arrived:
            print(f"    ARRIVED @rel={len(out)-len(sp)} pos=({sj.pos[0]:.2f},{sj.pos[1]:.2f},{sj.pos[2]:.2f}) act=0x{sj.action:x} fyaw={sj.yaw}", flush=True)
            snap_arr = jp_core.dump_mutable(gen_jp, gj)
            for settle in (0, 1, 2):
                jp_core.restore_mutable(gen_jp, gj, snap_arr)
                jp_core.restore_mutable(gen_us, gu_198, snap_u198)
                cand = list(out)
                for _ in range(settle):
                    p0 = GamePad(0, 0, 0); gj.step_game(p0); cand.append(p0)
                for u_i in range(92858, 93181):
                    up = us_pads[u_i]
                    jp = sv75b.exact_cam_pad(up, su_198.lakitu_yaw, sj.lakitu_yaw) if u_i < 92660 + 280 else up
                    gu_198.step_game(up); gj.step_game(jp); cand.append(jp)
                    if sj.level == 6 and sj.area == 2:
                        break
                if sj.level == 6 and sj.area == 2 and sj.stars == 78:
                    dur = len(cand) - len(sp)
                    print(f"    *** CRUSHED V075!! node={node_id} set={settle}: dur={dur}f (DELTA={dur-521:+d}f!!) rng=0x{sj.rng:04x} ***", flush=True)
                    if best is None or dur < best[0]:
                        best = (dur, list(cand), f"node={node_id},set={settle}")
                    break

    if best:
        dur, cand, desc = best
        out_p = f"{OUT_DIR}/v075_thi_s2_opt.m64"
        sv87.save_jp_m64(out_p, hdr, cand)
        v = sv75.verify_v075_frame0(out_p, seed_m64)
        cov = sv75.eval_coverage(gen_jp, cand, v["first_a1"])
        print(f"\n>>> NEW CHAMPION V075 ({desc}): VERIFY={v} cov={cov}", flush=True)


if __name__ == "__main__":
    main()
