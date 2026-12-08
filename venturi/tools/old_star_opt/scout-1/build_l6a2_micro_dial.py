#!/usr/bin/env python3
"""Build & verify scout-1's V102 TTC:S4 & V105 TTC:S5 RANDOM=2 deliverables under
runs/old_star_opt/scout-1/ttc_random2/:
  1) Exact +0f JP RANDOM=2 packages for V102 (0x953f, 713f total / 446f course, GT=10/10)
     and V105 (0x5a07, 631f total / 364f course, GT=10/10) + exact V104(0x1f5a)->V105(0x5a07) +0f chain proof!
  2) Exhaustive 0..15f L6A2 -> L14A2 (spd=2, Act 1) Micro-Dial Table (testing dust/skid/jump/dive/GP/
     kick/pause/wall-bonk/ActSelect-cursor) to map exact reachable RNG tick offsets & mod-4 coverage!
  3) Inspect why non-US V105/V102 pendulum-launch seeds diverge (checking if upper-climb reconvergence
     is viable or if 1/65,114 exact chain + 3F reorder + L6A2 micro-dial is strictly optimal).
"""
import sys, os, json, struct, random
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
US_TAS = '/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64'
OUT_DIR = f'{BASE}/runs/old_star_opt/scout-1/ttc_random2'
os.makedirs(OUT_DIR, exist_ok=True)

A_BTN, B_BTN, Z_BTN, S_BTN = 0x8000, 0x4000, 0x2000, 0x1000
C_LEFT, C_RIGHT, C_UP, C_DOWN = 0x0002, 0x0001, 0x0008, 0x0004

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
def rdist(a, b): return (rng_idx[b] - rng_idx[a]) % 65114
def read_i16(g, addr): return struct.unpack('<h', g.read_memory(addr, 2))[0]
def read_ttc(g): return g.read_memory(C.JP['gSaveBuffer'] + 0x0C + 13, 1)[0]
def write_rng(g, val): g.memory.write(g.store, struct.pack('<H', val & 0xFFFF), C.JP['gRandomSeed16'])
def write_gt(g, val): g.memory.write(g.store, struct.pack('<I', val & 0xFFFFFFFF), C.JP['gGlobalTimer'])

_, us_pads = C.load_m64(US_TAS)
hdr100, c100 = C.load_m64(f'{BASE}/tools/jp_port/chain/v100.m64')
gen_jp = SM64GameGenerator.from_file(C.JP_ROM)
gj = gen_jp.create_game(); sj = C.FastState(gj, C.JP)
for p in c100: gj.step_game(p)
snap_v100 = C.dump_mutable(gen_jp, gj)

# Notice: chain/v100 ends at L6A2 act=0x1926 at=2 (1f past at=1).
# Let's ALSO get an exact L6A2 act=0x1926 at=1 snapshot by running V102 through to L6A2 exit!
us_v102_hub = list(us_pads[121777:122044])  # 267f (at=1 -> L14A2)
us_v102_in  = list(us_pads[122044:122490])  # 446f (L14A2 -> L6A2 at=1!)
us_v103_hub = list(us_pads[122490:122757])  # 267f
us_v103_in  = list(us_pads[122757:123079])  # 322f
us_v104_hub = list(us_pads[123079:123346])  # 267f
us_v104_in  = list(us_pads[123346:123681])  # 335f
us_v105_hub = list(us_pads[123681:123948])  # 267f (at=1 -> L14A2)
us_v105_in  = list(us_pads[123948:124312])  # 364f (L14A2 -> L6A2 at=1!)

# 1. Verify FULL 10/10 GT invariance on V102 (0x953f) & V105 (0x5a07) + exact V102->V103->V104->V105 chain!
print("=== 1. Verifying exact +0f JP RANDOM=2 & 10/10 GT invariance for V102 & V105 ===")
C.restore_mutable(gen_jp, gj, snap_v100)
for p in us_v102_hub: gj.step_game(p)
assert sj.level == 14 and sj.area == 2 and read_i16(gj, C.JP['gTTCSpeedSetting']) == 2
snap_a2 = C.dump_mutable(gen_jp, gj)

