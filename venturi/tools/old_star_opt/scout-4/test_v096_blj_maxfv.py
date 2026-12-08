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
for k in range(130): g.step_game(us_pads[119044 + k])
st129 = jp_gen.copy(g)

def stick_for_yaw(desired_yaw, lak_yaw, mag=127):
    diff = (desired_yaw - lak_yaw) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(diff))))), max(-128, min(127, int(round(-mag * math.cos(diff)))))

# 1. Verify ACT_WALKING off edge -> ACT_FREEFALL -> B (ACT_JUMP_KICK) preserves negative fv and lands on (-1200, -1935, 6400)!
print("=== Test 1: Walk off start platform at fv=-360..-500 -> Frame-1 B (ACT_JUMP_KICK) -> land on (-1200,-1935,6400)! ===")
for fv_init in (-220.0, -300.0, -380.0, -450.0, -520.0):
    found = None
    for tgt_y in (23800, 24400, 25000, 25600, 26200):
        jp_gen.copy_to(st129, g); sj.refresh_base()
        base = sj.base; m = jp_core.JP["gMarioStates"]
        ctypes.c_float.from_address(base + m + 0x54).value = fv_init
        for _ in range(5): g.step_game(GamePad(0, 0, 0))
        kicked = False
        for f in range(45):
            sx, sy = stick_for_yaw(tgt_y, sj.lakitu_yaw)
            btn = 0
            if sj.action == 0x0100088c and not kicked:
                btn = 0x4000; kicked = True # ACT_JUMP_KICK!
            g.step_game(GamePad(btn, sx, sy))
            p = sj.pos
            fh = ctypes.c_float.from_address(base + m + 0x70).value
            if -1700 <= p[0] <= -750 and 5700 <= p[2] <= 6800 and fh > -2100 and p[1] <= fh + 15:
                found = (tgt_y, f, (round(p[0],0), round(p[1],0), round(p[2],0)), round(fh,0), hex(sj.action), round(sj.fvel,1))
                break
            if p[1] < -2200: break
        if found: break
    print(f"  fv_init={fv_init:6.1f}: {found}")

# 2. Check max BLJ speed reachable on x=4212 starting from V099 k=118..120 (or starting 80u further north at z=1850)!
# Notice: In V099, k=119 landed at (4213.0, -1860.0, 1933.3). Why did z start at 1933 instead of 1850?
# Because k=88 launched ACT_LONG_JUMP from z=2105! If k=88 launches 100u further north, it lands at z=1855!
# Let's test from (4213.0, -1860.0, 1855.0) with fv=-16.0, yaw=-32137 — what is the MAX negative fv reachable before z=2260?!
print("\n=== Test 2: Max BLJ fv on x=4212 step starting at z=1855 (fv=-16, yaw=-32137) ===")
jp_gen.copy_to(st129, g); sj.refresh_base()
base = sj.base; m = jp_core.JP["gMarioStates"]
ctypes.c_float.from_address(base + m + 0x3c).value = 4213.0
ctypes.c_float.from_address(base + m + 0x40).value = -1860.0
ctypes.c_float.from_address(base + m + 0x44).value = 1855.0
ctypes.c_float.from_address(base + m + 0x54).value = -16.0
ctypes.c_int16.from_address(base + m + 0x2e).value = -32137
ctypes.c_uint32.from_address(base + m + 0x0c).value = 0x00000479
ctypes.c_uint16.from_address(base + m + 0x1a).value = 0
beam = [(sj.fvel, jp_gen.copy(g), [])]
best_hi = None
for step in range(20):
    nxt = []
    for _, st_c, hist in beam:
        jp_gen.copy_to(st_c, g); sj.refresh_base()
        on_low = abs(sj.pos[1] - (-1860.0)) < 1.0
        if on_low:
            cands = [(0xa000, sx, sy) for sx in (-127, -90, -50, -20, 0) for sy in (-127, -80, 0)]
        else:
            cands = [(0x2000, sx, sy) for sx in (-60, -20, 0, 30, 80) for sy in (-40, 0, 60)]
        for btn, sx, sy in cands:
            jp_gen.copy_to(st_c, g); sj.refresh_base()
            g.step_game(GamePad(btn, sx, sy))
            if sj.action == 0x00000479 and sj.pos[1] >= -1865.0 and sj.pos[2] <= 2270.0:
                is_hi = abs(sj.pos[1] - (-1833.0)) < 1.0
                nxt.append((sj.fvel, is_hi, sj.pos[2], jp_gen.copy(g), hist + [(btn, sx, sy)]))
                if is_hi and (best_hi is None or sj.fvel < best_hi[0]):
                    best_hi = (sj.fvel, step, sj.pos, hist + [(btn, sx, sy)])
    nxt.sort(key=lambda x: (x[0], x[2]))
    seen = set(); beam = []
    for fv, is_hi, zc, st_n, h_n in nxt:
        key = (is_hi, int(fv // 15), int(zc // 25))
        if key not in seen:
            seen.add(key); beam.append((fv, st_n, h_n))
        if len(beam) >= 16: break
    if beam and step % 2 == 1:
        print(f"  step={step:2d}: best_fv={min(x[0] for x in beam):.2f} best_hi={best_hi[0] if best_hi else None}")
if best_hi:
    print(f"MAX BLJ ON -1833: fv={best_hi[0]:.2f} at step={best_hi[1]} pos=({best_hi[2][0]:.3f},{best_hi[2][1]:.0f},{best_hi[2][2]:.1f})")
