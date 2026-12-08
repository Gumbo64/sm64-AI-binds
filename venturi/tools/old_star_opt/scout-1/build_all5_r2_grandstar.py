#!/usr/bin/env python3
"""Build & Independently Frame-0 Verify #330 Crown Jewel (ZERO RAM edits, JP 0x400 header):
  runs/old_star_opt/scout-1/ttc_random2/fast_3f_ALL5_TTC_r2_grandstar.m64

Combines BOTH #308/#329 breakthroughs + zero-sf-flip ordering (V095 before V097!) + -23f V101 low-arc S6 clone:
  - Prefix: v094_0x88bd_polished.m64 (144,414f, 92★, sf=0, RR=0x41, rng=0x0680)
  - V095_RR_S2 (sf=0!) -> V097_RR_S5 (sets sf:0->4!) -> V098_RR_S3 -> V100_TTC_S3 -> V106_WMotR
    (exits WMotR at rng=0x37e5, rdist_0x7316=582t, m4==2, sf=4!)
  - WMotR -> TTC (dust-dial to rem==4t -> 0-dust slow-walk + 4t backflip -> EXACT L14A2 rng=0x7316, spd=2!)
  - V101 TTC:100c+S6 (+23f vs US 7310M, -23f vs #313!) -> exits L6A2 rng=0xcc3a (rdist_0x953f=146t, m4==2!)
  - V102 (+0f, +6f micro-dial) -> V103 (+0f) -> V104 (+0f) -> V105 (+0f) (ALL 5 TTC RANDOM=2 AT +29f COMBINED!)
  - TTC -> RR climb -> V096_RR_S4 -> V099_RR_S6 (RR=0x7f 7/7, sf=4, ZERO pause+void sf flips!)
  - RR -> 70★Door -> BitS L21A1 -> V107_BitS (BitS=0x01) -> V108_Bowser3 GRAND STAR (0x1909)!
"""
import sys, os, json, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/runs/old_star_opt/scout-1/ttc_random2')
import jp_core as C
import apply_v102_v105_r2 as R2
from sm64_binds import SM64GameGenerator, GamePad

ROOT = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
OUT_DIR = f'{ROOT}/runs/old_star_opt/scout-1/ttc_random2'
A_BTN, B_BTN, Z_BTN = 0x8000, 0x4000, 0x2000
NEUT = GamePad(0, 0, 0)
POOL = C.JP['gObjectPool']
TTC_OFF = C.JP['gTTCSpeedSetting']
AS_TMR_OFF = C.JP['sActSelectorMenuTimer']
AS_INIT_OFF = C.JP['sInitSelectedActNum']
SF_OFF = C.JP['sSelectionFlags']

def read_i16(g, addr): return struct.unpack('<h', g.read_memory(addr, 2))[0]
def read_u16(g, addr): return struct.unpack('<H', g.read_memory(addr, 2))[0]
def read_stars_bytes(g): return bytes(g.read_memory(C.JP['gSaveBuffer'] + 0x0C, 25))
def fix_jp_header(path):
    raw = bytearray(open(path, 'rb').read())
    n_frames = (len(raw) - 0x400) // 4
    struct.pack_into('<I', raw, 0x0C, n_frames)
    struct.pack_into('<I', raw, 0x18, n_frames)
    struct.pack_into('<I', raw, 0xE4, 0x4EAA3D0E)
    struct.pack_into('<H', raw, 0xE8, 0x004A)
    open(path, 'wb').write(raw)

def rng_step(x):
    if x == 0x560A: x = 0
    s0 = (x & 0xFF) << 8; s0 ^= x
    x = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
    s0 = ((s0 & 0xFF) << 1) ^ x
    s1 = (s0 >> 1) ^ 0xFF80
    x = (s1 ^ 0x1FF4) if (s0 & 1) == 0 else (s1 ^ 0x8180)
    return x & 0xFFFF
IDX = {}; _v = 0
for _i in range(65114): IDX[_v] = _i; _v = rng_step(_v)
def rdist(a, b): return (IDX[b] - IDX[a]) % 65114

def steer_to(g, sj, tx, tz, btn=0, mag=127.0):
    yaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    return GamePad(btn, int(max(-127, min(127, round(-mag * math.sin(rel))))),
                        int(max(-127, min(127, round(mag * math.cos(rel))))))