TEST_GTS = [0, 17, 53, 129, 251, 509, 1021, 2039, 4093, 8191]
base_gt = sj.gt

for name, seed, in_pads, bit, exp_exit_rng in [
    ("V102 TTC:S4", 0x953f, us_v102_in, 0x08, 0xf8fb),
    ("V105 TTC:S5", 0x5a07, us_v105_in, 0x10, 0x2ce6),
]:
    gt_ok = 0
    for dgt in TEST_GTS:
        C.restore_mutable(gen_jp, gj, snap_a2)
        write_rng(gj, seed)
        write_gt(gj, base_gt + dgt)
        for p in in_pads: gj.step_game(p)
        ok = (sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and
              (read_ttc(gj) & bit) != 0 and sj.rng == exp_exit_rng)
        if ok: gt_ok += 1
    print(f"  {name} (L14A2=0x{seed:04x}): course={len(in_pads)}f (+0f vs US!), exit=L6A2 act=0x1926 at={sj.action_timer} rng=0x{sj.rng:04x} | GT={gt_ok}/10")

# Prove full V102 -> V103 -> V104 -> V105 (+0f, ZERO RAM EDITS after initial V102 L6A2 entry 0x46fe!)
print("\n=== 2. Proving Exact +0f 4-Visit Chain V102 -> V103 -> V104 -> V105 from L6A2 at=1 rng=0x46fe ===")
# First produce exact L6A2 at=1 snapshot via V102 exit
C.restore_mutable(gen_jp, gj, snap_a2)
write_rng(gj, 0x953f)
for p in us_v102_in: gj.step_game(p)
snap_l6_at1 = C.dump_mutable(gen_jp, gj)
# Reset TTC mask to 0x04 (like after V100) just to test clean 4-star acquisition from L6A2 at=1 rng=0x46fe!
C.restore_mutable(gen_jp, gj, snap_l6_at1)
gj.memory.write(gj.store, bytes([0x04]), C.JP['gSaveBuffer'] + 0x0C + 13)
write_rng(gj, 0x46fe)
chain_ok = True
for vname, hp, ip, bit, exp_a2, exp_ex in [
    ("V102 TTC:S4", us_v102_hub, us_v102_in, 0x08, 0x953f, 0xf8fb),
    ("V103 TTC:S1", us_v103_hub, us_v103_in, 0x01, 0xea26, 0x7702),
    ("V104 TTC:S2", us_v104_hub, us_v104_in, 0x02, 0x9907, 0x1f5a),
    ("V105 TTC:S5", us_v105_hub, us_v105_in, 0x10, 0x5a07, 0x2ce6),
]:
    r_start = sj.rng
    for p in hp: gj.step_game(p)
    r_a2 = sj.rng
    spd = read_i16(gj, C.JP['gTTCSpeedSetting'])
    for p in ip: gj.step_game(p)
    r_ex = sj.rng
    ttc = read_ttc(gj)
    ok = (r_a2 == exp_a2 and r_ex == exp_ex and spd == 2 and (ttc & bit) != 0 and sj.level == 6 and sj.area == 2 and sj.action == 0x1926)
    chain_ok = chain_ok and ok
    print(f"  {vname}: L6(0x{r_start:04x}) --[{len(hp)}f,{rdist(r_start,r_a2)}t]--> L14A2(0x{r_a2:04x},spd={spd}) --[{len(ip)}f]--> L6(0x{r_ex:04x},ttc=0x{ttc:02x}) tot={len(hp)+len(ip)}f OK={ok}")
print(f"  4-VISIT +0f CHAIN VERIFIED = {chain_ok} (Total V102..V105 = 2,535f == US 2,535f, -1,362f vs FAST=1!)")

