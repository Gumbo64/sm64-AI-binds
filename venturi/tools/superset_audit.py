#!/usr/bin/env python3
"""superset_audit.py -- Full 120-star JP-vs-US gameplay vs cutscene/transition audit.

Replays a JP power-on .m64 and a US reference .m64 once each using `venturi_cli.Emu` +
`jp_core.FastState`, aligns all 120 stars by canonical `(course, star_bit)` regardless of
visit order, splits every star into `controllable_frames` vs `uncontrollable_frames` to
expose the JP-Adjusted Fair Par (`delta_gameplay` vs `delta_cutscene`), extracts fine
milestones (red coins, coin checkpoints, area/cannon/door events, star grab) and
trick/kinematic signatures, and emits a ranked Markdown audit report.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import sys
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

# Ensure `tools/` is on sys.path whether invoked as `tools/superset_audit.py` or imported.
_TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
if _TOOLS_DIR not in sys.path:
    sys.path.insert(0, _TOOLS_DIR)

# Self-bootstrap into project venv if sm64_binds is missing (only when run as script).
if __name__ == "__main__":
    try:
        import sm64_binds  # noqa: F401
    except ImportError:
        if os.environ.get("VENTURI_CLI_REEXEC") != "1":
            for _py in (
                "/workspaces/sm64-combined/sm64-binds/python/.venv/bin/python",
                "/workspaces/sm64-combined/sm64-binds-jp/python/.venv/bin/python3",
            ):
                if os.path.exists(_py):
                    os.environ["VENTURI_CLI_REEXEC"] = "1"
                    os.execv(_py, [_py, os.path.abspath(sys.argv[0])] + sys.argv[1:])

from venturi_cli import COURSES, Emu, jc, load_power_on_movie  # noqa: E402


# ---------------------------------------------------------------------------
# Exact SM64 Action Constants (sm64-port/include/sm64.h)
# ---------------------------------------------------------------------------
STAR_DANCE_ACTS = frozenset({
    jc.ACT_STAR_DANCE_EXIT,        # 0x00001302
    jc.ACT_STAR_DANCE_WATER,       # 0x00001303
    jc.ACT_STAR_DANCE_NO_EXIT,     # 0x00001307
    jc.ACT_FALL_AFTER_STAR_GRAB,   # 0x00001904
    jc.ACT_JUMBO_STAR_CUTSCENE,    # 0x00001909
})

DOOR_WARP_ACTS = frozenset({
    0x00001320,  # ACT_PULLING_DOOR
    0x00001321,  # ACT_PUSHING_DOOR
    0x00001322,  # ACT_WARP_DOOR_SPAWN
    0x00001331,  # ACT_ENTERING_STAR_DOOR
})

CANNON_ACTS = frozenset({
    0x00001371,  # ACT_IN_CANNON
    0x00880898,  # ACT_SHOT_FROM_CANNON
})

TRICK_ACTION_GROUPS: Dict[str, frozenset] = {
    "WALL_KICK": frozenset({
        0x03000886,  # ACT_WALL_KICK_AIR
    }),
    "CANNON": CANNON_ACTS,
    "DIVE": frozenset({
        0x0188088A,  # ACT_DIVE
        0x00880456,  # ACT_DIVE_SLIDE
    }),
    "LONG_JUMP": frozenset({
        0x03000888,  # ACT_LONG_JUMP
        0x00000479,  # ACT_LONG_JUMP_LAND
        0x0800023B,  # ACT_LONG_JUMP_LAND_STOP
    }),
    "DAMAGE_KB": frozenset({
        0x00020460,  # ACT_HARD_BACKWARD_GROUND_KB
        0x00020461,  # ACT_HARD_FORWARD_GROUND_KB
        0x00020462,  # ACT_BACKWARD_GROUND_KB
        0x00020463,  # ACT_FORWARD_GROUND_KB
        0x00020464,  # ACT_SOFT_BACKWARD_GROUND_KB
        0x00020465,  # ACT_SOFT_FORWARD_GROUND_KB
        0x010208B0,  # ACT_BACKWARD_AIR_KB
        0x010208B1,  # ACT_FORWARD_AIR_KB
        0x010208B2,  # ACT_HARD_FORWARD_AIR_KB
        0x010208B3,  # ACT_HARD_BACKWARD_AIR_KB
        0x010208B4,  # ACT_BURNING_JUMP
        0x010208B5,  # ACT_BURNING_FALL
        0x010208B7,  # ACT_LAVA_BOOST
        0x00020449,  # ACT_BURNING_GROUND
        0x010208BD,  # ACT_THROWN_FORWARD
        0x010208BE,  # ACT_THROWN_BACKWARD
    }),
    "FLOOR_SLIDE": frozenset({
        0x00840452,  # ACT_BUTT_SLIDE
        0x008C0453,  # ACT_STOMACH_SLIDE
        0x00840454,  # ACT_HOLD_BUTT_SLIDE
        0x04808459,  # ACT_CROUCH_SLIDE
        0x0300088E,  # ACT_BUTT_SLIDE_AIR
        0x010008A2,  # ACT_HOLD_BUTT_SLIDE_AIR
    }),
    "TWIRLING": frozenset({
        0x108008A4,  # ACT_TWIRLING
    }),
}

TRICK_KEYS = ("WALL_KICK", "CANNON", "DIVE", "LONG_JUMP", "DAMAGE_KB", "FLOOR_SLIDE", "TWIRLING")
COIN_CHECKPOINTS = (20, 40, 60, 80, 100)

CASTLE_STAR_NAMES = {
    0: "Toad1",
    1: "Toad2",
    2: "Toad3",
    3: "MIPS1",
    4: "MIPS2",
}

DEFAULT_JP_M64 = "runs/ds_swarm/master_live_120star_jp.m64"
DEFAULT_US_M64 = "/workspaces/sm64-combined/sm64-binds/tas/tasvideos-7310M-120star.m64"
DEFAULT_OUT_MD = "runs/ds_swarm/shared_notes/superset_audit_129836.md"


# ---------------------------------------------------------------------------
# Data Models
# ---------------------------------------------------------------------------
@dataclass(frozen=True, slots=True)
class FrameSample:
    """Compact per-frame snapshot captured during a single WASM replay pass."""
    frame: int
    course: int
    level: int
    area: int
    act_num: int
    action: int
    fvel: float
    vy: float
    coins: int
    red_coins: int
    stars: int
    dialog: int
    dialog_state: int
    menu_mode: int
    play_mode: int
    transition: int
    act_select: bool
    time_stop: int
    # Tuple of (course_name, star_bit) newly collected on this exact frame (usually empty).
    new_stars: Tuple[Tuple[str, int], ...] = ()


@dataclass
class StarSegment:
    """Full frame, milestone, and kinematic breakdown for one collected star."""
    course_name: str
    star_bit: int
    star_order: int  # 1-based collection index in this movie
    visit_index: int
    is_hub_star: bool
    paired_in_visit: Tuple[str, ...]
    start_frame: int
    grab_frame: int
    end_frame: int  # inclusive
    total_frames: int
    controllable_frames: int
    uncontrollable_frames: int
    unc_breakdown: Dict[str, int]
    # Phase splits (relative to start_frame)
    intro_unc_frames: int
    approach_ctrl_frames: int
    approach_unc_frames: int
    exit_ctrl_frames: int
    exit_unc_frames: int
    # Milestones: {label: (rel_frame, ctrl_frames_so_far)}
    red_coin_milestones: Dict[int, Tuple[int, int]]
    coin_milestones: Dict[int, Tuple[int, int]]
    event_milestones: List[Tuple[str, int, int, str]]
    # Kinematic & trick signature
    peak_abs_fv: float
    peak_pos_fv: float
    min_neg_fv: float
    peak_vy: float
    action_frames: Dict[str, int]
    action_episodes: Dict[str, int]
    dialogs_seen: Dict[int, int] = field(default_factory=dict)

    @property
    def key(self) -> Tuple[str, int]:
        return (self.course_name, self.star_bit)

    @property
    def label(self) -> str:
        return format_star_label(self.course_name, self.star_bit)


@dataclass
class RunAudit:
    """Complete single-pass audit of a 120-star movie."""
    rom: str
    path: str
    total_frames: int
    boot_ctrl_frame: Optional[int]
    stars: Dict[Tuple[str, int], StarSegment]
    star_order: List[Tuple[str, int]]
    non_star_visits: List[Dict[str, object]]
    hub_overhead_frames: int
    hub_overhead_ctrl: int
    hub_overhead_unc: int


@dataclass
class StarComparison:
    """Aligned JP vs US comparison for one canonical `(course, star_bit)`."""
    course_name: str
    star_bit: int
    label: str
    us: StarSegment
    jp: StarSegment
    delta_total: int
    delta_gameplay: int       # jp.controllable - us.controllable  (= jp_total - fair_par_jp)
    delta_cutscene: int       # jp.uncontrollable - us.uncontrollable
    fair_par_jp: int          # us.controllable + jp.uncontrollable
    delta_approach_ctrl: int
    delta_exit_ctrl: int
    delta_approach_unc: int
    delta_exit_unc: int
    is_hidden_fat: bool       # delta_total <= 0 and delta_gameplay > 0
    milestone_notes: List[str]
    trick_notes: List[str]
    unc_notes: List[str]


# ---------------------------------------------------------------------------
# Classification & Labeling Helpers
# ---------------------------------------------------------------------------
def format_star_label(course_name: str, star_bit: int) -> str:
    if course_name == "CASTLE":
        return f"CASTLE:{CASTLE_STAR_NAMES.get(star_bit, f'S{star_bit + 1}')}"
    if star_bit == 6:
        return f"{course_name}:100c"
    return f"{course_name}:S{star_bit + 1}"


def classify_frame(sample: FrameSample) -> Tuple[bool, str]:
    """Return `(is_controllable, category)` for a single frame sample.

    Categories:
      - `controllable`: Mario is under live player movement control.
      - `save_menu`: Course complete Save & Continue menu (`gMenuMode == 2`).
      - `act_select`: Course act selector screen.
      - `transition`: Level change / fade / pause (`play_mode != 0`, `transition != 0`, `action == 0`).
      - `star_dance`: Star grab fall / dance / jumbo star cutscene.
      - `dialog`: Dialog actions (`DIALOG_ACTS`) or active blocking dialog box.
      - `cutscene`: Any other `ACT_GROUP_CUTSCENE` action (doors, warps, death exits, spawns).
      - `time_stop`: `TIME_STOP_MARIO_AND_DOORS` freeze (e.g. star spawn camera cutscene).
    """
    if sample.menu_mode == jc.MENU_MODE_COURSE_COMPLETE:
        return False, "save_menu"
    if sample.act_select:
        return False, "act_select"
    if sample.play_mode != 0 or sample.transition != 0 or sample.action == 0:
        return False, "transition"

    act = sample.action
    in_cutscene_group = (act & jc.ACT_GROUP_MASK) == jc.ACT_GROUP_CUTSCENE

    if act in STAR_DANCE_ACTS:
        return False, "star_dance"
    if act in jc.DIALOG_ACTS:
        return False, "dialog"
    if sample.dialog >= 0:
        # Mirror jp_core.FastState.dialog_released():
        # dialog_state == 3 with play_mode==0, transition==0, non-cutscene action is non-blocking.
        dialog_released = (sample.dialog_state == 3) and (not in_cutscene_group)
        if not dialog_released:
            return False, "dialog"
    if in_cutscene_group:
        return False, "cutscene"
    if sample.time_stop & jc.TIME_STOP_MARIO_AND_DOORS:
        return False, "time_stop"
    return True, "controllable"


# ---------------------------------------------------------------------------
# Segment Analysis (Pure / Testable on Synthetic Frame Streams)
# ---------------------------------------------------------------------------
def build_star_segment(
    frames: Sequence[FrameSample],
    course_name: str,
    star_bit: int,
    star_order: int,
    visit_index: int,
    is_hub_star: bool,
    paired_in_visit: Tuple[str, ...],
    grab_frame: int,
) -> StarSegment:
    """Compute controllable/uncontrollable split, milestones, and kinematics for one star."""
    if not frames:
        raise ValueError(f"Empty frame slice for {course_name}:{star_bit}")

    start_frame = frames[0].frame
    end_frame = frames[-1].frame
    total_frames = len(frames)

    ctrl_count = 0
    unc_count = 0
    unc_breakdown: Counter[str] = Counter()
    dialogs_seen: Counter[int] = Counter()

    intro_unc = 0
    saw_ctrl = False
    approach_ctrl = 0
    approach_unc = 0
    exit_ctrl = 0
    exit_unc = 0

    red_coin_milestones: Dict[int, Tuple[int, int]] = {}
    coin_milestones: Dict[int, Tuple[int, int]] = {}
    event_milestones: List[Tuple[str, int, int, str]] = []

    peak_abs_fv = 0.0
    peak_pos_fv = 0.0
    min_neg_fv = 0.0
    peak_vy = -1e9

    action_frames: Dict[str, int] = {k: 0 for k in TRICK_KEYS}
    action_episodes: Dict[str, int] = {k: 0 for k in TRICK_KEYS}
    in_trick: Dict[str, bool] = {k: False for k in TRICK_KEYS}

    prev_rc = frames[0].red_coins
    prev_coins = frames[0].coins
    prev_zone = (frames[0].level, frames[0].area)
    prev_act = -1
    in_door = False
    in_cannon = False

    for sample in frames:
        rel_f = sample.frame - start_frame
        is_ctrl, reason = classify_frame(sample)

        if is_ctrl:
            ctrl_count += 1
            if not saw_ctrl:
                saw_ctrl = True
            if sample.frame <= grab_frame:
                approach_ctrl += 1
            else:
                exit_ctrl += 1
        else:
            unc_count += 1
            unc_breakdown[reason] += 1
            if not saw_ctrl and sample.frame <= grab_frame:
                intro_unc += 1
            elif sample.frame <= grab_frame:
                approach_unc += 1
            else:
                exit_unc += 1

        if sample.dialog >= 0:
            dialogs_seen[sample.dialog] += 1

        # Kinematic peaks (over entire playable + airborne movement)
        if abs(sample.fvel) > peak_abs_fv:
            peak_abs_fv = abs(sample.fvel)
        if sample.fvel > peak_pos_fv:
            peak_pos_fv = sample.fvel
        if sample.fvel < min_neg_fv:
            min_neg_fv = sample.fvel
        if sample.vy > peak_vy:
            peak_vy = sample.vy

        # Trick action histogram (frames + distinct entry episodes)
        act = sample.action
        for k, act_set in TRICK_ACTION_GROUPS.items():
            active = act in act_set
            if active:
                action_frames[k] += 1
                if not in_trick[k]:
                    action_episodes[k] += 1
            in_trick[k] = active

        # Red coin milestones
        if sample.red_coins > prev_rc:
            for rc in range(prev_rc + 1, sample.red_coins + 1):
                if rc not in red_coin_milestones:
                    red_coin_milestones[rc] = (rel_f, ctrl_count)
        prev_rc = sample.red_coins

        # Coin checkpoints (20, 40, 60, 80, 100)
        if sample.coins > prev_coins:
            for ck in COIN_CHECKPOINTS:
                if prev_coins < ck <= sample.coins and ck not in coin_milestones:
                    coin_milestones[ck] = (rel_f, ctrl_count)
        prev_coins = sample.coins

        # Cannon / door / area-change milestones (only before star grab)
        if sample.frame <= grab_frame:
            zone = (sample.level, sample.area)
            if zone != prev_zone:
                event_milestones.append(
                    ("area_change", rel_f, ctrl_count, f"L{prev_zone[0]}A{prev_zone[1]}->L{zone[0]}A{zone[1]}")
                )
                prev_zone = zone

            now_cannon = act in CANNON_ACTS
            if now_cannon and not in_cannon:
                event_milestones.append(("cannon", rel_f, ctrl_count, f"act={act:#x}"))
            in_cannon = now_cannon

            now_door = act in DOOR_WARP_ACTS
            if now_door and not in_door:
                event_milestones.append(("door", rel_f, ctrl_count, f"act={act:#x}"))
            in_door = now_door

        prev_act = act

    if peak_vy < -1e8:
        peak_vy = 0.0

    return StarSegment(
        course_name=course_name,
        star_bit=star_bit,
        star_order=star_order,
        visit_index=visit_index,
        is_hub_star=is_hub_star,
        paired_in_visit=paired_in_visit,
        start_frame=start_frame,
        grab_frame=grab_frame,
        end_frame=end_frame,
        total_frames=total_frames,
        controllable_frames=ctrl_count,
        uncontrollable_frames=unc_count,
        unc_breakdown=dict(unc_breakdown),
        intro_unc_frames=intro_unc,
        approach_ctrl_frames=approach_ctrl,
        approach_unc_frames=approach_unc,
        exit_ctrl_frames=exit_ctrl,
        exit_unc_frames=exit_unc,
        red_coin_milestones=red_coin_milestones,
        coin_milestones=coin_milestones,
        event_milestones=event_milestones,
        peak_abs_fv=round(peak_abs_fv, 2),
        peak_pos_fv=round(peak_pos_fv, 2),
        min_neg_fv=round(min_neg_fv, 2),
        peak_vy=round(peak_vy, 2),
        action_frames=action_frames,
        action_episodes=action_episodes,
        dialogs_seen=dict(dialogs_seen),
    )


def _find_control_resume_index(frames: Sequence[FrameSample], grab_idx: int, limit_idx: int) -> int:
    """Return the first controllable index strictly after `grab_idx` (capped at `limit_idx`)."""
    for i in range(grab_idx + 1, limit_idx):
        if classify_frame(frames[i])[0]:
            return i
    return limit_idx


def segment_frame_stream(samples: Iterable[FrameSample], rom: str, path: str) -> RunAudit:
    """Consume a chronological stream of `FrameSample`s and partition all 120 stars cleanly."""
    stars: Dict[Tuple[str, int], StarSegment] = {}
    star_order: List[Tuple[str, int]] = []
    non_star_visits: List[Dict[str, object]] = []

    hub_overhead_frames = 0
    hub_overhead_ctrl = 0
    hub_overhead_unc = 0
    boot_ctrl_frame: Optional[int] = None
    total_frames = 0
    visit_counter = 0
    star_counter = 0

    buf: List[FrameSample] = []
    cur_course: Optional[int] = None

    def add_hub_overhead(slice_frames: Sequence[FrameSample]) -> None:
        nonlocal hub_overhead_frames, hub_overhead_ctrl, hub_overhead_unc
        hub_overhead_frames += len(slice_frames)
        for s in slice_frames:
            if classify_frame(s)[0]:
                hub_overhead_ctrl += 1
            else:
                hub_overhead_unc += 1

    def flush_chunk(chunk: List[FrameSample], chunk_course: int) -> None:
        nonlocal visit_counter, star_counter
        if not chunk:
            return

        # Collect all (index_in_chunk, course_name, star_bit) star grabs in this chunk
        grabs: List[Tuple[int, str, int]] = []
        for idx, s in enumerate(chunk):
            for cname, bit in s.new_stars:
                grabs.append((idx, cname, bit))

        if chunk_course == 0:
            # Hub stretch (Castle Grounds / Inside Castle / Courtyard)
            if not grabs:
                add_hub_overhead(chunk)
                return

            # Assign each Castle secret star (Toad / MIPS) from first controllable frame
            # of the stretch (or after prior castle star) until control resumes post-dance.
            cursor = 0
            # Skip leading uncontrollable frames (boot / post-course save menu) into hub_overhead
            first_ctrl = None
            for i in range(grabs[0][0] + 1):
                if classify_frame(chunk[i])[0]:
                    first_ctrl = i
                    break
            if first_ctrl is not None and first_ctrl > 0:
                add_hub_overhead(chunk[:first_ctrl])
                cursor = first_ctrl

            paired_labels = tuple(format_star_label(c, b) for _, c, b in grabs)
            for g_pos, (g_idx, cname, bit) in enumerate(grabs):
                limit_idx = grabs[g_pos + 1][0] if g_pos + 1 < len(grabs) else len(chunk)
                resume_idx = _find_control_resume_index(chunk, g_idx, limit_idx)
                seg_slice = chunk[cursor:resume_idx]
                if not seg_slice:
                    seg_slice = chunk[g_idx : g_idx + 1]
                star_counter += 1
                visit_counter += 1
                seg = build_star_segment(
                    frames=seg_slice,
                    course_name=cname,
                    star_bit=bit,
                    star_order=star_counter,
                    visit_index=visit_counter,
                    is_hub_star=True,
                    paired_in_visit=paired_labels,
                    grab_frame=chunk[g_idx].frame,
                )
                stars[seg.key] = seg
                star_order.append(seg.key)
                cursor = resume_idx

            if cursor < len(chunk):
                add_hub_overhead(chunk[cursor:])
            return

        # Non-hub course visit
        visit_counter += 1
        if not grabs:
            ctrl = sum(1 for s in chunk if classify_frame(s)[0])
            non_star_visits.append({
                "visit_index": visit_counter,
                "course": COURSES[chunk_course] if 0 <= chunk_course < len(COURSES) else str(chunk_course),
                "start_frame": chunk[0].frame,
                "end_frame": chunk[-1].frame,
                "total_frames": len(chunk),
                "controllable_frames": ctrl,
                "uncontrollable_frames": len(chunk) - ctrl,
            })
            return

        paired_labels = tuple(format_star_label(c, b) for _, c, b in grabs)
        cursor = 0
        for g_pos, (g_idx, cname, bit) in enumerate(grabs):
            if g_pos + 1 < len(grabs):
                next_g_idx = grabs[g_pos + 1][0]
                end_excl = _find_control_resume_index(chunk, g_idx, next_g_idx)
            else:
                end_excl = len(chunk)
            seg_slice = chunk[cursor:end_excl]
            if not seg_slice:
                seg_slice = chunk[g_idx : g_idx + 1]
            star_counter += 1
            seg = build_star_segment(
                frames=seg_slice,
                course_name=cname,
                star_bit=bit,
                star_order=star_counter,
                visit_index=visit_counter,
                is_hub_star=False,
                paired_in_visit=paired_labels,
                grab_frame=chunk[g_idx].frame,
            )
            stars[seg.key] = seg
            star_order.append(seg.key)
            cursor = end_excl

    for sample in samples:
        total_frames += 1
        if boot_ctrl_frame is None and classify_frame(sample)[0]:
            boot_ctrl_frame = sample.frame

        if cur_course is None:
            cur_course = sample.course
            buf = [sample]
        elif sample.course != cur_course:
            flush_chunk(buf, cur_course)
            cur_course = sample.course
            buf = [sample]
        else:
            buf.append(sample)

    if buf and cur_course is not None:
        flush_chunk(buf, cur_course)

    return RunAudit(
        rom=rom,
        path=path,
        total_frames=total_frames,
        boot_ctrl_frame=boot_ctrl_frame,
        stars=stars,
        star_order=star_order,
        non_star_visits=non_star_visits,
        hub_overhead_frames=hub_overhead_frames,
        hub_overhead_ctrl=hub_overhead_ctrl,
        hub_overhead_unc=hub_overhead_unc,
    )


# ---------------------------------------------------------------------------
# Live WASM Single-Pass Replay
# ---------------------------------------------------------------------------
def replay_movie_to_audit(path: str, rom: Optional[str] = None) -> RunAudit:
    """Replay a power-on `.m64` once using `venturi_cli.Emu` + `jp_core.FastState`."""
    detected_rom, pads, _ = load_power_on_movie(path, rom)
    emu = Emu(detected_rom)
    st = emu.st
    base = emu.b
    addr_course = emu.A["gCurrCourseNum"]

    prev_stars = st.stars
    prev_masks = emu.course_masks()

    def _stream() -> Iterable[FrameSample]:
        nonlocal prev_stars, prev_masks
        for pad in pads:
            emu.step(pad)
            stars_now = st.stars
            new_stars: Tuple[Tuple[str, int], ...] = ()
            if stars_now != prev_stars:
                masks = emu.course_masks()
                found: List[Tuple[str, int]] = []
                for cname, val in masks.items():
                    diff = val ^ prev_masks[cname]
                    if diff:
                        for bit in range(7):
                            if diff & (1 << bit):
                                found.append((cname, bit))
                new_stars = tuple(found)
                prev_masks = masks
                prev_stars = stars_now

            yield FrameSample(
                frame=emu.frame,
                course=jc.read_i16(base, addr_course),
                level=st.level,
                area=st.area,
                act_num=st.act,
                action=st.action,
                fvel=st.fvel,
                vy=st.vel[1],
                coins=st.coins,
                red_coins=st.red_coins,
                stars=stars_now,
                dialog=st.dialog,
                dialog_state=st.dialog_state,
                menu_mode=st.menu_mode,
                play_mode=st.play_mode,
                transition=st.transition,
                act_select=st.act_select,
                time_stop=st.time_stop,
                new_stars=new_stars,
            )

    return segment_frame_stream(_stream(), rom=detected_rom, path=path)


# ---------------------------------------------------------------------------
# Alignment & Comparison
# ---------------------------------------------------------------------------
def _milestone_diffs(us: StarSegment, jp: StarSegment) -> List[str]:
    notes: List[str] = []
    # Red coin split deltas (controllable frames between consecutive red coins)
    common_rcs = sorted(set(us.red_coin_milestones) & set(jp.red_coin_milestones))
    if common_rcs:
        prev_u = 0
        prev_j = 0
        worst_rc = []
        for rc in common_rcs:
            uc = us.red_coin_milestones[rc][1]
            jc_ = jp.red_coin_milestones[rc][1]
            du = uc - prev_u
            dj = jc_ - prev_j
            if abs(dj - du) >= 3:
                worst_rc.append((dj - du, f"RC{rc}:{dj - du:+d}f"))
            prev_u, prev_j = uc, jc_
        # Post-RC8 to star grab
        if 8 in common_rcs:
            du_end = us.approach_ctrl_frames - us.red_coin_milestones[8][1]
            dj_end = jp.approach_ctrl_frames - jp.red_coin_milestones[8][1]
            if abs(dj_end - du_end) >= 3:
                worst_rc.append((dj_end - du_end, f"RC8->grab:{dj_end - du_end:+d}f"))
        worst_rc.sort(key=lambda x: -x[0])
        if worst_rc:
            notes.append("RC splits(ctrl): " + ", ".join(lbl for _, lbl in worst_rc[:4]))

    # Coin checkpoints (for 100c stars or high-coin stars)
    common_coins = sorted(set(us.coin_milestones) & set(jp.coin_milestones))
    if common_coins and (us.star_bit == 6 or len(common_coins) >= 2):
        prev_u = 0
        prev_j = 0
        coin_parts = []
        for ck in common_coins:
            uc = us.coin_milestones[ck][1]
            jc_ = jp.coin_milestones[ck][1]
            dd = (jc_ - prev_j) - (uc - prev_u)
            if abs(dd) >= 3:
                coin_parts.append(f"{ck}c:{dd:+d}f")
            prev_u, prev_j = uc, jc_
        if 100 in common_coins:
            dd_g = (jp.approach_ctrl_frames - jp.coin_milestones[100][1]) - (
                us.approach_ctrl_frames - us.coin_milestones[100][1]
            )
            if abs(dd_g) >= 2:
                coin_parts.append(f"100c->grab:{dd_g:+d}f")
        if coin_parts:
            notes.append("Coins(ctrl): " + ", ".join(coin_parts[:5]))

    # Cannon / door / area-change count differences
    for kind in ("cannon", "door", "area_change"):
        u_ev = [e for e in us.event_milestones if e[0] == kind]
        j_ev = [e for e in jp.event_milestones if e[0] == kind]
        if len(u_ev) != len(j_ev):
            notes.append(f"{kind}: US={len(u_ev)} JP={len(j_ev)}")
        elif u_ev and abs(j_ev[0][2] - u_ev[0][2]) >= 4:
            notes.append(f"1st {kind}(ctrl): {j_ev[0][2] - u_ev[0][2]:+d}f")

    return notes


def _trick_diffs(us: StarSegment, jp: StarSegment) -> List[str]:
    notes: List[str] = []
    if abs(jp.peak_abs_fv - us.peak_abs_fv) >= 8.0:
        notes.append(f"peak|fv| US={us.peak_abs_fv:.1f} JP={jp.peak_abs_fv:.1f}")
    if abs(jp.peak_vy - us.peak_vy) >= 8.0:
        notes.append(f"peakVy US={us.peak_vy:.1f} JP={jp.peak_vy:.1f}")
    for k in TRICK_KEYS:
        ue, je = us.action_episodes[k], jp.action_episodes[k]
        uf, jf = us.action_frames[k], jp.action_frames[k]
        if ue != je or abs(jf - uf) >= 8:
            notes.append(f"{k}:{ue}({uf}f)->{je}({jf}f)")
    return notes


def _unc_diffs(us: StarSegment, jp: StarSegment) -> List[str]:
    keys = sorted(set(us.unc_breakdown) | set(jp.unc_breakdown))
    parts = []
    for k in keys:
        d = jp.unc_breakdown.get(k, 0) - us.unc_breakdown.get(k, 0)
        if d != 0:
            parts.append(f"{k}:{d:+d}f")
    return parts


def compare_runs(us_audit: RunAudit, jp_audit: RunAudit) -> List[StarComparison]:
    """Align all common `(course, star_bit)` stars and compute Fair Par + deltas."""
    common_keys = sorted(
        set(us_audit.stars) & set(jp_audit.stars),
        key=lambda k: jp_audit.stars[k].star_order,
    )
    comparisons: List[StarComparison] = []
    for key in common_keys:
        u = us_audit.stars[key]
        j = jp_audit.stars[key]
        delta_total = j.total_frames - u.total_frames
        delta_gameplay = j.controllable_frames - u.controllable_frames
        delta_cutscene = j.uncontrollable_frames - u.uncontrollable_frames
        fair_par_jp = u.controllable_frames + j.uncontrollable_frames
        comparisons.append(
            StarComparison(
                course_name=key[0],
                star_bit=key[1],
                label=format_star_label(key[0], key[1]),
                us=u,
                jp=j,
                delta_total=delta_total,
                delta_gameplay=delta_gameplay,
                delta_cutscene=delta_cutscene,
                fair_par_jp=fair_par_jp,
                delta_approach_ctrl=j.approach_ctrl_frames - u.approach_ctrl_frames,
                delta_exit_ctrl=j.exit_ctrl_frames - u.exit_ctrl_frames,
                delta_approach_unc=j.approach_unc_frames - u.approach_unc_frames,
                delta_exit_unc=j.exit_unc_frames - u.exit_unc_frames,
                is_hidden_fat=(delta_total <= 0 and delta_gameplay > 0),
                milestone_notes=_milestone_diffs(u, j),
                trick_notes=_trick_diffs(u, j),
                unc_notes=_unc_diffs(u, j),
            )
        )
    return comparisons


def course_rollups(comparisons: Sequence[StarComparison]) -> List[Dict[str, object]]:
    """Aggregate per-course totals, gameplay deltas, cutscene deltas, and hidden fat."""
    by_course: Dict[str, List[StarComparison]] = defaultdict(list)
    for c in comparisons:
        by_course[c.course_name].append(c)

    rows: List[Dict[str, object]] = []
    for cname, items in by_course.items():
        d_tot = sum(x.delta_total for x in items)
        d_gp = sum(x.delta_gameplay for x in items)
        d_unc = sum(x.delta_cutscene for x in items)
        pos_gp = sum(max(0, x.delta_gameplay) for x in items)
        hidden_stars = [x for x in items if x.delta_gameplay > 0 and (x.delta_total <= 0 or d_tot < 0)]
        rows.append({
            "course": cname,
            "stars": len(items),
            "us_total": sum(x.us.total_frames for x in items),
            "jp_total": sum(x.jp.total_frames for x in items),
            "delta_total": d_tot,
            "delta_gameplay": d_gp,
            "delta_cutscene": d_unc,
            "positive_gameplay_fat": pos_gp,
            "hidden_fat_stars": [f"{x.label}({x.delta_gameplay:+d}g/{x.delta_total:+d}t)" for x in hidden_stars],
        })
    rows.sort(key=lambda r: (-int(r["positive_gameplay_fat"]), -int(r["delta_gameplay"]), str(r["course"])))
    return rows


# ---------------------------------------------------------------------------
# Markdown Report Generator
# ---------------------------------------------------------------------------
def render_markdown_report(
    us_audit: RunAudit,
    jp_audit: RunAudit,
    comparisons: Sequence[StarComparison],
    top_n: int = 25,
) -> str:
    """Render a crisp, ranked Markdown superset audit report."""
    rollups = course_rollups(comparisons)
    course_delta_map = {str(r["course"]): int(r["delta_total"]) for r in rollups}

    tot_us_stars = sum(c.us.total_frames for c in comparisons)
    tot_jp_stars = sum(c.jp.total_frames for c in comparisons)
    tot_d_total = sum(c.delta_total for c in comparisons)
    tot_d_gp = sum(c.delta_gameplay for c in comparisons)
    tot_d_unc = sum(c.delta_cutscene for c in comparisons)
    tot_pos_gp = sum(max(0, c.delta_gameplay) for c in comparisons)
    tot_neg_gp = sum(min(0, c.delta_gameplay) for c in comparisons)
    hidden_star_fat = [c for c in comparisons if c.is_hidden_fat]
    course_ahead_fat = [
        c for c in comparisons if c.delta_gameplay > 0 and course_delta_map.get(c.course_name, 0) < 0
    ]

    us_non_star = sum(int(v["total_frames"]) for v in us_audit.non_star_visits)
    jp_non_star = sum(int(v["total_frames"]) for v in jp_audit.non_star_visits)
    us_non_star_ctrl = sum(int(v["controllable_frames"]) for v in us_audit.non_star_visits)
    jp_non_star_ctrl = sum(int(v["controllable_frames"]) for v in jp_audit.non_star_visits)

    lines: List[str] = []
    lines.append("# Superset 120-Star Audit — JP-Adjusted Fair Par & Hidden Gameplay Fat")
    lines.append("")
    lines.append(f"- **JP movie:** `{jp_audit.path}` (**{jp_audit.total_frames:,}f**, boot ctrl=`{jp_audit.boot_ctrl_frame}`)")
    lines.append(f"- **US ref:** `{us_audit.path}` (**{us_audit.total_frames:,}f**, boot ctrl=`{us_audit.boot_ctrl_frame}`)")
    lines.append(f"- **Aligned stars:** `{len(comparisons)}/120` (matched by canonical `(course, star_bit)`)")
    lines.append("")
    lines.append("## 1. Executive Frame Accounting (JP vs US)")
    lines.append("")
    lines.append("| Bucket | US Total | JP Total | Δ Total | Δ Gameplay (`ctrl`) | Δ Cutscene/Unc |")
    lines.append("|---|---:|---:|---:|---:|---:|")
    lines.append(
        f"| All 120 Star Segments | {tot_us_stars:,} | {tot_jp_stars:,} | {tot_d_total:+d}f | "
        f"**{tot_d_gp:+d}f** | {tot_d_unc:+d}f |"
    )
    lines.append(
        f"| Non-Star Course Visits (Setup / Transit) | {us_non_star:,} | {jp_non_star:,} | "
        f"{jp_non_star - us_non_star:+d}f | {jp_non_star_ctrl - us_non_star_ctrl:+d}f | "
        f"{(jp_non_star - jp_non_star_ctrl) - (us_non_star - us_non_star_ctrl):+d}f |"
    )
    lines.append(
        f"| Hub Overhead (Boot + Castle + Save Menus) | {us_audit.hub_overhead_frames:,} | "
        f"{jp_audit.hub_overhead_frames:,} | {jp_audit.hub_overhead_frames - us_audit.hub_overhead_frames:+d}f | "
        f"{jp_audit.hub_overhead_ctrl - us_audit.hub_overhead_ctrl:+d}f | "
        f"{jp_audit.hub_overhead_unc - us_audit.hub_overhead_unc:+d}f |"
    )
    lines.append(
        f"| **Full Movie Total** | **{us_audit.total_frames:,}** | **{jp_audit.total_frames:,}** | "
        f"**{jp_audit.total_frames - us_audit.total_frames:+d}f** | "
        f"**{tot_d_gp + (jp_non_star_ctrl - us_non_star_ctrl) + (jp_audit.hub_overhead_ctrl - us_audit.hub_overhead_ctrl):+d}f** | "
        f"**{tot_d_unc + ((jp_non_star - jp_non_star_ctrl) - (us_non_star - us_non_star_ctrl)) + (jp_audit.hub_overhead_unc - us_audit.hub_overhead_unc):+d}f** |"
    )
    lines.append("")
    lines.append("### Key Fair-Par Headline Numbers")
    lines.append(
        f"- **Gross Positive `+Δ_gameplay` Fat across all 120 stars:** **+{tot_pos_gp}f** "
        f"(offset by `{tot_neg_gp}f` where JP gameplay beats US -> net star `Δ_gameplay = {tot_d_gp:+d}f`)."
    )
    lines.append(
        f"- **Hidden Fat inside star-ahead (`Δ_total <= 0`) stars:** **{len(hidden_star_fat)} "
        f"{'star' if len(hidden_star_fat) == 1 else 'stars'}** "
        f"totaling **+{sum(c.delta_gameplay for c in hidden_star_fat)}f** of recoverable gameplay loss."
    )
    lines.append(
        f"- **Hidden Fat inside course-ahead (`course Δ_total < 0`) courses:** **{len(course_ahead_fat)} "
        f"{'star' if len(course_ahead_fat) == 1 else 'stars'}** "
        f"totaling **+{sum(c.delta_gameplay for c in course_ahead_fat)}f** of masked gameplay loss."
    )
    c100_comps = [c for c in comparisons if c.star_bit == 6]
    c100_dance_delta = sum(
        c.jp.unc_breakdown.get("star_dance", 0) - c.us.unc_breakdown.get("star_dance", 0)
        for c in c100_comps
    )
    act_sel_slack = sum(
        max(0, c.jp.unc_breakdown.get("act_select", 0) - c.us.unc_breakdown.get("act_select", 0))
        for c in comparisons
    )
    lines.append(
        f"- **Structural JP Cutscene Diagnostics:** 100-coin `star_dance` (`DIALOG_013`) delta = "
        f"**{c100_dance_delta:+d}f** across {len(c100_comps)} courses "
        f"(inherent JP 2-page ROM cost = `+{11 * len(c100_comps)}f`); "
        f"positive `act_select` menu slack = **+{act_sel_slack}f**."
    )
    lines.append("")

    # Section 2: Top 25 +Δ_gameplay opportunities across ALL 120 stars
    ranked = sorted(
        [c for c in comparisons if c.delta_gameplay > 0],
        key=lambda c: (-c.delta_gameplay, -c.delta_total, c.label),
    )
    lines.append(f"## 2. Top {min(top_n, len(ranked))} `+Δ_gameplay` Opportunities Across All 120 Stars")
    lines.append("")
    lines.append(
        "Ranked by `Δ_gameplay = JP_ctrl - US_ctrl` (= `JP_total - JP_Fair_Par`). "
        "Tags: `HIDDEN-STAR` (`Δ_total <= 0` yet `Δ_gameplay > 0`), "
        "`HIDDEN-COURSE` (course aggregate `< 0` yet star `Δ_gameplay > 0`)."
    )
    lines.append("")
    lines.append(
        "| # | Star | Tag | JP Frame | Δ Total | **Δ Gameplay** | Δ Cutscene | Fair Par | "
        "Appr/Exit `ctrl` | Milestone & Trick Signature Diffs |"
    )
    lines.append("|---:|---|---|---:|---:|---:|---:|---:|---|---|")
    for idx, c in enumerate(ranked[:top_n], 1):
        tags = []
        if c.is_hidden_fat:
            tags.append("HIDDEN-STAR")
        if course_delta_map.get(c.course_name, 0) < 0:
            tags.append("HIDDEN-COURSE")
        tag_str = ", ".join(tags) if tags else "-"
        details = []
        if c.milestone_notes:
            details.append("; ".join(c.milestone_notes[:2]))
        if c.trick_notes:
            details.append("Tricks: " + ", ".join(c.trick_notes[:3]))
        if not details and c.unc_notes:
            details.append("Unc: " + ", ".join(c.unc_notes[:3]))
        detail_str = " | ".join(details) if details else "-"
        lines.append(
            f"| {idx} | **{c.label}** | {tag_str} | {c.jp.start_frame}..{c.jp.end_frame} | "
            f"{c.delta_total:+d}f | **+{c.delta_gameplay}f** | {c.delta_cutscene:+d}f | "
            f"{c.fair_par_jp}f | {c.delta_approach_ctrl:+d}/{c.delta_exit_ctrl:+d} | {detail_str} |"
        )
    lines.append("")

    # Section 3: Hidden Fat Inside Courses Currently Ahead of US
    lines.append("## 3. Hidden Movement Fat Inside Courses Ahead of US (`course Δ_total < 0` or `star Δ_total <= 0`)")
    lines.append("")
    hidden_union = sorted(
        {c.label: c for c in (hidden_star_fat + course_ahead_fat)}.values(),
        key=lambda c: (-c.delta_gameplay, c.delta_total, c.label),
    )
    if not hidden_union:
        lines.append("_None detected._")
    else:
        lines.append(
            "| Star | Course Δ Total | Star Δ Total | **Hidden Δ Gameplay** | Star Δ Cutscene | "
            "Unc Breakdown | Milestone / Trick Clues |"
        )
        lines.append("|---|---:|---:|---:|---:|---|---|")
        for c in hidden_union:
            cd = course_delta_map.get(c.course_name, 0)
            unc_s = ", ".join(c.unc_notes[:4]) if c.unc_notes else "-"
            clue_s = "; ".join((c.milestone_notes[:2] + c.trick_notes[:2])) or "-"
            lines.append(
                f"| **{c.label}** | {cd:+d}f | {c.delta_total:+d}f | **+{c.delta_gameplay}f** | "
                f"{c.delta_cutscene:+d}f | {unc_s} | {clue_s} |"
            )
    lines.append("")

    # Section 4: Course Rollup Table
    lines.append("## 4. Per-Course Fair Par & Hidden Fat Rollup")
    lines.append("")
    lines.append("| Course | Stars | US Total | JP Total | Δ Total | Δ Gameplay | Δ Cutscene | Gross `+Δ_gp` Fat | Hidden-Fat Stars |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---|")
    for r in rollups:
        hf = ", ".join(r["hidden_fat_stars"]) if r["hidden_fat_stars"] else "-"
        lines.append(
            f"| {r['course']} | {r['stars']} | {r['us_total']} | {r['jp_total']} | "
            f"{r['delta_total']:+d}f | {r['delta_gameplay']:+d}f | {r['delta_cutscene']:+d}f | "
            f"+{r['positive_gameplay_fat']}f | {hf} |"
        )
    lines.append("")

    # Section 5: Non-Star Course Visits (Setup / Transit)
    lines.append("## 5. Non-Star Course Visits (Setup / Transit)")
    lines.append("")
    lines.append("| Side | Course | Frames | Total | Controllable | Uncontrollable |")
    lines.append("|---|---|---|---:|---:|---:|")
    for side, audit in (("US", us_audit), ("JP", jp_audit)):
        for v in audit.non_star_visits:
            lines.append(
                f"| {side} | {v['course']} | {v['start_frame']}..{v['end_frame']} | "
                f"{v['total_frames']}f | {v['controllable_frames']}f | {v['uncontrollable_frames']}f |"
            )
    lines.append("")

    # Section 6: Complete 120-Star Reference Table
    lines.append("## 6. All 120 Stars — Complete Alignment Table (JP Collection Order)")
    lines.append("")
    lines.append(
        "| # | Star | US Tot | JP Tot | Δ Tot | US Ctrl | JP Ctrl | Δ GP | US Unc | JP Unc | Δ Unc | "
        "Peak|fv| U/J | Key Unc Diffs |"
    )
    lines.append("|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|")
    for c in comparisons:
        unc_s = ", ".join(c.unc_notes[:3]) if c.unc_notes else "-"
        lines.append(
            f"| {c.jp.star_order} | {c.label} | {c.us.total_frames} | {c.jp.total_frames} | "
            f"{c.delta_total:+d} | {c.us.controllable_frames} | {c.jp.controllable_frames} | "
            f"{c.delta_gameplay:+d} | {c.us.uncontrollable_frames} | {c.jp.uncontrollable_frames} | "
            f"{c.delta_cutscene:+d} | {c.us.peak_abs_fv:.0f}/{c.jp.peak_abs_fv:.0f} | {unc_s} |"
        )
    lines.append("")
    return "\n".join(lines)


def serialize_audit_json(
    us_audit: RunAudit,
    jp_audit: RunAudit,
    comparisons: Sequence[StarComparison],
) -> Dict[str, object]:
    """Build a compact JSON-serializable summary for downstream tools."""
    return {
        "jp_path": jp_audit.path,
        "us_path": us_audit.path,
        "jp_total_frames": jp_audit.total_frames,
        "us_total_frames": us_audit.total_frames,
        "jp_boot_ctrl_frame": jp_audit.boot_ctrl_frame,
        "us_boot_ctrl_frame": us_audit.boot_ctrl_frame,
        "aligned_stars": len(comparisons),
        "gross_positive_gameplay_fat": sum(max(0, c.delta_gameplay) for c in comparisons),
        "net_star_delta_total": sum(c.delta_total for c in comparisons),
        "net_star_delta_gameplay": sum(c.delta_gameplay for c in comparisons),
        "net_star_delta_cutscene": sum(c.delta_cutscene for c in comparisons),
        "course_rollups": course_rollups(comparisons),
        "stars": [
            {
                "label": c.label,
                "course": c.course_name,
                "star_bit": c.star_bit,
                "jp_start": c.jp.start_frame,
                "jp_grab": c.jp.grab_frame,
                "jp_end": c.jp.end_frame,
                "us_start": c.us.start_frame,
                "us_grab": c.us.grab_frame,
                "us_end": c.us.end_frame,
                "delta_total": c.delta_total,
                "delta_gameplay": c.delta_gameplay,
                "delta_cutscene": c.delta_cutscene,
                "fair_par_jp": c.fair_par_jp,
                "is_hidden_fat": c.is_hidden_fat,
                "milestone_notes": c.milestone_notes,
                "trick_notes": c.trick_notes,
                "unc_notes": c.unc_notes,
            }
            for c in comparisons
        ],
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="120-star JP vs US Fair-Par Superset Audit")
    parser.add_argument("--jp", default=DEFAULT_JP_M64, help="JP power-on .m64 path")
    parser.add_argument("--us", default=DEFAULT_US_M64, help="US reference .m64 path")
    parser.add_argument("--out", default=DEFAULT_OUT_MD, help="Output Markdown report path")
    parser.add_argument("--json-out", default=None, help="Optional JSON report path")
    parser.add_argument("--top", type=int, default=25, help="Number of top +Δ_gameplay stars to list")
    args = parser.parse_args(argv)

    us_audit = replay_movie_to_audit(args.us, rom="us")
    jp_audit = replay_movie_to_audit(args.jp, rom="jp")
    comparisons = compare_runs(us_audit, jp_audit)
    report = render_markdown_report(us_audit, jp_audit, comparisons, top_n=args.top)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(report, encoding="utf-8")

    if args.json_out:
        json_path = Path(args.json_out)
        json_path.parent.mkdir(parents=True, exist_ok=True)
        json_path.write_text(
            json.dumps(serialize_audit_json(us_audit, jp_audit, comparisons), indent=2),
            encoding="utf-8",
        )

    gross_fat = sum(max(0, c.delta_gameplay) for c in comparisons)
    net_gp = sum(c.delta_gameplay for c in comparisons)
    net_unc = sum(c.delta_cutscene for c in comparisons)
    hidden = [c for c in comparisons if c.is_hidden_fat]
    print(
        f"Superset audit complete: {len(comparisons)} stars aligned | "
        f"JP {jp_audit.total_frames}f vs US {us_audit.total_frames}f ({jp_audit.total_frames - us_audit.total_frames:+d}f) | "
        f"Star Δ_gp={net_gp:+d}f (gross +fat={gross_fat}f), Δ_unc={net_unc:+d}f | "
        f"Hidden-star fat: {len(hidden)} stars (+{sum(c.delta_gameplay for c in hidden)}f) | "
        f"Report: {out_path}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
