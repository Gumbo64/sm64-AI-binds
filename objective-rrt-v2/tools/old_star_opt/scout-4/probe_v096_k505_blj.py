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
st470 = jp_gen.copy(g)
print(f"k=470: pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.1f} yaw={sj.yaw} act={sj.action:#010x}")

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# At k=470 Mario is at (-952, 1690, -318). s118 reaches (-1167, 1632, -160) with dy=+8.64 at k=505!
# Let's walk Mario to (-1020, 1690, -160), face yaw=25260 (aimed directly AWAY from RR:S4 (-5850, 4950)!!),
# wait: if we face yaw=25260 BEFORE jumping onto s118, we don't even need 5 turn frames after BLJ!!
# WAIT A SECOND!!
# Vector from (-1250, -160) to (-5850, 4950) is dx=-4600, dz=+5110 -> backward travel direction = (-4600, +5110) -> face_yaw = atan2(+4600, -5110) = +24150!!
# Wait: check sign! In SM64, pos += fv * (sin(yaw), cos(yaw)).
# If fv < 0, pos += |fv| * (-sin(yaw), -cos(yaw)).
# We want (-sin(yaw), -cos(yaw)) proportional to (-4600, +5110), so (sin(yaw), cos(yaw)) proportional to (+4600, -5110) -> atan2(+4600, -5110) = 2.408 rad = +25115!!
# OMG!! IF WE FACE yaw ≈ +25115 WHILE BLJ'ING ON s118 AT k=505..520, WE BLJ **STRAIGHT TOWARD RR:S4** AND FLY RIGHT OFF THE CARPET INTO RR:S4 WITH **ZERO** TURN FRAMES!!

# Let's test! From k=470, walk to (-1000, 1690, -160), turn to face +25115 (southeast), do a long jump at k=485..495 onto s118 at k=505..512, and mash Z+A!
best = None
for lj_k in range(482, 502, 2):
    for target_z in (-160, -140, -180):
        for aim_yaw in (24800, 25000, 25150, 25300):
            jp_gen.copy_to(st470, g); sj.refresh_base()
            seq = []
            # Walk toward (-1020, target_z) until k = lj_k - 5, then run in aim_yaw for 4f, then Z+A long jump!
            for k in range(470, lj_k):
                p = sj.pos
                if k < lj_k - 5:
                    tx, tz = -1015.0, float(target_z)
                    ang = int(round(math.atan2(tx - p[0], tz - p[2]) * 32768.0 / math.pi))
                    sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
                    pad = GamePad(0, sx, sy)
                else:
                    sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
                    # Press Z on lj_k-1? Wait: crouch_slide needs Z while moving, then A on next frame!
                    btn = 0x2000 if k == lj_k - 1 else 0
                    pad = GamePad(btn, sx, sy)
                g.step_game(pad); seq.append(pad)
            # Frame lj_k: Z+A to start ACT_LONG_JUMP!
            sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
            pad = GamePad(0xA000, sx, sy); g.step_game(pad); seq.append(pad)
            if sj.action != 0x03000888:
                continue
            # Hold BACKWARD (aim_yaw + 32768) in air to reverse fv < 0 before landing on s118!
            # Once on s118 (ACT_LONG_JUMP_LAND), mash Z+A for n_blj times, then release into FREEFALL straight at RR:S4!
            st_post_lj = jp_gen.copy(g)
            seq_lj = list(seq)
            blj_hits = 0
            landed_k = None
            for f in range(55):
                k_now = lj_k + 1 + f
                sx, sy = stick_for_yaw(aim_yaw + 32768, sj.lakitu_yaw)
                if sj.action == 0x00000479: # ACT_LONG_JUMP_LAND
                    if landed_k is None: landed_k = k_now
                    blj_hits += 1
                    btn = 0xA000
                elif sj.action == 0x03000888:
                    btn = 0x2000
                else:
                    btn = 0
                pad = GamePad(btn, sx, sy); g.step_game(pad); seq_lj.append(pad)
                if sj.fvel < -120 and blj_hits >= 3:
                    # Try releasing right here (or continuing to fly off carpet!)
                    # Wait: we're already flying toward RR:S4! Check if continuing without Z+A flies straight to RR:S4!
                    st_rel = jp_gen.copy(g)
                    seq_r = list(seq_lj)
                    for rf in range(65):
                        q = GamePad(0, 0, 0); g.step_game(q); seq_r.append(q)
                        if sj.stars > 91:
                            k_star = 470 + len(seq_r)
                            if best is None or k_star < best[0]:
                                best = (k_star, "FREEFALL_EARLY", lj_k, target_z, aim_yaw, blj_hits, round(sj.fvel,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_r])
                                print(f"  *** OMG!! EARLY FREEFALL GRAB!! k_star={k_star} (+{k_star-313}f!!) lj_k={lj_k} tz={target_z} yaw={aim_yaw} blj={blj_hits} pos={best[7]} ***")
                            break
                        p = sj.pos
                        d2d = math.hypot(p[0]+5850, p[2]-4950)
                        if d2d < 140 and p[1] > -750 and (sj.action & 0x00000800):
                            st_gp = jp_gen.copy(g)
                            seq_gp = list(seq_r)
                            for gf in range(60):
                                gq = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                                g.step_game(gq); seq_gp.append(gq)
                                if sj.stars > 91:
                                    k_star = 470 + len(seq_gp)
                                    if best is None or k_star < best[0]:
                                        best = (k_star, "GP_EARLY", lj_k, target_z, aim_yaw, blj_hits, round(d2d,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_gp])
                                        print(f"  *** OMG!! EARLY GP GRAB!! k_star={k_star} (+{k_star-313}f!!) lj_k={lj_k} tz={target_z} yaw={aim_yaw} blj={blj_hits} d2d={d2d:.1f} pos={best[7]} ***")
                                    break
                                if sj.pos[1] < -1180: break
                            jp_gen.copy_to(st_gp, g); sj.refresh_base()
                        if p[0] < -7000 or p[2] > 6500 or p[1] < -1300: break
                    jp_gen.copy_to(st_rel, g); sj.refresh_base()
                if sj.pos[1] < 1200 or sj.pos[0] < -2500: break
            if blj_hits >= 2:
                print(f"  BLJ HIT! lj_k={lj_k} tz={target_z} yaw={aim_yaw} landed_k={landed_k} hits={blj_hits} end_pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.1f}")

if best:
    print("\n=== EARLY BLJ WINNER!! ===", best[:8])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_early_blj_win.json", "w") as fp:
        json.dump({"k_star": best[0], "mode": best[1], "meta": list(best[2:8]), "pads": best[8]}, fp)
