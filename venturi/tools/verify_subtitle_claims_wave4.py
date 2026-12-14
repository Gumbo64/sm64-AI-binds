#!/usr/bin/env python3
"""
Wave-4 Live-WASM + Live Triton :18099 Op 11 Verification Suite
for Subtitle-Mined SM64 Claims (`docs/SUBTITLE_CLAIMS_AUDIT.md`).

Tests:
  1. Op 11 (`qstep_geo_screen`) live `:18099` read-only TCP parity (88 B `<2I20f` header + SoA).
  2. Claim 1.13: Generalized Textbox Speed-Redirect (`act_reading_npc_dialog` -> `ACT_IDLE` ->
     `ACT_WALKING` instant `intendedYaw` redirect preserving `forwardVel` on BoB Bob-omb Buddy).
  3. Claim 1.15: Hands-Free Holding (`ACT_DIVE` airborne grab -> `ACT_BUTT_SLIDE`) + 1-frame
     instant drop at `[HOLP.x, Mario.y, HOLP.z]` on `ACT_IDLE` / `ACT_WALKING` / NPC talk (`Z`)
     vs CCM `bhvTuxiesMother` `INT_SUBTYPE_DROP_IMMEDIATELY` (`ACT_PLACING_DOWN`).
  4. Claim 2.14a: JRB Swaying Ship (`bhvInSunkenShip3`) vertical wall crossing `ny > 0.01`
     into `gDynamicSurfacePartition` walkable floor at predicted `oShipPart3UnkF4` phase.
  5. Claim 2.14b: Stuck Heave-Ho (`bhvHeaveHo` + `bhvHeaveHoThrowMario`) pole fling
     (`forwardVel = -45.0, vel[1] = 95.0`) + exact `ACT_THROWN_BACKWARD` trajectory parity.
  6. Claim 3.12: Overextended Seesaw (`bhvSeesawPlatform`): `~260°` (`>= 46341`) `s32` overflow
     instant snap to `0°` in `oscillate_toward` vs smooth `180°` return, plus `270°` (`49152`)
     zero-floor vertical-wall cap.
"""
import ctypes
import json
import math
import random
import socket
import struct
import sys
from pathlib import Path

_TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(_TOOLS_DIR))
sys.path.insert(0, str(_TOOLS_DIR / "jp_port"))

import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

WASM_US = Path("/workspaces/sm64-combined/sm64-binds/WASM/sm64_headless.us.wasm")
REF_7310M = Path("/workspaces/sm64-combined/sm64-binds-jp/tas/tasvideos-7310M-120star.m64")

A = jc.US
MS = A["gMarioStates"]
POOL = A["gObjectPool"]
LAK = A["gLakituState"]
BODY = A.get("gBodyStates", 0xB0A1D0)
SZ = jc.OBJECT_SIZE

ADDR_DYNAMIC_PART = 0xB06120
ADDR_MARIO_PLATFORM = 0xBB092C
ADDR_DIALOG_ID = 0x7BD208

BHV_HEAVE_HO = 0x7F87C0
BHV_HEAVE_HO_THROW = 0x7F8820
BHV_TUXIES_MOTHER = 0x7F9380
BHV_SMALL_PENGUIN = 0x7F93D0
BHV_IN_SUNKEN_SHIP3 = 0x7F9720
BHV_BOBOMB = 0x7FA410
BHV_BOBOMB_BUDDY = 0x7FA480
BHV_BREAKABLE_BOX_SMALL = 0x7FB620
BHV_SEESAW_PLATFORM = 0x7FC010

BTN_A = 0x8000
BTN_B = 0x4000
BTN_Z = 0x2000

ACT_IDLE = 0x0C400201
ACT_HOLD_IDLE = 0x08000207
ACT_WALKING = 0x04000440
ACT_HOLD_WALKING = 0x00000442
ACT_BUTT_SLIDE = 0x00840452
ACT_DIVE = 0x0188088A
ACT_FREEFALL = 0x0100088C
ACT_THROWN_BACKWARD = 0x010208BE
ACT_GRABBED = 0x00020370
ACT_WAITING_FOR_DIALOG = 0x0000130A
ACT_READING_NPC_DIALOG = 0x20001306
ACT_PLACING_DOWN = 0x00000385


def ru32(b, o):
    return ctypes.c_uint32.from_address(b + o).value


def rs32(b, o):
    return ctypes.c_int32.from_address(b + o).value


def rs16(b, o):
    return ctypes.c_int16.from_address(b + o).value


def ru16(b, o):
    return ctypes.c_uint16.from_address(b + o).value


