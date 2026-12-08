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
for k in range(470): g.step_game(v95_pads[142044 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# Step 1: Walk off onto s118 at k=470..483, land at k=485, turn smoothly via 0 -> +8000 -> +16000 -> +25150!
seq_base = []
for k in range(470, 483):
    p = sj.pos
    ang = int(round(math.atan2(-1150.0 - p[0], -160.0 - p[2]) * 32768.0 / math.pi))
    sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
    pad = GamePad(0, sx, sy)
    g.step_game(pad); seq_base.append(pad)
# Wait until landed on s118 (k=483..487)
for k in range(483, 487):
    pad = GamePad(0, 0, 0); g.step_game(pad); seq_base.append(pad)
st487 = jp_gen.copy(g)
print(f"k=487 on s118: pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.1f} yaw={sj.yaw} act={sj.action:#010x}")

# Step 2: Turn smoothly clockwise (through +0, +8000, +16000 -> aim_yaw) so NEVER ACT_TURNING_AROUND,
# then Z (1f) -> Z+A (ACT_LONG_JUMP) at k=lj_k (494..504)!
best = None
for lj_k in range(494, 505):
    for aim_yaw in range(24600, 25600, 100):
        jp_gen.copy_to(st487, g); sj.refresh_base()
        seq = list(seq_base)
        for k in range(487, lj_k):
            cur = sj.yaw
            # Turn in the POSITIVE direction from -8755 -> 0 -> +16000 -> +25150 (step +7000 max per frame so no turnaround!)
            rem = (aim_yaw - cur) % 65536
            if rem > 32768: rem -= 65536
            # Wait: from -8755 to +25150, positive delta is +33905, negative is -31631 -> force POSITIVE through +0 -> +16000!
            pos_rem = (aim_yaw - cur) % 65536
            if pos_rem <= 40000:
                step = min(6000, pos_rem)
            else:
                step = max(-6000, pos_rem - 65536)
            sx, sy = stick_for_yaw(cur + step, sj.lakitu_yaw)
            btn = 0x2000 if k == lj_k - 1 else 0
            pad = GamePad(btn, sx, sy)
            g.step_game(pad); seq.append(pad)
        # Frame lj_k: press Z+A!
        sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
        pad = GamePad(0xA000, sx, sy); g.step_game(pad); seq.append(pad)
        if sj.action != 0x03000888:
            if aim_yaw == 25100 and lj_k == 498:
                print(f"  debug lj_k=498 failed LJ: pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.1f} yaw={sj.yaw} act={sj.action:#010x}")
            continue
        # Hold backward (aim_yaw + 32768) in air! Whenever ACT_LONG_JUMP_LAND (0x0479), press Z+A!
        blj_hits = 0; min_fv = 0.0; first_land = None
        for f in range(36):
            k_now = lj_k + 1 + f
            sx, sy = stick_for_yaw(aim_yaw + 32768, sj.lakitu_yaw)
            if sj.action == 0x00000479:
                if first_land is None: first_land = k_now
                blj_hits += 1
                btn = 0xA000
            elif sj.action == 0x03000888:
                btn = 0x2000
            else:
                btn = 0
            pad = GamePad(btn, sx, sy); g.step_game(pad); seq.append(pad)
            if sj.fvel < min_fv: min_fv = sj.fvel
            # Check flying off carpet!
            if sj.fvel < -130 and (sj.action & 0x00000800):
                st_fly = jp_gen.copy(g)
                seq_r = list(seq)
                min_d = 99999.0; mp = None; mf = -1
                for rf in range(52):
                    q = GamePad(0, 0, 0); g.step_game(q); seq_r.append(q)
                    if sj.stars > 91:
                        k_star = 470 + len(seq_r)
                        if best is None or k_star < best[0]:
                            best = (k_star, "FREEFALL_K505", lj_k, aim_yaw, blj_hits, round(min_fv,1), 0.0, tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_r])
                            print(f"  *** OMG!! K505 DIRECT FREEFALL GRAB!! k_star={k_star} (+{k_star-313}f!!) lj={lj_k} yaw={aim_yaw} blj={blj_hits} fv={min_fv:.1f} pos={best[7]} ***")
                        break
                    p = sj.pos
                    d2d = math.hypot(p[0]+5850, p[2]-4950)
                    if d2d < min_d: min_d = d2d; mp = p; mf = rf
                    if d2d < 150 and p[1] > -750 and (sj.action & 0x00000800):
                        st_gp = jp_gen.copy(g); seq_gp = list(seq_r)
                        for gf in range(56):
                            gq = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                            g.step_game(gq); seq_gp.append(gq)
                            if sj.stars > 91:
                                k_star = 470 + len(seq_gp)
                                if best is None or k_star < best[0]:
                                    best = (k_star, "GP_K505", lj_k, aim_yaw, blj_hits, round(min_fv,1), round(d2d,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_gp])
                                    print(f"  *** OMG!! K505 GP GRAB!! k_star={k_star} (+{k_star-313}f!!) lj={lj_k} yaw={aim_yaw} blj={blj_hits} fv={min_fv:.1f} d2d={d2d:.1f} pos={best[7]} ***")
                                break
                            if sj.pos[1] < -1180: break
                        jp_gen.copy_to(st_gp, g); sj.refresh_base()
                    if p[0] < -7200 or p[2] > 6600 or p[1] < -1300: break
                if min_d < 700:
                    print(f"    near: lj={lj_k} yaw={aim_yaw} blj={blj_hits} fv={min_fv:.1f} min_d={min_d:.0f} rf={mf} mp={tuple(round(v,1) for v in mp)}")
                jp_gen.copy_to(st_fly, g); sj.refresh_base()
                break
            if sj.pos[1] < 1300 or sj.pos[0] < -2500: break
        if blj_hits >= 2 and min_fv < -30:
            print(f"  BLJ! lj={lj_k} yaw={aim_yaw} land_k={first_land} hits={blj_hits} min_fv={min_fv:.1f} end={tuple(round(v,1) for v in sj.pos)}")

if best:
    print("\n*** K505 EARLY BLJ WINNER ***:", best[:8])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_k505_win.json", "w") as fp:
        json.dump({"k_star": best[0], "mode": best[1], "meta": list(best[2:8]), "pads": best[8]}, fp)
