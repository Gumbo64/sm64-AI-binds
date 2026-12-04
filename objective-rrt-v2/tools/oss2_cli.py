#!/usr/bin/env python3
"""oss2_cli.py -- one turnkey CLI for verifying, inspecting, diffing and auditing SM64 .m64 replays.

Wraps the existing jp_core / sm64_binds WASM engine (JP + US) and the oss2 `atlas_audit` binary.
No pip installs needed: if `sm64_binds` is not importable, the script re-executes itself under the
project venv automatically.

Frame convention used by EVERY subcommand:
    "frame F" = the game state AFTER the first F inputs have been stepped.
    frame 0   = power-on (no input stepped yet).  A movie with N inputs ends at frame N.

Quick start (copy-paste):
    python3 tools/oss2_cli.py verify runs/jp120_m1_star33.m64 --expect-stars 33
    python3 tools/oss2_cli.py verify runs/pass2_compile/master_pass2_120star_jp.m64 --expect-grand-star
    python3 tools/oss2_cli.py fix-header my.m64 --rom jp
    python3 tools/oss2_cli.py invariance my.m64 --at 133074 --trials 20 --mode both
    python3 tools/oss2_cli.py diff a.m64 b.m64 --from-a 1000 --from-b 1000 --max-frames 5000
    python3 tools/oss2_cli.py inspect my.m64 --frames 100,200 --objects
    python3 tools/oss2_cli.py viewer-url my.m64 --start 133000
    python3 tools/oss2_cli.py audit-atlas oss2/atlases/star120_jp.json runs/jp120_m1_star33.m64
    python3 tools/oss2_cli.py export runs/<atlas_search_run_dir> --stars 17 --out s17.m64

Exit codes: 0 = pass / ok, 1 = check failed (e.g. expected stars not reached), 2 = usage or input error.
Every subcommand accepts --json for machine-readable output (a single JSON object on stdout).
"""
import os
import sys

# ---------------------------------------------------------------------------------------------
# Self-bootstrap: re-exec under a venv that has sm64_binds (system python3 does NOT have it).
# ---------------------------------------------------------------------------------------------
_VENVS = [
    "/workspaces/sm64-combined/sm64-binds-jp/python/.venv/bin/python3",
    "/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python3",
]
try:
    import sm64_binds  # noqa: F401
except ImportError:
    if os.environ.get("OSS2_CLI_REEXEC") != "1":
        for _py in _VENVS:
            if os.path.exists(_py):
                os.environ["OSS2_CLI_REEXEC"] = "1"
                os.execv(_py, [_py, os.path.abspath(__file__)] + sys.argv[1:])
    sys.stderr.write(
        "ERROR: python module `sm64_binds` not found and no project venv exists.\n"
        "FIX: run with /workspaces/sm64-combined/sm64-binds-jp/python/.venv/bin/python3 tools/oss2_cli.py ...\n"
    )
    sys.exit(2)

import argparse
import ctypes
import signal
import json
import math
import random
import socket
import struct
import subprocess

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # .../objective-rrt-v2
sys.path.insert(0, os.path.join(BASE_DIR, "tools", "jp_port"))
import jp_core as jc  # noqa: E402
from sm64_binds import SM64GameGenerator, GamePad  # noqa: E402

# ---------------------------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------------------------
WASM = {
    "jp": "/workspaces/sm64-combined/sm64-binds-jp/WASM/sm64_headless.jp.wasm",
    "us": "/workspaces/sm64-combined/sm64-binds/WASM/sm64_headless.us.wasm",
}
ROM_FILE = {"jp": jc.JP_ROM, "us": jc.US_ROM}
ADDR = {"jp": jc.JP, "us": jc.US}
# Header CRC1 / country conventions. "canonical" = what this project (and oss2 archive.rs) writes.
# The viewer and this CLI also accept the byte-swapped variant (tasvideos US movies use it).
HDR_CANON = {"jp": (0x4EAA3D0E, 0x004A), "us": (0x635A2BFF, 0x0045)}
HDR_ALT_CRC = {"jp": 0x0E3DAA4E, "us": 0xFF2B5A63}
COUNTRY_TO_ROM = {0x4A: "jp", 0x45: "us"}
M64_DATA_OFFSET = 0x400

COURSES = [  # index = course number (1-based); 0 = castle secret stars (stored in save flags)
    "CASTLE", "BOB", "WF", "JRB", "CCM", "BBH", "HMC", "LLL", "SSL", "DDD", "SL", "WDW", "TTM",
    "THI", "TTC", "RR", "BITDW", "BITFS", "BITS", "PSS", "COTMC", "TOTWC", "VCUTM", "WMOTR", "SA",
]
SAVE_FLAG_BITS = {
    0x2: "WING_CAP", 0x4: "METAL_CAP", 0x8: "VANISH_CAP", 0x10: "KEY_1", 0x20: "KEY_2",
    0x40: "BASEMENT_DOOR", 0x80: "UPSTAIRS_DOOR", 0x100: "DDD_MOVED_BACK", 0x200: "MOAT_DRAINED",
    0x400: "PSS_DOOR", 0x800: "WF_DOOR", 0x1000: "CCM_DOOR", 0x2000: "JRB_DOOR",
    0x4000: "BITDW_DOOR", 0x8000: "BITFS_DOOR", 0x100000: "50_STAR_DOOR",
    0x1000000: "TOAD_STAR_1", 0x2000000: "TOAD_STAR_2", 0x4000000: "TOAD_STAR_3",
    0x8000000: "MIPS_STAR_1", 0x10000000: "MIPS_STAR_2",
}
ACT_NAMES = {
    0x0C400201: "IDLE", 0x04000440: "WALKING", 0x03000880: "JUMP", 0x03000881: "DOUBLE_JUMP",
    0x01000882: "TRIPLE_JUMP", 0x03000888: "LONG_JUMP", 0x0188088A: "DIVE", 0x008008A9: "GROUND_POUND",
    0x00001302: "STAR_DANCE_EXIT", 0x00001307: "STAR_DANCE_NO_EXIT", 0x00001909: "JUMBO_STAR_CUTSCENE",
    0x20001306: "READING_NPC_DIALOG", 0x20001305: "READING_AUTOMATIC_DIALOG", 0x00001308: "READING_SIGN",
    0x00001300: "DISAPPEARED", 0x00001904: "FALL_AFTER_STAR_GRAB",
}
ACT_GRAND_STAR = jc.ACT_JUMBO_STAR_CUTSCENE  # 0x1909, L34 (Bowser 3 jumbo star cutscene)


class CliError(Exception):
    """Usage / input problem -> exit code 2 with an actionable message."""


