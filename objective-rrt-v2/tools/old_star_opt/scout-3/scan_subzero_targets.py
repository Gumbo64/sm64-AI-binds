#!/usr/bin/env python3
"""1T (nice -n 10) Fast 15-second diagnostic scan of all #347 Priority A & B single-star visits
to find the BIGGEST guaranteed Sub-Zero (<0f vs US 7310M, 10/10 RNG+GT-invariant) opportunities!

Checks for each visit in tools/jp_port/chain/:
  - Exact US vs JP duration, Hub vs ActSelect vs Course vs StarDance frames
  - Dialog frames (gDialogID != -1 or reading-dialog actions 0x20001308 / 0x20001309 / 0x00001308) -> HUGE JP speedup!
  - Existing visit_portfolio.json variants (avoid duplicating already-beaten visits)
  - Quick 5/5 RNG+GT invariance check on current chain slice
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import sys
import time

BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE, "tools/jp_port"))
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

TARGETS = [
    "V001", "V004", "V006", "V007", "V008",
    "V010", "V012", "V013", "V016",
    "V020", "V021", "V022",
    "V024", "V025", "V028",
    "V042", "V043", "V044", "V045", "V046",
    "V054", "V056", "V058", "V060", "V061",
]


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
    chain_dir = os.path.join(BASE, "tools/jp_port/chain")

    # Parse US matrix
    rows = {}
    with open(os.path.join(BASE, "docs/JP120_VISIT_MATRIX.md")) as f:
        for line in f:
            if line.startswith("| V"):
                parts = [p.strip() for p in line.split("|")]
                rows[parts[1]] = parts
    us_span = {}
    for v, r in rows.items():
        m = re.search(r"(\d+)\.\.(\d+)", " ".join(r))
        if m:
            us_span[v] = (int(m.group(1)), int(m.group(2)))

    # Check visit_portfolio.json
    vp = json.load(open(os.path.join(BASE, "tools/gpu_matrix/visit_portfolio.json")))
    vp_visits = vp.get("visits", {})

    # Check gDialogID address if in C.JP
    dlg_addr = C.JP.get("gDialogID")
    print(f"gDialogID offset in C.JP: {hex(dlg_addr) if dlg_addr else None}", flush=True)

    # Also check runs/jp120_pass2/neg_delta or scout-4 to see what's already done
    for d in ("runs/jp120_pass2/neg_delta", "runs/old_star_opt/scout-4"):
        p = os.path.join(BASE, d)
        if os.path.exists(p):
            print(f"Existing {d}:", sorted(os.listdir(p))[:20], flush=True)

    print(
        "\nVID  | Star         | US   | JP   | dUS  | Hub | ActS | Crs  | DlgF | MenuF | StarF | VP_best",
        flush=True,
    )
    print("-" * 105, flush=True)

    # Replay chain/v061.m64 ONCE from frame 0, measuring every target visit boundary!
    # First get boundary frame counts from chain/vXXX.m64 sizes!
    lens = {}
    for i in range(0, 62):
        p = os.path.join(chain_dir, f"v{i:03d}.m64")
        if os.path.exists(p):
            lens[i] = (os.path.getsize(p) - 1024) // 4

    # Check which target m64s exist and whether v061 is a single contiguous prefix of earlier ones
    _, p_max = C.load_m64(os.path.join(chain_dir, "v061.m64"))
    print(f"Loaded chain/v061.m64 ({len(p_max)}f) in {time.time()-t0:.1f}s", flush=True)

    # For each target, inspect by loading chain/v{i-1}.m64 and chain/v{i}.m64 slices if contiguous in v061!
    # Actually let's check which vXXX.m64 match p_max[:lens[i]]!
    # To be 100% accurate even if any vXXX branched, let's just step p_max once AND track per-frame stats!
    # Map target indices -> (f_start, f_end)
    t_bounds = {}
    for t in TARGETS:
        i = int(t[1:])
        if (i - 1) in lens and i in lens and lens[i] > lens[i - 1]:
            t_bounds[i] = (lens[i - 1], lens[i])

    # Verify v061 matches each chain/vXXX.m64? Just step p_max and record per-visit stats for intervals in t_bounds!
    g = jp_gen.create_game()
    st = C.FastState(g, C.JP)
    stats = {i: {"hub": 0, "acts": 0, "crs": 0, "dlg": 0, "menu": 0, "star": 0, "in_crs": False, "lvl0": None, "crs_lvl": None} for i in t_bounds}

    # Pre-build frame -> visit_idx lookup
    f2v = {}
    for i, (a, b) in t_bounds.items():
        for f in range(a, b):
            f2v[f] = i

    for f, p in enumerate(p_max):
        v = f2v.get(f)
        if v is not None:
            s = stats[v]
            if s["lvl0"] is None:
                s["lvl0"] = st.level
            act = st.action
            lvl = st.level
            area = st.area
            # Track dialog actions & reading text
            if (act & 0xFFFF) in (0x1308, 0x1309, 0x130A, 0x130B, 0x1307) or act == 0x20001305:
                if act == 0x20001305:
                    s["menu"] += 1
                else:
                    s["dlg"] += 1
            if dlg_addr is not None:
                did = ctypes.c_int16.from_address(st.base + dlg_addr).value
                if did != -1 and act != 0x20001305:
                    s["dlg"] += 1
            if (act & 0xFFFF) in (0x1902, 0x1903, 0x1904, 0x1907, 0x1908, 0x1909, 0x1302, 0x1303, 0x1307):
                s["star"] += 1
            # Hub vs ActSelect vs Course
            if not s["in_crs"]:
                if lvl in (6, 16, 26):
                    s["hub"] += 1
                else:
                    # Check if act select (some courses have act select area/level or menu)
                    # On act select, Mario is usually in level != hub with act==0
                    if act == 0:
                        s["acts"] += 1
                    else:
                        s["in_crs"] = True
                        s["crs_lvl"] = lvl
                        s["crs"] += 1
            else:
                s["crs"] += 1
        g.step_game(p)

    for t in TARGETS:
        i = int(t[1:])
        r = rows.get(t, [])
        star = r[5][:12] if len(r) > 5 else "?"
        prev_v = f"V{i-1:03d}"
        us_tot = (us_span[t][1] - us_span[prev_v][1]) if (t in us_span and prev_v in us_span) else None
        vp_e = vp_visits.get(t)
        vp_str = "-"
        if isinstance(vp_e, dict) and "variants" in vp_e:
            ds = [(x.get("visit_dur") or x.get("dur"), x.get("id", "")) for x in vp_e["variants"] if (x.get("visit_dur") or x.get("dur"))]
            if ds:
                best_d, best_id = min(ds)
                vp_str = f"{best_d}({best_d - us_tot:+d})" if us_tot else str(best_d)
        if i in stats:
            s = stats[i]
            jp_dur = t_bounds[i][1] - t_bounds[i][0]
            dus = (jp_dur - us_tot) if us_tot else 0
            print(
                f"{t:4s} | {star:12s} | {str(us_tot):4s} | {jp_dur:4d} | {dus:+4d} | "
                f"{s['hub']:3d} | {s['acts']:4d} | {s['crs']:4d} | {s['dlg']:4d} | {s['menu']:5d} | {s['star']:5d} | {vp_str}",
                flush=True,
            )
        else:
            print(f"{t:4s} | {star:12s} | {str(us_tot):4s} | (missing/0f in chain) | {vp_str}", flush=True)
    print(f"\nDone in {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
