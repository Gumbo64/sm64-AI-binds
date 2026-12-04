#!/usr/bin/env python3
"""Complete V096 RR:S4 Lower Donut-Ramp -> Edge-Cancel MegaDive -> Pivot Beam -> Rollout -> Jump-Dive -> Star 4 -> L6A2 on baserom.jp.z64!"""
import sys, math
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

WORK = f"{BASE}/runs/old_star_opt/scout-2/jp_exclusive_saves/v096_ramp_work"

def steer(s, btn, tx, tz, mag=127):
    dx = tx - s.pos[0]; dz = tz - s.pos[2]
    cam_rad = s.lakitu_yaw * (math.pi / 32768.0)
    rel = math.atan2(dx, dz) - cam_rad
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    return GamePad(btn, max(-128, min(127, sx)), max(-128, min(127, sy)))

def sty(s, btn, ang, mag=127):
    rel = ang - s.lakitu_yaw * (math.pi / 32768.0)
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    return GamePad(btn, max(-128, min(127, sx)), max(-128, min(127, sy)))

def main():
    hdr, pads = C.load_m64(f"{WORK}/v096_on_top_seed.m64")
    gen = SM64GameGenerator.from_file(C.JP_ROM)
    g = gen.create_game(); s = C.FastState(g, C.JP)
    for p in pads: g.step_game(p)
    start_stars = s.stars

    # Smooth arc to (-1547, -1116, 4645) facing DUE WEST at fv=31.3!
    for k in range(18):
        p = steer(s, 0, -1280.0, 4870.0, 127)
        g.step_game(p); pads.append(p)
        if s.pos[2] < 4930: break
    for k in range(10):
        ang = math.pi + (k + 1) * (0.5 * math.pi / 10.0)
        p = sty(s, 0, ang, 127); g.step_game(p); pads.append(p)
    for k in range(5):
        p = sty(s, 0, -0.5 * math.pi, 127); g.step_game(p); pads.append(p)
    st0 = gen.copy(g)

    # Edge-cancel Dive -> Mega-Dive onto Pivot Beam (-3502, -722, 4610)!
    dp_beam = []
    for _ in range(4):
        p = sty(s, 0, -0.5 * math.pi, 127); g.step_game(p); dp_beam.append(p)
    ang = -0.5 * math.pi + math.radians(-15.0)
    p = sty(s, 0x4000, ang, 127); g.step_game(p); dp_beam.append(p)
    for i in range(22):
        p = sty(s, 0, -0.5 * math.pi + math.radians(15.0), 127) if s.action == 0x0100088c else sty(s, 0, ang, 127)
        g.step_game(p); dp_beam.append(p)
        if s.action == 0x04000471 and s.fvel > 35.0: break
    for k in range(36):
        p = steer(s, 0xC000 if k < 20 else 0, -3557.0, 4700.0, 127)
        g.step_game(p); dp_beam.append(p)
        if k > 10 and (s.action & 0x800) == 0: break
    r_beam = len(pads) + len(dp_beam) - 143102
    print(f"BEAM HIT r={r_beam}: pos={tuple(round(v,1) for v in s.pos)} act=0x{s.action:08x} fv={s.fvel:.1f}")
    st_b = gen.copy(g)

    best_star = None
    for sw in (0, 1, 2):
        for d1 in (4, 8, 12, 16, 20, 22):
            for d2 in (26, 30, 33, 35, 38):
                gen.copy_to(st_b, g); s.refresh_base()
                dp2 = []
                for _ in range(sw):
                    p = sty(s, 0, -0.5 * math.pi + math.radians(d1), 127); g.step_game(p); dp2.append(p)
                p = sty(s, 0x8000, -0.5 * math.pi + math.radians(d1), 127); g.step_game(p); dp2.append(p)
                for k in range(30):
                    d = d1 if k < 10 else d2
                    p = sty(s, 0x8000 if k < 22 else 0, -0.5 * math.pi + math.radians(d), 127)
                    g.step_game(p); dp2.append(p)
                    if k > 8 and (s.action & 0x800) == 0 and s.pos[0] < -4625 and s.pos[1] > -1150:
                        r_far = len(pads) + len(dp_beam) + len(dp2) - 143102
                        st_far = gen.copy(g)
                        for fw in (1, 2, 3):
                            for tz_s in (4950.0, 5000.0, 5050.0, 5120.0):
                                gen.copy_to(st_far, g); s.refresh_base()
                                dp3 = []
                                for _ in range(fw):
                                    p = steer(s, 0, -5850.0, tz_s, 127); g.step_game(p); dp3.append(p)
                                for kk in range(28):
                                    p = steer(s, 0xC000 if kk < 22 else 0, -5850.0, tz_s, 127); g.step_game(p); dp3.append(p)
                                    if s.stars > start_stars:
                                        r_star = len(pads) + len(dp_beam) + len(dp2) + len(dp3) - 143102
                                        if best_star is None or r_star < best_star[0]:
                                            best_star = (r_star, r_far, sw, d1, d2, fw, tz_s, dp_beam + dp2 + dp3)
                                            print(f"  *** STAR 4 GRABBED (MIDAIR!) AT r={r_star}!! (far={r_far}, sw={sw} d=({d1},{d2}) fw={fw} tz={tz_s:.0f} -> SAVED {568-r_star}f vs scout-4!!) ***")
                                        break
                                # If dive landed cleanly past flame jet without burn -> walk under (-5850, 4950) & FULL-HOLD Backflip into Star 4!
                                if s.stars == start_stars and s.action != 0x010208b4 and s.pos[0] < -5400 and s.pos[1] > -1150:
                                    # Wait until on ground & not dive-sliding
                                    for _ in range(25):
                                        if s.action == 0x00880456: p = steer(s, 0x8000, -5850.0, 4950.0, 127)
                                        else: p = steer(s, 0, -5850.0, 4950.0, 127)
                                        g.step_game(p); dp3.append(p)
                                        if (s.action & 0x800) == 0 and math.hypot(s.pos[0]+5850, s.pos[2]-4950) < 90: break
                                    # Stop + Crouch (Z for 6f) + FULL-HOLD Backflip (0xA000 for 22f!)
                                    for _ in range(6): p = GamePad(0x2000, 0, 0); g.step_game(p); dp3.append(p)
                                    for kk2 in range(25):
                                        p = GamePad(0xA000 if kk2 < 22 else 0, 0, 0)
                                        g.step_game(p); dp3.append(p)
                                        if s.stars > start_stars:
                                            r_star = len(pads) + len(dp_beam) + len(dp2) + len(dp3) - 143102
                                            if best_star is None or r_star < best_star[0]:
                                                best_star = (r_star, r_far, sw, d1, d2, fw, tz_s, dp_beam + dp2 + dp3)
                                                print(f"  *** STAR 4 GRABBED (BF!) AT r={r_star}!! (far={r_far}, sw={sw} d=({d1},{d2}) fw={fw} -> SAVED {568-r_star}f vs scout-4!!) ***")
                                            break
                        break

    if best_star:
        r_star, r_far, sw, d1, d2, fw, tz_s, tail = best_star
        gen.copy_to(st0, g); s.refresh_base()
        for p in tail: g.step_game(p)
        dp4 = []
        for ex in range(160):
            p = GamePad(0x8000 if (ex % 2 == 0) else 0, 0, 0)
            g.step_game(p); dp4.append(p)
            if s.level == 6 and s.area == 2:
                full = pads + tail + dp4
                out_p = f"{WORK}/v096_donut_ramp_proto.m64"
                C.save_m64(out_p, hdr, full)
                print(f"\n============================================================")
                print(f"*** FULL PROTOTYPE SAVED: {out_p} ***")
                print(f"  Total len = {len(full)}f | V096 visit = {len(full)-142786}f (vs scout-4 1,004f -> SAVED {1004-(len(full)-142786)}f!!)")
                print(f"  L15A1     = {len(full)-143102}f (vs scout-4 688f -> SAVED {688-(len(full)-143102)}f!!)")
                print(f"  r_star    = {r_star} (vs scout-4 568 -> SAVED {568-r_star}f BEFORE SPEEDUP!!)")
                print(f"  exit      = L{s.level}A{s.area} stars={s.stars} rng=0x{s.rng:04x}")
                print(f"============================================================")
                return

if __name__ == "__main__":
    main()
