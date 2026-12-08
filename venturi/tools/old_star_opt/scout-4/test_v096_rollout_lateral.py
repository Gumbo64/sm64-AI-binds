import sys, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 138):
    pad = pus[116446 + r]
    if r >= 129:
        pad = GamePad(pad.button, -128, -128)
    gj.step_game(pad)
st137 = jp_gen.copy(gj)
print(f"st137: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")

# Test lateral/brake stick during r=138..146 so Mario snaps into (357,-996,3929) at r=147 with yaw=-8192 and MAX fv!
# Camera is looking roughly +z/-x; stick=(-128,-128) -> intendedYaw=-8192.
# Turning stick clockwise/CCW around (-128,-128): try (sx, sy) during r=138..r_end_lat, then (-128,-128) for r_end_lat+1..153!
best = []
for sx, sy in [(-128, 0), (-128, 64), (-128, 128), (-128, -40), (-128, -80), (0, 128), (64, 128), (128, 128), (128, 0), (0, 0)]:
    for r_s in range(138, 146):
        for r_e in range(r_s, 147):
            jp_gen.copy_to(st137, gj); sj.refresh_base()
            for r in range(138, 154):
                pad_us = pus[116446 + r]
                if r_s <= r <= r_e:
                    gj.step_game(GamePad(pad_us.button, sx, sy))
                else:
                    gj.step_game(GamePad(pad_us.button, -128, -128))
            if sj.action == 0x0c000232 and abs(sj.pos[0] - 357.0) < 2.0 and abs(sj.pos[2] - 3929.0) < 2.0 and sj.fvel > 45.0:
                fv153 = sj.fvel
                # Now do 1 Jump-Kick (r=154..164) with (-128,-128) and check r=164 ACT_JUMP_LAND!
                gj.step_game(GamePad(0xc000, -128, -128)) # r=154: A+B from ACT_FORWARD_ROLLOUT_LAND -> ACT_JUMP_KICK!
                for r in range(155, 165):
                    gj.step_game(GamePad(0x0000, -128, -128))
                if sj.action == 0x04000471 and abs(sj.pos[0] - 357.0) < 2.0 and abs(sj.pos[2] - 3929.0) < 2.0:
                    best.append((sj.fvel, fv153, sx, sy, r_s, r_e, sj.yaw))

best.sort(reverse=True)
print(f"\nFOUND {len(best)} ZERO-RAM-EDIT +0f (r=164) CORNER LAUNCHES AT (357,-1116,3929)!!")
for b in best[:20]:
    print(f"  r=164 (+0f!): fv164={b[0]:.2f} (fv153={b[1]:.2f}) yaw={b[6]} | lat=({b[2]:4d},{b[3]:4d}) r={b[4]}..{b[5]}")
