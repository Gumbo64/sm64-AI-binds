#!/usr/bin/env python3
"""Tier 1 / Tier 2 helpers for `venturi_cli.py autosplice` (`tools/autosplice.py`).

Python mirrors of `engine/src/inverse_rng.rs` (same names, same acceptance
rules, zero RAM edits in every result):

  forward_absorb     <-> `spread_segment_forward` / `solve_midlevel_absorb`
  backward_spread    <-> `spread_trajectory_backward` (`mine_zero_drift_sites` + `mitm_solve_sites`)
  freewheel_cascade  <-> `spread_freewheel_chain` (per-visit T0 -> T1 -> T2)

plus `.st` savestate ingestion (`read_st_entry`, `match_visit`), junction
equivalence checks (`cf`, HOLP, `gMarioPlatform`) and the README table refresh.

This is not a searcher: every probe is a bounded in-place `+0f` edit of the
movie's own inputs, exactly the perturbation set of `midlevel_0f.py`.
"""
from __future__ import annotations

import os
import re
import struct
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple

HUB_LEVELS = (6, 16, 26)
NON_COURSE_LEVELS = (0, 1) + HUB_LEVELS
RNG_CYCLE_LEN = 65114
# `core/src/layout/common.rs` (identical in WASM and N64 RDRAM struct layouts).
MARIO_marioBodyState = 152
BODY_heldObjLastPosition = 24
# `core/src/ram_equiv.rs::mario_platform_addr` (sm64-binds portable tables).
MARIO_PLATFORM_ADDR = {"us": 0x00BB092C, "jp": 0x00B4366C}
ACT_JUMBO_STAR_CUTSCENE = 0x1909

README_START = "<!-- AUTOSPLICE_TABLE:START -->"
README_END = "<!-- AUTOSPLICE_TABLE:END -->"


# ---------------------------------------------------------------------------
# LFSR helpers (pure)
# ---------------------------------------------------------------------------
def random_u16(s: int) -> int:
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


_IDX: Optional[List[int]] = None
_SEQ: Optional[List[int]] = None


def rng_tables() -> Tuple[List[int], List[int]]:
    global _IDX, _SEQ
    if _IDX is None:
        idx = [-1] * 65536
        seq: List[int] = []
        s = 0
        for i in range(RNG_CYCLE_LEN):
            idx[s] = i
            seq.append(s)
            s = random_u16(s)
        _IDX, _SEQ = idx, seq
    return _IDX, _SEQ  # type: ignore[return-value]


def calls_between(a: int, b: int) -> Optional[int]:
    """Forward LFSR calls from seed `a` to seed `b` (None if either is off-cycle)."""
    idx, _ = rng_tables()
    ia, ib = idx[a & 0xFFFF], idx[b & 0xFFFF]
    if ia < 0 or ib < 0:
        return None
    return (ib - ia) % RNG_CYCLE_LEN


def signed_delta(a: int, b: int) -> Optional[int]:
    d = calls_between(a, b)
    if d is None:
        return None
    return d if d <= RNG_CYCLE_LEN // 2 else d - RNG_CYCLE_LEN


def pullback_affine(s_pass: Iterable[int], burn_calls: int) -> List[int]:
    """Exact inverse-LFSR pullback of a passing basin across `burn_calls` (`inverse_rng::pullback_affine`)."""
    idx, seq = rng_tables()
    out = []
    for s in s_pass:
        i = idx[s & 0xFFFF]
        if i >= 0:
            out.append(seq[(i - burn_calls) % RNG_CYCLE_LEN])
    return out


