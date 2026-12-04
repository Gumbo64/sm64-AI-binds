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
for r in range(1, 115): gj.step_game(pus[116446 + r])
st114 = jp_gen.copy(gj)

# Print r=115..125 to see what Mario is doing right before r=124!
print("=== US r=115..125 ===")
for r in range(115, 126):
    pad = pus[116446 + r]
    gj.step_game(pad)
    print(f"r={r:3d} btn={pad.button:04x} s=({pad.stick_x:4d},{pad.stick_y:4d}) "
          f"pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw:6d} act={sj.action:08x}")

# Check floor_y seam around x=660..800, z=3550..3800!
# Wait: why did r=135 enter ACT_FREEFALL at (713.1, -1116.0, 3744.8)? Let's check fy!
jp_gen.copy_to(st114, gj); sj.refresh_base()
for r in range(115, 134):
    pad = pus[116446 + r]
    if r >= 129: pad = GamePad(pad.button, -128, -128)
    gj.step_game(pad)
st133 = jp_gen.copy(gj)
print("\n=== Floor_y around x=680..760, z=3580..3780 ===")
for z in range(3580, 3800, 20):
    row = []
    for x in range(680, 760, 10):
        jp_gen.copy_to(st133, gj); sj.refresh_base()
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = float(x)
        ctypes.c_float.from_address(mb + 0x40).value = -1116.0
        ctypes.c_float.from_address(mb + 0x44).value = float(z)
        gj.step_game(GamePad(0, 0, 0))
        fy = ctypes.c_float.from_address(mb + 0x70).value
        row.append(f"{int(fy):5d}")
    print(f"  z={z}: x=[680..750] -> {' '.join(row)}")

# Route A: Turn early from r=118..128! Can we dive at r=120..129 so ACT_DIVE lands in ACT_DIVE_SLIDE inside the 50.6 capture zone (x>=600, z<=3700) with yaw=-8192?!
# Wait: at r=124, Mario is in ACT_JUMP_LAND (922.0, -1116.0, 3287.0), fv=45.28!
# If Mario DOES A QUICK TURN at r=124..128 (or cancels r=124 ACT_JUMP_LAND? No, ACT_JUMP_LAND turns 0x800/f? Wait: r=125..127 kept yaw=-1022! Why? Because button=0x4000 (B) or ACT_JUMP_LAND ignores stick? Let's check!)
print("\n=== Route A: Check ACT_DIVE from r=118..131 -> ACT_DIVE_SLIDE -> Rollout -> Jump-Kick! ===")
hits = []
for r_turn in range(118, 130):
    for r_dive in range(r_turn, 136):
        jp_gen.copy_to(st114, gj); sj.refresh_base()
        for r in range(115, r_dive):
            pad = pus[116446 + r] if r < r_turn else GamePad(0, -128, -128)
            gj.step_game(pad)
        if sj.action == 0x100342 or sj.pos[1] < -1130:
            continue
        # Press B to dive (if walking/freefall -> ACT_DIVE or ACT_DIVE_SLIDE)
        # First need 1 frame B=0 if previous frame had B? Since r>=r_turn had btn=0, B rising edge is clean!
        gj.step_game(GamePad(0x4000, -128, -128))
        # Now wait for ACT_DIVE_SLIDE, then IMMEDIATELY A (Rollout), then on 0c000232 A -> ACT_JUMP -> A+B (Jump-Kick) -> ACT_JUMP_LAND!
        rolled = False
        jk_done = False
        for k in range(1, 45):
            act = sj.action
            if not rolled and act == 0x00880456:
                gj.step_game(GamePad(0x8000, -128, -128))
                rolled = True
            elif rolled and act == 0x0c000232:
                gj.step_game(GamePad(0x8000, -128, -128))
            elif rolled and act == 0x03000880 and not jk_done:
                gj.step_game(GamePad(0xc000, -128, -128))
                jk_done = True
            else:
                gj.step_game(GamePad(0, -128, -128))
            if jk_done and sj.action == 0x04000471:
                r_end = r_dive + k
                if abs(sj.pos[0] - 357.0) < 2.0 and abs(sj.pos[2] - 3929.0) < 2.0 and sj.fvel > 50.0:
                    hits.append((r_end, -sj.fvel, r_turn, r_dive, sj.yaw))
                break
            if sj.pos[1] < -1150 or sj.action in (0x00020466, 0x010208b6, 0x00100342):
                break

hits.sort()
print(f"Route A hits: {len(hits)}")
for h in hits[:15]:
    print(f"  r_end={h[0]} ({h[0]-164:+d}f) fv={-h[1]:.2f} yaw={h[4]} | r_turn={h[2]} r_dive={h[3]}")
