#!/usr/bin/env python3
"""EEPROM-save lag eliminator (`vi_save_skip.py`): 0-input-frame deterministic VI cuts.

Every `save_file_do_save()` (sm64 `save_file.c`) blocks the game thread on `osEepromLongWrite`
(14 blocks x 12 ms for the save file, +8 blocks when `gMainMenuDataModified`).  On deterministic
`libmupen64plus` (`vi_scorer.py`) that is ONE input frame costing 11..18 VIs instead of 2
(+9..+16 lag VIs), with zero effect on game state.  TASVideos `7310M` never pays it: on every
normal course exit it scrolls the course-complete menu to "Continue, Don't Save"
(`MENU_OPT_CONTINUE_DONT_SAVE`), and answers "No" to the `DIALOG_013/014` "save?" prompt after
no-exit stars (100-coin stars, Toad/MIPS stars, Bowser keys).  Movies produced by A-mashing
(`jp_core.save_menu_mash_pad`, searched 100c visits) pick "Save & Continue" / "Yes" instead.

This tool finds every save in a movie (WASM `gSaveFileModified 1 -> 0`), classifies it:

  menu_save_continue  avoidable   course-complete menu closed on option 1
  dialog_yes          avoidable   DIALOG_013/014 answered Yes
  menu_save_quit      structural  Save & Quit warp (7310M uses it twice) - never touched
  forced              structural  cap-switch cutscene save etc. - never touched

and rewrites ONLY the stick on 1..3 already-existing menu/dialog frames (buttons untouched, frame
count unchanged) so the cursor lands on the no-save option.  Mario is time-stopped in
`ACT_EXIT_LAND_SAVE_DIALOG` / the star dance on those frames, so the stick is otherwise dead.

Acceptance (all enforced, zero RAM edits):
  1. the targeted save no longer happens, no new save appears;
  2. full-movie WASM replay is gameplay bit-exact on EVERY frame after each edit window
     (whole `MarioState`, RNG, `gGlobalTimer`, level/area, `cf`) and at the movie end;
  3. optional `--score`: deterministic mupen trace of base + result (same pool) -> exact
     per-visit VI deltas, `gt_alignment_ok`, `"deterministic": true`.
The caller must still Frame-0 verify the output (`venturi_cli.py verify ... --expect-stars N`).

Usage:
  vi_save_skip.py scan  --m64 F.m64 --rom jp [--json out.json]
  vi_save_skip.py apply --m64 F.m64 --rom jp --out OUT.m64 [--score] [--only V004,V016] [--json out.json]
  vi_save_skip.py self-test
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import struct
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

THIS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(THIS_DIR / "jp_port"))
sys.path.insert(0, str(THIS_DIR / "gpu_matrix"))
sys.path.insert(0, str(THIS_DIR))

# WASM linear-memory addresses (`sm64-port/build/{us,jp}_web_headless/sm64.map`), same build the
# `jp_core.US/JP` tables come from.  `scan` self-checks them (see `_check_symbols`).
SYMS = {
    "us": {"gSaveOptSelectIndex": 0xB0975A, "gSaveFileModified": 0xBBD4B6, "gMainMenuDataModified": 0xBBD4B7,
           "gMenuHoldKeyIndex": 0xB09FDF},
    "jp": {"gSaveOptSelectIndex": 0xA9E49A, "gSaveFileModified": 0xB501F6, "gMainMenuDataModified": 0xB501F7,
           "gMenuHoldKeyIndex": 0xA9ED1F},
}
MARIO_STATE_BYTES = 0xC4          # sizeof(struct MarioState) prefix compared bit-exactly
MENU_OPT_SAVE_AND_CONTINUE, MENU_OPT_SAVE_AND_QUIT, MENU_OPT_CONTINUE_DONT_SAVE = 1, 2, 3
SAVE_DIALOGS = (13, 14)           # DIALOG_013 (100-coin star) / DIALOG_014 (other no-exit stars, keys)
STICK_FULL = 127                  # |rawStick| > 60 is one menu scroll edge
# Deterministic mupen cost of one save frame (measured, US+JP 120*): file only 11..12 VIs, file + main-menu
# data 17..18 VIs; a normal frame is 2.
EST_LAG_FILE, EST_LAG_FILE_AND_MENU = 9, 15   # floor: measured saves cost +9..+16 lag VIs each

AVOIDABLE = ("menu_save_continue", "dialog_yes")
# `_stick_patterns("menu_save_continue")` indices that leave `gMenuHoldKeyIndex == 0` when the menu closes.
MENU_CLEAN_PATTERNS = (0, 1, 2)


def menu_scroll(line: int, hold: int, timer: int, index: int, lo: int, hi: int) -> Tuple[int, int, int]:
    """One `handle_menu_scrolling` call (ingame_menu.c): `index` is 2 for down / right, 1 for up / left,
    0 for a centred stick (|raw| <= 60).  The cursor moves only on an edge against the latch
    `gMenuHoldKeyIndex`, and the latch survives between menus.  Returns (line, hold, timer)."""
    edge = (index ^ hold) & index
    if edge == 2 and line != hi:
        line += 1
    if edge == 1 and line != lo:
        line -= 1
    if timer == 10:
        timer, hold = 8, 0
    else:
        timer, hold = timer + 1, index
    if (index & 3) == 0:
        timer = 0
    return line, hold, timer


def _stick_patterns(kind: str) -> List[List[Tuple[int, Optional[int], Optional[int]]]]:
    """Candidate stick overlays, as (frame offset, stick_x, stick_y); `None` keeps the movie's value.

    menu: offsets are relative to the menu-closing A/START frame `fa`.  The cursor starts on option 1
    and needs two fresh "down" edges (`handle_menu_scrolling`: an edge = down now, not-down last frame)
    to reach option 3; the scroll runs before the A check inside the same `render_save_confirmation`
    call, so the second edge may sit on `fa` itself.
    dialog: offsets are relative to the save frame; one fresh "right" edge moves Yes -> No."""
    if kind == "menu_save_continue":
        # Latch-clean patterns first (see `MENU_CLEAN_PATTERNS`): both edges before `fa` and a neutral
        # Y on `fa` itself, so the scroll that still runs on the closing frame leaves
        # `gMenuHoldKeyIndex = 0`.  The legacy patterns put the second "down" on `fa`; the menu then
        # closes with the latch stuck at 2, and nothing clears it until the next
        # `handle_menu_scrolling` call (the act selector, a pause menu, a dialog choice).  A
        # `DIALOG_013/014` prompt met before any of those has ONE scrollable frame (A-mash closes
        # the last page on the next), and "right" is the same index 2: `(2 ^ 2) & 2 == 0`, no
        # edge, the cursor stays on Yes.  That is exactly how the last 3/67 JP saves survived
        # v135: two Toad stars and the BitS red-coin star, each reached from a course exit with
        # no act selector in between (the castle, a Bowser stage).
        return [
            [(-4, 0, 0), (-3, 0, -STICK_FULL), (-2, 0, 0), (-1, 0, -STICK_FULL), (0, None, 0)],
            [(-5, 0, 0), (-4, 0, -STICK_FULL), (-3, 0, 0), (-2, 0, -STICK_FULL), (-1, None, 0), (0, None, 0)],
            [(-6, 0, 0), (-5, 0, -STICK_FULL), (-4, 0, 0), (-3, 0, -STICK_FULL), (-2, None, 0), (-1, None, 0), (0, None, 0)],
            [(-3, 0, 0), (-2, 0, -STICK_FULL), (-1, 0, 0), (0, None, -STICK_FULL)],
            [(-3, 0, 0), (-2, 0, -STICK_FULL), (-1, 0, 0), (0, 0, -STICK_FULL)],
        ]
    if kind == "menu_latch":
        # Not a save: a course-complete menu the movie itself already closes on "Continue, Don't
        # Save", but with its last "down" on the closing frame `fa` (latch left at 2).  Re-enter
        # the same choice with both edges before `fa` and release the stick on it.
        quiet = lambda a, b: [(-k, None, 0) for k in range(a, b, -1)]
        return [
            quiet(9, 4) + [(-4, 0, 0), (-3, 0, -STICK_FULL), (-2, 0, 0), (-1, 0, -STICK_FULL), (0, None, 0)],
            quiet(10, 5) + [(-5, 0, 0), (-4, 0, -STICK_FULL), (-3, 0, 0), (-2, 0, -STICK_FULL), (-1, None, 0), (0, None, 0)],
        ]
    if kind == "dialog_yes":
        pats = []
        for back in (1, 2, 3, 4, 5, 6, 8, 10, 12, 16, 20):
            pats.append([(-back - 1, 0, None), (-back, STICK_FULL, None)])
        return pats
    return []


# ---------------------------------------------------------------------------
# WASM replay
# ---------------------------------------------------------------------------

def _load_pads(m64: str):
    import jp_core as jc
    hdr, pads = jc.load_m64(m64)
    return hdr, [(p.button & 0xFFFF, int(p.stick_x), int(p.stick_y)) for p in pads]


def _write_m64(path: str, hdr: bytes, pads: Sequence[Tuple[int, int, int]]) -> None:
    """Same header (frame/VI counts untouched: the edit never changes the frame count), new input body."""
    body = b"".join(struct.pack(">Hbb", b & 0xFFFF, sx, sy) for b, sx, sy in pads)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fp:
        fp.write(hdr[:0x400])
        fp.write(body)


def replay(rom: str, pads: Sequence[Tuple[int, int, int]], *, want_fp: bool = True) -> Dict[str, Any]:
    """One Frame-0 WASM replay.  Returns per-frame gameplay fingerprints + every save event."""
    import jp_core as jc
    from sm64_binds import SM64GameGenerator, GamePad
    A = jc.JP if rom == "jp" else jc.US
    S = SYMS[rom]
    g = SM64GameGenerator.from_file(jc.JP_ROM if rom == "jp" else jc.US_ROM).create_game()
    st = jc.FastState(g, A)
    a_ms, a_rng, a_gt = A["gMarioStates"], A["gRandomSeed16"], A["gGlobalTimer"]
    a_lv, a_ar, a_cf = A["gCurrLevelNum"], A["gCurrAreaIndex"], A["sSelectionFlags"]
    a_soi, a_sfm, a_mmm = S["gSaveOptSelectIndex"], S["gSaveFileModified"], S["gMainMenuDataModified"]
    a_dlg, a_line, a_hold = A["gDialogID"], A["gDialogLineNum"], S["gMenuHoldKeyIndex"]
    sat = ctypes.string_at
    fps: List[bytes] = []
    events: List[Dict[str, Any]] = []
    psfm = pmmm = psoi = 0
    phold, pdlg = 0, -1
    latch = (-1, 0)            # (frame, value) of the last change of gMenuHoldKeyIndex
    latch_at_open = (-1, 0)    # the latch when the current dialog opened: what its first scroll frame meets
    menu_close: Optional[Tuple[int, int]] = None   # (frame, option) of the last course-complete menu close
    ever_modified = False
    max_stars = 0
    for f, (b, sx, sy) in enumerate(pads):
        g.step_game(GamePad(b, sx, sy))
        if f % 4096 == 0:
            st.refresh_base()
        base = st.base
        if want_fp:
            fps.append(sat(base + a_ms, MARIO_STATE_BYTES) + sat(base + a_rng, 2) + sat(base + a_gt, 4)
                       + sat(base + a_lv, 2) + sat(base + a_ar, 2) + sat(base + a_cf, 2))
        sfm = jc.read_i8(base, a_sfm)
        mmm = jc.read_i8(base, a_mmm)
        soi = jc.read_i16(base, a_soi)
        if soi != psoi and soi != 0:
            menu_close = (f, soi)
        if sfm:
            ever_modified = True
        hold, dlg_now = jc.read_i8(base, a_hold), jc.read_i16(base, a_dlg)
        if dlg_now != pdlg and dlg_now >= 0:
            latch_at_open = latch
        if hold != phold:
            latch = (f, hold)
        phold, pdlg = hold, dlg_now
        saved_file, saved_menu = (psfm == 1 and sfm == 0), (pmmm == 1 and mmm == 0)
        if saved_file or saved_menu:
            dlg = dlg_now
            if menu_close and f - menu_close[0] <= 8 and soi in (MENU_OPT_SAVE_AND_CONTINUE, MENU_OPT_SAVE_AND_QUIT):
                kind = "menu_save_continue" if soi == MENU_OPT_SAVE_AND_CONTINUE else "menu_save_quit"
                anchor = menu_close[0]
            elif dlg in SAVE_DIALOGS:
                kind, anchor = "dialog_yes", f
            else:
                kind, anchor = "forced", f
            events.append({"frame": f, "kind": kind, "anchor": anchor, "dialog": dlg, "option": soi,
                           "line": jc.read_i8(base, a_line), "file": saved_file, "menu_data": saved_menu,
                           "level": st.level, "stars": st.stars, "action": hex(st.action),
                           "stale_hold": latch_at_open[1] if kind == "dialog_yes" else 0,
                           "stale_hold_from": latch_at_open[0] if kind == "dialog_yes" else -1,
                           "est_lag_vis": EST_LAG_FILE_AND_MENU if (saved_file and saved_menu) else EST_LAG_FILE})
        psfm, pmmm, psoi = sfm, mmm, soi
        s = st.stars
        if s > max_stars:
            max_stars = s
    end = {"rng": st.rng, "gt": st.gt, "stars": st.stars, "max_stars": max_stars, "level": st.level,
           "cf": st.camera_selection_flags, "pos": [round(x, 3) for x in st.pos]}
    return {"fp": fps, "events": events, "end": end, "ever_modified": ever_modified, "n": len(pads)}


def _check_symbols(res: Dict[str, Any]) -> None:
    if res["end"]["max_stars"] > 0 and not res["ever_modified"]:
        raise RuntimeError("gSaveFileModified never became 1 although stars were collected: the SYMS "
                           "addresses do not match this WASM build (re-derive from sm64.map)")


# ---------------------------------------------------------------------------
# Edit synthesis + verification loop
# ---------------------------------------------------------------------------

def overlay(pads: List[Tuple[int, int, int]], anchor: int, pattern) -> Tuple[int, int]:
    """Apply a stick pattern in place; returns the touched (first, last) frame."""
    lo, hi = None, None
    for off, sx, sy in pattern:
        f = anchor + off
        if f < 0 or f >= len(pads):
            raise IndexError(f)
        b, ox, oy = pads[f]
        pads[f] = (b, ox if sx is None else sx, oy if sy is None else sy)
        lo = f if lo is None else min(lo, f)
        hi = f if hi is None else max(hi, f)
    return lo, hi


def first_divergence(fp_a: List[bytes], fp_b: List[bytes], windows: List[Tuple[int, int]], settle: int = 3) -> Optional[int]:
    """First frame whose gameplay fingerprint differs, ignoring each edit window (+`settle` frames:
    `MarioState.intendedMag/Yaw/input` are recomputed from the stick every frame)."""
    skip = bytearray(len(fp_a))
    for lo, hi in windows:
        for f in range(max(0, lo), min(len(skip), hi + settle + 1)):
            skip[f] = 1
    for f in range(len(fp_a)):
        if not skip[f] and fp_a[f] != fp_b[f]:
            return f
    return None


def latch_release_targets(failed: List[Dict[str, Any]], have: set) -> List[Dict[str, Any]]:
    """Pseudo-targets (`menu_latch`) for failed prompts whose latch was left by a menu that is not
    one of our edits: the movie's own "Continue, Don't Save" with "down" on its closing frame."""
    out = []
    for e in failed:
        src = e.get("stale_hold_from", -1)
        if e.get("stale_hold") == 2 and src >= 0 and src not in have and all(x["frame"] != src for x in out):
            out.append({"frame": src, "kind": "menu_latch", "anchor": src, "dialog": -1, "option": 3, "line": 3,
                        "file": False, "menu_data": False, "level": e["level"], "stars": e["stars"],
                        "action": "", "est_lag_vis": 0, "releases": e["frame"]})
    return out


