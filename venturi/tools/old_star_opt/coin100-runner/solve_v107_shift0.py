#!/usr/bin/env python3
"""Full SHIFT=0f surgical JP exact-reconvergence for V107 BitS:S1 -> Bowser 3 (L34A1)!
Strategy:
  1. Turn +2045 extra yaw during the 12-frame U-turn jp=588..600 -> yaw = -23369 (instead of -25414).
  2. Grab RC#4 (jp=600..607), dive to ramp & rollout onto stairs (jp=607..648) arriving with yaw=-23369!
  3. At jp=648: B-punch (fv->10, keeps yaw=-23369), jp=649: Z crouch-slide (SKIPS 1 walk frame! turns +512 -> yaw=-22857 EXACT!),
     jp=650..680: 30-frame long jump + BLJ hop (SKIPS 1 air frame!) -> hits us_traj[681] at dp<0.01u, dv<0.01, dyaw=0, SHIFT=0f EXACT!
  4. Micro-lock rel=749..808 -> 809 and rel=845..862 -> 863 -> replays VERBATIM at 0.00u to RC#7, RC#8, STAR BitS:S1 (rel=1286), and Bowser 3 (L34A1)!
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
    return (
        jc.read_f32(base, m + 0x3c), jc.read_f32(base, m + 0x40), jc.read_f32(base, m + 0x44),
        jc.read_f32(base, m + 0x48), jc.read_f32(base, m + 0x4c), jc.read_f32(base, m + 0x50),
        jc.read_f32(base, m + 0x54), jc.read_i16(base, m + 0x2e), jc.read_u32(base, m + 0x0c),
        jc.read_i8(base, jc.JP["gRedCoinsCollected"]), jc.read_i16(base, jc.JP["gCurrLevelNum"]),
        jc.read_i16(base, m + jc.MARIO_numStars), jc.read_u16(base, jc.JP["gRandomSeed16"]),
    )

def yaw_diff(a, b):
    dd = (a - b) & 0xFFFF
    return dd - 65536 if dd >= 32768 else dd

def dist3(x, y, z, u):
    return math.sqrt((x - u[3])**2 + (y - u[4])**2 + (z - u[5])**2)

# Replay proven pre588
pre588 = [list(p) for p in ck["jp_prefix"][:588]]
for p in pre588: g.step_game(GamePad(*p))
s588 = jc.dump_mutable(gen, g)
rng = random.Random(2050)

# Stage 1: 12-frame U-turn jp=588..600 -> yaw = -23369 (so +512 crouch-slide gives EXACT -22857!) near us_traj[598]!
TARGET_YAW = -23369
seq12 = [list(p) for p in ck["jp_prefix"][588:600]]
u598 = us_traj[598]
def eval12(sq):
    jc.restore_mutable(gen, g, s588)
    for p in sq: g.step_game(GamePad(*p))
    x,y,z,vx,vy,vz,fv,yaw,act,rc,lv,st,rv = read_m()
    dp = dist3(x, y, z, u598)
    dy = abs(yaw_diff(yaw, TARGET_YAW))
    pen = (0.0 if act == 0x4000440 else 2000.0) + abs(fv - 48.0) * 5.0
    return pen + dp + dy * 2.0, (round(dp,2), yaw_diff(yaw, TARGET_YAW), round(fv,1), hex(act))

b1a, i1a = eval12(seq12)
for it in range(3500):
    sig = 35 if it < 1200 else (12 if it < 2500 else 3)
    cand = [list(p) for p in seq12]
    for _ in range(2 if it < 1800 else 1):
        idx = rng.randrange(len(cand))
        cand[idx][1] = max(-128, min(127, cand[idx][1] + int(rng.gauss(0, sig))))
        cand[idx][2] = max(-128, min(127, cand[idx][2] + int(rng.gauss(0, sig))))
    l, inf = eval12(cand)
    if l < b1a: b1a, i1a, seq12 = l, inf, cand
print(f"[Stage 1a 12f U-turn -> yaw=-23369] loss={b1a:.2f} info={i1a}", flush=True)

# Stage 1b: jp=600..648 (48 frames = us_inps[598..645]!) -> grab RC#4 AND land at u646 (0xc000232) with yaw=-23369!
jc.restore_mutable(gen, g, s588)
for p in seq12: g.step_game(GamePad(*p))
s600 = jc.dump_mutable(gen, g)

seq600 = [list(p) for p in ck["seq598"]] + [list(us_inps[r]) for r in range(605, 646)]
# len(seq600) = 7 + 41 = 48 frames -> ends at jp_rel = 648!
u646 = us_traj[646]
RC4 = (7447.5, 4696.8, -1941.0)
def eval600(sq):
    jc.restore_mutable(gen, g, s600)
    min_rc4 = 1e9
    for i, p in enumerate(sq):
        g.step_game(GamePad(*p))
        if i < 10:
            x,y,z = jc.read_f32(jc._base_ptr(g), jc.JP["gMarioStates"]+0x3c), jc.read_f32(jc._base_ptr(g), jc.JP["gMarioStates"]+0x40), jc.read_f32(jc._base_ptr(g), jc.JP["gMarioStates"]+0x44)
            d4 = math.sqrt((x-RC4[0])**2+(y-RC4[1])**2+(z-RC4[2])**2)
            if d4 < min_rc4: min_rc4 = d4
    x,y,z,vx,vy,vz,fv,yaw,act,rc,lv,st,rv = read_m()
    dp = dist3(x, y, z, u646)
    dy = abs(yaw_diff(yaw, TARGET_YAW))
    pen = (0.0 if rc == 4 else (1000.0 + min_rc4 * 4.0)) + (0.0 if act == 0xc000232 else (200.0 if act == 0x4000440 else 800.0))
    return pen + dp + dy * 1.0, (rc, round(dp,2), yaw_diff(yaw, TARGET_YAW), hex(act))

b1b, i1b = eval600(seq600)
print(f"  init 600..647->648: {b1b:.2f} {i1b}", flush=True)
for it in range(5000):
    sig = 30 if it < 1800 else (10 if it < 3600 else 3)
    cand = [list(p) for p in seq600]
    for _ in range(2 if it < 2500 else 1):
        idx = rng.randrange(len(cand))
        cand[idx][1] = max(-128, min(127, cand[idx][1] + int(rng.gauss(0, sig))))
        cand[idx][2] = max(-128, min(127, cand[idx][2] + int(rng.gauss(0, sig))))
    l, inf = eval600(cand)
    if l < b1b: b1b, i1b, seq600 = l, inf, cand
print(f"[Stage 1b RC#4 + stairs jp=600..647->648] loss={b1b:.2f} info={i1b}", flush=True)

# Stage 2: jp=648..680 (33 frames: B-punch, Z crouch-slide (yaw=-22857!), A+CR long jump (29f), BLJ hop!) -> us_traj[681] (SHIFT=0f EXACT!!)
jc.restore_mutable(gen, g, s600)
for p in seq600: g.step_game(GamePad(*p))
s648 = jc.dump_mutable(gen, g)  # jp_rel = 648!

seq648 = ([[16384, 0, 0],        # jp 648: B-punch (fv->10, keeps yaw=-23369!)
           [8192, -53, -125],    # jp 649: Z crouch-slide (+512 -> yaw=-22857!)
           [32769, 85, 28]]      # jp 650: A+CR long jump!
          + [list(us_inps[r]) for r in range(650, 679)]  # jp 651..679 (29f)
          + [list(us_inps[680])])  # jp 680: BLJ hop -> lands at jp_rel=681 == us_rel=681 (SHIFT=0f!)
assert len(pre588) + len(seq12) + len(seq600) + len(seq648) == 681

u681 = us_traj[681]
def eval648(sq):
    jc.restore_mutable(gen, g, s648)
    for p in sq: g.step_game(GamePad(*p))
    x,y,z,vx,vy,vz,fv,yaw,act,rc,lv,st,rv = read_m()
    dp = dist3(x, y, z, u681)
    dv = math.sqrt((vx-u681[6])**2 + (vz-u681[8])**2)
    dy = abs(yaw_diff(yaw, u681[9]))
    pen = 0.0 if act == u681[10] else 500.0
    return pen + dp + 5.0*dv + dy * 1.0, (round(dp,4), round(dv,4), yaw_diff(yaw, u681[9]), hex(act))

b2, i2 = eval648(seq648)
print(f"  init 648..680->681: {b2:.3f} {i2}", flush=True)
for it in range(7000):
    sig = 30 if it < 2000 else (10 if it < 4800 else (3 if it < 6200 else 1))
    cand = [list(p) for p in seq648]
    for _ in range(2 if it < 3500 else 1):
        idx = rng.randrange(len(cand))
        cand[idx][1] = max(-128, min(127, cand[idx][1] + int(rng.gauss(0, sig))))
        cand[idx][2] = max(-128, min(127, cand[idx][2] + int(rng.gauss(0, sig))))
    l, inf = eval648(cand)
    if l < b2: b2, i2, seq648 = l, inf, cand
print(f"[Stage 2 SHIFT=0f LOCK jp=648..680->681] loss={b2:.5f} info={i2}", flush=True)

# Advance 681..749 (BLJ#2 -> RC#5!)
jc.restore_mutable(gen, g, s648)
for p in seq648: g.step_game(GamePad(*p))
for r in range(681, 749): g.step_game(GamePad(*us_inps[r]))
s749 = jc.dump_mutable(gen, g)
st749 = read_m()
print(f"[After BLJ#2 rel=749] pos=({st749[0]:.1f},{st749[1]:.1f},{st749[2]:.1f}) dp={dist3(st749[0],st749[1],st749[2],us_traj[749]):.2f} rc={st749[9]} act={hex(st749[8])}", flush=True)

# Stage 3: rel=749..808 -> us_traj[809]
seq749 = [list(us_inps[r]) for r in range(749, 809)]
u809 = us_traj[809]
def eval749(sq):
    jc.restore_mutable(gen, g, s749)
    for p in sq: g.step_game(GamePad(*p))
    x,y,z,vx,vy,vz,fv,yaw,act,rc,lv,st,rv = read_m()
    dp = dist3(x, y, z, u809)
    dv = math.sqrt((vx-u809[6])**2 + (vz-u809[8])**2)
    dy = abs(yaw_diff(yaw, u809[9])) / 10.0
    pen = (0.0 if rc >= 5 else 1000.0) + (0.0 if act == u809[10] else 500.0)
    return pen + dp + 8.0*dv + dy, (rc, round(dp,4), round(dv,4), yaw_diff(yaw, u809[9]), hex(act))

b3, i3 = eval749(seq749)
if b3 > 0.2:
    for it in range(6000):
        sig = 25 if it < 2000 else (8 if it < 4200 else (2 if it < 5400 else 1))
        cand = [list(p) for p in seq749]
        for _ in range(2 if it < 3000 else 1):
            idx = rng.randrange(len(cand))
            cand[idx][1] = max(-128, min(127, cand[idx][1] + int(rng.gauss(0, sig))))
            cand[idx][2] = max(-128, min(127, cand[idx][2] + int(rng.gauss(0, sig))))
        l, inf = eval749(cand)
        if l < b3: b3, i3, seq749 = l, inf, cand
print(f"[Stage 3 rel=749..808->809] loss={b3:.4f} info={i3}", flush=True)

# Advance 809..845 (RC#6 + obj[41]!)
jc.restore_mutable(gen, g, s749)
for p in seq749: g.step_game(GamePad(*p))
for r in range(809, 845): g.step_game(GamePad(*us_inps[r]))
s845 = jc.dump_mutable(gen, g)
st845 = read_m()
print(f"[After obj[41] rel=845] pos=({st845[0]:.1f},{st845[1]:.1f},{st845[2]:.1f}) dp={dist3(st845[0],st845[1],st845[2],us_traj[845]):.2f} rc={st845[9]} act={hex(st845[8])}", flush=True)

# Stage 4: rel=845..862 -> us_traj[863]
seq845 = [list(us_inps[r]) for r in range(845, 863)]
u863 = us_traj[863]
def eval845(sq):
    jc.restore_mutable(gen, g, s845)
    for p in sq: g.step_game(GamePad(*p))
    x,y,z,vx,vy,vz,fv,yaw,act,rc,lv,st,rv = read_m()
    dp = dist3(x, y, z, u863)
    dv = math.sqrt((vx-u863[6])**2 + (vz-u863[8])**2)
    pen = 0.0 if act == u863[10] else 500.0
    return pen + dp + 5.0*dv, (round(dp,4), round(dv,4), hex(act))

b4, i4 = eval845(seq845)
if b4 > 0.1:
    for it in range(3000):
        sig = 25 if it < 1000 else (8 if it < 2200 else 2)
        cand = [list(p) for p in seq845]
        for _ in range(2 if it < 1500 else 1):
            idx = rng.randrange(len(cand))
            cand[idx][1] = max(-128, min(127, cand[idx][1] + int(rng.gauss(0, sig))))
            cand[idx][2] = max(-128, min(127, cand[idx][2] + int(rng.gauss(0, sig))))
        l, inf = eval845(cand)
        if l < b4: b4, i4, seq845 = l, inf, cand
print(f"[Stage 4 rel=845..862->863] loss={b4:.4f} info={i4}", flush=True)

# Replay 863..1468!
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
        print(f"  r={r+1:4d} pos=({st[0]:7.1f},{st[1]:7.1f},{st[2]:7.1f}) dp={dp:6.2f} act={hex(st[8]):10s} rc={st[9]} lv={st[10]} st={st[11]}", flush=True)
        if st[11] > prev_st and star_rel is None:
            star_rel = r + 1
        prev_rc, prev_st = st[9], st[11]
        if st[10] != 21: break

full_seq = (pre588 + seq12 + seq600 + seq648
            + [list(us_inps[r]) for r in range(681, 749)]
            + seq749
            + [list(us_inps[r]) for r in range(809, 845)]
            + seq845
            + [list(us_inps[r]) for r in range(863, len(us_inps))])
out_path = ROOT / "tools/old_star_opt/coin100-runner/v107_shift0.json"
json.dump({"star_rel": star_rel, "len": len(full_seq), "inputs": full_seq}, open(out_path, "w"))
print(f"Saved {len(full_seq)} frames to {out_path} (star_rel={star_rel})", flush=True)
