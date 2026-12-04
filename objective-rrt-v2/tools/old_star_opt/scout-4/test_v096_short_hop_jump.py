import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 138): gj.step_game(pus[116446 + r])
st137 = jp_gen.copy(gj)

# 1) Test short-hop ACT_JUMP (h=1, 2) from (357,-1116,3929) @ yaw=-10788, fv=48.0 & fv=50.0!
print("=== 1) Short-hop ACT_JUMP (h=1, 2) pinned at (357,-1116,3929) @ yaw=-10788 on JP! ===")
for fv0 in (46.0, 48.0, 50.0):
    for h in (1, 2):
        jp_gen.copy_to(st137, gj); sj.refresh_base()
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = 357.0
        ctypes.c_float.from_address(mb + 0x40).value = -1116.0
        ctypes.c_float.from_address(mb + 0x44).value = 3929.0
        ctypes.c_float.from_address(mb + 0x54).value = fv0
        ctypes.c_int16.from_address(mb + 0x2e).value = -10788
        ctypes.c_uint32.from_address(mb + 0x0c).value = 0x0c000232 # ACT_FORWARD_ROLLOUT_LAND
        # Release A first? st137 had btn=0x4000 (A=0), so next frame 0x8000 is clean A rising edge!
        max_y = -2000.0
        for k in range(1, 30):
            btn = 0x8000 if k <= h else 0x0000
            gj.step_game(GamePad(btn, -127, -78))
            if sj.pos[1] > max_y: max_y = sj.pos[1]
            if k == 1: a1, vy1 = sj.action, sj.vel[1]
            if sj.pos[1] <= -1115.5 and k > 1:
                print(f"  fv0={fv0:4.1f} h={h}: a1={a1:x} vy1={vy1:5.1f} max_y={max_y:6.1f} land@+{k:2d}f pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} act={sj.action:x}")
                break

# 2) Test ACT_FORWARD_ROLLOUT from (x0=930, -1116, z0=3750..3900) @ yaw=-10788, fv=48.15 — can it land at x>=358 WITHOUT hitting x=307?!
print("\n=== 2) Rollout from x0=930, z0=3850 @ yaw=-10788, fv=48.15 -> max fv153 without hitting x=307! ===")
for sx, sy in [(-127, -78), (-100, -128), (-60, -128), (0, -128), (60, -128), (0, 0), (127, 78)]:
    for n_steer in (0, 2, 4, 6, 8, 12, 16):
        jp_gen.copy_to(st137, gj); sj.refresh_base()
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = 930.0
        ctypes.c_float.from_address(mb + 0x44).value = 3850.0
        ok = True
        for k in range(16):
            btn = 0xc000 if k < 15 else 0x0000
            s = (sx, sy) if k < n_steer else (-127, -78)
            gj.step_game(GamePad(btn, s[0], s[1]))
            if sj.fvel < 5.0:
                ok = False; break
        if ok and sj.action == 0x0c000232 and sj.fvel > 45.0:
            print(f"  NO WALL LOSS!! steer=({sx:4d},{sy:4d}) n={n_steer:2d} -> pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f}")
