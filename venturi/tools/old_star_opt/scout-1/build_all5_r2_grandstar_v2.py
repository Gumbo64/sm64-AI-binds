#!/usr/bin/env python3
"""Build & Independently Frame-0 Verify #339 Polished 3F Crown Jewel (ZERO RAM edits, JP 0x400 header):
  runs/old_star_opt/scout-1/ttc_random2/fast_3f_ALL5_TTC_r2_grandstar_v2.m64

Reorders ALL 5 RR visits BEFORE TTC (eliminating TTC->RR climb + WMotR->TTC walk + RR->BitS walk!):
  - Prefix: v094_0x88bd_polished.m64 (144,414f, 92★, sf=0, RR=0x60, rng=0x0680)
  - ALL 5 RR visits back-to-back (ZERO extra climbs, ZERO sf flips, #336 V096 -35f ingested!):
      V095 (hub_v097) -> V097 (hub_v097, sf: 0->4!) -> V098 (hub_v097) -> V099 (hub_v097) -> V096 (hub_v098)
      -> 4,595f, RR=0x7f (7/7), exits at rng=0x7e85 (rdist_0x7316=101t -> ONLY 8t after 93t sparkle!)
  - RR -> TTC (sl_v100[:233] onto y=2714 clock ledge -> exact 8t spend -> wait for r36 RANDOM -> ~415f!):
      -> EXACT L14A2 spd=2 rng=0x7316!
  - ALL 5 TTC RANDOM=2 UNBROKEN (all5_ttc_random2_package.json, 4,029f, +23f vs US 7310M, 10/10 GT!):
      V101 (+23f) -> V102 (+0f, +0f dial) -> V103 (+0f) -> V104 (+0f) -> V105 (+0f)
  - V100 TTC:S3 (TTC->TTC directly at spd=1 + sl_v100[364:] verbatim -> TTC=0x7f 7/7!)
  - V106 WMotR (100% verbatim sl_v106 from TTC exit = 1,496f -> WMotR=0x01!)
  - V107 BitS  (100% verbatim sl_v107 from WMotR exit = 1,899f -> BitS=0x01 -> L34A1!)
  - V108 Bowser 3 (LockstepSession = 1,109f -> GRAND STAR 0x1909!)
"""
import sys, os, json, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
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
def read_sb(g): return bytes(g.read_memory(C.JP['gSaveBuffer'] + 0x0C, 25))
def min_roll(g): return struct.unpack('<i', g.read_memory(POOL + 36*0x260 + 0xD8, 4))[0] & 0xFFFF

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

def steer_to(sj, tx, tz, btn=0, mag=127.0):
    yaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    return GamePad(btn, int(max(-127, min(127, round(-mag * math.sin(rel))))),
                        int(max(-127, min(127, round(mag * math.cos(rel))))))

def load_sl(path, start):
    return list(C.load_m64(path)[1][start:])

gen = SM64GameGenerator.from_file(C.JP_ROM)

# Load read-only slices & ALL5 TTC RANDOM=2 drop-in package
hdr_ref, p101_ref = C.load_m64(f"{OUT_DIR}/v101_0x7316_live_verified.m64")
prefix94 = list(p101_ref[:144414])
pkg_all5 = json.load(open(f"{OUT_DIR}/all5_ttc_random2_package.json"))
all5_pads = [GamePad(*x) for x in (pkg_all5["v101_l14a2_to_l6a2_pads"] + pkg_all5["v102_to_v105_pads"])]

raw_rr = {
    'v095': (load_sl(f"{ROOT}/tools/jp_port/chain/v095.m64", 142001), 0x02),
    'v096': (load_sl(f"{ROOT}/runs/old_star_opt/scout-4/v096_rr_s4_onpace.m64", 142786), 0x08),
    'v097': (load_sl(f"{ROOT}/tools/jp_port/chain/v097.m64", 142786), 0x01),
    'v098': (load_sl(f"{ROOT}/tools/jp_port/chain/v098.m64", 143647), 0x04),
    'v099': (load_sl(f"{ROOT}/tools/jp_port/chain/v099.m64", 144639), 0x10),
}
hubs = {k: raw_rr[k][0][:272] for k in ('v096', 'v097', 'v098', 'v099')}
sl_v100 = load_sl(f"{ROOT}/tools/jp_port/chain/v100.m64", 145317)
sl_v106 = load_sl(f"{ROOT}/tools/jp_port/chain/v106.m64", 145950)
sl_v107 = load_sl(f"{ROOT}/runs/old_star_opt/coin100-runner/v107_reconv.m64", 147446)

