#!/usr/bin/env python3
"""Live Power-On (0-A, ZERO RAM edits) On-Demand Extraction of our 7-hit charged
OOB Bully 27 (fv = 61.6541 u/f, y_B = -3161.0) from v18_bitfs_0xa_oob_multicharge_jp.m64!

Tests whether Mario on Pyramid 1 can extract the 61.6541 u/f OOB Bully ON DEMAND
from y = -3161.0 -> y >= -3085 -> y >= -3071 (or onto Pyramid 1 y > -3030!) while
keeping Mario alive (HP = 0x280) and preserving high Bully speed (fv > 45..56 u/f)!
Exports Frame-0 verifiable:
  venturi/runs/ds_swarm/shared_notes/v18b_bitfs_0xa_live_extract_jp.m64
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
)
from bitfs_0xa_oob_battery_v17_export import steer_to, write_m64_from_base  # noqa: E402
from bitfs_0xa_v18_multicharge_chain import OUT_M64 as V18A_M64  # noqa: E402

OUT_EXT = VENTURI_DIR / "runs" / "ds_swarm" / "shared_notes" / "v18b_bitfs_0xa_live_extract_jp.m64"


def main():
    gen = SM64GameGenerator(JP_WASM.read_bytes())
    g = gen.create_game()
    pads = load_m64_pads(V18A_M64)
    for p in pads:
        g.step_game(p)
    snap0 = save_mem(g)
    b0 = read_obj(g, 27)
    m0 = read_mario(g)
    print(f"Start v18a (f={len(pads)}): B=({b0['pos'][0]:.1f},{b0['pos'][1]:.1f},{b0['pos'][2]:.1f}) fv={b0['fv']:.4f} | M=({m0['pos'][0]:.1f},{m0['pos'][1]:.1f},{m0['pos'][2]:.1f}) hp={hex(m0['hp'])}")

    # Verify v18a stays 100% OOB & stable across 60 neutral frames FIRST!
    ok_neut = True
    for t in range(60):
        g.step_game(GamePad(0, 0, 0))
        bn, mn = read_obj(g, 27), read_mario(g)
        if bn["act"] != 2 or abs(bn["pos"][1] - b0["pos"][1]) > 0.01 or abs(bn["fv"] - b0["fv"]) > 0.01 or mn["hp"] < 0x100 or mn["act"] == 0x010208B7:
            ok_neut = False
            print(f"  WARNING: v18a neutral failed at +{t}f! B={bn['pos']} fv={bn['fv']} M_hp={hex(mn['hp'])}")
            break
    print(f"  v18a 60-frame neutral stability check: {'PASS (exact 0-friction, 0-gravity, fv=61.6541 constant!)' if ok_neut else 'FAIL'}")

    # Now test ON-DEMAND HIGH-SPEED EXTRACTION: stand AWAY from Bully's hitbox (e.g.
    # west/east of Bully along the south rim!) so Mario dips Pyramid 1 below -3083
    # right under Bully's test point WITHOUT bumping Bully first, extracting it at
    # FULL 0.91 * 61.65 ~ 56.1 u/f while Mario recovers safely on Pyramid 1!
    best = None
    for tx in (-2140, -2100, -2060, -2020, -1840, -1800, -1760, -1720):
        for tz in (-490, -460, -430, -405):
            load_mem(g, snap0)
            rec = []
            for t in range(1, 95):
                m, b = read_mario(g), read_obj(g, 27)
                if m["act"] == 0x010208B7 or m["hp"] < 0x100:
                    break
                dm = math.hypot(tx - m["pos"][0], tz - m["pos"][2])
                p = steer_to(g, float(tx), float(tz), mag=(80 if dm > 35 else 25 if dm > 12 else 0))
                g.step_game(p)
                rec.append(p)
                mn, bn = read_mario(g), read_obj(g, 27)
                if mn["act"] == 0x010208B7 or mn["hp"] < 0x100:
                    break
                if bn["pos"][1] > -3149.0 and bn["fv"] > 45.0:
                    # Also verify Mario can stay alive for 25f uphill after extraction!
                    s_ext = save_mem(g)
                    ok_m = True
                    max_by = bn["pos"][1]
                    max_by_fv = bn["fv"]
                    max_by_act = bn["act"]
                    max_by_pos = bn["pos"]
                    best_rec_ext = list(rec)
                    rec_u = []
                    for _ in range(25):
                        pu = steer_to(g, -1945.0, -715.0, mag=80)
                        g.step_game(pu)
                        rec_u.append(pu)
                        mu, bu = read_mario(g), read_obj(g, 27)
                        if mu["act"] == 0x010208B7 or mu["hp"] < 0x100:
                            ok_m = False
                            break
                        if bu["pos"][1] > max_by and bu["fv"] > 40.0:
                            max_by, max_by_fv, max_by_act, max_by_pos = bu["pos"][1], bu["fv"], bu["act"], bu["pos"]
                            best_rec_ext = list(rec) + list(rec_u)
                    load_mem(g, s_ext)
                    score = max_by + 3.0 * max_by_fv + (200.0 if ok_m else 0.0)
                    if best is None or score > best[0]:
                        best = (score, max_by, max_by_fv, max_by_act, max_by_pos, mn["pos"], mn["hp"], best_rec_ext, (tx, tz, t, ok_m))
                        print(
                            f"  *** HIGH-SPEED LIVE EXTRACTION! y_B: -3161.0 -> {max_by:.2f} (top={max_by+123:.2f}) "
                            f"fv={max_by_fv:.3f} act={max_by_act} mario_alive_25f={ok_m} par={(tx,tz,t)} | "
                            f"B=({max_by_pos[0]:.1f},{max_by_pos[1]:.1f},{max_by_pos[2]:.1f}) M=({mn['pos'][0]:.1f},{mn['pos'][1]:.1f},{mn['pos'][2]:.1f}) hp={hex(mn['hp'])} ***"
                        )
                    break

    if best is not None:
        _, by, bfv, bact, bpos, mpos, mhp, r_pads, par = best
        # Trace 10 frames around extraction!
        print(f"\n=== Tracing Best Live On-Demand Extraction (par={par}) ===")
        load_mem(g, snap0)
        for i, p in enumerate(r_pads):
            g.step_game(p)
            if i >= len(r_pads) - 6:
                m, b = read_mario(g), read_obj(g, 27)
                print(
                    f"  f={len(pads)+i+1}: B=({b['pos'][0]:7.1f},{b['pos'][1]:7.1f},{b['pos'][2]:7.1f}) fv={b['fv']:6.2f} act={b['act']} | "
                    f"M=({m['pos'][0]:7.1f},{m['pos'][1]:7.1f},{m['pos'][2]:7.1f}) hp={hex(m['hp'])} act={hex(m['act'])}"
                )
        # Continue 6 more frames steering uphill NW to see Bully climb / Mario stay alive!
        for k in range(1, 7):
            p = steer_to(g, -1945.0, -715.0, mag=80)
            g.step_game(p)
            m, b = read_mario(g), read_obj(g, 27)
            print(
                f"  +{k}f rec: B=({b['pos'][0]:7.1f},{b['pos'][1]:7.1f},{b['pos'][2]:7.1f}) fv={b['fv']:6.2f} act={b['act']} | "
                f"M=({m['pos'][0]:7.1f},{m['pos'][1]:7.1f},{m['pos'][2]:7.1f}) hp={hex(m['hp'])} act={hex(m['act'])}"
            )
        n_tot = write_m64_from_base(V18A_M64, r_pads, OUT_EXT)
        print(f"\nEXPORTED LIVE EXTRACTION -> {OUT_EXT} ({n_tot} inputs, y_B={by:.2f}, fv={bfv:.3f}, 0-A, ZERO RAM edits!)")
    else:
        print("  No on-demand extraction triggered in simple south-rim tilt sweep.")


if __name__ == "__main__":
    main()
