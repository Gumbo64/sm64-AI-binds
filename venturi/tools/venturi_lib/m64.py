"""Mupen v3 input codec. Keep template preservation separate from header repair."""
import os
import struct
from pathlib import Path

# Header CRC1 / country conventions. "canonical" = what this project (and venturi archive.rs) writes.
# The viewer and this CLI also accept the byte-swapped variant (tasvideos US movies use it).
HDR_CANON = {"jp": (0x4EAA3D0E, 0x004A), "us": (0x635A2BFF, 0x0045)}
HDR_ALT_CRC = {"jp": 0x0E3DAA4E, "us": 0xFF2B5A63}
COUNTRY_TO_ROM = {0x4A: "jp", 0x45: "us"}
M64_DATA_OFFSET = 0x400


class CliError(Exception):
    """Usage / input problem -> exit code 2 with an actionable message."""


# ---------------------------------------------------------------------------------------------
# M64 header helpers
# ---------------------------------------------------------------------------------------------
def read_m64(path, *, strict=True, pad_factory=None):
    if strict and not os.path.isfile(path):
        raise CliError(f"file not found: {path}\nFIX: pass a path to an existing .m64 (relative to cwd or absolute).")
    with open(path, "rb") as fp:
        raw = fp.read()
    if strict and len(raw) < M64_DATA_OFFSET:
        raise CliError(f"{path} is only {len(raw)} bytes; a v3 .m64 needs a 0x400-byte header.")
    hdr = raw[:M64_DATA_OFFSET]
    body = raw[M64_DATA_OFFSET:]
    if len(body) % 4:
        body = body[: len(body) - len(body) % 4]
    records = struct.iter_unpack(">Hbb", body)
    pads = list(records) if pad_factory is None else [pad_factory(*p) for p in records]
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
                       "FIX: venturi_cli.py m64 fix-header <file> --rom jp|us --raw   (prepends a 0x400 header; inputs untouched)")
    if rom is None:
        raise CliError("cannot tell JP vs US from the header (unknown CRC/country).\nFIX: pass --rom jp or --rom us "
                       "(and consider `venturi_cli.py m64 fix-header <m64> --rom jp|us`).")
    if forced and (info["rom_by_crc"] or info["rom_by_country"]) not in (None, forced):
        problems.append(f"--rom {forced} overrides a header that says {info['rom_by_crc'] or info['rom_by_country']}")
    canon_crc, canon_cc = HDR_CANON[rom]
    crc = int(info["crc1"], 16)
    cc = int(info["country"], 16)
    info["header_canonical_for_rom"] = (crc == canon_crc and cc == canon_cc)
    if crc not in (canon_crc, HDR_ALT_CRC[rom]) or (cc & 0xFF) != canon_cc:
        problems.append(f"header crc1/country {info['crc1']}/{info['country']} != {rom.upper()} "
                        f"({canon_crc:#010x}/{canon_cc:#06x}); FIX: venturi_cli.py m64 fix-header <m64> --rom {rom}")
    if not info["samples_match_file"]:
        problems.append(f"header input_samples={info['input_samples']} but file holds {n_inputs} inputs "
                        f"(FIX: fix-header rewrites the count)")
    return rom, info, problems


def build_header(old_hdr, n_inputs, rom):
    hdr = bytearray(old_hdr[:M64_DATA_OFFSET]) if old_hdr and len(old_hdr) >= M64_DATA_OFFSET else bytearray(M64_DATA_OFFSET)
    hdr[0:4] = b"M64\x1a"
    struct.pack_into("<I", hdr, 4, 3)
    hdr[0x15] = 1
    hdr[0x1C] = 2
    struct.pack_into("<I", hdr, 0x20, 1)
    if not hdr[0xC4:0xC4 + 14].startswith(b"SUPER MARIO 64"):
        hdr[0xC4:0xC4 + 32] = b"SUPER MARIO 64".ljust(32, b"\0")
    return update_header(hdr, n_inputs, rom)


def update_header(template, n_inputs, rom=None):
    """Patch counts and, only when requested, ROM identity."""
    hdr = bytearray(template[:M64_DATA_OFFSET])
    if len(hdr) < M64_DATA_OFFSET:
        raise ValueError(f"source m64 header too short ({len(hdr)} bytes)")
    struct.pack_into("<I", hdr, 0x0C, n_inputs * 2)
    struct.pack_into("<I", hdr, 0x18, n_inputs)
    if rom is not None:
        crc, cc = HDR_CANON[rom]
        struct.pack_into("<IH", hdr, 0xE4, crc, cc)
    return bytes(hdr)


def encode_inputs(pads):
    return b"".join(struct.pack(">Hbb", int(b) & 0xffff, int(x), int(y)) for b, x, y in pads)


def write_m64(path, template, pads, *, rom=None):
    """Keep valid templates intact except counts and optional ROM fields."""
    if rom and (not template or len(template) < M64_DATA_OFFSET):
        hdr = build_header(None, len(pads), rom)
    else:
        hdr = update_header(template, len(pads), rom)
    data = hdr + encode_inputs(pads)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_bytes(data)


def write_m64_preserving_header(src_m64, dst_m64, pads_raw):
    with open(src_m64, "rb") as src:
        hdr = src.read(M64_DATA_OFFSET)
    if len(hdr) < M64_DATA_OFFSET:
        raise ValueError(f"source m64 header too short ({len(hdr)} bytes): {src_m64}")
    write_m64(dst_m64, hdr, pads_raw)
