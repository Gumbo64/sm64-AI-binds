#!/usr/bin/env python3
"""Live JP WASM 3F Entry Dial Solver (anchored on v094_0x88bd_polished.m64, 92★, ZERO RAM edits!):
Uses exact verbatim L6A2 (act=0x192b at=2) -> RR / TTC / WMotR transitions + <=15f L6A2 dust dials to lock:
  Target 1: V102 (0x953f) -> chains V102(713f)->V103(589f)->V104(602f)->V105(631f) at +0f!
  Target 2: V101 (0x7316) -> locks V101(0x7316) for @tas120-explorer's 5-visit train!
"""
import sys, os, json, math, struct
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

# 1. Boot V000..V094 cleanly (exact cut from compile_3f_bits.py:423..436!)
hdr94, v094_pads = C.load_m64(f'{ROOT}/runs/old_star_opt/coin100-runner/v094_0x88bd_polished.m64')
g = gen.create_game(); sj = C.FastState(g, C.JP)
cut_v094 = len(v094_pads)
for i, p in enumerate(v094_pads):
    g.step_game(p)
    if i > 143500 and sj.level == 6 and sj.area == 2 and sj.stars >= 92 and sj.action == 0x192b and sj.action_timer >= 2:
        cut_v094 = i + 1; break
snap_v094 = C.dump_mutable(gen, g)
print(f"Booted V094 ({cut_v094}f, st={sj.stars}, L{sj.level}A{sj.area}, act=0x{sj.action:x}, at={sj.action_timer}, rng=0x{sj.rng:04x})")

