#!/usr/bin/env python3
"""Batch verifier and summary table generator for 100-coin Known-Route & Route-Free runs.

Verifies every candidate .m64 live in SM64 US WASM against runs/coin100_m64/manifest.json
and inspects run stats/cells for peak coins, stars, TTC speed mode, and frame deltas.

Usage:
  /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python3 tools/coin100_verify.py --scan
  /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python3 tools/coin100_verify.py --run-dir wf runs/coin100_wf_explore_v3
"""
import argparse
import ctypes
import glob
import json
import os
import struct
import sys

BASE_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE_DIR, "tools/jp_port"))

from sm64_binds import GamePad, SM64GameGenerator
from jp_core import (
    JP,
    MARIO_numCoins,
    MARIO_numStars,
    SAVE_FILE_COURSE_STARS,
    US,
    FastState,
    load_m64,
    read_i16,
)

MANIFEST_PATH = os.path.join(BASE_DIR, "runs/coin100_m64/manifest.json")
COURSE_ORDER = ["wf", "bbh", "ssl", "jrb", "sl", "ttc"]


def read_u8(base: int, addr: int) -> int:
    return ctypes.c_uint8.from_address(base + addr).value


def read_course_stars(st: FastState, course_1based: int) -> int:
    return read_u8(st.base, st.A["gSaveBuffer"] + SAVE_FILE_COURSE_STARS + (course_1based - 1))


def read_coins(st: FastState) -> int:
    return read_i16(st.base, st.A["gMarioStates"] + MARIO_numCoins)


def read_stars(st: FastState) -> int:
    return read_i16(st.base, st.A["gMarioStates"] + MARIO_numStars)


def inspect_cells(run_dir: str, info: dict) -> dict:
    lv = info["level"]
    sb = info["stars_before"]
    max_coins = 0
    max_stars = sb
    max_reds = 0
    in_course_cells = 0
    coins_100_cells = 0
    sigs = set()
    ttc_speeds = set()
    cells_path = os.path.join(run_dir, "cells.jsonl")
    if not os.path.exists(cells_path):
        return {}
    with open(cells_path) as fp:
        for line in fp:
            r = json.loads(line)
            kd = {(a, b): c for a, b, c in r["key"]}
            zone = kd.get((0, 0), 0)
            stars = kd.get((0, 2), 0)
            if (zone >> 8) == lv and stars >= sb:
                in_course_cells += 1
                c_exact = 0
                c_bin = 0
                for a, b, c in r["key"]:
                    if a >= 5 and b == 9:
                        c_exact = max(c_exact, c)
                    elif a >= 5 and b == 5:
                        c_bin = max(c_bin, c)
                    elif a >= 5 and b == 4:
                        max_reds = max(max_reds, c)
                    elif a >= 5 and b == 10 and c != 0:
                        sigs.add(c)
                    elif a >= 5 and b == 7 and lv == 14:
                        ttc_speeds.add(c)
                c = c_exact if c_exact > 0 else c_bin
                if c > max_coins:
                    max_coins = c
                if c >= 100:
                    coins_100_cells += 1
                if stars > max_stars:
                    max_stars = stars
    return {
        "in_course_cells": in_course_cells,
        "max_coins": max_coins,
        "coins_100_cells": coins_100_cells,
        "max_stars": max_stars,
        "max_reds": max_reds,
        "sigs": len(sigs),
        "ttc_speeds": sorted(ttc_speeds),
    }


