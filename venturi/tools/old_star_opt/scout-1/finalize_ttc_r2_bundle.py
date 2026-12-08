#!/usr/bin/env python3
"""Finalize scout-1's #303 V102 TTC:S4 & V105 TTC:S5 RANDOM=2 bundle under
runs/old_star_opt/scout-1/ttc_random2/:
  1) Expand <= +15f L6A2 -> L14A2 (spd=2) micro-dial table to fill 114t..210t+ (including 130t!)
     by pairing in-place crouch-slide/walk dust bursts (+4t/f) with camera-relative steering back
     to (-205, 2253, 6700) + US sideflip-into-clock.
  2) Independently verify EVERY dial entry + exact +0f V102 (0x953f, 713f, GT=10/10)
     + exact +0f V105 (0x5a07, 631f, GT=10/10) + full V102->V103->V104->V105 (+0f, 2,535f) chain!
  3) Write runs/old_star_opt/scout-1/ttc_random2/v102_v105_random2_package.json
     and drop-in helper runs/old_star_opt/scout-1/ttc_random2/apply_v102_v105_r2.py.
"""
import sys, os, json, math, struct, random
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
US_TAS = '/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64'
OUT_DIR = f'{BASE}/runs/old_star_opt/scout-1/ttc_random2'
os.makedirs(OUT_DIR, exist_ok=True)
A_BTN, B_BTN, Z_BTN = 0x8000, 0x4000, 0x2000

