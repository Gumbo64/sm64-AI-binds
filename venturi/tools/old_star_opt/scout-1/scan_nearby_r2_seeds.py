#!/usr/bin/env python3
"""Scan the nearest 3,000 forward RNG ticks from chain/v100 (0x6554) and fast_3f V100 (0xb8c5)
for V102 (TTC:S4) and V105 (TTC:S5) RANDOM=2 pendulum-launch seeds!
Checks how far each seed progresses on verbatim US 7310M pads (max Y reached, min dist to Star!)
so we immediately see which nearby seeds are 1..15f away from a full Frame-0 verified RANDOM=2 pass!
"""
import sys, os, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
US_TAS = '/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64'

def rng_step(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    x = (0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)
    return x & 0xFFFF

rng_list = []
rng_idx = {}
cur = 0
for i in range(65114):
    rng_list.append(cur); rng_idx[cur] = i; cur = rng_step(cur)

def read_ttc(g): return g.read_memory(C.JP['gSaveBuffer'] + 0x0C + 13, 1)[0]

_, us_pads = C.load_m64(US_TAS)
_, c100 = C.load_m64(f'{BASE}/tools/jp_port/chain/v100.m64')
gen_jp = SM64GameGenerator.from_file(C.JP_ROM)
gj = gen_jp.create_game(); sj = C.FastState(gj, C.JP)
for p in c100: gj.step_game(p)

# Walk into L14A2 (spd=2) using US V102 hub walk (267f)
for p in us_pads[121777:122044]:
    gj.step_game(p)
assert sj.level == 14 and sj.area == 2
snap_a2 = C.dump_mutable(gen_jp, gj)
base_a2_rng = sj.rng
print(f"JP L14A2 snap: rng=0x{base_a2_rng:04x} (idx={rng_idx[base_a2_rng]}) spd={struct.unpack('<h', gj.read_memory(C.JP['gTTCSpeedSetting'], 2))[0]}")

# First record exact US reference trajectory on JP at 0x953f (V102) and 0x5a07 (V105)
def get_ref_traj(in_pads, seed, star_pos):
    C.restore_mutable(gen_jp, gj, snap_a2)
    gj.memory.write(gj.store, struct.pack('<H', seed), C.JP['gRandomSeed16'])
    pts = []
    for k, p in enumerate(in_pads):
        gj.step_game(p)
        pts.append((sj.pos, sj.action, sj.vel[1]))
    return pts

v102_pads = us_pads[122044:122380]  # 336f (star @ 331)
v105_pads = us_pads[123948:124205]  # 257f (star @ 248)
ref102 = get_ref_traj(v102_pads, 0x953f, (2306, 7102, 2196))
ref105 = get_ref_traj(v105_pads, 0x5a07, (-1034, 2193, -695))
print(f"Ref V102 k=115: pos={tuple(round(v,0) for v in ref102[115][0])} | k=160: pos={tuple(round(v,0) for v in ref102[160][0])} | k=250: pos={tuple(round(v,0) for v in ref102[250][0])} | k=330: pos={tuple(round(v,0) for v in ref102[330][0])}")
print(f"Ref V105 k=115: pos={tuple(round(v,0) for v in ref105[115][0])} | k=160: pos={tuple(round(v,0) for v in ref105[160][0])} | k=220: pos={tuple(round(v,0) for v in ref105[220][0])} | k=247: pos={tuple(round(v,0) for v in ref105[247][0])}")

# Check where pendulum launch finishes (around k=135..160) so we can fast-filter 3,000 seeds in ~10s!
for label, ref in [("V102", ref102), ("V105", ref105)]:
    print(f"{label} key frames:")
    for k in (110, 115, 120, 125, 130, 140, 150, 170, 200, 240):
        if k < len(ref):
            print(f"  k={k:3d}: pos=({ref[k][0][0]:7.1f},{ref[k][0][1]:7.1f},{ref[k][0][2]:7.1f}) act={ref[k][1]:08x}")

# Fast 2-stage scan over 2,500 forward ticks from chain/v100 L14A2 (base_a2_rng):
# Stage 1: run k=0..145; keep if within 250u of ref[145] (pendulum launch succeeded!)
# Stage 2: run rest of in_pads; measure min distance to star & first divergence frame!
base_i = rng_idx[base_a2_rng]
for name, in_pads, ref, star_xyz, target_bit in [
    ("V102 TTC:S4", v102_pads, ref102, (2306.0, 7102.0, 2196.0), 0x08),
    ("V105 TTC:S5", v105_pads, ref105, (-1034.0, 2193.0, -695.0), 0x10),
]:
    print(f"\n=== Scanning +0..+2,500 ticks after chain/v100 (0x{base_a2_rng:04x}) for {name} ===")
    launches = []
    ref135 = ref[135][0]
    for dt in range(0, 2500):
        seed = rng_list[(base_i + dt) % 65114]
        C.restore_mutable(gen_jp, gj, snap_a2)
        gj.memory.write(gj.store, struct.pack('<H', seed), C.JP['gRandomSeed16'])
        # Quick check at k=135 (20f past pendulum!)
        for k in range(136):
            gj.step_game(in_pads[k])
        p135 = sj.pos
        d135 = math.sqrt((p135[0]-ref135[0])**2 + (p135[1]-ref135[1])**2 + (p135[2]-ref135[2])**2)
        if d135 < 250.0:
            # Continue to end!
            min_ds = 99999.0
            max_y = p135[1]
            div_k = None
            got_star = False
            for k in range(136, len(in_pads)):
                gj.step_game(in_pads[k])
                px, py, pz = sj.pos
                if py > max_y: max_y = py
                ds = math.sqrt((px-star_xyz[0])**2 + (py-star_xyz[1])**2 + (pz-star_xyz[2])**2)
                if ds < min_ds: min_ds = ds
                if div_k is None:
                    rx, ry, rz = ref[k][0]
                    if math.sqrt((px-rx)**2 + (py-ry)**2 + (pz-rz)**2) > 50.0:
                        div_k = k
                if read_ttc(gj) & target_bit:
                    got_star = True
            launches.append((dt, seed, d135, div_k, max_y, min_ds, got_star))
            print(f"  LAUNCH! +{dt:4d}t seed=0x{seed:04x} (mod4={dt%4}) d135={d135:5.1f} div_k={div_k} max_y={max_y:6.0f} min_star_d={min_ds:6.0f} star={got_star}")
    print(f"  Total launches in +2500t: {len(launches)}")
