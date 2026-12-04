#!/usr/bin/env python3
"""Universal Alcove->TTC Locker for BOTH #308 targets (ZERO RAM edits, anchored on V094 92★):
  Part A: Lock V101 (L14A2 rng == 0x7316, spd == 2) via (V096,V097,V098) + V100 + V106 -> WMotR-to-TTC!
  Part B: Lock V102 (L14A2 rng == 0x953f, spd == 2) via (V097,V099) -> RR-to-TTC -> V101_slow0 -> TTC micro-dial!
"""
import sys, os, json, math, struct, itertools
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

ROOT = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
OUT_DIR = f'{ROOT}/runs/old_star_opt/scout-1/ttc_random2'
A_BTN, B_BTN, Z_BTN = 0x8000, 0x4000, 0x2000
NEUT = GamePad(0, 0, 0)

def rng_step(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    return ((0x1FF4 if s1 == 0xAA55 else (s1 ^ 0x1FF4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)) & 0xFFFF

ridx = {}; c = 0
for i in range(65114): ridx[c] = i; c = rng_step(c)
def rdist(a, b): return (ridx[b] - ridx[a]) % 65114
def read_i16(g, addr): return struct.unpack('<h', g.read_memory(addr, 2))[0]
def read_stars_bytes(g): return bytes(g.read_memory(C.JP['gSaveBuffer'] + 0x0C, 25))

ACT_OFF = C.JP['gCurrActNum']
TTC_OFF = C.JP['gTTCSpeedSetting']
AS_TMR_OFF = C.JP['sActSelectorMenuTimer']

pkg = json.load(open(f'{OUT_DIR}/v102_v105_random2_package.json'))
DIAL_ENTRIES = pkg['l6a2_micro_dial_le15f']['entries']
DIAL_TICKS = set(int(k) for k in DIAL_ENTRIES.keys())
gen = SM64GameGenerator.from_file(C.JP_ROM)

hdr94, v094_pads = C.load_m64(f'{ROOT}/runs/old_star_opt/coin100-runner/v094_0x88bd_polished.m64')
g = gen.create_game(); sj = C.FastState(g, C.JP)
cut_v094 = len(v094_pads)
for i, p in enumerate(v094_pads):
    g.step_game(p)
    if i > 143500 and sj.level == 6 and sj.area == 2 and sj.stars >= 92 and sj.action == 0x192b and sj.action_timer >= 2:
        cut_v094 = i + 1; break
snap_v094 = C.dump_mutable(gen, g)
v094_prefix = list(v094_pads[:cut_v094])

def load_sl(path, start):
    _, ps = C.load_m64(path)
    return list(ps[start:])

sl_v096 = load_sl(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64", 142786)
sl_v097 = load_sl(f"{ROOT}/tools/jp_port/chain/v097.m64", 142786)
sl_v098 = load_sl(f"{ROOT}/tools/jp_port/chain/v098.m64", 143647)
sl_v099 = load_sl(f"{ROOT}/tools/jp_port/chain/v099.m64", 144639)
sl_v095 = sl_v097[:316] + load_sl(f"{ROOT}/tools/jp_port/chain/v095.m64", 142001)[43:]
sl_v100 = load_sl(f"{ROOT}/tools/jp_port/chain/v100.m64", 145317)
sl_v101s = load_sl(f"{ROOT}/runs/old_star_opt/tas120-explorer/ttc_exact/v101_100c_s6_slow0_opt.m64", 145950)
sl_v106 = load_sl(f"{ROOT}/tools/jp_port/chain/v106.m64", 145950)

VISITS = {
    "V095_RR_S1":  dict(sl=sl_v095,  k_idle=169, cidx=14, bit=0x02),
    "V096_RR_S2":  dict(sl=sl_v096,  k_idle=169, cidx=14, bit=0x08),
    "V097_RR_S3":  dict(sl=sl_v097,  k_idle=169, cidx=14, bit=0x01),
    "V098_RR_S4":  dict(sl=sl_v098,  k_idle=169, cidx=14, bit=0x04),
    "V099_RR_S5":  dict(sl=sl_v099,  k_idle=169, cidx=14, bit=0x10),
    "V100_TTC_S3": dict(sl=sl_v100,  k_idle=169, cidx=13, bit=0x04),
    "V106_WMotR":  dict(sl=sl_v106,  k_idle=161, cidx=22, bit=0x01),
}

def steer_to(g, sj, tx, tz, btn=0):
    yaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    return GamePad(btn, int(max(-127, min(127, round(-127.0 * math.sin(rel))))),
                        int(max(-127, min(127, round(127.0 * math.cos(rel))))))

def dust_burst(n_frames, axis=0):
    if n_frames <= 0: return []
    sx, sy = [(127, 0), (0, 127), (90, 90), (-90, 90)][axis % 4]
    h = n_frames // 2
    return [GamePad(0, sx, sy)] * h + [GamePad(0, -sx, -sy)] * (n_frames - h)

def run_direct(g, sj, snap, vname, pre_dust=None, target_at=2):
    C.restore_mutable(gen, g, snap)
    v = VISITS[vname]; sl = v['sl']; ki = v['k_idle']
    out = []
    if sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == 1:
        g.step_game(NEUT); out.append(NEUT)
    for p in sl[:ki]: g.step_game(p); out.append(p)
    if pre_dust:
        for p in pre_dust: g.step_game(p); out.append(p)
    for p in sl[ki:]:
        g.step_game(p); out.append(p)
        if sj.level == 6 and sj.area == 2 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == target_at:
            if (read_stars_bytes(g)[v['cidx']] & v['bit']) == v['bit']:
                return True, out
    for _ in range(6):
        if sj.level == 6 and sj.area == 2 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == target_at:
            if (read_stars_bytes(g)[v['cidx']] & v['bit']) == v['bit']:
                return True, out
        g.step_game(NEUT); out.append(NEUT)
    return False, out

def walk_alcove_to_ttc_floor(g, sj, snap, pre_dust=None):
    """Walk cleanly from EITHER WMotR (+3002,2816,5886) OR RR (-3412,2816,5886) exit to
    TTC floor (-205, 2253, 6900) in ACT_IDLE, ready for arbitrary clock-wait + backflip into TTC!"""
    C.restore_mutable(gen, g, snap)
    out = []
    # 1. Dismiss Save&Continue to ACT_IDLE
    for kf in range(210):
        if sj.action == 0x0c400201: break
        p = GamePad(A_BTN if (sj.action == 0x1327 and kf % 2 == 0) else 0, 0, 0)
        g.step_game(p); out.append(p)
    if pre_dust:
        for p in pre_dust: g.step_game(p); out.append(p)
    # 2. Exit alcove along z=5886 (jumping off ledge), then walk to (-205, 6900)
    for k in range(150):
        x, y, z = sj.pos
        if abs(x + 205.0) < 90.0 and z >= 6880.0 and y < 2300.0:
            break
        if abs(x) > 1400.0:
            tx, tz = (-205.0, 5886.0)
            btn = A_BTN if (1750.0 < abs(x) < 2200.0 and sj.action == 0x04000440) else 0
        else:
            tx, tz = (-205.0, 6950.0)
            btn = 0
        p = steer_to(g, sj, tx, tz, btn)
        g.step_game(p); out.append(p)
    # 3. Stop cleanly in ACT_IDLE facing -Z (away from clock)!
    for _ in range(20):
        if sj.action == 0x0c400201: break
        g.step_game(NEUT); out.append(NEUT)
    for _ in range(4):
        p = steer_to(g, sj, -205.0, 6300.0, 0); g.step_game(p); out.append(p)
    for _ in range(20):
        if sj.action == 0x0c400201: break
        g.step_game(NEUT); out.append(NEUT)
    return (sj.level == 6 and sj.area == 2 and sj.action == 0x0c400201 and abs(sj.pos[0]+205.0) < 200.0), out

def backflip_into_ttc(g, sj, snap_floor, wait_f=0, dust_f=0, want_spd=None):
    """From TTC floor ACT_IDLE (-205, 2253, 6900) facing -Z: optional wait_f + dust_f -> Backflip into TTC (L14A2)!"""
    C.restore_mutable(gen, g, snap_floor)
    out = []
    if dust_f > 0:
        for p in dust_burst(dust_f, 0): g.step_game(p); out.append(p)
        for _ in range(15):
            if sj.action == 0x0c400201: break
            g.step_game(NEUT); out.append(NEUT)
        for _ in range(3):
            p = steer_to(g, sj, -205.0, 6300.0, 0); g.step_game(p); out.append(p)
        for _ in range(15):
            if sj.action == 0x0c400201: break
            g.step_game(NEUT); out.append(NEUT)
    for _ in range(wait_f):
        g.step_game(NEUT); out.append(NEUT)
    # Crouch (Z) -> Backflip (Z+A) holding +Z into TTC clock!
    for _ in range(5):
        p = GamePad(Z_BTN, 0, 0); g.step_game(p); out.append(p)
    for k in range(140):
        if sj.level == 14 and sj.area == 2:
            spd = read_i16(g, TTC_OFF)
            if want_spd is None or spd == want_spd:
                return True, spd, out
            return False, spd, out
        btn = (Z_BTN | A_BTN) if k < 4 else (A_BTN if (sj.pos[1] >= 2700.0 and k % 12 < 3) else 0)
        p = steer_to(g, sj, -205.0, 7500.0, btn) if sj.level == 6 else NEUT
        g.step_game(p); out.append(p)
    return False, -1, out

# Quick smoke check of walk_alcove_to_ttc_floor + backflip_into_ttc from WMotR!
_, c106 = C.load_m64(f"{ROOT}/tools/jp_port/chain/v106.m64")
C.restore_mutable(gen, g, snap_v094)
# Build quick WMotR snap via V096+V097+V098+V100+V106!
print("=== Smoke-checking universal WMotR->TTC Backflip ===")
snap = snap_v094
for nm in ("V096_RR_S2", "V097_RR_S3", "V098_RR_S4", "V100_TTC_S3", "V106_WMotR"):
    ok, _ = run_direct(g, sj, snap, nm, target_at=2)
    assert ok; snap = C.dump_mutable(gen, g)
r_w0 = sj.rng
ok_f, out_f = walk_alcove_to_ttc_floor(g, sj, snap)
snap_f = C.dump_mutable(gen, g)
ok_b, spd_b, out_b = backflip_into_ttc(g, sj, snap_f, wait_f=0)
print(f"  WMotR->TTC smoke: floor={ok_f} ({len(out_f)}f) bf={ok_b} spd={spd_b} ({len(out_b)}f) ticks={rdist(r_w0, sj.rng)}t (mod4={rdist(r_w0, sj.rng)%4}) L14A2_rng=0x{sj.rng:04x}")

# ==============================================================================
# PART A: Lock V101 (0x7316, spd==2) via (V096,V097,V098) + V100 + V106 -> WMotR->TTC!
# ==============================================================================
print("\n=== PART A: Locking V101 (L14A2 rng == 0x7316, spd=2) ===")
v101_lock = None
best_101 = (99999, None)
for perm in itertools.permutations(["V096_RR_S2", "V097_RR_S3", "V098_RR_S4"]):
    if v101_lock: break
    C.restore_mutable(gen, g, snap_v094)
    snap = snap_v094; pads_p = []
    for nm in perm:
        ok, out = run_direct(g, sj, snap, nm, target_at=2)
        assert ok; pads_p.extend(out); snap = C.dump_mutable(gen, g)
    snap_b100 = snap
    for d100 in (0, 2, 4, 6, 8, 10, 12):
        ok100, out100 = run_direct(g, sj, snap_b100, "V100_TTC_S3", pre_dust=dust_burst(d100, 0), target_at=2)
        if not ok100: continue
        snap_a100 = C.dump_mutable(gen, g)
        for d106 in (0, 2, 4, 6, 8):
            ok106, out106 = run_direct(g, sj, snap_a100, "V106_WMotR", pre_dust=dust_burst(d106, 1), target_at=2)
            if not ok106: continue
            d_w = rdist(sj.rng, 0x7316)
            # WMotR->TTC walk uses ~240..360t (let's check wide window 220..500t!)
            if 200 <= d_w <= 650:
                snap_w = C.dump_mutable(gen, g)
                ok_fl, out_fl = walk_alcove_to_ttc_floor(g, sj, snap_w)
                if not ok_fl: continue
                snap_fl = C.dump_mutable(gen, g)
                ok_bf, spd0, out_bf = backflip_into_ttc(g, sj, snap_fl, wait_f=0)
                if not ok_bf: continue
                rem0 = (rdist(sj.rng, 0x7316) + 32557) % 65114 - 32557
                if abs(rem0) < best_101[0]:
                    best_101 = (abs(rem0), (perm, d100, d106, d_w, rem0, spd0, sj.rng))
                    print(f"  [V101-best] {perm} d100={d100} d106={d106} d_w={d_w}t -> L14A2=0x{sj.rng:04x} (rem={rem0:+4d}t, mod4={rem0%4}, spd={spd0})")
                # If rem0 >= 0 and rem0 % 4 == 0 and rem0 <= 120: exact dust_f dial!
                if 0 <= rem0 <= 160 and rem0 % 4 == 0:
                    for df in range(0, 45):
                        ok_d, spdd, out_d = backflip_into_ttc(g, sj, snap_fl, wait_f=0, dust_f=df, want_spd=2)
                        if ok_d and sj.rng == 0x7316:
                            v101_lock = dict(perm=perm, d100=d100, d106=d106, df=df, pads=pads_p+out100+out106+out_fl+out_d)
                            print(f"  *** EXACT FRAME-0 LOCK ON V101 L14A2 == 0x7316 (spd=2)!! {perm} d100={d100} d106={d106} df={df} ***")
                            break
            if v101_lock: break
        if v101_lock: break

if v101_lock:
    C.save_m64(f"{OUT_DIR}/v101_0x7316_locked_prefix.m64", hdr94, v094_prefix + v101_lock['pads'])
    print(f"SAVED {OUT_DIR}/v101_0x7316_locked_prefix.m64!")

# ==============================================================================
# PART B: Lock V102 (0x953f) via (V097,V099) -> RR->TTC floor -> wait SLOW=0 -> V101_slow0!
# ==============================================================================
print("\n=== PART B: Locking V102 (0x953f) via (V097,V099) -> RR->TTC -> V101_slow0 ===")
v102_lock = None
for perm in [("V097_RR_S3", "V099_RR_S5"), ("V099_RR_S5", "V097_RR_S3")]:
    if v102_lock: break
    C.restore_mutable(gen, g, snap_v094)
    snap = snap_v094; pre_p = []
    for nm in perm:
        ok, out = run_direct(g, sj, snap, nm, target_at=2)
        assert ok; pre_p.extend(out); snap = C.dump_mutable(gen, g)
    snap_rr = snap
    ok_fl, out_fl = walk_alcove_to_ttc_floor(g, sj, snap_rr)
    snap_fl = C.dump_mutable(gen, g)
    print(f"  Base {perm} -> floor={ok_fl} rng=0x{sj.rng:04x} (rdist to 0x953f = {rdist(sj.rng, 0x953f)}t)")
    if not ok_fl: continue
    # Find wait_f where backflip_into_ttc hits spd==0 (SLOW)!
    w0 = None
    for w in range(0, 380, 15):
        ok_b, sp, _ = backflip_into_ttc(g, sj, snap_fl, wait_f=w, want_spd=0)
        if ok_b: w0 = w; break
    print(f"    Found SLOW=0 wait_f={w0}")
    if w0 is None: continue
    # Sweep dust_f (0..40) on TTC floor -> enter V101_slow0 -> check passing runs & rdist to 0x953f!
    for df in range(0, 42):
        ok_b, sp, out_b = backflip_into_ttc(g, sj, snap_fl, wait_f=w0, dust_f=df, want_spd=0)
        if not ok_b: continue
        # Wait for Act Select timer >= 10, press A to enter L14A1!
        out_in = []
        for _ in range(25):
            if read_i16(g, AS_TMR_OFF) >= 10: break
            g.step_game(NEUT); out_in.append(NEUT)
        for kf in range(60):
            if sj.level == 14 and sj.area == 1 and sj.action == 0x1924: break
            p = GamePad(A_BTN if (kf % 2 == 0) else 0, 0, 0)
            g.step_game(p); out_in.append(p)
        if not (sj.level == 14 and sj.area == 1 and sj.action == 0x1924): continue
        ok_101 = False
        for p in sl_v101s[420:]:
            g.step_game(p); out_in.append(p)
            if sj.level == 6 and sj.area == 2 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == 1:
                if (read_stars_bytes(g)[13] & 0x60) == 0x60:
                    ok_101 = True; break
        if ok_101:
            d = rdist(sj.rng, 0x953f)
            err = (d - 130 + 32557) % 65114 - 32557
            print(f"    PASS V101_slow0! {perm} df={df:2d} w={w0} -> exit=0x{sj.rng:04x} rdist_V102={d:5d}t (err={err:+5d}t, mod4={d%4}, IN_DIAL={d in DIAL_TICKS})")
            if d in DIAL_TICKS:
                v102_lock = dict(perm=perm, df=df, w0=w0, rdist=d, pads=pre_p+out_fl+out_b+out_in)
                print(f"    *** LOCKED V102 (0x953f) IN DIAL WINDOW! rdist={d}t ***")
                break
if v102_lock:
    C.save_m64(f"{OUT_DIR}/v102_locked_prefix.m64", hdr94, v094_prefix + v102_lock['pads'])
    print(f"SAVED {OUT_DIR}/v102_locked_prefix.m64 (rdist={v102_lock['rdist']}t)!")
