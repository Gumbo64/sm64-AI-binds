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
# Save states at k=120, 125, 130, 132, 134
states = {}
for k in range(136):
    if k in (120, 125, 128, 130, 132, 134, 135):
        states[k] = jp_gen.copy(g)
    g.step_game(us_pads[116447 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Quick test: does Option 1 work at x0=357 with yaw=-11600 on DOUBLE_JUMP launch?
jp_gen.copy_to(states[134], g); sj.refresh_base()
base = sj.base; m = jp_core.JP["gMarioStates"]
ys = -11600; yr = ys * math.pi / 32768.0
ctypes.c_float.from_address(base + m + 0x3c).value = 357.0
ctypes.c_float.from_address(base + m + 0x40).value = -1116.0
ctypes.c_float.from_address(base + m + 0x44).value = 3929.0
ctypes.c_float.from_address(base + m + 0x48).value = 51.2 * math.sin(yr)
ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
ctypes.c_float.from_address(base + m + 0x50).value = 51.2 * math.cos(yr)
ctypes.c_float.from_address(base + m + 0x54).value = 51.2
ctypes.c_int16.from_address(base + m + 0x2e).value = -8192 # landed with yaw=-8192!
ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x04000471
ctypes.c_uint16.from_address(base + m + 0x18).value = 0
ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
g.step_game(GamePad(0x8000, sx, sy))
print(f"Option 1 (x0=357, pre_yaw=-8192, stick=-11600) f0: pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.2f} vy={sj.vel[1]:.1f} yaw={sj.yaw} act=0x{sj.action:x}")
sx, sy = stick_for_yaw(ys, sj.lakitu_yaw)
g.step_game(GamePad(0x8000, sx, sy))
print(f"Option 1 f1: pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.2f} vy={sj.vel[1]:.1f} yaw={sj.yaw} act=0x{sj.action:x}")

# Now test 100% REAL GAMEPADS from k=130..135!
# At k=132: pos=(793.0, -1116.0, 3717.2), fv=36.62, yaw=-7606, act=0x04000440 (WALKING)!
# If we turn to yaw=-8192 (only 586 units away!!) and do DIVE -> FORWARD_ROLLOUT at k=133..136:
# Mario flies straight to (357, 3929) at yaw=-8192!
print("\n=== REAL GAMEPAD TEST: Turn to yaw=-8192 at k=132..135 -> Rollout -> JumpKick -> DoubleJump! ===")
for k_start in (130, 131, 132, 133):
    # From k=130, step to k_start with US pads
    jp_gen.copy_to(states[130], g); sj.refresh_base()
    pads_out = []
    for k in range(130, k_start):
        g.step_game(us_pads[116447 + k])
        pads_out.append(us_pads[116447 + k])
    # Try different target yaws >= -8192 (like -8192, -8100, -7900) and dive frame!
    for tgt_yaw in (-8192, -8150, -8000, -7800):
        for wait_f in range(0, 6):
            jp_gen.copy_to(states[130], g); sj.refresh_base()
            seq = []
            for k in range(130, k_start):
                g.step_game(us_pads[116447 + k]); seq.append(us_pads[116447 + k])
            # Run toward tgt_yaw for wait_f frames
            for _ in range(wait_f):
                sx, sy = stick_for_yaw(tgt_yaw, sj.lakitu_yaw)
                p = GamePad(0, sx, sy)
                g.step_game(p); seq.append(p)
            # Press B to DIVE (ACT_DIVE / ACT_DIVE_SLIDE)!
            # Note: need stick to set yaw near tgt_yaw!
            sx, sy = stick_for_yaw(tgt_yaw, sj.lakitu_yaw)
            p = GamePad(0x4000, sx, sy)
            g.step_game(p); seq.append(p)
            # If in ACT_DIVE (0x0188088a), wait until ACT_DIVE_SLIDE (0x00880456), then press A for ACT_FORWARD_ROLLOUT!
            for _ in range(10):
                if sj.action == 0x00880456:
                    sx, sy = stick_for_yaw(sj.yaw, sj.lakitu_yaw)
                    p = GamePad(0x8000, sx, sy)
                    g.step_game(p); seq.append(p)
                    break
                sx, sy = stick_for_yaw(tgt_yaw, sj.lakitu_yaw)
                p = GamePad(0, sx, sy)
                g.step_game(p); seq.append(p)
            if sj.action != 0x010008a6:
                continue
            # Ride ACT_FORWARD_ROLLOUT to landing (hold A so landing has A held!)
            for _ in range(25):
                if sj.action != 0x010008a6:
                    break
                sx, sy = stick_for_yaw(sj.yaw, sj.lakitu_yaw)
                p = GamePad(0x8000, sx, sy)
                g.step_game(p); seq.append(p)
            if sj.action == 0x0c000232 and sj.fvel >= 49.5:
                # Do 1 ACT_JUMP_KICK!
                sx, sy = stick_for_yaw(sj.yaw, sj.lakitu_yaw, mag=55)
                p = GamePad(0xc000, sx, sy)
                g.step_game(p); seq.append(p)
                if sj.action == 0x018008ac:
                    for _ in range(15):
                        if sj.action != 0x018008ac:
                            break
                        sx, sy = stick_for_yaw(sj.yaw, sj.lakitu_yaw)
                        p = GamePad(0, sx, sy)
                        g.step_game(p); seq.append(p)
                    if sj.action == 0x04000471 and sj.fvel >= 50.8:
                        print(f"  REAL GAMEPAD HIT! k_start={k_start} tgt={tgt_yaw} wait={wait_f} -> k_end={130+len(seq)} pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.2f} yaw={sj.yaw} act=0x{sj.action:x}")
                        break
