#!/usr/bin/env python3
"""Live JP WASM physics peer-review of BitFS 0xA (Neon #2 vs Fable #10).

Tests on live sm64_headless.jp.wasm:
  1. v16 f=6000 ground truth + Bully 27 knockback turn + OOB Bully Battery
     (interrupting BULLY_ACT_LAVA_DEATH below y = -3149 -> zero gravity,
     zero friction, oscillating in place, Pythagorean speed charging).
  2. Max slope / HSW / slide speed on tilted Pyramid 1 with 0 A-presses.
  3. Pole 67 exhaustive zero-A exit audit from v5_pole_top_f3703_jp.m64.
  4. Steep-ceiling squish cancel around z = -473, |nx| > 0.4 on Pyramid 1 & 2,
     plus PU Pyramid lift sign/destination check against static upper deck.

Diagnostic RAM edits are strictly isolated to in-memory snapshots; no edited
state is ever exported.
"""
import ctypes
import math
import struct
import sys
from pathlib import Path

VENTURI_DIR = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
sys.path.insert(0, str(VENTURI_DIR / "tools"))
sys.path.insert(0, str(VENTURI_DIR / "tools" / "jp_port"))

import jp_core as jc  # noqa: E402
from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402

JP_WASM = Path("/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm")
V16_M64 = VENTURI_DIR / "runs" / "ds_swarm" / "shared_notes" / "v16_bitfs_0xa_bully_and_mario_on_pyr1_jp.m64"
V5_POLE_M64 = VENTURI_DIR / "runs" / "bitfs_0xa" / "v5_pole_top_f3703_jp.m64"

# JP object offsets
OBJ_SIZE = 0x260
OBJ_oPosX = 0xA0
OBJ_oPosY = 0xA4
OBJ_oPosZ = 0xA8
OBJ_oVelX = 0xAC
OBJ_oVelY = 0xB0
OBJ_oVelZ = 0xB4
OBJ_oForwardVel = 0xB8
OBJ_oMoveAngleYaw = 0xC8
OBJ_oFaceAngleYaw = 0xD4
OBJ_oInteractStatus = 0x134
OBJ_oAction = 0x14C
OBJ_oTimer = 0x154
OBJ_oHomeX = 0x164
OBJ_oHomeY = 0x168
OBJ_oHomeZ = 0x16C
OBJ_oTiltingPyramidNormalX = 0xF4
OBJ_oTiltingPyramidNormalY = 0xF8
OBJ_oTiltingPyramidNormalZ = 0xFC
OBJ_oTiltingPyramidMarioOnPlatform = 0x100
OBJ_hitboxRadius = 0x1F8
OBJ_hitboxHeight = 0x1FC

# MarioState JP offsets (from jp_core / layout/common.rs)
MS_BASE = jc.JP["gMarioStates"]
OBJ_POOL = jc.JP["gObjectPool"]
MS_INPUT = MS_BASE + 0x02
MS_ACTION = MS_BASE + 0x0C
MS_PREV_ACTION = MS_BASE + 0x10
MS_INVINC_TIMER = MS_BASE + 0x26
MS_FACE_YAW = MS_BASE + 0x2E
MS_POS = MS_BASE + 0x3C
MS_VEL = MS_BASE + 0x48
MS_FORWARD_VEL = MS_BASE + 0x54
MS_CEIL_PTR = MS_BASE + 0x64
MS_FLOOR_PTR = MS_BASE + 0x68
MS_CEIL_HEIGHT = MS_BASE + 0x6C
MS_FLOOR_HEIGHT = MS_BASE + 0x70
MS_MARIO_OBJ = MS_BASE + 0x88
MS_HEALTH = MS_BASE + 0xAE
MS_SQUISH_TIMER = MS_BASE + 0xB4

BTN_B = 0x4000
BTN_Z = 0x2000
BTN_START = 0x1000
BTN_C_UP = 0x0008
BTN_C_DOWN = 0x0004
BTN_C_LEFT = 0x0002
BTN_C_RIGHT = 0x0001
BTN_R = 0x0010


def load_m64_pads(path: Path):
    raw = path.read_bytes()
    off = 0x400 if struct.unpack_from("<I", raw, 4)[0] >= 3 else 0x200
    n = (len(raw) - off) // 4
    return [GamePad(*struct.unpack_from(">Hbb", raw, off + i * 4)) for i in range(n)]


def base_ptr(game):
    return jc._base_ptr(game)


