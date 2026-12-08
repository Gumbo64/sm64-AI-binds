#!/usr/bin/env python3
"""Surgical JP exact-reconvergence for V107 BitS:S1 (rel=524..1468 -> Bowser 3 L34A1 at +2f!)."""
import ctypes, json, math, pathlib, random, sys
ROOT = pathlib.Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

WASM_JP = "/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm"
d = json.load(open(ROOT / "tools/jp_port/repairs/107_BitS_sS1.json"))
us_inps = d["us_inputs"]
us_traj = {row[0] - d["entry_frame"]: row for row in d["us_trajectory"]}
state_bin = open(ROOT / "tools/jp_port/repairs/107_BitS_sS1.bin", "rb").read()

gen = SM64GameGenerator(open(WASM_JP, "rb").read())
g = gen.create_game()
ctypes.memmove(jc._base_ptr(g), state_bin, len(state_bin))

def read_m():
    base = jc._base_ptr(g)
    m = jc.JP["gMarioStates"]
    act = jc.read_u32(base, m + 0x0c)
    yaw = jc.read_i16(base, m + 0x2e)
    x = jc.read_f32(base, m + 0x3c)
    y = jc.read_f32(base, m + 0x40)
    z = jc.read_f32(base, m + 0x44)
    vx = jc.read_f32(base, m + 0x48)
    vy = jc.read_f32(base, m + 0x4c)
    vz = jc.read_f32(base, m + 0x50)
    fv = jc.read_f32(base, m + 0x54)
    rc = jc.read_i8(base, jc.JP["gRedCoinsCollected"])
    lv = jc.read_i16(base, jc.JP["gCurrLevelNum"])
    st = jc.read_i16(base, m + jc.MARIO_numStars)
    rng_v = jc.read_u16(base, jc.JP["gRandomSeed16"])
    return x, y, z, vx, vy, vz, fv, yaw, act, rc, lv, st, rng_v

def yaw_diff(a, b):
    dd = (a - b) & 0xFFFF
    return dd - 65536 if dd >= 32768 else dd

def dist3(x, y, z, u):
    return math.sqrt((x - u[3])**2 + (y - u[4])**2 + (z - u[5])**2)

# Build exact prefix rel=0..587 (proven JP-legal rel=540 wall-kick + ramp climb to x=7442.9!)
sx1, sy1 = int(round(127*math.cos(math.radians(120)))), int(round(127*math.sin(math.radians(120))))
sx2, sy2 = int(round(127*math.cos(math.radians(240)))), int(round(127*math.sin(math.radians(240))))
sx3, sy3 = int(round(127*math.cos(math.radians(350)))), int(round(127*math.sin(math.radians(350))))

jp_prefix = []
for i in range(524):
    jp_prefix.append(list(us_inps[i]))
jp_prefix.append([0x2000, -126, -23])  # rel=524
for rel in range(525, 535):
    btn, osx, osy = us_inps[rel]
    jp_prefix.append([btn, sx1, sy1] if rel < 533 else [btn, osx, osy])
jp_prefix.append(list(us_inps[535]))
for rel in range(536, 540):
    jp_prefix.append([us_inps[rel][0], sx2, sy2])
for rel in range(540, 549):
    jp_prefix.append(list(us_inps[rel]))
for rel in range(549, 563):
    btn, osx, osy = us_inps[rel]
    jp_prefix.append([btn, sx3, sy3] if rel < 551 else [btn, osx, osy])
jp_prefix.append([us_inps[563][0], -19, 41])
for rel in range(564, 588):
    jp_prefix.append(list(us_inps[rel]))

# Add proven seq588 (12 frames -> shift=+2f, lands at rel=598 with fv=48.0, dyaw=+3)
seq588 = [[0, -24, 103], [0, -79, 20], [0, -91, -21], [0, -128, 12], [0, -94, 54], [0, -128, -68],
          [0, -77, 22], [0, -120, 15], [0, 7, -128], [0, -127, -76], [0, -119, -69], [0, 20, -124]]
jp_prefix.extend(seq588)

for p in jp_prefix:
    g.step_game(GamePad(*p))
s598 = jc.dump_mutable(gen, g)

