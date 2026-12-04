#!/usr/bin/env python3
"""Closed-loop Peach's Castle navigator + exact Act Select + TTC clock-speed entry.

Uses proportional steering + automatic jump/door-push along obstacle-free waypoints
extracted directly from 7310M (plus Exit Course instant teleport to 6.1 Lobby) so
entering ANY course painting (JRB, HMC, SSL, THI, SL, WDW, RR, TTC, BitS) takes
< 1 second instead of 60-90s of blind hub exploration!
"""
import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sm64_binds import SM64GameGenerator, GamePad
import jp_core as C

WAYPOINTS_CACHE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "castle_waypoints.json")

# Representative US 7310M visits whose hub approach walks cleanly into each course
ROUTE_SAMPLES = {
    "lobby_to_jrb":       (61, "from_lobby"),    # 6.1 -> JRB (12)
    "basement_to_hmc":    (41, "from_basement"), # 6.3 -> HMC (7)
    "basement_to_ssl":    (54, "from_basement"), # 6.3 -> SSL (8)
    "upstairs_to_thi_h":  (75, "from_upstairs"), # 6.2 -> THI Huge (13.1)
    "upstairs_to_thi_t":  (76, "from_upstairs"), # 6.2 -> THI Tiny (13.2)
    "upstairs_to_sl":     (81, "from_upstairs"), # 6.2 -> SL (10)
    "upstairs_to_wdw":    (87, "from_upstairs"), # 6.2 -> WDW (11)
    "upstairs_to_rr":     (94, "from_upstairs"), # 6.2 -> RR (15)
    "upstairs_to_ttc":    (100, "from_upstairs"),# 6.2 -> TTC (14)
    "upstairs_to_bits":   (107, "from_upstairs"),# 6.2 -> BitS (21)
}


def build_waypoints_cache():
    """Extract obstacle-free castle approach waypoints from US 7310M (runs once in ~3s)."""
    if os.path.exists(WAYPOINTS_CACHE):
        return json.load(open(WAYPOINTS_CACHE))
    us_gen = SM64GameGenerator.from_file(C.US_ROM)
    _, us_pads = C.load_m64(C.US_M64)
    visits = json.load(open(C.ROUTE_JSON))["visits"]

    # Collect frame windows we need to record
    windows = {}
    for name, (vi, _) in ROUTE_SAMPLES.items():
        v_prev = visits[vi - 1]
        v_cur = visits[vi]
        windows[name] = (v_prev["exit_frame"], v_cur["entry_frame"], v_cur["level"])
    # Also record 6.3 -> 6.1 (V060) and 6.1 -> 6.2 (V068) and 6.1 -> 6.3 (via Lobby->Basement door)
    windows["basement_to_lobby"] = (visits[59]["exit_frame"], visits[60]["exit_frame"], 6)
    windows["lobby_to_upstairs"] = (visits[67]["exit_frame"], visits[68]["entry_frame"], 6)

    max_f = max(w[1] for w in windows.values())
    g = us_gen.create_game()
    su = C.FastState(g, C.US)
    pts = {k: [] for k in windows}
    for f in range(max_f + 1):
        g.step_game(us_pads[f])
        for k, (f0, f1, _) in windows.items():
            if f0 <= f <= f1 and su.level == 6 and (f - f0) % 12 == 0:
                p = [round(su.pos[0], 1), round(su.pos[1], 1), round(su.pos[2], 1), su.area]
                if not pts[k] or math.hypot(p[0] - pts[k][-1][0], p[2] - pts[k][-1][2]) > 90.0:
                    pts[k].append(p)
    json.dump(pts, open(WAYPOINTS_CACHE, "w"), indent=2)
    return pts


def steer_stick(sj, tx, tz):
    """Compute exact SM64 (sx, sy) stick vector from Mario's pos toward world (tx, tz)."""
    dx = tx - sj.pos[0]
    dz = tz - sj.pos[2]
    ang = math.atan2(dx, dz)  # SM64 yaw: 0=+Z, +pi/2=+X
    cam = sj.lakitu_yaw * math.pi / 32768.0
    rel = ang - cam
    # SM64 camera: stick up (sy=+127) moves toward cam + pi; stick right (sx=+127) moves toward cam + pi/2
    sx = int(max(-127, min(127, round(127.0 * math.sin(rel)))))
    sy = int(max(-127, min(127, round(-127.0 * math.cos(rel)))))
    return sx, sy


