import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
_, v95_pads = jp_core.load_m64(f"{ROOT}/tools/jp_port/chain/v095.m64")
_, v96_pads = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)

for i in range(143102): g.step_game(v96_pads[i])
for k in range(445): g.step_game(v95_pads[142044 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Drop onto s118 cleanly by k=480 (using our proven k=445 -> (-1032, -250) -> step off -> GP onto s118, wait for ACT_IDLE!)
# Actually: at k=466 Mario was at (-1074.5, 1690.0, -253.8) -> GP -> landed on s118 at k=487 (-1105.5, 1541.0, -253.8).
# Let's walk straight to (-1045, -160) by k=459, GP at k=460 -> lands on s118 at k=478 -> ACT_IDLE at k=484!!
seq_base = []
for k in range(445, 486):
    p = sj.pos
    if k < 460:
        ang = int(round(math.atan2(-1065.0 - p[0], -160.0 - p[2]) * 32768.0 / math.pi))
        sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
        pad = GamePad(0, sx, sy)
    elif k == 460 and (sj.action & 0x00000800):
        pad = GamePad(0x2000, 0, 0)
    elif (sj.action & 0x00000800) and k <= 465 and sj.action != 0x008008a9:
        pad = GamePad(0x2000, 0, 0)
    else:
        pad = GamePad(0, 0, 0)
    g.step_game(pad); seq_base.append(pad)
    if k in (459, 463, 475, 480, 485):
        fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
        print(f"  k={k+1}: pos={tuple(round(v,1) for v in sj.pos)} fh={fh:.1f} fv={sj.fvel:.1f} act={sj.action:#010x}")
st486 = jp_gen.copy(g)

# Now test BOTH:
# (A) aim_yaw = 15784 (pure west BLJ into x=-1576 wall!) starting at lj_k in 491..505 -> see if x=-1576 wall catches Mario at k=515..535!!
# (B) aim_yaw = 25260 (diagonal SE->NW BLJ straight toward RR:S4) from s118!
print("\n=== Testing k=505 ON-CARPET BLJ (yaw=15784 into x=-1576 wall AND yaw=25260 direct!) ===")
for aim_yaw in (15784, 16384, 25260):
    for lj_k in range(491, 507, 2):
        jp_gen.copy_to(st486, g); sj.refresh_base()
        seq = list(seq_base)
        for k in range(486, lj_k):
            if k < lj_k - 6:
                pad = GamePad(0, 0, 0)
            elif k < lj_k - 1:
                sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
                pad = GamePad(0, sx, sy)
            else:
                sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
                pad = GamePad(0x2000, sx, sy)
            g.step_game(pad); seq.append(pad)
        sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
        pad = GamePad(0xA000, sx, sy); g.step_game(pad); seq.append(pad)
        if sj.action != 0x03000888: continue
        ay = sj.yaw
        prev_a = True; hits = 0; min_fv = 0.0; first_land = None; k_700 = None
        for f in range(48):
            k_now = lj_k + 1 + f
            sx, sy = stick_for_yaw(ay + 32768, sj.lakitu_yaw)
            if sj.action == 0x00000479 and not prev_a:
                if first_land is None: first_land = k_now
                hits += 1
                btn = 0xA000; prev_a = True
            else:
                btn = 0x2000; prev_a = False
            g.step_game(GamePad(btn, sx, sy))
            if sj.fvel < min_fv: min_fv = sj.fvel
            if sj.fvel < -650 and k_700 is None:
                k_700 = (k_now, round(sj.fvel,1), tuple(round(v,1) for v in sj.pos))
            if sj.pos[1] < 1300 or sj.pos[0] < -2500: break
        if hits >= 4:
            print(f"  aim={aim_yaw} lj={lj_k} ay={ay} land={first_land} hits={hits} min_fv={min_fv:.1f} k700={k_700} end={tuple(round(v,1) for v in sj.pos)}")