def dismiss_idle(g, sj):
    out = []
    for kf in range(210):
        if sj.action == 0x0c400201: break
        p = GamePad(A_BTN if (sj.action == 0x1327 and kf % 2 == 0) else 0, 0, 0)
        g.step_game(p); out.append(p)
    return out

def load_sl(path, start):
    _, ps = C.load_m64(path)
    return list(ps[start:])

gen = SM64GameGenerator.from_file(C.JP_ROM)

# Load all read-only visit slices
hdr_ref, p101_ref = C.load_m64(f"{OUT_DIR}/v101_0x7316_live_verified.m64")
prefix94 = list(p101_ref[:144414])
pkg101 = json.load(open(f"{ROOT}/runs/old_star_opt/tas120-explorer/ttc_rocket/v101_random2_0x7316_package.json"))
v101_course_ref = [GamePad(*x) for x in pkg101["l14a2_to_l6a2_course_pads"]]

sl_v095_raw = load_sl(f"{ROOT}/tools/jp_port/chain/v095.m64", 142001)
sl_v096 = load_sl(f"{ROOT}/runs/old_star_opt/scout-4/v096_rr_s4_onpace.m64", 142786)
sl_v097 = load_sl(f"{ROOT}/tools/jp_port/chain/v097.m64", 142786)
sl_v098 = load_sl(f"{ROOT}/tools/jp_port/chain/v098.m64", 143647)
sl_v099 = load_sl(f"{ROOT}/tools/jp_port/chain/v099.m64", 144639)
sl_v100 = load_sl(f"{ROOT}/tools/jp_port/chain/v100.m64", 145317)
sl_v106 = load_sl(f"{ROOT}/tools/jp_port/chain/v106.m64", 145950)
sl_v107 = load_sl(f"{ROOT}/runs/old_star_opt/coin100-runner/v107_reconv.m64", 147446)

print("=== Building fast_3f_ALL5_TTC_r2_grandstar.m64 (ALL 5 TTC RANDOM=2 + ZERO sf flips!) ===")
g = gen.create_game(); sj = C.FastState(g, C.JP)
for p in prefix94: g.step_game(p)
compiled = list(prefix94)
print(f"  Prefix V094 ({len(compiled)}f): L{sj.level}A{sj.area} st={sj.stars} sf={read_u16(g, SF_OFF)} rr=0x{read_stars_bytes(g)[14]:02x} rng=0x{sj.rng:04x}")

# 1) V095_RR_S2 (sf=0 -> ZERO sf flips!)
out = []
for p in sl_v096[:316]:
    g.step_game(p); out.append(p)
    if sj.level == 15 and read_i16(g, AS_TMR_OFF) >= 10: break
cur_rr = g.read_memory(AS_INIT_OFF, 1)[0]
for _ in range(max(0, cur_rr - 1)):
    for _ in range(2): g.step_game(GamePad(0, -127, 0)); out.append(GamePad(0, -127, 0))
    for _ in range(2): g.step_game(NEUT); out.append(NEUT)
for kf in range(60):
    if sj.level == 15 and sj.area == 1 and sj.action == 0x1924: break
    p = GamePad(A_BTN, 0, 0) if kf == 2 else NEUT
    g.step_game(p); out.append(p)
for p in sl_v095_raw[43:]:
    g.step_game(p); out.append(p)
    if sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer == 2:
        if (read_stars_bytes(g)[14] & 0x02) == 0x02: break
assert sj.level == 6 and (read_stars_bytes(g)[14] & 0x02) == 0x02, "Failed V095!"
compiled.extend(out)
print(f"  [OK] V095_RR_S2  (dur={len(out):4d}f) -> cum={len(compiled)}f st={sj.stars} rr=0x{read_stars_bytes(g)[14]:02x} sf={read_u16(g, SF_OFF)} rng=0x{sj.rng:04x}")

