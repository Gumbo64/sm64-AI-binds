#!/usr/bin/env python3
"""
Unified Inverse-Motion & Forward-Search Telemetry Logger + Dashboard (`inverse_telemetry.py`).

Tracks structured, anti-mirage telemetry for BitFS 0xA and all SM64 ABC / inverse-motion work:
  1. End-to-end Seam Ledger (legality tier, exact numeric gap, required speed curve)
  2. Inverse-Motion Funnel Telemetry (T0 manifold -> non-overlap first-contact -> open-sky
     -> reachable geometry -> zero-poke forward match; forward vs inverse hit rates; mirage rate)
  3. Near-Miss Convergence Tracker (delta_pos, delta_vel, delta_yaw, delta_tilt per experiment)
  4. Frame-0 + Real-N64 `libmupen64plus` Parity Ledger (with 3-part object liveness assertions)
  5. Live Worker / Engine / GPU / RAM Telemetry (stall detection across `/tmp/bitfs_*` & processes)
  6. Closed-Path Obstruction Registry (prevents agents from re-testing mathematically dead paths)

Usage:
  python3 tools/inverse_telemetry.py log --kind inverse_funnel --seam S1 --engine claude_fable ...
  python3 tools/inverse_telemetry.py report [--out-md ...] [--out-json ...] [--json]
  python3 tools/inverse_telemetry.py backfill-bitfs
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VENTURI = Path(__file__).resolve().parents[1]
NOTES = VENTURI / "runs" / "ds_swarm" / "shared_notes"
DEFAULT_EVENTS = NOTES / "bitfs_telemetry_events.jsonl"
DEFAULT_JSON = NOTES / "bitfs_telemetry.json"
DEFAULT_MD = NOTES / "BITFS_TELEMETRY_DASHBOARD.md"
VIEWER_BASE = "http://localhost:5173/sm64-viewer/?m64=/oss/runs/ds_swarm/shared_notes"

VALID_KINDS = {
    "seam_status",
    "inverse_funnel",
    "near_miss",
    "parity_check",
    "obstruction",
    "speed_milestone",
}

LEGALITY_RANK = {
    "FRAME0+MUPEN_BITEXACT": 5,
    "FRAME0_WASM_VERIFIED": 4,
    "DIAG_HONEST_FIRST_CONTACT": 3,
    "DIAG_UNBROKEN_FROM_T0": 2,
    "DIAG_POKED_T0": 1,
    "CLOSED_OBSTRUCTION": 0,
}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def append_event(events_path: Path, event: dict[str, Any]) -> None:
    events_path.parent.mkdir(parents=True, exist_ok=True)
    event.setdefault("ts", utc_now())
    with events_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, sort_keys=True) + "\n")


def load_events(events_path: Path) -> list[dict[str, Any]]:
    if not events_path.exists():
        return []
    out: list[dict[str, Any]] = []
    for line in events_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def scrape_system_health() -> dict[str, Any]:
    health: dict[str, Any] = {"ts": utc_now()}
    try:
        mem = subprocess.check_output(["free", "-m"], text=True).splitlines()[1].split()
        health["ram_total_mib"] = int(mem[1])
        health["ram_used_mib"] = int(mem[2])
        health["ram_avail_mib"] = int(mem[6])
    except Exception:
        pass
    try:
        df = subprocess.check_output(["df", "-BG", "/"], text=True).splitlines()[1].split()
        health["disk_avail_gb"] = int(df[3].rstrip("G"))
    except Exception:
        pass
    try:
        smi = subprocess.check_output(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"],
            text=True,
        ).strip().split(",")
        health["gpu_util_pct"] = int(smi[0].strip())
        health["gpu_vram_used_mib"] = int(smi[1].strip())
        health["gpu_vram_total_mib"] = int(smi[2].strip())
    except Exception:
        pass
    return health


def scrape_active_workspaces() -> list[dict[str, Any]]:
    now = time.time()
    dirs = sorted(glob.glob("/tmp/bitfs_*"))
    rows: list[dict[str, Any]] = []
    for d in dirs:
        p = Path(d)
        if not p.is_dir():
            continue
        files = [f for f in p.iterdir() if f.is_file()]
        if not files:
            continue
        newest = max(files, key=lambda f: f.stat().st_mtime)
        age_s = int(now - newest.stat().st_mtime)
        total_mb = sum(f.stat().st_size for f in files) / (1024 * 1024)
        py_count = sum(1 for f in files if f.suffix == ".py")
        m64_files = [f.name for f in files if f.suffix == ".m64"]
        has_report = (p / "report.md").exists()
        status = "ACTIVE" if age_s < 300 else ("RECENT" if age_s < 1800 else "IDLE")
        rows.append({
            "dir": str(p),
            "name": p.name,
            "status": status,
            "age_s": age_s,
            "newest_file": newest.name,
            "py_scripts": py_count,
            "m64_files": m64_files,
            "has_report": has_report,
            "size_mb": round(total_mb, 1),
        })
    rows.sort(key=lambda r: r["age_s"])
    return rows


def scrape_live_processes() -> list[dict[str, Any]]:
    try:
        out = subprocess.check_output(
            ["ps", "-eo", "pid,pcpu,pmem,etime,cmd"], text=True
        ).splitlines()
    except Exception:
        return []
    procs = []
    for ln in out[1:]:
        if any(k in ln for k in ("bitfs_", "claude -p", "codex exec", "venturi_gpu_sidecar")):
            if "grep" in ln or "inverse_telemetry.py" in ln:
                continue
            parts = ln.strip().split(None, 4)
            if len(parts) == 5:
                procs.append({
                    "pid": int(parts[0]),
                    "pcpu": float(parts[1]),
                    "pmem": float(parts[2]),
                    "etime": parts[3],
                    "cmd": parts[4][:140],
                })
    return procs


def aggregate(events: list[dict[str, Any]]) -> dict[str, Any]:
    seams: dict[str, dict[str, Any]] = {}
    funnels: list[dict[str, Any]] = []
    near_misses: list[dict[str, Any]] = []
    parity: list[dict[str, Any]] = []
    obstructions: list[dict[str, Any]] = []
    speed_curve: list[dict[str, Any]] = []

    for ev in events:
        k = ev.get("kind")
        if k == "seam_status":
            seams[ev["seam"]] = ev
        elif k == "inverse_funnel":
            funnels.append(ev)
        elif k == "near_miss":
            near_misses.append(ev)
        elif k == "parity_check":
            parity.append(ev)
        elif k == "obstruction":
            obstructions.append(ev)
        elif k == "speed_milestone":
            speed_curve.append(ev)

    # Compute forward vs inverse summary metrics
    inv_trials = sum(int(f.get("trials", 0)) for f in funnels if f.get("direction") == "inverse")
    inv_legal = sum(int(f.get("legal_preimages", 0)) for f in funnels if f.get("direction") == "inverse")
    fwd_trials = sum(int(f.get("trials", 0)) for f in funnels if f.get("direction") == "forward")
    fwd_legal = sum(int(f.get("legal_preimages", 0)) for f in funnels if f.get("direction") == "forward")
    mirage_caught = sum(
        max(0, int(f.get("raw_t0_wins", 0)) - int(f.get("legal_preimages", 0)))
        for f in funnels
        if f.get("raw_t0_wins") is not None and f.get("legal_preimages") is not None
    )

    return {
        "generated_at": utc_now(),
        "health": scrape_system_health(),
        "summary": {
            "total_events": len(events),
            "seams_tracked": len(seams),
            "inverse_trials": inv_trials,
            "inverse_legal_preimages": inv_legal,
            "forward_trials": fwd_trials,
            "forward_legal_preimages": fwd_legal,
            "mirages_filtered_out": mirage_caught,
            "parity_bitexact_count": sum(
                1 for p in parity if p.get("max_dpos") == 0.0 and p.get("max_dnorm") == 0.0
            ),
            "closed_obstructions": len(obstructions),
        },
        "seams": [seams[k] for k in sorted(seams.keys())],
        "speed_curve": speed_curve,
        "inverse_funnels": funnels,
        "near_misses": near_misses[-20:],
        "parity_checks": parity,
        "obstructions": obstructions,
        "workspaces": scrape_active_workspaces(),
        "live_processes": scrape_live_processes(),
    }


def render_markdown(data: dict[str, Any]) -> str:
    h = data["health"]
    s = data["summary"]
    lines: list[str] = [
        "# BitFS `0xA` & Inverse-Motion Telemetry Dashboard",
        "",
        f"> Generated: `{data['generated_at']}` | RAM avail: `{h.get('ram_avail_mib', '?')} MiB` | "
        f"Disk free: `{h.get('disk_avail_gb', '?')} GiB` | "
        f"RTX 4080: `{h.get('gpu_util_pct', '?')}%` (`{h.get('gpu_vram_used_mib', '?')}/{h.get('gpu_vram_total_mib', '?')} MiB`)",
        "",
        "## 1. Inverse vs Forward Summary",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Inverse-motion trials logged | `{s['inverse_trials']:,}` |",
        f"| Inverse legal non-overlapping preimages found | **`{s['inverse_legal_preimages']:,}`** |",
        f"| Blind forward trials logged | `{s['forward_trials']:,}` |",
        f"| Blind forward legal preimages found | `{s['forward_legal_preimages']:,}` |",
        f"| Interpenetration / illegal-state mirages filtered out | **`{s['mirages_filtered_out']:,}`** |",
        f"| Real N64 `libmupen64plus` bit-exact (`0.0`) replays | **`{s['parity_bitexact_count']}`** |",
        f"| Closed obstructions (do-not-repeat registry) | `{s['closed_obstructions']}` |",
        "",
        "## 2. End-to-End Seam Status (`f=0 → Bowser 2 Pipe L33A1`)",
        "",
        "| Seam | Stage | Legality Tier | Best Metric | Exact Gap to Closure | Owner / Engine |",
        "|---|---|---|---|---|---|",
    ]
    for sm in data["seams"]:
        lines.append(
            f"| `{sm['seam']}` | {sm.get('title','')} | **{sm.get('legality','')}** | "
            f"{sm.get('best_metric','')} | {sm.get('gap','')} | {sm.get('engine','')} |"
        )

    lines += [
        "",
        "## 3. Required Bully Speed Reduction Curve (Inverse Stage 3+4)",
        "",
        "| Milestone | Required `B_fv` (u/f) | Mario `fv` / PU | Key Mechanism | Engine |",
        "|---|---:|---|---|---|",
    ]
    for sc in data["speed_curve"]:
        lines.append(
            f"| {sc.get('label','')} | `{sc.get('required_b_fv', 0):,.1f}` | "
            f"{sc.get('pu_target','')} | {sc.get('mechanism','')} | {sc.get('engine','')} |"
        )

    lines += [
        "",
        "## 4. Inverse-Motion Funnel & Mirage-Filter Telemetry",
        "",
        "| Experiment | Dir | Seam | Trials | Raw `T0` Wins | Honest Non-Overlap (`d_prev>=110`) | Open-Sky + Reachable | Zero-Poke Fwd Match | Engine |",
        "|---|---|---|---:|---:|---:|---:|---:|---|",
    ]
    for f in data["inverse_funnels"]:
        lines.append(
            f"| {f.get('name','')} | `{f.get('direction','')}` | `{f.get('seam','')}` | "
            f"`{f.get('trials',0):,}` | `{f.get('raw_t0_wins',0)}` | `{f.get('honest_non_overlap',0)}` | "
            f"**`{f.get('legal_preimages',0)}`** | `{f.get('zero_poke_matched',0)}` | {f.get('engine','')} |"
        )

    lines += [
        "",
        "## 5. Near-Miss Convergence Tracker",
        "",
        "| Time | Seam | Experiment | Best Error / Gap | Details | Engine |",
        "|---|---|---|---|---|---|",
    ]
    for nm in data["near_misses"]:
        lines.append(
            f"| `{nm.get('ts','')}` | `{nm.get('seam','')}` | {nm.get('name','')} | "
            f"**{nm.get('gap','')}** | {nm.get('details','')} | {nm.get('engine','')} |"
        )

    lines += [
        "",
        "## 6. Real N64 `libmupen64plus` Parity & Verified Frame-0 Ledger",
        "",
        "| Replay | Frame | `A>=2960` | `B27` 3-Check | Mario `Δpos` / `Δfv` | P84 `Δnorm` | RNG Match | Viewer |",
        "|---|---:|---:|---|---|---|---|---|",
    ]
    for p in data["parity_checks"]:
        fn = Path(p.get("file", "")).name
        vurl = f"[view]({VIEWER_BASE}/{fn}&start={max(0, int(p.get('frame',0))-150)})"
        lines.append(
            f"| `{fn}` | `{p.get('frame','')}` | `{p.get('a_after_2960',0)}` | `{p.get('b27_3check','')}` | "
            f"`{p.get('max_dpos',0):.1e}` / `{p.get('dfv',0):.1e}` | `{p.get('max_dnorm',0):.1e}` | "
            f"`{p.get('rng_hex','')}` ({p.get('rng_eq','')}) | {vurl} |"
        )

    lines += [
        "",
        "## 7. Active & Recent `/tmp/bitfs_*` Workspaces",
        "",
        "| Workspace | Status | Last Update | Newest File | `.py` | Size (MB) | Report |",
        "|---|---|---:|---|---:|---:|---|",
    ]
    for w in data["workspaces"][:12]:
        lines.append(
            f"| `{w['name']}` | **{w['status']}** | `{w['age_s']}s` ago | `{w['newest_file']}` | "
            f"`{w['py_scripts']}` | `{w['size_mb']}` | `{'YES' if w['has_report'] else 'no'}` |"
        )

    lines += [
        "",
        "## 8. Closed Obstructions (Anti-Repeat Registry)",
        "",
        "| ID | Seam | Mechanism | Trials / Scope | Exact Engine Obstruction |",
        "|---|---|---|---|---|",
    ]
    for ob in data["obstructions"]:
        lines.append(
            f"| `{ob.get('id','')}` | `{ob.get('seam','')}` | {ob.get('name','')} | "
            f"{ob.get('scope','')} | {ob.get('reason','')} |"
        )
    lines.append("")
    return "\n".join(lines)


def backfill_bitfs(events_path: Path) -> None:
    if events_path.exists():
        events_path.unlink()

    seed_events: list[dict[str, Any]] = [
        # --- SEAM STATUS ---
        {
            "kind": "seam_status", "seam": "S0", "title": "Entry -> OOB Battery & Dry Extract",
            "legality": "FRAME0+MUPEN_BITEXACT",
            "best_metric": "86.51 u/f OOB (25 hits) / 70.85 u/f dry extract, A=0, HP=0x280",
            "gap": "0 (CLOSED & N64 bit-exact)", "engine": "Neon + Mupen64Plus",
        },
        {
            "kind": "seam_status", "seam": "S1", "title": "Ignition (0 -> 100+ u/f ACT_IDLE)",
            "legality": "DIAG_HONEST_FIRST_CONTACT",
            "best_metric": "Hover-Bully V=6,450 u/f (d_prev=6,456u >> 110u) -> 10 live ACT_IDLE -191.99 u/f wins",
            "gap": "Zero-poke Mario walk-off match (Claude #8 s5 running) + sub-lava y=-3161 -> y=-2953 hover step-up proof",
            "engine": "Claude Fable #7/#8 + Codex Astra #3",
        },
        {
            "kind": "seam_status", "seam": "S2", "title": "Superhighway (145 -> 126.6k/189.8k u/f)",
            "legality": "DIAG_UNBROKEN_FROM_T0",
            "best_metric": "145->8.7k Mario-Hold + 2.98x Slab-Embed (2-cycle chain 13k->38.7k->116k across 65,536)",
            "gap": "Chain ~6 consecutive cycles Frame-0 once S1 closes (target cut 60% from 317k -> 126.6k/189.8k)",
            "engine": "Claude Fable #1/#4 + Neon #1",
        },
        {
            "kind": "seam_status", "seam": "S3", "title": "Real Bully T0 -> Bridge 2 Entry",
            "legality": "DIAG_UNBROKEN_FROM_T0",
            "best_metric": "Real B27 T0 (126.5k) -> T5 CROUCH_SLIDE -> T7 SKS within 13-30u of P84; Bridge 2 (189.8k) -> L33A1 verified",
            "gap": "Final 1-action T1 ACT_IDLE -> T7 P84 snap (Neon #9 active)",
            "engine": "Neon #5 + Neon #9",
        },
        {
            "kind": "seam_status", "seam": "S4", "title": "PU(0,+20/+24/+32) -> -1279 Deck -> L33A1",
            "legality": "DIAG_UNBROKEN_FROM_T0",
            "best_metric": "T2506 Bowser 2 Pipe L33A1, min_HP=0x180, A=0 (36/36 PU+20 speeds + Bridge 1 & Bridge 2 PASS)",
            "gap": "0 (SOLVED end-to-end; needs final Frame-0 stitch + Mupen64Plus parity)",
            "engine": "Codex Astra #1 + Neon #2/#5",
        },
        # --- SPEED CURVE ---
        {"kind": "speed_milestone", "label": "Initial PU(0,+24)", "required_b_fv": 380647.0, "pu_target": "PU(0,+24) M=-1.57M", "mechanism": "Single-hop P84 rotational lift (injected plat/latch)", "engine": "Claude #1 + Codex"},
        {"kind": "speed_milestone", "label": "Optimal PU(0,+20)", "required_b_fv": 317207.7, "pu_target": "PU(0,+20) M=-1.31M", "mechanism": "Lowest 100%-top-face single-hop lift (36/36 PASS -> L33A1)", "engine": "Codex Astra + Neon #2"},
        {"kind": "speed_milestone", "label": "PU(0,-16) Reverse", "required_b_fv": 253767.5, "pu_target": "PU(0,-16) M=+1.05M", "mechanism": "Reverse tilt PU lift (6/6 PASS -> L33A1)", "engine": "Neon #2"},
        {"kind": "speed_milestone", "label": "Bridge 2 (10k + C-Right)", "required_b_fv": 189800.0, "pu_target": "SLIDE_KICK +784k -> PU+24/+32", "mechanism": "K=3 10k-glitch + cameraYaw C-right vernier -> L33A1 (0 injected plat/latch/FF)", "engine": "Neon #5"},
        {"kind": "speed_milestone", "label": "126k Seam-3 Push (WIP)", "required_b_fv": 126530.0, "pu_target": "T5 CROUCH -> T7 SKS -> P84", "mechanism": "Real B27 T0 -> Y=-2917/-2866 non-slip hop -> 10k-glitch (13-30u from P84)", "engine": "Neon #9"},
        # --- INVERSE FUNNELS ---
        {
            "kind": "inverse_funnel", "name": "GPU Sub-1M & ACT_WALKING Deck Sweep", "direction": "inverse", "seam": "S4",
            "trials": 583563, "raw_t0_wins": 0, "honest_non_overlap": 0, "legal_preimages": 0, "zero_poke_matched": 0,
            "engine": "Neon #2 (RTX 4080)",
        },
        {
            "kind": "inverse_funnel", "name": "Blind Legal Sampler c1.py (5 timelines)", "direction": "forward", "seam": "S1",
            "trials": 200000, "raw_t0_wins": 0, "honest_non_overlap": 0, "legal_preimages": 0, "zero_poke_matched": 0,
            "engine": "Claude Fable #7",
        },
        {
            "kind": "inverse_funnel", "name": "Honest First-Contact Shell (Pyr1+T85 Slow)", "direction": "forward", "seam": "S1",
            "trials": 105756, "raw_t0_wins": 0, "honest_non_overlap": 0, "legal_preimages": 0, "zero_poke_matched": 0,
            "engine": "Neon #12 + Claude #6",
        },
        {
            "kind": "inverse_funnel", "name": "Inverse Ray-Slide + 1f Back-Step Manifold (d1/d2/e1)", "direction": "inverse", "seam": "S1",
            "trials": 24000, "raw_t0_wins": 208, "honest_non_overlap": 32, "legal_preimages": 32, "zero_poke_matched": 0,
            "engine": "Claude Fable #7",
        },
        {
            "kind": "inverse_funnel", "name": "Inverse Hover-Bully Back-Step (V=6,450, d_prev=6,456u)", "direction": "inverse", "seam": "S1",
            "trials": 87, "raw_t0_wins": 29, "honest_non_overlap": 10, "legal_preimages": 10, "zero_poke_matched": 0,
            "engine": "Coordinator + Claude #8",
        },
        {
            "kind": "inverse_funnel", "name": "Pre-Pole Exposed Steep Ceiling Sliver Census (All Objects)", "direction": "inverse", "seam": "S1",
            "trials": 606707991, "raw_t0_wins": 100292301, "honest_non_overlap": 0, "legal_preimages": 0, "zero_poke_matched": 0,
            "engine": "Claude Fable #7 (RTX 4080)",
        },
        {
            "kind": "inverse_funnel", "name": "Track-85 Dipped-Roof apply_platform_displacement", "direction": "inverse", "seam": "S1",
            "trials": 924, "raw_t0_wins": 856, "honest_non_overlap": 856, "legal_preimages": 0, "zero_poke_matched": 0,
            "engine": "Claude Fable #7 + Neon #12",
        },
        # --- NEAR MISSES ---
        {"kind": "near_miss", "seam": "S1", "name": "Codex #1 Crossing (-ux=0.3775, ACT_DIVE)", "gap": "+0.0975 tilt margin", "details": "f=6802 M=(-1788,-2890,-363) fv=40.8; 650f idle wait let B27 die at f=6700", "engine": "Codex Astra #1"},
        {"kind": "near_miss", "seam": "S1", "name": "Codex #3 Walk-Off -> Hover-Bully Box", "gap": "0.0u to coarse box; ~15u N / 3deg E of exact win", "details": "f=6817 ACT_FREEFALL (-1782.8,-2939.8,-342.3) fv=17.3 vy=-12 yaw=+54.7 n=(-0.332,+0.171)", "engine": "Codex Astra #3"},
        {"kind": "near_miss", "seam": "S3", "name": "Neon #9 Real B27 (126.5k) -> P84 Snap", "gap": "13-30u vertical/horiz gap", "details": "T0 real B27 -> T5 CROUCH_SLIDE -> T7 (-2276,-2907,-786) fl8=-2938", "engine": "Neon #9"},
        # --- PARITY CHECKS ---
        {
            "kind": "parity_check", "file": str(NOTES / "v30_bitfs_0xa_dry_extract_jp.m64"), "frame": 9225,
            "a_after_2960": 0, "b27_3check": "PASS (0x0101, 0x007f8110, act=2)",
            "max_dpos": 0.0, "dfv": 0.0, "max_dnorm": 0.0, "rng_hex": "0x9b99", "rng_eq": True,
        },
        {
            "kind": "parity_check", "file": str(NOTES / "v30_bitfs_0xa_oob_battery_86fv_25hits_ns_jp.m64"), "frame": 9534,
            "a_after_2960": 0, "b27_3check": "PASS (0x0101, 0x007f8110, act=2, 86.51u/f)",
            "max_dpos": 0.0, "dfv": 0.0, "max_dnorm": 0.0, "rng_hex": "0xe87d", "rng_eq": True,
        },
        {
            "kind": "parity_check", "file": str(NOTES / "v27_bitfs_0xa_steep_west_rim_jp.m64"), "frame": 6061,
            "a_after_2960": 0, "b27_3check": "PASS (0x0101, 0x007f8110, act=3)",
            "max_dpos": 0.0, "dfv": 0.0, "max_dnorm": 0.0, "rng_hex": "0xade8", "rng_eq": True,
        },
        {
            "kind": "parity_check", "file": str(NOTES / "v31_bitfs_0xa_codex_track85_crossing_jp.m64"), "frame": 6802,
            "a_after_2960": 0, "b27_3check": "FAIL (died f=6700 during 650f idle wait)",
            "max_dpos": 0.0, "dfv": 0.0, "max_dnorm": 0.0, "rng_hex": "0xd1d3", "rng_eq": True,
        },
        # --- CLOSED OBSTRUCTIONS ---
        {"kind": "obstruction", "id": "OBS-01", "seam": "S1", "name": "1D Pyr1 Waterline Tilt Cap", "scope": "Closed-form + GPU", "reason": "1D max sin(theta)=0.5461 < 0.559; 2D V-shape reaches 0.5805 live / 0.6510 dry GPU bound."},
        {"kind": "obstruction", "id": "OBS-02", "seam": "S1", "name": "Pre-Pole Exposed Steep Ceiling Slivers", "scope": "606M cells across all 7 dynamic objects", "reason": "0 exposed steep squish cells; shared s16 vertex arrays have closed floor/ceil edge tests."},
        {"kind": "obstruction", "id": "OBS-03", "seam": "S1", "name": "Track-85 Dipped-Roof Displacement Squish", "scope": "924 live trials + r<=0.655 scan", "reason": "Roof peaks at -3053 (82u below -2971=lava+100) for r<=0.585 -> fv=0 always; r>=0.693 unreachable dry."},
        {"kind": "obstruction", "id": "OBS-04", "seam": "S1", "name": "Slow 1-Bully (bvy<=-20) Pyr1+T85 Grand Unify", "scope": "4-inequality proof + 105,756 first-contact trials", "reason": "Falling off -2886 roof gives bvy<=-20 -> needs mvy>=0 in open sky; 0xA has no open-sky vel[1]>=0 launch."},
        {"kind": "obstruction", "id": "OBS-05", "seam": "S1", "name": "Non-Squish Cancel / Pole-67 Bypass", "scope": "Full SM64 C source + static geometry", "reason": "All 4 bully KB actions set ACT_FLAG_INVULNERABLE; Pole 67 top (-1323) has 0 non-A exits to -1279."},
        {"kind": "obstruction", "id": "OBS-06", "seam": "S4", "name": "Sub-1M Single-Rotation PU / Pure ACT_WALKING", "scope": "583k GPU normal x dir sweeps", "reason": "0 non-burning hits for PU(+-4..+-12); 0 pure ACT_WALKING deck hits up to 6.29M."},
    ]

    for ev in seed_events:
        append_event(events_path, ev)


def cmd_log(args: argparse.Namespace) -> None:
    if args.kind not in VALID_KINDS:
        sys.exit(f"Invalid --kind {args.kind!r}; expected one of {sorted(VALID_KINDS)}")
    ev: dict[str, Any] = {"kind": args.kind}
    if args.seam:
        ev["seam"] = args.seam
    if args.engine:
        ev["engine"] = args.engine
    if args.name:
        ev["name"] = args.name
    if args.data:
        ev.update(json.loads(args.data))
    append_event(Path(args.events), ev)
    print(f"Logged {args.kind} event -> {args.events}")


def cmd_report(args: argparse.Namespace) -> None:
    events = load_events(Path(args.events))
    data = aggregate(events)
    out_json = Path(args.out_json)
    out_md = Path(args.out_md)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(data, indent=2), encoding="utf-8")
    md = render_markdown(data)
    out_md.write_text(md, encoding="utf-8")
    if args.json:
        print(json.dumps(data, indent=2))
    else:
        print(md)


def main() -> None:
    p = argparse.ArgumentParser(description="Unified Inverse-Motion & BitFS Telemetry")
    p.add_argument("--events", default=str(DEFAULT_EVENTS))
    sub = p.add_subparsers(dest="cmd", required=True)

    pl = sub.add_parser("log", help="Append a structured JSONL telemetry event")
    pl.add_argument("--kind", required=True, choices=sorted(VALID_KINDS))
    pl.add_argument("--seam", default="")
    pl.add_argument("--engine", default="")
    pl.add_argument("--name", default="")
    pl.add_argument("--data", default="{}", help="JSON object of additional telemetry fields")
    pl.set_defaults(func=cmd_log)

    pr = sub.add_parser("report", help="Generate live JSON + Markdown telemetry dashboard")
    pr.add_argument("--out-json", default=str(DEFAULT_JSON))
    pr.add_argument("--out-md", default=str(DEFAULT_MD))
    pr.add_argument("--json", action="store_true")
    pr.set_defaults(func=cmd_report)

    pb = sub.add_parser("backfill-bitfs", help="Seed JSONL ledger with verified BitFS 0xA telemetry")
    pb.set_defaults(func=lambda a: (backfill_bitfs(Path(a.events)), print(f"Backfilled -> {a.events}")))

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