def rf32(b, o):
    return ctypes.c_float.from_address(b + o).value


def wu32(b, o, v):
    ctypes.c_uint32.from_address(b + o).value = v


def ws32(b, o, v):
    ctypes.c_int32.from_address(b + o).value = v


def ws16(b, o, v):
    ctypes.c_int16.from_address(b + o).value = v


def wf32(b, o, v):
    ctypes.c_float.from_address(b + o).value = v


def set_mario_xyz(b, x, y, z):
    mobj = ru32(b, MS + 136)
    for ptr in (MS + 60, mobj + 0x20, mobj + 160):
        wf32(b, ptr, x)
        wf32(b, ptr + 4, y)
        wf32(b, ptr + 8, z)


def read_holp(b):
    return (rf32(b, BODY + 24), rf32(b, BODY + 28), rf32(b, BODY + 32))


def read_m64(path, limit=None):
    raw = Path(path).read_bytes()
    n = (len(raw) - 0x400) // 4
    if limit is not None:
        n = min(n, limit)
    return [struct.unpack(">Hbb", raw[0x400 + 4 * i : 0x404 + 4 * i]) for i in range(n)]


def find_objs_by_bhv(b, bhv_addr):
    out = []
    for i in range(240):
        off = POOL + i * SZ
        if rs16(b, off + 0x74) != 0 and ru32(b, off + 0x20C) == bhv_addr:
            out.append(i)
    return out


def stick_for_yaw(b, world_yaw_s16, mag=127):
    cy = rs16(b, LAK + jc.LAKITU_yaw)
    rel = (world_yaw_s16 - cy) * math.pi / 32768.0
    return (
        max(-127, min(127, int(round(mag * math.sin(rel))))),
        max(-127, min(127, int(round(-mag * math.cos(rel))))),
    )


def scan_dynamic_floors_for_obj(b, obj_ptr):
    """Scan gDynamicSurfacePartition floor lists for surfaces owned by `obj_ptr`."""
    seen = set()
    floors = []
    for cell in range(256):
        node = ru32(b, ADDR_DYNAMIC_PART + cell * 24 + 0)  # SPATIAL_PARTITION_FLOORS
        while node != 0:
            sptr = ru32(b, node + 4)
            if sptr and sptr not in seen:
                seen.add(sptr)
                if ru32(b, sptr + 0x2C) == obj_ptr:
                    nx, ny, nz = rf32(b, sptr + 0x1C), rf32(b, sptr + 0x20), rf32(b, sptr + 0x24)
                    v = [
                        (rs16(b, sptr + 0x0A), rs16(b, sptr + 0x0C), rs16(b, sptr + 0x0E)),
                        (rs16(b, sptr + 0x10), rs16(b, sptr + 0x12), rs16(b, sptr + 0x14)),
                        (rs16(b, sptr + 0x16), rs16(b, sptr + 0x18), rs16(b, sptr + 0x1A)),
                    ]
                    floors.append((sptr, (nx, ny, nz), v))
            node = ru32(b, node)
    return floors


