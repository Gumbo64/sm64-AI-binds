import sys, math
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
hdr, p96_opt = jp_core.load_m64(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64")

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
gj = jp_gen.create_game(); sj = jp_core.FastState(gj, jp_core.JP)
for i in range(143102 + 455):
    gj.step_game(p96_opt[i])

# Drop onto c118 north edge (land at r=475)
pads_d = []
for k in range(1, 21):
    p = GamePad(0, 80, -100) if k <= 5 else GamePad(0, 0, 0)
    gj.step_game(p); pads_d.append(p)
r_on = 455 + len(pads_d) # 475
st_on = jp_gen.copy(gj)
print(f"Landed on c118 at r={r_on}: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} yaw={sj.yaw} act={sj.action:08x}")

# Check how fast we can snap yaw to ~25200 via Z-crouch or neutral-stop!
for mode, pre in [
    ("idle3", [GamePad(0,0,0)]*3),
    ("idle4", [GamePad(0,0,0)]*4),
    ("idle5", [GamePad(0,0,0)]*5),
    ("z1", [GamePad(0x2000,0,0)]),
    ("z2", [GamePad(0x2000,0,0)]*2),
    ("z3", [GamePad(0x2000,0,0)]*3),
]:
    jp_gen.copy_to(st_on, gj); sj.refresh_base()
    for p in pre: gj.step_game(p)
    # 1f SE stick
    sx, sy = int(round(127*math.cos(math.radians(228)))), int(round(127*math.sin(math.radians(228))))
    for w in range(1, 9):
        gj.step_game(GamePad(0, sx, sy))
        if w in (1, 4, 7):
            print(f"  {mode:5s} +w={w}: r={r_on+len(pre)+w} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} yaw={sj.yaw} act={sj.action:08x}")

# Now do fine 0.25-deg search from the best fast-snap modes!
SX, SY, SZ = -5739.1, -885.2, 4954.3
best_sol = None
best_miss = 9999.0

# Collect unique stick pairs for deg in [224.0 .. 235.0] step 0.25
sticks = []
seen = set()
for d4 in range(224*4, 235*4 + 1):
    deg = d4 / 4.0
    sx = int(round(127 * math.cos(math.radians(deg))))
    sy = int(round(127 * math.sin(math.radians(deg))))
    if (sx, sy) not in seen:
        seen.add((sx, sy))
        sticks.append((deg, sx, sy))

print(f"\nSweeping {len(sticks)} fine stick directions...")
for pre_name, pre in [
    ("idle3", [GamePad(0,0,0)]*3),
    ("idle4", [GamePad(0,0,0)]*4),
    ("z2", [GamePad(0x2000,0,0)]*2),
    ("z3", [GamePad(0x2000,0,0)]*3),
    ("none", []),
]:
    jp_gen.copy_to(st_on, gj); sj.refresh_base()
    for p in pre: gj.step_game(p)
    st_i = jp_gen.copy(gj)
    nw_range = range(4, 15) if pre else range(15, 20)
    for deg, sx, sy in sticks:
        for nw in nw_range:
            jp_gen.copy_to(st_i, gj); sj.refresh_base()
            for _ in range(nw): gj.step_game(GamePad(0, sx, sy))
            if not (24700 <= sj.yaw <= 25800) or sj.pos[1] < 1300 or sj.fvel < 10.0:
                continue
            gj.step_game(GamePad(0x2000, sx, sy))
            gj.step_game(GamePad(0xa000, sx, sy))
            if sj.action != 0x03000888: continue
            r_cur = r_on + len(pre) + nw + 2
            landed = False; n_air = 0
            for _ in range(30):
                gj.step_game(GamePad(0x2000, -sx, -sy))
                r_cur += 1; n_air += 1
                if sj.action == 0x00000479:
                    landed = True; break
                if sj.pos[1] < 1300: break
            if not landed or r_cur < 504 or r_cur > 518 or sj.fvel > -2.0:
                continue
            st_l = jp_gen.copy(gj)
            for n_pumps in (6, 7, 8, 9):
                jp_gen.copy_to(st_l, gj); sj.refresh_base()
                r2 = r_cur
                ok_p = True
                for p_i in range(n_pumps * 2):
                    btn = 0xa000 if (p_i % 2 == 0) else 0x2000
                    gj.step_game(GamePad(btn, -sx, -sy))
                    r2 += 1
                    if sj.pos[1] < 1200: ok_p = False; break
                if not ok_p or sj.fvel > -220: continue
                st_f = jp_gen.copy(gj)
                for k_acc in (0, 4, 8, 12, 16, 20):
                    jp_gen.copy_to(st_f, gj); sj.refresh_base()
                    for kf in range(1, 56):
                        s_xy = (-sx, -sy) if kf <= k_acc else (0, 0)
                        gj.step_game(GamePad(0, s_xy[0], s_xy[1]))
                        rf = r2 + kf
                        if sj.stars >= 92:
                            if best_sol is None or rf < best_sol[0]:
                                best_sol = (rf, pre_name, list(pre), nw, deg, n_air, r_cur, n_pumps, k_acc, kf, (sx, sy), sj.yaw)
                                print(f"  *** BEST STAR r={rf} ({rf-603:+d}f!!) | {pre_name} nw={nw} deg={deg:.2f} r_land={r_cur} pumps={n_pumps} k_acc={k_acc} kf={kf} yaw={sj.yaw} ***", flush=True)
                            break
                        if sj.pos[1] < -1050:
                            d = math.dist(sj.pos, (SX, SY, SZ))
                            if d < best_miss: best_miss = d
                            break

print(f"Done. best_miss={best_miss:.1f}")
if best_sol:
    rf, pre_name, pre, nw, deg, n_air, r_cur, n_pumps, k_acc, kf, (sx, sy), yw = best_sol
    out_pads = list(p96_opt[:143102 + 455])
    out_pads.extend(pads_d)
    out_pads.extend(pre)
    out_pads.extend([GamePad(0, sx, sy)] * nw)
    out_pads.append(GamePad(0x2000, sx, sy))
    out_pads.append(GamePad(0xa000, sx, sy))
    out_pads.extend([GamePad(0x2000, -sx, -sy)] * n_air)
    for p_i in range(n_pumps * 2):
        btn = 0xa000 if (p_i % 2 == 0) else 0x2000
        out_pads.append(GamePad(btn, -sx, -sy))
    for i_f in range(1, kf + 1):
        s_xy = (-sx, -sy) if i_f <= k_acc else (0, 0)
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
