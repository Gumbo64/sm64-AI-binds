#!/usr/bin/env python3
"""
Wave-3 Live-WASM + RTX 4080 Triton Op 11 (`qstep_geo_screen`) Verification Suite
for Subtitle-Mined SM64 Claims (`docs/SUBTITLE_CLAIMS_AUDIT.md`).

Tests:
  1. Op 11 (`qstep_geo_screen`) Triton GPU kernel + TCP sidecar on ephemeral port :18101
     (NEVER touches live :18099!): bit-exact CPU parity + 1M trajectory throughput.
  2. Claim 3.9: TTC Pendulum `TTC_SPEED_RANDOM` (`accel ∈ {13, 42}`) + 4-call dust RNG
     advance live on `sm64_headless.us.wasm` + 65,536-seed dust-burn screening.
  3. Claim 2.17a: SSL Pyramid Elevator `6u` rollout deficit vs `+7u` clearance (`q=0..3`)
     live on `sm64_headless.us.wasm`.
  4. Claim 2.17b: SSL Homing Amp `gLakituState.goalPos` appear steering, Frame-1 chase
     yaw lock (`GIVE_UP` 152f carry), and delayed stun live on `sm64_headless.us.wasm`.
  5. Claim 3.4: Blue Coin Switch 240f window & WDW Water-Level Diamond freeze clone
     (`gWDWWaterLevelChanging == 1`) live on `sm64_headless.us.wasm`.
  6. Claim 3.5: Object Adoption (`oParentObj` slot reuse: Spiny despawn decrements
     Giant Goomba `oGoombaSize` 1 -> 0 at `0xF4`) live on `sm64_headless.us.wasm`.
"""
import ctypes
import json
import math
import socket
import struct
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, "/tmp/squad_wt/wt-subtitles-w3/venturi/tools")
sys.path.insert(0, "/tmp/squad_wt/wt-subtitles-w3/venturi/tools/jp_port")

import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

WASM_US = Path("/workspaces/sm64-combined/sm64-binds/WASM/sm64_headless.us.wasm")
REF_7310M = Path("/workspaces/sm64-combined/sm64-binds-jp/tas/tasvideos-7310M-120star.m64")
GPU_VENV_PY = Path("/workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python")

A = jc.US
MS = A["gMarioStates"]
POOL = A["gObjectPool"]
LAK = A["gLakituState"]
RNG_ADDR = A["gRandomSeed16"]
SZ = jc.OBJECT_SIZE

# Exact `build/us_web_headless/sm64.map` addresses
ADDR_WDW_CHANGING = 0xB8CA04
ADDR_ENV_REGIONS = 0xBB08A4
ADDR_ENV_LEVELS = 0xBB08B0
ADDR_TTC_SPEED = 0xBB0904
ADDR_FREE_OBJ_LIST = 0xB8C520  # gFreeObjectList? Let's inspect via pool chain too

BHV_BLUE_COIN_SWITCH = 0x7F98A0
BHV_HIDDEN_BLUE_COIN = 0x7F98C0
BHV_WATER_LEVEL_DIAMOND = 0x7F9940
BHV_HOMING_AMP = 0x7FA5F0
BHV_PYRAMID_ELEVATOR = 0x7FAE40
BHV_GOOMBA = 0x7FBBA0
BHV_ENEMY_LAKITU = 0x7FBDC0
BHV_SPINY = 0x7FBE90
BHV_TTC_PENDULUM = 0x7FC140

ACT_WALKING = 0x04000440
ACT_FORWARD_ROLLOUT = 0x010008A6
ACT_SOFT_BONK = 0x010208B6
ACT_AIR_HIT_WALL = 0x000008AA


def ru32(b, o):
    return ctypes.c_uint32.from_address(b + o).value


def ru16(b, o):
    return ctypes.c_uint16.from_address(b + o).value


def rs32(b, o):
    return ctypes.c_int32.from_address(b + o).value


def rs16(b, o):
    return ctypes.c_int16.from_address(b + o).value


def rf32(b, o):
    return ctypes.c_float.from_address(b + o).value


def wu32(b, o, v):
    ctypes.c_uint32.from_address(b + o).value = v


def ws16(b, o, v):
    ctypes.c_int16.from_address(b + o).value = v


def wu16(b, o, v):
    ctypes.c_uint16.from_address(b + o).value = v


def ws32(b, o, v):
    ctypes.c_int32.from_address(b + o).value = v


def wf32(b, o, v):
    ctypes.c_float.from_address(b + o).value = v


def set_mario_xyz(b, x, y, z):
    mobj = ru32(b, MS + 136)
    for ptr in (MS + 60, mobj + 0x20, mobj + 160):
        wf32(b, ptr, x)
        wf32(b, ptr + 4, y)
        wf32(b, ptr + 8, z)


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


