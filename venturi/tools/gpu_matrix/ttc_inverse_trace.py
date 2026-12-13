"""US WASM diagnostic fixtures for ttc_inverse_launch_screen. Never exports pads."""
import argparse
import ctypes
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import midlevel_0f as mid
from ttc_pendulum_probe import ILS, Probe, REFS, jc, vc


def capture(wr, refs, out):
    """Collect independent one-step transition tables on S5 IL snapshots."""
    probe = Probe(wr)
    emu = probe.e
    _, movie, seed, entry = ILS[-1]
    k, a1 = probe.visit(entry)
    emu.run_to(probe.mp, k)
    rng = ctypes.c_uint16.from_address(emu.b + emu.A["gRandomSeed16"])
    rng.value = seed
    cycle = list(mid.build_rng_index())
    pool = emu.b + emu.A["gObjectPool"]

    def field(slot, offset, kind=ctypes.c_int32):
        return kind.from_address(pool + slot * jc.OBJECT_SIZE + offset)

    for pad in vc.read_m64(str(refs / movie))[1][3:]:
        rel = emu.frame + 1 - a1
        if rel in (21, 40, 63, 99):
            original = emu.snapshot()
            # Suppress earlier pendulums' variable 2/3-call draws. In these
            # two snapshots obj[11] now consumes the first RNG call.
            if rel in (63, 99):
                for slot in range(8, 11):
                    field(slot, 0x104).value = 1
            snap = jc.dump_mutable(emu.gen, emu.game)
            # On +40 the first five calls precede solid 5 in this fixture.
            offset = 5 if rel == 40 else 0
            data = bytearray()
            for i in range(len(cycle)):
                jc.restore_mutable(emu.gen, emu.game, snap)
                rng.value = cycle[i - offset]
                emu.step(pad)
                if rel == 21:
                    row = (int(field(31, 0xfc, ctypes.c_float).value), 0)
                elif rel == 40:
                    row = (field(5, 0xfc).value, 0)
                else:
                    row = (int(probe.f32(0x100).value), probe.i32(0x104).value)
                data.extend(struct.pack("<hh", *row))
            (out / f"{rel}.bin").write_bytes(data)
            print(f"+{rel} recorded {len(cycle)} transitions", flush=True)
            emu.restore(original)
        emu.step(pad)
        if rel == 99:
            break




def yaw_sweep(wr, refs, out):
    """Tabulate all quantized cog angles on both IL pre-contact snapshots."""
    probe = Probe(wr)
    emu = probe.e
    pool = emu.b + emu.A["gObjectPool"]
    rng = ctypes.c_uint16.from_address(emu.b + emu.A["gRandomSeed16"])
    for name, movie, seed, entry in ILS:
        if name not in ("S2", "S5"):
            continue
        k, a1 = probe.visit(entry)
        emu.run_to(probe.mp, k)
        clean = emu.snapshot()
        rng.value = seed
        pads = vc.read_m64(str(refs / movie))[1][3:]
        for pad in pads[:a1 + 147 - k]:
            emu.step(pad)
        pad = pads[emu.frame - k]
        cog = pool + 31 * jc.OBJECT_SIZE
        if jc.read_u32(cog, jc.OBJ_behavior) != 0x7fc200:
            raise ValueError("expected US bhvTTCCog in slot 31")
        yaw = ctypes.c_int32.from_address(cog + 0xd4)
        snap = jc.dump_mutable(emu.gen, emu.game)
        previous = yaw.value
        emu.step(pad)
        delta = yaw.value - previous
        contact = emu.st.action, emu.st.pos
        bins = bytearray()
        for angle in range(0, 65536, 16):
            jc.restore_mutable(emu.gen, emu.game, snap)
            yaw.value = angle - delta
            emu.step(pad)
            if yaw.value != angle:
                raise ValueError("unexpected cog increment")
            bins.append((emu.st.action, emu.st.pos) == contact)
        print(name, "contact bins", sum(bins), flush=True)
        (out / f"{name}.yaw").write_bytes(bins)
        emu.restore(clean)