def verify_m64(gen: SM64GameGenerator, addr: dict, info: dict, m64_path: str) -> dict:
    hdr, pads = load_m64(m64_path)
    if len(hdr) < 0x400 or hdr[:4] != b"M64\x1a":
        raw = open(m64_path, "rb").read()
        pads = [GamePad(*struct.unpack_from(">Hbb", raw, i * 4)) for i in range(len(raw) // 4)]
        hdr_ver = "raw"
    else:
        country = struct.unpack_from("<H", hdr, 0xE8)[0]
        hdr_ver = "jp" if country == 0x004A else ("us" if country == 0x0045 else f"0x{country:04x}")

    game = gen.create_game()
    st = FastState(game, addr)

    entry_f = info["entry_frame"]
    course = info["course"]
    comp_idx = info["companion_star_idx"]
    stars_before = info["stars_before"]

    peak_coins = 0
    first_100c_frame = None
    star_100c_frame = None
    comp_star_frame = None
    first_other_star_frame = None
    other_stars_collected = {}
    hub_exit_frame = None
    entered_course = False
    entry_cs = None
    ttc_speed_seen = set()

    for f, pad in enumerate(pads, 1):
        game.step_game(pad)
        lv = int(st.level)
        if f == entry_f:
            entry_cs = int(read_course_stars(st, course))
        if lv == info["level"]:
            entered_course = True
            if info["level"] == 14 and f >= entry_f:
                ttc_speed_seen.add(int(st.ttc_speed))
            c = int(read_coins(st))
            if c > peak_coins:
                peak_coins = c
            if c >= 100 and first_100c_frame is None:
                first_100c_frame = f
        cs = int(read_course_stars(st, course))
        if f >= entry_f and entry_cs is not None:
            new_bits = cs & ~entry_cs
            for b in range(6):
                if (new_bits & (1 << b)) and b not in other_stars_collected:
                    other_stars_collected[b] = f
                    if first_other_star_frame is None:
                        first_other_star_frame = f
        if (cs & 0x40) and star_100c_frame is None:
            star_100c_frame = f
        if (cs & (1 << comp_idx)) and comp_star_frame is None:
            comp_star_frame = f
        if entered_course and star_100c_frame is not None and lv in (6, 26) and hub_exit_frame is None:
            hub_exit_frame = f

    final_stars = int(read_stars(st))
    final_cs = int(read_course_stars(st, course))
    ok_100c = (final_cs & 0x40) != 0 and peak_coins >= 100
    ok_comp = (final_cs & (1 << comp_idx)) != 0
    ok_2star = ok_100c and (final_stars >= stars_before + 2)
    ok_100c_first = ok_100c and (first_other_star_frame is None or star_100c_frame < first_other_star_frame)
    return {
        "m64": m64_path,
        "hdr": hdr_ver,
        "frames": len(pads),
        "ref_frames": info["visit_m64_frames"],
        "delta": len(pads) - info["visit_m64_frames"],
        "peak_coins": peak_coins,
        "first_100c_frame": first_100c_frame,
        "star_100c_frame": star_100c_frame,
        "ref_100c_frame": info["star_frames"]["6"][0],
        "comp_star_frame": comp_star_frame,
        "other_stars": other_stars_collected,
        "hub_exit_frame": hub_exit_frame,
        "final_stars": final_stars,
        "stars_before": stars_before,
        "pass_100c": ok_100c,
        "pass_100c_first": ok_100c_first,
        "pass_2star": ok_2star,
        "pass_exact": ok_100c and ok_comp and ok_100c_first,
        "ttc_speed": sorted(ttc_speed_seen),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--run-dir", nargs=2, metavar=("SLUG", "DIR"), action="append", default=[])
    ap.add_argument("--manifest", default=MANIFEST_PATH)
    args = ap.parse_args()

    with open(args.manifest) as fp:
        manifest = json.load(fp)
    ver = manifest["version"]
    rom = manifest["rom"]
    addr = JP if ver == "jp" else US
    gen = SM64GameGenerator.from_file(rom)

    for slug, run_dir in args.run_dir:
        info = manifest["courses"][slug]
        st = json.load(open(os.path.join(run_dir, "stats.json")))
        cell_info = inspect_cells(run_dir, info)
        m64 = None
        for cand in ["fastest.m64", "best.m64"]:
            p = os.path.join(run_dir, cand)
            if os.path.exists(p):
                m64 = p
                break
        v = verify_m64(gen, addr, info, m64) if m64 else {}
        sp = st.get("speed")
        sp_info = ""
        if sp:
            ms = sp.get("milestones", [])[-3:]
            ms_s = [(m["name"], m["saved_frames"]) for m in ms]
            sp_info = f" saved={sp.get('saved_frames', 0):+d}f rk_fast={sp.get('route_keys_faster',0)}/{sp.get('route_keys',0)} last_ms={ms_s}"
        print(
            f"[{slug.upper():3s}] {os.path.basename(run_dir):28s} t={st.get('elapsed_s',0):5.1f}s "
            f"cells={cell_info.get('in_course_cells',0)}/{st.get('cells',0)} "
            f"archive_max={cell_info.get('max_coins',0)}c/{cell_info.get('max_stars',0)}* (100c_cells={cell_info.get('coins_100_cells',0)}, sigs={cell_info.get('sigs',0)}) "
            f"| m64: {v.get('frames',0)}f (d={v.get('delta',0):+d}) peak={v.get('peak_coins',0)}c "
            f"100c={v.get('star_100c_frame')} other={v.get('other_stars')} exit={v.get('hub_exit_frame')} "
            f"100C_FIRST={v.get('pass_100c_first')} PASS_100C={v.get('pass_100c')} PASS_2STAR={v.get('pass_2star')} PASS_EXACT={v.get('pass_exact')} "
            f"ttc={v.get('ttc_speed')}{sp_info}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
