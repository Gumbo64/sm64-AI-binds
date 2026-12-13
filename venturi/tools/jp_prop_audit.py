"""Inventory JP sources and reproduce fixed v136 input splices from shared_notes."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import struct
import subprocess

from jp_postsl_splice import BASE, BASE_SHA, CUTS, Cut, checked, splice, wdw_bridge, with_inputs

FAST = Cut("ttc_100c_v61b_minus4f_114star_122383.m64",
           "b68c4e4a5869395fd4adc1bd0e8100269f9cd10ebec55bf99442c0ccefb361e1",
           121770, 122033, 121849, 122108, 122413)


NOSAVE_SHA = "d744b8b3944b184a8ac5ef79b4fd074c4500c6cc21ae2128fc95561ba964dad0"
PREFIXES = {
    109892: "0cf21175bd3f55e35441dcb8ab362bf4c569d8db5378a4c65fd503a4de234a39",
    110722: "61b418571086b5aca731e150a4299e9bf83927806636a5778929a93be11d41fc",
}


def downtown(movie):
    """Apply both dust edits to the raw S5 splice, without the old bridge."""
    data = bytearray(movie)
    for f, buttons, old, new in [(105184, 8192, (-8, -93), (-8, -65)),
                                  (109006, 0, (-30, 71), (-26, 61))]:
        offset = 1024 + 4 * f
        if struct.unpack_from(">Hbb", data, offset) != (buttons, *old):
            raise ValueError(f"unexpected controller input at {f}")
        struct.pack_into(">bb", data, offset + 2, *new)
    return bytes(data)


def skip_dialog(movie):
    """Restore v136's Right tap at the SL dialog, retaining the original B press."""
    offset = 1024 + 4 * 105157
    if movie[offset:offset + 4] != struct.pack(">Hbb", 0x4000, 0, 0):
        raise ValueError("unexpected SL dialog input")
    return movie[:offset + 2] + bytes([127]) + movie[offset + 3:]


def inventory(notes, base):
    """Classify by header, including unnamed donors. Never infer stars from length."""
    rows = []
    for path in sorted(notes.rglob("*.m64")):
        raw = path.read_bytes()
        if raw[232:234] != b"J\0":
            continue
        if (raw[:4] != b"M64\x1a" or len(raw) < 1024 or len(raw) % 4
                or raw[228:232].hex() not in ("0e3daa4e", "4eaa3d0e")):
            raise ValueError(path)
        body = raw[1024:]
        n = len(body) // 4
        rows.append(dict(path=str(path.relative_to(notes)), inputs=n,
                         samples_match=struct.unpack_from("<I", raw, 24)[0] == n,
                         sha256=hashlib.sha256(raw).hexdigest(),
                         input_sha256=hashlib.sha256(body).hexdigest(),
                         base_prefix=body == base[1024:len(raw)]))
    return rows


def splits(base, trial):
    """The trial ends *inside* V084. Only compare visits completed in both."""
    if trial["total_frames"] not in PREFIXES:
        raise ValueError("unexpected prefix length")
    for d, frames in ((base, 129176), (trial, trial["total_frames"])):
        if (d["rom"] != "jp" or d["total_frames"] != frames or d["lead_polls"] != 1
                or d["deterministic"] is not True or d["fresh_eeprom"] is not True
                or d["randomize_interrupt"] is not False or d["gt_alignment_ok"] is not True):
            raise ValueError("unsafe score")
        end = 0
        for i, v in enumerate(d["visits"]):
            if (v["visit"] != f"V{i:03}" or v["start_frame"] != end
                    or v["end_frame"] - end != v["dur_frames"]):
                raise ValueError("invalid visit boundaries")
            end = v["end_frame"]
        if end != frames or sum(v["dur_vis"] for v in d["visits"]) != d["total_vis"]:
            raise ValueError("incomplete score")
    if len(trial["visits"]) != 85 or len(base["visits"]) != 100:
        raise ValueError("unexpected route")
    for a, b in zip(base["visits"][:84], trial["visits"][:84], strict=True):
        if any(a[k] != b[k] for k in ("course", "stars_in", "stars_out")):
            raise ValueError("different route")
        yield (a["visit"], a["course"], a["dur_frames"], b["dur_frames"],
               f'{a["in_rng"]:04x}', f'{b["in_rng"]:04x}', a["dur_vis"], b["dur_vis"],
               b["dur_vis"] - a["dur_vis"])


