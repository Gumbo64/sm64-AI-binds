import sys, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")
_, pus = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 125): gj.step_game(pus[116446 + r])
st124 = jp_gen.copy(gj)

# Inspect r0=129 detailed frame-by-frame r=125..148 first to see how it entered instant ACT_DIVE_SLIDE at r=137!
print("=== Detailed r0=129 (r=125..148) ===")
jp_gen.copy_to(st124, gj); sj.refresh_base()
for r in range(125, 149):
    pad = pus[116446 + r]
    if r >= 129:
        pad = GamePad(pad.button, -128, -128)
    gj.step_game(pad)
    print(f"r={r:3d} btn={pad.button:04x} pos=({sj.pos[0]:6.1f},{sj.pos[1]:7.1f},{sj.pos[2]:6.1f}) "
          f"fv={sj.fvel:5.2f} yaw={sj.yaw:6d} act={sj.action:08x}")

# Now scan: from r=125..137, vary turning earlier/later or diving on r_dive in [133..139]
# Wait: in r0=129, Mario turned to yaw=-8192 at r=132, stayed in WALKING until r=136 (freefall over crack!),
# then r=137 B -> instant ACT_DIVE_SLIDE at (680.0, 3777.9)!
# What if Mario simply turns toward (-128,-128) starting at r_turn, with stick=(sx,sy) during r=125..r_turn-1 to adjust (x,z) at r=137 so z is 30..100u smaller (more south)?
# Wait: at r=125..128, Mario is in ACT_JUMP_LAND (125..127) then ACT_WALKING (128..135).
# If Mario starts turning LEFT (negative x) EARLIER (on r=128..131 with stick=(-128, 0) or (-128, +50)), he moves MORE -x and LESS +z!
print("\n=== Scanning pre-turn stick (r=128..r_t) -> (-128,-128) -> US/shifted B+A rollout + Jump-Kick! ===")
hits = []
for r_t in range(129, 136):
    for sx in (-128, -100, -60, 0, 60, 128):
        for sy in (-128, -60, 0, 60, 128):
            jp_gen.copy_to(st124, gj); sj.refresh_base()
            # step 125..135
            for r in range(125, 136):
                pad = pus[116446 + r]
                if r < 128:
                    gj.step_game(pad)
                elif r < r_t:
                    gj.step_game(GamePad(0, sx, sy))
                else:
                    gj.step_game(GamePad(0, -128, -128))
            if sj.action == 0x100342 or sj.pos[1] < -1120:
                continue
            st135 = jp_gen.copy(gj)
            # Try r_dive in 135..140: wait in WALKING with (0,-128,-128) until r_dive, then B (0x4000,-128,-128)
            for r_dive in range(136, 141):
                jp_gen.copy_to(st135, gj); sj.refresh_base()
                for r in range(136, r_dive):
                    gj.step_game(GamePad(0, -128, -128))
                # Press B to dive (if walking/freefall -> ACT_DIVE or ACT_DIVE_SLIDE)
                gj.step_game(GamePad(0x4000, -128, -128))
                # Advance until ACT_DIVE_SLIDE, then immediately press A (0x8000) to Rollout!
                rolled = False
                jk_done = False
                landed_jl = None
                for k in range(1, 35):
                    act = sj.action
                    if not rolled and act == 0x00880456:
                        gj.step_game(GamePad(0x8000, -128, -128))
                        rolled = True
                    elif rolled and act == 0x0c000232: # ACT_FORWARD_ROLLOUT_LAND
                        gj.step_game(GamePad(0x8000, -128, -128)) # A only -> ACT_JUMP
                    elif rolled and act == 0x03000880 and not jk_done: # ACT_JUMP -> Jump-Kick!
                        gj.step_game(GamePad(0xc000, -128, -128))
                        jk_done = True
                    else:
                        gj.step_game(GamePad(0, -128, -128))
                    if jk_done and sj.action == 0x04000471: # ACT_JUMP_LAND!
                        r_end = r_dive + k
                        if abs(sj.pos[0] - 357.0) < 2.0 and abs(sj.pos[2] - 3929.0) < 2.0 and sj.fvel > 50.0:
                            landed_jl = (r_end, sj.fvel, sj.yaw, sj.pos[0], sj.pos[2])
                        break
                    if sj.pos[1] < -1150 or sj.action in (0x00020466, 0x010208b6, 0x00100342):
                        break
                if landed_jl:
                    hits.append((landed_jl[0], -landed_jl[1], r_t, sx, sy, r_dive, landed_jl))

hits.sort()
print(f"FOUND {len(hits)} CLEAN ZERO-RAM-EDIT CORNER LAUNCH STATES (ACT_JUMP_LAND @ (357,-1116,3929), fv>50)!!")
for h in hits[:20]:
    r_end, nfv, r_t, sx, sy, r_dive, info = h
    print(f"  r_end={r_end} (delta={r_end-164:+d}f!) fv={-nfv:.2f} yaw={info[2]} pos=({info[3]:.1f},{info[4]:.1f}) | r_t={r_t} pre=({sx},{sy}) r_dive={r_dive}")