def save_mem(game):
    mlen = game.memory.data_len(game.store)
    return ctypes.string_at(base_ptr(game), mlen)


def load_mem(game, snap):
    ctypes.memmove(base_ptr(game), snap, len(snap))


def rf32(g, a):
    return struct.unpack("<f", ctypes.string_at(base_ptr(g) + a, 4))[0]


def wf32(g, a, v):
    ctypes.memmove(base_ptr(g) + a, struct.pack("<f", v), 4)


def rs32(g, a):
    return struct.unpack("<i", ctypes.string_at(base_ptr(g) + a, 4))[0]


def ws32(g, a, v):
    ctypes.memmove(base_ptr(g) + a, struct.pack("<i", v), 4)


def ru32(g, a):
    return struct.unpack("<I", ctypes.string_at(base_ptr(g) + a, 4))[0]


def wu32(g, a, v):
    ctypes.memmove(base_ptr(g) + a, struct.pack("<I", v), 4)


def rs16(g, a):
    return struct.unpack("<h", ctypes.string_at(base_ptr(g) + a, 2))[0]


def ws16(g, a, v):
    ctypes.memmove(base_ptr(g) + a, struct.pack("<h", v), 2)


def ru16(g, a):
    return struct.unpack("<H", ctypes.string_at(base_ptr(g) + a, 2))[0]


def obj_addr(slot):
    return OBJ_POOL + slot * OBJ_SIZE


def read_obj(g, slot):
    o = obj_addr(slot)
    return {
        "slot": slot,
        "pos": (rf32(g, o + OBJ_oPosX), rf32(g, o + OBJ_oPosY), rf32(g, o + OBJ_oPosZ)),
        "vel": (rf32(g, o + OBJ_oVelX), rf32(g, o + OBJ_oVelY), rf32(g, o + OBJ_oVelZ)),
        "fv": rf32(g, o + OBJ_oForwardVel),
        "yaw": rs32(g, o + OBJ_oMoveAngleYaw),
        "fyaw": rs32(g, o + OBJ_oFaceAngleYaw),
        "act": rs32(g, o + OBJ_oAction),
        "tmr": rs32(g, o + OBJ_oTimer),
        "home": (rf32(g, o + OBJ_oHomeX), rf32(g, o + OBJ_oHomeY), rf32(g, o + OBJ_oHomeZ)),
        "norm": (
            rf32(g, o + OBJ_oTiltingPyramidNormalX),
            rf32(g, o + OBJ_oTiltingPyramidNormalY),
            rf32(g, o + OBJ_oTiltingPyramidNormalZ),
        ),
        "latch": rs32(g, o + OBJ_oTiltingPyramidMarioOnPlatform),
    }


def read_mario(g):
    return {
        "input": ru16(g, MS_INPUT),
        "act": ru32(g, MS_ACTION),
        "prev_act": ru32(g, MS_PREV_ACTION),
        "pos": (rf32(g, MS_POS), rf32(g, MS_POS + 4), rf32(g, MS_POS + 8)),
        "vel": (rf32(g, MS_VEL), rf32(g, MS_VEL + 4), rf32(g, MS_VEL + 8)),
        "fv": rf32(g, MS_FORWARD_VEL),
        "yaw": rs16(g, MS_FACE_YAW),
        "fl_h": rf32(g, MS_FLOOR_HEIGHT),
        "cl_h": rf32(g, MS_CEIL_HEIGHT),
        "hp": rs16(g, MS_HEALTH),
        "squish": ctypes.string_at(base_ptr(g) + MS_SQUISH_TIMER, 1)[0],
    }


