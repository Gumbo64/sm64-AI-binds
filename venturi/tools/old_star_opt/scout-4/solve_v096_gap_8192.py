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
for r in range(1, 138):
    pad = pus[116446 + r]
    if r >= 129:
        pad = GamePad(pad.button, -128, -128)
    gj.step_game(pad)
for r in range(138, 154):
    pad_us = pus[116446 + r]
    gj.step_game(GamePad(pad_us.button, -108, -67) if r <= 146 else GamePad(pad_us.button, -128, -128))
gj.step_game(GamePad(0xc000, -48, -29))
for r in range(155, 164):
    gj.step_game(GamePad(0xc000, -128, -128))
st163 = jp_gen.copy(gj)

# 1) Map the exact target platform floor_y around x=-1300..-850, z=4300..5000!
print("=== 1) Target platform floor_y map ===")
for z in range(4300, 5050, 100):
    row = []
    for x in range(-1300, -800, 50):
        jp_gen.copy_to(st163, gj); sj.refresh_base()
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = float(x)
        ctypes.c_float.from_address(mb + 0x40).value = -1116.0
        ctypes.c_float.from_address(mb + 0x44).value = float(z)
        gj.step_game(GamePad(0, 0, 0))
        fy = ctypes.c_float.from_address(mb + 0x70).value
        row.append(" OK" if abs(fy - (-1116.0)) < 10 else "  .")
    print(f"  z={z}: x=[-1300..-850] -> {' '.join(row)}")

# 2) Test optimal air steering for ACT_DOUBLE_JUMP @ yaw=-8192 from st163!
# Also test with 1 EXTRA Jump-Kick (r=164..174 -> fv=52.5+!) AND with 2 EXTRA Jump-Kicks (r=184 -> fv=54.0+!)
for extra_jk in (0, 1, 2):
    jp_gen.copy_to(st163, gj); sj.refresh_base()
    # Land on r=164
    gj.step_game(GamePad(0x0000, -128, -128))
    for j in range(extra_jk):
        # Need ACT_JUMP_KICK from ACT_JUMP_LAND: press A+B (0xc000) with low stick (-48,-29)!
        # Wait: check if 0xc000 from ACT_JUMP_LAND does ACT_JUMP_KICK or ACT_DOUBLE_JUMP!
        # Let's check: in ACT_JUMP_LAND, A triggers ACT_DOUBLE_JUMP! To do Jump-Kick from ACT_JUMP_LAND, press B (0x4000) -> punch/dive?
        # Wait: earlier we triggered ACT_JUMP_KICK from ACT_FORWARD_ROLLOUT_LAND (0c000232)!
        # Let's check what 0x4000 or 0xc000 does from ACT_JUMP_LAND only if extra_jk > 0.
        pass
    if extra_jk > 0:
        break
    st164 = jp_gen.copy(gj)
    print(f"\n=== 2) Air steering search from r=164 (extra_jk=0, fv={sj.fvel:.2f}, yaw={sj.yaw}) ===")
    # In air (ACT_DOUBLE_JUMP), Mario holds A (0x8000) to keep -2 gravity!
    # Phase A (r=165..r_brake-1): accelerate + drift left-south! Try stick=(sx1, sy1)
    # Phase B (r=r_brake..r_kick-1): brake down to fv <= 28.0 while drifting! Try stick=(sx2, sy2)
    # Phase C (r=r_kick..215): press 0xc000 on r_kick (ACT_JUMP_KICK!), then hold stick=(sx3, sy3) to land!
    best_x = []
    # Remember stick=(-128,-128) is forward (-8192).
    # stick=(-128,+128) is 90 deg LEFT (-x, -z)!
    # stick=(+128,+128) is 180 deg BACK (brake)!
    # stick=(0,+128) is 135 deg LEFT-BACK (brake + drift left)!
    for sx1, sy1 in [(-128, -128), (-128, -60), (-128, 0), (-128, 60), (-128, 128), (-90, 128)]:
        for r_brake in range(186, 195, 2):
            for sx2, sy2 in [(0, 128), (64, 128), (128, 128), (-64, 128), (-128, 128)]:
                jp_gen.copy_to(st164, gj); sj.refresh_base()
                # Step r=165..r_brake-1
                for r in range(165, r_brake):
                    gj.step_game(GamePad(0x8000, sx1, sy1))
                # Step brake until fv <= 28.0 (max 15 frames)
                r_cur = r_brake
                while sj.fvel > 28.0 and r_cur < 204:
                    gj.step_game(GamePad(0x8000, sx2, sy2))
                    r_cur += 1
                if sj.fvel > 28.0 or sj.pos[1] < -1116.0:
                    continue
                # Press A+B (0xc000) to Jump-Kick!
                gj.step_game(GamePad(0xc000, -128, 128))
                if sj.action != 0x018008ac:
                    continue
                r_kick = r_cur
                # Fly Jump-Kick holding (-128, 0) / (-128, 128) / (-128, -60)
                st_jk = jp_gen.copy(gj)
                for sx3, sy3 in [(-128, 128), (-128, 60), (-128, 0), (-128, -60), (-128, -128)]:
                    jp_gen.copy_to(st_jk, gj); sj.refresh_base()
                    for k in range(1, 25):
                        gj.step_game(GamePad(0xc000, sx3, sy3))
                        if sj.pos[1] <= -1115.5:
                            landed = (abs(sj.pos[1] - (-1116.0)) < 0.6 and sj.action in (0x04000471, 0x0c000230, 0x04000440))
                            best_x.append((1 if landed else 0, -sj.pos[0], sj.pos[0], sj.pos[1], sj.pos[2], sj.fvel, r_kick + k, sx1, sy1, r_brake, sx2, sy2, r_kick, sx3, sy3, sj.action))
                            break
    best_x.sort(reverse=True)
    print(f"Top 15 reaches from r=164 (landed={sum(b[0] for b in best_x)}):")
    for b in best_x[:15]:
        print(f"  land={b[0]} r={b[6]} pos=({b[2]:.1f},{b[3]:.1f},{b[4]:.1f}) fv={b[5]:.2f} act={b[15]:x} | s1=({b[7]},{b[8]}) rb={b[9]} s2=({b[10]},{b[11]}) rk={b[12]} s3=({b[13]},{b[14]})")
