#!/usr/bin/env python3
"""Full L8A2 map: check Z=2677 dive/ledge-grab, check ALL slopes & walls in L8A2,
and check where the pyramid interior ramps, Recovery Heart, Spindrifts/Goombas,
FadingWarps, and Star 3 (500, 5050, -500) are located!
"""
from __future__ import annotations

import os
import sys

HOST_VENTURI = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools", "jp_port"))
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools"))

from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
import jp_core as jc  # noqa: E402
import ssl_bonly_make_alt_seeds as seeds  # noqa: E402
import ssl_bonly_physics_scout as scout  # noqa: E402
import ssl_bonly_s2_pyramid_milestones as pm  # noqa: E402
import ssl_bonly_s3_a2_map as amap  # noqa: E402

B_PAD = pm.B_PAD
N_PAD = pm.N_PAD


def main() -> None:
    verts, tris = amap.parse_col(amap.COL_A2)

    # 1. Print ALL non-axis-aligned walls (normal not purely cardinal) or slopes (0.3 < ny < 0.99)
    print("=== Slopes (0.3 < ny < 0.99) in L8A2 ===", flush=True)
    for t in tris:
        nx, ny, nz = t["n"]
        if 0.3 < ny < 0.99:
            xs = [v[0] for v in t["v"]]
            ys = [v[1] for v in t["v"]]
            zs = [v[2] for v in t["v"]]
            print(
                f"  slope {t['surf']:18s} x=[{min(xs):5d},{max(xs):5d}] y=[{min(ys):4d},{max(ys):4d}] "
                f"z=[{min(zs):5d},{max(zs):5d}] n=({nx:+.2f},{ny:+.2f},{nz:+.2f})",
                flush=True,
            )

    # 2. Print ALL floors with y in [-10..400] (ground floor footprint!)
    print("\n=== Ground-floor footprint (0.7 <= ny, y in [-50..300]) ===", flush=True)
    # Sample a grid X in [-4000..4000 step 400], Z in [-4000..6500 step 400]
    for z in range(6400, -4400, -400):
        row = []
        for x in range(-3600, 4000, 400):
            # Find highest floor with y <= 300 at (x, z)
            best_y = None
            for t in tris:
                if t["n"][1] < 0.5:
                    continue
                v0, v1, v2 = t["v"]
                if min(v0[0], v1[0], v2[0]) <= x <= max(v0[0], v1[0], v2[0]) and min(v0[2], v1[2], v2[2]) <= z <= max(v0[2], v1[2], v2[2]):
                    fy = t["c"][1]
                    if fy <= 300 and (best_y is None or fy > best_y):
                        best_y = fy
            if best_y is None:
                row.append("  . ")
            else:
                row.append(f"{best_y:4.0f}")
        print(f"Z={z:5d}: " + " ".join(row), flush=True)

    # 3. Live WASM test: punch up to Z=2677, then test DIVE / JUMP_KICK timings against the railing!
    m64_path = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_s3_bonly_area2_entry_VERIFIED.m64")
    _, inputs = seeds.load_m64(m64_path)
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    for b, sx, sy in inputs:
        game.step_game(GamePad(b, sx, sy))

    # Walk with optimal_b until Z < 2900
    for f in range(2500):
        st = scout.read_mario(game)
        if st["pos"][2] < 2900.0:
            break
        game.step_game(B_PAD if pm.optimal_b(st) else N_PAD)
    snap_rail = jc.dump_mutable(gen, game)
    print(f"\nBefore railing: pos={scout.read_mario(game)['pos']}", flush=True)

    # Try 1-frame extra B (for DIVE/JUMP_KICK) at every frame offset 0..250!
    print("Testing DIVE/JUMP_KICK at railing (Z=2627):", flush=True)
    for dive_at in range(0, 220, 1):
        jc.restore_mutable(gen, game, snap_rail)
        max_y = 0.0
        min_z = 9999.0
        saw_act = set()
        for f in range(250):
            st = scout.read_mario(game)
            p = pm.optimal_b(st) or (f == dive_at)
            game.step_game(B_PAD if p else N_PAD)
            st2 = scout.read_mario(game)
            max_y = max(max_y, st2["pos"][1])
            min_z = min(min_z, st2["pos"][2])
            if st2["action"] in (0x00000340, 0x0000054F, 0x0188088A, 0x018008AC, 0x000208B2):
                saw_act.add(scout.act_name(st2["action"]))
        if min_z < 2676.0 or max_y > 10.0 or saw_act:
            print(f"  dive_at={dive_at:3d}: min_z={min_z:.1f} max_y={max_y:.1f} acts={sorted(saw_act)}", flush=True)
            if min_z < 2627.0:
                break


if __name__ == "__main__":
    main()
