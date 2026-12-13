"""Frame-by-frame dissection of JP v136 vs US v135 midgame slack visits.

Pure Python/WASM diagnostic (zero RAM edits). Compares matched visits across
hub, selector, gameplay (pre-100c, dance/dialog/time_stop, post-100c), and
exit phases, separating non-playable JP ROM dialog/dance taxes from playable
movement slack.
"""
from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import sys
from typing import Dict, List, Optional, Sequence, Tuple

TOOLS_DIR = Path(__file__).resolve().parent
if str(TOOLS_DIR) not in sys.path:
    sys.path.insert(0, str(TOOLS_DIR))

from jp_slack_ledger import Visit, align, replay  # noqa: E402
from midlevel_0f import build_rng_index  # noqa: E402
import venturi_cli as cli  # noqa: E402

DEFAULT_TARGETS = (2, 3, 4, 5, 6, 11, 19, 37, 48, 74)

ACTION_NAMES = {
    0x00001300: "IDLE_WAITING",
    0x00001302: "STAR_DANCE_EXIT",
    0x00001303: "STAR_DANCE_WATER",
    0x00001307: "STAR_DANCE_NO_EXIT",
    0x00001308: "READING_SIGN",
    0x00001309: "JUMBO_STAR_CUTSCENE",
    0x0000130A: "WAITING_FOR_DIALOG",
    0x00001320: "READING_NPC_DIALOG",
    0x00001321: "READING_AUTOMATIC_DIALOG",
    0x00001322: "READING_NPC_DIALOG_2",
    0x00001337: "DISAPPEARED",
    0x00001904: "FALL_AFTER_STAR_GRAB",
    0x0C400201: "IDLE",
    0x04000440: "WALKING",
    0x03000880: "JUMP",
    0x03000881: "DOUBLE_JUMP",
    0x01000882: "TRIPLE_JUMP",
    0x03000888: "LONG_JUMP",
    0x0188088A: "DIVE",
    0x00880898: "SLIDE_KICK",
    0x02000445: "RIDING_SHELL_GROUND",
    0x0300089A: "RIDING_SHELL_JUMP",
    0x0100089B: "RIDING_SHELL_FALL",
}


def act_label(action: int) -> str:
    return ACTION_NAMES.get(action, f"0x{action:08x}")


@dataclass
class FrameSnap:
    rel: int
    frame: int
    level: int
    area: int
    action: int
    pos: Tuple[float, float, float]
    fvel: float
    yaw: int
    lakitu_yaw: int
    coins: int
    red_coins: int
    stars: int
    rng: int
    gt: int
    cf: int
    dialog: int
    dialog_state: int
    time_stop: int
    pad: Tuple[int, int, int]


def capture_visits(
    m64_path: Path,
    rom: str,
    visits: Sequence[Visit],
    target_indices: Sequence[int],
) -> Dict[int, List[FrameSnap]]:
    """Replay movie once from Frame 0 and capture per-frame snapshots for target visits."""
    want = {idx: visits[idx] for idx in target_indices}
    max_frame = max(v.start + v.duration for v in want.values())
    ranges = sorted((v.start, v.start + v.duration, idx) for idx, v in want.items())

    _, pads = cli.read_m64(str(m64_path))
    emu = cli.Emu(rom)
    st = emu.st
    out: Dict[int, List[FrameSnap]] = {idx: [] for idx in want}

    r_ptr = 0
    for frame in range(1, max_frame + 1):
        pad = pads[frame - 1]
        emu.step(pad)
        while r_ptr < len(ranges) and frame > ranges[r_ptr][1]:
            r_ptr += 1
        if r_ptr >= len(ranges):
            break
        s, e, idx = ranges[r_ptr]
        if s <= frame <= e:
            out[idx].append(
                FrameSnap(
                    rel=frame - s,
                    frame=frame,
                    level=int(st.level),
                    area=int(st.area),
                    action=int(st.action),
                    pos=tuple(round(float(x), 3) for x in st.pos),
                    fvel=round(float(st.fvel), 4),
                    yaw=int(st.yaw),
                    lakitu_yaw=int(st.lakitu_yaw),
                    coins=int(st.coins),
                    red_coins=int(st.red_coins),
                    stars=int(st.stars),
                    rng=int(st.rng),
                    gt=int(st.gt),
                    cf=int(st.camera_selection_flags),
                    dialog=int(st.dialog),
                    dialog_state=int(st.dialog_state),
                    time_stop=int(st.time_stop),
                    pad=(int(pad[0]), int(pad[1]), int(pad[2])),
                )
            )
    return out


