#!/usr/bin/env python3
"""Build a complete (gGlobalTimer % 64, gRandomSeed16) transition & invariance cache
for EVERY course visit in a 120-star JP .m64 replay.

TEST-ONLY diagnostic RAM perturbations of gGlobalTimer / gRandomSeed16 at visit entry;
never ships RAM edits — outputs a pure analytical lookup table for phase-indexed tail
portfolios and RNG/GT-aware stitching.
"""
import argparse
import ctypes
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(BASE_DIR, "tools"))
import venturi_cli

HUB_LEVELS = {6, 16, 26}  # Castle inside, grounds, courtyard

# Build 65,536-entry SM64 RNG step index table (0x0000..0xFFFF -> cycle index)
def _build_rng_index():
    s = 0
    idx = {}
    for i in range(65536):
        if s in idx:
            break
        idx[s] = i
        if s == 0x560A:
            s = 0
        s0 = (s << 8) & 0xFFFF
        s0 ^= s
        s = ((s0 & 0xFF) << 8) | ((s0 & 0xFF00) >> 8)
        s0 = ((s0 & 0xFF) << 1) ^ s
        s1 = (s0 >> 1) ^ 0xFF80
        if (s0 & 1) == 0:
            s = 0 if s1 == 0xAA55 else (s1 ^ 0x1FF4)
        else:
            s = s1 ^ 0x8180
        s &= 0xFFFF
    return idx

RNG_IDX = _build_rng_index()
RNG_PERIOD = len(RNG_IDX)  # 65114

def rng_dist(a, b):
    ia, ib = RNG_IDX.get(a), RNG_IDX.get(b)
    if ia is None or ib is None:
        return None
    return (ib - ia) % RNG_PERIOD

def rng_signed_delta(ref_seed, test_seed):
    d = rng_dist(ref_seed, test_seed)
    if d is None:
        return None
    if d > RNG_PERIOD // 2:
        d -= RNG_PERIOD
    return d

def discover_visits(m64_path, rom="jp"):
    hdr, pads = venturi_cli.read_m64(m64_path)
    emu = venturi_cli.Emu(rom)
    visits = []
    in_course = False
    entry_f = None
    entry_lvl = None
    entry_stars = 0
    entry_masks = None
    entry_gt = 0
    entry_rng = 0
    last_hub_f = 0
    prev_lvl = emu.st.level

    for f, pad in enumerate(pads):
        if not in_course and emu.st.level in HUB_LEVELS:
            # Track the last hub frame right before warp/painting transition starts
            if emu.st.level != 0:
                last_hub_f = f
        emu.step(pad)
        lvl = emu.st.level
        if not in_course and prev_lvl in HUB_LEVELS and lvl not in HUB_LEVELS and lvl > 0:
            # Start visit 2 frames before level switch (inside hub warp/load) or at exact entry frame
            in_course = True
            entry_f = max(0, last_hub_f)
            entry_lvl = lvl
            entry_stars = emu.st.stars
            entry_masks = dict(emu.course_masks())
            entry_gt = emu.st.gt
            entry_rng = emu.st.rng
        elif in_course and (lvl in HUB_LEVELS or f == len(pads) - 1):
            exit_f = f + 1
            exit_stars = emu.st.stars
            exit_masks = dict(emu.course_masks())
            gained = []
            for cname, m in exit_masks.items():
                d = m & ~entry_masks.get(cname, 0)
                if d:
                    for bit in range(7):
                        if d & (1 << bit):
                            lbl = "100c" if (bit == 6 and cname not in ("CASTLE","BITDW","BITFS","BITS","PSS","COTMC","TOTWC","VCUTM","WMOTR","SA")) else f"S{bit+1}"
                            gained.append(f"{cname}:{lbl}")
            if gained or entry_lvl in (17, 21, 30, 33, 34):
                visits.append({
                    "idx": len(visits),
                    "level": entry_lvl,
                    "entry_f": entry_f,
                    "exit_f": exit_f,
                    "duration": exit_f - entry_f,
                    "stars_before": entry_stars,
                    "stars_after": exit_stars,
                    "gained": gained,
                    "ref_masks": exit_masks,
                    "ref_exit_gt": emu.st.gt,
                    "ref_exit_rng": emu.st.rng,
                    "ref_exit_level": lvl,
                })
            in_course = False
        prev_lvl = lvl
    return visits, len(pads)