# ---------------------------------------------------------------------------------------------
# M64 header helpers
# ---------------------------------------------------------------------------------------------
def read_m64(path):
    if not os.path.isfile(path):
        raise CliError(f"file not found: {path}\nFIX: pass a path to an existing .m64 (relative to cwd or absolute).")
    raw = open(path, "rb").read()
    if len(raw) < M64_DATA_OFFSET:
        raise CliError(f"{path} is only {len(raw)} bytes; a v3 .m64 needs a 0x400-byte header.")
    hdr = raw[:M64_DATA_OFFSET]
    body = raw[M64_DATA_OFFSET:]
    if len(body) % 4:
        body = body[: len(body) - len(body) % 4]
    pads = [struct.unpack_from(">Hbb", body, i * 4) for i in range(len(body) // 4)]
    return hdr, pads


def header_info(hdr, n_inputs):
    magic = hdr[:4]
    version = struct.unpack_from("<I", hdr, 4)[0]
    vis = struct.unpack_from("<I", hdr, 0x0C)[0]
    samples = struct.unpack_from("<I", hdr, 0x18)[0]
    start_type = hdr[0x1C]
    controllers = hdr[0x15]
    crc = struct.unpack_from("<I", hdr, 0xE4)[0]
    country = struct.unpack_from("<H", hdr, 0xE8)[0]
    rom_name = hdr[0xC4:0xC4 + 32].split(b"\0")[0].decode("ascii", "replace")
    rom_by_country = COUNTRY_TO_ROM.get(country & 0xFF)
    rom_by_crc = None
    for r in ("jp", "us"):
        if crc in (HDR_CANON[r][0], HDR_ALT_CRC[r]):
            rom_by_crc = r
    return {
        "magic_ok": magic == b"M64\x1a",
        "version": version,
        "vi_count": vis,
        "input_samples": samples,
        "input_count_in_file": n_inputs,
        "samples_match_file": samples == n_inputs,
        "start_type": start_type,
        "start_from_power_on": start_type == 2,
        "controllers": controllers,
        "crc1": f"{crc:#010x}",
        "country": f"{country:#06x}",
        "rom_name": rom_name,
        "rom_by_country": rom_by_country,
        "rom_by_crc": rom_by_crc,
    }


def detect_rom(hdr, n_inputs, forced=None):
    """Return (rom, info, problems). `forced` ('jp'/'us') wins over the header."""
    info = header_info(hdr, n_inputs)
    problems = []
    if not info["magic_ok"]:
        problems.append("bad magic (expected 'M64\\x1a')")
    if info["version"] != 3:
        problems.append(f"m64 version {info['version']} (expected 3 -> inputs start at 0x400)")
    if not info["start_from_power_on"]:
        problems.append(f"start_type={info['start_type']} (expected 2 = power-on; savestate movies are NOT supported)")
    if info["rom_by_country"] and info["rom_by_crc"] and info["rom_by_country"] != info["rom_by_crc"]:
        problems.append(f"header country says {info['rom_by_country']} but CRC says {info['rom_by_crc']}")
    rom = forced or info["rom_by_crc"] or info["rom_by_country"]
    if not info["magic_ok"] and hdr[:4] != b"M64\x1a":
        raise CliError("no 'M64\\x1a' magic: this looks like a headerless input dump (or not an .m64 at all).\n"
                       "FIX: oss2_cli.py fix-header <file> --rom jp|us --raw   (prepends a 0x400 header; inputs untouched)")
    if rom is None:
        raise CliError("cannot tell JP vs US from the header (unknown CRC/country).\nFIX: pass --rom jp or --rom us "
                       "(and consider `oss2_cli.py fix-header <m64> --rom jp|us`).")
    if forced and (info["rom_by_crc"] or info["rom_by_country"]) not in (None, forced):
        problems.append(f"--rom {forced} overrides a header that says {info['rom_by_crc'] or info['rom_by_country']}")
    canon_crc, canon_cc = HDR_CANON[rom]
    crc = int(info["crc1"], 16)
    cc = int(info["country"], 16)
    info["header_canonical_for_rom"] = (crc == canon_crc and cc == canon_cc)
    if crc not in (canon_crc, HDR_ALT_CRC[rom]) or (cc & 0xFF) != canon_cc:
        problems.append(f"header crc1/country {info['crc1']}/{info['country']} != {rom.upper()} "
                        f"({canon_crc:#010x}/{canon_cc:#06x}); FIX: oss2_cli.py fix-header <m64> --rom {rom}")
    if not info["samples_match_file"]:
        problems.append(f"header input_samples={info['input_samples']} but file holds {n_inputs} inputs "
                        f"(FIX: fix-header rewrites the count)")
    return rom, info, problems


def build_header(old_hdr, n_inputs, rom):
    hdr = bytearray(old_hdr[:M64_DATA_OFFSET]) if old_hdr and len(old_hdr) >= M64_DATA_OFFSET else bytearray(M64_DATA_OFFSET)
    hdr[0:4] = b"M64\x1a"
    struct.pack_into("<I", hdr, 4, 3)
    struct.pack_into("<I", hdr, 0x0C, n_inputs * 2)  # VI count (2 VIs per input frame for SM64 @30fps)
    hdr[0x15] = 1
    struct.pack_into("<I", hdr, 0x18, n_inputs)
    hdr[0x1C] = 2
    struct.pack_into("<I", hdr, 0x20, 1)
    if not hdr[0xC4:0xC4 + 14].startswith(b"SUPER MARIO 64"):
        hdr[0xC4:0xC4 + 32] = b"SUPER MARIO 64".ljust(32, b"\0")
    crc, cc = HDR_CANON[rom]
    struct.pack_into("<I", hdr, 0xE4, crc)
    struct.pack_into("<H", hdr, 0xE8, cc)
    return bytes(hdr)


# ---------------------------------------------------------------------------------------------
# Emulator wrapper
# ---------------------------------------------------------------------------------------------
_GEN_CACHE = {}


class Emu:
    def __init__(self, rom):
        if rom not in WASM:
            raise CliError(f"unknown rom {rom!r} (use jp or us)")
        if not os.path.exists(WASM[rom]):
            raise CliError(f"WASM core missing: {WASM[rom]}")
        if rom not in _GEN_CACHE:
            _GEN_CACHE[rom] = SM64GameGenerator(open(WASM[rom], "rb").read())
        self.rom = rom
        self.gen = _GEN_CACHE[rom]
        self.game = self.gen.create_game()
        self.A = ADDR[rom]
        self.st = jc.FastState(self.game, self.A)
        self.frame = 0
        self.mlen = self.game.memory.data_len(self.game.store)

    @property
    def b(self):
        return self.st.base

    def step(self, pad):
        self.game.step_game(GamePad(int(pad[0]) & 0xFFFF, int(pad[1]), int(pad[2])))
        self.frame += 1

    def run_to(self, pads, frame):
        if frame > len(pads):
            raise CliError(f"frame {frame} is past the end of the movie ({len(pads)} inputs)")
        while self.frame < frame:
            self.step(pads[self.frame])

    def snapshot(self):
        return (ctypes.string_at(self.b, self.mlen), self.frame)

    def restore(self, snap):
        ctypes.memmove(self.b, snap[0], self.mlen)
        self.frame = snap[1]

    # --- state readers ---
    def save_base(self):
        sf = max(1, jc.read_i16(self.b, self.A["gCurrSaveFileNum"])) - 1
        return self.A["gSaveBuffer"] + sf * jc.SAVE_FILE_STRIDE

    def course_masks(self):
        sb = self.save_base()
        flags = jc.read_u32(self.b, sb + jc.SAVE_FILE_FLAGS)
        masks = {"CASTLE": (flags >> 24) & 0x7F}
        for c in range(1, 25):
            masks[COURSES[c]] = ctypes.c_uint8.from_address(self.b + sb + jc.SAVE_FILE_COURSE_STARS + c - 1).value & 0x7F
        return masks

    def save_flags(self):
        return jc.read_u32(self.b, self.save_base() + jc.SAVE_FILE_FLAGS)

    def state(self):
        st = self.st
        act = st.action
        return {
            "frame": self.frame,
            "level": st.level,
            "area": st.area,
            "act_num": st.act,
            "action": f"{act:#010x}",
            "action_name": ACT_NAMES.get(act, ""),
            "pos": [round(v, 3) for v in st.pos],
            "vel": [round(v, 3) for v in st.vel],
            "fvel": round(st.fvel, 3),
            "yaw": st.yaw,
            "coins": st.coins,
            "stars": st.stars,
            "health": st.health,
            "rng": f"{st.rng:#06x}",
            "gt": st.gt,
            "dialog": st.dialog,
            "in_save_menu": st.in_save_menu(),
            "busy": bool(st.busy()),
        }

    def objects(self, near=None, radius=None, bhv=None):
        out = []
        pool = self.A["gObjectPool"]
        for i in range(240):
            off = pool + i * jc.OBJECT_SIZE
            if jc.read_i16(self.b, off + jc.OBJ_activeFlags) == 0:
                continue
            beh = jc.read_u32(self.b, off + jc.OBJ_behavior)
            if bhv is not None and (beh & 0xFFFFFF) != (bhv & 0xFFFFFF):
                continue
            p = [jc.read_f32(self.b, off + jc.OBJ_oPosX + 4 * k) for k in range(3)]
            if near is not None and radius is not None and math.dist(p, near) > radius:
                continue
            out.append({
                "slot": i,
                "bhv": f"{beh:#010x}",
                "interact": f"{jc.read_u32(self.b, off + jc.OBJ_oInteractType):#x}",
                "pos": [round(v, 1) for v in p],
                "action": jc.read_i32(self.b, off + jc.OBJ_oAction),
                "beh_params": f"{jc.read_u32(self.b, off + jc.OBJ_oBehParams):#010x}",
                "dist": round(math.dist(p, near), 1) if near is not None else None,
            })
        if near is not None:
            out.sort(key=lambda o: o["dist"])
        return out


def total_stars(masks):
    return sum(bin(v).count("1") for v in masks.values())


def emit(args, obj, text_lines):
    if getattr(args, "json", False):
        print(json.dumps(obj, indent=2, default=str))
    else:
        print("\n".join(text_lines))


# ---------------------------------------------------------------------------------------------
# verify
# ---------------------------------------------------------------------------------------------
def cmd_verify(args):
    hdr, pads = read_m64(args.m64)
    rom, info, problems = detect_rom(hdr, len(pads), args.rom)
    emu = Emu(rom)
    n = len(pads) if args.until_frame is None else min(args.until_frame, len(pads))
    star_events = []
    first_stars = None
    first_grand = None
    prev_stars = emu.st.stars
    prev_masks = emu.course_masks()
    prev_level = emu.st.level
    level_changes = 0
    for f in range(n):
        emu.step(pads[f])
        stars = emu.st.stars
        if stars != prev_stars:
            masks = emu.course_masks()
            changed = {k: f"{prev_masks[k]:#04x}->{masks[k]:#04x}" for k in masks if masks[k] != prev_masks[k]}
            star_events.append({"frame": emu.frame, "level": emu.st.level, "stars": f"{prev_stars}->{stars}", "masks": changed})
            prev_masks = masks
            prev_stars = stars
            if args.expect_stars is not None and first_stars is None and stars >= args.expect_stars:
                first_stars = emu.state()
        if first_grand is None and emu.st.action == ACT_GRAND_STAR:
            first_grand = emu.state()
        lv = emu.st.level
        if lv != prev_level:
            level_changes += 1
            prev_level = lv
    end = emu.state()
    masks = emu.course_masks()
    flags = emu.save_flags()
    result = {
        "file": args.m64,
        "rom": rom,
        "header": info,
        "header_problems": problems,
        "inputs": len(pads),
        "replayed_frames": n,
        "end_state": end,
        "save_stars_total": total_stars(masks),
        "course_masks": {k: f"{v:#04x}" for k, v in masks.items()},
        "courses_7of7": [k for k in COURSES[1:16] if masks[k] == 0x7F],
        "save_flags": f"{flags:#010x}",
        "save_flags_set": [nm for bit, nm in SAVE_FLAG_BITS.items() if flags & bit],
        "star_events": star_events if args.events else len(star_events),
        "level_changes": level_changes,
        "checks": {},
        "zero_ram_edits": True,
    }
    ok = True
    if args.expect_stars is not None:
        hit = first_stars is not None or end["stars"] >= args.expect_stars
        result["checks"]["expect_stars"] = {"want": args.expect_stars, "got_end": end["stars"], "pass": hit,
                                            "first_hit": first_stars,
                                            "trailing_frames_after_first_hit": (n - first_stars["frame"]) if first_stars else None}
        ok &= hit
    if args.expect_grand_star:
        result["checks"]["expect_grand_star"] = {"pass": first_grand is not None, "first_hit": first_grand,
                                                 "trailing_frames_after_first_hit": (n - first_grand["frame"]) if first_grand else None}
        ok &= first_grand is not None
    if args.strict_header and problems:
        result["checks"]["strict_header"] = {"pass": False, "problems": problems}
        ok = False
    result["pass"] = bool(ok)

    lines = [
        f"FILE   {args.m64}  ({len(pads)} inputs, rom={rom.upper()})",
        f"HEADER crc1={info['crc1']} country={info['country']} v{info['version']} samples={info['input_samples']} "
        f"start_type={info['start_type']} canonical={info.get('header_canonical_for_rom')}",
    ]
    for p in problems:
        lines.append(f"  WARN  {p}")
    lines += [
        f"REPLAY frames 0..{n} from power-on, ZERO RAM edits",
        f"END    L{end['level']}A{end['area']} action={end['action']} {end['action_name']} pos={end['pos']} "
        f"stars={end['stars']} (save bits={result['save_stars_total']}) coins={end['coins']} rng={end['rng']} gt={end['gt']} "
        f"in_save_menu={end['in_save_menu']}",
        f"COURSES 7/7: {len(result['courses_7of7'])}/15 {' '.join(result['courses_7of7'])}",
        "MASKS  " + " ".join(f"{k}={v}" for k, v in result["course_masks"].items() if int(v, 16)),
        f"FLAGS  {result['save_flags']} {' '.join(result['save_flags_set'])}",
        f"STARS  {len(star_events)} star events" + ("" if not args.events else ":"),
    ]
    if args.events:
        for e in star_events:
            lines.append(f"   f={e['frame']:>7} L{e['level']:<2} {e['stars']:>8} {e['masks']}")
    for name, chk in result["checks"].items():
        fh = chk.get("first_hit")
        extra = f" first_hit@frame {fh['frame']} (L{fh['level']} {fh['action']} pos={fh['pos']}, " \
                f"trailing={chk['trailing_frames_after_first_hit']}f)" if fh else ""
        lines.append(f"CHECK  {name}: {'PASS' if chk['pass'] else 'FAIL'}{extra}")
    lines.append(f"RESULT {'PASS' if ok else 'FAIL'}")
    emit(args, result, lines)
    return 0 if ok else 1


# ---------------------------------------------------------------------------------------------
# fix-header
# ---------------------------------------------------------------------------------------------
def cmd_fix_header(args):
    if args.raw:
        if not os.path.isfile(args.m64):
            raise CliError(f"file not found: {args.m64}")
        body = open(args.m64, "rb").read()
        if body[:4] == b"M64\x1a":
            raise CliError(f"{args.m64} already starts with an M64 header; drop --raw.")
        if len(body) % 4:
            raise CliError(f"{args.m64} is {len(body)} bytes, not a multiple of 4 -> not a raw input dump.")
        out = args.out or args.m64
        n = len(body) // 4
        result = {"file": args.m64, "out": out, "rom": args.rom, "raw_inputs": n, "dry_run": args.dry_run, "backup": None}
        if not args.dry_run:
            if out == args.m64 and not args.no_backup:
                open(args.m64 + ".bak", "wb").write(body)
                result["backup"] = args.m64 + ".bak"
            with open(out, "wb") as fp:
                fp.write(build_header(None, n, args.rom))
                fp.write(body)
        emit(args, result, [f"RAW    {args.m64}: {n} headerless inputs -> {out} with a {args.rom.upper()} 0x400 header"
                            + (" (dry run)" if args.dry_run else "")])
        return 0
    hdr, pads = read_m64(args.m64)
    before = header_info(hdr, len(pads))
    new_hdr = build_header(hdr, len(pads), args.rom)
    after = header_info(new_hdr, len(pads))
    out = args.out or args.m64
    changed = new_hdr != hdr
    result = {"file": args.m64, "out": out, "rom": args.rom, "changed": changed, "before": before, "after": after,
              "backup": None, "dry_run": args.dry_run}
    if changed and not args.dry_run:
        raw = open(args.m64, "rb").read()
        if out == args.m64 and not args.no_backup:
            bak = args.m64 + ".bak"
            open(bak, "wb").write(raw)
            result["backup"] = bak
        with open(out, "wb") as fp:
            fp.write(new_hdr)
            fp.write(raw[M64_DATA_OFFSET:M64_DATA_OFFSET + 4 * len(pads)])
    lines = [
        f"FILE   {args.m64} -> {out}  ({len(pads)} inputs)",
        f"BEFORE crc1={before['crc1']} country={before['country']} v{before['version']} samples={before['input_samples']} start_type={before['start_type']}",
        f"AFTER  crc1={after['crc1']} country={after['country']} v{after['version']} samples={after['input_samples']} start_type={after['start_type']}",
        ("NOCHANGE header already canonical" if not changed else
         ("DRYRUN  nothing written" if args.dry_run else f"WROTE  {out}" + (f" (backup {result['backup']})" if result['backup'] else ""))),
        "NOTE   inputs are untouched; only the 0x400-byte header is rewritten.",
    ]
    emit(args, result, lines)
    return 0


# ---------------------------------------------------------------------------------------------
# invariance (#211)
# ---------------------------------------------------------------------------------------------
def outcome(emu):
    m = emu.course_masks()
    return {"stars": emu.st.stars, "level": emu.st.level, "masks": m, "grand": emu.st.action == ACT_GRAND_STAR}


def cmd_invariance(args):
    hdr, pads = read_m64(args.m64)
    rom, _, problems = detect_rom(hdr, len(pads), args.rom)
    until = len(pads) if args.until is None else min(args.until, len(pads))
    if not (0 <= args.at < until):
        raise CliError(f"--at {args.at} must be in [0, {until}) (movie has {len(pads)} inputs)")
    emu = Emu(rom)
    emu.run_to(pads, args.at)
    snap = emu.snapshot()
    rng0, gt0 = emu.st.rng, emu.st.gt

    def run_tail(seed=None, gt_off=0):
        emu.restore(snap)
        if seed is not None:
            ctypes.c_uint16.from_address(emu.b + emu.A["gRandomSeed16"]).value = seed & 0xFFFF
        if gt_off:
            ctypes.c_uint32.from_address(emu.b + emu.A["gGlobalTimer"]).value = (gt0 + gt_off) & 0xFFFFFFFF
        hit = None
        for f in range(args.at, until):
            emu.step(pads[f])
            if hit is None and args.expect_stars is not None and emu.st.stars >= args.expect_stars:
                hit = emu.frame
            if hit is None and args.expect_grand_star and emu.st.action == ACT_GRAND_STAR:
                hit = emu.frame
        return outcome(emu), hit

    base, base_hit = run_tail()
    rnd = random.Random(args.seed)
    trials = []
    modes = {"rng": ["rng"], "gt": ["gt"], "both": ["rng", "gt"]}[args.mode]
    for t in range(args.trials):
        seed = rnd.randrange(0x10000) if "rng" in modes else None
        if seed == rng0:
            seed = (seed + 1) & 0xFFFF
        gt_off = rnd.choice([1, 2, 3, 5, 7, 11, 13, 29, 53, 97, 149, 251, 509]) if "gt" in modes else 0
        out, hit = run_tail(seed, gt_off)
        if args.expect_stars is not None or args.expect_grand_star:
            ok = hit is not None
        else:
            ok = (out["stars"] == base["stars"] and out["masks"] == base["masks"] and out["level"] == base["level"])
        trials.append({"trial": t, "rng": f"{seed:#06x}" if seed is not None else None, "gt_offset": gt_off,
                       "pass": ok, "stars": out["stars"], "level": out["level"], "first_hit": hit})
    n_pass = sum(1 for t in trials if t["pass"])
    min_pass = args.min_pass if args.min_pass is not None else args.trials
    ok_all = n_pass >= min_pass
    crit = (f"stars>={args.expect_stars}" if args.expect_stars is not None else
            ("grand star" if args.expect_grand_star else "same end stars+masks+level as the unperturbed replay"))
    result = {"file": args.m64, "rom": rom, "at": args.at, "until": until, "mode": args.mode, "criterion": crit,
              "baseline": {"rng_at": f"{rng0:#06x}", "gt_at": gt0, "stars": base["stars"], "level": base["level"],
                           "first_hit": base_hit},
              "passes": n_pass, "trials": args.trials, "min_pass": min_pass, "pass": ok_all, "results": trials,
              "header_problems": problems,
              "note": "TEST-ONLY RAM perturbation of gRandomSeed16/gGlobalTimer at --at; never ship such edits."}
    lines = [
        f"FILE   {args.m64} rom={rom.upper()} perturb@frame {args.at} (rng={rng0:#06x} gt={gt0}) replay to {until}",
        f"CRIT   {crit}",
        f"BASE   stars={base['stars']} L{base['level']} first_hit={base_hit}",
    ]
    for t in trials:
        lines.append(f"  #{t['trial']:<3} rng={t['rng'] or '-':>7} gt+{t['gt_offset']:<4} -> "
                     f"{'PASS' if t['pass'] else 'FAIL'} stars={t['stars']} L{t['level']} first_hit={t['first_hit']}")
    lines.append(f"RESULT {n_pass}/{args.trials} {args.mode.upper()} invariant -> {'PASS' if ok_all else 'FAIL'} (need {min_pass})")
    emit(args, result, lines)
    return 0 if ok_all else 1


# ---------------------------------------------------------------------------------------------
# diff
# ---------------------------------------------------------------------------------------------
DIFF_FIELDS = ["input", "level", "area", "action", "pos", "vel", "fvel", "yaw", "coins", "stars", "rng", "gt"]


def cmd_diff(args):
    hdr_a, pads_a = read_m64(args.a)
    hdr_b, pads_b = read_m64(args.b)
    rom_a, _, _ = detect_rom(hdr_a, len(pads_a), args.rom_a)
    rom_b, _, _ = detect_rom(hdr_b, len(pads_b), args.rom_b)
    fields = args.fields.split(",") if args.fields else [f for f in DIFF_FIELDS if not (rom_a != rom_b and f in ("rng", "gt"))]
    bad = [f for f in fields if f not in DIFF_FIELDS]
    if bad:
        raise CliError(f"unknown --fields {bad}; choose from {DIFF_FIELDS}")
    ea, eb = Emu(rom_a), Emu(rom_b)
    ea.run_to(pads_a, args.from_a)
    eb.run_to(pads_b, args.from_b)
    n = min(len(pads_a) - args.from_a, len(pads_b) - args.from_b)
    if args.max_frames is not None:
        n = min(n, args.max_frames)
    first = {}

    def snapshot_fields(e, pads, idx):
        st = e.st
        return {
            "input": tuple(pads[idx]) if idx < len(pads) else None,
            "level": st.level, "area": st.area, "action": st.action, "pos": st.pos, "vel": st.vel,
            "fvel": st.fvel, "yaw": st.yaw, "coins": st.coins, "stars": st.stars, "rng": st.rng, "gt": st.gt,
        }

    def differs(f, va, vb):
        if f in ("pos", "vel"):
            return math.dist(va, vb) > args.tol
        if f == "fvel":
            return abs(va - vb) > args.tol
        return va != vb

    for k in range(n + 1):
        sa = snapshot_fields(ea, pads_a, args.from_a + k)
        sb = snapshot_fields(eb, pads_b, args.from_b + k)
        for f in fields:
            if f not in first and differs(f, sa[f], sb[f]):
                fmt = (lambda v: [round(x, 3) for x in v]) if f in ("pos", "vel") else (
                    lambda v: f"{v:#010x}" if f == "action" else (f"{v:#06x}" if f == "rng" else v))
                first[f] = {"offset": k, "frame_a": args.from_a + k, "frame_b": args.from_b + k,
                            "a": fmt(sa[f]), "b": fmt(sb[f])}
        if len(first) == len(fields) or k == n:
            break
        ea.step(pads_a[args.from_a + k])
        eb.step(pads_b[args.from_b + k])
    state_fields = [f for f in fields if f != "input"]
    first_state = min((first[f]["offset"] for f in state_fields if f in first), default=None)
    result = {"a": args.a, "b": args.b, "rom_a": rom_a, "rom_b": rom_b, "from_a": args.from_a, "from_b": args.from_b,
              "compared_frames": k, "fields": fields, "first_divergence": first,
              "first_state_divergence_offset": first_state, "identical": not first}
    lines = [f"A {args.a} ({rom_a.upper()}, from {args.from_a})", f"B {args.b} ({rom_b.upper()}, from {args.from_b})",
             f"compared {k} frames on fields {','.join(fields)} (pos/vel tol={args.tol})"
             + (" -- stopped early: every field had diverged" if first and len(first) == len(fields) and k < n else "")]
    if not first:
        lines.append("IDENTICAL on all compared fields")
    else:
        for f in sorted(first, key=lambda x: first[x]["offset"]):
            d = first[f]
            lines.append(f"  {f:<7} first differs at +{d['offset']} (A f={d['frame_a']}, B f={d['frame_b']}): A={d['a']} B={d['b']}")
        if first_state is not None:
            lines.append(f"FIRST STATE DIVERGENCE at +{first_state}")
    emit(args, result, lines)
    return 0


# ---------------------------------------------------------------------------------------------
# inspect
# ---------------------------------------------------------------------------------------------
def parse_frames(args, n):
    frames = []
    if args.frames:
        frames = [int(x) for x in args.frames.split(",") if x.strip()]
    if args.range:
        try:
            a, b = args.range.split(":")
            a, b = int(a), int(b)
        except ValueError:
            raise CliError("--range must look like START:END (inclusive), e.g. --range 1000:1100")
        frames += list(range(a, b + 1, max(1, args.every)))
    if not frames:
        frames = [n]
    frames = sorted(set(frames))
    for f in frames:
        if f < 0 or f > n:
            raise CliError(f"frame {f} out of range [0, {n}]")
    return frames


def cmd_inspect(args):
    hdr, pads = read_m64(args.m64)
    rom, _, problems = detect_rom(hdr, len(pads), args.rom)
    frames = parse_frames(args, len(pads))
    emu = Emu(rom)
    rows = []
    lines = [f"FILE {args.m64} rom={rom.upper()} inputs={len(pads)}"]
    bhv = int(args.bhv, 16) if args.bhv else None
    for f in frames:
        emu.run_to(pads, f)
        s = emu.state()
        s["next_input"] = list(pads[f]) if f < len(pads) else None
        if args.objects:
            s["objects"] = emu.objects(near=emu.st.pos if args.radius else None, radius=args.radius, bhv=bhv)
        rows.append(s)
        lines.append(f"f={f:>7} L{s['level']}A{s['area']} {s['action']} {s['action_name']:<14} pos={s['pos']} fv={s['fvel']} "
                     f"yaw={s['yaw']} c={s['coins']} st={s['stars']} rng={s['rng']} gt={s['gt']} next_in={s['next_input']}")
        if args.objects:
            for o in s["objects"]:
                lines.append(f"     obj[{o['slot']:>3}] bhv={o['bhv']} it={o['interact']:<10} act={o['action']:<3} "
                             f"bp={o['beh_params']} pos={o['pos']}" + (f" d={o['dist']}" if o["dist"] is not None else ""))
    emit(args, {"file": args.m64, "rom": rom, "header_problems": problems, "frames": rows}, lines)
    return 0


# ---------------------------------------------------------------------------------------------
# viewer-url
# ---------------------------------------------------------------------------------------------
# The viewer (vite :5173) proxies /oss/* to the file server on :8091, whose document root is this
# objective-rrt-v2 directory (verified: GET :8091/runs/<file>.m64 -> 200). Files outside it get a symlink.
SERVE_ROOT = BASE_DIR
PUBLISH_DIR = os.path.join(BASE_DIR, "runs", "_cli_viewer")


def port_open(port):
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.3):
            return True
    except OSError:
        return False


def http_ok(url):
    import urllib.request
    try:
        with urllib.request.urlopen(url, timeout=2) as r:
            r.read(16)
            return r.status == 200
    except Exception:
        return False


def cmd_viewer_url(args):
    path = os.path.abspath(args.m64)
    hdr, pads = read_m64(path)
    rom, _, problems = detect_rom(hdr, len(pads), args.rom)
    published = None
    if path.startswith(SERVE_ROOT + os.sep):
        rel = os.path.relpath(path, SERVE_ROOT)
    elif args.no_publish:
        raise CliError(f"{path} is outside {SERVE_ROOT}, the only tree the viewer's /oss proxy (:8091) serves.\n"
                       "FIX: drop --no-publish (a symlink is created under runs/_cli_viewer/) or copy the file there.")
    else:
        os.makedirs(PUBLISH_DIR, exist_ok=True)
        name = args.name or os.path.basename(path)
        link = os.path.join(PUBLISH_DIR, name)
        if (os.path.islink(link) or os.path.exists(link)) and os.path.realpath(link) != path:
            os.remove(link)
        if not os.path.exists(link):
            os.symlink(path, link)
        published = link
        rel = os.path.relpath(link, SERVE_ROOT)
    from urllib.parse import quote
    url = f"http://localhost:5173/sm64-viewer/?m64={quote('/oss/' + rel)}&version={rom}"
    if args.start:
        url += f"&start={args.start}"
    if args.title:
        url += f"&title={quote(args.title)}"
    up = {"viewer_5173": port_open(5173), "file_server_8091": port_open(8091)}
    reachable = http_ok("http://127.0.0.1:8091/" + quote(rel)) if up["file_server_8091"] else False
    result = {"file": path, "rom": rom, "url": url, "published_symlink": published, "servers_up": up,
              "file_reachable_via_8091": reachable, "header_problems": problems}
    lines = [url]
    if published:
        lines.append(f"(symlinked {published} -> {path})")
    for k, v in up.items():
        if not v:
            lines.append(f"WARN {k} is not listening; ask its owner to start it (this CLI never starts/stops servers).")
    if up["file_server_8091"] and not reachable:
        lines.append(f"WARN :8091 did not serve /{rel}; the viewer will fail to load it.")
    emit(args, result, lines)
    return 0 if (reachable or not up["file_server_8091"]) else 1


# ---------------------------------------------------------------------------------------------
# audit-atlas
# ---------------------------------------------------------------------------------------------
ATLAS_AUDIT = os.path.join(BASE_DIR, "target", "release", "atlas_audit")


def cmd_audit_atlas(args):
    if not os.path.isfile(args.atlas):
        raise CliError(f"atlas not found: {args.atlas}")
    try:
        json.load(open(args.atlas))
    except json.JSONDecodeError as e:
        raise CliError(f"atlas JSON syntax error: {e}\nFIX: fix the JSON (trailing commas / missing quotes are the usual cause).")
    hdr, pads = read_m64(args.ref_m64)
    rom, _, problems = detect_rom(hdr, len(pads), args.rom)
    if not os.path.exists(ATLAS_AUDIT):
        raise CliError(f"{ATLAS_AUDIT} missing; ask @oss2-engine (sole cargo owner) to build it. Never run cargo yourself.")
    validate = None
    if not args.no_validate:
        vp = subprocess.run([ATLAS_AUDIT, "validate", "--atlas", args.atlas], capture_output=True, text=True)
        vout = (vp.stdout + vp.stderr).strip()
        if "unknown subcommand" in vout:
            validate = {"skipped": "this atlas_audit build has no `validate` subcommand"}
        else:
            validate = {"returncode": vp.returncode, "pass": vp.returncode == 0, "output": vout}
            if vp.returncode != 0:
                if args.json:
                    print(json.dumps({"atlas": args.atlas, "validate": validate, "pass": False}, indent=2))
                else:
                    print(vout)
                    print("RESULT FAIL (atlas_audit validate found errors; fix them before auditing loops)")
                return 1
    cmd = [ATLAS_AUDIT, "tas", "--atlas", args.atlas, "--m64", args.ref_m64, "--max-loops", str(args.max_loops)]
    if args.from_frame0:
        cmd.append("--from-frame0")
    cmd += args.extra
    env = dict(os.environ)
    env["OSS_ROM"] = ROM_FILE[rom]
    env.setdefault("RAYON_NUM_THREADS", str(args.threads))
    proc = subprocess.run(cmd, env=env, capture_output=True, text=True)
    out = proc.stdout + (("\n" + proc.stderr) if proc.stderr.strip() else "")
    metrics = {}
    import re
    pats = {
        "root_fallthrough_frames": (r"ROOT FALLTHROUGH:\s*([\d,]+)f", int),
        "controllable_loops": (r"CONTROLLABLE LOOPS:\s*([\d,]+)", int),
        "controllable_loop_pct": (r"CONTROLLABLE LOOPS:\s*[\d,]+\s*\(([\d.]+)%\)", float),
        "controllable_loops_verdict": (r"CONTROLLABLE LOOPS:[^\n]*\)\s*(\w+)", str),
        "all_frame_loops": (r"ALL-FRAME LOOPS:\s*([\d,]+)", int),
        "distinct_buckets": (r"Buckets visited:\s*([\d,]+) distinct", int),
        "compression_x": (r"([\d.]+)x compression", float),
        "dwell_p95_frames": (r"p95=([\d.]+)f", float),
        "facets": (r"\((\d+) Facets\)", int),
    }
    for key, (pat, conv) in pats.items():
        m = re.search(pat, out)
        if m:
            metrics[key] = conv(m.group(1).replace(",", "")) if conv is not str else m.group(1)
    ok = proc.returncode == 0
    gates = {}
    if args.max_root_frames is not None:
        gates["max_root_frames"] = metrics.get("root_fallthrough_frames", 10**9) <= args.max_root_frames
    if args.max_loop_pct is not None:
        gates["max_loop_pct"] = metrics.get("controllable_loop_pct", 100.0) <= args.max_loop_pct
    ok = ok and all(gates.values())
    result = {"atlas": args.atlas, "ref_m64": args.ref_m64, "rom": rom, "command": " ".join(cmd),
              "OSS_ROM": env["OSS_ROM"], "returncode": proc.returncode, "parsed_metrics": metrics, "gates": gates,
              "validate": validate,
              "pass": bool(ok), "output": out if args.json else None, "header_problems": problems}
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        if validate and "output" in validate:
            print(validate["output"].splitlines()[0] if validate["output"] else "validate: (no output)")
        print(f"$ OSS_ROM={env['OSS_ROM']} {' '.join(cmd)}")
        print(out.rstrip())
        print(f"PARSED {metrics}" if metrics else "PARSED (no metrics recognised; read the raw output above)")
        if gates:
            print(f"GATES  {gates}")
        print(f"RESULT {'PASS' if ok else 'FAIL'} (atlas_audit exit {proc.returncode})")
    return 0 if ok else 1


# ---------------------------------------------------------------------------------------------
# export (atlas_search run directory -> Frame-0 .m64)
# ---------------------------------------------------------------------------------------------
def load_cells(run_dir):
    path = os.path.join(run_dir, "cells.jsonl")
    if not os.path.isfile(path):
        raise CliError(f"{path} not found.\nFIX: pass an atlas_search run directory (it contains cells.jsonl + tree.bin), "
                       "e.g. runs/<name>/ as given by --out.")
    cells = []
    with open(path) as fp:
        for idx, line in enumerate(fp):
            if not line.strip():
                continue
            c = json.loads(line)
            lv_ar = keys = stars = 0
            for e in c.get("key", []):
                if e[0] == 0:
                    if e[1] == 0:
                        lv_ar = e[2]
                    elif e[1] == 1:
                        keys = e[2]
                    elif e[1] == 2:
                        stars = e[2]
            cells.append({"cell": idx, "id": c.get("id", idx), "node": c.get("node", -1), "frames": c.get("frames", 0),
                          "level": lv_ar >> 8, "area": lv_ar & 0xFF, "stars": stars, "keys": keys,
                          "busy": bool(c.get("busy", False))})
    return cells


def tree_lineage(run_dir, node):
    path = os.path.join(run_dir, "tree.bin")
    if not os.path.isfile(path):
        raise CliError(f"{path} not found (the run did not save its input tree).")
    bin_ = open(path, "rb").read()
    n = struct.unpack_from("<I", bin_, 0)[0]
    offs = []
    i = 4
    for _ in range(n):
        offs.append(i)
        ln = struct.unpack_from("<I", bin_, i + 4)[0]
        i += 8 + 4 * ln
    if not (0 <= node < n):
        raise CliError(f"node {node} not in tree.bin (has {n} nodes)")
    parts = []
    while node >= 0:
        o = offs[node]
        parent, ln = struct.unpack_from("<iI", bin_, o)
        parts.append(bin_[o + 8:o + 8 + 4 * ln])
        node = parent
    return b"".join(reversed(parts))


def cmd_export(args):
    run_dir = args.run_dir.rstrip("/")
    cells = load_cells(run_dir)
    if not cells:
        raise CliError(f"{run_dir}/cells.jsonl is empty")
    pool = cells
    if args.level is not None:
        pool = [c for c in pool if c["level"] == args.level and (args.area is None or c["area"] == args.area)]
    if args.list:
        rows = sorted(pool, key=lambda c: (-c["stars"], -c["keys"], c["busy"], c["frames"]))[:args.list]
        lines = [f"{'cell':>7} {'node':>7} {'frames':>8} {'lvl':>4} {'area':>4} {'stars':>5} {'keys':>4} busy"]
        lines += [f"{c['cell']:>7} {c['node']:>7} {c['frames']:>8} {c['level']:>4} {c['area']:>4} {c['stars']:>5} {c['keys']:>4} {c['busy']}" for c in rows]
        emit(args, {"run_dir": run_dir, "cells": len(cells), "top": rows}, lines)
        return 0
    if args.cell is not None:
        sel = [c for c in cells if c["cell"] == args.cell]
        how = f"cell {args.cell}"
    elif args.node is not None:
        sel = [c for c in cells if c["node"] == args.node] or [{"cell": None, "node": args.node, "frames": None, "level": None,
                                                                  "area": None, "stars": None, "keys": None, "busy": None}]
        how = f"node {args.node}"
    elif args.stars is not None:
        cand = [c for c in pool if c["stars"] >= args.stars and not c["busy"]] or [c for c in pool if c["stars"] >= args.stars]
        sel = sorted(cand, key=lambda c: c["frames"])[:1]
        how = f"fastest cell with stars >= {args.stars}" + (f" in L{args.level}" if args.level is not None else "")
    else:
        sel = sorted(pool, key=lambda c: (-c["keys"], -c["stars"], c["busy"], c["frames"]))[:1]
        how = "best cell (most keys, then stars, non-busy, fewest frames)" + (f" in L{args.level}" if args.level is not None else "")
    if not sel:
        raise CliError(f"no cell matches ({how}). FIX: run `oss2_cli.py export {run_dir} --list 20` to see what the run reached.")
    c = sel[0]
    raw = tree_lineage(run_dir, c["node"])
    n_in = len(raw) // 4
    rom = args.rom
    if rom is None:
        gv = os.path.join(run_dir, "game_version")
        if os.path.isfile(gv):
            rom = open(gv).read().strip().lower()
        else:
            try:
                rom = json.load(open(os.path.join(run_dir, "stats.json"))).get("version", "us")
            except Exception:
                rom = "us"
    if rom not in ("jp", "us"):
        raise CliError(f"cannot tell the run's ROM (got {rom!r}); pass --rom jp|us")
    out = args.out or os.path.join(run_dir, f"export_cell{c['cell'] if c['cell'] is not None else 'n' + str(c['node'])}.m64")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "wb") as fp:
        fp.write(build_header(None, n_in, rom))
        fp.write(raw)
    warn = []
    if c["frames"] is not None and c["frames"] != n_in:
        warn.append(f"lineage has {n_in} inputs but the cell says frames={c['frames']}")
    result = {"run_dir": run_dir, "selected": c, "how": how, "out": out, "inputs": n_in, "rom": rom, "warnings": warn}
    lines = [f"RUN    {run_dir} ({len(cells)} cells)  select: {how}",
             f"CELL   cell={c['cell']} node={c['node']} frames={c['frames']} L{c['level']}A{c['area']} stars={c['stars']} keys={c['keys']} busy={c['busy']}",
             f"WROTE  {out} ({n_in} inputs, {rom.upper()} 0x400 header)"] + [f"WARN   {w}" for w in warn]
    rc = 0
    if not args.no_verify:
        vargs = argparse.Namespace(m64=out, rom=rom, expect_stars=(c["stars"] or None), expect_grand_star=False,
                                   until_frame=None, events=False, strict_header=False, json=True)
        import io
        import contextlib
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cmd_verify(vargs)
        v = json.loads(buf.getvalue())
        result["verify"] = {"pass": v["pass"], "end_state": v["end_state"], "checks": v["checks"]}
        es = v["end_state"]
        lines.append(f"VERIFY {'PASS' if v['pass'] else 'FAIL'}: Frame-0 replay ends L{es['level']}A{es['area']} stars={es['stars']} "
                     f"action={es['action']} pos={es['pos']}")
        chk = v["checks"].get("expect_stars")
        if chk and chk.get("first_hit"):
            lines.append(f"       first_hit(stars>={c['stars']}) @ frame {chk['first_hit']['frame']}")
    lines.append(f"NEXT   python3 tools/oss2_cli.py viewer-url {out}")
    emit(args, result, lines)
    return rc


