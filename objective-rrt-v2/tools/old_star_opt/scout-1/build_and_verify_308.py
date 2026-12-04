#!/usr/bin/env python3
"""Build & Independently Frame-0 Verify BOTH #308 Deliverables (ZERO RAM edits, JP 0x400 headers):
  1) runs/old_star_opt/scout-1/ttc_random2/v101_0x7316_live_verified.m64
     (v101_0x7316_locked_prefix.m64 + @tas120-explorer's #313 V101 0x7316 course pads -> 99★ cs_ttc=0x64!)
  2) runs/old_star_opt/scout-1/ttc_random2/fast_3f_r2_v102_v105_chain.m64
     (v102_v105_r2_locked_mid.m64 -> V100 -> V106 -> WMotR-balcony->RR -> V095 -> V096 -> V098
      -> RR-balcony->70★Door -> V107_BitS -> V108_Bowser3 GRAND STAR 0x1909!)
"""
import sys, os, json, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

ROOT = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
OUT_DIR = f'{ROOT}/runs/old_star_opt/scout-1/ttc_random2'
A_BTN, B_BTN, Z_BTN = 0x8000, 0x4000, 0x2000
NEUT = GamePad(0, 0, 0)

def read_i16(g, addr): return struct.unpack('<h', g.read_memory(addr, 2))[0]
def read_stars_bytes(g): return bytes(g.read_memory(C.JP['gSaveBuffer'] + 0x0C, 25))
def fix_jp_header(path):
    raw = bytearray(open(path, 'rb').read())
    n_frames = (len(raw) - 0x400) // 4
    struct.pack_into('<I', raw, 0x0C, n_frames)
    struct.pack_into('<I', raw, 0x18, n_frames)
    struct.pack_into('<I', raw, 0xE4, 0x4EAA3D0E)
    struct.pack_into('<H', raw, 0xE8, 0x004A)
    open(path, 'wb').write(raw)

TTC_OFF = C.JP['gTTCSpeedSetting']
AS_TMR_OFF = C.JP['sActSelectorMenuTimer']
AS_INIT_OFF = C.JP['sInitSelectedActNum']

gen = SM64GameGenerator.from_file(C.JP_ROM)

# ==============================================================================
# PART 1: Verify v101_0x7316_locked_prefix.m64 + #313 V101 (0x7316) LIVE Frame-0!
# ==============================================================================
print("=== PART 1: Building & Frame-0 Verifying v101_0x7316_live_verified.m64 ===")
hdr_p101, pads_p101 = C.load_m64(f"{OUT_DIR}/v101_0x7316_locked_prefix.m64")
pkg101 = json.load(open(f"{ROOT}/runs/old_star_opt/tas120-explorer/ttc_rocket/v101_random2_0x7316_package.json"))
v101_course = [GamePad(*x) for x in pkg101["l14a2_to_l6a2_course_pads"]]
full_v101 = list(pads_p101) + v101_course
out_v101_path = f"{OUT_DIR}/v101_0x7316_live_verified.m64"
C.save_m64(out_v101_path, hdr_p101, full_v101)
fix_jp_header(out_v101_path)

# Independent Frame-0 replay of v101_0x7316_live_verified.m64!
g = gen.create_game(); sj = C.FastState(g, C.JP)
for i, p in enumerate(full_v101):
    if i == len(pads_p101):
        print(f"  At V101 L14A2 entry (f={i}): L{sj.level}A{sj.area} st={sj.stars} spd={read_i16(g, TTC_OFF)} rng=0x{sj.rng:04x}")
    g.step_game(p)
sb1 = read_stars_bytes(g)
ok_v101 = (sj.level == 6 and sj.area == 2 and sj.stars == 99 and (sb1[13] & 0x64) == 0x64 and sj.rng == 0x8608)
print(f"  V101 0x7316 FRAME-0 VERIFIED = {ok_v101} | len={len(full_v101)}f st={sj.stars} ttc=0x{sb1[13]:02x} rr=0x{sb1[14]:02x} wmotr=0x{sb1[22]:02x} exit=L{sj.level}A{sj.area} act=0x{sj.action:x} rng=0x{sj.rng:04x}")

