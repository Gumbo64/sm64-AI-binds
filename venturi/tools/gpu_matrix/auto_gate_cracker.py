"""US gate replay diagnostics and staged driver for existing Venturi solvers.

All timestamps count consumed inputs. Timer interventions are confined to
the census and never produce movies.
"""
import argparse
import json
import math
from pathlib import Path
import struct
import sys
import subprocess

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
import midlevel_0f as mid
import jp_core as jc
from port_cf0_lockstep import _load_snap, _save_snap

# US v135 castle returns, including intervening hub inputs.
VISITS = {
    "BOB": (23405, 26174), "THI": (94300, 96895), "SL": (100626, 102381),
    "WDW1": (105828, 107177), "WDW2": (107177, 107931),
    "WDW3": (107931, 108554), "WDW4": (108554, 109350),
    "WDW100": (109350, 111439), "WDW6": (111439, 112209),
    "RR": (112209, 115067), "TTC": (120030, 121768),
}


# US web headless sm64.map. Particle memory is meaningful only in snow.
SNOW_COUNT = 0xB09E80


def state(s):
    return dict(level=s.level, area=s.area, stars=s.stars, coins=s.coins,
                action=s.action, pos=s.pos, vel=s.vel, yaw=s.yaw, rng=s.rng,
                gt=s.gt, snow=jc.read_i16(s.base, SNOW_COUNT) if s.level == 10 else None,
                cf=s.camera_selection_flags, mask=s.course_stars.hex())


def objects(s):
    result = {}
    for i in range(jc.OBJECT_COUNT):
        a = jc.US["gObjectPool"] + i * jc.OBJECT_SIZE
        if jc.read_i16(s.base, a + jc.OBJ_activeFlags):
            result[i] = (hex(jc.read_u32(s.base, a + jc.OBJ_behavior)),
                         jc.read_i32(s.base, a + jc.OBJ_oAction),
                         tuple(jc.read_f32(s.base, a + jc.OBJ_oPosX + k)
                               for k in (0, 4, 8)))
    return result


def changed(ref, actual, pos):
    rows = []
    for slot in ref.keys() | actual.keys():
        x, y = ref.get(slot), actual.get(slot)
        if x != y:
            dist = min(math.dist(pos, obj[2]) for obj in (x, y) if obj)
            rows.append((dist, slot, x, y))
    return sorted(rows)


def evidence(ref, actual, pos):
    fields = {"nearest": changed(ref, actual, pos)[:6]}
    for name, bhv in (("bags", "0x7fac30"), ("moving_coins", "0x7fa2f0")):
        fields[name] = [[slot for slot, obj in pool.items() if obj[0] == bhv]
                        for pool in (ref, actual)]
    return fields


def compare(s, trace, pads, start, capture=False):
    first = {}
    events = {}
    for f, ref in enumerate(trace, start):
        if f > start:
            s.game.step_game(pads[f - 1])
        now = state(s)
        for key in ref:
            if key not in first and ref[key] != now[key]:
                first[key] = f
        if now["cf"] & 4 != 4:
            first.setdefault("cf_flip", f)
        drift = math.dist(ref["pos"], now["pos"])
        if drift > 25:
            first.setdefault("drift", f)
        for key in ("pos", "action", "coins", "drift", "stars", "rng", "snow", "level"):
            if first.get(key) == f:
                events[key] = dict(frame=f, ref=ref, actual=now)
                if capture:
                    events[key]["pool"] = objects(s)
    passed = not ({"stars", "mask", "cf_flip", "level", "area"} & first.keys())
    passed &= all(now[k] == ref[k] for k in ("action", "coins", "pos", "vel", "cf"))
    return dict(first=first, events=events, passed=passed, end=now)


def advance(s, pads):
    for pad in pads:
        s.game.step_game(pad)


def census(args):
    _, gen, addr, pads = mid._load_rom_and_pads(args.ref, "us")
    ref = jc.FastState(gen.create_game(), addr)
    test = jc.FastState(gen.create_game(), addr)
    cursor = 0
    for name, (start, end) in VISITS.items():
        if name not in args.visits:
            continue
        advance(ref, pads[cursor:start])
        snap = _save_snap(ref.game)
        trace = [state(ref)]
        for p in pads[start:end]:
            ref.game.step_game(p)
            trace.append(state(ref))
        cursor = end
        rows = {}
        needed = set()
        for d in range(-22, 1):
            _load_snap(test.game, snap)
            jc.write_bytes(test.game, addr["gGlobalTimer"], struct.pack("<I", test.gt + d))
            row = compare(test, trace, pads, start, capture=True)
            rows[d] = row
            needed.update(e["frame"] for e in row["events"].values())
        if rows[0]["first"]:
            raise RuntimeError(f"Zero-offset control drifted: {rows[0]['first']}")
        pools = {}
        _load_snap(test.game, snap)
        for f in range(start, end + 1):
            if f in needed:
                pools[f] = objects(test)
            if f < end:
                test.game.step_game(pads[f])
        for row in rows.values():
            for event in row["events"].values():
                event.update(evidence(pools[event["frame"]], event.pop("pool"), event["ref"]["pos"]))
        print(json.dumps(dict(visit=name, rows=rows)), flush=True)


