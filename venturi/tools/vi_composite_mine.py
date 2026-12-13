"""Batch existing lag_postprocess camera variants into deterministic full VI scores."""
import argparse
import hashlib
from itertools import accumulate
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

import lag_postprocess as lag
import vi_save_skip as skip

TOOLS = Path(__file__).resolve().parent
SNOW = {"SL", "CCM"}


def rank(cache):
    rows = [dict(v, lag_vis=v["dur_vis"] - 2 * v["dur_frames"])
            for v in cache["visits"] if v["course"] not in SNOW]
    return sorted(rows, key=lambda v: (-v["lag_vis"], v["visit"]))[:20]


def validate(cache, raw):
    if (cache["deterministic"] is not True or cache["lead_polls"] != 1
            or hashlib.sha256(raw).hexdigest() != cache["sha256"]
            or len(raw) != 1024 + 4 * cache["total_frames"]):
        raise ValueError("need matching deterministic viewer cache and canonical movie")
    end = total = 0
    visits = {}
    for v in cache["visits"]:
        if (v["start_frame"] != end or v["end_frame"] - end != v["dur_frames"]
                or v["dur_frames"] <= 0 or v["visit"] in visits):
            raise ValueError("invalid visit partition")
        visits[v["visit"]] = v
        end = v["end_frame"]
        total += v["dur_vis"]
    if end != cache["total_frames"] or total != cache["total_vis"]:
        raise ValueError("incomplete visit totals")
    return visits


def gameplay(fp):
    # vi_save_skip.replay packs MarioState followed by RNG, GT, level, area and cf.
    # Compare raw f32 bytes, including signed zero. Camera-relative intended yaw can change.
    return (fp[12:16], fp[60:96], fp[168:172], fp[skip.MARIO_STATE_BYTES:])


def editable(ref, f):
    if not 0 < f < len(ref["fp"]):
        return False
    for fp in ref["fp"][f - 1:f + 1]:
        level, _, cf = struct.unpack_from("<hhH", fp, skip.MARIO_STATE_BYTES + 6)
        if level in (5, 10) or not cf & 4:
            return False
    return True


def check_edits(ref, original, batch):
    # Boot and some untouched visits in v135 have bit 4 clear. Never edit those inputs.
    for f, (a, b) in enumerate(zip(original, batch, strict=True)):
        if a != b and not editable(ref, f):
            raise ValueError(f"boot, snow or camera mode at input {f}")


def check_replay(ref, new):
    for f, (a, b) in enumerate(zip(ref["fp"], new["fp"], strict=True)):
        if gameplay(a) != gameplay(b):
            raise ValueError(f"gameplay divergence after input {f}")
    if new["end"]["cf"] != 4 or new["end"]["stars"] != 120:
        raise ValueError("expected cf=4 and 120 stars")


def deltas(cache, score, edited):
    if (score["deterministic"] is not True or score["gt_alignment_ok"] is not True
            or score["fresh_eeprom"] is not True or score["randomize_interrupt"] is not False
            or any(cache[k] != score[k] for k in ("rom", "lead_polls", "total_frames", "boot_vis"))):
        raise ValueError("unsafe or misaligned VI score")
    changes = {}
    for a, b in zip(cache["visits"], score["visits"], strict=True):
        if any(a[k] != b[k] for k in ("visit", "course", "start_frame", "end_frame", "dur_frames")):
            raise ValueError("visit boundaries changed")
        vid = a["visit"]
        delta = b["dur_vis"] - a["dur_vis"]
        if vid in edited:
            if a["course"] in SNOW:
                raise ValueError("snow edit")
            changes[vid] = delta
        elif delta:
            raise ValueError(f"unedited {vid} moved by {delta:+d} VI")
    if changes.keys() != set(edited) or sum(changes.values()) != score["total_vis"] - cache["total_vis"]:
        raise ValueError("unattributed VI delta")
    return changes


