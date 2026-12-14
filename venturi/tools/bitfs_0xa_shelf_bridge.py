#!/usr/bin/env python3
"""Deterministic closed-loop zero-A physics controller for BitFS 0xA (JP):
Bridges Bully 27 (and Mario) from the Lower Deck (y = -2457) onto the Track-End Shelf
(x <= 0, y = -2866) from power-on with ZERO A-presses in BitFS and ZERO RAM edits.

Route (branching from v14_bully_dry_ramp_jp.m64 at f4305):
  1. f4305..f4400: Mario loops NW around Bully 27 onto Ramp 2 base and strikes Bully 27
     SSW to (1270, -2457, -373), then B-rollouts cleanly off dive-slide.
  2. f4400..f4473: Mario stages east at (1625, -475) and punches Bully 27 due west (-90 deg)
     so its ~354u flat slide settles cleanly at (1106.3, -2457.0, -436.5).
  3. f4473..f4503: Surgical walking body-bump (NO B-press, mag=95): transfer_bully_speed
     imparts ~14 u/f, sliding Bully 27 only ~55u west to (1051.9, -2457.0, -447.4).
  4. f4503..f4542: Mario stages NE of Bully 27 and executes a 1f-Z crouch-slide + 1f-B
     slide-kick at yaw=-78 deg, sending Bully 27 off the SW Lower Deck edge (979.7, -2469, -382.4)
     at fv=38.48 u/f.
  5. f4542..f4601: Mario holds at (1122.3, -2457.0, -349.5) so dist(Mario, Sink81) < 1000
     (keeping Sinking Platform 81's dynamic collision loaded!). Bully 27 falls 15 ticks,
     bounces off Sinking Platform 81's western slope at (411.5, -3030.1, -302.6) with vy=+34.0 u/f,
     clears the shelf east wall, snaps onto the Track-End Shelf at f4572 (-10.8, -2860.0, -233.0),
     and recovers alive at f4601 (-165.74, -2866.0, -208.84, act=1)!
  6. (Optional --with-mario, branching from f4578): Mario runs west off the Lower Deck onto
     Sinking Platform 81, takes 1 lava boost (hp 0x580 -> 0x280), and lands alive walking on
     the Track-End Shelf at f4726 (-252.75, -2866.0, 360.0) alongside Bully 27 (-26.8, -2866, -177.2),
     12 frames before Track 85 arrives at its east reversal (-609.3, -3072.0, 0.0) at f4738!
"""
import argparse
import ctypes
import hashlib
import math
import struct
import sys
from pathlib import Path

VENTURI_DIR = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
JP_WASM = Path("/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm")
V14_M64 = VENTURI_DIR / "runs" / "bitfs_0xa" / "v14_bully_dry_ramp_jp.m64"
SHARED_NOTES = VENTURI_DIR / "runs" / "ds_swarm" / "shared_notes"

sys.path.insert(0, str(VENTURI_DIR / "tools"))
sys.path.insert(0, str(VENTURI_DIR / "tools" / "jp_port"))
import jp_core as jc  # noqa: E402
from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402

B_BTN = jc.B_BTN
Z_TRIG = jc.Z_TRIG

OBJ_oPosX = 0xA0
OBJ_oPosY = 0xA4
OBJ_oPosZ = 0xA8
OBJ_oVelY = 0xB0
OBJ_oForwardVel = 0xB8
OBJ_oMoveAngleYaw = 0xC8
OBJ_oAction = 0x14C


def read_bytes(game, addr, n):
    return ctypes.string_at(jc._base_ptr(game) + addr, n)


def read_f32(game, addr):
    return struct.unpack("<f", read_bytes(game, addr, 4))[0]


def read_s32(game, addr):
    return struct.unpack("<i", read_bytes(game, addr, 4))[0]


def read_u32(game, addr):
    return struct.unpack("<I", read_bytes(game, addr, 4))[0]


def read_s16(game, addr):
    return struct.unpack("<h", read_bytes(game, addr, 2))[0]


def read_mario(game):
    ms = jc.JP["gMarioStates"]
    pos = struct.unpack("<3f", read_bytes(game, ms + jc.MARIO_pos, 12))
    vel = struct.unpack("<3f", read_bytes(game, ms + jc.MARIO_vel, 12))
    return {
        "pos": pos,
        "vel": vel,
        "fv": read_f32(game, ms + jc.MARIO_forwardVel),
        "act": read_u32(game, ms + jc.MARIO_action),
        "yaw": read_s16(game, ms + jc.MARIO_faceAngle + 2),
        "hp": read_s16(game, ms + jc.MARIO_health),
    }


