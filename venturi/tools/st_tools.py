#!/usr/bin/env python3
"""st_tools.py -- Inspect Mupen64-RR / Mupen64Plus `.st` savestates and generate `.st` + trimmed `start_type=1` `.m64` clips headlessly.

Subcommands:
  load-st <file.st> [--rom jp|us] [--m64 <clip.m64>] [--anchor-m64 <poweron.m64>] [--max-search-frames N] [--json]
      Decompresses LZ4-framed (v1.4+), gzip, or uncompressed `.st` savestates, locates 8MB RDRAM dynamically
      via N64 `osRomBase = 0xB0000000` at phys `+0x308`, decodes SM64 Mario/Level/TTC/PlayMode/WarpDest/Lakitu/GT/RNG,
      and optionally aligns & replay-verifies an `.m64` clip against JP/US WASM.

  make-st --rom <jp|us|path.z64> --m64 <movie.m64> --frame <F> --out-st <out.st> [--out-m64 <trimmed.m64>] [--json]
      Runs `libmupen64plus.so.2` headlessly (with built-in cached dummy GFX/Audio + M64-Input plugins and
      `mupen64plus-rsp-hle.so`), replays `<movie.m64>` to input frame `<F>`, writes a genuine `.st` savestate,
      and optionally exports a trimmed `start_type=1` `.m64` starting at the exact saved input frame.
"""
import argparse
import ctypes
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

# Self-bootstrap into project venv if sm64_binds is needed (only required for WASM replay verification).
_VENVS = [
    "/workspaces/sm64-combined/sm64-binds-jp/python/.venv/bin/python3",
    "/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python3",
]

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if TOOLS_DIR not in sys.path:
    sys.path.insert(0, TOOLS_DIR)

# ---------------------------------------------------------------------------
# Constants & N64 SM64 Symbol Tables (verified on JP & US N64 RDRAM)
# ---------------------------------------------------------------------------
LZ4_FRAME_MAGIC = b"\x04\x22\x4d\x18"
GZIP_MAGIC = b"\x1f\x8b"
M64P_SAVE_MAGIC = b"M64+SAVE"
OS_ROM_BASE = 0xB0000000
OS_ROM_BASE_PHYS = 0x308
RDRAM_SIZE_8MB = 0x800000
RDRAM_SIZE_4MB = 0x400000

KNOWN_ROM_MD5 = {
    # JP (z64 / v64 / n64)
    "85D61F5525AF708C9F1E84DCE6DC10E9": "jp",
    "73C72657B1320FAF2A6AEA0E0A3DE45A": "jp",
    "DCFEFD52EC2F28F5DCD01BCCAB8AEEE5": "jp",
    # US (z64 / v64 / n64)
    "20B854B239203BAF6C961B850A4A51A2": "us",
    "165A9558B7539507E73E7AFECFFB200C": "us",
    "49FBF9C744C458405F685D42B762A0BE": "us",
}

DEFAULT_ROMS = {
    "jp": "/workspaces/sm64-combined/sm64-AI-binds/baserom.jp.z64",
    "us": "/workspaces/sm64-combined/sm64-AI-binds/baserom.us.z64",
}

N64_ADDRS = {
    "jp": {
        "gMarioStates": 0x80339E00,
        "sCurrPlayMode": 0x80339EC8,
        "sWarpDest": 0x80339ED8,
        "gCurrLevelNum": 0x8032CE98,
        "gCurrCourseNum": 0x8033A756,
        "gCurrActNum": 0x8033A758,
        "gCurrAreaIndex": 0x8033A75A,
        "gTTCSpeedSetting": 0x8035FEE8,
        "gLakituState": 0x8033B328,
        "gGlobalTimer": 0x8032C694,
        "gRandomSeed16": 0x8038EEE0,
    },
    "us": {
        "gMarioStates": 0x8033B170,
        "sCurrPlayMode": 0x8033B238,
        "sWarpDest": 0x8033B248,
        "gCurrLevelNum": 0x8032DDF8,
        "gCurrCourseNum": 0x8033BAC6,
        "gCurrActNum": 0x8033BAC8,
        "gCurrAreaIndex": 0x8033BACA,
        "gTTCSpeedSetting": 0x80361258,
        "gLakituState": 0x8033C698,
        "gGlobalTimer": 0x8032D5D4,
        "gRandomSeed16": 0x8038EEE0,
    },
}

TTC_SPEED_NAMES = {0: "SLOW", 1: "FAST", 2: "RANDOM", 3: "STOPPED"}
PLAY_MODE_NAMES = {
    0: "NORMAL",
    2: "PAUSED",
    3: "CHANGE_AREA",
    4: "CHANGE_LEVEL",
    5: "FRAME_ADVANCE",
}
WARP_TYPE_NAMES = {0: "NOT_WARPING", 1: "CHANGE_LEVEL", 2: "CHANGE_AREA", 3: "SAME_AREA"}

LIBMUPEN64PLUS = "/usr/lib/x86_64-linux-gnu/libmupen64plus.so.2"
RSP_HLE_PLUGIN = "/usr/lib/x86_64-linux-gnu/mupen64plus/mupen64plus-rsp-hle.so"
MUPEN64PLUS_DATA_DIR = "/usr/share/games/mupen64plus"


class StToolsError(Exception):
    pass


# ---------------------------------------------------------------------------
# LZ4 Frame Decompression (liblz4.so.1 ctypes + pure-Python fallback)
# ---------------------------------------------------------------------------
def _lz4_decompress_block_py(src: bytes, pos: int, size: int, history: bytearray) -> bytes:
    """Decode one raw LZ4 block starting at src[pos:pos+size]."""
    end = pos + size
    out = bytearray()
    while pos < end:
        token = src[pos]
        pos += 1
        lit_len = token >> 4
        if lit_len == 15:
            while True:
                b = src[pos]
                pos += 1
                lit_len += b
                if b != 255:
                    break
        out.extend(src[pos:pos + lit_len])
        pos += lit_len
        if pos >= end:
            break
        offset = src[pos] | (src[pos + 1] << 8)
        pos += 2
        if offset == 0:
            raise StToolsError("invalid LZ4 block: zero match offset")
        match_len = (token & 0x0F) + 4
        if (token & 0x0F) == 15:
            while True:
                b = src[pos]
                pos += 1
                match_len += b
                if b != 255:
                    break
        # Copy byte-by-byte to handle overlapping matches and cross-block history.
        if offset <= len(out):
            start = len(out) - offset
            for i in range(match_len):
                out.append(out[start + i])
        else:
            hist_off = offset - len(out)
            if hist_off > len(history):
                raise StToolsError("invalid LZ4 block: offset exceeds history")
            start = len(history) - hist_off
            for i in range(match_len):
                if start + i < len(history):
                    out.append(history[start + i])
                else:
                    out.append(out[start + i - len(history)])
    return bytes(out)