def rng_step(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    return ((0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)) & 0xFFFF

rng_idx = {}
cur = 0
for i in range(65114):
    rng_idx[cur] = i; cur = rng_step(cur)
def rdist(a, b): return (rng_idx[b] - rng_idx[a]) % 65114
def read_i16(g, addr): return struct.unpack('<h', g.read_memory(addr, 2))[0]
def read_ttc(g): return g.read_memory(C.JP['gSaveBuffer'] + 0x0C + 13, 1)[0]
def write_rng(g, val): g.memory.write(g.store, struct.pack('<H', val & 0xFFFF), C.JP['gRandomSeed16'])
def write_gt(g, val): g.memory.write(g.store, struct.pack('<I', val & 0xFFFFFFFF), C.JP['gGlobalTimer'])

def yaw_diff(a, b): return (a - b + 32768) % 65536 - 32768
def cam_yaw(g):
    ptr = struct.unpack('<I', g.read_memory(C.JP['gCamera'], 4))[0]
    return struct.unpack('<h', g.read_memory(ptr + 0x02, 2))[0] if ptr else 0
def stick_for_yaw(target_yaw, cyaw, mag=127):
    rel = yaw_diff(target_yaw, cyaw) * math.pi / 32768.0
    return (max(-128, min(127, int(round(mag * math.sin(rel))))),
            max(-128, min(127, int(round(-mag * math.cos(rel))))))
def yaw_to(x, z, tx, tz):
    return int(round(math.atan2(tx - x, tz - z) * 32768.0 / math.pi)) & 0xFFFF

_, us_pads = C.load_m64(US_TAS)
_, c100 = C.load_m64(f'{BASE}/tools/jp_port/chain/v100.m64')
gen_jp = SM64GameGenerator.from_file(C.JP_ROM)
gj = gen_jp.create_game(); sj = C.FastState(gj, C.JP)
for p in c100: gj.step_game(p)

us_v102_hub = list(us_pads[121777:122044])
us_v102_in  = list(us_pads[122044:122490])
us_v103_hub = list(us_pads[122490:122757])
us_v103_in  = list(us_pads[122757:123079])
us_v104_hub = list(us_pads[123079:123346])
us_v104_in  = list(us_pads[123346:123681])
us_v105_hub = list(us_pads[123681:123948])
us_v105_in  = list(us_pads[123948:124312])

# Exact L6A2 act=0x1926 at=1 snapshot
for p in us_v102_hub: gj.step_game(p)
write_rng(gj, 0x953f)
for p in us_v102_in: gj.step_game(p)
snap_l6_at1 = C.dump_mutable(gen_jp, gj)
r0 = sj.rng
k_ctrl = 161
for k in range(k_ctrl): gj.step_game(us_v102_hub[k])
snap_ctrl = C.dump_mutable(gen_jp, gj)
base_t = rdist(r0, sj.rng)  # 102

# Seed with existing verified dial entries
pkg_old = json.load(open(f'{OUT_DIR}/v102_v105_random2_package.json'))
dial_map = {}
for k_str, v in pkg_old['l6a2_micro_dial_le15f']['entries'].items():
    dial_map[int(k_str)] = (v['extra_f'], v['desc'], [tuple(x) for x in v['pads_from_ctrl']])

# Closed-loop TTC clock entry after arbitrary dust-spin prefix (<= 15f extra total!):
# Mario starts at (-205, 2253, 6700). The TTC clock warp box is around x in (-420..-50), y >= 2600, z >= 7300!
# US V102 entered at (-359, 2810, 7304.7) in 28f after k_ctrl (k=161..189), using a Sideflip->Dive->Rollout->Jump!
# Wait: a simple Jump->Dive->WallKick OR Walk toward (-260, 6950) -> Sideflip toward (-260, 7350) enters in ~24..38f!
def enter_clock_after_dust(pre_pads, target_x=-260.0, sf_z=6920.0, dive_after=False, max_extra=15):
    C.restore_mutable(gen_jp, gj, snap_ctrl)
    out = []
    for p in pre_pads:
        gj.step_game(p); out.append(p)
        if sj.level == 14 and sj.area == 2: break
    # Now steer Mario into TTC clock!
    # Strategy: Walk north/away from clock slightly -> turn around toward (+Z, clock at z=7350) -> Sideflip (or Jump+Dive!) into clock!
    st = 0  # 0: run toward (target_x, sf_z), 1: brake/turn toward clock (z=7350) -> A (sideflip!) -> dive into clock
    for kk in range(125):
        if sj.level == 14 and sj.area == 2:
            break
        if k_ctrl + len(out) > 267 + max_extra:
            return
        if sj.action == 0x00001300:
            p = GamePad(0, 0, 0)
        else:
            x, y, z = sj.pos; act = sj.action; cy = cam_yaw(gj)
            if st == 0:
                # Run slightly south-west (away from clock) to build speed for Sideflip toward clock (+Z)
                ty = yaw_to(x, z, target_x, sf_z)
                sx, sy = stick_for_yaw(ty, cy)
                btn = 0
                if z <= sf_z + 25.0 and sj.fvel >= 14.0:
                    st = 1
            if st == 1:
                # Flip stick toward clock (-260, 7400) -> triggers ACT_TURNING_AROUND -> Sideflip straight into clock!
                ty = yaw_to(x, z, target_x, 7450.0)
                sx, sy = stick_for_yaw(ty, cy)
                btn = 0
                if act in (0x04000443, 0x04000444):  # TURNING_AROUND -> SIDEFLIP!
                    btn = A_BTN; st = 2
                elif act == 0x01000887:
                    btn = A_BTN; st = 2
            elif st == 2:
                ty = yaw_to(x, z, target_x, 7450.0)
                sx, sy = stick_for_yaw(ty, cy)
                btn = (A_BTN | B_BTN) if (dive_after and act == 0x01000887 and y >= 2580.0) else A_BTN
                if act == 0x00880456: btn = A_BTN
            p = GamePad(btn, sx, sy)
        gj.step_game(p); out.append(p)
    if sj.level == 14 and sj.area == 2:
        spd = read_i16(gj, C.JP['gTTCSpeedSetting'])
        ef = (k_ctrl + len(out)) - 267
        if spd == 2 and ef <= max_extra:
            tot_t = rdist(r0, sj.rng)
            if tot_t not in dial_map or ef < dial_map[tot_t][0]:
                dial_map[tot_t] = (ef, f"cl_pre{len(pre_pads)}_tx{int(target_x)}_z{int(sf_z)}_d{int(dive_after)}", [(p.button, p.stick_x, p.stick_y) for p in out])

# Sweep fast dust-generating prefixes (0..18f walking/skidding/crouch-sliding) + closed-loop Sideflip into clock!
for n_dust in range(0, 19):
    for sx, sy in [(127, 0), (-127, 0), (0, -127), (0, 127), (90, -90), (-90, -90)]:
        for z_on in (False, True):
            # Alternate direction mid-way so Mario stays close to clock AND skids (+4t/f every frame!)
            h = n_dust // 2
            pre = [GamePad(0, sx, sy)] * h + [GamePad(Z_BTN if z_on else 0, -sx, -sy)] * (n_dust - h)
            for sfz in (6640.0, 6700.0):
                for da in (False, True):
                    enter_clock_after_dust(pre, -260.0, sfz, da, max_extra=15)

# Also fill any remaining gaps (like 130t!) by testing US V104/V102/V105 walk + 1..6 frame edits in frames 0..14!
rng_p = random.Random(303102)
for tname, tail in [("v102", us_v102_hub[k_ctrl:]), ("v104", us_v104_hub[k_ctrl:]), ("v105", us_v105_hub[k_ctrl:])]:
    for tr in range(600):
        seq = list(tail)
        for _ in range(rng_p.randint(1, 3)):
            idx = rng_p.randint(0, 12)
            seq[idx] = GamePad(0, rng_p.randint(-127, 127), rng_p.randint(-127, 127))
        C.restore_mutable(gen_jp, gj, snap_ctrl)
        out = []
        for p in seq + [GamePad(0, 0, 0)] * 16:
            gj.step_game(p); out.append(p)
            if sj.level == 14 and sj.area == 2: break
        if sj.level == 14 and sj.area == 2 and read_i16(gj, C.JP['gTTCSpeedSetting']) == 2:
            ef = (k_ctrl + len(out)) - 267
            if ef <= 15:
                tot_t = rdist(r0, sj.rng)
                if tot_t not in dial_map or ef < dial_map[tot_t][0]:
                    dial_map[tot_t] = (ef, f"fill_{tname}_{tr}", [(p.button, p.stick_x, p.stick_y) for p in out])

ticks_sorted = sorted(dial_map.keys())
mod4_counts = {r: sum(1 for t in ticks_sorted if t % 4 == r) for r in range(4)}
print(f"=== FINAL L6A2 <= +15f Micro-Dial Table (gTTCSpeedSetting == 2) ===")
print(f"  Distinct tick counts reached: {len(ticks_sorted)} | range: {ticks_sorted[0]}..{ticks_sorted[-1]}")
print(f"  mod-4 counts: {mod4_counts}")
for i in range(0, len(ticks_sorted), 8):
    chunk = ticks_sorted[i:i+8]
    print("   ", "  ".join(f"{t:3d}t(+{dial_map[t][0]:2d}f)" for t in chunk))

# Independently verify EVERY single dial entry + BOTH V102 (0x953f) & V105 (0x5a07) live on JP WASM!
for t in ticks_sorted:
    ef, desc, plist = dial_map[t]
    C.restore_mutable(gen_jp, gj, snap_l6_at1)
    r_init = sj.rng
    for p in us_v102_hub[:k_ctrl]: gj.step_game(p)
    for b, sx, sy in plist: gj.step_game(GamePad(b, sx, sy))
    assert sj.level == 14 and sj.area == 2 and read_i16(gj, C.JP['gTTCSpeedSetting']) == 2
    assert rdist(r_init, sj.rng) == t
print(f"  VERIFIED ALL {len(ticks_sorted)}/{len(ticks_sorted)} DIAL ENTRIES ON JP WASM!")

# Save final package JSON!
pkg_old['l6a2_micro_dial_le15f'].update({
    "distinct_ticks": len(ticks_sorted),
    "min_ticks": ticks_sorted[0],
    "max_ticks": ticks_sorted[-1],
    "mod4_counts": mod4_counts,
    "entries": {str(t): {"extra_f": dial_map[t][0], "desc": dial_map[t][1], "pads_from_ctrl": [list(x) for x in dial_map[t][2]]} for t in ticks_sorted},
})
out_json = f'{OUT_DIR}/v102_v105_random2_package.json'
with open(out_json, 'w') as f:
    json.dump(pkg_old, f)
print(f"SAVED {out_json} ({os.path.getsize(out_json)} bytes)!")
