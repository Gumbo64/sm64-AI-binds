#!/usr/bin/env python3
"""Reproducible live power-on (0-A, ZERO RAM edits) OOB Bully 27 Battery
activation + uphill punch bounce-back from v16 f=6000 on JP WASM.

Exports Frame-0 verified:
  venturi/runs/ds_swarm/shared_notes/v17_bitfs_0xa_oob_bully_battery_jp.m64
"""
import math
import struct
import sys
from pathlib import Path

VENTURI_DIR = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi")
sys.path.insert(0, str(VENTURI_DIR / "tools"))
sys.path.insert(0, str(VENTURI_DIR / "tools" / "jp_port"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import jp_core as jc  # noqa: E402
from sm64_binds import GamePad, SM64GameGenerator  # noqa: E402
from bitfs_0xa_neon_physics_audit import (  # noqa: E402
    JP_WASM,
    V16_M64,
    BTN_B,
    load_m64_pads,
    save_mem,
    load_mem,
    read_mario,
    read_obj,
    rs16,
)

CAM_YAW_ADDR = jc.JP["gLakituState"] + jc.LAKITU_yaw
OUT_M64 = VENTURI_DIR / "runs" / "ds_swarm" / "shared_notes" / "v17_bitfs_0xa_oob_bully_battery_jp.m64"


def stick_for_world_angle(cam_yaw_s16: int, target_yaw_rad: float, mag: int = 80):
    """Return (sx, sy) steering Mario toward world yaw target_yaw_rad (0=+Z, pi/2=+X)."""
    cam_rad = cam_yaw_s16 * math.pi / 32768.0
    rel = target_yaw_rad - cam_rad
    sx = max(-127, min(127, int(round(mag * math.sin(rel)))))
    sy = max(-127, min(127, int(round(-mag * math.cos(rel)))))
    return sx, sy


def steer_to(g, tx: float, tz: float, mag: int = 80, btn: int = 0) -> GamePad:
    m = read_mario(g)
    cam = rs16(g, CAM_YAW_ADDR)
    ang = math.atan2(tx - m["pos"][0], tz - m["pos"][2])
    sx, sy = stick_for_world_angle(cam, ang, mag)
    return GamePad(btn, sx, sy)


def write_m64_from_base(base_path: Path, extra_pads, out_path: Path) -> int:
    raw = bytearray(base_path.read_bytes())
    off = 0x400 if struct.unpack_from("<I", raw, 4)[0] >= 3 else 0x200
    old_n = (len(raw) - off) // 4
    new_n = old_n + len(extra_pads)
    struct.pack_into("<I", raw, 0x18, new_n)
    old_vi = struct.unpack_from("<I", raw, 0x0C)[0]
    struct.pack_into("<I", raw, 0x0C, old_vi + 2 * len(extra_pads))
    for p in extra_pads:
        assert (p.button & 0x8000) == 0, "A button forbidden in BitFS!"
        raw.extend(struct.pack(">Hbb", p.button, p.stick_x, p.stick_y))
    out_path.write_bytes(bytes(raw))
    return new_n


def verify_safe_settle(g, snap_hit, rec_to_hit):
    """Verify Mario survives 60+ neutral frames on Pyramid 1 while Bully 27
    oscillates OOB with exact zero friction and zero gravity."""
    for steer_f in (0, 5, 10, 15, 22, 30):
        for tx, tz in [(-1945.0, -715.0), (-1880.0, -680.0), (-1900.0, -600.0)]:
            load_mem(g, snap_hit)
            bo0 = read_obj(g, 27)
            y0, fv0 = bo0["pos"][1], bo0["fv"]
            rec_s = []
            ok = True
            for _ in range(steer_f):
                m = read_mario(g)
                dm = math.hypot(tx - m["pos"][0], tz - m["pos"][2])
                p = steer_to(g, tx, tz, mag=(70 if dm > 40 else 25 if dm > 15 else 0))
                g.step_game(p)
                rec_s.append(p)
                mn = read_mario(g)
                if mn["hp"] < 0x100 or mn["act"] == 0x010208B7:
                    ok = False
                    break
            if not ok:
                continue
            for _ in range(15):
                p = GamePad(0, 0, 0)
                g.step_game(p)
                rec_s.append(p)
            ms = read_mario(g)
            bs = read_obj(g, 27)
            if ms["hp"] < 0x100 or ms["fl_h"] <= -3070.0 or bs["act"] != 2:
                continue
            snap_end = save_mem(g)
            yaws = [bs["yaw"]]
            xs = [bs["pos"][0]]
            zs = [bs["pos"][2]]
            for _ in range(60):
                g.step_game(GamePad(0, 0, 0))
                mn = read_mario(g)
                bn = read_obj(g, 27)
                yaws.append(bn["yaw"])
                xs.append(bn["pos"][0])
                zs.append(bn["pos"][2])
                if mn["hp"] < 0x100 or mn["act"] == 0x010208B7 or mn["fl_h"] <= -3070.0:
                    ok = False
                    break
            bn = read_obj(g, 27)
            if ok and bn["act"] == 2 and abs(bn["pos"][1] - y0) < 0.01 and abs(bn["fv"] - fv0) < 0.01:
                load_mem(g, snap_end)
                return rec_to_hit + rec_s, ms, bs, yaws[:6], xs[:6], zs[:6]
    return None


def main():
    gen = SM64GameGenerator(JP_WASM.read_bytes())
    g = gen.create_game()
    for p in load_m64_pads(V16_M64):
        g.step_game(p)

    # Phase 1: Tilt Pyramid 1's SE rim without triggering Mario knockback invulnerability
    # until Bully 27 dips into lava (act=100) at f=6034.
    rec_pre = []
    for _ in range(95):
        m = read_mario(g)
        b = read_obj(g, 27)
        if b["act"] == 100:
            break
        dm = math.hypot(-1695.0 - m["pos"][0], -595.0 - m["pos"][2])
        p = steer_to(g, -1695.0, -595.0, mag=(80 if dm > 35 else 25 if dm > 12 else 0))
        g.step_game(p)
        rec_pre.append(p)

    # Phase 2: Run toward Bully 27 and punch (BTN_B) on t2=7 -> interrupts BULLY_ACT_LAVA_DEATH
    # at oPosY=-3181 (< -3149 -> objFloor == NULL!), sets Bully oForwardVel=46.4658 (3392/73),
    # and bounces Mario uphill (-48 u/f) back onto Pyramid 1!
    rec2 = []
    for t2 in range(18):
        b = read_obj(g, 27)
        if b["act"] == 2 and b["pos"][1] <= -3149.5:
            break
        btn = BTN_B if t2 == 7 else 0
        p = steer_to(g, b["pos"][0], b["pos"][2], mag=80, btn=btn)
        g.step_game(p)
        rec2.append(p)

    snap_hit = save_mem(g)
    res = verify_safe_settle(g, snap_hit, rec_pre + rec2)
    assert res is not None, "Failed to verify safe OOB Bully Battery recovery!"
    full_rec, ms, bs, yaws, xs, zs = res
    n_tot = write_m64_from_base(V16_M64, full_rec, OUT_M64)
    print(f"EXPORTED -> {OUT_M64} ({n_tot} inputs, 0 A-presses in BitFS, ZERO RAM edits)")
    print(f"  Bully 27: pos={tuple(round(v, 3) for v in bs['pos'])} act={bs['act']} fv={bs['fv']:.4f}")
    print(f"  Bully osc X[:4]={[round(v, 2) for v in xs[:4]]} Z[:4]={[round(v, 2) for v in zs[:4]]} yaws[:4]={yaws[:4]}")
    print(f"  Mario:    pos={tuple(round(v, 3) for v in ms['pos'])} fl={ms['fl_h']:.2f} hp={hex(ms['hp'])} act={hex(ms['act'])}")


if __name__ == "__main__":
    main()
