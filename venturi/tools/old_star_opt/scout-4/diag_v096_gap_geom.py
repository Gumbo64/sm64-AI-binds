import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)

# 1) Print how v096_opt.m64 (723f) crossed from L15A1 start to (-5739, -885, 4954)!
print("v096_opt.m64 (723f) trajectory highlights:")
for i in range(143102, len(p96_opt)):
    gj.step_game(p96_opt[i])
    r = i - 143101
    if r % 35 == 0 or (sj.pos[0] < 400 and sj.pos[0] > -1300 and r % 10 == 0):
        print(f"  opt r={r:3d}: pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:7.1f}) fv={sj.fvel:5.1f} a=0x{sj.action:x} st={sj.stars}")
    if sj.stars >= 92:
        print(f"  opt STAR at r={r}! pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f})")
        break

# 2) Check why US r=146->147 hit (357, 3929) & test starting Dive-Rollout EARLIER at r=120..136!
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
sts = {}
for r in range(1, 140):
    gj.step_game(pus[116446 + r])
    if r >= 118: sts[r] = jp_gen.copy(gj)

# Test: from r_s in 120..136, hold stick toward (-1205, 4619), Dive -> Rollout -> land -> DoubleJump (or TripleJump!) -> Kick!
# Wait: print the BEST x/distance achieved at y >= -1116 across all attempts!
best_land = (1e9, None)
for r_s in range(118, 136):
    for sx, sy in ((-127, -75), (-127, -60), (-127, -40), (-127, -95), (-127, -110), (-100, -127)):
        for move in ("DR_DJ", "LJ_DJ", "RUN_DJ"):
            jp_gen.copy_to(sts[r_s], gj); sj.refresh_base()
            land1 = False; dj_k = None; hit_wall = False
            for k in range(110):
                if move == "DR_DJ":
                    if k == 0: pd = GamePad(0x4000, sx, sy)
                    elif k == 1: pd = GamePad(0x8000, sx, sy)
                    elif not land1: pd = GamePad(0, sx, sy)
                    elif dj_k is None: dj_k = k; pd = GamePad(0x8000, -126, -67)
                    elif k == dj_k + 31: pd = GamePad(0xC000, -126, -67)
                    elif k < dj_k + 31: pd = GamePad(0x8000, -126, -67)
                    else: pd = GamePad(0, -126, -67)
                elif move == "LJ_DJ":
                    if k == 0: pd = GamePad(0x2000, sx, sy)
                    elif k == 1: pd = GamePad(0xA000, sx, sy)
                    elif not land1: pd = GamePad(0, sx, sy)
                    elif dj_k is None: dj_k = k; pd = GamePad(0x8000, -126, -67)
                    elif k == dj_k + 31: pd = GamePad(0xC000, -126, -67)
                    elif k < dj_k + 31: pd = GamePad(0x8000, -126, -67)
                    else: pd = GamePad(0, -126, -67)
                else:
                    if k < 15: pd = GamePad(0, sx, sy)
                    elif k == 15: pd = GamePad(0x8000, sx, sy)
                    elif not land1: pd = GamePad(0, sx, sy)
                    elif dj_k is None: dj_k = k; pd = GamePad(0x8000, -126, -67)
                    elif k == dj_k + 31: pd = GamePad(0xC000, -126, -67)
                    elif k < dj_k + 31: pd = GamePad(0x8000, -126, -67)
                    else: pd = GamePad(0, -126, -67)
                gj.step_game(pd)
                if not land1 and k >= 6 and -1120 <= sj.pos[1] <= -1110 and (sj.action & 0x800) == 0:
                    land1 = True; l1 = (r_s + k, sj.pos, sj.fvel)
                if dj_k is not None and k > dj_k + 15:
                    d = math.dist(sj.pos, (-1205.1, -1116.0, 4619.0))
                    if d < best_land[0]:
                        best_land = (d, (r_s, move, sx, sy, l1, r_s + k, sj.pos, sj.fvel, sj.action))
                    if -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -1000 and (sj.action & 0x800) == 0:
                        print(f"  *** LANDED ON TARGET PLATFORM!! r={r_s+k} ({r_s+k-211:+d}f) {move} r_s={r_s} ({sx},{sy}) pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} ***")
                        break
print(f"\nClosest approach to (-1205.1,-1116.0,4619.0): d={best_land[0]:.1f} info={best_land[1]}")
