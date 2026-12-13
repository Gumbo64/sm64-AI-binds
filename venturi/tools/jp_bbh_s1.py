"""Replay the two V023 references and fixed controller transplants from power-on."""
import argparse
from collections import Counter
from pathlib import Path
import sqlite3
import struct

from jp_slack_inventory import locate
from jp_postsl_splice import with_inputs
from jp_slack_trials import BASE, BASE_SHA, US, US_SHA, checked

V99 = "jp_v99_bbh_m34f_courtyard_27star_31302.m64"
V100 = "jp_v100_bbh_m34f_30star_34617_PREFIX.m64"
FILES = {
    BASE: BASE_SHA,
    US: US_SHA,
    V99: "72d83522ee7c41c28c7cabbc4f76e124341e8176bff627a5bf7cc73a4380c4b6",
    V100: "45be291e9f529a0af2245f53148bf2af130aaa6336562076b55d42a3532eb9c9",
}

# Visit start, load, star, return (states after this many inputs).
JP = (29397, 29987, 31188, 31304)
USA = (29315, 29904, 31041, 31157)
BEHAVIORS = {"jp": (0x7f7420, 0x7f73a0), "us": (0x7f9b70, 0x7f9af0)}


def splice(jp, us):
    return jp[:JP[1]] + us[USA[1]:USA[2]] + jp[JP[2]:]


def trace(rom, pads, bounds):
    import venturi_cli as cli
    from venturi_cli import jc
    e = cli.Emu(rom)
    s = e.st
    e.run_to(pads, bounds[0])
    boo, boss = BEHAVIORS[rom]
    last = {}
    deaths = set()
    flags = set()
    poses = []
    for f in range(bounds[0], bounds[-1]+1):
        if e.frame < f:
            e.step(pads[f-1])
        flags.add(s.camera_selection_flags)
        if f < bounds[1]:
            continue
        poses.append((s.pos, s.action, s.time_stop, s.dialog))
        events = {'dialog': s.dialog, 'stop': s.time_stop, 'stars': s.stars, 'level': s.level}
        if s.action == 0x20001306 and (len(poses) == 1 or poses[-2][1] != s.action):
            print(f, 'reading NPC')
        if s.level == 4:
            pool = e.A['gObjectPool']
            for i in range(jc.OBJECT_COUNT):
                addr = pool + i*jc.OBJECT_SIZE
                if not jc.read_i16(e.b, addr+jc.OBJ_activeFlags):
                    continue
                bhv = jc.read_u32(e.b, addr+jc.OBJ_behavior)
                if bhv in (boo, boss):
                    key = ('boo' if bhv == boo else 'boss') + str(i)
                elif jc.read_u32(e.b, addr+jc.OBJ_oInteractType) & jc.INTERACT_STAR_OR_KEY:
                    key = 'star'+str(i)
                else:
                    continue
                action = jc.read_i32(e.b, addr + jc.OBJ_oAction)
                if bhv == boo and action == 4:
                    deaths.add(i)
                # oHealth is meaningful only on the boss here.
                state = (action, jc.read_i32(e.b, addr + 0x184) if bhv == boss else None)
                events[key] = state
                if state != last.get(key):
                    pos = tuple(round(jc.read_f32(e.b, addr+jc.OBJ_oPosX+k), 1) for k in (0,4,8))
                    print(f, key, state, pos)
        changes = {k:v for k,v in events.items() if k in ('dialog','stop','stars','level') and last.get(k)!=v}
        if changes or f in bounds:
            print(f, changes, tuple(round(v,1) for v in s.pos), hex(s.action), hex(s.rng), s.gt)
        last = events
    print('camera', flags, 'deaths', sorted(deaths))
    if any(not flag & 4 for flag in flags):
        raise ValueError('Camera mode changed during V023')
    return poses


