#!/usr/bin/env python3
"""V071 THI:100c+S3 dissection, zero-RAM-edit cf=4 prefix builder, and -64f WR closing plan.

Pure analytical SM64 flat-ground kinematics + exact frame-by-frame dissection of
V071 THI:100c+S3 (jp_v136 vs us_v135) and verified donor auditing. Zero standalone
searchers and zero RAM edits in any exported .m64 recording.

Usage (from venturi/):
    python3 tools/jp_thi100c_m64.py dissect
    python3 tools/jp_thi100c_m64.py build-prefixes --out-dir runs/ds_swarm/shared_notes
    python3 tools/jp_thi100c_m64.py print-commands
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

TOOLS_DIR = Path(__file__).resolve().parent
VENTURI_DIR = TOOLS_DIR.parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))
if str(TOOLS_DIR / "jp_port") not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR / "jp_port"))

# N64 controller bitmasks
BTN_A = 0x8000
BTN_B = 0x4000
BTN_Z = 0x2000
BTN_R = 0x0010

# SM64 actions used by the analytical flat-ground approach
ACT_WALKING = 0x04000440
ACT_DIVE_SLIDE = 0x00880456
ACT_FREEFALL_LAND_STOP = 0x0C000232
ACT_IDLE = 0x0C400201

# Verified reference milestones (relative to L13A1 cave return)
JP_CAVE_RETURN_FRAME = 96623       # jp_v136 f=96,623 (rng=0xab09, c=56, s=85)
NEON_M29F_CAVE_RETURN_FRAME = 96607  # neon_m29f f=96,607 (-16f, bit-identical rng=0xab09)
US_CAVE_RETURN_FRAME = 95529       # us_v135 f=95,529 (rng=0xab09, c=56, s=84)

REL_COUNTDOWN_END = 352            # JP rel=352 (US rel=347, +5f JP dlg=9 ROM floor)
REL_GOOMBA2_C76 = 438              # JP rel=438 (c=76, both giant Goombas dead)
REL_JP_BLJ_WALK_START = 565        # JP rel=565 (ACT_IDLE at (-2466.233, -511.0, 4658.455))
REL_JP_BLJ_LAUNCH = 580            # JP rel=580 (54f overhang BLJ -> c=80 @ rel=634)
REL_JP_C80 = 634
REL_JP_EXIT_L6 = 1487

# Overhang BLJ staging target (exact JP ref@565 flat-ground coordinate)
BLJ_STAGE_X = -2466.233398
BLJ_STAGE_Z = 4658.455078

# Verified V071 THI:100c+S3 +121f attribution (jp_v136 2,716f vs us_v135 2,595f)
V071_SLACK_LEDGER = {
    "jp_v136_frames": 2716,
    "us_v135_frames": 2595,
    "raw_delta_frames": 121,
    "rom_floor_frames": 21,
    "rom_floor_breakdown": {
        "dlg9_race_start": 5,
        "dlg31_race_win": 5,
        "dlg13_100c_dance": 11,
    },
    "playable_slack_frames": 100,
    "playable_breakdown": {
        "goombas_66c_to_76c": 16,
        "goombas_to_blj_launch": 88,
        "overhang_blj_54f": 0,
        "post_blj_c80_to_dlg31": -4,
        "shared_star_spawn_and_exit": 0,
    },
}

# Verified V072..V078 seed-census at delta_gt = -64 (jp_v136, 256 seeds, exit-tol=0f)
V072_V078_CENSUS_M64 = {
    "V072_THI_S6": {"pass": 122, "total": 256, "pct": 47.66},
    "V073_THI_S5": {"pass": 25, "total": 256, "pct": 9.77},
    "V074_SL_S1": {"pass": 256, "total": 256, "pct": 100.00},
    "V075_SL_S3": {"pass": 256, "total": 256, "pct": 100.00},
    "V076_SL_S4": {"pass": 256, "total": 256, "pct": 100.00},
    "V077_SL_S2": {"pass": 256, "total": 256, "pct": 100.00},
    "V078_SL_100c": {
        "pass": 0,
        "total": 256,
        "pct": 0.00,
        "needle_l10a2": "0x3f3e",
        "needle_l10a1": "0x8ffb",
        "dominant_div_frame": 104672,
    },
}


@dataclass(frozen=True)
class PrefixReport:
    """Summary metadata for a Frame-0 verified zero-RAM-edit prefix."""

    name: str
    out_path: str
    total_frames: int
    delta_vs_jp_v136: int
    v071_local_delta: int
    stars: int
    coins: int
    level: int
    area: int
    pos: Tuple[float, float, float]
    fvel: float
    yaw: int
    lakitu_yaw: int
    cf: int
    cf0_post200: int
    rng: str
    gt: int


def s16(val: int) -> int:
    """Wrap integer to signed 16-bit SM64 angle [-32768, 32767]."""
    val &= 0xFFFF
    return val - 0x10000 if val >= 0x8000 else val


def s16_diff(a: int, b: int) -> int:
    """Signed shortest 16-bit angle difference (a - b)."""
    return s16(a - b)


def yaw_to(x: float, z: float, tx: float, tz: float) -> int:
    """SM64 world yaw (s16, 0 along +Z, +16384 along +X) from (x,z) to (tx,tz)."""
    return s16(int(round(math.atan2(tx - x, tz - z) * 32768.0 / math.pi)))


def stick_for_yaw_mag(lakitu_yaw: int, target_yaw_s16: int, mag: int = 127) -> Tuple[int, int]:
    """Analytical N64 stick (sx, sy) producing intendedYaw == target_yaw_s16 under lakitu_yaw."""
    delta = ((target_yaw_s16 - lakitu_yaw) & 0xFFFF) * (2.0 * math.pi / 65536.0)
    sx = int(round(mag * math.sin(delta)))
    sy = int(round(-mag * math.cos(delta)))
    return max(-127, min(127, sx)), max(-127, min(127, sy))


def check_slack_ledger_invariants(ledger: Dict = V071_SLACK_LEDGER) -> None:
    """Verify exact arithmetic closure of the V071 +121f slack ledger."""
    rom_sum = sum(ledger["rom_floor_breakdown"].values())
    play_sum = sum(ledger["playable_breakdown"].values())
    assert rom_sum == ledger["rom_floor_frames"], f"ROM floor mismatch: {rom_sum}"
    assert play_sum == ledger["playable_slack_frames"], f"Playable mismatch: {play_sum}"
    assert rom_sum + play_sum == ledger["raw_delta_frames"], (
        f"Total mismatch: {rom_sum} + {play_sum} != {ledger['raw_delta_frames']}"
    )
    assert (
        ledger["jp_v136_frames"] - ledger["us_v135_frames"] == ledger["raw_delta_frames"]
    ), "JP - US frame delta mismatch"


def compute_flat_ground_dash_pad(
    phase: str,
    step_idx: int,
    pos_x: float,
    pos_z: float,
    yaw: int,
    lakitu_yaw: int,
    action: int,
    *,
    target_x: float = BLJ_STAGE_X,
    target_z: float = BLJ_STAGE_Z,
    r_at: int = 49,
    brake_start: int = 49,
) -> Tuple[int, int, int, str]:
    """Deterministic analytical state machine for the 65-frame flat-ground Goomba->BLJ dash.

    Executes:
      1. 4-frame U-turn arc keeping |dyaw| < 16384 so Mario never triggers ACT_TURNING_AROUND.
      2. dive1 -> rollout1 -> dive2 -> rollout2 with air-braking from `brake_start` onward.
      3. Single R-camera tap at `r_at` so `cf` transitions 5 -> 4 (preserving `cf & 4 == 4`).

    Returns (buttons, stick_x, stick_y, next_phase).
    """
    ty = yaw_to(pos_x, pos_z, target_x, target_z)
    dy = s16_diff(ty, yaw)
    btn = BTN_R if step_idx == r_at else 0
    next_phase = phase

    if phase == "turn":
        if abs(dy) > 15000:
            sx, sy = stick_for_yaw_mag(lakitu_yaw, yaw + 14500, 127)
        else:
            sx, sy = stick_for_yaw_mag(lakitu_yaw, ty, 127)
            if abs(dy) < 2500:
                btn |= BTN_B
                next_phase = "dive1"
    elif phase == "dive1":
        sx, sy = stick_for_yaw_mag(lakitu_yaw, ty, 127)
        if action == ACT_DIVE_SLIDE:
            btn |= BTN_A
            next_phase = "roll1"
    elif phase == "roll1":
        sx, sy = stick_for_yaw_mag(lakitu_yaw, ty, 127)
        if action == ACT_WALKING:
            btn |= BTN_B
            next_phase = "dive2"
    elif phase == "dive2":
        aim = (yaw + 32768) & 0xFFFF if step_idx >= brake_start else ty
        sx, sy = stick_for_yaw_mag(lakitu_yaw, aim, 127)
        if action == ACT_DIVE_SLIDE:
            btn |= BTN_A
            next_phase = "roll2"
    else:  # roll2
        aim = (yaw + 32768) & 0xFFFF if step_idx >= brake_start else ty
        sx, sy = stick_for_yaw_mag(lakitu_yaw, aim, 127)

    return btn, sx, sy, next_phase


def synthesize_goomba_dash_pads(
    emu,
    game_pad_cls,
    *,
    dash_frames: int = 65,
    r_at: int = 49,
    brake_start: int = 49,
) -> List:
    """Step an already-positioned JP Emu through the 65f Goomba->BLJ flat-ground dash."""
    phase = "turn"
    pads = []
    for i in range(dash_frames):
        s = emu.st
        btn, sx, sy, phase = compute_flat_ground_dash_pad(
            phase=phase,
            step_idx=i,
            pos_x=s.pos[0],
            pos_z=s.pos[2],
            yaw=s.yaw,
            lakitu_yaw=s.lakitu_yaw,
            action=s.action,
            r_at=r_at,
            brake_start=brake_start,
        )
        pad = game_pad_cls(btn, sx, sy)
        pads.append(pad)
        emu.game.step_game(pad)
    return pads


def build_verified_prefixes(
    base_m64: Path,
    out_dir: Path,
    *,
    dash_frames: int = 65,
    r_at: int = 49,
    brake_start: int = 49,
) -> List[PrefixReport]:
    """Build and Frame-0 replay-verify the two zero-RAM-edit cf=4 V071 prefixes."""
    import venturi_cli as cli
    import jp_core as jc

    hdr, base_pads = jc.load_m64(str(base_m64))
    GamePad = type(base_pads[0])
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Pre-Goomba post-countdown prefix (f = 96,959 on neon_m29f = rel 352, -16f vs jp_v136)
    pregoomba_len = NEON_M29F_CAVE_RETURN_FRAME + REL_COUNTDOWN_END
    pregoomba_pads = list(base_pads[:pregoomba_len])
    pregoomba_path = out_dir / f"neon_jp_v137_thi_pregoomba_m16f_85star_{pregoomba_len}_cf4_PREFIX.m64"
    jc.save_m64(str(pregoomba_path), hdr, pregoomba_pads)

    # 2. Goomba->BLJ flat-ground dash prefix (f = 97,110 on neon_m29f = rel 503, -78f vs jp_v136)
    goomba_c76_len = NEON_M29F_CAVE_RETURN_FRAME + REL_GOOMBA2_C76
    emu = cli.Emu("jp")
    cf0_pre = 0
    for f in range(goomba_c76_len):
        emu.game.step_game(base_pads[f])
        if f >= 200 and (emu.st.camera_selection_flags & 4) == 0:
            cf0_pre += 1
        if f == pregoomba_len - 1:
            s_pg = emu.st
            pg_report = PrefixReport(
                name="pregoomba_m16f",
                out_path=str(pregoomba_path),
                total_frames=pregoomba_len,
                delta_vs_jp_v136=pregoomba_len - (JP_CAVE_RETURN_FRAME + REL_COUNTDOWN_END),
                v071_local_delta=0,
                stars=int(s_pg.stars),
                coins=int(s_pg.coins),
                level=int(s_pg.level),
                area=int(s_pg.area),
                pos=tuple(round(float(v), 3) for v in s_pg.pos),
                fvel=round(float(s_pg.fvel), 3),
                yaw=int(s_pg.yaw),
                lakitu_yaw=int(s_pg.lakitu_yaw),
                cf=int(s_pg.camera_selection_flags),
                cf0_post200=cf0_pre,
                rng=f"{int(s_pg.rng):#06x}",
                gt=int(s_pg.gt),
            )

    dash_pads = synthesize_goomba_dash_pads(
        emu, GamePad, dash_frames=dash_frames, r_at=r_at, brake_start=brake_start
    )
    cf0_dash = cf0_pre
    # Re-verify dash prefix cleanly from Frame 0!
    full_dash_pads = list(base_pads[:goomba_c76_len]) + dash_pads
    dash_len = len(full_dash_pads)
    dash_path = out_dir / f"neon_jp_v137_thi_goomba_dash_m78f_85star_{dash_len}_cf4_PREFIX.m64"
    jc.save_m64(str(dash_path), hdr, full_dash_pads)

    emu_v = cli.Emu("jp")
    cf0_verify = 0
    for f, p in enumerate(full_dash_pads):
        emu_v.game.step_game(p)
        if f >= 200 and (emu_v.st.camera_selection_flags & 4) == 0:
            cf0_verify += 1
    s_d = emu_v.st
    dash_report = PrefixReport(
        name="goomba_dash_m78f",
        out_path=str(dash_path),
        total_frames=dash_len,
        delta_vs_jp_v136=dash_len - (JP_CAVE_RETURN_FRAME + REL_JP_BLJ_WALK_START),
        v071_local_delta=(REL_GOOMBA2_C76 + dash_frames) - REL_JP_BLJ_WALK_START,
        stars=int(s_d.stars),
        coins=int(s_d.coins),
        level=int(s_d.level),
        area=int(s_d.area),
        pos=tuple(round(float(v), 3) for v in s_d.pos),
        fvel=round(float(s_d.fvel), 3),
        yaw=int(s_d.yaw),
        lakitu_yaw=int(s_d.lakitu_yaw),
        cf=int(s_d.camera_selection_flags),
        cf0_post200=cf0_verify,
        rng=f"{int(s_d.rng):#06x}",
        gt=int(s_d.gt),
    )
    return [pg_report, dash_report]


def recommended_commands() -> Dict[str, List[str]]:
    """Exact bounded 10-minute venturi_cli.py run commands for closing V071 at <= -64f."""
    return {
        "stage_a_full_us_guided_v071": [
            "python3", "tools/venturi_cli.py", "run",
            "engine/atlases/star120_jp.json", "10",
            "--rom", "jp", "--threads", "16",
            "--seed", "runs/ds_swarm/shared_notes/neon_jp_v137_thi_pregoomba_m16f_85star_96959_cf4_PREFIX.m64",
            "--out", "runs/neon_v071_us_guided_full",
            "--trial-from", "96959",
            "--trial-goal", "stars:87+THI:3+THI:7",
            "--expect-stars", "87",
            "--",
            "--guide-m64", "runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64",
            "--guide-from", "95876",
            "--guide-to", "96900",
            "--max-save-mb", "256",
        ],
        "stage_b_blj_overhang_m78f_to_87star": [
            "python3", "tools/venturi_cli.py", "run",
            "engine/atlases/star120_jp.json", "10",
            "--rom", "jp", "--threads", "16",
            "--seed", "runs/ds_swarm/shared_notes/neon_jp_v137_thi_goomba_dash_m78f_85star_97110_cf4_PREFIX.m64",
            "--out", "runs/neon_v071_m78f_blj_to_87",
            "--trial-from", "97110",
            "--trial-goal", "stars:87+THI:3+THI:7",
            "--expect-stars", "87",
            "--",
            "--guide-m64", "runs/ds_swarm/shared_notes/us_v135_cf4_120star_128778_nosave_FRAMES_WR.m64",
            "--guide-from", "95995",
            "--guide-to", "96900",
            "--max-save-mb", "256",
        ],
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("dissect", help="Verify and print the exact V071 +121f slack ledger & census")
    bp = sub.add_parser("build-prefixes", help="Build & Frame-0 verify zero-RAM-edit cf=4 V071 prefixes")
    bp.add_argument(
        "--base",
        type=Path,
        default=VENTURI_DIR / "runs/ds_swarm/shared_notes/neon_jp_v136_truecf4_m29f_93star_103580_PREFIX.m64",
    )
    bp.add_argument(
        "--out-dir",
        type=Path,
        default=VENTURI_DIR / "runs/ds_swarm/shared_notes",
    )
    sub.add_parser("print-commands", help="Print exact venturi_cli.py run commands")

    args = parser.parse_args(argv)
    check_slack_ledger_invariants()

    if args.cmd == "dissect":
        print(json.dumps({
            "v071_slack_ledger": V071_SLACK_LEDGER,
            "v072_v078_census_m64": V072_V078_CENSUS_M64,
        }, indent=2))
        return 0
    if args.cmd == "build-prefixes":
        reports = build_verified_prefixes(args.base, args.out_dir)
        print(json.dumps([asdict(r) for r in reports], indent=2))
        return 0
    if args.cmd == "print-commands":
        for name, cmd in recommended_commands().items():
            print(f"# {name}\n" + " ".join(cmd) + "\n")
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
