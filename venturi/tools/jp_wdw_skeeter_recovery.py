"""JP WDW downtown Skeeter/coin dissection, local steering probes, and clean --seed builder.

Pure Python/WASM diagnostic & seed-export helper (not a search engine).
Zero RAM edits in any exported .m64 recording; preserves cf & 4 == 4.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from jp_postsl_splice import BASE, BASE_SHA, checked
from jp_prop_audit import NOSAVE_SHA
from jp_wdw_downtown import ENTRY, extend

SEED_NAME = "jp_neon_sl5_m8_wdw_downtown_entry_100star_58c_110722_cf4_SEED.m64"
REF_DOWNTOWN_ENTRY = ENTRY + 8  # 110730 in v136
REF_L6A2_EXIT = 111748          # L6.2 castle arrival after WDW:100c+WDW:S5 in v136
EXPECTED_ENTRY_STATE = {
    "frame": ENTRY,
    "level": 11,
    "area": 2,
    "stars": 100,
    "coins": 58,
    "rng": 0x1237,
    "gt": 110723,
    "cf_mask": 4,
}

# Complete coin inventory in WDW Area 2 (levels/wdw/areas/2/macro.inc.c)
WDW_AREA2_COIN_SUPPLY = {
    "red_coins": 16,      # 8 x 2c
    "ring_par2": 8,       # macro_coin_ring_horizontal_flying (-772,-2320,772)
    "line_par55": 5,      # macro_coin_line_horizontal (100,-1791,-2100)
    "line_par54": 5,      # macro_coin_line_horizontal (-770,-320,2820)
    "line_par76": 5,      # macro_coin_line_horizontal (1089,-1279,968)
    "skeeter_75": 3,      # macro_skeeter (-1240,-520,540)
    "skeeter_74": 3,      # macro_skeeter (-260,-620,1560)
}


def total_area2_coins() -> int:
    return sum(WDW_AREA2_COIN_SUPPLY.values())


def verify_wdw_seed_bytes(raw: bytes) -> Dict[str, object]:
    """Verify exact SHA, canonical 0x400 header length, and live Frame-0 JP WASM state."""
    expected_len = 1024 + 4 * ENTRY
    if len(raw) != expected_len:
        raise ValueError(f"expected {expected_len} bytes ({ENTRY} inputs), got {len(raw)}")
    sha = hashlib.sha256(raw).hexdigest()
    if sha != NOSAVE_SHA:
        raise ValueError(f"prefix SHA mismatch: expected {NOSAVE_SHA}, got {sha}")

    import tempfile
    import venturi_cli as cli

    with tempfile.NamedTemporaryFile(suffix=".m64") as tf:
        tf.write(raw)
        tf.flush()
        _, pads = cli.jc.load_m64(tf.name)
    if len(pads) != ENTRY:
        raise ValueError(f"decoded {len(pads)} pads, expected {ENTRY}")

    e = cli.Emu("jp")
    s = e.st
    cf_ok = True
    for f, pad in enumerate(pads, 1):
        e.game.step_game(pad)
        if f >= 105055 and not (s.camera_selection_flags & 4):
            cf_ok = False
    state = {
        "frame": ENTRY,
        "sha256": sha,
        "level": int(s.level),
        "area": int(s.area),
        "stars": int(s.stars),
        "coins": int(s.coins),
        "rng": int(s.rng),
        "rng_hex": hex(int(s.rng)),
        "gt": int(s.gt),
        "cf": int(s.camera_selection_flags),
        "cf4_preserved": cf_ok and bool(s.camera_selection_flags & 4),
        "pos": [round(float(v), 2) for v in s.pos],
    }
    if (
        state["level"] != EXPECTED_ENTRY_STATE["level"]
        or state["area"] != EXPECTED_ENTRY_STATE["area"]
        or state["stars"] != EXPECTED_ENTRY_STATE["stars"]
        or state["coins"] != EXPECTED_ENTRY_STATE["coins"]
        or state["rng"] != EXPECTED_ENTRY_STATE["rng"]
        or state["gt"] != EXPECTED_ENTRY_STATE["gt"]
        or not state["cf4_preserved"]
    ):
        raise ValueError(f"unexpected downtown entry state: {state}")
    return state


def build_wdw_downtown_seed(prefix_path: Path, out_path: Path) -> Dict[str, object]:
    """Validate the clean SL:S5 -8f prefix and write it as a clean WDW downtown --seed .m64."""
    raw = checked(prefix_path, NOSAVE_SHA)
    state = verify_wdw_seed_bytes(raw)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(raw)
    state["out"] = str(out_path)
    return state


def probe_local_steering(base_path: Path, prefix_path: Path) -> Dict[str, object]:
    """Reproduce the deterministic local steering probes on the SL:S5 -8f downtown extension."""
    import tempfile
    import venturi_cli as cli
    import seed_census as census

    trial_bytes = extend(checked(base_path, BASE_SHA), checked(prefix_path, NOSAVE_SHA), delay=0)
    with tempfile.NamedTemporaryFile(suffix=".m64") as tf:
        tf.write(trial_bytes)
        tf.flush()
        _, pads = cli.jc.load_m64(tf.name)

    GamePad = type(pads[0])
    e = cli.Emu("jp")
    s = e.st
    save, load = census._snap_api()

    snaps: Dict[int, object] = {}
    sk75_kill: Optional[int] = None
    sk74_kill: Optional[int] = None
    prev_sk = {74, 75}
    for f, pad in enumerate(pads[:111369], 1):
        e.game.step_game(pad)
        if f in (111032, 111280):
            snaps[f] = save(e.game)
        if 110908 <= f <= 111105:
            live_sk = {o["slot"] for o in e.objects() if o["bhv"] == "0x007fa300" and o["slot"] in (74, 75)}
            if 75 in prev_sk and 75 not in live_sk and sk75_kill is None:
                sk75_kill = f
            if 74 in prev_sk and 74 not in live_sk and sk74_kill is None:
                sk74_kill = f
            prev_sk = live_sk
    base_111368_coins = int(s.coins)
    base_111368_reds = int(s.red_coins)
    base_rem_sk = [
        {"slot": o["slot"], "parent": o["parent_slot"], "pos": [round(float(x), 1) for x in o["pos"]]}
        for o in sorted(e.objects(), key=lambda x: x["slot"])
        if o["bhv"] == "0x007f5380" and o["parent_slot"] in (74, 75)
    ]

    # Probe 1: Gazebo drop (clear A+B on f111287..111290 -> grabs p75 s51 + p74 s19 -> 94c by f111303)
    load(e.game, snaps[111280])
    for f in range(111281, 111316):
        p = pads[f - 1]
        if 111287 <= f < 111291:
            p = GamePad(0x0010, p.stick_x, p.stick_y)
        e.game.step_game(p)
    gz_coins = int(s.coins)
    gz_pos = [round(float(x), 1) for x in s.pos]

    # Probe 2: par=54 5th coin (-770,-306,3140) steering (sx=127, sy=64 on f111036..111050)
    load(e.game, snaps[111032])
    min_d54 = 9999.0
    for f in range(111033, 111060):
        p = pads[f - 1]
        if 111036 <= f <= 111050:
            p = GamePad(p.button, 127, 64)
        e.game.step_game(p)
        d = math.dist(s.pos, (-770.0, -306.0, 3140.0))
        if d < min_d54:
            min_d54 = d
    par54_coins = int(s.coins)
    par54_pos = [round(float(x), 1) for x in s.pos]

    return {
        "base_trial": {
            "sk75_kill_frame": sk75_kill,
            "sk74_kill_frame": sk74_kill,
            "coins_at_111368": base_111368_coins,
            "red_coins_at_111368": base_111368_reds,
            "remaining_skeeter_coins_at_111368": base_rem_sk,
        },
        "gazebo_drop_111287_4f": {
            "coins_at_111315": gz_coins,
            "delta_vs_base_93c": gz_coins - 93,
            "pos_at_111315": gz_pos,
        },
        "par54_steer_111036_15f": {
            "coins_at_111059": par54_coins,
            "delta_vs_base_73c": par54_coins - 73,
            "min_dist_to_5th_coin": round(min_d54, 1),
            "pos_at_111059": par54_pos,
        },
    }


def format_atlas_search_cmd(
    seed_path: str,
    ref_path: str,
    out_dir: str = "runs/neon_jp_wdw_downtown_100c_s5",
    minutes: int = 5,
    threads: int = 16,
) -> List[str]:
    """Build the exact copy-paste venturi_cli.py run command for a 5m WDW downtown search."""
    return [
        "python3",
        "tools/venturi_cli.py",
        "run",
        "engine/atlases/star120_jp.json",
        str(minutes),
        "--rom",
        "jp",
        "--threads",
        str(threads),
        "--seed",
        seed_path,
        "--out",
        out_dir,
        "--trial-from",
        str(ENTRY),
        "--trial-goal",
        "stars:102@6.2+WDW:5+WDW:7",
        "--expect-stars",
        "102",
        "--",
        "--guide-m64",
        ref_path,
        "--guide-from",
        str(REF_DOWNTOWN_ENTRY),
        "--guide-to",
        str(REF_L6A2_EXIT),
        "--corridor",
        "off",
        "--speed-explore",
        "0.5",
        "--ts-frontier",
        "--ts-arrivals",
        "--max-save-mb",
        "256",
    ]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)

    b = sub.add_parser("build-seed", help="Validate and export the 58-coin WDW downtown entry seed.")
    b.add_argument("prefix", type=Path)
    b.add_argument("out", type=Path)

    pr = sub.add_parser("probe", help="Run deterministic local steering probes on the SL:S5 -8f trial.")
    pr.add_argument("swarm", type=Path)

    cm = sub.add_parser("cmd", help="Print the copy-paste 5m atlas_search command.")
    cm.add_argument("--seed", required=True)
    cm.add_argument("--ref", required=True)
    cm.add_argument("--out", default="runs/neon_jp_wdw_downtown_100c_s5")

    args = p.parse_args()
    if args.cmd == "build-seed":
        print(json.dumps(build_wdw_downtown_seed(args.prefix, args.out), indent=2))
    elif args.cmd == "probe":
        base = args.swarm / "shared_notes" / BASE
        prefix = args.swarm / "astra_jp_120star_prop_wr" / "jp_v136_sl5_m8_100star_wdw58_110722_nosave_PREFIX.m64"
        print(json.dumps(probe_local_steering(base, prefix), indent=2))
    elif args.cmd == "cmd":
        import shlex
        print(" ".join(shlex.quote(x) for x in format_atlas_search_cmd(args.seed, args.ref, args.out)))


if __name__ == "__main__":
    main()
