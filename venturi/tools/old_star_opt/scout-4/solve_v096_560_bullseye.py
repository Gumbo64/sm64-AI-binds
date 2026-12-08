import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
# Drop off y=1690 at r=444 (11f earlier than r=455!) so we land on c118 by r=464 and hit r_land=505 EXACT!
for r in range(1, 445): gj.step_game(p96_opt[143101 + r])
st444 = jp_gen.copy(gj)
print(f"st444: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} act={sj.action:x}")

# Drop onto c118 from r=444 (walk west-north? Check where c118 is at r=444..465!)
op = sj.base + jp_core.JP["gObjectPool"]
a118 = op + 118 * 0x260
print(f"c118 at r=444: ({ctypes.c_float.from_address(a118+0xa0).value:.1f},{ctypes.c_float.from_address(a118+0xa4).value:.1f},{ctypes.c_float.from_address(a118+0xa8).value:.1f})")

# Actually at r=455 we were already at (-972, 1690, -38.3); at r=445..454 v096_opt walked there.
# What about r=415..420? At r=410 Mario was ALREADY at (-977.6, 1690.0, -85.5)!
# Let's drop from r=448 -> land on c118 around r=466 -> walk to SE of c118 -> LJ -> land on c118 at r=505 EXACT!
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 456): gj.step_game(p96_opt[143101 + r])
# Wait: at r=455 we took 5f of (80,-100) + 15f neutral -> r=475 -> nw=15 -> r_land=515 (10f late!).
# If we simply use r=455 -> 5f (80,-100) + 10f neutral -> r=470 -> nw=9..11 -> r_land=505!!
# Even better: drop from r=446 (at r=446 M is at (-920, 1690, -160)!)
gj2 = jp_gen.create_game(); sj2 = jp_core.FastState(gj2, jp_core.JP)
for i in range(143102): gj2.step_game(p96_opt[i])
for r in range(1, 456): gj2.step_game(p96_opt[143101 + r])
for k in range(1, 21): gj2.step_game(GamePad(0, 80, -100) if k <= 5 else GamePad(0, 0, 0))
st475 = jp_gen.copy(gj2)

# First: NAIL the exact bullseye from st475 (checking deg=205..245, nw=9..16, n_pumps=6..10, and switching air-brake on frame k_sw)!
SX, SY, SZ = -5739.1, -885.2, 4954.3
hits = []
closest = []
for nw in (9, 11, 13, 15):
    for deg in range(208, 244, 2):
        sx = int(round(127 * math.cos(math.radians(deg))))
        sy = int(round(127 * math.sin(math.radians(deg))))
        jp_gen.copy_to(st475, gj2); sj2.refresh_base()
        for _ in range(nw): gj2.step_game(GamePad(0, sx, sy))
        if not (24500 <= sj2.yaw <= 27200) or sj2.pos[1] < 1450:
            continue
        gj2.step_game(GamePad(0x2000, sx, sy))
        gj2.step_game(GamePad(0xa000, sx, sy))
        if sj2.action != 0x03000888: continue
        r_cur = 475 + nw + 2
        landed = False
        for _ in range(30):
            gj2.step_game(GamePad(0x2000, -sx, -sy))
            r_cur += 1
            if sj2.action == 0x00000479:
                landed = True; break
            if sj2.pos[1] < 1450: break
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
            # In air: hold (-sx,-sy) (slight accel) for k_acc frames, then (0,0) (fast decel) OR (sx,sy) (brake)!
            for k_acc in (0, 8, 16, 24, 32, 42):
                jp_gen.copy_to(st_f, gj2); sj2.refresh_base()
                min_d = 99999.0; min_pt = None
                for kf in range(1, 60):
                    s = (-sx, -sy) if kf <= k_acc else (0, 0)
                    gj2.step_game(GamePad(0, s[0], s[1]))
                    rf = r2 + kf
                    d = math.sqrt((sj2.pos[0]-SX)**2 + (sj2.pos[1]-SY)**2 + (sj2.pos[2]-SZ)**2)
                    if d < min_d:
                        min_d = d
                        min_pt = (rf, round(sj2.pos[0],1), round(sj2.pos[1],1), round(sj2.pos[2],1), round(sj2.fvel,1), sj2.yaw)
                    if sj2.stars >= 92:
                        hits.append((rf, deg, nw, r_cur, n_pumps, k_acc, min_pt))
                        break
                    if sj2.pos[1] < -1150: break
                if sj2.stars < 92 and min_d < 400:
                    closest.append((min_d, deg, nw, r_cur, n_pumps, k_acc, min_pt))

hits.sort(); closest.sort()
print(f"\nFOUND {len(hits)} ZERO-RAM-EDIT DIRECT FREEFALL STAR GRABS!!")
for h in hits[:15]:
    print(f"  *** STAR AT r={h[0]} ({h[0]-603:+d}f vs v096_opt r=603!!) | deg={h[1]} nw={h[2]} r_land={h[3]} pumps={h[4]} k_acc={h[5]} pt={h[6]} ***")
if not hits:
    print("Closest (<400u):")
    for c in closest[:10]:
        print(f"  d={c[0]:5.1f} | deg={c[1]} nw={c[2]} r_land={c[3]} pumps={c[4]} k_acc={c[5]} pt={c[6]}")