def splice(prefix, ref, join, wait_at, delay):
    if not 0 < join <= wait_at < len(ref) or delay < 0 or not prefix:
        raise ValueError("Invalid splice boundaries")
    return prefix + ref[join:wait_at] + [jc.GamePad(0, 0, 0)] * delay + ref[wait_at:]


def delays(args):
    """Controller-only SL timing controls. Never export a diagnostic movie."""
    _, gen, addr, ref = mid._load_rom_and_pads(args.ref, "us")
    prefix = jc.load_m64(args.prefix)[1]
    join, end = VISITS["SL"]
    wait = 100983
    s = jc.FastState(gen.create_game(), addr)
    advance(s, prefix)
    advance(s, ref[join:wait])
    snap = _save_snap(s.game)
    for delay in range(23):
        _load_snap(s.game, snap)
        advance(s, [jc.GamePad(0, 0, 0)] * delay)
        result = {"delay": delay, "offset": len(prefix) + delay - join}
        for f in range(wait+1, end+1):
            s.game.step_game(ref[f-1])
            if f in (101012, 101650, 101653, 101664, 102047, 102267, end):
                pool = objects(s)
                result[f] = dict(state(s), bags=[i for i, o in pool.items() if o[0] == "0x7fac30"],
                                 moving_coins=[i for i, o in pool.items() if o[0] == "0x7fa2f0"])
        print(json.dumps(result), flush=True)


def failure(row):
    # Tolerate sub-unit stick drift and different RNG paths.
    return min((v for k, v in row["first"].items() if k in
                ("coins", "action", "drift", "stars", "mask", "level", "area", "cf_flip")),
               default=None)


def valid_edits(opts, lo, hi):
    last = lo
    if not 1 <= len(opts) <= 2:
        return False
    for opt in sorted(opts, key=lambda o: o["start_frame"]):
        start = opt["start_frame"]
        n = len(opt["new_pads"])
        if not n or start < last or n != opt["replace_len"] or start + n > hi:
            return False
        last = start + n
    return True


def proposals(args, movie, stage, lo, at, div, end, targets, offset):
    bank_path = stage / "bank.json"
    common = ["--rom", "us", "--workers", str(args.workers), "--step", str(args.step)]
    solver = [sys.executable, str(TOOLS / "midlevel_0f.py")]
    subprocess.run(solver + ["mine", movie, *common, "--from", str(lo), "--to", str(at),
                             "--eval-at", str(at), "--out", bank_path,
                             "--modes", "stick1,wiggle2,btn,cam,walkdust"], check=True)
    bank = json.loads(bank_path.read_text())
    if args.gpu_python and bank["sites"]:
        out = stage / "gpu.json"
        subprocess.run([args.gpu_python, str(TOOLS / "gpu_matrix/gpu_0f_mitm.py"),
                        "--bank", bank_path, "--targets", ",".join(map(hex, targets)),
                        "--max-flips", "2", "--max-sites", "16", "--out", out], check=True)
        for hit in json.loads(out.read_text())["exact_hits"]:
            yield "gpu", hit["selected_sites"]
    for _, opts in mid.find_mitm_candidates(bank["sites"], bank["base_rng"], targets,
                                             mid.build_rng_index()):
        yield "mitm", opts
    # The stock absorber also handles zero RNG-delta edits and nonlinear interactions.
    result = subprocess.run(solver + ["absorb", movie, *common, "--ref", args.ref,
                            "--offset", str(offset), "--at", str(div), "--window",
                            str(div - lo), "--check-to", str(end), "--modes", "all", "--json"],
                            capture_output=True, text=True)
    if result.returncode not in (0, 1):
        raise RuntimeError(result.stderr or result.stdout)
    (stage / "absorb.json").write_text(result.stdout)
    for option in json.loads(result.stdout)["top"]:
        yield "absorb", [option]


def verify(movie):
    proc = subprocess.run(["python3", str(TOOLS / "venturi_cli.py"), "verify", movie,
                           "--rom", "us", "--expect-stars", "120", "--expect-grand-star",
                           "--json"], stdout=subprocess.PIPE, text=True)
    movie.with_suffix(".verify.json").write_text(proc.stdout)
    if proc.returncode:
        raise RuntimeError("Frame-0 verification failed")
    return json.loads(proc.stdout)["checks"]["expect_grand_star"]["first_hit"]["frame"]


