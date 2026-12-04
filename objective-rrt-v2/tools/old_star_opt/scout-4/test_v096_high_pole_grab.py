import sys, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 189): gj.step_game(p96_opt[143101 + r])
st188 = jp_gen.copy(gj)

# Test SIDE FLIP / BACKFLIP / JUMP from r=189..195 toward pole (2680, 295)!
# Note: Backflip = crouch (Z) at low speed + A -> vy=62, moves BACKWARDS (-yaw) at fv=-16!
# Side flip = reverse stick (enter ACT_TURNING_AROUND 0x00000443) + A -> vy=62, moves in new direction!
# Simple ACT_JUMP (0x8000 only — NOT 0xc000!) from r=193/194 has vy=42+fv/4 = 44..50 AND -2 gravity holding A -> rises +400u!!
hits = []
# 1) Test pure ACT_JUMP (0x8000 holding A -> -2 gravity!! v096_opt pressed 0xc000 which did ACT_DIVE with -4 gravity!!)
print("=== 1) Test pure ACT_JUMP (0x8000 holding A, -2 gravity!) from r=189..195 ===")
for r_j in range(189, 196):
    for deg in range(0, 360, 12):
        sx = int(round(127 * math.cos(math.radians(deg))))
        sy = int(round(127 * math.sin(math.radians(deg))))
        jp_gen.copy_to(st188, gj); sj.refresh_base()
        for r in range(189, r_j): gj.step_game(p96_opt[143101 + r])
        for k in range(1, 35):
            gj.step_game(GamePad(0x8000, sx, sy))
            if sj.action in (0x00100341, 0x00100342, 0x00100343):
                r_grab = r_j + k - 1
                est_486 = r_grab + 12 + max(0, (486.7 - sj.pos[1]) / 8.0)
                hits.append((est_486, "JUMP", r_grab, round(sj.pos[1],1), r_j, deg, (sx, sy)))
                break
            if sj.pos[1] < -200: break

# 2) Test BACKFLIP (Z + A at low speed, turning to face AWAY from pole -> yaw ~ -26000!) and SIDE FLIP (stick opposite yaw -> 0x443 -> A)!
print("=== 2) Test SIDE FLIP (reverse stick -> ACT_TURNING_AROUND -> A) from r=189..195 ===")
for r_sf in range(189, 196):
    for deg1 in range(0, 360, 30):
        sx1 = int(round(127 * math.cos(math.radians(deg1))))
        sy1 = int(round(127 * math.sin(math.radians(deg1))))
        jp_gen.copy_to(st188, gj); sj.refresh_base()
        for r in range(189, r_sf): gj.step_game(p96_opt[143101 + r])
        # Hold (sx1, sy1) for 1..4f until ACT_TURNING_AROUND (0x00000443)
        sf_r = None
        for k1 in range(1, 6):
            gj.step_game(GamePad(0, sx1, sy1))
            if sj.action == 0x00000443:
                sf_r = r_sf + k1
                break
        if sf_r is None: continue
        st_sf = jp_gen.copy(gj)
        for deg2 in range(0, 360, 20):
            sx2 = int(round(127 * math.cos(math.radians(deg2))))
            sy2 = int(round(127 * math.sin(math.radians(deg2))))
            jp_gen.copy_to(st_sf, gj); sj.refresh_base()
            for k2 in range(1, 35):
                gj.step_game(GamePad(0x8000, sx2, sy2))
                if sj.action in (0x00100341, 0x00100342, 0x00100343):
                    r_grab = sf_r + k2 - 1
                    est_486 = r_grab + 12 + max(0, (486.7 - sj.pos[1]) / 8.0)
                    hits.append((est_486, "SIDEFLIP", r_grab, round(sj.pos[1],1), r_sf, deg1, (sx2, sy2)))
                    break
                if sj.pos[1] < -200: break

hits.sort()
print(f"\nFOUND {len(hits)} HIGHER/FASTER POLE GRABS (vs v096_opt est_r486=249)!!")
for h in hits[:15]:
    print(f"  est_r486={h[0]:5.1f} (vs 249: {h[0]-249:+5.1f}f!!) | {h[1]:8s} grab@r={h[2]} y={h[3]:5.1f} | r0={h[4]} d={h[5]} s={h[6]}")