def _batch(args):
    """Fixed-pad census only. Return observations, never a candidate movie."""
    snapshot, pads, seeds, gate, star, limit = args
    emu = vc.Emu("us")
    emu.restore(snapshot)
    snap = jc.dump_mutable(emu.gen, emu.game)
    rng = ctypes.c_uint16.from_address(emu.b + emu.A["gRandomSeed16"])
    pool = emu.b + emu.A["gObjectPool"]
    pend = pool + 11 * jc.OBJECT_SIZE
    cog = pool + 31 * jc.OBJECT_SIZE
    solid = pool + 5 * jc.OBJECT_SIZE
    rows = []

    def draw():
        before = rng.value
        emu.step(pads[emu.frame])
        return before, int(jc.read_f32(pend, 0x100)), jc.read_i32(pend, 0x104)

    for seed in seeds:
        jc.restore_mutable(emu.gen, emu.game, snap)
        emu.frame = 0
        rng.value = seed
        emu.run_to(pads, 17 + 62)
        first = draw()
        if first[1] != 42 or first[2] > limit - 117:
            rows.append((seed, *first))
            continue
        emu.run_to(pads, 17 + 98 + first[2])
        second = draw()
        row = (seed, *first, *second)
        # At +105 earlier rotating solids can complete another turn.
        # Each timer reset consumes one call before the pendulums.
        solids = sum(jc.read_i32(pool + slot * jc.OBJECT_SIZE, jc.OBJ_oTimer) == 1
                     for slot in range(8)) if first[2] == 6 else 0
        if second[1] == 13 and first[2] + second[2] <= limit - 117:
            emu.run_to(pads, 17 + 122)
            roll = jc.read_i32(pend, 0xd8)
            emu.run_to(pads, 17 + gate)
            row += (roll, jc.read_i32(solid, 0xd8), jc.read_i32(cog, 0xd4),
                    emu.st.action, *emu.st.pos)
            emu.run_to(pads, 17 + star)
            row += (emu.st.stars,)
        if first[2] == 6:
            row += (solids,)
        rows.append(row)
    return rows


def census(wr, refs, out, name, workers, limit=122, reuse=None):
    import csv
    import multiprocessing as mp

    probe = Probe(wr)
    _, movie, _, entry = next(row for row in ILS if row[0] == name)
    k, a1 = probe.visit(entry)
    assert a1 - k == 17
    probe.e.run_to(probe.mp, k)
    pads = vc.read_m64(str(refs / movie))[1][3:]
    gate = 135 if name in ("S1", "S4") else 148
    star = {"S1": 157, "S2": 174, "S4": 283, "S5": 201}[name]
    seeds = list(mid.build_rng_index())
    cached = []
    if reuse:
        # The original +122 census stopped before draw two on delays 6 and 7.
        with (reuse / f"{name}.csv").open() as stream:
            rows = [tuple(row) for row in csv.reader(stream)]
        if sorted(int(r[0]) for r in rows) != sorted(seeds):
            raise ValueError("incomplete source census")
        for row in rows:
            if int(row[2]) == 42 and int(row[3]) <= limit - 117:
                if len(row) < 7 or (int(row[5]) == 13 and
                                    int(row[3]) + int(row[6]) <= limit - 117 and len(row) < 15):
                    continue
            cached.append(row)
        done = {int(row[0]) for row in cached}
        seeds = [seed for seed in seeds if seed not in done]
    snapshot = probe.e.snapshot()
    jobs = [(snapshot, pads, seeds[i::workers], gate, star, limit) for i in range(workers)]
    with mp.get_context("spawn").Pool(workers) as pool, (out / f"{name}.csv").open("w") as f:
        writer = csv.writer(f)
        writer.writerows(cached)
        for batch in pool.imap_unordered(_batch, jobs):
            writer.writerows(batch)
            print(f"{name} recorded {len(batch)} entries", flush=True)