def _decompress_lz4_frame_py(data: bytes) -> bytes:
    """Pure-Python LZ4 frame format decompressor (RFC / lz4_Frame_format.md)."""
    pos = 0
    n = len(data)
    out = bytearray()
    while pos < n:
        if pos + 4 > n:
            break
        magic = data[pos:pos + 4]
        if magic != LZ4_FRAME_MAGIC:
            # Skip skippable frames (0x184D2A50..0x184D2A5F).
            m_u32 = struct.unpack_from("<I", data, pos)[0]
            if 0x184D2A50 <= m_u32 <= 0x184D2A5F and pos + 8 <= n:
                skip = struct.unpack_from("<I", data, pos + 4)[0]
                pos += 8 + skip
                continue
            raise StToolsError(f"unexpected LZ4 frame magic {magic.hex()} at offset {pos}")
        pos += 4
        flg = data[pos]
        _bd = data[pos + 1]
        pos += 2
        block_indep = bool(flg & 0x20)
        block_checksum = bool(flg & 0x10)
        content_size = bool(flg & 0x08)
        content_checksum = bool(flg & 0x04)
        dict_id = bool(flg & 0x01)
        if content_size:
            pos += 8
        if dict_id:
            pos += 4
        pos += 1  # header checksum
        history = bytearray()
        while pos + 4 <= n:
            blk_hdr = struct.unpack_from("<I", data, pos)[0]
            pos += 4
            if blk_hdr == 0:
                break
            uncompressed = bool(blk_hdr & 0x80000000)
            blk_size = blk_hdr & 0x7FFFFFFF
            if uncompressed:
                chunk = data[pos:pos + blk_size]
            else:
                chunk = _lz4_decompress_block_py(data, pos, blk_size, history)
            pos += blk_size
            if block_checksum:
                pos += 4
            out.extend(chunk)
            if not block_indep:
                history.extend(chunk)
                if len(history) > 65536:
                    del history[:-65536]
        if content_checksum:
            pos += 4
    return bytes(out)


def decompress_lz4_frame(data: bytes) -> bytes:
    """Decompress an LZ4-framed payload using liblz4.so.1 if available, else pure Python."""
    try:
        lib = ctypes.CDLL("liblz4.so.1")
    except OSError:
        return _decompress_lz4_frame_py(data)
    dctx = ctypes.c_void_p()
    if lib.LZ4F_createDecompressionContext(ctypes.byref(dctx), 100) != 0:
        return _decompress_lz4_frame_py(data)
    try:
        src = ctypes.create_string_buffer(data, len(data))
        dst = ctypes.create_string_buffer(1 << 20)
        src_pos = 0
        chunks = []
        while src_pos < len(data):
            dst_sz = ctypes.c_size_t(len(dst))
            src_sz = ctypes.c_size_t(len(data) - src_pos)
            ret = lib.LZ4F_decompress(
                dctx, dst, ctypes.byref(dst_sz),
                ctypes.byref(src, src_pos), ctypes.byref(src_sz), None,
            )
            if lib.LZ4F_isError(ret):
                raise StToolsError(f"liblz4 LZ4F_decompress failed (code {ret})")
            if dst_sz.value:
                chunks.append(dst.raw[:dst_sz.value])
            if src_sz.value == 0 and dst_sz.value == 0:
                break
            src_pos += src_sz.value
            if ret == 0:
                break
        return b"".join(chunks)
    finally:
        lib.LZ4F_freeDecompressionContext(dctx)


def decompress_savestate(data: bytes) -> tuple[bytes, str]:
    """Return `(decompressed_bytes, container)` for LZ4-framed, gzip, or raw `.st` data."""
    if data.startswith(LZ4_FRAME_MAGIC):
        return decompress_lz4_frame(data), "lz4"
    if data.startswith(GZIP_MAGIC):
        return gzip.decompress(data), "gzip"
    return data, "raw"


# ---------------------------------------------------------------------------
# Savestate Header + Dynamic RDRAM Extraction
# ---------------------------------------------------------------------------
def _extract_header_info(raw: bytes) -> dict:
    if raw.startswith(M64P_SAVE_MAGIC) and len(raw) >= 44:
        version = struct.unpack_from(">I", raw, 8)[0]
        md5_bytes = raw[12:44]
        md5 = md5_bytes.decode("ascii", errors="ignore").strip("\x00").upper()
        return {"format": "mupen64plus", "version": f"0x{version:08x}", "rom_md5": md5}
    if len(raw) >= 32:
        cand = raw[:32]
        if all(c in b"0123456789abcdefABCDEF" for c in cand):
            return {"format": "mupen64rr", "version": None, "rom_md5": cand.decode("ascii").upper()}
    return {"format": "unknown", "version": None, "rom_md5": None}


def extract_rdram(raw: bytes) -> tuple[bytes, int, str]:
    """Dynamically locate N64 RDRAM by scanning for `osRomBase = 0xB0000000` at phys `+0x308`.

    Returns `(be_rdram, rdram_offset, storage_endianness)` where `be_rdram` is canonical
    N64 big-endian RDRAM (8 MB if available, else 4 MB).
    """
    scan_limit = min(len(raw) - 4, 0x4000)
    rdram_off = None
    storage_endian = None
    for off in range(OS_ROM_BASE_PHYS, scan_limit, 4):
        val_le = struct.unpack_from("<I", raw, off)[0]
        if val_le == OS_ROM_BASE:
            cand = off - OS_ROM_BASE_PHYS
            if cand + RDRAM_SIZE_4MB <= len(raw):
                rdram_off = cand
                storage_endian = "le32"
                break
        val_be = struct.unpack_from(">I", raw, off)[0]
        if val_be == OS_ROM_BASE:
            cand = off - OS_ROM_BASE_PHYS
            if cand + RDRAM_SIZE_4MB <= len(raw):
                rdram_off = cand
                storage_endian = "be32"
                break
    if rdram_off is None:
        raise StToolsError(
            "could not locate N64 RDRAM (osRomBase = 0xB0000000 at phys +0x308 not found in first 16KB)"
        )
    size = RDRAM_SIZE_8MB if rdram_off + RDRAM_SIZE_8MB <= len(raw) else RDRAM_SIZE_4MB
    chunk = raw[rdram_off:rdram_off + size]
    if storage_endian == "le32":
        be = bytearray(size)
        be[0::4] = chunk[3::4]
        be[1::4] = chunk[2::4]
        be[2::4] = chunk[1::4]
        be[3::4] = chunk[0::4]
        return bytes(be), rdram_off, storage_endian
    return chunk, rdram_off, storage_endian


# ---------------------------------------------------------------------------
# SM64 State Decoding
# ---------------------------------------------------------------------------
def _score_rom_guess(rdram: bytes, rom: str) -> int:
    A = N64_ADDRS[rom]
    m = A["gMarioStates"] & 0x7FFFFF
    lv = struct.unpack_from(">h", rdram, A["gCurrLevelNum"] & 0x7FFFFF)[0]
    act = struct.unpack_from(">I", rdram, m + 0x0C)[0]
    pos = struct.unpack_from(">fff", rdram, m + 0x3C)
    area_ptr = struct.unpack_from(">I", rdram, m + 0x94)[0]
    lak_act = struct.unpack_from(">I", rdram, (A["gLakituState"] & 0x7FFFFF) + 0xB8)[0]
    score = 0
    if 0 <= lv <= 36:
        score += 2
    if all(math.isfinite(c) and abs(c) <= 65536.0 for c in pos):
        score += 2
    if 0x80000000 <= area_ptr <= 0x807FFFFF:
        score += 3
    if act != 0 and act == lak_act:
        score += 4
    elif act in (0x0C400201, 0x04000440, 0x03000880, 0x03000888, 0x0188088A, 0x00001300):
        score += 2
    return score


def detect_sm64_rom(rdram: bytes, rom_md5: str | None = None, rom_override: str | None = None) -> str:
    if rom_override in ("jp", "us"):
        return rom_override
    if rom_md5 and rom_md5 in KNOWN_ROM_MD5:
        return KNOWN_ROM_MD5[rom_md5]
    jp_score = _score_rom_guess(rdram, "jp")
    us_score = _score_rom_guess(rdram, "us")
    return "jp" if jp_score >= us_score else "us"


