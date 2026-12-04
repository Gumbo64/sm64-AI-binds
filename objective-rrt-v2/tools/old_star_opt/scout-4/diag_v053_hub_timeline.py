import os, sys, math, ctypes, json, time
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p53 = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-1/v053_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)
lk = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_lock_r382_mri1_red2.json"))
pab = json.load(open(f"{ROOT}/tools/old_star_opt/scout-4/v053_patch_a2b.json"))
JP_V052 = 94371; JP_L22A1 = 94659; US_L22A1 = 66235

base_l22 = []
for r in range(1360):
    if 264 <= r <= 382: base_l22.append(GamePad(*lk["pads"][r - 264]))
    elif 685 <= r <= 708: base_l22.append(GamePad(*pab["pads_b"][r - 685]))
    else: base_l22.append(pus[US_L22A1 + r])

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game(); sj = jp_core.FastState(g, jp_core.JP)
for i in range(JP_V052): g.step_game(p53[i])
st_v052 = jp_gen.copy(g)

# 1. Print p53's L6A3 actions every 10 frames so we see where Mario is walking/jumping/in painting!
print("=== p53 L6A3 HUB TIMELINE ===")
for f in range(JP_V052, JP_L22A1 + 1):
    g.step_game(p53[f])
    k = f - JP_V052
    if k % 15 == 0 or f in (94525, 94530, 94535, 94550, 94614, 94615, 94658, 94659):
        rng = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
        print(f"  k={k:3d} f={f}: L{sj.level}A{sj.area} act={sj.action:#10x} pos=({sj.pos[0]:6.0f},{sj.pos[1]:5.0f},{sj.pos[2]:6.0f}) btn={p53[f].button:#x} st=({p53[f].stick_x:4d},{p53[f].stick_y:4d}) rng={rng:#06x}")

# 2. Look! Remember L6A3 has water/fire/star-exit, and in L22A1 r=0..60 Mario falls out of the sky onto LLL!
# Wait: DOES changing buttons during the painting warp (f=94535..94658) do anything? No.
# What about changing Mario's L6A3 movement (f=94410..94530) — e.g. pressing B (punch/dive) or Z (crouch) or turning/skidding for 1..6 frames?
# AND what about pressing START (pause) for 0..N frames? No, pause costs ~30f.
# WAIT: In L6A3, Mario runs toward the LLL painting from f=94410..94530! Each footstep/turn/dive spawns dust particles (calling RNG)!
# Let's test 2-frame / 4-frame / 6-frame stick/button perturbations in f=94400..94535 (plus waiting 0..8f at painting select A-press!)
# Wait: at f=94615..94658, Mario is on the LLL STAR SELECT SCREEN!
# OH!! MY!! GOD!! ON THE STAR SELECT SCREEN (L22A2 / star select, f=94615..94658), DOES gRandomSeed16 ADVANCE EVERY FRAME?!
# Let's check f=94530..94658!
print("\n=== CHECK STAR SELECT SCREEN (f=94610..94662) ===")
jp_gen.copy_to(st_v052, g); sj.refresh_base()
for f in range(JP_V052, 94662):
    g.step_game(p53[f])
    if 94610 <= f <= 94661 and (f % 5 == 0 or (p53[f].button & 0x9000)):
        rng = ctypes.c_uint16.from_address(sj.base + jp_core.JP["gRandomSeed16"]).value
        print(f"  f={f}: L{sj.level}A{sj.area} act={sj.action:#x} btn={p53[f].button:#x} rng={rng:#06x}")
