import sys, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
hdr, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102 + 430):
    gj.step_game(p96_opt[i])
for k in range(15):
    gj.step_game(GamePad(0, 0, 0))
r_stop = 445
st_stop = jp_gen.copy(gj)
print(f"Stopped at r={r_stop}: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} yaw={sj.yaw}", flush=True)

# Fine 0.25-deg stick pairs around 220..236
sticks = []
seen = set()
for d4 in range(220*4, 236*4 + 1):
    deg = d4 / 4.0
    sx = int(round(127 * math.cos(math.radians(deg))))
    sy = int(round(127 * math.sin(math.radians(deg))))
    if (sx, sy) not in seen:
        seen.add((sx, sy))
        sticks.append((deg, sx, sy))

SX, SY, SZ = -5739.1, -885.2, 4954.3
best_sol = None
best_miss = 9999.0

for n_wait in range(19, 34):
    jp_gen.copy_to(st_stop, gj); sj.refresh_base()
    for _ in range(n_wait): gj.step_game(GamePad(0, 0, 0))
    st_w = jp_gen.copy(gj)
    for nw in (4, 5, 6, 7):
        for deg, sx, sy in sticks:
            jp_gen.copy_to(st_w, gj); sj.refresh_base()
            for _ in range(nw): gj.step_game(GamePad(0, sx, sy))
            if sj.fvel < 10.0 or sj.pos[1] < 1685: continue
            gj.step_game(GamePad(0x2000, sx, sy))
            gj.step_game(GamePad(0xa000, sx, sy))
            if sj.action != 0x03000888: continue
            r_cur = r_stop + n_wait + nw + 2
            landed = False; n_air = 0
            for _ in range(34):
                gj.step_game(GamePad(0x2000, -sx, -sy))
                r_cur += 1; n_air += 1
                if sj.action == 0x00000479 and abs(sj.pos[1] - 1690.0) > 1.0:
                    landed = True; break
                if sj.pos[1] < 1400: break
            if not landed or r_cur < 504 or r_cur > 516 or sj.fvel > -2.0:
                continue
            # Pump until Mario pops off c118 (act != 0x479) OR reaches fv <= -135!
            st_l = jp_gen.copy(gj)
            for np_f in range(10, 20):
                jp_gen.copy_to(st_l, gj); sj.refresh_base()
                r2 = r_cur
                for p_i in range(np_f):
                    btn = 0xa000 if (p_i % 2 == 0) else 0x2000
                    gj.step_game(GamePad(btn, -sx, -sy))
                    r2 += 1
                if sj.fvel > -125.0 or sj.pos[1] < 1400: continue
                st_f = jp_gen.copy(gj)
                # Try holding forward (sx,sy) to accelerate/brake, neutral (0,0), or backward (-sx,-sy)!
                for steer_name, s_dir in [("back", (-sx, -sy)), ("fwd", (sx, sy)), ("neut", (0, 0))]:
                    k_list = [0] if steer_name == "neut" else [4, 10, 18, 28, 40]
                    for k_acc in k_list:
                        jp_gen.copy_to(st_f, gj); sj.refresh_base()
                        for kf in range(1, 56):
                            s_xy = s_dir if kf <= k_acc else (0, 0)
                            gj.step_game(GamePad(0, s_xy[0], s_xy[1]))
                            rf = r2 + kf
                            if sj.stars >= 92:
                                if best_sol is None or rf < best_sol[0]:
                                    best_sol = (rf, n_wait, nw, deg, n_air, r_cur, np_f, steer_name, s_dir, k_acc, kf, (sx, sy), sj.yaw)
                                    print(f"  *** NEW BEST STAR r={rf} ({rf-603:+d}f!!) | wait={n_wait} nw={nw} deg={deg:.2f} r_land={r_cur} np_f={np_f} {steer_name}:{k_acc} kf={kf} yaw={sj.yaw} ***", flush=True)
                                break
                            if sj.pos[1] < -800 and sj.pos[1] > -1000:
                                d = math.dist(sj.pos, (SX, SY, SZ))
                                if d < best_miss:
                                    best_miss = d
                                    if d < 500:
                                        print(f"    close miss d={d:.1f} @ r={rf} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) | wait={n_wait} nw={nw} deg={deg:.2f} r_land={r_cur} np_f={np_f} {steer_name}:{k_acc}", flush=True)
                            if sj.pos[1] < -1100: break

print(f"Done. best_miss={best_miss:.1f}")
if best_sol:
    rf, n_wait, nw, deg, n_air, r_cur, np_f, steer_name, s_dir, k_acc, kf, (sx, sy), yw = best_sol
    out_pads = list(p96_opt[:143102 + 430])
    out_pads.extend([GamePad(0, 0, 0)] * (15 + n_wait))
    out_pads.extend([GamePad(0, sx, sy)] * nw)
    out_pads.append(GamePad(0x2000, sx, sy))
    out_pads.append(GamePad(0xa000, sx, sy))
    out_pads.extend([GamePad(0x2000, -sx, -sy)] * n_air)
    for p_i in range(np_f):
        btn = 0xa000 if (p_i % 2 == 0) else 0x2000
        out_pads.append(GamePad(btn, -sx, -sy))
    for i_f in range(1, kf + 1):
        s_xy = s_dir if i_f <= k_acc else (0, 0)
        out_pads.append(GamePad(0, s_xy[0], s_xy[1]))
    gj3 = jp_gen.create_game(); sj3 = jp_core.FastState(gj3, jp_core.JP)
    for p in out_pads: gj3.step_game(p)
    assert sj3.stars == 92, f"Expected 92 stars, got {sj3.stars}"
    while sj3.level != 6:
        p = GamePad(0, 0, 0)
        gj3.step_game(p); out_pads.append(p)
    out_path = f"{ROOT}/tools/old_star_opt/scout-4/v096_ballistic_seed.m64"
    jp_core.save_m64(out_path, hdr, out_pads)
    print(f"\nUPDATED {out_path}: len={len(out_pads)}f, L6A2 exit at f={len(out_pads)}, course_dur={len(out_pads)-143101}f (vs v096_opt 723f: {len(out_pads)-143101-723:+d}f!)")
