import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, v95_pads = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v095.m64")
_, v96_pads = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)

for i in range(143102): g.step_game(v96_pads[i])
for k in range(470): g.step_game(v95_pads[142044 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Walk off to s118 cleanly (16f), wait 6f to settle to ACT_IDLE, then run SE (yaw=25150) for 8f, Z 1f, Z+A!
for k in range(470, 488):
    p = sj.pos
    ang = int(round(math.atan2(-1150.0 - p[0], -160.0 - p[2]) * 32768.0 / math.pi))
    sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
    g.step_game(GamePad(0, sx, sy))
for k in range(488, 494):
    g.step_game(GamePad(0, 0, 0))
for k in range(494, 535):
    aim_yaw = 25150
    if k < 502:
        sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
        pad = GamePad(0, sx, sy)
    elif k == 502:
        sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
        pad = GamePad(0x2000, sx, sy)
    elif k == 503:
        sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
        pad = GamePad(0xA000, sx, sy)
    else:
        sx, sy = stick_for_yaw(aim_yaw + 32768, sj.lakitu_yaw)
        btn = 0xA000 if sj.action == 0x00000479 else 0x2000
        pad = GamePad(btn, sx, sy)
    g.step_game(pad)
    p = sj.pos
    fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
    print(f"k={k:3d} pos=({p[0]:7.1f},{p[1]:7.1f},{p[2]:7.1f}) fh={fh:7.1f} fv={sj.fvel:6.1f} vy={sj.vel[1]:5.1f} yaw={sj.yaw:6d} act={sj.action:#010x}")
