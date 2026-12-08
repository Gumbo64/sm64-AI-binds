#!/usr/bin/env python3
"""Nail BOTH exact Frame-0 JP WASM locks (ZERO RAM edits, anchored on V094 92★):
  1) V101 (0x7316, spd=2): Add +16t (4 dust frames) to ('V097','V098','V096')+V100+V106 -> WMotR->TTC
     -> saves runs/old_star_opt/scout-1/ttc_random2/v101_0x7316_locked_prefix.m64!
  2) V102 (0x953f, spd=2): Sweep d97 (0..14f before V097) + df before V101_slow0 on ('V099','V097')->V101_slow0
     (already hit rdist=268t!) until rdist in DIAL_TICKS (110..154t, 2 mod 4)
     -> immediately chains V102(713f)->V103(589f)->V104(602f)->V105(631f) (+0f exact!)
     -> saves runs/old_star_opt/scout-1/ttc_random2/v102_v105_r2_locked_mid.m64!
"""
import sys, os, json, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

ROOT = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
OUT_DIR = f'{ROOT}/runs/old_star_opt/scout-1/ttc_random2'
US_TAS = '/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64'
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

TTC_OFF = C.JP['gTTCSpeedSetting']
AS_TMR_OFF = C.JP['sActSelectorMenuTimer']

pkg = json.load(open(f'{OUT_DIR}/v102_v105_random2_package.json'))
DIAL_ENTRIES = pkg['l6a2_micro_dial_le15f']['entries']
DIAL_TICKS = set(int(k) for k in DIAL_ENTRIES.keys())
_, us_pads = C.load_m64(US_TAS)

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
sl_v100 = load_sl(f"{ROOT}/tools/jp_port/chain/v100.m64", 145317)
sl_v101s = load_sl(f"{ROOT}/runs/old_star_opt/tas120-explorer/ttc_exact/v101_100c_s6_slow0_opt.m64", 145950)
sl_v106 = load_sl(f"{ROOT}/tools/jp_port/chain/v106.m64", 145950)