# 2) V098_RR_S3, V097_RR_S5 (sets sf: 0 -> 4 naturally!), V100_TTC_S3, V106_WMotR -> rdist_0x7316=545t (1 mod 4 -> rem=4t after WMotR drop!)
for nm, sl, ci, bit in [
    ("V098_RR_S3", sl_v098, 14, 0x04),
    ("V097_RR_S5", sl_v097, 14, 0x01),
    ("V100_TTC_S3", sl_v100, 13, 0x04),
    ("V106_WMotR", sl_v106, 22, 0x01),
]:
    out = []
    for p in sl:
        g.step_game(p); out.append(p)
        if sj.level == 6 and sj.area == 2 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == 2:
            if (read_stars_bytes(g)[ci] & bit) == bit: break
    assert sj.level == 6 and (read_stars_bytes(g)[ci] & bit) == bit, f"Failed {nm}!"
    compiled.extend(out)
    print(f"  [OK] {nm:11s} (dur={len(out):4d}f) -> cum={len(compiled)}f st={sj.stars} sf={read_u16(g, SF_OFF)} rng=0x{sj.rng:04x}")

print(f"  At WMotR exit: rdist(0x{sj.rng:04x}, 0x7316) = {rdist(sj.rng, 0x7316)}t (m4={rdist(sj.rng, 0x7316)%4})")

# 3) WMotR -> TTC (walk to y=2253 floor -> dust-dial to rem==4t -> 0-dust slow-walk to (-205,6960) ->
#    wait w for spd==2 -> 4t Backflip directly into L14A2 EXACT rng=0x7316, spd=2!)
out = dismiss_idle(g, sj)
# Walk west off WMotR alcove onto y=2253 floor, then run near (-205, 6700) burning dust until rem == 4t!
for k in range(320):
    rem = rdist(sj.rng, 0x7316)
    if sj.pos[1] < 2300.0 and sj.pos[0] < 300.0 and rem <= 16:
        break
    if sj.pos[0] > 1400.0:
        btn = A_BTN if (1750.0 < sj.pos[0] < 2200.0 and sj.action == 0x04000440) else 0
        p = steer_to(g, sj, -205.0, 5886.0, btn, 127.0)
    elif sj.pos[0] > 100.0 or sj.pos[2] < 6400.0:
        p = steer_to(g, sj, -205.0, 6700.0, 0, 127.0)
    else:
        # Burn +4t/f dust in tight circle near (-205, 6650) until rem <= 16t!
        ang = (k * 0.45)
        p = steer_to(g, sj, -205.0 + 350.0 * math.cos(ang), 6650.0 + 250.0 * math.sin(ang), 0, 127.0)
    g.step_game(p); out.append(p)
# Stop cleanly (ACT_IDLE) and burn exact remaining 4t dust steps until rem == 4t!
for _ in range(25):
    if sj.action == 0x0c400201: break
    g.step_game(NEUT); out.append(NEUT)
while rdist(sj.rng, 0x7316) > 4 and rdist(sj.rng, 0x7316) < 1000:
    # Single full-speed run/skid burst to tick +4t!
    g.step_game(GamePad(0, 127, 0)); out.append(GamePad(0, 127, 0))
    if rdist(sj.rng, 0x7316) == 4: break
for _ in range(25):
    if sj.action == 0x0c400201: break
    g.step_game(NEUT); out.append(NEUT)
print(f"  Pre-slow-walk: pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) rng=0x{sj.rng:04x} rem={rdist(sj.rng, 0x7316)}t")
assert rdist(sj.rng, 0x7316) == 4, f"Expected rem=4t before 4t backflip, got {rdist(sj.rng, 0x7316)}t!"

# Slow-walk (mag=35 -> guaranteed 0t dust!) to (-205, 6960) -> stop -> slow-turn north (mag=20 -> 0t!) -> stop!
for _ in range(280):
    if abs(sj.pos[0] + 205.0) < 15.0 and sj.pos[2] >= 6960.0: break
    p = steer_to(g, sj, -205.0, 6975.0, 0, 35.0)
    g.step_game(p); out.append(p)
for _ in range(25):
    if sj.action == 0x0c400201: break
    g.step_game(NEUT); out.append(NEUT)
for _ in range(10):
    p = steer_to(g, sj, -205.0, 6000.0, 0, 20.0)
    g.step_game(p); out.append(p)
for _ in range(20):
    if sj.action == 0x0c400201: break
    g.step_game(NEUT); out.append(NEUT)
assert rdist(sj.rng, 0x7316) == 4, f"Slow-walk leaked RNG! rem={rdist(sj.rng, 0x7316)}t"