def solve(rom: str, pads: List[Tuple[int, int, int]], *, only_frames: Optional[set] = None,
          max_rounds: int = 16, log=print) -> Dict[str, Any]:
    """Pick a stick pattern for every avoidable save so the whole movie stays gameplay bit-exact.

    A prompt that fails only because an untargeted earlier menu left `gMenuHoldKeyIndex` stuck gets
    one more pass with that menu added as a `menu_latch` pseudo-target."""
    base = replay(rom, pads)
    _check_symbols(base)
    extra: List[Dict[str, Any]] = []
    while True:
        sol = _solve(rom, pads, base, extra, only_frames, max_rounds, log)
        more = latch_release_targets(sol["failed"], {e["frame"] for e in extra})
        if not more:
            return sol
        log(f"  latch release: {len(more)} earlier menu(s) left gMenuHoldKeyIndex stuck "
            f"(closing frames {[e['frame'] for e in more]}) -> retry with them released")
        extra += more


def _solve(rom: str, pads: List[Tuple[int, int, int]], base: Dict[str, Any], extra: List[Dict[str, Any]],
           only_frames: Optional[set], max_rounds: int, log) -> Dict[str, Any]:
    targets = [e for e in base["events"] if e["kind"] in AVOIDABLE and (only_frames is None or e["frame"] in only_frames)]
    keep = {e["frame"] for e in base["events"]} - {e["frame"] for e in targets}
    targets = sorted(targets + extra, key=lambda e: e["frame"])
    choice = {e["frame"]: 0 for e in targets}          # pattern index per target; -1 = given up
    npat = {e["frame"]: len(_stick_patterns(e["kind"])) for e in targets}
    out_pads, windows, res = list(pads), [], base
    for rnd in range(max_rounds):
        out_pads, windows, win_of = list(pads), [], {}
        for e in targets:
            ci = choice[e["frame"]]
            if ci < 0:
                continue
            w = overlay(out_pads, e["anchor"], _stick_patterns(e["kind"])[ci])
            windows.append(w)
            win_of[e["frame"]] = w
        res = replay(rom, out_pads)
        bad: set = set()
        new_saves = {x["frame"] for x in res["events"]}
        still = {x["frame"]: x for x in res["events"]}
        for e in targets:                                # 1. targeted save must be gone
            if choice[e["frame"]] >= 0 and e["frame"] in new_saves:
                # A prompt that met a stuck latch cannot be fixed at the prompt: blame the edit that
                # left it (an earlier menu closed by a legacy pattern), if it is one of ours.
                src = still[e["frame"]].get("stale_hold_from", -1) if still[e["frame"]].get("stale_hold") else -1
                owner = [m["frame"] for m in targets if choice[m["frame"]] >= 0 and m["frame"] != e["frame"]
                         and win_of[m["frame"]][0] <= src <= win_of[m["frame"]][1]]
                bad.add(owner[0] if owner else e["frame"])
        extra = new_saves - keep - {e["frame"] for e in targets}
        div = first_divergence(base["fp"], res["fp"], windows)
        for f in sorted(extra) + ([div] if div is not None else []):   # 2. blame the latest edit before it
            prior = [e["frame"] for e in targets if choice[e["frame"]] >= 0 and win_of[e["frame"]][0] <= f]
            if prior:
                bad.add(max(prior))
        if not bad and res["end"] == base["end"]:
            break
        if not bad:                                      # end-state differs without a located cause
            raise RuntimeError(f"end state differs with no divergence located: {base['end']} vs {res['end']}")
        for fr in bad:
            choice[fr] = choice[fr] + 1 if choice[fr] + 1 < npat[fr] else -1
        log(f"  round {rnd}: {len(bad)} edit(s) rejected (div={div}, extra_saves={sorted(extra)[:4]}) -> retry")
    else:
        raise RuntimeError("no consistent edit set found within max_rounds")
    applied = [dict(e, pattern=choice[e["frame"]], window=list(win_of[e["frame"]])) for e in targets if choice[e["frame"]] >= 0]
    # A failed prompt is reported as the final replay saw it (its latch diagnosis included).
    failed = [still.get(e["frame"], e) for e in targets if choice[e["frame"]] < 0 and e["kind"] != "menu_latch"]
    return {"base": base, "result": res, "pads": out_pads, "applied": applied, "failed": failed,
            "kept": [e for e in base["events"] if e["frame"] in keep]}