def replay(path):
    """Check full goals even on padded prefixes. Retain failures as diagnostics."""
    cli = Path(__file__).with_name("venturi_cli.py")
    proc = subprocess.run(["python3", str(cli), "verify", str(path), "--rom", "jp",
                           "--expect-stars", "120", "--expect-grand-star", "--json"],
                          capture_output=True, text=True)
    if proc.returncode not in (0, 1):
        return dict(error=proc.stderr or proc.stdout)
    result = json.loads(proc.stdout)
    state = result["end_state"]
    goal = result["checks"]["expect_grand_star"]
    return dict(stars=state["stars"], end_cf=state["cameraSelectionFlags"],
                full=result["pass"], first_hit=(goal.get("first_hit") or {}).get("frame"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notes", type=Path)
    parser.add_argument("out", type=Path, help="new diagnostic directory")
    parser.add_argument("--prefix-score", type=Path)
    parser.add_argument("--verify", action="store_true",
                        help="check full goals on tagged and late canonical JP movies")
    args = parser.parse_args()
    notes, out = args.notes, args.out
    base = checked(notes / BASE, BASE_SHA)
    rows = inventory(notes, base)
    out.mkdir()
    (out / "inventory.json").write_text(json.dumps(rows, indent=2))
    print(len(rows), "JP files", len({r["input_sha256"] for r in rows}),
          "distinct streams", sum(r["base_prefix"] for r in rows), "v136 prefixes")
    for name, cut in (("wdw", CUTS["sl_s5"]), ("ttc", CUTS["ttc_100c_s6"]), ("fast", FAST)):
        movie = splice(base, checked(notes / cut.donor, cut.digest), cut)
        if name == "wdw":
            (out / "raw.m64").write_bytes(movie)
            new = downtown(movie)
            (out / "downtown.m64").write_bytes(new)
            prefix = out / "wdw58_prefix.m64"
            prefix.write_bytes(with_inputs(new[:1024], new[1024:1024 + 4 * 110722]))
            clean = out / "wdw58_nosave_prefix.m64"
            clean.write_bytes(skip_dialog(checked(prefix, PREFIXES[110722])))
            checked(clean, NOSAVE_SHA)
            (out / "downtown_nosave.m64").write_bytes(skip_dialog(new))
            movie = wdw_bridge(movie)
        (out / f"{name}.m64").write_bytes(movie)
    if args.verify:
        candidates = [r for r in rows if "mupen64plus" not in r["path"].lower()
                      and ("verified" in r["path"].lower() or r["inputs"] >= 125000)]
        with ThreadPoolExecutor(max_workers=5) as pool, (out / "checks.jsonl").open("x") as fp:
            for r, check in zip(candidates, pool.map(replay, (notes / r["path"] for r in candidates)),
                                strict=True):
                print(json.dumps(dict(path=r["path"], **check)), file=fp, flush=True)
    if args.prefix_score:
        ref = json.loads((notes / BASE).with_suffix(".composite-score.json").read_text())
        if ref["sha256"] != BASE_SHA:
            raise ValueError("wrong reference")
        trial = json.loads(args.prefix_score.read_text())
        digest = hashlib.sha256(Path(trial["movie"]).read_bytes()).hexdigest()
        if digest != PREFIXES.get(trial["total_frames"]) and not (
                trial["total_frames"] == 110722 and digest == NOSAVE_SHA):
            raise ValueError("unexpected prefix movie")
        print("Prefix SHA-256", digest)
        for row in splits(ref, trial):
            print(*row)


if __name__ == "__main__":
    main()