# Wait w neutral frames (0t!) so clock hand hits spd==2 -> 4t Backflip into EXACT L14A2 rng=0x7316, spd=2!
snap_bf = C.dump_mutable(gen, g)
ok_7316 = False
for w in range(0, 380, 10):
    C.restore_mutable(gen, g, snap_bf)
    t_bf = []
    for _ in range(w): g.step_game(NEUT); t_bf.append(NEUT)
    for _ in range(3): g.step_game(GamePad(Z_BTN, 0, 0)); t_bf.append(GamePad(Z_BTN, 0, 0))
    prev_a = False
    for k in range(160):
        if sj.level == 14 and sj.area == 2:
            spd = read_i16(g, TTC_OFF)
            if sj.rng == 0x7316 and spd == 2:
                ok_7316 = True; out.extend(t_bf); break
            break
        if k < 4: p = steer_to(g, sj, -205.0, 7500.0, Z_BTN | A_BTN, 127.0)
        elif sj.action == 0x01000883: p = steer_to(g, sj, -205.0, 7500.0, A_BTN if sj.vel[1] > 0 else 0, 127.0)
        elif sj.pos[1] >= 2690.0:
            if sj.action == 0x03000880:
                p = steer_to(g, sj, -205.0, 7500.0, A_BTN if sj.vel[1] > 0 else 0, 127.0)
            elif sj.action in (0x04000440, 0x0c400201) and sj.pos[2] > 7120.0 and not prev_a:
                p = steer_to(g, sj, -205.0, 7500.0, A_BTN, 35.0)
            else:
                p = steer_to(g, sj, -205.0, 7500.0, 0, 35.0)
        else: p = steer_to(g, sj, -205.0, 7500.0, 0, 35.0)
        prev_a = bool(p.button & A_BTN)
        g.step_game(p); t_bf.append(p)
    if ok_7316: break
assert ok_7316, f"Failed hitting L14A2 rng=0x7316 spd=2! last L{sj.level}A{sj.area} spd={read_i16(g, TTC_OFF)} rng=0x{sj.rng:04x}"
compiled.extend(out)
print(f"  [OK] WMotR->TTC  (w={w:3d}, dur={len(out):4d}f) -> cum={len(compiled)}f L{sj.level}A{sj.area} spd={read_i16(g, TTC_OFF)} rng=0x{sj.rng:04x} (EXACT 0x7316!)")

# 4) V101 TTC:100c+S6 (+23f vs US 7310M, -23f vs #313!) -> exits L6A2 rng=0xcc3a (rdist_0x953f=146t, m4==2!)
v101_start = len(compiled)
out = []
for p in v101_course_ref[:1126]:
    g.step_game(p); out.append(p)
for k in range(25):
    p = GamePad(A_BTN if k < 5 else 0, 60, 0)
    g.step_game(p); out.append(p)
    if struct.unpack('<I', g.read_memory(POOL + 91*0x260 + 0x20C, 4))[0] == 0x7f8a40:
        break
for _ in range(115):
    p = GamePad(0, 30, 90)
    g.step_game(p); out.append(p)
    if sj.action in (0x00000474, 0x0c400201, 0x04000440): break
# wp=0, jh=1, z_del=2, sj_p=(0,0) -> GP drops S6 & grabs 100c!
for p in [GamePad(A_BTN, 0, 0), NEUT, NEUT, GamePad(Z_BTN, 0, 0)]:
    g.step_game(p); out.append(p)
for _ in range(25):
    if sj.stars >= 98: break
    g.step_game(NEUT); out.append(NEUT)
assert sj.stars == 98, f"V101 missed 100c! st={sj.stars}"
c100_idx = len(out)
for kf in range(160):
    if sj.stars >= 99 or sj.action == 0x0c400201: break
    p = GamePad(A_BTN if (len(out) >= c100_idx + 85 and kf % 2 == 0) else 0, 0, 0)
    g.step_game(p); out.append(p)
s6_pos = struct.unpack('<fff', g.read_memory(POOL + 91*0x260 + 0xA0, 12))
for k2 in range(150):
    if sj.level == 6 and sj.area == 2 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == 1:
        break
    if sj.stars == 99:
        p = NEUT
    else:
        btn = A_BTN if k2 < 4 else (Z_BTN if k2 == 4 else 0)
        p = steer_to(g, sj, s6_pos[0], s6_pos[2], btn, 100.0)
    g.step_game(p); out.append(p)
