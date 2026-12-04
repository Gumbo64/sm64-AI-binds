#!/usr/bin/env python3
"""Test exact Koopa trigger geometry on V019 (u=23765..23804):
1) Check exact Koopa trigger radius and whether landing 1-2f earlier (starting dive/slidekick 1f earlier)
   plus small steering lets JP freeze in DIALOG_005 at exact US pos (-4191.83, 0, 5523.72) AND fv=50.65!
2) Also check if we can bridge from u=23970 -> u=24075 (Wing Cap Box) directly!
"""
import math
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{ROOT}/tools/jp_port")

import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def main():
    us_hdr, us_pads = jc.load_m64(jc.US_M64)
    jp_hdr, v18_pads = jc.load_m64(f"{ROOT}/tools/jp_port/chain/v018.m64")
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)

    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(23406): g_us.step_game(us_pads[f])
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in v18_pads: g_jp.step_game(p)

    s0 = jc.LockstepSession(g_us, 23406, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    while s0.u_idx < 23765:
        s0.step_once()
    u_765 = jc.dump_mutable(us_gen, g_us)
    j_765 = jc.dump_mutable(jp_gen, g_jp)

    # Target at u=23970
    for u in range(23765, 23970):
        g_us.step_game(us_pads[u])
    t_pos, t_fv, t_yaw, t_cam = su.pos, su.fvel, su.yaw, su.lakitu_yaw
    koopa_pos = (-3991.39, 0.0, 5343.65)
    print(f"US target @23970: pos={tuple(round(x,2) for x in t_pos)} fv={t_fv:.2f} yaw={t_yaw} cam={t_cam}")
    print(f"Dist(target, koopa) = {math.dist(t_pos, koopa_pos):.2f}")

    # Test: on u=23765..23805, shift the slidekick/dive sequence (u=23769..23803) by -1, -2, -3 frames
    # (dropping 1-3 frames at u=23765..23779 so Mario lands 1-3f earlier) + rotating stick da during flight!
    hits = []
    for drop_at in [23765, 23768, 23770, 23775, 23780]:
        for drop_n in [1, 2, 3]:
            for da in [-2048, -1024, -512, 0, 512, 1024, 2048, 3072, 4096]:
                jc.restore_mutable(us_gen, g_us, u_765); su.refresh_base()
                jc.restore_mutable(jp_gen, g_jp, j_765); sj.refresh_base()
                # Construct JP pads for 23765..23815: drop drop_n frames at drop_at, rotate during 23775..23802
                jp_seq = list(us_pads[23765:drop_at]) + list(us_pads[drop_at + drop_n:23820])
                for i in range(len(jp_seq)):
                    u_equiv = 23765 + i
                    if 23775 <= u_equiv <= 23802 and da != 0:
                        jp_seq[i] = jc.turned_pad(jp_seq[i], da)
                # Step JP until it enters 0x20001306 (within 50 frames)
                entered = None
                for i, p in enumerate(jp_seq[:50]):
                    g_jp.step_game(p)
                    if sj.action == 0x20001306:
                        entered = (i, sj.pos, sj.fvel, sj.yaw, sj.lakitu_yaw)
                        break
                if entered is not None:
                    i_ent, epos, efv, eyaw, ecam = entered
                    dp = math.dist(epos, t_pos)
                    dfv = abs(efv - t_fv)
                    dyaw = abs(jc.angle_diff_u16(eyaw, t_yaw))
                    dk = math.dist(epos, koopa_pos)
                    hits.append((dp + 3.0 * dfv, dp, efv, dyaw, dk, i_ent, tuple(round(x,1) for x in epos), f"drop({drop_at}x{drop_n},da={da:+d})"))

    hits.sort()
    print(f"\nFound {len(hits)} early-land DIALOG_005 entries. Top 15:")
    for sc, dp, efv, dyaw, dk, i_ent, epos, lbl in hits[:15]:
        print(f"  sc={sc:6.2f} dp={dp:5.2f} fv={efv:5.2f} dyaw={dyaw:4d} dk={dk:5.1f} f+{i_ent:2d} pos={epos} | {lbl}")


if __name__ == "__main__":
    main()
