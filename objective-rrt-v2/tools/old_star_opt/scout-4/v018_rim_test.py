#!/usr/bin/env python3
"""Walk to (1380, kz-138), then west to x~1298.15, turn +z, and test earliest 1-frame rim-drop Throw #2!"""
import math
import os
import re
import sys

OBRRT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(OBRRT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

PREFIX_M64 = os.path.join(OBRRT, "tools/old_star_opt/scout-4/v018_post_dlg17_prefix.m64")

def get_kbb(st, pool, kbb_bhv):
    for i in range(240):
        b = pool + i * 0x260
        if C.read_i16(st.base, b + 0x74) and C.read_u32(st.base, b + 0x20C) == kbb_bhv:
            return (
                C.read_i32(st.base, b + 332),
                C.read_i32(st.base, b + 340),
                C.read_f32(st.base, b + 0xA0),
                C.read_f32(st.base, b + 0xA4),
                C.read_f32(st.base, b + 0xA8),
                C.read_i16(st.base, b + 0xD4),
                C.read_u32(st.base, b + 0x130),
            )
    return None

def yaw_to_stick(target_yaw, cam_yaw, mag=127):
    rel = ((target_yaw - cam_yaw + 32768) % 65536) - 32768
    rad = rel * math.pi / 32768.0
    sx = max(-128, min(127, int(round(mag * math.sin(rad)))))
    sy = max(-128, min(127, int(round(-mag * math.cos(rad)))))
    return sx, sy

def steer_to_point(st, tx, tz, max_mag=127, slow_dist=35.0):
    dx = tx - st.pos[0]
    dz = tz - st.pos[2]
    d = math.hypot(dx, dz)
    if d < 0.05:
        return GamePad(0, 0, 0)
    ty = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
    mag = max_mag if d > slow_dist else max(10, int(round(max_mag * d / slow_dist)))
    sx, sy = yaw_to_stick(ty, st.lakitu_yaw, mag)
    return GamePad(0, sx, sy)

def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    _, pre_pads = C.load_m64(PREFIX_M64)
    g = jp_gen.create_game()
    for p in pre_pads:
        g.step_game(p)
    st = C.FastState(g, C.JP)
    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]

    # Throw #1: params=(-20000, 1, -4500, 7)
    pads = []
    for _ in range(1):
        sx, sy = yaw_to_stick(-20000, st.lakitu_yaw)
        p = GamePad(0, sx, sy); g.step_game(p); pads.append(p)
    for _ in range(7):
        sx, sy = yaw_to_stick(-4500, st.lakitu_yaw)
        p = GamePad(0, sx, sy); g.step_game(p); pads.append(p)
    for k in range(6):
        p = GamePad(0x4000 if k == 0 else 0, 0, 0)
        g.step_game(p); pads.append(p)
        if st.action == 0x00000383:
            break
    while True:
        p = GamePad(0x4000, 0, 0) if st.action == 0x08000208 else GamePad(0, 0, 0)
        g.step_game(p); pads.append(p)
        kb = get_kbb(st, pool, kbb_jp)
        if kb and kb[0] == 4:
            break
    while st.action == 0x80000589:
        p = GamePad(0, 0, 0); g.step_game(p); pads.append(p)

    # KBB lands at rel=88 at (1318.12, 4293.0, -5272.78).
    # Mario starts at (1546.6, -5664.1) at rel=77.
    # Jump at rel=82 toward (1400, -5450) (safely east of west rim x=1298 and north of KBB z=-5272!),
    # land on summit, walk to (1304, -5418), stop, creep west to x~1298.16!
    stage = 0
    snap_ready = None
    ready_rel = None
    for f in range(85):
        kb = get_kbb(st, pool, kbb_jp)
        rel = len(pads)
        if rel == 82:
            sx, sy = yaw_to_stick(-4000, st.lakitu_yaw, 90)
            p = GamePad(0x8000, sx, sy)
        elif stage == 0:
            p = steer_to_point(st, 1380.0, -5430.0, max_mag=90, slow_dist=40.0)
            if math.hypot(st.pos[0] - 1380.0, st.pos[2] - (-5430.0)) < 25.0 and st.pos[1] < 4294.0:
                stage = 1
        elif stage == 1:
            if st.pos[0] < 1315.0 and st.fvel > 4.0:
                p = GamePad(0, 0, 0)
            else:
                p = steer_to_point(st, 1303.0, -5415.0, max_mag=60, slow_dist=35.0)
            if st.pos[0] < 1306.0 and st.pos[2] > -5425.0 and st.fvel < 2.5:
                stage = 2
        elif stage == 2:
            # Creep west gently until x <= 1298.18
            if st.pos[0] > 1298.18:
                mag = 18 if st.pos[0] > 1299.5 else (10 if st.pos[0] > 1298.6 else 7)
                sx, sy = yaw_to_stick(-16384, st.lakitu_yaw, mag)
                p = GamePad(0, sx, sy)
            else:
                stage = 3
                p = GamePad(0, 0, 0)
        else:
            p = GamePad(0, 0, 0)
            if st.action == 0x0c400201 and snap_ready is None and kb[0] == 6 and kb[1] >= 48:
                snap_ready = C.dump_mutable(jp_gen, g)
                ready_rel = len(pads)
                print(f"READY at rel={ready_rel}: M=({st.pos[0]:.3f},{st.pos[1]:.1f},{st.pos[2]:.2f}) y={st.yaw} act={st.action:#x} KBB=(a={kb[0]} t={kb[1]} ({kb[2]:.1f},{kb[4]:.1f}) it={kb[6]:#x})")
                break
        g.step_game(p); pads.append(p)
        if f % 8 == 0 or stage >= 2 or st.pos[1] < 4292.9:
            print(f"  rel={len(pads):3d} stg={stage} M=({st.pos[0]:7.3f},{st.pos[1]:6.1f},{st.pos[2]:8.2f}) fv={st.fvel:4.1f} y={st.yaw:6d} act={st.action:#010x} KBB=(a={kb[0]} t={kb[1]:2d} it={kb[6]:#x})")

    if snap_ready is None:
        return

    # First print KBB a=6 -> a=2 transition while standing still!
    C.restore_mutable(jp_gen, g, snap_ready)
    st.refresh_base()
    print("\n=== KBB a=6 -> a=2 TRANSITION WHILE STANDING AT RIM ===")
    for w in range(25):
        g.step_game(GamePad(0, 0, 0))
        kb = get_kbb(st, pool, kbb_jp)
        print(f"  rel={ready_rel+w+1:3d} KBB=(a={kb[0]} t={kb[1]:2d} ({kb[2]:.1f},{kb[4]:.1f}) y={kb[5]:6d} it={kb[6]:#x})")
        if kb[0] == 2 and kb[1] >= 5:
            break

    # Now test: wait w frames, then face yaw=+20 (walk +z), press B to punch into KBB, and check if 1-frame rim-drop triggers!
    print("\n=== TESTING EARLIEST 1-FRAME RIM-DROP THROW #2 ===")
    for wait_f in range(0, 22):
        for walk_f in range(1, 10):
            for walk_mag in (32, 48, 64, 96, 127):
                C.restore_mutable(jp_gen, g, snap_ready)
                st.refresh_base()
                for _ in range(wait_f):
                    g.step_game(GamePad(0, 0, 0))
                # Walk +z (yaw=20)
                for _ in range(walk_f):
                    sx, sy = yaw_to_stick(20, st.lakitu_yaw, walk_mag)
                    g.step_game(GamePad(0, sx, sy))
                # Punch (B, stick=0) for up to 7 frames
                grab_t = None
                for k in range(7):
                    g.step_game(GamePad(0x4000, 0, 0))
                    if st.action == 0x00000383:
                        kb = get_kbb(st, pool, kbb_jp)
                        grab_t = (ready_rel + wait_f + walk_f + k + 1, kb[0], kb[1], round(st.pos[0],3), round(st.pos[2],2))
                        break
                if grab_t is not None:
                    # Step 1 frame (ast=0 -> ast=1, KBB a=1)
                    g.step_game(GamePad(0, 0, 0))
                    x1 = st.pos[0]
                    kb1 = get_kbb(st, pool, kbb_jp)
                    # Step 1 frame with B + stick down/inward to catch dive slide if FREEFALL drops KBB!
                    sx, sy = yaw_to_stick(20, st.lakitu_yaw, 127)
                    g.step_game(GamePad(0x4000, sx, sy))
                    kb2 = get_kbb(st, pool, kbb_jp)
                    if kb2 and kb2[0] == 4:
                        print(f"  *** 1-FRAME RIM-DROP! rel_throw={grab_t[0]+2} (US Throw #2 = 22952-22793=159 -> diff={grab_t[0]+2-159:+d}f!!) "
                              f"grab={grab_t} x1={x1:.3f} M_after=({st.pos[0]:.2f},{st.pos[1]:.1f},{st.pos[2]:.1f}) act={st.action:#x} "
                              f"params=(wait={wait_f}, walk={walk_f}, mag={walk_mag})")
                        # Check where KBB lands!
                        for _ in range(30):
                            g.step_game(GamePad(0, 0, 0))
                            kbl = get_kbb(st, pool, kbb_jp)
                            if kbl and kbl[0] == 6:
                                print(f"      KBB LANDED at ({kbl[2]:.2f}, {kbl[3]:.1f}, {kbl[4]:.2f}) y={kbl[5]}")
                                break
                        return

if __name__ == "__main__":
    main()