assert sj.level == 6 and sj.stars == 99 and (read_stars_bytes(g)[13] & 0x64) == 0x64 and sj.rng == 0xcc3a, \
    f"V101 (+23f) mismatch! L{sj.level}A{sj.area} st={sj.stars} ttc=0x{read_stars_bytes(g)[13]:02x} rng=0x{sj.rng:04x}"
v101_fast_pads = list(out)
compiled.extend(out)
print(f"  [OK] V101_100c+S6 (dur={len(out):4d}f = +23f vs US, -23f vs #313!) -> cum={len(compiled)}f st={sj.stars} ttc=0x{read_stars_bytes(g)[13]:02x} rng=0x{sj.rng:04x} (rdist_V102={rdist(sj.rng,0x953f)}t!)")

# 5) V102 (+0f, micro-dial) -> V103 (+0f) -> V104 (+0f) -> V105 (+0f) -> TTC = 0x7f 7/7!!
v102_raw, extra_f, exp_exit = R2.dial_ttc_visit(sj.rng, "v102")
v102_dial_pads = [GamePad(*x) for x in v102_raw]
# Build full 4-visit chain pads from v102_v105_random2_package.json + chain/v103..v105?
# Wait: R2.dial_v102_r2 returns V102 pads (hub+course) ending at 0xf8fb -> then V103, V104, V105 verbatim from US/mid!
# Even cleaner: load the exact V103..V105 pads from our already-verified v102_v105_r2_locked_mid.m64!
_, mid_pads = C.load_m64(f"{OUT_DIR}/v102_v105_r2_locked_mid.m64")
v103_v105_pads = mid_pads[-1822:]  # V103(589) + V104(602) + V105(631) = 1,822f!
out = []
for p in v102_dial_pads:
    g.step_game(p); out.append(p)
assert sj.level == 6 and sj.stars == 100 and sj.rng == 0xf8fb, f"Failed V102! st={sj.stars} rng=0x{sj.rng:04x}"
for p in v103_v105_pads:
    g.step_game(p); out.append(p)
assert sj.level == 6 and sj.stars == 103 and (read_stars_bytes(g)[13] & 0x7f) == 0x7f and sj.rng == 0x2ce6, \
    f"Failed V103..V105! st={sj.stars} ttc=0x{read_stars_bytes(g)[13]:02x} rng=0x{sj.rng:04x}"
compiled.extend(out)
print(f"  [OK] V102..V105  (dur={len(out):4d}f, +{extra_f}f dial, ALL 4 AT +0f!) -> cum={len(compiled)}f st={sj.stars} ttc=0x{read_stars_bytes(g)[13]:02x} rng=0x{sj.rng:04x}")

# 6) TTC (y=2253) -> RR climb (SW wallkick -> y=2765 step -> LJ to RR alcove -> dive into RR hole!)
out = dismiss_idle(g, sj)
stage = 0; prev_a = False
for k in range(550):
    if sj.level == 15 and read_i16(g, AS_TMR_OFF) >= 10: break
    if sj.level == 15:
        g.step_game(NEUT); out.append(NEUT); continue
    x, y, z = sj.pos; act = sj.action; btn = 0
    if stage == 0:
        tx, tz = (-1320.0, 7050.0)
        if x < -1300.0 and z > 7000.0 and y < 2300.0: stage = 1
    if stage == 1:
        if act in (0x000008a7, 0x03000886): tx, tz = (-3000.0, 6800.0); btn = A_BTN; stage = 2
        else:
            tx, tz = (-1518.0, 7250.0)
            if act == 0x04000440 and sj.fvel > 12.0 and x < -1340.0: btn = Z_BTN
            elif act == 0x04808459: btn = Z_BTN | A_BTN
    elif stage == 2:
        if y >= 2755.0 and act in (0x04000440, 0x04000470, 0x04000471, 0x0c000232, 0x0c400201): stage = 3
        elif y < 2300.0 and act in (0x04000440, 0x04000470, 0x04000471): stage = 0
        tx, tz = (-3000.0, 6800.0)
        if act in (0x00800345, 0x00880456): btn = A_BTN if not prev_a else 0
        elif act == 0x03000886 and sj.vel[1] > 0: btn = A_BTN
    if stage == 3:
        if x < -2480.0 and y >= 2950.0: stage = 4
        else:
            tx, tz = (-2550.0, 5950.0)
            if act in (0x00800345, 0x00880456): btn = A_BTN if not prev_a else 0
            elif x <= -2165.0:
                if act == 0x04000440 and sj.fvel >= 26.0: btn = Z_BTN
                elif act == 0x04808459: btn = Z_BTN | A_BTN
                elif act == 0x03000888 and sj.vel[1] > 0: btn = A_BTN
            if y < 2350.0 and act in (0x04000440, 0x04000470): stage = 0
    if stage == 4:
        tx, tz = (-3431.0, 5834.0)
        if -3000.0 < x < -2800.0 and act == 0x04000440: btn = B_BTN
        elif act == 0x00880456: btn = A_BTN if not prev_a else 0
        elif x <= -3150.0 and act == 0x04000440 and not prev_a: btn = A_BTN
    prev_a = (btn == A_BTN)
    p = steer_to(g, sj, tx, tz, btn); g.step_game(p); out.append(p)