def steer_to_point(g, sj, pads_out, tx, ty, tz, tol=160.0, max_frames=360, jump_if_high=True, stop_level=None, stop_area=None):
    """Closed-loop walk/jump from Mario's current pos toward (tx, ty, tz)."""
    stuck_ctr = 0
    last_pos = sj.pos
    for step in range(max_frames):
        if sj.act_select or (stop_level is not None and stop_level != 6 and sj.level == 16):
            return True
        if stop_level is not None and sj.level == stop_level and (stop_area is None or sj.area == stop_area):
            return True
        dx = tx - sj.pos[0]
        dy = ty - sj.pos[1]
        dz = tz - sj.pos[2]
        d_xz = math.hypot(dx, dz)
        if d_xz < tol and abs(dy) < 280.0:
            return True
        if sj.busy() or sj.in_save_menu() or sj.in_blocking_dialog():
            p = C.save_menu_mash_pad(sj, pads_out[-1].button if pads_out else 0) if (sj.in_save_menu() or sj.in_blocking_dialog()) else C.NEUTRAL_PAD
            g.step_game(p); pads_out.append(p)
            continue
        sx, sy = steer_stick(sj, tx, tz)
        btn = 0
        if jump_if_high and (dy > 90.0 or stuck_ctr >= 18) and (step % 22 in (0, 1)):
            btn = C.A_BTN
        p = GamePad(btn, sx, sy)
        g.step_game(p); pads_out.append(p)
        if step % 10 == 9:
            if math.hypot(sj.pos[0] - last_pos[0], sj.pos[2] - last_pos[2]) < 25.0:
                stuck_ctr += 10
            else:
                stuck_ctr = 0
            last_pos = sj.pos
    return False


LEVEL_TO_COURSE_IDX = {
    9: 0, 24: 1, 12: 2, 5: 3, 4: 4, 7: 5, 22: 6, 8: 7,
    23: 8, 10: 9, 11: 10, 36: 11, 13: 12, 14: 13, 15: 14,
}


def finish_act_select_in_place(g, sj, pads_out, target_level, target_act, goal_area=1, jp_gen=None):
    """Once Mario enters target_level (or act_select opens), wait 48f fade-in, select exact
    target_act (using snapshot probing when jp_gen is given, so it is 100% immune to cursor-start
    quirks), and stop on the EXACT first frame inside target_level.goal_area after Act Select closes!"""
    for _ in range(70):
        if sj.act_select:
            break
        if sj.level == target_level and sj.area == goal_area and not sj.busy():
            break
        g.step_game(C.NEUTRAL_PAD); pads_out.append(C.NEUTRAL_PAD)
    if sj.act_select:
        # 48 neutral frames clears JP Act Select fade-in completely before cursor taps!
        for _ in range(48):
            g.step_game(C.NEUTRAL_PAD); pads_out.append(C.NEUTRAL_PAD)

        def _try_delta(delta):
            added = []
            sx_tap = 127 if delta > 0 else -127
            for _ in range(abs(delta)):
                for _ in range(6):
                    p = GamePad(0, sx_tap, 0); g.step_game(p); added.append(p)
                for _ in range(18):
                    g.step_game(C.NEUTRAL_PAD); added.append(C.NEUTRAL_PAD)
            for i in range(40):
                if not sj.act_select:
                    break
                p = GamePad(C.A_BTN, 0, 0) if (i % 2 == 0) else C.NEUTRAL_PAD
                g.step_game(p); added.append(p)
            for _ in range(180):
                if sj.level == target_level and sj.area == goal_area and not sj.act_select and (sj.action == 0x1924 or not sj.busy()):
                    break
                g.step_game(C.NEUTRAL_PAD); added.append(C.NEUTRAL_PAD)
            return added

        if jp_gen is not None:
            snap = C.dump_mutable(jp_gen, g)
            best_added = None
            for delta in [0, 1, -1, 2, -2, 3, -3, 4, -4, 5, -5]:
                C.restore_mutable(jp_gen, g, snap); sj.refresh_base()
                added = _try_delta(delta)
                if sj.level == target_level and sj.act == target_act:
                    pads_out.extend(added)
                    return sj.level == target_level and sj.area == goal_area
                if best_added is None and sj.level == target_level:
                    best_added = (delta, added)
            # If target_act is locked (sVisibleStars < target_act), fall back to delta=0
            C.restore_mutable(jp_gen, g, snap); sj.refresh_base()
            added = _try_delta(0)
            pads_out.extend(added)
            return sj.level == target_level and sj.area == goal_area
        else:
            cidx = LEVEL_TO_COURSE_IDX.get(target_level)
            if cidx is not None:
                bits = sj.course_stars[cidx]
                first_unowned = next((k + 1 for k in range(6) if not (bits & (1 << k))), 1)
                start_act = max(1, first_unowned - 1) if first_unowned > 1 else 1
            else:
                start_act = 1
            pads_out.extend(_try_delta(target_act - start_act))
            return sj.level == target_level and sj.area == goal_area
    for _ in range(150):
        if sj.level == target_level and sj.area == goal_area and not sj.act_select:
            break
        g.step_game(C.NEUTRAL_PAD); pads_out.append(C.NEUTRAL_PAD)
    return sj.level == target_level and sj.area == goal_area