# ---------------------------------------------------------------------------
# Reporting / mupen scoring
# ---------------------------------------------------------------------------

def _visit_table(rom: str, m64: str) -> List[Dict[str, Any]]:
    import segment_db as sdb
    visits, _ = sdb.extract_visit_boundaries(rom, m64)
    return visits


def _visit_of(visits: List[Dict[str, Any]], frame: int) -> str:
    for v in visits:
        f0 = int(v.get("start_f", v.get("start_frame", -1)))
        f1 = int(v.get("end_f", v.get("end_frame", -1)))
        if f0 <= frame < f1:
            return f"{v.get('visit_id', v.get('visit', '?'))}:{v.get('course', '?')}"
    return "?"


def mupen_pair(rom: str, base_m64: str, new_m64: str) -> Dict[str, Any]:
    """Deterministic mupen trace of base + result in one pool -> exact per-frame VI deltas."""
    import vi_scorer as vs
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(2) as ex:
        fa = ex.submit(vs.mupen_trace, base_m64, rom)
        fb = ex.submit(vs.mupen_trace, new_m64, rom)
        ta, tb = fa.result(), fb.result()
    lead, n = ta["lead"], ta["n_frames"]
    va, vb = ta["vi"], tb["vi"]

    def at(v, f):                                       # same convention as vi_scorer.score_movie
        return int(v[min(f + lead, len(v) - 1)])
    tot_a, tot_b = at(va, n) - at(va, 0), at(vb, n) - at(vb, 0)

    def gt_ok_of(t):
        return int(t["gt"][n + lead - 1] - t["gt"][lead + 1000]) == (n - 1 - 1000) if n > 2000 else None
    gt_ok = gt_ok_of(ta) and gt_ok_of(tb)
    per_frame = []
    for f in range(n):
        da, db = at(va, f + 1) - at(va, f), at(vb, f + 1) - at(vb, f)
        if da != db:
            per_frame.append((f, da, db))
    return {"base_vis": tot_a, "new_vis": tot_b, "delta_vis": tot_b - tot_a, "gt_alignment_ok": bool(gt_ok),
            "deterministic": not (ta["randomize_interrupt"] or tb["randomize_interrupt"]),
            "changed_frames": per_frame, "elapsed_s": [ta["elapsed_s"], tb["elapsed_s"]]}


