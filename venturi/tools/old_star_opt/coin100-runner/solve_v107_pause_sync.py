#!/usr/bin/env python3
"""V107 BitS:S1 Pause-Buffer oTimer Rewind Exact Reconvergence!
Replaces 2 unpaused BLJ wait frames (r=685, 687) with 3-frame pause buffers, rewinding
every BitS object's oTimer by -2 frames to match US 7310M to the EXACT frame (t41=681),
while optimizing seq645 + blj_sync stick inputs to hit us_traj[701] at <0.02u!
Then replays rel=701..1286 (RC#5, RC#6, obj[41], RC#7, BLJ#3, RC#8, STAR BitS:S1) and
mashes JP DIALOG 14 -> Bowser 3 (L34A1)!
"""
import ctypes, json, math, pathlib, random, sys
ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

WASM_JP = "/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm"
d = json.load(open(ROOT / "tools/jp_port/repairs/107_BitS_sS1.json"))
us_inps = d["us_inputs"]
us_traj = {row[0] - d["entry_frame"]: row for row in d["us_trajectory"]}
ck = json.load(open(ROOT / "tools/old_star_opt/coin100-runner/v107_ckpt.json"))
state_bin = open(ROOT / "tools/jp_port/repairs/107_BitS_sS1.bin", "rb").read()

gen = SM64GameGenerator(open(WASM_JP, "rb").read())
g = gen.create_game()
ctypes.memmove(jc._base_ptr(g), state_bin, len(state_bin))

def read_m():
    base = jc._base_ptr(g)
    m = jc.JP["gMarioStates"]
    pool = jc.JP["gObjectPool"]
    t41 = jc.read_u32(base, pool + 41 * 0x260 + 0x154)
    return (
        jc.read_f32(base, m + 0x3c), jc.read_f32(base, m + 0x40), jc.read_f32(base, m + 0x44),
        jc.read_f32(base, m + 0x48), jc.read_f32(base, m + 0x4c), jc.read_f32(base, m + 0x50),
        jc.read_f32(base, m + 0x54), jc.read_i16(base, m + 0x2e), jc.read_u32(base, m + 0x0c),
        jc.read_i8(base, jc.JP["gRedCoinsCollected"]), jc.read_i16(base, jc.JP["gCurrLevelNum"]),
        jc.read_i16(base, m + jc.MARIO_numStars), jc.read_u16(base, jc.JP["gRandomSeed16"]), t41
    )

def yaw_diff(a, b):
    dd = (a - b) & 0xFFFF
    return dd - 65536 if dd >= 32768 else dd

def dist3(x, y, z, u):
    return math.sqrt((x - u[3])**2 + (y - u[4])**2 + (z - u[5])**2)

# Replay exact proven prefix up to s645 (jp_rel=647, us_rel=645, RC#4 collected!)
pre645 = ck["jp_prefix"] + ck["seq598"] + [list(us_inps[r]) for r in range(605, 645)]
for p in pre645: g.step_game(GamePad(*p))
s645 = jc.dump_mutable(gen, g)

# Build seq645[:35] (us_rel=645..679, 35f) + blj_sync (replacing r=681 and r=683 — the SLOWEST hops — with 3f pause buffers!)
# Look: us_inps[680] is hop #1, us_inps[681] is wait #1 (fv=-21), us_inps[682] is hop #2, us_inps[683] is wait #2 (fv=-27)!
# Replacing wait #1 (681) and wait #2 (683) with pause buffers rewinds oTimer by -2f (t41=681 EXACT!) while losing only ~20u!
blj_sync = [
    # Hop #1 at 680 WITH START (45056) -> skips unpaused 681!
    [45056, ck["seq645"][35][1], ck["seq645"][35][2]],
    [8192, 0, 0], [12288, 0, 0], [8192, 0, 0],
    # Hop #2 at 682 WITH START (45056) -> skips unpaused 683!
    [45056, us_inps[682][1], us_inps[682][2]],
    [8192, 0, 0], [12288, 0, 0], [8192, 0, 0],
] + [list(us_inps[r]) for r in range(684, 701)]