def summarize_side(snaps: List[FrameSnap], visit: Visit, rng_idx: Dict[int, int]) -> dict:
    """Extract milestones, dialog/dance/time_stop taxes, cf&4 status, and coin timeline."""
    spawn_rel = visit.spawn - visit.start
    grab_rel = visit.grab - visit.start
    play = [f for f in snaps if spawn_rel <= f.rel <= grab_rel]

    star_events = []
    prev_stars = snaps[0].stars if snaps else 0
    for f in snaps:
        if f.stars > prev_stars:
            star_events.append(
                dict(
                    stars=f.stars,
                    frame=f.frame,
                    rel_visit=f.rel,
                    rel_spawn=f.rel - spawn_rel,
                    coins=f.coins,
                    red_coins=f.red_coins,
                    area=f.area,
                    action=act_label(f.action),
                    pos=f.pos,
                    rng=f"0x{f.rng:04x}",
                )
            )
            prev_stars = f.stars

    dialog_runs = []
    cur_dlg = None
    for f in play:
        active = f.dialog >= 0 or f.action in (
            0x0000130A,
            0x00001320,
            0x00001321,
            0x00001322,
            0x00001307,
        ) or (f.time_stop & 0x42) != 0
        key = (f.dialog, act_label(f.action), f.time_stop)
        if active:
            if cur_dlg is None or cur_dlg["key"] != key:
                cur_dlg = {
                    "key": key,
                    "dialog": f.dialog,
                    "action": act_label(f.action),
                    "time_stop": f.time_stop,
                    "start_frame": f.frame,
                    "start_rel_spawn": f.rel - spawn_rel,
                    "end_frame": f.frame,
                    "len": 1,
                }
                dialog_runs.append(cur_dlg)
            else:
                cur_dlg["end_frame"] = f.frame
                cur_dlg["len"] += 1
        else:
            cur_dlg = None

    coin_milestones = {}
    for target in (10, 20, 30, 40, 50, 60, 70, 80, 90, 95, 100):
        for f in play:
            if f.coins >= target:
                coin_milestones[target] = dict(
                    frame=f.frame,
                    rel_spawn=f.rel - spawn_rel,
                    area=f.area,
                    pos=f.pos,
                    fvel=f.fvel,
                    action=act_label(f.action),
                )
                break

    red_milestones = {}
    for target in range(1, 9):
        for f in play:
            if f.red_coins >= target:
                red_milestones[target] = dict(
                    frame=f.frame,
                    rel_spawn=f.rel - spawn_rel,
                    coins=f.coins,
                )
                break

    area_transitions = []
    prev_area = None
    for f in play:
        if prev_area is not None and f.area != prev_area:
            area_transitions.append(
                dict(
                    from_area=prev_area,
                    to_area=f.area,
                    frame=f.frame,
                    rel_spawn=f.rel - spawn_rel,
                    coins=f.coins,
                    red_coins=f.red_coins,
                )
            )
        prev_area = f.area

    action_counts = Counter(act_label(f.action) for f in play)
    time_stop_frames = sum(1 for f in play if f.time_stop != 0)
    dialog_frames = sum(1 for f in play if f.dialog >= 0)
    dance_no_exit_frames = sum(1 for f in play if f.action == 0x00001307)
    cf0_frames = [f.frame for f in snaps if not (f.cf & 4)]

    spawn_snap = play[0] if play else snaps[0]
    load_rel = visit.phases[0]
    load_snap = next((f for f in snaps if f.rel == load_rel), snaps[0])

    # Selector button analysis (load..spawn)
    sel_snaps = [f for f in snaps if load_rel <= f.rel < spawn_rel]
    sel_presses = [
        dict(rel_load=f.rel - load_rel, frame=f.frame, btn=f"0x{f.pad[0]:04x}", sx=f.pad[1], sy=f.pad[2])
        for f in sel_snaps
        if f.pad[0] != 0
    ]

    return dict(
        index=visit.index,
        name=visit.name,
        duration=visit.duration,
        phases=list(visit.phases),
        start=visit.start,
        load=visit.start + visit.phases[0],
        spawn=visit.spawn,
        grab=visit.grab,
        end=visit.start + visit.duration,
        load_rng=f"0x{load_snap.rng:04x}",
        load_rng_idx=rng_idx.get(load_snap.rng),
        load_gt=load_snap.gt,
        load_gt_mod64=load_snap.gt % 64,
        spawn_rng=f"0x{spawn_snap.rng:04x}",
        spawn_rng_idx=rng_idx.get(spawn_snap.rng),
        spawn_pos=spawn_snap.pos,
        spawn_yaw=spawn_snap.yaw,
        spawn_cam_yaw=spawn_snap.lakitu_yaw,
        spawn_cf=spawn_snap.cf,
        cf0_count=len(cf0_frames),
        cf0_first=cf0_frames[0] if cf0_frames else None,
        cf0_last=cf0_frames[-1] if cf0_frames else None,
        sel_presses=sel_presses[:8],
        star_events=star_events,
        dialog_frames=dialog_frames,
        dance_no_exit_frames=dance_no_exit_frames,
        time_stop_frames=time_stop_frames,
        dialog_runs=[{k: v for k, v in d.items() if k != "key"} for d in dialog_runs],
        area_transitions=area_transitions,
        coin_milestones=coin_milestones,
        red_milestones=red_milestones,
        top_actions=action_counts.most_common(12),
    )


