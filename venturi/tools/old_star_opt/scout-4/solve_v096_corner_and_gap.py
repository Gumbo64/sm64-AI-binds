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
for r in range(1, 138):
    pad = pus[116446 + r]
    if r >= 129:
        pad = GamePad(pad.button, -128, -128)
    gj.step_game(pad)
st137 = jp_gen.copy(gj)

# Part 1: Find highest fv at r=164 ACT_JUMP_LAND (357,-1116,3929) with yaw=-8192!
print("=== Part 1: Fine-tuning Rollout lateral stick + r=154 Jump-Kick! ===")
best_c = []
for ang10 in range(1950, 2220, 10):
    ang = ang10 / 10.0
    sx = int(round(127 * math.cos(math.radians(ang))))
    sy = int(round(127 * math.sin(math.radians(ang))))
    for r_e in (144, 145, 146):
        jp_gen.copy_to(st137, gj); sj.refresh_base()
        for r in range(138, 154):
            pad_us = pus[116446 + r]
            if r <= r_e:
                gj.step_game(GamePad(pad_us.button, sx, sy))
            else:
                gj.step_game(GamePad(pad_us.button, -128, -128))
        if sj.action != 0x0c000232 or abs(sj.pos[0] - 357.0) > 2.0 or abs(sj.pos[2] - 3929.0) > 2.0 or sj.fvel < 47.0:
            continue
        fv153 = sj.fvel
        # r=154: try US stick (-48,-29) and (0,0) with 0xc000 to trigger ACT_JUMP_KICK!
        st153 = jp_gen.copy(gj)
        for s154 in ((-48, -29), (0, 0), (-32, -32)):
            jp_gen.copy_to(st153, gj); sj.refresh_base()
            gj.step_game(GamePad(0xc000, s154[0], s154[1]))
            if sj.action != 0x018008ac:
                continue
            for r in range(155, 165):
                gj.step_game(GamePad(0xc000 if r < 164 else 0x0000, -128, -128))
            if sj.action == 0x04000471 and abs(sj.pos[0] - 357.0) < 2.0 and abs(sj.pos[2] - 3929.0) < 2.0:
                best_c.append((sj.fvel, fv153, sx, sy, r_e, s154, sj.yaw))

best_c.sort(reverse=True)
print(f"FOUND {len(best_c)} ZERO-RAM-EDIT +0f (r=164) ACT_JUMP_LAND LAUNCHES!!")
for b in best_c[:10]:
    print(f"  r=164 (+0f!): fv164={b[0]:.2f} (fv153={b[1]:.2f}) yaw={b[6]} | lat=({b[2]:4d},{b[3]:4d}) r<= {b[4]} s154={b[5]}")

if not best_c:
    sys.exit(0)

# Part 2: Take the TOP corner launch state and cross the 1708u gap to (-1205,-1116,4619)!
top = best_c[0]
_, _, sx_best, sy_best, re_best, s154_best, _ = top
jp_gen.copy_to(st137, gj); sj.refresh_base()
for r in range(138, 154):
    pad_us = pus[116446 + r]
    gj.step_game(GamePad(pad_us.button, sx_best, sy_best) if r <= re_best else GamePad(pad_us.button, -128, -128))
gj.step_game(GamePad(0xc000, s154_best[0], s154_best[1]))
for r in range(155, 164):
    gj.step_game(GamePad(0xc000, -128, -128))
# Now at r=163 (last air frame of Jump-Kick, about to land on r=164!)
st163 = jp_gen.copy(gj)

print("\n=== Part 2: Launch ACT_DOUBLE_JUMP from real r=164 corner state & cross the 1708u gap!! ===")
us_dj = [pus[116446 + r] for r in range(165, 218)]
landings = []
# Try 0, 1, 2, 3 ground turn frames on ACT_JUMP_LAND (r=164..164+ex_t-1) with stick=(-127,-78) (yaw=-10788) or other turn sticks,
# then replay US Double Jump sequence with shifted k_kick (or direct replay)!
for ex_t in (0, 1, 2, 3):
    for turn_stick in ((-127, -78), (-128, -60), (-128, -40), (-128, -20), (-128, 0), (-128, -90)):
        jp_gen.copy_to(st163, gj); sj.refresh_base()
        # r=164: land in ACT_JUMP_LAND with A=0 (rising edge prep) + turn_stick!
        gj.step_game(GamePad(0x0000, turn_stick[0], turn_stick[1]))
        # Extra ground turn frames (still ACT_JUMP_LAND, A=0)
        for _ in range(ex_t):
            gj.step_game(GamePad(0x0000, turn_stick[0], turn_stick[1]))
        # Check yaw/fv right before Double Jump
        yaw_pre = sj.yaw
        fv_pre = sj.fvel
        st_pre = jp_gen.copy(gj)
        # Launch ACT_DOUBLE_JUMP! Replay us_dj, and also try shifting the B-kick frame by dk in [-2..+4]!
        # First find where US presses B (0x4000) in us_dj:
        b_idx = next((i for i, p in enumerate(us_dj) if (p.button & 0x4000) and i > 10), 31)
        for dk in range(-2, 5):
            jp_gen.copy_to(st_pre, gj); sj.refresh_base()
            k_kick = b_idx + dk
            for k in range(len(us_dj)):
                if k == 0:
                    # Ensure A is pressed!
                    gj.step_game(GamePad(0x8000, us_dj[0].stick_x, us_dj[0].stick_y))
                elif k < k_kick:
                    # Hold A, no B; if dk > 0 and k >= b_idx, keep braking like us_dj[b_idx-1]!
                    src = us_dj[min(k, b_idx - 1)]
                    gj.step_game(GamePad(src.button & ~0x4000, src.stick_x, src.stick_y))
                elif k == k_kick:
                    # Press A+B to Jump-Kick!
                    gj.step_game(GamePad(0xc000, us_dj[b_idx].stick_x, us_dj[b_idx].stick_y))
                else:
                    src = us_dj[min(k - dk, len(us_dj) - 1)]
                    gj.step_game(src)
                # Check landing on target platform (x < -1050, y == -1116, z > 4400)!
                if sj.pos[0] < -1050.0 and abs(sj.pos[1] - (-1116.0)) < 1.0 and sj.pos[2] > 4400.0:
                    r_land = 164 + ex_t + 1 + k
                    landings.append((r_land, -sj.fvel, ex_t, turn_stick, dk, yaw_pre, fv_pre, sj.pos[0], sj.pos[2], sj.yaw, sj.action))
                    break
                if sj.pos[1] < -1300.0:
                    break

landings.sort()
print(f"FOUND {len(landings)} REAL ZERO-RAM-EDIT GAP LANDINGS ON (-1205,-1116,4619) PLATFORM!!")
for L in landings[:20]:
    r_land, nfv, ex_t, ts, dk, yp, fp, lx, lz, lyaw, lact = L
    print(f"  r_land={r_land} (vs US 211: {r_land-211:+d}f!) pos=({lx:.1f},-1116.0,{lz:.1f}) fv={-nfv:.2f} yaw={lyaw} act={lact:x} | ex_t={ex_t} ts={ts} dk={dk:+d} pre=(yaw={yp},fv={fp:.2f})")