def steering(wr, refs):
    """Run midlevel_0f's existing replay composer on the S5 walking frames."""
    import port_cf0_lockstep as pcl

    probe = Probe(wr)
    emu = probe.e
    _, movie, _, entry = ILS[-1]
    k, a1 = probe.visit(entry)
    pads = probe.mp[:k] + vc.read_m64(str(refs / movie))[1][3:]
    start = k - 132
    emu.run_to(pads, start)
    snap = pcl._save_snap(emu.game)
    banks = []
    for f in range(start, a1 + 62):
        candidates = mid.generate_candidates_for_frame(
            pads, f, ["walkdust"], walk_state=(emu.st.action, emu.st.fvel))
        emu.step(pads[f])
        if candidates or emu.frame in (k, a1 + 62):
            banks.append(dict(
                f_start=f, target_frame=f + 1, base_pos=emu.st.pos,
                base_level=emu.st.level, base_area=emu.st.area, base_stars=emu.st.stars,
                base_cf=mid._read_cf(emu.game, emu.A),
                transfer=[dict(start_frame=f, new_pads=new, label=label)
                          for _, label, new in candidates]))
    result = mid.compose_replay(emu.game, emu.st, emu.A, pads, banks, snap, start,
                                None, beam=48, preserve_cf=True, log=print)
    index = mid.build_rng_index()
    for member in result["hits"]:
        pcl._load_snap(emu.game, member["snap"])
        emu.frame = member["frame"]
        before = index[emu.st.rng]
        cf = mid._read_cf(emu.game, emu.A)
        emu.step(pads[emu.frame])
        first = int(probe.f32(0x100).value), probe.i32(0x104).value
        second = None
        if first[0] == 42:
            emu.run_to(pads, a1 + 99 + first[1])
            second = int(probe.f32(0x100).value), probe.i32(0x104).value
        print("index at +62", before, "cf", cf, "first", first, "second", second)



def contacts(wr, refs, directory):
    """Diagnostic-only replay of joint K seeds through the second S5 cog."""
    import json

    probe = Probe(wr)
    for name, movie, seed, entry in ILS:
        k, a1 = probe.visit(entry)
        probe.e.run_to(probe.mp, k)
        snap = probe.e.snapshot()
        pads = vc.read_m64(str(refs / movie))[1][3:]
        gates = {"S1": (135,), "S4": (135,), "S2": (135, 148), "S5": (135, 148, 149)}[name]

        def states(key):
            probe.e.restore(snap)
            ctypes.c_uint16.from_address(probe.e.b + probe.e.A["gRandomSeed16"]).value = key
            result = {}
            for pad in pads[:17 + gates[-1]]:
                probe.e.step(pad)
                rel = probe.e.frame - a1
                if rel in (*gates, 124):
                    result[rel] = probe.e.st.action, probe.e.st.pos
            return result

        reference = states(seed)
        seeds = json.loads((directory / f"{name}.json").read_text())
        if seed not in seeds:
            raise ValueError(f"missing {name} control seed")
        print(name, "reflection +124", reference[124])
        for key in seeds:
            actual = states(key)
            print(name, key, "matching contacts", [g for g in gates if actual[g] == reference[g]])
        probe.e.restore(snap)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wr")
    parser.add_argument("out", type=Path)
    parser.add_argument("--refs", type=Path, default=Path(REFS))
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--contacts", action="store_true")
    mode.add_argument("--steering", action="store_true")
    mode.add_argument("--yaw", action="store_true")
    mode.add_argument("--census", choices=("S1", "S2", "S4", "S5"))
    parser.add_argument("--limit", type=int, choices=(122, 123, 124), default=122)
    parser.add_argument("--reuse", type=Path, help="same WR and IL +122 census directory")
    parser.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.contacts:
        contacts(args.wr, args.refs, args.out)
    elif args.steering:
        steering(args.wr, args.refs)
    elif args.yaw:
        yaw_sweep(args.wr, args.refs, args.out)
    elif args.census:
        census(args.wr, args.refs, args.out, args.census, args.workers, args.limit, args.reuse)
    else:
        capture(args.wr, args.refs, args.out)