assert sj.level == 15 and read_i16(g, AS_TMR_OFF) >= 10, f"TTC->RR missed L15! stage={stage} pos={sj.pos}"

# Select Act 1 -> V096_RR_S4 (sl_v096[316:], rr: 0x67 -> 0x6f, sf=4!)
cur_rr = g.read_memory(AS_INIT_OFF, 1)[0]
for _ in range(max(0, cur_rr - 1)):
    for _ in range(2): g.step_game(GamePad(0, -127, 0)); out.append(GamePad(0, -127, 0))
    for _ in range(2): g.step_game(NEUT); out.append(NEUT)
for kf in range(60):
    if sj.level == 15 and sj.area == 1 and sj.action == 0x1924: break
    p = GamePad(A_BTN, 0, 0) if kf == 2 else NEUT
    g.step_game(p); out.append(p)
for p in sl_v096[316:]:
    g.step_game(p); out.append(p)
    if sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer == 2:
        if (read_stars_bytes(g)[14] & 0x08) == 0x08: break
while sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer < 2:
    g.step_game(NEUT); out.append(NEUT)
assert sj.level == 6 and (read_stars_bytes(g)[14] & 0x08) == 0x08, f"Failed V096_RR_S4!"
compiled.extend(out)
print(f"  [OK] V096_RR_S4  (dur={len(out):4d}f) -> cum={len(compiled)}f st={sj.stars} rr=0x{read_stars_bytes(g)[14]:02x} sf={read_u16(g, SF_OFF)} at={sj.action_timer}")

# 7) V099_RR_S6 (100% verbatim from RR exit -> RR = 0x7f 7/7, sf=4!)
out = []
for p in sl_v099:
    g.step_game(p); out.append(p)
    if sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer == 2:
        if (read_stars_bytes(g)[14] & 0x10) == 0x10: break
assert sj.level == 6 and read_stars_bytes(g)[14] == 0x7f, f"Failed V099_RR_S6! rr=0x{read_stars_bytes(g)[14]:02x}"
compiled.extend(out)
print(f"  [OK] V099_RR_S6  (dur={len(out):4d}f) -> cum={len(compiled)}f st={sj.stars} rr=0x{read_stars_bytes(g)[14]:02x} sf={read_u16(g, SF_OFF)}")

# 8) RR -> 70★Door -> Stairs -> BitS L21A1 -> V107_BitS -> L34A1!
out = dismiss_idle(g, sj)
saw_door = False
for k in range(300):
    if sj.action == 0x00001331:
        saw_door = True; g.step_game(NEUT); out.append(NEUT); continue
    if saw_door and sj.action != 0x00001331: break
    x, y, z = sj.pos; act = sj.action
    if z > 5420:
        btn = Z_BTN if (act == 0x04000440 and sj.fvel > 16.0 and x > -2650) else (Z_BTN | A_BTN if act == 0x04808459 else 0)
        p = steer_to(g, sj, -1250.0, 4750.0, btn)
    elif x < -1350:
        btn = A_BTN if (y < 2750 and act in (0x04000440, 0x04000470, 0x04000471)) else (A_BTN if (act in (0x03000880, 0x03000881) and sj.vel[1] > 0) else 0)
        p = steer_to(g, sj, -1250.0, 4750.0, btn)
    elif y < 3120:
        btn = A_BTN if act in (0x04000440, 0x04000470, 0x04000471) else (A_BTN if (act in (0x03000880, 0x03000881, 0x01000882) and sj.vel[1] > 0) else 0)
        p = steer_to(g, sj, -550.0, 4050.0, btn)
    else:
        p = steer_to(g, sj, -205.0, 3600.0, 0)
    g.step_game(p); out.append(p)
