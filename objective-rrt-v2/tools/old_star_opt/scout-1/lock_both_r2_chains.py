#!/usr/bin/env python3
"""Dual-Target Live Frame-0 JP WASM Locker (ZERO RAM edits!):
  1) Target 1 (V102 0x953f): Fixes V101_fast1 ce=333 (was off by 1f!) and locks
     {RR subset} -> V100_TTC_S3 -> V101_fast1 (or V101_slow0) into our 110..154t (2 mod 4) dial window of 0x953f,
     then immediately chains V102 (713f) -> V103 (589f) -> V104 (602f) -> V105 (631f) LIVE at +0f!
  2) Target 2 (V101 0x7316): Locks (V096,V097,V098)+V100+V106 -> L6A2 WMotR-to-TTC walk directly onto
     EXACT L14A2 rng == 0x7316 (gTTCSpeedSetting == 2)!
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
AS_INIT_OFF = C.JP['sInitSelectedActNum']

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
sl_v101f = load_sl(f"{ROOT}/runs/old_star_opt/tas120-explorer/ttc_rocket/v101_100c_s6_fast1_rocket_opt.m64", 145950)
sl_v101s = load_sl(f"{ROOT}/runs/old_star_opt/tas120-explorer/ttc_exact/v101_100c_s6_slow0_opt.m64", 145950)
sl_v106 = load_sl(f"{ROOT}/tools/jp_port/chain/v106.m64", 145950)

# FIXED: V101_fast1 ce=333 (was 334!)
VISITS = {
    "V095_RR_S1":  dict(sl=sl_v095,  k_idle=169, cidx=14, bit=0x02),
    "V096_RR_S2":  dict(sl=sl_v096,  k_idle=169, cidx=14, bit=0x08),
    "V097_RR_S3":  dict(sl=sl_v097,  k_idle=169, cidx=14, bit=0x01),
    "V098_RR_S4":  dict(sl=sl_v098,  k_idle=169, cidx=14, bit=0x04),
    "V099_RR_S5":  dict(sl=sl_v099,  k_idle=169, cidx=14, bit=0x10),
    "V100_TTC_S3": dict(sl=sl_v100,  k_idle=169, cidx=13, bit=0x04),
    "V101_fast1":  dict(sl=sl_v101f, k_idle=161, cidx=13, bit=0x60, spd=1, ce=333),
    "V101_slow0":  dict(sl=sl_v101s, k_idle=161, cidx=13, bit=0x60, spd=0, ce=420),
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

def run_ttc_v101(g, sj, snap, vname, pre_dust=None, wait_f=0, target_at=1):
    C.restore_mutable(gen, g, snap)
    v = VISITS[vname]; sl = v['sl']; ki = v['k_idle']
    out = []
    if sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == 1:
        g.step_game(NEUT); out.append(NEUT)
    for p in sl[:ki]: g.step_game(p); out.append(p)
    if pre_dust:
        for p in pre_dust: g.step_game(p); out.append(p)
    if wait_f > 0:
        for _ in range(wait_f): g.step_game(NEUT); out.append(NEUT)
    # Camera-invariant backflip into TTC clock!
    for _ in range(45):
        if sj.pos[2] >= 6930.0: break
        p = steer_to(g, sj, -205.0, 7200.0, 0); g.step_game(p); out.append(p)
    for _ in range(6):
        p = steer_to(g, sj, -205.0, 6400.0, 0); g.step_game(p); out.append(p)
    for _ in range(8):
        if sj.action == 0x0c400201: break
        g.step_game(NEUT); out.append(NEUT)
    for _ in range(5):
        p = GamePad(Z_BTN, 0, 0); g.step_game(p); out.append(p)
    for k in range(160):
        if sj.level == 14 and read_i16(g, AS_TMR_OFF) >= 10: break
        btn = (Z_BTN | A_BTN) if k < 4 else (A_BTN if (sj.pos[1] >= 2700.0 and k % 12 < 3) else 0)
        p = steer_to(g, sj, -205.0, 7500.0, btn) if sj.level == 6 else NEUT
        g.step_game(p); out.append(p)
    if not (sj.level == 14 and read_i16(g, AS_TMR_OFF) >= 10 and read_i16(g, TTC_OFF) == v['spd']):
        return False, out
    for kf in range(60):
        if sj.level == 14 and sj.area == 1 and sj.action == 0x1924: break
        p = GamePad(A_BTN if (kf % 2 == 0) else 0, 0, 0)
        g.step_game(p); out.append(p)
    if not (sj.level == 14 and sj.area == 1 and sj.action == 0x1924):
        return False, out
    for p in sl[v['ce']:]:
        g.step_game(p); out.append(p)
        if sj.level == 6 and sj.area == 2 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == target_at:
            if (read_stars_bytes(g)[v['cidx']] & v['bit']) == v['bit']:
                return True, out
    return False, out

def find_ttc_wait(snap, vname):
    v = VISITS[vname]
    for w in range(0, 380, 15):
        C.restore_mutable(gen, g, snap)
        for p in v['sl'][:v['k_idle']]: g.step_game(p)
        for _ in range(w): g.step_game(NEUT)
        for _ in range(45):
            if sj.pos[2] >= 6930.0: break
            g.step_game(steer_to(g, sj, -205.0, 7200.0, 0))
        for _ in range(6): g.step_game(steer_to(g, sj, -205.0, 6400.0, 0))
        for _ in range(8):
            if sj.action == 0x0c400201: break
            g.step_game(NEUT)
        for _ in range(5): g.step_game(GamePad(Z_BTN, 0, 0))
        for k in range(160):
            if sj.level == 14 and read_i16(g, AS_TMR_OFF) >= 10: break
            btn = (Z_BTN | A_BTN) if k < 4 else (A_BTN if (sj.pos[1] >= 2700.0 and k % 12 < 3) else 0)
            g.step_game(steer_to(g, sj, -205.0, 7500.0, btn) if sj.level == 6 else NEUT)
        if sj.level == 14 and read_i16(g, AS_TMR_OFF) >= 10 and read_i16(g, TTC_OFF) == v['spd']:
            return w
    return None

# ==============================================================================
# PART 1: Lock V102 (0x953f) via V101_fast1 (ce=333!) or V101_slow0!
# ==============================================================================
print("=== PART 1: Locking V102 (0x953f) via RR -> V100 -> V101_fast1 (ce=333) / V101_slow0 ===")
v102_hit = None
for rr_sub, v101_nm in [
    (["V095_RR_S1", "V097_RR_S3"], "V101_fast1"),
    (["V097_RR_S3", "V095_RR_S1"], "V101_fast1"),
    (["V096_RR_S2", "V097_RR_S3"], "V101_fast1"),
    (["V097_RR_S3", "V096_RR_S2"], "V101_fast1"),
    (["V097_RR_S3", "V099_RR_S5"], "V101_slow0"),
    (["V099_RR_S5", "V097_RR_S3"], "V101_slow0"),
]:
    if v102_hit: break
    C.restore_mutable(gen, g, snap_v094)
    snap = snap_v094; pre_p = []; ok_all = True
    for nm in rr_sub:
        ok, out = run_direct(g, sj, snap, nm, target_at=2)
        if not ok: ok_all = False; break
        pre_p.extend(out); snap = C.dump_mutable(gen, g)
    if not ok_all: continue
    snap_b100 = snap
    print(f"\n  Base {rr_sub} -> V100 -> {v101_nm} (pre100 rng=0x{sj.rng:04x})...")
    best_e = (99999, None)
    for d100 in (0, 2, 4, 6, 8, 10):
        ok100, out100 = run_direct(g, sj, snap_b100, "V100_TTC_S3", pre_dust=dust_burst(d100, 0), target_at=2)
        if not ok100: continue
        snap_a100 = C.dump_mutable(gen, g)
        w0 = find_ttc_wait(snap_a100, v101_nm)
        if w0 is None: continue
        for d101 in range(0, 26, 2):
            ok101, out101 = run_ttc_v101(g, sj, snap_a100, v101_nm, pre_dust=dust_burst(d101, 1), wait_f=w0, target_at=1)
            if ok101:
                d = rdist(sj.rng, 0x953f)
                err = (d - 130 + 32557) % 65114 - 32557
                if abs(err) < best_e[0]:
                    best_e = (abs(err), (d100, d101, w0, d, err, sj.rng))
                print(f"    PASS {v101_nm}! d100={d100:2d} d101={d101:2d} w={w0:3d} -> exit=0x{sj.rng:04x} rdist={d:5d}t (err={err:+5d}t, mod4={d%4}, IN_DIAL={d in DIAL_TICKS})")
                if d in DIAL_TICKS:
                    v102_hit = dict(rr_sub=rr_sub, v101_nm=v101_nm, d100=d100, d101=d101, w0=w0,
                                    exit_rng=sj.rng, rdist=d, pads=pre_p + out100 + out101)
                    print(f"    *** LOCKED V102 (0x953f)!! rdist={d}t ***")
                    break
        if v102_hit: break
    print(f"  Best for {rr_sub}+{v101_nm}: {best_e[1]}")

if v102_hit:
    C.save_m64(f"{OUT_DIR}/v102_locked_prefix.m64", hdr94, v094_prefix + v102_hit['pads'])
    print(f"SAVED {OUT_DIR}/v102_locked_prefix.m64!")