def mitm_solve(
    needed: Iterable[int],
    sites: Sequence[Dict[str, Any]],
    max_sites: int = 2,
    max_solutions: int = 16,
    min_gap: int = 2,
) -> List[Tuple[int, ...]]:
    """Subset solver over mined zero-drift sites (`inverse_rng::mitm_solve_sites`).

    `needed` are forward call counts (mod 65,114) the endpoint RNG must advance
    by; each site carries `rel` (frame) and `delta` (measured calls mod 65,114).
    Returns index tuples, fewest sites first. Combos assume additive deltas, so
    callers must verify each one live.
    """
    need = {int(n) % RNG_CYCLE_LEN for n in needed}
    out: List[Tuple[int, ...]] = []
    if 0 in need:
        return [()]
    for i, s in enumerate(sites):
        if s["delta"] % RNG_CYCLE_LEN in need:
            out.append((i,))
            if len(out) >= max_solutions:
                return out
    if max_sites >= 2:
        by_delta: Dict[int, List[int]] = {}
        for i, s in enumerate(sites):
            by_delta.setdefault(s["delta"] % RNG_CYCLE_LEN, []).append(i)
        for i, s in enumerate(sites):
            for n in need:
                want = (n - s["delta"]) % RNG_CYCLE_LEN
                for j in by_delta.get(want, ()):
                    if j <= i or abs(sites[j]["rel"] - s["rel"]) < min_gap:
                        continue
                    out.append((i, j))
                    if len(out) >= max_solutions:
                        return out
    if max_sites >= 3 and len(sites) <= 400:
        pair: Dict[int, Tuple[int, int]] = {}
        for i, a in enumerate(sites):
            for j in range(i + 1, len(sites)):
                if abs(sites[j]["rel"] - a["rel"]) >= min_gap:
                    pair.setdefault((a["delta"] + sites[j]["delta"]) % RNG_CYCLE_LEN, (i, j))
        for k, s in enumerate(sites):
            for n in need:
                ij = pair.get((n - s["delta"]) % RNG_CYCLE_LEN)
                if ij and k not in ij and all(abs(sites[x]["rel"] - s["rel"]) >= min_gap for x in ij):
                    out.append(tuple(sorted(ij + (k,))))
                    if len(out) >= max_solutions:
                        return out
    return out


# ---------------------------------------------------------------------------
# `.st` savestate ingestion (pure given a parsed state)
# ---------------------------------------------------------------------------
def find_sibling_st(seg_path: str) -> Optional[str]:
    """`<il>.st` next to the `.m64`, else the longest `.st` stem that prefixes the IL's file name."""
    stem, _ = os.path.splitext(seg_path)
    if os.path.isfile(stem + ".st"):
        return stem + ".st"
    d = os.path.dirname(seg_path) or "."
    name = os.path.basename(stem)
    best = None
    try:
        entries = os.listdir(d)
    except OSError:
        return None
    for fn in entries:
        if fn.endswith(".st"):
            st_stem = fn[:-3]
            if name.startswith(st_stem + ".") and (best is None or len(st_stem) > len(best[0])):
                best = (st_stem, os.path.join(d, fn))
    return best[1] if best else None


def st_entry_from_info(info: Dict[str, Any], rdram: Optional[bytes] = None) -> Dict[str, Any]:
    """Flatten `st_tools.load_st_file()` output into the fields autosplice needs."""
    s = info["state"]
    lvl = int(s["gCurrLevelNum"])
    wd = s.get("sWarpDest", {})
    warping = int(wd.get("type", 0)) != 0
    wl = int(wd.get("level", 0))
    # A savestate taken in the castle while warping into a painting targets the warp destination.
    target = wl if (lvl in NON_COURSE_LEVELS and warping and wl not in NON_COURSE_LEVELS) else lvl
    out = {
        "file": info.get("file"),
        "rom": s.get("rom"),
        "level": lvl,
        "target_level": target,
        "area": int(s["gCurrAreaIndex"]),
        "act": int(s["gCurrActNum"]),
        "stars": int(s["mario"]["stars"]),
        "coins": int(s["mario"]["coins"]),
        "rng": int(s["gRandomSeed16_int"]),
        "gt": int(s["gGlobalTimer"]),
        "action": int(s["mario"]["action_int"]),
        "pos": [float(x) for x in s["mario"]["pos"]],
        "play_mode": int(s["sCurrPlayMode"]),
        "ttc_speed": int(s.get("gTTCSpeedSetting", 0)),
        "warping": warping,
        "holp": None,
    }
    if rdram is not None:
        out["holp"] = st_holp(rdram, out["rom"])
    return out


def st_holp(rdram: bytes, rom: str) -> Optional[List[float]]:
    """HOLP from canonical big-endian RDRAM via `gMarioStates[0].marioBodyState` (no hard-coded HOLP address)."""
    import st_tools

    m = st_tools.N64_ADDRS[rom]["gMarioStates"] & 0x7FFFFF
    body = struct.unpack_from(">I", rdram, m + MARIO_marioBodyState)[0]
    if body >> 24 != 0x80:
        return None
    off = (body & 0x7FFFFF) + BODY_heldObjLastPosition
    if off + 12 > len(rdram):
        return None
    return [round(x, 4) for x in struct.unpack_from(">3f", rdram, off)]