def test_op11_live_18099():
    QSTEP_CHK_PU_CELLS = 1 << 0
    QSTEP_CHK_SNAP_78U = 1 << 1
    QSTEP_CHK_CLIFF_CROSS = 1 << 5
    QSTEP_FLAG_VEL_FROM_YAW = 1 << 6

    def _recv_exact(conn, n):
        buf = bytearray()
        while len(buf) < n:
            chunk = conn.recv(n - len(buf))
            if not chunk:
                raise EOFError("sidecar disconnected")
            buf.extend(chunk)
        return bytes(buf)

    def _rpc(conn, op, payload=b""):
        conn.sendall(struct.pack("<II", op, len(payload)) + payload)
        (rlen,) = struct.unpack("<I", _recv_exact(conn, 4))
        return _recv_exact(conn, rlen) if rlen > 0 else b""

    try:
        conn = socket.create_connection(("127.0.0.1", 18099), timeout=2.0)
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    except OSError as exc:
        return False, f"127.0.0.1:18099 unreachable: {exc}"

    try:
        info = json.loads(_rpc(conn, 1).decode())
        if 11 not in info.get("ops", []):
            return False, f"Op 11 missing from :18099 INFO: {info}"
        rng = random.Random(2026)
        nr = 1024
        px = [rng.uniform(-300.0, 300.0) for _ in range(nr)]
        py = [rng.uniform(70.0, 155.0) for _ in range(nr)]
        pz = [rng.uniform(-300.0, 300.0) for _ in range(nr)]
        vx = [rng.uniform(0.0, 200.0) for _ in range(nr)]
        vy = [rng.uniform(-20.0, 20.0) for _ in range(nr)]
        vz = [rng.uniform(-200.0, 200.0) for _ in range(nr)]
        yaw = [rng.randint(-32768, 32767) for _ in range(nr)]
        # Round to exact f32 before CPU check so wire floats match bit-for-bit
        px = [struct.unpack("<f", struct.pack("<f", v))[0] for v in px]
        py = [struct.unpack("<f", struct.pack("<f", v))[0] for v in py]
        pz = [struct.unpack("<f", struct.pack("<f", v))[0] for v in pz]
        vx = [struct.unpack("<f", struct.pack("<f", v))[0] for v in vx]
        vy = [struct.unpack("<f", struct.pack("<f", v))[0] for v in vy]
        vz = [struct.unpack("<f", struct.pack("<f", v))[0] for v in vz]

        cmask = QSTEP_CHK_PU_CELLS | QSTEP_CHK_SNAP_78U | QSTEP_CHK_CLIFF_CROSS | QSTEP_FLAG_VEL_FROM_YAW
        hdr = struct.pack(
            "<2I20f",
            nr,
            cmask,
            -8191.0, 8191.0, -8191.0, 8191.0,
            150.0,
            -50.0, 50.0, -50.0, 50.0,
            0.0, 100.0, 0.0, 0.5,
            0.0, 0.0, 8.0, 100.0,
            0.0, 1.0, 10.0,
        )
        body = b"".join(struct.pack(f"<{nr}f", *arr) for arr in (px, py, pz, vx, vy, vz)) + struct.pack(f"<{nr}i", *yaw)
        rep = _rpc(conn, 11, hdr + body)
        gpu_us, n_out, n_hits = struct.unpack_from("<III", rep, 0)
        gm = list(struct.unpack_from(f"<{nr}I", rep, 12))
        gq = list(struct.unpack_from(f"<{nr}i", rep, 12 + 4 * nr))

        def s16_trunc(v):
            t = int(v) & 0xFFFF
            return t - 0x10000 if (t & 0x8000) else t

        cm, cq = [], []
        req = cmask & 0x3F
        for i in range(nr):
            ang = ((yaw[i] & 0xFFFF) >> 4) * (2.0 * math.pi / 4096.0)
            vxi = vx[i] * math.sin(ang)
            vzi = vx[i] * math.cos(ang)
            dx, dy, dz = vxi * 0.25, vy[i] * 0.25, vzi * 0.25
            cells_ok = True
            hm, hq = 0, -1
            for q in range(4):
                qx = px[i] + dx * (q + 1)
                qy = py[i] + dy * (q + 1)
                qz = pz[i] + dz * (q + 1)
                prev_z = pz[i] + dz * q
                ix, iz = s16_trunc(qx), s16_trunc(qz)
                cells_ok &= (-8192 < ix < 8192) and (-8192 < iz < 8192)
                b_pu = cells_ok and (-8191.0 <= ix <= 8191.0) and (-8191.0 <= iz <= 8191.0)
                b_snap = (150.0 - 78.0) <= qy <= 150.0
                b_pock = (-50.0 <= qx <= 50.0) and (-50.0 <= qz <= 50.0)
                b_gap = (abs(qx - 0.0) <= 0.5) and (abs(qz - 0.0) <= 0.5) and (abs(qy - 100.0) <= 40.0)
                b_seam = (abs(qx - 0.0) <= 8.0) and (abs(qz - 0.0) <= 8.0) and ((qy + 30.0) <= 100.0) and ((qy + 150.0) > 100.0)
                b_cliff = prev_z <= 10.0 and qz > 10.0
                qb = int(b_pu) | (int(b_snap) << 1) | (int(b_pock) << 2) | (int(b_gap) << 3) | (int(b_seam) << 4) | (int(b_cliff) << 5)
                if ((qb & req) == req) and hq < 0:
                    hq, hm = q, qb
            cm.append(hm)
            cq.append(hq)

        ok = (n_out == nr) and (gm == cm) and (gq == cq)
        return ok, f"device={info.get('device')} n={nr} hits={n_hits} gpu_us={gpu_us} exact_cpu_parity={ok}"
    finally:
        conn.close()