print("=== Building fast_3f_ALL5_TTC_r2_grandstar_v2.m64 (ALL 5 RR BEFORE TTC -> ALL 5 TTC R2 -> V100 -> V106 -> V107 -> V108!) ===")
g = gen.create_game(); sj = C.FastState(g, C.JP)
for p in prefix94: g.step_game(p)
compiled = list(prefix94)
print(f"  Prefix V094 ({len(compiled)}f): L{sj.level}A{sj.area} st={sj.stars} sf={read_u16(g, SF_OFF)} rr=0x{read_sb(g)[14]:02x} rng=0x{sj.rng:04x}")

# 1) ALL 5 RR visits back-to-back: V095 -> V097 -> V098 -> V099 -> V096 (hub_v098 on V096 -> rem=8t after RR->TTC sparkle!)
for name, hk in [('v095', 'v097'), ('v097', 'v097'), ('v098', 'v097'), ('v099', 'v097'), ('v096', 'v098')]:
    pads, bit = raw_rr[name]
    out = []
    for p in hubs[hk]: g.step_game(p); out.append(p)
    if name == 'v095':
        while sj.level != 15 or read_i16(g, AS_TMR_OFF) < 10:
            g.step_game(NEUT); out.append(NEUT)
        cur = g.read_memory(AS_INIT_OFF, 1)[0]
        for _ in range(max(0, cur - 1)):
            for _ in range(2): g.step_game(GamePad(0, -127, 0)); out.append(GamePad(0, -127, 0))
            for _ in range(2): g.step_game(NEUT); out.append(NEUT)
        for kf in range(60):
            if sj.level == 15 and sj.area == 1 and sj.action == 0x1924: break
            p = GamePad(A_BTN, 0, 0) if kf == 2 else NEUT
            g.step_game(p); out.append(p)
        tail = pads[43:]
    else:
        tail = pads[272:]
    for p in tail:
        g.step_game(p); out.append(p)
        if sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer == 2:
            if (read_sb(g)[14] & bit) == bit: break
    while sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer < 2:
        g.step_game(NEUT); out.append(NEUT)
    assert sj.level == 6 and (read_sb(g)[14] & bit) == bit, f"Failed {name}!"
    compiled.extend(out)
    print(f"  [OK] {name.upper():10s}  (dur={len(out):4d}f, hub={hk}) -> cum={len(compiled)}f st={sj.stars} rr=0x{read_sb(g)[14]:02x} sf={read_u16(g, SF_OFF)} rng=0x{sj.rng:04x}")
assert read_sb(g)[14] == 0x7f, f"RR incomplete: 0x{read_sb(g)[14]:02x}"

# 2) RR -> TTC (spd=2 RANDOM, EXACT rng=0x7316!) via sl_v100[:233] -> climb onto y=2714 clock ledge -> exact 8t -> jump in at r36 RANDOM!
out = []
for p in sl_v100[:233]: g.step_game(p); out.append(p)
# Climb up from ACT_LEDGE_GRAB (0x00020462) or brake onto y=2714 clock ledge!
prev_a = False
for _ in range(45):
    if sj.action == 0x0c400201: break
    if sj.action in (0x00020462, 0x00020463):
        p = GamePad(A_BTN if not prev_a else 0, 0, 0)
    elif sj.fvel > 4:
        p = steer_to(sj, -205.0, 6200.0, 0, 127.0)
    else:
        p = NEUT
    prev_a = (p.button == A_BTN)
    g.step_game(p); out.append(p)
# Spend exact remaining 8t (running dust / jump landing = 4t each!) while staying on clock ledge, then enter when r36 in RANDOM!
prev_a = False
for k in range(340):
    if sj.level == 14 and sj.area == 2: break
    if sj.level == 14: g.step_game(NEUT); out.append(NEUT); continue
    rem = rdist(sj.rng, 0x7316)
    r36 = min_roll(g)
    if sj.action in (0x00020462, 0x00020463):
        p = GamePad(A_BTN if not prev_a else 0, 0, 0)
    elif rem > 0 and rem <= 16:
        if sj.action == 0x0c400201:
            p = steer_to(sj, -205.0, 7120.0, A_BTN if not prev_a else 0, 127.0)
        elif sj.action in (0x03000880, 0x0100088c):
            p = steer_to(sj, -205.0, 7120.0, 0, 35.0)
        else:
            p = steer_to(sj, -205.0, 7120.0, 0, 127.0)
    elif rem == 0:
        # Center at (-205, 7180) with 0-dust slow walk, then jump straight into clock when r36 in RANDOM!
        if 0x6500 <= r36 <= 0x9d00 and abs(sj.pos[0] + 205.0) < 90.0:
            btn = A_BTN if (sj.action in (0x0c400201, 0x04000440, 0x04000470, 0x04000471) and not prev_a) else 0
            p = steer_to(sj, -205.0, 7450.0, btn, 35.0 if sj.pos[1] < 2760 else 127.0)
        elif abs(sj.pos[0] + 205.0) > 35.0 or sj.pos[2] < 7140.0:
            p = steer_to(sj, -205.0, 7175.0, 0, 35.0)
        else:
            p = NEUT
    else:
        raise RuntimeError(f"Overshot 0x7316 on clock ledge! rem={rem} rng=0x{sj.rng:04x} act=0x{sj.action:x} pos={sj.pos}")
    prev_a = (p.button == A_BTN)
    g.step_game(p); out.append(p)
