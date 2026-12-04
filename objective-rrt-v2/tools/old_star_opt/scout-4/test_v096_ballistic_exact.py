import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 513): gj.step_game(p96_opt[143101 + r])
st512 = jp_gen.copy(gj)

SX, SY, SZ = -5739.1, -885.2, 4954.3

# 1) Check freefall time from y=1816..1885 to y=-885 AND distance at fv = -130..-200!
# Note: at r=524, Mario is at (-1508.3, 1816.0, -38.3), fv=-129.93!
# At r=525, Mario is at (-1561.8, 1824.0, -38.3), fv=-194.05!
# At r=526, Mario is at (-1576.0, 1833.0, -38.3), fv=-190.17 (PINNED AT WALL x=-1576)!
# Wait: at r=526 (fv=-190.17), if you turn yaw -> ~25000 and hold FORWARD stick in midair (air-brake from -190 -> -135!),
# OR wait 1 extra frame in ACT_WALKING / ACT_LONG_JUMP_LAND to decay fv from -190 -> -155, Mario arrives RIGHT AT (-5739.1, -885.2, 4954.3) in pure freefall!!
print("=== 1) Test r_stop=524, 525, 526, 527 with air-braking / ground-decay to hit Star (-5739.1,-885.2,4954.3) in PURE FREEFALL! ===")
hits = []
for r_stop in (524, 525, 526, 527):
    jp_gen.copy_to(st512, gj); sj.refresh_base()
    for r in range(513, r_stop + 1): gj.step_game(p96_opt[143101 + r])
    st_s = jp_gen.copy(gj)
    # Try waiting n_idle frames with (0,0,0), then turning with (sx, sy), then in air holding s_air!
    for n_idle in (0, 1, 2, 3, 4, 5):
        for sx, sy in [(-84, -95), (-90, -90), (-80, -100), (-75, -105), (-95, -85), (-100, -80), (-70, -110)]:
            for s_air in [(0, 127), (0, 64), (0, 0), (0, -64), (0, -127), (127, 127), (-127, -127)]:
                jp_gen.copy_to(st_s, gj); sj.refresh_base()
                for _ in range(n_idle): gj.step_game(GamePad(0, 0, 0))
                min_d = 99999.0
                best_pt = None
                for k in range(1, 65):
                    if sj.action in (0x00000479, 0x04000440):
                        gj.step_game(GamePad(0, sx, sy))
                    else:
                        gj.step_game(GamePad(0, s_air[0], s_air[1]))
                    r_cur = r_stop + n_idle + k
                    d = math.sqrt((sj.pos[0]-SX)**2 + (sj.pos[1]-SY)**2 + (sj.pos[2]-SZ)**2)
                    if d < min_d:
                        min_d = d
                        best_pt = (r_cur, round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), round(sj.fvel,1), sj.yaw)
                    if sj.stars >= 92:
                        hits.append((r_cur, 0.0, r_stop, n_idle, (sx, sy), s_air, best_pt))
                        break
                    if sj.pos[1] < -1200:
                        break
                if min_d < 400 and sj.stars < 92:
                    hits.append((999, min_d, r_stop, n_idle, (sx, sy), s_air, best_pt))

hits.sort()
print(f"Found {sum(1 for h in hits if h[0]<999)} STAR GRABS, {len(hits)} close (<400u)!")
for h in hits[:15]:
    print(f"  star_r={h[0]:3d} (d={h[1]:5.1f}) | r_stop={h[2]} idle={h[3]} turn={h[4]} air={h[5]} pt={h[6]}")