def exit_course_to_lobby(g, sj, pads_out):
    """Pause -> Down x1 -> A (Exit Course) -> cleanly lands in 6.1 Castle Lobby ACT_IDLE."""
    for _ in range(200):
        if sj.level == 6 and sj.action == C.ACT_IDLE:
            return True
        if sj.level != 6 and not sj.busy() and not sj.in_save_menu() and not sj.in_blocking_dialog() and sj.action == C.ACT_IDLE:
            break
        p = C.save_menu_mash_pad(sj, pads_out[-1].button if pads_out else 0) if (sj.in_save_menu() or sj.in_blocking_dialog() or sj.busy()) else C.NEUTRAL_PAD
        g.step_game(p); pads_out.append(p)
    if sj.level != 6:
        seq = (
            [GamePad(C.START_BTN, 0, 0)] * 2 + [C.NEUTRAL_PAD] * 14
            + [GamePad(0, 0, -80)] * 3 + [C.NEUTRAL_PAD] * 10
            + [GamePad(C.A_BTN, 0, 0)] * 2 + [C.NEUTRAL_PAD] * 8
        )
        for p in seq:
            g.step_game(p); pads_out.append(p)
        for _ in range(180):
            if sj.level == 6 and sj.action == C.ACT_IDLE:
                return True
            g.step_game(C.NEUTRAL_PAD); pads_out.append(C.NEUTRAL_PAD)
    return sj.level == 6


def enter_ttc_at_speed(jp_gen, hdr, pre_ttc_pads, target_act, desired_speed=3, max_wait=2000):
    """Given pads standing right in front of TTC clock in 6.2, sweep 0..max_wait neutral frames
    before jumping straight into the clock face (-188, 2611, 7282) until sj.ttc_speed == desired_speed!
    Actual SM64 gTTCSpeedSetting enum (#126/#140):
      0 = SLOW (3:00), 1 = FAST (9:00), 2 = RANDOM (6:00), 3 = STOPPED (12:00).
    Note: 1 full clock revolution is ~1,800f (~450f per quadrant), so max_wait=2000 guarantees all 4 speeds!"""
    g = jp_gen.create_game()
    sj = C.FastState(g, C.JP)
    for p in pre_ttc_pads:
        g.step_game(p)
    snap = C.dump_mutable(jp_gen, g)
    for w in range(0, max_wait, 45):
        C.restore_mutable(jp_gen, g, snap)
        sj.refresh_base()
        out = list(pre_ttc_pads)
        for _ in range(w):
            g.step_game(C.NEUTRAL_PAD); out.append(C.NEUTRAL_PAD)
        # Jump straight into TTC clock face (-188, 2611, 7282)
        steer_to_point(g, sj, out, -188.0, 2750.0, 7282.0, tol=80.0, max_frames=160, jump_if_high=True, stop_level=14)
        if sj.level == 14:
            if finish_act_select_in_place(g, sj, out, 14, target_act, goal_area=1):
                if sj.ttc_speed == desired_speed:
                    return out, sj.act, sj.ttc_speed
    return None, None, None
