#!/usr/bin/env python3
"""Trace pure optimal_b from L8A2 spawn up to 5000f and map floor/walls along Z axis."""
from __future__ import annotations

import os
import sys

HOST_VENTURI = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
SM64_PORT = "/workspaces/sm64-combined/sm64-binds/sm64-port"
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

    # Check floor height along X=0, -100, +100 for Z from 4000 down to -4200
    print("=== Floor height along X in (-300, 0, +300) for Z in [4000..-4200] ===", flush=True)
    for z in range(4000, -4300, -250):
        row = []
        for x in (-300, 0, 300):
            # highest floor <= 600 at (x, z)
            fy, ft = scout.floor_at_xz(tris, x, z)
            row.append(f"{fy:5.0f}" if fy is not None else " NONE")
        print(f"  Z={z:5d}: " + " | ".join(row), flush=True)

    # Also check walls intersecting |X| < 350, Y < 500, Z in [-4500..4000]
    print("\n=== Walls near |X| < 400, Y in [0..500], Z < 4000 ===", flush=True)
    for t in tris:
        cx, cy, cz = t["c"]
        nx, ny, nz = t["n"]
        if abs(ny) < 0.3 and 0 <= cy <= 500 and cz < 4000 and abs(cx) < 400:
            xs = [v[0] for v in t["v"]]
            ys = [v[1] for v in t["v"]]
            zs = [v[2] for v in t["v"]]
            print(
                f"  wall surf={t['surf']:18s} x=[{min(xs):5d},{max(xs):5d}] y=[{min(ys):4d},{max(ys):4d}] "
                f"z=[{min(zs):5d},{max(zs):5d}] n=({nx:+.2f},{ny:+.2f},{nz:+.2f})",
                flush=True,
            )

    m64_path = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_s3_bonly_area2_entry_VERIFIED.m64")
    _, inputs = seeds.load_m64(m64_path)
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    for b, sx, sy in inputs:
        game.step_game(GamePad(b, sx, sy))

    print("\n=== Live optimal_b from L8A2 spawn (5000f) ===", flush=True)
    for f in range(5000):
        st = scout.read_mario(game)
        game.step_game(B_PAD if pm.optimal_b(st) else N_PAD)
        st2 = scout.read_mario(game)
        if f % 100 == 0 or st2["health"] != st["health"] or st2["coins"] != st["coins"] or abs(st2["yaw"] - st["yaw"]) > 100 or abs(st2["pos"][1] - st["pos"][1]) > 15:
            print(
                f"  f={f+1:4d}: pos=({st2['pos'][0]:7.1f},{st2['pos'][1]:6.1f},{st2['pos'][2]:7.1f}) "
                f"yaw={st2['yaw']*180/32768:6.1f} hp=0x{st2['health']:x} coins={st2['coins']} act={scout.act_name(st2['action'])}",
                flush=True,
            )
        if st2["health"] < 0x100:
            print(f"  DIED at f={f+1}", flush=True)
            break


if __name__ == "__main__":
    main()
