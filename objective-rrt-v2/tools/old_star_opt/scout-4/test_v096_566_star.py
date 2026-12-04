import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])

# 1) Test r_land=505 EXACT from r=440 of v096_opt -> Star grab at r ~ 564..566 (-37..-39f vs v096_opt r=603!!)!
for r in range(1, 441): gj.step_game(p96_opt[143101 + r])
st440 = jp_gen.copy(gj)
print(f"st440: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} act={sj.action:x}")
# Walk west off y=1690 onto c118! Let's check r=440 -> walk (127,0) for 10f -> drop onto c118 by r=460!
jp_gen.copy_to(st440, gj); sj.refresh_base()
op = sj.base + jp_core.JP["gObjectPool"]
a118 = op + 118 * 0x260
for k in range(1, 26):
    gj.step_game(GamePad(0, 127, 40) if k <= 10 else GamePad(0, 0, 0))
    if k in (8, 12, 16, 20, 24):
        ox = ctypes.c_float.from_address(a118 + 0xa0).value
        oy = ctypes.c_float.from_address(a118 + 0xa4).value
        oz = ctypes.c_float.from_address(a118 + 0xa8).value
        print(f"  r={440+k}: M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} act={sj.action:x} | c118=({ox:.1f},{oy:.1f},{oz:.1f})")

# Actually at r=410 Mario is ALREADY at (-977.6, 1690.0, -85.5)! Let's drop right from r=415 -> land on c118 by r=445 -> plenty of time to line up for r_land=505 EXACT!!
gj2 = jp_gen.create_game(); sj2 = jp_core.FastState(gj2, jp_core.JP)
for i in range(143102): gj2.step_game(p96_opt[i])
for r in range(1, 450): gj2.step_game(p96_opt[143101 + r])
# Try dropping from r=448 (M=(-939,1690,-94) at r=450) with (127, -20) for 8f then neutral 12f -> land on c118 by r=466!
for k in range(1, 20):
    gj2.step_game(GamePad(0, 127, -20) if k <= 7 else GamePad(0, 0, 0))
st468 = jp_gen.copy(gj2)
op2 = sj2.base + jp_core.JP["gObjectPool"]
a118_2 = op2 + 118 * 0x260
print(f"\nst468: M=({sj2.pos[0]:.1f},{sj2.pos[1]:.1f},{sj2.pos[2]:.1f}) yaw={sj2.yaw} act={sj2.action:x} | c118=({ctypes.c_float.from_address(a118_2+0xa0).value:.1f},{ctypes.c_float.from_address(a118_2+0xa4).value:.1f},{ctypes.c_float.from_address(a118_2+0xa8).value:.1f})")

SX, SY, SZ = -5739.1, -885.2, 4954.3
hits = []
for nw in range(8, 17):
    for deg in range(220, 236, 2):
        sx = int(round(127 * math.cos(math.radians(deg))))
        sy = int(round(127 * math.sin(math.radians(deg))))
        jp_gen.copy_to(st468, gj2); sj2.refresh_base()
        for _ in range(nw): gj2.step_game(GamePad(0, sx, sy))
        if not (24800 <= sj2.yaw <= 26200) or sj2.pos[1] < 1350:
            continue
        gj2.step_game(GamePad(0x2000, sx, sy))
        gj2.step_game(GamePad(0xa000, sx, sy))
        if sj2.action != 0x03000888: continue
        r_cur = 468 + nw + 2
        landed = False
        for _ in range(30):
            gj2.step_game(GamePad(0x2000, -sx, -sy))
            r_cur += 1
            if sj2.action == 0x00000479:
                landed = True; break
            if sj2.pos[1] < 1350: break
        if not landed or r_cur < 505 or sj2.fvel > -3.0:
            continue
        st_l = jp_gen.copy(gj2)
        for n_pumps in (7, 8, 9, 10):
            jp_gen.copy_to(st_l, gj2); sj2.refresh_base()
            r2 = r_cur
            for p_i in range(n_pumps * 2):
                btn = 0xa000 if (p_i % 2 == 0) else 0x2000
                gj2.step_game(GamePad(btn, -sx, -sy))
                r2 += 1
            st_f = jp_gen.copy(gj2)
            for k_acc in range(0, 42, 3):
                jp_gen.copy_to(st_f, gj2); sj2.refresh_base()
                for kf in range(1, 55):
                    s = (-sx, -sy) if kf <= k_acc else (0, 0)
                    gj2.step_game(GamePad(0, s[0], s[1]))
                    rf = r2 + kf
                    if sj2.stars >= 92:
                        hits.append((rf, deg, nw, r_cur, n_pumps, k_acc, round(sj2.pos[0],1), round(sj2.pos[1],1), round(sj2.pos[2],1)))
                        break
                    if sj2.pos[1] < -1150: break

hits.sort()
print(f"\nFOUND {len(hits)} EARLY r_land=505..512 DIRECT FREEFALL STAR GRABS!!")
for h in hits[:15]:
    print(f"  *** STAR AT r={h[0]} ({h[0]-603:+d}f vs v096_opt r=603!!) | deg={h[1]} nw={h[2]} r_land={h[3]} pumps={h[4]} k_acc={h[5]} pos=({h[6]},{h[7]},{h[8]}) ***")
