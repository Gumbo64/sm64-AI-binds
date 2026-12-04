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
for k in range(553):
    if k in (415, 420, 546, 548, 550): sts[k] = jp_gen.copy(g)
    g.step_game(v95_pads[142044 + k])

# 1. Check whether (-1050..-1576, 1868..2040, -10..-70) has STATIC floor at k=420 (when s118 is still far away at (-481,1066,-160)!)
print("=== Check if BLJ slope at x=-1050..-1576, z=-20..-70 is STATIC at k=420!! ===")
for x in (-1050, -1150, -1250, -1350, -1450, -1550):
    jp_gen.copy_to(sts[420], g); sj.refresh_base()
    base = sj.base; m = jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(base + m + 0x3c).value = float(x)
    ctypes.c_float.from_address(base + m + 0x40).value = 2100.0
    ctypes.c_float.from_address(base + m + 0x44).value = -40.0
    ctypes.c_float.from_address(base + m + 0x48).value = 0.0
    ctypes.c_float.from_address(base + m + 0x4c).value = 0.0
    ctypes.c_float.from_address(base + m + 0x50).value = 0.0
    ctypes.c_float.from_address(base + m + 0x54).value = 0.0
    ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x0100088c
    g.step_game(GamePad(0, 0, 0))
    fh = ctypes.c_float.from_address(base + m + 0x70).value
    print(f"  At k=420, x={x}, z=-40: fh={fh:.1f}")

# 2. Grab RR:S4 cleanly from ks=548 (and 550) by dialing exact fy + air brake/steer -> GP right through (-5850, -700, 4950)!!
def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

print("\n=== Dialing exact Sky-BLJ -> GP star grab at (-5850, -700, 4950) ===")
best = None
for ks in (548, 550):
    jp_gen.copy_to(sts[ks], g); sj.refresh_base()
    seq0 = [GamePad(0,0,0) for _ in range(5)]
    for q in seq0: g.step_game(q)
    st0 = jp_gen.copy(g)
    for fy in range(24800, 25800, 30):
        for air_mode in (0, 1, -1): # adjust speed slightly in air to land dead-on (-5850, 4950)!
            jp_gen.copy_to(st0, g); sj.refresh_base()
            seq = list(seq0)
            for f in range(20):
                if sj.action in (0x00000479, 0x04000440):
                    sx, sy = stick_for_yaw(fy, sj.lakitu_yaw)
                else:
                    if air_mode == 0: sx, sy = 0, 0
                    elif air_mode == 1: sx, sy = stick_for_yaw(fy, sj.lakitu_yaw)
                    else: sx, sy = stick_for_yaw(fy + 32768, sj.lakitu_yaw)
                p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
                pos = sj.pos
                d2d = math.hypot(pos[0] + 5850.0, pos[2] - 4950.0)
                if d2d < 130 and pos[1] > -650 and (sj.action & 0x00000800):
                    # GROUND POUND RIGHT THROUGH THE STAR!!
                    seq2 = list(seq)
                    for gf in range(65):
                        q = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                        g.step_game(q); seq2.append(q)
                        if sj.stars > 91:
                            k_star = ks + len(seq2)
                            if best is None or k_star < best[0]:
                                best = (k_star, ks, fy, air_mode, f, round(d2d,1),
                                        tuple(round(v,1) for v in sj.pos),
                                        [(z.button,z.stick_x,z.stick_y) for z in seq2])
                                print(f"  *** BOOM!! MIDAIR GP STAR GRAB!! k_star={k_star} (US=313, +{k_star-313}f!!) ks={ks} fy={fy} am={air_mode} ov_f={f} d2d={d2d:.1f} pos={best[6]} ***")
                            break
                        if sj.pos[1] < -1180: break
                    break
                if pos[0] < -6500 or pos[2] > 5600: break

if best:
    print("\n*** BANKED SKY-BLJ RR:S4 WINNER ***:", best[:7])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_skyblj_615.json", "w") as fp:
        json.dump({"k_star": best[0], "ks": best[1], "meta": list(best[1:7]), "pads": best[7]}, fp)
