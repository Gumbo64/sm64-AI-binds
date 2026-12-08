#!/usr/bin/env python3
"""Inspect V019 full US milestone map (u=23701..26175), diagnose u=25087..25163,
and properly test pre-Koopa approach tweaks where JP exits countdown cleanly!
"""
import ctypes
import math
import struct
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

    # 1. Print V019 US milestone map (u=23700..26175)
    print("=== V019 US MILESTONE MAP (u=23700..26175) ===")
    u_23406 = jc.dump_mutable(us_gen, g_us)
    prev_c = 0; prev_rc = 0; prev_s = su.stars; prev_wing = False
    for u in range(23406, 26175):
        g_us.step_game(us_pads[u])
        wing = (su.flags & 0x08) != 0
        if u in (23701, 23802, 23970, 23971, 24000, 24050, 24100, 24200, 24500, 24800, 25087, 25160, 25163, 25400, 25688, 25800, 25950, 26050, 26174) \
           or (su.coins // 20 > prev_c // 20) or (su.stars != prev_s) or (wing != prev_wing) or (su.dialog != -1 and u % 30 == 0):
            print(f"  u={u:5d} lv={su.level}.{su.area} act={su.action:#10x} fv={su.fvel:5.1f} pos=({su.pos[0]:7.1f},{su.pos[1]:6.1f},{su.pos[2]:7.1f}) c={su.coins:3d} rc={su.red_coins} s={su.stars} wing={int(wing)} dlg={su.dialog}")
        prev_c = su.coins; prev_rc = su.red_coins; prev_s = su.stars; prev_wing = wing

    # 2. Check why u=25163 diverged by 51.0u in our oracle run!
    jc.restore_mutable(us_gen, g_us, u_23406); su.refresh_base()
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in v18_pads: g_jp.step_game(p)
    s = jc.LockstepSession(g_us, 23406, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    while s.u_idx < 23970:
        if su.level == 9 and sj.level == 9:
            jc.write_bytes(g_jp, jc.JP["gRandomSeed16"], struct.pack("<H", su.rng))
        s.step_once()
    for off, n in [(0x2c, 4), (0x3c, 12), (0x48, 12), (0x54, 12), (0x0c, 16)]:
        jc.write_bytes(g_jp, jc.JP["gMarioStates"] + off, ctypes.string_at(su.base + jc.US["gMarioStates"] + off, n))
    ub = ctypes.string_at(su.base + jc.US["gLakituState"], 0x260)
    jb = ctypes.string_at(sj.base + jc.JP["gLakituState"], 0x260)
    for off in range(0, len(ub), 4):
        uv = struct.unpack_from("<I", ub, off)[0]; jv = struct.unpack_from("<I", jb, off)[0]
        if uv != jv and not ((0x700000 <= uv <= 0xE00000) and (0x700000 <= jv <= 0xE00000)):
            jc.write_bytes(g_jp, jc.JP["gLakituState"] + off, ub[off:off+4])
    ugcam = jc.read_u32(su.base, jc.US["gCamera"]); jgcam = jc.read_u32(sj.base, jc.JP["gCamera"])
    jc.write_bytes(g_jp, jgcam, ctypes.string_at(su.base + ugcam, 64))
    jc.write_bytes(g_jp, jc.JP["sSelectionFlags"], ctypes.string_at(su.base + jc.US["sSelectionFlags"], 2))
    jc.write_bytes(g_jp, jc.JP["gCameraMovementFlags"], ctypes.string_at(su.base + jc.US["gCameraMovementFlags"], 2))
    jc.write_bytes(g_jp, jc.JP["sCSideButtonYaw"], ctypes.string_at(su.base + jc.US["sCSideButtonYaw"], 2))
    jc.write_bytes(g_jp, jc.JP["gRandomSeed16"], struct.pack("<H", su.rng))

    print("\n=== ORACLE TRACE around u=25080..25175 ===")
    while s.u_idx < 25175:
        s.step_once()
        if 25084 <= s.u_idx <= 25092 or 25155 <= s.u_idx <= 25170:
            print(f"  u={s.u_idx} d={su.pos_dist(sj):5.2f} act={su.action:#x}/{sj.action:#x} fv={su.fvel:5.1f}/{sj.fvel:5.1f} pos={tuple(round(x,1) for x in su.pos)}/{tuple(round(x,1) for x in sj.pos)} c={su.coins}/{sj.coins} rng={su.rng:#06x}/{sj.rng:#06x}")

    # 3. Also test REAL pre-Koopa approach tweaks WITHOUT cutting off at u=23970 (let Lockstep finish countdown!)
    jc.restore_mutable(us_gen, g_us, u_23406); su.refresh_base()
    g_jp = jp_gen.create_game(); sj = jc.FastState(g_jp, jc.JP)
    for p in v18_pads: g_jp.step_game(p)
    s0 = jc.LockstepSession(g_us, 23406, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    while s0.u_idx < 23760: s0.step_once()
    u_760 = jc.dump_mutable(us_gen, g_us)
    j_760 = jc.dump_mutable(jp_gen, g_jp)

    # Get US target at u=23970
    for u in range(23760, 23970): g_us.step_game(us_pads[u])
    t_pos, t_fv, t_yaw, t_cam = su.pos, su.fvel, su.yaw, su.lakitu_yaw

    print("\n=== REAL JP APPROACH SWEEP (wait until BOTH exit countdown!) ===")
    cands = []
    # Try modifying stick magnitude on u=23765..23799 so Mario covers ~49.65u less distance before landing!
    # Or try releasing B / delaying dive by 1-2 frames!
    for start_u in [23760, 23768, 23770, 23775, 23780, 23782]:
        for dur in [1, 2, 3, 5, 8, 12]:
            for scale in [-1.0, -0.5, 0.0, 0.3, 0.6, 0.8]:
                ov = {u: GamePad(us_pads[u].button, int(round(us_pads[u].stick_x * scale)), int(round(us_pads[u].stick_y * scale))) for u in range(start_u, min(23803, start_u + dur))}
                cands.append((f"sc({start_u}+{dur},{scale})", ov))
    # Also try shifting u=23768..23802 by +1, +2, -1, -2 frames (insert neutral or drop frame)
    for ins_at in [23762, 23765, 23768, 23770, 23780, 23781]:
        for ins_n in [1, 2]:
            cands.append((f"ins_neut({ins_at}x{ins_n})", ("INS", ins_at, ins_n)))

    hits = []
    for label, ov in cands:
        jc.restore_mutable(us_gen, g_us, u_760); su.refresh_base()
        jc.restore_mutable(jp_gen, g_jp, j_760); sj.refresh_base()
        s = jc.LockstepSession(g_us, 23760, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
        # Step JP manually through approach + dialog, then sync end of countdown
        if isinstance(ov, tuple) and ov[0] == "INS":
            _, ins_at, ins_n = ov
            while s.u_idx < 23980:
                if s.u_idx == ins_at:
                    for _ in range(ins_n): s._step_jp(jc.NEUTRAL_PAD)
                    ins_at = -1
                s.step_once()
                if s.dialogs_synced and su.action == 0x0c400201 and sj.action == 0x0c400201:
                    break
        else:
            while s.u_idx < 23980:
                u = s.u_idx
                if u in ov:
                    s._step_us(); s._step_jp(ov[u])
                else:
                    s.step_once()
                if s.dialogs_synced and su.action == 0x0c400201 and sj.action == 0x0c400201:
                    break
        if s.dialogs_synced and su.action == 0x0c400201 and sj.action == 0x0c400201:
            dp = math.dist(sj.pos, t_pos)
            dfv = abs(sj.fvel - t_fv)
            dcam = abs(jc.angle_diff_u16(sj.lakitu_yaw, t_cam))
            hits.append((dp + 2.0 * dfv, dp, sj.fvel, dcam, s.u_idx, len(s.jp_pads), tuple(round(x,1) for x in sj.pos), label))

    hits.sort(key=lambda x: x[0])
    print(f"Found {len(hits)}/{len(cands)} clean countdown exits. Top 12:")
    for sc, dp, jfv, dcam, uidx, jlen, jpos, label in hits[:12]:
        print(f"  sc={sc:6.2f} dp={dp:5.2f} fv={jfv:5.2f} dcam={dcam:4d} u={uidx} j={jlen} pos={jpos} | {label}")


if __name__ == "__main__":
    main()