# ==============================================================================
# PART 2: Complete fast_3f_r2_v102_v105_chain.m64 all the way to Bowser 3 Grand Star!
# ==============================================================================
print("\n=== PART 2: Completing fast_3f_r2_v102_v105_chain.m64 -> Bowser 3 Grand Star ===")
hdr_m, mid_pads = C.load_m64(f"{OUT_DIR}/v102_v105_r2_locked_mid.m64")
g = gen.create_game(); sj = C.FastState(g, C.JP)
for p in mid_pads: g.step_game(p)
sb = read_stars_bytes(g)
print(f"  Loaded mid ({len(mid_pads)}f): L{sj.level}A{sj.area} st={sj.stars} rr=0x{sb[14]:02x} ttc=0x{sb[13]:02x} wmotr=0x{sb[22]:02x} act=0x{sj.action:x} at={sj.action_timer} rng=0x{sj.rng:04x}")
compiled = list(mid_pads)

def load_sl(path, start):
    _, ps = C.load_m64(path)
    return list(ps[start:])

sl_v096 = load_sl(f"{ROOT}/runs/old_star_opt/scout-4/v096_opt.m64", 142786)
sl_v097 = load_sl(f"{ROOT}/tools/jp_port/chain/v097.m64", 142786)
sl_v098 = load_sl(f"{ROOT}/tools/jp_port/chain/v098.m64", 143647)
sl_v095_raw = load_sl(f"{ROOT}/tools/jp_port/chain/v095.m64", 142001)
sl_v100 = load_sl(f"{ROOT}/tools/jp_port/chain/v100.m64", 145317)
sl_v106 = load_sl(f"{ROOT}/tools/jp_port/chain/v106.m64", 145950)
sl_v107 = load_sl(f"{ROOT}/runs/old_star_opt/coin100-runner/v107_reconv.m64", 147446)

def steer_to(g, sj, tx, tz, btn=0):
    yaw = math.atan2(tx - sj.pos[0], tz - sj.pos[2])
    cam_rad = (sj.lakitu_yaw / 65536.0) * 2.0 * math.pi
    rel = yaw - (cam_rad + math.pi)
    return GamePad(btn, int(max(-127, min(127, round(-127.0 * math.sin(rel))))),
                        int(max(-127, min(127, round(127.0 * math.cos(rel))))))

def dismiss_idle(g, sj):
    out = []
    for kf in range(210):
        if sj.action == 0x0c400201: break
        p = GamePad(A_BTN if (sj.action == 0x1327 and kf % 2 == 0) else 0, 0, 0)
        g.step_game(p); out.append(p)
    return out

# Step 2.1: V100_TTC_S3 (TTC -> TTC via camera-invariant backflip, spd=1, Act 1 -> TTC=0x7f 7/7!)
snap_cur = C.dump_mutable(gen, g)
ok_100 = False
for w in range(0, 380, 15):
    C.restore_mutable(gen, g, snap_cur)
    out = dismiss_idle(g, sj)
    for _ in range(w): g.step_game(NEUT); out.append(NEUT)
    for _ in range(45):
        if sj.pos[2] >= 6930.0: break
        p = steer_to(g, sj, -205.0, 7200.0, 0); g.step_game(p); out.append(p)
    for _ in range(6):
        p = steer_to(g, sj, -205.0, 6400.0, 0); g.step_game(p); out.append(p)
    for _ in range(15):
        if sj.action == 0x0c400201: break
        g.step_game(NEUT); out.append(NEUT)
    for _ in range(5):
        p = GamePad(Z_BTN, 0, 0); g.step_game(p); out.append(p)
    for k in range(160):
        if sj.level == 14 and read_i16(g, AS_TMR_OFF) >= 10: break
        btn = (Z_BTN | A_BTN) if k < 4 else (A_BTN if (sj.pos[1] >= 2700.0 and k % 12 < 3) else 0)
        p = steer_to(g, sj, -205.0, 7500.0, btn) if sj.level == 6 else NEUT
        g.step_game(p); out.append(p)
    if sj.level == 14 and read_i16(g, AS_TMR_OFF) >= 10 and read_i16(g, TTC_OFF) == 1:
        # Select Act 1 (make sure cursor is at 1!)
        for _ in range(30):
            cur = read_i16(g, AS_INIT_OFF)
            if cur == 1: break
            g.step_game(GamePad(0, -127, 0)); out.append(GamePad(0, -127, 0))
            g.step_game(NEUT); out.append(NEUT)
        for kf in range(60):
            if sj.level == 14 and sj.area == 1 and sj.action == 0x1924: break
            p = GamePad(A_BTN if (kf % 2 == 0) else 0, 0, 0); g.step_game(p); out.append(p)
        if sj.level == 14 and sj.area == 1 and sj.action == 0x1924:
            for p in sl_v100[364:]:
                g.step_game(p); out.append(p)
                if sj.level == 6 and sj.area == 2 and sj.action in (0x1926, 0x192b, 0x192d) and sj.action_timer == 2:
                    if (read_stars_bytes(g)[13] & 0x7f) == 0x7f:
                        ok_100 = True; break
            if ok_100: break
