"""Capture first TTC random decisions and independent diagnostic replay probes."""
import argparse
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "jp_port"))
import jp_core as jc

BEHAVIORS = {0x7fc100: "solid", 0x7fc140: "pendulum", 0x7fc200: "cog"}


def observe(state):
    """Group candidates by pool slot within a single visit only."""
    result = {k: {} for k in BEHAVIORS.values()}
    for i in range(240):
        a = jc.US["gObjectPool"] + i * jc.OBJECT_SIZE
        if not jc.read_i16(state.base, a + jc.OBJ_activeFlags):
            continue
        kind = BEHAVIORS.get(jc.read_u32(state.base, a + jc.OBJ_behavior))
        if kind == "cog" and jc.read_i32(state.base, a + jc.OBJ_oTimer) == 1:
            result[kind][i] = [jc.read_f32(state.base, a + 0xfc)]
        elif kind == "solid":
            delay = jc.read_i32(state.base, a + 0xfc)
            if delay and jc.read_i32(state.base, a + jc.OBJ_oTimer) == 1:
                result[kind][i] = [delay]
        elif kind == "pendulum" and jc.read_i32(state.base, a + 0x108) >= 15:
            if jc.read_f32(state.base, a + 0xfc) == 0:
                result[kind][i] = [jc.read_f32(state.base, a + 0x100),
                                   jc.read_i32(state.base, a + 0x104)]
    return result


def capture(gen, game, state, pads, start):
    snapshot = jc.dump_mutable(gen, game)
    probe = gen.create_game()
    ps = jc.FastState(probe, jc.US)
    trace = dict(start=start, seed=state.rng, speed=2, events={}, probes={})
    for f in range(start+1, min(start+301, len(pads)+1)):
        before = state.rng
        prior = jc.dump_mutable(gen, game)
        game.step_game(pads[f-1])
        if state.level != 14 or state.ttc_speed != 2:
            raise ValueError(f"outside random TTC at {f}")
        for kind, slots in observe(state).items():
            if not slots or kind in trace["events"]:
                continue
            event = dict(frame=f, before=before, after=state.rng, slots=slots, calibration={})
            # Same-frame perturbations locate the RNG call inside the update.
            # Never modify the reference instance or export any diagnostic state.
            for i in range(12):
                seed = (i * 40503 + 1049) & 65535
                jc.restore_mutable(gen, probe, prior)
                jc.write_bytes(probe, jc.US["gRandomSeed16"], struct.pack("<H", seed))
                probe.step_game(pads[f-1])
                event["calibration"][seed] = observe(ps)[kind]
            trace["events"][kind] = event
        if len(trace["events"]) == 3:
            break
    if len(trace["events"]) != 3:
        raise ValueError(f"incomplete events at {start}: {list(trace['events'])}")
    # Held-out probes perturb at entry, so divergent RNG schedules remain visible.
    for seed in (0, 1, 22026, 65535, 19357, 39214, 51721, 61993):
        jc.restore_mutable(gen, probe, snapshot)
        jc.write_bytes(probe, jc.US["gRandomSeed16"], struct.pack("<H", seed))
        sample = {}
        for frame in range(start+1, f+1):
            probe.step_game(pads[frame-1])
            for kind, event in trace["events"].items():
                if event["frame"] == frame:
                    sample[kind] = observe(ps)[kind]
        trace["probes"][seed] = sample
    return trace


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rom", type=Path)
    parser.add_argument("movie", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--begin", type=int, default=118000)
    parser.add_argument("--end", type=int, default=124500)
    args = parser.parse_args()
    gen = jc.SM64GameGenerator.new(args.rom.read_bytes())
    game = gen.create_game()
    state = jc.FastState(game, jc.US)
    pads = jc.load_m64(args.movie)[1]
    found = 0
    args.out.mkdir(exist_ok=True)
    f = 0
    while f < min(len(pads), args.end):
        # A warp may load and update surface objects on the entry tick.
        # Keep sparse checkpoints so that tick can be included as well.
        if f >= args.begin - 1 and (f == args.begin - 1 or f % 60 == 0 or f == 0):
            checkpoint = jc.dump_mutable(gen, game)
            checkpoint_frame = f
        previous = state.level
        game.step_game(pads[f])
        f += 1
        if f >= args.begin and previous != 14 and state.level == 14:
            print("TTC", f, "speed", state.ttc_speed, "cf4", state.camera_selection_flags & 4)
            if state.ttc_speed == 2:
                if observe(state)["cog"]:
                    jc.restore_mutable(gen, game, checkpoint)
                    for pad in pads[checkpoint_frame:f-1]:
                        game.step_game(pad)
                    f -= 1
                trace = capture(gen, game, state, pads, f)
                (args.out / f"ttc-{f}.json").write_text(json.dumps(trace))
                found += 1
                f = max(e["frame"] for e in trace["events"].values())
    if not found:
        parser.error("no random TTC entries in range")


if __name__ == "__main__":
    main()
