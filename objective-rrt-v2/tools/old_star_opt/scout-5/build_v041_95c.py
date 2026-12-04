#!/usr/bin/env python3
"""Collect the 2 static y=0 floor coins (4663,0,6158) & (3995,0,6272) from v041_93c_8rc_seed.m64 -> 95c + 8/8rc!"""
import ctypes, math, os, struct, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def get_cam_yaw(s):
    # gCamera pointer at C.JP["gCamera"] -> Camera->yaw at +0x24? Actually MarioState->area->camera->yaw or read gLakituState.yaw!
    # Simpler: measure movement direction from 2 frames of (0, 127) stick!
    return None


def main():
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, pads = C.load_m64(os.path.join(OUT_TOOLS, "v041_93c_8rc_seed.m64"))
    g = gen.create_game()
    s = C.FastState(g, C.JP)
    out = list(pads)
    for p in pads:
        g.step_game(p)
    # Wait until Mario lands & finishes ground pound recovery (~40f)
    for _ in range(45):
        g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
        if s.action == C.ACT_IDLE:
            break
    print(f"Landed @ {len(out)}f: c={s.coins} rc={s.red_coins} act=0x{s.action:x} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)

    # Read gLakituState.yaw (struct LakituState: curFocus[3], curPos[3], goalFocus[3], goalPos[3], ... yaw at +0x80? Let's just use closed-loop heading!)
    # Even simpler: calibrate stick angle from 4 frames of stick_y=127!
    def steer_toward(targets, max_f=300):
        # Measure cam_yaw dynamically: in SM64, Mario's intendedYaw = atan2(-stick_y, stick_x) + cam_yaw
        # Let's read gCamera pointer -> Camera.yaw (s16 at offset 0x24) or estimate from Mario velocity!
        # Let's probe 3 frames of (0, 100) to learn heading of stick=(0,100)
        p0 = s.pos
        for _ in range(6):
            p = GamePad(0, 0, 100); g.step_game(p); out.append(p)
        p1 = s.pos
        # heading of (sx=0, sy=100) is atan2(dx, dz) -> that equals cam_yaw + pi!
        fwd_yaw = math.atan2(p1[0] - p0[0], p1[2] - p0[2])
        cam_yaw = fwd_yaw - math.pi

        ti = 0
        for f in range(max_f):
            if ti >= len(targets):
                break
            tx, tz = targets[ti]
            dx, dz = tx - s.pos[0], tz - s.pos[2]
            d = math.hypot(dx, dz)
            if d < 90.0:
                print(f"  Reached target {ti} ({tx:.0f},{tz:.0f}) @ {len(out)}f: c={s.coins} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)
                ti += 1
                continue
            # Also update cam_yaw smoothly from actual velocity when walking straight
            want_yaw = math.atan2(dx, dz)
            # stick=(sx, sy) with sy=+100 gives fwd_yaw; sx=+100 gives fwd_yaw - pi/2 (right)
            # Let delta = want_yaw - fwd_yaw: sy = 127*cos(delta), sx = -127*sin(delta)
            delta = want_yaw - fwd_yaw
            sx = int(max(-127, min(127, round(-127 * math.sin(delta)))))
            sy = int(max(-127, min(127, round(127 * math.cos(delta)))))
            prev_p = s.pos
            p = GamePad(0, sx, sy)
            g.step_game(p); out.append(p)
            vx, vz = s.pos[0] - prev_p[0], s.pos[2] - prev_p[2]
            if math.hypot(vx, vz) > 15.0:
                actual_yaw = math.atan2(vx, vz)
                # actual_yaw ≈ fwd_yaw + atan2(-sx, sy) -> fwd_yaw ≈ actual_yaw - atan2(-sx, sy)
                est_fwd = actual_yaw - math.atan2(-sx, sy)
                # low-pass wrap
                err = math.atan2(math.sin(est_fwd - fwd_yaw), math.cos(est_fwd - fwd_yaw))
                fwd_yaw += 0.3 * err

    steer_toward([(4663.0, 6158.0), (3995.0, 6272.0)], max_f=260)
    print(f"End @ {len(out)}f: c={s.coins} rc={s.red_coins} st={s.stars} pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)
    if s.coins >= 95:
        out_path = os.path.join(OUT_TOOLS, "v041_95c_8rc_seed.m64")
        C.save_m64(out_path, hdr, out)
        print(f"SAVED {out_path} ({len(out)}f, c={s.coins}, rc={s.red_coins})!", flush=True)


if __name__ == "__main__":
    main()