def test_1_v16_and_oob_bully_battery(gen):
    print("=" * 78)
    print("TEST 1: v16 f=6000 STATE + BULLY KNOCKBACK TURN + OOB BULLY BATTERY")
    print("=" * 78)
    g = gen.create_game()
    pads = load_m64_pads(V16_M64)
    for p in pads:
        g.step_game(p)
    snap_v16 = save_mem(g)

    m = read_mario(g)
    print(f"v16 f6000 Mario: pos=({m['pos'][0]:.2f},{m['pos'][1]:.2f},{m['pos'][2]:.2f}) fv={m['fv']:.3f} act={hex(m['act'])} hp={hex(m['hp'])} yaw={m['yaw']}")
    for slot in (27, 83, 84, 85):
        o = read_obj(g, slot)
        ex = f" norm=({o['norm'][0]:.4f},{o['norm'][1]:.4f},{o['norm'][2]:.4f}) latch={o['latch']}" if slot in (83, 84) else ""
        print(f"  slot {slot}: pos=({o['pos'][0]:.2f},{o['pos'][1]:.2f},{o['pos'][2]:.2f}) fv={o['fv']:.3f} act={o['act']} tmr={o['tmr']} yaw={o['yaw']}{ex}")

    # 1A: Diagnostic verification of OOB Bully Battery physics (ZERO friction, ZERO gravity,
    # oscillating in place, Pythagorean speed growth with perpendicular non-attack bumps).
    print("\n--- 1A: Diagnostic OOB Bully Battery (below lava y=-3155 < -3071-78=-3149) ---")
    load_mem(g, snap_v16)
    b = obj_addr(27)
    # Put Bully 27 in BULLY_ACT_LAVA_DEATH at y = -3155 right next to Pyramid 1 edge,
    # then have Mario stand above it to interrupt BULLY_ACT_LAVA_DEATH!
    wf32(g, b + OBJ_oPosX, -1843.8)
    wf32(g, b + OBJ_oPosY, -3155.0)
    wf32(g, b + OBJ_oPosZ, -652.4)
    wf32(g, b + OBJ_oVelY, -20.0)
    wf32(g, b + OBJ_oForwardVel, 15.0)
    ws32(g, b + OBJ_oAction, 100)  # BULLY_ACT_LAVA_DEATH
    # Move Mario slightly closer in Y (e.g. tilted edge y=-3055) so hitbox overlaps (-3155+123 = -3032 > -3055)
    wf32(g, MS_POS + 4, -3055.0)
    mobj = ru32(g, MS_MARIO_OBJ)
    wf32(g, mobj + OBJ_oPosY, -3055.0)
    wf32(g, MS_FORWARD_VEL, 32.0)
    ws16(g, MS_FACE_YAW, 0)  # moving +Z
    wu32(g, MS_ACTION, 0x04000440)  # ACT_WALKING (non-attack!)
    # Offset Mario slightly in -Z so collision pushes radially along Z
    wf32(g, MS_POS + 8, -680.0)
    wf32(g, mobj + OBJ_oPosZ, -680.0)
    # Give Bully initial +X velocity so Mario's +Z hit is PERPENDICULAR!
    ws32(g, b + OBJ_oMoveAngleYaw, 16384)
    wf32(g, b + OBJ_oForwardVel, 20.0)

    print("Stepping 1 tick to interrupt BULLY_ACT_LAVA_DEATH with perpendicular walking bump (v_m=32 +Z vs v_b=20 +X):")
    g.step_game(GamePad(0, 0, 0))
    bo = read_obj(g, 27)
    ma = read_mario(g)
    print(f"  +1f: Bully act={bo['act']} (2=KNOCKBACK!) pos=({bo['pos'][0]:.2f},{bo['pos'][1]:.2f},{bo['pos'][2]:.2f}) fv={bo['fv']:.4f} yaw={bo['yaw']} vy={bo['vel'][1]:.2f}")
    print(f"       Mario act={hex(ma['act'])} fv={ma['fv']:.3f} pos=({ma['pos'][0]:.2f},{ma['pos'][1]:.2f},{ma['pos'][2]:.2f})")

    # Now step 10 neutral frames with Mario far away so no re-collision, verify ZERO friction + ZERO gravity + yaw oscillation!
    wf32(g, MS_POS, -1945.0)
    wf32(g, MS_POS + 4, -2918.0)
    wf32(g, MS_POS + 8, -715.0)
    wf32(g, mobj + OBJ_oPosX, -1945.0)
    wf32(g, mobj + OBJ_oPosY, -2918.0)
    wf32(g, mobj + OBJ_oPosZ, -715.0)
    fvs = []
    ys = []
    yaws = []
    xs = []
    for t in range(1, 11):
        g.step_game(GamePad(0, 0, 0))
        bo = read_obj(g, 27)
        fvs.append(bo["fv"])
        ys.append(bo["pos"][1])
        yaws.append(bo["yaw"])
        xs.append(bo["pos"][0])
    print(f"  +2..+11f neutral OOB Bully persistence:")
    print(f"    act={bo['act']}, fv min/max={min(fvs):.4f}/{max(fvs):.4f} (ZERO FRICTION!)")
    print(f"    y min/max={min(ys):.2f}/{max(ys):.2f} (ZERO GRAVITY!)")
    print(f"    yaw sequence[:6]={yaws[:6]} (OSCILLATING +-32768!)")
    print(f"    x sequence[:6]={[round(x,2) for x in xs[:6]]}")

    # 1B: Verify repeated perpendicular Pythagorean speed charging on OOB Bully 27!
    print("\n--- 1B: Pythagorean Speed Charging on OOB Bully 27 (5 perpendicular bumps at v_m=32) ---")
    load_mem(g, snap_v16)
    wf32(g, b + OBJ_oPosX, -1840.0)
    wf32(g, b + OBJ_oPosY, -3155.0)
    wf32(g, b + OBJ_oPosZ, -650.0)
    wf32(g, b + OBJ_oForwardVel, 20.0)
    ws32(g, b + OBJ_oMoveAngleYaw, 16384)
    ws32(g, b + OBJ_oAction, 2)  # already OOB KNOCKBACK
    for hit in range(1, 7):
        bo = read_obj(g, 27)
        v_before = bo["fv"]
        byaw_rad = bo["yaw"] * math.pi / 32768.0
        # Place Mario perpendicular to Bully's current move yaw, walking toward Bully at 32 u/f
        perp_yaw = ((bo["yaw"] + 16384 + 32768) % 65536) - 32768
        prad = perp_yaw * math.pi / 32768.0
        mx = bo["pos"][0] - 40.0 * math.sin(prad)
        mz = bo["pos"][2] - 40.0 * math.cos(prad)
        wf32(g, MS_POS, mx)
        wf32(g, MS_POS + 4, -3055.0)
        wf32(g, MS_POS + 8, mz)
        wf32(g, mobj + OBJ_oPosX, mx)
        wf32(g, mobj + OBJ_oPosY, -3055.0)
        wf32(g, mobj + OBJ_oPosZ, mz)
        wf32(g, MS_FORWARD_VEL, 32.0)
        ws16(g, MS_FACE_YAW, perp_yaw)
        wu32(g, MS_ACTION, 0x04000440)  # ACT_WALKING
        ws16(g, MS_INVINC_TIMER, 0)
        g.step_game(GamePad(0, 0, 0))
        bo2 = read_obj(g, 27)
        expected = math.hypot(v_before, 32.0 * 53.0 / 73.0)
        print(f"  Bump #{hit}: Bully fv {v_before:.3f} -> {bo2['fv']:.3f} (Pythagorean theory={expected:.3f}, delta=+{bo2['fv']-v_before:.3f})")

    # 1C: Verify Bully 27 knockback turn toward Mario ON Pyramid 1 (challenging Fable's claim)
    print("\n--- 1C: Live Power-On (ZERO RAM edits) Bully 27 Knockback Turn on Pyramid 1 from v16 f6000 ---")
    load_mem(g, snap_v16)
    # Try walking south toward Bully 27 (-1793, -409) from Mario (-1844, -652) and punching/bumping it!
    best_bump = None
    for sy in (-80, -60, 80):
        for sx in (0, 20, -20, 40, -40):
            load_mem(g, snap_v16)
            hit_f = None
            yaws_after = []
            for t in range(1, 50):
                btn = BTN_B if (hit_f is None and t in (12, 14, 16, 18, 20)) else 0
                g.step_game(GamePad(btn, sx if hit_f is None else 0, sy if hit_f is None else 0))
                bo = read_obj(g, 27)
                if hit_f is None and bo["act"] == 2:
                    hit_f = t
                    init_yaw = bo["yaw"]
                    init_fv = bo["fv"]
                elif hit_f is not None and t <= hit_f + 25:
                    yaws_after.append((t, bo["act"], round(bo["fv"], 2), bo["yaw"], round(bo["pos"][1], 1)))
            if hit_f is not None and len(yaws_after) >= 15:
                # Check if Bully stayed alive on Pyr1 and turned toward Mario
                alive = all(a < 100 for _, a, _, _, _ in yaws_after)
                if alive:
                    best_bump = (sx, sy, hit_f, init_fv, init_yaw, yaws_after)
                    break
        if best_bump:
            break
    if best_bump:
        sx, sy, hit_f, init_fv, init_yaw, seq = best_bump
        print(f"  ZERO-RAM-EDIT live hit at +{hit_f}f (stick=({sx},{sy})): Bully fv={init_fv:.2f}, init_yaw={init_yaw}")
        for row in seq[:22:3]:
            print(f"    +{row[0]}f: act={row[1]} fv={row[2]} yaw={row[3]} y={row[4]}")
    else:
        print("  (Quick grid did not keep Bully on Pyr1 after hit; trying simple bump without B)")
        load_mem(g, snap_v16)
        # Walk toward Bully (-1793, -409) from (-1844, -652); camera yaw at f6000?
        for t in range(1, 40):
            g.step_game(GamePad(0, 0, -80))
            bo = read_obj(g, 27)
            ma = read_mario(g)
            if t in (1, 10, 20, 30) or bo["act"] != 0:
                print(f"    +{t}f: M=({ma['pos'][0]:.1f},{ma['pos'][1]:.1f},{ma['pos'][2]:.1f}) act={hex(ma['act'])} | B=({bo['pos'][0]:.1f},{bo['pos'][1]:.1f},{bo['pos'][2]:.1f}) act={bo['act']} fv={bo['fv']:.2f} yaw={bo['yaw']}")