def random_u16_step(s: int) -> int:
    if s == 22026:
        s = 0
    t1 = ((s & 0xFF) << 8) ^ s
    s = ((t1 & 0xFF) << 8) + ((t1 & 0xFF00) >> 8)
    t1 = (((t1 & 0xFF) << 1) ^ s) & 0xFFFF
    t2 = ((t1 >> 1) ^ 0xFF80) & 0xFFFF
    if (t1 & 1) == 0:
        return 0 if t2 == 43605 else (t2 ^ 0x1FF4) & 0xFFFF
    return (t2 ^ 0x8180) & 0xFFFF


def rng_calls_between(a: int, b: int, max_steps: int = 256):
    cur = a & 0xFFFF
    for k in range(max_steps + 1):
        if cur == (b & 0xFFFF):
            return k
        cur = random_u16_step(cur)
    return None


def stick_for_yaw(b, world_yaw_s16, mag=127):
    cy = rs16(b, LAK + jc.LAKITU_yaw)
    rel = (world_yaw_s16 - cy) * math.pi / 32768.0
    return (
        max(-127, min(127, int(round(mag * math.sin(rel))))),
        max(-127, min(127, int(round(-mag * math.cos(rel))))),
    )


GPU_OP11_AND_PENDULUM_TEST = r"""
import json, socket, struct, sys, threading, time
import numpy as np

sys.path.insert(0, "/tmp/squad_wt/wt-subtitles-w3/venturi/tools")
sys.path.insert(0, "/tmp/squad_wt/wt-subtitles-w3/venturi/engine/tools")

import venturi_gpu_sidecar as sidecar
from gpu_matrix.gpu_kernels import (
    HAS_GPU,
    OP11_HDR_FMT,
    QSTEP_CHK_CLIFF_CROSS,
    QSTEP_CHK_POCKET_207,
    QSTEP_CHK_PU_CELLS,
    QSTEP_CHK_SEAM_200U,
    QSTEP_CHK_SNAP_78U,
    QSTEP_CHK_STEEP_GAP,
    QSTEP_FLAG_VEL_FROM_YAW,
    cpu_qstep_geo_screen,
    gpu_qstep_geo_screen,
    gpu_ttc_pendulum_dust_screen,
)

def _rpc(conn, op, payload=b""):
    conn.sendall(struct.pack("<II", op, len(payload)) + payload)
    (rlen,) = struct.unpack("<I", sidecar._recv_exact(conn, 4))
    return sidecar._recv_exact(conn, rlen) if rlen > 0 else b""

def main():
    # Pick ephemeral port starting at 18101 (NEVER touch live :18099!)
    port = 18101
    for p in range(18101, 18120):
        try:
            s = socket.socket()
            s.bind(("127.0.0.1", p))
            s.close()
            port = p
            break
        except OSError:
            continue

    th = threading.Thread(target=sidecar.serve, args=("127.0.0.1", port, False), daemon=True)
    th.start()

    conn = None
    for _ in range(200):
        try:
            conn = socket.create_connection(("127.0.0.1", port), timeout=5.0)
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            break
        except OSError:
            time.sleep(0.05)
    assert conn is not None, "Ephemeral sidecar failed to start"

    try:
        info = json.loads(_rpc(conn, 1).decode())
        assert HAS_GPU and 11 in info["ops"], f"missing Op 11 in {info}"

        # 1. Targeted edge-case parity across all 6 geometry checks + negative s16 + PU wrap
        n_edge = 12
        px = np.array([100.5, 0.0, 0.0, -100.5, -100.5, 0.0, 65536.0 + 100.5, 8190.0, 0.0, 0.0, 0.0, 0.0], np.float32)
        py = np.array([80.0, 50.0, 0.0, 80.0, 80.0, 0.0, 80.0, 80.0, 50.0, 0.0, 0.0, 0.0], np.float32)
        pz = np.array([120.5, 4.0, -30.0, -200.5, -200.5, -10.0, 120.5, 120.5, 4.0, -30.0, -10.0, 0.0], np.float32)
        vx = np.array([0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 40.0, 0.0, 0.0, 0.0, 0.0], np.float32)
        vy = np.zeros(n_edge, np.float32)
        vz = np.array([100.0, 32.0, 80.0, 100.0, -100.0, 40.0, 100.0, 0.0, 32.0, 80.0, 40.0, 0.0], np.float32)
        yaw = np.zeros(n_edge, np.int32)

        cases = [
            (QSTEP_CHK_PU_CELLS | QSTEP_CHK_SNAP_78U | QSTEP_CHK_POCKET_207, (-8191.0, 8191.0), (-8191.0, 8191.0), 150.0, (100.0, 101.0, 195.0, 201.0), (0,0,0,0.5), (0,0,8,100), (0,1,0)),
            (QSTEP_CHK_PU_CELLS | QSTEP_CHK_STEEP_GAP, (-8191.0, 8191.0), (-8191.0, 8191.0), 150.0, (100.0, 101.0, 195.0, 201.0), (0.0, 50.0, 20.0, 0.5), (0,0,8,100), (0,1,0)),
            (QSTEP_CHK_PU_CELLS | QSTEP_CHK_SEAM_200U, (-8191.0, 8191.0), (-8191.0, 8191.0), 150.0, (100.0, 101.0, 195.0, 201.0), (0,0,0,0.5), (0.0, 30.0, 8.0, 100.0), (0,1,0)),
            (QSTEP_CHK_PU_CELLS | QSTEP_CHK_CLIFF_CROSS, (-8191.0, 8191.0), (-8191.0, 8191.0), 150.0, (100.0, 101.0, 195.0, 201.0), (0,0,0,0.5), (0,0,8,100), (0.0, 1.0, 5.0)),
        ]
        for cmask, pux, puz, fy, pock, gap, seam, cliff in cases:
            hdr = struct.pack(OP11_HDR_FMT, n_edge, cmask, *pux, *puz, fy, *pock, *gap, *seam, *cliff)
            body = b"".join(a.astype("<f4").tobytes() for a in (px, py, pz, vx, vy, vz)) + yaw.astype("<i4").tobytes()
            rep = _rpc(conn, 11, hdr + body)
            _, n_out, _ = struct.unpack_from("<III", rep, 0)
            assert n_out == n_edge
            gm = np.frombuffer(rep, dtype="<u4", count=n_edge, offset=12)
            gq = np.frombuffer(rep, dtype="<i4", count=n_edge, offset=12 + 4 * n_edge)
            cm, cq = cpu_qstep_geo_screen(px, py, pz, vx, vy, vz, yaw, cmask, pux, puz, fy, pock, gap, seam, cliff)
            assert np.array_equal(gm, cm) and np.array_equal(gq, cq), f"edge mismatch mask={cmask}: {gm} vs {cm}, {gq} vs {cq}"

        # 2. 100k random SoA bit-exact TCP roundtrip + yaw velocity test
        rng = np.random.default_rng(42)
        nr = 100_000
        rpx = rng.uniform(-200.0, 200.0, nr).astype(np.float32)
        rpy = rng.uniform(70.0, 155.0, nr).astype(np.float32)
        rpz = rng.uniform(-200.0, 200.0, nr).astype(np.float32)
        rvx = rng.uniform(-250.0, 250.0, nr).astype(np.float32)
        rvy = rng.uniform(-20.0, 20.0, nr).astype(np.float32)
        rvz = rng.uniform(-250.0, 250.0, nr).astype(np.float32)
        ryaw = rng.integers(-32768, 32768, nr, dtype=np.int32)
        cmask = QSTEP_CHK_PU_CELLS | QSTEP_CHK_SNAP_78U | QSTEP_CHK_CLIFF_CROSS
        hdr = struct.pack(OP11_HDR_FMT, nr, cmask, -8191.0, 8191.0, -8191.0, 8191.0, 150.0, -50.0, 50.0, -50.0, 50.0, 0.0, 100.0, 0.0, 10.0, 0.0, 0.0, 20.0, 100.0, 0.7071, 0.7071, 10.0)
        body = b"".join(a.astype("<f4").tobytes() for a in (rpx, rpy, rpz, rvx, rvy, rvz)) + ryaw.astype("<i4").tobytes()
        t0 = time.perf_counter()
        rep = _rpc(conn, 11, hdr + body)
        tcp_ms = (time.perf_counter() - t0) * 1000.0
        gpu_us, n_out, n_hits = struct.unpack_from("<III", rep, 0)
        gm = np.frombuffer(rep, dtype="<u4", count=nr, offset=12)
        gq = np.frombuffer(rep, dtype="<i4", count=nr, offset=12 + 4 * nr)
        cm, cq = cpu_qstep_geo_screen(rpx, rpy, rpz, rvx, rvy, rvz, ryaw, cmask, (-8191.0, 8191.0), (-8191.0, 8191.0), 150.0, (-50.0, 50.0, -50.0, 50.0), (0.0, 100.0, 0.0, 10.0), (0.0, 0.0, 20.0, 100.0), (0.7071, 0.7071, 10.0))
        assert np.array_equal(gm, cm) and np.array_equal(gq, cq), f"100k parity mismatch!"

        # Also verify QSTEP_FLAG_VEL_FROM_YAW path
        ym_gpu, yq_gpu, _ = gpu_qstep_geo_screen(rpx[:4096], rpy[:4096], rpz[:4096], np.abs(rvx[:4096]), rvy[:4096], rvz[:4096], ryaw[:4096], QSTEP_CHK_PU_CELLS | QSTEP_CHK_CLIFF_CROSS | QSTEP_FLAG_VEL_FROM_YAW, cliff_plane=(0.0, 1.0, 15.0))
        ym_cpu, yq_cpu = cpu_qstep_geo_screen(rpx[:4096], rpy[:4096], rpz[:4096], np.abs(rvx[:4096]), rvy[:4096], rvz[:4096], ryaw[:4096], QSTEP_CHK_PU_CELLS | QSTEP_CHK_CLIFF_CROSS | QSTEP_FLAG_VEL_FROM_YAW, cliff_plane=(0.0, 1.0, 15.0))
        assert np.array_equal(ym_gpu, ym_cpu) and np.array_equal(yq_gpu, yq_cpu), "vel_from_yaw parity mismatch"

        # 3. 1M (1,048,576) Triton kernel throughput benchmark
        nb = 1_048_576
        ang = np.linspace(0.0, 2.0 * np.pi, nb, dtype=np.float32)
        bvx = 160.0 * np.sin(ang)
        bvz = 160.0 * np.cos(ang)
        import torch, triton
        from gpu_matrix.gpu_kernels import _triton_qstep_geo_screen_kernel
        d_px = torch.zeros(nb, dtype=torch.float32, device="cuda")
        d_py = torch.full((nb,), 80.0, dtype=torch.float32, device="cuda")
        d_pz = torch.zeros(nb, dtype=torch.float32, device="cuda")
        d_vx = torch.from_numpy(bvx).to("cuda")
        d_vy = torch.zeros(nb, dtype=torch.float32, device="cuda")
        d_vz = torch.from_numpy(bvz).to("cuda")
        d_yaw = torch.zeros(nb, dtype=torch.int32, device="cuda")
        d_m = torch.empty(nb, dtype=torch.uint32, device="cuda")
        d_q = torch.empty(nb, dtype=torch.int32, device="cuda")
        grid = (triton.cdiv(nb, 512),)
        cm = QSTEP_CHK_PU_CELLS | QSTEP_CHK_SNAP_78U | QSTEP_CHK_POCKET_207
        _triton_qstep_geo_screen_kernel[grid](d_px, d_py, d_pz, d_vx, d_vy, d_vz, d_yaw, cm, False, -8191.0, 8191.0, -8191.0, 8191.0, 150.0, 79.5, 80.5, -1.0, 1.0, 0.0, 0.0, 0.0, 0.5, 0.0, 0.0, 8.0, 100.0, 0.0, 1.0, 0.0, d_m, d_q, nb, BLOCK=512)
        torch.cuda.synchronize()
        t0 = time.perf_counter()
        for _ in range(20):
            _triton_qstep_geo_screen_kernel[grid](d_px, d_py, d_pz, d_vx, d_vy, d_vz, d_yaw, cm, False, -8191.0, 8191.0, -8191.0, 8191.0, 150.0, 79.5, 80.5, -1.0, 1.0, 0.0, 0.0, 0.0, 0.5, 0.0, 0.0, 8.0, 100.0, 0.0, 1.0, 0.0, d_m, d_q, nb, BLOCK=512)
        torch.cuda.synchronize()
        kern_ms = (time.perf_counter() - t0) * 1000.0 / 20.0
        rate_b = (nb / (kern_ms / 1000.0)) / 1e9
        hits_1m = int((d_q >= 0).sum().item())

        # 4. Claim 3.9: 65,536-seed TTC Pendulum 4-call dust-burn screen
        bd, post_r, dperf = gpu_ttc_pendulum_dust_screen(max_dust_frames=16, target_accel_42=True, require_zero_delay=True)
        solved_pct = 100.0 * float(np.count_nonzero(bd >= 0)) / 65536.0
        stats = json.loads(_rpc(conn, 6).decode())
        print(f"OK|port={port} device={info['device']} parity_100k=EXACT hits_100k={n_hits} tcp100k={tcp_ms:.2f}ms kern_1M={kern_ms:.4f}ms ({rate_b:.2f}B traj/s, hits={hits_1m}) dust_screen_65k={solved_pct:.2f}% in {dperf['elapsed_s']*1000:.2f}ms calls={stats['op11_qstep_geo_screen']['calls']}")
    finally:
        try:
            _rpc(conn, 7)
        except Exception:
            pass
        conn.close()

if __name__ == "__main__":
    main()
"""