assert sj.level == 14 and sj.area == 2 and read_u16(g, TTC_OFF) == 2 and sj.rng == 0x7316, \
    f"RR->TTC failed! L{sj.level}A{sj.area} spd={read_u16(g, TTC_OFF)} rng=0x{sj.rng:04x} rem={rdist(sj.rng, 0x7316)}t pos={sj.pos}"
compiled.extend(out)
print(f"  [OK] RR->TTC_R2  (dur={len(out):4d}f) -> cum={len(compiled)}f L14A2 spd={read_u16(g, TTC_OFF)} rng=0x{sj.rng:04x} (EXACT 0x7316!)")

# 3) ALL 5 TTC RANDOM=2 UNBROKEN (V101 +23f -> V102..V105 +0f = 4,029f, 10/10 GT!)
out = []
for p in all5_pads: g.step_game(p); out.append(p)
assert sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and (read_sb(g)[13] & 0x7b) == 0x7b and sj.rng == 0x2ce6, \
    f"ALL5 TTC failed! L{sj.level}A{sj.area} act=0x{sj.action:x} ttc=0x{read_sb(g)[13]:02x} rng=0x{sj.rng:04x}"
compiled.extend(out)
print(f"  [OK] V101..V105  (dur={len(out):4d}f, ALL 5 RANDOM=2!) -> cum={len(compiled)}f st={sj.stars} ttc=0x{read_sb(g)[13]:02x} rng=0x{sj.rng:04x}")

# 4) V100 TTC:S3 (TTC->TTC directly: dismiss dialog -> backflip onto y=2714 clock ledge -> jump into clock at r36 FAST=1 -> sl_v100[364:]!)
out = []
for kf in range(210):
    if sj.action == 0x0c400201: break
    p = GamePad(A_BTN if (sj.action == 0x1327 and kf % 2 == 0) else 0, 0, 0)
    g.step_game(p); out.append(p)
prev_a = False
faced_south = False
for k in range(250):
    if sj.level == 14 and sj.area == 2: break
    if sj.level == 14: g.step_game(NEUT); out.append(NEUT); continue
    x, y, z = sj.pos; act = sj.action; r36 = min_roll(g)
    if y < 2680:
        if not faced_south:
            if abs(x + 205.0) > 60 or z < 6860:
                p = steer_to(sj, -205.0, 6910.0, 0, 127.0)
            else:
                p = steer_to(sj, -205.0, 6200.0, 0, 40.0)
                if abs(sj.yaw) > 28000: faced_south = True
        elif act in (0x0c008220, 0x0c008221):
            p = steer_to(sj, -205.0, 7450.0, Z_BTN | A_BTN, 127.0)
        elif act == 0x01000883:
            p = steer_to(sj, -205.0, 7450.0, 0, 127.0)
        elif sj.fvel > 3.0:
            p = NEUT
        else:
            p = GamePad(Z_BTN, 0, 0)
    else:
        if 0x2200 <= r36 <= 0x5d00:
            btn = A_BTN if (act in (0x0c400201, 0x04000440, 0x04000470, 0x04000471) and not prev_a) else 0
            p = steer_to(sj, -205.0, 7450.0, btn, 127.0)
        else:
            p = NEUT
    prev_a = (p.button == A_BTN)
    g.step_game(p); out.append(p)
assert sj.level == 14 and sj.area == 2 and read_u16(g, TTC_OFF) == 1, \
    f"TTC->V100 failed! L{sj.level}A{sj.area} spd={read_u16(g, TTC_OFF)} pos={sj.pos}"
while read_i16(g, AS_TMR_OFF) < 10:
    g.step_game(NEUT); out.append(NEUT)
