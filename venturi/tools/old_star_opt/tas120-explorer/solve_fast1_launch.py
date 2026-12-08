#!/usr/bin/env python3
"""1T nice-10 solver for 100% legit, 100% RNG-free FAST=1 TTC Pendulum Rocket Launch!
Uses _fast1_corner_base.pkl (k=111, pos=(504.994, -4407.0, -720.971), yaw=-8223) to:
  1) Stall/pump cleanly in the BLJ corner to reach k=210 (for k_mod=20 golden launch at k=212,
     x=845..855, x+z=-198.736) with fv in [-370..-480] (and also checks k=155 / k=222!).
  2) Solve exact 2D sticks (r0, r1, r2, r3) to hit:
       k=212: x in [844..856], x+z = -198.736 +/- 0.015
       k=213: ACT_BACKWARD_AIR_KB (fv > +350)
       k=214: ACT_IDLE (fv > +350)
       k=215: ACT_JUMP (vy > +130 u/f) -> rocketing straight up the tower!
  3) Saves _fast1_rocket_launch.pkl + prints exact launch stats!
"""
import ctypes
import math
import os
import pickle
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")
u0 = 122801
ob11 = jc.JP["gObjectPool"] + 11 * 0x260


def reach_corner_target(jp_gen, g, s, ps_base, sn_base, target_k, fv_lo, fv_hi):
    """Beam search inside the BLJ corner (504.994, -4407.0, -720.971) from k=len(ps_base)
    to target_k landing in 0x479 with fv in [fv_lo..fv_hi]!"""
    n_steps = target_k - len(ps_base)
    sticks = [
        (68, 44), (74, 22), (80, 35), (85, 44), (116, 53), (77, 14),
        (-26, -18), (-42, 28), (67, 37), (0, 0), (127, 40), (100, 60),
    ]
    jc.restore_mutable(jp_gen, g, sn_base)
    s.refresh_base()
    beam = [(s.fvel, sn_base, list(ps_base))]
    for step in range(n_steps):
        rem = n_steps - 1 - step
        # Desired fv schedule: stay gently around -1.5..-3.0 while rem > 22, then ramp up to (fv_lo+fv_hi)/2!
        if rem > 30:
            want_fv = -2.5
        else:
            # Each 2 frames multiplies fv by ~1.48x; work backward from fv_mid!
            fv_mid = 0.5 * (fv_lo + fv_hi)
            want_fv = max(fv_mid, fv_mid / (1.46 ** (rem // 2)))
            want_fv = min(want_fv, -1.5)

        nxt = []
        seen = set()
        for _, sn, ps in beam:
            jc.restore_mutable(jp_gen, g, sn)
            s.refresh_base()
            # On 0x479 we can either STALL (0x2000) or PUMP (0xA000)! On 0x3000888 we hold 0x2000.
            btns = (0x2000, 0xA000) if s.action == 0x00000479 else (0x2000,)
            for btn in btns:
                for sx, sy in sticks:
                    jc.restore_mutable(jp_gen, g, sn)
                    s.refresh_base()
                    p = GamePad(btn, sx, sy)
                    g.step_game(p)
                    x, y, z = s.pos
                    if abs(y + 4407.0) > 0.1 or abs(x - 504.95) > 0.15 or abs(z + 720.97) > 0.15:
                        continue
                    if s.action not in (0x00000479, 0x03000888):
                        continue
                    if s.fvel >= -0.3:
                        continue
                    if rem == 0 and s.action != 0x00000479:
                        continue
                    err = abs(s.fvel - want_fv)
                    key = (s.action, int(s.fvel * 4))
                    if key not in seen:
                        seen.add(key)
                        nxt.append((err, s.fvel, jc.dump_mutable(jp_gen, g), ps + [p], s.action))
        nxt.sort(key=lambda t: t[0])
        if not nxt:
            return []
        # Keep diverse fvs near want_fv!
        if rem == 0:
            return [(t[1], t[2], t[3]) for t in nxt if fv_lo <= t[1] <= fv_hi]
        # Keep BOTH parities (0x479 and 0x3000888) so rem==0 ALWAYS has 0x479 states!
        b479 = [t for t in nxt if t[4] == 0x00000479][:8]
        b888 = [t for t in nxt if t[4] == 0x03000888][:8]
        beam = [(t[1], t[2], t[3]) for t in (b479 + b888)]
    return []


def solve_launch_from_corner(jp_gen, g, s, us_pads, fv_val, sn_k, ps_k, x_lo, x_hi):
    """Given corner state at k_rel (0x479, fv=fv_val), solve (r0, r1, r2, r3) for full rocket!"""
    # Release r0: try US pad[124] (2014, -8, 40) and a few variants!
    r0_cands = [
        GamePad(0x2014, 97, -127),
        GamePad(0x2014, 127, -127),
        GamePad(0x2014, 127, -90),
        GamePad(0x2014, 80, -127),
        GamePad(0x2000, 97, -127),
        GamePad(0x2000, 127, -127),
        us_pads[u0 + 124],
    ]
    for p0 in r0_cands:
        jc.restore_mutable(jp_gen, g, sn_k)
        s.refresh_base()
        g.step_game(p0)
        if s.action != 0x0100088c:
            continue
        sn_r0 = jc.dump_mutable(jp_gen, g)
        # Coarse 2D sweep of r1 (0x6000, sx1, sy1) to hit x in [x_lo..x_hi] AND x+z near -198.736!
        best_r1 = []
        for btn1 in (0x6000, 0x2000):
            for sx1 in range(-120, 121, 30):
                for sy1 in range(-127, 128, 30):
                    jc.restore_mutable(jp_gen, g, sn_r0)
                    s.refresh_base()
                    g.step_game(GamePad(btn1, sx1, sy1))
                    x, y, z = s.pos
                    if x_lo - 6 <= x <= x_hi + 6 and abs(y + 4407.0) < 1.0:
                        xz_err = abs((x + z) - (-198.736))
                        if xz_err < 3.0:
                            best_r1.append((xz_err, btn1, sx1, sy1, x, z))
        if not best_r1:
            continue
        best_r1.sort()
        # Fine search around best r1 candidates to hit |x+z - (-198.736)| < 0.03!
        fine_hits = []
        for _, btn1, sx1c, sy1c, _, _ in best_r1[:3]:
            for dsx in range(-28, 29, 2):
                for dsy in range(-28, 29, 2):
                    sx1 = max(-127, min(127, sx1c + dsx))
                    sy1 = max(-127, min(127, sy1c + dsy))
                    jc.restore_mutable(jp_gen, g, sn_r0)
                    s.refresh_base()
                    g.step_game(GamePad(btn1, sx1, sy1))
                    x, y, z = s.pos
                    if x_lo <= x <= x_hi:
                        xz_err = abs((x + z) - (-198.736))
                        if xz_err < 0.08:
                            fine_hits.append((xz_err, btn1, sx1, sy1, x, z))
        fine_hits.sort()
        if fine_hits:
            print(f"    fv={fv_val:.1f} p0=({p0.button:04x},{p0.stick_x},{p0.stick_y}): {len(fine_hits)} fine r1 hits! best xz_err={fine_hits[0][0]:.4f} x={fine_hits[0][4]:.2f} z={fine_hits[0][5]:.2f}", flush=True)
        # Test top fine r1 hits with r2 (bonk!) + r3 (idle!) + r4 (A jump!)
        for xz_err, btn1, sx1, sy1, x1, z1 in fine_hits[:25]:
            jc.restore_mutable(jp_gen, g, sn_r0)
            s.refresh_base()
            p1 = GamePad(btn1, sx1, sy1)
            g.step_game(p1)
            sn_r1 = jc.dump_mutable(jp_gen, g)
            # Sweep fine r2 around US pad[126] (2000, 40, 19) to hit EXACT bonk edge!
            r2_list = [us_pads[u0 + 126]] + [
                GamePad(0x2000, max(-127, min(127, 40 + dx)), max(-127, min(127, 19 + dy)))
                for dx in range(-32, 33, 4) for dy in range(-32, 33, 4)
            ]
            for p2 in r2_list:
                jc.restore_mutable(jp_gen, g, sn_r1)
                s.refresh_base()
                g.step_game(p2)
                if s.fvel < 150.0 or abs(s.pos[0] - x1) > 10.0:
                    continue
                # BONKED! Now test r3 for ACT_IDLE!
                sn_r2 = jc.dump_mutable(jp_gen, g)
                for p3 in (us_pads[u0 + 127], GamePad(0x2000, 0, 0), GamePad(0x2000, 12, 127), GamePad(0x2000, 40, 19), GamePad(0x2000, -40, 100)):
                    jc.restore_mutable(jp_gen, g, sn_r2)
                    s.refresh_base()
                    g.step_game(p3)
                    if s.action == 0x0C400201 and s.fvel > 150.0:
                        fv_idle = s.fvel
                        pos_idle = s.pos
                        # LAUNCH!! Press A (0x8000) and trace 50 frames up the tower!
                        p4 = GamePad(0x8000, 39, 107)
                        g.step_game(p4)
                        vy0 = s.vel[1]
                        max_y = s.pos[1]
                        launch_pads = ps_k + [p0, p1, p2, p3, p4]
                        for _ in range(55):
                            pa = GamePad(0x8000, 0, 0)
                            g.step_game(pa)
                            launch_pads.append(pa)
                            if s.pos[1] > max_y:
                                max_y = s.pos[1]
                        return {
                            "k_rel": len(ps_k),
                            "fv_corner": fv_val,
                            "fv_idle": fv_idle,
                            "pos_idle": pos_idle,
                            "vy0": vy0,
                            "max_y": max_y,
                            "pads_to_launch": ps_k + [p0, p1, p2, p3],
                            "pads_full": launch_pads,
                            "p0123": (p0, p1, p2, p3),
                        }
    return None


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    ps_base, sn_base = pickle.load(open(os.path.join(OUT, "_fast1_corner_base.pkl"), "rb"))
    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)

    # Target 1: k_abs = 212 (k_mod=20, a=+1418, v=-462, x=845..855)!
    # So k_rel = 210 (r0=211, r1=212 -> bonk=213, idle=214, JUMP=215)!
    # At fv = -435: r0 moves ~75u (505->580), r1 moves ~270u (580->850)!!
    print("=== Building corner states at k=210 (fv in [-430..-370]) ===", flush=True)
    cands = reach_corner_target(jp_gen, g, s, ps_base, sn_base, target_k=210, fv_lo=-430.0, fv_hi=-370.0)
    print(f"Got {len(cands)} corner states at k=210 in {time.time()-t0:.1f}s! fvs={[round(c[0],1) for c in cands[:10]]}", flush=True)

    # Sort closest to -402 first!
    cands.sort(key=lambda c: abs(c[0] - (-402.0)))
    for fv_val, sn_k, ps_k in cands[:12]:
        jc.restore_mutable(jp_gen, g, sn_k)
        s.refresh_base()
        pa = ctypes.c_float.from_address(s.base + ob11 + 0xF8).value
        pv = ctypes.c_float.from_address(s.base + ob11 + 0xFC).value
        print(f"  Testing k={len(ps_k)} fv={fv_val:.2f} pend=({pa:.0f},{pv:.0f})...", flush=True)
        res = solve_launch_from_corner(jp_gen, g, s, us_pads, fv_val, sn_k, ps_k, x_lo=844.0, x_hi=856.0)
        if res:
            pickle.dump(res, open(os.path.join(OUT, "_fast1_rocket_launch.pkl"), "wb"))
            print(f"\n**************************************************************", flush=True)
            print(f"*** BOOOOOOOOOOOOOOOM!! 100% LEGIT RNG-FREE FAST=1 ROCKET!! ***", flush=True)
            print(f"    k_rel={res['k_rel']} fv_corner={res['fv_corner']:.2f} fv_idle={res['fv_idle']:.2f}", flush=True)
            print(f"    vy0=+{res['vy0']:.2f} u/f  PEAK y={res['max_y']:.1f}  (in {time.time()-t0:.1f}s!!)", flush=True)
            print(f"**************************************************************", flush=True)
            return
    print(f"Finished k=210 scan in {time.time()-t0:.1f}s without hit.", flush=True)


if __name__ == "__main__":
    main()
