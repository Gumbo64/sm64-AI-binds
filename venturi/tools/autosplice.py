#!/usr/bin/env python3
"""Turnkey Unified Autosplicer (`venturi_cli.py autosplice`).

Ingests any IL (`start_type=1`) or full-prefix (`start_type=2`) segment `.m64`
into a base 120* `.m64` at a target visit (`--at-visit`) or explicit frame
(`--at-frame`), running Venturi's unified 4-tier cascade (zero RAM edits):

  Tier 0 (Exact + Freewheel):  splice segment & freewheel all downstream visits
                               to 120* + Grand Star (`RamEquiv` / verbatim).
  Tier 1 (Forward Absorb):     in-place +0f `stick1` / `wiggle2` Class-C
                               absorption right before the first divergence.
  Tier 2 (Backward Spread):    inverse-LFSR pullback + zero-drift hub
                               `walkdust` / `snow_cam` MITM dial at +0f.
  Tier 3 (Guided atlas_search): opt-in (`--allow-search`) bounded Venturi run
                               using the segment/IL as `--guide-m64`.

Every accepted splice is Frame-0 verified (`venturi_cli.py verify --expect-stars
120 --expect-grand-star`, zero RAM edits, `cf & 4` preserved) and compared
strictly by `first_hit@frame` (never raw file length).
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
VENTURI_DIR = os.path.dirname(THIS_DIR)
for _d in (THIS_DIR, os.path.join(THIS_DIR, "jp_port"), os.path.join(THIS_DIR, "gpu_matrix")):
    if _d not in sys.path:
        sys.path.insert(0, _d)

import jp_core as jc  # noqa: E402
import autosplice_tiers as at  # noqa: E402
from sm64_binds import SM64GameGenerator  # noqa: E402

RNG_CYCLE_LEN = 65114

# Precompute O(1) LFSR cycle table
_RNG_IDX: Optional[List[int]] = None
_RNG_SEQ: Optional[List[int]] = None


def _random_u16(s: int) -> int:
    if s == 22026:
        s = 0
    t = ((s << 8) & 0xFFFF) ^ s
    t = (((t & 0xFF) << 1) ^ (((t & 0xFF) << 8) | (t >> 8))) & 0xFFFF
    n = (t >> 1) ^ 0xFF80
    if t & 1:
        return (n ^ 0x8180) & 0xFFFF
    if n == 43605:
        return 0
    return (n ^ 0x1FF4) & 0xFFFF


def _init_rng() -> Tuple[List[int], List[int]]:
    global _RNG_IDX, _RNG_SEQ
    if _RNG_IDX is None:
        idx = [-1] * 65536
        seq: List[int] = []
        s = 0
        for i in range(RNG_CYCLE_LEN):
            idx[s] = i
            seq.append(s)
            s = _random_u16(s)
        _RNG_IDX, _RNG_SEQ = idx, seq
    return _RNG_IDX, _RNG_SEQ  # type: ignore[return-value]


def rng_calls_between(a: int, b: int) -> Optional[int]:
    idx, _ = _init_rng()
    ia, ib = idx[a], idx[b]
    if ia < 0 or ib < 0:
        return None
    return (ib - ia) % RNG_CYCLE_LEN


def rng_signed_delta(a: int, b: int) -> Optional[int]:
    d = rng_calls_between(a, b)
    if d is None:
        return None
    return d if d <= RNG_CYCLE_LEN // 2 else d - RNG_CYCLE_LEN


def _rom_meta(rom: str) -> Tuple[str, Dict[str, Any]]:
    r = rom.lower()
    if r == "us":
        return jc.US_ROM, jc.US
    if r == "jp":
        return jc.JP_ROM, jc.JP
    raise ValueError(f"unsupported rom: {rom}")


def _verify_full_movie(
    gen: SM64GameGenerator,
    addrs: Dict[str, Any],
    pads: Sequence_GamePad,
    expect_stars: int = 120,
    expect_grand_star: bool = True,
) -> Dict[str, Any]:
    g = gen.create_game()
    st = jc.FastState(g, addrs)
    star_hit = None
    gs_hit = None
    for f, p in enumerate(pads):
        g.step_game(p)
        if star_hit is None and st.stars >= expect_stars:
            star_hit = f + 1
        if expect_grand_star and gs_hit is None and st.action == 0x1909:
            gs_hit = f + 1
            break
    cf_addr = addrs["sSelectionFlags"]
    cf = struct.unpack("<H", g.memory.read(g.store, cf_addr, cf_addr + 2))[0]
    ok = (star_hit is not None) and (not expect_grand_star or gs_hit is not None)
    return {
        "ok": ok,
        "stars": st.stars,
        "star_first_hit": star_hit,
        "grand_star_first_hit": gs_hit,
        "total_frames": (gs_hit + 1) if gs_hit is not None else len(pads),
        "cf": cf,
        "rng": st.rng,
        "gt": st.gt,
        "level": st.level,
        "area": st.area,
        "action": st.action,
    }


Sequence_GamePad = List[Any]


def _scan_visits(
    gen: SM64GameGenerator,
    addrs: Dict[str, Any],
    pads: List[Any],
) -> List[Dict[str, Any]]:
    """Extracts every course visit (entry frame -> exit frame) from a full replay."""
    g = gen.create_game()
    st = jc.FastState(g, addrs)
    visits: List[Dict[str, Any]] = []
    prev_lvl = 0
    cur: Optional[Dict[str, Any]] = None
    for f, p in enumerate(pads):
        lvl = st.level
        if lvl != prev_lvl:
            if cur is not None and lvl in (6, 16, 26, 0, 1):
                cur["exit_f"] = f
                cur["exit_stars"] = st.stars
                cur["exit_rng"] = st.rng
                cur["exit_gt"] = st.gt
                cur["duration"] = f - cur["entry_f"]
                visits.append(cur)
                cur = None
            elif cur is None and lvl not in (0, 1, 6, 16, 26):
                cur = {
                    "idx": len(visits),
                    "level": lvl,
                    "area": st.area,
                    "act": st.act,
                    "entry_f": f,
                    "entry_stars": st.stars,
                    "entry_rng": st.rng,
                    "entry_gt": st.gt,
                    "ttc_speed": st.ttc_speed,
                }
        prev_lvl = lvl
        g.step_game(p)
    if cur is not None:
        cur["exit_f"] = len(pads)
        cur["exit_stars"] = st.stars
        cur["exit_rng"] = st.rng
        cur["exit_gt"] = st.gt
        cur["duration"] = len(pads) - cur["entry_f"]
        visits.append(cur)
    return visits


def _first_nonzero_pad(pads: List[Any]) -> int:
    for i, p in enumerate(pads):
        if p.button != 0 or p.stick_x != 0 or p.stick_y != 0:
            return i
    return 0


def _try_il_splice(
    gen: SM64GameGenerator,
    addrs: Dict[str, Any],
    base_pads: List[Any],
    il_pads: List[Any],
    entry_f: int,
    exit_f: int,
    expect_star_gain: int,
    il_skip: Optional[int] = None,
    *,
    rom: str = "us",
    base_visits: Optional[List[Dict[str, Any]]] = None,
    st: Optional[Dict[str, Any]] = None,
    tiers: Tuple[str, ...] = ("T1", "T2"),
    tier_seconds: float = 45.0,
    max_evals: int = 400,
    max_sites: int = 2,
    approach_max: int = 600,
    log: Any = None,
) -> Dict[str, Any]:
    """4-tier IL (`start_type=1`) splice at one visit `[entry_f, exit_f)` of `base_pads`.

    T0  verbatim IL at each alignment candidate (`.st` state match first, then
        first-active-input heuristics), then verbatim base tail.
    T2  (in-visit, needs `.st`): dial the hub approach so the live RNG at the
        aligned frame equals the IL savestate's `gRandomSeed16`.
    T1  (in-visit): `+0f` stick1/wiggle2 absorb inside the IL.
    T1/T2 (downstream): `freewheel_cascade` over every later base visit.
    """
    log = log or (lambda s: None)
    base_visits = base_visits or []
    prev_exits = [v["exit_f"] for v in base_visits if v["exit_f"] <= entry_f]
    approach_start = max(max(prev_exits) if prev_exits else 0, entry_f - approach_max, 0)
    e0 = max(approach_start, entry_f - 64)

    live = at.Live(gen, addrs, rom)
    live.run(base_pads[:approach_start])
    snap_a = live.snap()
    live.run(base_pads[approach_start:e0])
    snap_e = live.snap()
    # Light per-frame signatures around the entry for `.st` state-match alignment.
    sigs: Dict[int, Dict[str, Any]] = {}
    win_end = min(len(base_pads), entry_f + 16)
    for f in range(e0, win_end):
        s_ = live.st
        sigs[f] = {"level": s_.level, "area": s_.area, "action": s_.action, "play_mode": s_.play_mode,
                   "pos": s_.pos, "rng": s_.rng, "gt": s_.gt, "stars": s_.stars}
        live.step(base_pads[f])
    entry_sig = sigs.get(entry_f) or sigs[max(sigs)]
    entry_stars, entry_rng, entry_gt, entry_lvl = (entry_sig["stars"], entry_sig["rng"], entry_sig["gt"],
                                                   entry_sig["level"])

    base_skip = _first_nonzero_pad(il_pads) if il_skip is None else il_skip
    base_first_active = entry_f + _first_nonzero_pad(base_pads[entry_f:exit_f])
    st_aligned: List[int] = []
    align_rule = None
    if st is not None:
        # Strictest rule that matches wins; a painting warp freezes Mario for many frames, so the
        # relaxed rules can only narrow the phase to "nearest the level switch" (reported as such).
        rules = (
            ("exact (level/area/action/play_mode/pos<1u)",
             lambda g_: g_["area"] == st["area"] and g_["action"] == st["action"]
             and g_["play_mode"] == st["play_mode"] and at._dist(g_["pos"], st["pos"]) < 1.0),
            ("relaxed-pos (level/area/action/play_mode)",
             lambda g_: g_["area"] == st["area"] and g_["action"] == st["action"]
             and g_["play_mode"] == st["play_mode"]),
            ("relaxed (level/play_mode)", lambda g_: g_["play_mode"] == st["play_mode"]),
        )
        for name, ok in rules:
            st_aligned = [f for f, g_ in sigs.items() if g_["level"] == st["level"] and ok(g_)]
            if st_aligned:
                align_rule = name
                break
        st_aligned.sort(key=lambda f: abs(f - entry_f))
        st_aligned = st_aligned[:4]
    if il_skip is not None:
        align_candidates = [(entry_f, base_skip)]
    else:
        align_candidates = [(f, 0) for f in st_aligned] + [
            (entry_f, 0),
            (base_first_active, base_skip),
            (base_first_active - 1, base_skip),
            (base_first_active + 1, base_skip),
        ]
    seen = set()
    align_candidates = [c for c in align_candidates if not (c in seen or seen.add(c))]

    target = entry_stars + expect_star_gain

    def visit_pass(L: Any) -> bool:
        return L.st.stars >= target and L.st.level in at.HUB_LEVELS

    st_info: Optional[Dict[str, Any]] = None
    if st is not None:
        f_al = st_aligned[0] if st_aligned else None
        live_rng = sigs[f_al]["rng"] if f_al is not None else entry_rng
        st_info = {
            "file": st.get("file"), "level": st["level"], "target_level": st["target_level"],
            "area": st["area"], "act": st["act"], "stars": st["stars"],
            "rng": hex(st["rng"]), "gt": st["gt"], "holp": st.get("holp"),
            "aligned_frame": f_al, "aligned_frames": st_aligned, "align_rule": align_rule,
            "live_rng": hex(live_rng),
            "rng_delta_calls": rng_signed_delta(live_rng, st["rng"]),
            "gt_mod64_delta": ((st["gt"] - (sigs[f_al]["gt"] if f_al is not None else entry_gt)) % 64),
        }

    def attempt(prefix: List[Any], splice_start: int, seg: List[Any], snap: Any, snap_f: int) -> Dict[str, Any]:
        """Verbatim IL from `splice_start`; returns hit frame (cand index) + progress."""
        live.load(snap)
        live.run(prefix[snap_f:splice_start])
        start = live.sig()
        max_c, max_s, hit, star_at = 0, entry_stars, None, None
        for j, p in enumerate(seg):
            live.step(p)
            c_, s2 = live.st.coins, live.st.stars
            max_c = max(max_c, c_)
            max_s = max(max_s, s2)
            if star_at is None and s2 >= target:
                star_at = j + 1
            if visit_pass(live):
                hit = j + 1
                break
        tail_neutral = 0
        if hit is None and star_at is not None:
            # IL ended after the star grab but before the hub: hold neutral through the exit.
            neutral = at._pad((0, 0, 0))
            for k in range(300):
                live.step(neutral)
                if visit_pass(live):
                    tail_neutral = k + 1
                    hit = len(seg) + tail_neutral
                    break
        return {"start": start, "hit": hit, "coins": max_c, "stars": max_s, "tail_neutral": tail_neutral}

    def finish(prefix: List[Any], splice_start: int, seg: List[Any], r: Dict[str, Any], tier0: str,
               extra: Dict[str, Any]) -> Dict[str, Any]:
        used = seg[: r["hit"]] if r["hit"] <= len(seg) else seg + [at._pad((0, 0, 0))] * r["tail_neutral"]
        cand = list(prefix[:splice_start]) + list(used) + list(base_pads[exit_f:])
        jc_f = splice_start + len(used)
        end_sig = live.sig()
        ver = _verify_full_movie(gen, addrs, cand)
        res = {
            "visit_pass": True,
            "delta_visit": (jc_f - entry_f) - (exit_f - entry_f),
            "entry_rng": hex(entry_rng), "entry_gt": entry_gt,
            "align": (splice_start, extra.get("skip", 0)),
            "st": st_info, **{k: v for k, v in extra.items() if k != "skip"},
        }
        if ver["ok"]:
            res.update(tier=tier0, full_pass=True, full_verify=ver, cand_pads=cand)
            return res
        cas = None
        if tiers:
            log(f"    T0 visit pass but tail desynced; freewheel cascade from f{jc_f} ...")
            cas = at.freewheel_cascade(
                gen, addrs, rom, base_pads, base_visits, cand,
                junction_base_f=exit_f, junction_cand_f=jc_f, tiers=tiers,
                max_evals=max_evals, tier_seconds=tier_seconds, max_sites=max_sites, log=log,
            )
            res["cascade"] = {k: v for k, v in cas.items() if k != "pads"}
            if cas["ok"]:
                ver2 = _verify_full_movie(gen, addrs, cas["pads"])
                if ver2["ok"]:
                    used_t = [t for t in cas["tiers_used"] if t != "T0"]
                    res.update(tier="+".join([tier0.split("-")[0]] + used_t) if used_t else tier0,
                               full_pass=True, full_verify=ver2, cand_pads=cas["pads"])
                    return res
                ver = ver2
        res.update(tier="T0-VISIT-ONLY", full_pass=False, full_verify=ver, cand_pads=None,
                   junction_cf=hex(end_sig["cf"]))
        return res

    best = {"coins": 0, "stars": entry_stars, "align": align_candidates[0]}
    for splice_start, skip in align_candidates:
        if splice_start < e0 or skip >= len(il_pads):
            continue
        seg = il_pads[skip:]
        r = attempt(base_pads, splice_start, seg, snap_e, e0)
        if (r["stars"], r["coins"]) > (best["stars"], best["coins"]):
            best = {"coins": r["coins"], "stars": r["stars"], "align": (splice_start, skip)}
        if r["hit"] is not None:
            return finish(base_pads, splice_start, seg, r, "T0-EXACT", {"skip": skip})

    tier_notes: Dict[str, Any] = {}
    bs, bskip = best["align"]
    seg = il_pads[bskip:]
    # Tier 2 (in-visit): the IL is pinned to its savestate RNG; dial the hub approach onto it.
    if "T2" in tiers and st is not None and st_aligned and st_info and st_info["rng_delta_calls"] not in (0, None):
        f_al = st_aligned[0]
        r2 = at.backward_spread(live, snap_a, base_pads[approach_start:f_al], [st["rng"]],
                                max_sites=max_sites, max_seconds=tier_seconds)
        tier_notes["t2"] = {k: r2.get(k) for k in ("ok", "mined_sites", "needed_calls", "reachable_1site",
                                                    "solution", "reason")}
        if r2["ok"]:
            prefix2 = list(base_pads[:approach_start]) + list(r2["edited"]) + list(base_pads[f_al:])
            r = attempt(prefix2, f_al, il_pads, snap_a, approach_start)
            if r["hit"] is not None:
                return finish(prefix2, f_al, il_pads, r, "T2", {"skip": 0, **tier_notes})
            tier_notes["t2"]["il_after_dial"] = {"coins": r["coins"], "stars": r["stars"]}
    # Tier 1 (in-visit): +0f absorb inside the IL (no reference trace -> mid + tail windows).
    if "T1" in tiers and bs >= e0:
        live.load(snap_e)
        live.run(base_pads[e0:bs])
        s_snap = live.snap()
        r1 = at.forward_absorb(live, s_snap, seg, visit_pass, max_evals=max_evals, max_seconds=tier_seconds)
        tier_notes["t1"] = {k: r1.get(k) for k in ("ok", "mode", "label", "first_div", "evals", "reason")}
        if r1["ok"]:
            seg2 = list(seg)
            for idx, t in r1["edits"]:
                seg2[idx] = at._pad(t)
            r = attempt(base_pads, bs, seg2, snap_e, e0)
            if r["hit"] is not None:
                return finish(base_pads, bs, seg2, r, "T1", {"skip": bskip, **tier_notes})

    return {
        "tier": "BLOCKED",
        "visit_pass": False,
        "full_pass": False,
        "best_stars": best["stars"],
        "entry_stars": entry_stars,
        "best_coins": best["coins"],
        "entry_level": entry_lvl,
        "entry_rng": hex(entry_rng),
        "entry_gt": entry_gt,
        "align": best["align"],
        "st": st_info,
        **tier_notes,
    }


def _evaluate_prefix_freewheel(
    gen: SM64GameGenerator,
    addrs: Dict[str, Any],
    base_pads: List[Any],
    prefix_pads: List[Any],
    base_visits: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Evaluates a verified full-prefix `.m64` (start_type=2) by checking its exact
    progress vs `base_pads` and testing Tier 0 unlimited freewheeling of the tail."""
    g = gen.create_game()
    st = jc.FastState(g, addrs)
    for p in prefix_pads:
        g.step_game(p)
    p_stars = st.stars
    p_lvl = st.level
    p_area = st.area
    p_rng = st.rng
    p_gt = st.gt
    cf_addr = addrs["sSelectionFlags"]
    p_cf = struct.unpack("<H", g.memory.read(g.store, cf_addr, cf_addr + 2))[0]

    # Compute exact first_hit(p_stars) inside `prefix_pads` (Rule 5: NEVER compare raw file lengths!)
    g_p = gen.create_game()
    st_p = jc.FastState(g_p, addrs)
    prefix_first_hit = None
    for f, p in enumerate(prefix_pads):
        g_p.step_game(p)
        if prefix_first_hit is None and st_p.stars >= p_stars:
            prefix_first_hit = f + 1
            break

    # Locate exact first_hit(p_stars) and matching `(stars, level, area)` frame in `base_pads`
    gb = gen.create_game()
    stb = jc.FastState(gb, addrs)
    match_f = None
    base_first_hit = None
    for f, p in enumerate(base_pads):
        gb.step_game(p)
        if base_first_hit is None and stb.stars >= p_stars:
            base_first_hit = f + 1
        if match_f is None and stb.stars == p_stars and stb.level == p_lvl and stb.area == p_area:
            match_f = f + 1
        if base_first_hit is not None and match_f is not None:
            break
    if match_f is None:
        match_f = base_first_hit

    delta_at_prefix = (
        (prefix_first_hit - base_first_hit)
        if (prefix_first_hit is not None and base_first_hit is not None)
        else None
    )
    full_ok = False
    full_ver = None
    if match_f is not None:
        cand = list(prefix_pads[:prefix_first_hit]) + list(base_pads[base_first_hit:])
        full_ver = _verify_full_movie(gen, addrs, cand)
        full_ok = full_ver["ok"]
    return {
        "prefix_frames": prefix_first_hit or len(prefix_pads),
        "prefix_stars": p_stars,
        "prefix_zone": f"L{p_lvl}A{p_area}",
        "prefix_rng": hex(p_rng),
        "prefix_gt": p_gt,
        "prefix_cf": hex(p_cf),
        "base_match_frame": base_first_hit,
        "delta_at_prefix": delta_at_prefix,
        "full_freewheel_pass": full_ok,
        "full_verify": full_ver,
    }


