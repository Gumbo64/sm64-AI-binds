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
for k in range(1, 21): gj.step_game(GamePad(0, 80, -100) if k <= 5 else GamePad(0, 0, 0))
st475 = jp_gen.copy(gj)

SX, SY, SZ = -5739.1, -885.2, 4954.3
hits = []
closest = []
for nw in (16, 17, 18, 19):
    for deg in range(224, 236):
        sx = int(round(127 * math.cos(math.radians(deg))))
        sy = int(round(127 * math.sin(math.radians(deg))))
        jp_gen.copy_to(st475, gj); sj.refresh_base()
        for _ in range(nw): gj.step_game(GamePad(0, sx, sy))
        if not (25000 <= sj.yaw <= 26200) or sj.pos[1] < 1450:
            continue
        gj.step_game(GamePad(0x2000, sx, sy))
        gj.step_game(GamePad(0xa000, sx, sy))
        if sj.action != 0x03000888: continue
        r_cur = 475 + nw + 2
        landed = False
        for _ in range(30):
            gj.step_game(GamePad(0x2000, -sx, -sy))
            r_cur += 1
            if sj.action == 0x00000479:
                landed = True; break
            if sj.pos[1] < 1450: break
        if not landed or r_cur < 505 or sj.fvel > -3.0:
            continue
        st_l = jp_gen.copy(gj)
        # Try 7..10 pumps, and fine air-brake (hold (-sx,-sy) for k_acc frames, then (0,0)!)
        # Note: also try pressing Z (Ground Pound) on frame k_gp ONLY if Mario arrives slightly high!
        for n_pumps in (7, 8, 9, 10):
            jp_gen.copy_to(st_l, gj); sj.refresh_base()
            r2 = r_cur
            for p_i in range(n_pumps * 2):
                btn = 0xa000 if (p_i % 2 == 0) else 0x2000
                gj.step_game(GamePad(btn, -sx, -sy))
                r2 += 1
            st_f = jp_gen.copy(gj)
            for k_acc in range(0, 48, 3):
                jp_gen.copy_to(st_f, gj); sj.refresh_base()
                min_d = 99999.0; min_pt = None
                for kf in range(1, 58):
                    s = (-sx, -sy) if kf <= k_acc else (0, 0)
                    gj.step_game(GamePad(0, s[0], s[1]))
                    rf = r2 + kf
                    d = math.sqrt((sj.pos[0]-SX)**2 + (sj.pos[1]-SY)**2 + (sj.pos[2]-SZ)**2)
                    if d < min_d:
                        min_d = d
                        min_pt = (rf, round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), round(sj.fvel,1), sj.yaw)
                    if sj.stars >= 92:
                        hits.append((rf, deg, nw, r_cur, n_pumps, k_acc, min_pt))
                        break
                    if sj.pos[1] < -1150: break
                if sj.stars < 92 and min_d < 500:
                    closest.append((min_d, deg, nw, r_cur, n_pumps, k_acc, min_pt))

hits.sort(); closest.sort()
print(f"FOUND {len(hits)} ZERO-RAM-EDIT DIRECT FREEFALL STAR GRABS!!")
for h in hits[:15]:
    print(f"  *** STAR AT r={h[0]} ({h[0]-603:+d}f vs v096_opt r=603!!) | deg={h[1]} nw={h[2]} r_land={h[3]} pumps={h[4]} k_acc={h[5]} pt={h[6]} ***")
if not hits:
    print("Closest misses:")
    for c in closest[:10]:
        print(f"  d={c[0]:5.1f} | deg={c[1]} nw={c[2]} r_land={c[3]} pumps={c[4]} k_acc={c[5]} pt={c[6]}")