assert saw_door, f"Failed reaching 70-star door! pos={sj.pos}"
for k in range(550):
    if sj.level == 21 and sj.area == 1 and sj.action == 0x1932: break
    if sj.level == 21: g.step_game(NEUT); out.append(NEUT); continue
    tx, tz = (-255.0, -3402.0) if sj.pos[2] < -2900.0 else (-205.0, sj.pos[2] - 350.0)
    btn = A_BTN if (-3150.0 < sj.pos[2] < -3050.0 and sj.action == 0x04000440 and k % 12 == 0) else 0
    p = steer_to(g, sj, tx, tz, btn)
    g.step_game(p); out.append(p)
assert sj.level == 21 and sj.area == 1 and sj.action == 0x1932, f"Failed entering BitS! L{sj.level}A{sj.area} pos={sj.pos} act=0x{sj.action:x}"
snap_l21 = C.dump_mutable(gen, g)
ok_107 = False
for off in (0, -1, 1, -2, 2):
    C.restore_mutable(gen, g, snap_l21)
    tail107 = []
    if off > 0:
        for _ in range(off): g.step_game(NEUT); tail107.append(NEUT)
    for p in sl_v107[423 + (0 if off >= 0 else -off):]:
        g.step_game(p); tail107.append(p)
    if sj.level == 34 and sj.area == 1 and (read_stars_bytes(g)[17] & 0x01) == 0x01:
        ok_107 = True; out.extend(tail107); break
assert ok_107, f"Failed V107_BitS!"
compiled.extend(out)
print(f"  [OK] V107_BitS   (dur={len(out):4d}f, off={off}) -> cum={len(compiled)}f st={sj.stars} bits=0x{read_stars_bytes(g)[17]:02x} -> L{sj.level}A{sj.area}")

# 9) V108_Bowser3 via live LockstepSession -> GRAND STAR (0x1909)!!
gen_us = SM64GameGenerator.from_file(C.US_ROM)
_, us_pads = C.load_m64(C.US_M64)
rt = json.load(open(C.ROUTE_JSON))
g_us = gen_us.create_game(); su = C.FastState(g_us, C.US)
u_en = rt["visits"][107]["exit_frame"] - 100
for i in range(u_en): g_us.step_game(us_pads[i])
u_i = u_en
while u_i < len(us_pads) and not (su.level == 34 and su.area == 1 and su.action == 0x1924):
    g_us.step_game(us_pads[u_i]); u_i += 1
sess = C.LockstepSession(g_us, u_i, g, us_pads, jp_pads_out=[], prev_jp_btn=0, jp_gen=gen)
for _ in range(1500):
    sess.step_once()
    if sj.action == 0x00001909: break
assert sj.action == 0x00001909, f"Failed V108 Bowser 3! L{sj.level}A{sj.area} act=0x{sj.action:x}"
compiled.extend(sess.jp_pads)
print(f"  [OK] V108_Bowser3 (dur={len(sess.jp_pads):4d}f) -> cum={len(compiled)}f GRAND STAR (0x{sj.action:x})!!")

out_path = f"{OUT_DIR}/fast_3f_ALL5_TTC_r2_grandstar.m64"
C.save_m64(out_path, hdr_ref, compiled)
fix_jp_header(out_path)

