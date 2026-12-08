import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
_, jp_pads = jp_core.load_m64(V096_M64)
_, us_pads = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)
for i in range(143102):
    g.step_game(jp_pads[i])
# Save states k=120..135
states = {}
for k in range(136):
    if k >= 120:
        states[k] = jp_gen.copy(g)
    g.step_game(us_pads[116447 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# First quick physics check: TRIPLE_JUMP (fv0=33..38, vy0=69) -> Frame-1 B (ACT_DIVE) from (440..470, -1116, 3850..3880)!
print("=== Quick Check: TRIPLE_JUMP -> Frame-1 DIVE from (x0, -1116, z0) ===")
for x0, z0 in [(430.0, 3880.0), (445.0, 3870.0), (460.0, 3860.0), (480.0, 3840.0), (500.0, 3820.0)]:
    for tz in (4630.0, 4660.0, 4700.0):
        jp_gen.copy_to(states[134], g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        dx, dz = -1215.0 - x0, tz - z0
        ys = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
        yr = ys * math.pi / 32768.0
        # Start in ACT_TRIPLE_JUMP with fv0=33.0 (from normal 41.3 ground speed!), vy0=69.0
        ctypes.c_float.from_address(base + m + 0x3c).value = x0
        ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
        ctypes.c_float.from_address(base + m + 0x44).value = z0
        ctypes.c_float.from_address(base + m + 0x48).value = 33.0 * math.sin(yr)
        ctypes.c_float.from_address(base + m + 0x4c).value = 69.0
        ctypes.c_float.from_address(base + m + 0x50).value = 33.0 * math.cos(yr)
        ctypes.c_float.from_address(base + m + 0x54).value = 33.0
        ctypes.c_int16.from_address(base + m + 0x2e).value = ys
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x01000882
        ctypes.c_uint16.from_address(base + m + 0x18).value = 0
        ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
        # Frame 1: Press B -> ACT_DIVE!
        sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
        g.step_game(GamePad(0x4000, sx, sy))
        if sj.action != 0x0188088a:
            continue
        hit = None
        for f in range(2, 48):
            sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
            g.step_game(GamePad(0, sx, sy))
            p = sj.pos
            fh = ctypes.c_float.from_address(base + m + 0x70).value
            if p[0] <= -1195 and fh > -1200 and p[1] <= fh + 5:
                hit = (f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1))
                break
            if p[1] < -1300: break
        if hit:
            print(f"  HIT!! x0={x0:.0f} z0={z0:.0f} tz={tz:.0f} ys={ys} -> f={hit[0]} pos={hit[1]} act={hit[2]} fv={hit[3]}")
            break

# Now 100% REAL GAMEPADS from k=125..134!
# At k=125: ACT_FREEFALL_LAND at (866.7, -1116.0, 3458.2), fv=43.5!
# Or at k=130..134: ACT_WALKING at (838..738, -1116, 3658..3760), fv=38..35!
# Note: in ACT_FREEFALL_LAND at k=125, pressing A does ACT_DOUBLE_JUMP!
# Wait: does ACT_DOUBLE_JUMP from k=125 land on (440..500, -1116, 3820..3880) with yaw=-11900?
# Even better: from k=125, run/turn toward (-11900) -> short JUMP -> short DOUBLE_JUMP -> TRIPLE_JUMP -> FRAME-1 DIVE!
# OR press A right at k=125 (ACT_DOUBLE_JUMP, 1-frame A tap so short hop!) while steering toward (460, 3860)!
print("\n=== REAL GAMEPAD SEARCH: k=125 -> DOUBLE_JUMP -> TRIPLE_JUMP -> FRAME-1 DIVE -> LAND ON (-1210, -1116, 4620)! ===")
best_real = None
# Method 1: Press A at k=125 or k=126 (ACT_FREEFALL_LAND -> ACT_DOUBLE_JUMP!), hold A for hold_a frames,
# land in ACT_DOUBLE_JUMP_LAND near (450..500, 3840..3880), press A -> ACT_TRIPLE_JUMP -> Frame-1 B -> ACT_DIVE!
for k_dj in (125, 126):
    for dj_yaw in range(-12500, -5000, 500):
        for hold_a in (1, 2, 3, 4, 6, 8, 12):
            jp_gen.copy_to(states[k_dj], g); sj.refresh_base()
            seq = []
            # Launch ACT_DOUBLE_JUMP (need A not held on prev frame — k=124..125 had btn=0x4000, A=0!)
            sx, sy = stick_for_yaw(dj_yaw, sj.lakitu_yaw)
            g.step_game(GamePad(0x8000, sx, sy)); seq.append(GamePad(0x8000, sx, sy))
            if sj.action != 0x03000881:
                continue
            # Air steer during DOUBLE_JUMP until landing in ACT_DOUBLE_JUMP_LAND (0x04000472)
            for f in range(1, 35):
                if sj.action != 0x03000881:
                    break
                btn = 0x8000 if f < hold_a else 0x0000
                sx, sy = stick_for_yaw(dj_yaw, sj.lakitu_yaw)
                p = GamePad(btn, sx, sy)
                g.step_game(p); seq.append(p)
            if sj.action != 0x04000472:
                continue
            p_land = sj.pos
            # Must be on takeoff platform (x in [410, 560], z in [3750, 3925]) with fv > 20!
            if not (410 <= p_land[0] <= 560 and 3750 <= p_land[2] <= 3925 and sj.fvel > 20.5):
                continue
            # Try pressing A (on wait_land = 0..2 frames) -> ACT_TRIPLE_JUMP -> Frame-1 B -> ACT_DIVE!
            st_djl = jp_gen.copy(g)
            for wl in (0, 1, 2):
                for tj_tz in (4625.0, 4655.0, 4690.0):
                    jp_gen.copy_to(st_djl, g); sj.refresh_base()
                    seq2 = list(seq)
                    for _ in range(wl):
                        dx, dz = -1215.0 - sj.pos[0], tj_tz - sj.pos[2]
                        ty = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
                        sx, sy = stick_for_yaw(ty, sj.lakitu_yaw)
                        p = GamePad(0, sx, sy)
                        g.step_game(p); seq2.append(p)
                    if sj.action != 0x04000472:
                        continue
                    dx, dz = -1215.0 - sj.pos[0], tj_tz - sj.pos[2]
                    ty = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
                    sx, sy = stick_for_yaw(ty, sj.lakitu_yaw)
                    p = GamePad(0x8000, sx, sy)
                    g.step_game(p); seq2.append(p)
                    if sj.action != 0x01000882: # ACT_TRIPLE_JUMP
                        continue
                    # Wait d_delay (1..3) frames then press B -> ACT_DIVE!
                    st_tj = jp_gen.copy(g)
                    for dd in (1, 2, 3):
                        jp_gen.copy_to(st_tj, g); sj.refresh_base()
                        seq3 = list(seq2)
                        for df in range(1, dd):
                            sx, sy = stick_for_yaw(ty, sj.lakitu_yaw)
                            p = GamePad(0x8000, sx, sy)
                            g.step_game(p); seq3.append(p)
                        # Press B!
                        sx, sy = stick_for_yaw(ty, sj.lakitu_yaw)
                        p = GamePad(0x4000, sx, sy)
                        g.step_game(p); seq3.append(p)
                        if sj.action != 0x0188088a:
                            continue
                        for f in range(45):
                            sx, sy = stick_for_yaw(ty, sj.lakitu_yaw)
                            p = GamePad(0, sx, sy)
                            g.step_game(p); seq3.append(p)
                            pos = sj.pos
                            fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
                            if pos[0] <= -1195 and fh > -1200 and pos[1] <= fh + 5:
                                k_arr = k_dj + len(seq3)
                                if best_real is None or k_arr < best_real[0]:
                                    best_real = (k_arr, k_dj, dj_yaw, hold_a, wl, tj_tz, dd,
                                                 (round(pos[0],1), round(pos[1],1), round(pos[2],1)),
                                                 hex(sj.action), round(sj.fvel,1))
                                    print(f"  REAL GAMEPAD LANDING!! k_arr={k_arr} (US=210, diff={k_arr-210:+d}f!!) pos={best_real[7]} act={best_real[8]} fv={best_real[9]} params={(k_dj, dj_yaw, hold_a, wl, dd)}")
                                break
                            if pos[1] < -1300 or sj.action == 0x10208b0:
                                break
print("Best Method 1:", best_real)
