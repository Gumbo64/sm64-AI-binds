#!/usr/bin/env python3
"""Walk Mario from v041_93c_8rc_seed.m64 (77867f, 93c, 8/8rc) out the elevator door (3818, 205, 760) -> z < 500!"""
import math, os, sys

OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def main():
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr, pads = C.load_m64(os.path.join(OUT_TOOLS, "v041_93c_8rc_seed.m64"))
    g = gen.create_game()
    s = C.FastState(g, C.JP)
    out = list(pads)
    for p in pads:
        g.step_game(p)
    for _ in range(45):
        g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
        if s.action == C.ACT_IDLE:
            break

    # Calibrate stick forward yaw
    p0 = s.pos
    for _ in range(6):
        p = GamePad(0, 0, 100); g.step_game(p); out.append(p)
    p1 = s.pos
    fwd_yaw = math.atan2(p1[0] - p0[0], p1[2] - p0[2])

    # Walk to door front (3820, 205, 1100) then through door (3820, 205, 650), jumping onto y=205 ledge & opening door!
    # Wait: elevator room door is at (3818, 205, 760) — let's check exact door coords from rel=1332!
    # At rel=1332: Mario pulled door at (3818, 205, 760) going +Z into (3900, 205, 765), then walked +Z to (3838, 330, 3571)!
    # Wait: the corridor from the door runs along x~3850, z=760..2800 at y=205!
    # Let's check waypoints: (4600, 0, 3000) -> (3850, 205, 2500) -> (3850, 205, 1200) -> (3818, 205, 760) -> (3600, 205, 500)!
    waypoints = [(4800.0, 3200.0), (3900.0, 2400.0), (3820.0, 1200.0), (3818.0, 760.0), (3500.0, 450.0)]
    wi = 0
    for f in range(500):
        if s.pos[2] < 600.0 and s.action == C.ACT_IDLE or (s.pos[2] < 550.0 and not s.busy()):
            print(f"OUTSIDE DOOR @ {len(out)}f: pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) c={s.coins} rc={s.red_coins} act=0x{s.action:x}", flush=True)
            break
        tx, tz = waypoints[min(wi, len(waypoints) - 1)]
        dx, dz = tx - s.pos[0], tz - s.pos[2]
        d = math.hypot(dx, dz)
        if d < 180.0 and wi < len(waypoints) - 1:
            print(f"  WP {wi} reached @ {len(out)}f: pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f})", flush=True)
            wi += 1
            tx, tz = waypoints[wi]
            dx, dz = tx - s.pos[0], tz - s.pos[2]
        want_yaw = math.atan2(dx, dz)
        delta = want_yaw - fwd_yaw
        sx = int(max(-127, min(127, round(-127 * math.sin(delta)))))
        sy = int(max(-127, min(127, round(127 * math.cos(delta)))))
        # Jump periodically if y < 180 and z < 3500 to hop up onto the y=205 ledge, or when near door
        btn = C.A_BTN if (s.pos[1] < 180 and s.pos[2] < 3600 and f % 25 < 4) else 0
        prev_p = s.pos
        p = GamePad(btn, sx, sy)
        g.step_game(p); out.append(p)
        vx, vz = s.pos[0] - prev_p[0], s.pos[2] - prev_p[2]
        if math.hypot(vx, vz) > 15.0 and not s.busy():
            est_fwd = math.atan2(vx, vz) - math.atan2(-sx, sy)
            err = math.atan2(math.sin(est_fwd - fwd_yaw), math.cos(est_fwd - fwd_yaw))
            fwd_yaw += 0.3 * err

    print(f"Final @ {len(out)}f: pos=({s.pos[0]:.1f},{s.pos[1]:.1f},{s.pos[2]:.1f}) c={s.coins} rc={s.red_coins} act=0x{s.action:x}", flush=True)
    if s.pos[2] < 650.0:
        out_path = os.path.join(OUT_TOOLS, "v041_outside_door_93c.m64")
        C.save_m64(out_path, hdr, out)
        print(f"SAVED {out_path} ({len(out)}f)!", flush=True)


if __name__ == "__main__":
    main()