def cuts(jp, us, v99, v100):
    """Fixed input ranges only. All indices are zero-based and half-open."""
    yield 'raw', splice(jp, us)
    # Trim the US visible dialogue intervals to JP lengths (9, 9, 18).
    yield 'short', (jp[:29987] + us[29904:30352] + us[30361:30636] +
                    us[30645:30744] + us[30762:31157] + jp[31304:])
    yield 'pair_b', (jp[:30752] + us[30661:30691] + jp[30782:30829] +
                     us[30691:30744] + us[30762:31157] + jp[31304:])
    late = jp[:30962] + v99[30961:31302]
    yield 'prefix', late
    yield 'late', late + jp[31304:]
    yield 'early', jp[:30944] + v100[30943:34617] + jp[34619:]


def lockstep(jp, us):
    import venturi_cli as cli
    from venturi_cli import jc
    j, u = cli.Emu('jp'), cli.Emu('us')
    j.run_to(jp, JP[1])
    u.run_to(us, USA[1])
    session = jc.LockstepSession(u.game, USA[1], j.game, jc.tuples_to_pads(us),
                                 prev_jp_btn=jp[JP[1]-1][0], jp_gen=j.gen)
    while session.u_idx < USA[-1] and len(session.jp_pads) < 1600:
        session.step_once()
    print('lockstep', session.u_idx, session.dialogs_synced)
    return jp[:JP[1]] + jc.pads_to_tuples(session.jp_pads)


def inventory(root, base):
    frames = (30287, 31137)
    markers = [base[4*f:4*f+96] for f in frames]
    if any(locate(base, m, f) != 0 for m, f in zip(markers, frames)):
        raise ValueError('Ambiguous reference anchors')
    spans = Counter()
    files = 0
    for path in root.rglob('*.m64'):
        if not path.is_file() or path.stat().st_size < 124000:
            continue
        with path.open('rb') as stream:
            if stream.read(1024)[232:233] != b'J':
                continue
            body = stream.read(4*35000)
        files += 1
        a, b = [locate(body, m, f) for m, f in zip(markers, frames)]
        if a is not None and b is not None:
            spans[b-a] += 1
    print('JP files', files, 'anchor shifts', spans)
    db = root / 'gpu_gates/dag_jp.sqlite'
    conn = sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True)
    try:
        print('edges, minimum', conn.execute(
            "SELECT count(*), min(frame_time) FROM edges WHERE visit_id='V023'"
        ).fetchone())
    finally:
        conn.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('notes', type=Path)
    parser.add_argument('--out', type=Path, help='Fresh directory for diagnostic movies')
    parser.add_argument('--inventory', action='store_true')
    args = parser.parse_args()
    data = [checked(args.notes / n, digest) for n, digest in FILES.items()]
    jp, us, v99, v100 = [list(struct.iter_unpack('>Hbb', d[1024:])) for d in data]
    if args.inventory:
        inventory(args.notes.parent.parent, data[0][1024:])
    if args.out:
        args.out.mkdir(exist_ok=False)
    trace('jp', jp, JP)
    ref = trace('us', us, USA)
    for name, pads in cuts(jp, us, v99, v100):
        print(name)
        end = JP[-1] + len(pads) - len(jp) if name != 'prefix' else len(pads)
        poses = trace('jp', pads, (JP[0], JP[1], end-116, end))
        if name == 'raw':
            for k, field in enumerate(('pos', 'action', 'time_stop', 'dialog')):
                print(field, next(((i, a[k], b[k]) for i, (a, b) in
                                   enumerate(zip(ref, poses)) if a[k] != b[k]), None))
        if args.out:
            body = b''.join(struct.pack('>Hbb', *pad) for pad in pads)
            (args.out / (name+'.m64')).write_bytes(with_inputs(data[0][:1024], body))
    sync = lockstep(jp, us)
    trace('jp', sync, (JP[0], JP[1], 31124, len(sync)))


if __name__ == '__main__':
    main()