assert ok_100, "Failed V100_TTC_S3!"
compiled.extend(out)
print(f"  [OK] V100_TTC_S3 (w={w}, dur={len(out)}f) -> cum={len(compiled)}f st={sj.stars} ttc=0x{read_stars_bytes(g)[13]:02x}")

# Step 2.2: V106_WMotR (100% verbatim direct from V100 TTC exit!)
out = []
for p in sl_v106:
    g.step_game(p); out.append(p)
    if sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer == 2:
        if (read_stars_bytes(g)[22] & 0x01) == 0x01: break
assert sj.level == 6 and (read_stars_bytes(g)[22] & 0x01) == 0x01, "Failed V106_WMotR!"
compiled.extend(out)
print(f"  [OK] V106_WMotR  (dur={len(out)}f) -> cum={len(compiled)}f st={sj.stars} wmotr=0x{read_stars_bytes(g)[22]:02x} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f})")

# Step 2.3: Drop from WMotR (2396,2970,5886) to y=2253 floor -> walk to (-1400,2253,7120) ->
# Wall-Kick off (-1518,7245) onto y=2765 SW step (-1773,2765,6925) -> walk to (-2150,2765,6350) ->
# Long Jump onto RR alcove (-2805,2970,5886) -> jump into L15A2 -> V095_RR_S1!
out = dismiss_idle(g, sj)
stage = 0; prev_a = False
for k in range(650):
    if sj.level == 15 and read_i16(g, AS_TMR_OFF) >= 10: break
    if sj.level == 15:
        g.step_game(NEUT); out.append(NEUT); continue
    x, y, z = sj.pos; act = sj.action
    btn = 0
    if stage == 0:
        # Exit WMotR alcove straight west along z=5886, then walk SW to (-1320, 7050) on y=2253 floor!
        if x > 1400.0:
            tx, tz = (-205.0, 5886.0)
            btn = A_BTN if (1750.0 < x < 2200.0 and act == 0x04000440) else 0
        else:
            tx, tz = (-1320.0, 7050.0)
        if x < -1300.0 and z > 7000.0 and y < 2300.0:
            stage = 1
    if stage == 1:
        # Long-Jump from (-1320, 7050) toward (-1518, 7250) -> RELEASE A in 0x03000888 so A on 0x000008a7 is RISING EDGE!
        if act == 0x000008a7:
            tx, tz = (-3000.0, 6800.0); btn = A_BTN; stage = 2
        elif act == 0x03000886:
            tx, tz = (-3000.0, 6800.0); btn = A_BTN; stage = 2
        else:
            tx, tz = (-1518.0, 7250.0)
            if act == 0x04000440 and sj.fvel > 12.0 and x < -1340.0:
                btn = Z_BTN
            elif act == 0x04808459:
                btn = Z_BTN | A_BTN
            else:
                btn = 0  # release A during 0x03000888 so wall-kick gets clean INPUT_A_PRESSED!
    elif stage == 2:
        # Ride Wall-Kick HARD WEST onto y=2765 step (-1850, 2765, 6750); recover from ledge grab or dive slide!
        if y >= 2755.0 and act in (0x04000440, 0x04000470, 0x04000471, 0x0c000232, 0x0c400201):
            stage = 3
        elif y < 2300.0 and act in (0x04000440, 0x04000470, 0x04000471):
            stage = 0  # retry if missed
        tx, tz = (-3000.0, 6800.0)
        if act in (0x00800345, 0x00880456):  # ACT_LEDGE_GRAB or ACT_DIVE_SLIDE -> A to recover!
            btn = A_BTN if not prev_a else 0
        elif act == 0x03000886 and sj.vel[1] > 0:
            btn = A_BTN
        else:
            btn = 0
    if stage == 3:
        # On SW y=2765 step! Run straight NW at full speed through (-2205, 6298) -> full-speed LJ onto (-2529, 2970, 5980)!
        if x < -2480.0 and y >= 2950.0:
            stage = 4
        else:
            tx, tz = (-2550.0, 5950.0)
            if act in (0x00800345, 0x00880456):
                btn = A_BTN if not prev_a else 0
            elif x <= -2165.0:
                if act == 0x04000440 and sj.fvel >= 26.0: btn = Z_BTN
                elif act == 0x04808459: btn = Z_BTN | A_BTN
                elif act == 0x03000888 and sj.vel[1] > 0: btn = A_BTN
            if y < 2350.0 and act in (0x04000440, 0x04000470):
                stage = 0
    if stage == 4:
        # On RR alcove! Aim at exact hole center (-3431, 5834) and dive from x in (-3000..-2800) so Mario drops right in!
        tx, tz = (-3431.0, 5834.0)
        if -3000.0 < x < -2800.0 and act == 0x04000440:
            btn = B_BTN
        elif act == 0x00880456:
            btn = A_BTN if not prev_a else 0
        elif x < -3500.0 and act == 0x04000440 and not prev_a:
            btn = A_BTN
        else:
            btn = 0
    prev_a = (btn == A_BTN)
    p = steer_to(g, sj, tx, tz, btn)
    g.step_game(p); out.append(p)
