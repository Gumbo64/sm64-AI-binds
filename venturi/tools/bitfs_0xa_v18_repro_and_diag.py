#!/usr/bin/env python3
"""Diagnostic script 1: Reproduce Astra #71's live charge (46.466 -> 50.977)
and natural OOB extraction (-3181 -> -3105.45 -> -3071) from v17, inspect
EXACT floor/ceiling/object geometry at every frame, and map the OOB corridor
under Pyramid 1 for multi-charge stability + on-demand extraction.
"""
import math
import sys
from pathlib import Path

VENTURI_DIR = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
sys.path.insert(0, str(VENTURI_DIR / "tools"))
sys.path.insert(0, str(VENTURI_DIR / "tools" / "jp_port"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
from bitfs_0xa_neon_physics_audit import (  # noqa: E402
    JP_WASM,
    load_m64_pads,
    save_mem,
    load_mem,
    read_mario,
    read_obj,
    rs16,
    rf32,
    ru32,
)
from bitfs_0xa_oob_battery_v17_export import (  # noqa: E402
    OUT_M64 as V17_M64,
    steer_to,
)


def main():
    gen = SM64GameGenerator(JP_WASM.read_bytes())
    g = gen.create_game()
    pads17 = load_m64_pads(V17_M64)
    for p in pads17:
        g.step_game(p)
    snap17 = save_mem(g)

    m0 = read_mario(g)
    b0 = read_obj(g, 27)
    p84 = read_obj(g, 84)
    tr85 = read_obj(g, 85)
    print(f"v17 end (f={len(pads17)}):")
    print(f"  Mario: pos={tuple(round(v,2) for v in m0['pos'])} fv={m0['fv']:.2f} hp={hex(m0['hp'])} act={hex(m0['act'])} fl={m0['fl_h']:.2f}")
    print(f"  Bully27: pos={tuple(round(v,3) for v in b0['pos'])} fv={b0['fv']:.4f} yaw={b0['yaw']} act={b0['act']}")
    print(f"  Pyr1(84): pos={tuple(round(v,1) for v in p84['pos'])} norm={tuple(round(v,4) for v in p84['norm'])}")
    print(f"  Track85: pos={tuple(round(v,1) for v in tr85['pos'])}")

    # 1. Reproduce Astra #71's 42-frame sequence:
    # [(16,-1930,-636),(12,-1820,-420),(5,-1650,-272),(3,-1650,-500),(6,)]
    seq = [(16, -1930, -636), (12, -1820, -420), (5, -1650, -272), (3, -1650, -500), (20, None, None)]
    print("\n--- Reproducing Astra #71 steering sequence ---")
    load_mem(g, snap17)
    t = 0
    for item in seq:
        n = item[0]
        for _ in range(n):
            if item[1] is None:
                p = GamePad(0, 0, 0)
            else:
                p = steer_to(g, float(item[1]), float(item[2]), mag=80)
            g.step_game(p)
            t += 1
            m = read_mario(g)
            b = read_obj(g, 27)
            p84 = read_obj(g, 84)
            tr85 = read_obj(g, 85)
            if t >= 30 or b["fv"] != b0["fv"] or b["pos"][1] != b0["pos"][1]:
                print(
                    f"  t={t:2d}: M=({m['pos'][0]:7.2f},{m['pos'][1]:7.2f},{m['pos'][2]:7.2f}) fv={m['fv']:6.2f} act={hex(m['act'])} hp={hex(m['hp'])} fl={m['fl_h']:7.1f} | "
                    f"B=({b['pos'][0]:7.2f},{b['pos'][1]:7.2f},{b['pos'][2]:7.2f}) fv={b['fv']:6.3f} vy={b['vel'][1]:5.1f} yaw={b['yaw']:6d} act={b['act']} | "
                    f"P84_n=({p84['norm'][0]:+.3f},{p84['norm'][1]:+.3f},{p84['norm'][2]:+.3f}) T85=({tr85['pos'][0]:.0f},{tr85['pos'][1]:.0f},{tr85['pos'][2]:.0f})"
                )

    # 2. Check Bully 27 oscillation over 10 neutral frames from v17 & Pyramid 1 SE corner height
    print("\n--- v17 neutral evolution (20 frames) ---")
    load_mem(g, snap17)
    for t in range(1, 21):
        g.step_game(GamePad(0, 0, 0))
        b = read_obj(g, 27)
        p84 = read_obj(g, 84)
        # Approximate Pyramid 1 top surface height at Bully (bx, bz):
        # Pyramid 1 center is (-1945, -2918? Actually check p84['pos']!), half-width ~307, top at +307 in local?
        if t <= 6 or t % 5 == 0:
            print(
                f"  +{t:2d}f: B=({b['pos'][0]:7.2f},{b['pos'][1]:7.2f},{b['pos'][2]:7.2f}) fv={b['fv']:.4f} yaw={b['yaw']:6d} "
                f"P84_n=({p84['norm'][0]:+.3f},{p84['norm'][1]:+.3f},{p84['norm'][2]:+.3f})"
            )


if __name__ == "__main__":
    main()
