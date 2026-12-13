"""Batch BitFS controls on CUDA. Run --verify MOVIE for JP normal parity."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time


def trace(movie, steer=False):
    """Read behavior inputs, optionally exchanging states and pads with the Rust test."""
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jp_port"))
    import jp_core as j
    from sm64_binds import SM64GameGenerator

    wasm = Path("/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm")
    gen = SM64GameGenerator(wasm.read_bytes())
    game = gen.create_game()
    state = j.FastState(game, j.JP)
    pads = j.load_m64(movie)[1]
    if len(pads) < 3600:
        raise ValueError("Movie ends before frame 3600")
    start = 3286 if steer else 3279
    for pad in pads[:start]:
        game.step_game(pad)
    obj, = (o for o in j.scan_jp_objects(state) if o["pos"] == (-1945, -3225, -715))
    platform = j.JP["gObjectPool"] + obj["slot"] * j.OBJECT_SIZE
    mario = j.read_u32(state.base, j.JP["gMarioStates"] + j.MARIO_marioObj)
    rows = []
    for frame in range(start, start + 81 if steer else 3601):
        on = j.read_u32(state.base, mario + 0x214) == platform
        normal = [j.read_f32(state.base, platform + off) for off in (244, 248, 252)]
        if steer:
            floor = j.read_u32(state.base, j.JP["gMarioStates"] + 104)
            if (not on or not floor or j.read_u32(state.base, floor + 44) != platform
                    or j.read_i32(state.base, platform + 0x10C) != 1
                    or state.health < 256 or state.action & 0x800):
                raise ValueError(f"Lost grounded contact at {frame}")
            print(*state.pos, *state.vel, *normal, state.lakitu_yaw, flush=True)
            if frame < start + 80:
                game.step_game(j.GamePad(*map(int, input().split())))
            continue
        delta = [j.read_f32(state.base, mario + j.OBJ_oPosX + i * 4) - obj["pos"][i]
                 for i in (0, 2)]
        rows.append([*normal, *delta, on])
        if frame < 3600:
            game.step_game(pads[frame])
            if j.read_i32(state.base, platform + 0x10C) != on:
                raise ValueError(f"Platform flag mismatch after {frame}")
    if not steer:
        print(json.dumps(rows))


# WASM and CUDA have separate project environments.
if __name__ == "__main__" and sys.argv[1:2] in (["--trace"], ["--steer"]):
    trace(sys.argv[2], sys.argv[1] == "--steer")
    sys.exit()

import torch
import triton
import triton.language as tl


@triton.jit
def _approach(src, goal):
    diff = goal - src
    return tl.where(src <= goal,
                    tl.where(diff < 0.01, goal, src + 0.01),
                    tl.where(diff > -0.01, goal, src - 0.01))


@triton.jit
def _normal(nx, ny, nz, dx, dz, on):
    # C rounds sqrtf and the reciprocal separately. Disable FMA at launch.
    inv = tl.div_rn(1.0, tl.sqrt_rn(dx * dx + 250000.0 + dz * dz))
    return (_approach(nx, tl.where(on, dx * inv, 0.0)),
            _approach(ny, tl.where(on, 500.0 * inv, 1.0)),
            _approach(nz, tl.where(on, dz * inv, 0.0)))


@triton.jit
def _parity(rows, out, count):
    nx = tl.load(rows)
    ny = tl.load(rows + 1)
    nz = tl.load(rows + 2)
    for i in range(count):
        row = rows + i * 6
        nx, ny, nz = _normal(nx, ny, nz, tl.load(row + 3), tl.load(row + 4),
                             tl.load(row + 5) != 0)
        tl.store(out + i * 3, nx)
        tl.store(out + i * 3 + 1, ny)
        tl.store(out + i * 3 + 2, nz)


def verify(movie):
    python = "/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python"
    rows = json.loads(subprocess.check_output([python, __file__, "--trace", movie]))
    data = torch.tensor(rows, device="cuda", dtype=torch.float32)
    expected = data[1:, :3].contiguous()
    actual = torch.empty_like(expected)
    _parity[(1,)](data, actual, len(expected), enable_fp_fusion=False)
    bad = (actual.view(torch.int32) != expected.view(torch.int32)).nonzero()
    if len(bad):
        i, axis = bad[0].tolist()
        raise AssertionError(f"{len(bad)} mismatches, first f{i+3280} axis {axis}: "
                             f"{actual[i].tolist()} vs {expected[i].tolist()}")
    # Also check the vectorized rollout path with a fresh WASM input per lane.
    states = data.new_zeros((len(expected), 10))
    states[:, 6:9] = data[:-1, :3]
    states[:, [0, 2, 9]] = data[:-1, 3:]
    parallel = screen(states, data.new_zeros((1, len(expected), 3)))[:, 6:9]
    if not torch.equal(parallel.contiguous().view(torch.int32), expected.view(torch.int32)):
        raise AssertionError("Batched rollout normal mismatch")
    peak = actual[:, (0, 2)].norm(dim=1).max().item()
    if peak < 0.50:
        raise ValueError("Reference did not reach extreme tilt")
    print(f"JP f3279..3600: {actual.numel()} components bit-exact, peak {peak:.6f}")


@triton.jit
def _rollout(initial, controls, result, n, steps, BLOCK: tl.constexpr):
    lane = tl.program_id(0) * BLOCK + tl.arange(0, BLOCK)
    mask = lane < n
    src = initial + lane * 10
    x = tl.load(src, mask, 0.)
    y = tl.load(src + 1, mask, 0.)
    z = tl.load(src + 2, mask, 0.)
    vx = tl.load(src + 3, mask, 0.)
    vy = tl.load(src + 4, mask, 0.)
    vz = tl.load(src + 5, mask, 0.)
    nx = tl.load(src + 6, mask, 0.)
    ny = tl.load(src + 7, mask, 1.)
    nz = tl.load(src + 8, mask, 0.)
    on = tl.load(src + 9, mask, 0.) != 0.
    peak = tl.where(on, nx * nx + nz * nz, 0.)
    air = tl.full((BLOCK,), 0, tl.int32)
    for t in range(steps):
        cmd = controls + (t * n + lane) * 3
        ux = tl.load(cmd, mask, 0.)
        uz = tl.load(cmd + 1, mask, 0.)
        mode = tl.load(cmd + 2, mask, 0.)
        nx, ny, nz = _normal(nx, ny, nz, x, z, on)
        slide = on & (mode == 1.)
        dive = on & (mode == 2.)
        roll = on & (mode == 3.)
        # Approximate acceleration and slope drift. Dive/roll are one-tick
        # impulses. A walk off the moving square starts free fall.
        accel = tl.where(on, tl.where(slide, 0.6, 2.4), 0.45)
        accel += tl.where(dive, 15., tl.where(roll, 6., 0.))
        drag = tl.where(on & ~slide, 0.93, 0.99)
        slope = tl.where(slide, 7., tl.where(on, 2., 0.))
        vx = vx * drag + accel * ux + slope * nx
        vz = vz * drag + accel * uz + slope * nz
        x += vx
        z += vz
        vy = tl.where(dive, 12., tl.where(roll, 30., vy))
        length = tl.sqrt(nx * nx + ny * ny + nz * nz)
        surface = (307. * length - nx * x - nz * z) / tl.maximum(ny, 0.1)
        inside = (tl.abs(x - nx * 307. / length) <= 306.) & (
            tl.abs(z - nz * 307. / length) <= 306.)
        landing = (vy <= 0.) & (y >= surface) & (y + vy <= surface)
        on = inside & ~dive & ~roll & (on | landing)
        y = tl.where(on, surface, y + vy)
        vy = tl.where(on, 0., tl.maximum(vy - 4., -75.))
        air += (~on).to(tl.int32)
        peak = tl.where(on, tl.maximum(peak, nx * nx + nz * nz), peak)
    dst = result + lane * 12
    values = (x, y, z, vx, vy, vz, nx, ny, nz, on.to(tl.float32), tl.sqrt(peak), air)
    for i in tl.static_range(12):
        tl.store(dst + i, values[i], mask)


def screen(initial, controls):
    """[N,10] pivot-relative xyz, velocity, normal, contact (0/1).
    [T,N,3] world stick x,z (unit disk), mode (0 walk, 1 slide, 2 dive,
    3 roll). Returns final state plus peak grounded tilt and air-frame count.
    """
    if (initial.ndim != 2 or initial.shape[1] != 10 or controls.ndim != 3
            or controls.shape[1:] != (len(initial), 3) or not len(initial)
            or not len(controls)):
        raise ValueError("Expected nonempty [N,10] states and [T,N,3] controls")
    if initial.device != controls.device or any(
            not t.is_cuda or t.dtype != torch.float32 for t in (initial, controls)):
        raise ValueError("Use float32 tensors on the same CUDA device")
    with torch.cuda.device(initial.device):
        result = initial.new_empty((len(initial), 12))
        _rollout[(triton.cdiv(len(initial), 128),)](
            initial.contiguous(), controls.contiguous(), result, len(initial),
            len(controls), BLOCK=128, enable_fp_fusion=False)
    return result


def benchmark():
    n, steps = 16387, 96
    states = torch.zeros((n, 10), device="cuda", dtype=torch.float32)
    states[:, [1, 7, 9]] = states.new_tensor([307., 1., 1.])
    cmd = states.new_zeros((steps, n, 3))
    lane = torch.arange(n, device="cuda")
    t = torch.arange(steps, device="cuda")[:, None]
    phase = (t + lane % 32) % 48
    swing = torch.where(phase < 24, 1., -1.) * (0.45 + 0.1 * lane / n)
    cmd[:, :, 0] = swing - 0.26
    cmd[:, :, 1] = swing + 0.26
    cmd[:, :, 2] = torch.where(t == 12 + lane % 23, lane % 4, 0)
    # Independent branch checks including an edge departure and landing.
    cmd[:, :5] = 0.
    cmd[0, 1:4, 2] = states.new_tensor([1, 2, 3])
    states[1, 3] = 12.
    states[4, 0] = 305.
    states[4, 3] = 32.
    first = screen(states, cmd[:1])
    assert first[:5, 9].tolist() == [1., 1., 0., 0., 0.]
    assert first[1, 3] > 11.5 and first[3, 1] > first[2, 1] > 307.
    out = screen(states, cmd)
    assert torch.isfinite(out).all() and out[0, 10] == 0.
    assert out[2, 9] == out[3, 9] == 1. and out[3, 11] > out[2, 11] > 0.
    assert out[4, 9] == 0. and out[4, 1] < 0.
    torch.cuda.synchronize()
    start = time.perf_counter()
    for _ in range(100):
        screen(states, cmd)
    torch.cuda.synchronize()
    print(f"{torch.cuda.get_device_name()}: {n} x {steps} frames, "
          f"{(time.perf_counter()-start)*10:.3f} ms/batch (warm mean)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path, metavar="MOVIE")
    args = parser.parse_args()
    if args.verify:
        verify(args.verify)
    benchmark()
