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
sts = {}
for k in range(553):
    if k in (425, 435, 445, 535, 537, 539, 540, 541, 542, 543, 544, 546, 548, 550):
        sts[k] = jp_gen.copy(g)
    g.step_game(v95_pads[142044 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 1. Test Z (0x2000), Z+A (0xA000), and stick-release from ks=548 idle=5 f=4 (yaw=25265, fv=-728)
print("=== Test launch triggers at ks=548 idle=5 after reaching yaw=25265 ===")
jp_gen.copy_to(sts[548], g); sj.refresh_base()
for _ in range(5): g.step_game(GamePad(0, 0, 0))
for _ in range(5):
    sx, sy = stick_for_yaw(25260, sj.lakitu_yaw)
    g.step_game(GamePad(0, sx, sy))
st_aimed = jp_gen.copy(g)
print(f"Aimed state: pos={tuple(round(v,1) for v in sj.pos)} yaw={sj.yaw} fv={sj.fvel:.1f} act={sj.action:#010x}")

for name, btn_seq in [
    ("Z_1f", [0x2000, 0, 0]),
    ("Z_hold", [0x2000]*15),
    ("ZA_1f", [0xA000, 0, 0]),
    ("Z_then_ZA", [0x2000, 0xA000, 0]),
    ("B_1f", [0x4000, 0, 0]),
    ("idle_stick0", [0]*15),
]:
    jp_gen.copy_to(st_aimed, g); sj.refresh_base()
    pts = []
    for f in range(15):
        b = btn_seq[f] if f < len(btn_seq) else 0
        g.step_game(GamePad(b, 0, 0))
        p = sj.pos
        d2d = math.hypot(p[0]+5850, p[2]-4950)
        if f < 4 or d2d < 900:
            pts.append(f"f{f}:({p[0]:.0f},{p[1]:.0f},{p[2]:.0f},fv={sj.fvel:.0f},d={d2d:.0f},a={sj.action&0xfff:03x})")
    print(f"  {name:12s}: " + " | ".join(pts[:7]))

# 2. Sweep ks in (537, 539, 540, 541, 542, 543, 544, 546, 548, 550) x launch_mode (Z, Z+A, Z->ZA) x fy x wait_f!
print("\n=== Full sweep: ks x launch_mode x fy -> FREEFALL or GP grab of RR:S4 ===")
best = None
for ks in (537, 539, 540, 541, 542, 543, 544, 546, 548, 550):
    jp_gen.copy_to(sts[ks], g); sj.refresh_base()
    # Wait until ACT_WALKING
    seq0 = []
    for _ in range(8):
        if sj.action == 0x04000440: break
        p = GamePad(0, 0, 0); g.step_game(p); seq0.append(p)
    if sj.action != 0x04000440:
        continue
    st0 = jp_gen.copy(g)
    for fy in range(24900, 25650, 50):
        jp_gen.copy_to(st0, g); sj.refresh_base()
        seq_turn = list(seq0)
        aimed = False
        for tf in range(8):
            sx, sy = stick_for_yaw(fy, sj.lakitu_yaw)
            p = GamePad(0, sx, sy); g.step_game(p); seq_turn.append(p)
            if sj.action != 0x04000440:
                # launched naturally!
                aimed = True; break
            if abs(((sj.yaw - fy + 32768) % 65536) - 32768) < 120:
                aimed = True; break
        if not aimed: continue
        st_a = jp_gen.copy(g)
        for mode in ("Z", "ZA", "NAT"):
            if mode == "NAT" and sj.action == 0x04000440: continue
            if mode != "NAT" and sj.action != 0x04000440: continue
            jp_gen.copy_to(st_a, g); sj.refresh_base()
            seq = list(seq_turn)
            for f in range(60):
                if f == 0 and mode == "Z": p = GamePad(0x2000, 0, 0)
                elif f == 0 and mode == "ZA": p = GamePad(0xA000, 0, 0)
                else: p = GamePad(0, 0, 0)
                g.step_game(p); seq.append(p)
                if sj.stars > 91:
                    k_star = ks + len(seq)
                    if best is None or k_star < best[0]:
                        best = (k_star, f"FREEFALL_{mode}", ks, fy, f, 0.0, tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq])
                        print(f"  *** DIRECT FREEFALL GRAB!! k_star={k_star} (+{k_star-313}f) mode={mode} ks={ks} fy={fy} f={f} pos={best[6]} ***")
                    break
                pos = sj.pos
                d2d = math.hypot(pos[0] + 5850.0, pos[2] - 4950.0)
                if d2d < 160 and pos[1] > -750 and (sj.action & 0x00000800):
                    st_gp = jp_gen.copy(g)
                    seq2 = list(seq)
                    for gf in range(68):
                        q = GamePad(0x2000 if gf == 0 else 0, 0, 0)
                        g.step_game(q); seq2.append(q)
                        if sj.stars > 91:
                            k_star = ks + len(seq2)
                            if best is None or k_star < best[0]:
                                best = (k_star, f"GP_{mode}", ks, fy, f, round(d2d,1), tuple(round(v,1) for v in sj.pos), [(z.button,z.stick_x,z.stick_y) for z in seq2])
                                print(f"  *** GP GRAB!! k_star={k_star} (+{k_star-313}f) mode={mode} ks={ks} fy={fy} f={f} d2d={d2d:.1f} pos={best[6]} ***")
                            break
                        if sj.pos[1] < -1180: break
                    jp_gen.copy_to(st_gp, g); sj.refresh_base()
                if pos[0] < -7200 or pos[2] > 6500 or pos[1] < -1300:
                    break

if best:
    print("\n=== BEST BANKED SKY-BLJ ===", best[:7])
    with open(f"{ROOT}/tools/old_star_opt/scout-4/v096_skyblj_best.json", "w") as fp:
        json.dump({"k_star": best[0], "mode": best[1], "meta": list(best[2:7]), "pads": best[7]}, fp)
