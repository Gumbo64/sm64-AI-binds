"""Reproducible controller-only donor splices for JP v136 midgame prefixes.

Zero RAM edits. All source movies are SHA-256 pinned, every output preserves
canonical Mupen64-rr v3 headers and cf & 4 == 4 across the spliced span, and
every built prefix can be Frame-0 verified via `venturi_cli.py verify`.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import hashlib
from pathlib import Path
import struct
import subprocess
import sys
from typing import Dict, Optional, Sequence, Tuple

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from jp_postsl_splice import with_inputs  # noqa: E402

SOURCES: Dict[str, Tuple[str, str]] = {
    "jp_v136": (
        "jp_v136_astra_cf4_120star_129176_268096vi.m64",
        "51816a6036644295df2febd5d9d4405b6ec984ac1ae156556fbd3a988451404f",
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
        description="V029 DDD(-9f cf=4) + V037 HMC sel(-7f) + V074 SL:S1(-13f) = -29f at 93★ (SL:100c door)",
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
        description="m16(-16f) + V048 LLL:100c v62b(-8f) = -24f through 62★ (ends at V052 SSL:100c load, gt%32=10)",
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
        description="Direct V048 LLL:100c v62b(-8f) splice onto jp_v136 = -8f through 62★",
    ),
}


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
    hdr = loaded[spec.header_source][:1024]
    parts = []
    for src_key, start_f, stop_f in spec.segments:
        body = loaded[src_key][1024:]
        n_frames = len(body) // 4
        end_f = n_frames if stop_f is None else stop_f
        if not (0 <= start_f < end_f <= n_frames):
            raise ValueError(f"Invalid slice {src_key}[{start_f}:{end_f}] (len={n_frames})")
        parts.append(body[4 * start_f : 4 * end_f])
    return with_inputs(hdr, b"".join(parts))


def check_cf4_tail(m64_path: Path, check_from: int) -> Tuple[Optional[int], int, int]:
    """Verify cf & 4 == 4 on every frame from `check_from` onward. Returns (first_cf0, final_stars, first_hit)."""
    import venturi_cli as cli

    _, pads = cli.read_m64(str(m64_path))
    emu = cli.Emu("jp")
    st = emu.st
    first_cf0 = None
    max_stars = 0
    first_hit = 0
    for f, pad in enumerate(pads, 1):
        emu.step(pad)
        if f >= check_from and first_cf0 is None and not (st.camera_selection_flags & 4):
            first_cf0 = f
        if st.stars > max_stars:
            max_stars = st.stars
            first_hit = f
    return first_cf0, max_stars, first_hit


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notes", type=Path, help="Path to shared_notes directory")
    parser.add_argument("--out-dir", type=Path, required=True, help="Directory to write verified prefixes")
    parser.add_argument(
        "--only",
        nargs="+",
        choices=sorted(SPECS),
        default=list(SPECS),
        help="Specs to build (default: all)",
    )
    parser.add_argument("--verify", action="store_true", help="Run Frame-0 venturi_cli.py verify + cf4 check")
    args = parser.parse_args(argv)

    needed = set()
    for name in args.only:
        spec = SPECS[name]
        needed.add(spec.header_source)
        for src_key, _, _ in spec.segments:
            needed.add(src_key)
    loaded = {k: load_checked(args.notes, k) for k in sorted(needed)}

    args.out_dir.mkdir(parents=True, exist_ok=True)
    for name in args.only:
        spec = SPECS[name]
        data = build_movie_bytes(spec, loaded)
        out_path = args.out_dir / spec.out_filename
        out_path.write_bytes(data)
        n_frames = (len(data) - 1024) // 4
        print(
            f"BUILT {spec.name}: {out_path} ({n_frames} inputs, expected {spec.expect_stars}★@{spec.expected_first_hit}, "
            f"-{spec.saved_frames}f vs WR {spec.wr_first_hit})",
            flush=True,
        )
        if args.verify:
            first_cf0, max_stars, first_hit = check_cf4_tail(out_path, spec.cf_check_from)
            if first_cf0 is not None:
                raise SystemExit(f"FAIL {spec.name}: cf&4==0 at frame {first_cf0}")
            if max_stars != spec.expect_stars or first_hit != spec.expected_first_hit:
                raise SystemExit(
                    f"FAIL {spec.name}: got {max_stars}★@{first_hit}, expected {spec.expect_stars}★@{spec.expected_first_hit}"
                )
            res = subprocess.run(
                [
                    sys.executable,
                    str(TOOLS_DIR / "venturi_cli.py"),
                    "verify",
                    str(out_path),
                    "--rom",
                    "jp",
                    "--expect-stars",
                    str(spec.expect_stars),
                ],
                check=False,
            )
            if res.returncode != 0:
                return res.returncode
            print(f"VERIFIED {spec.name}: PASS cf&4==4 from f{spec.cf_check_from}, {max_stars}★@{first_hit}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
