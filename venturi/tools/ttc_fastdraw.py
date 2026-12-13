"""Input-only v135 TTC audit. Delegate hub perturbations to midlevel_0f."""
import argparse
from pathlib import Path

import midlevel_0f as mid
import port_cf0_lockstep as pcl
from ttc_pendulum_probe import ILS, Probe, REFS, launch_rel, vc


def hub_bank(probe, a1, cost):
    """Mine the walk through clock contact, after waiting at idle."""
    e = probe.e
    start = a1 - 149
    e.run_to(probe.mp, start)
    original = e.snapshot()
    for _ in range(cost):
        e.step((0, 0, 0))
    snap = pcl._save_snap(e.game)
    rng = e.st.rng
    end = a1 - 118
    pads = probe.mp[start:end]
    for pad in pads:
        e.step(pad)
    _, tested, preserved, rows = mid._mine_worker((
        "us", start, end, None, list(range(start, a1 - 121)), snap, pads,
        e.st.rng, None, e.st.pos, 6, 2, e.st.stars, 4, True, 150,
        ("stick1", "wiggle2", "walkdust", "cam", "btn"), 32, True, rng))
    e.restore(original)
    return tested, preserved, rows


def entries(probe, a1, cost, rows, late=0):
    """Replay each changed RNG option through the actual warp and deduplicate at K."""
    e = probe.e
    start = a1 - 149
    snap = e.snapshot()
    result = {}
    for row in [dict(start_frame=start, new_pads=[], label="base"), *rows]:
        e.restore(snap)
        pads = probe.mp[start:a1]
        i = row["start_frame"] - start
        edits = row["new_pads"]
        pads[i:i + len(edits)] = edits
        # A late approach uses the neutral pads after the scheduled clock
        # touch, then retains the full transition sequence from that touch.
        for pad in [(0, 0, 0)] * cost + pads[:28 + late]:
            e.step(pad)
        if e.st.action != 0x1300 or e.st.rng in result:
            continue
        for pad in pads[28:-17]:
            e.step(pad)
        if (e.st.level, e.st.area) != (14, 2) or mid._read_cf(e.game, e.A) & 4 != 4:
            continue
        k_snap = e.snapshot()
        seed = e.st.rng
        for pad in pads[-17:-1]:
            e.step(pad)
        if e.st.area != 2:
            continue
        e.step(pads[-1])
        if (e.st.level, e.st.area, e.st.ttc_speed) == (14, 1, 2):
            result.setdefault(seed, (k_snap, row["label"], i))
    e.restore(snap)
    return result


def absorb(e, pads, start, check, frames, target, tolerance):
    """Use the existing absorber against a time-shifted reference state."""
    rows, tested = mid._absorb_worker((
        "us", start, check, list(frames), pcl._save_snap(e.game),
        pads, {check: target}, 4, True, ("stick1", "wiggle2", "btn"), (), tolerance))
    return tested, [row for row in rows if row["same_stars"] and
                    row["same_zone"] and row["end_dist"] <= tolerance]


def seam(probe, snap, a1, il):
    # Delete five ladder inputs immediately before release. Compare with the
    # reference reflection, including the knockback frame after leaving the spot.
    e = probe.e
    e.restore(snap)
    for pad in il[:17 + 109]:
        e.step(pad)
    start = e.frame
    shifted = il[17 + 109:17 + 117] + il[17 + 122:17 + 124]
    expected = (1049, -4407, -1248)
    target = (14, 1, e.st.stars, 0, expected, 0)
    tested, matches = absorb(e, shifted, start, start + 10, range(start, start + 10),
                             target, 3)
    for pad in shifted:
        e.step(pad)
    print("shift", a1, "target", expected, "observed", e.st.pos, hex(e.st.action),
          "tested", tested, "near", len(matches), flush=True)


def finish(probe, a1, grab):
    e = probe.e
    start = a1 + grab - 25
    e.run_to(probe.mp, start)
    snap = e.snapshot()
    end = a1 + grab
    e.run_to(probe.mp, end)
    target = (14, 1, e.st.stars, e.st.coins, e.st.pos, e.st.action)
    e.restore(snap)
    tested, matches = absorb(e, probe.mp[start:end-1], start, end-1,
                             range(start, end-1), target, 500)
    print("early grab", end, tested, len(matches), matches[:1], flush=True)
    for match in matches:
        e.restore(snap)
        pads = mid.apply_options_to_pads(probe.mp, [match])
        del pads[end-1]
        while e.frame < end + 160 and e.st.level == 14:
            e.step(pads[e.frame])
        print("exit", match["start_frame"], match["label"], e.frame, e.st.level, e.st.area,
              hex(e.st.rng), mid._read_cf(e.game, e.A), flush=True)
        e.run_to(pads, len(pads))
        print("suffix", e.st.stars, hex(e.st.action), flush=True)
    e.restore(snap)


