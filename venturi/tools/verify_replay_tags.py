#!/usr/bin/env python3
"""Standalone CLI tool for RAM-backed SM64 replay tag verification (PSS / BitFS / Pin Catalog / Star Collected).

Replays each .m64 (or paired SM64PORT .st + .m64) through the headless SM64 WASM engine
(`verify_replay_tags.mjs`), reads actual SM64 RAM (`gSaveBuffer` PSS bit 0 vs bit 1, `levelNum`,
`ACT_BRAKING` speed-charging pins, A-button count), and caches results by `(m64_sha256, st_sha256)`
in `/tmp/w6_savestates/replay_tags_cache.json` for instant consumption by `agent_dashboard.py`.

Usage:
  python3 tools/verify_replay_tags.py FILE.m64 [--st FILE.st] [--rom jp|us] [--json]
  python3 tools/verify_replay_tags.py --scan-dashboard [--limit 60] [--workers 4] [--force]
"""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

TOOLS_DIR = Path(__file__).resolve().parent
NODE_VERIFIER = TOOLS_DIR / "verify_replay_tags.mjs"
CACHE_PATH = Path("/tmp/w6_savestates/replay_tags_cache.json")
SAVESTATE_CACHE_DIR = Path("/tmp/w6_savestates")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def _cache_key(m64: Path, st: Path | None, rom: str) -> str:
    m_sha = _sha256(m64)
    s_sha = _sha256(st) if (st is not None and st.is_file()) else "frame0"
    return f"{rom}:{m_sha}:{s_sha}"


