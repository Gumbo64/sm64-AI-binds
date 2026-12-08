import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator

_, pus = jp_core.load_m64(jp_core.US_M64)
US_L22A1 = 66235
us_gen = SM64GameGenerator.from_file(jp_core.US_ROM)
gu = us_gen.create_game(); su = jp_core.FastState(gu, jp_core.US)
for i in range(US_L22A1): gu.step_game(pus[i])
st_us = us_gen.copy(gu)

print("=== CHECK IF MR.I #1 BLUE COIN POSITION IS DETERMINISTIC PER SPIN SIGN (10 RNG SEEDS) ===")
for s in [None, 0x0000, 0x1234, 0x5678, 0x9abc, 0xdef0, 0x4242, 0xdead, 0xbeef, 0x7fff, 0xffff]:
    us_gen.copy_to(st_us, gu); su.refresh_base()
    if s is not None:
        ctypes.c_uint16.from_address(su.base + jp_core.US["gRandomSeed16"]).value = s
    yaw280 = None; pos493 = None; pos495 = None
    for r in range(496):
        gu.step_game(pus[US_L22A1 + r])
        if r == 280:
            o = su.base + jp_core.US["gObjectPool"] + 69 * 0x260
            yaw280 = ctypes.c_int32.from_address(o + 0xd4).value
        if r in (493, 495):
            pool = su.base + jp_core.US["gObjectPool"]
            bc = None
            for i in range(240):
                o = pool + i * 0x260
                if not ctypes.c_uint16.from_address(o + 0x74).value: continue
                if ctypes.c_uint32.from_address(o + 0x20c).value == 0x7f7ad0:
                    bc = (round(ctypes.c_float.from_address(o+0xa0).value,1),
                          round(ctypes.c_float.from_address(o+0xa4).value,1),
                          round(ctypes.c_float.from_address(o+0xa8).value,1))
            if r == 493: pos493 = bc
            else: pos495 = (bc, su.coins)
    tag = "nom  " if s is None else f"{s:#06x}"
    print(f"  seed={tag}: yaw280={yaw280:6d} bc@493={pos493} bc@495={pos495}")
