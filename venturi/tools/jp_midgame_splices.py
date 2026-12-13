"""Reproducible controller-only donor splices for JP v136 midgame prefixes.

Zero RAM edits and zero search logic. Preserves canonical Mupen64-rr v3 headers
and `cf & 4 == 4`, including the continuous post-boot true-`cf=4` builder
(`build_truecf4_m16_body`, eliminating both DDD 39644..42410 and HMC/LLL
59266..63545 `cf=0` stretches at 0f net cost via a clean +5f neutral selector
dwell at V038 HMC:S1).
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
from pathlib import Path
import struct
import sys
from typing import Dict, Optional, Sequence, Tuple

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from jp_postsl_splice import BASE, BASE_SHA, checked, with_inputs  # noqa: E402

SOURCES: Dict[str, Tuple[str, str]] = {
    "jp_v136": (
        BASE,
        BASE_SHA,
    ),
    "m16_93": (
        "jp_v115_m16f_cf4_93star_103593_VERIFIED.m64",
        "cca22433e63c32ded5f1fa968f8ec37ea1269cfefecdc713161f16d55faff28a",
    ),
    "lll_v62b": (
        "lll_100c_v62b_rebased129270_minus8f_59star_68677.m64",
        "8b803ac3bb7df1e74c427b9c2a2f4be2d6317dca7de52b9bd7ec2ad9271d1710",
    ),
    "sl13_93": (
        "astra_jp_v136_sl13_93star_103596_ONLY_sl100c_desync.m64",
        "d109c04519c65b9f85006701a5fa3b08c60644e963e4487fd63b788e445e1ef0",
    ),
}

DONORS: Dict[str, str] = {
    "v136": BASE,
    "m16f": "jp_v115_m16f_cf4_93star_103593_VERIFIED.m64",
    "hl8": "jp_v115_hmc_lll_pair_rm_cf4_m8f_62star_71217_PREFIX_VERIFIED.m64",
    "v62b": "lll_100c_v62b_rebased129270_minus8f_59star_68677.m64",
    "jrb5": "jp_jrb72_hub_minus5f_83325.m64",
    "sl13": "astra_jp_v136_sl13_93star_103596_ONLY_sl100c_desync.m64",
}


@dataclass(frozen=True)
class SpliceSpec:
    name: str
    out_filename: str
    header_source: str
    segments: Tuple[Tuple[str, int, Optional[int]], ...]
    expect_stars: int
    expected_first_hit: int
    wr_first_hit: int
    cf_check_from: int
    description: str

    @property
    def saved_frames(self) -> int:
        return self.wr_first_hit - self.expected_first_hit


SPECS: Dict[str, SpliceSpec] = {
    "m29_93star": SpliceSpec(
        name="m29_93star",
        out_filename="jp_v136_neon_m29f_cf4_93star_103580_PREFIX.m64",
        header_source="m16_93",
        segments=(
            ("m16_93", 0, 100876),
            ("sl13_93", 100892, None),
        ),
        expect_stars=93,
        expected_first_hit=103580,
        wr_first_hit=103609,
        cf_check_from=63530,
        description="V029 DDD(-9f cf=4) + V037 HMC sel(-7f) + V074 SL:S1(-13f) = -29f at 93*",
    ),
    "m24_lll8_62star": SpliceSpec(
        name="m24_lll8_62star",
        out_filename="jp_v136_neon_m24f_lll8_cf4_62star_71201_PREFIX.m64",
        header_source="m16_93",
        segments=(
            ("m16_93", 0, 66507),
            ("lll_v62b", 66555, 68520),
            ("m16_93", 68480, 71569),
        ),
        expect_stars=62,
        expected_first_hit=71201,
        wr_first_hit=71225,
        cf_check_from=63530,
        description="m16(-16f) + V048 LLL:100c v62b(-8f) = -24f through 62*",
    ),
    "m8_lll8_62star": SpliceSpec(
        name="m8_lll8_62star",
        out_filename="jp_v136_neon_m8f_lll8_cf4_62star_71217_PREFIX.m64",
        header_source="jp_v136",
        segments=(
            ("jp_v136", 0, 66523),
            ("lll_v62b", 66555, 68520),
            ("jp_v136", 68496, 71585),
        ),
        expect_stars=62,
        expected_first_hit=71217,
        wr_first_hit=71225,
        cf_check_from=63546,
        description="Direct V048 LLL:100c v62b(-8f) splice onto jp_v136 = -8f through 62*",
    ),
}


@dataclass(frozen=True)
class PrefixSpec:
    filename: str
    expect_stars: int
    expected_first_hit: int
    ref_v136_hit: int
    delta_vs_v136: int
    true_cf4_post_boot: bool
    description: str


PREFIX_SPECS: Tuple[PrefixSpec, ...] = (
    PrefixSpec(
        filename="neon_jp_v136_truecf4_m29f_93star_103580_PREFIX.m64",
        expect_stars=93,
        expected_first_hit=103580,
        ref_v136_hit=103609,
        delta_vs_v136=-29,
        true_cf4_post_boot=True,
        description="m16f (-16f) + HMC/LLL cf=4 fix (0f net) + V074 SL:S1 (-13f) = -29f@93*",
    ),
    PrefixSpec(
        filename="neon_jp_v136_truecf4_m16f_93star_103593_PREFIX.m64",
        expect_stars=93,
        expected_first_hit=103593,
        ref_v136_hit=103609,
        delta_vs_v136=-16,
        true_cf4_post_boot=True,
        description="m16f (-16f) + HMC/LLL cf=4 fix (0f net) = -16f@93*, zero cf0 after boot",
    ),
    PrefixSpec(
        filename="neon_jp_v136_truecf4_m24f_v048_lll62b_62star_71201_PREFIX.m64",
        expect_stars=62,
        expected_first_hit=71201,
        ref_v136_hit=71225,
        delta_vs_v136=-24,
        true_cf4_post_boot=True,
        description="truecf4_m16f (-16f) + V048 LLL:100c v62b (-8f) = -24f@59*..62*, zero cf0 after boot",
    ),
    PrefixSpec(
        filename="neon_jp_v136_truecf4_m21f_jrb5_76star_87460_PREFIX.m64",
        expect_stars=76,
        expected_first_hit=87460,
        ref_v136_hit=87481,
        delta_vs_v136=-21,
        true_cf4_post_boot=True,
        description="truecf4_m16f (-16f) + V060 JRB:S6 hub (-5f) = -21f@73*..76*, zero cf0 after boot",
    ),
    PrefixSpec(
        filename="neon_jp_v136_v037_sel_m8f_62star_71217_PREFIX.m64",
        expect_stars=62,
        expected_first_hit=71217,
        ref_v136_hit=71225,
        delta_vs_v136=-8,
        true_cf4_post_boot=False,
        description="v136 + V037 HMC selector trim 53->45 (-8f), bit-identical RNG through 62*",
    ),
)


def load_checked(notes: Path, key: str) -> bytes:
    fname, expected_sha = SOURCES[key]
    data = (notes / fname).read_bytes()
    actual_sha = hashlib.sha256(data).hexdigest()
    if actual_sha != expected_sha:
        raise ValueError(f"SHA-256 mismatch for {fname}: got {actual_sha}, expected {expected_sha}")
    if len(data) < 1024 or (len(data) - 1024) % 4 != 0:
        raise ValueError(f"Invalid .m64 size for {fname}: {len(data)}")
    return data


def build_movie_bytes(spec: SpliceSpec, loaded: Dict[str, bytes]) -> bytes:
    """Assemble header + concatenated 4-byte controller slices with updated sample/VI counts."""
    hdr = loaded[spec.header_source][:1024]
    parts = []
    for src_key, start_f, end_f in spec.segments:
        body = loaded[src_key][1024:]
        s_byte = 4 * start_f
        e_byte = None if end_f is None else 4 * end_f
        parts.append(body[s_byte:e_byte])
    return with_inputs(hdr, b"".join(parts))


def build_truecf4_m16_body(m16_body: bytes, hl8_body: bytes) -> bytes:
    """Eliminate the HMC/LLL cf=0 stretch (59250..63529) in m16f at 0f net cost.

    Replaces m16f [57861, 64129) (6268f) with hl8 [57874, 64137) (6263f, -5f net)
    plus a clean +5f neutral selector dwell at V038 HMC:S1 (44f -> 49f, Start at
    index 32) so V043..V077 stay bit-identical in timing and RNG to m16f.
    """
    sel49 = b"".join(struct.pack(">Hbb", 0x1000 if i == 32 else 0, 0, 0) for i in range(49))
    hl_padded = hl8_body[4 * 57874 : 4 * 58256] + sel49 + hl8_body[4 * 58300 : 4 * 64137]
    if len(hl_padded) != 4 * (64129 - 57861):
        raise ValueError(f"Expected 6268 frames in HMC/LLL cf=4 block, got {len(hl_padded) // 4}")
    return m16_body[: 4 * 57861] + hl_padded + m16_body[4 * 64129 :]


def build_all_prefixes(notes: Path) -> Dict[str, bytes]:
    """Return {filename: full .m64 bytes} for all five verified JP prefixes."""
    v136_raw = checked(notes / DONORS["v136"], BASE_SHA)
    hdr = v136_raw[:1024]
    v136_body = v136_raw[1024:]
    m16_body = (notes / DONORS["m16f"]).read_bytes()[1024:]
    hl8_body = (notes / DONORS["hl8"]).read_bytes()[1024:]
    v62_body = (notes / DONORS["v62b"]).read_bytes()[1024:]
    jrb5_body = (notes / DONORS["jrb5"]).read_bytes()[1024:]
    sl13_body = (notes / DONORS["sl13"]).read_bytes()[1024:]

    b_m16_cf4 = build_truecf4_m16_body(m16_body, hl8_body)
    m16_cf4_trim = b_m16_cf4[: 4 * 103593]

    b_m29_cf4 = b_m16_cf4[: 4 * 100876] + sl13_body[4 * 100892 :]
    m29_cf4_trim = b_m29_cf4[: 4 * 103580]

    v62_seg = v62_body[4 * 66555 : 4 * 68404]
    b_m24_cf4 = b_m16_cf4[: 4 * 66507] + v62_seg + b_m16_cf4[4 * 68364 :]
    m24_cf4_trim = b_m24_cf4[: 4 * 71201]

    jrb5_hub = jrb5_body[4 * 83024 : 4 * 83276]
    b_m21_cf4 = b_m16_cf4[: 4 * 82976] + jrb5_hub + b_m16_cf4[4 * 83233 :]
    m21_cf4_trim = b_m21_cf4[: 4 * 87460]

    b_sel8 = v136_body[: 4 * 55330] + v136_body[4 * 55338 :]
    sel8_trim = b_sel8[: 4 * 71217]

    return {
        "neon_jp_v136_truecf4_m29f_93star_103580_PREFIX.m64": with_inputs(hdr, m29_cf4_trim),
        "neon_jp_v136_truecf4_m16f_93star_103593_PREFIX.m64": with_inputs(hdr, m16_cf4_trim),
        "neon_jp_v136_truecf4_m24f_v048_lll62b_62star_71201_PREFIX.m64": with_inputs(hdr, m24_cf4_trim),
        "neon_jp_v136_truecf4_m21f_jrb5_76star_87460_PREFIX.m64": with_inputs(hdr, m21_cf4_trim),
        "neon_jp_v136_v037_sel_m8f_62star_71217_PREFIX.m64": with_inputs(hdr, sel8_trim),
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notes", type=Path, help="Path to shared_notes directory containing donors")
    parser.add_argument("--out-dir", type=Path, required=True, help="Directory to write verified .m64 prefixes")
    args = parser.parse_args(argv)

    args.out_dir.mkdir(parents=True, exist_ok=True)
    built = build_all_prefixes(args.notes)
    for spec in PREFIX_SPECS:
        data = built[spec.filename]
        out_path = args.out_dir / spec.filename
        out_path.write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        print(
            f"WROTE {out_path.name} | {spec.expect_stars}* @ {spec.expected_first_hit} "
            f"(Δ={spec.delta_vs_v136:+d}f vs {spec.ref_v136_hit}) | sha256={digest}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