def load_cache(cache_path: Path = CACHE_PATH) -> dict[str, Any]:
    if not cache_path.is_file():
        return {}
    try:
        data = json.loads(cache_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_cache(cache: dict[str, Any], cache_path: Path = CACHE_PATH) -> None:
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_path.with_suffix(f".tmp.{os.getpid()}")
    tmp.write_text(json.dumps(cache, indent=2, sort_keys=True), encoding="utf-8")
    os.replace(tmp, cache_path)


def _detect_rom(m64: Path) -> str:
    low = m64.name.lower()
    if "_us" in low or ".us." in low or low.startswith("us"):
        return "us"
    if "_jp" in low or ".jp." in low or low.startswith("jp"):
        return "jp"
    try:
        hdr = m64.read_bytes()[:0x400]
        if len(hdr) >= 0xE8 and hdr[:4] == b"M64\x1a":
            crc = hdr[0xE4:0xE8]
            if crc in (b"\x63\x5a\x2b\xff", b"\xff\x2b\x5a\x63"):
                return "us"
            if crc in (b"\x4e\xaa\x3d\x0e", b"\x0e\x3d\xaa\x4e"):
                return "jp"
    except OSError:
        pass
    return "jp"


def _find_best_prefix_st(m64: Path, rom: str) -> tuple[Path, int] | None:
    """Find a cached SM64PORT prefix savestate matching this Frame-0 movie's prefix bytes."""
    if not SAVESTATE_CACHE_DIR.is_dir():
        return None
    try:
        raw = m64.read_bytes()
    except OSError:
        return None
    off = 0x400 if raw[:4] == b"M64\x1a" else 0
    best: tuple[int, Path] | None = None
    for meta_path in SAVESTATE_CACHE_DIR.glob("*.meta.json"):
        st_path = meta_path.with_name(meta_path.name[:-len(".meta.json")] + ".st")
        if not st_path.is_file():
            continue
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            continue
        if meta.get("rom") != rom:
            continue
        sf = int(meta.get("state_frame") or meta.get("frame") or 0)
        psha = meta.get("prefix_sha256")
        if sf <= 0 or not psha:
            continue
        end_byte = off + sf * 4
        if end_byte > len(raw):
            continue
        if best is not None and sf <= best[0]:
            continue
        if hashlib.sha256(raw[off:end_byte]).hexdigest() == psha:
            best = (sf, st_path)
    return (best[1], best[0]) if best is not None else None


def run_node_batch(jobs: list[dict[str, Any]], timeout: int = 180) -> list[dict[str, Any]]:
    proc = subprocess.run(
        ["node", str(NODE_VERIFIER)],
        input=json.dumps(jobs),
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"verify_replay_tags.mjs failed (rc={proc.returncode}): {proc.stderr[-600:]}")
    return json.loads(proc.stdout)


def verify_files(
    items: list[tuple[Path, Path | None, str]],
    cache_path: Path = CACHE_PATH,
    force: bool = False,
    workers: int = 4,
    max_frames: int = 250000,
) -> list[dict[str, Any]]:
    cache = load_cache(cache_path)
    results: dict[int, dict[str, Any]] = {}
    pending: list[dict[str, Any]] = []

    for idx, (m64, st, rom) in enumerate(items):
        key = _cache_key(m64, st, rom)
        if not force and key in cache and cache[key].get("ok"):
            results[idx] = {**cache[key], "cached": True, "file": str(m64)}
            continue
        job: dict[str, Any] = {
            "id": idx,
            "key": key,
            "m64": str(m64),
            "rom": rom,
            "max_frames": max_frames,
        }
        if st is not None and st.is_file():
            job["st"] = str(st)
        else:
            pref = _find_best_prefix_st(m64, rom)
            if pref is not None:
                job["prefix_st"] = str(pref[0])
                job["prefix_frame"] = pref[1]
        pending.append(job)

    if pending:
        # Chunk across workers for parallel V8 WASM execution
        chunk_sz = max(1, (len(pending) + workers - 1) // max(1, workers))
        chunks = [pending[i:i + chunk_sz] for i in range(0, len(pending), chunk_sz)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, workers)) as ex:
            futs = [ex.submit(run_node_batch, ch) for ch in chunks]
            for fut, ch in zip(futs, chunks):
                key_by_id = {j["id"]: j["key"] for j in ch}
                file_by_id = {j["id"]: j["m64"] for j in ch}
                for res in fut.result():
                    idx = res["id"]
                    key = key_by_id[idx]
                    res_clean = {k: v for k, v in res.items() if k != "id"}
                    res_clean["verified_at"] = int(time.time())
                    if res_clean.get("ok"):
                        cache[key] = res_clean
                    results[idx] = {**res_clean, "cached": False, "file": file_by_id[idx]}
        save_cache(cache, cache_path)

    return [results[i] for i in range(len(items))]


def collect_dashboard_items(limit: int | None = None, prioritized_only: bool = True) -> list[tuple[Path, Path | None, str]]:
    sys.path.insert(0, str(TOOLS_DIR))
    import agent_dashboard as ad

    demos = ad._scan_m64_demos()
    # Prioritize curated/playable demos + Pin Catalog + recent W6/PSS/BitFS demos
    items: list[tuple[Path, Path | None, str]] = []
    seen: set[str] = set()
    for d in demos:
        if not d.get("playable"):
            continue
        p = Path(d["path"])
        if not p.is_file():
            continue
        if prioritized_only:
            in_curated = p.name in ad.DEMO_TITLES
            in_interesting = d.get("group") in (ad.FUNNEL_GROUP, ad.MILESTONE_GROUP, ad.HEART_GROUP, "120★ WR (US/JP)") or "astra_meta_reviews" in str(p) or d.get("paired_st")
            if not (in_curated or in_interesting):
                continue
        st = p.with_suffix(".st") if d.get("paired_st") else None
        if st is not None and not st.is_file():
            st = None
        rom = d.get("rom") or _detect_rom(p)
        sig = f"{p}:{st}:{rom}"
        if sig in seen:
            continue
        seen.add(sig)
        items.append((p, st, rom))
        if limit is not None and len(items) >= limit:
            break
    return items


def main() -> int:
    ap = argparse.ArgumentParser(description="RAM-backed SM64 replay tag verifier (PSS / BitFS / Pin Catalog / Star Collected)")
    ap.add_argument("files", nargs="*", help="One or more .m64 files to verify")
    ap.add_argument("--st", help="Optional paired SM64PORT .st savestate (for single-file mode)")
    ap.add_argument("--rom", choices=("jp", "us"), help="ROM version (auto-detected if omitted)")
    ap.add_argument("--scan-dashboard", action="store_true", help="Verify playable dashboard demos into the shared cache")
    ap.add_argument("--all-dashboard", action="store_true", help="Include every playable dashboard demo (not just curated/paired/recent)")
    ap.add_argument("--limit", type=int, default=None, help="Max demos to verify in --scan-dashboard mode")
    ap.add_argument("--workers", type=int, default=4, help="Parallel Node WASM workers")
    ap.add_argument("--max-frames", type=int, default=250000, help="Max un-prefixed frames to step per movie")
    ap.add_argument("--force", action="store_true", help="Ignore existing cache entries")
    ap.add_argument("--json", action="store_true", help="Emit JSON output")
    args = ap.parse_args()

    items: list[tuple[Path, Path | None, str]] = []
    if args.scan_dashboard or args.all_dashboard:
        items = collect_dashboard_items(limit=args.limit, prioritized_only=not args.all_dashboard)
    elif args.files:
        for f in args.files:
            p = Path(f).resolve()
            sib = p.with_suffix(".st")
            sib_ok = False
            if sib.is_file():
                hdr = sib.read_bytes()[:32]
                sib_ok = (hdr.startswith((b"SM64PORT", b"\x1f\x8b", b"M64+SAVE"))
                          or (len(hdr) == 32 and all(c in b"0123456789abcdefABCDEF" for c in hdr)))
            st = Path(args.st).resolve() if (args.st and len(args.files) == 1) else (sib if sib_ok else None)
            rom = args.rom or _detect_rom(p)
            items.append((p, st, rom))
    else:
        ap.error("Provide .m64 file(s) or --scan-dashboard")

    t0 = time.perf_counter()
    res = verify_files(items, force=args.force, workers=args.workers, max_frames=args.max_frames)
    dt = time.perf_counter() - t0

    if args.json:
        print(json.dumps(res, indent=2))
        return 0

    ok_n = sum(1 for r in res if r.get("ok"))
    cached_n = sum(1 for r in res if r.get("cached"))
    skip_n = sum(1 for r in res if r.get("skipped"))
    err_n = len(res) - ok_n - skip_n
    print(f"Verified {ok_n}/{len(res)} replays ({cached_n} cached, {skip_n} skipped, {err_n} errors) in {dt:.2f}s -> {CACHE_PATH}")
    for r in res:
        name = Path(r["file"]).name
        if not r.get("ok"):
            print(f"  [SKIP/ERR] {name}: {r.get('skipped') or r.get('error')}")
            continue
        tags = ",".join(r.get("tags") or []) or "-"
        extra = []
        if r.get("pss_box_star_frame"):
            extra.append(f"PSS:0x01@f{r['pss_box_star_frame']}")
        if r.get("pss_speed_star_frame"):
            extra.append(f"speedstar@f{r['pss_speed_star_frame']}(ignored)")
        if r.get("bowser2_frame"):
            extra.append(f"Bowser2@f{r['bowser2_frame']}")
        if r.get("grand_star_frame"):
            extra.append(f"GrandStar@f{r['grand_star_frame']}")
        if r.get("pin"):
            p = r["pin"]
            extra.append(f"PIN({p['fv_in']}->{p['fv_peak']}@{p['yaw']},{p['stay_frames']}f)")
        if r.get("a_mode"):
            extra.append(r["a_mode"])
        print(f"  [OK:{r['mode']:14s}] {name:58s} | tags=[{tags:32s}] | {' '.join(extra)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
