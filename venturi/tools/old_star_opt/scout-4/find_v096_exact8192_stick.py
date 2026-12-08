import os, sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 138):
    gj.step_game(pus[116446 + r])
    if r == 134: st134 = jp_gen.copy(gj)
    if r == 135: st135 = jp_gen.copy(gj)

# Find exact (sx, sy) at r=136 (from st135, ACT_WALKING yaw=-9224) that sets Mario yaw == -8192 EXACTLY!
# First coarse scan at radius 60..127 to find angle region, then exhaustive step=1 in that cone!
best_err = 99999; best_s = None
for sx in range(-128, 128, 8):
    for sy in range(-128, 128, 8):
        if sx*sx + sy*sy < 900: continue
        jp_gen.copy_to(st135, gj); sj.refresh_base()
        gj.step_game(GamePad(0, sx, sy))
        err = abs(sj.yaw - (-8192))
        if err < best_err:
            best_err = err; best_s = (sx, sy, sj.yaw)
print(f"Coarse best at r=136: s=({best_s[0]},{best_s[1]}) -> yaw={best_s[2]} (err={best_err})")

# Fine scan ALL (sx, sy) around the ray through best_s (all radii!) to hit EXACT yaw == -8192!
ang0 = math.atan2(best_s[1], best_s[0])
exact_sticks = []
for sx in range(-128, 128):
    for sy in range(-128, 128):
        if sx*sx + sy*sy < 400: continue
        ang = math.atan2(sy, sx)
        da = abs((ang - ang0 + math.pi) % (2 * math.pi) - math.pi)
        if da > 0.12: continue
        jp_gen.copy_to(st135, gj); sj.refresh_base()
        gj.step_game(GamePad(0, sx, sy))
        if sj.yaw == -8192:
            exact_sticks.append((sx*sx + sy*sy, sx, sy))
exact_sticks.sort(reverse=True)
print(f"EXACT yaw == -8192 sticks at r=136: {len(exact_sticks)} found! Top 10 (max mag): {exact_sticks[:10]}")

# Now test the strongest exact -8192 stick through r=136..164 (Dive at 137 -> Rollout at 138 -> Jump-Kick at 154 -> r=164!!)!
if not exact_sticks:
    # Check r=137 (after 1 walk frame at best_s) or 1 C-button press to nudge cam_yaw!
    print("No exact -8192 at r=136; checking r=137 with C-left/right or 1 walk frame...")
    for cbtn in (0, 0x0001, 0x0002):
        jp_gen.copy_to(st135, gj); sj.refresh_base()
        gj.step_game(GamePad(cbtn, best_s[0], best_s[1]))
        st136 = jp_gen.copy(gj)
        for sx in range(-128, 128):
            for sy in range(-128, 128):
                if sx*sx + sy*sy < 400: continue
                ang = math.atan2(sy, sx)
                da = abs((ang - ang0 + math.pi) % (2 * math.pi) - math.pi)
                if da > 0.15: continue
                jp_gen.copy_to(st136, gj); sj.refresh_base()
                gj.step_game(GamePad(0x4000, sx, sy))
                if sj.yaw == -8192:
                    exact_sticks.append((sx*sx + sy*sy, sx, sy, cbtn))
        if exact_sticks: break
    exact_sticks.sort(reverse=True)
    print(f"Found at r=137: {len(exact_sticks)}, top 5: {exact_sticks[:5]}")

if exact_sticks:
    sx0, sy0 = exact_sticks[0][1], exact_sticks[0][2]
    print(f"\nTracing REAL ZERO-RAM-EDIT JP r=136..165 with exact -8192 stick ({sx0}, {sy0}):")
    jp_gen.copy_to(st135, gj); sj.refresh_base()
    gj.step_game(GamePad(0, sx0, sy0))       # r=136 walk -> yaw=-8192!
    gj.step_game(GamePad(0x4000, sx0, sy0))  # r=137 Dive!
    print(f"  r=137: pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw} a=0x{sj.action:x}")
    for r in range(138, 166):
        b = pus[116446 + r].button
        gj.step_game(GamePad(b, sx0, sy0))
        if r in (138, 146, 147, 152, 153, 154, 163, 164, 165):
            print(f"  r={r:3d}: pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) fv={sj.fvel:5.2f} yaw={sj.yaw} a=0x{sj.action:x}")
