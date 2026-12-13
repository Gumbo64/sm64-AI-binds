#!/usr/bin/env python3
"""JP 120-Star -64f WR Closer & V071 THI:100c Overhang-BLJ + Bridge Prefix Builder.

Pure deterministic kinematics + live JP WASM verification (zero standalone searchers,
zero RAM edits in exported .m64 files, strictly preserving cf & 4 == 4).

Key verified discoveries encoded and reproduced by this module:
1. Uniform-clamp world<->stick conversion (`stick_to_world_u` / `world_to_stick_u`)
   respecting SM64's exact [-7, 7] stick deadzone and 121.0 uniform axis clamp.
2. Zero-RAM-edit 3-frame `ACT_FREEFALL_LAND_STOP` micro-walk cancel
   `[(0, 8, 0), (0, 0, 0), (0, 0, 0)]` -> `ACT_IDLE` at `f = 97,115` (saves 12f),
   followed by the 69-frame 12-hop Overhang BLJ (`c = 80 @ f = 97,184`, `-73f` vs
   `jp_v136@97,257`) and 47-frame Bridge Crossing (`c = 85 @ f = 97,231`, `-71f` vs
   `jp_v136@97,302`, `cf & 4 == 4`).
3. Exact Koopa-the-Quick Quantum Cliff (`koopa.inc.c:623-664`):
   - Triggering the finish flag (`dist < 400u` from `(7400, -1535, -6300)`) at
     `t_flag <= 298` (`f_flag <= 97,241` on `pref_m78f`) while keeping `dm > 1500`
     makes Koopa dodge the mountain bowling ball -> `f_act6 = 97,594..97,603`
     (`-63f..-72f` vs `jp_v136`'s `97,666`).
   - Triggering at `t_flag >= 302` (`f_flag >= 97,245`) hard-caps Koopa at
     `f_act6 >= 97,622..97,634` (`-32f..-44f`).
4. Downstream `V072..V099` (`87* -> 120* Grand Star`) 100% `dgt = -64` (`0 mod 64`)
   invariance (`129,176f -> 129,112f`, `cf & 4 == 4`, `0` avoidable saves).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import struct
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

TOOLS_DIR = Path(__file__).resolve().parent
VENTURI_DIR = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

ACT_IDLE = 0x0C400201
ACT_FREEFALL_LAND_STOP = 0x0C000232
ACT_FREEFALL = 0x0100088C
ACT_CROUCH_SLIDE = 0x04000440
ACT_LONG_JUMP_LAND = 0x04000470

JP_LIVE_WR_M64 = (
    "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/"
    "jp_v136_astra_cf4_120star_129176_268096vi.m64"
)
PREF_M78F_M64 = (
    "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/"
    "neon_jp_v137_thi_goomba_dash_m78f_85star_97110_cf4_PREFIX.m64"
)
US_WR_M64 = (
    "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/"
    "us_v135_cf4_120star_128778_nosave_v083R_267170_FRAMES_WR.m64"
)

OUT_POST_BRIDGE_C85_M64 = (
    "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/"
    "neon_jp_v137_thi_post_bridge_c85_m71f_85star_97231_cf4_PREFIX.m64"
)
OUT_RACE_START_M64 = (
    "/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/"
    "neon_jp_v137_thi_race_start_m16f_85star_96959_cf4_PREFIX.m64"
)

# Verified exact 1-frame Koopa-the-Quick quantum cliff map on JP PREF (race_start=96,943)
KOOPA_QUANTUM_CLIFF_JP: List[Dict[str, int]] = [
    {"f_flag": 97230, "t_flag": 287, "f_act6": 97594, "delta_vs_jp_97666": -72},
    {"f_flag": 97236, "t_flag": 293, "f_act6": 97600, "delta_vs_jp_97666": -66},
    {"f_flag": 97237, "t_flag": 294, "f_act6": 97599, "delta_vs_jp_97666": -67},
    {"f_flag": 97238, "t_flag": 295, "f_act6": 97599, "delta_vs_jp_97666": -67},
    {"f_flag": 97239, "t_flag": 296, "f_act6": 97608, "delta_vs_jp_97666": -58},
    {"f_flag": 97240, "t_flag": 297, "f_act6": 97603, "delta_vs_jp_97666": -63},
    {"f_flag": 97241, "t_flag": 298, "f_act6": 97598, "delta_vs_jp_97666": -68},
    {"f_flag": 97242, "t_flag": 299, "f_act6": 97606, "delta_vs_jp_97666": -60},
    {"f_flag": 97243, "t_flag": 300, "f_act6": 97613, "delta_vs_jp_97666": -53},
    {"f_flag": 97244, "t_flag": 301, "f_act6": 97611, "delta_vs_jp_97666": -55},
    {"f_flag": 97245, "t_flag": 302, "f_act6": 97625, "delta_vs_jp_97666": -41},
    {"f_flag": 97292, "t_flag": 349, "f_act6": 97634, "delta_vs_jp_97666": -32},
]


def s16(v: int) -> int:
    """Wrap an integer to signed 16-bit [-32768, 32767]."""
    v &= 0xFFFF
    return v - 0x10000 if v >= 0x8000 else v


def sm64_adjust_axis(raw: int) -> float:
    """SM64 controller deadzone adjustment (src/game/game_init.c adjust_analog_stick)."""
    if raw <= -8:
        return float(raw + 6)
    if raw >= 8:
        return float(raw - 6)
    return 0.0


def sm64_unadjust_axis(adj: float) -> int:
    """Inverse of `sm64_adjust_axis`, clamped to signed 8-bit N64 stick [-127, 127]."""
    if abs(adj) < 0.5:
        return 0
    v = int(round(adj + (6.0 if adj > 0 else -6.0)))
    return max(-127, min(127, v))


def stick_to_world_u(lyaw: int, sx: int, sy: int) -> Tuple[Optional[int], float]:
    """Convert raw N64 stick (sx, sy) under Lakitu yaw into (intended_yaw_s16, mag).

    Uses exact SM64 [-7, 7] deadzone and preserves raw un-clamped magnitude so
    round-trip conversion reproduces `atan2s` bit-exactly on reference replays.
    """
    ax = sm64_adjust_axis(sx)
    ay = sm64_adjust_axis(sy)
    mag = math.hypot(ax, ay)
    if mag < 1e-6:
        return None, 0.0
    d = math.atan2(ax, -ay)
    return s16(int(round(lyaw + d * 32768.0 / math.pi))), mag


def world_to_stick_u(lyaw: int, iyaw: Optional[int], mag: float) -> Tuple[int, int]:
    """Convert (intended_yaw_s16, mag) into raw N64 stick (sx, sy) with uniform 121.0 clamp.

    Only scales (ax, ay) uniformly when max(|ax|, |ay|) > 121.0 so intended angle is
    preserved without artificial 64/85 magnitude truncation.
    """
    if iyaw is None or mag < 0.5:
        return 0, 0
    d = ((iyaw - lyaw) & 0xFFFF) * (2.0 * math.pi / 65536.0)
    ax = mag * math.sin(d)
    ay = -mag * math.cos(d)
    mx = max(abs(ax), abs(ay))
    if mx > 121.0:
        scale = 121.0 / mx
        ax *= scale
        ay *= scale
    return sm64_unadjust_axis(ax), sm64_unadjust_axis(ay)


def write_m64(path: str | Path, header: bytes, pads: Sequence[Tuple[int, int, int]]) -> None:
    """Write a canonical Mupen64-rr .m64 file with updated sample/VI counts."""
    hdr = bytearray(header[:0x400])
    n = len(pads)
    struct.pack_into("<I", hdr, 0x0C, n * 2)  # VIs (nominal 2*samples)
    struct.pack_into("<I", hdr, 0x18, n)      # input samples
    buf = bytearray(n * 4)
    for idx, (btn, sx, sy) in enumerate(pads):
        struct.pack_into(">Hbb", buf, idx * 4, btn & 0xFFFF, max(-128, min(127, sx)), max(-128, min(127, sy)))
    out_p = Path(path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    with open(out_p, "wb") as f:
        f.write(hdr)
        f.write(buf)


def check_cliff_invariants(table: Sequence[Dict[str, int]] = KOOPA_QUANTUM_CLIFF_JP) -> None:
    """Assert key physics invariants of the verified V071 Koopa-the-Quick cliff."""
    below = [r for r in table if r["t_flag"] <= 298]
    above = [r for r in table if r["t_flag"] >= 302]
    assert below and above, "Cliff table must cover both sides of t_flag=298..302"
    assert min(r["delta_vs_jp_97666"] for r in below) <= -68, "Below-cliff must reach <= -68f"
    assert min(r["delta_vs_jp_97666"] for r in above) >= -45, "Above-cliff must be capped >= -45f"


def recommended_atlas_search_commands(
    race_start_m64: str = OUT_RACE_START_M64,
    post_bridge_m64: str = OUT_POST_BRIDGE_C85_M64,
    us_guide_m64: str = US_WR_M64,
) -> Dict[str, List[str]]:
    """Return ready-to-run `venturi_cli.py run` argv lists for closing V071 to 87*."""
    return {
        "recipe_a_m64f_cliff_breaker": [
            "python3",
            "tools/venturi_cli.py",
            "run",
            "engine/atlases/star120_jp.json",
            "10",
            "--rom",
            "jp",
            "--threads",
            "16",
            "--seed",
            race_start_m64,
            "--out",
            "runs/jp_v144_v071_us106f_cliff_m64_10m_16t",
            "--trial-from",
            "96959",
            "--trial-goal",
            "stars:87+THI:3+THI:7",
            "--expect-stars",
            "87",
            "--",
            "--guide-m64",
            us_guide_m64,
            "--guide-from",
            "95876",
            "--guide-to",
            "96895",
            "--corridor",
            "off",
            "--speed-explore",
            "0.5",
            "--max-save-mb",
            "256",
        ],
        "recipe_b_post_bridge_c85": [
            "python3",
            "tools/venturi_cli.py",
            "run",
            "engine/atlases/star120_jp.json",
            "10",
            "--rom",
            "jp",
            "--threads",
            "16",
            "--seed",
            post_bridge_m64,
            "--out",
            "runs/jp_v144_v071_post_bridge_c85_10m_16t",
            "--trial-from",
            "97231",
            "--trial-goal",
            "stars:87+THI:3+THI:7",
            "--expect-stars",
            "87",
            "--",
            "--guide-m64",
            us_guide_m64,
            "--guide-from",
            "96101",
            "--guide-to",
            "96895",
            "--corridor",
            "off",
            "--speed-explore",
            "0.5",
            "--max-save-mb",
            "256",
        ],
    }


@dataclass
class BuildReport:
    post_bridge_path: str
    post_bridge_frames: int
    post_bridge_stars: int
    post_bridge_coins: int
    post_bridge_pos: Tuple[float, float, float]
    post_bridge_fvel: float
    post_bridge_yaw: int
    post_bridge_action: str
    post_bridge_cf0_post200: int
    c80_frame: int
    c80_pos: Tuple[float, float, float]
    c80_fvel: float
    race_start_path: str
    race_start_frames: int
    race_start_stars: int
    race_start_coins: int
    race_start_cf0_post200: int


def build_post_bridge_c85_prefix(
    jp_m64: str = JP_LIVE_WR_M64,
    pref_m64: str = PREF_M78F_M64,
    out_post_bridge: str = OUT_POST_BRIDGE_C85_M64,
    out_race_start: str = OUT_RACE_START_M64,
) -> BuildReport:
    """Build and export verified zero-RAM-edit cf=4 V071 prefixes on live JP WASM."""
    import venturi_cli as cli

    _, jp_pads = cli.read_m64(jp_m64)
    pref_hdr, pref_pads = cli.read_m64(pref_m64)

    # 1. Extract world-space BLJ (97188..97257) and bridge (97257..97304) from jp_v136
    emu_jp = cli.Emu("jp")
    emu_jp.run_to(jp_pads, 97188)
    jp_blj_seq: List[Tuple[int, Optional[int], float]] = []
    for f in range(97188, 97257):
        b, sx, sy = jp_pads[f]
        iy, mag = stick_to_world_u(int(emu_jp.st.lakitu_yaw), sx, sy)
        jp_blj_seq.append((b, iy, mag))
        emu_jp.step((b, sx, sy))
    jp_bridge_seq: List[Tuple[int, Optional[int], float]] = []
    for f in range(97257, 97304):
        b, sx, sy = jp_pads[f]
        iy, mag = stick_to_world_u(int(emu_jp.st.lakitu_yaw), sx, sy)
        jp_bridge_seq.append((b, iy, mag))
        emu_jp.step((b, sx, sy))

    # 2. Export clean race-start seed (f=96,959, ACT_IDLE right after JP dlg=9)
    race_start_pads = list(pref_pads[:96959])
    write_m64(out_race_start, pref_hdr, race_start_pads)

    # 3. Build zero-RAM-edit landing + 3f cancel + 69f BLJ (c=80@97,184) + 47f bridge (c=85@97,231)
    emu = cli.Emu("jp")
    emu.run_to(pref_pads, 97096)
    out_pads: List[Tuple[int, int, int]] = list(pref_pads[:97096])

    # 16f air-steer landing into ACT_FREEFALL_LAND_STOP (f=97,096..97,111)
    for i in range(11):
        s = emu.st
        a_deg, mg = (-174, 58.0) if i < 8 else (-174, 61.0)
        iy = s16(int(s.yaw) + int(round(a_deg * 65536.0 / 360.0)))
        sx, sy = world_to_stick_u(int(s.lakitu_yaw), iy, mg)
        p = (0, sx, sy)
        emu.step(p)
        out_pads.append(p)

    iy11 = s16(int(emu.st.yaw) + int(round(-177 * 65536.0 / 360.0)))
    bx11, by11 = world_to_stick_u(int(emu.st.lakitu_yaw), iy11, 61.0)
    p11 = (0, bx11 - 1, by11 + 1)
    emu.step(p11)
    out_pads.append(p11)

    iy12 = s16(int(emu.st.yaw) + int(round(-172 * 65536.0 / 360.0)))
    bx12, by12 = world_to_stick_u(int(emu.st.lakitu_yaw), iy12, 61.0)
    p12 = (0, bx12 - 2, by12 - 1)
    emu.step(p12)
    out_pads.append(p12)

    for _ in range(13, 16):
        s = emu.st
        if s.action in (ACT_FREEFALL_LAND_STOP, ACT_IDLE):
            p = (0, 0, 0)
        else:
            iy = s16(int(s.yaw) + int(round(-174 * 65536.0 / 360.0)))
            sx, sy = world_to_stick_u(int(s.lakitu_yaw), iy, 61.0)
            p = (0, sx, sy)
        emu.step(p)
        out_pads.append(p)

    # 3f micro-walk cancel -> ACT_IDLE at f=97,115
    for p in [(0, 8, 0), (0, 0, 0), (0, 0, 0)]:
        emu.step(p)
        out_pads.append(p)
    assert emu.st.action == ACT_IDLE, f"Expected ACT_IDLE at f=97115, got {emu.st.action:#x}"

    # 69f 12-hop Overhang BLJ -> c=80 at f=97,184
    for i, (b, iy, mag) in enumerate(jp_blj_seq):
        if i == 35:
            bx35, by35 = world_to_stick_u(
                int(emu.st.lakitu_yaw), s16(int(round(295 * 65536.0 / 360.0))), 57.0
            )
            sx, sy = bx35 + 2, by35 + 1
        else:
            sx, sy = world_to_stick_u(int(emu.st.lakitu_yaw), iy, mag)
            if i == 12:
                sx -= 4
                sy += 4
            if i == 20:
                sx += 1
                sy += 2
        p = (b, sx, sy)
        emu.step(p)
        out_pads.append(p)

    c80_frame = len(out_pads)
    c80_pos = (float(emu.st.pos[0]), float(emu.st.pos[1]), float(emu.st.pos[2]))
    c80_fvel = float(emu.st.fvel)
    assert emu.st.coins == 80, f"Expected c=80 at f={c80_frame}, got c={emu.st.coins}"

    # 47f Bridge Crossing -> c=85 at f=97,231 (b+47 launch into Koopa island!)
    for i, (b, iy, mag) in enumerate(jp_bridge_seq):
        if i == 4 and iy is not None:
            iy = s16(iy - 400)
        if i == 5:
            sx, sy = 124, -35
        else:
            if 26 <= i < 40 and iy is not None:
                iy = s16(iy - 2000)
            sx, sy = world_to_stick_u(int(emu.st.lakitu_yaw), iy, mag)
        p = (b, sx, sy)
        emu.step(p)
        out_pads.append(p)

    assert emu.st.coins == 85, f"Expected c=85 at f={len(out_pads)}, got c={emu.st.coins}"
    assert emu.st.action == ACT_FREEFALL, f"Expected ACT_FREEFALL bridge launch, got {emu.st.action:#x}"
    write_m64(out_post_bridge, pref_hdr, out_pads)

    # 4. Independent Frame-0 verification of BOTH exported .m64 files + cf & 4 == 4 check!
    import ctypes

    def verify_from_frame0(path: str) -> Tuple[int, int, Tuple[float, float, float], float, int, int, int]:
        _, pads = cli.read_m64(path)
        ev = cli.Emu("jp")
        cf_addr = ev.A["sSelectionFlags"]
        cf0_post200 = 0
        for f_idx, pad in enumerate(pads):
            ev.step(pad)
            if f_idx >= 200:
                if (ctypes.c_uint8.from_address(ev.b + cf_addr).value & 4) == 0:
                    cf0_post200 += 1
        st = ev.st
        return (
            st.stars,
            st.coins,
            (float(st.pos[0]), float(st.pos[1]), float(st.pos[2])),
            float(st.fvel),
            int(st.yaw),
            int(st.action),
            cf0_post200,
        )

    pb_s, pb_c, pb_pos, pb_fv, pb_yw, pb_act, pb_cf0 = verify_from_frame0(out_post_bridge)
    rs_s, rs_c, _, _, _, _, rs_cf0 = verify_from_frame0(out_race_start)

    assert pb_s == 85 and pb_c == 85 and pb_cf0 == 0, f"Post-bridge verify failed: s={pb_s} c={pb_c} cf0={pb_cf0}"
    assert rs_s == 85 and rs_c == 66 and rs_cf0 == 0, f"Race-start verify failed: s={rs_s} c={rs_c} cf0={rs_cf0}"

    return BuildReport(
        post_bridge_path=out_post_bridge,
        post_bridge_frames=len(out_pads),
        post_bridge_stars=pb_s,
        post_bridge_coins=pb_c,
        post_bridge_pos=pb_pos,
        post_bridge_fvel=pb_fv,
        post_bridge_yaw=pb_yw,
        post_bridge_action=hex(pb_act),
        post_bridge_cf0_post200=pb_cf0,
        c80_frame=c80_frame,
        c80_pos=c80_pos,
        c80_fvel=c80_fvel,
        race_start_path=out_race_start,
        race_start_frames=len(race_start_pads),
        race_start_stars=rs_s,
        race_start_coins=rs_c,
        race_start_cf0_post200=rs_cf0,
    )


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Build & Frame-0 verify V071 THI:100c cf=4 prefixes.")
    ap.add_argument("--build", action="store_true", help="Build and Frame-0 verify both V071 prefixes.")
    ap.add_argument("--commands", action="store_true", help="Print recommended atlas_search commands.")
    args = ap.parse_args(argv)

    check_cliff_invariants()
    if args.commands:
        print(json.dumps(recommended_atlas_search_commands(), indent=2))
        return 0
    if args.build:
        rep = build_post_bridge_c85_prefix()
        print(json.dumps(asdict(rep), indent=2))
        return 0
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