def first_play_divergences(
    jp_snaps: List[FrameSnap],
    jp_visit: Visit,
    us_snaps: List[FrameSnap],
    us_visit: Visit,
) -> dict:
    """Compare gameplay frame-by-frame starting from spawn (rel_spawn = 0, 1, 2, ...)."""
    jp_s = jp_visit.spawn - jp_visit.start
    us_s = us_visit.spawn - us_visit.start
    jp_play = [f for f in jp_snaps if f.rel >= jp_s]
    us_play = [f for f in us_snaps if f.rel >= us_s]
    n = min(len(jp_play), len(us_play))

    first_pad_diff = None
    first_pos_diff = None
    first_act_diff = None
    first_coin_diff = None
    first_cam_diff = None

    for k in range(n):
        a, b = jp_play[k], us_play[k]
        if first_pad_diff is None and a.pad != b.pad:
            first_pad_diff = dict(
                rel_spawn=k,
                jp_frame=a.frame,
                us_frame=b.frame,
                jp_pad=a.pad,
                us_pad=b.pad,
                jp_pos=a.pos,
                us_pos=b.pos,
            )
        if first_pos_diff is None and any(abs(x - y) > 0.01 for x, y in zip(a.pos, b.pos)):
            first_pos_diff = dict(
                rel_spawn=k,
                jp_frame=a.frame,
                us_frame=b.frame,
                jp_pos=a.pos,
                us_pos=b.pos,
                jp_act=act_label(a.action),
                us_act=act_label(b.action),
                jp_fvel=a.fvel,
                us_fvel=b.fvel,
            )
        if first_act_diff is None and a.action != b.action:
            first_act_diff = dict(
                rel_spawn=k,
                jp_frame=a.frame,
                us_frame=b.frame,
                jp_act=act_label(a.action),
                us_act=act_label(b.action),
            )
        if first_coin_diff is None and a.coins != b.coins:
            first_coin_diff = dict(
                rel_spawn=k,
                jp_frame=a.frame,
                us_frame=b.frame,
                jp_coins=a.coins,
                us_coins=b.coins,
            )
        if first_cam_diff is None and a.lakitu_yaw != b.lakitu_yaw:
            first_cam_diff = dict(
                rel_spawn=k,
                jp_frame=a.frame,
                us_frame=b.frame,
                jp_cam_yaw=a.lakitu_yaw,
                us_cam_yaw=b.lakitu_yaw,
            )

    return dict(
        first_pad_diff=first_pad_diff,
        first_pos_diff=first_pos_diff,
        first_act_diff=first_act_diff,
        first_coin_diff=first_coin_diff,
        first_cam_diff=first_cam_diff,
    )


