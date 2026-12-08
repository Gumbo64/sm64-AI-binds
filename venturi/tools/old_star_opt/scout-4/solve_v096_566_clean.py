import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 441): gj.step_game(p96_opt[143101 + r])
st440 = jp_gen.copy(gj)

# Drop onto c118 from st440 using (127, 40) for 10f -> neutral until landed on c118!
op = sj.base + jp_core.JP["gObjectPool"]
a118 = op + 118 * 0x260
for k in range(1, 40):
    gj.step_game(GamePad(0, 127, 40) if k <= 10 else GamePad(0, 0, 0))
    if sj.action in (0x04000471, 0x0c000230, 0x04000440) and sj.pos[1] < 1600:
        r_on = 440 + k
        print(f"Landed on c118 at r={r_on}: M=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) yaw={sj.yaw} act={sj.action:x} | c118=({ctypes.c_float.from_address(a118+0xa0).value:.1f},{ctypes.c_float.from_address(a118+0xa4).value:.1f},{ctypes.c_float.from_address(a118+0xa8).value:.1f})")
        break
st_on = jp_gen.copy(gj)

# Search nw (walking toward SE corner at deg=224..234) so LJ lands on c118 at r_land = 505..512 -> BLJ -> pure freefall Star grab!!
SX, SY, SZ = -5739.1, -885.2, 4954.3
hits = []
for nw in range(8, 20):
    for deg in range(224, 234):
        sx = int(round(127 * math.cos(math.radians(deg))))
        sy = int(round(127 * math.sin(math.radians(deg))))
        jp_gen.copy_to(st_on, gj); sj.refresh_base()
        for _ in range(nw): gj.step_game(GamePad(0, sx, sy))
        if not (24800 <= sj.yaw <= 26200) or sj.pos[1] < 1350:
            continue
        gj.step_game(GamePad(0x2000, sx, sy))
        gj.step_game(GamePad(0xa000, sx, sy))
        if sj.action != 0x03000888: continue
        r_cur = r_on + nw + 2
        landed = False
        for _ in range(30):
            gj.step_game(GamePad(0x2000, -sx, -sy))
            r_cur += 1
            if sj.action == 0x00000479:
                landed = True; break
            if sj.pos[1] < 1350: break
        if not landed or r_cur < 505 or r_cur > 515 or sj.fvel > -3.0:
            continue
        st_l = jp_gen.copy(gj)
        for n_pumps in (7, 8, 9, 10):
            jp_gen.copy_to(st_l, gj); sj.refresh_base()
            r2 = r_cur
            for p_i in range(n_pumps * 2):
                btn = 0xa000 if (p_i % 2 == 0) else 0x2000
                gj.step_game(GamePad(btn, -sx, -sy))
                r2 += 1
            st_f = jp_gen.copy(gj)
            for k_acc in range(0, 36, 3):
                jp_gen.copy_to(st_f, gj); sj.refresh_base()
                for kf in range(1, 56):
                    s = (-sx, -sy) if kf <= k_acc else (0, 0)
                    gj.step_game(GamePad(0, s[0], s[1]))
                    rf = r2 + kf
                    if sj.stars >= 92:
                        hits.append((rf, deg, nw, r_cur, n_pumps, k_acc, round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1)))
                        break
                    if sj.pos[1] < -1150: break

hits.sort()
print(f"\nFOUND {len(hits)} EARLY r_land=505..515 DIRECT FREEFALL STAR GRABS!!")
for h in hits[:15]:
    print(f"  *** STAR AT r={h[0]} ({h[0]-603:+d}f vs v096_opt r=603!!) | deg={h[1]} nw={h[2]} r_land={h[3]} pumps={h[4]} k_acc={h[5]} pos=({h[6]},{h[7]},{h[8]}) ***")
