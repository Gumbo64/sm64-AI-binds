import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V095_M64 = f"{ROOT}/tools/jp_port/chain/v095.m64"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
_, v95_pads = jp_core.load_m64(V095_M64)
_, v96_pads = jp_core.load_m64(V096_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)

for i in range(143102): g.step_game(v96_pads[i])
sts = {}
for k in range(554):
    if 540 <= k <= 552: sts[k] = jp_gen.copy(g)
    g.step_game(v95_pads[142044 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# First inspect ks=541, 543, 546, 548, 550 frame-by-frame during the ACT_WALKING turn!
print("=== Inspecting turn frames for ks=541, 543, 546, 548 ===")
for ks in (541, 543, 546, 548):
    jp_gen.copy_to(sts[ks], g); sj.refresh_base()
    for _ in range(5): g.step_game(GamePad(0, 0, 0))
    print(f"\nks={ks}: after 5f idle pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} yaw={sj.yaw} act=0x{sj.action:x}")
    for f in range(8):
        sx, sy = stick_for_yaw(25370, sj.lakitu_yaw)
        g.step_game(GamePad(0, sx, sy))
        print(f"  f={f}: pos=({sj.pos[0]:7.1f},{sj.pos[1]:6.1f},{sj.pos[2]:7.1f}) fv={sj.fvel:7.1f} yaw={sj.yaw:6d} act=0x{sj.action:08x}")

# Now do EXACT continuous launch yaw sweep on the last grounded turn frame!
# Notice: on f=0..3, yaw steps 15784 -> 17832 -> 19880 -> 21928 -> 23976 (on ks=546/548)!
# What if on f=3 (when yaw=21928) we pick an EXACT yaw in [22500..25800] (or on f=4 when yaw=23976 we pick [24000..26000])?!
# Even better: also allow air steering (sidewaysSpeed +-10u/f!) AND Ground Pound OR Dive/Freefall directly into RR:S4!
print("\n=== Exact Launch-Yaw + Air-Steer + GP Sweep for DIRECT RR:S4 STAR GRAB!! ===")
best = None
for ks in (541, 543, 546, 548, 550):
    jp_gen.copy_to(sts[ks], g); sj.refresh_base()
    if sj.action != 0x00000479: continue
    seq0 = []
    for _ in range(5):
        p = GamePad(0, 0, 0); g.step_game(p); seq0.append(p)
    if sj.action != 0x00000479: continue
    st0 = jp_gen.copy(g)
    # Try turning for n_full full-step frames (2..5) toward +30000, then 1 frame at exact launch_yaw, then fly!
    for n_full in (2, 3, 4, 5):
        jp_gen.copy_to(st0, g); sj.refresh_base()
        seq1 = list(seq0)
        ok = True
        for _ in range(n_full):
            sx, sy = stick_for_yaw(30000, sj.lakitu_yaw)
            p = GamePad(0, sx, sy); g.step_game(p); seq1.append(p)
            if sj.action not in (0x00000479, 0x04000440):
                ok = False; break
        if not ok: continue
        st1 = jp_gen.copy(g)
        y_cur = sj.yaw
        # Sweep final_yaw in [y_cur - 500 .. y_cur + 2048] step 40!
        for fy in range(max(22500, y_cur - 400), min(26600, y_cur + 2100), 40):
            jp_gen.copy_to(st1, g); sj.refresh_base()
            seq2 = list(seq1)
            sx, sy = stick_for_yaw(fy, sj.lakitu_yaw)
            p = GamePad(0, sx, sy); g.step_game(p); seq2.append(p)
            # Fly until near (-5850, 4950)!
            # Also allow braking or sideways steering during flight!
            for f in range(55):
                # Hold forward stick (same as fy) to slowly adjust fv, or 0
                sx2, sy2 = stick_for_yaw(fy, sj.lakitu_yaw)
                p = GamePad(0, sx2, sy2); g.step_game(p); seq2.append(p)
                if sj.stars > 91:
                    k_star = ks + len(seq2)
                    if best is None or k_star < best[0]:
                        best = (k_star, "DIRECT_AIR", ks, n_full, fy, f, tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq2])
                        print(f"  *** DIRECT AIR STAR GRAB!! k_star={k_star} (+{k_star-313}f!!) ks={ks} nf={n_full} fy={fy} pos={best[6]} ***")
                    break
                pos = sj.pos
                d2d = math.hypot(pos[0] - (-5850.0), pos[2] - 4950.0)
                if d2d < 160 and pos[1] > -650 and sj.action == 0x0100088c:
                    # Ground Pound straight down onto RR:S4!
                    seq3 = list(seq2)
                    for gf in range(55):
                        q = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                        g.step_game(q); seq3.append(q)
                        if sj.stars > 91:
                            k_star = ks + len(seq3)
                            if best is None or k_star < best[0]:
                                best = (k_star, "GROUND_POUND", ks, n_full, fy, f, tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq3])
                                print(f"  *** GROUND POUND STAR GRAB!! k_star={k_star} (+{k_star-313}f!!) ks={ks} nf={n_full} fy={fy} d2d={d2d:.1f} pos={best[6]} ***")
                            break
                        if sj.pos[1] < -1180: break
                    break
                if pos[1] < -1200 or pos[0] < -6600 or pos[2] > 5800: break

if best:
    print("\n=== BEST SKY-BLJ RR:S4 GRAB ===")
    print(best[:7])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_skyblj_exact.json", "w") as fp:
        json.dump({"k_star": best[0], "mode": best[1], "ks": best[2], "meta": list(best[2:7]), "pads": best[7]}, fp)
