"""Print the v136/v135 visit ledger from WASM phases and segment DB boundaries."""
import argparse
from dataclasses import dataclass
from pathlib import Path

from jp_slack_trials import BASE, BASE_SHA, US, US_SHA, checked

FLOORS = {36: 80, 84: 11, 86: 25, 89: 23, 93: 16, 99: 20}
CCM = range(2, 7)
CCM_ESTIMATE = 46
HITS = {"jp": 129176, "us": 128777}


@dataclass(frozen=True)
class Visit:
    index: int
    stars: tuple
    phases: tuple
    start: int
    spawn: int
    grab: int
    count: int

    @property
    def duration(self):
        return sum(self.phases)

    @property
    def name(self):
        return ' '.join(f"{course} {('100c' if bit == 7 else 'S'+str(bit))}"
                        for course, bit in self.stars)


def split(rom, trace, boundaries):
    selectors = {s['load_frame']: s['len'] for s in trace['selectors']}
    start = 0
    for i, v in enumerate(boundaries):
        if v['idx'] != i or start != v['start_f']:
            raise ValueError("Discontinuous visit timeline")
        events = trace['visits'][v['stars_in']:v['stars_out']]
        stars = tuple((e['course'], int(e['mask'], 16).bit_length()) for e in events)
        load = v['course_entry_f']
        spawn = load + selectors.get(load, 0)
        end = min(v['end_f'], HITS[rom])
        grab = end if i == 99 else events[-1]['star_frame']
        phases = (load-start, spawn-load, grab-spawn, end-grab)
        if min(phases) < 0:
            raise ValueError(f"Invalid phase at {i}")
        yield Visit(i, stars, phases, start, spawn, grab, v['stars_out'])
        start = end
    if start != HITS[rom]:
        raise ValueError("Missing Grand Star endpoint")


def align(jp, us):
    other = {u.stars: u for u in us}
    if len(other) != len(us) or len(set(j.stars for j in jp)) != len(jp) or (
            set(other) != {j.stars for j in jp}):
        raise ValueError("Star groups must match one to one")
    return [(j, other[j.stars]) for j in jp]


def gate(i):
    if i < 43:
        return "LLL8 → SL64"
    if i < 48:
        return "LLL2 → SL64"
    if i < 56:
        return "JRB2 → SL64"
    if i < 71:
        return "THI4 → SL64"
    if i < 78:
        return "SL64"
    if i < 93:
        return "TTC4"
    if i < 97:
        return "TTC RNG"
    return "finish"


def groups(pairs):
    # Charge each course-opening hub to the first visit in that ROM's order.
    us_hubs = {u.index: u.phases[0] for _, u in pairs}
    result = {}
    for j, u in pairs:
        if not j.index:
            continue
        i = 2 if j.index in CCM else j.index
        a, b, ds = result.setdefault(i, [0, 0, [0]*4])
        phases = (us_hubs[j.index], *u.phases[1:]) if 74 <= j.index <= 79 else u.phases
        result[i][:2] = [a+j.duration, b+sum(phases)]
        for k, (x, y) in enumerate(zip(j.phases, phases)):
            ds[k] += x-y
    for i, (a, b, ds) in result.items():
        floor = CCM_ESTIMATE if i == 2 else FLOORS.get(i, 0)
        yield a-b-floor, i, a, b, floor, ds


def render(pairs):
    def fmt(values):
        return '/'.join(map(str, values))

    ranked = sorted(groups(pairs), key=lambda x: (-x[0], x[1]))
    for net, i, a, b, floor, ds in ranked[:20]:
        name = "V002–006 CCM" if i == 2 else f"V{i:03} {pairs[i][0].name}"
        print(f"| {name} | {a} | {b} | {a-b:+} | {floor} | {net} | {gate(i)} | {fmt(ds)} |")
    print()
    for j, u in pairs:
        i = j.index
        floor = 'pool' if i in CCM else FLOORS.get(i, 0)
        print(f"| V{i:03} | V{u.index:03} | {j.name} | {j.duration} | {u.duration} | "
              f"{j.duration-u.duration:+} | {floor} | {fmt(j.phases)} | {fmt(u.phases)} |")
    print()
    for i in (71, 23, 2, 5, 48, 11, 19, 37, 93, 60):
        j, u = pairs[i]
        goal = f"stars:{j.count}" + ''.join(f"+{c}:{b}" for c, b in j.stars)
        start, guide = (j.start, u.start) if i == 60 else (j.spawn, u.spawn)
        print(f"stage V{i:03} {start} {guide} {u.grab} {j.count} {goal}")


def replay(notes, rom):
    import venturi_cli as cli
    from gpu_matrix.segment_db import extract_visit_boundaries
    name, digest = (BASE, BASE_SHA) if rom == 'jp' else (US, US_SHA)
    path = notes / name
    checked(path, digest)
    trace = cli._collect_phases(str(path), rom)
    visits, _ = extract_visit_boundaries(rom, str(path))
    return list(split(rom, trace, visits))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notes", type=Path)
    notes = parser.parse_args().notes
    render(align(replay(notes, 'jp'), replay(notes, 'us')))
