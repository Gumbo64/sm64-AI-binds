import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p95 = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v095.m64")
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)

# 1) Inspect v096_opt L6A2 hub (142786..143101) around transitions!
for i in range(len(p95)): gj.step_game(p95[i])
st_v95 = jp_gen.copy(gj)
print("=== 1) v096_opt L6A2 hub transitions ===")
prev_act = None
for i in range(len(p95), 143102):
    pad = p96_opt[i]
    gj.step_game(pad)
    if sj.action != prev_act or i in (142820, 142950, 142975, 143057, 143101):
        print(f"  +{i-len(p95):3d}f (f={i}): L{sj.level}A{sj.area} btn={pad.button:04x} s=({pad.stick_x:4d},{pad.stick_y:4d}) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act={sj.action:08x}")
        prev_act = sj.action

# Test fast-mashing A/B in L6A2 hub from st_v95 to see how early act=1327 ends!
print("\n=== 1b) Test fast-mashing A/Start from st_v95 to clear ACT_EXIT_LAND_SAVE_DIALOG (1327) ===")
jp_gen.copy_to(st_v95, gj); sj.refresh_base()
for k in range(1, 200):
    btn = 0x8000 if (k % 2 == 0) else 0x0000
    gj.step_game(GamePad(btn, -127, 0))
    if sj.action not in (0x0000192b, 0x00001327):
        print(f"  Cleared 1327 at +{k}f!! pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act={sj.action:08x} (vs v096_opt ~+170f!)")
        break

# 2) Inside L15A1 of v096_opt: exact frame obj[118] starts moving and hits dy>=7.5!
gj2 = jp_gen.create_game(); sj2 = jp_core.FastState(gj2, jp_core.JP)
for i in range(143102): gj2.step_game(p96_opt[i])
op2 = sj2.base + jp_core.JP["gObjectPool"]
a118 = op2 + 118 * 0x260
prev_y = ctypes.c_float.from_address(a118 + 0xa4).value
moved = False
hit75 = False
print("\n=== 2) Exact obj[118] activation & dy>=7.5 in v096_opt ===")
for r in range(1, 535):
    gj2.step_game(p96_opt[143101 + r])
    ox = ctypes.c_float.from_address(a118 + 0xa0).value
    oy = ctypes.c_float.from_address(a118 + 0xa4).value
    dy = oy - prev_y
    if not moved and abs(dy) > 0.01:
        moved = True
        print(f"  obj[118] FIRST MOVED at r={r} (M=({sj2.pos[0]:.1f},{sj2.pos[1]:.1f},{sj2.pos[2]:.1f}), obj=({ox:.1f},{oy:.1f}), dy={dy:+.2f})")
    if not hit75 and dy >= 7.5:
        hit75 = True
        print(f"  obj[118] FIRST dy>=7.5 at r={r} (M=({sj2.pos[0]:.1f},{sj2.pos[1]:.1f},{sj2.pos[2]:.1f}), obj=({ox:.1f},{oy:.1f}), dy={dy:+.2f})")
    prev_y = oy