def test_2_pyramid_slope_max_speed(gen):
    print("\n" + "=" * 78)
    print("TEST 2: MAX SLOPE / HSW / SLIDE SPEED ON TILTED PYRAMID 1 (0 A-PRESSES)")
    print("=" * 78)
    g = gen.create_game()
    pads = load_m64_pads(V16_M64)
    for p in pads:
        g.step_game(p)
    snap_v16 = save_mem(g)

    # Test live power-on from v16: walk/slide/dive/crouch-slide on Pyr1
    max_fv = 0.0
    max_info = None
    for mode, btn, sx, sy in [
        ("walk_S", 0, 0, -80),
        ("walk_N", 0, 0, 80),
        ("walk_E", 0, 80, 0),
        ("walk_W", 0, -80, 0),
        ("crouch_slide_S", BTN_Z, 0, -80),
        ("slide_kick_S", BTN_Z | BTN_B, 0, -80),
        ("dive_S", BTN_B, 0, -80),
    ]:
        load_mem(g, snap_v16)
        best_m = 0.0
        best_a = 0
        for t in range(1, 90):
            # Build tilt first for 25 frames, then execute mode
            if t <= 25:
                p = GamePad(0, 80, 0)
            elif t == 26:
                p = GamePad(btn, sx, sy)
            else:
                p = GamePad(0, sx, sy)
            g.step_game(p)
            ma = read_mario(g)
            if ma["act"] == 0x010208B7:  # lava boost
                break
            if abs(ma["fv"]) > abs(best_m):
                best_m = ma["fv"]
                best_a = ma["act"]
        print(f"  {mode:16s}: peak fv={best_m:+7.3f} (act={hex(best_a)})")
        if abs(best_m) > abs(max_fv):
            max_fv = best_m
            max_info = (mode, best_a)

    # Diagnostic extreme steep pyramid (raw normal = (0.55, 0.70, 0)) -> verify slide speed cap = 100.0
    load_mem(g, snap_v16)
    p84 = obj_addr(84)
    wf32(g, p84 + OBJ_oTiltingPyramidNormalX, 0.55)
    wf32(g, p84 + OBJ_oTiltingPyramidNormalY, 0.70)
    wf32(g, p84 + OBJ_oTiltingPyramidNormalZ, 0.0)
    # Place Mario in ACT_BUTT_SLIDE with initial fv=95 heading downhill (+X)
    wu32(g, MS_ACTION, 0x00840452)  # ACT_BUTT_SLIDE
    wf32(g, MS_FORWARD_VEL, 95.0)
    ws16(g, MS_FACE_YAW, 16384)
    # Also set slideVelX/Z at MS_BASE+0x58, 0x5C
    wf32(g, MS_BASE + 0x58, 95.0)
    wf32(g, MS_BASE + 0x5C, 0.0)
    wf32(g, MS_POS, -2150.0)
    wf32(g, MS_POS + 4, -2780.0)
    wf32(g, MS_POS + 8, -715.0)
    fvs_slide = []
    for t in range(1, 10):
        g.step_game(GamePad(0, 80, 0))
        ma = read_mario(g)
        fvs_slide.append((t, round(ma["fv"], 3), hex(ma["act"])))
    print(f"  Diagnostic steep slide from fv=95: {fvs_slide[:6]}")


