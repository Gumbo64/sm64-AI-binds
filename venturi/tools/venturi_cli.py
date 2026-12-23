#!/usr/bin/env python3
"""venturi_cli.py -- one turnkey CLI for verifying, inspecting, diffing and auditing SM64 .m64 replays.

Wraps the existing jp_core / sm64_binds WASM engine (JP + US) and the venturi `atlas_audit` binary.
No pip installs needed: if `sm64_binds` is not importable, the script re-executes itself under the
project venv automatically.

Frame convention used by EVERY subcommand:
    "frame F" = the game state AFTER the first F inputs have been stepped.
    frame 0   = power-on (no input stepped yet).  A movie with N inputs ends at frame N.

Quick start (copy-paste):
    python3 tools/venturi_cli.py doctor                      # preflight: stale binaries, disk, zombies, GPU sidecar
    python3 tools/venturi_cli.py status --visit V019         # orientation: incumbent .m64s, live PIDs, visit US frames
    python3 tools/venturi_cli.py run engine/atlases/coin100_bob_koopa_jp.json 10 --seed runs/jp120_pass2/anchor_21star_v018_fast.m64 \
        --trial-from 23478 --trial-goal stars:23@6.1 --out runs/x --expect-stars 23 \
        -- --guide-m64 /workspaces/sm64-combined/sm64-binds-jp/tas/tasvideos-7310M-120star.m64 --guide-from 23657 --guide-to 26173
    python3 tools/venturi_cli.py verify runs/jp120_m1_star33.m64 --expect-stars 33
    python3 tools/venturi_cli.py verify runs/pass2_compile/master_pass2_120star_jp.m64 --expect-grand-star
    python3 tools/venturi_cli.py m64 fix-header my.m64 --rom jp
    python3 tools/venturi_cli.py gate invariance my.m64 --at 133074 --trials 20 --mode both
    python3 tools/venturi_cli.py diff a.m64 b.m64 --from-a 1000 --from-b 1000 --max-frames 5000
    python3 tools/venturi_cli.py inspect my.m64 --frames 100,200 --objects
    python3 tools/venturi_cli.py gate census my.m64 --rom jp --visit V081 --seeds 512 --gt-mods 0,-1
    python3 tools/venturi_cli.py gate midlevel-0f mine my.m64 --rom jp --from 18500 --to 18625 --out bank.json
    python3 tools/venturi_cli.py gate midlevel-0f absorb broken.m64 --ref master.m64 --rom jp --at 18629 --offset 31 --out fixed.m64
    python3 tools/venturi_cli.py gate map prefix.m64 --ref master.m64 --rom us --seeds 32 --workers 2 --out gm.json
    python3 tools/venturi_cli.py m64 viewer-url my.m64 --start 133000
    python3 tools/venturi_cli.py audit-atlas engine/atlases/star120_jp.json runs/jp120_m1_star33.m64
    python3 tools/venturi_cli.py m64 export runs/<atlas_search_run_dir> --stars 17 --out s17.m64

Exit codes: 0 = pass / ok, 1 = check failed (e.g. expected stars not reached), 2 = usage or input error.
Use --json on supported commands for machine-readable output.
"""
import os
from pathlib import Path
import sys

TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)
from venturi_lib import commands
from venturi_lib.commands import ConsistentValue


# Hooks must work in a plain Git checkout without replay bindings.
if __name__ == "__main__" and commands.is_local(sys.argv[1:]):
    from venturi_lib.review import main as local_main
    sys.exit(local_main(sys.argv[1:]))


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
    if os.environ.get("VENTURI_CLI_REEXEC") != "1":
        for _py in _VENVS:
            if os.path.exists(_py):
                os.environ["VENTURI_CLI_REEXEC"] = "1"
                os.execv(_py, [_py, os.path.abspath(sys.argv[0])] + sys.argv[1:])
    sys.stderr.write(
        "ERROR: python module `sm64_binds` not found and no project venv exists.\n"
        "FIX: run with /workspaces/sm64-combined/sm64-binds-jp/python/.venv/bin/python3 tools/venturi_cli.py ...\n"
    )
    sys.exit(2)

import argparse
from collections import Counter
from contextlib import redirect_stdout
import ctypes
import io
import signal
import json
import math
import random
import re
import shlex
import shutil
import socket
import struct
import subprocess
import tempfile
from types import SimpleNamespace
import time

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # .../venturi
sys.path.insert(0, os.path.join(BASE_DIR, "tools", "jp_port"))
import jp_core as jc  # noqa: E402
from sm64_binds import SM64GameGenerator, GamePad  # noqa: E402

# ---------------------------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------------------------
from venturi_lib.roms import ROM_FILE, WASM
from venturi_lib.m64 import (COUNTRY_TO_ROM, HDR_ALT_CRC, HDR_CANON, M64_DATA_OFFSET,
                             CliError, build_header, detect_rom, encode_inputs, header_info, read_m64)
from venturi_lib.rng import RNG_CYCLE_LEN, forward_rng_calls, rng_distance

ADDR = {"jp": jc.JP, "us": jc.US}

COURSES = [  # index = course number (1-based); 0 = castle secret stars (stored in save flags)
    "CASTLE", "BOB", "WF", "JRB", "CCM", "BBH", "HMC", "LLL", "SSL", "DDD", "SL", "WDW", "TTM",
    "THI", "TTC", "RR", "BITDW", "BITFS", "BITS", "PSS", "COTMC", "TOTWC", "VCUTM", "WMOTR", "SA", "CAKE",
]
SAVE_FLAG_BITS = {
    0x2: "WING_CAP", 0x4: "METAL_CAP", 0x8: "VANISH_CAP", 0x10: "KEY_1", 0x20: "KEY_2",
    0x40: "BASEMENT_DOOR", 0x80: "UPSTAIRS_DOOR", 0x100: "DDD_MOVED_BACK", 0x200: "MOAT_DRAINED",
    0x400: "PSS_DOOR", 0x800: "WF_DOOR", 0x1000: "CCM_DOOR", 0x2000: "JRB_DOOR",
    0x4000: "BITDW_DOOR", 0x8000: "BITFS_DOOR", 0x100000: "50_STAR_DOOR",
    0x1000000: "TOAD_STAR_1", 0x2000000: "TOAD_STAR_2", 0x4000000: "TOAD_STAR_3",
    0x8000000: "MIPS_STAR_1", 0x10000000: "MIPS_STAR_2",
}
LEVEL_NAMES = {
    4: "BBH", 5: "CCM", 6: "CASTLE", 7: "HMC", 8: "SSL", 9: "BOB", 10: "SL", 11: "WDW",
    12: "JRB", 13: "THI", 14: "TTC", 15: "RR", 16: "GROUNDS", 17: "BITDW", 18: "VCUTM",
    19: "BITFS", 20: "SA", 21: "BITS", 22: "LLL", 23: "DDD", 24: "WF", 25: "END",
    26: "COURTYARD", 27: "PSS", 28: "COTMC", 29: "TOTWC", 30: "B1", 31: "WMOTR", 33: "B2",
    34: "B3", 36: "TTM",
}
HUB_LEVELS = (6, 16, 26)
MAIN_COURSE_LEVELS = {9, 24, 12, 5, 4, 7, 22, 8, 23, 10, 11, 36, 13, 14, 15}
ACT_NAMES = {
    0x0C400201: "IDLE", 0x04000440: "WALKING", 0x03000880: "JUMP", 0x03000881: "DOUBLE_JUMP",
    0x01000882: "TRIPLE_JUMP", 0x03000888: "LONG_JUMP", 0x0188088A: "DIVE", 0x008008A9: "GROUND_POUND",
    0x00001302: "STAR_DANCE_EXIT", 0x00001307: "STAR_DANCE_NO_EXIT", 0x00001909: "JUMBO_STAR_CUTSCENE",
    0x20001306: "READING_NPC_DIALOG", 0x20001305: "READING_AUTOMATIC_DIALOG", 0x00001308: "READING_SIGN",
    0x00001300: "DISAPPEARED", 0x00001904: "FALL_AFTER_STAR_GRAB",
    0x0100088C: "FREEFALL", 0x00001926: "EXIT_AIRBORNE", 0x00001327: "EXIT_LAND_SAVE_DIALOG",
    0x00001928: "DEATH_EXIT", 0x0000192A: "SPECIAL_DEATH_EXIT", 0x0000192C: "FALLING_DEATH_EXIT",
    0x00020467: "DEATH_EXIT_LAND", 0x00020460: "HARD_BACKWARD_GROUND_KB",
    0x00001924: "SPAWN_NO_SPIN_AIRBORNE", 0x00001925: "SPAWN_SPIN_AIRBORNE",
    0x300024D0: "BREASTSTROKE", 0x300024D1: "SWIMMING_END",
    0x20810446: "RIDING_SHELL_GROUND", 0x0281089A: "RIDING_SHELL_JUMP", 0x0081089B: "RIDING_SHELL_FALL",
}
ACT_GRAND_STAR = jc.ACT_JUMBO_STAR_CUTSCENE  # 0x1909, L34 (Bowser 3 jumbo star cutscene)
ACT_STAR_DANCE_EXIT = 0x00001302
ACT_STAR_DANCE_WATER = 0x00001303
ACT_STAR_DANCE_NO_EXIT = 0x00001307
ACT_FALL_AFTER_STAR_GRAB = 0x00001904
STAR_DANCE_ACTIONS = (ACT_STAR_DANCE_EXIT, ACT_STAR_DANCE_NO_EXIT, ACT_STAR_DANCE_WATER)
ACT_READING_NPC_DIALOG = 0x20001306
TIME_STOP_DIALOG_MASK = 0x42
SAVE_FLAG_BY_NAME = {nm.upper(): bit for bit, nm in SAVE_FLAG_BITS.items()}


def _parse_save_flags(spec):
    """Parse --expect-save-flags: hex/int mask (0x04, 0x0900012f) or comma-separated flag names (METAL_CAP,KEY_2)."""
    if spec is None:
        return None
    s = str(spec).strip()
    if not s:
        raise CliError("--expect-save-flags cannot be empty")
    mask = 0
    for tok in (t.strip() for t in s.split(",") if t.strip()):
        try:
            mask |= int(tok, 0)
            continue
        except ValueError:
            pass
        key = tok.upper()
        if key.startswith("SAVE_FLAG_HAVE_"):
            key = key[len("SAVE_FLAG_HAVE_"):]
        elif key.startswith("SAVE_FLAG_"):
            key = key[len("SAVE_FLAG_"):]
        if key not in SAVE_FLAG_BY_NAME:
            known = ", ".join(SAVE_FLAG_BITS.values())
            raise CliError(f"unknown save flag '{tok}' in --expect-save-flags.\nFIX: use hex (e.g. 0x04) or names from: {known}")
        mask |= SAVE_FLAG_BY_NAME[key]
    if mask <= 0:
        raise CliError(f"--expect-save-flags '{spec}' resolved to empty mask 0x0")
    return mask


def _save_flag_names(mask):
    names = [nm for bit, nm in SAVE_FLAG_BITS.items() if mask & bit]
    known_bits = 0
    for bit in SAVE_FLAG_BITS:
        known_bits |= bit
    rem = mask & ~known_bits
    if rem:
        names.append(f"{rem:#x}")
    return names


def _new_cutscene_tax():
    return {
        "total": 0,
        "cutscene": 0,
        "gameplay": 0,
        "STAR_DANCE_NO_EXIT": 0,
        "STAR_DANCE_EXIT": 0,
        "READING_NPC_DIALOG": 0,
        "time_stop_0x42": 0,
        "from_frame": None,
        "to_frame": None,
    }


def _record_cutscene_tax(acc, frame, action, time_stop):
    acc["total"] += 1
    if acc["from_frame"] is None:
        acc["from_frame"] = frame
    acc["to_frame"] = frame
    is_no_exit = action == ACT_STAR_DANCE_NO_EXIT
    is_exit = action == ACT_STAR_DANCE_EXIT
    is_npc_dlg = action == ACT_READING_NPC_DIALOG
    is_ts42 = time_stop == TIME_STOP_DIALOG_MASK
    if is_no_exit:
        acc["STAR_DANCE_NO_EXIT"] += 1
    if is_exit:
        acc["STAR_DANCE_EXIT"] += 1
    if is_npc_dlg:
        acc["READING_NPC_DIALOG"] += 1
    if is_ts42:
        acc["time_stop_0x42"] += 1
    if is_no_exit or is_exit or is_npc_dlg or is_ts42:
        acc["cutscene"] += 1
    else:
        acc["gameplay"] += 1


def format_cutscene_tax(tax):
    parts = []
    for k, lbl in (
        ("STAR_DANCE_NO_EXIT", "STAR_DANCE_NO_EXIT"),
        ("STAR_DANCE_EXIT", "STAR_DANCE_EXIT"),
        ("READING_NPC_DIALOG", "READING_NPC_DIALOG"),
        ("time_stop_0x42", "time_stop=0x42"),
    ):
        if tax.get(k, 0):
            parts.append(f"{lbl}={tax[k]}f")
    detail = f"; {', '.join(parts)}" if parts else ""
    span = ""
    if tax.get("from_frame") is not None and tax.get("to_frame") is not None:
        span = f" f{tax['from_frame']}..f{tax['to_frame']}"
    return f"cutscene={tax['cutscene']}f / gameplay={tax['gameplay']}f (total={tax['total']}f{span}{detail})"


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
            with open(WASM[rom], "rb") as fp:
                _GEN_CACHE[rom] = SM64GameGenerator(fp.read())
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
        for c in range(1, 26):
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
            "level_name": LEVEL_NAMES.get(st.level, f"L{st.level}"),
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
            "cameraSelectionFlags": st.camera_selection_flags,
            "camera_yaw": st.lakitu_yaw,
            "ttc_speed": st.ttc_speed,
            "dialog": st.dialog,
            "in_save_menu": st.in_save_menu(),
            "busy": bool(st.busy()),
            "trial_busy": _trial_busy(st),
            "delayed_warp_op": jc.read_i16(self.b, self.A["sDelayedWarpOp"]),
            "delayed_warp_timer": jc.read_i16(self.b, self.A["sDelayedWarpTimer"]),
            "time_stop": st.time_stop,
            "mario_time_stop": bool(st.time_stop & jc.TIME_STOP_MARIO_AND_DOORS),
        }

    def objects(self, near=None, radius=None, bhv=None):
        out = []
        pool = self.A["gObjectPool"]
        for i in range(jc.OBJECT_COUNT):
            off = pool + i * jc.OBJECT_SIZE
            if jc.read_i16(self.b, off + jc.OBJ_activeFlags) == 0:
                continue
            beh = jc.read_u32(self.b, off + jc.OBJ_behavior)
            if bhv is not None and (beh & 0xFFFFFF) != (bhv & 0xFFFFFF):
                continue
            p = [jc.read_f32(self.b, off + jc.OBJ_oPosX + 4 * k) for k in range(3)]
            if near is not None and radius is not None and math.dist(p, near) > radius:
                continue
            interact = jc.read_u32(self.b, off + jc.OBJ_oInteractType)
            parent = jc.read_u32(self.b, off + jc.OBJ_parentObj)
            parent_slot = jc.object_slot(pool, parent)
            parent_bhv = None
            if parent_slot is not None and jc.read_u16(self.b, parent + jc.OBJ_activeFlags):
                parent_bhv = f"{jc.read_u32(self.b, parent + jc.OBJ_behavior):#010x}"
            out.append({
                "slot": i,
                "bhv": f"{beh:#010x}",
                "interact": f"{interact:#x}",
                "coin_value": jc.read_i32(self.b, off + jc.OBJ_oDamageOrCoinValue) if interact == jc.INTERACT_COIN else None,
                "move_yaw": jc.read_i32(self.b, off + jc.OBJ_oMoveAngleYaw),
                "forward_vel": round(jc.read_f32(self.b, off + jc.OBJ_oForwardVel), 3),
                "parent_obj": f"{parent:#010x}",
                "parent_slot": parent_slot,
                "parent_bhv": parent_bhv,
                "timer": jc.read_i32(self.b, off + jc.OBJ_oTimer),
                "vel_y": round(jc.read_f32(self.b, off + jc.OBJ_oVelY), 3),
                "intangible_timer": jc.read_i32(self.b, off + jc.OBJ_oIntangibleTimer),
                "pos": [round(v, 1) for v in p],
                "action": jc.read_i32(self.b, off + jc.OBJ_oAction),
                "beh_params": f"{jc.read_u32(self.b, off + jc.OBJ_oBehParams):#010x}",
                "dist": round(math.dist(p, near), 1) if near is not None else None,
            })
        if near is not None:
            out.sort(key=lambda o: o["dist"])
        return out


def load_power_on_movie(path, forced_rom=None):
    header, pads = read_m64(path)
    rom, info, problems = detect_rom(header, len(pads), forced_rom)
    if info["version"] != 3 or not info["start_from_power_on"]:
        raise CliError(f"{path} requires a version 3 power-on movie.")
    return rom, pads, problems


def replay_window(emu, pads, first, last):
    """Yield one live emulator at each requested post-input frame."""
    if not 0 <= first <= last <= len(pads):
        raise CliError(f"window [{first}, {last}] is outside [0, {len(pads)}] or reversed")
    emu.run_to(pads, first)
    for frame in range(first, last + 1):
        emu.run_to(pads, frame)
        yield emu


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
def _verified_boot_polls(path):
    """Recognize the publisher's Mupen64Plus transport only with an exact paired movie."""
    path = Path(path)
    suffix = "-mupen64plus.m64"
    if not path.name.endswith(suffix):
        return 0
    canonical = path.with_name(path.name.removesuffix(suffix) + ".m64")
    if not canonical.is_file():
        return 0
    from publish_viewer import mupen64plus_twin
    raw = canonical.read_bytes()
    if len(raw) < M64_DATA_OFFSET or raw[:4] != b"M64\x1a":
        raise CliError(f"Invalid canonical sibling {canonical}")
    samples = struct.unpack_from("<I", raw, 0x18)[0]
    if len(raw) != M64_DATA_OFFSET + 4 * samples or path.read_bytes() != mupen64plus_twin(raw):
        raise CliError(f"{path} differs from the +1 neutral boot twin of {canonical}")
    return 1


def _resolve_7310m_reference(args, rom):
    import console_check

    ref_arg = getattr(args, "reference_7310m", None)
    want_match = bool(getattr(args, "match_7310m", False) or ref_arg)
    if not want_match:
        return None
    if rom != "us":
        raise CliError(f"--match-7310m / --reference-7310m requires a US movie (got rom={rom.upper()}).")
    if ref_arg:
        ref_path = Path(ref_arg)
        if not ref_path.is_file():
            raise CliError(f"7310M reference not found: {ref_arg}")
        return ref_path
    ref_path = console_check.find_default_7310m()
    if ref_path is None:
        raise CliError("Could not locate local 7310M reference .m64.\nFIX: pass --reference-7310m PATH.")
    return ref_path


def cmd_console_check(args):
    """Run deterministic N64 console-compatibility checks on an .m64 replay."""
    import console_check

    hdr, pads = read_m64(args.m64)
    file_size = os.path.getsize(args.m64)
    boot_polls = _verified_boot_polls(args.m64)
    strict = bool(getattr(args, "strict", False))
    strict_oem = bool(getattr(args, "strict_oem_stick", False))
    static_res = console_check.audit_header_and_inputs(
        hdr, pads, file_size=file_size, forced_rom=args.rom, boot_polls=boot_polls,
        strict=strict, strict_oem_stick=strict_oem,
    )
    rom = static_res["rom"]
    ref_path = _resolve_7310m_reference(args, rom)

    replay_res = None
    if not getattr(args, "no_replay", False):
        emu = Emu(rom)
        n = len(pads) - boot_polls
        if getattr(args, "until_frame", None) is not None:
            n = min(args.until_frame, n)
        mon = console_check.ReplayConsoleMonitor(initial_cf=emu.st.camera_selection_flags)
        for f in range(n):
            pad = pads[f + boot_polls]
            emu.step(pad)
            mon.observe(emu.frame, pad, emu.st, LEVEL_NAMES)
        replay_res = mon.summarize(strict=strict)

    fixed_cam_res = None
    if ref_path is not None:
        if boot_polls:
            raise CliError("--match-7310m requires a canonical 0-lead movie (not a +1f -mupen64plus.m64 twin).")
        try:
            fixed_cam_res = console_check.run_7310m_parity(
                Path(args.m64), ref_path, exact_windows=bool(getattr(args, "exact_windows", False))
            )
        except ValueError as exc:
            raise CliError(str(exc))

    report = console_check.combine_reports(static_res, replay_res, fixed_cam_res=fixed_cam_res)
    report["file"] = args.m64
    lines = [f"FILE   {args.m64}  ({len(pads)} inputs, rom={rom.upper()})"] + console_check.format_report(report)
    emit(args, report, lines)
    return 0 if report["pass"] else 1


def cmd_verify(args):
    hdr, pads = read_m64(args.m64)
    rom, info, problems = detect_rom(hdr, len(pads), args.rom)
    boot_polls = _verified_boot_polls(args.m64)
    want_console = bool(
        getattr(args, "console_check", False)
        or getattr(args, "match_7310m", False)
        or getattr(args, "reference_7310m", None)
    )
    console_mod = None
    console_mon = None
    console_static = None
    ref_path = None
    if want_console:
        import console_check as console_mod
        ref_path = _resolve_7310m_reference(args, rom)
        console_static = console_mod.audit_header_and_inputs(
            hdr, pads, file_size=os.path.getsize(args.m64), forced_rom=args.rom, boot_polls=boot_polls,
            strict=bool(args.strict_header), strict_oem_stick=bool(getattr(args, "strict_oem_stick", False)),
        )
    emu = Emu(rom)
    if want_console:
        console_mon = console_mod.ReplayConsoleMonitor(initial_cf=emu.st.camera_selection_flags)
    n = len(pads) - boot_polls
    if args.until_frame is not None:
        n = min(args.until_frame, n)
    star_events = []
    first_stars = None
    first_grand = None
    prev_stars = emu.st.stars
    prev_masks = emu.course_masks()
    prev_level = emu.st.level
    level_changes = 0
    for f in range(n):
        pad = pads[f + boot_polls]
        emu.step(pad)
        if console_mon is not None:
            console_mon.observe(emu.frame, pad, emu.st, LEVEL_NAMES)
        stars = emu.st.stars
        if stars != prev_stars:
            masks = emu.course_masks()
            changed = {k: f"{prev_masks[k]:#04x}->{masks[k]:#04x}" for k in masks if masks[k] != prev_masks[k]}
            star_events.append({"frame": emu.frame, "level": emu.st.level, "stars": f"{prev_stars}->{stars}", "masks": changed})
            prev_masks = masks
            prev_stars = stars
            if args.expect_stars is not None and first_stars is None and stars >= args.expect_stars:
                first_stars = emu.state()
        if first_grand is None and _is_grand_star(emu.st):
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
    expect_sf = _parse_save_flags(getattr(args, "expect_save_flags", None))
    if expect_sf is not None:
        missing = expect_sf & ~flags
        sf_ok = missing == 0
        result["checks"]["expect_save_flags"] = {
            "want": f"{expect_sf:#010x}",
            "want_names": _save_flag_names(expect_sf),
            "got": f"{flags:#010x}",
            "missing": f"{missing:#010x}",
            "missing_names": _save_flag_names(missing),
            "pass": sf_ok,
        }
        ok &= sf_ok
    if args.strict_header and problems:
        result["checks"]["strict_header"] = {"pass": False, "problems": problems}
        ok = False
    console_report = None
    if want_console:
        replay_cc = console_mon.summarize(strict=bool(args.strict_header))
        fixed_cam_res = None
        if ref_path is not None:
            if boot_polls:
                raise CliError("--match-7310m requires a canonical 0-lead movie (not a +1f -mupen64plus.m64 twin).")
            try:
                fixed_cam_res = console_mod.run_7310m_parity(
                    Path(args.m64), ref_path, exact_windows=bool(getattr(args, "exact_windows", False))
                )
            except ValueError as exc:
                raise CliError(str(exc))
        console_report = console_mod.combine_reports(console_static, replay_cc, fixed_cam_res=fixed_cam_res)
        result["console_check"] = console_report
        result["checks"]["console_check"] = {
            "pass": console_report["pass"],
            "checks": console_report["checks"],
            "failures": console_report["failures"],
            "warnings": console_report["warnings"],
        }
        ok &= console_report["pass"]
    result["pass"] = bool(ok)

    lines = [
        f"FILE   {args.m64}  ({len(pads)} inputs, rom={rom.upper()})",
        f"HEADER crc1={info['crc1']} country={info['country']} v{info['version']} samples={info['input_samples']} "
        f"start_type={info['start_type']} canonical={info.get('header_canonical_for_rom')}",
    ]
    if boot_polls:
        result["boot_polls"] = boot_polls
        lines.append("BOOT   Mupen64Plus twin matched byte for byte. Frame 0 follows one neutral boot poll.")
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
        if name == "console_check":
            lines.append(f"CHECK  console_check: {'PASS' if chk['pass'] else 'FAIL'}")
            continue
        fh = chk.get("first_hit")
        if name == "expect_save_flags":
            extra = (f" want={chk['want']} ({','.join(chk['want_names'])}) got={chk['got']}"
                     + (f" missing={','.join(chk['missing_names'])}" if not chk["pass"] else ""))
        else:
            extra = (f" first_hit@frame {fh['frame']} (L{fh['level']} {fh['action']} pos={fh['pos']}, "
                     f"trailing={chk['trailing_frames_after_first_hit']}f)") if fh else ""
        lines.append(f"CHECK  {name}: {'PASS' if chk['pass'] else 'FAIL'}{extra}")
    if console_report is not None:
        lines.extend(console_mod.format_report(console_report))
    lines.append(f"RESULT {'PASS' if ok else 'FAIL'}")
    emit(args, result, lines)
    return 0 if ok else 1


# ---------------------------------------------------------------------------------------------
# fix-header
# ---------------------------------------------------------------------------------------------
def cmd_slice(args):
    """Truncate an .m64 to its first N inputs with a clean canonical header (for --seed prefixes)."""
    hdr, pads = read_m64(args.m64)
    rom, _, _ = detect_rom(hdr, len(pads), forced=args.rom)
    n = args.frames
    if n < 0 or n > len(pads):
        raise CliError(f"--frames {n} out of range 0..{len(pads)} for {args.m64}")
    out = args.out
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    new_hdr = build_header(hdr, n, rom)
    with open(out, "wb") as f:
        f.write(new_hdr)
        f.write(encode_inputs(pads[:n]))
    res = {"pass": True, "src": args.m64, "out": out, "rom": rom, "frames": n, "src_frames": len(pads)}
    if args.json:
        print(json.dumps(res, indent=2))
    else:
        print(f"SLICED {args.m64} ({len(pads)}f) -> {out} ({n}f, rom={rom.upper()}, canonical header)")
    return 0


def cmd_rephase(args):
    from rephase_master import RephaseError, rebalance

    def pairs(values, separator, flag):
        try:
            result = []
            for value in values:
                first, last = value.split(separator)
                result.append((int(first), int(last)))
            return result
        except ValueError as exc:
            raise CliError(f"invalid {flag} frame pair: {exc}") from exc

    deletes = pairs(args.delete, "..", "--delete")
    inserts = pairs(args.insert, ":", "--insert")
    if os.path.realpath(args.m64) == os.path.realpath(args.out):
        raise CliError("--out must differ from the reference movie")

    hdr, pads = read_m64(args.m64)
    _, _, problems = detect_rom(hdr, len(pads), "jp")
    if problems:
        raise CliError("reference must be a power-on JP movie: " + "; ".join(problems))
    try:
        candidate, adjustments = rebalance(Emu("jp"), pads, deletes, inserts, args.pin)
    except RephaseError as exc:
        raise CliError(str(exc)) from exc

    output = os.path.abspath(args.out)
    os.makedirs(os.path.dirname(output), exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=os.path.dirname(output), suffix=".m64", delete=False) as temp:
        pending = temp.name
        temp.write(build_header(hdr, len(candidate), "jp"))
        temp.write(encode_inputs(candidate))
    try:
        check = SimpleNamespace(m64=pending, rom="jp", until_frame=None, expect_stars=120,
                                expect_grand_star=True, strict_header=True, events=False, json=True)
        report = io.StringIO()
        with redirect_stdout(report):
            rc = cmd_verify(check)
        if rc:
            raise CliError("rephased movie failed independent Frame-0 verification")
        grand = json.loads(report.getvalue())["checks"]["expect_grand_star"]["first_hit"]["frame"]
        os.replace(pending, output)
    finally:
        if os.path.exists(pending):
            os.unlink(pending)
    emit(args, {"out": args.out, "inputs": len(candidate), "input_delta": len(candidate) - len(pads),
                "grand_star_frame": grand, "adjustments": adjustments, "pass": True},
         [f"PASS Frame-0 verification, Grand Star f{grand}",
          *[f"  confirm f{row['reference_confirm']} neutral pad {row['before']} -> {row['after']}"
            for row in adjustments],
          f"WROTE {args.out} ({len(candidate)} inputs, {len(candidate) - len(pads):+d}f)"])
    return 0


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
    return {"stars": emu.st.stars, "level": emu.st.level, "masks": m, "grand": _is_grand_star(emu.st)}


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

    baseline_coins = []
    if args.until is None and until - args.at > 10_000:
        print("[venturi_cli] Replaying the full tail per trial. Use --until to limit the audit to a visit.",
              file=sys.stderr, flush=True)

    def run_tail(seed=None, gt_off=0, *, reference=False):
        emu.restore(snap)
        if seed is not None:
            ctypes.c_uint16.from_address(emu.b + emu.A["gRandomSeed16"]).value = seed & 0xFFFF
        if gt_off:
            ctypes.c_uint32.from_address(emu.b + emu.A["gGlobalTimer"]).value = (gt0 + gt_off) & 0xFFFFFFFF
        hit = None
        peak = emu.st.coins if args.report_coins else None
        first_short = None
        first_star_grab = first_hub_return = None
        if args.report_first_hit:
            start_stars, previous_level = emu.st.stars, emu.st.level
        for f in range(args.at, until):
            emu.step(pads[f])
            if args.report_first_hit:
                if first_star_grab is None and emu.st.stars > start_stars:
                    first_star_grab = emu.frame
                if first_hub_return is None:
                    level = emu.st.level
                    if level in HUB_LEVELS and previous_level > 0 and previous_level not in HUB_LEVELS:
                        first_hub_return = emu.frame
                    previous_level = level
            if args.report_coins:
                st = emu.st
                coins, level, area = st.coins, st.level, st.area
                peak = max(peak, coins)
                if reference:
                    baseline_coins.append((coins, level, area))
                elif first_short is None:
                    want, ref_level, ref_area = baseline_coins[f - args.at]
                    if (level, area) == (ref_level, ref_area) and coins < want:
                        first_short = {"frame": emu.frame, "coins": coins, "baseline_coins": want}
            if hit is None and args.expect_stars is not None and emu.st.stars >= args.expect_stars:
                hit = emu.frame
            if hit is None and args.expect_grand_star and _is_grand_star(emu.st):
                hit = emu.frame
        report = {"max_coins": peak, "end_coins": emu.st.coins,
                  "first_coin_shortfall": first_short} if args.report_coins else {}
        timing = {"first_star_grab": first_star_grab,
                  "first_hub_return": first_hub_return} if args.report_first_hit else {}
        return outcome(emu), hit, report, timing

    base, base_hit, base_report, base_timing = run_tail(reference=True)
    rnd = random.Random(args.seed)
    trials = []
    modes = {"rng": ["rng"], "gt": ["gt"], "both": ["rng", "gt"]}[args.mode]
    for t in range(args.trials):
        seed = rnd.randrange(0x10000) if "rng" in modes else None
        if seed == rng0:
            seed = (seed + 1) & 0xFFFF
        gt_off = rnd.choice([1, 2, 3, 5, 7, 11, 13, 29, 53, 97, 149, 251, 509]) if "gt" in modes else 0
        out, hit, coin_report, timing = run_tail(seed, gt_off)
        if args.expect_stars is not None or args.expect_grand_star:
            ok = hit is not None
        else:
            ok = (out["stars"] == base["stars"] and out["masks"] == base["masks"] and out["level"] == base["level"])
        trials.append({"trial": t, "rng": f"{seed:#06x}" if seed is not None else None, "gt_offset": gt_off,
                       "pass": ok, "stars": out["stars"], "level": out["level"], "first_hit": hit,
                       **timing, **(coin_report if not ok else {})})
        print(f"[venturi_cli] invariance {t + 1}/{args.trials}: {'PASS' if ok else 'FAIL'}",
              file=sys.stderr, flush=True)
    n_pass = sum(1 for t in trials if t["pass"])
    min_pass = args.min_pass if args.min_pass is not None else args.trials
    ok_all = n_pass >= min_pass
    crit = (f"stars>={args.expect_stars}" if args.expect_stars is not None else
            ("grand star" if args.expect_grand_star else "same end stars+masks+level as the unperturbed replay"))
    result = {"file": args.m64, "rom": rom, "at": args.at, "until": until, "mode": args.mode, "criterion": crit,
              "baseline": {"rng_at": f"{rng0:#06x}", "gt_at": gt0, "stars": base["stars"], "level": base["level"],
                           "first_hit": base_hit, **base_timing},
              "passes": n_pass, "trials": args.trials, "min_pass": min_pass, "pass": ok_all, "results": trials,
              "header_problems": problems,
              "note": "TEST-ONLY RAM perturbation of gRandomSeed16/gGlobalTimer at --at; never ship such edits."}
    def timings(row):
        return "" if not args.report_first_hit else (
            f" first_star_grab={row['first_star_grab']} first_hub_return={row['first_hub_return']}"
        )

    lines = [
        f"FILE   {args.m64} rom={rom.upper()} perturb@frame {args.at} (rng={rng0:#06x} gt={gt0}) replay to {until}",
        f"CRIT   {crit}",
        f"BASE   stars={base['stars']} L{base['level']} first_hit={base_hit}{timings(base_timing)}",
    ]
    for t in trials:
        lines.append(f"  #{t['trial']:<3} rng={t['rng'] or '-':>7} gt+{t['gt_offset']:<4} -> "
                     f"{'PASS' if t['pass'] else 'FAIL'} stars={t['stars']} L{t['level']} first_hit={t['first_hit']}"
                     f"{timings(t)}")
    if args.report_coins:
        failed_peaks = sorted(Counter(t["max_coins"] for t in trials if not t["pass"]).items())
        result["baseline"].update(base_report)
        result["failed_max_coin_counts"] = dict(failed_peaks)
        lines.append(f"COINS  baseline max={base_report['max_coins']} end={base_report['end_coins']}")
        for t in trials:
            if t["pass"]:
                continue
            first = t["first_coin_shortfall"]
            short = (f"f{first['frame']} ({first['coins']} vs {first['baseline_coins']})" if first else "-")
            lines.append(f"  #{t['trial']:<3} max={t['max_coins']} end={t['end_coins']} first shortfall={short}")
        if failed_peaks:
            lines.append("FAILED MAX COINS " + ", ".join(f"{coins} × {count}" for coins, count in failed_peaks))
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
    rom_a, _, _ = detect_rom(hdr_a, len(pads_a), args.rom_a or args.rom)
    rom_b, _, _ = detect_rom(hdr_b, len(pads_b), args.rom_b or args.rom)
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
def _resolve_frame_index(f, n):
    """Resolve a frame index in [0, n], allowing negative indices from the end (-1 == n)."""
    resolved = (n + 1 + f) if f < 0 else f
    if resolved < 0 or resolved > n:
        raise CliError(f"frame {f} out of range [0, {n}] (or negative from end: -1..-{n + 1})")
    return resolved