if not (sj.level == 15 and read_i16(g, AS_TMR_OFF) >= 10):
    print(f"  WMotR->RR climb debug: L{sj.level}A{sj.area} stage={stage} pos=({sj.pos[0]:.0f},{sj.pos[1]:.0f},{sj.pos[2]:.0f}) act=0x{sj.action:x}")
    raise RuntimeError("WMotR->RR walk missed L15!")

SF_OFF = C.JP["sSelectionFlags"]
def enter_l15_set_sf_and_exit(g, sj, target_sf):
    """Enter L15A1 from L15A2, toggle sSelectionFlags to target_sf (0 or 4) via Course Pause Menu, and EXIT COURSE cleanly to L6A2 RR exit!"""
    seq = []
    # Press A on L15A2 (at kf==2 so sActSelectorMenuTimer >= 12) -> load L15A1!
    for kf in range(60):
        if sj.level == 15 and sj.area == 1 and sj.action == 0x1924: break
        p = GamePad(A_BTN, 0, 0) if kf == 2 else NEUT
        g.step_game(p); seq.append(p)
    assert sj.level == 15 and sj.area == 1, f"Failed entering L15A1! L{sj.level}A{sj.area}"
    # Wait for landing (ACT_IDLE) + 35f fade-in clear so START opens Course Pause Menu cleanly!
    for _ in range(90):
        g.step_game(NEUT); seq.append(NEUT)
        if sj.action == 0x0c400201: break
    for _ in range(35):
        g.step_game(NEUT); seq.append(NEUT)
    # Open pause menu -> 2x DOWN -> toggle camera RIGHT(0)/LEFT(4) -> UP to EXIT COURSE -> A!
    for p in [GamePad(0x1000, 0, 0), NEUT, NEUT, NEUT, NEUT, NEUT,
              GamePad(0, 0, -127), NEUT, NEUT, NEUT, NEUT, NEUT,
              GamePad(0, 0, -127), NEUT, NEUT, NEUT, NEUT, NEUT]:
        g.step_game(p); seq.append(p)
    sx = 127 if target_sf == 0 else -127
    for p in [GamePad(0, sx, 0), NEUT, NEUT]:
        g.step_game(p); seq.append(p)
    if (read_i16(g, SF_OFF) & 4) != target_sf:
        for p in [GamePad(0, -sx, 0), NEUT, NEUT]:
            g.step_game(p); seq.append(p)
    assert (read_i16(g, SF_OFF) & 4) == target_sf, f"Failed pause_set_sf({target_sf})! got sf={read_i16(g, SF_OFF)}"
    # Close pause menu with START and jump straight off the RR start platform into the void -> warps to L6A2 RR exit!
    for p in [GamePad(0x1000, 0, 0), NEUT]:
        g.step_game(p); seq.append(p)
    for k in range(380):
        if sj.level == 6 and sj.area == 2 and sj.action == 0x0c400201: break
        p = GamePad(A_BTN if (k % 8 == 0) else 0, 127, 0) if sj.level == 15 else NEUT
        g.step_game(p); seq.append(p)
    assert sj.level == 6 and sj.area == 2 and sj.action == 0x0c400201, f"Failed L15 void exit! L{sj.level}A{sj.area} act=0x{sj.action:x} pos={sj.pos}"
    return seq