def parse_sm64_state(rdram: bytes, rom: str) -> dict:
    """Decode key SM64 globals from canonical big-endian N64 RDRAM."""
    A = N64_ADDRS[rom]

    def ru32(addr):
        return struct.unpack_from(">I", rdram, addr & 0x7FFFFF)[0]

    def ri16(addr):
        return struct.unpack_from(">h", rdram, addr & 0x7FFFFF)[0]

    def ru16(addr):
        return struct.unpack_from(">H", rdram, addr & 0x7FFFFF)[0]

    def rf32(addr):
        return struct.unpack_from(">f", rdram, addr & 0x7FFFFF)[0]

    def rvec3f(addr):
        return [round(rf32(addr), 4), round(rf32(addr + 4), 4), round(rf32(addr + 8), 4)]

    m = A["gMarioStates"]
    action = ru32(m + 0x0C)
    prev_action = ru32(m + 0x10)
    action_state = ru16(m + 0x18)
    action_timer = ru16(m + 0x1A)
    pitch = ri16(m + 0x2C)
    yaw = ri16(m + 0x2E)
    pos = rvec3f(m + 0x3C)
    vel = rvec3f(m + 0x48)
    forward_vel = round(rf32(m + 0x54), 4)
    coins = ri16(m + 0xA8)
    stars = ri16(m + 0xAA)
    health = ri16(m + 0xAE)

    level = ri16(A["gCurrLevelNum"])
    course = ri16(A["gCurrCourseNum"])
    act_num = ri16(A["gCurrActNum"])
    area = ri16(A["gCurrAreaIndex"])
    ttc_speed = ri16(A["gTTCSpeedSetting"])
    play_mode = ri16(A["sCurrPlayMode"])

    wd = A["sWarpDest"] & 0x7FFFFF
    warp_type, warp_level, warp_area, warp_node = rdram[wd], rdram[wd + 1], rdram[wd + 2], rdram[wd + 3]
    warp_arg = struct.unpack_from(">I", rdram, wd + 4)[0]

    lak = A["gLakituState"]
    lakitu = {
        "cur_focus": rvec3f(lak + 0x00),
        "cur_pos": rvec3f(lak + 0x0C),
        "goal_focus": rvec3f(lak + 0x18),
        "goal_pos": rvec3f(lak + 0x24),
        "focus": rvec3f(lak + 0x80),
        "pos": rvec3f(lak + 0x8C),
        "yaw": ri16(lak + 0x7C),
        "next_yaw": ri16(lak + 0x7E),
        "last_action": f"0x{ru32(lak + 0xB8):08x}",
    }

    global_timer = ru32(A["gGlobalTimer"])
    rng_seed = ru16(A["gRandomSeed16"])

    return {
        "rom": rom,
        "mario": {
            "pos": pos,
            "vel": vel,
            "forward_vel": forward_vel,
            "action": f"0x{action:08x}",
            "action_int": action,
            "prev_action": f"0x{prev_action:08x}",
            "action_state": action_state,
            "action_timer": action_timer,
            "yaw": yaw,
            "pitch": pitch,
            "coins": coins,
            "stars": stars,
            "health": f"0x{health & 0xFFFF:04x}",
        },
        "gCurrLevelNum": level,
        "gCurrCourseNum": course,
        "gCurrActNum": act_num,
        "gCurrAreaIndex": area,
        "gTTCSpeedSetting": ttc_speed,
        "gTTCSpeedName": TTC_SPEED_NAMES.get(ttc_speed, str(ttc_speed)),
        "sCurrPlayMode": play_mode,
        "sCurrPlayModeName": PLAY_MODE_NAMES.get(play_mode, str(play_mode)),
        "sWarpDest": {
            "type": warp_type,
            "type_name": WARP_TYPE_NAMES.get(warp_type, str(warp_type)),
            "level": warp_level,
            "area": warp_area,
            "node": warp_node,
            "arg": f"0x{warp_arg:08x}",
        },
        "gLakituState": lakitu,
        "gGlobalTimer": global_timer,
        "gRandomSeed16": f"0x{rng_seed:04x}",
        "gRandomSeed16_int": rng_seed,
    }


def load_st_file(path: str | Path, rom: str | None = None) -> dict:
    """Load, decompress, locate RDRAM, and decode SM64 state from a `.st` file."""
    data = Path(path).read_bytes()
    raw, container = decompress_savestate(data)
    hdr = _extract_header_info(raw)
    rdram, rdram_off, endian = extract_rdram(raw)
    detected_rom = detect_sm64_rom(rdram, hdr["rom_md5"], rom)
    state = parse_sm64_state(rdram, detected_rom)
    return {
        "file": str(path),
        "compressed_size": len(data),
        "decompressed_size": len(raw),
        "container": container,
        "format": hdr["format"],
        "version": hdr["version"],
        "rom_md5": hdr["rom_md5"],
        "rdram_offset": f"0x{rdram_off:x}",
        "rdram_size": len(rdram),
        "rdram_endian": endian,
        "state": state,
    }


# ---------------------------------------------------------------------------
# .m64 Header / Input Helpers & Optional WASM Frame Alignment
# ---------------------------------------------------------------------------
def read_m64_raw(path: str | Path) -> tuple[bytes, bytes]:
    raw = Path(path).read_bytes()
    if len(raw) < 0x400 or raw[:4] != b"M64\x1a":
        raise StToolsError(f"{path}: not a valid .m64 file (missing M64\\x1a header)")
    return raw[:0x400], raw[0x400:]


def m64_header_info(hdr: bytes, data_len: int) -> dict:
    version = struct.unpack_from("<I", hdr, 0x04)[0]
    vi_count = struct.unpack_from("<I", hdr, 0x0C)[0]
    rerecords = struct.unpack_from("<I", hdr, 0x10)[0]
    start_type = struct.unpack_from("<H", hdr, 0x1C)[0]
    crc1 = struct.unpack_from("<I", hdr, 0xE4)[0]
    country = struct.unpack_from("<H", hdr, 0xE8)[0]
    return {
        "version": version,
        "vi_count": vi_count,
        "rerecord_count": rerecords,
        "start_type": start_type,
        "crc1": f"0x{crc1:08x}",
        "country": f"0x{country:04x}",
        "num_inputs": data_len // 4,
    }


def write_trimmed_start_type1_m64(src_hdr: bytes, src_inputs: bytes, from_frame: int, out_path: str | Path) -> dict:
    """Write a trimmed `start_type=1` (savestate-start) Mupen64-rr compliant `.m64` starting at `from_frame`."""
    total = len(src_inputs) // 4
    if not 0 <= from_frame <= total:
        raise StToolsError(f"from_frame={from_frame} outside [0, {total}]")
    trimmed = src_inputs[from_frame * 4:]
    n_inputs = len(trimmed) // 4
    hdr = bytearray(src_hdr[:0x400])
    # Fix swapped CRC1 bytes to authentic Mupen64-rr on-disk byte order (matches ROM 0x10..0x13).
    swapped = {b"\x0e\x3d\xaa\x4e": b"\x4e\xaa\x3d\x0e", b"\xff\x2b\x5a\x63": b"\x63\x5a\x2b\xff"}
    if bytes(hdr[0xE4:0xE8]) in swapped:
        hdr[0xE4:0xE8] = swapped[bytes(hdr[0xE4:0xE8])]
    if struct.unpack_from("<I", hdr, 0x08)[0] == 0:
        struct.pack_into("<I", hdr, 0x08, 0x56454E54)
    if hdr[0x14] == 0:
        hdr[0x14] = 60  # NTSC vis_per_second
    if hdr[0x15] == 0:
        hdr[0x15] = 1
    if struct.unpack_from("<I", hdr, 0x20)[0] == 0:
        struct.pack_into("<I", hdr, 0x20, 1)
    # Offset 0x0C: vi_count (~2.15 VIs/input + headroom), 0x18: input_count, 0x1C: start_type = 1 (savestate)
    struct.pack_into("<I", hdr, 0x0C, max(n_inputs * 2 + 600, int(n_inputs * 2.15)))
    struct.pack_into("<I", hdr, 0x18, n_inputs)
    struct.pack_into("<H", hdr, 0x1C, 1)
    for off, name in (
        (0x122, b"TAS Video 1.4.0-5"),
        (0x162, b"TAS Audio 1.4.0-5"),
        (0x1A2, b"TAS Input 1.4.0-5"),
        (0x1E2, b"TAS RSP 1.4.0-5"),
    ):
        if hdr[off] == 0:
            hdr[off:off + 64] = name.ljust(64, b"\x00")
    Path(out_path).parent.mkdir(parents=True, exist_ok=True)
    Path(out_path).write_bytes(bytes(hdr) + trimmed)
    return {
        "path": str(out_path),
        "start_type": 1,
        "trimmed_from_frame": from_frame,
        "num_inputs": n_inputs,
    }