def parse_frames(args, n):
    frames = []
    if args.frames:
        frames = [_resolve_frame_index(int(x), n) for x in args.frames.split(",") if x.strip()]
    if args.range:
        try:
            a, b = args.range.split(":")
            a, b = _resolve_frame_index(int(a), n), _resolve_frame_index(int(b), n)
        except ValueError:
            raise CliError("--range must look like START:END (inclusive), e.g. --range 1000:1100")
        frames += list(range(a, b + 1, max(1, args.every)))
    if not frames:
        frames = [n]
    return sorted(set(frames))


def parse_next_star(spec):
    course, sep, bit = spec.upper().partition(":")
    if not sep or course not in COURSES or len(bit) != 1 or bit not in "1234567":
        raise argparse.ArgumentTypeError("expected COURSE:BIT (1-based), e.g. TTC:6")
    return {"course": course, "mask": 1 << (int(bit) - 1)}


def next_save_bits(before, after):
    return [
        {"course": course, "mask": 1 << bit}
        for course, mask in after.items()
        for bit in range(7)
        if mask & ~before.get(course, 0) & (1 << bit)
    ]


def handoff_signature(emu):
    st = emu.st
    return {"level": st.level, "area": st.area, "stars": st.stars, "rng": st.rng,
            "cameraSelectionFlags": st.camera_selection_flags, "ttc_speed": st.ttc_speed,
            "course_masks": emu.course_masks()}


def verify_handoff(candidate, reference, candidate_at, reference_at, rom=None, expected=None):
    """Replay the reference continuation on both Frame-0 prefixes to its next pickup."""
    cand_rom, cand_pads, _ = load_power_on_movie(candidate, rom)
    ref_rom, ref_pads, _ = load_power_on_movie(reference, rom)
    if cand_rom != ref_rom:
        raise CliError("handoff requires movies on the same ROM")
    if not (0 <= candidate_at <= len(cand_pads) and 0 <= reference_at < len(ref_pads)):
        raise CliError("handoff checkpoints must be in the movies, with a continuation in the reference")
    cand, ref = Emu(cand_rom), Emu(ref_rom)
    cand.run_to(cand_pads, candidate_at)
    ref.run_to(ref_pads, reference_at)
    cs, rs = handoff_signature(cand), handoff_signature(ref)
    differences = {key: [cs[key], rs[key]] for key in cs if cs[key] != rs[key]}
    first_camera_yaw_diff = None
    candidate_pickup = reference_pickup = None
    for offset in range(len(ref_pads) - reference_at + 1):
        if first_camera_yaw_diff is None and cand.st.lakitu_yaw != ref.st.lakitu_yaw:
            first_camera_yaw_diff = {"offset": offset, "candidate": cand.st.lakitu_yaw,
                                     "reference": ref.st.lakitu_yaw}
        if offset:
            if candidate_pickup is None and cand.st.stars > cs["stars"]:
                candidate_pickup = {"frame": cand.frame, "bits": next_save_bits(cs["course_masks"], cand.course_masks())}
            if ref.st.stars > rs["stars"]:
                reference_pickup = {"frame": ref.frame, "bits": next_save_bits(rs["course_masks"], ref.course_masks())}
                break
        if reference_at + offset < len(ref_pads):
            pad = ref_pads[reference_at + offset]
            ref.step(pad)
            cand.step(pad)
    ref_bits = reference_pickup["bits"] if reference_pickup else []
    if expected is None and len(ref_bits) == 1:
        expected = ref_bits[0]
    passed = (not differences and expected is not None and ref_bits == [expected]
              and candidate_pickup is not None and candidate_pickup["bits"] == [expected])
    return {"pass": passed, "candidate_frame": candidate_at, "reference_frame": reference_at,
            "candidate_signature": cs, "reference_signature": rs, "differences": differences,
            "expected_next_star": expected, "candidate_pickup": candidate_pickup,
            "reference_pickup": reference_pickup, "first_camera_yaw_diff": first_camera_yaw_diff}


def handoff_lines(result):
    verdict = "PASS" if result["pass"] else "FAIL"
    return [f"HANDOFF {verdict} expected={result['expected_next_star']} "
            f"candidate={result['candidate_pickup']} reference={result['reference_pickup']}",
            f"        signature differences={result['differences']} "
            f"first camera yaw difference={result['first_camera_yaw_diff']}"]


def cmd_handoff(args):
    result = verify_handoff(args.candidate, args.reference, args.at, args.ref_at,
                            args.rom, args.expect_next_star)
    emit(args, result, handoff_lines(result))
    return int(not result["pass"])


def cmd_inspect(args):
    hdr, pads = read_m64(args.m64)
    rom, _, problems = detect_rom(hdr, len(pads), args.rom)
    frames = parse_frames(args, len(pads))
    emu = Emu(rom)
    rows = []
    lines = [f"FILE {args.m64} rom={rom.upper()} inputs={len(pads)}"]
    bhv = int(args.bhv, 16) if args.bhv else None
    pending = []
    baseline_masks = None
    baseline_stars = None

    want_tax = bool(getattr(args, "cutscene_tax", False)) or (args.range is not None and args.every == 1 and len(frames) > 1)
    tax = _new_cutscene_tax() if want_tax else None
    tax_lo, tax_hi = (frames[0], frames[-1]) if (want_tax and frames) else (None, None)

    def advance(frame):
        while pending and emu.frame < frame:
            emu.step(pads[emu.frame])
            if tax is not None and tax_lo <= emu.frame <= tax_hi:
                _record_cutscene_tax(tax, emu.frame, emu.st.action, getattr(emu.st, "time_stop", 0))
            if emu.st.stars <= baseline_stars:
                continue
            bits = next_save_bits(baseline_masks, emu.course_masks())
            if len(bits) == 1:
                for row in pending:
                    row["expected_next_star"] = {
                        **bits[0],
                        "frame": emu.frame,
                        "level": emu.st.level,
                        "area": emu.st.area,
                    }
            pending.clear()

    for f in frames:
        advance(f)
        while emu.frame < f:
            emu.step(pads[emu.frame])
            if tax is not None and tax_lo <= emu.frame <= tax_hi:
                _record_cutscene_tax(tax, emu.frame, emu.st.action, getattr(emu.st, "time_stop", 0))
        if tax is not None and f == 0 and tax_lo == 0 and tax["total"] == 0:
            _record_cutscene_tax(tax, 0, emu.st.action, emu.st.time_stop)
        s = emu.state()
        expected = args.expect_next_star
        s["expected_next_star"] = None
        if expected is not None:
            s["expected_next_star"] = {**expected, "already_saved": bool(
                emu.course_masks()[expected["course"]] & expected["mask"])}
        else:
            if not pending:
                baseline_masks, baseline_stars = emu.course_masks(), emu.st.stars
            pending.append(s)
        s["next_input"] = list(pads[f]) if f < len(pads) else None
        if args.objects:
            s["objects"] = emu.objects(near=emu.st.pos if args.radius else None, radius=args.radius, bhv=bhv)
        rows.append(s)
    advance(len(pads))
    for s in rows:
        f = s["frame"]
        lv_name = s.get("level_name") or f"L{s['level']}"
        lv_tag = f"L{s['level']}A{s['area']}({lv_name})"
        lines.append(f"f={f:>7} {lv_tag:<15} {s['action']} {s['action_name']:<22} pos={s['pos']} fv={s['fvel']} "
                     f"yaw={s['yaw']} c={s['coins']} st={s['stars']} rng={s['rng']} gt={s['gt']} "
                     f"cameraSelectionFlags={s['cameraSelectionFlags']:#x} camera_yaw={s['camera_yaw']} "
                     f"ttc_speed={s['ttc_speed']} time_stop={s['time_stop']:#x} "
                     f"dw_op={s['delayed_warp_op']} dw_timer={s['delayed_warp_timer']} hp={s['health']:#x} trial_busy={int(s['trial_busy'])} "
                     f"mario_time_stop={int(s['mario_time_stop'])} next_in={s['next_input']}")
        if s["expected_next_star"] is not None:
            lines.append(f"    expected_next_star={s['expected_next_star']}")
        if args.objects:
            for o in s["objects"]:
                value = f" coin_value={o['coin_value']}" if o["coin_value"] is not None else ""
                distance = f" d={o['dist']}" if o["dist"] is not None else ""
                lines.append(f"     obj[{o['slot']:>3}] bhv={o['bhv']} it={o['interact']:<10} act={o['action']:<3} "
                             f"bp={o['beh_params']} pos={o['pos']} move_yaw={o['move_yaw']} "
                             f"forward_vel={o['forward_vel']}{value}{distance} "
                             f"parentObj={o['parent_obj']} parent_slot={o['parent_slot']} "
                             f"parent_bhv={o['parent_bhv']} oTimer={o['timer']} oVelY={o['vel_y']} "
                             f"oIntangibleTimer={o['intangible_timer']}")
    payload = {"file": args.m64, "rom": rom, "header_problems": problems, "frames": rows}
    if tax is not None and tax["total"] > 0:
        payload["cutscene_tax"] = tax
        lines.append(f"TAX    {format_cutscene_tax(tax)}")
    emit(args, payload, lines)
    return 0


def _collect_phases(path, forced_rom=None, from_frame=0, to_frame=None):
    """Single-pass per-visit phase splitter: exit / hub / sel / gp + selector pads."""
    hdr, pads = read_m64(path)
    rom, _, problems = detect_rom(hdr, len(pads), forced_rom)
    hi = len(pads) if to_frame is None else min(to_frame, len(pads))
    lo = max(0, int(from_frame or 0))
    if lo > hi:
        raise CliError(f"--from {lo} > --to {hi} (movie has {len(pads)} inputs)")

    emu = Emu(rom)
    # Track transitions across 0..hi so the first visit inside [lo, hi] gets accurate exit/hub/sel!
    prev_level = emu.st.level
    prev_stars = emu.st.stars
    prev_masks = emu.course_masks()

    last_star_frame = None
    last_star_exited = False
    hub_enter_frame = None
    pending_exit = None
    pending_hub = None
    sel_start = None
    pending_sel = None
    spawn_frame = None
    load_frame = None
    load_rng = None
    spawn_rng = None

    visits = []
    selectors = []

    for f in range(hi):
        emu.step(pads[f])
        st = emu.st
        lv = st.level
        act = st.action
        cur_f = emu.frame

        # Detect course -> hub exit completion.
        if lv in HUB_LEVELS and prev_level not in HUB_LEVELS:
            if last_star_frame is not None and not last_star_exited:
                pending_exit = cur_f - last_star_frame
                last_star_exited = True
            hub_enter_frame = cur_f
            sel_start = None

        # Detect hub -> course load (start of act-select / level load in ACT_DISAPPEARED).
        if lv not in HUB_LEVELS and prev_level in HUB_LEVELS:
            if hub_enter_frame is not None:
                pending_hub = cur_f - hub_enter_frame
                hub_enter_frame = None
            load_frame = cur_f
            load_rng = st.rng
            if act == 0x1300:
                sel_start = (cur_f, lv, st.rng)
                pending_sel = None
                spawn_frame = None
            else:
                pending_sel = 0
                spawn_frame = cur_f
                spawn_rng = st.rng

        # Detect act-select -> course spawn (leaving ACT_DISAPPEARED).
        if sel_start is not None and (act != 0x1300 or lv != sel_start[1]):
            s_load, s_lv, s_rng = sel_start
            s_len = cur_f - s_load
            is_main = s_lv in MAIN_COURSE_LEVELS
            sel_rec = {
                "level": s_lv,
                "level_name": LEVEL_NAMES.get(s_lv, f"L{s_lv}"),
                "load_frame": s_load,
                "spawn_frame": cur_f,
                "len": s_len,
                "is_main_course": is_main,
                "pad": (s_len - 44) if is_main else 0,
                "load_rng": f"{s_rng:#06x}",
                "spawn_rng": f"{st.rng:#06x}",
            }
            if cur_f >= lo:
                selectors.append(sel_rec)
            pending_sel = s_len
            spawn_frame = cur_f
            spawn_rng = st.rng
            sel_start = None

        # Detect star pickup (or Grand Star).
        stars = st.stars
        if stars != prev_stars:
            masks = emu.course_masks()
            bits = next_save_bits(prev_masks, masks)
            course = bits[0]["course"] if bits else LEVEL_NAMES.get(lv, f"L{lv}")
            mask = bits[0]["mask"] if bits else 0
            if spawn_frame is not None and not (last_star_frame is not None and not last_star_exited):
                gp = cur_f - spawn_frame
                visit_exit, visit_hub, visit_sel = pending_exit, pending_hub, pending_sel
                visit_load, visit_spawn = load_frame, spawn_frame
                visit_load_rng, visit_spawn_rng = load_rng, spawn_rng
            else:
                # Non-exiting follow-up star in the same course (e.g. 100c -> S5).
                gp = (cur_f - last_star_frame) if last_star_frame is not None else None
                visit_exit = visit_hub = visit_sel = None
                visit_load, visit_spawn = None, last_star_frame
                visit_load_rng = visit_spawn_rng = None
            is_main = lv in MAIN_COURSE_LEVELS
            sel_pad = (visit_sel - 44) if (visit_sel is not None and is_main) else 0
            if cur_f >= lo:
                visits.append({
                    "star_num": stars,
                    "course": course,
                    "mask": f"{mask:#04x}",
                    "level": lv,
                    "level_name": LEVEL_NAMES.get(lv, f"L{lv}"),
                    "area": st.area,
                    "star_frame": cur_f,
                    "exit": visit_exit,
                    "hub": visit_hub,
                    "sel": visit_sel,
                    "sel_pad": sel_pad,
                    "is_main_course": is_main,
                    "gp": gp,
                    "load_frame": visit_load,
                    "spawn_frame": visit_spawn,
                    "load_rng": f"{visit_load_rng:#06x}" if visit_load_rng is not None else None,
                    "spawn_rng": f"{visit_spawn_rng:#06x}" if visit_spawn_rng is not None else None,
                })
            last_star_frame = cur_f
            last_star_exited = False
            pending_exit = pending_hub = pending_sel = None
            prev_masks = masks
            prev_stars = stars

        prev_level = lv

    return {
        "file": path,
        "rom": rom,
        "header_problems": problems,
        "inputs": len(pads),
        "from_frame": lo,
        "to_frame": hi,
        "visits": visits,
        "selectors": selectors,
        "selector_pads": [s for s in selectors if s["is_main_course"] and s["len"] != 44],
    }


def cmd_phases(args):
    data = _collect_phases(args.m64, args.rom, args.from_frame, args.to_frame)
    guide_data = None
    guide_by_key = {}
    if args.guide:
        guide_data = _collect_phases(args.guide, args.guide_rom, 0, None)
        for v in guide_data["visits"]:
            guide_by_key.setdefault((v["course"], v["mask"]), v)

    lines = [
        f"PHASES {args.m64} ({data['rom'].upper()}, frames {data['from_frame']}..{data['to_frame']} / {data['inputs']})"
        + (f" vs GUIDE {args.guide} ({guide_data['rom'].upper()})" if guide_data else ""),
    ]
    if guide_data:
        lines.append(f"{'#':>3} {'star':<10} {'frame':>7} {'exit':>5} {'hub':>5} {'sel':>8} {'gp':>6} | {'g_sel':>5} {'g_gp':>6} {'d_gp':>6}")
        lines.append("-" * 76)
    else:
        lines.append(f"{'#':>3} {'star':<10} {'frame':>7} {'exit':>5} {'hub':>5} {'sel':>8} {'gp':>6}  spawn_rng")
        lines.append("-" * 64)

    tot_exit = tot_hub = tot_sel = tot_pad = tot_gp = tot_g_gp = 0
    for v in data["visits"]:
        if v["exit"] is not None:
            tot_exit += v["exit"]
        if v["hub"] is not None:
            tot_hub += v["hub"]
        if v["sel"] is not None:
            tot_sel += v["sel"]
        if v["sel_pad"]:
            tot_pad += v["sel_pad"]
        if v["gp"] is not None:
            tot_gp += v["gp"]
        ex_s = str(v["exit"]) if v["exit"] is not None else "-"
        hb_s = str(v["hub"]) if v["hub"] is not None else "-"
        if v["sel"] is None:
            sl_s = "-"
        elif v["is_main_course"] and v["sel"] != 44:
            sl_s = f"{v['sel']}*({v['sel_pad']:+d})"
        else:
            sl_s = str(v["sel"])
        gp_s = str(v["gp"]) if v["gp"] is not None else "-"
        tag = f"{v['course']}:{v['mask']}"
        if guide_data:
            gv = guide_by_key.get((v["course"], v["mask"]))
            if gv is not None:
                v["guide_sel"] = gv["sel"]
                v["guide_gp"] = gv["gp"]
                d_gp = (v["gp"] - gv["gp"]) if (v["gp"] is not None and gv["gp"] is not None) else None
                v["delta_gp"] = d_gp
                if gv["gp"] is not None:
                    tot_g_gp += gv["gp"]
                g_sl = str(gv["sel"]) if gv["sel"] is not None else "-"
                g_gp = str(gv["gp"]) if gv["gp"] is not None else "-"
                d_s = f"{d_gp:+d}" if d_gp is not None else "-"
            else:
                g_sl = g_gp = d_s = "-"
            lines.append(f"{v['star_num']:>3} {tag:<10} {v['star_frame']:>7} {ex_s:>5} {hb_s:>5} {sl_s:>8} {gp_s:>6} | {g_sl:>5} {g_gp:>6} {d_s:>6}")
        else:
            rng_s = v["spawn_rng"] or "-"
            lines.append(f"{v['star_num']:>3} {tag:<10} {v['star_frame']:>7} {ex_s:>5} {hb_s:>5} {sl_s:>8} {gp_s:>6}  {rng_s}")

    data["totals"] = {
        "visits": len(data["visits"]),
        "exit": tot_exit,
        "hub": tot_hub,
        "sel": tot_sel,
        "sel_pad": tot_pad,
        "gp": tot_gp,
        "guide_gp": tot_g_gp if guide_data else None,
        "delta_gp": (tot_gp - tot_g_gp) if guide_data else None,
    }
    tot_line = f"TOTALS visits={len(data['visits'])} exit={tot_exit}f hub={tot_hub}f sel={tot_sel}f (pad={tot_pad:+d}f) gp={tot_gp}f"
    if guide_data:
        tot_line += f" | guide_gp={tot_g_gp}f (d_gp={tot_gp - tot_g_gp:+d}f)"
    lines.append(tot_line)

    pads_list = data["selector_pads"]
    if pads_list:
        lines.append(f"SELECTOR PADS (sel != 44 on main courses): {len(pads_list)} found, net {sum(s['pad'] for s in pads_list):+d}f")
        for s in pads_list:
            lines.append(
                f"   L{s['level']:<2}({s['level_name']:<3}) load=f{s['load_frame']} spawn=f{s['spawn_frame']} "
                f"sel={s['len']}f ({s['pad']:+d}f pad) rng={s['load_rng']}->{s['spawn_rng']}"
            )
    else:
        lines.append("SELECTOR PADS: none (every main-course selector in range is exactly 44f)")

    emit(args, data, lines)
    return 0


def cmd_rng_budget(args):
    if not math.isfinite(args.calls_per_frame) or args.calls_per_frame <= 0:
        raise CliError("--calls-per-frame must be finite and positive")

    def checkpoint(path, frame, forced_rom):
        rom, pads, problems = load_power_on_movie(path, forced_rom)
        if not 0 <= frame <= len(pads):
            raise CliError(f"{path} frame {frame} is outside [0, {len(pads)}]")
        emu = Emu(rom)
        emu.run_to(pads, frame)
        st = emu.st
        return {"file": path, "rom": rom, "header_problems": problems, "frame": frame,
                "seed": f"{st.rng:#06x}", "gt": st.gt, "level": st.level, "area": st.area,
                "stars": st.stars}

    reference_frame = args.at if args.ref_at is None else args.ref_at
    candidate = checkpoint(args.candidate, args.at, args.rom_cand or args.rom)
    reference = checkpoint(args.reference, reference_frame, args.rom_ref or args.rom)
    calls = forward_rng_calls(int(candidate["seed"], 16), int(reference["seed"], 16))
    # An exact rational quotient avoids overflow and rounding at frame boundaries.
    rate_num, rate_den = args.calls_per_frame.as_integer_ratio()
    frames = None if calls is None else (calls * rate_den + rate_num - 1) // rate_num
    matching_checkpoint = all(candidate[k] == reference[k] for k in ("level", "area", "stars"))
    gap = reference_frame - args.at if args.ref_at is not None and matching_checkpoint else None
    margin = gap - frames if gap is not None and frames is not None else None
    report = {"candidate": candidate, "reference": reference, "forward_calls": calls,
              "calls_per_frame": args.calls_per_frame, "estimated_dial_frames": frames,
              "gt_delta": reference["gt"] - candidate["gt"], "matching_level_area_stars": matching_checkpoint,
              "checkpoint_frame_gap": gap, "estimated_dial_margin_frames": margin}
    lines = [
        f"{label} {row['file']} {row['rom'].upper()} f={row['frame']} "
        f"L{row['level']}A{row['area']} stars={row['stars']} rng={row['seed']} gt={row['gt']}"
        for label, row in (("CAND", candidate), ("REF ", reference))
    ]
    for row in (candidate, reference):
        lines.extend(f"WARN {row['file']} {problem}" for problem in row["header_problems"])
    lines.append("RNG target unreachable by forward calls" if calls is None else
                 f"RNG {calls} forward calls, estimated {frames} dial frames at {args.calls_per_frame:g} calls/frame")
    lines.append(f"Reference minus candidate global timer {report['gt_delta']:+d}")
    if not matching_checkpoint:
        lines.append("Checkpoint level, area or star count differs")
    if margin is not None:
        lines.append(f"Selected checkpoint gap {gap:+d}f, estimated margin after dialing {margin:+d}f")
    emit(args, report, lines)
    return 0


# ---------------------------------------------------------------------------------------------
# viewer-url
# ---------------------------------------------------------------------------------------------
# The viewer (vite :5173) proxies /oss/* to the file server on :8091, whose document root is this
# venturi directory (verified: GET :8091/runs/<file>.m64 -> 200). Files outside it get a symlink.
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
        with open(args.atlas) as f:
            atlas_doc = json.load(f)
    except json.JSONDecodeError as e:
        raise CliError(f"atlas JSON syntax error: {e}\nFIX: fix the JSON (trailing commas / missing quotes are the usual cause).")
    atlas_version = str(atlas_doc.get("version") or "").strip().lower() if isinstance(atlas_doc, dict) else ""
    hdr, pads = read_m64(args.ref_m64)
    rom, _, problems = detect_rom(hdr, len(pads), args.rom)
    first = 0 if args.from_frame is None else args.from_frame
    last = len(pads) if args.to_frame is None else args.to_frame
    if not 0 <= first <= last <= len(pads):
        raise CliError(f"invalid audit window {first}..={last} for a {len(pads)}-input movie")
    if not os.path.exists(ATLAS_AUDIT):
        raise CliError(f"{ATLAS_AUDIT} missing. Run `venturi_cli.py doctor --fix`.")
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
    if args.from_frame is not None:
        cmd += ["--from", str(args.from_frame)]
    if args.to_frame is not None:
        cmd += ["--to", str(args.to_frame)]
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
        "lenses": (r"\((\d+) Lenses\)", int),
        "dead_lenses": (r"CRITICAL LENS TELEMETRY \([^|]+\|\s*(\d+)\s*\[DEAD\]", int),
        "flicker_lenses": (r"CRITICAL LENS TELEMETRY \([^|]+\|[^|]+\|\s*(\d+)\s*\[FLICKER\]", int),
        "dead_rng_lenses": (r"RNG LENS TELEMETRY \([^|]+\|\s*(\d+)\s*\[DEAD\]", int),
        "flicker_rng_lenses": (r"RNG LENS TELEMETRY \([^|]+\|[^|]+\|\s*(\d+)\s*\[FLICKER\]", int),
    }
    for key, (pat, conv) in pats.items():
        m = re.search(pat, out)
        if m:
            metrics[key] = conv(m.group(1).replace(",", "")) if conv is not str else m.group(1)
    ok = proc.returncode == 0
    gates = {}
    if atlas_version in ("jp", "us"):
        gates["rom_match"] = (atlas_version == rom)
    eff_max_root = 0 if args.max_root_frames is None else args.max_root_frames
    eff_max_loop = 1.0 if args.max_loop_pct is None else args.max_loop_pct
    if "root_fallthrough_frames" in metrics and eff_max_root >= 0:
        gates["max_root_frames"] = metrics["root_fallthrough_frames"] <= eff_max_root
    elif args.max_root_frames is not None and eff_max_root >= 0:
        gates["max_root_frames"] = False
    if "controllable_loop_pct" in metrics and eff_max_loop < 100.0:
        gates["max_loop_pct"] = metrics["controllable_loop_pct"] <= eff_max_loop
    elif args.max_loop_pct is not None and eff_max_loop < 100.0:
        gates["max_loop_pct"] = False
    ok = ok and all(gates.values())
    result = {"atlas": args.atlas, "atlas_version": atlas_version or None, "ref_m64": args.ref_m64, "rom": rom, "command": " ".join(cmd),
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
        if gates.get("rom_match") is False:
            print(f"ERROR  atlas version='{atlas_version}' != ref ROM '{rom}' (use a ROM-matched atlas, e.g. engine/atlases/star120_{rom}.json)")
        if metrics.get("dead_rng_lenses", 0) > 0 or metrics.get("flicker_rng_lenses", 0) > 0 or metrics.get("dead_lenses", 0) > 0:
            print(
                f"WARN   lens telemetry: dead={metrics.get('dead_lenses', 0)} "
                f"flicker={metrics.get('flicker_lenses', 0)} "
                f"(RngLens: dead={metrics.get('dead_rng_lenses', 0)}, flicker={metrics.get('flicker_rng_lenses', 0)}) — "
                "inspect [DEAD]/[FLICKER] lines above before searching!"
            )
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
    reference = args.handoff_reference
    if (reference is None) != (args.handoff_at is None) or (args.expect_next_star and not reference):
        raise CliError("export handoff requires --handoff-reference and --handoff-at")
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
        raise CliError(f"no cell matches ({how}). FIX: run `venturi_cli.py m64 export {run_dir} --list 20` to see what the run reached.")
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
    if reference is not None and (
        os.path.realpath(out) == os.path.realpath(reference)
        or (os.path.exists(out) and os.path.exists(reference) and os.path.samefile(out, reference))
    ):
        raise CliError("the export and handoff reference must be different files")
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
    if reference is not None:
        handoff = verify_handoff(out, reference, n_in, args.handoff_at, rom, args.expect_next_star)
        result["handoff"] = handoff
        lines.extend(handoff_lines(handoff))
        rc = rc or int(not handoff["pass"])
    lines.append(f"NEXT   python3 tools/venturi_cli.py m64 viewer-url {out}")
    emit(args, result, lines)
    return rc


# ---------------------------------------------------------------------------------------------
# argparse
# ---------------------------------------------------------------------------------------------
# ---------------------------------------------------------------------------------------------
# Idiot-proofing helpers: source freshness, preflight doctor, safe search launcher
# ---------------------------------------------------------------------------------------------
_BIN_CRATE_DEPS = {  # keep in sync with CRATES in engine/src/build_guard.rs
    "atlas_search": ["core", "search", "objectives", "scattershot", "spec", "engine"],
    "atlas_audit": ["core", "search", "objectives", "scattershot", "spec", "engine"],
    "venturi-p2p": ["core", "search", "objectives", "scattershot", "spec", "engine", "p2p"],
}


def _newest_source(crates):
    """Return (mtime, relpath) of the newest .rs / Cargo.toml in the given crates."""
    best_m, best_p = 0.0, None
    for c in crates:
        root = os.path.join(BASE_DIR, c)
        if not os.path.isdir(root):
            continue
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if d not in ("target", ".git", "__pycache__")]
            for fn in fns:
                if fn.endswith(".rs") or fn == "Cargo.toml":
                    fp = os.path.join(dp, fn)
                    m = os.path.getmtime(fp)
                    if m > best_m:
                        best_m, best_p = m, os.path.relpath(fp, BASE_DIR)
    return best_m, best_p


def check_binary_freshness(bin_name):
    """Return dict describing whether target/release/<bin_name> exists and is newer than its sources."""
    bp = os.path.join(BASE_DIR, "target", "release", bin_name)
    crates = _BIN_CRATE_DEPS.get(bin_name, ["engine"])
    src_m, src_p = _newest_source(crates)
    if not os.path.isfile(bp):
        return {"bin": bin_name, "path": bp, "exists": False, "stale": True,
                "newest_src": src_p, "delta_s": None}
    bm = os.path.getmtime(bp)
    stale = src_m > bm + 1.0
    return {"bin": bin_name, "path": bp, "exists": True, "stale": stale,
            "bin_mtime": bm, "newest_src": src_p, "delta_s": round(src_m - bm, 1) if stale else 0.0}


def rebuild_release_bins(bins):
    pkgs = []
    if any(b in ("atlas_search", "atlas_audit") for b in bins):
        pkgs += ["-p", "venturi"]
    if "venturi-p2p" in bins:
        pkgs += ["-p", "venturi-p2p"]
    cmd = ["cargo", "build", "--release", "-j", "4"] + pkgs
    for b in bins:
        cmd += ["--bin", b]
    sys.stderr.write(f"[venturi_cli] Rebuilding stale release binaries: {' '.join(cmd)}\n")
    rc = subprocess.call(cmd, cwd=BASE_DIR)
    if rc != 0:
        raise CliError(f"cargo build failed (exit {rc}) while rebuilding {bins}")


def _list_running_searches():
    """List live atlas_search / venturi-p2p processes (never using pgrep -f)."""
    out = []
    try:
        ps = subprocess.check_output(
            ["ps", "-eo", "pid=,etime=,pcpu=,rss=,args="], text=True
        )
    except Exception:
        return out
    for line in ps.splitlines():
        parts = line.strip().split(None, 4)
        if len(parts) < 5:
            continue
        pid, etime, pcpu, rss_kb, cmd = parts
        exe = cmd.split()[0] if cmd else ""
        if os.path.basename(exe) in ("atlas_search", "venturi-p2p"):
            out.append({
                "pid": int(pid), "etime": etime, "pcpu": pcpu,
                "rss_mb": round(int(rss_kb) / 1024.0, 1), "cmd": cmd[:180],
            })
    return out


GPU_SIDECAR_HOST = "127.0.0.1"
GPU_SIDECAR_PORT = 18099
GPU_SIDECAR_ADDR = f"{GPU_SIDECAR_HOST}:{GPU_SIDECAR_PORT}"
GPU_VENV_PY = os.path.join(os.path.dirname(BASE_DIR), "backbone", ".venv", "bin", "python")
GPU_SIDECAR_SCRIPT = os.path.join(BASE_DIR, "engine", "tools", "venturi_gpu_sidecar.py")


def _parse_host_port(addr, default_host=GPU_SIDECAR_HOST, default_port=GPU_SIDECAR_PORT):
    if not addr:
        return default_host, default_port
    if ":" in addr:
        h, p = addr.rsplit(":", 1)
        return h or default_host, int(p)
    return addr, default_port


def _gpu_sidecar_rpc(op, host=GPU_SIDECAR_HOST, port=GPU_SIDECAR_PORT, timeout=1.0):
    with socket.create_connection((host, port), timeout=timeout) as s:
        s.settimeout(timeout)
        s.sendall(struct.pack("<II", op, 0))
        hdr = b""
        while len(hdr) < 4:
            chunk = s.recv(4 - len(hdr))
            if not chunk:
                raise OSError("short reply header")
            hdr += chunk
        (n,) = struct.unpack("<I", hdr)
        buf = b""
        while len(buf) < n:
            chunk = s.recv(n - len(buf))
            if not chunk:
                raise OSError("short reply body")
            buf += chunk
        return json.loads(buf.decode("utf-8"))


def _gpu_sidecar_alive(host=GPU_SIDECAR_HOST, port=GPU_SIDECAR_PORT):
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


