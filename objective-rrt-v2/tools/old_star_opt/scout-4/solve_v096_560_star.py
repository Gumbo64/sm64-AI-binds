import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 456): gj.step_game(p96_opt[143101 + r])
# Drop onto c118 by r=475 (only 5f of (80,-100) so Mario lands closer to the EAST/SE side of c118!)
for k in range(1, 21):
    gj.step_game(GamePad(0, 80, -100) if k <= 5 else GamePad(0, 0, 0))
st475 = jp_gen.copy(gj)
op = sj.base + jp_core.JP["gObjectPool"]
a118 = op + 118 * 0x260
print(f"st475: M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} act={sj.action:x} | c118=({ctypes.c_float.from_address(a118+0xa0).value:.1f},{ctypes.c_float.from_address(a118+0xa4).value:.1f},{ctypes.c_float.from_address(a118+0xa8).value:.1f})")

# Calibrate stick -> yaw after 16f walking from st475!
print("\n=== Stick -> yaw calibration on c118 (16f from st475) ===")
for deg in range(0, 360, 20):
    sx = int(round(127 * math.cos(math.radians(deg))))
    sy = int(round(127 * math.sin(math.radians(deg))))
    jp_gen.copy_to(st475, gj); sj.refresh_base()
    for _ in range(16): gj.step_game(GamePad(0, sx, sy))
    if 21000 <= sj.yaw <= 29000:
        print(f"  deg={deg:3d} s=({sx:4d},{sy:4d}) -> yaw={sj.yaw:6d} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act={sj.action:x}")

SX, SY, SZ = -5739.1, -885.2, 4954.3
print("\n=== Full search: walk to SE of c118 -> LJ -> land on c118 @ r>=505 -> diagonal BLJ -> PURE FREEFALL STAR GRAB!! ===")
hits = []
closest = []
for deg in range(180, 275, 3):
    sx = int(round(127 * math.cos(math.radians(deg))))
    sy = int(round(127 * math.sin(math.radians(deg))))
    for n_walk in (11, 13, 15, 17):
        jp_gen.copy_to(st475, gj); sj.refresh_base()
        for _ in range(n_walk): gj.step_game(GamePad(0, sx, sy))
        if not (23500 <= sj.yaw <= 27000) or sj.pos[1] < 1450:
            continue
        gj.step_game(GamePad(0x2000, sx, sy))
        gj.step_game(GamePad(0xa000, sx, sy))
        if sj.action != 0x03000888:
            continue
        r_cur = 475 + n_walk + 2
        landed = False
        for _ in range(30):
            gj.step_game(GamePad(0x2000, -sx, -sy))
            r_cur += 1
            if sj.action == 0x00000479:
                landed = True
                break
            if sj.pos[1] < 1450:
                break
        if not landed or r_cur < 505 or sj.fvel > -3.0:
            continue
        st_land = jp_gen.copy(gj)
        # Pump n_pumps times!
        for n_pumps in (5, 6, 7, 8, 9):
            jp_gen.copy_to(st_land, gj); sj.refresh_base()
            r2 = r_cur
            for p_i in range(n_pumps * 2):
                btn = 0xa000 if (p_i % 2 == 0) else 0x2000
                gj.step_game(GamePad(btn, -sx, -sy))
                r2 += 1
            st_fly = jp_gen.copy(gj)
            for s_air in ((0, 0), (sx, sy), (-sx, -sy)):
                jp_gen.copy_to(st_fly, gj); sj.refresh_base()
                min_d = 99999.0
                min_pt = None
                for kf in range(1, 60):
                    gj.step_game(GamePad(0, s_air[0], s_air[1]))
                    rf = r2 + kf
                    d = math.sqrt((sj.pos[0]-SX)**2 + (sj.pos[1]-SY)**2 + (sj.pos[2]-SZ)**2)
                    if d < min_d:
                        min_d = d
                        min_pt = (rf, round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), round(sj.fvel,1), sj.yaw)
                    if sj.stars >= 92:
                        hits.append((rf, deg, n_walk, r_cur, n_pumps, s_air, min_pt))
                        break
                    if sj.pos[1] < -1150:
                        break
                if sj.stars < 92 and min_d < 1500:
                    closest.append((min_d, deg, n_walk, r_cur, n_pumps, s_air, min_pt))

hits.sort()
closest.sort()
print(f"FOUND {len(hits)} ZERO-RAM-EDIT DIRECT FREEFALL STAR GRABS!!")
for h in hits[:15]:
    print(f"  *** STAR AT r={h[0]} ({h[0]-603:+d}f vs v096_opt r=603!!) | deg={h[1]} nw={h[2]} r_land={h[3]} pumps={h[4]} air={h[5]} pt={h[6]} ***")
if not hits:
    print("Top 10 closest misses:")
    for c in closest[:10]:
        print(f"  d={c[0]:6.1f} | deg={c[1]} nw={c[2]} r_land={c[3]} pumps={c[4]} air={c[5]} pt={c[6]}")