def patch_rdram_mario(
    st_bytes: bytes,
    rom: str,
    *,
    action: int | None = None,
    yaw: int | None = None,
    pos: tuple[float, float, float] | None = None,
    vel: tuple[float, float, float] | None = None,
    forward_vel: float | None = None,
) -> bytes:
    """Patch `gMarioStates` fields directly inside a Mupen64Plus or Mupen64-rr `.st` file."""
    raw, container = decompress_savestate(st_bytes)
    be_rdram, rdram_off, endian = extract_rdram(raw)
    be = bytearray(be_rdram)
    m = N64_ADDRS[rom]["gMarioStates"] & 0x7FFFFF
    if action is not None:
        struct.pack_into(">I", be, m + 0x0C, int(action) & 0xFFFFFFFF)
    if yaw is not None:
        # Wrap yaw into signed int16 range
        y16 = ((int(yaw) + 32768) % 65536) - 32768
        struct.pack_into(">h", be, m + 0x2E, y16)
    if pos is not None:
        struct.pack_into(">fff", be, m + 0x3C, *(float(v) for v in pos))
    if vel is not None:
        struct.pack_into(">fff", be, m + 0x48, *(float(v) for v in vel))
    if forward_vel is not None:
        struct.pack_into(">f", be, m + 0x54, float(forward_vel))

    if endian == "le32":
        stored = bytearray(len(be))
        stored[0::4] = be[3::4]
        stored[1::4] = be[2::4]
        stored[2::4] = be[1::4]
        stored[3::4] = be[0::4]
    else:
        stored = be
    out_raw = bytearray(raw)
    out_raw[rdram_off:rdram_off + len(stored)] = stored
    if container == "gzip":
        return gzip.compress(bytes(out_raw), compresslevel=6)
    return bytes(out_raw)


def convert_m64p_to_mupen64rr(m64p_bytes: bytes, *, compress: str = "gzip") -> bytes:
    """Convert a Mupen64Plus (`M64+SAVE` v1.09) `.st` savestate into a Mupen64-rr-lua `.st` savestate.

    Exact structural mapping verified against `mupen64plus-core/src/main/savestates.c` and
    `mupen64/mupen64-rr-lua/src/Core/Memory/Savestates.cpp`:
      - 32B ASCII ROM MD5 + 0x190B hardware registers (rdram..dps, bit-31 of rdram_device_manuf cleared)
      - 8MB RDRAM + 4KB SP_DMEM + 4KB SP_IMEM + 64B PIF_RAM + 24B flashram
      - 1MB tlb_LUT_r + 1MB tlb_LUT_w (first 0x100000 bytes of each 4MB M64+SAVE LUT)
      - llbit(4) + reg[32](256) + zero-extended cp0[32](256) + lo(8) + hi(8) + fgr[32](256) + fcr0(4) + fcr31(4)
      - tlb_e[32](1664) + PC(4) + next_interrupt(4) + next_vi(4 from VI_INT queue entry) + vi_field(4)
      - variable-length event_queue up to 0xFFFFFFFF terminator (with SPECIAL_INT count normalized to 0)
      - is_movie = 0 (4B)
    """
    raw, _ = decompress_savestate(m64p_bytes)
    if not raw.startswith(M64P_SAVE_MAGIC) or len(raw) < 0x1002214 + 2352 + 1024:
        raise StToolsError("input is not a full Mupen64Plus M64+SAVE savestate")

    md5 = raw[12:44]
    regs = bytearray(raw[0x2C:0x1BC])  # 0x190 bytes: rdram..dps
    # Clear rdram_device_manuf_new_fix_bit (1 << 31) so Mupen64-rr does not skip SI DMA.
    manuf = struct.unpack_from("<I", regs, 36)[0] & 0x7FFFFFFF
    struct.pack_into("<I", regs, 36, manuf)

    # Validate Mupen64-rr DMA/flashram invariants before emitting.
    si_dram_addr = struct.unpack_from("<I", regs, 0xDC - 0x20)[0]
    if si_dram_addr > RDRAM_SIZE_8MB - 64:
        raise StToolsError(f"invalid si_dram_addr=0x{si_dram_addr:x} for Mupen64-rr")

    rdram = raw[0x1BC:0x8001BC]
    sp_and_pif = raw[0x8001BC:0x8021FC]  # SP_DMEM(4K) + SP_IMEM(4K) + PIF_RAM(64B)
    flashram = raw[0x8021FC:0x802214]    # 24B
    tlb_lut_r = raw[0x802214:0x902214]   # first 1MB (SM64 maps at 0x10000..0x1007f)
    tlb_lut_w = raw[0xC02214:0xD02214]   # first 1MB

    off = 0x1002214
    llbit_and_reg = raw[off:off + 4 + 256]
    off += 4 + 256
    cp0_u32 = struct.unpack_from("<32I", raw, off)
    off += 128
    cp0_u64 = b"".join(struct.pack("<Q", v) for v in cp0_u32)
    lo_hi_fgr_fcr_tlb = raw[off:off + 8 + 8 + 256 + 4 + 4 + 1664]
    off += 8 + 8 + 256 + 4 + 4 + 1664
    pc, next_int, next_vi, vi_field = struct.unpack_from("<IIII", raw, off)
    off += 16
    q_buf = raw[off:off + 1024]

    # Parse event_queue up to 0xFFFFFFFF terminator; recover next_vi from VI_INT (0x01).
    ev_out = bytearray()
    found_end = False
    for i in range(0, 1024, 8):
        etype = struct.unpack_from("<I", q_buf, i)[0]
        if etype == 0xFFFFFFFF:
            ev_out.extend(struct.pack("<I", 0xFFFFFFFF))
            found_end = True
            break
        ecount = struct.unpack_from("<I", q_buf, i + 4)[0]
        if etype == 0x01 and next_vi == 0:
            next_vi = ecount
        # Mupen64-rr schedules SPECIAL_INT (0x20) at count 0.
        if etype == 0x20:
            ecount = 0
        # Drop Mupen64Plus-only interrupt types (> 0x100) unknown to Mupen64-rr.
        if etype <= 0x100:
            ev_out.extend(struct.pack("<II", etype, ecount))
    if not found_end:
        ev_out.extend(struct.pack("<I", 0xFFFFFFFF))

    first_block = (
        md5
        + bytes(regs)
        + rdram
        + sp_and_pif
        + flashram
        + tlb_lut_r
        + tlb_lut_w
        + llbit_and_reg
        + cp0_u64
        + lo_hi_fgr_fcr_tlb
        + struct.pack("<IIII", pc, next_int, next_vi, vi_field)
    )
    if len(first_block) != 0xA02BB4:
        raise StToolsError(f"internal layout error: first_block={len(first_block):#x} != 0xA02BB4")

    rr_raw = first_block + bytes(ev_out) + struct.pack("<I", 0)  # is_movie = 0
    if compress == "gzip":
        return gzip.compress(rr_raw, compresslevel=6)
    if compress == "raw":
        return rr_raw
    raise StToolsError(f"unsupported compression: {compress}")