def dissect_visits(notes: Path, targets: Sequence[int]) -> List[dict]:
    jp_visits = replay(notes, "jp")
    us_visits = replay(notes, "us")
    pairs = align(jp_visits, us_visits)
    rng_idx = build_rng_index()

    jp_map = {j.index: (j, u) for j, u in pairs}
    jp_targets = [t for t in targets if t in jp_map]
    us_targets = [jp_map[t][1].index for t in jp_targets]

    from jp_slack_trials import BASE, US

    jp_snaps = capture_visits(notes / BASE, "jp", jp_visits, jp_targets)
    us_snaps = capture_visits(notes / US, "us", us_visits, us_targets)

    reports = []
    for t in jp_targets:
        jv, uv = jp_map[t]
        j_sum = summarize_side(jp_snaps[jv.index], jv, rng_idx)
        u_sum = summarize_side(us_snaps[uv.index], uv, rng_idx)
        divs = first_play_divergences(jp_snaps[jv.index], jv, us_snaps[uv.index], uv)

        # Star-by-star delta from spawn
        star_deltas = []
        for k, (js, us) in enumerate(zip(j_sum["star_events"], u_sum["star_events"])):
            star_deltas.append(
                dict(
                    star_slot=k + 1,
                    jp_frame=js["frame"],
                    us_frame=us["frame"],
                    jp_rel_spawn=js["rel_spawn"],
                    us_rel_spawn=us["rel_spawn"],
                    delta_from_spawn=js["rel_spawn"] - us["rel_spawn"],
                    jp_coins=js["coins"],
                    us_coins=us["coins"],
                )
            )

        coin_deltas = {}
        for c in sorted(set(j_sum["coin_milestones"]) & set(u_sum["coin_milestones"])):
            jm = j_sum["coin_milestones"][c]
            um = u_sum["coin_milestones"][c]
            coin_deltas[c] = dict(
                jp_rel=jm["rel_spawn"],
                us_rel=um["rel_spawn"],
                delta=jm["rel_spawn"] - um["rel_spawn"],
                jp_frame=jm["frame"],
                us_frame=um["frame"],
            )

        # Action diff (JP - US)
        j_acts = dict(j_sum["top_actions"])
        u_acts = dict(u_sum["top_actions"])
        all_acts = set(j_acts) | set(u_acts)
        act_diffs = sorted(
            ((j_acts.get(a, 0) - u_acts.get(a, 0), a, j_acts.get(a, 0), u_acts.get(a, 0)) for a in all_acts),
            key=lambda x: -abs(x[0]),
        )

        reports.append(
            dict(
                visit_id=f"V{jv.index:03d}",
                us_visit_id=f"V{uv.index:03d}",
                name=jv.name,
                delta_total=jv.duration - uv.duration,
                delta_phases=[a - b for a, b in zip(jv.phases, uv.phases)],
                delta_dialog_frames=j_sum["dialog_frames"] - u_sum["dialog_frames"],
                delta_dance_no_exit=j_sum["dance_no_exit_frames"] - u_sum["dance_no_exit_frames"],
                delta_time_stop=j_sum["time_stop_frames"] - u_sum["time_stop_frames"],
                star_deltas=star_deltas,
                coin_deltas=coin_deltas,
                divergences=divs,
                top_action_diffs=[
                    dict(action=a, delta=d, jp=ja, us=ua) for d, a, ja, ua in act_diffs[:8] if d != 0
                ],
                jp=j_sum,
                us=u_sum,
            )
        )
    return reports


