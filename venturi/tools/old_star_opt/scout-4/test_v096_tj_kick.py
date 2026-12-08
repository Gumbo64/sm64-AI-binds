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
    if 116 <= r <= 138: sts[r] = jp_gen.copy(gj)

# US exact air-brake + jump-kick sequence from r=165..215!
us_dj_seq = [pus[116446 + r] for r in range(165, 215)]

# 1) Pure test: TRIPLE JUMP (ACT_DOUBLE_JUMP_LAND 0x04000472) + us_dj_seq (with kick at k=31..38)!
print("=== Pure test: TRIPLE JUMP + US air-brake + Jump-Kick ===")
for x0, z0, fv0 in [(380, 3915, 32), (400, 3900, 32), (420, 3890, 38), (440, 3875, 42), (460, 3860, 48), (480, 3850, 48)]:
    best = (1e9, None)
    for k_kick in (31, 33, 35, 37, 39):
        jp_gen.copy_to(sts[124], gj); sj.refresh_base()
        gj.step_game(GamePad(0, 0, 0))
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = float(x0)
        ctypes.c_float.from_address(mb + 0x40).value = -1116.0
        ctypes.c_float.from_address(mb + 0x44).value = float(z0)
        ctypes.c_float.from_address(mb + 0x54).value = float(fv0)
        ctypes.c_int16.from_address(mb + 0x2e).value = -10788
        ctypes.c_uint32.from_address(mb + 0x0c).value = 0x04000472
        land = None
        for k in range(55):
            # Use us_dj_seq stick! Press B at k_kick (after slowing fv<=28!)
            pd0 = us_dj_seq[min(k, len(us_dj_seq) - 1)]
            if k < k_kick: b = 0x8000
            elif k == k_kick: b = 0xC000
            else: b = 0
            gj.step_game(GamePad(b, pd0.stick_x, pd0.stick_y))
            if k > 20:
                d = math.dist(sj.pos, (-1205.1, -1116.0, 4619.0))
                if d < best[0]: best = (d, (k_kick, k, tuple(round(v,1) for v in sj.pos), hex(sj.action), None))
                if -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -950 and (sj.action & 0x800) == 0:
                    best = (0.0, (k_kick, k, tuple(round(v,1) for v in sj.pos), hex(sj.action), "LANDED!!"))
                    break
        if best[0] == 0.0: break
    print(f"  TJ x0={x0} z0={z0} fv0={fv0}: min_d={best[0]:6.1f} {best[1]}")

# 2) Pure test: DOUBLE JUMP (0x04000471) with fv0=48..50 + kick timing k_kick=28..34!
print("\n=== Pure test: DOUBLE JUMP fv=48..50 + optimal kick timing ===")
for x0, z0, fv0 in [(380, 3915, 48), (400, 3900, 48), (420, 3890, 48), (380, 3915, 50), (365, 3925, 49)]:
    best = (1e9, None)
    for k_kick in (28, 29, 30, 31, 32, 33, 34):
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
            if k > 20:
                d = math.dist(sj.pos, (-1205.1, -1116.0, 4619.0))
                if d < best[0]: best = (d, (k_kick, k, tuple(round(v,1) for v in sj.pos), hex(sj.action), None))
                if -1120 <= sj.pos[1] <= -1110 and sj.pos[0] < -950 and (sj.action & 0x800) == 0:
                    best = (0.0, (k_kick, k, tuple(round(v,1) for v in sj.pos), hex(sj.action), "LANDED!!"))
                    break
        if best[0] == 0.0: break
    print(f"  DJ x0={x0} z0={z0} fv0={fv0}: min_d={best[0]:6.1f} {best[1]}")