def read_bully27(game):
    a = jc.JP["gObjectPool"] + 27 * jc.OBJECT_SIZE
    return {
        "pos": (read_f32(game, a + OBJ_oPosX), read_f32(game, a + OBJ_oPosY), read_f32(game, a + OBJ_oPosZ)),
        "vy": read_f32(game, a + OBJ_oVelY),
        "fv": read_f32(game, a + OBJ_oForwardVel),
        "yaw": read_s32(game, a + OBJ_oMoveAngleYaw),
        "act": read_s32(game, a + OBJ_oAction),
    }


def load_m64_pads(path: Path):
    raw = path.read_bytes()
    off = 0x400 if struct.unpack_from("<I", raw, 4)[0] >= 3 else 0x200
    n = (len(raw) - off) // 4
    return [GamePad(*struct.unpack_from(">Hbb", raw, off + i * 4)) for i in range(n)]


def write_m64(template_path: Path, out_path: Path, pads):
    raw = bytearray(template_path.read_bytes())
    hdr_len = 0x400 if struct.unpack_from("<I", raw, 4)[0] >= 3 else 0x200
    hdr = bytearray(raw[:hdr_len])
    struct.pack_into("<I", hdr, 0x18, len(pads))
    struct.pack_into("<I", hdr, 0x0C, len(pads) * 2)
    body = bytearray()
    for i, p in enumerate(pads):
        if i >= 2960:
            assert (p.button & jc.A_BTN) == 0, f"Forbidden A press at frame index {i}!"
        body += struct.pack(">Hbb", p.button & 0xFFFF, int(p.stick_x), int(p.stick_y))
    out_path.parent.mkdir(parents=True, exist_ok=True)
    data = bytes(hdr) + bytes(body)
    out_path.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def wrap_s16(a: int) -> int:
    a &= 0xFFFF
    return a - 0x10000 if a >= 0x8000 else a


def atan2_sm64(dx: float, dz: float) -> int:
    return wrap_s16(int(round(math.atan2(dx, dz) * 65536.0 / (2.0 * math.pi))))


def stick_for_yaw(target_yaw: int, cam_yaw: int, mag: float = 127.0):
    rel = wrap_s16(target_yaw - cam_yaw) * (2.0 * math.pi / 65536.0)
    sx = int(round(mag * math.sin(rel)))
    sy = int(round(-mag * math.cos(rel)))
    return max(-128, min(127, sx)), max(-128, min(127, sy))


def steer_smooth(m, desired_yaw: int, cam_yaw: int, mag: float = 127.0, btn: int = 0):
    if m["act"] == 0x00880456:  # ACT_DIVE_SLIDE -> instant zero-A rollout
        sx, sy = stick_for_yaw(desired_yaw, cam_yaw, 127.0)
        return GamePad(B_BTN, sx, sy)
    dyaw = wrap_s16(desired_yaw - m["yaw"])
    if btn == 0 and m["fv"] > 10.0 and abs(dyaw) > 21000:
        return jc.NEUTRAL_PAD
    if btn == 0 and m["fv"] > 12.0 and abs(dyaw) > 12000:
        step_yaw = wrap_s16(m["yaw"] + (10000 if dyaw > 0 else -10000))
        sx, sy = stick_for_yaw(step_yaw, cam_yaw, min(mag, 90.0))
        return GamePad(0, sx, sy)
    sx, sy = stick_for_yaw(desired_yaw, cam_yaw, mag)
    return GamePad(btn, sx, sy)


def clamp_deck(mx, mz, tx, tz):
    tz = max(-1180.0, min(-360.0, tz))
    if tz < -520.0:
        tx = max(1065.0, min(1355.0, tx))
    else:
        tx = max(1065.0, min(2000.0, tx))
    if mx > 1365.0 and tz < -520.0:
        return 1320.0, -470.0
    if mz < -550.0 and tx > 1355.0:
        return 1320.0, -470.0
    return tx, tz