# Also save upgraded 5-visit ALL5 TTC RANDOM=2 drop-in JSON package (V101 +23f -> V102..V105 +0f = 4,029f L14A2->L6A2!)
pkg_all5 = {
    "description": f"scout-1 #330 ALL-5 TTC RANDOM=2 unbroken block: V101 (+23f vs US 7310M, -23f vs #313!) -> V102 (+0f, +{extra_f}f dial!) -> V103 (+0f) -> V104 (+0f) -> V105 (+0f)!",
    "entry_l14a2_rng": "0x7316",
    "entry_ttc_speed": 2,
    "v101_l14a2_to_l6a2_frames": len(v101_fast_pads),
    "v101_vs_us_frames": len(v101_fast_pads) - 1471,
    "v101_exit_l6a2_at1_rng": "0xcc3a",
    "v101_to_v102_rdist_ticks": 146,
    "v102_dial_extra_frames": extra_f,
    "all5_l14a2_to_v105_l6a2_frames": len(v101_fast_pads) + len(v102_dial_pads) + len(v103_v105_pads),
    "all5_exit_l6a2_at1_rng": "0x2ce6",
    "v101_l14a2_to_l6a2_pads": [[p.button, p.stick_x, p.stick_y] for p in v101_fast_pads],
    "v102_to_v105_pads": [[p.button, p.stick_x, p.stick_y] for p in (list(v102_dial_pads) + list(v103_v105_pads))],
}

# Independent Continuous Frame-0 JP WASM Verification of fast_3f_ALL5_TTC_r2_grandstar.m64 + 10/10 GT invariance on ALL5 TTC!
print(f"\n=== Independent Frame-0 JP WASM Replay of {out_path} ({len(compiled)}f) ===")
gv = gen.create_game(); sv = C.FastState(gv, C.JP)
entry_mem = None
for idx_f, p in enumerate(compiled):
    if entry_mem is None and idx_f >= 150000 and sv.level == 14 and sv.area == 2:
        entry_mem = bytes(gv.memory.read(gv.store, 0, gv.memory.data_len(gv.store)))
        entry_f_idx = idx_f
    gv.step_game(p)
sbv = read_stars_bytes(gv)
passed = (
    sv.stars == 106 and sbv[14] == 0x7f and sbv[13] == 0x7f and
    (sbv[22] & 0x01) == 0x01 and (sbv[17] & 0x01) == 0x01 and
    sv.level == 34 and sv.area == 1 and sv.action == 0x00001909
)
print(f"  FRAME-0 VERIFIED = {passed} | total={len(compiled):,}f (vs fast_3f 168,470f: {len(compiled)-168470:+d}f! | 3F V094..V108={len(compiled)-144414:,}f!)")
print(f"  Stars={sv.stars} | RR=0x{sbv[14]:02x} TTC=0x{sbv[13]:02x} WMotR=0x{sbv[22]:02x} BitS=0x{sbv[17]:02x} | L{sv.level}A{sv.area} act=0x{sv.action:08x} rng=0x{sv.rng:04x}")
assert passed, "Frame-0 verification FAILED!"

# 10/10 GT invariance check on ALL5 TTC R2 drop-in package (shift gGlobalTimer by +0..+9 at exact L14A2 entry!)
all5_pads = list(v101_fast_pads) + list(v102_dial_pads) + list(v103_v105_pads)
gt_off = C.JP['gGlobalTimer']
gt_base = struct.unpack_from('<I', entry_mem, gt_off)[0]
gt_ok = 0
for w in range(10):
    g2 = gen.create_game()
    mem = bytearray(entry_mem)
    struct.pack_into('<I', mem, gt_off, (gt_base + w) & 0xFFFFFFFF)
    g2.memory.write(g2.store, bytes(mem), 0)
    s2 = C.FastState(g2, C.JP)
    gt0, rng0 = s2.gt, s2.rng
    for p in all5_pads: g2.step_game(p)
    ttc_m = read_stars_bytes(g2)[13]
    ok = (s2.level == 6 and s2.area == 2 and s2.action == 0x1926 and ttc_m == 0x7f and s2.rng == 0x2ce6)
    if ok: gt_ok += 1
    print(f"  ALL5_TTC GT+{w}: gt0={gt0} rng0=0x{rng0:04x} -> L{s2.level}A{s2.area} act=0x{s2.action:04x} ttc=0x{ttc_m:02x} rng=0x{s2.rng:04x} PASS={ok}")
print(f"  ALL5_TTC GT_INVARIANCE = {gt_ok}/10")
pkg_all5["gt_invariance"] = f"{gt_ok}/10"
json.dump(pkg_all5, open(f"{OUT_DIR}/all5_ttc_random2_package.json", "w"))
print(f"  Saved {OUT_DIR}/all5_ttc_random2_package.json (all5 L14A2->V105 exit = {pkg_all5['all5_l14a2_to_v105_l6a2_frames']}f, GT={gt_ok}/10!)")