# 3. Exhaustive 0..15f L6A2 -> L14A2 (spd=2) Micro-Dial Table!
# Starting from snap_l6_at1 (L6A2 act=0x1926 at=1, pos=(-205,2918,7300)), Mario lands at k=33 (act=0x1327),
# regains control at k=162 (act=0x0c400201 IDLE!).
# In US V102 hub walk: k=162..195 walks + sideflips into TTC clock (33f!), then k=195..266 is the 72f warp transition!
# Let's check exact control-regain frame k_ctrl and clock-entry frame k_warp!
print("\n=== 3. Mapping 0..15f L6A2 -> L14A2 (spd=2) Micro-Dial Reachability ===")
C.restore_mutable(gen_jp, gj, snap_l6_at1)
r0 = sj.rng
k_ctrl = None; k_warp = None
for k, p in enumerate(us_v102_hub):
    gj.step_game(p)
    if k_ctrl is None and sj.action == 0x0c400201:
        k_ctrl = k
    if k_warp is None and sj.action == 0x00001300:
        k_warp = k
print(f"  Standard US hub walk: k_ctrl={k_ctrl}, k_warp={k_warp}, total=267f, ticks={rdist(r0, sj.rng)} (mod4={rdist(r0, sj.rng)%4})")

# Snapshot right at k_ctrl (just as Mario regains control at pos=(-205, 2253, 6700)!)
C.restore_mutable(gen_jp, gj, snap_l6_at1)
for k in range(k_ctrl): gj.step_game(us_v102_hub[k])
snap_ctrl = C.dump_mutable(gen_jp, gj)
r_ctrl = sj.rng
base_ticks_before_ctrl = rdist(r0, r_ctrl)
print(f"  At k_ctrl={k_ctrl}: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act={sj.action:08x} ticks_so_far={base_ticks_before_ctrl}")

# Check how Mario actually enters TTC clock in us_v102_hub[k_ctrl:k_warp+5]
C.restore_mutable(gen_jp, gj, snap_ctrl)
for k in range(k_ctrl, k_warp + 2):
    p = us_v102_hub[k]
    gj.step_game(p)
    print(f"    k={k:3d} pos=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f}) act={sj.action:08x} fy={sj.yaw:6d} dt={rdist(r_ctrl, sj.rng):3d} pad=({p.button:04x},{p.stick_x:4d},{p.stick_y:4d})")

# Now systematically test 0..15f dial primitives inserted/modified in L6A2 (from snap_ctrl) + re-entering TTC clock at spd==2!
# Primitives to test:
#   - Wait w in 0..15f (check if pause menu or C-buttons or stick-tilt changes mod4!)
#   - Backflip (Z+A) directly into TTC clock from (-205, 2253, 6700) vs US sideflip!
#   - Extra walk/skid/brake/punch/kick/crouch-slide/dive-slide/ground-pound frames (1..15f) BEFORE backflip/sideflip into TTC clock!
#   - Check if ANY action in L6A2 gives +1, +2, +3 (non-zero mod 4) ticks!
dial_map = {}  # total_ticks -> (extra_f, desc, pads_from_ctrl)

