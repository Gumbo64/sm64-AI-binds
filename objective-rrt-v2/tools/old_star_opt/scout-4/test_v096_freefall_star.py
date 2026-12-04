import sys, math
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

# Wait: in v096_opt, r=532..536 held (0,0,0), then r=537..542 held (-84,-95) and stayed pinned at (-1576, 1885, -38.3) until yaw=25265!
# Why? Because when Mario's y=1885 and fy=1928+, Mario is clipped at (-1576, 1885, -38.3)!
# So if we stop pumping at r_stop in (526, 527, 528, 529, 530), hold (0,0,0) until r_turn (533..538), THEN turn with (sx, sy)!
print("=== Search ballistic FREEFALL Star grab (r_stop=526..531, wait to r_turn=531..539, turn to ~25265!) ===")
best = []
for r_stop in (526, 527, 528, 529, 530):
    jp_gen.copy_to(st512, gj); sj.refresh_base()
    for r in range(513, r_stop + 1): gj.step_game(p96_opt[143101 + r])
    st_s = jp_gen.copy(gj)
    for r_turn in range(max(r_stop + 1, 532), 540):
        jp_gen.copy_to(st_s, gj); sj.refresh_base()
        for r in range(r_stop + 1, r_turn):
            gj.step_game(GamePad(0, 0, 0))
        if sj.pos[1] < 1800 or sj.fvel > -100:
            continue
        st_t = jp_gen.copy(gj)
        # Try turning with (-84,-95) and nearby angles, and air stick (0,-127) or (0,+127) (air brake/accel!)
        for sx, sy in [(-84, -95), (-76, -102), (-92, -87), (-68, -108), (-100, -78)]:
            for s_air in [(0, -127), (0, 0), (0, 127), (127, 127), (-127, -127)]:
                jp_gen.copy_to(st_t, gj); sj.refresh_base()
                min_d = 99999.0
                min_pt = None
                for k in range(1, 65):
                    if sj.action in (0x00000479, 0x04000440):
                        gj.step_game(GamePad(0, sx, sy))
                    else:
                        gj.step_game(GamePad(0, s_air[0], s_air[1]))
                    r_cur = r_turn - 1 + k
                    d = math.sqrt((sj.pos[0]-SX)**2 + (sj.pos[1]-SY)**2 + (sj.pos[2]-SZ)**2)
                    if d < min_d:
                        min_d = d
                        min_pt = (r_cur, round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), round(sj.fvel,1), sj.yaw)
                    if sj.stars >= 92:
                        best.append((r_cur, 0.0, r_stop, r_turn, (sx, sy), s_air, min_pt))
                        break
                    if sj.pos[1] < -1150:
                        break
                if sj.stars < 92 and min_d < 600:
                    best.append((999, min_d, r_stop, r_turn, (sx, sy), s_air, min_pt))

best.sort()
print(f"Found {sum(1 for b in best if b[0]<999)} STAR GRABS, {len(best)} close (<600u)!")
for b in best[:15]:
    print(f"  star_r={b[0]:3d} (d={b[1]:5.1f}) | r_stop={b[2]} r_turn={b[3]} turn={b[4]} air={b[5]} pt={b[6]}")