def align_and_verify_m64(
    st_info: dict,
    m64_path: str | Path,
    *,
    anchor_m64: str | Path | None = None,
    max_search_frames: int | None = None,
) -> dict:
    """Align a `.st` state against a power-on `.m64` in JP/US WASM and verify clip continuation."""
    hdr, data = read_m64_raw(m64_path)
    meta = m64_header_info(hdr, len(data))
    rom = st_info["state"]["rom"]
    target = st_info["state"]
    t_pos = target["mario"]["pos"]
    t_act = target["mario"]["action_int"]
    t_lv = target["gCurrLevelNum"]
    t_gt = target["gGlobalTimer"]
    t_rng = target["gRandomSeed16_int"]
    t_stars = target["mario"]["stars"]

    if meta["start_type"] == 1 and anchor_m64 is None:
        return {
            "m64": str(m64_path),
            "header": meta,
            "aligned": False,
            "note": "start_type=1 clip requires --anchor-m64 <power_on.m64> to replay from Frame 0 in WASM",
        }

    # Import venturi_cli / sm64_binds lazily (re-exec if running outside project venv).
    try:
        from venturi_cli import Emu, read_m64
    except ImportError as exc:
        raise StToolsError(
            f"WASM replay verification requires the project venv ({_VENVS[0]}): {exc}"
        )

    power_on_path = anchor_m64 if meta["start_type"] == 1 else m64_path
    _, power_pads = read_m64(str(power_on_path))
    limit = len(power_pads) if max_search_frames is None else min(len(power_pads), max_search_frames)
    emu = Emu(rom)
    best = None
    best_snap = None
    for f in range(limit):
        emu.step(power_pads[f])
        st = emu.st
        if st.level != t_lv:
            continue
        pos_err = math.dist(st.pos, t_pos)
        score = pos_err + (0.0 if st.action == t_act else 50.0) + (0.0 if st.stars == t_stars else 200.0)
        if best is None or score < best["score"]:
            best = {
                "frame": emu.frame,
                "score": round(score, 4),
                "pos_err": round(pos_err, 4),
                "pos": [round(v, 4) for v in st.pos],
                "action": f"0x{st.action:08x}",
                "action_match": st.action == t_act,
                "stars": st.stars,
                "stars_match": st.stars == t_stars,
                "gt_wasm": st.gt,
                "gt_st": t_gt,
                "gt_match": st.gt == t_gt,
                "rng_wasm": f"0x{st.rng:04x}",
                "rng_st": f"0x{t_rng:04x}",
                "rng_match": st.rng == t_rng,
            }
            if pos_err < 1.0 and st.action == t_act and st.stars == t_stars:
                best_snap = emu.snapshot()
                if st.gt == t_gt and st.rng == t_rng:
                    break

    replay_result = None
    if best is not None and best["pos_err"] < 1.0:
        if meta["start_type"] == 1:
            _, clip_pads = read_m64(str(m64_path))
        else:
            clip_pads = power_pads[best["frame"]:]
        if best_snap is not None:
            emu.restore(best_snap)
        for p in clip_pads:
            emu.step(p)
        end = emu.st
        replay_result = {
            "clip_frames_replayed": len(clip_pads),
            "end_frame": emu.frame,
            "end_level": end.level,
            "end_area": end.area,
            "end_stars": end.stars,
            "end_coins": end.coins,
            "end_action": f"0x{end.action:08x}",
            "end_pos": [round(v, 4) for v in end.pos],
            "end_rng": f"0x{end.rng:04x}",
        }

    return {
        "m64": str(m64_path),
        "header": meta,
        "aligned": bool(best is not None and best["pos_err"] < 1.0),
        "best_match": best,
        "replay": replay_result,
    }


# ---------------------------------------------------------------------------
# Headless libmupen64plus.so.2 Savestate Generator (`make-st`)
# ---------------------------------------------------------------------------
_HEADLESS_PLUGIN_C = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <mupen64plus/m64p_types.h>
#include <mupen64plus/m64p_common.h>
#include <mupen64plus/m64p_plugin.h>
#include <mupen64plus/m64p_frontend.h>

#if defined(BUILD_GFX)
static GFX_INFO g_gfx;
EXPORT m64p_error CALL PluginStartup(m64p_dynlib_handle h, void *c, void (*d)(void *, int, const char *)) {
    (void)h; (void)c; (void)d; return M64ERR_SUCCESS;
}
EXPORT m64p_error CALL PluginShutdown(void) { return M64ERR_SUCCESS; }
EXPORT int CALL RomOpen(void) { return 1; }
EXPORT void CALL RomClosed(void) {}
EXPORT m64p_error CALL PluginGetVersion(m64p_plugin_type *t, int *v, int *a, const char **n, int *c) {
    if (t) *t = M64PLUGIN_GFX;
    if (v) *v = 0x020000;
    if (a) *a = 0x020200;
    if (n) *n = "venturi-headless-gfx";
    if (c) *c = 0;
    return M64ERR_SUCCESS;
}
EXPORT void CALL ChangeWindow(void) {}
EXPORT int CALL InitiateGFX(GFX_INFO info) { g_gfx = info; return 1; }
EXPORT void CALL MoveScreen(int x, int y) { (void)x; (void)y; }
EXPORT void CALL ProcessDList(void) {
    if (g_gfx.MI_INTR_REG && g_gfx.CheckInterrupts) {
        *g_gfx.MI_INTR_REG |= 0x20; /* MI_INTR_DP */
        g_gfx.CheckInterrupts();
    }
}
EXPORT void CALL ProcessRDPList(void) {
    if (g_gfx.MI_INTR_REG && g_gfx.CheckInterrupts) {
        *g_gfx.MI_INTR_REG |= 0x20;
        g_gfx.CheckInterrupts();
    }
}
EXPORT void CALL ShowCFB(void) {}
EXPORT void CALL UpdateScreen(void) {}
EXPORT void CALL ViStatusChanged(void) {}
EXPORT void CALL ViWidthChanged(void) {}
EXPORT void CALL ReadScreen2(void *d, int *w, int *h, int f) { (void)d; (void)w; (void)h; (void)f; }
EXPORT void CALL SetRenderingCallback(void (*cb)(int)) { (void)cb; }
EXPORT void CALL ResizeVideoOutput(int w, int h) { (void)w; (void)h; }
EXPORT void CALL FBRead(unsigned int a) { (void)a; }
EXPORT void CALL FBWrite(unsigned int a, unsigned int s) { (void)a; (void)s; }
EXPORT void CALL FBGetFrameBufferInfo(void *p) { (void)p; }