def run_gpu_op11_test():
    if not GPU_VENV_PY.exists():
        return (False, f"missing {GPU_VENV_PY}")
    tmp_dir = Path("/tmp/triton_w3_op11")
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_py = tmp_dir / "test_op11.py"
    tmp_py.write_text(GPU_OP11_AND_PENDULUM_TEST)
    proc = subprocess.run(
        [str(GPU_VENV_PY), "-I", str(tmp_py)],
        cwd=str(tmp_dir),
        capture_output=True,
        text=True,
        timeout=60,
    )
    for line in proc.stdout.splitlines():
        if line.startswith("OK|"):
            return (True, line[3:])
    return (False, f"rc={proc.returncode} stdout={proc.stdout.strip()} stderr={proc.stderr.strip()}")


def main():
    results = {}

    # 1. Triton Op 11 sidecar + 65k dust-burn screen
    results["op11_triton_sidecar_18101_and_dust"] = run_gpu_op11_test()

    # 2. Replay 7310M once on live sm64_headless.us.wasm to capture clean course snapshots
    gen = SM64GameGenerator(WASM_US.read_bytes())
    inps = read_m64(REF_7310M)
    g = gen.create_game()
    b = jc._base_ptr(g)
    mlen = g.memory.data_len(g.store)

    snap_ssl = None
    snap_thi = None
    snap_wdw = None
    snap_ttc = None
    snap_bob_walk = None

    for f, inp in enumerate(inps):
        g.step_game(GamePad(*inp))
        lvl = rs16(b, A["gCurrLevelNum"])
        area = rs16(b, A["gCurrAreaIndex"])

        if snap_bob_walk is None and lvl == 9 and area == 1 and 20900 <= f <= 22000:
            if ru32(b, MS + 12) == ACT_WALKING and rf32(b, MS + 84) >= 24.0:
                snap_bob_walk = ctypes.string_at(b, mlen)
        if snap_ssl is None and lvl == 8 and area == 2 and f >= 70900:
            if find_objs_by_bhv(b, BHV_PYRAMID_ELEVATOR) and find_objs_by_bhv(b, BHV_HOMING_AMP):
                snap_ssl = ctypes.string_at(b, mlen)
        if snap_thi is None and lvl == 13 and area == 1 and 94975 <= f <= 95005:
            spis = find_objs_by_bhv(b, BHV_SPINY)
            gooms = find_objs_by_bhv(b, BHV_GOOMBA)
            if any(rs32(b, POOL + g_i * SZ + 0xF4) == 1 for g_i in gooms) and any(rs32(b, POOL + s * SZ + 332) in (0, 2) for s in spis):
                snap_thi = ctypes.string_at(b, mlen)
        if snap_wdw is None and lvl == 11 and area == 1 and f >= 106400:
            if find_objs_by_bhv(b, BHV_WATER_LEVEL_DIAMOND) and find_objs_by_bhv(b, BHV_BLUE_COIN_SWITCH) and find_objs_by_bhv(b, BHV_HIDDEN_BLUE_COIN):
                snap_wdw = ctypes.string_at(b, mlen)
        if snap_ttc is None and lvl == 14 and area == 1 and f >= 120000:
            if find_objs_by_bhv(b, BHV_TTC_PENDULUM):
                snap_ttc = ctypes.string_at(b, mlen)
                break

    # ------------------------------------------------------------------
    # TEST 2: Claim 3.9 — TTC Pendulum RANDOM accel {13, 42} + 4-call dust RNG
    # ------------------------------------------------------------------
    pend_ok = False
    pend_detail = "TTC snapshot missing"
    if snap_ttc is not None:
        ctypes.memmove(b, snap_ttc, mlen)
        ws16(b, ADDR_TTC_SPEED, 2)  # TTC_SPEED_RANDOM
        pidxs = find_objs_by_bhv(b, BHV_TTC_PENDULUM)
        p_off = POOL + pidxs[0] * SZ
        # Keep Mario safely idling on TTC start clock platform while pendulum swings in RANDOM mode
        wf32(b, p_off + 0xF4, 1.0)
        wf32(b, p_off + 0xF8, 6500.0)
        wf32(b, p_off + 0xFC, 0.0)
        wf32(b, p_off + 0x100, 13.0)
        ws32(b, p_off + 0x104, 0)
        accels = set()
        for _ in range(900):
            set_mario_xyz(b, 1417.0, -4822.0, -548.0)
            wu32(b, MS + 12, 0x0C400201)  # ACT_IDLE
            wf32(b, MS + 72, 0.0)
            wf32(b, MS + 76, 0.0)
            wf32(b, MS + 80, 0.0)
            g.step_game(GamePad(0, 0, 0))
            if rs16(b, p_off + 0x74) != 0:
                accels.add(round(rf32(b, p_off + 0x100), 1))
        # Verify 1 frame of Mario dust (Z crouch-slide / braking skid) advances gRandomSeed16 by exact +4 calls!
        dust_calls = []
        if snap_bob_walk is not None:
            ctypes.memmove(b, snap_bob_walk, mlen)
            mobj = ru32(b, MS + 136)
            for i in range(240):
                off = POOL + i * SZ
                if off != mobj:
                    ws16(b, off + 0x74, 0)
            myaw = rs16(b, MS + 46)
            sx, sy = stick_for_yaw(b, myaw, 127)
            for step_i in range(6):
                btn = 0x2000 if step_i == 0 else 0  # Z crouch-slide emits PARTICLE_DUST!
                r_pre = ru16(b, RNG_ADDR)
                g.step_game(GamePad(btn, sx, sy))
                r_post = ru16(b, RNG_ADDR)
                act_now = ru32(b, MS + 12)
                d = rng_calls_between(r_pre, r_post, 64)
                if d is not None and d > 0:
                    dust_calls.append((hex(act_now), d))
        pend_ok = accels == {13.0, 42.0} and any(d == 4 for _, d in dust_calls)
        pend_detail = f"TTC_RANDOM observed_accels={sorted(accels)} isolated_dust_rng_deltas={dust_calls[:4]}"
    results["claim_3_9_ttc_pendulum_random_dust"] = (pend_ok, pend_detail)

    # ------------------------------------------------------------------
    # TEST 3: Claim 2.17a — SSL Pyramid Elevator 6u Rollout Deficit vs +7u Escape
    # ------------------------------------------------------------------
    elev_ok = False
    elev_detail = "SSL snapshot missing"
    if snap_ssl is not None:
        def run_ssl_rollout(extra_y: float):
            ctypes.memmove(b, snap_ssl, mlen)
            eidx = find_objs_by_bhv(b, BHV_PYRAMID_ELEVATOR)[0]
            eoff = POOL + eidx * SZ
            ex, ey, ez = 0.0, 3500.0, 256.0
            # Put elevator cleanly in CONSTANT_VELOCITY (-10 u/f) well above bottom (y=3500)
            ws32(b, eoff + 332, 2)
            wf32(b, eoff + 164, ey)
            wf32(b, eoff + 180, -10.0)
            # Start Mario inside elevator at z_rel=200 moving +Z at fv=22 in ACT_FORWARD_ROLLOUT
            set_mario_xyz(b, ex, ey + extra_y, ez + 200.0)
            wu32(b, MS + 12, ACT_FORWARD_ROLLOUT)
            ws16(b, MS + 0x18, 0)  # actionState = 0 -> sets vel[1] = 30.0 on frame 0!
            ws16(b, MS + 0x2E, 0)  # faceAngle[1] = 0 (+Z)
            wf32(b, MS + 0x54, 22.0)
            wf32(b, MS + 0x4C, 30.0)
            wf32(b, MS + 0x50, 22.0)
            max_z = 200.0
            max_y_rel = extra_y
            for _ in range(18):
                g.step_game(GamePad(0, 0, 0))
                my = rf32(b, MS + 64)
                mz = rf32(b, MS + 68) - ez
                ey_now = rf32(b, eoff + 164)
                max_z = max(max_z, mz)
                max_y_rel = max(max_y_rel, my - ey_now)
            escaped = max_z > 412.0
            return (round(max_y_rel, 2), round(max_z, 2), escaped)

        r_base = run_ssl_rollout(0.0)
        r_plus6 = run_ssl_rollout(6.0)
        r_plus7 = run_ssl_rollout(7.0)
        elev_ok = (not r_base[2]) and (not r_plus6[2]) and r_plus7[2]
        elev_detail = f"y+0={r_base} y+6={r_plus6} y+7={r_plus7}"
    results["claim_2_17_ssl_elevator_6u_deficit"] = (elev_ok, elev_detail)

    # ------------------------------------------------------------------
    # TEST 4: Claim 2.17b — SSL Homing Amp Frame-1 Angle + Delayed Stun
    # ------------------------------------------------------------------
    amp_ok = False
    amp_detail = "SSL Amp missing"
    if snap_ssl is not None:
        ctypes.memmove(b, snap_ssl, mlen)
        aidx = find_objs_by_bhv(b, BHV_HOMING_AMP)[0]
        aoff = POOL + aidx * SZ
        hx, hy, hz = rf32(b, aoff + 356), rf32(b, aoff + 360), rf32(b, aoff + 364)
        # Ensure inactive state and place Mario inside 800u to trigger APPEAR (act=1)
        ws32(b, aoff + 332, 0)
        set_mario_xyz(b, hx + 400.0, hy, hz + 400.0)
        g.step_game(GamePad(0, 0, 0))
        act_appear = rs32(b, aoff + 332)
        yaw0 = rs16(b, aoff + 200)
        # Step through 91 frames of APPEAR -> verify yaw turns toward gLakituState.goalPos & enters CHASE (act=2)
        for _ in range(95):
            set_mario_xyz(b, hx + 400.0, hy, hz + 400.0)
            g.step_game(GamePad(0, 0, 0))
            if rs32(b, aoff + 332) == 2:
                break
        act_chase = rs32(b, aoff + 332)
        yaw_chase1 = rs16(b, aoff + 200)
        # Exit 1500u home radius -> enters GIVE_UP (act=3) carrying Frame-1 yaw at fv=15.0!
        set_mario_xyz(b, hx + 2000.0, hy, hz)
        g.step_game(GamePad(0, 0, 0))
        act_giveup = rs32(b, aoff + 332)
        # Arm delayed stun while in GIVE_UP (where check_amp_attack() never runs!)
        wu32(b, aoff + 0x134, 0x80008000)  # INT_STATUS_INTERACTED
        g.step_game(GamePad(0, 0, 0))
        giveup_yaw = rs16(b, aoff + 200)
        giveup_fv = rf32(b, aoff + 184)
        # Finish 152f GIVE_UP -> resets to INACTIVE (0) with stale oInteractStatus preserved!
        for _ in range(155):
            g.step_game(GamePad(0, 0, 0))
        act_reset = rs32(b, aoff + 332)
        # Re-trigger APPEAR -> CHASE without touching Mario: delayed stun fires on frame 1 of CHASE (act=4 cooldown)!
        set_mario_xyz(b, hx + 200.0, hy, hz + 200.0)
        hit_cooldown = False
        for _ in range(100):
            g.step_game(GamePad(0, 0, 0))
            if rs32(b, aoff + 332) == 4:
                hit_cooldown = True
                break
        amp_ok = (act_appear == 1 and act_chase == 2 and act_giveup == 3 and giveup_fv == 15.0 and act_reset == 0 and hit_cooldown)
        amp_detail = f"appear={act_appear} chase={act_chase} yaw0={yaw0}->chase1={yaw_chase1} giveup=(act={act_giveup},fv={giveup_fv},yaw={giveup_yaw}) delayed_stun_cooldown={hit_cooldown}"
    results["claim_2_17_ssl_homing_amp_frame1_stun"] = (amp_ok, amp_detail)

    # ------------------------------------------------------------------
    # TEST 5: Claim 3.4 — Blue Coin Switch 240f + WDW Water-Level Freeze Clone
    # ------------------------------------------------------------------
    wdw_ok = False
    wdw_detail = "WDW snapshot missing"
    if snap_wdw is not None:
        # 5a: Blue coin switch 240f window & hidden blue coin linkage
        ctypes.memmove(b, snap_wdw, mlen)
        sw_idx = find_objs_by_bhv(b, BHV_BLUE_COIN_SWITCH)[0]
        sw_off = POOL + sw_idx * SZ
        bc_idxs = find_objs_by_bhv(b, BHV_HIDDEN_BLUE_COIN)
        bc_off = POOL + bc_idxs[0] * SZ
        bc_link_ok = (ru32(b, bc_off + 0xF8) == POOL + sw_idx * SZ)
        # Trigger switch ticking (ACT_TICKING = 2) and count active frames until deletion
        ws32(b, sw_off + 332, 2)
        ws32(b, sw_off + 340, 0)
        g.step_game(GamePad(0, 0, 0))
        bc_active = rs32(b, bc_off + 332) == 2
        ticks = 0
        for _ in range(260):
            g.step_game(GamePad(0, 0, 0))
            if rs16(b, sw_off + 0x74) == 0:
                break
            ticks += 1

        # 5b: WDW Water-Level Diamond freeze clone
        ctypes.memmove(b, snap_wdw, mlen)
        d_idxs = find_objs_by_bhv(b, BHV_WATER_LEVEL_DIAMOND)
        # Pick highest & lowest diamonds
        d_sorted = sorted(d_idxs, key=lambda idx: rf32(b, POOL + idx * SZ + 164))
        d_low, d_high = d_sorted[0], d_sorted[-1]
        dl_off, dh_off = POOL + d_low * SZ, POOL + d_high * SZ
        # Ensure diamonds are in IDLE (act=1) and set low water level first
        target_high = int(rf32(b, dh_off + 164))
        ws32(b, ADDR_ENV_LEVELS, int(rf32(b, dl_off + 164)))
        ws32(b, dh_off + 332, 1)
        ws32(b, dh_off + 0xF8, target_high)
        # Touch high diamond to start water rising at +10 u/f (gWDWWaterLevelChanging == 1)
        dx, dy, dz = rf32(b, dh_off + 160), rf32(b, dh_off + 164), rf32(b, dh_off + 168)
        set_mario_xyz(b, dx, dy, dz)
        for _ in range(15):
            g.step_game(GamePad(0, 0, 0))
        chg_flag = rs16(b, ADDR_WDW_CHANGING)
        # Clone replaces original mid-transition -> original deactivates while gWDWWaterLevelChanging remains 1!
        ws16(b, dh_off + 0x74, 0)
        g.step_game(GamePad(0, 0, 0))
        wl_mid = rs32(b, ADDR_ENV_LEVELS)
        set_mario_xyz(b, rf32(b, dl_off + 160), rf32(b, dl_off + 164), rf32(b, dl_off + 168))
        for _ in range(20):
            g.step_game(GamePad(0, 0, 0))
        wl_frozen = rs32(b, ADDR_ENV_LEVELS)
        other_blocked = rs32(b, dl_off + 332) == 1
        wdw_ok = (
            bc_link_ok
            and bc_active
            and (235 <= ticks <= 245)
            and chg_flag == 1
            and wl_frozen == wl_mid
            and wl_frozen != target_high
            and other_blocked
        )
        wdw_detail = f"blue_coin_link={bc_link_ok} active={bc_active} tick_len={ticks}f | water_freeze: mid={wl_mid} frozen={wl_frozen} target={target_high} chg_flag={chg_flag} other_blocked={other_blocked}"
    results["claim_3_4_blue_coin_and_wdw_water_freeze"] = (wdw_ok, wdw_detail)

    # ------------------------------------------------------------------
    # TEST 6: Claim 3.5 — Object Adoption (`oParentObj` Spiny -> Giant Goomba Shrink)
    # ------------------------------------------------------------------
    adopt_ok = False
    adopt_detail = "THI snapshot missing"
    if snap_thi is not None:
        ctypes.memmove(b, snap_thi, mlen)
        spis = find_objs_by_bhv(b, BHV_SPINY)
        gooms = find_objs_by_bhv(b, BHV_GOOMBA)
        # Find a thrown/walking spiny whose parentObj points to the freed Lakitu slot and a Huge Goomba (oGoombaSize == 1 at 0xF4)
        huge_gooms = [gi for gi in gooms if rs32(b, POOL + gi * SZ + 0xF4) == 1]
        paired = None
        for si in spis:
            if rs32(b, POOL + si * SZ + 332) not in (0, 2):
                continue
            pptr = ru32(b, POOL + si * SZ + 0x68)  # o->parentObj
            if POOL <= pptr < POOL + 240 * SZ:
                li = (pptr - POOL) // SZ
                if li != si:
                    paired = (si, li)
                    break
        if paired is not None and huge_gooms:
            si, li = paired
            gi = huge_gooms[0]
            soff = POOL + si * SZ
            loff = POOL + li * SZ
            goff = POOL + gi * SZ
            # Huge Goomba occupies freed Lakitu slot `li` via gFreeObjectList reuse;
            # preserve `0x00..0x88` list/scene-graph headers while adopting Goomba rawData+behavior (`0x88..0x210`)!
            g_payload = ctypes.string_at(b + goff + 0x88, 0x210 - 0x88)
            ctypes.memmove(b + loff + 0x88, g_payload, 0x210 - 0x88)
            size_before = rs32(b, loff + 0xF4)
            # Move Mario > 2500u from Spiny so spiny_check_active() executes:
            #   o->parentObj->oEnemyLakituNumSpinies -= 1;
            sx, sy, sz = rf32(b, soff + 160), rf32(b, soff + 164), rf32(b, soff + 168)
            set_mario_xyz(b, sx + 4000.0, sy, sz)
            g.step_game(GamePad(0, 0, 0))
            spiny_deleted = rs16(b, soff + 0x74) == 0
            size_after = rs32(b, loff + 0xF4)
            adopt_ok = (size_before == 1 and spiny_deleted and size_after == 0)
            adopt_detail = f"spiny_slot={si} parent_slot={li} goomba_oGoombaSize(0xF4): {size_before}->{size_after} spiny_deleted={spiny_deleted}"
    results["claim_3_5_spiny_goomba_parent_adoption"] = (adopt_ok, adopt_detail)

    print("=== WAVE-3 LIVE-WASM + RTX 4080 TRITON OP 11 REPORT ===")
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
