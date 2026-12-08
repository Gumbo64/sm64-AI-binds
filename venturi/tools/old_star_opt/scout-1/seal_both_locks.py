#!/usr/bin/env python3
"""Seal BOTH exact Frame-0 JP WASM locks (ZERO RAM edits, anchored on V094 92★):
  1) Lock #1: V101 L14A2 rng == 0x7316 (spd == 2) — already bracketed at +4t / -4t!
     Saves runs/old_star_opt/scout-1/ttc_random2/v101_0x7316_locked_prefix.m64.
  2) Lock #2: V102 (0x953f) -> V102(713f)->V103(589f)->V104(602f)->V105(631f) (+0f exact!)
     Sweeps circle-dust bursts on TTC floor before V101_slow0 from ('V099','V097') & ('V097','V099')
     (already hit rdist=268t!) until exit lands on any 2 mod 4 slot in 110..250t of 0x953f,
     chains V102->V103->V104->V105 LIVE at +0f, and saves v102_v105_r2_locked_mid.m64!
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

def steer_to(g, sj, tx, tz, btn=0, mag=127.0):
    yaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    return GamePad(btn, int(max(-127, min(127, round(-mag * math.sin(rel))))),
                        int(max(-127, min(127, round(mag * math.cos(rel))))))

def run_direct(g, sj, snap, vname, target_at=2):
    C.restore_mutable(gen, g, snap)
    v = VISITS[vname]; sl = v['sl']
    out = []
    if sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == 1:
        g.step_game(NEUT); out.append(NEUT)
    for p in sl:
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

def walk_alcove_to_ttc_floor(g, sj, snap, pre_pads=None):
    C.restore_mutable(gen, g, snap)
    out = []
    for kf in range(210):
        if sj.action == 0x0c400201: break
        p = GamePad(A_BTN if (sj.action == 0x1327 and kf % 2 == 0) else 0, 0, 0)
        g.step_game(p); out.append(p)
    if pre_pads:
        for p in pre_pads: g.step_game(p); out.append(p)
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

def spin_dust_and_backflip(g, sj, snap_floor, n_spin_f=0, wait_f=0, want_spd=None):
    """Do n_spin_f frames of tight circular walk on the TTC floor (generating ~+4t/f smoothly
    without leaving the floor!), return to (-205, 6900) facing -Z, wait wait_f, Backflip into TTC!"""
    C.restore_mutable(gen, g, snap_floor)
    out = []
    if n_spin_f > 0:
        for k in range(n_spin_f):
            ang = k * 0.55
            sx = int(round(127 * math.cos(ang)))
            sy = int(round(127 * math.sin(ang)))
            p = GamePad(0, sx, sy)
            g.step_game(p); out.append(p)
        # Re-center cleanly at (-205, 6900) facing -Z!
        for _ in range(50):
            if abs(sj.pos[0] + 205.0) < 70.0 and 6860.0 <= sj.pos[2] <= 6960.0: break
            p = steer_to(g, sj, -205.0, 6910.0, 0); g.step_game(p); out.append(p)
        for _ in range(20):
            if sj.action == 0x0c400201: break
            g.step_game(NEUT); out.append(NEUT)
        for _ in range(4):
            p = steer_to(g, sj, -205.0, 6300.0, 0); g.step_game(p); out.append(p)
        for _ in range(20):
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
# LOCK #1: Seal EXACT V101 L14A2 rng == 0x7316 (spd == 2)!
# ==============================================================================
print("=== SEALING LOCK #1: V101 L14A2 rng == 0x7316 (spd == 2) ===")
C.restore_mutable(gen, g, snap_v094)
snap = snap_v094; pre101 = []
for nm in ("V097_RR_S3", "V098_RR_S4", "V096_RR_S2", "V100_TTC_S3", "V106_WMotR"):
    ok, out = run_direct(g, sj, snap, nm, target_at=2)
    assert ok; pre101.extend(out); snap = C.dump_mutable(gen, g)
snap_w = snap
v101_locked = None
for n_f in range(1, 8):
    for sx, sy in [(127,0), (0,127), (-127,0), (0,-127), (70,0), (0,70), (50,50), (-50,50), (90,-40), (40,90)]:
        pp = [GamePad(0, sx, sy)] * n_f
        ok_fl, out_fl = walk_alcove_to_ttc_floor(g, sj, snap_w, pre_pads=pp)
        if not ok_fl: continue
        snap_fl = C.dump_mutable(gen, g)
        ok_b, sp, out_b = spin_dust_and_backflip(g, sj, snap_fl, n_spin_f=0, wait_f=0, want_spd=2)
        if ok_b and sj.rng == 0x7316:
            v101_locked = dict(n_f=n_f, stick=(sx,sy), pads=pre101 + out_fl + out_b)
            print(f"  *** LOCK #1 SEALED!! L14A2 rng == 0x7316 (spd=2)!! pre={n_f}f stick=({sx},{sy}) total={len(v094_prefix)+len(v101_locked['pads'])}f ***")
            break
    if v101_locked: break

if v101_locked:
    p101 = f"{OUT_DIR}/v101_0x7316_locked_prefix.m64"
    C.save_m64(p101, hdr94, v094_prefix + v101_locked['pads'])
    print(f"  SAVED {p101}!")

# ==============================================================================
# LOCK #2: Seal V102 (0x953f) -> V102->V103->V104->V105 (+0f exact!)
# ==============================================================================
print("\n=== SEALING LOCK #2: V102 (0x953f) -> V102->V103->V104->V105 (+0f exact!) ===")
v102_locked = None
for perm in [("V099_RR_S5", "V097_RR_S3"), ("V097_RR_S3", "V099_RR_S5")]:
    if v102_locked: break
    C.restore_mutable(gen, g, snap_v094)
    snap = snap_v094; pre_p = []
    for nm in perm:
        ok, out = run_direct(g, sj, snap, nm, target_at=2)
        assert ok; pre_p.extend(out); snap = C.dump_mutable(gen, g)
    ok_fl, out_fl = walk_alcove_to_ttc_floor(g, sj, snap)
    assert ok_fl
    snap_fl = C.dump_mutable(gen, g)
    # Sweep n_spin_f = 0..85 (each spin frame advances ~+4t -> spans 350+ ticks of distinct V101_slow0 seeds!)
    seen_rngs = set()
    for nsp in range(0, 86):
        # Find wait_f in 0..380 step 15 where spin_dust_and_backflip hits spd==0 (check cached w0 first!)
        ok_b, sp, out_b = spin_dust_and_backflip(g, sj, snap_fl, n_spin_f=nsp, wait_f=105, want_spd=0)
        if not ok_b:
            for w_alt in (0, 30, 60, 90, 120, 150, 180, 210, 240, 270, 300, 330):
                ok_b, sp, out_b = spin_dust_and_backflip(g, sj, snap_fl, n_spin_f=nsp, wait_f=w_alt, want_spd=0)
                if ok_b: break
        if not ok_b: continue
        if sj.rng in seen_rngs: continue
        seen_rngs.add(sj.rng)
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
            print(f"  PASS V101_slow0! {perm} nsp={nsp:2d} -> exit=0x{sj.rng:04x} rdist_V102={d:5d}t (err={err:+5d}t, mod4={d%4}, IN_DIAL={d in DIAL_TICKS})")
            if d in DIAL_TICKS:
                dial = pkg['l6a2_micro_dial_le15f']
                hub102 = [GamePad(*x) for x in (dial['prefix_pads_0_to_kctrl'] + dial['entries'][str(d)]['pads_from_ctrl'])]
                tail_4 = (hub102 + list(us_pads[122044:122490]) +
                          list(us_pads[122490:123079]) +
                          list(us_pads[123079:123681]) +
                          list(us_pads[123681:124312]))
                for p in tail_4: g.step_game(p)
                ttc_m = read_stars_bytes(g)[13]
                if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (ttc_m & 0x7b) == 0x7b and sj.rng == 0x2ce6:
                    print(f"  *** LOCK #2 SEALED!! LIVE 4-VISIT +0f CHAIN V102..V105!! st={sj.stars} ttc=0x{ttc_m:02x} exit_rng=0x{sj.rng:04x} (dial={d}t, +{dial['entries'][str(d)]['extra_f']}f) ***")
                    v102_locked = dict(perm=perm, nsp=nsp, rdist=d, extra_f=dial['entries'][str(d)]['extra_f'],
                                       pads=pre_p + out_fl + out_b + out_in + tail_4)
                    break

if v102_locked:
    p102 = f"{OUT_DIR}/v102_v105_r2_locked_mid.m64"
    C.save_m64(p102, hdr94, v094_prefix + v102_locked['pads'])
    print(f"  SAVED {p102} (total={len(v094_prefix)+len(v102_locked['pads'])}f)!")