# Worker globals for ProcessPoolExecutor
_G_PADS = None
_G_ROM = None

def _init_worker(m64_path, rom):
    global _G_PADS, _G_ROM
    _, _G_PADS = venturi_cli.read_m64(m64_path)
    _G_ROM = rom

def _probe_visit_batch(visit_list):
    emu = venturi_cli.Emu(_G_ROM)
    pads = _G_PADS
    cur_f = 0
    results = []
    # 31 deterministic diverse RNG seeds spread across the 65,114 cycle
    rng_samples_base = [((i * 2111 + 0x1337) & 0xFFFF) for i in range(31)]

    for v in visit_list:
        ef = v["entry_f"]
        xf = v["exit_f"]
        if ef < cur_f:
            emu = venturi_cli.Emu(_G_ROM)
            cur_f = 0
        for f in range(cur_f, ef):
            emu.step(pads[f])
        cur_f = ef
        snap = emu.snapshot()
        gt0 = emu.st.gt
        rng0 = emu.st.rng
        ref_masks = v["ref_masks"]
        ref_stars = v["stars_after"]
        ref_exit_rng = v["ref_exit_rng"]
        ref_exit_lvl = v["ref_exit_level"]

        def run_one(dgt=0, seed=None):
            emu.restore(snap)
            if dgt:
                ctypes.c_uint32.from_address(emu.b + emu.A["gGlobalTimer"]).value = (gt0 + dgt) & 0xFFFFFFFF
            if seed is not None:
                ctypes.c_uint16.from_address(emu.b + emu.A["gRandomSeed16"]).value = seed & 0xFFFF
            for f in range(ef, xf):
                emu.step(pads[f])
            st = emu.st
            ok = (st.stars == ref_stars and dict(emu.course_masks()) == ref_masks and st.level == ref_exit_lvl)
            return ok, st.stars, st.gt, st.rng, st.level

        # 1. Sweep ALL 64 gt % 64 shifts at canonical entry RNG
        gt_pass_mask = 0
        gt_same_rng_mask = 0
        gt_phases = {}
        for dgt in range(64):
            ok, stars, egt, erng, elvl = run_one(dgt=dgt, seed=None)
            if ok:
                gt_pass_mask |= (1 << dgt)
                if erng == ref_exit_rng:
                    gt_same_rng_mask |= (1 << dgt)
            gt_phases[str(dgt)] = {
                "ok": ok,
                "stars": stars,
                "exit_gt_mod64": egt % 64,
                "exit_rng": f"0x{erng:04x}",
                "rng_delta": rng_signed_delta(ref_exit_rng, erng) if ok else None,
            }

        gt_pass_count = bin(gt_pass_mask).count("1")
        gt_same_rng_count = bin(gt_same_rng_mask).count("1")

        # Determine exact minimal period of survival & same-RNG masks
        def find_period(mask):
            for p in (1, 2, 4, 8, 16, 32, 64):
                ok_p = True
                for i in range(64):
                    if ((mask >> i) & 1) != ((mask >> (i % p)) & 1):
                        ok_p = False
                        break
                if ok_p:
                    return p
            return 64

        gt_pass_period = find_period(gt_pass_mask)
        gt_same_rng_period = find_period(gt_same_rng_mask)

        # 2. Sweep 32 RNG seeds at dgt=0 (canonical + 31 spread)
        rng_pass = 0
        burns = set()
        for s in [rng0] + rng_samples_base:
            ok, stars, egt, erng, elvl = run_one(dgt=0, seed=s)
            if ok:
                rng_pass += 1
                b = rng_dist(s, erng)
                if b is not None:
                    burns.add(b)
        rng_burn_commutative = (len(burns) == 1)

        # 3. For GT-sensitive visits (gt_pass < 64 or gt_same_rng < 64), ALSO sweep 16 RNGs at key shifted phases
        shifted_rng = {}
        if gt_pass_count < 64 or gt_same_rng_count < 64:
            key_shifts = [4, 8, 16, 32, 48, 60]  # +4 == -60 mod 64, +32 == -32 mod 64, etc.
            for dgt in key_shifts:
                rp = 0
                s_burns = set()
                for s in [rng0] + rng_samples_base[:15]:
                    ok, _, _, erng, _ = run_one(dgt=dgt, seed=s)
                    if ok:
                        rp += 1
                        b = rng_dist(s, erng)
                        if b is not None:
                            s_burns.add(b)
                shifted_rng[str(dgt)] = {
                    "rng_pass": rp,
                    "rng_trials": 16,
                    "distinct_burns": len(s_burns),
                    "sample_burn": next(iter(s_burns)) if len(s_burns) == 1 else None,
                }

        # Restore emulator to canonical state before moving on
        emu.restore(snap)
        results.append({
            "idx": v["idx"],
            "name": "+".join(v["gained"]) if v["gained"] else f"L{v['level']}",
            "level": v["level"],
            "entry_f": ef,
            "exit_f": xf,
            "duration": v["duration"],
            "stars_range": [v["stars_before"], v["stars_after"]],
            "entry_gt_mod64": gt0 % 64,
            "entry_rng": f"0x{rng0:04x}",
            "ref_exit_gt_mod64": v["ref_exit_gt"] % 64,
            "ref_exit_rng": f"0x{ref_exit_rng:04x}",
            "ref_rng_burn": rng_dist(rng0, ref_exit_rng),
            "gt_pass_count": gt_pass_count,
            "gt_pass_period": gt_pass_period,
            "gt_pass_mask_hex": f"0x{gt_pass_mask:016x}",
            "gt_same_rng_count": gt_same_rng_count,
            "gt_same_rng_period": gt_same_rng_period,
            "gt_same_rng_mask_hex": f"0x{gt_same_rng_mask:016x}",
            "rng_pass_32": rng_pass,
            "rng_distinct_burns": len(burns),
            "rng_burn_commutative": rng_burn_commutative,
            "shifted_rng": shifted_rng,
            "gt_phases": gt_phases if (gt_pass_count < 64 or gt_same_rng_count < 64) else "ALL_64_PASS_SAME_RNG",
        })
    return results

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--m64", default="runs/ds_swarm/master_live_120star_jp.m64")
    ap.add_argument("--rom", default="jp")
    ap.add_argument("--out-dir", default="runs/ds_swarm/shared_notes/phase_tails")
    ap.add_argument("--workers", type=int, default=8)
    args = ap.parse_args()

    t0 = time.time()
    visits, n_inputs = discover_visits(args.m64, args.rom)
    print(f"Discovered {len(visits)} visits in {args.m64} ({n_inputs} inputs) in {time.time()-t0:.1f}s", flush=True)

    # Split visits into contiguous chunks across workers (so each worker replays forward cleanly)
    n_w = min(args.workers, max(1, len(visits)))
    chunks = [[] for _ in range(n_w)]
    for i, v in enumerate(visits):
        chunks[i * n_w // len(visits)].append(v)

    t1 = time.time()
    all_res = []
    with ProcessPoolExecutor(max_workers=n_w, initializer=_init_worker, initargs=(args.m64, args.rom)) as ex:
        for chunk_res in ex.map(_probe_visit_batch, chunks):
            all_res.extend(chunk_res)
    all_res.sort(key=lambda r: r["idx"])
    elapsed = time.time() - t1

    os.makedirs(args.out_dir, exist_ok=True)
    json_path = os.path.join(args.out_dir, "full_120star_phase_rng_cache.json")
    payload = {
        "source_m64": args.m64,
        "rom": args.rom,
        "inputs": n_inputs,
        "num_visits": len(all_res),
        "elapsed_s": round(elapsed, 2),
        "note": "Diagnostic (gt % 64, gRandomSeed16) transition & invariance cache; zero RAM edits shipped.",
        "visits": all_res,
    }
    with open(json_path, "w") as f:
        json.dump(payload, f, indent=2)

    # Write crisp Markdown summary README.md
    md_path = os.path.join(args.out_dir, "README.md")
    gt_locked = [r for r in all_res if r["gt_pass_count"] < 64]
    gt_rng_coupled = [r for r in all_res if r["gt_pass_count"] == 64 and r["gt_same_rng_count"] < 64]
    rng_pinned = [r for r in all_res if r["rng_pass_32"] < 32]
    free_visits = [r for r in all_res if r["gt_pass_count"] == 64 and r["gt_same_rng_count"] == 64 and r["rng_pass_32"] == 32]

    lines = [
        "# Full 120★ `(gGlobalTimer % 64, gRandomSeed16)` Phase & RNG Cache",
        "",
        f"- **Source:** `{args.m64}` (`{n_inputs}` inputs, `{len(all_res)}` visits, computed in `{elapsed:.1f}s`)",
        f"- **JSON Cache:** `full_120star_phase_rng_cache.json`",
        f"- **Classification:**",
        f"  - **GT-Locked (`gt_pass < 64`):** `{len(gt_locked)}` visits",
        f"  - **GT-Safe but GT→RNG Coupled (`gt_pass == 64, same_rng < 64`):** `{len(gt_rng_coupled)}` visits",
        f"  - **RNG-Pinned (`rng_pass < 32/32`):** `{len(rng_pinned)}` visits",
        f"  - **100% Phase-Free & RNG-Invariant:** `{len(free_visits)}` visits",
        "",
        "## 1. All GT-Sensitive Visits (`gt_pass < 64` OR `gt_same_rng < 64`)",
        "",
        "| # | Visit | Frames | Entry `gt%64` | `gt` Pass | Pass Period | Same-RNG | RNG Period | RNG Inv (`/32`) | Commut. | `-60` (`+4`) RNG | `-32` (`+32`) RNG |",
        "|---:|---|---|---:|---:|---:|---:|---:|---:|---|---|---|",
    ]
    for r in all_res:
        if r["gt_pass_count"] < 64 or r["gt_same_rng_count"] < 64:
            s4 = r["shifted_rng"].get("4", {})
            s32 = r["shifted_rng"].get("32", {})
            c4 = f"{s4.get('rng_pass','-')}/{s4.get('rng_trials','-')}" if s4 else "-"
            c32 = f"{s32.get('rng_pass','-')}/{s32.get('rng_trials','-')}" if s32 else "-"
            lines.append(
                f"| {r['idx']} | `{r['name']}` | `{r['entry_f']}..{r['exit_f']}` | {r['entry_gt_mod64']} | "
                f"**{r['gt_pass_count']}/64** | mod {r['gt_pass_period']} | {r['gt_same_rng_count']}/64 | "
                f"mod {r['gt_same_rng_period']} | {r['rng_pass_32']}/32 | {'YES' if r['rng_burn_commutative'] else 'no'} | {c4} | {c32} |"
            )

    lines += [
        "",
        "## 2. All RNG-Pinned Visits (`rng_pass < 32/32`)",
        "",
        "| # | Visit | Frames | Entry RNG | Exit RNG | Burn | RNG Pass (`/32`) | Commut. | GT Pass (`/64`) |",
        "|---:|---|---|---|---:|---:|---:|---|---:|",
    ]
    for r in rng_pinned:
        lines.append(
            f"| {r['idx']} | `{r['name']}` | `{r['entry_f']}..{r['exit_f']}` | `{r['entry_rng']}` | `{r['ref_exit_rng']}` | "
            f"{r['ref_rng_burn']} | **{r['rng_pass_32']}/32** | {'YES' if r['rng_burn_commutative'] else 'no'} | {r['gt_pass_count']}/64 |"
        )

    with open(md_path, "w") as f:
        f.write("\n".join(lines) + "\n")

    print(f"DONE in {elapsed:.1f}s -> {json_path} & {md_path}")
    print(f"Summary: GT-locked={len(gt_locked)}, GT->RNG coupled={len(gt_rng_coupled)}, RNG-pinned={len(rng_pinned)}, 100%-free={len(free_visits)}")
    print("\n".join(lines[11:]))

if __name__ == "__main__":
    main()
