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
print(f"st512: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.2f} yaw={sj.yaw} act={sj.action:x}")

# Test launching from r=524..533 (fewer BLJ pumps -> lower |fv| = 190..420 -> ZERO 50f ground pound!!)
# Remember: Star 4 is at (-5739.1, -885.2, 4954.3), hitbox radius ~120u (grabbed in v096_opt at (-5863.8, -759.0, 4953.5)!!)!
# Wait: in v096_opt, r=532 had fv=-622.86, then r=537..542 turned yaw=16384 -> 25265 with s=(-84,-95), then flew 11f!
# What if we stop pumping EARLIER (at r_stop in [525, 527, 529, 531]), IMMEDIATELY turn yaw with (-84,-95) (or fine-tuned stick!) with ZERO idle frames, and fly BALLISTICALLY straight into the Star hitbox (-5739,-885,4954) at y ~ -800?!
SX, SY, SZ = -5739.1, -885.2, 4954.3

print("\n=== Testing direct ballistic BLJ from v096_opt r=512 (ZERO 50f ground pound!!) ===")
# First check what r_stop gives fv around -190..-300 AND check where Mario is at r=524..532!
for r_stop in (524, 525, 526, 527, 528, 529, 530, 531, 532):
    jp_gen.copy_to(st512, gj); sj.refresh_base()
    for r in range(513, r_stop + 1):
        gj.step_game(p96_opt[143101 + r])
    print(f"  r_stop={r_stop}: pos=({sj.pos[0]:7.1f},{sj.pos[1]:6.1f},{sj.pos[2]:5.1f}) fv={sj.fvel:7.2f} yaw={sj.yaw} act={sj.action:08x}")

# From r_stop in (526, 527, 528, 529, 530, 531), release Z+A IMMEDIATELY (no 5f idle!) and turn toward star!
# Note: in v096_opt, Mario was pinned against wall x=-1576 starting at r=526!
# While pinned against x=-1576, holding stick=(-sx, -sy) turns yaw from 16384 -> ~25000 in 4-5 frames (ACT_WALKING), then flies off z=+169!
# Wait: at fv=-200..-300, how many frames of freefall from y=1850 to y=-885?
# dy = -2735u! Under -4/f gravity (terminal velocity vy=-75!!):
# 19 frames to reach vy=-75 (drop = 720u), then (2735-720)/75 = 26.8 frames -> TOTAL 46 frames of freefall!!
# WAIT A SECOND!! Terminal velocity in SM64 is -75u/f, whereas Ground Pound is -50u/f (NO! GP is -50u/f? Wait: GP has a 10f startup hover, then -50u/f!! Freefall is FASTER than GP: -75u/f vs -50u/f!!)
# Let's check exact flight time & dist for r_stop in [525..531] with exact target yaw!
best_stars = []
for r_stop in (525, 526, 527, 528, 529, 530, 531):
    jp_gen.copy_to(st512, gj); sj.refresh_base()
    for r in range(513, r_stop + 1):
        gj.step_game(p96_opt[143101 + r])
    st_s = jp_gen.copy(gj)
    # Try 0..3 idle frames to let ACT_LONG_JUMP_LAND finish (or step straight with turn stick!)
    for n_idle in (0, 1, 2):
        for sx in range(-105, -60, 5):
            for sy in range(-110, -75, 5):
                jp_gen.copy_to(st_s, gj); sj.refresh_base()
                for _ in range(n_idle):
                    gj.step_game(GamePad(0, 0, 0))
                star_r = None
                min_d = 99999.0
                min_info = None
                for k in range(1, 70):
                    # While on carpet (y >= 1800 and x > -1600), hold turn stick; once airborne, hold (0, -127) or neutral!
                    if sj.action in (0x00000479, 0x04000440):
                        gj.step_game(GamePad(0, sx, sy))
                    else:
                        gj.step_game(GamePad(0, 0, 0))
                    r_cur = r_stop + n_idle + k
                    d = math.sqrt((sj.pos[0]-SX)**2 + (sj.pos[1]-SY)**2 + (sj.pos[2]-SZ)**2)
                    if d < min_d:
                        min_d = d
                        min_info = (r_cur, round(sj.pos[0],1), round(sj.pos[1],1), round(sj.pos[2],1), round(sj.fvel,1), sj.yaw)
                    if sj.stars >= 92:
                        star_r = r_cur
                        best_stars.append((star_r, r_stop, n_idle, sx, sy, min_info))
                        break
                    if sj.pos[1] < -1300:
                        break

best_stars.sort()
print(f"\nFOUND {len(best_stars)} DIRECT BALLISTIC STAR GRABS (vs v096_opt r=603)!!")
for b in best_stars[:15]:
    print(f"  STAR AT r={b[0]} ({b[0]-603:+d}f vs v096_opt!!) | r_stop={b[1]} idle={b[2]} s=({b[3]},{b[4]}) info={b[5]}")
