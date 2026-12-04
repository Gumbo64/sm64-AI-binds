import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 505): gj.step_game(p96_opt[143101 + r])
st504 = jp_gen.copy(gj)

# Inspect where obj[118] and Mario are at r=480..512!
op = sj.base + jp_core.JP["gObjectPool"]
a118 = op + 118 * 0x260
ox = ctypes.c_float.from_address(a118 + 0xa0).value
oy = ctypes.c_float.from_address(a118 + 0xa4).value
oz = ctypes.c_float.from_address(a118 + 0xa8).value
print(f"At r=504: M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) obj[118]=({ox:.1f},{oy:.1f},{oz:.1f})")

# Pure feasibility test of BLJ at yaw ~ 25000 directly on obj[118] starting at r=505!
# At r=505, obj[118] is at (-1167, 1632, -160) with width ~500x500 (x in [-1420..-910], z in [-410..+90]).
# Start at SE corner of carpet (-980, 1655, -360) facing yaw ~ 24500..26500 so backwards moves (-x, +z) ACROSS the diagonal of the carpet (~600u of runway!!)
# and flies off the NW edge directly toward Star (-5739.1, -885.2, 4954.3) in pure ACT_FREEFALL!!
SX, SY, SZ = -5739.1, -885.2, 4954.3

print("\n=== Pure test: direct diagonal BLJ on obj[118] at r=505 -> pure ACT_FREEFALL Star grab!! ===")
hits = []
for yaw0 in range(24400, 26400, 200):
    for n_pumps in (4, 5, 6, 7):
        jp_gen.copy_to(st504, gj); sj.refresh_base()
        mb = sj.base + jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(mb + 0x3c).value = -980.0
        ctypes.c_float.from_address(mb + 0x40).value = 1652.0
        ctypes.c_float.from_address(mb + 0x44).value = -350.0
        ctypes.c_float.from_address(mb + 0x54).value = -16.0
        ctypes.c_int16.from_address(mb + 0x2e).value = int(yaw0)
        ctypes.c_uint32.from_address(mb + 0x0c).value = 0x00000479
        for k in range(1, 70):
            if k <= n_pumps * 2 and sj.action == 0x00000479:
                btn = 0xa000 if (k % 2 == 1) else 0x2000
                gj.step_game(GamePad(btn, 0, 0))
            else:
                gj.step_game(GamePad(0, 0, 0))
            if sj.stars >= 92:
                hits.append((504 + k, yaw0, n_pumps, round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), round(sj.fvel,1)))
                break
            if sj.pos[1] < -1100:
                break

hits.sort()
print(f"FOUND {len(hits)} DIRECT BALLISTIC STAR GRABS FROM r=505!!")
for h in hits[:15]:
    print(f"  *** STAR AT r={h[0]} ({h[0]-603:+d}f vs v096_opt r=603!!) | yaw={h[1]} pumps={h[2]} pos=({h[3]},{h[4]},{h[5]}) fv={h[6]} ***")