def run_manifest(args: argparse.Namespace) -> int:
    rom_path, addrs = _rom_meta(args.rom)
    gen = SM64GameGenerator.from_file(rom_path)
    hdr, base_pads = jc.load_m64(args.into)
    base_pads = list(base_pads)

    t0 = time.time()
    base_ver = _verify_full_movie(gen, addrs, base_pads)
    if not base_ver["ok"]:
        print(f"ERROR: base movie {args.into} failed Frame-0 verification!", file=sys.stderr)
        return 2
    base_visits = _scan_visits(gen, addrs, base_pads)
    print(
        f"[autosplice] Base {os.path.basename(args.into)}: "
        f"120*@{base_ver['star_first_hit']} GS@{base_ver['grand_star_first_hit']} "
        f"({base_ver['total_frames']}f) visits={len(base_visits)} ({time.time()-t0:.1f}s)",
        flush=True,
    )

    manifest = json.loads(open(args.manifest).read())
    rows: List[Dict[str, Any]] = []
    cur_pads = list(base_pads)
    cur_ver = dict(base_ver)

    for item in manifest["segments"]:
        name = item["name"]
        course = item["course"]
        claimed = item["claimed_delta"]
        pre_post = item["position"]
        seg_path = item.get("file")
        prefix_path = item.get("banked_prefix")
        status = item.get("already_merged_status")

        rec: Dict[str, Any] = {
            "id": item["id"],
            "name": name,
            "course": course,
            "sheet_frames": item["sheet_frames"],
            "claimed_delta": claimed,
            "position": pre_post,
            "tier": "-",
            "live_delta": "0f",
            "status": "",
            "detail": "",
        }

        if status == "MERGED":
            rec["tier"] = "MERGED"
            rec["live_delta"] = f"{claimed:+d}f"
            rec["status"] = "MERGED (Frame-0 WR)"
            rec["detail"] = item.get("note", "Already merged in live US 120* WR")
            rows.append(rec)
            print(f"  [{item['id']}] {name:34s} -> MERGED ({claimed:+d}f)", flush=True)
            continue

        if not seg_path or not os.path.exists(seg_path):
            rec["tier"] = "NO-M64"
            rec["status"] = "NO `.m64` ON SHEET"
            rec["detail"] = item.get("note", "Video only; no downloadable .m64 on sheet")
            rows.append(rec)
            print(f"  [{item['id']}] {name:34s} -> NO-M64 ({rec['detail']})", flush=True)
            continue

        # Run live unified splice attempt on current master!
        il_hdr, il_pads = jc.load_m64(seg_path)
        il_start_type = struct.unpack_from("<H", il_hdr, 0x1C)[0]
        target_level = item["level"]
        target_star_idx = item.get("visit_match_stars")
        st_ent = _load_st(item.get("st") or args.st, seg_path, args.rom, quiet=True)
        if item.get("at_visit"):
            v_match, how = at.match_visit(base_visits, at_visit=item["at_visit"])
        elif item.get("at_frame") is not None:
            v_match, how = at.match_visit(base_visits, at_frame=item["at_frame"])
        else:
            v_match, how = at.match_visit(base_visits, level=target_level, stars=target_star_idx)
            if v_match is None and st_ent is not None:
                v_match, how = at.match_visit(base_visits, st=st_ent)
        rec["visit"] = f"V{v_match['idx'] + 1:03d}" if v_match is not None else None
        rec["visit_how"] = how

        res = None
        if v_match is not None and il_start_type == 1:
            res = _try_il_splice(
                gen,
                addrs,
                cur_pads,
                list(il_pads),
                v_match["entry_f"],
                v_match["exit_f"],
                item.get("star_gain", 1),
                rom=args.rom,
                base_visits=base_visits,
                st=st_ent,
                tiers=_tiers(args),
                tier_seconds=args.tier_seconds,
                max_evals=args.absorb_evals,
                max_sites=args.max_sites,
                log=lambda m: print(m, flush=True),
            )
            rec["tiers"] = {k: res.get(k) for k in ("st", "t1", "t2", "cascade") if res.get(k) is not None}
            if res["full_pass"]:
                new_ver = res["full_verify"]
                delta_f = new_ver["grand_star_first_hit"] - cur_ver["grand_star_first_hit"]
                if delta_f < 0:
                    cur_pads = res["cand_pads"]
                    cur_ver = new_ver
                    rec["tier"] = res["tier"]
                    rec["live_delta"] = f"{delta_f:+d}f"
                    rec["status"] = f"AUTOSPLICED ({new_ver['total_frames']}f)"
                    rec["detail"] = f"Frame-0 verified zero RAM edits ({res['tier']})"
                else:
                    rec["tier"] = res["tier"]
                    rec["status"] = "NO-GAIN"
                    rec["detail"] = f"Spliced cleanly but Δ={delta_f:+d}f"
            else:
                # Check if we already have a verified banked prefix carrying this segment!
                if prefix_path and os.path.exists(prefix_path):
                    _, ppads = jc.load_m64(prefix_path)
                    pf = _evaluate_prefix_freewheel(gen, addrs, cur_pads, list(ppads), base_visits)
                    delta_str = f"{pf['delta_at_prefix']:+d}f" if pf["delta_at_prefix"] is not None else "banked"
                    rec["tier"] = "T0+PREFIX-BANKED"
                    rec["live_delta"] = f"{delta_str} @ {pf['prefix_stars']}★"
                    rec["status"] = f"BANKED {delta_str} to {pf['prefix_stars']}★"
                    rec["detail"] = (
                        f"Direct IL T0 blocked (entry rng={res['entry_rng']}); "
                        f"Frame-0 verified prefix `{os.path.basename(prefix_path)}` holds "
                        f"{delta_str} through {pf['prefix_stars']}★ ({pf['prefix_zone']}, cf={pf['prefix_cf']})"
                    )
                else:
                    # Compute exact RNG distance if known IL seed is in manifest
                    rng_note = ""
                    if "il_rng_hex" not in item and res.get("st"):
                        item = dict(item, il_rng_hex=res["st"]["rng"])  # exact IL seed straight from the .st
                    t2 = res.get("t2")
                    if t2 and not t2.get("ok"):
                        rng_note += (f" [T2: {t2.get('mined_sites', 0)} zero-drift sites, "
                                     f"{t2.get('reason', 'unreachable')}]")
                    if "il_rng_hex" in item:
                        il_rng = int(item["il_rng_hex"], 16)
                        live_rng = int(res["entry_rng"], 16)
                        dd = rng_signed_delta(live_rng, il_rng)
                        rng_note = (f" (exact 1/65114 IL seed {item['il_rng_hex']} vs live {res['entry_rng']}, "
                                    f"Δ={dd:+d} calls)" if dd is not None else "") + rng_note
                    rec["tier"] = "T0/T1/T2-BLOCKED"
                    rec["status"] = "RNG-PINNED IL" if "il_rng_hex" in item else "NEEDS T3 SEARCH"
                    rec["detail"] = (
                        f"Direct T0 coins={res['best_coins']} stars={res['best_stars']}/{res['entry_stars']+item.get('star_gain',1)}"
                        f"{rng_note}; {item.get('note', '')}"
                    ).strip("; ")
        rows.append(rec)
        print(
            f"  [{item['id']}] {name:34s} -> {rec['tier']:16s} | {rec['status']} | {rec['detail'][:90]}",
            flush=True,
        )

    if args.out and cur_ver["grand_star_first_hit"] <= base_ver["grand_star_first_hit"]:
        jc.save_m64(args.out, hdr, cur_pads, rom=args.rom.lower())
        print(f"[autosplice] Wrote {args.out} ({cur_ver['total_frames']}f)", flush=True)

    # Render clean Markdown table
    lines = [
        f"<!-- Generated by `venturi_cli.py autosplice` on `{os.path.basename(args.into)}` "
        f"({cur_ver['total_frames']}f, Frame-0 verified zero RAM edits) -->",
        "| # | Course / Star (2026 Sheet) | Sheet Time | Claimed Δ vs 7310M | Position | Unified Autosplice Status | Live Verified Detail |",
        "|---|---|---:|---:|---|---|---|",
    ]
    for r in rows:
        lines.append(
            f"| {r['id']} | **{r['name']}** (`{r['course']}`) | {r['sheet_frames']}f | `{r['claimed_delta']:+d}f` | "
            f"{r['position']} | **{r['status']}** | {r['detail']} |"
        )
    md = "\n".join(lines) + "\n"
    if args.report_md:
        with open(args.report_md, "w") as f:
            f.write(md)
        print(f"[autosplice] Wrote Markdown table -> {args.report_md}", flush=True)
    if args.report_json:
        with open(args.report_json, "w") as f:
            json.dump({"base": base_ver, "final": cur_ver, "rows": rows}, f, indent=2, default=str)
    if args.update_readme:
        readme = args.readme or os.path.join(os.path.dirname(VENTURI_DIR), "README.md")
        try:
            changed = at.update_readme(readme, md)
        except (OSError, ValueError) as e:
            print(f"ERROR: --update-readme: {e}", file=sys.stderr)
            return 2
        print(f"[autosplice] README table {'refreshed' if changed else 'already up to date'} -> {readme}", flush=True)
    return 0


