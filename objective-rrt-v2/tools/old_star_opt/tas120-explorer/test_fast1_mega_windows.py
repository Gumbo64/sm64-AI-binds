#!/usr/bin/env python3
"""Test ALL earlier / higher-vy FAST=1 giant pendulum launch windows directly from our
already-verified corner lock (_fast1_rocket_launch.m64[:146395], rel=111, 20/20 RNG-free!):
  - W1: k_rel=167 -> r1=169 (pend=+1418, v=+484, x=844..856, fv~-405 -> launch rel=172, -43f!)
  - W2: k_rel=173 -> r1=175 (pend=+3860, v=+352, x=1040..1060, fv~-630 -> launch rel=178, vy=+187.5!!)
  - W3: k_rel=204 -> r1=206 (pend=+3860, v=-330, x=1040..1060, fv~-630 -> launch rel=209, vy=+187.5!!)
  - W4: Sweep r1=168..177 and r1=204..210 to find the EXACT highest-vy / earliest FAST=1 launch!
Strictly RAYON_NUM_THREADS=1 nice -n 10.
"""
import ctypes
import os
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

sys.path.insert(0, os.path.join(BASE, "tools/old_star_opt/tas120-explorer"))
import solve_fast1_launch as sfl

OUT = os.path.join(BASE, "runs/old_star_opt/tas120-explorer/ttc_rocket")
LAUNCH_M64 = os.path.join(OUT, "_fast1_rocket_launch.m64")
ob11 = jc.JP["gObjectPool"] + 11 * 0x260


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr_jp, jp_pads = jc.load_m64(LAUNCH_M64)
    _, us_pads = jc.load_m64(jc.US_M64)

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    # Replay up to rel=111 (f=146395), where Mario is locked in corner (504.84, -4407.0, -720.65)!
    base_prefix = list(jp_pads[:146284])
    ps_base = list(jp_pads[146284:146395])
    for p in jp_pads[:146395]:
        g.step_game(p)
    sn_base = jc.dump_mutable(jp_gen, g)
    print(f"Corner lock @ rel={len(ps_base)} (f=146395): pos={tuple(round(v,2) for v in s.pos)} yaw={s.yaw} fv={s.fvel:.2f} act=0x{s.action:x}", flush=True)

    # Note: In solve_fast1_launch, reach_corner_target checks abs(x-504.95)<0.15, abs(z+720.97)<0.15 -> our corner is (504.84, -720.65) (0.32u away),
    # so let's write a tiny local reach_corner_target matching (504.84, -720.65)!
    def reach_corner(target_k, fv_lo, fv_hi):
        beam = [(s.fvel, sn_base, list(ps_base))]
        sticks = [(0, 0), (-115, -47), (115, 47), (-127, 0), (0, -127), (-80, -33), (-40, -16), (60, 25)]
        for k in range(len(ps_base), target_k):
            rem = target_k - 1 - k
            lo_need = fv_lo / (1.49 ** (rem // 2 + 1))
            hi_need = fv_hi / (1.0 ** (rem // 2 + 1))
            want_fv = 0.5 * (fv_lo + fv_hi) if rem <= 2 else max(fv_lo, min(-1.5, 0.5 * (fv_lo + fv_hi) / (1.46 ** (rem // 2))))
            nxt = []; seen = set()
            for _, sn, ps in beam:
                jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
                btns = [0xA000, 0x2000] if s.action == 0x00000479 else [0x2000]
                for btn in btns:
                    for sx, sy in sticks:
                        jc.restore_mutable(jp_gen, g, sn); s.refresh_base()
                        p = GamePad(btn, sx, sy)
                        g.step_game(p)
                        x, y, z = s.pos
                        if abs(y + 4407.0) > 0.2 or abs(x - 504.84) > 0.35 or abs(z + 720.65) > 0.35:
                            continue
                        if s.action not in (0x00000479, 0x03000888):
                            continue
                        if s.fvel >= -0.3:
                            continue
                        if rem == 0 and s.action != 0x00000479:
                            continue
                        err = abs(s.fvel - want_fv)
                        key = (s.action, int(s.fvel * 3))
                        if key not in seen:
                            seen.add(key)
                            nxt.append((err, s.fvel, jc.dump_mutable(jp_gen, g), ps + [p], s.action))
            nxt.sort(key=lambda t: t[0])
            if not nxt: return []
            if rem == 0:
                return [(t[1], t[2], t[3]) for t in nxt if fv_lo <= t[1] <= fv_hi]
            b479 = [t for t in nxt if t[4] == 0x00000479][:10]
            b888 = [t for t in nxt if t[4] == 0x03000888][:10]
            beam = [(t[1], t[2], t[3]) for t in (b479 + b888)]
        return []

    # Pendulum bob x-position approx: 937 - 540*sin(pend_ang)? Wait:
    # At pend=+1418 (8 deg), x=855; at pend=+3793 (20.8 deg), x=1049!
    # Linear fit: x_edge ~ 738 + 0.082 * pend_ang!
    # Wait: let's check both x=1049 (pend=+3860) and x=855 (pend=+1418) AND x=960 (pend=+2738)!
    windows = [
        ("W_173_mega_3860_up",   173, -645.0, -610.0, 1035.0, 1062.0),  # r1=175, pend=+3860 (+352), vy~+187.5!!
        ("W_167_early_1418_up",  167, -425.0, -385.0,  842.0,  860.0),  # r1=169, pend=+1418 (+484), vy~+132!!
        ("W_171_mid_3134_up",    171, -560.0, -510.0,  960.0, 1010.0),  # r1=173, pend=+3134 (+396), vy~+165!!
        ("W_204_mega_3860_dn",   204, -645.0, -610.0, 1035.0, 1062.0),  # r1=206, pend=+3860 (-330), vy~+187.5!!
    ]
    for name, tk, fv_lo, fv_hi, x_lo, x_hi in windows:
        print(f"\n=== Testing {name}: k_rel={tk} fv=[{fv_lo}..{fv_hi}] x=[{x_lo}..{x_hi}] ===", flush=True)
        cands = reach_corner(tk, fv_lo, fv_hi)
        print(f"  Got {len(cands)} corner states (fvs={[round(c[0],1) for c in cands[:8]]})", flush=True)
        cands.sort(key=lambda c: abs(c[0] - 0.5 * (fv_lo + fv_hi)))
        hit = None
        for fv_val, sn_k, ps_k in cands[:8]:
            jc.restore_mutable(jp_gen, g, sn_k); s.refresh_base()
            pa = ctypes.c_float.from_address(s.base + ob11 + 0xF8).value
            pv = ctypes.c_float.from_address(s.base + ob11 + 0xFC).value
            res = sfl.solve_launch_from_corner(jp_gen, g, s, us_pads, fv_val, sn_k, ps_k, x_lo=x_lo, x_hi=x_hi)
            if res:
                hit = res
                out_m64 = os.path.join(OUT, f"_fast1_{name}.m64")
                jc.save_m64(out_m64, hdr_jp, base_prefix + res["pads_full"])
                print(f"  *** BOOOOOOM!! {name}: launch_rel={res['k_rel']+5} fv_idle={res['fv_idle']:.1f} vy0=+{res['vy0']:.2f} max_y={res['max_y']:.1f} SAVED {out_m64}!! ***", flush=True)
                break
        if not hit:
            print(f"  No hit on {name} (dt={time.time()-t0:.1f}s)", flush=True)


if __name__ == "__main__":
    main()