def hotspots(cache, lead, ref=None):
    """Prioritize 3–5 VI polls within the top 20, ignoring large loading stalls."""
    lag_data = cache["lag"]
    if lag_data["enc"] != "gap" or lag_data["default"] != 2 or lead < 0:
        raise ValueError("need viewer gap encoding and a nonnegative tap lead")
    costs = list(zip(accumulate(lag_data["f"]), lag_data["d"], strict=True))
    targets = []
    for v in rank(cache):
        frames = [f for f, cost in costs if 3 <= cost <= 5
                  and v["start_frame"] < f - lead and f < v["end_frame"] - 1
                  and (ref is None or editable(ref, f - lead))]
        if frames:
            targets.append((len(frames), v, frames[len(frames) // 2] - lead))
    return sorted(targets, key=lambda row: -row[0])


def menu_patch(pads, visit, close, dialog, back):
    """Release down at close so a later dialog accepts the right edge."""
    start, end = visit["start_frame"], visit["end_frame"]
    if (visit["course"] in SNOW or back not in (3, 4)
            or not start <= close - back < close < dialog - 5 < dialog < end):
        raise ValueError("invalid menu window")
    part = pads[start:end]
    for i in range(back + 1):
        f = close - back + i
        part[f - start] = (pads[f][0], 0, -127 if i in (0, 2) else 0)
    part[dialog - 5 - start] = (pads[dialog - 5][0], 127, 0)
    return part


def compose(movie, rom, visits, pads, taps, donor, auto=(), button=None, menus=()):
    """Use whole visit slices. Optional donor supplies precomputed menu stick edits."""
    patches = {}
    if donor:
        _, other = skip._load_pads(str(donor))
        if len(other) != len(pads):
            raise ValueError("donor length mismatch")
        for vid, v in visits.items():
            span = slice(v["start_frame"], v["end_frame"])
            if pads[span] == other[span]:
                continue
            if v["course"] in SNOW or any(a[0] != b[0] for a, b in zip(pads[span], other[span])):
                raise ValueError("donor must only change non-snow sticks")
            patches[vid] = other[span]

    for spec in menus:
        vid, close, dialog, back = spec.split(":")
        if vid in patches:
            raise ValueError(f"overlapping menu {spec}")
        patches[vid] = menu_patch(pads, visits[vid], int(close), int(dialog), int(back))

    def camera(v, frame, name, *, allow_slide):
        variants = lag.wasm_candidates(str(movie), rom, v, 0, [name], require_path_exact=True,
                                       force_points=[frame], allow_hub=True)
        if not variants or not variants[0]["exact"]:
            return False
        candidate = variants[0]
        f = candidate["t"]
        if f != frame and not allow_slide:
            return False
        vid = v["visit"]
        print(f"tap {vid}:{f}:{name}", flush=True)
        patches[vid] = pads[v["start_frame"]:f] + [
            (p.button, p.stick_x, p.stick_y) for p in candidate["pads"]]
        return True

    for tap in taps:
        vid, frame, name = tap.split(":")
        v = visits[vid]
        f = int(frame)
        clear = name.startswith("-")
        name = name.removeprefix("-")
        if (vid in patches or v["course"] in SNOW or name not in lag.CAM_BUTTONS
                or not v["start_frame"] < f < v["end_frame"] - 1):
            raise ValueError(f"invalid or overlapping tap {tap}")
        if clear:
            mask = lag.CAM_BUTTONS[name]
            buttons, x, y = pads[f]
            if not buttons & mask:
                raise ValueError(f"absent camera button at {tap}")
            part = pads[v["start_frame"]:v["end_frame"]]
            part[f - v["start_frame"]] = (buttons & ~mask, x, y)
            patches[vid] = part
        elif not camera(v, f, name, allow_slide=False):
            raise ValueError(f"no exact camera conversion at {tap}")
    for _, v, frame in auto:
        if len(patches) >= 5:
            break
        if v["visit"] not in patches and v["course"] not in SNOW:
            camera(v, frame, button, allow_slide=True)
    if len(patches) not in (4, 5):
        raise ValueError("supply four or five independent visit edits")
    return patches


def verify(movie, rom):
    cmd = ["python3", str(TOOLS / "venturi_cli.py"), "verify", str(movie), "--rom", rom,
           "--expect-stars", "120", "--expect-grand-star", "--json"]
    result = json.loads(subprocess.check_output(cmd, text=True))
    if result["pass"] is not True:
        raise ValueError("Frame-0 verification failed")
    return result["checks"]["expect_grand_star"]["first_hit"]["frame"]


def measure(movie, rom):
    out = movie.with_suffix(".json")
    cmd = [sys.executable, str(TOOLS / "vi_scorer.py"), "score", "--backend", "mupen",
           "--lead", "1", "--rom", rom, "--m64", str(movie), "--out", str(out)]
    subprocess.run(cmd, env=dict(os.environ, VIS_RANDOMIZE="0"), stdout=subprocess.DEVNULL, check=True)
    return json.loads(out.read_text())


def twin(raw):
    data = bytearray(raw[:1024])
    for offset, inc in ((12, 2), (24, 1)):
        struct.pack_into("<I", data, offset, struct.unpack_from("<I", data, offset)[0] + inc)
    return bytes(data) + bytes(4) + raw[1024:]


def export(out, movie, cache, score, hit, changes):
    """Save a measured subset and its transport twin without overwriting prior results."""
    if not changes or any(delta >= 0 for delta in changes.values()):
        raise ValueError("only strictly negative visit deltas can be exported")
    raw = movie.read_bytes()
    score = dict(score, movie=str(out.resolve()), sha256=hashlib.sha256(raw).hexdigest(),
                 baseline_sha256=cache["sha256"], first_hit=hit, delta_vis=changes)
    out.parent.mkdir(parents=True, exist_ok=True)
    files = {out: raw, out.with_name(out.stem + "-mupen64plus.m64"): twin(raw),
             out.with_suffix(".json"): json.dumps(score, indent=2).encode()}
    if any(path.exists() for path in files):
        raise FileExistsError("choose a fresh output name")
    for path, data in files.items():
        with path.open("xb") as stream:
            stream.write(data)


def mine(args, cache):
    rom = cache["rom"]
    visits = validate(cache, args.movie.read_bytes())
    first = verify(args.movie, rom)
    header, pads = skip._load_pads(str(args.movie))
    ref = skip.replay(rom, pads)
    dialogs = {e["frame"] for e in ref["events"] if e["kind"] == "dialog_yes"}
    for menu in args.menu:
        if int(menu.split(":")[2]) not in dialogs:
            raise ValueError(f"no dialog save at {menu}")
    auto = hotspots(cache, args.lead, ref) if args.auto else ()
    patches = compose(args.movie, rom, visits, pads, args.tap, args.donor, auto, args.auto, args.menu)
    with tempfile.TemporaryDirectory() as tmp:
        movie = Path(tmp) / "batch.m64"
        # Rescore the actual subset from power-on whenever a neutral or slower edit drops out.
        while patches:
            batch = pads.copy()
            for vid, part in patches.items():
                v = visits[vid]
                if len(part) != v["dur_frames"]:
                    raise ValueError("visit length changed")
                batch[v["start_frame"]:v["end_frame"]] = part
            check_edits(ref, pads, batch)
            check_replay(ref, skip.replay(rom, batch))
            skip._write_m64(str(movie), header, batch)
            hit = verify(movie, rom)
            if hit > first:
                raise ValueError("later Grand Star")
            score = measure(movie, rom)
            changes = deltas(cache, score, patches)
            print(score["total_vis"], changes, flush=True)
            if all(d < 0 for d in changes.values()):
                export(args.out, movie, cache, score, hit, changes)
                return
            patches = {k: p for k, p in patches.items() if changes[k] < 0}
    print("No strictly improving edits")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cache", type=Path, help="viewer vi_*_vi.json (alone prints top 20)")
    p.add_argument("--movie", type=Path)
    p.add_argument("--tap", action="append", default=[], metavar="V030:43908:C_UP",
                   help="one tap per visit, prefix button with - to clear an existing press")
    p.add_argument("--auto", choices=sorted(lag.CAM_BUTTONS), help="fill batch at cached lag spikes")
    p.add_argument("--lead", type=int, default=60, help="inputs before median spike for --auto")
    p.add_argument("--menu", action="append", default=[], metavar="VISIT:CLOSE:DIALOG:BACK",
                   help="two down edges starting 3 or 4 inputs before close, right at dialog-5")
    p.add_argument("--donor", type=Path, help="same-length menu stick variant")
    p.add_argument("--out", type=Path)
    args = p.parse_args()
    cache = json.loads(args.cache.read_text())
    if args.movie or args.out or args.tap or args.donor or args.auto or args.menu:
        if not args.movie or not args.out or args.out.suffix != ".m64":
            p.error("mining requires --movie and --out FILE.m64")
        mine(args, cache)
    else:
        for v in rank(cache):
            print(v["visit"], v["course"], v["dur_frames"], v["dur_vis"], v["lag_vis"])


if __name__ == "__main__":
    main()
