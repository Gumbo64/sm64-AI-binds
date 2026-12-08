#!/usr/bin/env python3
"""Build fast clockwise CotMC:S1 seed from v040_post_dlg_seed.m64 (74702f = jlen 408)
using exact camera-relative steering + jump/dive through RC#4->#5->#6->#7->#8->Star->L6A3!"""
import math, os, sys
OBRRT_ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
OUT_TOOLS = os.path.join(OBRRT_ROOT, "tools/old_star_opt/scout-5")
OUT_RUNS = os.path.join(OBRRT_ROOT, "runs/old_star_opt/scout-5")
sys.path.insert(0, os.path.join(OBRRT_ROOT, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad


def stick_toward(sj, tx, tz, mag=127):
    px, py, pz = sj.pos
    dx = tx - px
    dz = tz - pz
    # In SM64: target yaw = atan2(dx, dz).
    # Stick (sx, sy) maps to world angle = cam_yaw + atan2(sx, -sy) (actually lakitu_yaw + 0x8000 + atan2(sx, -sy) or similar).
    # Let's compute exact SM64 stick from gCamera->yaw (at gCamera + 0x16? No, lakitu_yaw is gLakituState.yaw!).
    # Wait: in SM64 update_mario_inputs:
    #   intendedYaw = atan2s(-controller->stickY, controller->stickX) + m->area->camera->yaw
    # Note: atan2s(z, x) in SM64 is atan2(x, z) in radians * 32768 / pi!
    # So intendedYaw = cam_yaw + atan2(stickX, -stickY) * 32768 / pi!
    # Let's read camera->yaw directly from gCamera (struct Camera: yaw is at offset 0x00? No, let's check or use lakitu_yaw + pi!).
    cam_yaw = C.read_i16(sj.base, C.JP["gCamera"] + 0x16)  # verify below!
    # Actually let's use exact world-angle formula with verified camera yaw:
    world_rad = math.atan2(dx, dz)
    cam_rad = cam_yaw * math.pi / 32768.0
    rel = world_rad - cam_rad
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    sx = max(-127, min(127, sx))
    sy = max(-127, min(127, sy))
    return sx, sy


def find_cam_yaw_offset(jp_gen, seed_pads):
    """Verify exact offset of gCamera->yaw by testing 1 stick direction for 5 frames."""
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    for p in seed_pads: g.step_game(p)
    snap = C.dump_mutable(jp_gen, g)
    # Walk with stick=(0, 127) (straight UP on stick -> atan2s(-127, 0) = -32768 = pi)
    p0 = s.pos
    for _ in range(8):
        g.step_game(GamePad(0, 0, 127))
    p1 = s.pos
    move_rad = math.atan2(p1[0] - p0[0], p1[2] - p0[2])
    # Since stick=(0,127) -> atan2(0, -127) = pi, cam_rad = move_rad - pi!
    expected_cam_yaw = int(round((move_rad - math.pi) * 32768.0 / math.pi))
    # Wrap to i16
    expected_cam_yaw = ((expected_cam_yaw + 32768) % 65536) - 32768
    C.restore_mutable(jp_gen, g, snap); s.refresh_base()
    # Check lakitu_yaw and gCamera offsets
    ly = s.lakitu_yaw
    best_off = None; best_err = 99999
    for off in range(0, 64, 2):
        v = C.read_i16(s.base, C.JP["gCamera"] + off)
        err = abs(((v - expected_cam_yaw + 32768) % 65536) - 32768)
        if err < best_err:
            best_err = err; best_off = off; best_v = v
    print(f"CALIBRATE: move_rad={move_rad:.3f} expected_cam_yaw={expected_cam_yaw} lakitu_yaw={ly} best_gCamera_off=0x{best_off:x} (val={best_v}, err={best_err})", flush=True)
    return best_off


def main():
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    hdr39, pads39 = C.load_m64(os.path.join(OBRRT_ROOT, "tools/jp_port/chain/v039.m64"))
    _, seed_pads = C.load_m64(os.path.join(OUT_TOOLS, "v040_post_dlg_seed.m64"))
    cam_off = find_cam_yaw_offset(jp_gen, seed_pads)

    def steer_pad(sj, tx, tz, btn=0, mag=127):
        px, py, pz = sj.pos
        world_rad = math.atan2(tx - px, tz - pz)
        cam_yaw = sj.lakitu_yaw
        rel = world_rad - (cam_yaw * math.pi / 32768.0)
        sx = max(-127, min(127, int(round(mag * math.sin(rel)))))
        sy = max(-127, min(127, int(round(-mag * math.cos(rel)))))
        return GamePad(btn, sx, sy)

    # Targets in exact 7310M clockwise order!
    # RC#4: (250, 450, -6400)
    # RC#5: (540, -361, -6340)
    # RC#6: (200, -291, -5600)
    # RC#7: (-540, -352, -5940)
    # RC#8: (-200, -400, -6680)
    # Star: (-56, -304, -6898)
    g = jp_gen.create_game(); s = C.FastState(g, C.JP)
    for p in seed_pads: g.step_game(p)
    snap0 = C.dump_mutable(jp_gen, g)

    best_res = None
    # Sweep launch strategy from jlen=408 (dive vs jump+dive vs long-jump) & water jump cadence!
    for launch in ("jump_dive", "dive_roll", "run_jump_dive", "walk_jump"):
        for water_jump_period in (0, 8, 12, 16, 20):
            C.restore_mutable(jp_gen, g, snap0); s.refresh_base()
            tail = []
            waypoints = [
                (250.0, 450.0, -6400.0),   # rc 3 -> 4
                (540.0, -361.0, -6340.0),  # rc 4 -> 5
                (200.0, -291.0, -5600.0),  # rc 5 -> 6
                (-540.0, -352.0, -5940.0), # rc 6 -> 7
                (-200.0, -400.0, -6680.0), # rc 7 -> 8
            ]
            star_f = None
            rc_log = []
            prev_rc = s.red_coins
            prev_btn = 0
            for f in range(600):
                if s.stars >= 44:
                    # Star dance / save menu -> mash A on save menu, neutral otherwise
                    if s.in_save_menu():
                        btn = C.A_BTN if not (prev_btn & C.A_BTN) else 0
                        pad = GamePad(btn, 0, 0)
                    else:
                        pad = C.NEUTRAL_PAD
                elif s.red_coins < 8:
                    idx = max(0, min(4, s.red_coins - 3))
                    tx, ty, tz = waypoints[idx]
                    btn = 0
                    if s.red_coins == 3:
                        # On platform heading to RC#4 (250, 450, -6400)
                        if launch == "jump_dive":
                            if f == 0: btn = C.A_BTN
                            elif f == 3: btn = C.B_BTN
                        elif launch == "dive_roll":
                            if f == 1: btn = C.B_BTN
                            elif f == 8: btn = C.A_BTN
                        elif launch == "run_jump_dive":
                            if f == 2: btn = C.A_BTN
                            elif f == 5: btn = C.B_BTN
                        elif launch == "walk_jump":
                            if f == 3: btn = C.A_BTN
                    elif s.red_coins == 4:
                        # Drop straight to RC#5 (540, -361, -6340), dive forward to clear ledge fast!
                        if f < 25 and not (s.action & 0x4000):  # not yet metal water
                            if f % 4 == 0: btn = C.B_BTN
                    else:
                        # Underwater Metal Mario!
                        if water_jump_period > 0 and (f % water_jump_period == 0) and not (prev_btn & C.A_BTN):
                            btn = C.A_BTN
                    pad = steer_pad(s, tx, tz, btn=btn)
                else:
                    # 8 red coins! Find live star object and walk/jump straight to it!
                    stars = C.scan_jp_objects(s, star_or_key_only=True)
                    if stars:
                        sx, sy, sz = stars[0]["pos"]
                    else:
                        sx, sy, sz = -56.0, -304.0, -6898.0
                    dist_xz = math.hypot(sx - s.pos[0], sz - s.pos[2])
                    # Jump when close to star and star is reachable (or spam A near star!)
                    btn = C.A_BTN if (dist_xz < 260 and not (prev_btn & C.A_BTN)) else 0
                    pad = steer_pad(s, sx, sz, btn=btn)

                g.step_game(pad)
                tail.append(pad)
                prev_btn = pad.button
                if s.red_coins > prev_rc:
                    prev_rc = s.red_coins
                    rc_log.append((408 + f + 1, prev_rc))
                if s.stars >= 44 and star_f is None:
                    star_f = 408 + f + 1
                if s.stars >= 44 and s.level == 6 and s.area == 3:
                    tot_visit = 408 + f + 1
                    print(f"WIN! launch={launch:13s} wjp={water_jump_period:2d}: visit={tot_visit}f (total={len(pads39)+tot_visit}f, star@{star_f}f, SAVED={909-tot_visit}f!) rcs={rc_log}", flush=True)
                    if best_res is None or tot_visit < best_res[0]:
                        best_res = (tot_visit, list(seed_pads) + tail, launch, water_jump_period, rc_log)
                    break
            else:
                if water_jump_period in (0, 12):
                    print(f"  miss launch={launch:13s} wjp={water_jump_period:2d}: end_rc={s.red_coins} st={s.stars} pos=({s.pos[0]:.0f},{s.pos[1]:.0f},{s.pos[2]:.0f}) act=0x{s.action:x} rcs={rc_log}", flush=True)

    if best_res:
        tot_visit, full_pads, launch, wjp, rc_log = best_res
        out_seed = os.path.join(OUT_TOOLS, "v040_clockwise_seed.m64")
        C.save_m64(out_seed, hdr39, full_pads)
        print(f"\nBEST CLOCKWISE SEED: {out_seed} -> total={len(full_pads)}f (visit={tot_visit}f, SAVED {75203-len(full_pads)}f vs old 75203f!, delta={tot_visit-702:+d}f vs US 702f)", flush=True)
    else:
        print("NO WIN FOUND", flush=True)


if __name__ == "__main__":
    main()