# 2. Extract segments
specs = [
    ("V095_RR_S1",   f"{ROOT}/tools/jp_port/chain/v095.m64", 142001),
    ("V096_RR_S2",   f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64", 142786),
    ("V097_RR_S3",   f"{ROOT}/tools/jp_port/chain/v097.m64", 142786),
    ("V098_RR_S4",   f"{ROOT}/tools/jp_port/chain/v098.m64", 143647),
    ("V099_RR_S5",   f"{ROOT}/tools/jp_port/chain/v099.m64", 144639),
    ("V100_TTC_S3",  f"{ROOT}/tools/jp_port/chain/v100.m64", 145317),
    ("V101_fast1",   f"{ROOT}/runs/old_star_opt/tas120-explorer/ttc_rocket/v101_100c_s6_fast1_rocket_opt.m64", 145950),
    ("V106_WMotR",   f"{ROOT}/tools/jp_port/chain/v106.m64", 145950),
]
_, full106 = C.load_m64(f'{ROOT}/tools/jp_port/chain/v106.m64')
need_plens = sorted(set(p for _, _, p in specs))
snap_cache = {}
gc = gen.create_game()
for fi, p in enumerate(full106):
    if fi in need_plens: snap_cache[fi] = C.dump_mutable(gen, gc)
    gc.step_game(p)
if len(full106) in need_plens: snap_cache[len(full106)] = C.dump_mutable(gen, gc)

def split_seg(mp, plen):
    _, pads = C.load_m64(mp)
    sl = pads[plen:]
    C.restore_mutable(gen, gc, snap_cache[plen])
    sc = C.FastState(gc, C.JP)
    m0 = read_stars_bytes(gc)
    idle_idx = as_idx = ce_idx = target_lv = target_act = target_spd = None
    for i, p in enumerate(sl):
        if idle_idx is None and sc.level == 6 and sc.action == 0x0c400201:
            idle_idx = i
        if as_idx is None and sc.level != 6 and read_i16(gc, AS_TMR_OFF) >= 10:
            as_idx = i; target_lv = int(sc.level)
        if ce_idx is None and sc.level != 6 and sc.action == 0x1924:
            ce_idx = i; target_lv = int(sc.level)
            target_act = read_i16(gc, ACT_OFF)
            target_spd = read_i16(gc, TTC_OFF)
        gc.step_game(p)
    m1 = read_stars_bytes(gc)
    dmask = bytes(m1[k] & (~m0[k] & 0xFF) for k in range(len(m0)))
    return dict(sl=sl, idle_idx=idle_idx, as_idx=as_idx, ce_idx=ce_idx, target_lv=target_lv,
                target_act=target_act, target_spd=target_spd, dmask=dmask)

infos = {nm: split_seg(mp, pl) for nm, mp, pl in specs}
# Exact verbatim hub walks starting directly at L6A2 star-exit at=2!
rr_to_rr_full  = infos["V097_RR_S3"]["sl"][: infos["V097_RR_S3"]["as_idx"] + 2]
rr_to_ttc_full = infos["V100_TTC_S3"]["sl"][: infos["V100_TTC_S3"]["as_idx"] + 2]
ttc_to_ttc_full = infos["V101_fast1"]["sl"][: infos["V101_fast1"]["as_idx"] + 2]

def steer_to(g, sj, tx, tz, btn=0):
    yaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    return GamePad(btn, int(max(-127, min(127, round(-127.0 * math.sin(rel))))),
                        int(max(-127, min(127, round(127.0 * math.cos(rel))))))

def select_act_and_play(g, sj, info, target_at=2):
    out = []
    target_act = info['target_act']
    for _ in range(40):
        cur = read_i16(g, AS_INIT_OFF)
        if cur == target_act: break
        sx = 127 if cur < target_act else -127
        g.step_game(GamePad(0, sx, 0)); out.append(GamePad(0, sx, 0))
        g.step_game(NEUT); out.append(NEUT)
    for kf in range(90):
        if sj.level == info['target_lv'] and sj.area == 1 and sj.action == 0x1924: break
        p = GamePad(A_BTN if (kf % 2 == 0) else 0, 0, 0)
        g.step_game(p); out.append(p)
    if not (sj.level == info['target_lv'] and sj.area == 1 and sj.action == 0x1924):
        return False, out
    m0 = read_stars_bytes(g)
    for p in info['sl'][info['ce_idx']:]:
        g.step_game(p); out.append(p)
        if sj.level == 6 and sj.area == 2 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == target_at:
            m1 = read_stars_bytes(g)
            if all((m1[k] & info['dmask'][k]) == info['dmask'][k] for k in range(len(m0))):
                return True, out
    m1 = read_stars_bytes(g)
    ok = (sj.level == 6 and sj.area == 2 and all((m1[k] & info['dmask'][k]) == info['dmask'][k] for k in range(len(m0))))
    return ok, out

def run_visit(g, sj, snap, vname, pre_dust=None, ttc_wait=0, target_at=2):
    """Run one 3F visit starting from L6A2 star-exit landing (at=2 for RR/TTC, or at=1 for TTC).
    Optional pre_dust (list of GamePad) inserted right at ACT_IDLE (k_idle)!"""
    C.restore_mutable(gen, g, snap)
    info = infos[vname]
    out = []
    at_rr = (sj.pos[0] < -1500.0)
    at_ttc = (abs(sj.pos[0] + 205.0) < 350.0)
    tlv = info['target_lv']

    # Align at=1 -> at=2 (1 neutral frame) so verbatim hub walks match!
    if sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == 1:
        g.step_game(NEUT); out.append(NEUT)

    if tlv == 15 and at_rr:
        k_idle = 169
        for p in rr_to_rr_full[:k_idle]:
            g.step_game(p); out.append(p)
        if pre_dust:
            for p in pre_dust: g.step_game(p); out.append(p)
        for p in rr_to_rr_full[k_idle:]:
            g.step_game(p); out.append(p)
            if sj.level == 15 and read_i16(g, AS_TMR_OFF) >= 10: break
        for _ in range(25):
            if sj.level == 15 and read_i16(g, AS_TMR_OFF) >= 10: break
            g.step_game(NEUT); out.append(NEUT)
    elif tlv == 14 and at_rr:
        k_idle = 169
        for p in rr_to_ttc_full[:k_idle]:
            g.step_game(p); out.append(p)
        if pre_dust:
            for p in pre_dust: g.step_game(p); out.append(p)
        if ttc_wait > 0:
            for _ in range(ttc_wait): g.step_game(NEUT); out.append(NEUT)
        for p in rr_to_ttc_full[k_idle:]:
            g.step_game(p); out.append(p)
            if sj.level == 14 and read_i16(g, AS_TMR_OFF) >= 10: break
        for _ in range(25):
            if sj.level == 14 and read_i16(g, AS_TMR_OFF) >= 10: break
            g.step_game(NEUT); out.append(NEUT)
    elif tlv == 14 and at_ttc:
        k_idle = 161
        for p in ttc_to_ttc_full[:k_idle]:
            g.step_game(p); out.append(p)
        if pre_dust:
            for p in pre_dust: g.step_game(p); out.append(p)
        if ttc_wait > 0:
            for _ in range(ttc_wait): g.step_game(NEUT); out.append(NEUT)
        # Universal camera-invariant backflip into TTC clock!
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
    elif tlv == 31 and at_ttc:
        m0 = read_stars_bytes(g)
        sl_w = infos["V106_WMotR"]["sl"]
        k_idle = 161
        for p in sl_w[:k_idle]: g.step_game(p); out.append(p)
        if pre_dust:
            for p in pre_dust: g.step_game(p); out.append(p)
        for p in sl_w[k_idle:]:
            g.step_game(p); out.append(p)
            if sj.level == 6 and sj.area == 2 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == target_at:
                m1 = read_stars_bytes(g)
                if all((m1[k] & info['dmask'][k]) == info['dmask'][k] for k in range(len(m0))):
                    return True, out
        return False, out
    else:
        return False, out

    if not (sj.level == tlv and read_i16(g, AS_TMR_OFF) >= 10):
        return False, out
    if tlv == 14 and read_i16(g, TTC_OFF) != info['target_spd']:
        return False, out
    ok, tail = select_act_and_play(g, sj, info, target_at=target_at)
    out.extend(tail)
    return ok, out

def run_visit_auto(g, sj, snap, vname, pre_dust=None, target_at=2):
    info = infos[vname]
    waits = [0] if info['target_lv'] != 14 else list(range(0, 380, 15))
    for w in waits:
        ok, out = run_visit(g, sj, snap, vname, pre_dust=pre_dust, ttc_wait=w, target_at=target_at)
        if ok: return True, w, out
    return False, -1, []

def test_chain(order, target_rng, label):
    C.restore_mutable(gen, g, snap_v094)
    pads_all = []
    snaps = [snap_v094]
    for idx, vname in enumerate(order):
        tat = 1 if idx == len(order) - 1 else 2
        ok, w, out = run_visit_auto(g, sj, snaps[-1], vname, target_at=tat)
        if not ok:
            print(f"  [{label}] FAILED at {vname} in {order}")
            return None
        pads_all.extend(out)
        snaps.append(C.dump_mutable(gen, g))
    d = rdist(sj.rng, target_rng)
    err = (d - 130 + 32557) % 65114 - 32557
    print(f"  [{label}] {order} -> exit=0x{sj.rng:04x} (at={sj.action_timer} pos=({sj.pos[0]:.0f},{sj.pos[2]:.0f})) rdist={d:5d}t (err≈{err:+5d}t, in_dial={d in DIAL_TICKS}) dur={len(pads_all)}f")
    return dict(order=order, pads=pads_all, snaps=snaps, exit_rng=sj.rng, rdist=d, err=err)

print("\n=== Target 1: V102 (0x953f) Live 3F Orderings ===")
for ord_ in [
    ['V097_RR_S3', 'V098_RR_S4', 'V099_RR_S5', 'V100_TTC_S3', 'V101_fast1'],
    ['V098_RR_S4', 'V097_RR_S3', 'V099_RR_S5', 'V100_TTC_S3', 'V101_fast1'],
    ['V099_RR_S5', 'V097_RR_S3', 'V098_RR_S4', 'V100_TTC_S3', 'V101_fast1'],
    ['V097_RR_S3', 'V099_RR_S5', 'V098_RR_S4', 'V100_TTC_S3', 'V101_fast1'],
    ['V096_RR_S2', 'V097_RR_S3', 'V099_RR_S5', 'V100_TTC_S3', 'V101_fast1'],
    ['V095_RR_S1', 'V096_RR_S2', 'V097_RR_S3', 'V100_TTC_S3', 'V101_fast1'],
    ['V097_RR_S3', 'V098_RR_S4', 'V099_RR_S5', 'V101_fast1', 'V100_TTC_S3'],
    ['V095_RR_S1', 'V096_RR_S2', 'V097_RR_S3', 'V101_fast1'],
]:
    test_chain(ord_, 0x953f, "V102")

print("\n=== Target 2: V101 (0x7316) Live 3F Orderings ===")
for ord_ in [
    ['V095_RR_S1', 'V096_RR_S2', 'V097_RR_S3', 'V098_RR_S4', 'V100_TTC_S3'],
    ['V095_RR_S1', 'V096_RR_S2', 'V097_RR_S3', 'V099_RR_S5', 'V100_TTC_S3'],
    ['V096_RR_S2', 'V097_RR_S3', 'V098_RR_S4', 'V100_TTC_S3', 'V106_WMotR'],
    ['V095_RR_S1', 'V097_RR_S3', 'V098_RR_S4', 'V100_TTC_S3', 'V106_WMotR'],
]:
    test_chain(ord_, 0x7316, "V101")
