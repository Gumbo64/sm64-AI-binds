#!/usr/bin/env python3
"""Live Power-On (0-A, ZERO RAM edits) v18 OOB Bully 27 Multi-Charge Chain Engine!

Starts from our proven live power-on South-Midpoint OOB activation
(tilt(-2030,-490) -> y_B = -3161.0, hitbox top = -3038.0, +33u ABOVE lava,
HP = 0x280, ZERO RAM edits, 0 A-presses!) and chains consecutive Goldilocks-band
perpendicular bumps (hit_mfv in [-22, -9] u/f) with full center-leveling recovery
between hits!

Saves best live power-on milestone to:
  venturi/runs/ds_swarm/shared_notes/v18_bitfs_0xa_oob_multicharge_jp.m64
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
    V16_M64,
    BTN_B,
    load_m64_pads,
    save_mem,
    load_mem,
    read_mario,
    read_obj,
    rs16,
)
from bitfs_0xa_oob_battery_v17_export import (  # noqa: E402
    CAM_YAW_ADDR,
    stick_for_world_angle,
    steer_to,
    write_m64_from_base,
)

OUT_M64 = VENTURI_DIR / "runs" / "ds_swarm" / "shared_notes" / "v18_bitfs_0xa_oob_multicharge_jp.m64"


def is_oob(b):
    return b["act"] == 2 and b["pos"][1] <= -3150.0


def check_stable_oob_and_safe(g, n_neut=15):
    snap = save_mem(g)
    ok = True
    for _ in range(n_neut):
        g.step_game(GamePad(0, 0, 0))
        m = read_mario(g)
        b = read_obj(g, 27)
        if m["hp"] < 0x100 or m["act"] == 0x010208B7 or m["fl_h"] <= -3070.5 or not is_oob(b):
            ok = False
            break
    load_mem(g, snap)
    return ok


def get_endpoints(g):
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
    L = math.hypot(dx, dz) + 1e-9
    return inner, outer, (dx / L, dz / L), b0["fv"]


def steer_world_dir(g, dx: float, dz: float, mag: int = 80) -> GamePad:
    cam = rs16(g, CAM_YAW_ADDR)
    ang = math.atan2(dx, dz)
    sx, sy = stick_for_world_angle(cam, ang, mag)
    return GamePad(0, sx, sy)


def recover_and_level(g, max_f=65):
    """Recover Mario safely uphill onto Pyramid 1 (accepting ANY safe uphill recovery
    where Bully stays OOB & Mario stays HP>=0x100 for 15+ neutral frames!), then
    optionally walk Mario ~18 more frames toward Pyramid 1 center (-1945,-715) so
    the next charge cycle starts cleanly near center!"""
    snap0 = save_mem(g)
    base_rec = None
    for rx, rz in [(-2040.0, -820.0), (-1945.0, -715.0), (-1880.0, -680.0), (-2000.0, -700.0)]:
        load_mem(g, snap0)
        rec = []
        ok = True
        for t in range(max_f):
            m, b = read_mario(g), read_obj(g, 27)
            if m["hp"] < 0x100 or m["act"] == 0x010208B7 or not is_oob(b):
                ok = False
                break
            tx, tz = (rx, rz) if t < 24 else (-1945.0, -715.0)
            dm = math.hypot(tx - m["pos"][0], tz - m["pos"][2])
            p = steer_to(g, tx, tz, mag=(80 if dm > 50 else 25 if dm > 18 else 0))
            g.step_game(p)
            rec.append(p)
            m2, b2 = read_mario(g), read_obj(g, 27)
            if not is_oob(b2) or m2["hp"] < 0x100 or m2["act"] == 0x010208B7:
                ok = False
                break
            if t >= 22 and m2["fl_h"] > -3000.0 and (m2["act"] & 0x00020000) == 0:
                if check_stable_oob_and_safe(g, 15):
                    base_rec = list(rec)
                    break
        if base_rec is not None:
            break
    if base_rec is None:
        load_mem(g, snap0)
        return None
    # Safely walk Mario all the way back to (-1945,-715) and level Pyr 1 so every cycle starts fresh!
    snap_ok = save_mem(g)
    extra = []
    for _ in range(95):
        m = read_mario(g)
        dm = math.hypot(-1945.0 - m["pos"][0], -715.0 - m["pos"][2])
        p84 = read_obj(g, 84)
        if dm < 70.0 and abs(p84["norm"][0]) < 0.08 and abs(p84["norm"][2]) < 0.08:
            break
        p = steer_to(g, -1945.0, -715.0, mag=(80 if dm > 45 else 25 if dm > 15 else 0))
        g.step_game(p)
        mn, bn = read_mario(g), read_obj(g, 27)
        if not is_oob(bn) or mn["hp"] < 0x100 or mn["act"] == 0x010208B7:
            load_mem(g, snap_ok)
            return base_rec
        extra.append(p)
    if check_stable_oob_and_safe(g, 15):
        return base_rec + extra
    load_mem(g, snap_ok)
    return base_rec


def build_southmid_y3161_base(g, snap16):
    """Reproducibly build South-Midpoint #1 (y_B = -3161.0, top = -3038.0,
    in=(-1900.5,-337.2), out=(-1866.2,-305.9), axis=(+0.74,+0.67)) from v16 f=6000!"""
    load_mem(g, snap16)
    hist = []
    pads_h = []
    for t in range(88):
        m, b = read_mario(g), read_obj(g, 27)
        hist.append((t, save_mem(g), list(pads_h)))
        if b["act"] == 100:
            bx_l, bz_l = b["pos"][0], b["pos"][2]
            break
        dm = math.hypot(-2030.0 - m["pos"][0], -490.0 - m["pos"][2])
        p = steer_to(g, -2030.0, -490.0, mag=(80 if dm > 35 else 25 if dm > 12 else 0))
        g.step_game(p)
        pads_h.append(p)

    # Prefer the proven South-Mid #1 axis (~(+0.74, +0.67)) where Hit #1 ALREADY landed cleanly!
    best = None
    for (t0, snap0, pads0) in hist[max(0, len(hist) - 10):]:
        for turn_dx, turn_dz in [(+250.0, 0.0), (-250.0, 0.0), (+220.0, +80.0), (-220.0, +80.0)]:
            for punch_t in range(4, 17):
                for lead in (0, 2):
                    load_mem(g, snap0)
                    rec2 = []
                    got = False
                    for t2 in range(20):
                        m, b = read_mario(g), read_obj(g, 27)
                        if m["act"] == 0x010208B7 or m["hp"] < 0x100:
                            break
                        if is_oob(b):
                            got = True
                            break
                        btn = BTN_B if t2 == punch_t else 0
                        if b["act"] != 100:
                            p = steer_to(g, bx_l, bz_l - 85.0, mag=80, btn=btn)
                        elif t2 < punch_t - lead:
                            p = steer_to(g, b["pos"][0], b["pos"][2] - 40.0, mag=80, btn=btn)
                        else:
                            p = steer_to(g, b["pos"][0] + turn_dx, b["pos"][2] + turn_dz, mag=80, btn=btn)
                        g.step_game(p)
                        rec2.append(p)
                    if not got or read_obj(g, 27)["pos"][1] < -3162.0:
                        continue
                    rec3 = []
                    ok = True
                    for _ in range(15):
                        g.step_game(GamePad(0, 0, 0))
                        rec3.append(GamePad(0, 0, 0))
                        mn, bn = read_mario(g), read_obj(g, 27)
                        if mn["act"] == 0x010208B7 or mn["hp"] < 0x100 or not is_oob(bn):
                            ok = False
                            break
                    if not ok:
                        continue
                    rec4 = recover_and_level(g, max_f=65)
                    if rec4 is None:
                        continue
                    inn, out, (ux, uz), fv = get_endpoints(g)
                    # Target proven South-Mid #1 geometry: ux ~ 0.74, in ~ (-1900, -337)
                    score = -abs(ux - 0.74) * 200.0 - abs(inn[1] + 337.2)
                    if best is None or score > best[0]:
                        best = (score, pads0 + rec2 + rec3 + rec4, inn, out, (ux, uz), fv, read_obj(g, 27)["pos"][1])
    assert best is not None, "Failed to build South-Midpoint y_B=-3161 base!"
    return best


def charge_one_goldilocks(g, snap_start, cur_fv, hit_i):
    """Find a clean live Goldilocks-band charge bump from a level Pyramid 1 state.
    Uses coarse 3-deg heading sweep + automatic 0.5-deg micro-refinement whenever
    a gain hit occurs, ensuring we nail the exact hit_mfv in [-22, -9] band even
    at high Bully speeds (V = 60, 80, 100+ u/f)!"""
    load_mem(g, snap_start)
    inner, outer, (ux, uz), _ = get_endpoints(g)
    # Reachable endpoint(s) near Pyramid 1 (as fv grows, outer moves far away over open lava
    # while inner stays anchored at (-1900, -337) right off Pyramid 1's south rim!)
    eps = [pt for pt in (inner, outer) if math.hypot(pt[0] + 1945.0, pt[1] + 715.0) <= 560.0]
    eps.sort(key=lambda pt: math.hypot(pt[0] + 1945.0, pt[1] + 715.0))
    if not eps:
        return None

    p1 = (-uz, ux)
    p2 = (uz, -ux)
    # Outward perpendicular pointing from Pyramid 1 center toward the anchor!
    ax0, az0 = eps[0]
    rx_c, rz_c = ax0 + 1945.0, az0 + 715.0
    px, pz = p1 if (p1[0] * rx_c + p1[1] * rz_c) >= (p2[0] * rx_c + p2[1] * rz_c) else p2
    base_ang = math.atan2(px, pz)

    # Staging points uphill behind eps[0] (and eps[1] if still close!)
    stage_pts = []
    for (ax, az) in eps:
        for back in (135.0, 180.0, 225.0):
            for lat in (-40.0, -15.0, +15.0, +40.0):
                sx = max(-2170.0, min(-1680.0, ax - back * px + lat * ux))
                sz = max(-920.0, min(-425.0, az - back * pz + lat * uz))
                if all(math.hypot(sx - q[0], sz - q[1]) > 24.0 for q in stage_pts):
                    stage_pts.append((sx, sz))

    theo = math.hypot(cur_fv, 23.23) - cur_fv
    min_gain = max(0.10, 0.14 * theo)
    best = None
    best_score = -1e9
    stats = {"coll": 0, "gold_cand": 0, "fail_lava": 0, "fail_ext": 0, "best_fv": 0.0}

    # Coarse heading offsets; micro-refinement automatically scales as 1/V for high speed!
    coarse_offs = [0, -3, +3, -6, +6, -10, +10, -14, +14, -19, +19, -25, +25, -32, +32, -40, +40, -48, +48]
    m_step = max(0.08, min(0.5, 22.0 / cur_fv))
    micro_offs = tuple(round(k * m_step, 3) for k in (-4, -3, -2, -1, +1, +2, +3, +4))

    def score_candidate(new_fv, ni, no, nux, nuz):
        # CRITICAL SUSTAINABILITY INVARIANT:
        # Keep Bully's anchor PINNED south (min_z >= -358) and axis near E-W (|nux| >= 0.80)
        # so `in` never drifts north under Pyramid 1 while `out` swings far east/west over open lava!
        min_z = min(ni[1], no[1])
        z_pen = 0.0 if min_z >= -356.0 else -0.5 * (-356.0 - min_z)
        ax_bonus = 6.0 * abs(nux) if abs(nux) >= 0.78 else -8.0 * (0.78 - abs(nux))
        return (new_fv - cur_fv) + ax_bonus + z_pen

    def try_sprint(snap_st, pads1, off_deg_val):
        ang = base_ang + math.radians(off_deg_val)
        dx_s, dz_s = math.sin(ang), math.cos(ang)
        load_mem(g, snap_st)
        pads2 = []
        hit = False
        for _ in range(28):
            m, b = read_mario(g), read_obj(g, 27)
            if m["act"] == 0x010208B7 or m["hp"] < 0x100 or not is_oob(b):
                break
            if abs(b["fv"] - cur_fv) > 0.04:
                hit = True
                break
            p = steer_world_dir(g, dx_s, dz_s, mag=80)
            g.step_game(p)
            pads2.append(p)
        if not hit:
            return None
        bh, mh = read_obj(g, 27), read_mario(g)
        return bh, mh, pads2

    for (sx, sz) in stage_pts:
        load_mem(g, snap_start)
        p1_all = []
        snaps = []
        for tf in range(1, 63):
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
            if tf in (18, 19, 24, 25, 30, 31, 36, 37, 42, 43, 48, 49, 54, 55, 60, 61):
                snaps.append((save_mem(g), list(p1_all)))

        for (snap_st, pads1) in snaps:
            for off_deg in coarse_offs:
                r = try_sprint(snap_st, pads1, off_deg)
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
                    ni, no, (nux, nuz), _ = get_endpoints(g)
                    d_end = math.hypot(me["pos"][0] + 1945.0, me["pos"][2] + 715.0)
                    sc = score_candidate(be["fv"], ni, no, nux, nuz) - (0.0 if d_end < 150.0 else 0.05 * (d_end - 150.0))
                    if sc > best_score:
                        best_score = sc
                        best = (be["fv"], pads1 + pads2 + rec, ni, no, (nux, nuz), me, be, mh["fv"])
                        if (be["fv"] - cur_fv) >= 0.45 * theo and abs(nux) >= 0.86 and min(ni[1], no[1]) >= -352.0 and d_end < 150.0:
                            print(f"    [hit #{hit_i:2d}] FAST-ACCEPT! stats={stats} theo=+{theo:.2f} hit_mfv={mh['fv']:.1f}", flush=True)
                            return best
                    continue

                # Automatic 1/V micro-refinement around ANY gain hit!
                found_m = False
                for mo in micro_offs:
                    rm = try_sprint(snap_st, pads1, off_deg + mo)
                    if rm is None:
                        continue
                    bhm, mhm, p2m = rm
                    if bhm["fv"] <= cur_fv + min_gain:
                        continue
                    recm = recover_and_level(g, max_f=65)
                    if recm is not None:
                        be, me = read_obj(g, 27), read_mario(g)
                        ni, no, (nux, nuz), _ = get_endpoints(g)
                        d_end = math.hypot(me["pos"][0] + 1945.0, me["pos"][2] + 715.0)
                        sc = score_candidate(be["fv"], ni, no, nux, nuz) - (0.0 if d_end < 150.0 else 0.05 * (d_end - 150.0))
                        if sc > best_score:
                            best_score = sc
                            best = (be["fv"], pads1 + p2m + recm, ni, no, (nux, nuz), me, be, mhm["fv"])
                            found_m = True
                            if (be["fv"] - cur_fv) >= 0.45 * theo and abs(nux) >= 0.86 and min(ni[1], no[1]) >= -352.0 and d_end < 150.0:
                                print(f"    [hit #{hit_i:2d}] MICRO-ACCEPT! stats={stats} theo=+{theo:.2f} hit_mfv={mhm['fv']:.1f}", flush=True)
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
    pads16 = load_m64_pads(V16_M64)
    for p in pads16:
        g.step_game(p)
    snap16 = save_mem(g)

    sc, base_pads, inn, out, (ux, uz), cur_fv, y_b = build_southmid_y3161_base(g, snap16)
    load_mem(g, snap16)
    for p in base_pads:
        g.step_game(p)
    print(
        f"=== SOUTH-MIDPOINT BASE READY (0-A, ZERO RAM edits) ===\n"
        f"  y_B={y_b:.1f} (top={y_b+123:.1f}) fv={cur_fv:.4f} in=({inn[0]:.1f},{inn[1]:.1f}) "
        f"out=({out[0]:.1f},{out[1]:.1f}) axis=({ux:+.2f},{uz:+.2f}) f={len(pads16)+len(base_pads)}",
        flush=True,
    )

    all_pads = list(base_pads)
    hits_landed = 0
    best_saved_fv = 56.5621 if OUT_M64.exists() else 0.0
    for hit_i in range(1, 36):
        snap_cur = save_mem(g)
        res = charge_one_goldilocks(g, snap_cur, cur_fv, hit_i)
        if res is None:
            print(f"  [STOP] hit #{hit_i} from fv={cur_fv:.4f}", flush=True)
            load_mem(g, snap_cur)
            break
        new_fv, cyc_pads, ni, no, (nux, nuz), me, be, hmfv = res
        load_mem(g, snap_cur)
        for p in cyc_pads:
            g.step_game(p)
        all_pads.extend(cyc_pads)
        hits_landed += 1
        print(
            f"  *** LIVE HIT #{hit_i:2d}: {cur_fv:7.3f} -> {new_fv:7.3f} (+{new_fv-cur_fv:5.3f}) hit_mfv={hmfv:+5.1f} | "
            f"in=({ni[0]:.1f},{ni[1]:.1f}) out=({no[0]:.1f},{no[1]:.1f}) axis=({nux:+.2f},{nuz:+.2f}) | "
            f"M=({me['pos'][0]:.1f},{me['pos'][2]:.1f}) hp={hex(me['hp'])} tot_f={len(pads16)+len(all_pads)} ***",
            flush=True,
        )
        cur_fv = new_fv
        if cur_fv > best_saved_fv:
            best_saved_fv = cur_fv
            write_m64_from_base(V16_M64, all_pads, OUT_M64)

    print(
        f"\nFINAL EXPORT -> {OUT_M64} ({len(pads16)+len(all_pads)} inputs, {hits_landed} live consecutive charges, "
        f"y_B={y_b:.1f}, final Bully fv={cur_fv:.4f}, 0-A, ZERO RAM edits!)"
    )


if __name__ == "__main__":
    main()