# Step 2.3b: Flip sf: 4 -> 0 cleanly via L15A1 pause+EXIT COURSE, then dive back into RR hole!
out.extend(enter_l15_set_sf_and_exit(g, sj, 0))
prev_a = False
for _ in range(180):
    if sj.level == 15 and read_i16(g, AS_TMR_OFF) >= 10: break
    if sj.level == 15: g.step_game(NEUT); out.append(NEUT); continue
    x, y, z = sj.pos; act = sj.action; btn = 0
    if -3150.0 < x < -2920.0 and act == 0x04000440 and sj.fvel >= 22.0: btn = B_BTN
    elif x <= -3150.0 and act == 0x04000440 and not prev_a: btn = A_BTN
    elif act == 0x00880456: btn = A_BTN if not prev_a else 0
    prev_a = (btn == A_BTN)
    p = steer_to(g, sj, -3431.0, 5834.0, btn); g.step_game(p); out.append(p)
assert sj.level == 15 and read_i16(g, AS_TMR_OFF) >= 10, f"Failed re-entering RR after sf=0! L{sj.level}A{sj.area}"

# Step 2.3c: V095_RR_S2 (100% verbatim sl_v095_raw[43:] with sf=0 -> rr: 0x71 -> 0x73!)
cur_rr = g.read_memory(AS_INIT_OFF, 1)[0]
for _ in range(max(0, cur_rr - 1)):
    for _ in range(2): g.step_game(GamePad(0, -127, 0)); out.append(GamePad(0, -127, 0))
    for _ in range(2): g.step_game(NEUT); out.append(NEUT)
for kf in range(60):
    if sj.level == 15 and sj.area == 1 and sj.action == 0x1924: break
    p = GamePad(A_BTN, 0, 0) if kf == 0 else NEUT
    g.step_game(p); out.append(p)
for p in sl_v095_raw[43:]:
    g.step_game(p); out.append(p)
    if sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer == 2:
        if (read_stars_bytes(g)[14] & 0x02) == 0x02: break
assert sj.level == 6 and (read_stars_bytes(g)[14] & 0x02) == 0x02, f"Failed V095_RR_S2! L{sj.level}A{sj.area} rr=0x{read_stars_bytes(g)[14]:02x} sf={read_i16(g, SF_OFF)} pos={sj.pos}"
compiled.extend(out)
print(f"  [OK] V095_RR_S2  (dur={len(out)}f) -> cum={len(compiled)}f st={sj.stars} rr=0x{read_stars_bytes(g)[14]:02x} sf={read_i16(g, SF_OFF)}")

# Step 2.4a: V096_RR_S4 (100% verbatim from RR exit -> rr: 0x73 -> 0x7b!)
out = []
for p in sl_v096:
    g.step_game(p); out.append(p)
    if sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer == 2:
        if (read_stars_bytes(g)[14] & 0x08) == 0x08: break
assert sj.level == 6 and (read_stars_bytes(g)[14] & 0x08) == 0x08, f"Failed V096_RR_S4! L{sj.level}A{sj.area} rr=0x{read_stars_bytes(g)[14]:02x}"
compiled.extend(out)
print(f"  [OK] V096_RR_S4  (dur={len(out)}f) -> cum={len(compiled)}f st={sj.stars} rr=0x{read_stars_bytes(g)[14]:02x} sf={read_i16(g, SF_OFF)}")

