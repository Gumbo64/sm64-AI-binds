import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)

gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(116447 + 215): gu.step_game(pus[i])
t215 = (su.pos, su.yaw, su.fvel, su.action, ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value)

gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 136):
    gj.step_game(pus[116446 + r])
    if r == 124: st124 = jp_gen.copy(gj)
st135 = jp_gen.copy(gj)

# Note: at r=124, Mario is at (922, -1116, 3287) fv=45.3 yaw=-1022!
# What is the EXACT floor geometry between (922, 3287) and (-1205, 4619)?
# Check Mode 1: From st124, run/curve to (357, 3929) -> Jump1 -> DoubleJump -> TripleJump (or DoubleJump + Kick)!
# Wait: what stick direction aims from (922, 3287) to (-1205, 4619)?
# Let's check US camera angle at r=135..165! In US, stick (-126, -67) gave yaw=-10788 (moving (-0.86, +0.50) in (X,Z) -> toward (-1205, 4619)!!).
# Wait: at r=147, US hit the corner at (357, 3929) ONLY because Mario was diving straight into a wall/pillar!
# Let's check what happens if we tweak US r=135..165 to aim slightly to the side (+Z or -Z) so we don't hit the wall, OR do Jump1 -> DoubleJump -> Kick, OR Jump1 -> DJ -> TripleJump!
hits = []

# Test A: From st135, short Jump1 (or walk + Jump1) -> DoubleJump -> Kick, checking -1120 <= y <= -1110 and x < -1000!
for sx1, sy1 in ((-127, -75), (-127, -60), (-127, -90), (-127, -110), (-127, -45), (-110, -127)):
    for w in range(0, 18):
        for j1 in (1, 2, 4, 8):
            jp_gen.copy_to(st135, gj); sj.refresh_base()
            land1 = False; dj_k = None; land2 = None; min_d = 1e9
            for k in range(115):
                if k < w: pd = GamePad(0, sx1, sy1)
                elif k < w + j1: pd = GamePad(0x8000, sx1, sy1)
                elif not land1: pd = GamePad(0, sx1, sy1)
                elif dj_k is None:
                    dj_k = k; pd = GamePad(0x8000, -126, -67)
                elif k < dj_k + 31: pd = GamePad(0x8000, -126, -67)
                elif k == dj_k + 31: pd = GamePad(0xC000, -126, -67)
                else: pd = GamePad(0, -126, -67)
                gj.step_game(pd)
                if not land1 and k >= w + j1 + 3 and -1120 <= sj.pos[1] <= -1110 and (sj.action & 0x800) == 0:
                    land1 = True; l1_pos = sj.pos; l1_fv = sj.fvel
                if dj_k is not None and k > dj_k + 15:
                    d = math.dist(sj.pos, (-1205.1, -1116.0, 4619.0))
                    if d < min_d: min_d = d; best_p = (k, sj.pos, sj.fvel, sj.action)
                    if -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -900.0 and (sj.action & 0x800) == 0:
                        land2 = (k, sj.pos, sj.fvel, sj.yaw, sj.action)
                        break
            if land2 is not None:
                hits.append((135 + land2[0], math.dist(land2[1], t215[0]), "DJ", (sx1, sy1, w, j1), land2))

# Test B: From st124, Jump1 -> DoubleJump -> TRIPLE JUMP (highest & fastest jump in SM64!) -> Dive/Kick!
for sx1, sy1 in ((-127, -75), (-127, -95), (-127, -60), (-110, -110), (-100, -127)):
    for w in range(0, 14):
        jp_gen.copy_to(st124, gj); sj.refresh_base()
        stage = 0; tj_k = None; land3 = None; best_x = 9999
        for k in range(130):
            if k < w: pd = GamePad(0, sx1, sy1)
            elif stage == 0:
                pd = GamePad(0x8000, sx1, sy1); stage = 1; j_start = k
            elif stage == 1:
                pd = GamePad(0, sx1, sy1)
                if k >= j_start + 5 and -1120 <= sj.pos[1] <= -1110 and (sj.action & 0x800) == 0:
                    stage = 2
            elif stage == 2:
                pd = GamePad(0x8000, -126, -72); stage = 3; j_start = k
            elif stage == 3:
                pd = GamePad(0, -126, -72)
                if k >= j_start + 5 and -1120 <= sj.pos[1] <= -1110 and (sj.action & 0x800) == 0:
                    stage = 4
            elif stage == 4:
                pd = GamePad(0x8000, -126, -67); stage = 5; tj_k = k
            else:
                if k == tj_k + 34: pd = GamePad(0xC000, -126, -67)
                elif k < tj_k + 34: pd = GamePad(0x8000, -126, -67)
                else: pd = GamePad(0, -126, -67)
            gj.step_game(pd)
            if stage == 5 and k > tj_k + 15:
                if -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -900.0 and (sj.action & 0x800) == 0:
                    land3 = (k, sj.pos, sj.fvel, sj.yaw, sj.action)
                    break
        if land3 is not None:
            hits.append((124 + land3[0], math.dist(land3[1], t215[0]), "TJ", (sx1, sy1, w), land3))

hits.sort(key=lambda x: (x[0], x[1]))
print(f"FOUND {len(hits)} REAL y=-1116 GAP-CROSSINGS!! Top 15:")
for r_land, d_t, mode, params, l2 in hits[:15]:
    print(f"  r_land={r_land:3d} (US r=211 -> {r_land-211:+d}f!!) d_t215={d_t:6.1f} mode={mode} {params} pos=({l2[1][0]:.1f},{l2[1][1]:.1f},{l2[1][2]:.1f}) fv={l2[2]:.1f} yaw={l2[3]} act=0x{l2[4]:x}")
