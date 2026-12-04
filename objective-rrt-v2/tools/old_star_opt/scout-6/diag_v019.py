#!/usr/bin/env python3
"""Forensic test of V019 (BoB:100c+S2) starting CONTINUOUSLY from tools/jp_port/chain/v018.m64!
Checks:
  1. Real v018.m64 -> BoB Act 2 entry sync vs US 7310M (u=23406..26175).
  2. Does V019 rel=168..2517 (post-Koopa-dialog) pass on JP if post-dialog pos matches US?
     Tested under: (a) real RNG/GT, (b) matched RNG + real GT, (c) matched RNG + matched GT,
     (d) matched RNG + real GT + 1..6f post-dialog delay!
  3. Exact frame-by-frame trace of US around Koopa approach (u=23770..23920) & Koopa finish (u=25900..26175).
"""
import json
import math
import struct
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{ROOT}/tools/jp_port")

import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def write_u16(g, addr, val):
    jc.write_bytes(g, addr, struct.pack("<H", val & 0xFFFF))


def write_u32(g, addr, val):
    jc.write_bytes(g, addr, struct.pack("<I", val & 0xFFFFFFFF))


def write_f32(g, addr, val):
    jc.write_bytes(g, addr, struct.pack("<f", float(val)))


def main():
    t0 = time.time()
    us_hdr, us_pads = jc.load_m64(jc.US_M64)
    jp_hdr, v18_pads = jc.load_m64(f"{ROOT}/tools/jp_port/chain/v018.m64")

    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)

    # Replay US to u=23406 (end of V018)
    g_us = us_gen.create_game()
    su = jc.FastState(g_us, jc.US)
    for f in range(23406):
        g_us.step_game(us_pads[f])

    # Replay JP continuously from Frame 0 through v018.m64
    g_jp = jp_gen.create_game()
    sj = jc.FastState(g_jp, jc.JP)
    for p in v18_pads:
        g_jp.step_game(p)

    print(f"Booted & replayed in {time.time()-t0:.1f}s")
    print(f"Start V019: US u=23406 lv={su.level}.{su.area} stars={su.stars} pos={tuple(round(x,2) for x in su.pos)} rng={su.rng:#06x} gt={su.gt}")
    print(f"Start V019: JP j={len(v18_pads)} lv={sj.level}.{sj.area} stars={sj.stars} pos={tuple(round(x,2) for x in sj.pos)} rng={sj.rng:#06x} gt={sj.gt}")
    print(f"Hub start pos_dist={su.pos_dist(sj):.4f}")

    us_hub_chunks = jc.dump_mutable(us_gen, g_us)
    jp_hub_chunks = jc.dump_mutable(jp_gen, g_jp)

    # 1. Step Lockstep from u=23406 up to right after DIALOG_005 + countdown ends
    sess = jc.LockstepSession(g_us, 23406, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    print("\n--- Tracing US+JP from u=23406 to post-countdown IDLE ---")
    post_dlg_snaps = None
    koopa_approach = []
    while sess.u_idx < 24100:
        sess.step_once()
        if 23795 <= sess.u_idx <= 24020:
            p = us_pads[sess.u_idx - 1]
            koopa_approach.append((
                sess.u_idx, len(sess.jp_pads), round(su.pos_dist(sj), 2),
                hex(su.action), hex(sj.action),
                tuple(round(x, 1) for x in su.pos), tuple(round(x, 1) for x in sj.pos),
                round(su.fvel, 1), round(sj.fvel, 1),
                su.dialog, sj.dialog, su.rng, sj.rng, su.gt, sj.gt,
                (hex(p.button), p.stick_x, p.stick_y)
            ))
        if post_dlg_snaps is None and sess.dialogs_synced and su.action not in jc.DIALOG_ACTS and sj.action not in jc.DIALOG_ACTS:
            post_dlg_snaps = (
                sess.u_idx,
                len(sess.jp_pads),
                jc.dump_mutable(us_gen, g_us),
                jc.dump_mutable(jp_gen, g_jp),
                su.pos, sj.pos, su.rng, sj.rng, su.gt, sj.gt,
                su.yaw, sj.yaw,
            )
            break

    for row in koopa_approach:
        u, j, d, ua, ja, up, jp_, ufv, jfv, ud, jd, urng, jrng, ugt, jgt, pad = row
        if u <= 23815 or u >= 23880:
            print(f"  u={u} j={j:3d} d={d:5.2f} act={ua}/{ja} fv={ufv:4.1f}/{jfv:4.1f} pos={up}/{jp_} dlg={ud}/{jd} rng={urng:#06x}/{jrng:#06x} pad={pad}")

    if post_dlg_snaps is None:
        print("ERROR: did not capture post_dlg_snaps!")
        return

    u_pd, j_pd, us_pd_chunks, jp_pd_chunks, up_pd, jp_pd, urng_pd, jrng_pd, ugt_pd, jgt_pd, uyaw_pd, jyaw_pd = post_dlg_snaps
    print(f"\nPost-DIALOG_005 IDLE at u={u_pd}, j_rel={j_pd}: US pos={tuple(round(x,2) for x in up_pd)} yaw={uyaw_pd} rng={urng_pd:#06x} gt={ugt_pd}")
    print(f"Post-DIALOG_005 IDLE at u={u_pd}, j_rel={j_pd}: JP pos={tuple(round(x,2) for x in jp_pd)} yaw={jyaw_pd} rng={jrng_pd:#06x} gt={jgt_pd} dist={math.dist(up_pd, jp_pd):.2f}")

    # 2. Controlled Oracle tests starting at post_dlg_snaps (u_pd -> 26175):
    # What happens if JP is at US's exact post-dialog pos/yaw?
    print("\n--- TEST A: Oracle Post-Dialog Replay (u_pd -> 26175) ---")
    for name, sync_pos, sync_rng, sync_gt, delay_gt in [
        ("raw_jp (no fix)", False, False, False, 0),
        ("sync_pos ONLY (real rng & gt)", True, False, False, 0),
        ("sync_pos + sync_rng (real gt)", True, True, False, 0),
        ("sync_pos + sync_gt (real rng)", True, False, True, 0),
        ("sync_pos + sync_rng + sync_gt", True, True, True, 0),
        ("sync_pos + sync_rng + gt+4f", True, True, True, 4),
        ("sync_pos + sync_rng + gt+8f", True, True, True, 8),
    ]:
        jc.restore_mutable(us_gen, g_us, us_pd_chunks)
        jc.restore_mutable(jp_gen, g_jp, jp_pd_chunks)
        su.refresh_base(); sj.refresh_base()
        if sync_pos:
            for i in range(3):
                write_f32(g_jp, jc.JP["gMarioStates"] + jc.MARIO_pos + 4 * i, up_pd[i])
            jc.write_bytes(g_jp, jc.JP["gMarioStates"] + jc.MARIO_faceAngle + 2, struct.pack("<h", uyaw_pd))
            # Also sync Koopa pos/vel/action? Wait: check if Koopa itself diverged!
        if sync_rng:
            write_u16(g_jp, jc.JP["gRandomSeed16"], urng_pd)
        if sync_gt:
            write_u32(g_jp, jc.JP["gGlobalTimer"], ugt_pd + delay_gt)

        s2 = jc.LockstepSession(g_us, u_pd, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
        first_d = None
        first_cd = None
        while s2.u_idx < 26175:
            s2.step_once()
            d = su.pos_dist(sj)
            if first_d is None and d > 2.0:
                first_d = (s2.u_idx, round(d, 2), hex(su.action), hex(sj.action), su.coins, sj.coins, su.stars, sj.stars)
            if first_cd is None and su.coins != sj.coins:
                first_cd = (s2.u_idx, su.coins, sj.coins, round(d, 2))
        print(f"  {name:34s} -> lv={sj.level}.{sj.area} stars={sj.stars}/{su.stars} coins={sj.coins}/{su.coins} end_d={su.pos_dist(sj):6.1f} df={len(s2.jp_pads)-(26175-u_pd):+d} first_d={first_d} first_cd={first_cd}")

    # 3. Check Koopa's exact object state at post_dlg_snaps on US vs JP!
    jc.restore_mutable(us_gen, g_us, us_pd_chunks)
    jc.restore_mutable(jp_gen, g_jp, jp_pd_chunks)
    su.refresh_base(); sj.refresh_base()
    # Find Koopa near (-4191, 0, 5523) on JP
    objs = jc.scan_jp_objects(sj)
    near_k = [o for o in objs if math.dist(o["pos"], up_pd) < 600.0]
    print("\n--- Objects near Koopa post-dialog on JP ---")
    for o in near_k:
        print(" ", o)

    # 4. Also inspect what happens in US right after u_pd (u_pd..u_pd+30) and at the end (25750..26175)
    print(f"\nDone in {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
