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
for k in range(548): g.step_game(v95_pads[142044 + k])
st548 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 1. Test GP from (-5801.9, 1879.0, 5085.9) — does Mario hit floor at y=-1116 or void, and what if we adjust stick magnitude on f=4 (the launch frame)?
jp_gen.copy_to(st548, g); sj.refresh_base()
seq0 = [GamePad(0, 0, 0) for _ in range(5)]
for p in seq0: g.step_game(p)
st_i5 = jp_gen.copy(g)

best = None
# Sweep: on the 4 turn frames before launch, vary exact fy in 25500..26100 AND on f=0..3 allow 0..3 frames of slightly lower stick mag or yaw offset!
# Even simpler: try exact launch fy in 25500..26500 (step 25) AND 0..3 frames of yaw=25260 wait BEFORE turning to 25600!
# Wait: holding yaw=25260 for w frames decays fv by -1.5 per frame (-1.5 * 9 = -13.5u per frame of wait!!), giving CONTINUOUS 13u control of z!!
print("=== Sweeping yaw=25260 wait (w=0..15f -> fv=-728..-705!) then launch at fy=25500..26000! ===")
for w in range(0, 16):
    jp_gen.copy_to(st_i5, g); sj.refresh_base()
    seq_w = list(seq0)
    # First reach yaw=25260 and wait w frames (decays fv by ~1.5/f!)
    ok = True
    for f in range(4 + w):
        sx, sy = stick_for_yaw(25260, sj.lakitu_yaw)
        p = GamePad(0, sx, sy); g.step_game(p); seq_w.append(p)
        if sj.action & 0x00000800:
            ok = False; break
    if not ok: continue
    st_w = jp_gen.copy(g)
    for fy in (25500, 25600, 25700, 25800, 26000, 26300):
        jp_gen.copy_to(st_w, g); sj.refresh_base()
        seq_l = list(seq_w)
        launched = False
        for lf in range(4):
            sx, sy = stick_for_yaw(fy, sj.lakitu_yaw)
            p = GamePad(0, sx, sy); g.step_game(p); seq_l.append(p)
            if sj.action & 0x00000800:
                launched = True; break
        if not launched: continue
        st_l = jp_gen.copy(g)
        for air_ang in (-32768, -28672, -26624, -24576, -20480, 0, 25600):
            jp_gen.copy_to(st_l, g); sj.refresh_base()
            seq = list(seq_l)
            for af in range(13):
                sx, sy = stick_for_yaw(air_ang, sj.lakitu_yaw) if air_ang != 0 else (0, 0)
                p = GamePad(0, sx, sy); g.step_game(p); seq.append(p)
                pos = sj.pos
                d2d = math.hypot(pos[0] + 5850.0, pos[2] - 4950.0)
                if d2d < 120 and pos[1] > -750:
                    st_gp = jp_gen.copy(g)
                    seq2 = list(seq)
                    for gf in range(65):
                        q = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                        g.step_game(q); seq2.append(q)
                        if sj.stars > 91:
                            k_star = 548 + len(seq2)
                            if best is None or k_star < best[0] or (k_star == best[0] and d2d < best[4]):
                                best = (k_star, w, fy, air_ang, round(d2d,1), tuple(round(v,1) for v in pos), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq2])
                                print(f"  *** BOOM!! MIDAIR GP RR:S4 GRAB!! k_star={k_star} (+{k_star-313}f vs US, -{1147-k_star}f vs coin100!) w={w} fy={fy} ang={air_ang} d2d={d2d:.1f} gp={best[5]} star={best[6]} ***")
                            break
                        if sj.pos[1] < -1180: break
                    jp_gen.copy_to(st_gp, g); sj.refresh_base()

# Also check if w=0..15 launched at all!
if best:
    print("\n*** BANKED SKY-BLJ RR:S4 WINNER!! ***", best[:7])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_skyblj_win.json", "w") as fp:
        json.dump({"k_star": best[0], "ks": 548, "meta": list(best[:7]), "pads": best[7]}, fp)
else:
    print("Check (-5801.9, 1879.0, 5085.9) GP floor & w=1..15 launch:")
    jp_gen.copy_to(st_i5, g); sj.refresh_base()
    for f in range(5):
        sx, sy = stick_for_yaw(25600, sj.lakitu_yaw)
        g.step_game(GamePad(0, sx, sy))
    for f in range(9):
        sx, sy = stick_for_yaw(-28672, sj.lakitu_yaw)
        g.step_game(GamePad(0, sx, sy))
    print("At f=8:", tuple(round(v,1) for v in sj.pos))
    for gf in range(60):
        g.step_game(GamePad(0x2000 if gf == 0 else 0, 0, 0))
        if gf % 10 == 0 or gf >= 48:
            fh = ctypes.c_float.from_address(sj.base + jp_core.JP["gMarioStates"] + 0x70).value
            print(f"  gf={gf:2d} pos={tuple(round(v,1) for v in sj.pos)} fh={fh:.1f} act={sj.action:#010x} stars={sj.stars}")