# Stage 1: RC#4 lock on us_rel=598..604 (7 frames) - match BOTH pos AND vel at rel=605!
rng = random.Random(2027)
seq598 = [list(us_inps[r]) for r in range(598, 605)]
u605 = us_traj[605]
def eval598(sq):
    jc.restore_mutable(gen, g, s598)
    for p in sq: g.step_game(GamePad(*p))
    x,y,z,vx,vy,vz,fv,yaw,act,rc,lv,st,rng_v = read_m()
    dp = dist3(x, y, z, u605)
    dv = math.sqrt((vx-u605[6])**2 + (vz-u605[8])**2)
    return (0.0 if rc == 4 else 1000.0) + dp + 5.0*dv, (rc, round(dp, 4), round(dv, 4))
b1, i1 = eval598(seq598)
for it in range(1500):
    sigma = 25 if it < 500 else (8 if it < 1100 else 2)
    cand = [list(p) for p in seq598]
    idx = rng.randrange(len(cand))
    cand[idx][1] = max(-128, min(127, cand[idx][1] + int(rng.gauss(0, sigma))))
    cand[idx][2] = max(-128, min(127, cand[idx][2] + int(rng.gauss(0, sigma))))
    loss, info = eval598(cand)
    if loss < b1: b1, i1, seq598 = loss, info, cand
print(f"[Stage 1 RC#4] loss={b1:.4f} info={i1}", flush=True)

jc.restore_mutable(gen, g, s598)
for p in seq598: g.step_game(GamePad(*p))
for rel in range(605, 645): g.step_game(GamePad(*us_inps[rel]))
s645 = jc.dump_mutable(gen, g)

# Stage 2: Lock rel=645..680 onto US rel=681 (<0.01u, dv<0.01), THEN refine directly for rel=749 (RC#5)!
u681 = us_traj[681]
u749 = us_traj[749]
seq645 = [list(us_inps[r]) for r in range(645, 681)]
def eval645_a(sq):
    jc.restore_mutable(gen, g, s645)
    for p in sq: g.step_game(GamePad(*p))
    x,y,z,vx,vy,vz,fv,yaw,act,rc,lv,st,rng_v = read_m()
    dp = dist3(x, y, z, u681)
    dv = math.sqrt((vx-u681[6])**2 + (vz-u681[8])**2)
    dy = abs(yaw_diff(yaw, u681[9]))
    pen = 0.0 if act == u681[10] else 500.0
    return pen + dp + 5.0*dv + 1.0*dy, (round(dp,4), round(dv,4), yaw_diff(yaw, u681[9]), hex(act), rc)

b2, i2 = eval645_a(seq645)
for it in range(5000):
    sigma = 25 if it < 1500 else (10 if it < 3200 else (3 if it < 4400 else 1))
    cand = [list(p) for p in seq645]
    for _ in range(2 if it < 2500 else 1):
        idx = rng.randrange(len(cand))
        cand[idx][1] = max(-128, min(127, cand[idx][1] + int(rng.gauss(0, sigma))))
        cand[idx][2] = max(-128, min(127, cand[idx][2] + int(rng.gauss(0, sigma))))
    loss, info = eval645_a(cand)
    if loss < b2: b2, i2, seq645 = loss, info, cand
print(f"[Stage 2 rel=681] loss={b2:.4f} info={i2}", flush=True)

# Advance from s645 through seq645 and check full replay rel=681..1468!
jc.restore_mutable(gen, g, s645)
for p in seq645: g.step_game(GamePad(*p))
s681 = jc.dump_mutable(gen, g)

def run_tail(start_snap, start_rel, shift=2):
    jc.restore_mutable(gen, g, start_snap)
    prev_rc = read_m()[9]
    st0 = read_m()[11]
    first_div = None
    for rel in range(start_rel, len(us_inps)):
        g.step_game(GamePad(*us_inps[rel]))
        x,y,z,vx,vy,vz,fv,yaw,act,rc,lv,st,rng_v = read_m()
        u = us_traj.get(rel+1)
        dist = dist3(x, y, z, u) if u else -1
        if rc > prev_rc:
            prev_rc = rc
            print(f"  [RC={rc} (us={u[12] if u else -1})] jp_rel={rel+1+shift} (us={rel+1}) pos=({x:.1f},{y:.1f},{z:.1f}) d={dist:.2f}u {act:#010x}", flush=True)
        if first_div is None and u and dist > 25:
            first_div = (rel+1, round(dist,2), (round(x,1),round(y,1),round(z,1)), hex(act), (u[3],u[4],u[5]), hex(u[10]))
            print(f"  [DIV >25u] us_rel={rel+1} d={dist:.2f}u JP=({x:.1f},{y:.1f},{z:.1f}) {act:#010x} | US=({u[3]:.1f},{u[4]:.1f},{u[5]:.1f}) {u[10]:#010x}", flush=True)
        if st > st0:
            print(f"  [STAR BitS:S1!!] jp_rel={rel+1+shift} (us={rel+1}) stars={st}", flush=True)
            st0 = st
        if lv == 34:
            print(f"  [BOWSER 3 L34A1!!] jp_rel={rel+1+shift} (us=1468, delta={rel+1+shift-1468:+d}f!!) stars={st} rc={rc} rng={rng_v:#06x}", flush=True)
            return True, prev_rc, first_div
    return False, prev_rc, first_div