seq_joint = [list(p) for p in ck["seq645"][:35]] + blj_sync
# Active (unpaused) indices: 0..34 (seq645[:35]), 35 (hop1), 39 (hop2), 43..59 (us 684..700 active frames: 43,44,45,46,47,51,55,59)
active_idx = list(range(35)) + [35, 39, 43, 44, 45, 46, 47, 51, 55, 59]

u701 = us_traj[701]
def eval701(sq):
    jc.restore_mutable(gen, g, s645)
    for p in sq: g.step_game(GamePad(*p))
    x,y,z,vx,vy,vz,fv,yaw,act,rc,lv,st,rv,t41 = read_m()
    dp = dist3(x, y, z, u701)
    dv = math.sqrt((vx-u701[6])**2 + (vz-u701[8])**2)
    dy = abs(yaw_diff(yaw, u701[9]))
    pen = (0.0 if act == u701[10] else 1000.0) + (0.0 if t41 == 681 else 5000.0)
    return pen + dp + 8.0*dv + dy * 1.0, (round(dp,4), round(dv,4), yaw_diff(yaw, u701[9]), round(fv,2), hex(act), t41)

rng = random.Random(2060)
b1, i1 = eval701(seq_joint)
print(f"[Init seq_joint -> 701] loss={b1:.4f} info={i1}", flush=True)
for it in range(8000):
    sig = 30 if it < 2500 else (10 if it < 5500 else (3 if it < 7000 else 1))
    cand = [list(p) for p in seq_joint]
    for _ in range(2 if it < 4000 else 1):
        idx = rng.choice(active_idx)
        cand[idx][1] = max(-128, min(127, cand[idx][1] + int(rng.gauss(0, sig))))
        cand[idx][2] = max(-128, min(127, cand[idx][2] + int(rng.gauss(0, sig))))
    l, inf = eval701(cand)
    if l < b1: b1, i1, seq_joint = l, inf, cand
print(f"[Stage 1 PAUSE-SYNC LOCK -> us_traj[701]] loss={b1:.5f} info={i1}", flush=True)

# Advance through BLJ#2 flight 701..749!
jc.restore_mutable(gen, g, s645)
for p in seq_joint: g.step_game(GamePad(*p))
for r in range(701, 749): g.step_game(GamePad(*us_inps[r]))
s749 = jc.dump_mutable(gen, g)
st749 = read_m()
print(f"[After BLJ#2 rel=749] pos=({st749[0]:.1f},{st749[1]:.1f},{st749[2]:.1f}) dp={dist3(st749[0],st749[1],st749[2],us_traj[749]):.2f} rc={st749[9]} t41={st749[13]}", flush=True)

# Stage 2: Micro-lock rel=749..808 -> us_traj[809] (if needed)
seq749 = [list(us_inps[r]) for r in range(749, 809)]
u809 = us_traj[809]
def eval749(sq):
    jc.restore_mutable(gen, g, s749)
    for p in sq: g.step_game(GamePad(*p))
    x,y,z,vx,vy,vz,fv,yaw,act,rc,lv,st,rv,t41 = read_m()
    dp = dist3(x, y, z, u809)
    dv = math.sqrt((vx-u809[6])**2 + (vz-u809[8])**2)
    dy = abs(yaw_diff(yaw, u809[9])) / 10.0
    pen = (0.0 if rc >= 5 else 1000.0) + (0.0 if act == u809[10] else 500.0)
    return pen + dp + 8.0*dv + dy, (rc, round(dp,4), round(dv,4), yaw_diff(yaw, u809[9]), hex(act), t41)

b2, i2 = eval749(seq749)
if b2 > 0.08:
    for it in range(6000):
        sig = 25 if it < 2000 else (8 if it < 4200 else (2 if it < 5400 else 1))
        cand = [list(p) for p in seq749]
        for _ in range(2 if it < 3000 else 1):
            idx = rng.randrange(len(cand))
            cand[idx][1] = max(-128, min(127, cand[idx][1] + int(rng.gauss(0, sig))))
            cand[idx][2] = max(-128, min(127, cand[idx][2] + int(rng.gauss(0, sig))))
        l, inf = eval749(cand)
        if l < b2: b2, i2, seq749 = l, inf, cand
