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
# Start from k=480 in v95: pos=(-1037.6, 1690.0, -259.8) — right on the west edge of y=1690!
for k in range(480): g.step_game(v95_pads[142044 + k])
st480 = jp_gen.copy(g)
print(f"k=480: pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.1f} yaw={sj.yaw} act={sj.action:#010x}")

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# At k=480: stop to ACT_IDLE (5f, stays at x=-1037, z=-220!), then snap to aim_yaw (+25150) for 5f (runs SE to x=-990, z=-270!),
# wait: we want Mario to land on s118 at k=505..512 (s118 center is (-1170, 1640, -160), extends to x=-900, z=-10)!
# Even better: walk north along x=-1035 to (-1035, 1690, -100) by k=488, stop to ACT_IDLE (or slow turn), then 4f of aim_yaw (+25150) -> Z -> Z+A!
# Check exact position at LJ and landing on s118!
best = None
for lj_k in range(490, 506, 2):
    for aim_yaw in range(24500, 25800, 150):
        jp_gen.copy_to(st480, g); sj.refresh_base()
        seq = []
        # Walk north to z=-100 along x=-1030, then stop 3f, then run aim_yaw 4f -> Z (1f) -> Z+A!
        for k in range(480, lj_k):
            p = sj.pos
            if k < lj_k - 9:
                # Walk to (-1030, -90)
                ang = int(round(math.atan2(-1030.0 - p[0], -90.0 - p[2]) * 32768.0 / math.pi))
                sx, sy = stick_for_yaw(ang, sj.lakitu_yaw)
                pad = GamePad(0, sx, sy)
            elif k < lj_k - 5:
                # Brake/idle so yaw snaps cleanly!
                pad = GamePad(0, 0, 0)
            elif k < lj_k - 1:
                sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
                pad = GamePad(0, sx, sy)
            else:
                sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
                pad = GamePad(0x2000, sx, sy)
            g.step_game(pad); seq.append(pad)
        # Frame lj_k: press Z+A!
        sx, sy = stick_for_yaw(aim_yaw, sj.lakitu_yaw)
        pad = GamePad(0xA000, sx, sy); g.step_game(pad); seq.append(pad)
        if sj.action != 0x03000888:
            if aim_yaw == 25100 and lj_k == 496:
                print(f"  debug lj=496 not LJ: pos={tuple(round(v,1) for v in sj.pos)} fv={sj.fvel:.1f} yaw={sj.yaw} act={sj.action:#010x}")
            continue
        # Hold backward (aim_yaw + 32768) in air! Whenever ACT_LONG_JUMP_LAND (0x0479), press Z+A!
        blj_hits = 0; min_fv = 0.0; first_land = None
        for f in range(46):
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
            if sj.fvel < -120 and (sj.action & 0x00000800):
                st_fly = jp_gen.copy(g); seq_r = list(seq)
                min_d = 99999.0; mp = None; mf = -1
                for rf in range(55):
                    q = GamePad(0, 0, 0); g.step_game(q); seq_r.append(q)
                    if sj.stars > 91:
                        k_star = 480 + len(seq_r)
                        if best is None or k_star < best[0]:
                            best = (k_star, "FREEFALL_K505", lj_k, aim_yaw, first_land, blj_hits, round(min_fv,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_r])
                            print(f"  *** OMG!! K505 DIRECT FREEFALL GRAB!! k_star={k_star} (+{k_star-313}f!!) lj={lj_k} yaw={aim_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} pos={best[7]} ***")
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
                                k_star = 480 + len(seq_gp)
                                if best is None or k_star < best[0]:
                                    best = (k_star, "GP_K505", lj_k, aim_yaw, first_land, blj_hits, round(d2d,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq_gp])
                                    print(f"  *** OMG!! K505 GP GRAB!! k_star={k_star} (+{k_star-313}f!!) lj={lj_k} yaw={aim_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} d2d={d2d:.1f} pos={best[7]} ***")
                                break
                            if sj.pos[1] < -1180: break
                        jp_gen.copy_to(st_gp, g); sj.refresh_base()
                    if p[0] < -7200 or p[2] > 6600 or p[1] < -1300: break
                if min_d < 900:
                    print(f"    near: lj={lj_k} yaw={aim_yaw} land={first_land} blj={blj_hits} fv={min_fv:.1f} min_d={min_d:.0f} rf={mf} mp={tuple(round(v,1) for v in mp)}")
                jp_gen.copy_to(st_fly, g); sj.refresh_base()
            if sj.pos[1] < 1300 or sj.pos[0] < -2500: break
        if blj_hits >= 2:
            print(f"  BLJ! lj={lj_k} yaw={aim_yaw} land_k={first_land} hits={blj_hits} min_fv={min_fv:.1f} end={tuple(round(v,1) for v in sj.pos)}")

if best:
    print("\n*** K505 EARLY BLJ WINNER ***:", best[:8])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_k505_win.json", "w") as fp:
        json.dump({"k_star": best[0], "mode": best[1], "meta": list(best[2:8]), "pads": best[8]}, fp)
