#!/usr/bin/env python3
"""Extract & verify 100-coin entry/visit .m64 slices from 7310M for Known-Route & Route-Free testing.

Usage:
  /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python3 tools/coin100_extract.py
  /workspaces/sm64-combined/sm64-binds/python/.venv/bin/python3 tools/coin100_extract.py --verify-m64 wf runs/coin100_wf_speedup/fastest.m64
"""
import argparse
import ctypes
import json
import os
import struct
import sys

BASE_DIR = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, os.path.join(BASE_DIR, "tools/jp_port"))

from sm64_binds import GamePad, SM64GameGenerator
from jp_core import (
    JP,
    JP_ROM,
    MARIO_numCoins,
    MARIO_numStars,
    SAVE_FILE_COURSE_STARS,
    SAVE_FILE_FLAGS,
    SAVE_FILE_STRIDE,
    US,
    US_M64,
    US_ROM,
    FastState,
    load_m64,
    read_i16,
    read_u32,
)


def read_u8(base: int, addr: int) -> int:
    return ctypes.c_uint8.from_address(base + addr).value

ROUTE_JSON = os.path.join(BASE_DIR, "docs/star120_7310m_route.json")
OUT_DIR = os.path.join(BASE_DIR, "runs/coin100_m64")

# Representative 7310M 100-coin visits (WF, BBH, SSL, JRB, SL, TTC)
COURSES = {
    "wf": 14,
    "bbh": 27,
    "ssl": 57,
    "jrb": 62,
    "sl": 81,
    "ttc": 101,
}


def make_m64_header(template_hdr: bytes, n_frames: int, version: str) -> bytes:
    hdr = bytearray(template_hdr if len(template_hdr) == 0x400 else b"\x00" * 0x400)
    hdr[0:4] = b"M64\x1a"
    struct.pack_into("<I", hdr, 0x04, 3)
    struct.pack_into("<I", hdr, 0x0C, n_frames * 2)
    hdr[0x15] = 1
    struct.pack_into("<I", hdr, 0x18, n_frames)
    hdr[0x1C] = 2
    struct.pack_into("<I", hdr, 0x20, 1)
    if version == "jp":
        struct.pack_into("<I", hdr, 0xE4, 0x4EAA3D0E)
        struct.pack_into("<H", hdr, 0xE8, 0x004A)
    else:
        struct.pack_into("<I", hdr, 0xE4, 0x635A2BFF)
        struct.pack_into("<H", hdr, 0xE8, 0x0045)
    return bytes(hdr)


def save_m64_with_version(path: str, template_hdr: bytes, pads: list, version: str) -> None:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    hdr = make_m64_header(template_hdr, len(pads), version)
    body = b"".join(struct.pack(">Hbb", p.button & 0xFFFF, p.stick_x, p.stick_y) for p in pads)
    tmp = f"{path}.tmp"
    with open(tmp, "wb") as fp:
        fp.write(hdr)
        fp.write(body)
    os.replace(tmp, path)


def read_course_stars(state: FastState, course_1based: int) -> int:
    # gSaveBuffer.files[0][0] (gCurrSaveFileNum=1 -> index 0)
    off = state.A["gSaveBuffer"] + SAVE_FILE_COURSE_STARS + (course_1based - 1)
    return read_u8(state.base, off)


def read_coins(state: FastState) -> int:
    return read_i16(state.base, state.A["gMarioStates"] + MARIO_numCoins)


def read_stars(state: FastState) -> int:
    return read_i16(state.base, state.A["gMarioStates"] + MARIO_numStars)


def read_save_flags(state: FastState) -> int:
    return read_u32(state.base, state.A["gSaveBuffer"] + SAVE_FILE_FLAGS)


def detect_version(hdr: bytes, forced: str | None) -> str:
    if forced:
        return forced
    if len(hdr) >= 0xEA:
        country = struct.unpack_from("<H", hdr, 0xE8)[0]
        if country == 0x004A:
            return "jp"
        if country == 0x0045:
            return "us"
    return "us"