# ---------------------------------------------------------------------------------------------
# argparse
# ---------------------------------------------------------------------------------------------
def main(argv=None):
    p = argparse.ArgumentParser(
        prog="oss2_cli.py",
        description=__doc__.split("\n\n")[0] + "  Frame F = state after F inputs (frame 0 = power-on).",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Run `oss2_cli.py <command> --help` for the recipes of each command.",
    )
    sub = p.add_subparsers(dest="cmd", metavar="<command>")

    def add(name, fn, help_, epilog):
        sp = sub.add_parser(name, help=help_, description=help_, epilog=epilog,
                            formatter_class=argparse.RawDescriptionHelpFormatter)
        sp.set_defaults(fn=fn)
        sp.add_argument("--json", action="store_true", help="print one JSON object instead of text")
        return sp

    sp = add("verify", cmd_verify, "Replay an .m64 from power-on (zero RAM edits) and report header, stars, masks, end state.",
             "examples:\n  oss2_cli.py verify runs/jp120_m1_star33.m64 --expect-stars 33\n"
             "  oss2_cli.py verify master.m64 --expect-grand-star --events\n"
             "  oss2_cli.py verify us.m64 --rom us --until-frame 50000\n"
             "notes: first_hit = first frame the expectation is met; frames after it are 'trailing' (the raw\n"
             "file length is NOT the split time -- always quote first_hit).")
    sp.add_argument("m64")
    sp.add_argument("--rom", choices=["jp", "us"], help="force ROM (default: from header CRC/country)")
    sp.add_argument("--expect-stars", type=int, help="fail unless the star count reaches N")
    sp.add_argument("--expect-grand-star", action="store_true", help="fail unless ACT_JUMBO_STAR_CUTSCENE (0x1909) is reached")
    sp.add_argument("--until-frame", type=int, help="stop replaying at this frame")
    sp.add_argument("--events", action="store_true", help="list every star event with frame + mask change")
    sp.add_argument("--strict-header", action="store_true", help="also fail on header warnings")

    sp = add("fix-header", cmd_fix_header, "Rewrite the 0x400-byte .m64 header for JP or US (inputs untouched).",
             "examples:\n  oss2_cli.py fix-header out.m64 --rom jp            # in place, writes out.m64.bak\n"
             "  oss2_cli.py fix-header in.m64 --rom us --out us.m64\n  oss2_cli.py fix-header in.m64 --rom jp --dry-run\n"
             "writes: magic M64\\x1a, version 3, VI=2*N, samples=N, 1 controller, power-on start, CRC1+country\n"
             "(JP 0x4eaa3d0e/0x004a, US 0x635a2bff/0x0045 -- the oss2 archive.rs convention).")
    sp.add_argument("m64")
    sp.add_argument("--rom", choices=["jp", "us"], required=True)
    sp.add_argument("--out", help="write here instead of in place")
    sp.add_argument("--dry-run", action="store_true")
    sp.add_argument("--no-backup", action="store_true", help="do not write <m64>.bak when editing in place")
    sp.add_argument("--raw", action="store_true", help="the file is a headerless input dump (4 bytes/frame): prepend a header")

    sp = add("invariance", cmd_invariance, "#211 audit: perturb RNG and/or global timer at --at and re-check the outcome.",
             "examples:\n  oss2_cli.py invariance v077.m64 --at 133074 --trials 20 --mode both --expect-stars 81\n"
             "  oss2_cli.py invariance seg.m64 --at 5000 --mode rng            # compare to unperturbed end state\n"
             "pass criterion: --expect-stars/--expect-grand-star if given, else identical end stars+masks+level.\n"
             "the perturbation is a TEST-ONLY RAM write; never ship movies built that way.")
    sp.add_argument("m64")
    sp.add_argument("--at", type=int, required=True, help="frame at which to perturb (usually the course entry)")
    sp.add_argument("--until", type=int, help="replay the tail only up to this frame (default: end of file)")
    sp.add_argument("--trials", type=int, default=20)
    sp.add_argument("--mode", choices=["rng", "gt", "both"], default="both")
    sp.add_argument("--rom", choices=["jp", "us"])
    sp.add_argument("--expect-stars", type=int)
    sp.add_argument("--expect-grand-star", action="store_true")
    sp.add_argument("--min-pass", type=int, help="pass threshold (default: all trials)")
    sp.add_argument("--seed", type=int, default=211, help="seed for choosing perturbations (reproducible)")

    sp = add("diff", cmd_diff, "Find the first frame where two replays diverge (input/pos/vel/action/rng/gt/coins/stars). Works cross-ROM.",
             "examples:\n  oss2_cli.py diff a.m64 b.m64\n"
             "  oss2_cli.py diff us.m64 jp.m64 --rom-a us --rom-b jp --from-a 1646 --from-b 1579 --max-frames 3000\n"
             "  oss2_cli.py diff a.m64 b.m64 --fields pos,action --tol 0.01\n"
             "cross-ROM runs skip rng/gt by default (they differ by construction); pass --fields to include them.")
    sp.add_argument("a")
    sp.add_argument("b")
    sp.add_argument("--rom-a", choices=["jp", "us"])
    sp.add_argument("--rom-b", choices=["jp", "us"])
    sp.add_argument("--from-a", type=int, default=0)
    sp.add_argument("--from-b", type=int, default=0)
    sp.add_argument("--max-frames", type=int)
    sp.add_argument("--fields", help=f"comma list from {','.join(DIFF_FIELDS)}")
    sp.add_argument("--tol", type=float, default=0.0, help="tolerance for pos/vel/fvel (default exact)")

    sp = add("inspect", cmd_inspect, "Print Mario/game state (and optionally live objects) at chosen frames.",
             "examples:\n  oss2_cli.py inspect my.m64 --frames 0,1579,40944\n"
             "  oss2_cli.py inspect my.m64 --range 133074:133200 --every 10\n"
             "  oss2_cli.py inspect my.m64 --frames 135000 --objects --radius 1500\n"
             "  oss2_cli.py inspect my.m64 --frames 135000 --objects --bhv 0x7f9420   # only this behaviour\n"
             "default (no --frames/--range): the last frame.")
    sp.add_argument("m64")
    sp.add_argument("--frames", help="comma list, e.g. 100,200")
    sp.add_argument("--range", help="START:END inclusive")
    sp.add_argument("--every", type=int, default=1)
    sp.add_argument("--objects", action="store_true", help="also list active objects (slot, behaviour, interact, pos)")
    sp.add_argument("--radius", type=float, help="with --objects: only objects within R units of Mario (sorted by distance)")
    sp.add_argument("--bhv", help="with --objects: only this behaviour address (hex)")
    sp.add_argument("--rom", choices=["jp", "us"])

    sp = add("viewer-url", cmd_viewer_url, "Print a sm64-viewer URL (localhost:5173) that plays the .m64.",
             "examples:\n  oss2_cli.py viewer-url runs/jp120_m1_star33.m64 --start 40000 --title M1\n"
             "the viewer's /oss proxy (:8091) serves the objective-rrt-v2/ tree; files outside it are symlinked into\n"
             "runs/_cli_viewer/. The URL is checked against :8091. Servers are never started or stopped here.")
    sp.add_argument("m64")
    sp.add_argument("--start", type=int, default=0)
    sp.add_argument("--title")
    sp.add_argument("--name", help="published file name (default: basename)")
    sp.add_argument("--no-publish", action="store_true")
    sp.add_argument("--rom", choices=["jp", "us"])

    sp = add("export", cmd_export, "Export a cell of an atlas_search run directory as a Frame-0 .m64 (then verify it).",
             "examples:\n  oss2_cli.py export runs/my_run --list 20                 # what did the run reach?\n"
             "  oss2_cli.py export runs/my_run --out best.m64             # best cell (keys, stars, non-busy, fewest frames)\n"
             "  oss2_cli.py export runs/my_run --stars 17 --out s17.m64   # fastest cell that has >= 17 stars\n"
             "  oss2_cli.py export runs/my_run --level 24 --stars 17      # ... restricted to level 24\n"
             "  oss2_cli.py export runs/my_run --cell 1234                # exact line index of cells.jsonl\n"
             "the .m64 gets the run's ROM header (game_version / stats.json, or --rom) and is replayed from frame 0.")
    sp.add_argument("run_dir")
    sp.add_argument("--out", help="output .m64 (default: <run_dir>/export_cell<N>.m64)")
    sp.add_argument("--cell", type=int, help="cells.jsonl line index")
    sp.add_argument("--node", type=int, help="tree.bin node id")
    sp.add_argument("--stars", type=int, help="fastest cell with at least this many stars")
    sp.add_argument("--level", type=int, help="restrict selection to this level number")
    sp.add_argument("--area", type=int, help="with --level: restrict to this area")
    sp.add_argument("--list", type=int, help="print the top K cells and exit")
    sp.add_argument("--rom", choices=["jp", "us"])
    sp.add_argument("--no-verify", action="store_true")

    sp = add("audit-atlas", cmd_audit_atlas, "Run `atlas_audit tas` on a reference replay (loops / root fallthrough), ROM auto-selected.",
             "examples:\n  oss2_cli.py audit-atlas oss2/atlases/star120_jp.json runs/jp120_m1_star33.m64\n"
             "  oss2_cli.py audit-atlas oss2/atlases/coin100_wf.json ref.m64 --rom us --max-root-frames 0 --max-loop-pct 1.0\n"
             "  oss2_cli.py audit-atlas atlas.json ref.m64 -- --dump 1000..1100     # extra args go to atlas_audit\n"
             "healthy atlas: 0f root fallthrough, controllable loops < ~1% of controllable frames. atlas_audit prints\n"
             "its own stricter FAIL/PASS word next to CONTROLLABLE LOOPS; it is reported but only --max-loop-pct gates.")
    sp.add_argument("atlas")
    sp.add_argument("ref_m64")
    sp.add_argument("--rom", choices=["jp", "us"])
    sp.add_argument("--max-loops", type=int, default=30)
    sp.add_argument("--from-frame0", action="store_true", help="audit from frame 0 instead of the default course-entry start")
    sp.add_argument("--max-root-frames", type=int, help="fail if ROOT FALLTHROUGH frames exceed this (healthy: 0)")
    sp.add_argument("--max-loop-pct", type=float, help="fail if CONTROLLABLE LOOPS %% exceeds this (swarm bar: 1.0)")
    sp.add_argument("--threads", type=int, default=2, help="RAYON_NUM_THREADS if not already set (default 2)")
    sp.add_argument("--no-validate", action="store_true", help="skip the `atlas_audit validate` lint that runs first")
    sp.add_argument("extra", nargs="*", help="extra args after `--` are passed to atlas_audit")

    args = p.parse_args(argv)
    if not getattr(args, "fn", None):
        p.print_help()
        return 2
    try:
        return args.fn(args)
    except CliError as e:
        if getattr(args, "json", False):
            print(json.dumps({"error": str(e), "pass": False}))
        else:
            sys.stderr.write(f"ERROR: {e}\n")
        return 2


if __name__ == "__main__":
    signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # `| head` must not print a BrokenPipe traceback
    sys.exit(main())
