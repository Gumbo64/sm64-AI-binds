import sys, math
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
# Land r=164
gj.step_game(GamePad(0x0000, -128, -128))
st164 = jp_gen.copy(gj)
print(f"st164: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")

# Check what stick angle gives max -x drift while keeping fv high in ACT_DOUBLE_JUMP!
print("\n=== Sweep constant stick angle for r=165..195 (holding A=0x8000) ===")
for deg in range(0, 360, 30):
    sx = int(round(127 * math.cos(math.radians(deg))))
    sy = int(round(127 * math.sin(math.radians(deg))))
    jp_gen.copy_to(st164, gj); sj.refresh_base()
    for r in range(165, 196):
        gj.step_game(GamePad(0x8000, sx, sy))
    print(f"  deg={deg:3d} s=({sx:4d},{sy:4d}) -> r=195: pos=({sj.pos[0]:7.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} act={sj.action:x}")

# Now test full 3-phase flight:
# Phase 1 (r=165..r_b-1): (0x8000, s1)
# Phase 2 (r=r_b..r_k-1): (0x8000, s2) until fv <= 28.9 (note: ACT_DOUBLE_JUMP -> ACT_JUMP_KICK threshold is fv < 29.0!)
# Phase 3 (r=r_k): (0xc000, s3) -> ACT_JUMP_KICK, then (0xc000, s3) until y <= -1115.5!
print("\n=== Full 3-phase flight search from st164 (fv=51.10, yaw=-8192) ===")
results = []
s1_list = [(-128, -128), (-128, -80), (-128, -40), (-128, 0), (-128, 40), (-128, 80), (-128, 128), (-80, 128), (-40, 128), (0, 128)]
s2_list = [(64, 128), (128, 128), (128, 64), (128, 0), (0, 128)]
s3_list = [(-128, 128), (-128, 60), (-128, 0), (-128, -60), (-128, -128)]
for s1 in s1_list:
    for r_b in range(180, 196, 2):
        for s2 in s2_list:
            jp_gen.copy_to(st164, gj); sj.refresh_base()
            for r in range(165, r_b):
                gj.step_game(GamePad(0x8000, s1[0], s1[1]))
            r_cur = r_b
            while sj.fvel > 28.5 and r_cur < 204:
                gj.step_game(GamePad(0x8000, s2[0], s2[1]))
                r_cur += 1
            if sj.fvel > 28.5 or sj.pos[1] < -1115.0:
                continue
            # Try Jump-Kick at r_cur (and r_cur+1)!
            st_k = jp_gen.copy(gj)
            for dk in (0, 1):
                jp_gen.copy_to(st_k, gj); sj.refresh_base()
                for _ in range(dk):
                    gj.step_game(GamePad(0x8000, s2[0], s2[1]))
                if sj.pos[1] < -1115.0: continue
                gj.step_game(GamePad(0xc000, -128, 0))
                if sj.action != 0x018008ac:
                    continue
                r_k = r_cur + dk
                st_jk = jp_gen.copy(gj)
                for s3 in s3_list:
                    jp_gen.copy_to(st_jk, gj); sj.refresh_base()
                    for k in range(1, 25):
                        gj.step_game(GamePad(0xc000, s3[0], s3[1]))
                        if sj.pos[1] <= -1115.5:
                            landed = (abs(sj.pos[1] - (-1116.0)) < 0.6 and sj.pos[0] < -1100.0)
                            results.append((1 if landed else 0, -sj.pos[0], sj.pos[0], sj.pos[1], sj.pos[2], sj.fvel, r_k + k, s1, r_b, s2, r_k, s3, sj.action))
                            break

results.sort(reverse=True)
print(f"Total valid flights: {len(results)}, LANDED={sum(r[0] for r in results)}")
for b in results[:15]:
    print(f"  land={b[0]} r={b[6]} pos=({b[2]:.1f},{b[3]:.1f},{b[4]:.1f}) fv={b[5]:.2f} act={b[12]:x} | s1={b[7]} rb={b[8]} s2={b[9]} rk={b[10]} s3={b[11]}")
