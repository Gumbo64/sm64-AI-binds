import os, sys, math, ctypes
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
# Save k=124..129 of V099!
sts = {}
for k in range(131):
    if k >= 124: sts[k] = jp_gen.copy(g)
    g.step_game(us_pads[119044 + k])

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 1. Test ALL launch actions from ACT_WALKING at (3689, -1833, 2191), yaw=+23327, fv=-215!
print("=== Test 1: Launch options from ACT_WALKING (fv=-215, yaw=+23327) ===")
for name, seq_btns in [
    ("Z then Z+A", [0x2000, 0xa000, 0]),
    ("A (JUMP)", [0x8000, 0x8000, 0]),
    ("B (PUNCH/SLIDE_KICK)", [0x4000, 0, 0]),
    ("Z+B (SLIDE_KICK?)", [0x6000, 0, 0]),
    ("walk off edge -> B (JUMP_KICK!)", [0, 0, 0, 0, 0x4000, 0]),
]:
    jp_gen.copy_to(sts[130], g); sj.refresh_base()
    base = sj.base; m = jp_core.JP["gMarioStates"]
    ctypes.c_float.from_address(base + m + 0x54).value = -220.0
    for _ in range(5): g.step_game(GamePad(0, 0, 0))
    for _ in range(5):
        sx, sy = stick_for_yaw(23383, sj.lakitu_yaw)
        g.step_game(GamePad(0, sx, sy))
    print(f"  [{name}] start: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} yaw={sj.yaw} act=0x{sj.action:x}")
    for i, b in enumerate(seq_btns):
        sx, sy = stick_for_yaw(23383, sj.lakitu_yaw)
        g.step_game(GamePad(b, sx, sy))
        print(f"    step {i} (btn={b:04x}): pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) fv={sj.fvel:.1f} vy={sj.vel[1]:.1f} act=0x{sj.action:x}")

# 2. Test chaining MORE BLJ hops starting from k=124 (pos=(4212.97,-1833,2055.9), fv=-47.48)!!
# Notice: at k=124, z=2055.9 -> 200u of room left before z=2255!
print("\n=== Test 2: Chain extra BLJ hops from k=124 (z=2055.9, fv=-47.48) -> reach fv <= -220! ===")
# Let's do a tiny beam search (width=8) of (btn, sx, sy) from sts[125] (AFTER k=124!) to maximize |fv| while staying in ACT_LONG_JUMP_LAND!
# Note: sts[125] is BEFORE k=125 (i.e. AFTER k=124!).
jp_gen.copy_to(sts[125], g); sj.refresh_base()
print(f"At sts[125] (after k=124): pos=({sj.pos[0]:.4f},{sj.pos[1]:.1f},{sj.pos[2]:.2f}) fv={sj.fvel:.2f} act=0x{sj.action:x}")

beam = [(sj.fvel, jp_gen.copy(g), [])]
best_on_1833 = []
for step in range(12):
    nxt = []
    # Actions: Z-only (0x2000) to step onto -1860, or Z+A (0xa000) to hop onto -1833!
    for _, st_c, hist in beam:
        jp_gen.copy_to(st_c, g); sj.refresh_base()
        on_low = abs(sj.pos[1] - (-1860.0)) < 1.0
        if on_low:
            # Press Z+A with west-ish stick to hop onto -1833!
            cands = [(0xa000, sx, sy) for sx in (-127, -90, -60, -30, 0) for sy in (-127, -90, 0)]
        else:
            # On -1833: release A (0x2000) and nudge slightly east or neutral to drop onto -1860!
            cands = [(0x2000, sx, sy) for sx in (-60, -30, 0, 30, 60, 100) for sy in (-40, 0, 40, 80)]
        for btn, sx, sy in cands:
            jp_gen.copy_to(st_c, g); sj.refresh_base()
            g.step_game(GamePad(btn, sx, sy))
            if sj.action == 0x00000479 and sj.pos[1] >= -1865.0 and sj.pos[2] <= 2270.0:
                score = sj.fvel - (10.0 if abs(sj.pos[1] - (-1860.0)) < 1.0 and not on_low else 0.0)
                nxt.append((score, sj.fvel, abs(sj.pos[1] - (-1833.0)) < 1.0, sj.pos[2], jp_gen.copy(g), hist + [(btn, sx, sy)]))
                if abs(sj.pos[1] - (-1833.0)) < 1.0 and sj.fvel <= -140.0:
                    best_on_1833.append((sj.fvel, step, sj.pos, hist + [(btn, sx, sy)]))
    # Keep top 12 diverse by (on_1833, fv_bucket)
    nxt.sort(key=lambda x: (x[0], x[3]))
    seen = set(); beam = []
    for sc, fv, is_hi, zc, st_n, h_n in nxt:
        key = (is_hi, int(fv // 15), int(zc // 20))
        if key not in seen:
            seen.add(key); beam.append((fv, st_n, h_n))
        if len(beam) >= 14: break
    if beam:
        min_fv = min(x[0] for x in beam)
        print(f"  step={step:2d}: beam={len(beam)} best_fv={min_fv:.2f} (1833_hits={len(best_on_1833)})")
if best_on_1833:
    best_on_1833.sort(key=lambda x: x[0])
    for r in best_on_1833[:5]:
        print(f"  BEST ON -1833: fv={r[0]:.2f} step={r[1]} pos=({r[2][0]:.3f},{r[2][1]:.0f},{r[2][2]:.1f})")