def _fmt_event(e: Dict[str, Any], vis: str) -> str:
    what = ("file+menu" if e["file"] and e["menu_data"] else "file" if e["file"] else "menu")
    return (f"  f{e['frame']:>6} {vis:<12} {e['kind']:<19} {what:<9} stars={e['stars']:<3} "
            f"dlg={e['dialog']:<3} opt={e['option']} est_lag=+{e['est_lag_vis']}")


def cmd_scan(args) -> int:
    hdr, pads = _load_pads(args.m64)
    res = replay(args.rom, pads, want_fp=False)
    _check_symbols(res)
    visits = _visit_table(args.rom, args.m64) if not args.no_visits else []
    avoid = [e for e in res["events"] if e["kind"] in AVOIDABLE]
    for e in res["events"]:
        e["visit"] = _visit_of(visits, e["frame"])
        print(_fmt_event(e, e["visit"]))
    est = sum(e["est_lag_vis"] for e in avoid)
    print(f"{len(res['events'])} save(s): {len(avoid)} avoidable (est -{est} VIs at 0 input frames), "
          f"{len(res['events']) - len(avoid)} structural (Save & Quit warps / forced cutscene saves)")
    if args.json:
        Path(args.json).write_text(json.dumps({"m64": args.m64, "rom": args.rom, "events": res["events"],
                                               "avoidable": len(avoid), "est_delta_vis": -est, "end": res["end"]}, indent=1))
    return 0


