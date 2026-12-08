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

# 1) Scan gSurfacePool in JP RAM for ALL sloped floors (0.3 < ny < 0.995) in L15A1!
# First find gSurfacesAllocated and gSurfacePool in jp_core.JP
print("JP symbols containing Surface:", [k for k in jp_core.JP if "Surf" in k or "surf" in k or "Pool" in k])

# Check floors around spawn (2601,-1833,2071) and along lower path (x in [-2000..3000], z in [0..5000]) by probing or reading gSurfacePool!
if "gSurfacePool" in jp_core.JP and "gSurfacesAllocated" in jp_core.JP:
    sp = sj.base + jp_core.JP["gSurfacePool"]
    n_surf = ctypes.c_int32.from_address(sj.base + jp_core.JP["gSurfacesAllocated"]).value
    print(f"gSurfacesAllocated = {n_surf}")
    # SM64 struct Surface (size 0x30):
    # +0x00 type (i16), +0x02 force (i16), +0x04 flags (i8), +0x05 room (i8), +0x06 lowerY (i16), +0x08 upperY (i16)
    # +0x0a vertex1[3] (3xi16), +0x10 vertex2[3] (3xi16), +0x16 vertex3[3] (3xi16)
    # +0x1c normal.x (f32), +0x20 normal.y (f32), +0x24 normal.z (f32), +0x28 originOffset (f32), +0x2c object (u32)
    slopes = []
    for i in range(min(n_surf, 2300)):
        a = sp + i * 0x30
        ny = ctypes.c_float.from_address(a + 0x20).value
        if 0.35 < ny < 0.995:
            nx = ctypes.c_float.from_address(a + 0x1c).value
            nz = ctypes.c_float.from_address(a + 0x24).value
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
    print(f"Total sloped floors in L15A1: {len(slopes)} (showing 25 closest to spawn/lower route):")
    seen = set()
    cnt = 0
    for s in slopes:
        key = (int(s[1]//150), int(s[2]//150), int(s[3]//150))
        if key in seen: continue
        seen.add(key)
        print(f"  dist={s[0]:6.0f} pos=({s[1]:7.1f},{s[2]:7.1f},{s[3]:6.1f}) n=({s[4]:+.2f},{s[5]:+.2f},{s[6]:+.2f})")
        cnt += 1
        if cnt >= 25: break

# 2) Also check ALL floors near y=-1116 (cy in [-1300..-800], x in [-1500..1500], z in [2500..5500])!
print("\n=== Static surfaces near the gap (x in [-1400..1000], y in [-1300..-700], z in [3200..5000]) ===")
if "gSurfacePool" in jp_core.JP:
    sp = sj.base + jp_core.JP["gSurfacePool"]
    n_surf = ctypes.c_int32.from_address(sj.base + jp_core.JP["gSurfacesAllocated"]).value
    for i in range(min(n_surf, 2300)):
        a = sp + i * 0x30
        ny = ctypes.c_float.from_address(a + 0x20).value
        if ny > 0.5:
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
            if -1400 <= cx <= 1000 and -1300 <= cy <= -700 and 3200 <= cz <= 5000 and abs(cy - (-1116)) > 5:
                print(f"  surf[{i}] pos=({cx:7.1f},{cy:7.1f},{cz:6.1f}) ny={ny:.3f} v1=({v1x},{v1y},{v1z}) v2=({v2x},{v2y},{v2z}) v3=({v3x},{v3y},{v3z})")