def read_st_entry(path: str, rom: Optional[str] = None) -> Dict[str, Any]:
    """Exact entry `level/area/act/stars/gRandomSeed16/gGlobalTimer` (+HOLP) of a Mupen64 `.st`."""
    import st_tools
    from pathlib import Path

    info = st_tools.load_st_file(path, rom)
    rdram = None
    try:
        raw, _ = st_tools.decompress_savestate(Path(path).read_bytes())
        rdram = st_tools.extract_rdram(raw)[0]  # canonical big-endian RDRAM
    except Exception:
        rdram = None
    ent = st_entry_from_info(info, None)
    if rdram is not None:
        try:
            # Only trust the HOLP read if the same buffer reproduces the star count st_tools decoded.
            m = st_tools.N64_ADDRS[ent["rom"]]["gMarioStates"] & 0x7FFFFF
            if struct.unpack_from(">h", rdram, m + 0xAA)[0] == ent["stars"]:
                ent["holp"] = st_holp(rdram, ent["rom"])
        except Exception:
            pass
    return ent


def parse_visit_id(spec: str) -> int:
    """`V098` / `98` -> 1-based visit ordinal (`V001` = first course visit of the movie)."""
    m = re.fullmatch(r"[Vv]?(\d+)", spec.strip())
    if not m or int(m.group(1)) < 1:
        raise ValueError(f"bad visit id {spec!r} (expected V001-style 1-based id)")
    return int(m.group(1))


def match_visit(
    visits: Sequence[Dict[str, Any]],
    *,
    at_visit: Optional[str] = None,
    at_frame: Optional[int] = None,
    level: Optional[int] = None,
    stars: Optional[int] = None,
    st: Optional[Dict[str, Any]] = None,
) -> Tuple[Optional[Dict[str, Any]], str]:
    """Pick the target visit. Precedence: `--at-visit` > `--at-frame` > `--at-level/--at-stars` > `.st`.

    Returns `(visit, how)`; `how` names the rule that decided, for the report.
    """
    if at_visit is not None:
        n = parse_visit_id(at_visit)
        if n > len(visits):
            return None, f"--at-visit {at_visit}: movie only has {len(visits)} visits"
        return visits[n - 1], f"--at-visit V{n:03d}"
    if at_frame is not None:
        for v in visits:
            if v["entry_f"] <= at_frame <= v["exit_f"]:
                return v, f"--at-frame {at_frame} (inside V{v['idx'] + 1:03d})"
        return None, f"--at-frame {at_frame}: not inside any course visit"
    if level is not None:
        for v in visits:
            if v["level"] == level and (stars is None or v["entry_stars"] == stars):
                return v, f"--at-level {level}" + (f" --at-stars {stars}" if stars is not None else "")
        return None, f"--at-level {level}: no matching visit"
    if st is not None:
        cands = [v for v in visits if v["level"] == st["target_level"]]
        if not cands:
            return None, f".st level {st['target_level']}: no visit of that level in the base movie"
        exact = [v for v in cands if v["entry_stars"] == st["stars"]]
        if len(exact) == 1:
            return exact[0], f".st level={st['target_level']} stars={st['stars']} (exact)"
        pool = exact or cands
        # IL savestates are often made on a scratch save file (stars=0): fall back to exact entry RNG,
        # then act, and say which rule fired so a wrong guess is visible.
        by_rng = [v for v in pool if v["entry_rng"] == st["rng"]]
        if len(by_rng) == 1:
            return by_rng[0], f".st level={st['target_level']} entry rng=0x{st['rng']:04x} (exact)"
        by_act = [v for v in pool if v.get("act") == st["act"]]
        if len(by_act) == 1:
            return by_act[0], f".st level={st['target_level']} act={st['act']}"
        if len(pool) == 1:
            return pool[0], f".st level={st['target_level']} (only visit of that level)"
        ids = ",".join(f"V{v['idx'] + 1:03d}" for v in pool)
        return None, (
            f".st level={st['target_level']} stars={st['stars']} act={st['act']} is ambiguous "
            f"({ids}); pass --at-visit"
        )
    return None, "no target: pass --at-visit / --at-frame / --at-level, or provide a .st"