#elif defined(BUILD_AUDIO)
EXPORT m64p_error CALL PluginStartup(m64p_dynlib_handle h, void *c, void (*d)(void *, int, const char *)) {
    (void)h; (void)c; (void)d; return M64ERR_SUCCESS;
}
EXPORT m64p_error CALL PluginShutdown(void) { return M64ERR_SUCCESS; }
EXPORT int CALL RomOpen(void) { return 1; }
EXPORT void CALL RomClosed(void) {}
EXPORT m64p_error CALL PluginGetVersion(m64p_plugin_type *t, int *v, int *a, const char **n, int *c) {
    if (t) *t = M64PLUGIN_AUDIO;
    if (v) *v = 0x020000;
    if (a) *a = 0x020000;
    if (n) *n = "venturi-headless-audio";
    if (c) *c = 0;
    return M64ERR_SUCCESS;
}
EXPORT void CALL AiDacrateChanged(int s) { (void)s; }
EXPORT void CALL AiLenChanged(void) {}
EXPORT int CALL InitiateAudio(AUDIO_INFO info) { (void)info; return 1; }
EXPORT void CALL ProcessAList(void) {}
EXPORT void CALL SetSpeedFactor(int p) { (void)p; }
EXPORT void CALL VolumeUp(void) {}
EXPORT void CALL VolumeDown(void) {}
EXPORT int CALL VolumeGetLevel(void) { return 0; }
EXPORT void CALL VolumeSetLevel(int l) { (void)l; }
EXPORT void CALL VolumeMute(void) {}
EXPORT const char * CALL VolumeGetString(void) { return "0%"; }

#elif defined(BUILD_INPUT)
static uint32_t *g_pads = NULL;
static int g_npads = 0;
static int g_input_offset = 0;
static int g_target_frame = 0;
static int g_input_frame = 0;
static int g_saved_frame = -1;
static int g_save_requested = 0;
static int g_save_done = 0;
static int g_load_requested = 0;
static int g_load_done = 0;
static char g_load_st[1024];
static char g_out_st[1024];
static ptr_CoreDoCommand g_core_do_cmd = NULL;