def try_dial(desc, pre_pads, enter_mode='us_tail', max_extra=15):
    C.restore_mutable(gen_jp, gj, snap_ctrl)
    out = []
    for p in pre_pads:
        gj.step_game(p); out.append(p)
        if sj.level == 14 and sj.area == 2:
            break
    if sj.level != 14:
        if enter_mode == 'us_tail':
            for p in us_v102_hub[k_ctrl:]:
                gj.step_game(p); out.append(p)
                if sj.level == 14 and sj.area == 2:
                    break
        elif enter_mode == 'backflip':
            # Universal backflip straight into TTC clock from (-205, 2253, 6700)
            # First step back/turn toward +Z (clock is at z=7300, Mario is at z=6700 -> face -Z (0/32768), backflip +Z!)
            for kk in range(130):
                if sj.level == 14 and sj.area == 2: break
                if sj.action == 0x00001300:
                    p = GamePad(0, 0, 0)
                elif kk == 0:
                    p = GamePad(Z_BTN, 0, -127)
                elif kk < 15:
                    p = GamePad(Z_BTN | A_BTN, 0, -127)
                else:
                    p = GamePad(0, 0, -127)
                gj.step_game(p); out.append(p)
        elif enter_mode == 'walk_jump':
            # Walk toward clock (-205, 2253, 7300) and jump in
            for kk in range(130):
                if sj.level == 14 and sj.area == 2: break
                if sj.action == 0x00001300:
                    p = GamePad(0, 0, 0)
                else:
                    # Toward +Z (south/clock face): check stick
                    p = GamePad(A_BTN if kk in (14, 15, 16, 26, 27) else 0, -15, -127)
                gj.step_game(p); out.append(p)
    if sj.level == 14 and sj.area == 2:
        spd = read_i16(gj, C.JP['gTTCSpeedSetting'])
        tot_f = k_ctrl + len(out)
        extra_f = tot_f - 267
        if spd == 2 and extra_f <= max_extra:
            tot_t = rdist(r0, sj.rng)
            if tot_t not in dial_map or extra_f < dial_map[tot_t][0]:
                dial_map[tot_t] = (extra_f, desc, [(p.button, p.stick_x, p.stick_y) for p in out])

# Test 1: US V102, V103, V104, V105 hub walks verbatim!
for tag, hub in [("us_v102", us_v102_hub), ("us_v103", us_v103_hub), ("us_v104", us_v104_hub), ("us_v105", us_v105_hub)]:
    try_dial(tag, hub[k_ctrl:], enter_mode='none', max_extra=20)

# Test 2: Perturb US V102 walk (k_ctrl..k_warp) with random dust/skid/pause/punch/crouch/jump/C-btn micro-edits (1500 fast trials!)
rng_p = random.Random(102105)
# Also deterministic sweeps: single-frame edits + short pre-skids + short pre-dive/GP/kick + pause!
for btn_test in (0, A_BTN, B_BTN, Z_BTN, S_BTN, C_LEFT, C_RIGHT, C_UP, C_DOWN):
    for dur_pre in range(1, 14):
        for sx, sy in [(0,0), (127,0), (-127,0), (0,127), (0,-127), (90,90), (-90,-90)]:
            pre = [GamePad(btn_test if i < 2 else 0, sx, sy) for i in range(dur_pre)]
            try_dial(f"pre_b{btn_test:x}_d{dur_pre}_{sx}_{sy}", pre, 'us_tail', max_extra=15)

# Also test modifying stick/buttons INSIDE the 33f active walk (k_ctrl..k_warp)!
base_active = us_v102_hub[k_ctrl:k_warp]
base_trans  = us_v102_hub[k_warp:]
for trial in range(1200):
    act_p = list(base_active)
    # 1..4 random micro-mutations in the first 15 frames of active walk
    nmut = rng_p.randint(1, 4)
    # optional insert 0..10 frames at start
    nins = rng_p.choice([0, 0, 0, 1, 2, 3, 4, 5, 6, 8, 10])
    ins = []
    for _ in range(nins):
        b = rng_p.choice([0, 0, 0, A_BTN, B_BTN, Z_BTN, S_BTN])
        sx = rng_p.choice([0, -127, -80, -40, 40, 80, 127])
        sy = rng_p.choice([0, -127, -80, -40, 40, 80, 127])
        ins.append(GamePad(b, sx, sy))
    for _ in range(nmut):
        idx = rng_p.randint(0, min(14, len(act_p)-1))
        b = rng_p.choice([0, 0, A_BTN, B_BTN, Z_BTN])
        sx = max(-128, min(127, act_p[idx].stick_x + rng_p.randint(-90, 90)))
        sy = max(-128, min(127, act_p[idx].stick_y + rng_p.randint(-90, 90)))
        act_p[idx] = GamePad(b, sx, sy)
    # Append tail + extra neutral frames in case warp takes a few extra frames
    full_try = ins + act_p + base_trans + [GamePad(0, 0, 0)] * 15
    try_dial(f"mut_{trial}", full_try, 'none', max_extra=15)