# ---------------------------------------------------------------------------
# Junction equivalence (pure): cf / HOLP / gMarioPlatform
# ---------------------------------------------------------------------------
def junction_mismatches(a: Dict[str, Any], b: Dict[str, Any], rom: str) -> List[Dict[str, Any]]:
    """Compare two state signatures at a splice junction (`ram_equiv` structural fields).

    `block` severity means the tail cannot be trusted verbatim (level/area/stars,
    `cf & 4` track flip, JP `gMarioPlatform`); `warn` means only visits that read
    the field are affected (HOLP, transient `cf` bit 0 is ignored like `cf & ~1`).
    """
    out: List[Dict[str, Any]] = []

    def add(field: str, sev: str, av: Any, bv: Any, why: str) -> None:
        out.append({"field": field, "severity": sev, "got": av, "want": bv, "why": why})

    for k in ("level", "area", "stars"):
        if a.get(k) != b.get(k):
            add(k, "block", a.get(k), b.get(k), "structural state differs")
    ca, cb = int(a.get("cf", 0)), int(b.get("cf", 0))
    if (ca & 4) != (cb & 4):
        add("cf", "block", hex(ca), hex(cb), "cf & 4 flips Console/VI-Safe vs Input-Frame track")
    elif (ca & ~1) != (cb & ~1):
        add("cf", "warn", hex(ca), hex(cb), "camera selection flags differ outside transient bit 0")
    ha, hb = a.get("holp"), b.get("holp")
    if ha is not None and hb is not None and tuple(ha) != tuple(hb):
        add("holp", "warn", list(ha), list(hb), "HOLP differs (breaks HOLP-dependent visits only)")
    pa, pb = a.get("platform"), b.get("platform")
    if pa is not None and pb is not None and bool(pa) != bool(pb):
        sev = "block" if rom == "jp" else "warn"
        add("gMarioPlatform", sev, hex(pa), hex(pb),
            "JP keeps gMarioPlatform across level unloads (spawning displacement)" if rom == "jp"
            else "gMarioPlatform null-ness differs (US clears it on level unload)")
    return out


def has_block(mm: Sequence[Dict[str, Any]]) -> bool:
    return any(m["severity"] == "block" for m in mm)


# ---------------------------------------------------------------------------
# README table refresh (pure)
# ---------------------------------------------------------------------------
def replace_marked_block(text: str, body: str) -> str:
    """Replace everything between the AUTOSPLICE_TABLE markers (markers kept)."""
    i = text.find(README_START)
    j = text.find(README_END)
    if i < 0 or j < 0 or j < i:
        raise ValueError(f"README is missing `{README_START}` .. `{README_END}` markers")
    return text[: i + len(README_START)] + "\n" + body.strip("\n") + "\n\n" + text[j:]


def update_readme(path: str, body: str) -> bool:
    with open(path, encoding="utf-8") as f:
        old = f.read()
    new = replace_marked_block(old, body)
    if new == old:
        return False
    tmp = path + ".autosplice.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(new)
    os.replace(tmp, path)
    return True


# ---------------------------------------------------------------------------
# Live WASM helpers
# ---------------------------------------------------------------------------
class Live:
    """One WASM game + snapshots + the state signature used by every tier."""

    def __init__(self, gen: Any, addrs: Dict[str, Any], rom: str):
        import jp_core as jc
        import port_cf0_lockstep as pcl

        self._jc, self._pcl = jc, pcl
        self.rom = rom.lower()
        self.A = addrs
        self.g = gen.create_game()
        self.st = jc.FastState(self.g, addrs)
        self.frame = 0

    def step(self, pad: Any) -> None:
        self.g.step_game(pad)
        self.frame += 1

    def run(self, pads: Sequence[Any]) -> None:
        step = self.g.step_game
        for p in pads:
            step(p)
        self.frame += len(pads)

    def snap(self) -> Tuple[Any, int]:
        return (self._pcl._save_snap(self.g), self.frame)

    def load(self, snap: Tuple[Any, int]) -> None:
        self._pcl._load_snap(self.g, snap[0])
        self.frame = snap[1]

    def cf(self) -> int:
        return self.st.camera_selection_flags

    def holp(self) -> Optional[Tuple[float, float, float]]:
        jc = self._jc
        body = jc.read_u32(self.st.base, self.A["gMarioStates"] + MARIO_marioBodyState)
        if body == 0:
            return None
        o = body + BODY_heldObjLastPosition
        return (jc.read_f32(self.st.base, o), jc.read_f32(self.st.base, o + 4), jc.read_f32(self.st.base, o + 8))

    def platform(self) -> int:
        return self._jc.read_u32(self.st.base, MARIO_PLATFORM_ADDR[self.rom])

    def sig(self) -> Dict[str, Any]:
        s = self.st
        return {
            "frame": self.frame,
            "level": s.level,
            "area": s.area,
            "stars": s.stars,
            "coins": s.coins,
            "rng": s.rng,
            "gt": s.gt,
            "cf": self.cf(),
            "action": s.action,
            "play_mode": s.play_mode,
            "pos": s.pos,
            "holp": self.holp(),
            "platform": self.platform(),
        }