def run(args):
    _, gen, addr, ref = mid._load_rom_and_pads(args.ref, "us")
    header, prefix = jc.load_m64(args.prefix)
    if args.cut is not None:
        if not 0 < args.cut <= len(prefix):
            raise ValueError("cut outside prefix")
        prefix = prefix[:args.cut]
    wait_at = args.wait_at or args.join
    pads = splice(prefix, ref, args.join, wait_at, args.delay)
    offset = len(ref) - len(pads)
    start = wait_at - offset
    s = jc.FastState(gen.create_game(), addr)
    advance(s, ref[:wait_at])
    ref_start = _save_snap(s.game)
    ref_state = s
    trace = [state(s)]
    for pad in ref[wait_at:]:
        s.game.step_game(pad)
        trace.append(state(s))
    s = jc.FastState(gen.create_game(), addr)
    advance(s, pads[:len(prefix)])
    if not s.camera_selection_flags & 4:
        raise ValueError("prefix is not in the cf4 track")
    for p in pads[len(prefix):start]:
        s.game.step_game(p)
        if not s.camera_selection_flags & 4:
            raise ValueError("camera track changed before delay")
    base = _save_snap(s.game)
    args.out.mkdir(parents=True, exist_ok=False)
    for i in range(args.stages + 1):
        stage = args.out / str(i)
        stage.mkdir()
        _load_snap(s.game, base)
        row = compare(s, trace, pads, start, capture=True)
        _load_snap(ref_state.game, ref_start)
        cursor = wait_at
        for event in sorted(row["events"].values(), key=lambda e: e["frame"]):
            frame = event["frame"] + offset
            advance(ref_state, ref[cursor:frame])
            cursor = frame
            event.update(evidence(objects(ref_state), event.pop("pool"), event["ref"]["pos"]))
        div = failure(row)
        print("stage", i, "reference offset", offset, "first", row["first"], "end", row["end"],
              flush=True)
        (stage / "trace.json").write_text(json.dumps(row, indent=2))
        movie = stage / "input.m64"
        jc.save_m64(str(movie), header, pads, rom="us")
        if (s.stars == 120 and s.action == 0x1909 and s.camera_selection_flags == 4
                and "cf_flip" not in row["first"]):
            hit = verify(movie)
            print("Verified Grand Star", hit, "below incumbent", hit < 128777)
            return
        if i == args.stages or div is None or div <= start or div == len(pads):
            break
        at = args.at - offset if not i and args.at else div - 1
        lo = max(start, at - args.window)
        end = min(len(pads), div + args.lookahead)
        if not lo < at <= div:
            raise ValueError("checkpoint must follow splice and precede or equal divergence")
        targets = args.targets if not i and args.targets else [trace[at-start]["rng"]]
        raw = jc.pads_to_tuples(pads)
        _load_snap(s.game, base)
        advance(s, pads[start:lo])
        snap = _save_snap(s.game)
        for source, opts in proposals(args, movie, stage, lo, at, div, end, targets, offset):
            limit = min(div + 1, end) if source == "absorb" else at
            if not valid_edits(opts, lo, limit) or any(o["start_frame"] >= div for o in opts):
                continue
            _load_snap(s.game, snap)
            edited = mid.apply_options_to_pads(raw, opts)
            trial = pads.copy()
            trial[lo:limit] = jc.tuples_to_pads(edited[lo:limit])
            check = compare(s, trace[lo-start:end-start+1], trial, lo)
            print(source, [o["start_frame"] for o in opts], "first failure", failure(check))
            if failure(check) is None:
                pads = trial
                (stage / "accepted.json").write_text(json.dumps(opts, indent=2))
                break
        else:
            break
    print("Unresolved. Intermediate inputs are diagnostic only.")
    return 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(required=True)
    p = sub.add_parser("census")
    p.add_argument("ref")
    p.add_argument("--visits", nargs="+", choices=VISITS, default=list(VISITS))
    p.set_defaults(run=census)
    p = sub.add_parser("delays")
    p.add_argument("ref")
    p.add_argument("prefix")
    p.set_defaults(run=delays)
    p = sub.add_parser("run")
    p.add_argument("ref")
    p.add_argument("prefix")
    p.add_argument("--join", type=int, required=True, help="reference inputs to skip")
    p.add_argument("--cut", type=int, help="number of prefix inputs to retain")
    p.add_argument("--wait-at", type=int, help="reference frame for neutral insertions")
    p.add_argument("--delay", type=int, default=0)
    p.add_argument("--at", type=int, help="first RNG checkpoint in reference frames")
    p.add_argument("--targets", type=lambda x: int(x, 0), nargs="+")
    p.add_argument("--stages", type=int, default=3)
    p.add_argument("--window", type=int, default=64)
    p.add_argument("--lookahead", type=int, default=32)
    p.add_argument("--workers", type=int, choices=range(1, 5), default=4)
    p.add_argument("--step", type=int, default=2)
    p.add_argument("--gpu-python")
    p.add_argument("--out", type=Path, required=True)
    p.set_defaults(run=run)
    args = parser.parse_args()
    if args.run is run and (args.lookahead < 1 or args.step < 1 or args.stages < 0
                            or args.window < 1):
        parser.error("Use positive lookahead, step and window, and nonnegative stages")
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