for kf in range(60):
    if sj.level == 14 and sj.area == 1 and sj.action == 0x1924: break
    p = GamePad(A_BTN, 0, 0) if kf == 2 else NEUT
    g.step_game(p); out.append(p)
for p in sl_v100[364:]:
    g.step_game(p); out.append(p)
    if sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.action_timer == 2:
        if (read_sb(g)[13] & 0x04) == 0x04: break
while sj.level == 6 and sj.area == 2 and sj.action == 0x1926 and sj.action_timer < 2:
    g.step_game(NEUT); out.append(NEUT)
assert sj.level == 6 and sj.area == 2 and read_sb(g)[13] == 0x7f, \
    f"V100 TTC:S3 failed! L{sj.level}A{sj.area} ttc=0x{read_sb(g)[13]:02x}"
compiled.extend(out)
print(f"  [OK] V100_TTC_S3 (dur={len(out):4d}f) -> cum={len(compiled)}f st={sj.stars} ttc=0x{read_sb(g)[13]:02x} (7/7!)")

# 5) V106 WMotR (100% verbatim sl_v106 from TTC exit!)
out = []
for p in sl_v106:
    g.step_game(p); out.append(p)
    if sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer == 2:
        if (read_sb(g)[22] & 0x01) == 0x01: break
assert sj.level == 6 and (read_sb(g)[22] & 0x01) == 0x01, f"Failed V106 WMotR!"
compiled.extend(out)
print(f"  [OK] V106_WMotR  (dur={len(out):4d}f, verbatim!) -> cum={len(compiled)}f st={sj.stars} wmotr=0x{read_sb(g)[22]:02x}")

# 6) V107 BitS (100% verbatim sl_v107 from WMotR exit!)
out = []
for p in sl_v107:
    g.step_game(p); out.append(p)
    if sj.level == 34 and sj.area == 1 and sj.action == 0x1924: break
assert sj.level == 34 and sj.area == 1 and (read_sb(g)[17] & 0x01) == 0x01, \
    f"Failed V107 BitS verbatim! L{sj.level}A{sj.area} act=0x{sj.action:x} bits=0x{read_sb(g)[17]:02x}"
compiled.extend(out)
print(f"  [OK] V107_BitS   (dur={len(out):4d}f, verbatim!) -> cum={len(compiled)}f st={sj.stars} bits=0x{read_sb(g)[17]:02x} -> L34A1")

# 7) V108 Bowser 3 (LockstepSession -> GRAND STAR 0x1909!)
rt = json.load(open(C.ROUTE_JSON))
_, us_pads = C.load_m64(C.US_M64)
gen_us = SM64GameGenerator.from_file(C.US_ROM)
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

out_path = f"{OUT_DIR}/fast_3f_ALL5_TTC_r2_grandstar_v2.m64"
C.save_m64(out_path, hdr_ref, compiled)
fix_jp_header(out_path)

# Independent Continuous Frame-0 JP WASM Replay Verification!
print(f"\n=== Independent Frame-0 JP WASM Replay of {out_path} ({len(compiled)}f) ===")
gv = gen.create_game(); sv = C.FastState(gv, C.JP)
for p in compiled: gv.step_game(p)
sbv = read_sb(gv)
passed = (
    sv.stars == 106 and sbv[14] == 0x7f and sbv[13] == 0x7f and
    (sbv[22] & 0x01) == 0x01 and (sbv[17] & 0x01) == 0x01 and
    sv.level == 34 and sv.area == 1 and sv.action == 0x00001909
)
us_v94_108 = rt["visits"][108]["exit_frame"] - rt["visits"][93]["exit_frame"]
us_v95_108 = rt["visits"][108]["exit_frame"] - rt["visits"][94]["exit_frame"]
print(f"  FRAME-0 VERIFIED = {passed} | total={len(compiled):,}f")
print(f"  vs fast_3f (168,470f): {len(compiled)-168470:+d}f | vs v1 (159,489f): {len(compiled)-159489:+d}f!")
print(f"  3F V095..V108 = {len(compiled)-144414:,}f (US 7310M V095..V108 = {us_v95_108:,}f, delta={len(compiled)-144414-us_v95_108:+d}f!)")
print(f"  Stars={sv.stars} | RR=0x{sbv[14]:02x} TTC=0x{sbv[13]:02x} WMotR=0x{sbv[22]:02x} BitS=0x{sbv[17]:02x} | L{sv.level}A{sv.area} act=0x{sv.action:08x} rng=0x{sv.rng:04x}")
assert passed, "Frame-0 verification FAILED!"
