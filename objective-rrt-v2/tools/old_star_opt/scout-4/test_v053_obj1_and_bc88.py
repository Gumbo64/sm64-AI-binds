import os, sys, math, ctypes, json, time
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
JP_L22A1 = 94659; US_L22A1 = 66235

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_L22A1 + 383):
    g.step_game(p53[i] if i < JP_L22A1 else base_l22[i - JP_L22A1])
st383 = jp_gen.copy(g)

# 1. Check EXACT collection distance of obj[1] (-5100, 220, 250) around r=397!
# Print c and obj[1].alive for r=394..402 on base_l22
print("=== BASE r=394..402 ===")
for r in range(383, 403):
    g.step_game(base_l22[r])
    if r >= 394:
        o1 = sj.base + jp_core.JP["gObjectPool"] + 1 * 0x260
        al1 = ctypes.c_uint16.from_address(o1 + 0x74).value
        d1 = math.hypot(sj.pos[0] + 5100, sj.pos[2] - 250)
        print(f"  r={r}: c={sj.coins:2d} al1={al1} d1={d1:6.2f} pos={tuple(round(v,1) for v in sj.pos)}")

# Test pulling slightly east (+x, -z) at r=391..396 to see exact threshold where al1 becomes 0!
print("\n=== TEST PULLING EAST AT r=390..396 TO COLLECT obj[1] ===")
for scale in [5, 10, 20, 40]:
    jp_gen.copy_to(st383, g); sj.refresh_base()
    min_d = 9999.0; col_r = None
    for r in range(383, 403):
        o = base_l22[r]
        if 390 <= r <= 396:
            p = GamePad(o.button, max(-128, min(127, o.stick_x - scale)), max(-128, min(127, o.stick_y - scale)))
        else: p = o
        g.step_game(p)
        d1 = math.hypot(sj.pos[0] + 5100, sj.pos[2] - 250)
        if d1 < min_d: min_d = d1
        o1 = sj.base + jp_core.JP["gObjectPool"] + 1 * 0x260
        if col_r is None and ctypes.c_uint16.from_address(o1 + 0x74).value == 0: col_r = r
    print(f"  scale={scale:2d}: min_d={min_d:6.2f} col_r={col_r} c402={sj.coins}")

# 2. Test jumping early (r_jump in 1083..1089) through bc88 (6672, 520, -3066) at r=1075..1145!
jp_gen.copy_to(st383, g); sj.refresh_base()
for r in range(383, 1070): g.step_game(base_l22[r])
st1070 = jp_gen.copy(g)
c1069 = sj.coins
print(f"\n=== TEST EARLY JUMP AT r=1083..1088 FOR MR.I #2 BLUE COIN (c1069={c1069}) ===")
for rj in range(1083, 1090):
    for sx_bias in [-60, -30, 0, 30, 60]:
        for sy_bias in [-60, -30, 0, 30, 60]:
            jp_gen.copy_to(st1070, g); sj.refresh_base()
            got_bc = False
            for r in range(1070, 1110):
                o = base_l22[r]
                b = o.button & ~0x8000
                if rj <= r <= rj + 4: b |= 0x8000
                if 1078 <= r <= 1088:
                    sx = max(-128, min(127, o.stick_x + sx_bias))
                    sy = max(-128, min(127, o.stick_y + sy_bias))
                else:
                    sx, sy = o.stick_x, o.stick_y
                g.step_game(GamePad(b, sx, sy))
                if sj.coins >= c1069 + 5:
                    got_bc = True
            if got_bc and (sj.action & 0xfff) in (0x446, 0x89a):
                print(f"  GRABBED +5 BC! rj={rj} bias=({sx_bias:+d},{sy_bias:+d}) r1109 pos={tuple(round(v,1) for v in sj.pos)} act={sj.action:#x} yaw={sj.yaw} fv={sj.fvel:.1f}")