# Step 2.4b: V098_RR_S3 (100% verbatim from RR exit -> rr: 0x7b -> 0x7f 7/7!)
out = []
for p in sl_v098:
    g.step_game(p); out.append(p)
    if sj.level == 6 and sj.area == 2 and sj.action == 0x192b and sj.action_timer == 2:
        if (read_stars_bytes(g)[14] & 0x04) == 0x04: break
assert sj.level == 6 and (read_stars_bytes(g)[14] & 0x04) == 0x04, f"Failed V098_RR_S3! L{sj.level}A{sj.area} rr=0x{read_stars_bytes(g)[14]:02x}"
compiled.extend(out)
print(f"  [OK] V098_RR_S3  (dur={len(out)}f) -> cum={len(compiled)}f st={sj.stars} rr=0x{read_stars_bytes(g)[14]:02x} sf={read_i16(g, SF_OFF)}")

# Step 2.4c: Restore sf: 0 -> 4 cleanly via sl_v096[:316] -> L15A1 pause+EXIT COURSE -> lands at L6A2 RR exit ACT_IDLE with sf=4!
out = []
for p in sl_v096[:316]:
    g.step_game(p); out.append(p)
    if sj.level == 15 and read_i16(g, AS_TMR_OFF) >= 10: break
out.extend(enter_l15_set_sf_and_exit(g, sj, 4))
compiled.extend(out)
print(f"  [OK] RR_sf4_exit (dur={len(out)}f) -> cum={len(compiled)}f st={sj.stars} rr=0x{read_stars_bytes(g)[14]:02x} sf={read_i16(g, SF_OFF)}")

# Step 2.5: Walk upper balcony RR (-2805,2970,5886) -> 70-star door (-205, 3174, 3865) -> open door (0x1331)!
# Wait: check exact frame in sl_v107 where door finishes opening (0x1331 -> 0x0c400201 / 0x04808459 around k=295..304)!
g_tmp = gen.create_game(); s_tmp = C.FastState(g_tmp, C.JP)
_, full107 = C.load_m64(f"{ROOT}/runs/old_star_opt/coin100-runner/v107_reconv.m64")
for i in range(147446): g_tmp.step_game(full107[i])
k_door_open = None
for k in range(len(sl_v107)):
    if s_tmp.action == 0x00001331 and k_door_open is None:
        k_door_open = k
    if k_door_open is not None and s_tmp.action != 0x00001331:
        k_door_done = k
        door_done_pos = s_tmp.pos
        break
    g_tmp.step_game(sl_v107[k])
print(f"  Ref V107 70-star door: enter 0x1331 @ k={k_door_open}, exit 0x1331 @ k={k_door_done} pos=({door_done_pos[0]:.1f},{door_done_pos[1]:.1f},{door_done_pos[2]:.1f})")

out = dismiss_idle(g, sj)
saw_door = False
for k in range(300):
    if sj.action == 0x00001331:
        saw_door = True
        g.step_game(NEUT); out.append(NEUT); continue
    if saw_door and sj.action != 0x00001331:
        break
    x, y, z = sj.pos; act = sj.action
    if z > 5420:
        # Step onto NW y=2765 balcony at (-2200, 5400) cleanly without cutting across the center pit!
        btn = Z_BTN if (act == 0x04000440 and sj.fvel > 16.0 and x > -2550) else (Z_BTN | A_BTN if act == 0x04808459 else 0)
        p = steer_to(g, sj, -2180.0, 5350.0, btn)
    elif x < -1350:
        # Walk along NW y=2765 balcony to (-1250, 4750)
        p = steer_to(g, sj, -1250.0, 4750.0, 0)
    elif y < 3120:
        btn = A_BTN if act in (0x04000440, 0x04000470, 0x04000471) else (A_BTN if (act in (0x03000880, 0x03000881, 0x01000882) and sj.vel[1] > 0) else 0)
        p = steer_to(g, sj, -550.0, 4050.0, btn)
    else:
        p = steer_to(g, sj, -205.0, 3600.0, 0)
    g.step_game(p); out.append(p)
