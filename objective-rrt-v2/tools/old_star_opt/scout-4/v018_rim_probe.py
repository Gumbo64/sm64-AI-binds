#!/usr/bin/env python3
"""1) Find fastest Throw #1 landing KBB near x~1312..1322.
2) Probe walking onto the west rim x~1298.1 and earliest KBB a=2 grabbable frame for 1f rim-drop Throw #2."""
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
                C.read_i32(st.base, b + 332),     # oAction
                C.read_i32(st.base, b + 340),     # oTimer
                C.read_f32(st.base, b + 0xA0),
                C.read_f32(st.base, b + 0xA4),
                C.read_f32(st.base, b + 0xA8),
                C.read_i16(st.base, b + 0xD4),
                C.read_u32(st.base, b + 0x130),   # oInteractType
            )
    return None

def yaw_to_stick(target_yaw, cam_yaw, mag=127):
    rel = ((target_yaw - cam_yaw + 32768) % 65536) - 32768
    rad = rel * math.pi / 32768.0
    sx = max(-128, min(127, int(round(mag * math.sin(rad)))))
    sy = max(-128, min(127, int(round(-mag * math.cos(rad)))))
    return sx, sy

def steer_to_point(st, tx, tz, max_mag=127, slow_dist=40.0):
    dx = tx - st.pos[0]
    dz = tz - st.pos[2]
    d = math.hypot(dx, dz)
    if d < 0.2:
        return GamePad(0, 0, 0)
    ty = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
    mag = max_mag if d > slow_dist else max(18, int(round(max_mag * d / slow_dist)))
    sx, sy = yaw_to_stick(ty, st.lakitu_yaw, mag)
    return GamePad(0, sx, sy)

def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    jp_hdr, pre_pads = C.load_m64(PREFIX_M64)
    g = jp_gen.create_game()
    for p in pre_pads:
        g.step_game(p)
    snap0 = C.dump_mutable(jp_gen, g)
    st = C.FastState(g, C.JP)

    txt_jp = open(os.path.join(OBRRT, "core/src/layout/jp.rs")).read()
    kbb_jp = int(re.search(r'(0x[0-9a-fA-F_]+)\s*,\s*"bhvKingBobomb"', txt_jp).group(1).replace("_", ""), 16)
    pool = C.JP["gObjectPool"]

    # 1. Fine sweep for fastest Throw #1 landing KBB near x=1312..1324
    best = None
    best_pads_to_throw = None
    for yaw1 in range(-22000, -15000, 500):
        for n1 in range(1, 5):
            for yaw2 in range(-8000, -1500, 500):
                for n2 in range(3, 8):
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
                    for k in range(6):
                        p = GamePad(0x4000 if k == 0 else 0, 0, 0)
                        g.step_game(p); pads.append(p)
                        if st.action == 0x00000383:
                            grabbed_f = len(pads)
                            break
                        if st.action not in (0x04000440, 0x00800457, 0x0c400201):
                            break
                    if grabbed_f is None:
                        continue
                    # Finish pickup + throw
                    throw_f = None
                    for _ in range(60):
                        p = GamePad(0x4000, 0, 0) if st.action == 0x08000208 else GamePad(0, 0, 0)
                        g.step_game(p); pads.append(p)
                        kb = get_kbb(st, pool, kbb_jp)
                        if kb and kb[0] == 4:
                            throw_f = len(pads)
                            break
                    if throw_f is None:
                        continue
                    # Wait for KBB land (a==6)
                    for _ in range(40):
                        p = GamePad(0, 0, 0)
                        g.step_game(p); pads.append(p)
                        kb = get_kbb(st, pool, kbb_jp)
                        if kb and kb[0] == 6:
                            kx, ky, kz = kb[2], kb[3], kb[4]
                            if abs(ky - 4293.0) < 5.0 and 1308.0 <= kx <= 1326.0:
                                key = (len(pads), abs(kx - 1315.0))
                                if best is None or key < best[0]:
                                    best = (key, grabbed_f, throw_f, len(pads), kx, kz, st.yaw, yaw1, n1, yaw2, n2)
                                    best_pads_to_throw = list(pads[:throw_f])
                            break

    print("BEST THROW #1:", best)
    if best is None:
        return

    # 2. Replay best Throw #1 up to throw_f, then steer Mario to west rim north of KBB landing spot!
    _, grab_f, throw_f, land_f, kx_land, kz_land, _, yaw1, n1, yaw2, n2 = best
    C.restore_mutable(jp_gen, g, snap0)
    st.refresh_base()
    for p in best_pads_to_throw:
        g.step_game(p)
    # Wait until Mario exits ACT_THROWING (0x80000589)
    t_pads = list(best_pads_to_throw)
    while st.action == 0x80000589:
        p = GamePad(0, 0, 0)
        g.step_game(p); t_pads.append(p)
    print(f"Mario free after Throw #1 at rel={len(t_pads)}, pos={[round(x,1) for x in st.pos]}, KBB={get_kbb(st, pool, kbb_jp)[:5]}")

    # Walk straight toward (1299.0, kz_land - 142.0), then creep west to test exact rim X!
    for f in range(90):
        kb = get_kbb(st, pool, kbb_jp)
        dx = 1299.0 - st.pos[0]
        dz = (kz_land - 145.0) - st.pos[2]
        if math.hypot(dx, dz) > 15.0:
            p = steer_to_point(st, 1299.0, kz_land - 145.0, max_mag=127, slow_dist=35.0)
        elif st.pos[0] > 1298.18:
            # Creep west gently
            sx, sy = yaw_to_stick(-16384, st.lakitu_yaw, 24)
            p = GamePad(0, sx, sy)
        else:
            p = GamePad(0, 0, 0)
        g.step_game(p); t_pads.append(p)
        if f >= 50 and (f % 3 == 0 or (kb and kb[0] == 2 and kb[1] <= 3)):
            print(f"  rel={len(t_pads):3d} M=({st.pos[0]:7.3f},{st.pos[1]:6.1f},{st.pos[2]:8.2f}) fv={st.fvel:4.1f} y={st.yaw:6d} act={st.action:#010x} KBB=(a={kb[0]} t={kb[1]:2d} ({kb[2]:6.1f},{kb[4]:7.1f}) it={kb[6]:#x})")

if __name__ == "__main__":
    main()