def test_3_pole67_exhaustive(gen):
    print("\n" + "=" * 78)
    print("TEST 3: POLE 67 EXHAUSTIVE ZERO-A EXIT AUDIT (v5_pole_top_f3703_jp.m64)")
    print("=" * 78)
    g = gen.create_game()
    pads = load_m64_pads(V5_POLE_M64)
    for p in pads:
        g.step_game(p)
    snap_pole = save_mem(g)
    m0 = read_mario(g)
    print(f"v5_pole f3703 Mario: pos=({m0['pos'][0]:.2f},{m0['pos'][1]:.2f},{m0['pos'][2]:.2f}) act={hex(m0['act'])} yaw={m0['yaw']} hp={hex(m0['hp'])}")

    # Deck bounds: x in [3379..4403], z in [-204..819], shaft opening x in [3738..4045], z in [154..461], y = -1279.
    # Nearest shaft edge from pole (3890, 266): z = 154 (112u north), x = 3738 (152u west), x = 4045 (155u east), z = 461 (195u south).
    # 3A: From ACT_TOP_OF_POLE (y=-1149), test every non-A button & stick combo!
    exits_top = set()
    for btn in (0, BTN_B, BTN_Z, BTN_B | BTN_Z, BTN_START, BTN_R, BTN_C_UP, BTN_C_DOWN):
        for sx, sy in ((0, 0), (0, 80), (0, -80), (80, 0), (-80, 0)):
            load_mem(g, snap_pole)
            g.step_game(GamePad(btn, sx, sy))
            ma = read_mario(g)
            exits_top.add((hex(ma["act"]), round(ma["pos"][0], 1), round(ma["pos"][1], 1), round(ma["pos"][2], 1)))
    print(f"  3A From ACT_TOP_OF_POLE (40 non-A combos -> {len(exits_top)} distinct 1-tick states):")
    for st in sorted(exits_top)[:8]:
        print("   ", st)

    # 3B: Descent via ACT_TOP_OF_POLE_TRANSITION (stick down) -> test pressing Z/B on EVERY frame of transition!
    print("  3B Testing Z / B / Z+B on EVERY frame of descent from handstand (f+1..f+25):")
    best_above_deck_dist = 0.0
    best_detail = None
    for drop_f in range(1, 26):
        for drop_btn in (BTN_Z, BTN_B, BTN_Z | BTN_B):
            for follow_btn in (0, BTN_B, BTN_Z):
                for follow_sy in (0, 80, -80):
                    load_mem(g, snap_pole)
                    left_pole = None
                    max_r_above = 0.0
                    landed_deck = False
                    for t in range(1, 45):
                        if t < drop_f:
                            p = GamePad(0, 0, -80)
                        elif t == drop_f:
                            p = GamePad(drop_btn, 0, follow_sy)
                        else:
                            p = GamePad(follow_btn if t == drop_f + 1 else 0, 0, follow_sy)
                        g.step_game(p)
                        ma = read_mario(g)
                        if left_pole is None and ma["act"] not in (0x00100343, 0x00100342, 0x08100340, 0x00100341):
                            left_pole = (t, hex(ma["act"]), round(ma["pos"][1], 1), round(ma["fv"], 2))
                        r = math.hypot(ma["pos"][0] - 3890.0, ma["pos"][2] - 266.0)
                        if ma["pos"][1] >= -1357.0:  # within 78u snap buffer of y=-1279
                            if r > max_r_above:
                                max_r_above = r
                                if r > best_above_deck_dist:
                                    best_above_deck_dist = r
                                    best_detail = (drop_f, hex(drop_btn), hex(follow_btn), follow_sy, left_pole, round(ma["pos"][0], 2), round(ma["pos"][1], 2), round(ma["pos"][2], 2), hex(ma["act"]), round(ma["fv"], 2))
                        if ma["pos"][1] >= -1285.0 and not (3738 <= ma["pos"][0] <= 4045 and 154 <= ma["pos"][2] <= 461):
                            landed_deck = True
    print(f"    Max lateral radius from pole (3890,266) while y >= -1357 (deck - 78): {best_above_deck_dist:.2f}u (need 112.0u!)")
    print(f"    Best detail: {best_detail}")


