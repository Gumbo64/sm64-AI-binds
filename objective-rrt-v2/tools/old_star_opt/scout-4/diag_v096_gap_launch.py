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
st163 = jp_gen.copy(gj)

print("=== US r=164..214 inputs & check what US does on r=164..166 ===")
for r in range(164, 215):
    p = pus[116446 + r]
    if r < 170 or r > 192:
        print(f"  US r={r}: btn={p.button:04x} s=({p.stick_x:4d},{p.stick_y:4d})")

# Trace JP from st163 with r=164 (0,-127,-78) then us_dj[165..214]!
print("\n=== Trace JP ex_t=0, r164=(0,-127,-78) then US r=165..214 ===")
jp_gen.copy_to(st163, gj); sj.refresh_base()
gj.step_game(GamePad(0x0000, -127, -78))
print(f"r=164 pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")
for r in range(165, 215):
    p = pus[116446 + r]
    gj.step_game(p)
    if r in (165, 166, 167, 175, 185, 194, 195, 196, 197, 205, 208, 209, 210, 211, 212, 213, 214):
        print(f"r={r} btn={p.button:04x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")

# Also test: what if r=164 has stick=(-128,-128) (keep yaw=-8192 on ground!) and r=165 has 0x8000 with (-127,-78) or (-128, 0) or (-128, +128)?
print("\n=== Test r=164 stick=(-128,-128) vs (-127,-78) + r=165 launch stick! ===")
for s164 in ((-128, -128), (-127, -78), (-128, 0)):
    for s165 in ((-127, -78), (-128, -40), (-128, 0), (-128, 60), (-128, 128)):
        jp_gen.copy_to(st163, gj); sj.refresh_base()
        gj.step_game(GamePad(0x0000, s164[0], s164[1]))
        gj.step_game(GamePad(0x8000, s165[0], s165[1]))
        y165, fv165, act165 = sj.yaw, sj.fvel, sj.action
        for r in range(166, 215):
            gj.step_game(pus[116446 + r])
            if sj.pos[1] <= -1115.0 and r > 195:
                print(f"  s164={s164} s165={s165} -> r165=(yaw={y165},fv={fv165:.2f},act={act165:x}) | r={r} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} act={sj.action:x}")
                break