print("\n--- Verbatim tail after Stage 2 ---", flush=True)
ok, max_rc, fdiv = run_tail(s681, 681)

# Stage 3B: Micro-lock us_rel=749..808 -> us_rel=809 to < 0.02u (exact 0x4000471 + dyaw=0 + dv<0.01)!
if not ok and fdiv and fdiv[0] >= 808:
    jc.restore_mutable(gen, g, s681)
    for rel in range(681, 749): g.step_game(GamePad(*us_inps[rel]))
    s749 = jc.dump_mutable(gen, g)
    u809 = us_traj[809]
    seq749 = [list(us_inps[r]) for r in range(749, 809)]
    def eval749(sq):
        jc.restore_mutable(gen, g, s749)
        for p in sq: g.step_game(GamePad(*p))
        x,y,z,vx,vy,vz,fv,yaw,act,rc,lv,st,rng_v = read_m()
        dp = dist3(x, y, z, u809)
        dv = math.sqrt((vx-u809[6])**2 + (vz-u809[8])**2)
        dy = abs(yaw_diff(yaw, u809[9])) / 10.0
        pen = 0.0 if act == u809[10] else 500.0
        return pen + dp + 8.0*dv + dy, (round(dp,5), round(dv,5), yaw_diff(yaw, u809[9]), hex(act))
    b3, i3 = eval749(seq749)
    for it in range(8000):
        sigma = 25 if it < 2000 else (10 if it < 4500 else (3 if it < 6500 else 1))
        cand = [list(p) for p in seq749]
        for _ in range(3 if it < 2500 else (2 if it < 5000 else 1)):
            idx = rng.randrange(len(cand))
            cand[idx][1] = max(-128, min(127, cand[idx][1] + int(rng.gauss(0, sigma))))
            cand[idx][2] = max(-128, min(127, cand[idx][2] + int(rng.gauss(0, sigma))))
        loss, info = eval749(cand)
        if loss < b3: b3, i3, seq749 = loss, info, cand
    print(f"\n[Stage 3B rel=749..808 -> rel=809 ULTRA lock!] loss={b3:.5f} info={i3}", flush=True)
    jc.restore_mutable(gen, g, s749)
    for p in seq749: g.step_game(GamePad(*p))
    s809 = jc.dump_mutable(gen, g)
    print("\n--- Verbatim tail after Stage 3B (rel=809..1468!) ---", flush=True)
    ok, max_rc, fdiv = run_tail(s809, 809, shift=2)
    # Save checkpoint inputs regardless so we can resume from s809 if needed!
    ckpt = {
        "jp_prefix": jp_prefix,
        "seq598": seq598,
        "seq645": seq645,
        "seq749": seq749,
        "ok": ok,
        "max_rc": max_rc,
        "fdiv": fdiv,
    }
    json.dump(ckpt, open(ROOT / "tools/old_star_opt/coin100-runner/v107_ckpt.json", "w"))
    if ok:
        full_visit = jp_prefix + seq598 + [list(us_inps[r]) for r in range(605, 645)] + seq645 + [list(us_inps[r]) for r in range(681, 749)] + seq749 + [list(us_inps[r]) for r in range(809, len(us_inps))]
        json.dump(full_visit, open(ROOT / "tools/old_star_opt/coin100-runner/v107_reconverge_inputs.json", "w"))
        print(f"SAVED {len(full_visit)} frames to v107_reconverge_inputs.json!!", flush=True)
elif ok:
    full_visit = jp_prefix + seq598 + [list(us_inps[r]) for r in range(605, 645)] + seq645 + [list(us_inps[r]) for r in range(681, len(us_inps))]
    json.dump(full_visit, open(ROOT / "tools/old_star_opt/coin100-runner/v107_reconverge_inputs.json", "w"))
    print(f"SAVED {len(full_visit)} frames to v107_reconverge_inputs.json!!", flush=True)
