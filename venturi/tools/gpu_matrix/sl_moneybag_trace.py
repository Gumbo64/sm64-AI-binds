"""Capture unmodified US headless WASM observations for sl_moneybag_gpu_screen."""
import argparse
import ctypes
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jp_port"))
import jp_core as jc

# build/us_web_headless/sm64.map
BAG, COIN = 0x7FAC30, 0x7FA2F0
POOL = jc.US["gObjectPool"]


def geometry(base):
    floors = {}
    for cell in range(256):
        node = jc.read_u32(base, jc.US["gStaticSurfacePartition"] + 24 * cell)
        while node:
            surface = jc.read_u32(base, node + 4)
            data = ctypes.string_at(base + surface, 48)
            floors[surface] = (struct.unpack_from("<9h", data, 10),
                               struct.unpack_from("<4f", data, 28))
            node = jc.read_u32(base, node)
    # surface_load.c orders floors by descending vertex1.y, stable for ties.
    return dict(floors=sorted(floors.values(), key=lambda f: -f[0][1]),
                sine=struct.unpack("<5120f", ctypes.string_at(base + 0x7B4890, 20480)),
                atan=struct.unpack("<1025H", ctypes.string_at(base + 0x7B9890, 2050)))


def observe(base):
    bags, coins = {}, {}
    for i in range(240):
        a = POOL + jc.OBJECT_SIZE * i
        if not jc.read_i16(base, a + jc.OBJ_activeFlags):
            continue
        behavior = jc.read_u32(base, a + jc.OBJ_behavior)
        xyz = [jc.read_f32(base, a + jc.OBJ_oPosX + j) for j in (0, 4, 8)]
        if behavior == BAG:
            bags[a] = xyz
        if behavior == COIN and jc.read_u32(base, a + jc.OBJ_oTimer) == 1:
            parent = jc.read_u32(base, a + jc.OBJ_parentObj)
            coins.setdefault(parent, {})[a] = (
                jc.read_u32(base, a + 0x60),  # ObjectNode.next
                xyz + [jc.read_f32(base, a + jc.OBJ_oVelY),
                       jc.read_u16(base, a + jc.OBJ_oMoveAngleYaw)])
    return bags, coins


def diagnostic(gen, snapshot, pads, predictions):
    """Seed pokes only in a disposable copy. Never export movies or states."""
    copy = gen.create_game()
    state = jc.FastState(copy, jc.US)
    counts = []
    for seed, expected in predictions.items():
        jc.restore_mutable(gen, copy, snapshot)
        jc.write_bytes(copy, jc.US["gRandomSeed16"], struct.pack("<H", int(seed)))
        matches = 0
        for frame, pad in enumerate(pads, 1):
            copy.step_game(pad)
            _, newborn = observe(state.base)
            if not newborn and frame not in expected:
                continue
            coins = [coin for group in newborn.values() for _, coin in group.values()]
            if frame not in expected or sorted(coins) != sorted(expected[frame]):
                break
            matches += 1
        counts.append(matches)
    print("diagnostic matching pop prefixes", {i: counts.count(i) for i in sorted(set(counts))})


def replay(gen, pads, start, end, predictions=None):
    game = gen.create_game()
    state = jc.FastState(game, jc.US)
    for pad in pads[:start]:
        game.step_game(pad)
    assert state.level == 10 and state.coins == 10
    bags, _ = observe(state.base)
    trace = dict(start=start, seed=state.rng, bags=len(bags), pops=[], rng=[state.rng])
    if predictions:
        snapshot = jc.dump_mutable(gen, game)
    for frame in range(start + 1, end + 1):
        game.step_game(pads[frame - 1])
        trace["rng"].append(state.rng)
        current, newborn = observe(state.base)
        for parent, group in newborn.items():
            # Object-list insertion order, independent of slot recycling.
            head, = set(group) - {v[0] for v in group.values()}
            coins = []
            while head in group:
                head, coin = group.pop(head)
                coins.append(coin)
            assert len(coins) == 5 and not group and parent in bags
            trace["pops"].append(dict(frame=frame, origin=bags[parent], live=coins))
        bags = current
    print(start, hex(trace["seed"]), trace["bags"], len(trace["pops"]), state.coins)
    if predictions:
        frames = [p["frame"] - start for p in trace["pops"]]
        diagnostic(gen, snapshot, pads[start:end],
                   {seed: dict(zip(frames, pops, strict=True))
                    for seed, pops in predictions.items()})
    return trace, state


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--rom", type=Path, default=Path(jc.US_ROM))
    parser.add_argument("--notes", type=Path, default=Path(jc.BASE_DIR) / "runs/ds_swarm/shared_notes")
    parser.add_argument("--check", type=Path, help="diagnostic seed pokes for top predictions")
    args = parser.parse_args()
    gen = jc.SM64GameGenerator.new(args.rom.read_bytes())
    prefix = (args.notes / "seed_k42_30bags_101628.m64").read_bytes()[1024:]
    tail = args.notes / "us_v132_m22f_k42_c88_101792_VERIFIED.m64"
    assert len(prefix) == 101628 * 4 and tail.read_bytes()[1024:].startswith(prefix)
    k, state = replay(gen, jc.load_m64(tail)[1], 101628, 101792,
                      json.loads(args.check.read_text()) if args.check else None)
    assert k["seed"] == 0xBCE3 and state.coins == 88
    wr_path = args.notes / "us_v115_cf4_120star_128778_VERIFIED_WR.m64"
    wr, state = replay(gen, jc.load_m64(wr_path)[1], 101650, 101778)
    assert state.coins == 88
    args.out.write_text(json.dumps(dict(k42=k, wr=wr, **geometry(state.base))))


if __name__ == "__main__":
    main()