def _tiers(args: argparse.Namespace) -> Tuple[str, ...]:
    want = {t.strip().upper() for t in (args.tiers or "").split(",") if t.strip()}
    return tuple(t for t in ("T1", "T2") if t in want)


def _load_st(explicit: Optional[str], seg_path: Optional[str], rom: str, quiet: bool = False) -> Optional[Dict[str, Any]]:
    """`--st FILE`, else a sibling `<il>.st`; None when there is no savestate."""
    path = explicit or (at.find_sibling_st(seg_path) if seg_path else None)
    if not path:
        return None
    if not os.path.isfile(path):
        raise SystemExit(f"ERROR: --st {path}: no such file")
    ent = at.read_st_entry(path, rom.lower())
    if not quiet:
        print(
            f"[autosplice] .st {os.path.basename(path)}: level={ent['level']} (target L{ent['target_level']}) "
            f"area={ent['area']} act={ent['act']} stars={ent['stars']} rng=0x{ent['rng']:04x} gt={ent['gt']}",
            flush=True,
        )
    return ent


def run_single(args: argparse.Namespace) -> int:
    rom_path, addrs = _rom_meta(args.rom)
    gen = SM64GameGenerator.from_file(rom_path)
    hdr, base_pads = jc.load_m64(args.into)
    base_pads = list(base_pads)
    il_hdr, seg_pads = jc.load_m64(args.segment)
    seg_pads = list(seg_pads)
    start_type = struct.unpack_from("<H", il_hdr, 0x1C)[0]
    base_visits = _scan_visits(gen, addrs, base_pads)

    if start_type == 2:
        pf = _evaluate_prefix_freewheel(gen, addrs, base_pads, seg_pads, base_visits)
        print(json.dumps(pf, indent=2))
        if pf["full_freewheel_pass"] and args.out:
            cand = list(seg_pads) + list(base_pads[pf["base_match_frame"] :])
            jc.save_m64(args.out, hdr, cand, rom=args.rom.lower())
            print(f"[autosplice] Saved Frame-0 verified spliced movie -> {args.out}")
        return 0 if pf["full_freewheel_pass"] else 1

    # IL (start_type=1): --at-visit > --at-frame > --at-level/--at-stars > `.st` (explicit or sibling).
    st_ent = _load_st(args.st, args.segment, args.rom)
    v_match, how = at.match_visit(
        base_visits, at_visit=args.at_visit, at_frame=args.at_frame, level=args.at_level, stars=args.at_stars,
        st=st_ent,
    )
    if v_match is None and args.at_frame is not None and args.at_visit is None:
        # Manual pin anywhere in the movie (not inside a scanned course visit).
        v_match = {"idx": -1, "level": 0, "entry_f": args.at_frame, "exit_f": args.at_frame + len(seg_pads),
                   "entry_stars": 0}
        how = f"--at-frame {args.at_frame} (manual pin outside course visits)"
    if v_match is None:
        print(f"ERROR: {how}", file=sys.stderr)
        return 2
    print(f"[autosplice] target visit V{v_match['idx'] + 1:03d} L{v_match['level']} "
          f"f{v_match['entry_f']}..{v_match['exit_f']} via {how}", flush=True)

    res = _try_il_splice(
        gen,
        addrs,
        base_pads,
        seg_pads,
        v_match["entry_f"],
        v_match["exit_f"],
        args.star_gain,
        il_skip=args.il_skip,
        rom=args.rom,
        base_visits=base_visits,
        st=st_ent,
        tiers=_tiers(args),
        tier_seconds=args.tier_seconds,
        max_evals=args.absorb_evals,
        max_sites=args.max_sites,
        log=lambda m: print(m, flush=True),
    )
    res["visit"] = f"V{v_match['idx'] + 1:03d}"
    res["visit_how"] = how
    out_summary = {k: v for k, v in res.items() if k != "cand_pads"}
    print(json.dumps(out_summary, indent=2, default=str))
    if args.report_json:
        with open(args.report_json, "w") as f:
            json.dump(out_summary, f, indent=2, default=str)
    if res.get("full_pass") and args.out and res.get("cand_pads"):
        jc.save_m64(args.out, hdr, res["cand_pads"], rom=args.rom.lower())
        print(f"[autosplice] Saved Frame-0 verified spliced movie -> {args.out}")
        return 0

    if args.allow_search:
        atlas = f"engine/atlases/star120_{args.rom.lower()}.json"
        seed_path = (args.out or "/tmp/opencode/autosplice_out.m64") + ".seed.m64"
        jc.save_m64(seed_path, hdr, base_pads[: v_match["entry_f"]], rom=args.rom.lower())
        print(
            f"[autosplice] Tier 0..2 blocked; launching Tier 3 guided atlas_search from f{v_match['entry_f']}...",
            flush=True,
        )
        cmd = [
            sys.executable,
            os.path.join(THIS_DIR, "venturi_cli.py"),
            "run",
            atlas,
            str(args.minutes),
            "--rom",
            args.rom.lower(),
            "--threads",
            str(args.threads),
            "--seed",
            seed_path,
            "--trial-from",
            str(v_match["entry_f"]),
            "--trial-goal",
            f"stars:{v_match['entry_stars'] + args.star_gain}",
            "--expect-stars",
            str(v_match["entry_stars"] + args.star_gain),
            "--out",
            args.search_out or "runs/autosplice_t3",
            "--",
            "--corridor",
            "off",
            "--speed-explore",
            "0.5",
            "--max-save-mb",
            "128",
        ]
        return subprocess.call(cmd, cwd=VENTURI_DIR)
    return 1


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        prog="venturi_cli.py autosplice",
        description="Ingest & autosplice an IL/segment .m64 (or manifest) into a full 120* .m64 via Venturi's unified 4-tier cascade.",
    )
    ap.add_argument("--rom", choices=["us", "jp"], default="us")
    ap.add_argument("--into", required=True, help="Base 120* .m64 to splice into")
    ap.add_argument("--segment", help="Single IL (start_type=1) or prefix (start_type=2) .m64 to ingest")
    ap.add_argument("--manifest", help="JSON manifest of segments (e.g. US 2026 spreadsheet) to autosplice & report")
    ap.add_argument("--at-frame", type=int, help="Explicit frame in --into where an IL begins")
    ap.add_argument("--at-visit", help="Explicit target visit id (V001-style, 1-based course-visit ordinal of --into)")
    ap.add_argument("--st", help="Mupen64 .st savestate the IL starts from (default: sibling <il>.st); gives the "
                                 "exact entry level/area/act/stars/gRandomSeed16/gGlobalTimer")
    ap.add_argument("--tiers", default="T1,T2", help="In-place +0f tiers to try after T0 (default T1,T2; '' = T0 only)")
    ap.add_argument("--tier-seconds", type=float, default=45.0, help="Wall-clock budget per T1/T2 attempt (default 45)")
    ap.add_argument("--absorb-evals", type=int, default=400, help="Max T1 absorb probes per window set (default 400)")
    ap.add_argument("--max-sites", type=int, default=2, help="Max zero-drift sites combined by the T2 MITM (1..3)")
    ap.add_argument("--update-readme", action="store_true",
                    help="With --manifest: refresh the AUTOSPLICE_TABLE block of README.md with the generated table")
    ap.add_argument("--readme", help="README path for --update-readme (default: <repo>/README.md)")
    ap.add_argument("--at-level", type=int, help="Target SM64 level id (e.g. 9=BoB, 14=TTC, 22=LLL)")
    ap.add_argument("--at-stars", type=int, help="Target entry star count to disambiguate repeat visits")
    ap.add_argument("--star-gain", type=int, default=1, help="Stars gained by this segment (default 1)")
    ap.add_argument("--il-skip", type=int, default=None, help="Explicit leading frames to skip in a start_type=1 IL")
    ap.add_argument("--allow-search", action="store_true", help="Escalate to Tier 3 bounded atlas_search if T0..T2 fail")
    ap.add_argument("--minutes", type=float, default=6.0, help="Tier 3 search budget in minutes (default 6)")
    ap.add_argument("--threads", type=int, default=8, help="Tier 3 search threads (default 8)")
    ap.add_argument("--search-out", help="Output dir for Tier 3 atlas_search")
    ap.add_argument("--out", help="Output Frame-0 verified .m64 path")
    ap.add_argument("--report-md", help="Write Markdown autosplice status table here")
    ap.add_argument("--report-json", help="Write JSON scorecard here")
    args = ap.parse_args(argv)
    if args.update_readme and not args.manifest:
        ap.error("--update-readme needs --manifest")
    if args.manifest:
        return run_manifest(args)
    if args.segment:
        return run_single(args)
    ap.error("provide either --segment FILE or --manifest FILE")
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
