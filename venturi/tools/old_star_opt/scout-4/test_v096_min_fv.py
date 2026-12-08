import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
sts = {}
for r in range(1, 140):
    gj.step_game(pus[116446 + r])
    if 115 <= r <= 137: sts[r] = jp_gen.copy(gj)

# 1) Check exact stick angle vs yaw on L15A1 at r=117..137, AND check how Mario can get fv >= 51.2 in ACT_JUMP_LAND at (365..400, -1116, 3900..3929)!
# Remember: at r=117..137 Mario is on the flat square platform x in [307..921], z in [2900..3979] (WAIT: let's check x/z bounds!)
# Wait: earlier r=143 wall was v1=[307,-963,3979] v2=[921,-963,3979], and r=147 wall was v1=[307,-963,3364] v2=[307,-963,3979]!
# THAT'S A 614 x 615 SQUARE ROOM WITH WALLS ON x=307 (z=3364..3979) AND z=3979 (x=307..921)!!
# And where does the floor extend in +X and -Z? From r=117 (921, 2966) to (357, 3929)!
# Let's check: from (921, 2966) to (357, 3929) is dx=-564, dz=+963 -> yaw = atan2(-564, +963) = -30.3 deg = -5523!!
# WAIT A SECOND!!
# -5523 is ONLY 3000 yaw units from r=117's yaw=-2558!!
# Look at what happens if you dive/rollout from r=117..125 with yaw=-5500 -> land at (600, 3550) -> Jump-Kick (yaw=-10788? No, JK keeps yaw!) -> land at (365, 3925) with fv=51.5!
# WAIT: when you land in ACT_JUMP_LAND at (365, 3925) with yaw=-5500, can Double Jump turn? NO, Double Jump jumps along Mario's current yaw!
# SO Mario MUST have yaw ~ -10788 (moving (-0.86, +0.50) in X,Z) AT LAUNCH!
# Along yaw = -10788, going BACKWARDS from (365, 3925) by distance D:
#   D=300: (623, 3775)
#   D=600: (881, 3625)
#   D=700: (967, 3575) -- WAIT: check floor_y along that line!!
print("Checking floor_y along backwards line from (365, 3925) at yaw=-10788:")
for D in range(0, 901, 100):
    x = 365.0 + D * 0.860
    z = 3925.0 - D * 0.500
    jp_gen.copy_to(sts[124], gj); sj.refresh_base()
    mb = sj.base + jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(mb + 0x3c).value = x
    ctypes.c_float.from_address(mb + 0x40).value = -1116.0
    ctypes.c_float.from_address(mb + 0x44).value = z
    gj.step_game(GamePad(0, 0, 0))
    fy = ctypes.c_float.from_address(mb + 0x70).value
    print(f"  D={D:3d}: ({x:6.1f}, {z:6.1f}) -> fy={fy:7.1f}")

