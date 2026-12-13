"""Find shorter archived pad intervals between identical local input anchors."""
import argparse
from collections import Counter
import hashlib
from pathlib import Path

from jp_postsl_splice import BASE, BASE_SHA, checked

# Input offsets inside movement, outside selector and warp holds.
ANCHORS = (106689, 107820, 108594, 109238, 110130, 112145, 113505,
           115827, 116859, 117510, 118315, 119168, 120184, 121630,
           122521, 123211, 123800, 124425, 125050, 126770, 128330)


def locate(body, anchor, frame):
    start = max(0, frame-2500)*4
    stop = (frame+3500)*4
    pos = body.find(anchor, start, stop)
    if pos < 0 or pos % 4 or body.find(anchor, pos+1, stop) >= 0:
        return None
    return pos//4-frame


def scan(root):
    base = checked(root / "ds_swarm/shared_notes" / BASE, BASE_SHA)[1024:]
    markers = {f: base[f*4:f*4+96] for f in ANCHORS}
    for f, marker in markers.items():
        if locate(base, marker, f) != 0:
            raise ValueError(f"Ambiguous anchor {f}")
    seen = set()
    counts = Counter()
    examples = {}
    for path in root.rglob("*.m64"):
        if not path.is_file():
            continue
        counts['files'] += 1
        if path.stat().st_size < 1024+4*100000:
            continue
        data = path.read_bytes()
        if data[232] != ord("J"):
            continue
        counts['long_jp'] += 1
        body = data[1024:]
        digest = hashlib.sha256(body).digest()
        if digest in seen:
            continue
        seen.add(digest)
        previous = None
        for f, marker in markers.items():
            offset = locate(body, marker, f)
            if offset is not None and previous is not None and offset < previous:
                key = (f, previous-offset)
                counts[key] += 1
                examples.setdefault(key, str(path.relative_to(root)))
            previous = offset
    print(counts['files'], counts['long_jp'], len(seen))
    for key in sorted(examples):
        print(*key, counts[key], examples[key])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", type=Path)
    scan(parser.parse_args().runs)
