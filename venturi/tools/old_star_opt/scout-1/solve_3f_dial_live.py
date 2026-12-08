#!/usr/bin/env python3
"""Direct-Slice Live JP WASM 3F Entry Dial Solver (ZERO RAM edits, anchored on V094 92★)!
Uses exact verbatim direct slices (with optional pre_dust at k_idle) to lock:
  Target 1: V102 (0x953f) -> chains V102(713f)->V103(589f)->V104(602f)->V105(631f) at +0f!
  Target 2: V101 (0x7316) -> locks V101(0x7316) ready for @tas120-explorer's 5-visit train!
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
DIAL_TICKS = set(int(k) for k in pkg['l6a2_micro_dial_le15f']['entries'].keys())
gen = SM64GameGenerator.from_file(C.JP_ROM)

# 1. Boot V094 cleanly (144,414f, 92★, L6A2 act=0x192b at=2 rng=0x0680)
hdr94, v094_pads = C.load_m64(f'{ROOT}/runs/old_star_opt/coin100-runner/v094_0x88bd_polished.m64')
g = gen.create_game(); sj = C.FastState(g, C.JP)
cut_v094 = len(v094_pads)
for i, p in enumerate(v094_pads):
    g.step_game(p)
    if i > 143500 and sj.level == 6 and sj.area == 2 and sj.stars >= 92 and sj.action == 0x192b and sj.action_timer >= 2:
        cut_v094 = i + 1; break
snap_v094 = C.dump_mutable(gen, g)
print(f"Booted V094 ({cut_v094}f, st={sj.stars}, L{sj.level}A{sj.area}, act=0x{sj.action:x}, at={sj.action_timer}, rng=0x{sj.rng:04x})")

# 2. Load raw visit slices directly!
def load_sl(path, start):
    _, ps = C.load_m64(path)
    return list(ps[start:])

sl_v096 = load_sl(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64", 142786)
sl_v097 = load_sl(f"{ROOT}/tools/jp_port/chain/v097.m64", 142786)
sl_v098 = load_sl(f"{ROOT}/tools/jp_port/chain/v098.m64", 143647)
sl_v099 = load_sl(f"{ROOT}/tools/jp_port/chain/v099.m64", 144639)
# V095 starts at L15A2 Act 1 (ce=43); prepend V097[:316] (exact L6A2 RR exit -> L15A1 Act 1 entry!)
sl_v095_raw = load_sl(f"{ROOT}/tools/jp_port/chain/v095.m64", 142001)
sl_v095 = sl_v097[:316] + sl_v095_raw[43:]
sl_v100 = load_sl(f"{ROOT}/tools/jp_port/chain/v100.m64", 145317)
sl_v101f = load_sl(f"{ROOT}/runs/old_star_opt/tas120-explorer/ttc_rocket/v101_100c_s6_fast1_rocket_opt.m64", 145950)
sl_v106 = load_sl(f"{ROOT}/tools/jp_port/chain/v106.m64", 145950)

# Course bit masks: course_idx (0-based in gSaveBuffer+0x0C) & bit!
VISITS = {
    "V095_RR_S1":  dict(sl=sl_v095,  k_idle=169, cidx=14, bit=0x02, is_ttc=False, spd=None, start="RR",  end="RR"),
    "V096_RR_S2":  dict(sl=sl_v096,  k_idle=169, cidx=14, bit=0x08, is_ttc=False, spd=None, start="RR",  end="RR"),
    "V097_RR_S3":  dict(sl=sl_v097,  k_idle=169, cidx=14, bit=0x01, is_ttc=False, spd=None, start="RR",  end="RR"),
    "V098_RR_S4":  dict(sl=sl_v098,  k_idle=169, cidx=14, bit=0x04, is_ttc=False, spd=None, start="RR",  end="RR"),
    "V099_RR_S5":  dict(sl=sl_v099,  k_idle=169, cidx=14, bit=0x10, is_ttc=False, spd=None, start="RR",  end="RR"),
    "V100_TTC_S3": dict(sl=sl_v100,  k_idle=169, cidx=13, bit=0x04, is_ttc=True,  spd=1,    start="RR",  end="TTC"),
    "V101_fast1":  dict(sl=sl_v101f, k_idle=161, cidx=13, bit=0x60, is_ttc=True,  spd=1,    start="TTC", end="TTC"),
    "V106_WMotR":  dict(sl=sl_v106,  k_idle=161, cidx=22, bit=0x01, is_ttc=False, spd=None, start="TTC", end="WMotR"),
}

def run_direct(g, sj, snap, vname, pre_pads=None, ttc_wait=0, target_at=2):
    """Run direct verbatim slice from L6A2 exit at=2 (or at=1 -> +1 neut), with optional pre_pads + ttc_wait at k_idle!"""
    C.restore_mutable(gen, g, snap)
    v = VISITS[vname]
    sl = v['sl']; ki = v['k_idle']
    out = []
    # Align at=1 -> at=2 if needed
    if sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == 1:
        g.step_game(NEUT); out.append(NEUT)
    # Wait: if V096_RR_S2 (scout-4 v096_opt.m64) is longer or exits at at=2, handle cleanly!
    m0 = read_stars_bytes(g)[v['cidx']]
    for p in sl[:ki]:
        g.step_game(p); out.append(p)
    if pre_pads:
        for p in pre_pads:
            g.step_game(p); out.append(p)
    if ttc_wait > 0:
        for _ in range(ttc_wait):
            g.step_game(NEUT); out.append(NEUT)
    for p in sl[ki:]:
        g.step_game(p); out.append(p)
        if sj.level == 6 and sj.area == 2 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == target_at:
            m1 = read_stars_bytes(g)[v['cidx']]
            if (m1 & v['bit']) == v['bit']:
                return True, out
    # Maybe sl ended 1-2 frames early/late? Check if already in L6A2 with star collected!
    for _ in range(6):
        m1 = read_stars_bytes(g)[v['cidx']]
        if sj.level == 6 and sj.area == 2 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == target_at and (m1 & v['bit']) == v['bit']:
            return True, out
        g.step_game(NEUT); out.append(NEUT)
    m1 = read_stars_bytes(g)[v['cidx']]
    return (sj.level == 6 and sj.area == 2 and (m1 & v['bit']) == v['bit']), out

def run_direct_auto(g, sj, snap, vname, pre_pads=None, target_at=2):
    v = VISITS[vname]
    if not v['is_ttc']:
        ok, out = run_direct(g, sj, snap, vname, pre_pads=pre_pads, ttc_wait=0, target_at=target_at)
        return ok, 0, out
    for w in range(0, 380, 15):
        ok, out = run_direct(g, sj, snap, vname, pre_pads=pre_pads, ttc_wait=w, target_at=target_at)
        if ok: return True, w, out
    return False, -1, []

# First smoke-check each individual visit from V094!
print("\n=== Smoke-checking RR visits directly from V094 ===")
for nm in ("V095_RR_S1", "V096_RR_S2", "V097_RR_S3", "V098_RR_S4", "V099_RR_S5", "V100_TTC_S3"):
    ok, w, out = run_direct_auto(g, sj, snap_v094, nm, target_at=2)
    print(f"  {nm:12s}: ok={ok} w={w:3d} dur={len(out):4d}f end=L{sj.level}A{sj.area} act=0x{sj.action:x} at={sj.action_timer} rng=0x{sj.rng:04x}")

def test_chain(order, target_rng, label):
    C.restore_mutable(gen, g, snap_v094)
    pads_all = []
    snaps = [snap_v094]
    ws = []
    for idx, vname in enumerate(order):
        tat = 1 if idx == len(order) - 1 else 2
        ok, w, out = run_direct_auto(g, sj, snaps[-1], vname, target_at=tat)
        if not ok:
            print(f"  [{label}] FAILED at {vname} in {order}")
            return None
        pads_all.extend(out); ws.append(w)
        snaps.append(C.dump_mutable(gen, g))
    d = rdist(sj.rng, target_rng)
    err = (d - 130 + 32557) % 65114 - 32557
    print(f"  [{label}] {order} (w={ws}) -> exit=0x{sj.rng:04x} rdist={d:5d}t (err≈{err:+5d}t, mod4={d%4}, in_dial={d in DIAL_TICKS}) dur={len(pads_all)}f")
    return dict(order=order, pads=pads_all, snaps=snaps, exit_rng=sj.rng, rdist=d, err=err, ws=ws)

print("\n=== Target 1: V102 (0x953f) Live 3F Orderings ===")
res102 = []
for ord_ in [
    ['V097_RR_S3', 'V098_RR_S4', 'V099_RR_S5', 'V100_TTC_S3', 'V101_fast1'],
    ['V098_RR_S4', 'V097_RR_S3', 'V099_RR_S5', 'V100_TTC_S3', 'V101_fast1'],
    ['V099_RR_S5', 'V097_RR_S3', 'V098_RR_S4', 'V100_TTC_S3', 'V101_fast1'],
    ['V097_RR_S3', 'V099_RR_S5', 'V098_RR_S4', 'V100_TTC_S3', 'V101_fast1'],
    ['V098_RR_S4', 'V099_RR_S5', 'V097_RR_S3', 'V100_TTC_S3', 'V101_fast1'],
    ['V099_RR_S5', 'V098_RR_S4', 'V097_RR_S3', 'V100_TTC_S3', 'V101_fast1'],
    ['V096_RR_S2', 'V097_RR_S3', 'V099_RR_S5', 'V100_TTC_S3', 'V101_fast1'],
    ['V095_RR_S1', 'V096_RR_S2', 'V097_RR_S3', 'V100_TTC_S3', 'V101_fast1'],
]:
    r = test_chain(ord_, 0x953f, "V102")
    if r: res102.append(r)

print("\n=== Target 2: V101 (0x7316) Live 3F Orderings ===")
res101 = []
for ord_ in [
    ['V095_RR_S1', 'V096_RR_S2', 'V097_RR_S3', 'V098_RR_S4', 'V100_TTC_S3'],
    ['V095_RR_S1', 'V096_RR_S2', 'V097_RR_S3', 'V099_RR_S5', 'V100_TTC_S3'],
    ['V096_RR_S2', 'V097_RR_S3', 'V098_RR_S4', 'V100_TTC_S3', 'V106_WMotR'],
    ['V095_RR_S1', 'V097_RR_S3', 'V098_RR_S4', 'V100_TTC_S3', 'V106_WMotR'],
    ['V095_RR_S1', 'V096_RR_S2', 'V097_RR_S3', 'V098_RR_S4', 'V099_RR_S5', 'V100_TTC_S3'],
]:
    r = test_chain(ord_, 0x7316, "V101")
    if r: res101.append(r)