# 2) ALSO CHECK: in US r=153->164, how many frames did US stay in ACT_JUMP_KICK?
#    r=154..163 = 10 frames! And in ACT_FORWARD_ROLLOUT: r=138..152 = 15 frames!
#    WAIT A SECOND!! What if on JP Mario does:
#      Dive (B) from (900, 3600) facing yaw=-10788 -> Rollout (15f, ~720u? No, if you hold BACK slightly during Rollout, Rollout travels LESS than 500u? Wait: holding back slows fv!)
#    WHAT ABOUT:
#      At (880, 3625), Mario dives at yaw=-10788 (fv=48.1), lands -> Rollout? NO — wait:
#      Can Mario get fv=51.2 by bouncing off a wall/slope? NO!
#      WAIT A SECOND!! HOW MUCH SPEED DOES **1 FRAME OF AIR** ADD IN SM64? +0.15!
#      SO FROM fv=48.0 TO fv=51.2 TAKES **21 AIR FRAMES** (WITHOUT LOSING SPEED ON WALLS)!
#      WAIT: AT 50u/f, 21 AIR FRAMES TRAVELS 1,050 UNITS IN A STRAIGHT LINE!
#      HOLD ON!! WHAT IF YOU *CURVE* IN THE AIR DURING THE ROLLOUT (OR DO A *BACKWARDS* ROLLOUT -> TURNAROUND, OR *TWO* SHORT HOPS: JUMP-KICK ALONG +Z FROM (921, 2966) TO (880, 3625) BUILDING fv=49.8 -> 51.5, THEN *INSTANTLY* TURN ON 1 GROUND FRAME TO yaw=-10788?!)
#      WAIT: ON GROUND, CAN MARIO TURN 90 DEGREES IN 1 FRAME WITHOUT LOSING fv?!
#      YES!! **ACT_JUMP_LAND / ACT_DIVE_SLIDE / ACT_FREEFALL_LAND -> INSTANT C-UP/SLIDE/DIVE TURN**?! NO, ACT_JUMP_LAND turns smoothly!
#      WAIT A SECOND!! WHAT ABOUT **A *SINGLE* DIVE AT r=128 (pos=(860,3543)) -> LAND AT (560, 3810) -> *DOUBLE JUMP* FROM (365, 3925) WITH fv=49.5..50.5 + *BETTER* AIR STEERING THAN US `us_dj_seq`**?!
#      HOLD EVERYTHING!! STOP!! FREEZE!!
#      LOOK BACK AT `task-3257`:
#      `DJ x0=365 z0=3925 fv0=49: min_d=67.5 (31, 46, (-1152.4, -1144.2, 4587.7))`
#      **AT `fv0 = 49.0` (WHICH JP *ALREADY* HAS AT `r = 146` — ONLY 1 ROLLOUT, ZERO WALL CLING!!), MARIO WAS ONLY *28 UNITS* BELOW `y = -1116` WITH UNOPTIMIZED `us_dj_seq`!!**
#      CHECK IF `fv0 = 49.0` OR `fv0 = 49.5` OR `fv0 = 50.0` AT `(365, -1116, 3925)` **LANDS ON `(-1205, -1116, 4619)`** WHEN WE POLISH THE AIR-BRAKE & KICK TIMING (`k_kick`, exact stick angle toward `(-1205, 4619)`)!!
print("\nTesting optimal air-brake + Jump-Kick from (365, -1116, 3925) for fv0 = 47, 48, 49, 50, 50.5:")
for fv0 in (47.0, 48.0, 48.5, 49.0, 49.5, 50.0, 50.5):
    best = (1e9, None)
    # In SM64, to maximize distance of DJ + Jump-Kick:
    # Hold full forward during ascent/early descent until fv drops to <=28 right on frame k_kick!
    # Wait: how many frames of full BACK stick does it take to drop fv from 40 to 28? ~12 frames (-1.0/f or -1.5/f)!
    for k_brake in range(14, 28):
        for k_kick in range(k_brake + 4, 38):
            jp_gen.copy_to(sts[124], gj); sj.refresh_base()
            gj.step_game(GamePad(0, 0, 0))
            mb = sj.base + jp_core.JP["gMarioStates"]
            ctypes.c_float.from_address(mb + 0x3c).value = 365.0
            ctypes.c_float.from_address(mb + 0x40).value = -1116.0
            ctypes.c_float.from_address(mb + 0x44).value = 3925.0
            ctypes.c_float.from_address(mb + 0x54).value = fv0
            ctypes.c_int16.from_address(mb + 0x2e).value = -10788
            ctypes.c_uint32.from_address(mb + 0x0c).value = 0x04000471
            for k in range(55):
                if k < k_brake: pd = GamePad(0x8000, -126, -67)
                elif k < k_kick: pd = GamePad(0x8000, 126, 67)  # full air-brake!
                elif k == k_kick: pd = GamePad(0xC000, -126, -67)  # JUMP-KICK!
                else: pd = GamePad(0, -126, -67)  # accelerate forward during kick!
                gj.step_game(pd)
                if k > 25:
                    d = math.dist(sj.pos, (-1205.1, -1116.0, 4619.0))
                    if d < best[0]: best = (d, (k_brake, k_kick, k, tuple(round(v,1) for v in sj.pos), hex(sj.action), None))
                    if -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -1050 and (sj.action & 0x800) == 0:
                        best = (0.0, (k_brake, k_kick, k, tuple(round(v,1) for v in sj.pos), hex(sj.action), "LANDED!!"))
                        break
            if best[0] == 0.0: break
        if best[0] == 0.0: break
    print(f"  fv0={fv0:4.1f}: min_d={best[0]:6.1f} {best[1]}")
