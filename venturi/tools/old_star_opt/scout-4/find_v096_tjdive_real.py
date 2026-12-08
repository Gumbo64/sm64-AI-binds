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
for i in range(143102): g.step_game(jp_pads[i])
states = {}
for k in range(136):
    if k >= 120: states[k] = jp_gen.copy(g)
    g.step_game(us_pads[116447 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 1. Verify exact (x0, z0, tz) sweetspot for TRIPLE_JUMP -> Frame-1 DIVE!
print("=== Sweetspot (x0, z0) for TRIPLE_JUMP (fv0=28..38) -> Frame-1 DIVE ===")
for x0, z0 in [(405.0, 3900.0), (415.0, 3895.0), (425.0, 3885.0), (435.0, 3880.0), (445.0, 3870.0)]:
    hit = None
    for tz in (4635.0, 4650.0, 4665.0, 4680.0):
        jp_gen.copy_to(states[134], g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        dx, dz = -1215.0 - x0, tz - z0
        ys = int(round(math.atan2(dx, dz) * 32768.0 / math.pi))
        yr = ys * math.pi / 32768.0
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
        for f in range(1, 45):
            sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
            btn = 0xc000 if f == 1 else 0x8000
            g.step_game(GamePad(btn, sx, sy))
            p = sj.pos
            fh = ctypes.c_float.from_address(base + m + 0x70).value
            if p[0] <= -1200 and fh > -1200 and p[1] <= fh + 5:
                hit = (tz, f, (round(p[0],1), round(p[1],1), round(p[2],1)), hex(sj.action), round(sj.fvel,1))
                break
            if p[1] < -1300 or sj.action == 0x10208b0: break
        if hit: break
    print(f"  x0={x0:.0f} z0={z0:.0f}: {hit}")

# 2. REAL GAMEPAD SEARCH: k=125..135 -> land in ACT_DOUBLE_JUMP_LAND near (405..445, 3860..3920) -> TJ -> Frame-1 DIVE -> LAND!
# Wait: at k=125, ACT_FREEFALL_LAND (yaw=-1022, fv=43.5, pos=(866.7, -1116, 3458.2)).
# Remember ACT_DOUBLE_JUMP keeps yaw=-1022 if launched from ACT_FREEFALL_LAND!
# So from k=125..134 (ACT_WALKING!), turn to yaw=-12000, do a tiny JUMP -> DOUBLE_JUMP -> TRIPLE_JUMP -> FRAME-1 DIVE!
# Let's check: from k=125, run & turn to yaw=-11800, do JUMP (hold A 1f -> ~13f) + DOUBLE_JUMP (hold A 1f -> ~16f) -> TJ -> DIVE!
print("\n=== REAL GAMEPAD SEARCH: k=125..134 -> short JUMP -> short DOUBLE_JUMP -> TRIPLE_JUMP -> FRAME-1 DIVE ===")
hits = []
for k_j1 in range(126, 134):
    # From states[k_j1], run w1 frames turning toward yaw1, then press A (JUMP, hold h1),
    # land in ACT_JUMP_LAND, press A (DOUBLE_JUMP, hold h2), land in ACT_DOUBLE_JUMP_LAND,
    # press A (TRIPLE_JUMP), press B on f=1 (ACT_DIVE)!
    for w1 in (0, 1, 2, 3, 4):
        for yaw1 in (-11200, -11600, -11900, -12100, -12300, -12600):
            jp_gen.copy_to(states[k_j1], g); sj.refresh_base()
            seq = []
            # Make sure we are in ACT_WALKING
            for _ in range(w1):
                sx, sy = stick_for_yaw(yaw1, sj.lakitu_yaw)
                p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
            if sj.action not in (0x04000440, 0x04000471):
                continue
            # Jump 1 (if in ACT_FREEFALL_LAND at k=126 w1=0, this is ALREADY DOUBLE_JUMP!)
            sx, sy = stick_for_yaw(yaw1, sj.lakitu_yaw)
            p = GamePad(0x8000, sx, sy); g.step_game(p); seq.append(p)
            act1 = sj.action
            if act1 not in (0x03000880, 0x03000881):
                continue
            # Short hop (release A immediately!)
            for f in range(30):
                if sj.action != act1: break
                sx, sy = stick_for_yaw(yaw1, sj.lakitu_yaw)
                p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
            if sj.action == 0x04000470: # ACT_JUMP_LAND -> do DOUBLE_JUMP!
                st_jl = jp_gen.copy(g)
                for wl1 in (0, 1, 2):
                    jp_gen.copy_to(st_jl, g); sj.refresh_base()
                    seq2 = list(seq)
                    for _ in range(wl1):
                        sx, sy = stick_for_yaw(yaw1, sj.lakitu_yaw)
                        p = GamePad(0, sx, sy); g.step_game(p); seq2.append(p)
                    sx, sy = stick_for_yaw(yaw1, sj.lakitu_yaw)
                    p = GamePad(0x8000, sx, sy); g.step_game(p); seq2.append(p)
                    if sj.action != 0x03000881: continue
                    # Short hop DOUBLE_JUMP (release A immediately, or hold 1..2f)
                    st_dj = jp_gen.copy(g)
                    for h2 in (0, 1, 2, 4):
                        jp_gen.copy_to(st_dj, g); sj.refresh_base()
                        seq3 = list(seq2)
                        for f in range(35):
                            if sj.action != 0x03000881: break
                            btn = 0x8000 if f < h2 else 0
                            sx, sy = stick_for_yaw(yaw1, sj.lakitu_yaw)
                            p = GamePad(btn, sx, sy); g.step_game(p); seq3.append(p)
                        if sj.action != 0x04000472: continue
                        px, py, pz = sj.pos
                        if not (395 <= px <= 465 and 3820 <= pz <= 3925 and sj.fvel > 20.5):
                            continue
                        # Launch TRIPLE_JUMP + Frame-1 DIVE!
                        sx, sy = stick_for_yaw(yaw1, sj.lakitu_yaw)
                        p = GamePad(0x8000, sx, sy); g.step_game(p); seq3.append(p)
                        if sj.action != 0x01000882: continue
                        # Frame 1: Press B (0xc000) -> ACT_DIVE!
                        p = GamePad(0xc000, sx, sy); g.step_game(p); seq3.append(p)
                        if sj.action != 0x0188088a: continue
                        for f in range(44):
                            sx, sy = stick_for_yaw(yaw1, sj.lakitu_yaw)
                            p = GamePad(0x8000, sx, sy); g.step_game(p); seq3.append(p)
                            pos = sj.pos
                            fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
                            if pos[0] <= -1200 and fh > -1200 and pos[1] <= fh + 5:
                                k_arr = k_j1 + len(seq3)
                                hits.append((k_arr, k_j1, w1, yaw1, wl1, h2, (round(px,1), round(pz,1)), (round(pos[0],1), round(pos[1],1), round(pos[2],1)), hex(sj.action), round(sj.fvel,1)))
                                print(f"  *** REAL GAMEPAD LANDING!! k_arr={k_arr} (US=210, {k_arr-210:+d}f!!) tj_pos=({px:.0f},{pz:.0f}) land={hits[-1][7]} act={hits[-1][8]} fv={hits[-1][9]} ***")
                                break
                            if pos[1] < -1300 or sj.action == 0x10208b0: break
print(f"Total hits: {len(hits)}")
if hits:
    hits.sort()
    print("FASTEST:", hits[0])