assert saw_door, f"Failed reaching 70-star door! pos={sj.pos} act=0x{sj.action:x}"
print(f"  Reached & opened 70-star door! pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x}")

# Walk straight north up the unlocked 70-star stairs (-205, -4500) into the BitS trapdoor -> L21A1 act=0x1932!
for k in range(450):
    if sj.level == 21 and sj.area == 1 and sj.action == 0x1932:
        break
    if sj.level == 21:
        g.step_game(NEUT); out.append(NEUT); continue
    if sj.pos[2] < -2800.0 and abs(sj.pos[0] + 205.0) > 25.0:
        p = steer_to(g, sj, -205.0, -2950.0, 0)
    else:
        btn = A_BTN if (sj.pos[2] < -3050.0 and sj.action == 0x04000440 and k % 15 == 0) else 0
        p = steer_to(g, sj, -205.0, -4500.0, btn)
    g.step_game(p); out.append(p)
assert sj.level == 21 and sj.area == 1 and sj.action == 0x1932, f"Failed reaching BitS L21A1! L{sj.level}A{sj.area} pos={sj.pos} act=0x{sj.action:x}"
print(f"  Entered BitS L21A1! pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) act=0x{sj.action:x} sf={read_i16(g, SF_OFF)} rng=0x{sj.rng:04x}")

# Replay sl_v107[423:] verbatim (BitS:S1 -> BitSPipe -> L34A1 Bowser 3!)
snap_l21 = C.dump_mutable(gen, g)
ok_107 = False
for off in (0, -1, 1, -2, 2):
    C.restore_mutable(gen, g, snap_l21)
    tail107 = []
    if off > 0:
        for _ in range(off): g.step_game(NEUT); tail107.append(NEUT)
    sl_try = sl_v107[423 + (0 if off >= 0 else -off):]
    for p in sl_try:
        g.step_game(p); tail107.append(p)
    if sj.level == 34 and sj.area == 1 and (read_stars_bytes(g)[17] & 0x01) == 0x01:
        ok_107 = True; out.extend(tail107); break
assert ok_107, f"Failed V107_BitS in L21A1! end L{sj.level}A{sj.area} act=0x{sj.action:x} pos={sj.pos}"
compiled.extend(out)
print(f"  [OK] V107_BitS   (dur={len(out)}f, off={off}) -> cum={len(compiled)}f st={sj.stars} bits=0x{read_stars_bytes(g)[17]:02x} -> L{sj.level}A{sj.area} act=0x{sj.action:x}")

# Step 2.6: V108_Bowser3 via live LockstepSession against US 7310M -> GRAND STAR (0x1909)!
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
v108_pads = list(sess.jp_pads)
compiled.extend(v108_pads)
print(f"  [OK] V108_Bowser3 (dur={len(v108_pads)}f) -> cum={len(compiled)}f GRAND STAR (0x{sj.action:x})!!")

out_grand = f"{OUT_DIR}/fast_3f_r2_v102_v105_chain.m64"
C.save_m64(out_grand, hdr_m, compiled)
fix_jp_header(out_grand)

# Independent Continuous Frame-0 JP WASM Verification of fast_3f_r2_v102_v105_chain.m64!
print(f"\n=== Independent Frame-0 JP WASM Replay of {out_grand} ({len(compiled)}f) ===")
gv = gen.create_game(); sv = C.FastState(gv, C.JP)
for p in compiled: gv.step_game(p)
sbv = read_stars_bytes(gv)
passed = (
    sv.stars == 106 and sbv[14] == 0x7f and sbv[13] == 0x7f and
    (sbv[22] & 0x01) == 0x01 and (sbv[17] & 0x01) == 0x01 and
    sv.level == 34 and sv.area == 1 and sv.action == 0x00001909
)
print(f"  FRAME-0 VERIFIED = {passed} | total={len(compiled):,}f (vs fast_3f 168,470f: {len(compiled)-168470:+d}f!)")
print(f"  Stars={sv.stars} | RR=0x{sbv[14]:02x} TTC=0x{sbv[13]:02x} WMotR=0x{sbv[22]:02x} BitS=0x{sbv[17]:02x} | L{sv.level}A{sv.area} act=0x{sv.action:08x} rng=0x{sv.rng:04x}")
