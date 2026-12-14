#!/usr/bin/env python3
"""Continue chaining live power-on (0-A, ZERO RAM edits) Goldilocks-band OOB
Bully 27 charges from v18_bitfs_0xa_oob_multicharge_jp.m64 (4 hits, fv=56.5621)
by testing BOTH perpendicular approach directions (p1 and p2), pushing Bully 27
past 60 -> 80 -> 100+ u/f!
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
from bitfs_0xa_oob_battery_v17_export import (  # noqa: E402
    steer_to,
    write_m64_from_base,
)
from bitfs_0xa_v18_multicharge_chain import (  # noqa: E402
    OUT_M64,
    is_oob,
    steer_world_dir,
    recover_and_level,
)


def get_endpoints_exact(g):
    """Exact endpoint & velocity-axis reader: handles BOTH oscillating OOB Bullies
    AND wall-pinned stationary OOB Bullies (where pos changes < 5u in 1 tick) by
    reading oMoveAngleYaw directly!"""
    snap = save_mem(g)
    b0 = read_obj(g, 27)
    g.step_game(GamePad(0, 0, 0))
    b1 = read_obj(g, 27)
    load_mem(g, snap)
    p0 = (b0["pos"][0], b0["pos"][2])
    p1 = (b1["pos"][0], b1["pos"][2])
    d0 = math.hypot(p0[0] + 1945.0, p0[1] + 715.0)
    d1 = math.hypot(p1[0] + 1945.0, p1[1] + 715.0)
    inner = p0 if d0 <= d1 else p1
    outer = p1 if d0 <= d1 else p0
    dx, dz = outer[0] - inner[0], outer[1] - inner[1]
    L = math.hypot(dx, dz)
    if L < 5.0:
        ang = (b0["yaw"] % 65536) * 2.0 * math.pi / 65536.0
        return inner, outer, (math.sin(ang), math.cos(ang)), b0["fv"]
    return inner, outer, (dx / L, dz / L), b0["fv"]


def charge_one_both_perps(g, snap_start, cur_fv, hit_i):
    """Test BOTH perpendicular directions (p1=(-uz,ux) AND p2=(uz,-ux)) across
    reachable endpoints, with 1/V-scaled micro-refinement for high Bully speeds!"""
    load_mem(g, snap_start)
    inner, outer, (ux, uz), _ = get_endpoints_exact(g)
    eps = [pt for pt in (inner, outer) if math.hypot(pt[0] + 1945.0, pt[1] + 715.0) <= 580.0]
    eps.sort(key=lambda pt: math.hypot(pt[0] + 1945.0, pt[1] + 715.0))
    if not eps:
        return None

    p1 = (-uz, ux)
    p2 = (uz, -ux)
    ax0, az0 = eps[0]
    rx_c, rz_c = ax0 + 1945.0, az0 + 715.0
    # Order outward perp first, then inward/opposite perp!
    perps = [p1, p2] if (p1[0] * rx_c + p1[1] * rz_c) >= (p2[0] * rx_c + p2[1] * rz_c) else [p2, p1]

    # Build (sx, sz, base_ang, step_back_f) staging groups for BOTH perpendiculars!
    # Mode 0 (step_back_f=0): stand at (sx,sz) directly and sprint!
    # Mode 1 (step_back_f=6): tilt deeply near the rim (back=55u -> z ~ -425),
    #   then step back 6f along -perp so Mario builds full speed while rim is STILL tilted!
    stage_groups = []
    for (px, pz) in perps:
        bang = math.atan2(px, pz)
        for (ax, az) in eps:
            cx, cz = ax - 95.0 * px, az - 95.0 * pz
            if not (-2350.0 <= cx <= -1540.0 and -1120.0 <= cz <= -250.0):
                continue
            for back, sbf in ((135.0, 0), (185.0, 0), (65.0, 6), (65.0, 9)):
                for lat in (-35.0, 0.0, +35.0):
                    sx = max(-2180.0, min(-1680.0, ax - back * px + lat * ux))
                    sz = max(-930.0, min(-420.0, az - back * pz + lat * uz))
                    if all(
                        math.hypot(sx - q[0], sz - q[1]) > 26.0 or abs(bang - q[2]) > 0.5 or sbf != q[3]
                        for q in stage_groups
                    ):
                        stage_groups.append((sx, sz, bang, sbf, px, pz))

    theo = math.hypot(cur_fv, 23.23) - cur_fv
    min_gain = max(0.08, 0.14 * theo)
    best = None
    best_score = -1e9
    stats = {"groups": len(stage_groups), "coll": 0, "gold_cand": 0, "fail_lava": 0, "fail_ext": 0, "best_fv": 0.0}

    coarse_offs = [0, -3, +3, -6, +6, -9, +9, -12, +12, -16, +16, -20, +20, -25, +25, -31, +31, -38, +38]
    # Dense micro-refinement covering the full gap between coarse_offs (so we NEVER jump over
    # the 1/V Goldilocks band hit_mfv in [-22, -8] even at V = 100..200+ u/f!)
    m_step = max(0.08, min(0.35, 18.0 / cur_fv))
    micro_offs = tuple(round(k * m_step, 3) for k in (-10, -8, -6, -5, -4, -3, -2, -1, +1, +2, +3, +4, +5, +6, +8, +10))

    def score_candidate(new_fv, ni, no, nux, nuz):
        # Strongly reward speed gain + keeping axis near E-W (|nux| high) & anchor south!
        d_in = math.hypot(ni[0] + 1945.0, ni[1] + 715.0)
        d_pen = 0.0 if d_in <= 430.0 else -0.02 * (d_in - 430.0)
        return (new_fv - cur_fv) + 2.5 * abs(nux) + d_pen

    def try_sprint(snap_st, base_ang, off_deg_val, mag=80, turn_after=None, off2=0.0):
        ang = base_ang + math.radians(off_deg_val)
        dx_s, dz_s = math.sin(ang), math.cos(ang)
        if turn_after is not None:
            ang2 = base_ang + math.radians(off_deg_val + off2)
            dx2, dz2 = math.sin(ang2), math.cos(ang2)
        load_mem(g, snap_st)
        pads2 = []
        hit = False
        for t in range(28):
            m, b = read_mario(g), read_obj(g, 27)
            if m["act"] == 0x010208B7 or m["hp"] < 0x100 or not is_oob(b):
                break
            if abs(b["fv"] - cur_fv) > 0.03:
                hit = True
                break
            if turn_after is not None and t >= turn_after:
                p = steer_world_dir(g, dx2, dz2, mag=mag)
            else:
                p = steer_world_dir(g, dx_s, dz_s, mag=mag)
            g.step_game(p)
            pads2.append(p)
        if not hit:
            return None
        return read_obj(g, 27), read_mario(g), pads2

    for (sx, sz, base_ang, sbf, gpx, gpz) in stage_groups:
        load_mem(g, snap_start)
        p1_all = []
        snaps = []
        for tf in range(1, 61):
            m, b = read_mario(g), read_obj(g, 27)
            if m["act"] == 0x010208B7 or m["hp"] < 0x100 or not is_oob(b):
                break
            dm = math.hypot(sx - m["pos"][0], sz - m["pos"][2])
            p = steer_to(g, sx, sz, mag=(80 if dm > 35 else 25 if dm > 12 else 0))
            g.step_game(p)
            p1_all.append(p)
            mn, bn = read_mario(g), read_obj(g, 27)
            if mn["act"] == 0x010208B7 or mn["hp"] < 0x100 or not is_oob(bn):
                break
            if tf in (18, 19, 25, 26, 32, 33, 39, 40, 46, 47, 53, 54):
                if sbf == 0:
                    snaps.append((save_mem(g), list(p1_all)))
                else:
                    s_pre = save_mem(g)
                    pb = []
                    ok_b = True
                    for _ in range(sbf):
                        p_b = steer_world_dir(g, -gpx, -gpz, mag=80)
                        g.step_game(p_b)
                        pb.append(p_b)
                        mb, bb = read_mario(g), read_obj(g, 27)
                        if mb["act"] == 0x010208B7 or mb["hp"] < 0x100 or not is_oob(bb):
                            ok_b = False
                            break
                    if ok_b:
                        snaps.append((save_mem(g), list(p1_all) + pb))
                    load_mem(g, s_pre)

        for (snap_st, pads1) in snaps:
            for off_deg in coarse_offs:
                r = try_sprint(snap_st, base_ang, off_deg)
                if r is None:
                    continue
                bh, mh, pads2 = r
                stats["coll"] += 1
                if bh["fv"] > stats["best_fv"]:
                    stats["best_fv"] = round(bh["fv"], 3)
                if bh["fv"] <= cur_fv + min_gain:
                    continue
                stats["gold_cand"] += 1
                rec = recover_and_level(g, max_f=65)
                if rec is not None:
                    be, me = read_obj(g, 27), read_mario(g)
                    ni, no, (nux, nuz), _ = get_endpoints_exact(g)
                    sc = score_candidate(be["fv"], ni, no, nux, nuz)
                    if sc > best_score:
                        best_score = sc
                        best = (be["fv"], pads1 + pads2 + rec, ni, no, (nux, nuz), me, be, mh["fv"])
                        if (be["fv"] - cur_fv) >= 0.40 * theo and abs(nux) >= 0.75:
                            print(f"    [hit #{hit_i:2d}] FAST-ACCEPT! stats={stats} theo=+{theo:.2f} hit_mfv={mh['fv']:.1f}", flush=True)
                            return best
                    continue

                # Sub-degree N64 vernier refinement around ANY gain hit!
                # Varying stick magnitude (80/70/60) and late-turn (last 2..5f) shifts
                # contact position continuously by <0.1 deg on 8-bit N64 sticks!
                found_m = False
                n_hit = len(pads2)
                vernier_specs = [(off_deg + mo, 80, None, 0.0) for mo in (-3.0, -2.0, -1.0, +1.0, +2.0, +3.0)]
                for mag_v in (72, 64, 56):
                    for mo in (-2.0, 0.0, +2.0):
                        vernier_specs.append((off_deg + mo, mag_v, None, 0.0))
                if n_hit >= 4:
                    for ta in (n_hit - 4, n_hit - 3, n_hit - 2):
                        for o2 in (-18.0, -10.0, -5.0, +5.0, +10.0, +18.0):
                            vernier_specs.append((off_deg, 80, ta, o2))

                for (od_v, mg_v, ta_v, o2_v) in vernier_specs:
                    rm = try_sprint(snap_st, base_ang, od_v, mag=mg_v, turn_after=ta_v, off2=o2_v)
                    if rm is None:
                        continue
                    bhm, mhm, p2m = rm
                    if bhm["fv"] <= cur_fv + min_gain:
                        continue
                    recm = recover_and_level(g, max_f=65)
                    if recm is not None:
                        be, me = read_obj(g, 27), read_mario(g)
                        ni, no, (nux, nuz), _ = get_endpoints_exact(g)
                        sc = score_candidate(be["fv"], ni, no, nux, nuz)
                        if sc > best_score:
                            best_score = sc
                            best = (be["fv"], pads1 + p2m + recm, ni, no, (nux, nuz), me, be, mhm["fv"])
                            found_m = True
                            if (be["fv"] - cur_fv) >= 0.35 * theo and abs(nux) >= 0.70:
                                print(f"    [hit #{hit_i:2d}] VERNIER-ACCEPT! stats={stats} theo=+{theo:.2f} hit_mfv={mhm['fv']:.1f}", flush=True)
                                return best
                if not found_m:
                    load_mem(g, snap_st)
                    for p in pads2:
                        g.step_game(p)
                    is_ext = False
                    for _ in range(45):
                        g.step_game(steer_to(g, -1945.0, -715.0, mag=80))
                        mr, br = read_mario(g), read_obj(g, 27)
                        if not is_oob(br):
                            is_ext = True
                            break
                        if mr["act"] == 0x010208B7 or mr["hp"] < 0x100:
                            break
                    stats["fail_ext" if is_ext else "fail_lava"] += 1
    print(f"    [hit #{hit_i:2d}] stats={stats} theo=+{theo:.2f}", flush=True)
    return best


def main():
    gen = SM64GameGenerator(JP_WASM.read_bytes())
    g = gen.create_game()
    base_pads = load_m64_pads(OUT_M64)
    for p in base_pads:
        g.step_game(p)
    inn, out, (ux, uz), cur_fv = get_endpoints_exact(g)
    m0 = read_mario(g)
    print(
        f"=== RESUMING v18 MULTI-CHARGE FROM {OUT_M64.name} (f={len(base_pads)}) ===\n"
        f"  Bully: y={read_obj(g,27)['pos'][1]:.1f} fv={cur_fv:.4f} in=({inn[0]:.1f},{inn[1]:.1f}) "
        f"out=({out[0]:.1f},{out[1]:.1f}) axis=({ux:+.2f},{uz:+.2f}) | M=({m0['pos'][0]:.1f},{m0['pos'][2]:.1f}) hp={hex(m0['hp'])}",
        flush=True,
    )

    base_bytes_path = OUT_M64.with_suffix(".base7.m64")
    base_bytes_path.write_bytes(OUT_M64.read_bytes())

    extra_pads = []
    hits_added = 0
    for hit_i in range(8, 56):
        snap_cur = save_mem(g)
        res = charge_one_both_perps(g, snap_cur, cur_fv, hit_i)
        if res is None:
            print(f"  [STOP] hit #{hit_i} from fv={cur_fv:.4f}", flush=True)
            load_mem(g, snap_cur)
            break
        new_fv, cyc_pads, ni, no, (nux, nuz), me, be, hmfv = res
        load_mem(g, snap_cur)
        for p in cyc_pads:
            g.step_game(p)
        extra_pads.extend(cyc_pads)
        hits_added += 1
        print(
            f"  *** LIVE HIT #{hit_i:2d}: {cur_fv:7.3f} -> {new_fv:7.3f} (+{new_fv-cur_fv:5.3f}) hit_mfv={hmfv:+5.1f} | "
            f"in=({ni[0]:.1f},{ni[1]:.1f}) out=({no[0]:.1f},{no[1]:.1f}) axis=({nux:+.2f},{nuz:+.2f}) | "
            f"M=({me['pos'][0]:.1f},{me['pos'][2]:.1f}) hp={hex(me['hp'])} tot_f={len(base_pads)+len(extra_pads)} ***",
            flush=True,
        )
        cur_fv = new_fv
        write_m64_from_base(base_bytes_path, extra_pads, OUT_M64)

    base_bytes_path.unlink(missing_ok=True)
    print(
        f"\nEXTENDED EXPORT -> {OUT_M64} ({len(base_pads)+len(extra_pads)} inputs, {7+hits_added} total live consecutive charges, "
        f"final Bully fv={cur_fv:.4f}, 0-A, ZERO RAM edits!)"
    )


if __name__ == "__main__":
    main()