EXPORT void CALL headless_configure(const uint32_t *pads, int npads, int target_frame, int input_offset, const char *load_st, const char *out_st, void *core_do_cmd) {
    free(g_pads);
    g_pads = (uint32_t *)malloc((size_t)(npads > 0 ? npads : 1) * sizeof(uint32_t));
    if (npads > 0) memcpy(g_pads, pads, (size_t)npads * sizeof(uint32_t));
    g_npads = npads;
    g_target_frame = target_frame;
    g_input_offset = input_offset;
    g_input_frame = 0;
    g_saved_frame = -1;
    g_save_requested = 0;
    g_save_done = 0;
    g_load_requested = 0;
    g_load_done = (load_st && load_st[0]) ? 0 : 1;
    snprintf(g_load_st, sizeof(g_load_st), "%s", load_st ? load_st : "");
    snprintf(g_out_st, sizeof(g_out_st), "%s", out_st);
    g_core_do_cmd = (ptr_CoreDoCommand)core_do_cmd;
}
EXPORT int CALL headless_input_frames(void) { return g_input_frame; }
EXPORT int CALL headless_saved_frame(void) { return g_saved_frame >= 0 ? g_saved_frame : g_input_frame; }
EXPORT int CALL headless_save_done(void) { return g_save_done; }
EXPORT void CALL headless_state_cb(void *ctx, m64p_core_param param, int val) {
    (void)ctx;
    if (param == M64CORE_STATE_LOADCOMPLETE) {
        g_load_done = val ? 1 : -1;
        g_input_frame = 0;
        if (!val && g_core_do_cmd) g_core_do_cmd(M64CMD_STOP, 0, NULL);
    }
    if (param == M64CORE_STATE_SAVECOMPLETE) {
        g_save_done = val ? 1 : -1;
        if (g_core_do_cmd) g_core_do_cmd(M64CMD_STOP, 0, NULL);
    }
}
EXPORT void CALL headless_debug_cb(void *ctx, int level, const char *msg) {
    (void)ctx; (void)level; (void)msg;
}
EXPORT m64p_error CALL PluginStartup(m64p_dynlib_handle h, void *c, void (*d)(void *, int, const char *)) {
    (void)h; (void)c; (void)d; return M64ERR_SUCCESS;
}
EXPORT m64p_error CALL PluginShutdown(void) { return M64ERR_SUCCESS; }
EXPORT int CALL RomOpen(void) { return 1; }
EXPORT void CALL RomClosed(void) {}
EXPORT m64p_error CALL PluginGetVersion(m64p_plugin_type *t, int *v, int *a, const char **n, int *c) {
    if (t) *t = M64PLUGIN_INPUT;
    if (v) *v = 0x020000;
    if (a) *a = 0x020100;
    if (n) *n = "venturi-headless-input";
    if (c) *c = 0;
    return M64ERR_SUCCESS;
}
EXPORT void CALL InitiateControllers(CONTROL_INFO ci) {
    for (int i = 0; i < 4; i++) {
        ci.Controls[i].Present = (i == 0) ? 1 : 0;
        ci.Controls[i].RawData = 0;
        ci.Controls[i].Plugin = PLUGIN_NONE;
        ci.Controls[i].Type = CONT_TYPE_STANDARD;
    }
}
EXPORT void CALL ControllerCommand(int Control, unsigned char *Command) { (void)Control; (void)Command; }
EXPORT void CALL ReadController(int Control, unsigned char *Command) { (void)Control; (void)Command; }
EXPORT void CALL GetKeys(int Control, BUTTONS *Keys) {
    if (Control != 0) { Keys->Value = 0; return; }
    if (!g_load_done) {
        if (!g_load_requested) {
            g_load_requested = 1;
            if (g_core_do_cmd) g_core_do_cmd(M64CMD_STATE_LOAD, 0, g_load_st);
        }
        Keys->Value = 0;
        return;
    }
    if (!g_save_requested && g_input_frame >= g_target_frame) {
        g_save_requested = 1;
        g_saved_frame = g_input_frame;
        if (g_core_do_cmd) g_core_do_cmd(M64CMD_STATE_SAVE, 1, g_out_st);
    }
    int idx = g_input_frame + g_input_offset;
    Keys->Value = (idx >= 0 && idx < g_npads) ? g_pads[idx] : 0;
    g_input_frame++;
}
EXPORT void CALL SDL_KeyDown(int k, int s) { (void)k; (void)s; }
EXPORT void CALL SDL_KeyUp(int k, int s) { (void)k; (void)s; }
EXPORT void CALL RenderCallback(void) {}
#endif
"""


def _ensure_headless_plugins() -> tuple[Path, Path, Path]:
    """Compile and cache the tiny dummy GFX/Audio + M64-Input plugins for libmupen64plus."""
    digest = hashlib.sha256(_HEADLESS_PLUGIN_C.encode()).hexdigest()[:12]
    cache = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "venturi_st_tools" / digest
    cache.mkdir(parents=True, exist_ok=True)
    paths = [cache / f"{tag}.so" for tag in ("gfx", "audio", "input")]
    if all(p.exists() for p in paths):
        return tuple(paths)
    src = cache / "headless_plugins.c"
    src.write_text(_HEADLESS_PLUGIN_C)
    for tag, macro, out in zip(("gfx", "audio", "input"), ("BUILD_GFX", "BUILD_AUDIO", "BUILD_INPUT"), paths):
        tmp_out = cache / f"{tag}.{os.getpid()}.so"
        subprocess.run(
            ["gcc", "-shared", "-fPIC", "-O2", f"-D{macro}", str(src), "-o", str(tmp_out)],
            check=True,
            capture_output=True,
            text=True,
        )
        os.replace(tmp_out, out)
    return tuple(paths)


def resolve_rom_path(rom_spec: str) -> tuple[Path, str | None]:
    if rom_spec in DEFAULT_ROMS:
        p = Path(DEFAULT_ROMS[rom_spec])
        if not p.exists():
            raise StToolsError(f"default {rom_spec.upper()} ROM not found at {p}")
        return p, rom_spec
    p = Path(rom_spec)
    if not p.exists():
        raise StToolsError(f"ROM file not found: {rom_spec}")
    md5 = hashlib.md5(p.read_bytes()).hexdigest().upper()
    return p, KNOWN_ROM_MD5.get(md5)


def _run_headless_mupen(
    rom_path: Path,
    raw_inputs: bytes,
    target_frame: int,
    out_st_path: Path,
    *,
    load_st_path: Path | None = None,
    input_offset: int = 0,
) -> tuple[int, int]:
    """Run headless libmupen64plus against a fresh blank-EEPROM directory and save `out_st_path`."""
    if not Path(LIBMUPEN64PLUS).exists():
        raise StToolsError(f"libmupen64plus not found at {LIBMUPEN64PLUS}")
    if not Path(RSP_HLE_PLUGIN).exists():
        raise StToolsError(f"mupen64plus-rsp-hle.so not found at {RSP_HLE_PLUGIN}")
    n_inputs = len(raw_inputs) // 4
    gfx_so, aud_so, inp_so = _ensure_headless_plugins()
    out_st_path.parent.mkdir(parents=True, exist_ok=True)

    pad_count = max(1, n_inputs)
    pads_buf = (ctypes.c_uint32 * pad_count)()
    if n_inputs > 0:
        ctypes.memmove(pads_buf, raw_inputs, n_inputs * 4)

    rom_bytes = rom_path.read_bytes()
    core = ctypes.CDLL(LIBMUPEN64PLUS)
    rsp = ctypes.CDLL(RSP_HLE_PLUGIN)
    gfx = ctypes.CDLL(str(gfx_so))
    aud = ctypes.CDLL(str(aud_so))
    inp = ctypes.CDLL(str(inp_so))

    core.CoreStartup.argtypes = [
        ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p,
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
    ]
    core.CoreDoCommand.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_void_p]
    core.CoreAttachPlugin.argtypes = [ctypes.c_int, ctypes.c_void_p]
    core.CoreDetachPlugin.argtypes = [ctypes.c_int]
    for p in (gfx, aud, inp, rsp):
        p.PluginStartup.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]

    with tempfile.TemporaryDirectory(prefix="venturi_m64p_") as cfg_dir:
        prev_xdg_data = os.environ.get("XDG_DATA_HOME")
        os.environ["XDG_DATA_HOME"] = cfg_dir  # Always isolate EEPROM (.eep) to blank temp dir!
        try:
            rc = core.CoreStartup(
                0x020001, cfg_dir.encode(), MUPEN64PLUS_DATA_DIR.encode(),
                None, inp.headless_debug_cb, None, inp.headless_state_cb,
            )
            if rc != 0:
                raise StToolsError(f"CoreStartup failed (rc={rc})")
            try:
                rc = core.CoreDoCommand(1, len(rom_bytes), ctypes.create_string_buffer(rom_bytes, len(rom_bytes)))
                if rc != 0:
                    raise StToolsError(f"M64CMD_ROM_OPEN failed (rc={rc})")
                for p in (gfx, aud, inp, rsp):
                    p.PluginStartup(ctypes.c_void_p(core._handle), None, inp.headless_debug_cb)
                core.CoreDoCommand(17, 5, ctypes.byref(ctypes.c_int(0)))  # disable speed limiter
                core.CoreDoCommand(17, 8, ctypes.byref(ctypes.c_int(1)))  # mute audio
                load_arg = str(load_st_path.resolve()).encode() if load_st_path is not None else b""
                inp.headless_configure(
                    pads_buf, n_inputs, target_frame, int(input_offset), load_arg, str(out_st_path).encode(),
                    ctypes.cast(core.CoreDoCommand, ctypes.c_void_p),
                )
                for ptype, handle in [(2, gfx._handle), (3, aud._handle), (4, inp._handle), (1, rsp._handle)]:
                    rc = core.CoreAttachPlugin(ptype, ctypes.c_void_p(handle))
                    if rc != 0:
                        raise StToolsError(f"CoreAttachPlugin(type={ptype}) failed (rc={rc})")
                try:
                    rc = core.CoreDoCommand(5, 0, None)  # M64CMD_EXECUTE
                    if rc != 0:
                        raise StToolsError(f"M64CMD_EXECUTE failed (rc={rc})")
                finally:
                    for ptype in (1, 4, 3, 2):
                        core.CoreDetachPlugin(ptype)
                    core.CoreDoCommand(2, 0, None)  # M64CMD_ROM_CLOSE
            finally:
                core.CoreShutdown()
        finally:
            if prev_xdg_data is None:
                os.environ.pop("XDG_DATA_HOME", None)
            else:
                os.environ["XDG_DATA_HOME"] = prev_xdg_data

    return inp.headless_save_done(), inp.headless_saved_frame()


def make_st(
    rom_spec: str,
    m64_path: str | Path,
    frame: int,
    out_st: str | Path,
    *,
    out_m64: str | Path | None = None,
    out_rr_st: str | Path | None = None,
    input_offset: int = 0,
) -> dict:
    """Replay `m64_path` on headless `libmupen64plus.so.2` to `frame` and write a real `.st` savestate."""
    rom_path, rom_hint = resolve_rom_path(rom_spec)
    hdr, raw_inputs = read_m64_raw(m64_path)
    n_inputs = len(raw_inputs) // 4
    if not 0 <= frame <= n_inputs:
        raise StToolsError(f"--frame {frame} outside movie range [0, {n_inputs}]")

    out_st_path = Path(out_st).resolve()
    save_done, saved_frame = _run_headless_mupen(
        rom_path, raw_inputs, frame, out_st_path, input_offset=input_offset,
    )
    if save_done != 1 or not out_st_path.exists():
        raise StToolsError(f"savestate creation failed (save_done={save_done}, exists={out_st_path.exists()})")

    if out_rr_st is not None:
        rr_path = Path(out_rr_st).resolve()
        rr_path.parent.mkdir(parents=True, exist_ok=True)
        rr_path.write_bytes(convert_m64p_to_mupen64rr(out_st_path.read_bytes()))

    st_info = load_st_file(out_st_path, rom=rom_hint)
    trimmed = None
    if out_m64 is not None:
        trim_at = max(0, min(n_inputs, saved_frame + int(input_offset)))
        trimmed = write_trimmed_start_type1_m64(hdr, raw_inputs, trim_at, out_m64)

    return {
        "rom": str(rom_path),
        "m64": str(m64_path),
        "requested_frame": frame,
        "saved_input_frame": saved_frame,
        "out_st": str(out_st_path),
        "out_rr_st": str(Path(out_rr_st).resolve()) if out_rr_st is not None else None,
        "trimmed_m64": trimmed,
        "st": st_info,
    }


def replay_st(
    rom_spec: str,
    in_st: str | Path,
    raw_inputs: bytes,
    target_frame: int,
    out_st: str | Path,
) -> dict:
    """Load an existing Mupen64Plus `.st` into headless `libmupen64plus`, step `target_frame` inputs, and inspect."""
    rom_path, rom_hint = resolve_rom_path(rom_spec)
    in_st_path = Path(in_st).resolve()
    out_st_path = Path(out_st).resolve()
    save_done, saved_frame = _run_headless_mupen(
        rom_path, raw_inputs, target_frame, out_st_path, load_st_path=in_st_path,
    )
    if save_done != 1 or not out_st_path.exists():
        raise StToolsError(f"replay_st failed (save_done={save_done}, exists={out_st_path.exists()})")
    return {
        "in_st": str(in_st_path),
        "out_st": str(out_st_path),
        "replayed_frames": saved_frame,
        "st": load_st_file(out_st_path, rom=rom_hint),
    }


# ---------------------------------------------------------------------------
# Formatting & CLI
# ---------------------------------------------------------------------------
def _print_st_summary(info: dict, align: dict | None = None):
    st = info["state"]
    m = st["mario"]
    wd = st["sWarpDest"]
    lak = st["gLakituState"]
    print(f"FILE      {info['file']} ({info['container']} / {info['format']}, {info['compressed_size']:,} -> {info['decompressed_size']:,} B)")
    print(f"RDRAM     offset={info['rdram_offset']} size={info['rdram_size']:#x} ({info['rdram_endian']}) rom={st['rom'].upper()} md5={info['rom_md5'] or '?'}")
    print(f"LEVEL     gCurrLevelNum={st['gCurrLevelNum']} area={st['gCurrAreaIndex']} course={st['gCurrCourseNum']} act={st['gCurrActNum']} | TTC={st['gTTCSpeedSetting']} ({st['gTTCSpeedName']})")
    print(f"MODE      sCurrPlayMode={st['sCurrPlayMode']} ({st['sCurrPlayModeName']}) | sWarpDest=type:{wd['type']}({wd['type_name']}) lv:{wd['level']} ar:{wd['area']} node:{wd['node']} arg:{wd['arg']}")
    print(f"MARIO     pos=({m['pos'][0]:.2f}, {m['pos'][1]:.2f}, {m['pos'][2]:.2f}) vel=({m['vel'][0]:.2f}, {m['vel'][1]:.2f}, {m['vel'][2]:.2f}) fv={m['forward_vel']:.2f}")
    print(f"          action={m['action']} yaw={m['yaw']} pitch={m['pitch']} stars={m['stars']} coins={m['coins']} health={m['health']}")
    print(f"LAKITU    pos=({lak['pos'][0]:.2f}, {lak['pos'][1]:.2f}, {lak['pos'][2]:.2f}) focus=({lak['focus'][0]:.2f}, {lak['focus'][1]:.2f}, {lak['focus'][2]:.2f}) yaw={lak['yaw']} nextYaw={lak['next_yaw']}")
    print(f"TIMING    gGlobalTimer={st['gGlobalTimer']} gRandomSeed16={st['gRandomSeed16']}")
    if align is not None:
        bm = align.get("best_match")
        if bm:
            print(f"M64 ALIGN aligned={align['aligned']} frame={bm['frame']} pos_err={bm['pos_err']} action_match={bm['action_match']} gt={bm['gt_wasm']}/{bm['gt_st']} rng={bm['rng_wasm']}/{bm['rng_st']}")
        elif align.get("note"):
            print(f"M64 ALIGN {align['note']}")
        if align.get("replay"):
            rp = align["replay"]
            print(f"M64 CLIP  replayed={rp['clip_frames_replayed']}f -> end_f={rp['end_frame']} L{rp['end_level']}A{rp['end_area']} stars={rp['end_stars']} coins={rp['end_coins']} act={rp['end_action']}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_load = sub.add_parser("load-st", help="Inspect an LZ4/gzip/raw Mupen64 `.st` savestate")
    p_load.add_argument("st_file", help="path to .st savestate")
    p_load.add_argument("--rom", choices=("jp", "us"), help="force ROM version (default: auto-detect)")
    p_load.add_argument("--m64", help="optional .m64 clip to align & replay-verify against JP/US WASM")
    p_load.add_argument("--anchor-m64", help="power-on .m64 anchor when --m64 has start_type=1")
    p_load.add_argument("--max-search-frames", type=int, help="limit WASM alignment search frames")
    p_load.add_argument("--json", action="store_true", help="emit JSON on stdout")

    p_make = sub.add_parser("make-st", help="Generate a real `.st` savestate via headless libmupen64plus")
    p_make.add_argument("--rom", required=True, help="jp | us | path/to/baserom.z64")
    p_make.add_argument("--m64", required=True, help="input power-on .m64 movie")
    p_make.add_argument("--frame", type=int, required=True, help="target controller input frame F to save at")
    p_make.add_argument("--out-st", required=True, help="output .st savestate path")
    p_make.add_argument("--out-m64", help="optional output trimmed start_type=1 .m64 path")
    p_make.add_argument("--out-rr-st", help="optional output Mupen64-rr gzipped .st path converted from M64+SAVE")
    p_make.add_argument("--input-offset", type=int, default=0,
                        help="optional integer frame offset into .m64 inputs (default 0)")
    p_make.add_argument("--json", action="store_true", help="emit JSON on stdout")

    p_rr = sub.add_parser("to-rr", help="Convert a Mupen64Plus M64+SAVE .st into a Mupen64-rr gzipped .st")
    p_rr.add_argument("in_st", help="input Mupen64Plus .st path")
    p_rr.add_argument("--out", required=True, help="output Mupen64-rr .st path")
    p_rr.add_argument("--json", action="store_true", help="emit JSON on stdout")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "load-st":
            info = load_st_file(args.st_file, rom=args.rom)
            align = None
            if args.m64:
                align = align_and_verify_m64(
                    info, args.m64, anchor_m64=args.anchor_m64, max_search_frames=args.max_search_frames,
                )
            if args.json:
                out = dict(info)
                if align is not None:
                    out["m64_alignment"] = align
                print(json.dumps(out, indent=2))
            else:
                _print_st_summary(info, align)
            return 0
        if args.cmd == "make-st":
            res = make_st(args.rom, args.m64, args.frame, args.out_st,
                          out_m64=args.out_m64, out_rr_st=args.out_rr_st, input_offset=args.input_offset)
            if args.json:
                print(json.dumps(res, indent=2))
            else:
                print(f"SAVED     {res['out_st']} at input_frame={res['saved_input_frame']} (requested {res['requested_frame']})")
                if res.get("out_rr_st"):
                    print(f"MUPEN-RR  {res['out_rr_st']}")
                if res["trimmed_m64"]:
                    tm = res["trimmed_m64"]
                    print(f"TRIMMED   {tm['path']} (start_type=1, {tm['num_inputs']} inputs from frame {tm['trimmed_from_frame']})")
                _print_st_summary(res["st"])
            return 0
        if args.cmd == "to-rr":
            rr_bytes = convert_m64p_to_mupen64rr(Path(args.in_st).read_bytes())
            out_p = Path(args.out)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_bytes(rr_bytes)
            info = load_st_file(out_p)
            if args.json:
                print(json.dumps({"in_st": args.in_st, "out_rr_st": str(out_p), "st": info}, indent=2))
            else:
                print(f"CONVERTED {args.in_st} -> {out_p} ({len(rr_bytes):,} B gzipped Mupen64-rr .st)")
                _print_st_summary(info)
            return 0
    except StToolsError as exc:
        if getattr(args, "json", False):
            print(json.dumps({"error": str(exc)}))
        else:
            sys.stderr.write(f"ERROR: {exc}\n")
        return 2
    return 0


if __name__ == "__main__":
    # Auto-reexec under project venv if --m64 WASM replay is requested without sm64_binds.
    if "--m64" in sys.argv and "load-st" in sys.argv:
        try:
            import sm64_binds  # noqa: F401
        except ImportError:
            if os.environ.get("ST_TOOLS_REEXEC") != "1":
                for _py in _VENVS:
                    if os.path.exists(_py):
                        os.environ["ST_TOOLS_REEXEC"] = "1"
                        os.execv(_py, [_py, os.path.abspath(sys.argv[0])] + sys.argv[1:])
    sys.exit(main())