def cmd_apply(args) -> int:
    hdr, pads = _load_pads(args.m64)
    visits = _visit_table(args.rom, args.m64) if not args.no_visits else []
    only = None
    if args.only:
        want = set(args.only.split(","))
        pre = replay(args.rom, pads, want_fp=False)
        only = {e["frame"] for e in pre["events"] if _visit_of(visits, e["frame"]).split(":")[0] in want
                or str(e["frame"]) in want}
    sol = solve(args.rom, pads, only_frames=only)
    for e in sol["applied"]:
        e["visit"] = _visit_of(visits, e["frame"])
        print(_fmt_event(e, e["visit"]) + f"  -> pattern {e['pattern']} @f{e['window'][0]}..{e['window'][1]}")
    for e in sol["failed"]:
        why = ""
        if e.get("stale_hold"):
            why = (f" [gMenuHoldKeyIndex stuck at {e['stale_hold']} since f{e['stale_hold_from']}: the prompt's "
                   f"only scroll frame sees no edge; clear the latch at that earlier menu]")
        print(_fmt_event(e, _visit_of(visits, e["frame"])) + "  -> NO bit-exact pattern (left untouched)" + why)
    for e in sol["kept"]:
        print(_fmt_event(e, _visit_of(visits, e["frame"])) + "  (structural, untouched)")
    est = sum(e["est_lag_vis"] for e in sol["applied"])
    saves = [e for e in sol["applied"] if e["kind"] in AVOIDABLE]
    changed = sum(1 for a, b in zip(pads, sol["pads"]) if a != b)
    btn_changed = sum(1 for a, b in zip(pads, sol["pads"]) if a[0] != b[0])
    assert btn_changed == 0 and len(pads) == len(sol["pads"])
    _write_m64(args.out, hdr, sol["pads"])
    print(f"applied {len(saves)}/{len(saves) + len(sol['failed'])} avoidable saves"
          f"{' (+%d latch release)' % (len(sol['applied']) - len(saves)) if len(saves) != len(sol['applied']) else ''}; "
          f"{changed} stick frames rewritten, 0 buttons, 0 frames added; est -{est} VIs")
    print(f"WASM end state identical: {sol['result']['end']}")
    doc: Dict[str, Any] = {"m64": args.m64, "out": args.out, "rom": args.rom, "applied": sol["applied"],
                           "failed": sol["failed"], "kept": sol["kept"], "stick_frames_rewritten": changed,
                           "frames_added": 0, "est_delta_vis": -est, "end": sol["result"]["end"],
                           "gameplay_bit_exact": True}
    if args.score:
        sc = mupen_pair(args.rom, args.m64, args.out)
        doc["mupen"] = sc
        print(f"mupen (deterministic={sc['deterministic']}, gt_alignment_ok={sc['gt_alignment_ok']}): "
              f"{sc['base_vis']} -> {sc['new_vis']} VIs ({sc['delta_vis']:+d}); "
              f"{len(sc['changed_frames'])} frames changed VI cost")
    if args.json:
        Path(args.json).write_text(json.dumps(doc, indent=1))
    print(f"NEXT: python3 tools/venturi_cli.py verify {args.out} --rom {args.rom} --expect-stars "
          f"{sol['result']['end']['max_stars']}" + (" --expect-grand-star" if sol['result']['end']['max_stars'] >= 120 else ""))
    return 0 if not sol["failed"] else 1


