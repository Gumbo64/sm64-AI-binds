import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])

# Track obj[118], obj[119], obj[120], obj[121] when Mario stands on them (or during v096_opt r=1..530)!
print("=== Track ALL 4 magic carpets (obj[118..121]) during v096_opt r=1..530 ===")
for r in range(1, 535):
    gj.step_game(p96_opt[143101 + r])
    if r in (1, 50, 100, 150, 200, 250, 270, 280, 290, 300, 320, 350, 400, 450, 500, 512, 520, 530):
        op = sj.base + jp_core.JP["gObjectPool"]
        parts = []
        for idx in (118, 119, 120, 121):
            a = op + idx * 0x260
            ox = ctypes.c_float.from_address(a + 0xa0).value
            oy = ctypes.c_float.from_address(a + 0xa4).value
            oz = ctypes.c_float.from_address(a + 0xa8).value
            parts.append(f"[{idx}]({ox:6.0f},{oy:5.0f},{oz:5.0f})")
        print(f"  r={r:3d} M=({sj.pos[0]:6.0f},{sj.pos[1]:5.0f},{sj.pos[2]:5.0f}) | " + " ".join(parts))

# Test stepping on obj[119] at r=270 AND on obj[118] at r=295 to see their EXACT track motion (does y rise?!)!
print("\n=== Test Mario standing on obj[119] at r=274 (1580, 959, -180) for 60f ===")
gj2 = jp_gen.create_game(); sj2 = jp_core.FastState(gj2, jp_core.JP)
for i in range(143102): gj2.step_game(p96_opt[i])
for r in range(1, 275): gj2.step_game(p96_opt[143101 + r])
st274 = jp_gen.copy(gj2)

for oidx in (119, 118):
    jp_gen.copy_to(st274, gj2); sj2.refresh_base()
    op = sj2.base + jp_core.JP["gObjectPool"]
    a = op + oidx * 0x260
    ox = ctypes.c_float.from_address(a + 0xa0).value
    oy = ctypes.c_float.from_address(a + 0xa4).value
    oz = ctypes.c_float.from_address(a + 0xa8).value
    mb = sj2.base + jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(mb + 0x3c).value = ox
    ctypes.c_float.from_address(mb + 0x40).value = oy + 40.0
    ctypes.c_float.from_address(mb + 0x44).value = oz
    ctypes.c_float.from_address(mb + 0x54).value = 0.0
    print(f"\n  Standing on obj[{oidx}] starting at ({ox:.1f},{oy:.1f},{oz:.1f}):")
    for k in range(1, 101):
        gj2.step_game(GamePad(0, 0, 0))
        if k in (1, 10, 20, 30, 40, 50, 60, 80, 100):
            nx = ctypes.c_float.from_address(a + 0xa0).value
            ny = ctypes.c_float.from_address(a + 0xa4).value
            nz = ctypes.c_float.from_address(a + 0xa8).value
            print(f"    +{k:3d}f: obj[{oidx}]=({nx:7.1f},{ny:6.1f},{nz:6.1f}) M=({sj2.pos[0]:7.1f},{sj2.pos[1]:6.1f},{sj2.pos[2]:6.1f})")
