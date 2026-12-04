import sys, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 184): gj.step_game(p96_opt[143101 + r])
st183 = jp_gen.copy(gj)
print(f"st183: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")

# Check what stick turns yaw UP (+512/f, i.e., 17208 -> 17720 -> toward -z edge z=85.0!) in ACT_DIVE_SLIDE!
print("\n=== Check which stick keeps yaw > 16800 (hugging z=85.0 edge!) ===")
for sx, sy in [(127, 127), (0, 127), (-127, 127), (-127, 0), (-127, -127), (0, -127), (127, -127), (127, 0)]:
    jp_gen.copy_to(st183, gj); sj.refresh_base()
    gj.step_game(GamePad(0, sx, sy))
    print(f"  s=({sx:4d},{sy:4d}) -> r=184: pos=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:5.1f}) yaw={sj.yaw:6d} act={sj.action:08x}")

# Run greedy z=85 edge boost from st183 ALL THE WAY TO x=3089, y=+214!
print("\n=== Greedy z=85.0 edge dive-boost from st183 up to (3089, +214, 85)!! ===")
jp_gen.copy_to(st183, gj); sj.refresh_base()
# On ACT_DIVE_SLIDE, pick stick that enters ACT_FREEFALL (0x0100088c) with max x & yaw >= 16700;
# On ACT_FREEFALL, press B (0x4000, 126, -28) to boost fv -> 48.0!
pads_ramp = []
for k in range(1, 25):
    if sj.action == 0x0100088c:
        # Try B-boost sticks to land back in ACT_DIVE_SLIDE at z=85 with max x!
        st_cur = jp_gen.copy(gj)
        best = None
        for sx, sy in [(126, -28), (127, 0), (127, 40), (127, -80), (0, -127), (80, -100)]:
            jp_gen.copy_to(st_cur, gj); sj.refresh_base()
            gj.step_game(GamePad(0x4000, sx, sy))
            if sj.action == 0x00880456 and sj.pos[1] > -200:
                cand = (sj.pos[0], sj.fvel, (sx, sy))
                if best is None or cand > best: best = cand
        if best is None:
            print("  Lost ramp on FREEFALL!")
            break
        jp_gen.copy_to(st_cur, gj); sj.refresh_base()
        p = GamePad(0x4000, best[2][0], best[2][1])
        gj.step_game(p)
        pads_ramp.append(p)
    else:
        st_cur = jp_gen.copy(gj)
        best = None
        for sx, sy in [(127, 127), (0, 127), (-127, 127), (-127, 0), (-127, -127), (0, -127), (127, -127), (127, 0), (70, 26), (-128, -29)]:
            jp_gen.copy_to(st_cur, gj); sj.refresh_base()
            gj.step_game(GamePad(0x0000, sx, sy))
            if sj.action == 0x0100088c and sj.pos[1] > -200 and sj.pos[2] <= 86.0:
                cand = (1 if sj.yaw >= 16700 else 0, sj.pos[0], sj.yaw, (sx, sy))
                if best is None or cand > best: best = cand
        if best is None:
            print("  No FREEFALL edge step! Checking rollout / max y...")
            break
        jp_gen.copy_to(st_cur, gj); sj.refresh_base()
        p = GamePad(0x0000, best[3][0], best[3][1])
        gj.step_game(p)
        pads_ramp.append(p)
    print(f"  r={183+k:3d} btn={p.button:04x} s=({p.stick_x:4d},{p.stick_y:4d}) pos=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:5.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw:6d} act={sj.action:08x}")
    if sj.pos[0] > 3070:
        break
