import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p95 = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v095.m64")
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)

# 1) Inspect v096_opt hub (142786..143102) every 15 frames!
for i in range(len(p95)): gj.step_game(p95[i])
print("=== 1) v096_opt hub (142786..143102) ===")
for i in range(len(p95), 143103):
    gj.step_game(p96_opt[i])
    rel = i - len(p95)
    if rel % 20 == 0 or i in (143056, 143057, 143100, 143101):
        print(f"  +{rel:3d}f (f={i}): L{sj.level}A{sj.area} pos=({sj.pos[0]:7.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} act={sj.action:08x}")

# 2) Now inside L15A1 (at r=30), find ALL static+dynamic sloped surfaces by reading around Mario's floor_ptr!
for r in range(1, 35): gj.step_game(pus[116446 + r])
mb = sj.base + jp_core.JP["gMarioStates"]
fl_ptr = ctypes.c_uint32.from_address(mb + 0x68).value
print(f"\n=== 2) Mario floor_ptr at r=34 (L15A1): 0x{fl_ptr:08x} ===")
# Scan backward & forward from fl_ptr in 0x30-byte steps for valid Surface structs!
# A valid Surface has nx^2+ny^2+nz^2 ~= 1.0 and lowerY <= upperY and |v| <= 16384
def valid_surf(addr):
    nx = ctypes.c_float.from_address(addr + 0x1c).value
    ny = ctypes.c_float.from_address(addr + 0x20).value
    nz = ctypes.c_float.from_address(addr + 0x24).value
    if not (math.isfinite(nx) and math.isfinite(ny) and math.isfinite(nz)): return False
    n2 = nx*nx + ny*ny + nz*nz
    if not (0.98 < n2 < 1.02): return False
    ly = ctypes.c_int16.from_address(addr + 0x06).value
    uy = ctypes.c_int16.from_address(addr + 0x08).value
    if ly > uy or abs(ly) > 16384 or abs(uy) > 16384: return False
    return True

# Find start of surface pool by scanning backward from fl_ptr
base_ptr = fl_ptr
while base_ptr >= 0x30 and valid_surf(sj.base + base_ptr - 0x30):
    base_ptr -= 0x30
# Scan forward
end_ptr = fl_ptr
while valid_surf(sj.base + end_ptr + 0x30):
    end_ptr += 0x30
n_found = (end_ptr - base_ptr) // 0x30 + 1
print(f"Found contiguous surface pool: 0x{base_ptr:08x}..0x{end_ptr:08x} ({n_found} surfaces!)")

slopes = []
for i in range(n_found):
    a = sj.base + base_ptr + i * 0x30
    nx = ctypes.c_float.from_address(a + 0x1c).value
    ny = ctypes.c_float.from_address(a + 0x20).value
    nz = ctypes.c_float.from_address(a + 0x24).value
    if 0.30 < ny < 0.995:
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
        dist_spawn = math.hypot(cx - 2645, cz - 2071) + abs(cy - (-1833)) * 1.5
        slopes.append((dist_spawn, cx, cy, cz, nx, ny, nz, i))

slopes.sort()
print(f"Total sloped floors (0.30 < ny < 0.995): {len(slopes)} (30 closest to spawn):")
seen = set()
cnt = 0
for s in slopes:
    key = (int(s[1]//120), int(s[2]//120), int(s[3]//120))
    if key in seen: continue
    seen.add(key)
    print(f"  dist={s[0]:6.0f} pos=({s[1]:7.1f},{s[2]:7.1f},{s[3]:6.1f}) n=({s[4]:+.2f},{s[5]:+.2f},{s[6]:+.2f})")
    cnt += 1
    if cnt >= 30: break