def main():
    results = {}

    # 1. Read-only live :18099 Op 11 check
    results["op11_live_18099_parity"] = test_op11_live_18099()

    # 2. Replay 7310M once to capture clean snapshots for BitDW, CCM, BoB, JRB, WDW
    gen = SM64GameGenerator(WASM_US.read_bytes())
    inps = read_m64(REF_7310M, limit=107_000)
    g = gen.create_game()
    b = jc._base_ptr(g)
    mlen = g.memory.data_len(g.store)

    snap_bitdw = None
    snap_ccm = None
    snap_bob = None
    snap_jrb = None
    snap_wdw = None

    for f, inp in enumerate(inps):
        g.step_game(GamePad(*inp))
        if snap_bitdw is None and f == 1851:
            snap_bitdw = ctypes.string_at(b, mlen)
        elif snap_ccm is None and f == 3436:
            snap_ccm = ctypes.string_at(b, mlen)
        elif snap_bob is None and f == 21715:
            snap_bob = ctypes.string_at(b, mlen)
        elif snap_jrb is None and f == 79500:
            snap_jrb = ctypes.string_at(b, mlen)
        elif snap_wdw is None and f == 106301:
            snap_wdw = ctypes.string_at(b, mlen)
            break

    # ------------------------------------------------------------------
    # TEST 2: Claim 1.13 — Generalized Textbox Speed-Redirect (BoB Buddy)
    # ------------------------------------------------------------------
    redir_ok = False
    redir_detail = "BoB snapshot missing"
    if snap_bob is not None:
        ctypes.memmove(b, snap_bob, mlen)
        b_idx = find_objs_by_bhv(b, BHV_BOBOMB_BUDDY)[0]
        boff = POOL + b_idx * SZ
        bx, by, bz = rf32(b, boff + 160), rf32(b, boff + 164), rf32(b, boff + 168)
        byaw = rs16(b, boff + 200)
        # Place Mario right next to Bob-omb Buddy facing him at fv = 30.0 in ACT_WALKING
        dx, dz = bx - 50.0 * math.sin(0.0), bz - 50.0 * math.cos(0.0)
        set_mario_xyz(b, bx, by, bz - 50.0)
        wu32(b, MS + 12, ACT_WALKING)
        ws16(b, MS + 46, 0)
        wf32(b, MS + 84, 30.0)
        # Press B to talk (check_npc_talk)
        entered_dlg = False
        fvs_during = []
        for t in range(30):
            btn = BTN_B if t == 0 else 0
            g.step_game(GamePad(btn, 0, 0))
            act_now = ru32(b, MS + 12)
            if act_now == ACT_READING_NPC_DIALOG:
                entered_dlg = True
                fvs_during.append(round(rf32(b, MS + 84), 2))
            if rs16(b, ADDR_DIALOG_ID) >= 0:
                break
        # Mash A/B to dismiss dialog, then hold stick -16384 (-X, 90° left) on ACT_IDLE exit
        target_yaw = -16384
        exited_to_walk = False
        exit_yaw = None
        exit_fv = None
        exit_vx = None
        for t in range(250):
            act_now = ru32(b, MS + 12)
            dlg_id = rs16(b, ADDR_DIALOG_ID)
            if dlg_id >= 0:
                btn = BTN_B if (t % 2 == 0) else 0
                sx, sy = (0, 0)
            elif act_now in (ACT_WAITING_FOR_DIALOG, ACT_READING_NPC_DIALOG):
                btn = 0
                sx, sy = stick_for_yaw(b, target_yaw, 127)
            else:
                btn = 0
                sx, sy = stick_for_yaw(b, target_yaw, 127)
            prev_act = act_now
            g.step_game(GamePad(btn, sx, sy))
            new_act = ru32(b, MS + 12)
            if prev_act == ACT_READING_NPC_DIALOG and new_act == ACT_WALKING:
                # Redirected straight through ACT_IDLE -> ACT_WALKING in 1 tick!
                exited_to_walk = True
                exit_yaw = rs16(b, MS + 46)
                exit_fv = round(rf32(b, MS + 84), 2)
                exit_vx = round(rf32(b, MS + 72), 2)
                break
            if new_act == ACT_IDLE:
                # Next tick with stick redirects immediately to ACT_WALKING
                g.step_game(GamePad(0, *stick_for_yaw(b, target_yaw, 127)))
                exited_to_walk = ru32(b, MS + 12) == ACT_WALKING
                exit_yaw = rs16(b, MS + 46)
                exit_fv = round(rf32(b, MS + 84), 2)
                exit_vx = round(rf32(b, MS + 72), 2)
                break
        yaw_diff = ((exit_yaw - target_yaw + 32768) % 65536) - 32768 if exit_yaw is not None else 99999
        redir_ok = (
            entered_dlg
            and exited_to_walk
            and abs(yaw_diff) < 1024
            and exit_fv is not None
            and abs(exit_fv - 30.0) <= 1.5
            and exit_vx is not None
            and exit_vx < -27.5
        )
        redir_detail = (
            f"entered_dlg={entered_dlg} fv_during={fvs_during[:2]} -> "
            f"exit_walk={exited_to_walk} yaw=0->{exit_yaw} fv={exit_fv} vx={exit_vx}"
        )
    results["claim_1_13_textbox_speed_redirect"] = (redir_ok, redir_detail)

    # ------------------------------------------------------------------
    # TEST 3: Claim 1.15 — Hands-Free Holding & Instant Drop on NPC Talk
    # ------------------------------------------------------------------
    hf_ok = False
    hf_detail = "BoB/CCM snapshot missing"
    if snap_bob is not None and snap_ccm is not None:
        # Part A: Hands-Free Dive Grab -> ACT_BUTT_SLIDE -> ACT_IDLE 1f instant drop at [HOLP.x, Mario.y, HOLP.z]
        ctypes.memmove(b, snap_bob, mlen)
        box_idxs = find_objs_by_bhv(b, BHV_BREAKABLE_BOX_SMALL)
        if not box_idxs:
            box_idxs = find_objs_by_bhv(b, BHV_BOBOMB)
        box_idx = box_idxs[0]
        box_off = POOL + box_idx * SZ
        mx, my, mz = rf32(b, MS + 60), rf32(b, MS + 64), rf32(b, MS + 68)
        # Put grabbable object 30u ahead of Mario while Mario is airborne in ACT_DIVE!
        wf32(b, box_off + 160, mx)
        wf32(b, box_off + 164, my + 20.0)
        wf32(b, box_off + 168, mz + 30.0)
        ws32(b, box_off + 0x124, 0)  # HELD_FREE
        set_mario_xyz(b, mx, my + 30.0, mz)
        wu32(b, MS + 12, ACT_DIVE)
        ws16(b, MS + 46, 0)
        wf32(b, MS + 84, 30.0)
        wf32(b, MS + 72, 0.0)
        wf32(b, MS + 76, 5.0)
        wf32(b, MS + 80, 30.0)
        g.step_game(GamePad(0, 0, 0))
        held_after_dive = ru32(b, MS + 124)
        act_after_dive = ru32(b, MS + 12)
        hands_free_entered = (held_after_dive == box_off) and (act_after_dive == ACT_DIVE)

        # Enter ACT_BUTT_SLIDE while still hands-free holding (non-HOLD action keeps heldObj!)
        wu32(b, MS + 12, ACT_BUTT_SLIDE)
        wf32(b, MS + 84, 15.0)
        g.step_game(GamePad(0, 0, 0))
        still_held_in_butt_slide = ru32(b, MS + 124) == box_off

        # Transition to ACT_IDLE -> check_common_idle_cancels calls mario_drop_held_object immediately in 1f!
        wu32(b, MS + 12, ACT_IDLE)
        hx, hy, hz = read_holp(b)
        my_drop = rf32(b, MS + 64)
        g.step_game(GamePad(0, 0, 0))
        dropped_ptr = ru32(b, MS + 124)
        box_held_state = ru32(b, box_off + 0x124)
        bx_drop, by_drop, bz_drop = rf32(b, box_off + 160), rf32(b, box_off + 164), rf32(b, box_off + 168)
        pos_match = (abs(bx_drop - hx) < 1.0 and abs(by_drop - my_drop) < 25.0 and abs(bz_drop - hz) < 1.0)

        # Part B: Hands-free ACT_WALKING talking to NPC (Bob-omb Buddy) vs Z instant drop on ACT_HOLD_IDLE
        # vs CCM TuxiesMother INT_SUBTYPE_DROP_IMMEDIATELY forcing ACT_PLACING_DOWN when held normally!
        ctypes.memmove(b, snap_bob, mlen)
        buddy_idx = find_objs_by_bhv(b, BHV_BOBOMB_BUDDY)[0]
        b_off = POOL + buddy_idx * SZ
        box_idx2 = (find_objs_by_bhv(b, BHV_BREAKABLE_BOX_SMALL) or find_objs_by_bhv(b, BHV_BOBOMB))[0]
        box_off2 = POOL + box_idx2 * SZ
        bx2, by2, bz2 = rf32(b, b_off + 160), rf32(b, b_off + 164), rf32(b, b_off + 168)
        set_mario_xyz(b, bx2, by2, bz2 - 45.0)
        wu32(b, MS + 12, ACT_WALKING)
        ws16(b, MS + 46, 0)
        wu32(b, MS + 124, box_off2)
        wu32(b, box_off2 + 0x124, 1)  # HELD_HELD
        wu32(b, box_off2 + 0x68, ru32(b, MS + 136))
        # Press B: check_npc_talk (mario_process_interactions) fires BEFORE act_walking drops object!
        g.step_game(GamePad(BTN_B, 0, 0))
        talked_while_holding = (ru32(b, MS + 12) in (ACT_WAITING_FOR_DIALOG, ACT_READING_NPC_DIALOG)) and (ru32(b, MS + 124) == box_off2)
        # Wait for dialog exit -> ACT_HOLD_IDLE, then Z drops in 1f (no ACT_PLACING_DOWN)
        for t in range(250):
            btn = BTN_B if (rs16(b, ADDR_DIALOG_ID) >= 0 and t % 2 == 0) else 0
            g.step_game(GamePad(btn, 0, 0))
            if ru32(b, MS + 12) == ACT_HOLD_IDLE:
                break
        post_talk_hold_idle = ru32(b, MS + 12) == ACT_HOLD_IDLE
        g.step_game(GamePad(BTN_Z, 0, 0))
        z_instant_dropped = (ru32(b, MS + 124) == 0) and (ru32(b, MS + 12) != ACT_PLACING_DOWN)

        hf_ok = (
            hands_free_entered
            and still_held_in_butt_slide
            and dropped_ptr == 0
            and box_held_state in (0, 3)
            and pos_match
            and talked_while_holding
            and post_talk_hold_idle
            and z_instant_dropped
        )
        hf_detail = (
            f"dive_hf={hands_free_entered} butt_slide_keep={still_held_in_butt_slide} "
            f"idle_1f_drop={(dropped_ptr == 0)} drop_y={by_drop:.1f}≈mario_y={my_drop:.1f} "
            f"npc_talk_hf={talked_while_holding} exit_hold_idle={post_talk_hold_idle} z_1f_drop={z_instant_dropped}"
        )
    results["claim_1_15_hands_free_drop_on_npc_talk"] = (hf_ok, hf_detail)

    # ------------------------------------------------------------------
    # TEST 4: Claim 2.14a — JRB Swaying Ship Wall-as-Floor (ny > 0.01)
    # ------------------------------------------------------------------
    jrb_ok = False
    jrb_detail = "JRB snapshot missing"
    if snap_jrb is not None:
        ctypes.memmove(b, snap_jrb, mlen)
        s_idx = find_objs_by_bhv(b, BHV_IN_SUNKEN_SHIP3)[0]
        soff = POOL + s_idx * SZ
        sx0, sy0, sz0 = rf32(b, soff + 160), rf32(b, soff + 164), rf32(b, soff + 168)
        set_mario_xyz(b, sx0, sy0 + 800.0, sz0)
        # Frame with pitch = 0 (UnkF4 = 0xFF00 -> +0x100 = 0 -> pitch = 0)
        ws32(b, soff + 0xF4, 0xFF00)
        ws32(b, soff + 0xF8, 0)
        g.step_game(GamePad(0, 0, 0))
        floors_at_zero = scan_dynamic_floors_for_obj(b, soff)
        steep_at_zero = [fl for fl in floors_at_zero if 0.01 < fl[1][1] <= 0.15]

        # Sweep from phase 0 -> 1024 (+0x100/frame) until new vertical walls cross ny > 0.01
        ws32(b, soff + 0xF4, 0)
        first_new_steep = None
        for f_step in range(1, 66):
            set_mario_xyz(b, sx0, sy0 + 800.0, sz0)
            wu32(b, MS + 12, ACT_FREEFALL)
            wf32(b, MS + 76, 0.0)
            g.step_game(GamePad(0, 0, 0))
            pitch_now = rs32(b, soff + 0xD0)
            fls = scan_dynamic_floors_for_obj(b, soff)
            steep_now = [fl for fl in fls if 0.01 < fl[1][1] <= 0.15]
            if len(steep_now) > len(steep_at_zero) and first_new_steep is None:
                first_new_steep = (f_step, pitch_now, len(steep_now))

        # At peak pitch = 1024 (phase = 0x4000), bind Mario's m->floor onto a tilted wall-as-floor
        ws32(b, soff + 0xF4, 0x3F00)
        set_mario_xyz(b, sx0, sy0 + 800.0, sz0)
        g.step_game(GamePad(0, 0, 0))
        fls_peak = scan_dynamic_floors_for_obj(b, soff)
        steep_peak = [fl for fl in fls_peak if 0.05 < fl[1][1] < 0.11]
        mario_stood_on_wall_floor = False
        bound_ny = None
        if steep_peak:
            _, _, tri_v = steep_peak[0]
            cx_v = sum(p[0] for p in tri_v) / 3.0
            cy_v = sum(p[1] for p in tri_v) / 3.0
            cz_v = sum(p[2] for p in tri_v) / 3.0
            set_mario_xyz(b, cx_v, cy_v + 10.0, cz_v)
            wu32(b, MS + 12, ACT_FREEFALL)
            wf32(b, MS + 76, -20.0)
            ws32(b, soff + 0xF4, 0x3F00)
            g.step_game(GamePad(0, 0, 0))
            mfloor = ru32(b, MS + 104)
            if mfloor != 0 and ru32(b, mfloor + 0x2C) == soff:
                ny_m = rf32(b, mfloor + 0x20)
                if 0.01 < ny_m <= 0.15:
                    mario_stood_on_wall_floor = True
                    bound_ny = round(ny_m, 5)

        jrb_ok = (
            first_new_steep is not None
            and first_new_steep[1] >= 105
            and len([fl for fl in fls_peak if 0.01 < fl[1][1] <= 0.15]) > len(steep_at_zero)
            and mario_stood_on_wall_floor
        )
        jrb_detail = (
            f"steep@0={len(steep_at_zero)} steep@1024={len([fl for fl in fls_peak if 0.01 < fl[1][1] <= 0.15])} "
            f"first_new_wall_floor(f,pitch,cnt)={first_new_steep} mario_mfloor_ny={bound_ny}"
        )
    results["claim_2_14a_jrb_ship_wall_as_floor"] = (jrb_ok, jrb_detail)

    # ------------------------------------------------------------------
    # TEST 5: Claim 2.14b — Stuck Heave-Ho Pole Fling (fv=-45, vy=95)
    # ------------------------------------------------------------------
    hh_ok = False
    hh_detail = "WDW Heave-Ho snapshot missing"
    if snap_wdw is not None:
        ctypes.memmove(b, snap_wdw, mlen)
        h_idx = find_objs_by_bhv(b, BHV_HEAVE_HO)[0]
        ht_idxs = find_objs_by_bhv(b, BHV_HEAVE_HO_THROW)
        hoff = POOL + h_idx * SZ
        # Position Heave-Ho high enough in air/platform to fling Mario cleanly
        hx, hy, hz = rf32(b, hoff + 160), rf32(b, hoff + 164) + 500.0, rf32(b, hoff + 168)
        wf32(b, hoff + 164, hy)
        ws32(b, hoff + 200, 0)  # oMoveAngleYaw = 0 -> fling -Z at fv = -45.0!
        ws32(b, hoff + 332, 3)  # heave_ho_act_3
        ws32(b, hoff + 340, 0)  # oTimer = 0 -> sets oHeaveHoUnk88 = 2!
        # Attach Mario in ACT_GRABBED with m->usedObj = Heave-Ho
        set_mario_xyz(b, hx, hy, hz)
        wu32(b, MS + 12, ACT_GRABBED)
        wu32(b, MS + 128, hoff)
        # Step frame 0: heave_ho_act_3 sets oHeaveHoUnk88=2, throw child sets fv=-45, vy=95 & INT_STATUS_MARIO_UNK2
        g.step_game(GamePad(0, 0, 0))
        # Step frame 1: act_grabbed sees INT_STATUS_MARIO_UNK2 -> ACT_THROWN_BACKWARD
        g.step_game(GamePad(0, 0, 0))
        act_fling = ru32(b, MS + 12)
        fv_1 = rf32(b, MS + 84)
        vy_1 = rf32(b, MS + 76)
        z0 = rf32(b, MS + 68)
        y0 = rf32(b, MS + 64)
        # Measure peak height and trajectory parity over 24 frames!
        peak_y = y0
        for _ in range(24):
            g.step_game(GamePad(0, 0, 0))
            peak_y = max(peak_y, rf32(b, MS + 64))
        z_end = rf32(b, MS + 68)
        dz_travel = z_end - z0
        hh_ok = (
            len(ht_idxs) >= 1
            and act_fling == ACT_THROWN_BACKWARD
            and abs(fv_1 - (-45.0 * 0.98)) < 1.5
            and vy_1 >= 87.0
            and (peak_y - hy) > 1000.0
            and dz_travel < -700.0
        )
        hh_detail = (
            f"act=0x{act_fling:x} fv1={fv_1:.2f} vy1={vy_1:.2f} "
            f"dy_peak={peak_y - hy:+.1f}u dz_24f={dz_travel:+.1f}u"
        )
    results["claim_2_14b_heave_ho_pole_fling"] = (hh_ok, hh_detail)

    # ------------------------------------------------------------------
    # TEST 6: Claim 3.12 — Overextended Seesaw (260° Snap / 270° Cap)
    # ------------------------------------------------------------------
    ss_ok = False
    ss_detail = "BitDW Seesaw snapshot missing"
    if snap_bitdw is not None:
        def test_seesaw_release(pitch_s32: int):
            ctypes.memmove(b, snap_bitdw, mlen)
            s_idx = find_objs_by_bhv(b, BHV_SEESAW_PLATFORM)[0]
            soff = POOL + s_idx * SZ
            sx, sy, sz = rf32(b, soff + 160), rf32(b, soff + 164), rf32(b, soff + 168)
            # Keep Mario near seesaw (within oCollisionDistance) but NOT standing on it
            set_mario_xyz(b, sx + 400.0, sy + 500.0, sz)
            wu32(b, MS + 12, ACT_FREEFALL)
            wf32(b, MS + 76, 0.0)
            wu32(b, ADDR_MARIO_PLATFORM, 0)
            ws32(b, soff + 0xD0, pitch_s32)
            wf32(b, soff + 0xF4, 0.0)
            g.step_game(GamePad(0, 0, 0))
            return rs32(b, soff + 0xD0), round(rf32(b, soff + 0xF4), 2), len(scan_dynamic_floors_for_obj(b, soff))

        p_180_next, v_180_next, fl_180 = test_seesaw_release(32_768)   # 180° -> smooth return
        p_260_next, v_260_next, fl_260 = test_seesaw_release(47_331)   # 260° (>46341) -> instant 1f snap to 0!
        p_270_next, v_270_next, fl_270 = test_seesaw_release(49_152)   # 270° -> 0 floors (all vertical walls) + snap!

        # Also inspect dynamic floors AT pitch = 270° (49152) while active (Mario platform = 0 but check at exact step)
        ctypes.memmove(b, snap_bitdw, mlen)
        s_idx = find_objs_by_bhv(b, BHV_SEESAW_PLATFORM)[0]
        soff = POOL + s_idx * SZ
        sx, sy, sz = rf32(b, soff + 160), rf32(b, soff + 164), rf32(b, soff + 168)
        set_mario_xyz(b, sx, sy + 50.0, sz)
        wu32(b, ADDR_MARIO_PLATFORM, soff)  # keep seesaw in player-driven branch (not oscillate_toward!)
        ws32(b, soff + 0xD0, 49_152)        # 270° = 0xC000
        wf32(b, soff + 0xF4, 0.0)
        g.step_game(GamePad(0, 0, 0))
        fl_at_270 = scan_dynamic_floors_for_obj(b, soff)

        # At 270° (49152 = 0xC000), all top/bottom deck faces have ny == 0.0 (vertical walls!);
        # the only 2 floor faces remaining are the tiny end-cap thickness strips (ny == 1.0),
        # so the main plank deck has 0 walkable floors.
        deck_floors_270 = [fl for fl in fl_at_270 if fl[1][1] < 0.99]
        ss_ok = (
            p_180_next == 32_768
            and v_180_next == -3.0
            and p_260_next == 0
            and v_260_next == 0.0
            and p_270_next == 0
            and len(deck_floors_270) == 0
            and len(fl_at_270) < fl_180
            and fl_180 > 0
        )
        ss_detail = (
            f"180°->({p_180_next},v={v_180_next},floors={fl_180}) | "
            f"260°(47331)->1f_snap({p_260_next},v={v_260_next}) | "
            f"270°(49152)_deck_floors={len(deck_floors_270)} (endcaps={len(fl_at_270)})"
        )
    results["claim_3_12_overextended_seesaw_260_270"] = (ss_ok, ss_detail)

    print("=== WAVE-4 LIVE-WASM + LIVE :18099 OP 11 REPORT ===")
    passed = 0
    for k, (ok, detail) in results.items():
        status = "PASS" if ok else "FAIL"
        if ok:
            passed += 1
        print(f"  [{status:4s}] {k:42s} | {detail}")
    print(f"Summary: {passed}/{len(results)} checks PASSED")
    if passed != len(results):
        sys.exit(1)


if __name__ == "__main__":
    main()