VISITS = {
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
    C.restore_mutable(gen, g, snap)
    out = []
    for kf in range(210):
        if sj.action == 0x0c400201: break
        p = GamePad(A_BTN if (sj.action == 0x1327 and kf % 2 == 0) else 0, 0, 0)
        g.step_game(p); out.append(p)
    if pre_dust:
        for p in pre_dust: g.step_game(p); out.append(p)
        for _ in range(15):
            if sj.action == 0x0c400201: break
            g.step_game(NEUT); out.append(NEUT)
    for k in range(160):
        x, y, z = sj.pos
        if abs(x + 205.0) < 90.0 and z >= 6880.0 and y < 2300.0: break
        if abs(x) > 1400.0:
            tx, tz = (-205.0, 5886.0)
            btn = A_BTN if (1750.0 < abs(x) < 2200.0 and sj.action == 0x04000440) else 0
        else:
            tx, tz = (-205.0, 6950.0)
            btn = 0
        p = steer_to(g, sj, tx, tz, btn)
        g.step_game(p); out.append(p)
    for _ in range(20):
        if sj.action == 0x0c400201: break
        g.step_game(NEUT); out.append(NEUT)
    for _ in range(4):
        p = steer_to(g, sj, -205.0, 6300.0, 0); g.step_game(p); out.append(p)
    for _ in range(20):
        if sj.action == 0x0c400201: break
        g.step_game(NEUT); out.append(NEUT)
    return (sj.level == 6 and sj.area == 2 and sj.action == 0x0c400201 and abs(sj.pos[0]+205.0) < 200.0), out

def backflip_into_ttc(g, sj, snap_floor, wait_f=0, extra_north_f=0, want_spd=None):
    C.restore_mutable(gen, g, snap_floor)
    out = []
    # Extra walk north/south frames on floor for fine +4t tuning!
    if extra_north_f > 0:
        for p in dust_burst(extra_north_f, 1): g.step_game(p); out.append(p)
        for _ in range(15):
            if sj.action == 0x0c400201: break
            g.step_game(NEUT); out.append(NEUT)
        for _ in range(3):
            p = steer_to(g, sj, -205.0, 6300.0, 0); g.step_game(p); out.append(p)
        for _ in range(15):
            if sj.action == 0x0c400201: break
            g.step_game(NEUT); out.append(NEUT)
    for _ in range(wait_f): g.step_game(NEUT); out.append(NEUT)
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

# ==============================================================================
# LOCK #1: Exact Frame-0 V101 (L14A2 rng == 0x7316, spd == 2)!
# Base: ('V097_RR_S3', 'V098_RR_S4', 'V096_RR_S2') + V100_TTC_S3 + V106_WMotR -> rem=+16t (0 mod 4)!
# ==============================================================================
print("=== LOCK #1: Nailing EXACT V101 L14A2 rng == 0x7316 (spd == 2) ===")
v101_locked = None
for perm in [("V097_RR_S3", "V098_RR_S4", "V096_RR_S2"), ("V096_RR_S2", "V097_RR_S3", "V098_RR_S4")]:
    if v101_locked: break
    C.restore_mutable(gen, g, snap_v094)
    snap = snap_v094; pre_p = []
    for nm in list(perm) + ["V100_TTC_S3", "V106_WMotR"]:
        ok, out = run_direct(g, sj, snap, nm, target_at=2)
        assert ok; pre_p.extend(out); snap = C.dump_mutable(gen, g)
    snap_w = snap
    # Fine-tune pre_dust on WMotR alcove (0..18f, 1-frame granularity!) before walking to TTC!
    for n_f in range(0, 20):
        for axis in (0, 1, 2):
            ok_fl, out_fl = walk_alcove_to_ttc_floor(g, sj, snap_w, pre_dust=dust_burst(n_f, axis))
            if not ok_fl: continue
            snap_fl = C.dump_mutable(gen, g)
            ok_b, sp, out_b = backflip_into_ttc(g, sj, snap_fl, wait_f=0, want_spd=2)
            if ok_b:
                rem = (rdist(sj.rng, 0x7316) + 32557) % 65114 - 32557
                if abs(rem) <= 12:
                    print(f"  {perm} pre_f={n_f:2d} ax={axis}: L14A2=0x{sj.rng:04x} spd={sp} rem={rem:+3d}t")
                if sj.rng == 0x7316:
                    v101_locked = dict(perm=perm, n_f=n_f, axis=axis, pads=pre_p + out_fl + out_b)
                    print(f"  *** EXACT FRAME-0 LOCK #1: V101 L14A2 rng == 0x7316 (spd=2)!! perm={perm} pre_f={n_f} ax={axis} ***")
                    break
        if v101_locked: break

if v101_locked:
    p101 = f"{OUT_DIR}/v101_0x7316_locked_prefix.m64"
    C.save_m64(p101, hdr94, v094_prefix + v101_locked['pads'])
    print(f"SAVED {p101} (total={len(v094_prefix)+len(v101_locked['pads'])}f)!")

# ==============================================================================
# LOCK #2: Exact Frame-0 V102 (0x953f) -> V102->V103->V104->V105 (+0f exact!)
# Base: ('V099_RR_S5', 'V097_RR_S3') -> V101_slow0 (already hit rdist=268t!)
# Sweep d99 (0..12f) & d97 (0..14f) -> shifts V099+V097 exit across ALL 4 mod4 & ±150t!
# ==============================================================================
print("\n=== LOCK #2: Nailing V102 (0x953f) -> V102->V103->V104->V105 (+0f exact!) ===")
v102_locked = None
for d99 in (0, 2, 4, 6):
    if v102_locked: break
    ok99, out99 = run_direct(g, sj, snap_v094, "V099_RR_S5", pre_dust=dust_burst(d99, 0), target_at=2)
    if not ok99: continue
    snap99 = C.dump_mutable(gen, g)
    for d97 in (0, 2, 4, 6, 8, 10, 12):
        if v102_locked: break
        ok97, out97 = run_direct(g, sj, snap99, "V097_RR_S3", pre_dust=dust_burst(d97, 1), target_at=2)
        if not ok97: continue
        snap97 = C.dump_mutable(gen, g)
        # Check rdist before floor walk — we want ~16,750..17,050t so V101_slow0 (~16,636t) lands in 110..154t!
        ok_fl, out_fl = walk_alcove_to_ttc_floor(g, sj, snap97)
        if not ok_fl: continue
        snap_fl = C.dump_mutable(gen, g)
        r_fl = rdist(sj.rng, 0x953f)
        # Find SLOW=0 wait
        w0 = None
        for w in range(0, 380, 15):
            ok_b, sp, _ = backflip_into_ttc(g, sj, snap_fl, wait_f=w, want_spd=0)
            if ok_b: w0 = w; break
        if w0 is None: continue
        # Sweep extra_north_f in 0..34 (steps of 1f!) to catch passing V101_slow0 runs & hit DIAL_TICKS!
        for ef in range(0, 32):
            ok_b, sp, out_b = backflip_into_ttc(g, sj, snap_fl, wait_f=w0, extra_north_f=ef, want_spd=0)
            if not ok_b: continue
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
                print(f"  PASS V101_slow0! d99={d99} d97={d97:2d} ef={ef:2d} w={w0} -> exit=0x{sj.rng:04x} rdist_V102={d:4d}t (err={err:+4d}t, mod4={d%4}, IN_DIAL={d in DIAL_TICKS})")
                if d in DIAL_TICKS:
                    # IMMEDIATELY CHAIN V102 -> V103 -> V104 -> V105 LIVE AT +0f!!
                    dial = pkg['l6a2_micro_dial_le15f']
                    hub102 = [GamePad(*x) for x in (dial['prefix_pads_0_to_kctrl'] + dial['entries'][str(d)]['pads_from_ctrl'])]
                    tail_4 = (hub102 + list(us_pads[122044:122490]) +  # V102 (446f)
                              list(us_pads[122490:123079]) +           # V103 (589f)
                              list(us_pads[123079:123681]) +           # V104 (602f)
                              list(us_pads[123681:124312]))            # V105 (631f)
                    for p in tail_4: g.step_game(p)
                    ttc_m = read_stars_bytes(g)[13]
                    if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (ttc_m & 0x7b) == 0x7b and sj.rng == 0x2ce6:
                        print(f"  *** LIVE 4-VISIT +0f CHAIN LOCKED!! st={sj.stars} ttc=0x{ttc_m:02x} exit_rng=0x{sj.rng:04x} (dial={d}t, +{dial['entries'][str(d)]['extra_f']}f) ***")
                        v102_locked = dict(d99=d99, d97=d97, ef=ef, w0=w0, rdist=d,
                                           extra_f=dial['entries'][str(d)]['extra_f'],
                                           pads=out99 + out97 + out_fl + out_b + out_in + tail_4)
                        break

if v102_locked:
    p102 = f"{OUT_DIR}/v102_v105_r2_locked_mid.m64"
    C.save_m64(p102, hdr94, v094_prefix + v102_locked['pads'])
    print(f"SAVED {p102} (total={len(v094_prefix)+len(v102_locked['pads'])}f, dial={v102_locked['rdist']}t +{v102_locked['extra_f']}f)!")