def _dist(a: Sequence[float], b: Sequence[float]) -> float:
    return ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2) ** 0.5


def _raw(pads: Sequence[Any]) -> List[Tuple[int, int, int]]:
    return [(p.button, p.stick_x, p.stick_y) for p in pads]


def _pad(t: Tuple[int, int, int]) -> Any:
    from sm64_binds import GamePad

    return GamePad(t[0], t[1], t[2])


def run_until(live: Live, pads: Sequence[Any], pred: Callable[[Live], bool]) -> Optional[int]:
    """Step all of `pads`; return the first 1-based count at which `pred` held (None if never)."""
    hit = None
    for i, p in enumerate(pads):
        live.step(p)
        if hit is None and pred(live):
            hit = i + 1
    return hit


def forward_absorb(
    live: Live,
    start_snap: Tuple[Any, int],
    seg: Sequence[Any],
    accept: Callable[[Live], bool],
    *,
    ref_trace: Optional[Sequence[Sequence[float]]] = None,
    window: int = 48,
    max_evals: int = 400,
    max_seconds: float = 45.0,
    modes: Sequence[str] = ("stick1", "wiggle2"),
    preserve_cf4: bool = True,
) -> Dict[str, Any]:
    """Tier 1 (`spread_segment_forward`): verbatim replay, else in-place `+0f` Class-C absorb.

    Probes `stick1` / `wiggle2` edits in `[first_div - window, first_div + 4)`
    (nearest the divergence first), then the 32f tail window. `accept(live)` is
    checked on every frame after the edit; `cf & 4` must match the start state.
    Leaves `live` at `start_snap` unless a solution is found (then at segment end
    with the edits applied).
    """
    import midlevel_0f as m0

    t0 = time.time()
    seg = list(seg)
    live.load(start_snap)
    start_cf4 = live.cf() & 4
    first_div = None
    hit = None
    for i, p in enumerate(seg):
        live.step(p)
        if first_div is None and ref_trace is not None and i < len(ref_trace) and _dist(live.st.pos, ref_trace[i]) > 6.0:
            first_div = i
        if hit is None and accept(live):
            hit = i + 1
    if hit is not None and (not preserve_cf4 or (live.cf() & 4) == start_cf4):
        return {"ok": True, "mode": "exact", "edits": [], "first_div": None, "evals": 1, "hit": hit}

    div = first_div if first_div is not None else max(1, len(seg) // 2)
    w_start = max(0, div - max(window, 16))
    w_end = min(len(seg), div + 4)
    windows = [(w_start, w_end)]
    tail_start = max(0, len(seg) - 32)
    if tail_start >= w_end and tail_start < len(seg):
        windows.append((tail_start, len(seg)))

    raw = _raw(seg)
    evals = 1
    for ws, we in windows:
        live.load(start_snap)
        live.run(seg[:ws])
        wsnap = live.snap()
        for rel in range(we - 1, ws - 1, -1):
            for kind, label, new in m0.generate_candidates_for_frame(raw, rel, modes):
                if evals >= max_evals or time.time() - t0 > max_seconds:
                    live.load(start_snap)
                    return {"ok": False, "first_div": div, "evals": evals, "reason": "budget"}
                live.load(wsnap)
                live.run(seg[ws:rel])
                for t in new:
                    live.step(_pad(t))
                h = None
                if accept(live):
                    h = rel + len(new)
                tail = seg[rel + len(new):]
                h2 = run_until(live, tail, accept)
                if h is None and h2 is not None:
                    h = rel + len(new) + h2
                evals += 1
                if h is not None and (not preserve_cf4 or (live.cf() & 4) == start_cf4):
                    edits = [(rel + k, new[k]) for k in range(len(new))]
                    return {"ok": True, "mode": kind, "label": label, "edits": edits,
                            "first_div": div, "evals": evals, "hit": h}
    live.load(start_snap)
    return {"ok": False, "first_div": div, "evals": evals, "reason": "no +0f absorb in window"}


def mine_zero_drift_sites(
    live: Live,
    start_snap: Tuple[Any, int],
    approach: Sequence[Any],
    *,
    max_drift: float = 0.05,
    modes: Sequence[str] = ("walkdust", "stick1"),
    stride: int = 1,
    max_seconds: float = 45.0,
    checkpoints: int = 1,
    preserve_cf4: bool = True,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    """`inverse_rng::mine_zero_drift_sites`: single-frame edits whose endpoint differs ONLY in RNG.

    A site must keep level/area/stars/coins/action/`gGlobalTimer`, `cf & 4` and
    Mario's endpoint position within `max_drift` units, and must shift the LFSR.
    """
    import midlevel_0f as m0

    t0 = time.time()
    approach = list(approach)
    n = len(approach)
    step_k = max(1, (n + checkpoints - 1) // max(1, checkpoints))
    live.load(start_snap)
    snaps: Dict[int, Tuple[Any, int]] = {}
    walk: List[Tuple[int, float]] = []
    controllable: List[int] = []
    for i, p in enumerate(approach):
        if i % step_k == 0:
            snaps[i] = live.snap()
        act = live.st.action
        walk.append((act, live.st.fvel))
        # Warp fades / cutscenes ignore the stick: never spend the budget there.
        if live.st.play_mode == 0 and (act & 0x1C0) != 0x100:
            controllable.append(i)
        live.step(p)
    base = live.sig()
    raw = _raw(approach)
    sites: List[Dict[str, Any]] = []
    stats = {"frames": n, "controllable": len(controllable), "probed_frames": 0, "evals": 0, "stride": 1}
    base["mine_stats"] = stats
    if stride <= 1 and controllable:
        # Spread the budget over the whole approach instead of exhausting it on the last frames
        # (~10k f/s in Python WASM, ~20 candidates per frame, half the checkpoint gap + tail per replay).
        est = len(controllable) * 20 * (step_k / 2 + n / 2) / 10000.0
        stride = max(1, int(est / max(1.0, max_seconds) + 0.999))
    stats["stride"] = stride
    # Latest frames first: cheapest replays and the least room for drift to grow.
    for rel in reversed(controllable[::-1][::max(1, stride)][::-1]):
        if time.time() - t0 > max_seconds:
            break
        stats["probed_frames"] += 1
        ck = (rel // step_k) * step_k
        for kind, label, new in m0.generate_candidates_for_frame(raw, rel, modes, walk_state=walk[rel]):
            if len(new) != 1:
                continue
            live.load(snaps[ck])
            live.run(approach[ck:rel])
            live.step(_pad(new[0]))
            live.run(approach[rel + 1:])
            stats["evals"] += 1
            e = live.sig()
            if e["rng"] == base["rng"]:
                continue
            if any(e[k] != base[k] for k in ("level", "area", "stars", "coins", "action", "gt")):
                continue
            if preserve_cf4 and (e["cf"] & 4) != (base["cf"] & 4):
                continue
            drift = _dist(e["pos"], base["pos"])
            if drift > max_drift:
                continue
            d = calls_between(base["rng"], e["rng"])
            if d:
                sites.append({"rel": rel, "pad": new[0], "delta": d, "drift": drift, "mode": kind, "label": label})
    live.load(start_snap)
    return base, sites


def backward_spread(
    live: Live,
    start_snap: Tuple[Any, int],
    approach: Sequence[Any],
    s_pass: Iterable[int],
    *,
    burn_after: int = 0,
    max_sites: int = 2,
    max_drift: float = 0.05,
    modes: Sequence[str] = ("walkdust", "stick1"),
    stride: int = 1,
    max_seconds: float = 45.0,
) -> Dict[str, Any]:
    """Tier 2 (`spread_trajectory_backward`): dial the approach so its endpoint RNG lands in `s_pass`.

    Pulls `s_pass` back across `burn_after` calls, mines zero-drift sites, solves
    the subset MITM and verifies every proposed combination live (deltas are
    not always additive). Returns `ok` + `edited` pads, or the exact shortfall.
    """
    approach = list(approach)
    s_pre = set(pullback_affine(s_pass, burn_after))
    base, sites = mine_zero_drift_sites(
        live, start_snap, approach, max_drift=max_drift, modes=modes, stride=stride, max_seconds=max_seconds
    )
    info: Dict[str, Any] = {
        "ok": False,
        "base_rng": base["rng"],
        "mined_sites": len(sites),
        "mine_stats": base.get("mine_stats"),
        "needed_calls": sorted(
            (signed_delta(base["rng"], t) for t in s_pre if calls_between(base["rng"], t) is not None),
            key=abs,
        )[:4],
        "reachable_1site": sorted({s["delta"] if s["delta"] <= RNG_CYCLE_LEN // 2 else s["delta"] - RNG_CYCLE_LEN
                                   for s in sites}, key=abs)[:12],
    }
    if base["rng"] in s_pre:
        info.update(ok=True, edited=approach, solution=[], end_rng=base["rng"], drift=0.0)
        return info
    needed = [calls_between(base["rng"], t) for t in s_pre]
    needed = [x for x in needed if x is not None]
    for combo in mitm_solve(needed, sites, max_sites=max_sites):
        edited = list(approach)
        for i in combo:
            edited[sites[i]["rel"]] = _pad(sites[i]["pad"])
        live.load(start_snap)
        live.run(edited)
        e = live.sig()
        drift = _dist(e["pos"], base["pos"])
        same = all(e[k] == base[k] for k in ("level", "area", "stars", "coins", "action", "gt"))
        if same and e["rng"] in s_pre and drift <= max_drift and (e["cf"] & 4) == (base["cf"] & 4):
            info.update(
                ok=True,
                edited=edited,
                solution=[{k: sites[i][k] for k in ("rel", "pad", "delta", "mode", "label")} for i in combo],
                end_rng=e["rng"],
                drift=drift,
            )
            live.load(start_snap)
            return info
    live.load(start_snap)
    info["reason"] = (
        "no zero-drift RNG sites in the approach" if not sites else "needed RNG shift not reachable with mined sites"
    )
    return info


def freewheel_cascade(
    gen: Any,
    addrs: Dict[str, Any],
    rom: str,
    base_pads: Sequence[Any],
    base_visits: Sequence[Dict[str, Any]],
    cand_pads: Sequence[Any],
    *,
    junction_base_f: int,
    junction_cand_f: int,
    tiers: Sequence[str] = ("T1", "T2"),
    absorb_window: int = 48,
    max_evals: int = 400,
    tier_seconds: float = 45.0,
    max_sites: int = 2,
    log: Callable[[str], None] = lambda s: None,
) -> Dict[str, Any]:
    """Unlimited per-visit freewheel (`spread_freewheel_chain`) of the base tail after a splice.

    `cand_pads[:junction_cand_f]` is the already-accepted prefix + segment and
    `base_pads[junction_base_f:]` the tail it was joined to. Each downstream base
    visit is replayed verbatim (T0); on failure it is repaired in place by
    Tier 1 (`forward_absorb`, divergence localised against the base's own
    trace) and then Tier 2 (`backward_spread` of the hub approach onto the
    base visit's entry RNG). Stops at the first visit that needs Tier 3.
    """
    cand = list(cand_pads)
    shift = junction_cand_f - junction_base_f
    live = Live(gen, addrs, rom)
    ref = Live(gen, addrs, rom)
    live.run(cand[:junction_cand_f])
    ref.run(base_pads[:junction_base_f])
    mm = junction_mismatches(live.sig(), ref.sig(), rom)
    out: Dict[str, Any] = {
        "ok": False,
        "junction": {"base_f": junction_base_f, "cand_f": junction_cand_f, "shift": shift,
                     "rng": hex(live.st.rng), "base_rng": hex(ref.st.rng),
                     "gt_delta": live.st.gt - ref.st.gt, "mismatches": mm},
        "visits": [],
        "tiers_used": ["T0"],
        "pads": None,
    }
    downstream = [v for v in base_visits if v["entry_f"] >= junction_base_f]
    cur_b = junction_base_f
    for n, v in enumerate(downstream):
        last = n == len(downstream) - 1
        end_b = len(base_pads) if last else v["exit_f"]
        ref_seg = base_pads[cur_b:end_b]
        seg = cand[cur_b + shift:end_b + shift]
        csnap = live.snap()
        ref_trace = []
        ref_gs = False
        for p in ref_seg:
            ref.step(p)
            ref_trace.append(ref.st.pos)
            ref_gs = ref_gs or ref.st.action == ACT_JUMBO_STAR_CUTSCENE
        ref_end = ref.sig()
        want_stars, want_level = ref_end["stars"], ref_end["level"]
        if last and ref_gs:
            def accept(L: Live) -> bool:
                return L.st.action == ACT_JUMBO_STAR_CUTSCENE
        else:
            def accept(L: Live, ws: int = want_stars, wl: int = want_level) -> bool:
                return L.st.stars >= ws and L.st.level == wl
        vid = f"V{v['idx'] + 1:03d}"
        rec: Dict[str, Any] = {"visit": vid, "level": v["level"], "mode": None}
        entry_rel = v["entry_f"] - cur_b

        live.run(seg[:entry_rel])
        rec["entry_rng"], rec["base_entry_rng"] = hex(live.st.rng), hex(v["entry_rng"])
        rec["entry_rng_delta_calls"] = signed_delta(live.st.rng, v["entry_rng"])
        hit = run_until(live, seg[entry_rel:], accept)
        if hit is not None and accept(live) or (hit is not None and last):
            rec["mode"] = "exact_freewheel"
        else:
            fixed = False
            if "T1" in tiers:
                r1 = forward_absorb(live, csnap, seg, accept, ref_trace=ref_trace, window=absorb_window,
                                    max_evals=max_evals, max_seconds=tier_seconds)
                rec["t1"] = {k: r1.get(k) for k in ("ok", "mode", "label", "first_div", "evals", "reason")}
                if r1["ok"]:
                    for idx, t in r1["edits"]:
                        cand[cur_b + shift + idx] = _pad(t)
                    rec["mode"] = "absorb_freewheel"
                    out["tiers_used"].append("T1")
                    fixed = True
            if not fixed and "T2" in tiers and entry_rel > 0 and rec["entry_rng_delta_calls"] not in (0, None):
                r2 = backward_spread(live, csnap, seg[:entry_rel], [v["entry_rng"]],
                                     max_sites=max_sites, max_seconds=tier_seconds)
                rec["t2"] = {k: r2.get(k) for k in ("ok", "mined_sites", "needed_calls", "reachable_1site",
                                                      "solution", "reason")}
                if r2["ok"]:
                    seg2 = list(r2["edited"]) + list(seg[entry_rel:])
                    live.load(csnap)
                    if run_until(live, seg2, accept) is not None:
                        cand[cur_b + shift:cur_b + shift + entry_rel] = r2["edited"]
                        rec["mode"] = "backward_spread"
                        out["tiers_used"].append("T2")
                        fixed = True
                    elif "T1" in tiers:
                        r1 = forward_absorb(live, csnap, seg2, accept, ref_trace=ref_trace,
                                            window=absorb_window, max_evals=max_evals, max_seconds=tier_seconds)
                        if r1["ok"]:
                            cand[cur_b + shift:cur_b + shift + entry_rel] = r2["edited"]
                            for idx, t in r1["edits"]:
                                cand[cur_b + shift + idx] = _pad(t)
                            rec["mode"] = "backward_spread+absorb"
                            out["tiers_used"] += ["T2", "T1"]
                            fixed = True
            if not fixed:
                rec["mode"] = "blocked"
                fd = (rec.get("t1") or {}).get("first_div")
                rec["t3_seed_frame"] = cur_b + shift + (fd if fd is not None else entry_rel)
                out["visits"].append(rec)
                out["blocked"] = rec
                log(f"    {vid} L{v['level']}: BLOCKED (entry rng {rec['entry_rng']} vs {rec['base_entry_rng']})")
                return out
            # Re-establish `live` at the (edited) segment end.
            live.load(csnap)
            live.run(cand[cur_b + shift:end_b + shift])
        log(f"    {vid} L{v['level']}: {rec['mode']}")
        out["visits"].append(rec)
        cur_b = end_b
    out["ok"] = True
    out["pads"] = cand
    out["tiers_used"] = sorted(set(out["tiers_used"]))
    return out