def generate_bully_on_shelf(gen):
    """Deterministically generate the 4601-frame power-on JP recording landing Bully 27 alive on the shelf."""
    game = gen.create_game()
    pads14 = load_m64_pads(V14_M64)

    # Prefix: v14 frames 0..4305
    for p in pads14[:4305]:
        game.step_game(p)
    pads = list(pads14[:4305])

    # Stage 1: f4305 -> f4400 (NW loop around Bully 27 -> SSW strike -> B rollout)
    stage = "INIT_W"
    punch_cd = 0
    p1_yaw = wrap_s16(int(round(-25.0 * 65536.0 / 360.0)))
    while True:
        m = read_mario(game)
        b = read_bully27(game)
        mx, _, mz = m["pos"]
        bx, _, bz = b["pos"]
        cam_yaw = read_s16(game, jc.JP["gLakituState"] + jc.LAKITU_yaw)
        if punch_cd > 0:
            punch_cd -= 1
        dist_mb = math.hypot(bx - mx, bz - mz)

        if stage == "INIT_W":
            if mx < 1130.0:
                stage = "INIT_NW"
            pad = steer_smooth(m, atan2_sm64(1090.0 - mx, -730.0 - mz), cam_yaw, 127.0)
        elif stage == "INIT_NW":
            if mz < -970.0:
                stage = "INIT_NE"
            pad = steer_smooth(m, atan2_sm64(1090.0 - mx, -1010.0 - mz), cam_yaw, 127.0)
        elif stage == "INIT_NE":
            if mx > 1295.0:
                stage = "FIRST_SW"
            pad = steer_smooth(m, atan2_sm64(1335.0 - mx, -1010.0 - mz), cam_yaw, 127.0)
        elif stage == "FIRST_SW":
            if b["act"] == 2 and b["fv"] > 15.0 and bz > -850.0:
                stage = "POST_P1"
                pad = steer_smooth(m, -16384, cam_yaw, 127.0)
            else:
                yaw_to_b = atan2_sm64(bx - mx, bz - mz)
                if punch_cd == 0 and dist_mb < 152.0 and abs(wrap_s16(m["yaw"] - p1_yaw)) < 4500:
                    sx, sy = stick_for_yaw(p1_yaw, cam_yaw, 127.0)
                    pad = GamePad(B_BTN, sx, sy)
                    punch_cd = 14
                else:
                    pad = steer_smooth(m, yaw_to_b, cam_yaw, 127.0)
        else:
            if mx > 1375.0 and mz < -550.0:
                pad = steer_smooth(m, -16384, cam_yaw, 127.0)
            else:
                if mz > -530.0:
                    break
                pad = steer_smooth(m, atan2_sm64(1320.0 - mx, -490.0 - mz), cam_yaw, 127.0)
        game.step_game(pad)
        pads.append(pad)

    # Stage 2: f4400 -> f4473 (East staging (1625, -475) -> due-west P2 punch -> settle at x=1106.3)
    p2_yaw = wrap_s16(int(round(-90.0 * 65536.0 / 360.0)))
    p2_rad = p2_yaw * (2.0 * math.pi / 65536.0)
    p2ux, p2uz = math.sin(p2_rad), math.cos(p2_rad)
    stage = "TO_EAST"
    punch_cd = 0
    while True:
        m = read_mario(game)
        b = read_bully27(game)
        mx, _, mz = m["pos"]
        bx, _, bz = b["pos"]
        cam_yaw = read_s16(game, jc.JP["gLakituState"] + jc.LAKITU_yaw)
        if punch_cd > 0:
            punch_cd -= 1
        dist_mb = math.hypot(bx - mx, bz - mz)

        if stage == "TO_EAST":
            if mx > 1545.0 and bx >= 1355.0:
                stage = "P2_PUSH"
            d_w = math.hypot(1625.0 - mx, -475.0 - mz)
            pad = steer_smooth(m, p2_yaw, cam_yaw, 35.0) if d_w < 35.0 else steer_smooth(m, atan2_sm64(1625.0 - mx, -475.0 - mz), cam_yaw, min(127.0, max(50.0, d_w)))
        elif stage == "P2_PUSH":
            if b["act"] == 2 and b["fv"] > 15.0 and bx < 1395.0:
                stage = "FOLLOW_P2"
                pad = steer_smooth(m, -16384, cam_yaw, 127.0)
            else:
                yaw_to_b = atan2_sm64(bx - mx, bz - mz)
                yaw_err = abs(wrap_s16(yaw_to_b - p2_yaw))
                myaw_err = abs(wrap_s16(m["yaw"] - p2_yaw))
                if punch_cd == 0 and dist_mb < 152.0 and yaw_err < 3500 and myaw_err < 3200:
                    sx, sy = stick_for_yaw(p2_yaw, cam_yaw, 127.0)
                    pad = GamePad(B_BTN, sx, sy)
                    punch_cd = 14
                elif dist_mb < 280.0 and yaw_err < 4500:
                    pad = steer_smooth(m, p2_yaw, cam_yaw, 127.0)
                else:
                    wx, wz = clamp_deck(mx, mz, bx - p2ux * 185.0, bz - p2uz * 185.0)
                    pad = steer_smooth(m, atan2_sm64(wx - mx, wz - mz), cam_yaw, 127.0)
        else:
            if b["fv"] < 5.0:
                break
            lrad = wrap_s16(int(round(-68.0 * 65536.0 / 360.0))) * (2.0 * math.pi / 65536.0)
            wx, wz = clamp_deck(mx, mz, bx - math.sin(lrad) * 165.0, bz - math.cos(lrad) * 165.0)
            wz = max(-515.0, wz)
            pad = steer_smooth(m, atan2_sm64(wx - mx, wz - mz), cam_yaw, 127.0)
        game.step_game(pad)
        pads.append(pad)

    # Stage 3: f4473 -> f4503 (Surgical walking body-bump, NO B-press, mag=95 -> Bully at x=1051.9!)
    bumped = False
    while True:
        m = read_mario(game)
        b = read_bully27(game)
        mx, _, mz = m["pos"]
        bx, _, bz = b["pos"]
        cam_yaw = read_s16(game, jc.JP["gLakituState"] + jc.LAKITU_yaw)
        if not bumped and b["act"] == 2 and b["fv"] > 8.0 and bx < 1095.0:
            bumped = True
        if bumped:
            if b["fv"] < 3.0 and 1026.0 <= bx <= 1078.0:
                break
            wx = max(1160.0, min(1450.0, bx + 165.0))
            wz = max(-540.0, min(-355.0, bz - 65.0))
            pad = steer_smooth(m, atan2_sm64(wx - mx, wz - mz), cam_yaw, 127.0)
        else:
            pad = steer_smooth(m, atan2_sm64(bx - mx, bz - mz), cam_yaw, 95.0)
        game.step_game(pad)
        pads.append(pad)

    # Stage 4: f4503 -> f4529 (Stage NE of Bully for 26 frames)
    for _ in range(26):
        m = read_mario(game)
        b = read_bully27(game)
        mx, _, mz = m["pos"]
        bx, _, bz = b["pos"]
        cam_yaw = read_s16(game, jc.JP["gLakituState"] + jc.LAKITU_yaw)
        wx = max(1110.0, min(1450.0, bx + 130.0))
        wz = max(-520.0, min(-360.0, bz - 65.0))
        pad = steer_smooth(m, atan2_sm64(wx - mx, wz - mz), cam_yaw, 127.0)
        game.step_game(pad)
        pads.append(pad)

    # Stage 5: f4529 -> f4601 (1f-Z crouch-slide + 1f-B slide-kick at ly=-78 deg -> bounce@f4557 -> shelf@f4572 -> recover@f4601!)
    ly = wrap_s16(int(round(-78.0 * 65536.0 / 360.0)))
    launched = False
    for t in range(110):
        m = read_mario(game)
        b = read_bully27(game)
        mx, _, mz = m["pos"]
        bx, by, bz = b["pos"]
        cam_yaw = read_s16(game, jc.JP["gLakituState"] + jc.LAKITU_yaw)
        if by < -2465.0:
            launched = True
        if launched:
            if bx <= 0.0 and by >= -2870.0 and -310.0 <= bz <= 930.0 and b["act"] in (0, 1):
                break
            hx, hz = 1126.0, -345.0
            pad = steer_smooth(m, atan2_sm64(hx - mx, hz - mz), cam_yaw, 127.0) if math.hypot(mx - hx, mz - hz) > 30.0 else jc.NEUTRAL_PAD
        else:
            sx, sy = stick_for_yaw(ly, cam_yaw, 127.0)
            if t < 4:
                pad = GamePad(0, sx, sy)
            elif t == 4:
                pad = GamePad(Z_TRIG, sx, sy)
            elif t == 5:
                pad = GamePad(B_BTN, sx, sy)
            elif t < 13:
                pad = GamePad(0, sx, sy)
            else:
                pad = steer_smooth(m, atan2_sm64(1126.0 - mx, -345.0 - mz), cam_yaw, 127.0)
        game.step_game(pad)
        pads.append(pad)

    return pads, read_mario(game), read_bully27(game)


