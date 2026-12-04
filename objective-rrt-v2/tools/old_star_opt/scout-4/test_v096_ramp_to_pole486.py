import sys, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 178): gj.step_game(p96_opt[143101 + r])
st177 = jp_gen.copy(gj)
print(f"st177: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")

# Notice at r=177 yaw=18744 (plenty of +yaw margin to keep hugging z=85.0 all the way up to x=3089, y=+214!!)!
# Let's greedily climb from st177 all the way up to x=3089, y=+214, maximizing (x, yaw) while keeping z<=85.5 and ACT_FREEFALL/ACT_DIVE_SLIDE!
jp_gen.copy_to(st177, gj); sj.refresh_base()
sticks = [(int(round(127*math.cos(math.radians(d)))), int(round(127*math.sin(math.radians(d))))) for d in range(0, 360, 15)]
pads_climb = []
for k in range(1, 35):
    st_cur = jp_gen.copy(gj)
    if sj.action == 0x0100088c: # FREEFALL -> press B to boost into ACT_DIVE_SLIDE!
        best = None
        for sx, sy in sticks:
            jp_gen.copy_to(st_cur, gj); sj.refresh_base()
            gj.step_game(GamePad(0x4000, sx, sy))
            if sj.action == 0x00880456 and sj.pos[1] > -300:
                # prefer z close to 85.0 and high x!
                cand = (1 if sj.pos[2] <= 85.4 else 0, sj.pos[0], sj.fvel, (sx, sy))
                if best is None or cand > best: best = cand
        if best is None:
            print("Stopped on FREEFALL")
            break
        jp_gen.copy_to(st_cur, gj); sj.refresh_base()
        p = GamePad(0x4000, best[3][0], best[3][1])
        gj.step_game(p); pads_climb.append(p)
    else: # ACT_DIVE_SLIDE -> step onto z=85.0 FREEFALL seam while keeping yaw around 17200..18500!
        best = None
        for sx, sy in sticks:
            jp_gen.copy_to(st_cur, gj); sj.refresh_base()
            gj.step_game(GamePad(0x0000, sx, sy))
            if sj.action == 0x0100088c and sj.pos[1] > -300 and sj.pos[2] <= 85.5:
                # want yaw in [17000..18500] and max x!
                yaw_ok = 1 if (16900 <= sj.yaw <= 18500) else 0
                cand = (yaw_ok, sj.pos[0], -abs(sj.yaw - 17400), (sx, sy))
                if best is None or cand > best: best = cand
        if best is None:
            print("Stopped on DIVE_SLIDE")
            break
        jp_gen.copy_to(st_cur, gj); sj.refresh_base()
        p = GamePad(0x0000, best[3][0], best[3][1])
        gj.step_game(p); pads_climb.append(p)
    print(f"  r={177+k:3d} btn={p.button:04x} s=({p.stick_x:4d},{p.stick_y:4d}) pos=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:5.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw:6d} act={sj.action:08x}")
    if sj.pos[0] >= 3060 or sj.pos[1] >= 195:
        print(f"*** REACHED TOP OF RAMP AT r={177+k}!! pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} ***")
        break