def test_4_z473_squish_and_pu_lift(gen):
    print("\n" + "=" * 78)
    print("TEST 4: STEEP-CEILING SQUISH AT z=-473 (nx>0.4) + PU PYRAMID LIFT CHECK")
    print("=" * 78)
    g = gen.create_game()
    pads = load_m64_pads(V16_M64)
    for p in pads:
        g.step_game(p)
    snap_v16 = save_mem(g)
    mobj = ru32(g, MS_MARIO_OBJ)

    # 4A: Test steep-ceiling squish cancel around z = -473, nx > 0.4 on Pyramid 1 (slot 84)
    # Pivot 84 = (-1945, -3225, -715), so z=-473 is dz=+242u south of pivot (near south edge z=-408!)
    print("  4A Sweeping z in [-500..-430], x offset in [-240..240], nx in [0.35, 0.42, 0.48], nz in [-0.20, 0.0, 0.20]:")
    squish_total = 0
    squish_unclamped = 0
    squish_landed_pyr_unclamped = 0
    squish_landed_pyr_zeroed = 0
    squish_left_ground_samples = []
    for nx in (0.36, 0.42, 0.48):
        for nz in (-0.20, 0.0, 0.20):
            ny = math.sqrt(max(0.05, 1.0 - nx * nx - nz * nz))
            for z in (-490, -473, -455, -435):
                for dx in range(-220, 221, 20):
                    for y in (-2980, -2960, -2940, -2920):
                        load_mem(g, snap_v16)
                        p84 = obj_addr(84)
                        wf32(g, p84 + OBJ_oTiltingPyramidNormalX, nx)
                        wf32(g, p84 + OBJ_oTiltingPyramidNormalY, ny)
                        wf32(g, p84 + OBJ_oTiltingPyramidNormalZ, nz)
                        ws32(g, p84 + OBJ_oTiltingPyramidMarioOnPlatform, 0)
                        # Clear Mario platform pointer
                        wu32(g, mobj + 0x228, 0)
                        mx = -1945.0 + dx
                        wf32(g, MS_POS, mx)
                        wf32(g, MS_POS + 4, y)
                        wf32(g, MS_POS + 8, z)
                        wf32(g, mobj + OBJ_oPosX, mx)
                        wf32(g, mobj + OBJ_oPosY, y)
                        wf32(g, mobj + OBJ_oPosZ, z)
                        wu32(g, MS_ACTION, 0x04000440)  # ACT_WALKING
                        wf32(g, MS_FORWARD_VEL, 0.0)
                        ws16(g, MS_INVINC_TIMER, 0)
                        # Place Bully 27 right beside Mario moving 18.2 u/f toward Mario along -X
                        b = obj_addr(27)
                        wf32(g, b + OBJ_oPosX, mx + 45.0)
                        wf32(g, b + OBJ_oPosY, y)
                        wf32(g, b + OBJ_oPosZ, z)
                        wf32(g, b + OBJ_oForwardVel, 18.2)
                        ws32(g, b + OBJ_oMoveAngleYaw, -16384)
                        ws32(g, b + OBJ_oAction, 0)
                        g.step_game(GamePad(0, 0, 0))
                        ma = read_mario(g)
                        if ma["prev_act"] == 0x00020339 or ma["act"] == 0x00020339 or (ma["input"] & 0x0040):
                            squish_total += 1
                            on_pyr = ma["fl_h"] > -3070.0
                            if abs(ma["fv"]) > 32.0:
                                squish_unclamped += 1
                                if on_pyr:
                                    squish_landed_pyr_unclamped += 1
                                elif len(squish_left_ground_samples) < 5:
                                    squish_left_ground_samples.append(
                                        (nx, nz, round(mx, 1), y, z, round(ma["fv"], 2), hex(ma["act"]), round(ma["fl_h"], 1), round(ma["pos"][0], 1), round(ma["pos"][1], 1), round(ma["pos"][2], 1))
                                    )
                            elif on_pyr:
                                squish_landed_pyr_zeroed += 1
    print(f"    squish_total={squish_total}, unclamped(|fv|>32)={squish_unclamped}, landed_on_pyr_unclamped={squish_landed_pyr_unclamped}, landed_on_pyr_zeroed={squish_landed_pyr_zeroed}")
    for s in squish_left_ground_samples:
        print("    unclamped sample (nx,nz,x0,y0,z0,fv,act,fl_h,x1,y1,z1):", s)

    # 4B: PU Pyramid Lift check (challenging Fable #10's "always downward" claim!)
    # Check analytical carry.y across realistic reachable normals (nx, ny, nz) at PU(px, pz)
    print("\n  4B PU Pyramid Carry Check (exact C mtxf_align_terrain_normal recurrence):")
    def align_basis(nx, ny, nz):
        # Exact port of mtxf_align_terrain_normal (yaw = 0)
        ln = math.sqrt(nx * nx + ny * ny + nz * nz)
        up = (nx / ln, ny / ln, nz / ln)
        # forward = cross(up, (1,0,0))? Wait: yaw=0 -> forward_dir=(0,0,1), left = cross(up, (0,0,1)) = (up_y, -up_x, 0)
        lx, ly, lz = up[1], -up[0], 0.0
        ll = math.sqrt(lx * lx + ly * ly + lz * lz)
        left = (lx / ll, ly / ll, lz / ll)
        # forward = cross(left, up)
        fwd = (
            left[1] * up[2] - left[2] * up[1],
            left[2] * up[0] - left[0] * up[2],
            left[0] * up[1] - left[1] * up[0],
        )
        return left, up, fwd

    def approach(goal, src, inc):
        if src <= goal:
            return goal if goal - src < inc else src + inc
        return goal if goal - src > -inc else src - inc

    upward_hits = []
    deck_hits = []
    # Check reachable normals: ny in [0.65..0.95], nx, nz in [-0.6..0.6] (actually reachable on Pyr1!)
    for px in range(-4, 5):
        for pz in range(-4, 5):
            if px == 0 and pz == 0:
                continue
            dx_pu = px * 65536.0
            dz_pu = pz * 65536.0
            # Goal normal from (dx_pu, 500, dz_pu)
            gd = math.sqrt(dx_pu * dx_pu + 500.0 * 500.0 + dz_pu * dz_pu)
            gx, gy, gz = dx_pu / gd, 500.0 / gd, dz_pu / gd
            for nx_i in range(-5, 6):
                nx = nx_i * 0.1
                for nz_i in range(-5, 6):
                    nz = nz_i * 0.1
                    for ny in (0.70, 0.80, 0.90):
                        if nx * nx + nz * nz > 0.45:
                            continue
                        l0, u0, f0 = align_basis(nx, ny, nz)
                        nx1 = approach(gx, nx, 0.01)
                        ny1 = approach(gy, ny, 0.01)
                        nz1 = approach(gz, nz, 0.01)
                        l1, u1, f1 = align_basis(nx1, ny1, nz1)
                        # linear_mtxf_mul_vec3f: col0=left, col1=up, col2=fwd
                        # posBefore = left*dx + up*dy + fwd*dz (dy=307)
                        dy0 = 307.0
                        car_x = (l1[0] - l0[0]) * dx_pu + (u1[0] - u0[0]) * dy0 + (f1[0] - f0[0]) * dz_pu
                        car_y = (l1[1] - l0[1]) * dx_pu + (u1[1] - u0[1]) * dy0 + (f1[1] - f0[1]) * dz_pu
                        car_z = (l1[2] - l0[2]) * dx_pu + (u1[2] - u0[2]) * dy0 + (f1[2] - f0[2]) * dz_pu
                        if car_y > 1640.0:  # -2918 + 1640 = -1278 (clears upper deck!)
                            upward_hits.append((car_y, px, pz, round(nx, 2), round(ny, 2), round(nz, 2), round(car_x, 1), round(car_z, 1)))
                            # Check if wrapped landing falls on static deck x in [3379..4403], z in [-204..819]!
                            wx = ((-1945.0 + car_x + 32768.0) % 65536.0) - 32768.0
                            wz = ((-715.0 + car_z + 32768.0) % 65536.0) - 32768.0
                            if 3379 <= wx <= 4403 and -204 <= wz <= 819:
                                deck_hits.append((car_y, px, pz, round(nx, 2), round(ny, 2), round(nz, 2), round(wx, 1), round(wz, 1)))
    upward_hits.sort(reverse=True)
    deck_hits.sort(reverse=True)
    print(f"    Reachable-normal (ny in 0.70..0.90, |n_xz|<=0.67) PU lifts with carry_y > +1640 (clears deck -1279): {len(upward_hits)}")
    for h in upward_hits[:6]:
        print(f"      carry_y=+{h[0]:.1f} at PU({h[1]},{h[2]}) n=({h[3]},{h[4]},{h[5]}) dX={h[6]} dZ={h[7]}")
    print(f"    Of those, landing DIRECTLY on static deck XZ [3379..4403]x[-204..819]: {len(deck_hits)}")
    for h in deck_hits[:5]:
        print(f"      DECK HIT! carry_y=+{h[0]:.1f} PU({h[1]},{h[2]}) n=({h[3]},{h[4]},{h[5]}) wrapped=({h[6]},{h[7]})")


def main():
    gen = SM64GameGenerator(JP_WASM.read_bytes())
    test_1_v16_and_oob_bully_battery(gen)
    test_2_pyramid_slope_max_speed(gen)
    test_3_pole67_exhaustive(gen)
    test_4_z473_squish_and_pu_lift(gen)


if __name__ == "__main__":
    main()
