import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 129): gj.step_game(pus[116446 + r])
for r in range(129, 138): gj.step_game(GamePad(pus[116446 + r].button, -128, -128))
for r in range(138, 154):
    p = pus[116446 + r]
    gj.step_game(GamePad(p.button, -108, -67) if r <= 146 else GamePad(p.button, -128, -128))
gj.step_game(GamePad(0xc000, -48, -29))
for r in range(155, 165): gj.step_game(GamePad(0xc000 if r < 164 else 0x0000, -128, -128))
st164 = jp_gen.copy(gj)

# 1) TRUE max reach of yaw=-8192 with optimal lateral air-steering + Jump-Kick (fixing fv < 28.0!)
print("=== 1) TRUE max reach of yaw=-8192 (fv0 = 51.1, 53.0, 55.0, 58.0, 62.0) with optimal lateral drift + Jump-Kick ===")
# Remember: in ACT_DOUBLE_JUMP with yaw=-8192, camera looks roughly +z/-x:
# Earlier sweep showed:
#   deg=210 (-110,-64): pos=(-577.4, -968.0, 4750.1) fv=43.75  (max -x in DJ!)
#   deg=180 (-127,  0): pos=(-533.7, -968.0, 4527.2) fv=31.91  (strong -x AND -z!)
#   deg=150 (-110, 63): pos=(-514.5, -968.0, 4403.4) fv=31.05
#   deg= 30 ( 110, 63): strong brake!
for fv0 in (51.1, 53.0, 55.0, 58.0, 62.0):
    best = None
    for s1 in ((-110, -64), (-127, -40), (-127, 0), (-110, 63)):
        for r_b in range(16, 33, 2):
            for s2 in ((110, 63), (64, 110), (0, 127), (-63, 110)):
                jp_gen.copy_to(st164, gj); sj.refresh_base()
                mb = sj.base + jp_core.JP["gMarioStates"]
                ctypes.c_float.from_address(mb + 0x54).value = float(fv0)
                for k in range(r_b):
                    gj.step_game(GamePad(0x8000, s1[0], s1[1]))
                k_cur = r_b
                while sj.fvel >= 27.9 and k_cur < 42:
                    gj.step_game(GamePad(0x8000, s2[0], s2[1]))
                    k_cur += 1
                if sj.fvel >= 27.9 or sj.pos[1] < -1115.0:
                    continue
                gj.step_game(GamePad(0xc000, -127, 0))
                if sj.action != 0x018008ac:
                    continue
                st_jk = jp_gen.copy(gj)
                for s3 in ((-127, 0), (-110, 63), (-63, 110), (-110, -64)):
                    jp_gen.copy_to(st_jk, gj); sj.refresh_base()
                    for k2 in range(1, 25):
                        gj.step_game(GamePad(0xc000, s3[0], s3[1]))
                        if sj.pos[1] <= -1115.5:
                            landed = (abs(sj.pos[1] - (-1116.0)) < 0.6 and sj.pos[0] < -1180.0 and sj.pos[2] >= 4590.0)
                            cand = (1 if landed else 0, -sj.pos[0], round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), round(sj.fvel,2), k_cur+k2, s1, r_b, s2, s3)
                            if best is None or cand > best:
                                best = cand
                            break
    print(f"  fv0={fv0:4.1f} -> {best}")

# 2) Check WHAT happened in JP vs US on r=147 across DIFFERENT actions (ACT_JUMP, ACT_DOUBLE_JUMP, ACT_DIVE, ACT_JUMP_KICK, ACT_SLIDE_KICK, ACT_FORWARD_ROLLOUT) at yaw=-10788!
print("\n=== 2) Check which airborne actions preserve fv at (357,-996,3929) @ yaw=-10788 on JP! ===")
for name, act in [
    ("ACT_JUMP", 0x03000880),
    ("ACT_DOUBLE_JUMP", 0x03000881),
    ("ACT_TRIPLE_JUMP", 0x01000882),
    ("ACT_FREEFALL", 0x0100088c),
    ("ACT_DIVE", 0x0188088a),
    ("ACT_FORWARD_ROLLOUT", 0x010008a6),
    ("ACT_JUMP_KICK", 0x018008ac),
    ("ACT_SLIDE_KICK", 0x018008aa),
    ("ACT_LONG_JUMP", 0x03000888),
]:
    jp_gen.copy_to(st164, gj); sj.refresh_base()
    mb = sj.base + jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(mb + 0x3c).value = 357.0
    ctypes.c_float.from_address(mb + 0x40).value = -1020.0
    ctypes.c_float.from_address(mb + 0x44).value = 3929.0
    ctypes.c_float.from_address(mb + 0x4c).value = 0.0
    ctypes.c_float.from_address(mb + 0x54).value = 50.0
    ctypes.c_int16.from_address(mb + 0x2e).value = -10788
    ctypes.c_uint32.from_address(mb + 0x0c).value = act
    gj.step_game(GamePad(0x8000, -127, -78))
    print(f"  {name:20s} ({act:08x}): after 1f -> pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:5.2f} act={sj.action:08x}")