def generate_mario_and_bully_on_shelf(gen, pads_bully_only):
    """Continue from f4578 of pads_bully_only to bring Mario onto the Track-End Shelf alongside Bully 27."""
    game = gen.create_game()
    start_f = 4578
    for p in pads_bully_only[:start_f]:
        game.step_game(p)
    pads = list(pads_bully_only[:start_f])
    yaw = wrap_s16(int(round(-80.0 * 65536.0 / 360.0)))

    for _ in range(175):
        m = read_mario(game)
        mx, my, mz = m["pos"]
        cam_yaw = read_s16(game, jc.JP["gLakituState"] + jc.LAKITU_yaw)
        if -295.0 <= mx <= -10.0 and -2867.0 <= my <= -2865.0 and -295.0 <= mz <= 500.0 and abs(m["vel"][1]) < 0.1:
            break
        if mx > 1020.0:
            sx, sy = stick_for_yaw(yaw, cam_yaw, 127.0)
            pad = GamePad(0, sx, sy)
        elif mx > -80.0:
            ty = atan2_sm64(-150.0 - mx, -50.0 - mz) if mx < 350.0 else yaw
            sx, sy = stick_for_yaw(ty, cam_yaw, 127.0)
            pad = GamePad(0, sx, sy)
        else:
            d_s = math.hypot(-150.0 - mx, 20.0 - mz)
            if d_s > 25.0:
                sx, sy = stick_for_yaw(atan2_sm64(-150.0 - mx, 20.0 - mz), cam_yaw, min(127.0, d_s * 1.2))
                pad = GamePad(0, sx, sy)
            else:
                pad = jc.NEUTRAL_PAD
        game.step_game(pad)
        pads.append(pad)

    return pads, read_mario(game), read_bully27(game)


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--export", action="store_true", help="Write both v15 .m64 files to shared_notes/")
    args = ap.parse_args()

    gen = SM64GameGenerator(JP_WASM.read_bytes())
    pads_b, m1, b1 = generate_bully_on_shelf(gen)
    a1 = sum(1 for p in pads_b[2960:] if (p.button & jc.A_BTN) != 0)
    print(f"[v15 Bully on Shelf] frames={len(pads_b)} A_presses_BitFS={a1} Bully={tuple(round(v,2) for v in b1['pos'])} act={b1['act']} Mario={tuple(round(v,2) for v in m1['pos'])} hp=0x{m1['hp']:x}")
    assert a1 == 0 and b1["pos"][0] < -150.0 and abs(b1["pos"][1] - (-2866.0)) < 1.0 and b1["act"] in (0, 1)

    pads_bm, m2, b2 = generate_mario_and_bully_on_shelf(gen, pads_b)
    a2 = sum(1 for p in pads_bm[2960:] if (p.button & jc.A_BTN) != 0)
    print(f"[v15 Bully + Mario on Shelf] frames={len(pads_bm)} A_presses_BitFS={a2} Bully={tuple(round(v,2) for v in b2['pos'])} act={b2['act']} Mario={tuple(round(v,2) for v in m2['pos'])} hp=0x{m2['hp']:x}")
    assert a2 == 0 and m2["pos"][0] < -10.0 and abs(m2["pos"][1] - (-2866.0)) < 1.0 and b2["pos"][0] < 0.0 and abs(b2["pos"][1] - (-2866.0)) < 1.0

    if args.export:
        p1 = SHARED_NOTES / "v15_bitfs_0xa_bully_on_shelf_jp.m64"
        p2 = SHARED_NOTES / "v15_bitfs_0xa_bully_and_mario_on_shelf_jp.m64"
        h1 = write_m64(V14_M64, p1, pads_b)
        h2 = write_m64(V14_M64, p2, pads_bm)
        print(f"Exported {p1} (SHA-256 {h1})")
        print(f"Exported {p2} (SHA-256 {h2})")


if __name__ == "__main__":
    main()