def _gpu_sidecar_status(host=GPU_SIDECAR_HOST, port=GPU_SIDECAR_PORT):
    out = {"addr": f"{host}:{port}", "up": False}
    try:
        info = _gpu_sidecar_rpc(1, host, port, timeout=1.0)
        stats = _gpu_sidecar_rpc(6, host, port, timeout=1.0)
        out["up"] = True
        out["info"] = info
        out["stats"] = stats
    except Exception:
        pass
    try:
        r = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,utilization.gpu,memory.used,memory.total",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2.0,
        )
        if r.returncode == 0 and r.stdout.strip():
            parts = [x.strip() for x in r.stdout.strip().splitlines()[0].split(",")]
            if len(parts) >= 4:
                out["nvidia"] = {
                    "name": parts[0],
                    "util_pct": int(parts[1]),
                    "mem_used_mib": int(parts[2]),
                    "mem_total_mib": int(parts[3]),
                }
    except Exception:
        pass
    return out


def _ensure_gpu_sidecar(addr=GPU_SIDECAR_ADDR, *, auto_start=True, wait_s=30.0):
    host, port = _parse_host_port(addr)
    if _gpu_sidecar_alive(host, port):
        return True, f"{host}:{port}", None
    if not auto_start:
        return False, f"{host}:{port}", "sidecar down (will auto-start on launch)"
    if not os.path.isfile(GPU_VENV_PY) or not os.path.isfile(GPU_SIDECAR_SCRIPT):
        return False, f"{host}:{port}", f"missing GPU venv ({GPU_VENV_PY}) or script ({GPU_SIDECAR_SCRIPT})"
    log_dir = os.path.join(BASE_DIR, "runs")
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, f".gpu_sidecar_{port}.log")
    lock_path = os.path.join(log_dir, f".gpu_sidecar_{port}.lock")
    import fcntl
    with open(lock_path, "w") as lockf:
        fcntl.flock(lockf.fileno(), fcntl.LOCK_EX)
        if _gpu_sidecar_alive(host, port):
            return True, f"{host}:{port}", None
        with open(log_path, "ab") as lf:
            proc = subprocess.Popen(
                [GPU_VENV_PY, GPU_SIDECAR_SCRIPT, "--host", host, "--port", str(port)],
                cwd=BASE_DIR,
                stdin=subprocess.DEVNULL,
                stdout=lf,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        deadline = time.time() + wait_s
        while time.time() < deadline:
            if _gpu_sidecar_alive(host, port):
                return True, f"{host}:{port}", f"auto-started pid={proc.pid} (log: {log_path})"
            if proc.poll() is not None:
                return False, f"{host}:{port}", f"sidecar exited rc={proc.returncode} (see {log_path})"
            time.sleep(0.25)
    return False, f"{host}:{port}", f"auto-start timed out after {wait_s}s (see {log_path})"


def _format_gpu_line(gs):
    nv = gs.get("nvidia")
    nv_s = f"{nv['name']} util={nv['util_pct']}% vram={nv['mem_used_mib']}/{nv['mem_total_mib']}MiB" if nv else "no nvidia-smi"
    if not gs.get("up"):
        return f"DOWN ({gs['addr']} | {nv_s})"
    st = gs.get("stats") or {}
    op8 = st.get("op8_rng_screen") or {}
    op9 = st.get("op9_mario_scattershot") or {}
    ms = float(op8.get("total_gpu_ms", 0.0)) + float(op9.get("total_gpu_ms", 0.0))
    return (f"UP ({gs['addr']} | {nv_s} | "
            f"op8={op8.get('calls', 0)} op9={op9.get('calls', 0)} gpu_ms={ms:.1f})")


GDRIVE_REMOTE_NAME = "gdrive"
GDRIVE_ARCHIVE_ROOT = f"{GDRIVE_REMOTE_NAME}:sm64_rclone"


def _rclone_bin():
    for cand in (shutil.which("rclone"), os.path.expanduser("~/.local/bin/rclone")):
        if cand and os.path.isfile(cand):
            return cand
    return None


def _gdrive_status(timeout=3.0):
    rc_bin = _rclone_bin()
    out = {"remote": GDRIVE_ARCHIVE_ROOT, "up": False}
    if not rc_bin:
        out["error"] = "rclone not installed"
        return out
    try:
        r = subprocess.run(
            [rc_bin, "about", f"{GDRIVE_REMOTE_NAME}:", "--json"],
            capture_output=True, text=True, timeout=timeout,
        )
        if r.returncode == 0 and r.stdout.strip():
            d = json.loads(r.stdout)
            tib = 1024 ** 4
            gib = 1024 ** 3
            out["up"] = True
            out["total_bytes"] = d.get("total")
            out["used_bytes"] = d.get("used")
            out["free_bytes"] = d.get("free")
            if d.get("total"):
                out["total_tib"] = round(d["total"] / tib, 2)
            if d.get("used") is not None:
                out["used_gib"] = round(d["used"] / gib, 2)
            if d.get("free") is not None:
                out["free_tib"] = round(d["free"] / tib, 3)
        else:
            out["error"] = (r.stderr or r.stdout or f"rc={r.returncode}").strip().splitlines()[-1][:160]
    except Exception as e:
        out["error"] = str(e)[:160]
    return out


def _format_gdrive_line(gd):
    if not gd.get("up"):
        return f"DOWN ({gd.get('error', 'not configured')})"
    return f"UP ({gd['remote']} | {gd.get('free_tib', '?')} TiB free / {gd.get('total_tib', '?')} TiB total)"


def _best_tar_compressor():
    if shutil.which("zstd"):
        return ("zstd -T0 -3", ".tar.zst")
    if shutil.which("pigz"):
        return ("pigz -3", ".tar.gz")
    return ("gzip -3", ".tar.gz")


def _archive_push_sync(local_path, *, subdir="runs", tag=None, delete_local=False):
    rc_bin = _rclone_bin()
    if not rc_bin:
        raise CliError("rclone not installed")
    src = os.path.abspath(local_path)
    if not os.path.exists(src):
        raise CliError(f"archive push: path not found: {local_path}")
    stamp = time.strftime("%Y%m%d_%H%M%S", time.gmtime())
    base_name = re.sub(r"[^A-Za-z0-9._-]+", "_", tag or os.path.basename(src.rstrip("/")))
    if os.path.isfile(src):
        remote_name = f"{base_name}" if tag else f"{stamp}_{base_name}"
        remote_dest = f"{GDRIVE_ARCHIVE_ROOT}/{subdir}/{remote_name}"
        local_sz = os.path.getsize(src)
        r = subprocess.run([rc_bin, "copyto", src, remote_dest], capture_output=True, text=True)
        if r.returncode != 0:
            raise CliError(f"rclone copyto failed: {r.stderr.strip()}")
    else:
        comp_cmd, ext = _best_tar_compressor()
        remote_name = f"{base_name}{ext}" if tag else f"{stamp}_{base_name}{ext}"
        remote_dest = f"{GDRIVE_ARCHIVE_ROOT}/{subdir}/{remote_name}"
        tmp_tar = f"/tmp/.venturi_arc_{os.getpid()}_{int(time.time() * 1000)}{ext}"
        try:
            t = subprocess.run(
                ["tar", "-I", comp_cmd, "-cf", tmp_tar, "-C", os.path.dirname(src), os.path.basename(src)],
                capture_output=True, text=True,
            )
            if t.returncode != 0:
                raise CliError(f"tar pack failed: {t.stderr.strip()}")
            local_sz = os.path.getsize(tmp_tar)
            r = subprocess.run([rc_bin, "copyto", tmp_tar, remote_dest], capture_output=True, text=True)
            if r.returncode != 0:
                raise CliError(f"rclone copyto failed: {r.stderr.strip()}")
        finally:
            if os.path.exists(tmp_tar):
                os.remove(tmp_tar)
    chk = subprocess.run([rc_bin, "lsf", "--format", "s", remote_dest], capture_output=True, text=True)
    rem_sz = int(chk.stdout.strip().splitlines()[0]) if (chk.returncode == 0 and chk.stdout.strip()) else -1
    if rem_sz != local_sz:
        raise CliError(f"remote size mismatch for {remote_dest}: local={local_sz} remote={rem_sz}; local NOT deleted")
    if delete_local:
        _remove_local_quiet(src)
    return {"ok": True, "local": src, "remote": remote_dest, "bytes": local_sz, "deleted_local": bool(delete_local)}


def _remove_local_quiet(path):
    """v107: delete an already-uploaded local path without crashing when it (or part of
    it) is already gone. `offload-old` crashed with FileNotFoundError at `os.remove(src)`
    on nested `run/` dirs inside an already-offloaded parent and on dangling symlinks.
    A symlink is unlinked (never followed into its target). Returns True if anything
    was removed."""
    if not os.path.lexists(path):
        return False
    if os.path.islink(path) or not os.path.isdir(path):
        try:
            os.remove(path)
        except FileNotFoundError:
            return False
        return True

    def _onexc(func, p, exc):
        if not isinstance(exc, FileNotFoundError):
            raise exc

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=_onexc)
    else:
        shutil.rmtree(path, onerror=lambda f, p, ei: _onexc(f, p, ei[1]))
    return True


def _tree_bytes_quiet(path):
    """Total size of regular files under `path` (lstat: dangling symlinks / files vanishing
    mid-walk count 0 instead of raising)."""
    total = 0
    for r2, _, fs2 in os.walk(path):
        for f2 in fs2:
            try:
                total += os.lstat(os.path.join(r2, f2)).st_size
            except OSError:
                pass
    return total


def _offload_old_candidates(runs_root, *, cutoff, min_bytes, live_pids):
    """`archive offload-old` candidate `run/` dirs (outermost first, never a symlink, never
    nested inside another candidate, never a live search's run dir)."""
    picked = []
    for root_d, dirs, _files in os.walk(runs_root):
        if os.path.basename(root_d) != "run":
            continue
        if os.path.islink(root_d) or not os.path.isdir(root_d):
            dirs[:] = []
            continue
        if any(root_d.startswith(p + os.sep) for p in picked):
            dirs[:] = []
            continue
        parent = os.path.dirname(root_d)
        pid_file = os.path.join(parent, "search.pid")
        if os.path.isfile(pid_file):
            try:
                if int(Path(pid_file).read_text().strip()) in live_pids:
                    dirs[:] = []
                    continue
            except Exception:
                pass
        try:
            mtime = os.path.getmtime(root_d)
        except OSError:
            continue
        if mtime > cutoff:
            continue
        if _tree_bytes_quiet(root_d) < min_bytes:
            continue
        picked.append(root_d)
        dirs[:] = []
    return picked


def _archive_pull_sync(remote_ref, dest_dir):
    rc_bin = _rclone_bin()
    if not rc_bin:
        raise CliError("rclone not installed")
    if remote_ref.startswith(f"{GDRIVE_REMOTE_NAME}:"):
        rem = remote_ref
        if not rem.startswith(GDRIVE_ARCHIVE_ROOT) and rem.startswith((f"{GDRIVE_REMOTE_NAME}:runs/", f"{GDRIVE_REMOTE_NAME}:replays/", f"{GDRIVE_REMOTE_NAME}:hashmaps/")):
            sub_tail = rem.split(":", 1)[1]
            if sub_tail.startswith("runs/"):
                sub_tail = "replays/" + sub_tail
            rem = f"{GDRIVE_ARCHIVE_ROOT}/{sub_tail}"
    else:
        rem = f"{GDRIVE_ARCHIVE_ROOT}/{remote_ref.lstrip('/')}"
    os.makedirs(dest_dir, exist_ok=True)
    fname = os.path.basename(rem)
    tmp_dl = os.path.join(dest_dir, f".dl_{os.getpid()}_{fname}")
    try:
        r = subprocess.run([rc_bin, "copyto", rem, tmp_dl], capture_output=True, text=True)
        if r.returncode != 0:
            raise CliError(f"rclone pull failed for {rem}: {r.stderr.strip()}")
        if fname.endswith(".tar.zst"):
            t = subprocess.run(["tar", "-I", "zstd -d", "-xf", tmp_dl, "-C", dest_dir], capture_output=True, text=True)
            if t.returncode != 0:
                raise CliError(f"tar extract failed: {t.stderr.strip()}")
            os.remove(tmp_dl)
        elif fname.endswith((".tar.gz", ".tgz")):
            t = subprocess.run(["tar", "-xzf", tmp_dl, "-C", dest_dir], capture_output=True, text=True)
            if t.returncode != 0:
                raise CliError(f"tar extract failed: {t.stderr.strip()}")
            os.remove(tmp_dl)
        else:
            final = os.path.join(dest_dir, fname)
            os.replace(tmp_dl, final)
            return {"ok": True, "remote": rem, "dest": final}
    finally:
        if os.path.exists(tmp_dl):
            os.remove(tmp_dl)
    return {"ok": True, "remote": rem, "dest": dest_dir}


