#!/usr/bin/env python3
"""V019 (BoB:100c+S2) Step 1:
1) Verify whether matching entry RNG + post-DIALOG_005 state replays ALL of V019 (23/23★, 100/100c, end_d=0.0)!
2) Search REAL legal JP inputs on u=23760..23803 (starting continuously from chain/v018.m64)
   to freeze JP in DIALOG_005 at exact US pos (-4191.83, 0, 5523.72), fv=50.65, yaw=26978, cam=-20492!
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
    t0 = time.time()
    us_hdr, us_pads = jc.load_m64(jc.US_M64)
    jp_hdr, v18_pads = jc.load_m64(f"{ROOT}/tools/jp_port/chain/v018.m64")

    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)

    g_us = us_gen.create_game()
    su = jc.FastState(g_us, jc.US)
    for f in range(23406):
        g_us.step_game(us_pads[f])

    g_jp = jp_gen.create_game()
    sj = jc.FastState(g_jp, jc.JP)
    for p in v18_pads:
        g_jp.step_game(p)

    # Run Lockstep to BoB spawn (u=23701) to check entry RNG effect
    sess0 = jc.LockstepSession(g_us, 23406, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    us_at_spawn = None
    jp_at_spawn = None
    while sess0.u_idx < 23760:
        sess0.step_once()
        if us_at_spawn is None and su.level == 9 and not su.act_select and su.play_mode == 0 and su.action not in (0, 0x1300):
            us_at_spawn = (sess0.u_idx, len(sess0.jp_pads), su.rng, sj.rng, su.gt, sj.gt, jc.dump_mutable(us_gen, g_us), jc.dump_mutable(jp_gen, g_jp))
            print(f"BoB Spawn at u={sess0.u_idx}, j_rel={len(sess0.jp_pads)}: pos_d={su.pos_dist(sj):.3f} u_rng={su.rng:#06x} j_rng={sj.rng:#06x}")

    us_23760 = jc.dump_mutable(us_gen, g_us)
    jp_23760 = jc.dump_mutable(jp_gen, g_jp)
    j_len_23760 = len(sess0.jp_pads)

    # First: test oracle with ENTRY RNG matched at BoB spawn (before objects init) -> wait, let's check at u=23695 (pre-spawn)!
    # Replay hub to just before level 9 loads
    g_us2 = us_gen.create_game(); su2 = jc.FastState(g_us2, jc.US)
    for f in range(23406): g_us2.step_game(us_pads[f])
    g_jp2 = jp_gen.create_game(); sj2 = jc.FastState(g_jp2, jc.JP)
    for p in v18_pads: g_jp2.step_game(p)
    s_pre = jc.LockstepSession(g_us2, 23406, g_jp2, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    synced_entry_rng = False
    while s_pre.u_idx < 23970:
        if not synced_entry_rng and su2.level == 9 and sj2.level == 9 and su2.act_select and sj2.act_select:
            # Match RNG right during Star Select before BoB area 1 loads!
            jc.write_bytes(g_jp2, jc.JP["gRandomSeed16"], struct.pack("<H", su2.rng))
        if not synced_entry_rng and su2.level == 9 and sj2.level == 9 and not su2.act_select and not sj2.act_select:
            jc.write_bytes(g_jp2, jc.JP["gRandomSeed16"], struct.pack("<H", su2.rng))
            synced_entry_rng = True
        s_pre.step_once()
    # Now sync Mario+Cam+RNG at u=23970 and run to 26175!
    for off, n in [(0x2c, 4), (0x3c, 12), (0x48, 12), (0x54, 12), (0x0c, 16)]:
        jc.write_bytes(g_jp2, jc.JP["gMarioStates"] + off, ctypes.string_at(su2.base + jc.US["gMarioStates"] + off, n))
    ub = ctypes.string_at(su2.base + jc.US["gLakituState"], 0x260)
    jb = ctypes.string_at(sj2.base + jc.JP["gLakituState"], 0x260)
    for off in range(0, len(ub), 4):
        uv = struct.unpack_from("<I", ub, off)[0]; jv = struct.unpack_from("<I", jb, off)[0]
        if uv != jv and not ((0x700000 <= uv <= 0xE00000) and (0x700000 <= jv <= 0xE00000)):
            jc.write_bytes(g_jp2, jc.JP["gLakituState"] + off, ub[off:off+4])
    ugcam = jc.read_u32(su2.base, jc.US["gCamera"]); jgcam = jc.read_u32(sj2.base, jc.JP["gCamera"])
    jc.write_bytes(g_jp2, jgcam, ctypes.string_at(su2.base + ugcam, 64))
    jc.write_bytes(g_jp2, jc.JP["sSelectionFlags"], ctypes.string_at(su2.base + jc.US["sSelectionFlags"], 2))
    jc.write_bytes(g_jp2, jc.JP["gCameraMovementFlags"], ctypes.string_at(su2.base + jc.US["gCameraMovementFlags"], 2))
    jc.write_bytes(g_jp2, jc.JP["sCSideButtonYaw"], ctypes.string_at(su2.base + jc.US["sCSideButtonYaw"], 2))
    jc.write_bytes(g_jp2, jc.JP["gRandomSeed16"], struct.pack("<H", su2.rng))

    # Also check what happens at Koopa finish dialog (DIALOG_007) — does it have another Family A?
    fd = None; fcd = None
    while s_pre.u_idx < 26175:
        s_pre.step_once()
        d = su2.pos_dist(sj2)
        if fd is None and d > 2.0:
            fd = (s_pre.u_idx, round(d,2), hex(su2.action), hex(sj2.action), su2.coins, sj2.coins, su2.stars, sj2.stars)
        if fcd is None and su2.coins != sj2.coins:
            fcd = (s_pre.u_idx, su2.coins, sj2.coins, round(d,2))
    print(f"\nORACLE (entry_rng + post_dlg sync, REAL GT): lv={sj2.level}.{sj2.area} stars={sj2.stars}/{su2.stars} coins={sj2.coins}/{su2.coins} end_d={su2.pos_dist(sj2):.2f} df={len(s_pre.jp_pads)-(26175-23406):+d} fd={fd} fcd={fcd} dlgs={s_pre.dialogs_synced}")

    # =========================================================================
    # Now inspect u=23760..23805 on US, and test REAL legal input tweaks!
    # =========================================================================
    # Target at u=23970: US pos=(-4191.83, 0, 5523.72), fv=50.65, yaw=26978, cam=-20492
    # Remember: u=23770..23781 is dive (0x188088a), u=23782..23799 is slide-kick/air (0x10008a6), u=23800 is land, u=23801 is 0x800457, u=23802 US enters 0x20001306!
    # What if on JP we slightly shorten the approach on u=23760..23799 so JP lands ~49.65u EARLIER?
    # Let's test: (a) shifting dive/jump earlier or later, (b) scaling stick on u=23760..23799,
    # (c) adding 1 neutral/brake frame at u=23760..23785!
    print("\n--- Searching REAL JP inputs on u=23760..23805 to hit US post-DIALOG_005 state! ---")
    # Capture US target at u=23970
    jc.restore_mutable(us_gen, g_us, us_23760); su.refresh_base()
    for u in range(23760, 23970):
        g_us.step_game(us_pads[u])
    target_pos = su.pos
    target_fv = su.fvel
    target_yaw = su.yaw
    target_cam = su.lakitu_yaw
    print(f"US target @23970: pos={tuple(round(x,2) for x in target_pos)} fv={target_fv:.2f} yaw={target_yaw} cam={target_cam}")

    # Quick sweep of single/multi-frame approach tweaks on u=23760..23802
    results = []
    # 1. Try dropping/inserting 1 frame or modifying stick scale on dive/jump
    for mode in ["scale_stick", "early_dive", "brake_before_dive", "slow_slidekick", "c_right_or_left"]:
        if mode == "scale_stick":
            for start_u in [23760, 23765, 23770, 23780, 23785, 23790]:
                for end_u in [23775, 23785, 23795, 23802]:
                    if end_u <= start_u: continue
                    for scale in [0.0, 0.3, 0.5, 0.7, 0.85, -0.5, -1.0]:
                        ov = {}
                        for u in range(start_u, end_u):
                            p = us_pads[u]
                            ov[u] = GamePad(p.button, int(round(p.stick_x * scale)), int(round(p.stick_y * scale)))
                        results.append((f"scale({start_u}..{end_u},{scale})", ov))
        elif mode == "early_dive":
            # Shift pads u=23769..23802 by -1 or +1 frame!
            for shift in [-2, -1, 1, 2]:
                ov = {}
                for u in range(23764, 23803):
                    src = u + shift
                    ov[u] = us_pads[src] if 23760 <= src < 23805 else jc.NEUTRAL_PAD
                results.append((f"shift({shift:+d})", ov))
        elif mode == "brake_before_dive":
            # Replace u=23760..23770 with neutral/opp stick of width w
            for u0 in range(23760, 23772):
                for w in [1, 2, 3]:
                    ov = {u0 + i: GamePad(0, 0, 0) for i in range(w)}
                    results.append((f"neut({u0},w={w})", ov))
                    ov2 = {u0 + i: GamePad(0, -us_pads[u0+i].stick_x, -us_pads[u0+i].stick_y) for i in range(w)}
                    results.append((f"opp({u0},w={w})", ov2))
        elif mode == "slow_slidekick":
            # Release B / press A / press Z on specific frames of 23778..23801
            for u0 in range(23778, 23802):
                p = us_pads[u0]
                results.append((f"noB({u0})", {u0: GamePad(p.button & ~jc.B_BTN, p.stick_x, p.stick_y)}))
                results.append((f"addA({u0})", {u0: GamePad(p.button | jc.A_BTN, p.stick_x, p.stick_y)}))
                results.append((f"addZ({u0})", {u0: GamePad(p.button | jc.Z_TRIG, p.stick_x, p.stick_y)}))

    scored = []
    for label, ov in results:
        jc.restore_mutable(us_gen, g_us, us_23760); su.refresh_base()
        jc.restore_mutable(jp_gen, g_jp, jp_23760); sj.refresh_base()
        s = jc.LockstepSession(g_us, 23760, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen)
        while s.u_idx < 23970:
            u = s.u_idx
            if u in ov:
                s._step_us()
                s._step_jp(ov[u])
            else:
                s.step_once()
        # Check if JP exited DIALOG_005 into IDLE cleanly
        if sj.action == 0x0c400201 and s.dialogs_synced:
            dp = math.dist(sj.pos, target_pos)
            dfv = abs(sj.fvel - target_fv)
            dyaw = abs(jc.angle_diff_u16(sj.yaw, target_yaw))
            dcam = abs(jc.angle_diff_u16(sj.lakitu_yaw, target_cam))
            score = dp + 3.0 * dfv + dcam * 0.01
            scored.append((score, dp, dfv, dyaw, dcam, sj.fvel, tuple(round(x,1) for x in sj.pos), label, ov))

    scored.sort(key=lambda x: x[0])
    print(f"Evaluated {len(results)} real approach candidates, {len(scored)} exited DIALOG_005 cleanly. Top 12:")
    for sc, dp, dfv, dyaw, dcam, jfv, jpos, label, ov in scored[:12]:
        print(f"  score={sc:6.2f} dp={dp:5.2f} fv={jfv:5.2f} (dfv={dfv:4.2f}) dyaw={dyaw:4d} dcam={dcam:4d} pos={jpos} | {label}")

    # Test top 5 candidates ALL THE WAY to u=26175 (with real RNG AND with entry RNG matched)!
    print("\n--- Testing top 5 real JP approach candidates through FULL V019 (u=26175) ---")
    for sc, dp, dfv, dyaw, dcam, jfv, jpos, label, ov in scored[:5]:
        for pd in [None, (0.6, 0.25, 35)]:
            jc.restore_mutable(us_gen, g_us, us_23760); su.refresh_base()
            jc.restore_mutable(jp_gen, g_jp, jp_23760); sj.refresh_base()
            s = jc.LockstepSession(g_us, 23760, g_jp, us_pads, jp_pads_out=[], jp_gen=jp_gen, pd_gain=pd)
            max_c = 0
            while s.u_idx < 26175:
                u = s.u_idx
                if u in ov:
                    s._step_us(); s._step_jp(ov[u])
                else:
                    s.step_once()
                if sj.coins > max_c: max_c = sj.coins
            print(f"  {label:28s} pd={str(pd):15s} -> stars={sj.stars}/23 max_c={max_c:3d} lv={sj.level}.{sj.area} end_d={su.pos_dist(sj):6.1f} df={len(s.jp_pads)-(26175-23760):+d}")

    print(f"\nElapsed: {time.time()-t0:.1f}s")


if __name__ == "__main__":
    main()
