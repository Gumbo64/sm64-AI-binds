#!/usr/bin/env python3
"""publish_viewer.py -- one-command auto-publish of the 120★ (US, JP) × (Input Frames, Real-N64 VIs) matrix.

Wired as `venturi_cli.py publish` (run it through the CLI so it re-execs into the project venv):

    python3 tools/venturi_cli.py publish [--us-frames P] [--us-vi P] [--jp-frames P] [--jp-vi P]
                                         [--dry-run] [--no-build] [--no-commit] [--no-push]

Steps (every step is cached by SHA-256, so re-running with unchanged inputs is cheap):
  1. Frame-0 verify every distinct .m64 (`verify --expect-stars 120 --expect-grand-star`, zero RAM edits).
  2. Copy canonical Mupen64-rr .m64s + `+1f` Mupen64Plus twins into sm64-viewer/frontend/public/replays/obrrt2/.
  3. Deterministic VI cache: reuse `<stem>_vi.json` / `vi_det_*.json` per-visit sidecars (matched by SHA-256),
     run one libmupen64plus trace per run for the sparse per-frame lag map, write `public/delta/vi_<id>.json`.
  4. Regenerate `public/replays/runs_manifest.json` + every pairwise frame+VI delta JSON
     (sm64-viewer/tools/generate_star_delta.py --spec).
  5. Prepend new runs to `public/replays/index.json` (never duplicates an identical SHA-256).
  6. Rewrite the README benchmark table between <!-- BENCHMARK_TABLE:START --> / <!-- BENCHMARK_TABLE:END -->.
  7. `npm test && npm run build` in sm64-viewer/frontend (unless --no-build).
  8. Commit the published data files (unless --no-commit) and `git push` (unless --no-push).
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

TOOLS = Path(__file__).resolve().parent
VENTURI = TOOLS.parent
BINDS_ROOT = VENTURI.parent
COMBINED = BINDS_ROOT.parent
SHARED_NOTES = VENTURI / "runs" / "ds_swarm" / "shared_notes"

VIEWER = Path(os.environ.get("SM64_VIEWER_ROOT", COMBINED / "sm64-viewer"))
FRONTEND = VIEWER / "frontend"
PUBLIC = FRONTEND / "public"
REPLAYS = PUBLIC / "replays"
OBRRT2 = REPLAYS / "obrrt2"
DELTA = PUBLIC / "delta"
MANIFEST = REPLAYS / "runs_manifest.json"
INDEX = REPLAYS / "index.json"
GENERATOR = VIEWER / "tools" / "generate_star_delta.py"
README = BINDS_ROOT / "README.md"

SITE = "https://gumbo64.github.io/sm64-viewer/"
TABLE_START = "<!-- BENCHMARK_TABLE:START -->"
TABLE_END = "<!-- BENCHMARK_TABLE:END -->"

DEFAULTS = {
    "us_frames": SHARED_NOTES / "us_v88_vi_267189.m64",
    "us_vi": SHARED_NOTES / "us_v88_vi_267189.m64",
    "jp_frames": VENTURI / "runs" / "ds_swarm" / "master_live_120star_jp.m64",
    "jp_vi": VENTURI / "runs" / "ds_swarm" / "master_live_120star_jp.m64",
}
REFERENCE = {
    "id": "us_7310m",
    "path": COMBINED / "sm64-binds" / "tas" / "tasvideos-7310M-120star.m64",
    "rom": "us",
    "short": "US 7310M (Ref)",
    "name": "TASVideos 7310M",
    "timestamp": "2025",
    "url": "https://tasvideos.org/7310M",
}
VI_SIDECAR_DIRS = [SHARED_NOTES]
FPS_VI = 60.0
ROLE_ORDER = ["jp_vi", "jp_frames", "us_vi", "us_frames"]
LEGACY_ALIASES = {  # pre-manifest ?delta=1 run ids -> matrix cell
    "us_wr": ("us", "frames"),
    "jp_master": ("jp", "vi"),
}


class PublishError(RuntimeError):
    pass


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def m64_frames(path: Path) -> int:
    return (path.stat().st_size - 0x400) // 4


def mupen64plus_twin(data: bytes) -> bytes:
    """Mupen64Plus polls 1 extra neutral frame on boot: header 0x18 += 1, 0x0c += 2, 4 zero bytes at 0x400."""
    if len(data) < 0x400 or data[:4] != b"M64\x1a":
        raise PublishError("not a Mupen64 .m64 (bad magic)")
    hdr = bytearray(data[:0x400])
    vis, = struct.unpack_from("<I", hdr, 0x0C)
    frames, = struct.unpack_from("<I", hdr, 0x18)
    struct.pack_into("<I", hdr, 0x0C, vis + 2)
    struct.pack_into("<I", hdr, 0x18, frames + 1)
    return bytes(hdr) + b"\x00\x00\x00\x00" + data[0x400:]


def now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fmt_int(n) -> str:
    return f"{int(n):,}"


def fmt_signed(n, unit="") -> str:
    n = int(n)
    return f"{'+' if n > 0 else ''}{n:,}{unit}" if n else f"±0{unit}"


def write_json(path: Path, obj, compact=False):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    if compact:
        tmp.write_text(json.dumps(obj, separators=(",", ":")) + "\n", encoding="utf-8")
    else:
        tmp.write_text(json.dumps(obj, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, path)


def log(msg: str):
    print(msg, flush=True)


# ---------------------------------------------------------------------------
# 1. runs + Frame-0 verification
# ---------------------------------------------------------------------------

def published_role_path(role: str, manifest_path: Path | None = None) -> Path | None:
    """The .m64 currently published for `role` in runs_manifest.json, or None when there is no manifest.

    Prefers the run's `source` (relative to venturi/) when its bytes still match the published sha256,
    else the hosted copy `public/replays/<file>` (byte-identical by construction). A manifest that names
    the role but whose bytes cannot be found raises PublishError (never silently fall back to DEFAULTS).
    """
    manifest_path = MANIFEST if manifest_path is None else manifest_path
    if not manifest_path.is_file():
        return None
    try:
        doc = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise PublishError(f"{manifest_path}: unreadable ({e}); pass --{role.replace('_', '-')} explicitly")
    rom, track = role.split("_")
    rid = ((doc.get("matrix") or {}).get(rom) or {}).get(track)
    run = next((r for r in doc.get("runs") or [] if r.get("id") == rid), None)
    if run is None:
        return None
    sha = run.get("sha256")
    cands = []
    if run.get("source"):
        cands.append((VENTURI / run["source"]).expanduser())
    if run.get("file"):
        cands.append(manifest_path.parent / run["file"])
    for c in cands:
        if c.is_file() and (not sha or sha256_file(c) == sha):
            return c.resolve()
    raise PublishError(f"--{role.replace('_', '-')} omitted and the published {rid} (sha256={str(sha)[:12]}) "
                       f"was not found at {', '.join(map(str, cands)) or '-'}; pass it explicitly")


def resolve_runs(args) -> tuple[dict, dict, dict]:
    """Return (runs_by_id, matrix, aliases). Roles whose .m64 is byte-identical share one run id.

    Roles not passed on the command line keep the run currently published in runs_manifest.json
    (path + sha256); DEFAULTS only apply when no manifest exists yet.
    """
    roles = {}
    for role in ROLE_ORDER:
        given = getattr(args, role, None)
        p = Path(given) if given else (published_role_path(role) or DEFAULTS[role])
        p = p.expanduser().resolve()
        if not p.is_file():
            raise PublishError(f"--{role.replace('_', '-')}: {p} does not exist")
        roles[role] = p
    by_key: dict[tuple, dict] = {}
    for role in ROLE_ORDER:  # vi roles first, so a shared file gets the <rom>_vi id
        rom, track = role.split("_")
        p = roles[role]
        key = (rom, sha256_file(p))
        if key not in by_key:
            by_key[key] = {"id": role, "rom": rom, "path": p, "sha256": key[1], "roles": []}
        by_key[key]["roles"].append(track)
    runs = {r["id"]: r for r in by_key.values()}
    matrix = {rom: {} for rom in ("us", "jp")}
    for role in ROLE_ORDER:
        rom, track = role.split("_")
        matrix[rom][track] = next(r["id"] for r in runs.values() if r["rom"] == rom and track in r["roles"])
    ref_path = Path(REFERENCE["path"])
    if not ref_path.is_file():
        raise PublishError(f"reference movie missing: {ref_path}")
    runs[REFERENCE["id"]] = {"id": REFERENCE["id"], "rom": REFERENCE["rom"], "path": ref_path,
                             "sha256": sha256_file(ref_path), "roles": ["ref"]}
    aliases = {}
    for role in ROLE_ORDER:
        rom, track = role.split("_")
        if role not in runs:
            aliases[role] = matrix[rom][track]
    for legacy, (rom, track) in LEGACY_ALIASES.items():
        aliases[legacy] = matrix[rom][track]
    aliases["ref"] = REFERENCE["id"]
    return runs, matrix, aliases


def verify_run(run: dict) -> dict:
    cmd = [sys.executable, str(TOOLS / "venturi_cli.py"), "verify", str(run["path"]), "--rom", run["rom"],
           "--expect-stars", "120", "--expect-grand-star", "--json"]
    p = subprocess.run(cmd, cwd=VENTURI, capture_output=True, text=True)
    out = p.stdout
    try:
        res = json.loads(out[out.index("{"):])
    except (ValueError, json.JSONDecodeError):
        raise PublishError(f"verify {run['path']}: unparseable output (rc={p.returncode}): {p.stderr[-600:]}")
    if p.returncode != 0 or not res.get("pass") or not res.get("zero_ram_edits", False):
        raise PublishError(f"Frame-0 verify FAILED for {run['id']} ({run['path']}): rc={p.returncode} pass={res.get('pass')}")
    checks = res["checks"]
    gs = checks["expect_grand_star"]["first_hit"]
    s120 = checks["expect_stars"]["first_hit"]
    return {
        "inputs": m64_frames(run["path"]),
        "star_120_frame": s120["frame"],
        "grand_star_frame": gs["frame"],
        "frames": gs["frame"] + 1,  # time to Grand Star first_hit, inclusive (never the raw file length)
        "trailing": checks["expect_grand_star"].get("trailing_frames_after_first_hit"),
        "grand_rng": gs.get("rng"),
        "grand_pos": gs.get("pos"),
        "cf": gs.get("cameraSelectionFlags"),
        "save_flags": res.get("save_flags"),
    }


# ---------------------------------------------------------------------------
# 2. host canonical + Mupen64Plus twins
# ---------------------------------------------------------------------------

def hosted_by_sha() -> dict:
    """sha256 -> hosted file name; among byte-identical copies prefer one with a +1f twin, then the newest name."""
    groups: dict[str, list] = {}
    for f in sorted(OBRRT2.glob("*.m64")):
        if not f.name.endswith("-mupen64plus.m64"):
            groups.setdefault(sha256_file(f), []).append(f)
    return {
        sha: max(fs, key=lambda f: (f.with_name(f.stem + "-mupen64plus.m64").exists(), f.name)).name
        for sha, fs in groups.items()
    }


def host_run(run: dict, hosted: dict, dry: bool) -> None:
    """Fill run['file'] / run['file_mupen64plus'] (paths relative to public/replays/)."""
    name = hosted.get(run["sha256"])
    if name is None:
        if run["id"] == REFERENCE["id"]:
            name = f"us120-7310m-{run['verify']['inputs']}.m64"
        else:
            day = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
            vis = run.get("vi", {}).get("total_vis")
            tail = f"-vi{vis}" if vis else ""
            stem = "us-120star-wr" if run["rom"] == "us" else "jp120-live"
            name = f"{stem}-{day}-{run['verify']['inputs']}{tail}.m64"
        if not dry:
            OBRRT2.mkdir(parents=True, exist_ok=True)
            shutil.copy2(run["path"], OBRRT2 / name)
        hosted[run["sha256"]] = name
        log(f"      hosted {run['id']}: obrrt2/{name} (new)")
    else:
        log(f"      hosted {run['id']}: obrrt2/{name} (already published, sha256 match)")
    run["file"] = f"obrrt2/{name}"
    run["file_mupen64plus"] = None
    run["sha256_mupen64plus"] = None
    if run["id"] == REFERENCE["id"]:
        return  # third-party reference: host the canonical file only
    twin = mupen64plus_twin(Path(run["path"]).read_bytes())
    twin_name = name[:-4] + "-mupen64plus.m64"
    twin_path = OBRRT2 / twin_name
    if not dry and (not twin_path.exists() or twin_path.read_bytes() != twin):
        twin_path.write_bytes(twin)
        log(f"      wrote +1f twin obrrt2/{twin_name}")
    run["file_mupen64plus"] = f"obrrt2/{twin_name}"
    run["sha256_mupen64plus"] = hashlib.sha256(twin).hexdigest()


# ---------------------------------------------------------------------------
# 3. deterministic VI cache
# ---------------------------------------------------------------------------

def find_vi_sidecar(run: dict) -> Path | None:
    """A per-visit vi_scorer JSON for this exact movie (by SHA-256 of its `movie`, or `<stem>_vi.json`)."""
    p = Path(run["path"])
    n = m64_frames(p)
    stem_side = p.with_name(p.stem + "_vi.json")
    cands = [stem_side] if stem_side.exists() else []
    for d in VI_SIDECAR_DIRS + [p.parent]:
        if d.is_dir():
            cands += sorted(d.glob("*_vi.json")) + sorted(d.glob("vi_det_*.json"))
    seen = set()
    for c in cands:
        if c in seen:
            continue
        seen.add(c)
        try:
            if c.stat().st_size > 2_000_000:
                continue
            doc = json.loads(c.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(doc, dict) or "visits" not in doc or doc.get("total_frames") != n:
            continue
        if not doc.get("deterministic", False) or doc.get("rom") != run["rom"]:
            continue
        mv = Path(doc.get("movie", ""))
        twin_m64 = c.with_name(c.name[: -len("_vi.json")] + ".m64") if c.name.endswith("_vi.json") else None
        for m in (mv, twin_m64):
            if m and m.is_file() and m64_frames(m) == n and sha256_file(m) == run["sha256"]:
                return c
    return None


def _vi_worker(path: str, rom: str, sidecar: str | None) -> dict:
    """(subprocess) one libmupen64plus trace -> per-visit summary + sparse per-frame lag map."""
    try:
        os.nice(10)
    except OSError:
        pass
    sys.path.insert(0, str(TOOLS))
    import vi_scorer as vs  # noqa: E402
    trace = vs.mupen_trace(path, rom, lead=1)
    doc = json.loads(Path(sidecar).read_text(encoding="utf-8")) if sidecar else None
    pf = vs.per_frame_vi_deltas(path, rom, lead=1, trace=trace)
    deltas = [fr["vi_delta"] for fr in pf["frames"]]
    source = sidecar
    if doc is None or sum(deltas) != doc["total_vis"]:
        wasm = vs.wasm_visits_and_risk(path, rom)
        doc = vs.score_movie(path, rom, lead=1, trace=trace, wasm=wasm)
        source = "vi_scorer.score_movie (fresh)"
    if sum(deltas) != doc["total_vis"]:
        raise RuntimeError(f"VI trace mismatch for {path}: Σvi_delta={sum(deltas)} != total_vis={doc['total_vis']}")
    gaps, ds, prev = [], [], 0
    for f, d in enumerate(deltas):
        if d != 2:
            gaps.append(f - prev)
            ds.append(d)
            prev = f
    return {"doc": doc, "gaps": gaps, "ds": ds, "source": source, "elapsed_s": trace.get("elapsed_s")}


def compact_vi(run: dict, res: dict) -> dict:
    doc = res["doc"]
    return {
        "id": run["id"],
        "sha256": run["sha256"],
        "rom": run["rom"],
        "deterministic": bool(doc.get("deterministic", True)),
        "lead_polls": doc.get("lead_polls", 1),
        "total_frames": doc["total_frames"],
        "total_vis": doc["total_vis"],
        "total_lag_vis": doc["total_lag_vis"],
        "boot_vis": doc.get("boot_vis"),
        "source": str(res["source"]),
        "visits": [
            {k: v[k] for k in ("visit", "idx", "course", "is_100c", "stars_in", "stars_out", "start_frame",
                               "end_frame", "dur_frames", "dur_vis", "lag_vis")}
            for v in doc["visits"]
        ],
        # Sparse per-input-frame VI cost: frames whose vi_delta != 2, gap-encoded
        # (frame_i = frame_{i-1} + f[i], frame_{-1} = 0); every other frame costs exactly 2 VIs.
        "lag": {"enc": "gap", "default": 2, "f": res["gaps"], "d": res["ds"]},
    }


def ensure_vi(runs: dict, dry: bool) -> None:
    todo = []
    for run in runs.values():
        out = DELTA / f"vi_{run['id']}.json"
        run["vi_json_path"] = out
        if out.exists():
            try:
                doc = json.loads(out.read_text(encoding="utf-8"))
                if doc.get("sha256") == run["sha256"] and doc.get("lag"):
                    run["vi"] = doc
                    log(f"      VI cache hit  {run['id']}: {fmt_int(doc['total_vis'])} VIs (lag {fmt_int(doc['total_lag_vis'])})")
                    continue
            except (OSError, ValueError):
                pass
        side = find_vi_sidecar(run)
        log(f"      VI cache miss {run['id']}: sidecar={side or '-'} -> libmupen64plus trace")
        todo.append((run, side))
    if not todo or dry:
        return
    with ProcessPoolExecutor(min(len(todo), 3)) as ex:
        futs = [(run, ex.submit(_vi_worker, str(run["path"]), run["rom"], str(side) if side else None)) for run, side in todo]
        for run, fut in futs:
            res = fut.result()
            doc = compact_vi(run, res)
            write_json(run["vi_json_path"], doc, compact=True)
            run["vi"] = doc
            kb = run["vi_json_path"].stat().st_size / 1024
            log(f"      VI {run['id']}: {fmt_int(doc['total_vis'])} VIs, lag {fmt_int(doc['total_lag_vis'])}, "
                f"{len(doc['lag']['f'])} non-2 frames -> {run['vi_json_path'].name} ({kb:.1f} KB, mupen {res['elapsed_s']}s)")


# ---------------------------------------------------------------------------
# 4. manifest + pair deltas
# ---------------------------------------------------------------------------

def run_labels(run: dict, matrix: dict) -> None:
    v = run["verify"]
    vis = run.get("vi", {}).get("total_vis")
    vis_txt = f" · {fmt_int(vis)} VIs" if vis else ""
    if run["id"] == REFERENCE["id"]:
        run["short"] = REFERENCE["short"]
        run["label"] = f"US 120★ Reference {REFERENCE['name'].split()[-1]} ({fmt_int(v['frames'])}f{vis_txt})"
        run["track"] = "ref"
        return
    rom = run["rom"].upper()
    roles = run["roles"]
    if run["rom"] == "us":
        kind = "WR" if set(roles) >= {"frames", "vi"} else ("Frames WR" if "frames" in roles else "VI WR")
    else:
        kind = "Master" if set(roles) >= {"frames", "vi"} else ("Frames Master" if "frames" in roles else "VI Master")
    run["short"] = f"{rom} {kind}"
    run["label"] = f"{rom} 120★ {kind} ({fmt_int(v['frames'])}f{vis_txt})"
    run["track"] = "+".join(sorted(roles, key=["frames", "vi"].index))


def pair_list(runs: dict) -> list:
    order = [r for r in ROLE_ORDER if r in runs] + [REFERENCE["id"]]
    pairs = []
    for i, a in enumerate(order):
        for b in order[i + 1:]:
            pairs.append((a, b))
    return pairs


def index_regions(entries: list) -> dict:
    out = {}
    for e in entries:
        if isinstance(e, dict) and e.get("file") and e.get("regions"):
            out.setdefault(e["file"], e["regions"])
    return out


def build_manifest(runs: dict, matrix: dict, aliases: dict, pairs: list, index_entries: list) -> dict:
    regions = index_regions(index_entries)
    out_runs = []
    order = [r for r in ROLE_ORDER if r in runs] + [REFERENCE["id"]]
    for rid in order:
        r = runs[rid]
        v = r["verify"]
        vi = r.get("vi") or {}
        out_runs.append({
            "id": rid,
            "short": r["short"],
            "label": r["label"],
            "rom": r["rom"],
            "track": r["track"],
            "roles": r["roles"],
            "timestamp": REFERENCE["timestamp"] if rid == REFERENCE["id"] else r.get("timestamp"),
            "file": r.get("file"),
            "file_mupen64plus": r.get("file_mupen64plus"),
            "sha256": r["sha256"],
            "sha256_mupen64plus": r.get("sha256_mupen64plus"),
            "inputs": v["inputs"],
            "frames": v["frames"],
            "star_120_frame": v["star_120_frame"],
            "grand_star_frame": v["grand_star_frame"],
            "vis": vi.get("total_vis"),
            "lag_vis": vi.get("total_lag_vis"),
            "cf_safe": bool((v.get("cf") or 0) & 4),
            "vi_json": f"delta/vi_{rid}.json" if vi else None,
            "source": REFERENCE["url"] if rid == REFERENCE["id"] else os.path.relpath(r["path"], VENTURI),
            "regions": regions.get(r.get("file"), []),
        })
    out_pairs = []
    for a, b, doc in pairs:
        out_pairs.append({
            "id": f"{a}-{b}",
            "left": a,
            "right": b,
            "delta_json": f"delta/pair_{a}_vs_{b}.json",
            "default_star": doc.get("default_star") if doc else None,
            "default_vi_visit": doc.get("default_vi_visit") if doc else None,
            "frames_delta": doc["summary"]["grand_star_delta"] if doc else None,
            "vis_delta": (doc.get("vi_summary") or {}).get("delta_vis") if doc else None,
        })
    return {
        "generated_at": now_iso(),
        "reference_id": REFERENCE["id"],
        "reference": {"name": REFERENCE["name"], "url": REFERENCE["url"]},
        "matrix": {rom: {"frames": matrix[rom]["frames"], "vi": matrix[rom]["vi"]} for rom in ("us", "jp")},
        "aliases": aliases,
        "runs": out_runs,
        "pairs": out_pairs,
    }


def generate_pairs(runs: dict, dry: bool, force: bool) -> list:
    spec_runs = []
    for r in runs.values():
        spec_runs.append({
            "id": r["id"], "path": str(r["path"]), "rom": r["rom"], "short": r["short"],
            "title": r["label"], "file": r["file"], "sha256": r["sha256"],
            "vi_json": str(r["vi_json_path"]) if r.get("vi") else None,
        })
    gen_sha = sha256_file(GENERATOR)[:16]
    spec_pairs = []
    for a, b in pair_list(runs):
        key_src = "|".join([runs[a]["sha256"], runs[b]["sha256"], runs[a]["short"], runs[b]["short"],
                            runs[a]["label"], runs[b]["label"], runs[a]["file"], runs[b]["file"],
                            str(runs[a].get("vi", {}).get("total_vis")), str(runs[b].get("vi", {}).get("total_vis")),
                            str(len(runs[a].get("vi", {}).get("lag", {}).get("f", []))),
                            str(len(runs[b].get("vi", {}).get("lag", {}).get("f", []))), gen_sha])
        spec_pairs.append({"id": f"{a}-{b}", "left": a, "right": b, "out": str(DELTA / f"pair_{a}_vs_{b}.json"),
                           "cache_key": hashlib.sha256(key_src.encode()).hexdigest()[:24]})
    if not dry:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as tf:
            json.dump({"runs": spec_runs, "pairs": spec_pairs, "unmerged": True, "copy_unmerged": True}, tf)
            spec_path = tf.name
        try:
            cmd = [sys.executable, str(GENERATOR), "--spec", spec_path] + (["--force"] if force else [])
            rc = subprocess.call(cmd, cwd=VIEWER)
        finally:
            os.unlink(spec_path)
        if rc != 0:
            raise PublishError(f"generate_star_delta.py --spec failed (rc={rc})")
    out = []
    for p in spec_pairs:
        path = Path(p["out"])
        doc = json.loads(path.read_text(encoding="utf-8")) if path.exists() else None
        if doc is not None and doc.get("cache_key") != p["cache_key"] and not dry:
            raise PublishError(f"{path.name} is stale after generation")
        out.append((p["left"], p["right"], doc))
    return out


# ---------------------------------------------------------------------------
# 5. replays/index.json
# ---------------------------------------------------------------------------

def compare_url(rid: str, metric: str, ref: str = REFERENCE["id"]) -> str:
    return f"?compare={rid},{ref}&metric={metric}"


def update_index(runs: dict, matrix: dict, dry: bool) -> list:
    entries = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else []
    known = set()
    for e in entries:
        f = e.get("file") if isinstance(e, dict) else None
        p = REPLAYS / f if f else None
        if p and p.is_file():
            known.add(sha256_file(p))
    ref = runs[REFERENCE["id"]]
    new_entries = []
    for rid in [r for r in ROLE_ORDER if r in runs]:
        r = runs[rid]
        if r["sha256"] in known:
            log(f"      index.json: {rid} already listed (sha256 match), not duplicated")
            continue
        v, vi = r["verify"], r.get("vi") or {}
        d_f = v["frames"] - ref["verify"]["frames"]
        d_vi = (vi.get("total_vis") or 0) - (ref.get("vi") or {}).get("total_vis", 0)
        stamp = r["timestamp"]
        title = (f"{r['rom'].upper()} 120-star {r['short'].split(' ', 1)[1]}: {fmt_int(v['frames'])}f / "
                 f"{fmt_int(vi.get('total_vis', 0))} VIs ({fmt_signed(d_f, 'f')}, {fmt_signed(d_vi, ' VIs')} vs 7310M) "
                 f"[{stamp[:16].replace('T', ' ')} UTC]")
        desc = (f"Published {stamp[:16].replace('T', ' ')} UTC by `venturi_cli.py publish`. {r['label']}: Grand Star "
                f"first_hit @f{fmt_int(v['grand_star_frame'])} ({fmt_signed(d_f, 'f')} vs TASVideos 7310M), 120th star "
                f"@f{fmt_int(v['star_120_frame'])}, {fmt_int(vi.get('total_vis', 0))} deterministic real-N64 VIs "
                f"(lag_vis={fmt_int(vi.get('total_lag_vis', 0))}, {fmt_signed(d_vi, ' VIs')} vs 7310M's "
                f"{fmt_int((ref.get('vi') or {}).get('total_vis', 0))}). Frame-0 verified, zero RAM edits "
                f"(rng={v.get('grand_rng')}, SaveFlags={v.get('save_flags')}, cf&4={'yes' if (v.get('cf') or 0) & 4 else 'no'}). "
                f"Plays on the {r['rom'].upper()} ROM.")
        links = [
            {"label": "Compare side-by-side vs 7310M (Input Frames)", "url": compare_url(rid, "frames")},
            {"label": "Compare side-by-side vs 7310M (VI Estimate)", "url": compare_url(rid, "vi")},
            {"label": "Download .m64 (Mupen64-rr)", "url": f"replays/{r['file']}", "download": Path(r["file"]).name},
        ]
        if r.get("file_mupen64plus"):
            links.append({"label": "Download .m64 (Mupen64Plus +1f)", "url": f"replays/{r['file_mupen64plus']}",
                          "download": Path(r["file_mupen64plus"]).name})
        new_entries.append({"date": stamp, "title": title, "description": desc, "file": r["file"], "start": 0,
                            "important": True, "links": links})
        known.add(r["sha256"])
    if new_entries and not dry:
        write_json(INDEX, new_entries + entries)
    for e in new_entries:
        log(f"      index.json: + {e['file']}")
    return new_entries + entries


# ---------------------------------------------------------------------------
# 6. README benchmark table
# ---------------------------------------------------------------------------

def watch_url(run: dict, start: int = 0) -> str:
    s = f"&start={start}&land={start}" if start else ""
    return f"{SITE}?m64=replays/{run['file']}{s}&version={run['rom']}"


def readme_block(runs: dict, matrix: dict, stamp: str) -> str:
    ref = runs[REFERENCE["id"]]
    rv, rvi = ref["verify"], ref.get("vi") or {}
    lines = [
        TABLE_START,
        "<!-- Generated by `python3 tools/venturi_cli.py publish` (venturi/tools/publish_viewer.py). Do not edit by hand. -->",
        "",
        f"## 120★ Benchmark (`{stamp[:16].replace('T', ' ')} UTC`)",
        "",
        f"**Reference ([{REFERENCE['name']}]({REFERENCE['url']}), US {REFERENCE['timestamp']}):** "
        f"**`{fmt_int(rv['frames'])}f`** (120★ `f{fmt_int(rv['star_120_frame'])}`, Grand Star `f{fmt_int(rv['grand_star_frame'])}`) · "
        f"**`{fmt_int(rvi.get('total_vis', 0))} VIs`** (`{rvi.get('total_vis', 0) / FPS_VI / 60:.0f}:"
        f"{rvi.get('total_vis', 0) / FPS_VI % 60:05.2f}` real-time on deterministic `libmupen64plus`) · "
        f"[Watch]({watch_url(ref)})",
        "",
        "| ROM | Input Frames (vs. US `7310M`) | VI Estimate (vs. US `7310M`) |",
        "|---|---|---|",
    ]
    for rom in ("us", "jp"):
        cells = []
        for metric in ("frames", "vi"):
            r = runs[matrix[rom][metric]]
            v, vi = r["verify"], r.get("vi") or {}
            if metric == "frames":
                d = v["frames"] - rv["frames"]
                val = f"**`{fmt_int(v['frames'])}f` (`{fmt_signed(d, 'f')}`)**"
            else:
                d = vi.get("total_vis", 0) - rvi.get("total_vis", 0)
                val = (f"**`{fmt_int(vi.get('total_vis', 0))} VIs` (`{fmt_signed(d, ' VIs')}` / "
                       f"`{'+' if d > 0 else ('-' if d < 0 else '±')}{abs(d) / FPS_VI:.2f}s`)**")
            cells.append(f"{val}<br>[Watch]({watch_url(r)}) · [vs Ref]({SITE}{compare_url(r['id'], metric)})")
        lines.append(f"| **{rom.upper()}** | {cells[0]} | {cells[1]} |")
    lines += [
        "",
        "- **Input Frames** = Grand Star `first_hit` frame `+ 1` (the `7310M` convention: its `128,808`-frame movie "
        "touches the Grand Star at `f128,807`), Frame-0 verified in `sm64-binds` WASM with zero RAM edits "
        "(`venturi_cli.py verify --expect-stars 120 --expect-grand-star`); deltas are `first_hit` deltas, never "
        "raw file lengths (trailing inputs after the Grand Star do not count).",
        "- **VI Estimate** = deterministic `libmupen64plus` vertical interrupts over the whole movie (`vi_scorer.py`, "
        "`RandomizeInterrupt=False`, HLE RSP + null GFX = main-CPU lag only, `+1f` boot poll, fresh EEPROM); 60 VIs = 1 s.",
        "- **[vs Ref]** opens the universal side-by-side viewer (per-star frame deltas or per-visit VI deltas, "
        "dual lockstep or VI-paced playback). All runs: "
        f"[Watch timeline]({SITE}) · [Compare]({SITE}?compare=).",
        "- **Direct `.m64` downloads (no webapp required):**",
    ]
    seen = set()
    for rom in ("us", "jp"):
        for metric in ("frames", "vi"):
            rid = matrix[rom][metric]
            if rid in seen:
                continue
            seen.add(rid)
            r = runs[rid]
            v, vi = r["verify"], r.get("vi") or {}
            cf = "Console/VI-Safe `cf=0x4`" if (v.get("cf") or 0) & 4 else "Input-Frame `cf=0x0`"
            dl = f"[Mupen64-rr (`.m64`)]({SITE}replays/{r['file']}) (`sha256: {r['sha256'][:8]}...`)"
            if r.get("file_mupen64plus"):
                dl += (f" · [Mupen64Plus `+1f` (`.m64`)]({SITE}replays/{r['file_mupen64plus']}) "
                       f"(`sha256: {r['sha256_mupen64plus'][:8]}...`)")
            lines.append(f"  - **{r['label'].replace(' (', ' (`', 1).rstrip(')')}`, {cf}):** {dl}")
    lines += ["", TABLE_END]
    return "\n".join(lines)


def update_readme(block: str, dry: bool) -> bool:
    text = README.read_text(encoding="utf-8")
    if TABLE_START not in text or TABLE_END not in text:
        raise PublishError(f"{README} lacks {TABLE_START} / {TABLE_END} markers")
    a = text.index(TABLE_START)
    b = text.index(TABLE_END) + len(TABLE_END)
    new = text[:a] + block + text[b:]
    if new == text:
        return False
    if not dry:
        README.write_text(new, encoding="utf-8")
    return True


# ---------------------------------------------------------------------------
# 7./8. build, commit, push
# ---------------------------------------------------------------------------

def npm_build() -> None:
    for script in (["npm", "test"], ["npm", "run", "build"]):
        log(f"      $ {' '.join(script)}  (in {FRONTEND})")
        rc = subprocess.call(script, cwd=FRONTEND)
        if rc != 0:
            raise PublishError(f"`{' '.join(script)}` failed (rc={rc})")


def git(repo: Path, *a, check=True, capture=False):
    p = subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True)
    if check and p.returncode != 0:
        raise PublishError(f"git {' '.join(a)} in {repo}: {p.stderr.strip()[-400:]}")
    return p.stdout if capture else p.returncode


def commit_and_push(runs: dict, push: bool, stamp: str) -> None:
    viewer_paths = ["frontend/public/replays/runs_manifest.json", "frontend/public/replays/index.json",
                    "frontend/public/delta"]
    for r in runs.values():
        for k in ("file", "file_mupen64plus"):
            if r.get(k):
                viewer_paths.append(f"frontend/public/replays/{r[k]}")
    unm = OBRRT2 / "unmerged"
    if unm.is_dir():
        viewer_paths.append("frontend/public/replays/obrrt2/unmerged")
    msg = f"publish: 120★ (US, JP) × (Frames, VIs) matrix [{stamp}]"
    for repo, paths in ((VIEWER, viewer_paths), (BINDS_ROOT, ["README.md"])):
        paths = [p for p in paths if (repo / p).exists()]
        git(repo, "add", "--", *paths)
        if git(repo, "diff", "--cached", "--quiet", check=False) == 0:
            log(f"      {repo.name}: nothing to commit")
            continue
        staged = git(repo, "diff", "--cached", "--name-only", capture=True).split()
        bad = [s for s in staged if s.startswith(".claude/") or (repo == BINDS_ROOT and s.endswith((".m64", ".z64")))]
        if bad:
            raise PublishError(f"refusing to commit {bad} in {repo}")
        git(repo, "commit", "-m", msg + "\n\nCo-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>")
        log(f"      {repo.name}: committed {len(staged)} file(s)")
        if push:
            git(repo, "push")
            log(f"      {repo.name}: pushed")


# ---------------------------------------------------------------------------
# entry points
# ---------------------------------------------------------------------------

def add_publish_args(sp: argparse.ArgumentParser) -> None:
    for role in ROLE_ORDER[::-1]:
        flag = "--" + role.replace("_", "-")
        sp.add_argument(flag, dest=role, metavar="PATH",
                        help=f"{role.replace('_', ' ').upper()} run (default: the run currently published in "
                             f"runs_manifest.json, else {os.path.relpath(DEFAULTS[role], VENTURI)})")
    sp.add_argument("--dry-run", action="store_true", help="resolve, hash and report the plan; write nothing")
    sp.add_argument("--no-build", action="store_true", help="skip `npm test && npm run build` in sm64-viewer/frontend")
    sp.add_argument("--no-commit", action="store_true", help="leave published files uncommitted")
    sp.add_argument("--no-push", action="store_true", help="commit locally but do not `git push`")
    sp.add_argument("--force", action="store_true", help="regenerate pair delta JSONs even if cached")


def cmd_publish(args) -> int:
    dry = bool(args.dry_run)
    stamp = now_iso()
    try:
        log("[1/8] Resolving runs + Frame-0 verification (120★ + Grand Star, zero RAM edits)")
        runs, matrix, aliases = resolve_runs(args)
        for r in runs.values():
            log(f"      {r['id']:<10} {r['rom']} sha256={r['sha256'][:12]} roles={','.join(r['roles'])}  {r['path']}")
        with ThreadPoolExecutor(4) as ex:
            for r, v in zip(runs.values(), ex.map(verify_run, runs.values())):
                r["verify"] = v
                log(f"      PASS {r['id']:<10} Grand Star first_hit @f{fmt_int(v['grand_star_frame'])} "
                    f"(= {fmt_int(v['frames'])}f, {v['trailing']} trailing) 120★ @f{fmt_int(v['star_120_frame'])} cf={v['cf']}")

        log("[2/8] Deterministic VI cache (public/delta/vi_<id>.json)")
        ensure_vi(runs, dry)

        log("[3/8] Hosting canonical + Mupen64Plus +1f .m64s in public/replays/obrrt2/")
        hosted = hosted_by_sha()
        index_before = json.loads(INDEX.read_text(encoding="utf-8")) if INDEX.exists() else []
        sha_dates: dict[str, str] = {}
        for e in index_before:  # newest entries first: keep the first date seen per sha256
            f = REPLAYS / e["file"] if isinstance(e, dict) and e.get("file") else None
            if f is not None and f.is_file() and e.get("date"):
                sha_dates.setdefault(sha256_file(f), e["date"])
        for r in runs.values():
            host_run(r, hosted, dry)
            r["timestamp"] = sha_dates.get(r["sha256"]) or stamp
            run_labels(r, matrix)

        log("[4/8] Pairwise frame + VI delta JSONs (generate_star_delta.py --spec)")
        pairs = generate_pairs(runs, dry, bool(getattr(args, "force", False)))

        log("[5/8] Timeline (public/replays/index.json)")
        entries = update_index(runs, matrix, dry)

        log("[6/8] runs_manifest.json")
        manifest = build_manifest(runs, matrix, aliases, pairs, entries)
        old = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else None
        if old and {**old, "generated_at": None} == {**manifest, "generated_at": None}:
            log("      unchanged (kept generated_at)")
        elif not dry:
            write_json(MANIFEST, manifest)
            log(f"      wrote {MANIFEST.relative_to(VIEWER)}")
        for p in manifest["pairs"]:
            log(f"      {p['id']:<22} Δf={p['frames_delta']} ΔVIs={p['vis_delta']} default_star={p['default_star']} "
                f"default_vi_visit={p['default_vi_visit']}")

        log("[7/8] README benchmark table")
        # Stamp = newest published run (not "now"), so re-publishing unchanged runs is a no-op.
        newest = max(r["timestamp"] for r in runs.values() if r["id"] != REFERENCE["id"])
        changed = update_readme(readme_block(runs, matrix, newest), dry)
        log(f"      {README}: {'updated' if changed else 'unchanged'}")

        if dry:
            log("DRY RUN: nothing written.")
            return 0
        if not args.no_build:
            log("[8/8] npm test && npm run build")
            npm_build()
        else:
            log("[8/8] build skipped (--no-build)")
        if not args.no_commit:
            commit_and_push(runs, push=not args.no_push, stamp=stamp)
        log("PUBLISH OK")
        return 0
    except PublishError as e:
        sys.stderr.write(f"ERROR: {e}\n")
        return 2


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    add_publish_args(ap)
    return cmd_publish(ap.parse_args(argv))


if __name__ == "__main__":
    sys.exit(main())
