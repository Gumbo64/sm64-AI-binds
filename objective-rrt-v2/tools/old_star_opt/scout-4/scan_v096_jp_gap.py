import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)

# Get US target t215 (on flat y=-1116 platform after crossing gap!) and verify US r=216..428 on JP!
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(116447 + 215): gu.step_game(pus[i])
t215 = (su.pos, su.yaw, su.fvel, su.action, ctypes.c_int16.from_address(su.base + jp_core.US["gLakituState"] + 0x5c).value)
print(f"US t215: pos=({t215[0][0]:.1f},{t215[0][1]:.1f},{t215[0][2]:.1f}) yaw={t215[1]} fv={t215[2]:.2f} act=0x{t215[3]:x} lak={t215[4]}")

# Checkpoint JP at r=120!
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 121): gj.step_game(pus[116446 + r])
st120 = jp_gen.copy(gj)
print(f"JP st120: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} yaw={sj.yaw}")

# Wait: what direction stick moves toward (-1205, 4619) from (357, 3929)?
# In US, r=165..195 uses stick (-126, -67) -> moves in (-X, +Z) toward (-1205, 4619)!
# And from (922, 3105) to (357, 3929), US r=135..140 uses stick (-125, -108)!
# Let's scan clean JP moves from r=120:
# Run/turn toward (357, 3929) on y=-1116, do Jump1 (short A hop!) -> land -> Double Jump (long A!) -> Kick (B) -> land on y=-1116 past x=-1100!
# Also try: Jump1 -> Double Jump -> Triple Jump (highest jump + 48 fvel!) -> Dive/Kick!
best = (1e9, None)
hits = []

# Note: from r=120..136, US is turning from yaw=-1534 to yaw=-10788 on flat y=-1116!
# Checkpoint at r=135 (pos=(737.7, -1116.0, 3760.5), fv=34.6, yaw=-9224 -> ALREADY facing (-X, +Z)!)
for r in range(121, 136): gj.step_game(pus[116446 + r])
st135 = jp_gen.copy(gj)
print(f"JP st135: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} yaw={sj.yaw}")

# Scan from st135: wait/run w frames with stick (sx, sy), then:
# Mode A: Jump1 (1f A) -> wait till land -> Double Jump (hold A 25f) -> Kick (B)
# Mode B: Long Jump (Z+A) -> land? No, gap is 1708u!
# Mode C: Dive (B) -> Rollout (A) -> land -> Double Jump -> Kick! (Just like US, EXCEPT curving away from the corner wall at (357, 3929)!!)
print("\nScanning Mode A (Jump1 -> DoubleJump -> Kick) & Mode C (Dive-Rollout avoiding wall -> DoubleJump -> Kick) from st135:")
for sx, sy in ((-127, -78), (-127, -50), (-127, -30), (-127, -100), (-127, -120), (-100, -127)):
    for w in range(0, 12):
        # Mode A: run w frames, 1f A (short single jump), then wait for land (y==-1116), immediately hold A (double jump) + kick at peak/descent!
        for j1_len in (1, 3, 6):
            for kick_after in (24, 28, 31, 34):
                jp_gen.copy_to(st135, gj); sj.refresh_base()
                landed1 = False; dj_f = None; landed2 = None
                for k in range(105):
                    if k < w: pd = GamePad(0, sx, sy)
                    elif k < w + j1_len: pd = GamePad(0x8000, sx, sy)
                    elif not landed1:
                        pd = GamePad(0, sx, sy)
                    elif dj_f is None:
                        dj_f = k
                        pd = GamePad(0x8000, -126, -65)
                    elif k == dj_f + kick_after:
                        pd = GamePad(0xC000, -126, -65)
                    elif k < dj_f + kick_after:
                        pd = GamePad(0x8000, -126, -65)
                    else:
                        pd = GamePad(0, -126, -65)
                    gj.step_game(pd)
                    if k >= w + j1_len + 4 and not landed1 and sj.pos[1] <= -1115.5 and (sj.action & 0x800) == 0:
                        landed1 = True
                    if dj_f is not None and k > dj_f + 10 and sj.pos[1] <= -1115.5 and sj.pos[0] < -900.0 and (sj.action & 0x800) == 0:
                        landed2 = (k, sj.pos, sj.fvel, sj.yaw, sj.action)
                        break
                if landed2 is not None:
                    d_t = math.dist(landed2[1], t215[0])
                    hits.append((135 + landed2[0], d_t, "A", (sx, sy, w, j1_len, kick_after), landed2))

    # Mode C: Dive on frame w (0x4000), rollout on w+1 (0x8000) -> land -> Double Jump -> Kick!
    for w in range(0, 8):
        for kick_after in (24, 28, 31, 34):
            jp_gen.copy_to(st135, gj); sj.refresh_base()
            landed1 = False; dj_f = None; landed2 = None
            for k in range(105):
                if k < w: pd = GamePad(0, sx, sy)
                elif k == w: pd = GamePad(0x4000, sx, sy)
                elif k == w + 1: pd = GamePad(0x8000, sx, sy)
                elif not landed1: pd = GamePad(0, sx, sy)
                elif dj_f is None:
                    dj_f = k
                    pd = GamePad(0x8000, -126, -65)
                elif k == dj_f + kick_after:
                    pd = GamePad(0xC000, -126, -65)
                elif k < dj_f + kick_after:
                    pd = GamePad(0x8000, -126, -65)
                else:
                    pd = GamePad(0, -126, -65)
                gj.step_game(pd)
                if k >= w + 6 and not landed1 and sj.pos[1] <= -1115.5 and (sj.action & 0x800) == 0:
                    landed1 = True
                if dj_f is not None and k > dj_f + 10 and sj.pos[1] <= -1115.5 and sj.pos[0] < -900.0 and (sj.action & 0x800) == 0:
                    landed2 = (k, sj.pos, sj.fvel, sj.yaw, sj.action)
                    break
            if landed2 is not None:
                d_t = math.dist(landed2[1], t215[0])
                hits.append((135 + landed2[0], d_t, "C", (sx, sy, w, kick_after), landed2))

hits.sort(key=lambda x: (x[0], x[1]))
print(f"\nFOUND {len(hits)} CLEAN JP GAP-CROSSINGS!! Top 12 FASTEST:")
for r_land, d_t, mode, params, l2 in hits[:12]:
    print(f"  r_land={r_land:3d} (US r=211 -> {r_land-211:+d}f!!) d_t215={d_t:6.1f} mode={mode} {params} pos=({l2[1][0]:.1f},{l2[1][1]:.1f},{l2[1][2]:.1f}) fv={l2[2]:.1f} yaw={l2[3]} act=0x{l2[4]:x}")