def extract_all(m64_path: str, route_path: str, out_dir: str, rom_path: str | None, version: str | None) -> dict:
    with open(route_path, "r") as fp:
        route = json.load(fp)
    hdr, pads = load_m64(m64_path)
    ver = detect_version(hdr, version)
    rom = rom_path or (JP_ROM if ver == "jp" else US_ROM)
    addr = JP if ver == "jp" else US

    os.makedirs(out_dir, exist_ok=True)
    visits = route["visits"]
    manifest = {"source_m64": m64_path, "version": ver, "rom": rom, "courses": {}}

    # Compute exact truncation points
    slice_points = {}
    for slug, vidx in COURSES.items():
        v = visits[vidx]
        entry_f = int(v["entry_frame"])
        # exit_frame is the last frame inside the course; exit_frame + 1 transitions to Castle hub
        visit_end_f = int(v["exit_frame"]) + 1
        assert entry_f < visit_end_f <= len(pads), f"{slug}: bad frames {entry_f}..{visit_end_f}"
        slice_points[slug] = (v, entry_f, visit_end_f)

    # Replay once in WASM to verify every entry and visit-exit state
    gen = SM64GameGenerator.from_file(rom)
    game = gen.create_game()
    st = FastState(game, addr)

    max_frame = max(end_f for _, _, end_f in slice_points.values())
    watch_frames = {}
    for slug, (v, entry_f, visit_end_f) in slice_points.items():
        watch_frames.setdefault(entry_f, []).append((slug, "entry"))
        watch_frames.setdefault(visit_end_f - 1, []).append((slug, "pre_exit"))
        watch_frames.setdefault(visit_end_f, []).append((slug, "exit"))

    observations = {slug: {} for slug in COURSES}
    peak_coins = {slug: 0 for slug in COURSES}
    star_frames = {slug: {} for slug in COURSES}

    active_visits = []
    for f in range(1, max_frame + 1):
        game.step_game(pads[f - 1])
        for slug, (v, entry_f, visit_end_f) in slice_points.items():
            if entry_f <= f <= visit_end_f:
                c = read_coins(st)
                if c > peak_coins[slug]:
                    peak_coins[slug] = c
                cs = read_course_stars(st, v["course"])
                for sc in v["stars_collected"]:
                    bit = 1 << sc["star_idx"]
                    if (cs & bit) and sc["star_idx"] not in star_frames[slug]:
                        star_frames[slug][sc["star_idx"]] = (f, c)
        if f in watch_frames:
            for slug, tag in watch_frames[f]:
                v = slice_points[slug][0]
                observations[slug][tag] = {
                    "frame": f,
                    "level": int(st.level),
                    "area": int(st.area),
                    "act": int(st.act),
                    "stars": int(read_stars(st)),
                    "coins": int(read_coins(st)),
                    "course_stars": int(read_course_stars(st, v["course"])),
                    "ttc_speed": int(st.ttc_speed),
                    "save_flags": int(read_save_flags(st)),
                }

    for slug, (v, entry_f, visit_end_f) in slice_points.items():
        entry_path = os.path.join(out_dir, f"{slug}_entry.m64")
        visit_path = os.path.join(out_dir, f"{slug}_visit.m64")
        save_m64_with_version(entry_path, hdr, pads[:entry_f], ver)
        save_m64_with_version(visit_path, hdr, pads[:visit_end_f], ver)

        obs_e = observations[slug]["entry"]
        obs_pe = observations[slug]["pre_exit"]
        obs_x = observations[slug]["exit"]

        assert obs_e["level"] == v["level"], f"{slug} entry level mismatch: {obs_e} vs {v['level']}"
        assert obs_e["stars"] == v["stars_before"], f"{slug} entry stars mismatch: {obs_e}"
        assert obs_x["stars"] == v["stars_after"], f"{slug} exit stars mismatch: {obs_x}"
        assert obs_x["level"] in (6, 26), f"{slug} exit did not return to hub: {obs_x}"
        cs_mask = obs_x["course_stars"]
        assert (cs_mask & 0x40) != 0, f"{slug} 100c star bit 6 not set at exit: {cs_mask:#x}"
        comp_idx = [sc["star_idx"] for sc in v["stars_collected"] if sc["star_idx"] != 6][0]
        assert (cs_mask & (1 << comp_idx)) != 0, f"{slug} companion star bit {comp_idx} not set: {cs_mask:#x}"
        assert peak_coins[slug] >= 100, f"{slug} peak coins < 100: {peak_coins[slug]}"

        info = {
            "visit_idx": v["visit_idx"],
            "level": v["level"],
            "level_name": v["level_name"],
            "course": v["course"],
            "act": v["act"],
            "entry_frame": entry_f,
            "exit_frame": int(v["exit_frame"]),
            "visit_m64_frames": visit_end_f,
            "duration": visit_end_f - entry_f,
            "stars_before": v["stars_before"],
            "stars_after": v["stars_after"],
            "companion_star_idx": comp_idx,
            "companion_star_label": [sc["star_label"] for sc in v["stars_collected"] if sc["star_idx"] != 6][0],
            "entry_m64": entry_path,
            "visit_m64": visit_path,
            "entry_state": obs_e,
            "pre_exit_state": obs_pe,
            "exit_state": obs_x,
            "peak_coins": peak_coins[slug],
            "star_frames": star_frames[slug],
        }
        manifest["courses"][slug] = info
        print(
            f"[{slug.upper():3s} V{v['visit_idx']:03d}] entry={entry_f} (lv={obs_e['level']}.{obs_e['area']} {obs_e['stars']}* ttc={obs_e['ttc_speed']}) "
            f"visit_end={visit_end_f} (dur={visit_end_f - entry_f}f lv={obs_x['level']}.{obs_x['area']} {obs_x['stars']}* "
            f"peak_coins={peak_coins[slug]} cs={cs_mask:#04x})"
        )

    manifest_path = os.path.join(out_dir, "manifest.json")
    with open(manifest_path, "w") as fp:
        json.dump(manifest, fp, indent=2)
    print(f"Wrote manifest: {manifest_path}")
    return manifest


