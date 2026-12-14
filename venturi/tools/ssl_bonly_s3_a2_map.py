#!/usr/bin/env python3
"""Map SSL Area 2 (L8A2) static collision, surfaces, warps, and live 1-bit probe from spawn."""
from __future__ import annotations

import math
import os
import re
import sys
from collections import Counter

HOST_VENTURI = "/workspaces/sm64-combined/sm64-AI-binds/venturi"
SM64_PORT = "/workspaces/sm64-combined/sm64-binds/sm64-port"
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools", "jp_port"))
sys.path.insert(0, os.path.join(HOST_VENTURI, "tools"))

from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
import jp_core as jc  # noqa: E402
import ssl_bonly_make_alt_seeds as seeds  # noqa: E402
import ssl_bonly_physics_scout as scout  # noqa: E402
import ssl_bonly_s2_pyramid_milestones as pm  # noqa: E402

B_PAD = pm.B_PAD
N_PAD = pm.N_PAD
COL_A2 = os.path.join(SM64_PORT, "levels/ssl/areas/2/collision.inc.c")


def parse_col(path: str):
    text = open(path).read()
    verts = [
        (int(m.group(1)), int(m.group(2)), int(m.group(3)))
        for m in re.finditer(r"COL_VERTEX\(\s*(-?\d+),\s*(-?\d+),\s*(-?\d+)\s*\)", text)
    ]
    tris = []
    cur_surf = "UNKNOWN"
    for line in text.splitlines():
        sm = re.search(r"COL_TRI_INIT\(\s*([A-Z0-9_]+)\s*,", line)
        if sm:
            cur_surf = sm.group(1)
            continue
        tm = re.search(r"COL_TRI\(\s*(\d+),\s*(\d+),\s*(\d+)\s*\)", line)
        if tm:
            i0, i1, i2 = int(tm.group(1)), int(tm.group(2)), int(tm.group(3))
            v0, v1, v2 = verts[i0], verts[i1], verts[i2]
            e1 = (v1[0] - v0[0], v1[1] - v0[1], v1[2] - v0[2])
            e2 = (v2[0] - v0[0], v2[1] - v0[1], v2[2] - v0[2])
            nx = e1[1] * e2[2] - e1[2] * e2[1]
            ny = e1[2] * e2[0] - e1[0] * e2[2]
            nz = e1[0] * e2[1] - e1[1] * e2[0]
            mag = math.sqrt(nx * nx + ny * ny + nz * nz)
            if mag < 1e-6:
                continue
            nx, ny, nz = nx / mag, ny / mag, nz / mag
            tris.append({
                "surf": cur_surf,
                "v": (v0, v1, v2),
                "n": (nx, ny, nz),
                "c": ((v0[0] + v1[0] + v2[0]) / 3, (v0[1] + v1[1] + v2[1]) / 3, (v0[2] + v1[2] + v2[2]) / 3),
            })
    return verts, tris


def main() -> None:
    verts, tris = parse_col(COL_A2)
    surf_counts = Counter(t["surf"] for t in tris)
    print(f"L8A2 collision: {len(verts)} verts, {len(tris)} tris", flush=True)
    print("Surface types:", dict(surf_counts), flush=True)

    # Check angled walls near Z in [4500..6500], X in [-2000..2000], Y in [0..500]
    print("\n--- Walls/obstacles at Y in [0..500], Z in [3500..6500], |X| < 2500 ---", flush=True)
    for t in tris:
        cx, cy, cz = t["c"]
        nx, ny, nz = t["n"]
        if abs(ny) < 0.3 and 0 <= cy <= 500 and 3500 <= cz <= 6500 and abs(cx) < 2500:
            ys = [v[1] for v in t["v"]]
            xs = [v[0] for v in t["v"]]
            zs = [v[2] for v in t["v"]]
            print(
                f"  wall surf={t['surf']:20s} x=[{min(xs):5d},{max(xs):5d}] y=[{min(ys):4d},{max(ys):4d}] "
                f"z=[{min(zs):5d},{max(zs):5d}] n=({nx:+.2f},{ny:+.2f},{nz:+.2f})",
                flush=True,
            )

    # Check special surfaces (WARP, QUICKSAND, SLIPPERY, etc.)
    print("\n--- Non-default / Warp / Hazard surfaces ---", flush=True)
    for t in tris:
        if t["surf"] not in ("SURFACE_DEFAULT", "SURFACE_NOT_SLIPPERY", "SURFACE_NO_CAM_COLLISION"):
            xs = [v[0] for v in t["v"]]
            ys = [v[1] for v in t["v"]]
            zs = [v[2] for v in t["v"]]
            if t["surf"].startswith("SURFACE_INSTANT_WARP") or "QUICKSAND" in t["surf"] or "DEATH" in t["surf"] or "WARP" in t["surf"]:
                print(
                    f"  {t['surf']:25s} x=[{min(xs):5d},{max(xs):5d}] y=[{min(ys):5d},{max(ys):5d}] z=[{min(zs):5d},{max(zs):5d}]",
                    flush=True,
                )

    # Live WASM run from us_ssl_s3_bonly_area2_entry_VERIFIED.m64
    m64_path = os.path.join(HOST_VENTURI, "runs/ssl_bonly/us_ssl_s3_bonly_area2_entry_VERIFIED.m64")
    _, inputs = seeds.load_m64(m64_path)
    gen = SM64GameGenerator.from_file(jc.US_ROM)
    game = gen.create_game()
    for b, sx, sy in inputs:
        game.step_game(GamePad(b, sx, sy))
    snap_a2 = jc.dump_mutable(gen, game)

    print("\n--- Live optimal_b from L8A2 spawn (1500f) ---", flush=True)
    for f in range(1500):
        st = scout.read_mario(game)
        game.step_game(B_PAD if pm.optimal_b(st) else N_PAD)
        st2 = scout.read_mario(game)
        if f % 100 == 0 or abs(st2["yaw"] - st["yaw"]) > 100 or st2["health"] != st["health"] or st2["pos"][1] < -50:
            if f % 100 == 0 or abs(st2["yaw"] - st["yaw"]) > 100 or st2["health"] != st["health"]:
                print(
                    f"  f={f+1:4d}: pos=({st2['pos'][0]:7.1f},{st2['pos'][1]:6.1f},{st2['pos'][2]:7.1f}) "
                    f"yaw={st2['yaw']*180/32768:6.1f} hp=0x{st2['health']:x} act={scout.act_name(st2['action'])}",
                    flush=True,
                )
        if st2["pos"][1] < -90 or st2["health"] < 0x100:
            print(f"  STOPPED at f={f+1}: pos={st2['pos']} hp=0x{st2['health']:x}", flush=True)
            break


if __name__ == "__main__":
    main()