def self_test() -> int:
    """Pure-logic checks (no ROM / emulator needed)."""
    # menu pattern: two fresh down edges before the A frame, buttons untouched, frame count unchanged
    pads = [(0, 5, 5)] * 20
    pads[10] = (0x8000, 7, 9)
    lo, hi = overlay(pads, 10, _stick_patterns("menu_save_continue")[0])
    assert (lo, hi) == (6, 10) and len(pads) == 20
    assert pads[7] == (0, 0, -127) and pads[8] == (0, 0, 0) and pads[9] == (0, 0, -127)
    assert pads[10] == (0x8000, 7, 0) and pads[6] == (0, 0, 0) and pads[5] == (0, 5, 5) and pads[11] == (0, 5, 5)

    def vert(sy):                                       # MENU_SCROLL_VERTICAL index of a raw stick Y
        return (1 if sy > 60 else 0) + (2 if sy < -60 else 0)

    def horiz(sx):                                      # MENU_SCROLL_HORIZONTAL index of a raw stick X
        return (2 if sx > 60 else 0) + (1 if sx < -60 else 0)

    def close_menu(pattern, stale=0):
        """Cursor and latch after the course-complete menu closes on frame 10 under `pattern`."""
        pads = [(0, 0, 0)] * 20
        pads[10] = (0x8000, 0, 0)
        overlay(pads, 10, pattern)
        line, hold, timer = 1, stale, 0
        for _, _, sy in pads[2:11]:                     # the scroll runs on the closing frame too
            line, hold, timer = menu_scroll(line, hold, timer, vert(sy), 1, 3)
        return line, hold

    # every menu pattern reaches "Continue, Don't Save"; the clean ones also release the latch
    pats = _stick_patterns("menu_save_continue")
    for i, pat in enumerate(pats):
        line, hold = close_menu(pat)
        assert line == MENU_OPT_CONTINUE_DONT_SAVE, (i, line)
        assert (hold == 0) == (i in MENU_CLEAN_PATTERNS), (i, hold)
    assert MENU_CLEAN_PATTERNS == (0, 1, 2), "the solver tries the latch-clean patterns first"
    # the v135 failure: a save prompt with ONE scrollable frame right after a menu.  The dialog
    # pattern's "right" is index 2 as well, so a latch stuck at 2 swallows the edge.
    dlg_pat = _stick_patterns("dialog_yes")[0]
    for i, pat in enumerate(pats):
        _, hold = close_menu(pat)
        pads = [(0x1000, 0, 0)] * 30
        overlay(pads, 20, dlg_pat)                      # neutral @18, right @19; only f19 is scrollable
        line, _, _ = menu_scroll(1, hold, 0, horiz(pads[19][1]), 1, 2)
        assert (line == 2) == (i in MENU_CLEAN_PATTERNS), (i, line)   # 2 = "No": the save is skipped
    # latch release: the movie's own don't-save menu (down/up/down, neutral, down/up/down/up, down on
    # the closing frame; JP master f126,315..126,323) ends on option 3 with the latch at 2.  Every
    # `menu_latch` pattern keeps option 3 and releases the latch, without touching a button.
    own = [(0, 0, -128), (0, 0, 127), (0, 0, -128), (0, 0, 0), (0, 0, -128), (0, 0, 127), (0, 0, -128), (0, 0, 127),
           (0x8000, 0, -128)]

    def run_menu(pads):
        line, hold, timer = 1, 0, 0
        for _, _, sy in pads:
            line, hold, timer = menu_scroll(line, hold, timer, vert(sy), 1, 3)
        return line, hold
    assert run_menu(own) == (3, 2)
    for pat in _stick_patterns("menu_latch"):
        pads = [(0, 0, 0)] * 6 + list(own)
        overlay(pads, len(pads) - 1, pat)
        assert run_menu(pads) == (3, 0), run_menu(pads)
        assert pads[-1][0] == 0x8000
    ev = {"frame": 127982, "kind": "dialog_yes", "stale_hold": 2, "stale_hold_from": 126323, "level": 21, "stars": 120}
    rel = latch_release_targets([ev], set())
    assert [(r["frame"], r["kind"], r["releases"]) for r in rel] == [(126323, "menu_latch", 127982)]
    assert latch_release_targets([ev], {126323}) == [] and latch_release_targets([dict(ev, stale_hold=0)], set()) == []
    # dialog pattern: neutral then one right edge, Y untouched
    pads = [(0x1000, 3, 4)] * 30
    lo, hi = overlay(pads, 20, _stick_patterns("dialog_yes")[0])
    assert (lo, hi) == (18, 19) and pads[19] == (0x1000, 127, 4) and pads[18] == (0x1000, 0, 4)
    # divergence finder ignores the edit window (+settle) only
    a = [b"x"] * 10
    b = list(a); b[4] = b"y"
    assert first_divergence(a, b, [(2, 3)], settle=1) is None
    assert first_divergence(a, b, [(0, 1)], settle=1) == 4
    for k in AVOIDABLE:
        assert _stick_patterns(k)
    assert not _stick_patterns("menu_save_quit") and not _stick_patterns("forced")
    assert "menu_latch" not in AVOIDABLE
    print("vi_save_skip self-test: PASS")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("scan", "apply"):
        sp = sub.add_parser(name)
        sp.add_argument("--m64", required=True)
        sp.add_argument("--rom", required=True, choices=("us", "jp"))
        sp.add_argument("--json")
        sp.add_argument("--no-visits", action="store_true", help="skip the segment_db visit labelling pass")
        if name == "apply":
            sp.add_argument("--out", required=True)
            sp.add_argument("--only", help="comma list of visits (V086) or save frames to edit; default all avoidable")
            sp.add_argument("--score", action="store_true", help="deterministic mupen trace of base + result")
    sub.add_parser("self-test")
    args = ap.parse_args(argv)
    if args.cmd == "self-test":
        return self_test()
    return cmd_scan(args) if args.cmd == "scan" else cmd_apply(args)


if __name__ == "__main__":
    sys.exit(main())