def print_report(reports: List[dict]) -> None:
    for r in reports:
        jp, us = r["jp"], r["us"]
        print("=" * 88)
        print(
            f"{r['visit_id']} (US {r['us_visit_id']}) {r['name']} | "
            f"JP={jp['duration']}f US={us['duration']}f Δ={r['delta_total']:+d}f "
            f"(H/S/G/E Δ={r['delta_phases']})"
        )
        print(
            f"  JP: start={jp['start']} load={jp['load']} spawn={jp['spawn']} grab={jp['grab']} end={jp['end']} "
            f"cf0={jp['cf0_count']} load_rng={jp['load_rng']}(idx={jp['load_rng_idx']}) gt%64={jp['load_gt_mod64']}"
        )
        print(
            f"  US: start={us['start']} load={us['load']} spawn={us['spawn']} grab={us['grab']} end={us['end']} "
            f"cf0={us['cf0_count']} load_rng={us['load_rng']}(idx={us['load_rng_idx']}) gt%64={us['load_gt_mod64']}"
        )
        print(
            f"  Taxes (JP vs US): dialog={jp['dialog_frames']} vs {us['dialog_frames']} ({r['delta_dialog_frames']:+d}f) | "
            f"dance_no_exit={jp['dance_no_exit_frames']} vs {us['dance_no_exit_frames']} ({r['delta_dance_no_exit']:+d}f) | "
            f"time_stop={jp['time_stop_frames']} vs {us['time_stop_frames']} ({r['delta_time_stop']:+d}f)"
        )
        for sd in r["star_deltas"]:
            print(
                f"  Star#{sd['star_slot']}: JP@{sd['jp_frame']} (spawn+{sd['jp_rel_spawn']}f, {sd['jp_coins']}c) "
                f"vs US@{sd['us_frame']} (spawn+{sd['us_rel_spawn']}f, {sd['us_coins']}c) "
                f"-> Δ_from_spawn={sd['delta_from_spawn']:+d}f"
            )
        if r["coin_deltas"]:
            c_str = " ".join(f"{c}c:{v['delta']:+d}" for c, v in r["coin_deltas"].items())
            print(f"  Coin Δ (JP-US rel spawn): {c_str}")
        if jp["area_transitions"] or us["area_transitions"]:
            print(f"  Area trans JP: {jp['area_transitions']}")
            print(f"  Area trans US: {us['area_transitions']}")
        if jp["dialog_runs"] or us["dialog_runs"]:
            j_dr = [(d["dialog"], d["action"], d["start_rel_spawn"], d["len"]) for d in jp["dialog_runs"]]
            u_dr = [(d["dialog"], d["action"], d["start_rel_spawn"], d["len"]) for d in us["dialog_runs"]]
            print(f"  Dialog/TS runs JP (dlg,act,rel,len): {j_dr[:8]}")
            print(f"  Dialog/TS runs US (dlg,act,rel,len): {u_dr[:8]}")
        divs = r["divergences"]
        print(
            f"  First diffs rel_spawn: pad={divs['first_pad_diff']['rel_spawn'] if divs['first_pad_diff'] else None} "
            f"pos={divs['first_pos_diff']['rel_spawn'] if divs['first_pos_diff'] else None} "
            f"act={divs['first_act_diff']['rel_spawn'] if divs['first_act_diff'] else None} "
            f"cam={divs['first_cam_diff']['rel_spawn'] if divs['first_cam_diff'] else None} "
            f"coins={divs['first_coin_diff']['rel_spawn'] if divs['first_coin_diff'] else None}"
        )
        if r["top_action_diffs"]:
            ad = ", ".join(f"{x['action']}:{x['delta']:+d}({x['jp']}/{x['us']})" for x in r["top_action_diffs"][:6])
            print(f"  Action diffs: {ad}")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("notes", type=Path, help="Path to shared_notes directory")
    parser.add_argument(
        "--visits",
        default=",".join(str(x) for x in DEFAULT_TARGETS),
        help="Comma-separated JP visit indices (default: 2,3,4,5,6,11,19,37,48,74)",
    )
    parser.add_argument("--json-out", type=Path, default=None, help="Optional JSON output path")
    args = parser.parse_args(argv)
    targets = [int(x.strip()) for x in args.visits.split(",") if x.strip()]
    reports = dissect_visits(args.notes, targets)
    print_report(reports)
    if args.json_out is not None:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(reports, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
