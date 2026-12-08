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
for r in range(1, 136):
    gj.step_game(pus[116446 + r])
    if 115 <= r <= 134: sts[r] = jp_gen.copy(gj)

us_dj_seq = [pus[116446 + r] for r in range(165, 215)]

# 1) Quick pure test: DJ with fv=51.5, 52.0, 52.5 from (370, -1116, 3920) + us_dj_seq (with kick at k=31..35)!
print("=== Pure test: DJ fv=51..53 from (370,-1116,3920) ===")
for x0, z0, fv0 in [(365, 3925, 51.2), (370, 3920, 51.5), (380, 3915, 52.0), (400, 3900, 52.5), (370, 3920, 52.5)]:
    best = (1e9, None)
    for k_kick in (31, 32, 33, 34, 35):
        jp_gen.copy_to(sts[124], gj); sj.refresh_base()
        gj.step_game(GamePad(0, 0, 0))
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = float(x0)
        ctypes.c_float.from_address(mb + 0x40).value = -1116.0
        ctypes.c_float.from_address(mb + 0x44).value = float(z0)
        ctypes.c_float.from_address(mb + 0x54).value = float(fv0)
        ctypes.c_int16.from_address(mb + 0x2e).value = -10788
        ctypes.c_uint32.from_address(mb + 0x0c).value = 0x04000471
        for k in range(55):
            pd0 = us_dj_seq[min(k, len(us_dj_seq) - 1)]
            b = 0x8000 if k < k_kick else (0xC000 if k == k_kick else 0)
            gj.step_game(GamePad(b, pd0.stick_x, pd0.stick_y))
            if k > 25:
                d = math.dist(sj.pos, (-1205.1, -1116.0, 4619.0))
                if d < best[0]: best = (d, (k_kick, k, tuple(round(v,1) for v in sj.pos), hex(sj.action), None))
                if -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -1050 and (sj.action & 0x800) == 0:
                    best = (0.0, (k_kick, k, tuple(round(v,1) for v in sj.pos), hex(sj.action), "LANDED!!"))
                    break
        if best[0] == 0.0: break
    print(f"  DJ x0={x0} z0={z0} fv0={fv0}: min_d={best[0]:6.1f} {best[1]}")

# 2) REAL ZERO-RAM-EDIT scan from sts[117..125] (where fv=49.8 in ACT_DIVE_SLIDE / ACT_JUMP_LAND!):
#    Note: Mario's yaw at r=117 is -2558 (moving +Z!), while (365, 3925) is (-X, +Z) (yaw ~ -10788)!
#    So Mario needs to turn from yaw=-2558 to yaw=-10788 BEFORE the final Dive-Rollout -> Jump-Kick -> Double Jump!
#    Wait: how fast can Mario keep fv=50+ while turning?
#    -> At r=117 (921, 2966), do Dive-Slide / Rollout / Ground-Dive-Hop turning toward (-X, +Z), so by (800, 3650) yaw=-10788 & fv=50+,
#       then Rollout (15f, ~750u -> lands at (400, 3900)!) -> Jump-Kick (10f, wait: 10f*50 = 500u!) -> Double Jump at (365, 3925) with fv=52+!!
#    Let's check Rollout + Jump-Kick total distance: 15f + 10f = 25f * 50u/f = 1,250u!
#    Distance from r=117 (921, 2966) to (365, 3925) is 1,108u!!
#    SO STARTING ROLLOUT AT r=118 (steering toward (365, 3925)!) -> LANDING AT (600, 3650) -> JUMP-KICK -> LANDING AT (365, 3925) WITH fv=52+ -> DOUBLE JUMP!
print("\n=== REAL ZERO-RAM-EDIT Rollout -> Jump-Kick -> Double Jump from r=117..126 ===")
# First check what yaw/stick at r=117..125 turns Mario toward (-X, +Z) while keeping fv >= 48!
hits = []
best_r = (1e9, None)
for r_s in (117, 118, 119, 120, 121, 122, 123, 124):
    for sx1, sy1 in ((-127, -100), (-127, -127), (-100, -127), (-80, -127), (-127, -80), (-127, -60)):
        for sx2, sy2 in ((-127, -78), (-127, -65), (-127, -50), (-127, -90)):
            for n_pre in (0, 1, 2, 3, 4):
                jp_gen.copy_to(sts[r_s], gj); sj.refresh_base()
                # Release A/B for 1f if needed, or dive-rollout directly!
                phase = 0; t0 = 0; dj_idx = 0; launch_info = None
                for k in range(105):
                    if phase == 0:
                        # Steer on ground for n_pre frames, then Dive (if not diving) -> Rollout!
                        if k < n_pre:
                            pd = GamePad(0, sx1, sy1)
                        elif sj.action == 0x00880456:  # ACT_DIVE_SLIDE -> press A for rollout!
                            pd = GamePad(0x8000, sx1, sy1); phase = 1; t0 = k
                        else:
                            pd = GamePad(0x4000, sx1, sy1)
                    elif phase == 1:
                        # In Rollout (hold A+B or stick forward to build fv=50+!)
                        pd = GamePad(0xC000 if k < t0 + 12 else 0, sx1, sy1)
                        if k >= t0 + 8 and -1120 <= sj.pos[1] <= -1110 and (sj.action & 0x800) == 0:
                            # Landed from Rollout! Do Jump-Kick (0xC000 if prev A=0!)
                            phase = 2; t0 = k
                            pd = GamePad(0xC000, sx2, sy2)
                    elif phase == 2:
                        # In Jump-Kick (builds fv to 51-52+!)
                        pd = GamePad(0xC000 if k < t0 + 7 else 0, sx2, sy2)
                        if k >= t0 + 5 and -1120 <= sj.pos[1] <= -1110 and (sj.action & 0x800) == 0:
                            # Landed in ACT_JUMP_LAND! Launch DOUBLE JUMP with us_dj_seq!
                            phase = 3; launch_info = (r_s + k, tuple(round(v,1) for v in sj.pos), round(sj.fvel,1), sj.yaw, hex(sj.action))
                            pd = us_dj_seq[0]; dj_idx = 1
                    else:
                        pd = us_dj_seq[dj_idx] if dj_idx < len(us_dj_seq) else GamePad(0, -126, -67)
                        dj_idx += 1
                    gj.step_game(pd)
                    if phase == 3 and dj_idx > 25:
                        d = math.dist(sj.pos, (-1205.1, -1116.0, 4619.0))
                        if d < best_r[0]:
                            best_r = (d, (r_s, n_pre, (sx1,sy1), (sx2,sy2), launch_info, r_s+k, tuple(round(v,1) for v in sj.pos), hex(sj.action)))
                        if -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -1050 and (sj.action & 0x800) == 0:
                            hits.append((r_s + k, r_s, n_pre, (sx1,sy1), (sx2,sy2), launch_info, tuple(round(v,1) for v in sj.pos)))
                            break

print(f"FOUND {len(hits)} REAL ZERO-RAM-EDIT JP LANDINGS!! Best approach: d={best_r[0]:.1f} {best_r[1]}")
for h in sorted(hits)[:10]:
    print(f"  *** r_land={h[0]:3d} (US 211 -> {h[0]-211:+d}f!!) launch={h[5]} land={h[6]} ***")