def composed(probe, a1, il):
    """Compose walking dust edits with the existing midlevel replay composer."""
    e = probe.e
    start = a1 - 149
    e.run_to(probe.mp, start)
    original = e.snapshot()
    snap = pcl._save_snap(e.game)
    banks = []
    for f in range(start, a1 - 17):
        opts = mid.generate_candidates_for_frame(
            probe.mp, f, ("walkdust",), walk_state=(e.st.action, e.st.fvel))
        e.step(probe.mp[f])
        if opts or e.frame == a1 - 17:
            banks.append(dict(
                f_start=f, target_frame=e.frame, base_pos=e.st.pos,
                base_level=e.st.level, base_area=e.st.area, base_stars=e.st.stars,
                base_cf=mid._read_cf(e.game, e.A),
                transfer=[dict(start_frame=f, new_pads=new, label=label)
                          for _, label, new in opts]))
    result = mid.compose_replay(e.game, e.st, e.A, probe.mp, banks, snap, start,
                                None, beam=48, preserve_cf=True)
    for member in result["hits"]:
        pcl._load_snap(e.game, member["snap"])
        e.frame = member["frame"]
        seed = e.st.rng
        state = e.snapshot()
        for pad in probe.mp[a1-17:a1]:
            e.step(pad)
        if (e.st.level, e.st.area, e.st.ttc_speed) != (14, 1, 2):
            print("off timing", a1, hex(seed))
            continue
        for route, pads in (("WR", probe.mp[a1-17:a1+333]), ("IL", il)):
            obs = probe.run(state, pads, a1)
            print("composed", a1, hex(seed), route, obs["redraws"][:2],
                  launch_rel(obs["redraws"]), obs["star"], flush=True)
        if obs["redraws"][:2] == [(63, 42, 0), (99, 13, 0)]:
            seam(probe, state, a1, il)
    e.restore(original)


def audit(probe, refs):
    e = probe.e
    e.run_to(probe.mp, 121768)
    clean = e.snapshot()
    previous = None
    while e.frame < len(probe.mp):
        key = e.st.level, e.st.area, e.st.stars
        if key != previous or e.frame == 128777:
            print("split", e.frame, key, hex(e.st.rng), hex(e.st.action), mid._read_cf(e.game, e.A))
        previous = key
        e.step(probe.mp[e.frame])
    e.restore(clean)
    for name, movie, _, entry in ILS:
        k, a1 = probe.visit(entry)
        il = vc.read_m64(str(refs / movie))[1][3:]
        grab = {"S4": 287, "S1": 161, "S2": 178, "S5": 204}[name]
        composed(probe, a1, il)
        for cost in range(3):
            tested, kept, rows = hub_bank(probe, a1, cost)
            hub = e.snapshot()
            bank = entries(probe, a1, cost, rows)
            if cost == 0:
                for late in (1, 2):
                    delayed = entries(probe, a1, 0, rows, late)
                    print("delayed", name, late, [hex(seed) for seed in delayed])
                    for seed, (snap, _, _) in delayed.items():
                        for route, pads in (("WR", probe.mp[k:k+350]), ("IL", il)):
                            obs = probe.run(snap, pads, a1 + late)
                            print("late", hex(seed), route, obs["redraws"][:2], obs["star"])
                        probe.e.restore(hub)

            start = probe.e.snapshot()
            print(name, cost, tested, kept, len(rows), len(bank), flush=True)
            for seed, (snap, label, i) in bank.items():
                for route, pads in (("WR", probe.mp[k:k+350]), ("IL", il)):
                    obs = probe.run(snap, pads, a1 + cost)
                    print(hex(seed), label, i, route, obs["redraws"][:2],
                          launch_rel(obs["redraws"]), obs["launch"], obs["star"], flush=True)
            probe.e.restore(start)
        finish(probe, a1, grab)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wr")
    parser.add_argument("--refs", type=Path, default=Path(REFS))
    args = parser.parse_args()
    audit(Probe(args.wr), args.refs)
