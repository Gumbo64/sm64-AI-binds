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
for r in range(1, 35): gj.step_game(pus[116446 + r])

# Scan surface pool 0x00ca54d0..0x00cb13b0
base_ptr = 0x00ca54d0
n_found = 1019
SX, SY, SZ = -5739.1, -885.2, 4954.3

cands = []
for i in range(n_found):
    a = sj.base + base_ptr + i * 0x30
    nx = ctypes.c_float.from_address(a + 0x1c).value
    ny = ctypes.c_float.from_address(a + 0x20).value
    nz = ctypes.c_float.from_address(a + 0x24).value
    if not (0.25 < ny < 0.995): continue
    v1x = ctypes.c_int16.from_address(a + 0x0a).value
    v1y = ctypes.c_int16.from_address(a + 0x0c).value
    v1z = ctypes.c_int16.from_address(a + 0x0e).value
    v2x = ctypes.c_int16.from_address(a + 0x10).value
    v2y = ctypes.c_int16.from_address(a + 0x12).value
    v2z = ctypes.c_int16.from_address(a + 0x14).value
    v3x = ctypes.c_int16.from_address(a + 0x16).value
    v3y = ctypes.c_int16.from_address(a + 0x18).value
    v3z = ctypes.c_int16.from_address(a + 0x1a).value
    cx = (v1x + v2x + v3x) / 3.0
    cy = (v1y + v2y + v3y) / 3.0
    cz = (v1z + v2z + v3z) / 3.0
    # Up-slope horizontal direction is (-nx, -nz).
    # Vector to star is (SX - cx, SZ - cz).
    tx, tz = SX - cx, SZ - cz
    tn = math.hypot(tx, tz) + 1e-6
    un = math.hypot(nx, nz) + 1e-6
    # Cosine between up-slope (-nx, -nz) and target (tx, tz)
    cos_to_star = ((-nx)*tx + (-nz)*tz) / (un * tn)
    if cos_to_star > 0.25 and cy > -1500:
        dist_spawn = math.hypot(cx - 2645, cz - 2071) + max(0, cy - (-1833)) * 1.2
        cands.append((dist_spawn, cy, cx, cz, nx, ny, nz, cos_to_star))

cands.sort()
print(f"Slopes in L15A1 with up-slope pointing toward Star (-5739,-885,4954) & y>-1500: {len(cands)}")
seen = set()
for c in cands:
    key = (int(c[2]//150), int(c[1]//150), int(c[3]//150))
    if key in seen: continue
    seen.add(key)
    print(f"  dist={c[0]:6.0f} pos=({c[2]:7.1f},{c[1]:7.1f},{c[3]:6.1f}) n=({c[4]:+.2f},{c[5]:+.2f},{c[6]:+.2f}) cos_star={c[7]:+.2f}")

# Also check ALL flat surfaces (steps/stairs!) near (2645, -1833, 2071) or on the way to (-815, 1918, -38)!
# Specifically check where v096_opt did its BLJ at r=490..525!
print("\n=== Detailed v096_opt BLJ (r=485..535) ===")
gj2 = jp_gen.create_game(); sj2 = jp_core.FastState(gj2, jp_core.JP)
for i in range(143102): gj2.step_game(p96_opt[i])
for r in range(1, 536):
    gj2.step_game(p96_opt[143101 + r])
    if 485 <= r <= 535 and (r % 2 == 0 or r >= 518):
        print(f"  r={r:3d} pos=({sj2.pos[0]:7.1f},{sj2.pos[1]:7.1f},{sj2.pos[2]:6.1f}) fv={sj2.fvel:7.2f} yaw={sj2.yaw:6d} act={sj2.action:08x}")
