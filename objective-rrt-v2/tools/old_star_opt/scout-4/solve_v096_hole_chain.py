import os, sys, math, ctypes, json
sys.path.insert(0, "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port")
import jp_core
from sm64_binds import SM64GameGenerator, GamePad

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
V096_M64 = f"{ROOT}/runs/old_star_opt/coin100-runner/v096_opt.m64"
_, jp_pads = jp_core.load_m64(V096_M64)
_, us_pads = jp_core.load_m64(jp_core.US_M64)

jp_gen = SM64GameGenerator.from_file(jp_core.JP_ROM)
g = jp_gen.create_game()
sj = jp_core.FastState(g, jp_core.JP)
for i in range(143102): g.step_game(jp_pads[i])
states = {}
for k in range(136):
    if k >= 120: states[k] = jp_gen.copy(g)
    g.step_game(us_pads[116447 + k])

# 1. Map exact center hole boundary!
print("=== Center hole exact boundary (x=520..760, z=3540..3780) ===")
for z in range(3540, 3800, 20):
    holes = []
    for x in range(520, 760, 20):
        jp_gen.copy_to(states[130], g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
        ctypes.c_float.from_address(base + m + 0x40).value = -1100.0
        ctypes.c_float.from_address(base + m + 0x44).value = float(z)
        ctypes.c_float.from_address(base + m + 0x48).value = 0.0
        ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
        ctypes.c_float.from_address(base + m + 0x50).value = 0.0
        ctypes.c_float.from_address(base + m + 0x54).value = 0.0
        ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
        g.step_game(GamePad(0, 0, 0))
        fh = ctypes.c_float.from_address(base + m + 0x70).value
        if fh < -1200: holes.append(x)
    if holes:
        print(f"  z={z}: hole x in [{min(holes)}..{max(holes)}]")

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 2. Test REAL GAMEPAD chain from k=123..133:
# Turn toward yaw=-11900..-12100 -> JUMP -> Frame-k DIVE (fv=48 -> 50.5!) -> land in ACT_DIVE_SLIDE right BEFORE the hole
# -> slide across the edge of the hole -> ACT_FREEFALL -> land in ACT_FREEFALL_LAND (fv=48..50!)
# -> short ACT_DOUBLE_JUMP -> land in ACT_DOUBLE_JUMP_LAND at (422..455, 3870..3929) with fv >= 40.5!
# -> ACT_TRIPLE_JUMP -> Frame-1 ACT_DIVE -> LAND ON (-1205, -1116, 4620..4655)!!
print("\n=== Searching real-gamepad Hole-FFL -> Short DJ -> TJ -> Frame-1 DIVE ===")
# First check: from k=124..132, what (x, z, fv) can we get in ACT_FREEFALL_LAND across the hole?
ffl_best = []
for k0 in (124, 125, 126, 127, 128, 129, 130, 131):
    for sx0, sy0 in [(-115,-55), (-116,-53), (-114,-57), (-113,-59), (-117,-51), (-112,-60)]:
        # Turn in ACT_WALKING for w_f frames, then either press B (ground dive!) OR jump + dive!
        for mode in ("g_dive", "j_dive1", "j_dive2", "j_dive4", "j_dive6"):
            for w_f in range(0, 12):
                jp_gen.copy_to(states[k0], g); sj.refresh_base()
                seq = []
                for _ in range(w_f):
                    p = GamePad(0, sx0, sy0); g.step_game(p); seq.append(p)
                if sj.action not in (0x04000440, 0x04000471): continue
                if mode == "g_dive":
                    p = GamePad(0x4000, sx0, sy0); g.step_game(p); seq.append(p)
                else:
                    df = int(mode[-1])
                    p = GamePad(0x8000, sx0, sy0); g.step_game(p); seq.append(p)
                    for d in range(1, df):
                        p = GamePad(0x8000, sx0, sy0); g.step_game(p); seq.append(p)
                    p = GamePad(0xc000, sx0, sy0); g.step_game(p); seq.append(p)
                # Let Mario fly/slide up to 28 frames looking for ACT_FREEFALL_LAND (0x04000471) with fv >= 46.5!
                for t in range(28):
                    p = GamePad(0, sx0, sy0); g.step_game(p); seq.append(p)
                    if sj.action == 0x04000471 and sj.fvel >= 46.0 and abs(sj.pos[1] - (-1116.0)) < 1.0:
                        px, py, pz = sj.pos
                        if -12300 <= sj.yaw <= -11400 and px >= 490:
                            ffl_best.append((sj.fvel, k0+len(seq), round(px,1), round(pz,1), sj.yaw, k0, (sx0,sy0), mode, w_f, len(seq)))
                            # IMMEDIATELY test short DOUBLE_JUMP -> TRIPLE_JUMP -> Frame-1 DIVE from this FFL!
                            st_ffl = jp_gen.copy(g)
                            for hold_dj in (0, 1, 2, 3, 4, 6, 8):
                                for air_mag in (127, 60, 0):
                                    jp_gen.copy_to(st_ffl, g); sj.refresh_base()
                                    seq2 = list(seq)
                                    # Press A -> ACT_DOUBLE_JUMP
                                    q = GamePad(0x8000, sx0, sy0); g.step_game(q); seq2.append(q)
                                    if sj.action != 0x03000881: continue
                                    for f in range(30):
                                        if sj.action != 0x03000881: break
                                        btn = 0x8000 if f < hold_dj else 0
                                        ax = int(round(sx0 * air_mag / 127.0)); ay = int(round(sy0 * air_mag / 127.0))
                                        q = GamePad(btn, ax, ay); g.step_game(q); seq2.append(q)
                                    if sj.action != 0x04000472: continue
                                    dx0, dy0, dz0 = sj.pos
                                    if abs(dy0 - (-1116.0)) > 1.0 or sj.fvel < 39.5: continue
                                    if not (410 <= dx0 <= 465 and 3850 <= dz0 <= 3929.5): continue
                                    # Launch TRIPLE_JUMP -> Frame-1 DIVE!!
                                    q = GamePad(0x8000, sx0, sy0); g.step_game(q); seq2.append(q)
                                    if sj.action != 0x01000882: continue
                                    q = GamePad(0xc000, sx0, sy0); g.step_game(q); seq2.append(q)
                                    if sj.action != 0x0188088a: continue
                                    for f in range(42):
                                        q = GamePad(0x8000, sx0, sy0); g.step_game(q); seq2.append(q)
                                        pos = sj.pos
                                        fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
                                        if pos[0] <= -1200 and fh > -1200 and pos[1] <= fh + 5:
                                            k_arr = k0 + len(seq2)
                                            print(f"\n  *** TOTAL JACKPOT!! 100% REAL GAMEPAD JP VOID CROSSING!! ***")
                                            print(f"  k_arr={k_arr} (US=210, diff={k_arr-210:+d}f!!) djl=({dx0:.1f},{dz0:.1f}) fv_djl=? land=({pos[0]:.1f},{pos[1]:.1f},{pos[2]:.1f}) act=0x{sj.action:x} fv={sj.fvel:.1f}")
                                            print(f"  params: k0={k0} stick={(sx0,sy0)} mode={mode} w_f={w_f} hold_dj={hold_dj} air_mag={air_mag}")
                                            with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_hole_jackpot.json", "w") as fp:
                                                json.dump({"k0": k0, "k_arr": k_arr, "land": list(pos), "pads": [(z.button, z.stick_x, z.stick_y) for z in seq2]}, fp)
                                            sys.exit(0)
                                        if pos[1] < -1280 or sj.action == 0x10208b0: break
                            break
                    if sj.pos[1] < -1250: break

ffl_best.sort(reverse=True)
print(f"Found {len(ffl_best)} high-speed Hole FFL states! Top 10:")
for r in ffl_best[:10]:
    print(" ", r)