def _spawn_bg_archive(subcmd_args):
    if not _rclone_bin():
        return False
    try:
        log_dir = os.path.join(BASE_DIR, "runs")
        os.makedirs(log_dir, exist_ok=True)
        log_path = os.path.join(log_dir, ".archive_bg.log")
        with open(log_path, "ab") as lf:
            subprocess.Popen(
                [sys.executable, os.path.abspath(__file__), "archive"] + list(subcmd_args),
                cwd=BASE_DIR,
                stdin=subprocess.DEVNULL,
                stdout=lf,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        return True
    except OSError as e:
        # Read-only sandboxes (bwrap) may not allow creating runs/.archive_bg.log or spawning bg archive.
        print(f"NOTE: background archive skipped ({e})", file=sys.stderr)
        return False


AI_BINDS_DIR = os.path.dirname(BASE_DIR)          # .../sm64-AI-binds (its own git repo)


def agents_md_drift():
    """Problems with the two AGENTS.md copies (sm64-combined/ and sm64-AI-binds/, separate git
    repos): they must be byte-identical and each dir's CLAUDE.md must be a symlink to AGENTS.md."""
    problems = []
    # A linked worktree can be anywhere. Git reports the main checkout's
    # .git directory relative to the command's cwd or as an absolute path.
    binds = Path(AI_BINDS_DIR)
    try:
        common = subprocess.check_output(
            ["git", "rev-parse", "--git-common-dir"], cwd=binds, text=True,
            stderr=subprocess.DEVNULL,
        ).strip()
    except (OSError, subprocess.CalledProcessError):
        # Source snapshots without Git still have the two local docs to check.
        pass
    else:
        binds = (binds / common).resolve().parent
    combined = binds.parent
    a = combined / "AGENTS.md"
    b = binds / "AGENTS.md"
    if not os.path.isfile(a) or not os.path.isfile(b):
        return [f"AGENTS.md missing: {a if not os.path.isfile(a) else b}"]
    with open(a, "rb") as fa, open(b, "rb") as fb:
        if fa.read() != fb.read():
            problems.append(f"AGENTS.md DRIFT: {b} differs from {a}. Edit {a} only, then `cp {a} {b}`.")
    for d in (combined, binds):
        c = os.path.join(d, "CLAUDE.md")
        if not (os.path.islink(c) and os.readlink(c) == "AGENTS.md"):
            problems.append(f"{c} must be a symlink to AGENTS.md (`ln -sf AGENTS.md {c}`).")
    return problems


def cmd_doctor(args):
    bins = [check_binary_freshness(b) for b in ("atlas_search", "atlas_audit", "venturi-p2p")]
    stale_bins = [b["bin"] for b in bins if b["stale"]]
    if args.fix and stale_bins:
        rebuild_release_bins(stale_bins)
        bins = [check_binary_freshness(b) for b in ("atlas_search", "atlas_audit", "venturi-p2p")]
        stale_bins = [b["bin"] for b in bins if b["stale"]]

    du = shutil.disk_usage(BASE_DIR)
    free_gb = round(du.free / (1024 ** 3), 1)
    used_pct = round(100.0 * du.used / du.total, 1)
    procs = _list_running_searches()
    if args.fix and not _gpu_sidecar_alive():
        _ensure_gpu_sidecar(auto_start=True)
    gpu_status = _gpu_sidecar_status()
    gpu_up = gpu_status["up"]
    gdrive_status = _gdrive_status()
    roms = {k: os.path.isfile(v) for k, v in ROM_FILE.items()}
    wasms = {k: os.path.isfile(v) for k, v in WASM.items()}

    issues = []
    warnings = []
    for b in bins:
        if not b["exists"]:
            issues.append(f"MISSING binary target/release/{b['bin']} (run `venturi_cli.py doctor --fix`)")
        elif b["stale"]:
            issues.append(
                f"STALE binary target/release/{b['bin']} (source {b['newest_src']} is {b['delta_s']}s newer! "
                f"Run `venturi_cli.py doctor --fix` BEFORE searching)"
            )
    if free_gb < 10.0:
        issues.append(f"DISK CRITICAL: only {free_gb} GB free ({used_pct}% used). Delete old runs/*/run dirs first.")
    elif free_gb < 30.0:
        warnings.append(f"Disk tight: {free_gb} GB free ({used_pct}% used).")
    if not roms.get("jp"):
        issues.append(f"Missing JP ROM at {ROM_FILE['jp']}")
    if not wasms.get("jp"):
        issues.append(f"Missing JP WASM at {WASM['jp']}")
    if procs:
        warnings.append(f"{len(procs)} search/p2p process(es) currently running (avoid piling up competing runs).")
    agents = agents_md_drift()
    issues += agents
    leaked = [k for k in os.environ
              if k.startswith(("OSS_", "OBRRT_")) and k not in CHILD_ENV_ALLOW]
    if leaked:
        warnings.append(f"shell exports search env var(s) {', '.join(sorted(leaked))}: `run` strips them; "
                        "search parameters are flags (`unset` them).")
    if not gpu_up:
        warnings.append(
            "GPU sidecar 127.0.0.1:18099 is down "
            "(start if needed: /workspaces/sm64-combined/sm64-AI-binds/backbone/.venv/bin/python "
            "engine/tools/venturi_gpu_sidecar.py --host 127.0.0.1 --port 18099)"
        )

    ok = len(issues) == 0
    res = {
        "pass": ok, "binaries": bins, "disk_free_gb": free_gb, "disk_used_pct": used_pct,
        "running_processes": procs, "gpu_sidecar_18099": gpu_up, "gpu": gpu_status, "gdrive": gdrive_status,
        "roms": roms, "wasms": wasms, "agents_md_in_sync": not agents, "issues": issues, "warnings": warnings,
    }
    if args.json:
        print(json.dumps(res, indent=2))
        return 0 if ok else 1

    print(f"Venturi DOCTOR: {'PASS' if ok else 'FAIL'}")
    for b in bins:
        st = "MISSING" if not b["exists"] else (f"STALE (+{b['delta_s']}s vs {b['newest_src']})" if b["stale"] else "fresh")
        print(f"  bin  {b['bin']:14s} {st}")
    print(f"  disk {free_gb} GB free ({used_pct}% used) | gdrive: {_format_gdrive_line(gdrive_status)}")
    print(f"  docs AGENTS.md copies {'in sync' if not agents else 'DRIFT'}")
    print(f"  roms jp={'ok' if roms['jp'] else 'MISSING'} us={'ok' if roms['us'] else 'missing'} | gpu: {_format_gpu_line(gpu_status)}")
    if procs:
        print(f"  live processes ({len(procs)}):")
        for p in procs:
            print(f"    pid={p['pid']} etime={p['etime']} cpu={p['pcpu']}% rss={p['rss_mb']}MB :: {p['cmd']}")
    for w in warnings:
        print(f"  WARN:  {w}")
    for i in issues:
        print(f"  ERROR: {i}")
    return 0 if ok else 1


# ---------------------------------------------------------------------------------------------
# status: instant read-only orientation (incumbents, live searches, visit lookup)
# ---------------------------------------------------------------------------------------------
INCUMBENTS = [
    # (label, path relative to BASE_DIR or absolute, note)
    ("JP 120* live incumbent", "runs/ds_swarm/master_live_120star_jp.m64",
     "current full JP 120-star run; compare candidates against this"),
    ("JP 120* pass2 v7 baseline", "runs/pass2_compile/master_pass2_120star_jp_2fv7.m64",
     "previous verified full JP 120-star baseline"),
    ("JP M1 fast prefix (to V040)", "runs/jp120_pass2/m1_to_v040_fast.m64",
     "faster first-half prefix used as --seed for later visits"),
    ("US 7310M reference (guide)", "/workspaces/sm64-combined/sm64-binds-jp/tas/tasvideos-7310M-120star.m64",
     "US ROM; use as --guide-m64 (guide-from/to are US frames)"),
]
VISIT_MATRIX = os.path.join("docs", "JP120_VISIT_MATRIX.md")


def _m64_inputs(path):
    try:
        return max(0, (os.path.getsize(path) - M64_DATA_OFFSET) // 4)
    except OSError:
        return None


def _visit_rows(visit):
    """Return (header_cells, row_cells, extra_mentions) for a visit id like V019 from the visit matrix."""
    path = os.path.join(BASE_DIR, VISIT_MATRIX)
    if not os.path.isfile(path):
        raise CliError(f"visit matrix not found: {path}")
    header, row, mentions = None, None, []
    pat = re.compile(r"\b" + re.escape(visit) + r"\b")
    for ln, line in enumerate(open(path, encoding="utf-8", errors="replace"), 1):
        s = line.rstrip("\n")
        if s.startswith("| Visit |") and header is None:
            header = [c.strip() for c in s.strip("|").split("|")]
        if s.startswith(f"| {visit} |") and row is None:
            row = [c.strip() for c in s.strip("|").split("|")]
        elif pat.search(s):
            mentions.append((ln, s.strip()))
    return header, row, mentions


def cmd_status(args):
    gpu_status = _gpu_sidecar_status()
    gdrive_status = _gdrive_status()
    res = {"incumbents": [], "running_processes": _list_running_searches(), "gpu": gpu_status, "gdrive": gdrive_status}
    # Swarm worktrees live under the main checkout's runs/ds_swarm directory.
    shared_root, swarm, _ = BASE_DIR.partition("/runs/ds_swarm/")
    for label, rel, note in INCUMBENTS:
        p = os.path.join(BASE_DIR, rel)
        shared = os.path.join(shared_root, rel)
        if swarm and not os.path.isabs(rel) and not os.path.isfile(p) and os.path.isfile(shared):
            p = rel = shared
        res["incumbents"].append({"label": label, "path": rel, "exists": os.path.isfile(p),
                                  "inputs": _m64_inputs(p), "note": note})
    if args.visit:
        v = args.visit.upper()
        if v.isdigit():
            v = "V" + v
        if re.fullmatch(r"V\d{1,3}", v):
            v = "V%03d" % int(v[1:])
        else:
            raise CliError(f"--visit expects an id like V019, got {args.visit}")
        header, row, mentions = _visit_rows(v)
        if row is None:
            raise CliError(f"{v} not found in {VISIT_MATRIX} (valid ids: V000..V108)")
        info = dict(zip(header, row)) if header and len(header) == len(row) else {"row": row}
        m = re.match(r"(\d+)\.\.(\d+)", info.get("US Frames", ""))
        if m:
            info["guide_from"], info["guide_to"] = int(m.group(1)), int(m.group(2))
        res["visit"] = {"id": v, **info, "other_mentions": [{"line": l, "text": t[:240]} for l, t in mentions[:args.max_mentions]]}

    if args.json:
        print(json.dumps(res, indent=2))
        return 0
    print("Venturi STATUS (read-only)")
    for inc in res["incumbents"]:
        n = inc["inputs"]
        size = f"{n:,} inputs" if n is not None else "MISSING"
        print(f"  {inc['label']:38s} {size:>16s}  {inc['path']}")
        print(f"  {'':38s} {'':>16s}  ({inc['note']})")
    print("  NOTE: input counts are raw file lengths; quote `verify` first_hit for split times.")
    print(f"  GPU sidecar: {_format_gpu_line(res['gpu'])}")
    print(f"  Cloud 30TiB: {_format_gdrive_line(res['gdrive'])}")
    procs = res["running_processes"]
    if procs:
        print(f"  live searches ({len(procs)}) -- do NOT kill others' runs; kill your own by PID from search.pid:")
        for p in procs:
            print(f"    pid={p['pid']} etime={p['etime']} cpu={p['pcpu']}% rss={p['rss_mb']}MB :: {p['cmd']}")
    else:
        print("  live searches: none")
    if "visit" in res:
        vi = res["visit"]
        print(f"\n  VISIT {vi['id']} ({VISIT_MATRIX})")
        for k, val in vi.items():
            if k in ("id", "other_mentions", "guide_from", "guide_to"):
                continue
            print(f"    {k:20s} {val}")
        if "guide_from" in vi:
            print(f"    guide slice          -- --guide-m64 <7310M> --guide-from {vi['guide_from']} --guide-to {vi['guide_to']}"
                  "   (US frames)")
        if vi["other_mentions"]:
            print("    other mentions:")
            for mm in vi["other_mentions"]:
                print(f"      L{mm['line']}: {mm['text'][:200]}")
    return 0


# Hub levels where Mario stands BEFORE entering a painting (castle inside / grounds / courtyard).
# Course entry RNG is decided here, not inside the course.
HUB_LEVELS = {6, 16, 26}
BLIND_RUN_CAP_MIN = 15  # keep in sync with AGENTS.md ("NEVER run >15 minutes blind")
_TRIAL_COURSE_MAP = {
    "BOB": 0, "WF": 1, "JRB": 2, "CCM": 3, "BBH": 4, "HMC": 5, "LLL": 6, "SSL": 7,
    "DDD": 8, "SL": 9, "WDW": 10, "TTM": 11, "THI": 12, "TTC": 13, "RR": 14,
    "BITDW": 15, "BITFS": 16, "BITS": 17, "PSS": 18, "COTMC": 19, "TOTWC": 20,
    "VCUTM": 21, "WMOTR": 22, "SA": 23, "CAKE": 24, "CASTLE": 25,
}
_TRIAL_COURSE_BY_IDX = {v: k for k, v in _TRIAL_COURSE_MAP.items()}
_TRIAL_GOAL_RE = re.compile(
    r"^(stars:\d+(@\d+\.\d+)?(\+[A-Za-z0-9_]+:(0[xX][0-9a-fA-F]+|\d+))*|"
    r"keys:\d+(@\d+\.\d+)?|"
    r"coins:\d+(\.\.\d+)?(@\d+\.\d+)?(\+(box:-?\d+(,-?\d+){5}|keep:\d+(:0[xX][0-9a-fA-F]+)?))*|"
    r"dialog(@\d+\.\d+)?(\+(coins:\d+(\.\.\d+)?|box:-?\d+(,-?\d+){5}|keep:\d+(:0[xX][0-9a-fA-F]+)?|near:\d+:\d+))*|"
    r"entry:\d+\.\d+|zone:\d+\.\d+|ddd|grand-?star|ending|credits)$"
)


RNG_REQS_CAP = 16  # engine/src/config.rs RngReqs::CAP (v103: 4 -> 16)


def _parse_rng_seed_list(spec, rng_s):
    if not rng_s:
        raise CliError(f"--trial-goal '{spec}': empty &rng= seed list")
    vals = []
    for part in rng_s.split(","):
        p = part.strip()
        if not p:
            raise CliError(f"--trial-goal '{spec}': empty seed in &rng= list")
        digits = p[2:] if p.lower().startswith("0x") else p
        try:
            v = int(digits, 16)
        except ValueError:
            raise CliError(f"--trial-goal '{spec}': invalid hex u16 seed '{p}' in &rng=")
        if not (0 <= v <= 0xFFFF):
            raise CliError(f"--trial-goal '{spec}': seed '{p}' out of u16 range in &rng=")
        if v not in vals:
            vals.append(v)
    if len(vals) > RNG_REQS_CAP:
        raise CliError(f"--trial-goal '{spec}': at most {RNG_REQS_CAP} &rng= seeds allowed, got {len(vals)}")
    return vals


def _parse_gt64_list(spec, gt_s):
    """'41' or '41,43' (decimal gGlobalTimer % 64 residues) -> u64 bitmask (0 = unfiltered)."""
    if not gt_s:
        raise CliError(f"--trial-goal '{spec}': empty &gt64= residue list")
    mask = 0
    for part in gt_s.split(","):
        p = part.strip()
        if not p.isdigit():
            raise CliError(f"--trial-goal '{spec}': invalid &gt64= residue '{p}' (expected decimal 0..63)")
        r = int(p)
        if r > 63:
            raise CliError(f"--trial-goal '{spec}': &gt64= residue {r} out of range 0..63")
        mask |= 1 << r
    return mask


def _parse_goal_filters(spec):
    """Split optional '&rng=0xXXXX[,..]' and/or '&gt64=NN[,..]' suffixes (either order).

    Returns (base_spec, rng_list, gt64_mask): rng_list is a list of u16 ints (may be
    empty; up to RNG_REQS_CAP), gt64_mask a u64 bitmask of allowed
    `gGlobalTimer % 64` residues (0 = unfiltered). Mirrors engine/src/config.rs.
    """
    if not isinstance(spec, str) or "&" not in spec:
        return spec, [], 0
    base, *filters = spec.split("&")
    rng, gt64 = None, None
    for f in filters:
        if f.startswith("rng="):
            if rng is not None:
                raise CliError(f"--trial-goal '{spec}': duplicate &rng=")
            rng = _parse_rng_seed_list(spec, f[4:])
        elif f.startswith("gt64="):
            if gt64 is not None:
                raise CliError(f"--trial-goal '{spec}': duplicate &gt64=")
            gt64 = _parse_gt64_list(spec, f[5:])
        else:
            raise CliError(f"--trial-goal '{spec}': unknown filter '&{f}' (expected &rng=0xXXXX[,..] or &gt64=NN[,..])")
    return base, rng or [], gt64 or 0


def _parse_rng_goal_suffix(spec):
    """Back-compat: (base_spec, rng_list) ignoring any &gt64= mask."""
    base, rng, _gt64 = _parse_goal_filters(spec)
    return base, rng


def _parse_trial_goal(spec):
    """Parse `--trial-goal` into a normalized dict, or raise CliError if invalid."""
    base, rng, gt64 = _parse_goal_filters(spec)
    if not isinstance(base, str) or not _TRIAL_GOAL_RE.match(base):
        hex_hint = ""
        if isinstance(spec, str) and re.search(r"\+[A-Za-z0-9_]+:0x[0-9a-fA-F]+", spec):
            hex_hint = (
                "\nHINT: `+COURSE:BIT` takes a 1-based bit index (1..6 for normal stars, 7 for 100-coin star), "
                "NOT a hex bitmask! Example: use `+SL:7` (not `+SL:0x40`), `+BOB:2+BOB:7` (not `+BOB:0x42`)."
            )
        raise CliError(
            f"--trial-goal '{spec}' is invalid.{hex_hint}\n"
            "FIX: use stars:N[@L.A][+COURSE:BIT] | keys:K[@L.A] | coins:N[..M][@L.A][+box:x0,y0,z0,x1,y1,z1][+keep:SLOT[:0xBHV]] | dialog[@L.A][+...] | zone:L.A | entry:L.A | ddd | grandstar | ending | credits "
            "(optionally append &rng=0xXXXX[,0xYYYY] (<= 16 seeds) and/or &gt64=NN[,MM] (gGlobalTimer % 64) to match the exact arrival; "
            "e.g. entry:4.2&rng=0xba8d, entry:10.2&rng=0x3f3e&gt64=41 or stars:27@26.1+BBH:1)"
        )
    def _with_rng(d):
        d["rng"] = rng
        d["gt64"] = gt64
        return d
    s = base
    if s in ("grandstar", "grand-star"):
        return _with_rng({"kind": "grandstar"})
    if s in ("ddd", "ending", "credits"):
        return _with_rng({"kind": s})
    if s.startswith("dialog"):
        parts = s[6:].split("+")
        head = parts[0]
        zone = tuple(int(x) for x in head[1:].split(".")) if head.startswith("@") else None
        min_coins, max_coins = 0, 32767
        bbox = None
        keep_obj = None
        near_obj = None
        for p in parts[1:]:
            if p.startswith("coins:"):
                cs = p[6:]
                if ".." in cs:
                    lo_s, hi_s = cs.split("..", 1)
                    min_coins, max_coins = int(lo_s), int(hi_s)
                else:
                    min_coins = int(cs)
                if min_coins > max_coins:
                    raise CliError(f"--trial-goal '{spec}': +coins min > max")
            elif p.startswith("box:"):
                v = [int(x) for x in p[4:].split(",")]
                bbox = [min(v[i], v[i + 3]) for i in range(3)] + [max(v[i], v[i + 3]) for i in range(3)]
            elif p.startswith("keep:"):
                ks = p[5:]
                slot_s, sep, bhv_s = ks.partition(":")
                slot = int(slot_s)
                if not (0 <= slot < jc.OBJECT_COUNT):
                    raise CliError(f"--trial-goal '{spec}': +keep slot {slot} out of range 0..{jc.OBJECT_COUNT - 1}")
                bhv = int(bhv_s, 16) if sep else None
                keep_obj = (slot, bhv)
            elif p.startswith("near:"):
                slot_s, _, r_s = p[5:].partition(":")
                slot, rad = int(slot_s), int(r_s)
                if not (0 <= slot < jc.OBJECT_COUNT) or rad <= 0:
                    raise CliError(f"--trial-goal '{spec}': invalid +near:{p[5:]}")
                near_obj = (slot, rad)
        return _with_rng({"kind": "dialog", "zone": zone, "min_coins": min_coins, "max_coins": max_coins, "bbox": bbox, "keep_obj": keep_obj, "near_obj": near_obj})
    if s.startswith("entry:"):
        l, a = s[6:].split(".")
        return _with_rng({"kind": "entry", "level": int(l), "area": int(a)})
    if s.startswith("zone:"):
        l, a = s[5:].split(".")
        return _with_rng({"kind": "zone", "level": int(l), "area": int(a)})
    if s.startswith("coins:"):
        parts = s[6:].split("+")
        head, _, z = parts[0].partition("@")
        zone = tuple(int(x) for x in z.split(".")) if z else None
        bbox = None
        keep_obj = None
        for p in parts[1:]:
            if p.startswith("box:"):
                v = [int(x) for x in p[4:].split(",")]
                bbox = [min(v[i], v[i + 3]) for i in range(3)] + [max(v[i], v[i + 3]) for i in range(3)]
            elif p.startswith("keep:"):
                ks = p[5:]
                slot_s, sep, bhv_s = ks.partition(":")
                slot = int(slot_s)
                if not (0 <= slot < jc.OBJECT_COUNT):
                    raise CliError(f"--trial-goal '{spec}': +keep slot {slot} out of range 0..{jc.OBJECT_COUNT - 1}")
                bhv = int(bhv_s, 16) if sep else None
                keep_obj = (slot, bhv)
        lo, _, hi = head.partition("..")
        if hi and int(hi) < int(lo):
            raise CliError(f"--trial-goal '{spec}': empty coins range {lo}..{hi}")
        return _with_rng({"kind": "coins", "n": int(lo), "max": int(hi) if hi else None, "zone": zone, "bbox": bbox, "keep_obj": keep_obj})
    if s.startswith("keys:"):
        head, _, z = s[5:].partition("@")
        zone = tuple(int(x) for x in z.split(".")) if z else None
        return _with_rng({"kind": "keys", "n": int(head), "zone": zone})
    # stars:N[@L.A][+COURSE:BIT]...
    parts = s[6:].split("+")
    head, _, z = parts[0].partition("@")
    zone = tuple(int(x) for x in z.split(".")) if z else None
    req_masks = {}
    for p in parts[1:]:
        cs, bs = p.split(":", 1)
        cu = cs.upper()
        if cu in _TRIAL_COURSE_MAP:
            cname = cu
        elif cs.isdigit() and 0 <= int(cs) <= 25:
            # SM64 1-based course IDs: 0=CASTLE, 1=BOB, ..., 14=TTC, ..., 19=PSS, 25=CAKE.
            cname = COURSES[int(cs)]
        else:
            raise CliError(f"--trial-goal '{spec}': unknown course '{cs}' in '+{p}'")
        if bs.lower().startswith("0x"):
            mask = int(bs, 16)
            if mask <= 0 or mask > 0xFF:
                raise CliError(f"--trial-goal '{spec}': hex star mask '{bs}' must be 0x01..0xff")
        else:
            star = int(bs)
            if not (1 <= star <= 7):
                raise CliError(f"--trial-goal '{spec}': star number '{bs}' must be 1..7 (or 0x.. hex)")
            mask = 1 << (star - 1)
        req_masks[cname] = req_masks.get(cname, 0) | mask
    return _with_rng({"kind": "stars", "n": int(head), "zone": zone, "req_masks": req_masks})


def _scan_atlas_rng_lens_levels(atlas_path):
    """Return a list of (name, level, n_target_seeds) for every RngLens in an atlas JSON."""
    try:
        data = json.load(open(atlas_path))
    except Exception:
        return []
    out = []

    def walk(node):
        if isinstance(node, dict):
            if node.get("kind") == "RngLens":
                pr = node.get("params") or {}
                out.append((node.get("name", "?"), pr.get("level"), len(pr.get("target_seeds") or [])))
            for v in node.values():
                walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)
    walk(data)
    return out


def _parse_rng_targets(spec):
    """'0x89a8,27748' -> canonical '0x89a8,0x6c64' (validates every seed is a u16)."""
    vals = []
    for tok in spec.split(","):
        t = tok.strip()
        if not t:
            continue
        try:
            v = int(t, 16) if t.lower().startswith("0x") else int(t)
        except ValueError:
            raise CliError(f"--rng-targets: '{t}' is not a hex (0x89a8) or decimal seed")
        if not 0 <= v <= 0xFFFF:
            raise CliError(f"--rng-targets: {t} is outside the 16-bit gRandomSeed16 range 0..0xffff")
        vals.append(v)
    if not vals:
        raise CliError("--rng-targets: empty list")
    return ",".join(f"0x{v:04x}" for v in vals)


_BUTTON_MASKS = {
    "A": 0x8000, "A_BUTTON": 0x8000,
    "B": 0x4000, "B_BUTTON": 0x4000,
    "Z": 0x2000, "Z_TRIG": 0x2000,
    "START": 0x1000, "S": 0x1000, "START_BUTTON": 0x1000,
    "DU": 0x0800, "DUP": 0x0800, "D-UP": 0x0800, "D_UP": 0x0800, "U_JPAD": 0x0800,
    "DD": 0x0400, "DDOWN": 0x0400, "D-DOWN": 0x0400, "D_DOWN": 0x0400, "D_JPAD": 0x0400,
    "DL": 0x0200, "DLEFT": 0x0200, "D-LEFT": 0x0200, "D_LEFT": 0x0200, "L_JPAD": 0x0200,
    "DR": 0x0100, "DRIGHT": 0x0100, "D-RIGHT": 0x0100, "D_RIGHT": 0x0100, "R_JPAD": 0x0100,
    "L": 0x0020, "L_TRIG": 0x0020,
    "R": 0x0010, "R_TRIG": 0x0010,
    "CU": 0x0008, "CUP": 0x0008, "C-UP": 0x0008, "C_UP": 0x0008, "U_CBUTTONS": 0x0008,
    "CD": 0x0004, "CDOWN": 0x0004, "C-DOWN": 0x0004, "C_DOWN": 0x0004, "D_CBUTTONS": 0x0004,
    "CL": 0x0002, "CLEFT": 0x0002, "C-LEFT": 0x0002, "C_LEFT": 0x0002, "L_CBUTTONS": 0x0002,
    "CR": 0x0001, "CRIGHT": 0x0001, "C-RIGHT": 0x0001, "C_RIGHT": 0x0001, "R_CBUTTONS": 0x0001,
}


def _parse_button_mask(flag, spec):
    """Parse 'A,Z' / '0x8000' / 'none' into a u16 button bitmask, matching obrrt_core::parse_button_mask."""
    trimmed = spec.strip()
    if not trimmed:
        raise CliError(f"{flag}: button mask cannot be empty")
    if trimmed.lower() in ("none", "off"):
        return 0
    mask = 0
    for raw in trimmed.split(","):
        tok = raw.strip()
        if not tok:
            raise CliError(f"{flag}: empty token in {spec!r}")
        if tok.lower().startswith("0x"):
            try:
                bit = int(tok, 16)
            except ValueError:
                raise CliError(f"{flag}: invalid hex button mask {tok!r}")
            if not 0 <= bit <= 0xFFFF:
                raise CliError(f"{flag}: button mask {tok!r} out of u16 range")
        elif tok.isdigit():
            bit = int(tok)
            if not 0 <= bit <= 0xFFFF:
                raise CliError(f"{flag}: button mask {tok!r} out of u16 range")
        else:
            bit = _BUTTON_MASKS.get(tok.upper())
            if bit is None:
                raise CliError(f"{flag}: unknown button name {tok!r} in {spec!r}")
        mask |= bit
    return mask


# Host/container settings the search may inherit; every other OSS_* / VENTURI_* / OBRRT_* is stripped.
CHILD_ENV_ALLOW = ("OSS_ROM", "VENTURI_ALLOW_STALE", "VENTURI_WASM_OVERRIDE", "RAYON_NUM_THREADS",
                   "OSS_GPU_SIDECAR", "OSS_GPU_N_TRAJ", "OSS_GPU_HORIZON", "OSS_GPU_TOP_K")
# atlas_search flags this wrapper always (or conditionally) passes itself: never also after `--`.
WRAPPER_OWNED_FLAGS = ("--minutes", "--rng-seed", "--rom", "--rom-file", "--wasm-override", "--threads", "--save-budget-mb", "--out",
                       "--export-m64", "--seed", "--load-m64", "--load-run", "--transplant-run",
                       "--trial-from", "--trial-goal",
                       "--speed-from", "--rng-targets", "--forbid-stick", "--forbid-buttons", "--hold-buttons",
                       "--dry-run", "--allow-long", "--background",
                       "--no-rebuild", "--no-gpu", "--archive-run", "--no-archive",
                       "--expect-stars", "--expect-grand-star")


def child_env_for_search(environ):
    """(env for atlas_search, sorted list of stripped knob names): allow-list only, no leaks."""
    env, stripped = {}, []
    for k, v in environ.items():
        if k.startswith(("OSS_", "VENTURI_", "OBRRT_")) and k not in CHILD_ENV_ALLOW:
            if k != "VENTURI_CLI_REEXEC":
                stripped.append(k)
            continue
        env[k] = v
    return env, sorted(stripped)


# ---------------------------------------------------------------------------------------------
# replay summary + incumbent regression check (used by `run` and `diagnose`)
# ---------------------------------------------------------------------------------------------
def _trial_busy(st):
    """Mirror the atlas Busy lens, including its controllable cannon lane.

    >>> st = SimpleNamespace(action=0x04000440, play_mode=0, time_stop=0x4a,
    ...                      act_select=False, in_save_menu=lambda: False,
    ...                      in_blocking_dialog=lambda: False, level=6, area=2)
    >>> emu = SimpleNamespace(st=st)
    >>> _trial_goal_met(emu, _parse_trial_goal("zone:6.2"))
    False
    >>> _trial_goal_met(emu, _parse_trial_goal("entry:6.2"))
    True
    >>> st.action = 0x1371
    >>> _trial_busy(st)
    False
    >>> st.time_stop, st.action = 0, 0x20467
    >>> _trial_busy(st)
    True
    >>> st.action, st.prev_action = 0x20460, 0x192c
    >>> _trial_busy(st)
    True
    >>> st.action = 0x0c400201
    >>> _trial_busy(st)
    False
    """
    if st.in_save_menu() or st.act_select or st.in_blocking_dialog():
        return True
    if st.action == 0x1371:  # ACT_IN_CANNON
        return False
    return (st.play_mode != 0 or st.action in (0, 0x20467)
            or (st.action == 0x20460 and st.prev_action == 0x192c)
            or (st.action & jc.ACT_GROUP_MASK) == jc.ACT_GROUP_CUTSCENE
            or bool(getattr(st, "time_stop", 0) & 0x02))  # TIME_STOP_ENABLED


def _trial_goal_met(emu, tg, *, busy=None, arrival=False, masks=None):
    """Match TrialGoal::met_cell. Arrival bypasses the zone's busy gate."""
    st = emu.st
    kind = tg["kind"]
    rng_req = tg.get("rng") or []
    if rng_req and st.rng not in rng_req:
        return False
    gt64 = tg.get("gt64") or 0
    if gt64 and not (gt64 >> (int(st.gt) & 63)) & 1:
        return False
    if kind == "grandstar":
        return st.stars >= 120 and _is_grand_star(st)
    if busy is None:
        busy = _trial_busy(st)
    zone = (st.level, st.area)
    accepts_zone = arrival or not busy
    if kind == "stars":
        if st.stars < tg["n"]:
            return False
        if tg["zone"] is not None:
            if zone != tg["zone"]:
                return False
            if not accepts_zone and not (tg["n"] >= 16 and _peach_ending(st, busy)):
                return False
        if tg["req_masks"]:
            if masks is None:
                masks = emu.course_masks()
            return all((masks.get(course, 0) & mask) == mask for course, mask in tg["req_masks"].items())
        return True
    if kind == "dialog":
        if st.action != 0x20001306:
            return False
        if not (tg["min_coins"] <= st.coins <= tg["max_coins"]):
            return False
        if tg["zone"] is not None and zone != tg["zone"]:
            return False
        bb = tg.get("bbox")
        if bb is not None and not all(bb[i] <= st.pos[i] <= bb[i + 3] for i in range(3)):
            return False
        keep = tg.get("keep_obj")
        if keep is not None:
            slot, bhv = keep
            off = emu.A["gObjectPool"] + slot * jc.OBJECT_SIZE
            active = jc.read_i16(emu.b, off + jc.OBJ_activeFlags)
            if not (active & 0x0001) or (bhv is not None and (jc.read_u32(emu.b, off + jc.OBJ_behavior) & 0xFFFFFF) != (bhv & 0xFFFFFF)):
                return False
        near = tg.get("near_obj")
        if near is not None:
            slot, rad = near
            off = emu.A["gObjectPool"] + slot * jc.OBJECT_SIZE
            if not (jc.read_i16(emu.b, off + jc.OBJ_activeFlags) & 0x0001):
                return False
            op = [jc.read_f32(emu.b, off + jc.OBJ_oPosX + 4 * k) for k in range(3)]
            if math.dist(op, st.pos) > rad:
                return False
        return True
    if kind == "zone":
        return accepts_zone and zone == (tg["level"], tg["area"])
    if kind == "entry":
        # Arrival-aware: matches the FIRST frame in L.A (busy warp/fade or
        # controllable), which is the course-entry frame whose RNG is frozen.
        return zone == (tg["level"], tg["area"])
    if kind == "coins":
        bb = tg.get("bbox")
        in_box = bb is None or all(bb[i] <= st.pos[i] <= bb[i + 3] for i in range(3))
        keep = tg.get("keep_obj")
        keep_ok = True
        if keep is not None:
            slot, bhv = keep
            off = emu.A["gObjectPool"] + slot * jc.OBJECT_SIZE
            active = jc.read_i16(emu.b, off + jc.OBJ_activeFlags)
            keep_ok = bool(active & 0x0001) and (bhv is None or (jc.read_u32(emu.b, off + jc.OBJ_behavior) & 0xFFFFFF) == (bhv & 0xFFFFFF))
        under = tg.get("max") is None or st.coins <= tg["max"]
        return st.coins >= tg["n"] and under and in_box and keep_ok and (tg["zone"] is None or (accepts_zone and zone == tg["zone"]))
    if kind == "ddd":
        if not accepts_zone or zone != (6, 3):
            return False
        if masks is None:
            masks = emu.course_masks()
        return bool(masks.get("DDD", 0) & 1)
    flags = emu.save_flags()
    # Keys count after the respective doors are unlocked as well.
    keys = int(bool(flags & 0x50)) + int(bool(flags & 0xA0))
    if kind == "keys":
        return keys >= tg["n"] and (tg["zone"] is None or (accepts_zone and zone == tg["zone"]))
    if kind in ("ending", "credits"):
        return keys >= 1 and st.stars >= 16 and (st.level == 25 or kind == "ending" and _peach_ending(st, busy))
    return False


def _is_grand_star(st):
    return st.level == 34 and st.area == 1 and st.action == ACT_GRAND_STAR


def _peach_ending(st, busy):
    if not busy or (st.level, st.area) != (16, 1):
        return False
    x, y, z = map(int, st.pos)  # the engine uses the cell's integer position
    return y >= 4000 and abs(x) <= 64 and abs(z) <= 64


def _atlas_has_busy(atlas_path):
    # When no atlas is available (e.g. older logs), use standard Busy semantics.
    try:
        with open(atlas_path) as f:
            data = json.load(f)
    except (OSError, TypeError, ValueError):
        return True
    return _atlas_uses_busy(data)


def _atlas_uses_busy(data):
    """Match Tree::busy for root and legacy child lenses.

    >>> _atlas_uses_busy({"config": {"root_busy": True}, "atlas": {"kind": "Root"}})
    True
    >>> _atlas_uses_busy({"config": {"root_busy": False}, "atlas": {"kind": "Root"}})
    False
    >>> _atlas_uses_busy({"kind": "Root", "children": [{"kind": "Busy"}]})
    True
    """
    if data.get("config", {}).get("root_busy"):
        return True
    pending = [data.get("atlas", data)]
    while pending:
        node = pending.pop()
        if node.get("kind") == "Busy":
            return True
        pending.extend(node.get("children", []))
    return False


def _trial_milestone(emu):
    st = emu.st
    return {"frame": emu.frame, "level": st.level, "area": st.area, "pos": list(st.pos)}


def replay_summary(path, rom=None, trial_goal=None, trial_from=0, trial_atlas=None, tax_from=None, tax_to=None):
    """Replay from power-on and record the first trial arrival, control, goal frames, and cutscene-tax breakdown."""
    hdr, pads = read_m64(path)
    rom, _, _ = detect_rom(hdr, len(pads), rom)
    emu = Emu(rom)
    tg = _parse_trial_goal(trial_goal) if trial_goal else None
    has_busy = tg is not None and _atlas_has_busy(trial_atlas)
    first_at, grand, prev = {}, None, emu.st.stars
    arrival, controllable, trial_hit, trial_masks, trial_save_flags = None, None, None, {}, None
    trial_hit_action = None
    trial_star_dance_frame = None
    trial_cf = None
    trial_from_stars = emu.st.stars if tg and trial_from == 0 else None
    trial_from_masks = emu.course_masks() if tg and trial_from == 0 else None
    req_masks_first_frame, req_masks_first_stars = None, None
    milestones = {}
    trial_rng_start = emu.st.rng if tg and trial_from == 0 else None
    trial_rng_end = None
    star_bits = {}
    if tg and tg["kind"] == "stars":
        for course, mask in tg["req_masks"].items():
            for bit in range(7):
                if mask & (1 << bit):
                    star_bits[f"{course}:{bit + 1}"] = (course, 1 << bit)
    progress = None
    if tg and tg["kind"] in ("stars", "keys") and tg["zone"] is not None:
        progress = dict(tg, zone=None)

    eff_tax_from = tax_from if tax_from is not None else (trial_from if tg is not None else None)
    tax = _new_cutscene_tax() if eff_tax_from is not None else None

    for p in pads:
        emu.step(p)
        s = emu.st.stars
        if s != prev:
            first_at.setdefault(s, emu.frame)
            prev = s
        if grand is None and _is_grand_star(emu.st):
            grand = emu.frame
        if tax is not None and emu.frame >= eff_tax_from:
            in_tax_end = (emu.frame <= tax_to) if tax_to is not None else (trial_hit is None)
            if in_tax_end:
                _record_cutscene_tax(tax, emu.frame, emu.st.action, getattr(emu.st, "time_stop", 0))
        if tg and emu.frame == trial_from and trial_from > 0:
            trial_rng_start = emu.st.rng
            trial_from_stars = emu.st.stars
            trial_from_masks = emu.course_masks()
        if tg is None or emu.frame < trial_from:
            continue
        need_masks = bool(star_bits) or tg["kind"] == "ddd"
        masks = emu.course_masks() if need_masks else None
        if tg["kind"] == "stars" and tg["req_masks"] and req_masks_first_frame is None:
            if all((masks.get(c, 0) & m) == m for c, m in tg["req_masks"].items()):
                req_masks_first_frame = emu.frame
                req_masks_first_stars = emu.st.stars
        if trial_hit is not None and controllable is not None and (
            tg["kind"] != "stars" or trial_star_dance_frame is not None
        ):
            continue
        for label, (course, mask) in star_bits.items():
            if label not in milestones and masks.get(course, 0) & mask:
                milestones[label] = _trial_milestone(emu)
        if progress is not None and "progress" not in milestones and _trial_goal_met(emu, progress, busy=False, masks=masks):
            milestones["progress"] = _trial_milestone(emu)
        busy = _trial_busy(emu.st)
        if _trial_goal_met(emu, tg, busy=busy, arrival=True, masks=masks):
            if arrival is None:
                arrival = emu.frame
            if not busy and controllable is None:
                controllable = emu.frame
        if trial_hit is None and _trial_goal_met(emu, tg, busy=has_busy and busy, masks=masks):
            trial_hit = emu.frame
            trial_hit_action = emu.st.action
            trial_rng_end = emu.st.rng
            trial_cf = getattr(emu.st, "camera_selection_flags", None)
            trial_masks = {k: v for k, v in (masks if masks is not None else emu.course_masks()).items() if v}
            trial_save_flags = emu.save_flags() if hasattr(emu, "save_flags") else None
        if tg["kind"] == "stars" and trial_star_dance_frame is None:
            # A zoned star trial can finish long after its dance, e.g. after
            # the castle save menu. Only attribute a dance to the required stars.
            if progress is not None:
                if "progress" in milestones and emu.st.action in STAR_DANCE_ACTIONS:
                    trial_star_dance_frame = emu.frame
            elif trial_hit is not None and emu.st.action != ACT_FALL_AFTER_STAR_GRAB:
                trial_star_dance_frame = emu.frame

    end_stars = emu.st.stars
    end_save_flags = emu.save_flags() if hasattr(emu, "save_flags") else None
    end_action = emu.st.action
    end_cf = getattr(emu.st, "camera_selection_flags", None)
    # If the movie ends mid-air in FALL_AFTER_STAR_GRAB (0x1904) on a stars trial, settle
    # deterministic neutral frames until landing / STAR_DANCE_* so air-grab exports are
    # compared on their true star-dance start / grounded frame!
    if (
        tg is not None
        and tg["kind"] == "stars"
        and progress is None
        and trial_hit is not None
        and trial_star_dance_frame is None
        and end_action == ACT_FALL_AFTER_STAR_GRAB
    ):
        for _ in range(120):
            emu.step((0, 0, 0))
            if emu.st.action != ACT_FALL_AFTER_STAR_GRAB:
                trial_star_dance_frame = emu.frame
                break

    out = {"file": path, "rom": rom, "inputs": len(pads), "stars": end_stars,
           "star_frame": first_at.get(end_stars), "first_at": first_at, "grand_frame": grand,
           "save_flags": end_save_flags, "end_action": end_action, "end_cf": end_cf}
    if tax is not None and tax["total"] > 0:
        out["cutscene_tax"] = tax
    if tg is not None:
        out.update(trial_goal=trial_goal, trial_first_hit=trial_hit, trial_arrival_frame=arrival,
                   trial_controllable_frame=controllable, trial_hit_action=trial_hit_action,
                   trial_star_dance_frame=trial_star_dance_frame,
                   trial_cf=trial_cf,
                   trial_masks=trial_masks,
                   trial_save_flags=trial_save_flags, trial_milestones=milestones,
                   trial_from_stars=trial_from_stars,
                   trial_from_masks={k: v for k, v in (trial_from_masks or {}).items() if v},
                   trial_req_masks_first_frame=req_masks_first_frame,
                   trial_req_masks_first_stars=req_masks_first_stars)
        if trial_rng_start is not None and trial_rng_end is not None:
            out["trial_rng"] = {
                "from_seed": f"{trial_rng_start:#06x}", "goal_seed": f"{trial_rng_end:#06x}",
                "calls_mod_cycle": rng_distance(trial_rng_start, trial_rng_end), "cycle": RNG_CYCLE_LEN,
            }
    return out


def _default_trial_from_to_speed_from(args):
    """v107: `--load-m64 --speed-from F` without `--trial-from` starved atlas_search at
    iter 0 (REPORT_v106_jp_m74_29dupes_harvest_wr run2: 9 iters in 0.3s, exported an
    unrelated 89-star cell). Default --trial-from to --speed-from so the trial window,
    baseline replay and tax window all open at F. Returns True when it applied."""
    sf = getattr(args, "speed_from", None)
    if getattr(args, "trial_from", None) is None and sf is not None and sf > 0:
        args.trial_from = sf
        sys.stderr.write(f"[venturi_cli] WARN: --speed-from {sf} without --trial-from; "
                         f"defaulting --trial-from {sf} (v107 starvation guard).\n")
        return True
    return False


def _validate_trial_goal_vs_baseline(trial, baseline, trial_from, raw_spec):
    """Reject mismatched `stars:N` vs `COURSE:BIT` against the loaded incumbent before launching search."""
    if not trial or trial.get("kind") != "stars" or not trial.get("req_masks"):
        return
    want_n = trial["n"]
    req_masks = trial["req_masks"]
    bits_desc = "+".join(f"{c}:{m:#x}" for c, m in req_masks.items())
    from_stars = baseline.get("trial_from_stars")
    from_masks = baseline.get("trial_from_masks") or {}
    uncollected = [f"{c}:{m & ~from_masks.get(c, 0):#x}" for c, m in req_masks.items() if (from_masks.get(c, 0) & m) != m]
    if from_stars is not None and uncollected and want_n <= from_stars:
        raise CliError(
            f"--trial-goal '{raw_spec}' disagrees with loaded incumbent at --trial-from {trial_from}: "
            f"incumbent already has st={from_stars}, so collecting uncollected {','.join(uncollected)} "
            f"requires stars:>= {from_stars + 1} (got stars:{want_n}).\n"
            f"FIX: pass --trial-goal stars:{from_stars + len(uncollected)}+{bits_desc} (or check --trial-from)."
        )
    hit_stars = baseline.get("trial_req_masks_first_stars")
    hit_frame = baseline.get("trial_req_masks_first_frame")
    if hit_stars is not None and hit_stars != want_n:
        raise CliError(
            f"--trial-goal '{raw_spec}' mismatches loaded incumbent: in {baseline.get('file')}, "
            f"{bits_desc} is first satisfied at st={hit_stars} (f{hit_frame}), NOT stars:{want_n}!\n"
            f"WHY: a mismatched stars:N either waits past {bits_desc} for an extra star or fails before {bits_desc} is collected.\n"
            f"FIX: use stars:{hit_stars}+{bits_desc} (or adjust the COURSE:BIT mask to match stars:{want_n})."
        )


def _trial_summary_line(summary):
    def frame(key):
        value = summary.get(key)
        return "-" if value is None else f"f{value}"

    line = (f"arrival={frame('trial_arrival_frame')} controllable={frame('trial_controllable_frame')} "
            f"goal={frame('trial_first_hit')}")
    if summary.get("trial_star_dance_frame") is not None:
        line += f" dance=f{summary['trial_star_dance_frame']}"
    for name, milestone in summary.get("trial_milestones", {}).items():
        line += f" {name}=f{milestone['frame']}@L{milestone['level']}A{milestone['area']}"
    if rng := summary.get("trial_rng"):
        line += (f" rng={rng['from_seed']}->{rng['goal_seed']}"
                 f" calls={rng['calls_mod_cycle']} (mod {rng['cycle']})")
    return line


def _save_flags_int(value):
    if value is None:
        return None
    if isinstance(value, str):
        return int(value, 0)
    return int(value)


def _check_lost_save_flags(base_sf, new_sf, label_ctx):
    bsf = _save_flags_int(base_sf)
    nsf = _save_flags_int(new_sf)
    if bsf is not None and nsf is not None and (nsf & bsf) != bsf:
        missing = bsf & ~nsf
        names = [nm for bit, nm in SAVE_FLAG_BITS.items() if missing & bit]
        label = ",".join(names) if names else f"{missing:#x}"
        return (
            f"REGRESSION (lost_save_flags): export dropped save_flags {label} "
            f"(export {nsf:#010x} vs incumbent {bsf:#010x}{label_ctx})"
        )
    return None


def compare_to_baseline(base, new):
    """(ok, message, frames_saved) for an export `new` against the incumbent `base` (replay_summary dicts)."""
    if base.get("mode") == "trial":
        tg = base.get("trial_goal", "trial-goal")
        nf = new.get("trial_first_hit")
        if nf is None:
            return False, (f"REGRESSION: export never reached {tg} "
                           f"(export {new['stars']}* / {new['inputs']} inputs)"), None
        # Older run directories stored arrival as trial_first_hit.
        if "trial_arrival_frame" not in base and "trial_arrival_frame" in new:
            nf = new["trial_arrival_frame"]
        bmasks = base.get("trial_masks") or {}
        nmasks = new.get("trial_masks") or {}
        if bmasks and nmasks != bmasks:
            diffs = [f"{c}: {nmasks.get(c, 0):#04x} != incumbent {bmasks.get(c, 0):#04x}"
                     for c in sorted(set(bmasks) | set(nmasks)) if bmasks.get(c, 0) != nmasks.get(c, 0)]
            return False, f"REGRESSION (wrong_star_mask): star bitmask mismatch at {tg} ({', '.join(diffs)})", None
        bsf = base.get("trial_save_flags")
        if bsf is None:
            bsf = base.get("save_flags")
        nsf = new.get("trial_save_flags")
        if nsf is None:
            nsf = new.get("save_flags")
        if sf_err := _check_lost_save_flags(bsf, nsf, f" at {tg}"):
            return False, sf_err, None
        bf = base.get("trial_first_hit")
        if bf is None:
            return True, f"{tg} at f{nf} (incumbent had no trial_first_hit)", None
        if tg.startswith("stars:"):
            base_ctrl = base.get("trial_controllable_frame")
            new_ctrl = new.get("trial_controllable_frame")
            base_hit_act = base.get("trial_hit_action")
            base_dance = base.get("trial_star_dance_frame")
            if base_dance is None and base_hit_act != ACT_FALL_AFTER_STAR_GRAB:
                base_dance = bf
            new_dance = new.get("trial_star_dance_frame")
            if new.get("end_action") == ACT_FALL_AFTER_STAR_GRAB:
                new_land = new_dance if new_dance is not None else new_ctrl
                base_land = base_dance if base_dance is not None else base_ctrl
                if new_land is None or base_land is None:
                    return False, (
                        f"REGRESSION (fall_after_star_grab): export ends in FALL_AFTER_STAR_GRAB (0x00001904) "
                        f"without a verified earlier star-dance/grounded frame "
                        f"(export dance={new_dance}, ctrl={new_ctrl} vs incumbent dance={base_dance}, ctrl={base_ctrl})"
                    ), None
                dance_saved = base_land - new_land
                if new_land >= base_land:
                    return False, (
                        f"REGRESSION (fall_after_star_grab): export ends in FALL_AFTER_STAR_GRAB (0x00001904); "
                        f"star-dance/grounded f{new_land} does not beat incumbent f{base_land} "
                        f"({dance_saved:+d}f; touch f{nf} vs f{bf})"
                    ), dance_saved
                return True, (
                    f"{tg} dance/grounded f{new_land} vs incumbent f{base_land} "
                    f"({dance_saved:+d}f; touch f{nf} vs f{bf})"
                ), dance_saved
            if base_dance is not None and new_dance is not None and new_dance > base_dance:
                return False, (
                    f"REGRESSION (fall_after_star_grab): {tg} star-dance/grounded f{new_dance} "
                    f"slower than incumbent f{base_dance} ({base_dance - new_dance:+d}f; touch f{nf} vs f{bf})"
                ), base_dance - new_dance
            if base_ctrl is not None and new_ctrl is not None and new_ctrl > base_ctrl:
                return False, (
                    f"REGRESSION (slower_controllable): {tg} controllable=f{new_ctrl} vs incumbent f{base_ctrl} "
                    f"({base_ctrl - new_ctrl:+d}f; earlier air grab lost frames before dance exit)"
                ), base_ctrl - new_ctrl
        saved = bf - nf
        return saved >= 0, f"{tg} f{nf} vs incumbent f{bf} ({saved:+d}f)", saved
    if sf_err := _check_lost_save_flags(base.get("save_flags"), new.get("save_flags"), ""):
        return False, sf_err, None
    if base.get("grand_frame"):
        if not new.get("grand_frame"):
            return False, (f"REGRESSION: export lost the Grand Star (export {new['stars']}* / {new['inputs']} inputs; "
                           f"incumbent has it at f{base['grand_frame']})"), None
        saved = base["grand_frame"] - new["grand_frame"]
        return saved >= 0, f"Grand Star f{new['grand_frame']} vs incumbent f{base['grand_frame']} ({saved:+d}f)", saved
    bs = base["stars"]
    if new["stars"] < bs:
        return False, f"REGRESSION: export has {new['stars']}* < incumbent {bs}*", None
    nf, bf = new["first_at"].get(bs, new["first_at"].get(str(bs))), base.get("star_frame")
    if nf is None or bf is None:
        return True, f"{new['stars']}* (incumbent {bs}*), no frame to compare", None
    saved = bf - nf
    return saved >= 0, f"{bs}* at f{nf} vs incumbent f{bf} ({saved:+d}f)", saved


# ---------------------------------------------------------------------------------------------
# diagnose
# ---------------------------------------------------------------------------------------------
_RE_GOAL = re.compile(r"GOAL REACHED LIVE \((\d+)f, (\d+)\* (\d+)k\)")
_RE_ADH = re.compile(r"within_500u=([\d.]+)%")
_RE_MS = re.compile(r"(star|key) (\d+):(\d+)\(([+-]?\d+)\)")
_RE_GROUP = re.compile(r"([A-Za-z0-9_]+):(\d+)/(\d+)/(\d+)%")
_RE_LENS_ITEM = re.compile(r"([^\s:]+):(\d+)c/(?:(\d+)h/)?(\d+)v")


def _cmd_flags(cmd_line):
    toks = shlex.split(cmd_line)
    flags = {}
    for i, t in enumerate(toks):
        if t.startswith("--"):
            flags[t] = toks[i + 1] if i + 1 < len(toks) and not toks[i + 1].startswith("--") else True
    return flags


def _rom_tag(path):
    if not isinstance(path, str):
        return None
    for tag, f in ROM_FILE.items():
        if os.path.abspath(path) == os.path.abspath(f):
            return tag
    return "jp" if "jp" in os.path.basename(path).lower() else "us"


_FALLBACK_KINDS = {
    "Mario::Settle", "Mario::PosDist", "Heart::Spin", "Mario::GoToCastle",
    "Bobomb::Throw", "Object::Grab", "Coin::Collect", "Pole::Climb",
}
_SNAPSHOT = re.compile(r"^\[([\d.]+)s[^]]*\] cells (\d+).*?frames (\d+).*?replaced (\d+)")


def _velocity(samples, add):
    # The first snapshot includes preloaded cells. Use it as the baseline.
    # 'replaced' is an interval count, while cells and frames are cumulative.
    if len(samples) < 4:
        return
    start = samples[0][0]
    width = (samples[-1][0] - start) / 3
    if width <= 0:
        return
    rates = {}
    for i, label in enumerate(("early", "mid", "late")):
        lo, hi = start + i * width, start + (i + 1) * width
        cells = frames = replacements = 0
        gain = False
        for (t0, c0, f0, _, _), (t, c, f, rep, advanced) in zip(samples, samples[1:]):
            if t <= t0 or c < c0 or f < f0:
                return  # restarted or concatenated log
            overlap = min(hi, t) - max(lo, t0)
            if overlap > 0:
                fraction = overlap / (t - t0)
                cells += fraction * (c - c0)
                frames += fraction * (f - f0)
                replacements += fraction * rep
                gain |= advanced
        if not frames:
            return
        rates[label] = dict(cells_s=cells / width, rep_mframe=replacements * 1e6 / frames, milestone_gain=gain)
    add("INFO", "velocity", "cells/s, rep/Mframe  " + "  ".join(
        f"{k} {v['cells_s']:.2f}/{v['rep_mframe']:.1f}" for k, v in rates.items()), data=rates)
    early, late = rates["early"], rates["late"]
    metrics = ("cells_s", "rep_mframe")
    if (not late["milestone_gain"] and any(early[k] > 0 for k in metrics)
            and all(late[k] == 0 or late[k] < early[k] * .1 for k in metrics)):
        add("WARN", "stagnated", "STAGNATED: late archive growth collapsed without milestone gain",
            "check lens coverage, selector concentration and lineage before extending")


def _qd_telemetry(stats, last, add):
    lineage = stats.get("lineage_top", last.get("lineage_top"))
    if lineage is not None:
        ordered = sorted(lineage.items(), key=lambda kv: -kv[1])
        add("INFO", "lineage_top", " ".join(f"{k}={n}" for k, n in ordered) or "no attributed GA nodes", data=lineage)
    bandit = stats.get("bandit") or last.get("bandit")
    if bandit:
        parts = [f"entropy={bandit['entropy']:.3f} (last {bandit['window']} picks)"]
        for name in ("gpu_ts", "probe_rand"):
            arm = bandit["arms"].get(name, {})
            n = arm.get("tried", 0)
            imp = arm.get("improved", 0)
            parts.append(f"{name} {imp}/{n} improved ({imp/n:.2%})" if n else f"{name} n/a")
        add("INFO", "bandit", " | ".join(parts), data=bandit)


def _directive_telemetry(ga, last, add, highlighted=()):
    """Read cumulative snapshots. Missing legacy eligibility is unknown."""
    def entries(prefix):
        return last.get(prefix + " (", "").partition("): ")[2].split()

    def counts(row):
        return {key: int(n) for item in row.split(",")
                for key, _, n in [item.rpartition("=")] if key and n.isdecimal()}

    kinds = dict(ga.get("kinds", {}))
    frames = ga.get("frames") or sum(v.get("frames", 0) for v in kinds.values())
    expansions = ga.get("expansions", 0)
    burn = last.get("ga_frames ", "").split()
    if len(burn) >= 3 and burn[1].isdecimal() and burn[2].isdecimal() and int(burn[1]) >= frames:
        frames, expansions = map(int, burn[1:3])
        for item in burn[3:]:
            name, _, raw = item.rpartition(":")
            values = raw.split("/")
            if name and len(values) == 4 and all(x.isdecimal() for x in values[:3]):
                f, t, m = map(int, values[:3])
                kinds[name] = dict(kinds.get(name, {}), frames=f, tried=t, met=m)
    for item in entries("directives_elig"):
        name, _, raw = item.rpartition(":")
        values = raw.split("/")
        if name and len(values) == 3 and all(x.isdecimal() for x in values):
            e, t, m = map(int, values)
            old = kinds.get(name, {})
            if "elig" not in old or (e, t, m) >= (old["elig"], old.get("tried", 0), old.get("met", 0)):
                kinds[name] = dict(old, elig=e, tried=t, met=m)

    rejects = dict(ga.get("inverse_rejects", {}))
    for item in entries("inverse_rejects"):
        name, _, raw = item.rpartition(":")
        row = counts(raw)
        if name and sum(row.values()) > sum(rejects.get(name, {}).values()):
            rejects[name] = row

    done = dict(ga.get("handoff_done", {}))
    targets = dict(ga.get("handoff_to", {}))
    for item in entries("handoffs"):
        source, arrow, raw = item.partition("->")
        name, _, n = source.rpartition(":")
        if arrow and name and n.isdecimal() and int(n) > done.get(name, 0):
            done[name], targets[name] = int(n), counts(raw)

    eligible = {k: v["elig"] for k, v in kinds.items() if "elig" in v}
    if frames:
        burns = {}
        for k, v in sorted(kinds.items(), key=lambda kv: -kv[1].get("frames", 0)):
            if v.get("frames", 0):
                pct = 100 * v["frames"] / frames
                burns[k] = dict(v, frame_pct=pct)
                if pct >= 15 and not v.get("met", 0):
                    add("WARN", "compute_hog", f"{k} used {pct:.2f}% of GA frames with zero met",
                        "check lineage and preconditions before lowering its weight")
        if burns:
            add("INFO", "frame_share", " ".join(
                f"{k}:{v['frame_pct']:.2f}%({v.get('tried', 0)}/{v.get('met', 0)})"
                for k, v in burns.items()), data=burns)
    if eligible:
        add("INFO", "directives_elig", " ".join(
            f"{k}:{e}/{kinds[k].get('tried', 0)}/{kinds[k].get('met', 0)}" for k, e in eligible.items()), data=kinds)
    if rejects:
        add("INFO", "inverse_rejects", " ".join(
            f"{k}:" + ",".join(f"{r}={n}" for r, n in row.items()) for k, row in rejects.items()), data=rejects)
    if done:
        # Sparse rows keep zero-successor sources visible without printing K² zeros.
        add("INFO", "handoffs", " ".join(
            f"{a}:Done({n})->" + (",".join(f"{b}={v}/{n}" for b, v in targets.get(a, {}).items()) or "none")
            for a, n in done.items()) + " (unlisted targets had zero eligible endpoints)",
            data=dict(done=done, targets=targets, expansions=expansions, eligible=eligible))
    for k, e in eligible.items():
        tried = kinds[k].get("tried", 0)
        rejected = sum(rejects.get(k, {}).values())
        if e == 0 and rejected:
            add("WARN", "precondition_starved", f"{k} never eligible, {rejected} rejected",
                "check inverse_rejects and the upstream handoff row")
        elif e >= 100 and tried * 20 < e and (k not in _FALLBACK_KINDS or k in highlighted):
            add("WARN", "weight_starved", f"{k} tried {tried} of {e} eligible expansions",
                "check directive_weights, competing kinds and bandit cooling")
    return kinds


def diagnose_run(run_dir, replay=True):
    """Findings for an `venturi_cli.py run` directory: list of (level, code, message, next_cmd)."""
    out = []
    def add(lvl, code, msg, nxt=None, *, data=None):
        row = {"level": lvl, "code": code, "msg": msg, "next": nxt}
        if data is not None:
            row["data"] = data
        out.append(row)

    cmd_path, log_path = os.path.join(run_dir, "cmd.txt"), os.path.join(run_dir, "search.log")
    if not os.path.isfile(log_path):
        raise CliError(f"{run_dir} has no search.log: not an `venturi_cli.py run --out` directory")
    if os.path.isfile(cmd_path):
        with open(cmd_path) as f:
            cmd_line = f.read()
    else:
        cmd_line = ""
    flags = _cmd_flags(cmd_line)
    cmd_tokens = shlex.split(cmd_line)
    atlas = flags.get("--atlas")
    if not atlas:
        # Existing cmd.txt files place the atlas immediately after atlas_search.
        atlas = next((arg for exe, arg in zip(cmd_tokens, cmd_tokens[1:])
                      if os.path.basename(exe) == "atlas_search" and not arg.startswith("--")), None)
    rom = _rom_tag(flags.get("--rom")) or "jp"
    rel = lambda p: os.path.relpath(p, BASE_DIR) if isinstance(p, str) and os.path.isabs(p) else p
    export = flags.get("--export-m64") or os.path.join(run_dir, "best.m64")
    load_m64 = flags.get("--load-m64") if isinstance(flags.get("--load-m64"), str) else None

    # --- 1. process state + one pass over the log (keep the LAST of each periodic line) ---
    alive = False
    pid_path = os.path.join(run_dir, "search.pid")
    if os.path.isfile(pid_path):
        try:
            pid = int(open(pid_path).read().strip())
            alive = "atlas_search" in open(f"/proc/{pid}/cmdline", "rb").read().decode(errors="replace")
        except (ValueError, OSError):
            pass
    last = {}
    samples, best = [], {}
    goals, panic, done = [], None, None
    with open(log_path, errors="replace") as f:
        for line in f:
            s = line.strip()
            if m := _SNAPSHOT.match(s):
                samples.append([float(m[1]), int(m[2]), int(m[3]), int(m[4]), False])
            elif samples and s.startswith(("speed (", "speed:", "trial (")):
                progress = {(k, n): int(fr) for k, n, fr, _ in _RE_MS.findall(s)}
                if m := re.search(r"best=(\d+)f", s):
                    progress["trial"] = int(m[1])
                if m := re.search(r"max_hf=(\d+)", s):
                    progress["guide"] = -int(m[1])
                for key, value in progress.items():
                    if value < best.get(key, math.inf):
                        samples[-1][-1] = True
                        best[key] = value
            if s.startswith(("lineage_top ", "bandit ")):
                key, _, raw = s.partition(" ")
                try:
                    last[key] = json.loads(raw)
                except ValueError:
                    pass  # incomplete live write
            elif "GOAL REACHED LIVE" in s and (m := _RE_GOAL.search(s)):
                goals.append(tuple(int(x) for x in m.groups()))
                if samples:
                    samples[-1][-1] = True
            elif "panicked at" in s or s.startswith("Error:"):
                panic = panic or s[:300]
            elif s.startswith("done:"):
                done = s
            else:
                for key in ("ga_frames ", "groups (", "speed (milestone", "trial (", "human_path_adherence", "guide-m64 (", "exported ", "directives (", "directives_elig (", "handoffs (", "inverse_rejects (", "lenses (", "thompson:", "calibration"):
                    if s.startswith(key):
                        last[key] = s
    if alive:
        add("INFO", "running", f"search still running (pid in {rel(pid_path)}); findings are partial")
    elif panic:
        add("FAIL", "crashed", f"search crashed: {panic}", "python3 tools/venturi_cli.py doctor --fix   # then fix the bug in Rust, never work around it")
    elif not done:
        add("FAIL", "killed", "search.log has no `done:` line: killed or crashed without a panic message")

    # --- 2. goal / progress ---
    tl = last.get("trial (")
    if tl and tl.rstrip().endswith("best=-"):
        add("FAIL", "trial_unreached", f"trial goal never reached ({tl[:120]})",
            "python3 tools/venturi_cli.py audit-atlas <atlas> <ref.m64>   # + check --trial-goal / --guide-from/--guide-to")
    ms = [(k, int(n), int(fr), int(sv)) for k, n, fr, sv in _RE_MS.findall(last.get("speed (milestone", ""))]
    if ms and all(sv <= 0 for *_, sv in ms):
        corr = flags.get("--corridor")
        corridor_hint = (
            "tight --corridor traps new lines: retry with `--corridor off --speed-explore 0.5`, "
            "or use `--seed <trimmed_prefix>` (no --load-m64) for a structurally new route"
            if corr not in (None, "off", "0") else None
        )
        add("WARN", "zero_saved", f"0f saved on all {len(ms)} milestones: the search found nothing faster", corridor_hint)

    # --- 3. incumbent / export regression ---
    tg = flags.get("--trial-goal") if isinstance(flags.get("--trial-goal"), str) else None
    tfrom = int(flags["--trial-from"]) if isinstance(flags.get("--trial-from"), str) and flags["--trial-from"].isdigit() else 0
    sfrom = int(flags["--speed-from"]) if isinstance(flags.get("--speed-from"), str) and flags["--speed-from"].isdigit() else 0
    sto = int(flags["--speed-to"]) if isinstance(flags.get("--speed-to"), str) and flags["--speed-to"].isdigit() else 0
    trial_lo = max(tfrom, sfrom)
    base = None
    bpath = os.path.join(run_dir, "baseline.json")
    if os.path.isfile(bpath):
        with open(bpath) as f:
            base = json.load(f)
    # A pre-root_busy CLI could cache the busy arrival as a zone goal.
    stale_zone = (tg and tg.startswith("zone:") and base
                  and base.get("trial_first_hit") != base.get("trial_controllable_frame")
                  and _atlas_has_busy(atlas))
    if tg and (base is None or "trial_arrival_frame" not in base or stale_zone):
        if replay and load_m64 and os.path.isfile(load_m64):
            base = replay_summary(load_m64, rom, trial_goal=tg, trial_from=tfrom, trial_atlas=atlas,
                                  tax_from=trial_lo, tax_to=sto or None)
            base["mode"] = "trial"
    elif base is None and replay and load_m64 and os.path.isfile(load_m64):
        base = replay_summary(load_m64, rom, tax_from=trial_lo if trial_lo > 0 else None, tax_to=sto or None)
    if goals and base and base.get("mode") != "trial" and goals[0][1] < base["stars"]:
        g = goals[0]
        add("FAIL", "false_goal", f"`GOAL REACHED LIVE` promoted a {g[1]}* route ({g[0]}f) while the loaded incumbent has "
            f"{base['stars']}*: the search optimized a truncated goal (fixed in venturi ending_cell; rebuild with doctor --fix)")
    new = None
    improved = False
    if not alive:
        if not os.path.isfile(export):
            add("FAIL", "no_export", f"no export at {rel(export)} (goal not reached)")
        elif replay:
            new = replay_summary(export, rom, trial_goal=tg, trial_from=tfrom, trial_atlas=atlas,
                                 tax_from=trial_lo if (tg or trial_lo > 0) else None, tax_to=sto or None)
            want = None
            if tg and tg.startswith("stars:"):
                want = int(re.match(r"stars:(\d+)", tg).group(1))
            if want is not None and new["stars"] < want:
                add("FAIL", "export_short", f"export has {new['stars']}* < --trial-goal {want}*")
            if tg and "trial_arrival_frame" in new:
                add("INFO", "trial_endpoints", _trial_summary_line(new))
                if new["trial_first_hit"] is None and base is None:
                    add("FAIL", "trial_endpoint_unreached", f"export never reached the {tg} trial endpoint")
            if base:
                ok, msg, saved = compare_to_baseline(base, new)
                nxt = f"python3 tools/venturi_cli.py diff {rel(export)} {rel(base['file'])} --rom {rom}"
                if not ok:
                    code = ("wrong_star_mask" if "wrong_star_mask" in msg
                            else "lost_save_flags" if "lost_save_flags" in msg
                            else "false_goal" if "fall_after_star_grab" in msg
                            else "regression")
                    add("FAIL", code, msg, nxt)
                elif not saved:
                    add("WARN", "no_gain", msg)
                else:
                    improved = True
                    exp_flag = (f" --expect-stars {new['stars']}" if base.get("mode") == "trial"
                                else (" --expect-grand-star" if base.get("grand_frame") else f" --expect-stars {base['stars']}"))
                    if tg in ("grandstar", "grand-star"):
                        exp_flag += " --expect-grand-star"
                    add("PASS", "improved", msg + f" -> verify: python3 tools/venturi_cli.py verify {rel(export)} --rom {rom}{exp_flag}")
                    add("INFO", "dag_ingest",
                        "record verified win into Segment DB + Full-Game Replay DAG and sync hashmaps/packs to gdrive:sm64_rclone/",
                        f"python3 tools/venturi_cli.py gpu db-ingest -- ingest --rom {rom} --m64 {rel(export)} && "
                        f"python3 tools/venturi_cli.py gpu dag -- bootstrap --rom {rom} && "
                        "python3 tools/venturi_cli.py archive sync-db")
                base_cf = base.get("trial_cf") if base.get("mode") == "trial" else base.get("end_cf")
                new_cf = new.get("trial_cf") if base.get("mode") == "trial" else new.get("end_cf")
                if base_cf is not None and new_cf is not None and base_cf != new_cf:
                    if (base_cf & 0x4) != (new_cf & 0x4):
                        add("WARN", "cf_flip",
                            f"camera_selection_flags Mario/Lakitu bit changed (export {new_cf:#x} vs incumbent {base_cf:#x}): "
                            "skipping/toggling a pause-menu camera flip will desync downstream visits!",
                            f"preserve cf&4={base_cf & 4:#x} or explicitly close downstream cf&4={new_cf & 4:#x} visits")
                    else:
                        add("INFO", "cf_bit0_diff",
                            f"camera_selection_flags transient bit differs (export {new_cf:#x} vs incumbent {base_cf:#x}, "
                            f"Mario/Lakitu bit cf&4={new_cf & 4:#x} preserved — verify cf in hub after exit)")
            else:
                add("INFO", "export", f"export {rel(export)}: {new['stars']}*, {new['inputs']} inputs, "
                    f"grand star {'f' + str(new['grand_frame']) if new['grand_frame'] else 'no'}")
            if (
                new.get("end_action") == ACT_FALL_AFTER_STAR_GRAB
                and base is None
                and not any(x["code"] == "false_goal" for x in out)
            ):
                add("WARN", "false_goal",
                    "export ends in FALL_AFTER_STAR_GRAB (0x00001904): verify exit/controllable frame before claiming a gain")
    tax = (new or {}).get("cutscene_tax") or (base or {}).get("cutscene_tax")
    if tax and tax.get("total", 0) > 0:
        tax_ratio = tax["cutscene"] / tax["total"]
        tax_lvl = "WARN" if (tax["cutscene"] > 0 and (tax_ratio >= 0.40 or (not improved and base is not None))) else "INFO"
        add(tax_lvl, "cutscene_tax", format_cutscene_tax(tax))

    # --- 4. directives (run/stats.json) ---
    stats_path = os.path.join(run_dir, "run", "stats.json")
    stats = {}
    if os.path.isfile(stats_path):
        with open(stats_path) as f:
            stats = json.load(f)
    _velocity(samples, add)
    _qd_telemetry(stats, last, add)
    kinds = stats.get("ga", {}).get("kinds", {})
    proactive_tech = (
        "Tech::SquishCancel", "Tech::SafeLand", "WallKick::Redirect",
        "WallKick::Chain", "Tech::BrakingHsg", "Tech::PoleRedirect",
        "Tech::BooOverlap", "Tech::ShellRejump", "Swim::Breaststroke",
    )
    if kinds:
        ranked = sorted(
            ((n, v) for n, v in kinds.items() if v.get("tried", 0) > 0),
            key=lambda kv: (-kv[1].get("tried", 0), -(kv[1].get("added", 0) + kv[1].get("improved", 0)), kv[0]),
        )
        shown = list(ranked[:10])
        shown_names = {n for n, _ in shown}
        for tech in proactive_tech:
            if tech in kinds and kinds[tech].get("tried", 0) > 0 and tech not in shown_names:
                shown.append((tech, kinds[tech]))
        if shown:
            summary = " ".join(
                f"{n}:{v.get('tried', 0)}/{v.get('met', 0)}/+{v.get('added', 0) + v.get('improved', 0)}"
                for n, v in shown
            )
            add("INFO", "directives_top", summary, data=dict(ranked))
    elif last.get("directives ("):
        add("INFO", "directives_top", last["directives ("].split(":", 1)[-1].strip())
    highlighted = str(flags.get("--only-kinds", "")).split(",")
    observed = _directive_telemetry(stats.get("ga", {}), last, add, highlighted)
    broken = sorted(((n, v["tried"]) for n, v in observed.items() if v.get("tried", 0) >= 20 and v.get("met", 0) == 0),
                    key=lambda x: -x[1])
    loaded_improvement = load_m64 is not None and improved
    if broken:
        # A replay-confirmed gain on a loaded route can come from the route GA
        # even when a registry directive completes none of its attempts.
        next_cmd = None if loaded_improvement else (
            "fix the Directive or drop it via the atlas `exclude_directives` / `directive_weights` (skill venturi-directives-eta)"
        )
        add("INFO" if loaded_improvement else "WARN", "broken_directives", f"{len(broken)} directive(s) tried>=20 met=0: "
            + ", ".join(f"{n}({t})" for n, t in broken[:8]), next_cmd)
    tot_f = sum(v.get("frames", 0) for v in kinds.values())
    tot_i = sum(v.get("improved", 0) for v in kinds.values())
    if tot_f:
        n, v = max(kinds.items(), key=lambda kv: kv[1].get("frames", 0))
        share = v["frames"] / tot_f
        rate, avg = v.get("improved", 0) / max(v["frames"], 1), tot_i / tot_f
        if share > 0.65 and rate < 0.5 * avg:
            add("WARN", "bandit_hijack", f"{n} took {share:.0%} of GA frames with {rate / max(avg, 1e-12):.2f}x the average "
                "yield: it starves every other directive", "lower its `directive_weights` or add a `directive_rules` lane")

    # --- 4b. live lens telemetry & bloat check (stats.json / search.log) ---
    lens_rows = stats.get("lens_telemetry") if isinstance(stats.get("lens_telemetry"), list) else []
    if not lens_rows and last.get("lenses ("):
        raw_ll = last["lenses ("].split(":", 1)[-1].strip()
        for nm, c_s, h_s, v_s in _RE_LENS_ITEM.findall(raw_ll):
            lens_rows.append({
                "name": nm,
                "kind": "RngLens" if h_s != "" else "",
                "cells": int(c_s),
                "target_hits": int(h_s) if h_s != "" else 0,
                "distinct_vals": int(v_s),
            })
    if lens_rows:
        top_ll = " ".join(
            (f"{r['name']}:{r['cells']}c/{r.get('target_hits', 0)}h/{r['distinct_vals']}v"
             if r.get("kind") == "RngLens"
             else f"{r['name']}:{r['cells']}c/{r['distinct_vals']}v")
            for r in lens_rows[:8]
        )
        add("INFO", "lenses_top", top_ll)
    if last.get("thompson:"):
        add("INFO", "thompson", last["thompson:"].split(":", 1)[-1].strip())
    if last.get("calibration"):
        add("INFO", "calibration", last["calibration"].split(":", 1)[-1].strip())
    if lens_rows:
        total_cells = stats.get("cells") or (samples[-1][1] if samples else 0)
        bloat_hits = []
        rng_zero_hits = []
        rng_targets_configured = set()
        if atlas and os.path.isfile(atlas):
            try:
                with open(atlas) as _af:
                    _adoc = json.load(_af)
                _stk = [_adoc.get("atlas", _adoc)]
                while _stk:
                    _nd = _stk.pop()
                    if isinstance(_nd, dict):
                        if _nd.get("kind") == "RngLens" and (
                            _nd.get("target_seeds") or _nd.get("target_seeds_file") or _nd.get("target_gt_mods")
                        ):
                            rng_targets_configured.add(_nd.get("name") or "")
                        _stk.extend(_nd.get("children", []))
            except Exception:
                pass
        for r in lens_rows:
            nm, kind = r.get("name", "?"), r.get("kind", "")
            cells, vals, hits = int(r.get("cells", 0)), int(r.get("distinct_vals", 0)), int(r.get("target_hits", 0))
            share = (cells / total_cells) if total_cells else 0.0
            if kind == "PhaseLens" and vals > 16:
                bloat_hits.append(f"{nm}(PhaseLens {vals}v/{cells}c — set grid_log2=0, yaw_sectors=0)")
            elif kind == "RngLens" and vals > 24:
                bloat_hits.append(f"{nm}(RngLens {vals}v/{cells}c — cap rng_buckets*gt_mod<=24)")
            elif cells >= 500 and share > 0.40:
                # AGENTS.md: ANY non-Stage lens at >40% of cells is bloat,
                # regardless of how few distinct values it has (e.g. a 16v
                # RngLens holding 82% of a visit's cells with 0 target hits).
                bloat_hits.append(f"{nm}({vals}v, {share:.0%} of {total_cells} cells)")
            if kind == "RngLens" and cells >= 500 and hits == 0 and nm in rng_targets_configured:
                rng_zero_hits.append(f"{nm}({cells}c/0h/{vals}v)")
        audit_ref = rel(load_m64) if load_m64 else "<ref.m64>"
        audit_atl = rel(atlas) if atlas else f"engine/atlases/star120_{rom}.json"
        if bloat_hits:
            add("WARN", "lens_bloat",
                "Lens bucket explosion detected: " + "; ".join(bloat_hits[:4]),
                f"python3 tools/venturi_cli.py audit-atlas {audit_atl} {audit_ref} --rom {rom}   # trim buckets/scope before re-running")
        if rng_zero_hits:
            add("WARN", "rng_lens_zero_hits",
                "Pinned RngLens(es) hit 0 target seeds: " + ", ".join(rng_zero_hits[:4])
                + " (check pre-painting scope / target_seeds_file / Rng::Toggle)",
                f"python3 tools/venturi_cli.py audit-atlas {audit_atl} {audit_ref} --rom {rom}")

    # --- 5. stalled stages ---
    trial_hi = sto if sto > 0 else (base.get("trial_first_hit") if (base and base.get("mode") == "trial") else (new["inputs"] if (tg and new) else None))
    groups = stats.get("groups", [])
    group_bf = {g["name"]: g.get("best_frames") for g in groups if "name" in g}
    stalled = [g for g in groups if g.get("visits", 0) >= 2000 and g.get("succ", 0) / g["visits"] < 0.02]
    gl = [(n, int(c), int(e), int(p)) for n, c, e, p in _RE_GROUP.findall(last.get("groups (", ""))]
    if gl:
        exps = sorted(e for _, _, e, _ in gl)
        med = exps[len(exps) // 2]
        stalled_names = {g["name"] for g in stalled}
        stalled += [{"name": n, "visits": e, "succ": 0, "best_frames": group_bf.get(n)} for n, _, e, p in gl
                    if p == 0 and e >= max(500, 5 * med) and n not in stalled_names]
    if tg is not None or trial_lo > 0:
        stalled = [g for g in stalled
                   if g.get("best_frames") is None
                   or (g["best_frames"] >= trial_lo and (trial_hi is None or g["best_frames"] <= trial_hi))]
    for g in stalled[:5]:
        bf = g.get("best_frames")
        if bf is None and loaded_improvement and (tg or trial_lo > 0):
            add("INFO", "stalled_stage", f"Stage {g['name']}: {g['visits']:.0f} expansions, ~0% progress (frame unavailable)")
            continue
        insp_f = max(bf, trial_lo) if bf is not None else "<F>"
        add("WARN", "stalled_stage", f"Stage {g['name']}: {g['visits']:.0f} expansions, ~0% progress",
            f"python3 tools/venturi_cli.py inspect {rel(export if os.path.isfile(export) else (load_m64 or '<best.m64>'))} "
            f"--rom {rom} --frames {insp_f} --objects --radius 5000")

    # --- 6. guide adherence ---
    if "--guide-m64" in flags:
        al = last.get("human_path_adherence") or last.get("guide-m64 (")
        m = _RE_ADH.search(al or "")
        if m and float(m.group(1)) < 15.0:
            add("FAIL", "low_adherence", f"guide adherence within_500u={m.group(1)}% < 15%: the archive is not following the guide",
                "wrong slice? look up the visit's US frames: python3 tools/venturi_cli.py status --visit V0xx "
                "(--guide-from/--guide-to are GUIDE-movie frames)")
        elif m:
            add("PASS", "adherence", f"guide adherence within_500u={m.group(1)}%")
        if goals:
            add("INFO", "promoted", "the run was promoted to the solved regime, so guide adherence was no longer logged")

    # --- 7. where to look ---
    ms_win = [m for m in ms if m[2] >= trial_lo and (trial_hi is None or m[2] <= trial_hi)] if (tg or trial_lo > 0) else ms
    if ms_win:
        k, n, fr, _ = ms_win[-1]
        tgt = export if os.path.isfile(export) else load_m64
        if tgt:
            f0 = max(fr - 30, trial_lo, 0)
            add("INFO", "inspect", f"furthest milestone {k} {n} at f{fr}",
                f"python3 tools/venturi_cli.py inspect {rel(tgt)} --rom {rom} --frames {f0},{fr} --objects --radius 5000")
    elif (tg or trial_lo > 0) and (export if os.path.isfile(export) else load_m64):
        tgt = export if os.path.isfile(export) else load_m64
        fr = (new.get("trial_first_hit") if new else None) or (new["inputs"] if new else None) or trial_lo
        last_frame = new["inputs"] if new else _m64_inputs(tgt)
        fr = max(fr, trial_lo)
        if last_frame is not None:
            fr = min(fr, last_frame)
        f0 = min(fr, max(fr - 30, trial_lo, 0))
        message = f"export ends at f{fr}, before trial start f{trial_lo}" if fr < trial_lo else f"trial window end at f{fr}"
        add("INFO", "inspect", message,
            f"python3 tools/venturi_cli.py inspect {rel(tgt)} --rom {rom} --frames {f0},{fr} --objects --radius 5000")
    return out


def _brief_handoffs(data):
    total = data["expansions"]
    edges = []
    for a, n in data["done"].items():
        for b, hits in data["targets"].get(a, {}).items():
            special = b.startswith(("Inverse::", "Pause::", "Tech::"))
            if special or data["eligible"].get(b, total) * 2 < total:
                edges.append((not special, -hits, f"{a}->{b}={hits}/{n}"))
    return [edge for _, _, edge in sorted(edges)]


def _finding_text(f, verbose):
    code, msg = f["code"], f["msg"]
    if verbose:
        if code == "directives_top" and "data" in f:
            return " ".join(f"{n}:{v['tried']}/{v.get('met', 0)}/+{v.get('added', 0) + v.get('improved', 0)}"
                            for n, v in f["data"].items())
        return msg
    if code == "calibration":
        return ""
    if code == "thompson":
        return "win=" + msg.split("win=", 1)[1].partition("|")[0].strip() if "win=" in msg else msg
    if code == "handoffs":
        rows = _brief_handoffs(f["data"])
    elif code in ("directives_elig", "directives_top", "inverse_rejects", "frame_share", "lineage_top"):
        rows = msg.split()
    else:
        return msg
    limit = 5
    return " ".join(rows[:limit]) + (f" … (+{len(rows)-limit}, use -v)" if len(rows) > limit else "")


def cmd_diagnose(args):
    findings = diagnose_run(args.run_dir, replay=not args.no_replay)
    worst = max((("PASS", "INFO", "WARN", "FAIL").index(f["level"]) for f in findings), default=0)
    verdict = ("OK", "OK", "WARN", "FAIL")[worst]
    lines = [f"DIAGNOSE {args.run_dir}"]
    for f in findings:
        message = _finding_text(f, getattr(args, "verbose", False))
        if message:
            lines.append(f"  {f['level']:<4} {f['code']:<18} {message}")
        if f["next"]:
            lines.append(f"       NEXT: {f['next']}")
    lines.append(f"RESULT {verdict}")
    emit(args, {"run_dir": args.run_dir, "result": verdict, "findings": findings}, lines)
    return {"OK": 0, "WARN": 1, "FAIL": 2}[verdict]


def _guide_replay_rom(path, target_rom):
    if path is None:
        return target_rom
    low = str(path).lower()
    if low in ROM_FILE:
        return low
    for tag, known in ROM_FILE.items():
        if os.path.realpath(path) == os.path.realpath(known):
            return tag
    with open(path, "rb") as fp:
        header = fp.read(0x40)
    if len(header) == 0x40 and header[:4] == b"\x80\x37\x12\x40":
        if tag := COUNTRY_TO_ROM.get(header[0x3E]):
            return tag
    raise CliError(f"cannot infer a replay ROM from --guide-rom {path}")


def _prepare_guide(extra, target_rom, seed):
    # Resolve shorthand `--guide-rom jp|us` aliases to real ROM paths in-place.
    for i, tok in enumerate(extra):
        if tok == "--guide-rom" and i + 1 < len(extra) and extra[i + 1].lower() in ROM_FILE:
            extra[i + 1] = ROM_FILE[extra[i + 1].lower()]
        elif tok.startswith("--guide-rom="):
            v = tok.split("=", 1)[1].lower()
            if v in ROM_FILE:
                extra[i] = f"--guide-rom={ROM_FILE[v]}"
    flags = _cmd_flags(shlex.join(extra))
    guide = flags.get("--guide-m64")
    if not isinstance(guide, str) or not os.path.isfile(guide):
        return
    guide_path = flags.get("--guide-rom")
    guide_from = flags.get("--guide-from")
    if guide_path is None or (seed and isinstance(guide_from, str)):
        header, pads = read_m64(guide)
        info = header_info(header, len(pads))
        header_rom = info["rom_by_crc"] or info["rom_by_country"]
        if guide_path is None and header_rom and header_rom != target_rom and os.path.isfile(ROM_FILE[header_rom]):
            guide_path = ROM_FILE[header_rom]
            extra += ["--guide-rom", guide_path]
            print(f"[venturi_cli] Auto-adding --guide-rom {guide_path} "
                  f"(guide is {header_rom.upper()}, target is {target_rom.upper()}).", file=sys.stderr)
    if not seed or not isinstance(guide_from, str):
        return
    try:
        # The native guide retains records for input indices >= guide_from.
        # The first record is the state after that input.
        first = int(guide_from) + 1
        if not 1 <= first <= len(pads):
            return  # native validation reports invalid guide windows
        _, seed_pads = read_m64(seed)
        seed_emu = Emu(target_rom)
        seed_emu.run_to(seed_pads, len(seed_pads))
        guide_emu = Emu(_guide_replay_rom(guide_path, target_rom))
        guide_emu.run_to(pads, first)
        distance = math.dist(seed_emu.st.pos, guide_emu.st.pos)
        if distance > 2000:
            a, b = seed_emu.st, guide_emu.st
            print(f"[venturi_cli] WARN: guide start (L{b.level}A{b.area} f{first}, --guide-from {guide_from}) "
                  f"is {distance:.0f}u from the seed endpoint (L{a.level}A{a.area} f{len(seed_pads)}). "
                  "Check the guide slice and ROM before searching.", file=sys.stderr)
    except (ValueError, TypeError, CliError, OSError, RuntimeError) as exc:
        print(f"[venturi_cli] WARN: could not compare the guide start and seed endpoint: {exc}", file=sys.stderr)


def _check_stickless_export(path, start, forbid, hold):
    _, pads = read_m64(path)
    if not 0 <= start <= len(pads):
        raise CliError(f"--trial-from {start} outside export of {len(pads)} inputs")
    for i in range(start, len(pads)):
        buttons, x, y = pads[i]
        if x or y or buttons & forbid or buttons & hold != hold:
            raise CliError(f"Illegal export input at index {i}: stick=({x},{y}) buttons={buttons:#06x}")


def cmd_run(args):
    """Bounded atlas_search launcher: freshness check, atlas lint, ROM match, duration guard, auto-verify."""
    atlas = args.atlas
    if not os.path.isfile(atlas):
        raise CliError(f"atlas not found: {atlas}")
    mins = args.minutes
    if mins <= 0:
        raise CliError("minutes must be > 0")
    if mins > BLIND_RUN_CAP_MIN and not args.allow_long:
        raise CliError(
            f"Refusing blind {mins}m run without --allow-long (cap is {BLIND_RUN_CAP_MIN}m, see AGENTS.md).\n"
            f"WHY: Unattended >{BLIND_RUN_CAP_MIN}m runs burn hours on broken configs/unreached goals.\n"
            "FIX: Run 5-15m first, inspect the result (best=-? 0f saved? -> diagnose, don't relaunch),\n"
            "     then pass --allow-long only once progress is proven."
        )

    # 0. Search parameters become NATIVE atlas_search flags (never env vars: env vars swallow
    #    typos, leak across shells and hide from --help).
    native = []
    _default_trial_from_to_speed_from(args)
    if args.trial_from is not None:
        if args.trial_from < 0:
            raise CliError("--trial-from must be a frame >= 0")
        native += ["--trial-from", str(args.trial_from)]
    trial = None
    if args.trial_goal is not None:
        trial = _parse_trial_goal(args.trial_goal)
        native += ["--trial-goal", args.trial_goal]
        if trial["kind"] == "grandstar":
            if args.expect_stars is None:
                args.expect_stars = 120
            args.expect_grand_star = True
    expect_save_flags_mask = _parse_save_flags(getattr(args, "expect_save_flags", None))
    if args.speed_from is not None:
        if args.speed_from < 0:
            raise CliError("--speed-from must be a frame >= 0")
        if not (args.load_m64 or args.load_run):
            sys.stderr.write("[venturi_cli] WARN: --speed-from only matters when optimizing a loaded route "
                             "(--load-m64 / --load-run).\n")
        native += ["--speed-from", str(args.speed_from)]
    if args.rng_targets is not None:
        native += ["--rng-targets", _parse_rng_targets(args.rng_targets)]
    forbid_mask = _parse_button_mask("--forbid-buttons", args.forbid_buttons) if getattr(args, "forbid_buttons", None) is not None else 0
    hold_mask = _parse_button_mask("--hold-buttons", args.hold_buttons) if getattr(args, "hold_buttons", None) is not None else 0
    if args.forbid_stick:
        native.append("--forbid-stick")
    if forbid_mask & hold_mask:
        raise CliError(f"--forbid-buttons (0x{forbid_mask:04x}) and --hold-buttons (0x{hold_mask:04x}) overlap on 0x{forbid_mask & hold_mask:04x}")
    if getattr(args, "forbid_buttons", None) is not None:
        native += ["--forbid-buttons", f"0x{forbid_mask:04x}"]
    if getattr(args, "hold_buttons", None) is not None:
        native += ["--hold-buttons", f"0x{hold_mask:04x}"]
    if args.seed and not args.load_m64 and not args.load_run and not args.trial_goal:
        sys.stderr.write(
            "[venturi_cli] WARN: --seed without --trial-goal: the search has no explicit finish line for this\n"
            "  segment. For a single visit pass e.g. --trial-from <seed_len> --trial-goal stars:<N>@6.1.\n"
        )

    # Resolve guide and seed alignment before checking or rebuilding binaries.
    rom_tag = args.rom
    custom_rom_file = getattr(args, "rom_file", None)
    if custom_rom_file:
        if not os.path.isfile(custom_rom_file):
            raise CliError(f"--rom-file not found: {custom_rom_file}")
        rom_path = os.path.abspath(custom_rom_file)
    else:
        rom_path = ROM_FILE[rom_tag]
    wasm_override = getattr(args, "wasm_override", None)
    if wasm_override and not os.path.isfile(wasm_override):
        raise CliError(f"--wasm-override not found: {wasm_override}")
    extra = list(args.extra)
    if extra and extra[0] == "--":
        extra = extra[1:]
    owned = sorted(f for f in WRAPPER_OWNED_FLAGS if f in extra)
    if owned:
        raise CliError(
            f"{', '.join(owned)} after the bare `--` would duplicate a flag this wrapper already passes.\n"
            f"FIX: pass {', '.join(owned)} as venturi_cli.py run options (before `--`), e.g. --trial-from 23478."
        )

    _prepare_guide(extra, rom_tag, args.seed)

    du = shutil.disk_usage(BASE_DIR)
    free_gb = du.free / (1024 ** 3)
    if free_gb < 15.0:
        raise CliError(f"Only {free_gb:.1f} GB disk free (<15 GB guard). Clean old runs/*/run dirs first.")

    # 1. Binary freshness guard (auto-rebuild unless --no-rebuild)
    stale = [b for b in ("atlas_search", "atlas_audit") if check_binary_freshness(b)["stale"]]
    if stale:
        if args.no_rebuild:
            raise CliError(f"Stale release binaries {stale}. Run `venturi_cli.py doctor --fix` or drop --no-rebuild.")
        rebuild_release_bins(stale)

    # 2. Validate atlas + ROM version match before burning CPU
    try:
        with open(atlas) as af:
            atlas_doc = json.load(af)
    except json.JSONDecodeError as e:
        raise CliError(f"Atlas JSON syntax error in {atlas}: {e}")
    atlas_version = str(atlas_doc.get("version") or "").strip().lower() if isinstance(atlas_doc, dict) else ""
    if atlas_version in ("jp", "us") and atlas_version != rom_tag:
        raise CliError(
            f"Atlas ROM mismatch: {atlas} has version='{atlas_version}', but --rom is '{rom_tag}'.\n"
            f"WHY: JP and US have different pre-painting RngLens target_seeds, star orders, and physics.\n"
            f"FIX: Use a ROM-matched atlas (e.g. engine/atlases/star120_{rom_tag}.json) or update \"version\": \"{rom_tag}\"."
        )
    audit_bin = os.path.join(BASE_DIR, "target", "release", "atlas_audit")
    val = subprocess.run([audit_bin, "validate", atlas], cwd=BASE_DIR, capture_output=True, text=True)
    if val.returncode != 0:
        raise CliError(f"Atlas validation FAILED for {atlas}:\n{val.stdout}\n{val.stderr}")

    # 3. Warn on active competing searches & empty RngLens target_seeds
    procs = _list_running_searches()
    if procs:
        sys.stderr.write(f"[venturi_cli] WARN: {len(procs)} atlas_search/venturi-p2p process(es) already running:\n")
        for p in procs:
            sys.stderr.write(f"  pid={p['pid']} cpu={p['pcpu']}% rss={p['rss_mb']}MB :: {p['cmd'][:110]}\n")

    lenses = _scan_atlas_rng_lens_levels(atlas)
    if lenses:
        hub = [l for l in lenses if l[1] in HUB_LEVELS]
        in_level = [l for l in lenses if l[1] not in HUB_LEVELS]
        targeted = [l for l in lenses if l[2] > 0]
        if not targeted:
            sys.stderr.write(
                f"[venturi_cli] WARN: {atlas} has {len(lenses)} Rngspatial Lenses "
                f"({len(hub)} pre-painting/hub, {len(in_level)} in-level) and ALL have empty target_seeds.\n"
                "  For RNG-pinned visits, use the seed observed at the hub checkpoint in a hub lens.\n"
                "  Use course-entry seeds in lenses at the corresponding course checkpoint.\n"
                "  See docs/RNG_LENS_GUIDE.md for measuring the RNG calls between checkpoints.\n"
                "  NOTE: --rng-targets only drives the Rng::Toggle directive; it does\n"
                "  NOT fill RngLens target_seeds (those live in the atlas JSON).\n"
            )
        elif not any(l[1] in HUB_LEVELS for l in targeted):
            sys.stderr.write(
                f"[venturi_cli] WARN: target_seeds are only set on in-level RngLens "
                f"({', '.join(l[0] for l in targeted)}). For pre-warp bucketing, add a hub lens\n"
                "  with seeds observed at its own checkpoint (docs/RNG_LENS_GUIDE.md).\n"
            )

    out_dir = args.out
    export_m64 = args.export_m64 or os.path.join(out_dir, "best.m64")

    search_bin = os.path.join(BASE_DIR, "target", "release", "atlas_search")
    cmd = [
        search_bin, atlas, "--minutes", str(mins), "--rng-seed", str(args.rng_seed),
        "--rom", rom_path,
        "--threads", str(args.threads),
        "--save-budget-mb", str(args.save_budget_mb),
        "--out", os.path.join(out_dir, "run"),
        "--export-m64", export_m64,
    ]
    if args.seed:
        cmd += ["--seed", args.seed]
    if args.load_m64:
        cmd += ["--load-m64", args.load_m64]
    for lr in (args.load_run or []):
        if lr.startswith(f"{GDRIVE_REMOTE_NAME}:") and not args.dry_run:
            cache_dir = os.path.join(BASE_DIR, "runs", ".cloud_cache", re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.basename(lr)))
            sys.stderr.write(f"[venturi_cli] Pulling --load-run from cloud archive {lr} -> {cache_dir}\n")
            _archive_pull_sync(lr, cache_dir)
            # Locate extracted run/ dir (either <cache_dir>/run or <cache_dir>/*/run or <cache_dir>/*)
            found = None
            for root_d, dirs, files in os.walk(cache_dir):
                if "cells.jsonl" in files or "cells.bin" in files:
                    found = root_d
                    break
            lr = found or cache_dir
        cmd += ["--load-run", lr]
    for manifest in args.transplant_run:
        cmd += ["--transplant-run", os.path.abspath(manifest)]
    cmd += native
    cmd += extra

    # Child env: strip every inherited OSS_* / VENTURI_* / OBRRT_* knob except the host settings in
    # CHILD_ENV_ALLOW, so a stale `export OSS_CORRIDOR=...` from an earlier shell can never leak in.
    child_env, stripped = child_env_for_search(os.environ)
    if wasm_override:
        child_env["VENTURI_WASM_OVERRIDE"] = os.path.abspath(wasm_override)
    if stripped:
        sys.stderr.write(
            f"[venturi_cli] WARN: stripped inherited env var(s) {', '.join(stripped)} from the search.\n"
            "  Search parameters are native flags now (see `atlas_search --help`, pass them after `--`).\n"
        )
    if getattr(args, "no_gpu", False):
        child_env.pop("OSS_GPU_SIDECAR", None)
    else:
        gpu_addr = child_env.get("OSS_GPU_SIDECAR") or GPU_SIDECAR_ADDR
        up, resolved_addr, gpu_note = _ensure_gpu_sidecar(gpu_addr, auto_start=not args.dry_run)
        if up:
            child_env["OSS_GPU_SIDECAR"] = resolved_addr
            if gpu_note:
                sys.stderr.write(f"[venturi_cli] GPU sidecar {resolved_addr} {gpu_note}; auto-linked.\n")
        elif args.dry_run and os.path.isfile(GPU_VENV_PY) and os.path.isfile(GPU_SIDECAR_SCRIPT):
            child_env["OSS_GPU_SIDECAR"] = resolved_addr
            sys.stderr.write(f"[venturi_cli] NOTE: GPU sidecar {resolved_addr} is down now; will auto-start on real launch.\n")
        else:
            sys.stderr.write(f"[venturi_cli] WARN: GPU sidecar {resolved_addr} unavailable ({gpu_note}); continuing CPU-only.\n")
    knob_keys = sorted(k for k in child_env if k in CHILD_ENV_ALLOW)
    env_prefix = " ".join(f"{k}={shlex.quote(child_env[k])}" for k in knob_keys)
    cmd_line = (env_prefix + " " if env_prefix else "") + " ".join(shlex.quote(c) for c in cmd)

    if args.dry_run:
        print("DRY RUN (all checks passed; nothing launched):")
        print(cmd_line)
        return 0

    if os.path.exists(os.path.join(out_dir, "run")) and not args.load_run:
        raise CliError(
            f"{out_dir}/run already exists. Refusing to mix two searches in one directory.\n"
            f"FIX: pick a new --out, or resume it with --load-run {out_dir}/run --out <new_dir>."
        )
    os.makedirs(out_dir, exist_ok=True)
    # Incumbent baseline: replay --load-m64 once so the export can never silently regress
    # (fewer stars / lost Grand Star / slower), even when --expect-* flags were forgotten.
    baseline = None
    if args.load_m64:
        if args.trial_goal:
            baseline = replay_summary(args.load_m64, rom_tag, trial_goal=args.trial_goal, trial_from=args.trial_from or 0, trial_atlas=atlas,
                                      tax_from=max(args.trial_from or 0, args.speed_from or 0))
            _validate_trial_goal_vs_baseline(trial, baseline, args.trial_from or 0, args.trial_goal)
            baseline["mode"] = "trial"
            with open(os.path.join(out_dir, "baseline.json"), "w") as f:
                json.dump(baseline, f)
            if args.expect_stars is None and args.trial_goal.startswith("stars:"):
                args.expect_stars = int(re.match(r"stars:(\d+)", args.trial_goal).group(1))
            tax_note = f" | {format_cutscene_tax(baseline['cutscene_tax'])}" if baseline.get("cutscene_tax") else ""
            sys.stderr.write(
                f"[venturi_cli] Incumbent {args.load_m64} @ {args.trial_goal}: "
                f"{_trial_summary_line(baseline)}{tax_note}. The export must match star masks and reach the goal at least as fast.\n"
            )
        else:
            baseline = replay_summary(args.load_m64, rom_tag)
            with open(os.path.join(out_dir, "baseline.json"), "w") as f:
                json.dump(baseline, f)
            if args.expect_stars is None:
                args.expect_stars = baseline["stars"]
            if baseline["grand_frame"]:
                args.expect_grand_star = True
            sys.stderr.write(
                f"[venturi_cli] Incumbent {args.load_m64}: {baseline['stars']}* / {baseline['inputs']} inputs, Grand Star "
                f"{'f' + str(baseline['grand_frame']) if baseline['grand_frame'] else 'no'} -> export must not regress.\n"
            )
    with open(os.path.join(out_dir, "cmd.txt"), "w") as f:
        f.write(cmd_line + "\n")

    log_path = os.path.join(out_dir, "search.log")
    pid_path = os.path.join(out_dir, "search.pid")
    sys.stderr.write(f"[venturi_cli] Running ({mins}m, {args.threads}t, rom={rom_tag}): {cmd_line}\n")
    sys.stderr.write(f"[venturi_cli] Log: {log_path} | PID file: {pid_path}\n")

    with open(log_path, "wb") as lf:
        # --background: own session so closing the calling shell (SIGHUP) cannot kill the search.
        proc = subprocess.Popen(cmd, cwd=BASE_DIR, stdout=lf, stderr=subprocess.STDOUT, env=child_env,
                                start_new_session=bool(args.background))
        with open(pid_path, "w") as pf:
            pf.write(f"{proc.pid}\n")
        if args.background:
            print(f"LAUNCHED pid={proc.pid} log={log_path} export={export_m64}")
            print(f"NEXT: python3 tools/venturi_cli.py diagnose {out_dir}   # while running or after it ends")
            return 0
        rc = proc.wait()

    if rc != 0:
        tail = open(log_path, errors="replace").read()[-1200:]
        raise CliError(f"atlas_search exited with code {rc}!\n--- log tail ---\n{tail}\n"
                       f"NEXT: python3 tools/venturi_cli.py diagnose {out_dir}")

    # 5. Auto-verify exported .m64 from Frame 0
    if os.path.isfile(export_m64):
        if args.forbid_stick:
            _check_stickless_export(export_m64, args.trial_from or 0, forbid_mask, hold_mask)
        if custom_rom_file:
            sys.stderr.write(
                f"[venturi_cli] Custom --rom-file export written: {export_m64} "
                f"(skipping retail {rom_tag.upper()} auto-verify; verify against {rom_path}).\n"
            )
            sys.stderr.write(f"[venturi_cli] NEXT: python3 tools/venturi_cli.py diagnose {out_dir}\n")
            return 0
        v_args = [sys.executable, os.path.abspath(__file__), "verify", export_m64, "--rom", rom_tag]
        if args.expect_stars is not None:
            v_args += ["--expect-stars", str(args.expect_stars)]
        if args.expect_grand_star:
            v_args += ["--expect-grand-star"]
        if expect_save_flags_mask is not None:
            v_args += ["--expect-save-flags", f"{expect_save_flags_mask:#010x}"]
        sys.stderr.write(f"[venturi_cli] Verifying export from Frame 0: {export_m64}\n")
        vrc = subprocess.call(v_args, cwd=BASE_DIR)
        if baseline is not None or args.trial_goal:
            new_sum = replay_summary(export_m64, rom_tag, trial_goal=args.trial_goal, trial_from=args.trial_from or 0, trial_atlas=atlas,
                                     tax_from=max(args.trial_from or 0, args.speed_from or 0))
            if expect_save_flags_mask is not None:
                got_sf = new_sum.get("trial_save_flags") if args.trial_goal else new_sum.get("save_flags")
                if got_sf is None or (got_sf & expect_save_flags_mask) != expect_save_flags_mask:
                    missing = expect_save_flags_mask & ~(got_sf or 0)
                    sys.stderr.write(
                        f"[venturi_cli] FAIL --expect-save-flags: missing {','.join(_save_flag_names(missing))} "
                        f"(got {got_sf or 0:#010x}, want {expect_save_flags_mask:#010x})\n"
                    )
                    vrc = vrc or 1
            if args.trial_goal:
                sys.stderr.write(f"[venturi_cli] Trial replay {_trial_summary_line(new_sum)}\n")
                if new_sum["trial_first_hit"] is None:
                    vrc = vrc or 1
            if baseline is not None:
                ok, msg, _ = compare_to_baseline(baseline, new_sum)
                sys.stderr.write(f"[venturi_cli] {'PASS' if ok else 'FAIL'} vs incumbent: {msg}\n")
                vrc = vrc or (0 if ok else 1)
        # Seamless cloud archive: auto-archive verified wins (or explicit --archive-run) to gdrive:sm64_rclone/replays/runs/ in background.
        if not getattr(args, "no_archive", False) and (getattr(args, "archive_run", False) or vrc == 0):
            tag = f"{rom_tag}_{os.path.basename(os.path.abspath(out_dir))}"
            if _spawn_bg_archive(["push", out_dir, "--subdir", "replays/runs", "--tag", tag]):
                sys.stderr.write(f"[venturi_cli] Auto-archiving {out_dir} -> {GDRIVE_ARCHIVE_ROOT}/replays/runs/{tag}.tar.* (background)\n")
        sys.stderr.write(f"[venturi_cli] NEXT: python3 tools/venturi_cli.py diagnose {out_dir}\n")
        return vrc
    sys.stderr.write(f"[venturi_cli] Finished cleanly, but no export written at {export_m64} (goal not reached).\n")
    sys.stderr.write(f"[venturi_cli] NEXT: python3 tools/venturi_cli.py diagnose {out_dir}\n")
    return 1


# ---------------------------------------------------------------------------------------------
# plan-route: 3-Level Nested SCC Condensation DAG & Mod-64 Phase-Shift Planner
# ---------------------------------------------------------------------------------------------

_COURSE_FLOOR_MAP = {
    4: "Lobby", 5: "Lobby", 9: "Lobby", 12: "Lobby", 17: "Lobby", 18: "Lobby",
    20: "Lobby", 24: "Lobby", 27: "Lobby", 29: "Lobby", 30: "Lobby",
    7: "Basement", 8: "Basement", 19: "Basement", 22: "Basement", 23: "Basement",
    28: "Basement", 33: "Basement",
    10: "Upstairs", 11: "Upstairs", 13: "Upstairs", 36: "Upstairs",
    14: "Tippy", 15: "Tippy", 21: "Tippy", 31: "Tippy", 34: "Tippy",
}
_COURSE_LEVEL_MAP = {
    "BBH": 4, "CCM": 5, "HMC": 7, "SSL": 8, "BOB": 9, "SL": 10, "WDW": 11,
    "JRB": 12, "THI": 13, "TTC": 14, "RR": 15, "BITDW": 17, "VCUTM": 18,
    "BITFS": 19, "SA": 20, "BITS": 21, "LLL": 22, "DDD": 23, "WF": 24,
    "PSS": 27, "COTMC": 28, "TOTWC": 29, "WMOTR": 31, "TTM": 36,
}


def _tarjan_scc(n, adj):
    """Exact Tarjan SCC + topological condensation DAG (sources first)."""
    index = [0]
    indices = [-1] * n
    lowlink = [0] * n
    on_stack = [False] * n
    stack = []
    raw_sccs = []

    def strongconnect(v):
        indices[v] = lowlink[v] = index[0]
        index[0] += 1
        stack.append(v)
        on_stack[v] = True
        for w in adj[v]:
            if not (0 <= w < n):
                continue
            if indices[w] == -1:
                strongconnect(w)
                if lowlink[w] < lowlink[v]:
                    lowlink[v] = lowlink[w]
            elif on_stack[w]:
                if indices[w] < lowlink[v]:
                    lowlink[v] = indices[w]
        if lowlink[v] == indices[v]:
            comp = []
            while True:
                w = stack.pop()
                on_stack[w] = False
                comp.append(w)
                if w == v:
                    break
            comp.sort()
            raw_sccs.append(comp)

    for v in range(n):
        if indices[v] == -1:
            strongconnect(v)

    sccs = list(reversed(raw_sccs))
    node_to_scc = [0] * n
    for sid, comp in enumerate(sccs):
        for v in comp:
            node_to_scc[v] = sid
    dag_edges = [sorted({node_to_scc[w] for u in comp for w in adj[u] if 0 <= w < n and node_to_scc[w] != sid})
                 for sid, comp in enumerate(sccs)]
    return {"sccs": sccs, "node_to_scc": node_to_scc, "dag_edges": dag_edges, "topo_order": list(range(len(sccs)))}


def _rotl64(mask, shift):
    s = shift & 63
    return (((mask << s) | (mask >> (64 - s))) & ((1 << 64) - 1)) if s else (mask & ((1 << 64) - 1))


def _solve_course_scc(course_name, level, visits, loop_frames, max_pad=0, strict_rng=True, internal_prec=()):
    """Level-2 Held-Karp Subset-DP (2^k x 64) over same-course painting-loop SCC."""
    k = len(visits)
    base_dur = sum(v["duration"] for v in visits) + max(0, k - 1) * loop_frames
    base_entry_gt = visits[0]["entry_gt_mod64"] if visits else 0
    base_exit_gt = (base_entry_gt + base_dur) % 64

    blocked = {(b, a) for (a, b) in internal_prec}
    adj = [[j for j in range(k) if j != i and (i, j) not in blocked] for i in range(k)] if k > 1 else [[] for _ in range(k)]
    internal_scc = _tarjan_scc(k, adj)

    prereq = [0] * k
    for a, b in internal_prec:
        if 0 <= a < k and 0 <= b < k:
            prereq[b] |= (1 << a)
    if strict_rng:
        for i in range(k - 1):
            if visits[i]["rng_pinned"] and visits[i + 1]["rng_pinned"]:
                prereq[i + 1] |= (1 << i)

    by_entry_gt = [None] * 64
    if k == 0:
        for g in range(64):
            by_entry_gt[g] = {"entry_gt": g, "exit_gt": g, "total_frames": 0, "extra_pad": 0, "order": [], "names": []}
    elif k <= 10:
        num_masks = 1 << k
        full_mask = num_masks - 1
        durs = [v["duration"] for v in visits]
        masks = [v["abs_gt_mask"] for v in visits]
        INF = 10**9

        if max_pad == 0:
            # Fast exact 2^k DP per start_gt: elapsed duration of any subset `mask` is order-independent!
            mask_elapsed = [0] * num_masks
            for m in range(1, num_masks):
                lsb = m & -m
                bi = lsb.bit_length() - 1
                prev_m = m ^ lsb
                mask_elapsed[m] = mask_elapsed[prev_m] + durs[bi] + (loop_frames if prev_m else 0)
            for start_gt in range(64):
                parent = [None] * num_masks
                parent[0] = (-1, -1)
                for m in range(num_masks):
                    if parent[m] is None:
                        continue
                    cur_gt = (start_gt + mask_elapsed[m] + (loop_frames if m else 0)) & 63
                    for nxt in range(k):
                        if (m >> nxt) & 1:
                            continue
                        if (m & prereq[nxt]) != prereq[nxt]:
                            continue
                        if (masks[nxt] >> cur_gt) & 1:
                            nm = m | (1 << nxt)
                            if parent[nm] is None:
                                parent[nm] = (m, nxt)
                if parent[full_mask] is not None:
                    order = []
                    cur = full_mask
                    while cur:
                        pm, chosen = parent[cur]
                        order.append(chosen)
                        cur = pm
                    order.reverse()
                    by_entry_gt[start_gt] = {
                        "entry_gt": start_gt,
                        "exit_gt": (start_gt + base_dur) & 63,
                        "total_frames": base_dur,
                        "extra_pad": 0,
                        "order": order,
                        "names": [visits[i]["name"] for i in order],
                    }
        else:
            mp = min(max_pad, 63)
            for start_gt in range(64):
                best = [[INF] * 64 for _ in range(num_masks)]
                parent = [[None] * 64 for _ in range(num_masks)]
                best[0][start_gt] = 0
                for m in range(num_masks):
                    pre_loop = loop_frames if m else 0
                    row = best[m]
                    for cur_gt in range(64):
                        cp = row[cur_gt]
                        if cp >= INF:
                            continue
                        arr_gt = (cur_gt + pre_loop) & 63
                        for nxt in range(k):
                            if (m >> nxt) & 1 or (m & prereq[nxt]) != prereq[nxt]:
                                continue
                            nm = m | (1 << nxt)
                            vm = masks[nxt]
                            vd = durs[nxt]
                            for p in range(mp + 1):
                                eg = (arr_gt + p) & 63
                                if (vm >> eg) & 1:
                                    xg = (eg + vd) & 63
                                    np = cp + p
                                    if np < best[nm][xg]:
                                        best[nm][xg] = np
                                        parent[nm][xg] = (m, cur_gt, nxt)
                best_xg, best_p = None, INF
                for xg in range(64):
                    if best[full_mask][xg] < best_p:
                        best_p = best[full_mask][xg]
                        best_xg = xg
                if best_xg is not None:
                    order = []
                    m, g = full_mask, best_xg
                    while m:
                        pm, pg, chosen = parent[m][g]
                        order.append(chosen)
                        m, g = pm, pg
                    order.reverse()
                    by_entry_gt[start_gt] = {
                        "entry_gt": start_gt,
                        "exit_gt": best_xg,
                        "total_frames": base_dur + best_p,
                        "extra_pad": best_p,
                        "order": order,
                        "names": [visits[i]["name"] for i in order],
                    }

    # Build anchor phase-shift table for the tightest pinned visit in this course.
    pinned_cands = [(i, v) for i, v in enumerate(visits) if v["gt_pass_count"] < 64 or v["rng_pinned"]]
    anchor_idx = min(pinned_cands, key=lambda iv: (iv[1]["gt_pass_count"], iv[1]["rng_pass_32"]))[0] if pinned_cands else None
    phase_shifts = []
    if anchor_idx is not None:
        ref_before = sum(visits[i]["duration"] + loop_frames for i in range(anchor_idx))
        ref_before_mod = ref_before % 64
        for opt in by_entry_gt:
            if not opt or opt["extra_pad"] != 0:
                continue
            pos = opt["order"].index(anchor_idx)
            before_idxs = opt["order"][:pos]
            before_dur = sum(visits[i]["duration"] + loop_frames for i in before_idxs)
            shift_pos = (before_dur - ref_before_mod) % 64
            carrier_signed = 0 if shift_pos == 0 else (shift_pos - 64)
            upstream_save = (base_entry_gt - opt["entry_gt"]) % 64
            rng_strict_ok = all((not visits[i]["rng_pinned"]) or (i < anchor_idx) for i in before_idxs)
            phase_shifts.append({
                "upstream_save_mod64": upstream_save,
                "carrier_shift_signed": carrier_signed,
                "course_entry_gt": opt["entry_gt"],
                "before_visits": [visits[i]["name"] for i in before_idxs],
                "full_order": opt["names"],
                "rng_strict_ok": rng_strict_ok,
            })
        phase_shifts.sort(key=lambda e: (e["upstream_save_mod64"], e["course_entry_gt"]))

    zero_pad_count = sum(1 for o in by_entry_gt if o and o["extra_pad"] == 0)
    return {
        "course": course_name,
        "level": level,
        "floor": _COURSE_FLOOR_MAP.get(level, "Course"),
        "loop_frames": loop_frames,
        "min_selector_dwell": 10,
        "num_visits": k,
        "baseline_duration": base_dur,
        "baseline_entry_gt": base_entry_gt,
        "baseline_exit_gt": base_exit_gt,
        "has_rng_pinned": any(v["rng_pinned"] for v in visits),
        "gt_sensitive_visits": sum(1 for v in visits if v["gt_pass_count"] < 64),
        "internal_scc": internal_scc,
        "reachable_zero_pad": zero_pad_count,
        "anchor_visit": visits[anchor_idx]["name"] if anchor_idx is not None else None,
        "phase_shifts": phase_shifts,
        "by_entry_gt": by_entry_gt,
    }


def _solve_floor_scc(floor_name, floor_tag, courses, hub_walks, default_walk=250):
    """Level-1 Course-SCC Subset-DP (2^m x m x 64) over courses inside one floor tier."""
    m = len(courses)
    adj = [[j for j in range(m) if j != i] for i in range(m)] if m > 1 else [[] for _ in range(m)]
    course_scc = _tarjan_scc(m, adj)
    base_dur = 0
    prev_lv = 0
    for c in courses:
        base_dur += hub_walks.get((prev_lv, c["level"]), 0 if prev_lv == 0 else default_walk) + c["baseline_duration"]
        prev_lv = c["level"]

    by_entry_gt = [None] * 64
    if m <= 6:
        num_masks = 1 << m
        full_mask = num_masks - 1
        for start_gt in range(64):
            dist = {(0, 0): {start_gt: (0, 0)}}
            parent = {}
            for mask in range(num_masks):
                last_vals = [0] if mask == 0 else [i + 1 for i in range(m) if (mask >> i) & 1]
                for last in last_vals:
                    row = dist.get((mask, last))
                    if not row:
                        continue
                    from_lv = 0 if last == 0 else courses[last - 1]["level"]
                    for cur_gt, (cur_cost, cur_pad) in row.items():
                        for nxt in range(m):
                            if (mask >> nxt) & 1:
                                continue
                            c = courses[nxt]
                            w = hub_walks.get((from_lv, c["level"]), 0 if from_lv == 0 else default_walk)
                            arr_gt = (cur_gt + w) & 63
                            opt = c["by_entry_gt"][arr_gt]
                            if opt is None:
                                continue
                            nm = mask | (1 << nxt)
                            nl = nxt + 1
                            nc = cur_cost + w + opt["total_frames"]
                            np = cur_pad + opt["extra_pad"]
                            xg = opt["exit_gt"]
                            drow = dist.setdefault((nm, nl), {})
                            prev_best = drow.get(xg)
                            if prev_best is None or (nc, np) < prev_best:
                                drow[xg] = (nc, np)
                                parent[(nm, nl, xg)] = (mask, last, cur_gt, arr_gt)
            best = None
            for last in range(1, m + 1):
                row = dist.get((full_mask, last))
                if not row:
                    continue
                for xg, (cost, pad) in row.items():
                    if best is None or (cost, pad) < (best[0], best[1]):
                        best = (cost, pad, last, xg)
            if best is not None:
                cost, pad, end_last, end_gt = best
                seq = []
                cm, cl, cg = full_mask, end_last, end_gt
                while cm:
                    pm, pl, pg, c_gt = parent[(cm, cl, cg)]
                    seq.append((cl - 1, c_gt))
                    cm, cl, cg = pm, pl, pg
                seq.reverse()
                by_entry_gt[start_gt] = {
                    "entry_gt": start_gt,
                    "exit_gt": end_gt,
                    "total_frames": cost,
                    "extra_pad": pad,
                    "course_order": [courses[ci]["course"] for ci, _ in seq],
                    "visit_order": [vn for ci, c_gt in seq for vn in courses[ci]["by_entry_gt"][c_gt]["names"]],
                }
    else:
        for start_gt in range(64):
            cur_gt, total, pad, prev_lv = start_gt, 0, 0, 0
            c_order, v_order, ok = [], [], True
            for c in courses:
                w = hub_walks.get((prev_lv, c["level"]), 0 if prev_lv == 0 else default_walk)
                arr_gt = (cur_gt + w) & 63
                opt = c["by_entry_gt"][arr_gt]
                if opt is None:
                    ok = False
                    break
                total += w + opt["total_frames"]
                pad += opt["extra_pad"]
                cur_gt = opt["exit_gt"]
                c_order.append(c["course"])
                v_order.extend(opt["names"])
                prev_lv = c["level"]
            if ok:
                by_entry_gt[start_gt] = {
                    "entry_gt": start_gt,
                    "exit_gt": cur_gt,
                    "total_frames": total,
                    "extra_pad": pad,
                    "course_order": c_order,
                    "visit_order": v_order,
                }
    return {
        "floor_name": floor_name,
        "floor": floor_tag,
        "courses": [c["course"] for c in courses],
        "course_scc": course_scc,
        "baseline_duration": base_dur,
        "has_rng_pinned": any(c["has_rng_pinned"] for c in courses),
        "reachable_count": sum(1 for o in by_entry_gt if o is not None),
        "by_entry_gt": by_entry_gt,
    }


def cmd_plan_route(args):
    """Build & solve the 3-level Nested SCC Condensation DAG from a phase-RNG cache or RouteGraphSpec JSON."""
    t0 = time.monotonic()
    src_path = args.input
    if not os.path.exists(src_path):
        raise CliError(f"input file not found: {src_path}")
    with open(src_path) as f:
        raw = json.load(f)

    course_results = []
    floor_results = []
    inter_floor_walks = {}
    intro_frames = 0
    start_gt = 0

    if "visits" in raw and isinstance(raw["visits"], list):
        visits_raw = raw["visits"]
        if not visits_raw:
            raise CliError(f"{src_path} contains 0 visits")
        intro_frames = int(visits_raw[0]["entry_f"])
        start_gt = (int(visits_raw[0]["entry_gt_mod64"]) - (intro_frames % 64)) % 64

        runs = []
        for idx, v in enumerate(visits_raw):
            cname = v["name"].split("+")[0].split(":")[0]
            if runs and runs[-1][0] == cname and runs[-1][1] == v["level"]:
                runs[-1][2].append(idx)
            else:
                runs.append((cname, int(v["level"]), [idx]))

        run_entry_f, run_exit_f = [], []
        for cname, level, idxs in runs:
            loop_f = min((visits_raw[idxs[j]]["entry_f"] - visits_raw[idxs[j - 1]]["exit_f"]
                          for j in range(1, len(idxs))), default=0)
            c_visits = []
            for vi in idxs:
                rv = visits_raw[vi]
                eg = int(rv["entry_gt_mod64"]) & 63
                rel_mask = int(rv["gt_pass_mask_hex"], 16)
                abs_mask = _rotl64(rel_mask, eg)
                c_visits.append({
                    "visit_idx": int(rv["idx"]),
                    "name": rv["name"],
                    "level": int(rv["level"]),
                    "duration": int(rv["duration"]),
                    "entry_gt_mod64": eg,
                    "abs_gt_mask": abs_mask,
                    "gt_pass_count": int(rv["gt_pass_count"]),
                    "rng_pass_32": int(rv["rng_pass_32"]),
                    "rng_pinned": int(rv["rng_pass_32"]) < 32,
                })
            course_results.append(_solve_course_scc(
                cname, level, c_visits, loop_f,
                max_pad=args.max_pad, strict_rng=args.strict_rng,
            ))
            run_entry_f.append(int(visits_raw[idxs[0]]["entry_f"]))
            run_exit_f.append(int(visits_raw[idxs[-1]]["exit_f"]))

        floor_ranges = []
        i = 0
        while i < len(course_results):
            sf = course_results[i]["floor"]
            j = i + 1
            while j < len(course_results):
                prev_c = course_results[j - 1]["course"]
                cur_c = course_results[j]["course"]
                is_gate = prev_c in {"BITDW", "BITFS", "BITS", "VCUTM", "TOTWC", "COTMC", "DDD"} or cur_c in {"BITDW", "BITFS", "BITS"}
                if course_results[j]["floor"] != sf or is_gate:
                    break
                j += 1
            tier_idx = len(floor_results)
            sl = course_results[i:j]
            hub_walks = {(0, sl[0]["level"]): 0}
            gaps = []
            for k in range(i, j - 1):
                g = max(0, run_entry_f[k + 1] - run_exit_f[k])
                hub_walks[(course_results[k]["level"], course_results[k + 1]["level"])] = g
                gaps.append(g)
            def_w = (sum(gaps) // len(gaps)) if gaps else 300
            fname = f"T{tier_idx:02d}_{sf}({','.join(c['course'] for c in sl)})"
            floor_results.append(_solve_floor_scc(fname, sf, sl, hub_walks, default_walk=def_w))
            floor_ranges.append((i, j))
            i = j

        for fi in range(len(floor_results) - 1):
            p_last = floor_ranges[fi][1] - 1
            n_first = floor_ranges[fi + 1][0]
            inter_floor_walks[(fi, fi + 1)] = max(0, run_entry_f[n_first] - run_exit_f[p_last])

    elif "floors" in raw and isinstance(raw["floors"], list):
        intro_frames = int(raw.get("intro_frames", 0))
        start_gt = int(raw.get("start_gt_mod64", 0)) & 63
        for fl in raw["floors"]:
            fl_courses = []
            for c in fl.get("courses", []):
                cname = c["course"]
                level = int(c.get("level") or _COURSE_LEVEL_MAP.get(cname, 6))
                loop_f = int(c.get("loop_frames", 251))
                c_visits = []
                for vi, v in enumerate(c.get("visits", [])):
                    mask = int(v.get("gt_pass_mask", (1 << 64) - 1)) & ((1 << 64) - 1)
                    rng_in = v.get("rng_in", {"kind": "any"})
                    pinned = isinstance(rng_in, dict) and rng_in.get("kind") == "seeds"
                    c_visits.append({
                        "visit_idx": vi,
                        "name": v["name"],
                        "level": level,
                        "duration": int(v["duration"]),
                        "entry_gt_mod64": int(v.get("entry_gt_mod64", 0)) & 63,
                        "abs_gt_mask": mask,
                        "gt_pass_count": bin(mask).count("1"),
                        "rng_pass_32": 1 if pinned else 32,
                        "rng_pinned": pinned,
                    })
                ce = _solve_course_scc(
                    cname, level, c_visits, loop_f,
                    max_pad=args.max_pad, strict_rng=args.strict_rng,
                    internal_prec=[tuple(p) for p in c.get("internal_precedence", [])],
                )
                fl_courses.append(ce)
                course_results.append(ce)
            hw = {(int(h["from_level"]), int(h["to_level"])): int(h["duration"]) for h in fl.get("hub_walks", [])}
            floor_results.append(_solve_floor_scc(
                fl["name"], str(fl.get("floor", "lobby")), fl_courses, hw,
                default_walk=int(fl.get("default_hub_walk", 250)),
            ))
    else:
        raise CliError(f"unrecognized route input schema in {src_path} (expected 'visits' cache or 'floors' RouteGraphSpec)")

    nf = len(floor_results)
    macro_dag = _tarjan_scc(nf, [[f + 1] if f + 1 < nf else [] for f in range(nf)])

    INF = 10**9
    dp = [[INF] * 64 for _ in range(nf + 1)]
    pad_dp = [[0] * 64 for _ in range(nf + 1)]
    par = [[None] * 64 for _ in range(nf + 1)]
    first_gt = (start_gt + intro_frames) & 63
    dp[0][first_gt] = intro_frames
    base_total = intro_frames + sum(f["baseline_duration"] for f in floor_results) + sum(inter_floor_walks.values())

    for f in range(nf):
        fe = floor_results[f]
        wa = inter_floor_walks.get((f, f + 1), 0)
        for ig in range(64):
            if dp[f][ig] >= INF:
                continue
            opt = fe["by_entry_gt"][ig]
            if opt is None:
                continue
            nc = dp[f][ig] + opt["total_frames"] + wa
            np = pad_dp[f][ig] + opt["extra_pad"]
            og = (opt["exit_gt"] + wa) & 63
            if nc < dp[f + 1][og]:
                dp[f + 1][og] = nc
                pad_dp[f + 1][og] = np
                par[f + 1][og] = ig

    best_end_gt, best_total = min(enumerate(dp[nf]), key=lambda x: x[1])
    macro_plan = None
    if best_total < INF:
        in_gts = [0] * nf
        cg = best_end_gt
        for f in range(nf - 1, -1, -1):
            ig = par[f + 1][cg]
            in_gts[f] = ig
            cg = ig
        macro_plan = {
            "total_frames": best_total,
            "baseline_frames": base_total,
            "saved_frames": base_total - best_total,
            "extra_pad_frames": pad_dp[nf][best_end_gt],
            "end_gt_mod64": best_end_gt,
            "floor_orders": [
                {"floor": floor_results[f]["floor_name"],
                 "courses": floor_results[f]["by_entry_gt"][in_gts[f]]["course_order"]}
                for f in range(nf)
            ],
        }

    want_courses = None
    if args.course:
        want_courses = {c.strip().upper() for c in args.course.split(",") if c.strip()}

    elapsed_ms = (time.monotonic() - t0) * 1000.0

    json_courses = []
    for c in course_results:
        if want_courses and c["course"].upper() not in want_courses:
            continue
        strict_shifts = [s for s in c["phase_shifts"] if s["rng_strict_ok"]]
        json_courses.append({
            "course": c["course"],
            "level": c["level"],
            "floor": c["floor"],
            "num_visits": c["num_visits"],
            "loop_frames": c["loop_frames"],
            "baseline_entry_gt": c["baseline_entry_gt"],
            "reachable_zero_pad": c["reachable_zero_pad"],
            "reachable_strict_rng": len(strict_shifts),
            "anchor_visit": c["anchor_visit"],
            "max_upstream_save_strict": max((s["upstream_save_mod64"] for s in strict_shifts), default=0),
            "phase_shifts": c["phase_shifts"],
        })

    out_obj = {
        "input": src_path,
        "elapsed_ms": round(elapsed_ms, 2),
        "strict_rng": bool(args.strict_rng),
        "max_pad": args.max_pad,
        "level0_macro_sccs": len(macro_dag["sccs"]),
        "level1_floors": [
            {
                "floor_name": f["floor_name"],
                "courses": f["courses"],
                "interchangeable_course_sccs": [
                    [f["courses"][i] for i in comp] for comp in f["course_scc"]["sccs"] if len(comp) > 1
                ],
                "reachable_gt_phases": f["reachable_count"],
                "baseline_duration": f["baseline_duration"],
            }
            for f in floor_results
        ],
        "level2_courses": json_courses,
        "macro_plan": macro_plan,
        "pass": True,
    }

    if args.json:
        print(json.dumps(out_obj, indent=2))
        return 0

    print(f"=== Venturi 3-Level Nested SCC Condensation DAG ({elapsed_ms:.1f} ms) ===")
    print(f"Source: {src_path} | strict_rng={args.strict_rng} | max_pad={args.max_pad}")
    print(f"Level-0 Macro DAG: {len(macro_dag['sccs'])} progression tiers (acyclic topological condensation)")
    if macro_plan:
        print(
            f"Macro Plan: {macro_plan['total_frames']}f vs baseline {macro_plan['baseline_frames']}f "
            f"(delta={macro_plan['saved_frames']:+d}f, extra_pad={macro_plan['extra_pad_frames']}f, "
            f"end_gt={macro_plan['end_gt_mod64']})"
        )

    print("\n--- Level-1 Interchangeable Floor Course SCCs ---")
    for fl in out_obj["level1_floors"]:
        if fl["interchangeable_course_sccs"]:
            groups_s = ", ".join("{" + ", ".join(g) + "}" for g in fl["interchangeable_course_sccs"])
            print(f"  {fl['floor_name']:34s} | SCCs: {groups_s} | gt_ok={fl['reachable_gt_phases']}/64")

    print("\n--- Level-2 Same-Course Painting-Loop SCCs & Reachable Mod-64 Phase Shifts ---")
    for c in json_courses:
        if not want_courses and c["num_visits"] <= 1:
            continue
        if not want_courses and not c["phase_shifts"]:
            continue
        strict_shifts = [s for s in c["phase_shifts"] if s["rng_strict_ok"]]
        best_s = max(strict_shifts, key=lambda s: s["upstream_save_mod64"]) if strict_shifts else None
        best_note = (
            f"max_strict_save=-{best_s['upstream_save_mod64']}f (carrier={best_s['carrier_shift_signed']:+d}, before={best_s['before_visits']})"
            if best_s else "none"
        )
        print(
            f"  {c['course']:5s} (L{c['level']:2d}, {c['num_visits']}v, loop={c['loop_frames']}f, base_gt={c['baseline_entry_gt']:2d}) | "
            f"anchor={c['anchor_visit']} | zero_pad={c['reachable_zero_pad']}/64 (strict_rng={c['reachable_strict_rng']}/64) | {best_note}"
        )
        if want_courses or c["course"] in {"SL", "CCM", "JRB"}:
            shown = strict_shifts if args.strict_rng else c["phase_shifts"]
            for s in shown[: args.limit]:
                if args.upstream_save is not None and s["upstream_save_mod64"] != (args.upstream_save % 64):
                    continue
                tag = "strict" if s["rng_strict_ok"] else "relaxed"
                print(
                    f"      save=-{s['upstream_save_mod64']:2d}f (carrier={s['carrier_shift_signed']:+3d} mod64, "
                    f"entry_gt={s['course_entry_gt']:2d}, {tag:7s}): before={s['before_visits']}"
                )
    return 0


GPU_SCRIPT_MAP = {
    "mitm": os.path.join(BASE_DIR, "tools", "gpu_matrix", "gpu_0f_mitm.py"),
    "midlevel": os.path.join(BASE_DIR, "tools", "tas120_explore", "rng_toggles", "mine_midlevel_0f.py"),
    "basins": os.path.join(BASE_DIR, "tools", "gpu_matrix", "scan_passing_basins.py"),
    "reorg": os.path.join(BASE_DIR, "tools", "gpu_matrix", "reorg_planner.py"),
    "screen": os.path.join(BASE_DIR, "tools", "gpu_matrix", "gpu_kernels.py"),
    "stitch": os.path.join(BASE_DIR, "tools", "gpu_matrix", "auto_gate_stitch.py"),
    "db-ingest": os.path.join(BASE_DIR, "tools", "gpu_matrix", "segment_db.py"),
    "db-solve": os.path.join(BASE_DIR, "tools", "gpu_matrix", "gpu_route_dp.py"),
    "dag": os.path.join(BASE_DIR, "tools", "gpu_matrix", "replay_dag.py"),
}
# Scripts that invoke PyTorch/Triton directly in-process (zero sidecar required!).
GPU_INPROCESS_ACTIONS = {"mitm", "reorg", "screen", "db-solve"}
# Pure-CPU/SQLite tools that need neither CUDA venv nor :18099 sidecar.
GPU_LOCAL_ACTIONS = {"dag"}


def cmd_gpu(args):
    act = args.action
    if act == "status":
        gs = _gpu_sidecar_status()
        if args.json:
            print(json.dumps(gs, indent=2))
            return 0 if (gs["up"] or bool(gs.get("nvidia"))) else 1
        print(f"Venturi GPU: {_format_gpu_line(gs)}")
        if gs.get("info"):
            print(f"  sidecar: {gs['info'].get('service')} device={gs['info'].get('device')} "
                  f"rng_bit_exact={gs['info'].get('rng_bit_exact_65536')} ops={gs['info'].get('ops')}")
        if gs.get("stats"):
            st = gs["stats"]
            print(f"  uptime:  {st.get('uptime_s', 0):.1f}s | op8={st.get('op8_rng_screen')} | op9={st.get('op9_mario_scattershot')}")
        return 0 if (gs["up"] or bool(gs.get("nvidia"))) else 1
    if act == "start":
        up, addr, note = _ensure_gpu_sidecar(auto_start=True)
        gs = _gpu_sidecar_status()
        if args.json:
            print(json.dumps({"ok": up, "addr": addr, "note": note, "gpu": gs}, indent=2))
            return 0 if up else 1
        print(f"Venturi GPU start: {'OK' if up else 'FAIL'} ({addr}{'; ' + note if note else ''})")
        print(f"  {_format_gpu_line(gs)}")
        return 0 if up else 1

    script = GPU_SCRIPT_MAP[act]
    if not os.path.isfile(script):
        raise CliError(f"GPU script not found: {script}")
    env = dict(os.environ)
    if os.path.isfile(GPU_VENV_PY):
        env["VENTURI_GPU_PYTHON"] = GPU_VENV_PY
    if act in GPU_LOCAL_ACTIONS:
        py = sys.executable
    elif act in GPU_INPROCESS_ACTIONS:
        # Direct in-process CUDA/Triton execution: works immediately even if no sidecar was launched.
        py = GPU_VENV_PY if os.path.isfile(GPU_VENV_PY) else sys.executable
        if _gpu_sidecar_alive():
            env.setdefault("OSS_GPU_SIDECAR", GPU_SIDECAR_ADDR)
    else:
        # WASM-heavy miners run in sm64-binds venv and get BOTH direct GPU python + auto-started :18099 sidecar.
        up, resolved_addr, note = _ensure_gpu_sidecar(auto_start=True)
        if up:
            env.setdefault("OSS_GPU_SIDECAR", resolved_addr)
            if note:
                sys.stderr.write(f"[venturi_cli] GPU sidecar {resolved_addr} {note}\n")
        py = sys.executable
    cmd = [py, script] + list(args.extra or [])
    rc = subprocess.call(cmd, cwd=BASE_DIR, env=env)
    if rc == 0 and act == "db-ingest":
        if _spawn_bg_archive(["sync-db"]):
            sys.stderr.write(f"[venturi_cli] Auto-backing up Segment-Solutions DB -> {GDRIVE_ARCHIVE_ROOT}/hashmaps/ (background)\n")
    return rc


def cmd_convert_cam(args):
    script = os.path.join(BASE_DIR, "tools", "convert_camera_mode.py")
    if not os.path.isfile(script):
        raise CliError(f"Camera-mode converter script not found: {script}")
    cmd = [sys.executable, script] + list(args.extra or [])
    return subprocess.call(cmd, cwd=BASE_DIR)


def _run_tool_script(name, extra):
    script = os.path.join(BASE_DIR, "tools", name)
    if not os.path.isfile(script):
        raise CliError(f"script not found: {script}")
    return subprocess.call([sys.executable, script] + list(extra or []), cwd=BASE_DIR)


def cmd_vi_score(args):
    """Real-N64 per-visit VI scorer (libmupen64plus, +1f neutral boot, fresh EEPROM HOME)."""
    return _run_tool_script("vi_scorer.py", args.extra)


def cmd_vi_proxy(args):
    """Fast WASM per-frame VI-lag proxy + Usamune-style camera-steer candidate generator (v91)."""
    # needs sm64_binds (WASM) + numpy with matching ABI: the sm64-binds 3.14 venv + system numpy fallback
    py = Path("/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python")
    if not py.exists():
        return _run_tool_script("gpu_vi_proxy.py", args.extra)
    return subprocess.call([str(py), str(Path(BASE_DIR) / "tools" / "gpu_vi_proxy.py")] + list(args.extra or []),
                           cwd=BASE_DIR)


def cmd_lag_post(args):
    """Camera-only real-N64 lag-reduction post-processor (bit-exact world path)."""
    return _run_tool_script("lag_postprocess.py", args.extra)


def cmd_seed_census(args):
    """Seed-wide divergence census (tools/seed_census.py); flags are forwarded verbatim."""
    import seed_census
    return seed_census.main(list(args.extra or []))


def cmd_splice_bench(args):
    """Autosplice readiness benchmark (tools/splice_bench.py); flags are forwarded verbatim."""
    import splice_bench
    return splice_bench.main(list(args.extra or []))


def cmd_autosplice(args):
    """Unified 4-tier segment/IL autosplicer (tools/autosplice.py); flags are forwarded verbatim."""
    import autosplice
    return autosplice.main(list(args.extra or []))


def cmd_gate_map(args):
    """End-to-end downstream gate map for a stranded prefix (tools/gate_map.py)."""
    import gate_map
    return gate_map.main(list(args.extra or []))


def cmd_midlevel_0f(args):
    """0f mid-level RNG manip & Class-C divergence absorption tool (tools/midlevel_0f.py)."""
    import midlevel_0f
    return midlevel_0f.main(list(args.extra or []))


def cmd_publish(args):
    """One-command viewer + README publish (tools/publish_viewer.py)."""
    import publish_viewer
    return publish_viewer.cmd_publish(args)


def cmd_archive(args):
    act = args.action
    if act == "status":
        gd = _gdrive_status(timeout=6.0)
        rc_bin = _rclone_bin()
        counts = {}
        if gd.get("up") and rc_bin:
            for sub in ("hashmaps", "replays/packs", "replays/slices", "replays/masters", "replays/shared_notes", "replays/runs"):
                r = subprocess.run([rc_bin, "lsf", f"{GDRIVE_ARCHIVE_ROOT}/{sub}"], capture_output=True, text=True)
                counts[sub] = len([l for l in r.stdout.splitlines() if l.strip()]) if r.returncode == 0 else 0
        res = {"gdrive": gd, "counts": counts}
        if args.json:
            print(json.dumps(res, indent=2))
            return 0 if gd.get("up") else 1
        print(f"Venturi ARCHIVE: {_format_gdrive_line(gd)}")
        if counts:
            print("  layout: " + " | ".join(f"{k}={v}" for k, v in counts.items()))
        return 0 if gd.get("up") else 1
    if act == "list":
        rc_bin = _rclone_bin()
        if not rc_bin:
            raise CliError("rclone not installed")
        target = f"{GDRIVE_ARCHIVE_ROOT}/{args.subdir}" if args.subdir else GDRIVE_ARCHIVE_ROOT
        r = subprocess.run([rc_bin, "lsl", target], capture_output=True, text=True)
        if r.returncode != 0:
            raise CliError(f"rclone lsl failed: {r.stderr.strip()}")
        print(r.stdout.strip() or f"(empty: {target})")
        return 0
    if act == "push":
        if not args.path:
            raise CliError("archive push requires a local path")
        res = _archive_push_sync(args.path, subdir=args.subdir or "runs", tag=args.tag, delete_local=args.delete_local)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            mb = res["bytes"] / (1024 * 1024)
            print(f"ARCHIVED {res['local']} -> {res['remote']} ({mb:.2f} MB{', deleted local' if res['deleted_local'] else ''})")
        return 0
    if act == "pull":
        if not args.path or not args.dest:
            raise CliError("archive pull requires <remote_path> and <dest_dir>")
        res = _archive_pull_sync(args.path, args.dest)
        if args.json:
            print(json.dumps(res, indent=2))
        else:
            print(f"PULLED {res['remote']} -> {res['dest']}")
        return 0
    if act == "sync-db":
        # Refresh standalone frame_time hashmaps + SQLite DAG before syncing (zero replay bytes inside hashmaps/!).
        seg_db_script = os.path.join(BASE_DIR, "tools", "gpu_matrix", "segment_db.py")
        dag_script = os.path.join(BASE_DIR, "tools", "gpu_matrix", "replay_dag.py")
        for rom_t in ("jp", "us"):
            sdb_p = os.path.join(BASE_DIR, "runs", "gpu_gates", f"segment_db_{rom_t}.json")
            dag_p = os.path.join(BASE_DIR, "runs", "gpu_gates", f"dag_{rom_t}.sqlite")
            if os.path.isfile(sdb_p):
                if os.path.isfile(seg_db_script):
                    subprocess.run([sys.executable, seg_db_script, "export-hashmap", "--rom", rom_t],
                                   cwd=BASE_DIR, capture_output=True)
                if os.path.isfile(dag_script) and (not os.path.isfile(dag_p) or os.path.getmtime(sdb_p) > os.path.getmtime(dag_p)):
                    subprocess.run([sys.executable, dag_script, "bootstrap", "--rom", rom_t],
                                   cwd=BASE_DIR, capture_output=True)
                if os.path.isfile(dag_p):
                    # Checkpoint WAL before uploading single `.sqlite` file
                    import sqlite3 as _sq
                    _c = _sq.connect(dag_p)
                    _c.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                    _c.close()
        pushed = []
        # 1) HASHMAPS & SQLITE DAGs ONLY (lightweight index files — fast fetch for consolidation!)
        for rel, sub, tag in (
            ("runs/gpu_gates/dag_jp.sqlite", "hashmaps", "dag_jp.sqlite"),
            ("runs/gpu_gates/dag_us.sqlite", "hashmaps", "dag_us.sqlite"),
            ("runs/gpu_gates/hashmap_jp.json", "hashmaps", "hashmap_jp.json"),
            ("runs/gpu_gates/hashmap_us.json", "hashmaps", "hashmap_us.json"),
            ("runs/gpu_gates/segment_db_jp.json", "hashmaps", "segment_db_jp.json"),
            ("runs/gpu_gates/segment_db_us.json", "hashmaps", "segment_db_us.json"),
            ("runs/gpu_gates/gpu_route_dp_jp.json", "hashmaps", "gpu_route_dp_jp.json"),
            ("runs/gpu_gates/gpu_route_dp_us.json", "hashmaps", "gpu_route_dp_us.json"),
            ("runs/gpu_gates/basins", "hashmaps", "basins_latest"),
            # 2) REPLAYS SEPARATELY (slices, masters, shared_notes)
            ("runs/gpu_gates/slices/jp", "replays/slices", "slices_jp_latest"),
            ("runs/gpu_gates/slices/us", "replays/slices", "slices_us_latest"),
            ("runs/ds_swarm/master_live_120star_jp.m64", "replays/masters", "master_live_120star_jp.m64"),
            ("runs/ds_swarm/shared_notes", "replays/shared_notes", "shared_notes_latest"),
        ):
            p = os.path.join(BASE_DIR, rel)
            if os.path.exists(p):
                pushed.append(_archive_push_sync(p, subdir=sub, tag=tag, delete_local=False))
        # 3) Per-visit content-addressed .pack files synced directly for on-demand slice fetch!
        rc_bin = _rclone_bin()
        if rc_bin:
            for rom_t in ("jp", "us"):
                pdir = os.path.join(BASE_DIR, "runs", "gpu_gates", "packs", rom_t)
                if os.path.isdir(pdir):
                    rem = f"{GDRIVE_ARCHIVE_ROOT}/replays/packs/{rom_t}"
                    r = subprocess.run([rc_bin, "copy", "--transfers", "8", "--checkers", "16", pdir, rem],
                                       capture_output=True, text=True)
                    if r.returncode != 0:
                        raise CliError(f"rclone copy packs ({rom_t}) failed: {r.stderr.strip()}")
                    pbytes = sum(
                        os.path.getsize(os.path.join(pdir, fn))
                        for fn in os.listdir(pdir) if fn.endswith(".pack")
                    )
                    pushed.append({"ok": True, "local": pdir, "remote": rem, "bytes": pbytes, "deleted_local": False})
        if args.json:
            print(json.dumps({"ok": True, "pushed": pushed}, indent=2))
        else:
            for item in pushed:
                print(f"SYNCED {os.path.relpath(item['local'], BASE_DIR)} -> {item['remote']} ({item['bytes'] / (1024*1024):.2f} MB)")
        return 0
    if act == "offload-old":
        runs_root = os.path.join(BASE_DIR, "runs")
        live_pids = {p["pid"] for p in _list_running_searches()}
        cutoff = time.time() - args.min_age_min * 60.0
        min_bytes = args.min_mb * 1024 * 1024
        offloaded, errors = [], []
        for root_d in _offload_old_candidates(runs_root, cutoff=cutoff, min_bytes=min_bytes, live_pids=live_pids):
            if not os.path.lexists(root_d):
                continue  # vanished since the scan (another offload / cleanup)
            parent = os.path.dirname(root_d)
            tag = re.sub(r"[^A-Za-z0-9._-]+", "_", os.path.relpath(parent, runs_root))
            try:
                res = _archive_push_sync(root_d, subdir="replays/runs", tag=f"offload_{tag}", delete_local=not args.dry_run)
            except (CliError, OSError) as e:
                errors.append({"local": root_d, "error": str(e)})
                sys.stderr.write(f"[venturi_cli] WARN: offload-old skipped {root_d}: {e}\n")
                continue
            offloaded.append(res)
        if args.json:
            print(json.dumps({"ok": not errors, "offloaded": offloaded, "errors": errors}, indent=2))
        else:
            total_mb = sum(x["bytes"] for x in offloaded) / (1024 * 1024)
            print(f"OFFLOADED {len(offloaded)} old run/ dir(s) ({total_mb:.1f} MB compressed) -> {GDRIVE_ARCHIVE_ROOT}/replays/runs/")
        return 0
    return 0


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if commands.is_local(argv):
        from venturi_lib.review import main as local_main
        return local_main(argv)

    p = argparse.ArgumentParser(
        prog="venturi_cli.py", usage="%(prog)s <command> ...",
        description=commands.help_text(), formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="Run venturi_cli.py <command> --help for details. Frame F is the state after F inputs.",
    )
    sub = p.add_subparsers(metavar="<command>", help=argparse.SUPPRESS)
    groups = {}
    for group in commands.GROUPS:
        parent = sub.add_parser(group)
        groups[group] = parent.add_subparsers(metavar="<verb>", required=True)

    def add(name, fn, help_, epilog):
        path = commands.ALIASES.get(name)
        options = dict(description=help_, epilog=epilog, formatter_class=argparse.RawDescriptionHelpFormatter)
        if path:
            group, verb = path
            sp = groups[group].add_parser(verb, help=help_, **options)
        else:
            sp = sub.add_parser(name, **options)
        sp.set_defaults(fn=fn, cmd=name)
        sp.add_argument("--json", action="store_true", help="print one JSON object instead of text")
        return sp

    def expectations(sp, *, save_flags=True):
        sp.add_argument("--expect-stars", type=int, help="require at least N stars")
        sp.add_argument("--expect-grand-star", action="store_true", help="require the Grand Star cutscene")
        if save_flags:
            sp.add_argument("--expect-save-flags", metavar="MASK|NAMES",
                            help="require all specified save bits (e.g. 0x04 or METAL_CAP,KEY_2)")

    sp = add("doctor", cmd_doctor, "Preflight health check: stale binaries, disk space, zombie searches, ROMs, GPU sidecar.",
             "examples:\n  venturi_cli.py doctor          # report issues (exit 1 if binaries stale or disk critical)\n"
             "  venturi_cli.py doctor --fix    # auto-rebuild any stale release binaries")
    sp.add_argument("--fix", action="store_true", help="rebuild stale release binaries automatically")

    sp = add("run", cmd_run, "Bounded atlas_search launcher: checks binary freshness, lints atlas, auto-sets --guide-rom, verifies export.",
             "examples:\n"
             "  # 1) single visit from a verified prefix, guided by the US 7310M slice (look up frames with\n"
             "  #    `venturi_cli.py status --visit V019`):\n"
             "  venturi_cli.py run engine/atlases/coin100_bob_koopa_jp.json 10 \\\n"
             "      --seed runs/jp120_pass2/anchor_21star_v018_fast.m64 --trial-from 23478 --trial-goal stars:23@6.1 \\\n"
             "      --out runs/v019_try --expect-stars 23 \\\n"
             "      -- --guide-m64 /workspaces/sm64-combined/sm64-binds-jp/tas/tasvideos-7310M-120star.m64 \\\n"
             "         --guide-from 23657 --guide-to 26173\n"
             "  # 2) optimize an existing verified route from frame 50000 on:\n"
             "  venturi_cli.py run engine/atlases/star120_jp.json 15 --load-m64 best.m64 --speed-from 50000 --out runs/s1 -- --corridor off\n"
             "\n"
             "pass-through: everything after a bare `--` is forwarded VERBATIM to atlas_search (e.g. --guide-m64,\n"
             "  --guide-from, --guide-to, --corridor, --only-kinds, --prop). See `./target/release/atlas_search --help`\n"
             "  for that list (read it, but launch only through this wrapper).\n"
             "--guide-from/--guide-to are frame numbers in the GUIDE movie (e.g. US 7310M frames), NOT target-ROM\n"
             "  frames. --guide-rom is added automatically when the guide is a different ROM.\n"
             f"enforces <={BLIND_RUN_CAP_MIN}m unless --allow-long is passed so broken configs fail fast instead of burning 2 hours.\n"
             "--dry-run prints the exact command (also written to <out>/cmd.txt on a real launch).\n"
             "env: inherited OSS_*/VENTURI_*/OBRRT_* vars are STRIPPED (only OSS_ROM, VENTURI_ALLOW_STALE,\n"
             "  RAYON_NUM_THREADS, OSS_GPU_SIDECAR pass through); search parameters are flags.")
    sp.add_argument("atlas", help="path to atlas JSON (engine/atlases/*.json)")
    sp.add_argument("minutes", type=float, help=f"wall-clock minutes (max {BLIND_RUN_CAP_MIN} unless --allow-long)")
    sp.add_argument("--rng-seed", type=int, default=1,
                    help="search-engine RNG seed (default 1). NOT the game RNG and NOT the .m64 --seed prefix")
    sp.add_argument("--rom", choices=["jp", "us"], default="jp")
    sp.add_argument("--rom-file", help="custom ROM path (e.g. isolated ROM-hack cartridge such as ABC Trials)")
    sp.add_argument("--wasm-override", help="isolated WASM module path passed via VENTURI_WASM_OVERRIDE (hack ROMs only)")
    sp.add_argument("--threads", type=int, default=4)
    sp.add_argument("--save-budget-mb", type=int, default=2000)
    sp.add_argument("--seed", "--prefix-m64", action=ConsistentValue, help="prefix .m64 to start the search from (verified Frame-0 movie)")
    sp.add_argument("--load-m64", help="baseline route .m64 to optimize (auto-promotes to speedup)")
    sp.add_argument("--load-run", action="append", default=[], help="previous run directory (<out>/run) to resume (repeatable)")
    sp.add_argument("--transplant-run", action="append", default=[],
                    help="JSON manifest for lazy porting onto a verified prefix (repeatable)")
    sp.add_argument("--trial-from", type=int, metavar="FRAME",
                    help="time-trial start frame, usually the --seed length (passed as atlas_search --trial-from)")
    sp.add_argument("--trial-goal", metavar="SPEC",
                    help="stars:N[@L.A][+COURSE:BIT] | keys:K[@L.A] | coins:N[..M][@L.A][+box:x0,y0,z0,x1,y1,z1] | zone:L.A | entry:L.A | ddd | grandstar | ending | credits "
                         "(e.g. stars:27@26.1+BBH:1). With busy tracking, zone waits for control. "
                         "Use entry for the first arrival, including warp frames.")
    sp.add_argument("--speed-from", type=int, metavar="FRAME",
                    help="only optimize the loaded route from this frame on (atlas_search --speed-from)")
    sp.add_argument("--rng-targets", metavar="HEX_LIST",
                    help="gRandomSeed16 targets (e.g. 0x89a8,0x6c64) for the Rng::Toggle directive (atlas_search --rng-targets). "
                         "RngLens target_seeds must still be set in the atlas JSON")
    sp.add_argument("--forbid-stick", action="store_true",
                    help="force neutral stick and check exported inputs from --trial-from onward")
    sp.add_argument("--forbid-buttons", metavar="MASK|NAMES",
                    help="buttons always cleared on generated inputs (e.g. A, A,Z, 0x8000 for strict 0xA searches)")
    sp.add_argument("--hold-buttons", metavar="MASK|NAMES",
                    help="buttons always held on generated inputs (e.g. A for strict 0.5xA searches)")
    sp.add_argument("--out", "--out-dir", action=ConsistentValue, required=True, help="output work directory (writes run/, search.log, search.pid, cmd.txt)")
    sp.add_argument("--export-m64", help="export path (default <out>/best.m64)")
    expectations(sp)
    sp.add_argument("--allow-long", action="store_true",
                    help=f"allow >{BLIND_RUN_CAP_MIN}m run (only after a short run showed progress)")
    sp.add_argument("--no-rebuild", action="store_true", help="fail instead of auto-rebuilding stale release binaries")
    sp.add_argument("--no-gpu", action="store_true", help="disable automatic RTX GPU sidecar linking (OSS_GPU_SIDECAR)")
    sp.add_argument("--archive-run", action="store_true", help="always archive <out> to gdrive:sm64_rclone/replays/runs/ on completion")
    sp.add_argument("--no-archive", action="store_true", help="disable automatic cloud archiving of verified winning runs")
    sp.add_argument("--background", action="store_true", help="launch detached and return immediately with PID")
    sp.add_argument("--dry-run", action="store_true", help="run every check and print the atlas_search command, launch nothing")
    # Everything after a bare `--` is forwarded verbatim to atlas_search (split off in main()).

    sp = add("diagnose", cmd_diagnose,
             "Post-mortem of a `run --out` directory: goal/regression vs --load-m64, broken directives, "
             "bandit hijack, stalled stages, guide adherence, and the exact next command.",
             "examples:\n  venturi_cli.py diagnose runs/v019_try            # exit 0 OK, 1 WARN, 2 FAIL\n"
             "  venturi_cli.py diagnose runs/v019_try --json\n"
             "  venturi_cli.py diagnose runs/big --no-replay  # skip the Frame-0 replays (log + stats only)\n"
             "reads cmd.txt, search.log, search.pid, baseline.json, run/stats.json (never the big cells.jsonl).")
    sp.add_argument("run_dir", help="the --out directory of `venturi_cli.py run`")
    sp.add_argument("-v", "--verbose", action="store_true", help="show complete telemetry tables, including all handoffs")
    sp.add_argument("--no-replay", action="store_true", help="do not replay the export / incumbent from Frame 0")

    sp = add("status", cmd_status, "Read-only orientation: incumbent .m64s, live searches, and visit lookup (US frames + notes).",
             "examples:\n  venturi_cli.py status                 # incumbents + live atlas_search/venturi-p2p PIDs\n"
             "  venturi_cli.py status --visit V019     # US 7310M frame range (= --guide-from/--guide-to), axis, notes\n"
             "  venturi_cli.py status --visit 19 --json")
    sp.add_argument("--visit", help="visit id from docs/JP120_VISIT_MATRIX.md (V000..V108, or just 19)")
    sp.add_argument("--max-mentions", type=int, default=8, help="max other doc lines mentioning the visit (default 8)")

    sp = add("verify", cmd_verify, "Replay an .m64 from power-on (zero RAM edits) and report header, stars, masks, end state.",
             "examples:\n  venturi_cli.py verify runs/jp120_m1_star33.m64 --expect-stars 33\n"
             "  venturi_cli.py verify master.m64 --expect-grand-star --events\n"
             "  venturi_cli.py verify us.m64 --rom us --until-frame 50000\n"
             "notes: first_hit = first frame the expectation is met; frames after it are 'trailing' (the raw\n"
             "file length is NOT the split time -- always quote first_hit).\n"
             "Paired -mupen64plus.m64 twins must match the canonical file plus one neutral boot poll.\n"
             "Replay frames and first_hit exclude that poll.")
    sp.add_argument("m64")
    sp.add_argument("--rom", choices=["jp", "us"], help="force ROM (default: from header CRC/country)")
    expectations(sp)
    sp.add_argument("--until-frame", "--to", action=ConsistentValue, type=int, help="stop replaying at this frame")
    sp.add_argument("--events", action="store_true", help="list every star event with frame + mask change")
    sp.add_argument("--strict-header", action="store_true", help="also fail on header warnings")
    sp.add_argument("--console-check", action="store_true",
                    help="run deterministic N64 console-compatibility checks (header/protocol/stick/PU Fixed-Cam/VR4300 FPU)")
    sp.add_argument("--strict-oem-stick", action="store_true",
                    help="with --console-check, fail if any stick exceeds physical OEM octagonal gate (|x|,|y|<=85, |x|+|y|<=140)")
    sp.add_argument("--match-7310m", action="store_true",
                    help="with --console-check, also enforce strict US 120-star Fixed-Cam parity against TASVideos 7310M")
    sp.add_argument("--reference-7310m", metavar="PATH",
                    help="explicit TASVideos 7310M .m64 path for Fixed-Cam parity (implies --console-check)")
    sp.add_argument("--exact-windows", action="store_true",
                    help="with --match-7310m, also require identical absolute Fixed-Cam switch frames")

    sp = add("console-check", cmd_console_check,
             "Audit an .m64 for deterministic N64 console compatibility (header, protocol, stick, PU Fixed-Cam, VR4300 FPU, optional 7310M parity).",
             "examples:\n"
             "  venturi_cli.py console-check us_console.m64 --match-7310m\n"
             "  venturi_cli.py m64 console-check jp_master.m64 --rom jp --json\n"
             "  venturi_cli.py console-check movie.m64 --no-replay --strict   # fast header+input protocol scan only\n"
             "checks: M64 v3 power-on header & boot polls; impossible D-Pad (U+D, L+R), L+R+Start reset, reserved bits;\n"
             "analog stick Joybus vs OEM octagonal gate; PU Fixed-Cam (cf&4==0, cf&1==0, R_TRIG); VR4300 FPU NaN/2^31 bounds;\n"
             "optional 7310M Fixed-Cam parity via fixed_cam_audit.py.")
    sp.add_argument("m64")
    sp.add_argument("--rom", choices=["jp", "us"], help="force ROM (default: from header CRC/country)")
    sp.add_argument("--until-frame", "--to", action=ConsistentValue, type=int, help="stop replaying at this frame")
    sp.add_argument("--no-replay", action="store_true", help="skip Frame-0 replay (header & raw-input protocol checks only)")
    sp.add_argument("--strict", action="store_true", help="treat non-OEM warnings (e.g. fps=0, missing R in PU, >=1e7 floats) as failures")
    sp.add_argument("--strict-oem-stick", action="store_true",
                    help="fail if any input exceeds physical OEM octagonal gate (|x|,|y|<=85, |x|+|y|<=140)")
    sp.add_argument("--match-7310m", action="store_true",
                    help="also enforce strict US 120-star Fixed-Cam parity against TASVideos 7310M")
    sp.add_argument("--reference-7310m", metavar="PATH", help="explicit TASVideos 7310M .m64 path (implies --match-7310m)")
    sp.add_argument("--exact-windows", action="store_true",
                    help="with --match-7310m, also require identical absolute Fixed-Cam switch frames")

    sp = add("slice", cmd_slice, "Truncate an .m64 to its first N frames with a canonical header (for --seed prefixes).",
             "examples:\n  venturi_cli.py m64 slice runs/pass2_compile/master_pass2_120star_jp_2fv7.m64 --frames 24200 --out /tmp/seed.m64")
    sp.add_argument("m64")
    sp.add_argument("--frames", "--count", action=ConsistentValue, type=int, required=True, help="number of inputs to keep from frame 0")
    sp.add_argument("--out", required=True, help="output .m64 path")
    sp.add_argument("--rom", choices=["jp", "us"], help="force ROM (default: from header)")

    sp = add("rephase", cmd_rephase, "Apply input edits and rebalance neutral JP act-select pads.",
             "example: venturi_cli.py splice rephase master.m64 --delete 30290..30316 --out rephased.m64")
    sp.add_argument("m64", help="reference power-on JP 120-star master")
    sp.add_argument("--delete", action="append", default=[], metavar="START..END",
                    help="delete input indices in the half-open reference range (repeatable)")
    sp.add_argument("--insert", action="append", default=[], metavar="FRAME:COUNT",
                    help="insert neutral inputs before this reference input index (repeatable)")
    sp.add_argument("--pin", type=int, action="append", metavar="FRAME",
                    help="require reference RNG only at these event frames (default: compare every event)")
    sp.add_argument("--out", required=True, help="write the independently verified candidate here")

    sp = add("fix-header", cmd_fix_header, "Rewrite the 0x400-byte .m64 header for JP or US (inputs untouched).",
             "examples:\n  venturi_cli.py m64 fix-header out.m64 --rom jp            # in place, writes out.m64.bak\n"
             "  venturi_cli.py m64 fix-header in.m64 --rom us --out us.m64\n  venturi_cli.py m64 fix-header in.m64 --rom jp --dry-run\n"
             "writes: magic M64\\x1a, version 3, VI=2*N, samples=N, 1 controller, power-on start, CRC1+country\n"
             "(JP 0x4eaa3d0e/0x004a, US 0x635a2bff/0x0045 -- the venturi archive.rs convention).")
    sp.add_argument("m64")
    sp.add_argument("--rom", choices=["jp", "us"], required=True)
    sp.add_argument("--out", help="write here instead of in place")
    sp.add_argument("--dry-run", action="store_true")
    sp.add_argument("--no-backup", action="store_true", help="do not write <m64>.bak when editing in place")
    sp.add_argument("--raw", action="store_true", help="the file is a headerless input dump (4 bytes/frame): prepend a header")

    sp = add("invariance", cmd_invariance, "#211 audit: perturb RNG and/or global timer at --at and re-check the outcome.",
             "examples:\n  venturi_cli.py gate invariance v077.m64 --at 133074 --trials 20 --mode both --expect-stars 81\n"
             "  venturi_cli.py gate invariance seg.m64 --at 5000 --mode rng            # compare to unperturbed end state\n"
             "pass criterion: --expect-stars/--expect-grand-star if given, else identical end stars+masks+level.\n"
             "the perturbation is a TEST-ONLY RAM write; never ship movies built that way.")
    sp.add_argument("m64")
    sp.add_argument("--at", type=int, required=True, help="frame at which to perturb (usually the course entry)")
    sp.add_argument("--until", "--to", action=ConsistentValue, type=int, help="replay the tail only up to this frame (default: end of file)")
    sp.add_argument("--trials", type=int, default=20)
    sp.add_argument("--mode", choices=["rng", "gt", "both"], default="both")
    sp.add_argument("--rom", choices=["jp", "us"])
    expectations(sp, save_flags=False)
    sp.add_argument("--report-coins", action="store_true",
                    help="report failed trials' peak and end coins and first shortfall against the baseline")
    sp.add_argument("--report-first-hit", action="store_true",
                    help="report the first new star and course-to-hub transition after --at for every trial")
    sp.add_argument("--min-pass", type=int, help="pass threshold (default: all trials)")
    sp.add_argument("--seed", "--rng-seed", action=ConsistentValue, type=int, default=211, help="seed for choosing perturbations (reproducible)")

    sp = add("diff", cmd_diff, "Find the first frame where two replays diverge (input/pos/vel/action/rng/gt/coins/stars). Works cross-ROM.",
             "examples:\n  venturi_cli.py diff a.m64 b.m64\n"
             "  venturi_cli.py diff us.m64 jp.m64 --rom-a us --rom-b jp --from-a 1646 --from-b 1579 --max-frames 3000\n"
             "  venturi_cli.py diff a.m64 b.m64 --fields pos,action --tol 0.01\n"
             "cross-ROM runs skip rng/gt by default (they differ by construction); pass --fields to include them.")
    sp.add_argument("a")
    sp.add_argument("b")
    sp.add_argument("--rom", choices=["jp", "us"], help="default ROM for both movies; --rom-a and --rom-b override it")
    sp.add_argument("--rom-a", choices=["jp", "us"])
    sp.add_argument("--rom-b", choices=["jp", "us"])
    sp.add_argument("--from-a", type=int, default=0)
    sp.add_argument("--from-b", type=int, default=0)
    sp.add_argument("--max-frames", type=int)
    sp.add_argument("--fields", help=f"comma list from {','.join(DIFF_FIELDS)}")
    sp.add_argument("--tol", type=float, default=0.0, help="tolerance for pos/vel/fvel (default exact)")

    sp = add("rng-budget", cmd_rng_budget, "Price the forward RNG-call deficit between two replay checkpoints.",
             "example: venturi_cli.py gate rng-budget cand.m64 ref.m64 --at 102586 --ref-at 102685 "
             "--calls-per-frame 72.5\nChoose equivalent checkpoints and supply the measured burn rate for your dial location.")
    sp.add_argument("candidate")
    sp.add_argument("reference")
    sp.add_argument("--at", type=int, required=True, help="candidate frame (also the reference frame by default)")
    sp.add_argument("--ref-at", type=int, help="reference frame for a checkpoint reached at a different time")
    sp.add_argument("--rom", choices=["jp", "us"], help="override both header ROMs")
    sp.add_argument("--rom-cand", "--rom-a", action=ConsistentValue, choices=["jp", "us"], help="override candidate ROM")
    sp.add_argument("--rom-ref", "--rom-b", action=ConsistentValue, choices=["jp", "us"], help="override reference ROM")
    sp.add_argument("--calls-per-frame", type=float, default=4.0,
                    help="assumed RNG burn rate (default: 4 calls/frame, the L6A2 dial)")

    sp = add("inspect", cmd_inspect, "Print Mario/game state (and optionally live objects) at chosen frames.",
             "examples:\n  venturi_cli.py inspect my.m64 --frames 0,1579,40944\n"
             "  venturi_cli.py inspect my.m64 --range 133074:133200 --every 10\n"
             "  venturi_cli.py inspect my.m64 --frames 135000 --objects --radius 1500\n"
             "  venturi_cli.py inspect my.m64 --frames 135000 --objects --bhv 0x7f9420   # only this behaviour\n"
             "default (no --frames/--range): the last frame.")
    sp.add_argument("m64")
    sp.add_argument("--frames", help="comma list, e.g. 100,200 or -1 for the last frame")
    sp.add_argument("--range", help="START:END inclusive")
    sp.add_argument("--every", type=int, default=1)
    sp.add_argument("--objects", action="store_true", help="also list active objects (slot, behaviour, interact, pos)")
    sp.add_argument("--radius", type=float, help="with --objects: only objects within R units of Mario (sorted by distance)")
    sp.add_argument("--bhv", help="with --objects: only this behaviour address (hex)")
    sp.add_argument("--rom", choices=["jp", "us"])
    sp.add_argument("--expect-next-star", type=parse_next_star, help="annotate a known continuation pickup as COURSE:BIT (1-based)")
    sp.add_argument("--cutscene-tax", action="store_true",
                    help="report cutscene=NNf / gameplay=MMf breakdown across the inspected frame span")

    sp = add("phases", cmd_phases, "One-pass per-visit phase breakdown (exit / hub / sel / gp) + selector-pad audit (sel != 44).",
             "examples:\n  venturi_cli.py m64 phases runs/ds_swarm/master_live_120star_jp.m64 --rom jp --from 101000 --to 106500\n"
             "  venturi_cli.py m64 phases master.m64 --rom jp --from 101000 --to 106500 --guide tasvideos-7310M-120star.m64 --guide-rom us")
    sp.add_argument("m64")
    sp.add_argument("--rom", choices=["jp", "us"])
    sp.add_argument("--from", dest="from_frame", type=int, default=0, help="first frame to include in output (replay starts at 0)")
    sp.add_argument("--to", dest="to_frame", type=int, help="last frame to replay (default: end of movie)")
    sp.add_argument("--guide", help="optional reference .m64 to align per-(course,mask) gameplay & selector lengths against")
    sp.add_argument("--guide-rom", choices=["jp", "us"], help="ROM version for --guide (auto-detected if omitted)")

    sp = add("handoff", cmd_handoff, "Compare replay join signatures and verify the donor continuation through its next star.",
             "example: venturi_cli.py splice handoff candidate.m64 donor.m64 --at 121450 --ref-at 121450")
    sp.add_argument("candidate")
    sp.add_argument("reference")
    sp.add_argument("--at", type=int, required=True, help="candidate join frame")
    sp.add_argument("--ref-at", type=int, required=True, help="reference join frame before the continuation")
    sp.add_argument("--rom", choices=["jp", "us"])
    sp.add_argument("--expect-next-star", type=parse_next_star, help="required first new save bit as COURSE:BIT (1-based)")

    sp = add("viewer-url", cmd_viewer_url, "Print a sm64-viewer URL (localhost:5173) that plays the .m64.",
             "examples:\n  venturi_cli.py m64 viewer-url runs/jp120_m1_star33.m64 --start 40000 --title M1\n"
             "the viewer's /oss proxy (:8091) serves the venturi/ tree; files outside it are symlinked into\n"
             "runs/_cli_viewer/. The URL is checked against :8091. Servers are never started or stopped here.")
    sp.add_argument("m64")
    sp.add_argument("--start", type=int, default=0)
    sp.add_argument("--title")
    sp.add_argument("--name", help="published file name (default: basename)")
    sp.add_argument("--no-publish", action="store_true")
    sp.add_argument("--rom", choices=["jp", "us"])

    sp = add("export", cmd_export, "Export a cell of an atlas_search run directory as a Frame-0 .m64 (then verify it).",
             "examples:\n  venturi_cli.py m64 export runs/my_run --list 20                 # what did the run reach?\n"
             "  venturi_cli.py m64 export runs/my_run --out best.m64             # best cell (keys, stars, non-busy, fewest frames)\n"
             "  venturi_cli.py m64 export runs/my_run --stars 17 --out s17.m64   # fastest cell that has >= 17 stars\n"
             "  venturi_cli.py m64 export runs/my_run --level 24 --stars 17      # ... restricted to level 24\n"
             "  venturi_cli.py m64 export runs/my_run --cell 1234                # exact line index of cells.jsonl\n"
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
    sp.add_argument("--handoff-reference", help="replay this donor's continuation after the exported endpoint")
    sp.add_argument("--handoff-at", type=int, help="donor join frame")
    sp.add_argument("--expect-next-star", type=parse_next_star, help="required first new save bit as COURSE:BIT (1-based)")

    sp = add("audit-atlas", cmd_audit_atlas, "Run `atlas_audit tas` on a reference replay (loops / root fallthrough), ROM auto-selected.",
             "examples:\n  venturi_cli.py audit-atlas engine/atlases/star120_jp.json runs/jp120_m1_star33.m64\n"
             "  venturi_cli.py audit-atlas engine/atlases/coin100_wf.json ref.m64 --rom us --max-root-frames 0 --max-loop-pct 1.0\n"
             "  venturi_cli.py audit-atlas atlas.json ref.m64 -- --dump 1000..1100     # extra args go to atlas_audit\n"
             "healthy atlas: 0f root fallthrough, controllable loops < ~1% of controllable frames. atlas_audit prints\n"
             "its own stricter FAIL/PASS word next to CONTROLLABLE LOOPS; it is reported but only --max-loop-pct gates.")
    sp.add_argument("atlas")
    sp.add_argument("ref_m64")
    sp.add_argument("--rom", choices=["jp", "us"])
    sp.add_argument("--max-loops", type=int, default=30)
    sp.add_argument("--from-frame0", action="store_true", help="audit from frame 0 instead of the default course-entry start")
    sp.add_argument("--from", dest="from_frame", type=int, help="first audited frame, inclusive. Replay starts at power-on")
    sp.add_argument("--to", dest="to_frame", type=int, help="last audited frame, inclusive (default: movie end)")
    sp.add_argument("--max-root-frames", type=int, help="fail if ROOT FALLTHROUGH frames exceed this (default: 0; pass -1 to disable)")
    sp.add_argument("--max-loop-pct", type=float, help="fail if CONTROLLABLE LOOPS %% exceeds this (default: 1.0; pass 100 to disable)")
    sp.add_argument("--threads", type=int, default=2, help="RAYON_NUM_THREADS if not already set (default 2)")
    sp.add_argument("--no-validate", action="store_true", help="skip the `atlas_audit validate` lint that runs first")
    sp.add_argument("extra", nargs="*", help="extra args after `--` are passed to atlas_audit")

    sp = add("plan-route", cmd_plan_route, "Compute the 3-level Nested SCC Condensation DAG, reachable mod-64 phase shifts, and optimal legal reorderings.",
             "examples:\n  venturi_cli.py gate plan-route runs/ds_swarm/shared_notes/phase_tails/full_120star_phase_rng_cache.json\n"
             "  venturi_cli.py gate plan-route full_120star_phase_rng_cache.json --course SL,CCM,JRB\n"
             "  venturi_cli.py gate plan-route full_120star_phase_rng_cache.json --course SL --upstream-save 24 --json")
    sp.add_argument("input", help="path to full_120star_phase_rng_cache.json or a RouteGraphSpec JSON")
    sp.add_argument("--course", help="comma-separated course filter for detailed phase-shift tables (e.g. SL,CCM,JRB)")
    sp.add_argument("--upstream-save", type=int, help="filter phase-shift rows matching this upstream save (mod 64)")
    sp.add_argument("--max-pad", type=int, default=0, help="maximum menu-pad frames per visit (default: 0 = exact 0-pad)")
    sp.add_argument("--no-strict-rng", dest="strict_rng", action="store_false", default=True,
                    help="allow reordering across consecutive RNG-sensitive visits (shows relaxed phase shifts)")
    sp.add_argument("--limit", type=int, default=32, help="max phase-shift rows printed per course (default: 32)")

    sp = add("gpu", cmd_gpu, "Inspect, start, or invoke RTX GPU sidecar & gate-trivialisation tools (auto-selects CUDA/Triton venv).",
             "examples:\n"
             "  venturi_cli.py gpu status            # RTX utilization + :18099 Op8/Op9 stats\n"
             "  venturi_cli.py gpu start             # ensure :18099 Triton sidecar is running\n"
             "  venturi_cli.py gpu mitm -- --help    # run GPU 2^24 0f-toggle MITM solver\n"
             "  venturi_cli.py gpu midlevel -- --help # run mid-level 0f manip miner\n"
             "  venturi_cli.py gpu reorg -- --help   # run GPU hub-bridge / reorg planner\n"
             "  venturi_cli.py gpu dag -- stats --rom jp # query/reconstruct SQLite replay DAG")
    sp.add_argument("action", choices=commands.ACTIONS["gpu"],
                    help="GPU action or script to execute (in-process CUDA/Triton or auto-started sidecar)")
    sp.add_argument("extra", nargs="*", help="arguments forwarded after `--` to the GPU script")

    sp = add("convert-cam", cmd_convert_cam,
             "Bidirectional SM64 camera-mode input converter (Lakitu cf=0x0 <-> Mario/Fixed cf=0x4) via exact gArctanTable stick inversion.",
             "examples:\n"
             "  # Switch a cf=0x0 (Lakitu) replay BACK to cf=0x4 (Mario) at f=117230 (+4f pause toggle):\n"
             "  venturi_cli.py convert-cam -- --in wr_128804.m64 --rom us --inject-pause-toggle --at 117230 --target-mode mario --out /tmp/out_cf4.m64\n"
             "  # Remove a 4f pause toggle at f=117230 (cf=0x4 -> cf=0x0, -4f):\n"
             "  venturi_cli.py convert-cam -- --in 7310M.m64 --rom us --remove-pause-toggle --at 117230 --out /tmp/out_cf0.m64\n"
             "  # Port a segment onto an existing prefix already in the target camera mode:\n"
             "  venturi_cli.py convert-cam -- --in src.m64 --rom us --prefix prefix_cf0.m64 --ref-from 124582 --to 125671 --out /tmp/seg_cf0.m64\n"
             "pass all flags after `--` (see `python3 tools/convert_camera_mode.py --help`).")
    sp.add_argument("extra", nargs="*", help="arguments forwarded after `--` to tools/convert_camera_mode.py")

    sp = add("vi-score", cmd_vi_score,
             "Real-N64 per-visit VI scorer: dur_vis / lag_vis per V### (libmupen64plus, +1f boot, fresh EEPROM) + RDP lag-risk breakdown.",
             "examples:\n"
             "  venturi_cli.py vi-score -- score --m64 wr.m64 --rom us --out vi_wr.json --visits V089..V099\n"
             "  venturi_cli.py vi-score -- bench --rom us --m64 7310M.m64 --label 7310M --m64 wr.m64 --label wr --out-dir runs/vi_bench\n"
             "  venturi_cli.py vi-score -- self-test\n"
             "  venturi_cli.py vi-score -- score --backend ares-gpu --m64 wr.m64 --rom us   # vis_ares (cycle-counted CPU+RSP)\n"
             "pass all flags after `--` (see `python3 tools/vi_scorer.py --help`).")
    sp.add_argument("extra", nargs="*", help="arguments forwarded after `--` to tools/vi_scorer.py")

    for verb, leaf in commands.GROUPS["vi"].items():
        if leaf.mode == "scorer" and verb != "score":
            child = groups["vi"].add_parser(verb, help=f"Run VI scorer {verb}")
            child.set_defaults(fn=cmd_vi_score, cmd=leaf.owner)

    sp = add("vi-proxy", cmd_vi_proxy,
             "Fast per-frame VI-lag proxy from SM64 RAM (frustum-visible objs/billboards/water) + ridge calibration vs "
             "vi-score traces + camera-steer lag-edit candidates (never SL/CCM).",
             "examples:\n"
             "  venturi_cli.py vi-proxy -- features --m64 wr.m64 --rom us --out feats.npz\n"
             "  venturi_cli.py vi-proxy -- calibrate --feats feats.npz --trace mupen_trace.json --window 30 --out model.json\n"
             "  venturi_cli.py vi-proxy -- suggest --feats feats.npz --model model.json --top 10\n"
             "  venturi_cli.py vi-proxy -- self-test\n"
             "candidates MUST then be scored with `vi-score -- score --backend mupen|ares|ares-gpu` and Frame-0 verified.")
    sp.add_argument("extra", nargs="*", help="arguments forwarded after `--` to tools/gpu_vi_proxy.py")

    sp = add("lag-post", cmd_lag_post,
             "Camera-only real-N64 lag post-processor: C/R camera variants + exact stick inverse, keeps only strictly lower dur_vis + Frame-0 OK.",
             "examples:\n"
             "  venturi_cli.py lag-post -- --in wr.m64 --rom us --visit V098 --vi-json vi_wr.json --out wr_lagpost.m64\n"
             "  venturi_cli.py lag-post -- --in wr.m64 --rom us --all-laggy --top 3 --vi-json vi_wr.json --out wr_lagpost.m64\n"
             "  venturi_cli.py lag-post -- self-test\n"
             "pass all flags after `--` (see `python3 tools/lag_postprocess.py --help`).")
    sp.add_argument("extra", nargs="*", help="arguments forwarded after `--` to tools/lag_postprocess.py")

    sp = add("seed-census", cmd_seed_census,
             "Seed-wide divergence census: poke every entry RNG (+gt deltas) at a visit/window entry, replay the movie's own "
             "inputs, report PASS X/N, divergence Pareto + gObjectPool culprit, and optionally ingest passing edges into the DAG.",
             "examples:\n"
             "  venturi_cli.py gate census my.m64 --rom jp --visit V081                      # 512-seed triage (~10s)\n"
             "  venturi_cli.py gate census my.m64 --rom jp --visit V081 --seeds all --gt-mods 0,-1 \\\n"
             "      --out runs/census_v081.json --ingest-dag                              # + DAG edges/census rows\n"
             "  venturi_cli.py gate census my.m64 --rom us --from 104008 --to 104668 --seeds 2048 --exit-tol 5\n"
             "  venturi_cli.py gpu dag -- ingest-census --rom jp --json runs/census_v081.json  # ingest later\n"
             "all flags are forwarded verbatim; see `venturi_cli.py gate census --help` for the full list.")
    sp.add_argument("extra", nargs="*", help="arguments forwarded to tools/seed_census.py")

    sp = add("splice-bench", cmd_splice_bench,
             "Autosplice readiness benchmark: frozen foreign entry states (rng, dgt, entry_mode) through T0 verbatim / "
             "T1 0f absorb / T2 hub dial / T3 re-solve tiers -> SOLVED-0F | SOLVED-SEARCH | PARTIAL | UNSOLVED.",
             "examples:\n"
             "  venturi_cli.py splice bench --m64 my.m64 --rom jp --visit HMC:100c --n 8\n"
             "  venturi_cli.py splice bench --m64 my.m64 --rom jp --preset hardpoints --out scorecard.json\n"
             "all flags are forwarded verbatim; see `venturi_cli.py splice bench --help` for the full list.")
    sp.add_argument("extra", nargs="*", help="arguments forwarded to tools/splice_bench.py")

    sp = add("autosplice", cmd_autosplice,
             "Unified 4-tier segment/IL autosplicer: ingest an IL (start_type=1) or prefix (start_type=2) .m64 "
             "at a visit/frame into a full 120* .m64 via T0 Freewheel -> T1 Forward Absorb -> T2 Backward Spread -> T3 atlas_search.",
             "examples:\n"
             "  venturi_cli.py splice auto --segment il.m64 --into wr.m64 --rom us --at-level 14 --at-stars 117 --out out.m64\n"
             "  venturi_cli.py splice auto --manifest sheet.json --into wr.m64 --rom us --report-md table.md\n"
             "all flags are forwarded verbatim; see `venturi_cli.py splice auto --help` for the full list.")
    sp.add_argument("extra", nargs="*", help="arguments forwarded to tools/autosplice.py")

    sp = add("midlevel-0f", cmd_midlevel_0f,
             "0f mid-level RNG manip & Class-C divergence absorber (stick1, wiggle2, snow cam, btn): mine toggle banks, "
             "solve exact target RNG seeds via 1/2-site MITM, or absorb mid-level divergences in-place at 0f cost.",
             "examples:\n"
             "  venturi_cli.py gate midlevel-0f mine my.m64 --rom jp --from 18500 --to 18625 --out bank.json\n"
             "  venturi_cli.py gate midlevel-0f solve --bank bank.json --target-rng 0x3f3e --out fixed.m64\n"
             "  venturi_cli.py gate midlevel-0f absorb broken.m64 --ref master.m64 --rom jp --at 18629 --offset 31 --out fixed.m64\n"
             "all flags are forwarded verbatim; see `venturi_cli.py gate midlevel-0f --help` for full subcommand help.")
    sp.add_argument("extra", nargs="*", help="arguments forwarded to tools/midlevel_0f.py")

    sp = add("gate-map", cmd_gate_map,
             "Downstream gate map for a stranded prefix: seam D / RNG call gap, actual splice tracking, per-visit "
             "hub-frame phase probe + gt sweep + seed census -> gate class (clear/gt_window/envfx_phase/rng_set/"
             "rng_needle), and a modular phase plan (pure-gt pads + same-course reorder sets with door-RNG gaps).",
             "examples:\n"
             "  venturi_cli.py gate map prefix.m64 --ref master.m64 --rom us --seeds 32 --workers 2\n"
             "  venturi_cli.py gate map prefix.m64 --ref master.m64 --rom jp --courses LLL,SSL,SL,TTC --json --out gm.json\n"
             "all flags are forwarded verbatim; see `venturi_cli.py gate map --help`.")
    sp.add_argument("extra", nargs="*", help="arguments forwarded to tools/gate_map.py")

    sp = add("archive", cmd_archive, "Seamless 30 TiB Google Drive archive (gdrive:sm64_rclone/{hashmaps,replays}) for DAG, hashmaps, packs, runs, and .m64s.",
             "examples:\n"
             "  venturi_cli.py archive status                        # Drive quota + bundle counts\n"
             "  venturi_cli.py archive sync-db                       # back up DAG + hashmaps + packs + masters\n"
             "  venturi_cli.py archive push runs/my_run --delete-local # pack, verify remote size, then free local\n"
             "  venturi_cli.py archive pull replays/runs/foo.tar.gz runs/restored\n"
             "  venturi_cli.py archive offload-old --min-age-min 60 --min-mb 100")
    sp.add_argument("action", choices=commands.ACTIONS["archive"])
    sp.add_argument("path", nargs="?", help="local path (push) or remote archive path (pull)")
    sp.add_argument("dest", nargs="?", help="local destination directory (pull)")
    sp.add_argument("--subdir", help="remote subfolder under gdrive:sm64_rclone/ (hashmaps|replays/runs|replays/masters|replays/shared_notes)")
    sp.add_argument("--tag", help="custom archive name (without extension)")
    sp.add_argument("--delete-local", action="store_true", help="delete local path ONLY after remote size verification passes")
    sp.add_argument("--min-age-min", type=float, default=60.0, help="offload-old: minimum age in minutes (default 60)")
    sp.add_argument("--min-mb", type=float, default=100.0, help="offload-old: minimum uncompressed size in MB (default 100)")
    sp.add_argument("--dry-run", action="store_true", help="offload-old: pack & verify upload without deleting local")

    sp = add("publish", cmd_publish,
             "One-command auto-publish: Frame-0 verify, +1f Mupen64Plus twins, VI cache, runs_manifest.json + pair deltas, "
             "index.json, README benchmark table, npm test/build, commit (+push).",
             "examples:\n"
             "  venturi_cli.py publish --dry-run                    # resolve + hash + plan, write nothing\n"
             "  venturi_cli.py publish --no-push                    # publish current winners, commit locally only\n"
             "  venturi_cli.py publish --us-frames runs/ds_swarm/shared_notes/us_v89_frames_128783_cf0.m64 --no-push\n"
             "defaults: --us-frames/--us-vi = shared_notes/us_v88_vi_267189.m64, --jp-frames/--jp-vi = master_live_120star_jp.m64.\n"
             "every step is cached by SHA-256 (VI traces in sm64-viewer/frontend/public/delta/vi_<id>.json).")
    import publish_viewer
    publish_viewer.add_publish_args(sp)

    argv, passthru = commands.prepare(argv)
    args = p.parse_args(argv)
    args.extra = list(getattr(args, "extra", None) or []) + passthru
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