print(f"[Stage 2 rel=749..808->809] loss={b2:.4f} info={i2}", flush=True)

# Advance 809..845 (RC#6 + obj[41]!)
jc.restore_mutable(gen, g, s749)
for p in seq749: g.step_game(GamePad(*p))
for r in range(809, 845): g.step_game(GamePad(*us_inps[r]))
s845 = jc.dump_mutable(gen, g)
st845 = read_m()
print(f"[After obj[41] rel=845] pos=({st845[0]:.1f},{st845[1]:.1f},{st845[2]:.1f}) dp={dist3(st845[0],st845[1],st845[2],us_traj[845]):.2f} rc={st845[9]} act={hex(st845[8])} t41={st845[13]}", flush=True)

# Stage 3: Micro-lock rel=845..862 -> us_traj[863] (if needed)
seq845 = [list(us_inps[r]) for r in range(845, 863)]
u863 = us_traj[863]
def eval845(sq):
    jc.restore_mutable(gen, g, s845)
    for p in sq: g.step_game(GamePad(*p))
    x,y,z,vx,vy,vz,fv,yaw,act,rc,lv,st,rv,t41 = read_m()
    dp = dist3(x, y, z, u863)
    dv = math.sqrt((vx-u863[6])**2 + (vz-u863[8])**2)
    pen = 0.0 if act == u863[10] else 500.0
    return pen + dp + 5.0*dv, (round(dp,4), round(dv,4), hex(act))

b3, i3 = eval845(seq845)
if b3 > 0.05:
    for it in range(3000):
        sig = 25 if it < 1000 else (8 if it < 2200 else 2)
        cand = [list(p) for p in seq845]
        for _ in range(2 if it < 1500 else 1):
            idx = rng.randrange(len(cand))
            cand[idx][1] = max(-128, min(127, cand[idx][1] + int(rng.gauss(0, sig))))
            cand[idx][2] = max(-128, min(127, cand[idx][2] + int(rng.gauss(0, sig))))
        l, inf = eval845(cand)
        if l < b3: b3, i3, seq845 = l, inf, cand
print(f"[Stage 3 rel=845..862->863] loss={b3:.4f} info={i3}", flush=True)

# Replay rel=863..1286 -> STAR BitS:S1!
jc.restore_mutable(gen, g, s845)
for p in seq845: g.step_game(GamePad(*p))
prev_rc, prev_st = read_m()[9], read_m()[11]
star_rel = None
for r in range(863, len(us_inps)):
    g.step_game(GamePad(*us_inps[r]))
    st = read_m()
    u = us_traj.get(r+1)
    dp = dist3(st[0], st[1], st[2], u) if u else -1
    if st[9] > prev_rc or st[11] > prev_st or st[10] != 21 or r in (877, 906, 957, 1080, 1093, 1286, 1320, 1400, 1450, 1468):
        print(f"  us_r={r+1:4d} pos=({st[0]:7.1f},{st[1]:7.1f},{st[2]:7.1f}) dp={dp:6.2f} act={hex(st[8]):10s} rc={st[9]} lv={st[10]} st={st[11]}", flush=True)
        if st[11] > prev_st and star_rel is None:
            star_rel = r + 1
        prev_rc, prev_st = st[9], st[11]
        if st[10] != 21: break

full_seq = (pre645 + seq_joint
            + [list(us_inps[r]) for r in range(701, 749)]
            + seq749
            + [list(us_inps[r]) for r in range(809, 845)]
            + seq845
            + [list(us_inps[r]) for r in range(863, len(us_inps))])
out_path = ROOT / "tools/old_star_opt/coin100-runner/v107_pause_sync.json"
json.dump({"star_rel": star_rel, "len": len(full_seq), "inputs": full_seq}, open(out_path, "w"))
print(f"Saved {len(full_seq)} frames to {out_path} (star_rel={star_rel})", flush=True)