def verify_candidate_m64(slug: str, m64_path: str, manifest_path: str) -> int:
    with open(manifest_path, "r") as fp:
        manifest = json.load(fp)
    info = manifest["courses"][slug]
    hdr, pads = load_m64(m64_path)
    # Check if headerless raw 4B/frame pads (e.g. if written by unpatched speed.rs)
    if len(hdr) < 0x400 or hdr[:4] != b"M64\x1a":
        raw = open(m64_path, "rb").read()
        pads = [GamePad(*struct.unpack_from(">Hbb", raw, i * 4)) for i in range(len(raw) // 4)]
        hdr_ok = False
        hdr_ver = "raw"
    else:
        hdr_ok = True
        hdr_ver = detect_version(hdr, None)

    ver = manifest["version"]
    rom = manifest["rom"]
    addr = JP if ver == "jp" else US
    gen = SM64GameGenerator.from_file(rom)
    game = gen.create_game()
    st = FastState(game, addr)

    entry_f = info["entry_frame"]
    course = info["course"]
    comp_idx = info["companion_star_idx"]
    stars_before = info["stars_before"]

    peak_coins = 0
    in_course_coins = 0
    first_100c_frame = None
    star_100c_frame = None
    comp_star_frame = None
    any_star_frames = {}
    exit_to_hub_frame = None
    entered_course = False
    entry_cs_mask = None

    for f, pad in enumerate(pads, 1):
        game.step_game(pad)
        lv = int(st.level)
        if f == entry_f:
            entry_cs_mask = int(read_course_stars(st, course))
        if lv == info["level"]:
            entered_course = True
            c = int(read_coins(st))
            if c > peak_coins:
                peak_coins = c
            if c >= 100 and first_100c_frame is None:
                first_100c_frame = f
            in_course_coins = c
        cs = int(read_course_stars(st, course))
        if f >= entry_f:
            base_cs = entry_cs_mask or 0
            for b in range(7):
                if ((cs & ~base_cs) & (1 << b)) and b not in any_star_frames:
                    any_star_frames[b] = f
        if (cs & 0x40) and star_100c_frame is None:
            star_100c_frame = f
        if (cs & (1 << comp_idx)) and comp_star_frame is None:
            comp_star_frame = f
        if entered_course and star_100c_frame is not None and lv in (6, 26) and exit_to_hub_frame is None:
            exit_to_hub_frame = f

    final_stars = int(read_stars(st))
    final_cs = int(read_course_stars(st, course))
    final_lv = int(st.level)
    ok_100c = (final_cs & 0x40) != 0 and peak_coins >= 100
    ok_comp = (final_cs & (1 << comp_idx)) != 0
    ok_any_extra = final_stars >= stars_before + 2

    print(
        f"VERIFY {slug.upper()} ({m64_path}): frames={len(pads)} (ref={info['visit_m64_frames']}, delta={len(pads) - info['visit_m64_frames']:+d}) "
        f"hdr={hdr_ver} final_lv={final_lv} stars={final_stars} (before={stars_before}) "
        f"peak_coins={peak_coins} 100c_at={star_100c_frame} comp(S{comp_idx+1})_at={comp_star_frame} "
        f"hub_exit={exit_to_hub_frame} cs={final_cs:#04x} new_bits={any_star_frames} "
        f"PASS_100C={ok_100c} PASS_2STAR={ok_100c and ok_any_extra} PASS_EXACT={ok_100c and ok_comp}"
    )
    return 0 if ok_100c else 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--m64", default=US_M64)
    ap.add_argument("--route", default=ROUTE_JSON)
    ap.add_argument("--out-dir", default=OUT_DIR)
    ap.add_argument("--rom", default=None)
    ap.add_argument("--version", default=None, choices=["us", "jp"])
    ap.add_argument("--verify-m64", nargs=2, metavar=("SLUG", "M64_PATH"), help="Verify candidate .m64 against manifest")
    args = ap.parse_args()

    if args.verify_m64:
        slug, m64_path = args.verify_m64
        return verify_candidate_m64(slug, m64_path, os.path.join(args.out_dir, "manifest.json"))

    extract_all(args.m64, args.route, args.out_dir, args.rom, args.version)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
