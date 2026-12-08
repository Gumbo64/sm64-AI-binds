#!/usr/bin/env python3
"""Search fastest Throw #1 from v018_post_dlg17_prefix.m64 (jp=23467) landing KBB near west rim (x~1312..1324)."""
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
            )
    return None

def yaw_to_stick(target_yaw, cam_yaw, mag=127):
    # SM64: intendedYaw = atan2s(-stickY, stickX) + cam_yaw
    # So rel = target_yaw - cam_yaw -> stickX = mag * sin(rel), stickY = -mag * cos(rel)
    rel = ((target_yaw - cam_yaw + 32768) % 65536) - 32768
    rad = rel * math.pi / 32768.0
    sx = int(round(mag * math.sin(rad)))
    sy = int(round(-mag * math.cos(rad)))
    sx = max(-128, min(127, sx))
    sy = max(-128, min(127, sy))
    return sx, sy

def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    jp_hdr, pre_pads = C.load_m64(PREFIX_M64)
    g0 = jp_gen.create_game()
    for p in pre_pads:
        g0.step_game(p)
    snap0 = C.dump_mutable(jp_gen, g0)

    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]

    results = []
    n_grabs = 0
    n_throws = 0
    sample_lands = []
    g = jp_gen.create_game()
    st = C.FastState(g, C.JP)
    for yaw1 in range(-22000, -12000, 1000):
        for n1 in range(1, 8):
            for yaw2 in range(-9000, -1000, 500):
                for n2 in range(1, 9):
                    C.restore_mutable(jp_gen, g, snap0)
                    st.refresh_base()
                    pads = []
                    grabbed_f = None
                    for _ in range(n1):
                        sx, sy = yaw_to_stick(yaw1, st.lakitu_yaw)
                        p = GamePad(0, sx, sy)
                        g.step_game(p); pads.append(p)
                    for _ in range(n2):
                        sx, sy = yaw_to_stick(yaw2, st.lakitu_yaw)
                        p = GamePad(0, sx, sy)
                        g.step_game(p); pads.append(p)
                    # Press B with zero stick to punch-grab KBB
                    for k in range(6):
                        p = GamePad(0x4000 if k == 0 else 0, 0, 0)
                        g.step_game(p); pads.append(p)
                        if st.action == 0x00000383:
                            grabbed_f = len(pads)
                            break
                        if st.action not in (0x04000440, 0x00800457, 0x0c400201):
                            break
                    if grabbed_f is not None:
                        n_grabs += 1
                        throw_yaw = st.yaw
                        ok = False
                        for _ in range(60):
                            p = GamePad(0, 0, 0)
                            if st.action == 0x08000208:
                                p = GamePad(0x4000, 0, 0)
                            g.step_game(p); pads.append(p)
                            kb = get_kbb(st, pool, kbb_jp)
                            if kb and kb[0] == 4:
                                ok = True
                                break
                        if ok:
                            n_throws += 1
                            for _ in range(40):
                                p = GamePad(0, 0, 0)
                                g.step_game(p); pads.append(p)
                                kb = get_kbb(st, pool, kbb_jp)
                                if kb and kb[0] == 6:
                                    kx, ky, kz = kb[2], kb[3], kb[4]
                                    if len(sample_lands) < 10:
                                        sample_lands.append((len(pads), grabbed_f, round(kx,1), round(ky,1), round(kz,1), throw_yaw))
                                    if abs(ky - 4293.0) < 5.0 and 1300.0 <= kx <= 1345.0:
                                        results.append((len(pads), grabbed_f, round(kx, 2), round(kz, 2), throw_yaw, yaw1, n1, yaw2, n2))
                                    break
    results.sort()
    print(f"n_grabs={n_grabs} n_throws={n_throws} sample_lands={sample_lands[:5]}")
    print(f"Found {len(results)} clean west-rim Throw #1 landings! Top 15:")
    for r in results[:15]:
        # US Throw #1 lands at u=22881 -> 22881 - 22793 = 88 frames after post-DIALOG_017!
        land_f, grab_f, kx, kz, ty, y1, n1, y2, n2 = r
        print(f"  land_rel={land_f:3d} (vs US 88 -> {land_f-88:+d}f, total_jp_delta={land_f-88-21:+d}f) grab_rel={grab_f:2d} KBB=({kx:6.2f},{kz:7.2f}) yaw={ty:6d} params=({y1},{n1},{y2},{n2})")

if __name__ == "__main__":
    main()
