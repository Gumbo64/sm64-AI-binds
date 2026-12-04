import sys, math, ctypes
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
hdr, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102): gj.step_game(p96_opt[i])
for r in range(1, 456): gj.step_game(p96_opt[143101 + r])
st455 = jp_gen.copy(gj)

# Try starting the (80,-100) drop at r_drop in [445..455] OR simply using shorter walk nw from st455 (with jump/turn)!
# Notice from st455: 5f of (80,-100) + 15f neutral landed at r=475, z=-11.5 -> nw=18 gave r_land=518, STAR at r=579 (-24f)!
# What if we drop from r=455 with 5f of (80,-100) + ONLY 10f neutral (r=470) -> walk nw=11..18 -> r_land=506..518 -> STAR at r=568..579!!
# AND also test r_drop = 450, 447!
SX, SY, SZ = -5739.1, -885.2, 4954.3
best_sol = None

for r_drop in (448, 452, 455):
    gj2 = jp_gen.create_game(); sj2 = jp_core.FastState(gj2, jp_core.JP)
    for i in range(143102): gj2.step_game(p96_opt[i])
    for r in range(1, r_drop + 1): gj2.step_game(p96_opt[143101 + r])
    # Walk west-north off y=1690 onto north side of c118!
    pads_d = []
    for k in range(1, 21):
        p = GamePad(0, 80, -100) if k <= 5 else GamePad(0, 0, 0)
        gj2.step_game(p); pads_d.append(p)
        if k >= 12 and sj2.action in (0x04000471, 0x0c000230, 0x04000440) and sj2.pos[1] < 1600:
            break
    if sj2.pos[1] < 1250 or sj2.pos[1] > 1600:
        continue
    r_on = r_drop + len(pads_d)
    st_on = jp_gen.copy(gj2)
    print(f"r_drop={r_drop} -> landed on c118 at r={r_on}: M=({sj2.pos[0]:.1f},{sj2.pos[1]:.1f},{sj2.pos[2]:.1f}) yaw={sj2.yaw} act={sj2.action:x}")
    for nw in range(12, 20):
        for deg in range(225, 233):
            sx = int(round(127 * math.cos(math.radians(deg))))
            sy = int(round(127 * math.sin(math.radians(deg))))
            jp_gen.copy_to(st_on, gj2); sj2.refresh_base()
            for _ in range(nw): gj2.step_game(GamePad(0, sx, sy))
            if not (24900 <= sj2.yaw <= 25800) or sj2.pos[1] < 1300:
                continue
            gj2.step_game(GamePad(0x2000, sx, sy))
            gj2.step_game(GamePad(0xa000, sx, sy))
            if sj2.action != 0x03000888: continue
            r_cur = r_on + nw + 2
            landed = False; n_air = 0
            for _ in range(32):
                gj2.step_game(GamePad(0x2000, -sx, -sy))
                r_cur += 1; n_air += 1
                if sj2.action == 0x00000479:
                    landed = True; break
                if sj2.pos[1] < 1300: break
            if not landed or r_cur < 505 or sj2.fvel > -3.0:
                continue
            st_l = jp_gen.copy(gj2)
            for n_pumps in (7, 8, 9, 10):
                jp_gen.copy_to(st_l, gj2); sj2.refresh_base()
                r2 = r_cur
                for p_i in range(n_pumps * 2):
                    btn = 0xa000 if (p_i % 2 == 0) else 0x2000
                    gj2.step_game(GamePad(btn, -sx, -sy))
                    r2 += 1
                st_f = jp_gen.copy(gj2)
                for k_acc in range(6, 22, 2):
                    jp_gen.copy_to(st_f, gj2); sj2.refresh_base()
                    for kf in range(1, 56):
                        s = (-sx, -sy) if kf <= k_acc else (0, 0)
                        gj2.step_game(GamePad(0, s[0], s[1]))
                        rf = r2 + kf
                        if sj2.stars >= 92:
                            if best_sol is None or rf < best_sol[0]:
                                best_sol = (rf, r_drop, pads_d, nw, deg, n_air, r_cur, n_pumps, k_acc, kf, (sx, sy))
                                print(f"  *** NEW BEST STAR AT r={rf} ({rf-603:+d}f vs v096_opt!!) | r_drop={r_drop} r_land={r_cur} deg={deg} nw={nw} pumps={n_pumps} k_acc={k_acc} ***")
                            break
                        if sj2.pos[1] < -1150: break

if best_sol:
    rf, r_drop, pads_d, nw, deg, n_air, r_cur, n_pumps, k_acc, kf, (sx, sy) = best_sol
    out_pads = list(p96_opt[:143102 + r_drop])
    out_pads.extend(pads_d)
    out_pads.extend([GamePad(0, sx, sy)] * nw)
    out_pads.append(GamePad(0x2000, sx, sy))
    out_pads.append(GamePad(0xa000, sx, sy))
    out_pads.extend([GamePad(0x2000, -sx, -sy)] * n_air)
    for p_i in range(n_pumps * 2):
        btn = 0xa000 if (p_i % 2 == 0) else 0x2000
        out_pads.append(GamePad(btn, -sx, -sy))
    for i_f in range(1, kf + 1):
        s = (-sx, -sy) if i_f <= k_acc else (0, 0)
        out_pads.append(GamePad(0, s[0], s[1]))
    gj3 = jp_gen.create_game(); sj3 = jp_core.FastState(gj3, jp_core.JP)
    for p in out_pads: gj3.step_game(p)
    assert sj3.stars == 92, f"Expected 92 stars, got {sj3.stars}"
    while sj3.level != 6:
        p = GamePad(0, 0, 0)
        gj3.step_game(p); out_pads.append(p)
    out_path = f"{ROOT}/tools/old_star_opt/scout-4/v096_ballistic_seed.m64"
    jp_core.save_m64(out_path, hdr, out_pads)
    print(f"\nSAVED {out_path}: len={len(out_pads)}f, L6A2 exit at f={len(out_pads)}, course_dur={len(out_pads)-143101}f (vs v096_opt 723f: {len(out_pads)-143101-723:+d}f!)")