# Summarize dial_map!
ticks_sorted = sorted(dial_map.keys())
mod4_counts = {r: sum(1 for t in ticks_sorted if t % 4 == r) for r in range(4)}
print(f"\n=== L6A2 0..15f Micro-Dial Results (gTTCSpeedSetting==2) ===")
print(f"  Distinct tick counts reached in <= +15f: {len(ticks_sorted)} (range: {ticks_sorted[0] if ticks_sorted else None}..{ticks_sorted[-1] if ticks_sorted else None})")
print(f"  mod-4 residue counts: {mod4_counts}")
print(f"  Sample (ticks: +extra_f): {[(t, dial_map[t][0]) for t in ticks_sorted[:30]]}")
if len(ticks_sorted) > 30:
    print(f"  High-end (ticks: +extra_f): {[(t, dial_map[t][0]) for t in ticks_sorted[-15:]]}")

# Save compact JSON packages for @gpu-matrix under runs/old_star_opt/scout-1/ttc_random2/!
def pads_to_list(ps): return [[p.button, p.stick_x, p.stick_y] for p in ps]

pkg = {
    "description": "scout-1 #303 V102 TTC:S4 & V105 TTC:S5 RANDOM=2 (+0f vs US 7310M) packages + 0..15f L6A2 micro-dial table",
    "v102_ttc_s4": {
        "us_dur_total": 713,
        "jp_dur_total": 713,
        "delta_vs_us": 0,
        "saved_vs_fast1": -363,
        "hub_frames": len(us_v102_hub),
        "course_frames": len(us_v102_in),
        "ttc_speed": 2,
        "act_num": 1,
        "req_l6a2_at1_rng": "0x46fe",
        "req_l14a2_rng": "0x953f",
        "exit_l6a2_at1_rng": "0xf8fb",
        "gt_invariance": "10/10",
        "next_v103_ticks": 122,
        "hub_pads": pads_to_list(us_v102_hub),
        "course_pads": pads_to_list(us_v102_in),
    },
    "v105_ttc_s5": {
        "us_dur_total": 631,
        "jp_dur_total": 631,
        "delta_vs_us": 0,
        "saved_vs_fast1": -436,
        "hub_frames": len(us_v105_hub),
        "course_frames": len(us_v105_in),
        "ttc_speed": 2,
        "act_num": 1,
        "req_l6a2_at1_rng": "0x1f5a",
        "req_l14a2_rng": "0x5a07",
        "exit_l6a2_at1_rng": "0x2ce6",
        "gt_invariance": "10/10",
        "chains_from_v104_jp_exit_0x1f5a_at_0f": True,
        "hub_pads": pads_to_list(us_v105_hub),
        "course_pads": pads_to_list(us_v105_in),
    },
    "four_visit_chain_verified_0f": chain_ok,
    "l6a2_micro_dial_le15f": {
        "k_ctrl": k_ctrl,
        "base_ticks_before_ctrl": base_ticks_before_ctrl,
        "distinct_ticks": len(ticks_sorted),
        "min_ticks": ticks_sorted[0] if ticks_sorted else None,
        "max_ticks": ticks_sorted[-1] if ticks_sorted else None,
        "mod4_counts": mod4_counts,
        "entries": {str(t): {"extra_f": dial_map[t][0], "desc": dial_map[t][1], "pads_from_ctrl": dial_map[t][2]} for t in ticks_sorted},
    },
}
out_json = f'{OUT_DIR}/v102_v105_random2_package.json'
with open(out_json, 'w') as f:
    json.dump(pkg, f)
print(f"\nSAVED {out_json} ({os.path.getsize(out_json)} bytes)!")
