import sys, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 186): gj.step_game(p96_opt[143101 + r])
st185 = jp_gen.copy(gj)
print(f"st185: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")

# Test ACT_DOUBLE_JUMP from st185 (r=186, 187, 188) steering toward pole (2680, 295)!
# Also test ACT_JUMP / ACT_DIVE / ACT_JUMP_KICK!
hits = []
for r_dj in (186, 187, 188):
    for deg in range(0, 360, 10):
        sx = int(round(127 * math.cos(math.radians(deg))))
        sy = int(round(127 * math.sin(math.radians(deg))))
        jp_gen.copy_to(st185, gj); sj.refresh_base()
        for r in range(186, r_dj):
            gj.step_game(p96_opt[143101 + r])
        # Press A -> ACT_DOUBLE_JUMP!
        for k in range(1, 35):
            gj.step_game(GamePad(0x8000, sx, sy))
            if sj.action in (0x00100341, 0x00100342, 0x00100343): # GRABBED POLE!!
                r_grab = r_dj + k - 1
                # Compare to v096_opt: v096_opt reached y=486.7 at r=249!
                # Remaining pole climb at +8u/f + ~12f grab settle = (486.7 - y) / 8
                r_486_est = r_grab + 12 + max(0, (486.7 - sj.pos[1]) / 8.0)
                hits.append((r_486_est, r_grab, round(sj.pos[1],1), r_dj, deg, (sx, sy)))
                break
            if sj.pos[1] < -200:
                break

hits.sort()
print(f"\nFOUND {len(hits)} DIRECT ACT_DOUBLE_JUMP POLE GRABS FROM st185!!")
for h in hits[:15]:
    print(f"  est_r486={h[0]:5.1f} (vs v096_opt 249: {h[0]-249:+5.1f}f!!) | grab@r={h[1]} y={h[2]:5.1f} | r_dj={h[3]} deg={h[4]} s={h[5]}")
