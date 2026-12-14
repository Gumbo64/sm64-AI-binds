#!/usr/bin/env python3
"""Solve ABC Trials 0xA Trial 24B (Ascent23 South Y=9577 -> Ascent24 Y=10177)
from neon_continuous_t24a_0xa.m64 with 0 A-presses, ZERO RAM edits, and full HP (640+).

Exact SM64 engine mechanics (verified live in sm64_headless_abc_trials.wasm):
  1. 1-Frame Euclidean Moneybag Cloning (moneybag.inc.c:151-164):
     When returning Moneybag enters d3(mb, home) < 100 on the same frame Mario enters
     d3(Mario, home) < 800, it spawns a new bhvMoneybagHidden while switching to MOVE_AROUND.
  2. Home Random-Walk to East Wall (obj_behaviors.c:568-571):
     obj_return_and_displace_home() random-walks (oHomeX, oHomeZ) by +-200 every ~50f while
     active, allowing Moneybag homes to reach X >= -3,720 (or even wall-pinned past -3,544).
  3. animFrame == 5 Double-Jump (moneybag.inc.c:56-62):
     moneybag_jump() reads animFrame BEFORE cur_obj_init_animation(1) resets it to 0.
     Waking a returning (act==3, js==4) Moneybag when af==4 fires oVelY=40.0 on frame 0
     AND again 5 frames later in midair, launching the Moneybag to Y = 9,979..10,001.
  4. 3-Bounce Rollout Staircase (ACT_FORWARD_ROLLOUT, 0 A-presses, 0 damage):
     Dive -> Dive-Slide -> Rollout (peak 9,705) heading East (+X):
       Bounce #1 (Helper A, Y <= 9,703) -> peak <= 9,891
       Bounce #2 (Helper B, Y in [9,780, 9,889]) -> peak <= 10,077
       Bounce #3 (East-wall Double-Jumper TOP, Y >= 9,962, X >= -3,780) -> peak 10,150..10,189
     Clears X = -3,544 lowerWall (Y + 30 > 10,177 -> Y >= 10,147.1) and settles grounded
     in ACT_IDLE on Ascent24 (Y = 10,177.0, X > -3,544, safe from corner poison 1-Ups).
"""

from __future__ import annotations

import ctypes
import hashlib
import math
import struct
import sys
import time
from collections import defaultdict
from pathlib import Path

TOOLS_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(TOOLS_DIR))
sys.path.insert(0, str(TOOLS_DIR / "jp_port"))

import abc_t18_backward_shoot as bs
import abc_t18_inspect as ins
import jp_core as jc
from sm64_binds import GamePad, SM64GameGenerator

T24A_M64 = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t24a_0xa.m64")
WASM_PATH = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/sm64_headless_abc_trials.wasm")
OUT_ABC = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/abc_trials/neon_continuous_t24b_0xa.m64")
OUT_SHARED = Path("/workspaces/sm64-combined/sm64-AI-binds/venturi/runs/ds_swarm/shared_notes/neon_continuous_t24b_0xa.m64")

ACT_DIVE = 0x0188088A
ACT_DIVE_SLIDE = 0x00880456
ACT_FORWARD_ROLLOUT = 0x010008A6
ACT_FREEFALL = 0x0100088C
ACT_LEDGE_GRAB = 0x08000345
ACT_LEDGE_GRAB_ALT = 0x0800034B
ACT_LEDGE_CLIMB_SLOW_1 = 0x0000054C
ACT_LEDGE_CLIMB_SLOW_2 = 0x0000054D
ACT_WALKING = 0x04000440
ACT_IDLE = 0x0C400201
AIR_ALLOWED_ACTS = {ACT_FORWARD_ROLLOUT, ACT_FREEFALL, ACT_DIVE}
LEDGE_ACTS = {ACT_LEDGE_GRAB, ACT_LEDGE_GRAB_ALT, ACT_LEDGE_CLIMB_SLOW_1, ACT_LEDGE_CLIMB_SLOW_2}
BTN_B = 0x4000
BTN_A = 0x8000

ROLLOUT_Y = [9633.0, 9655.0, 9673.0, 9687.0, 9697.0, 9703.0, 9705.0, 9703.0, 9697.0, 9687.0, 9673.0, 9655.0, 9633.0, 9607.0]


def get_mbs(g, slots=None):
    actives, hiddens = [], []
    base_pool = jc._base_ptr(g) + jc.US["gObjectPool"]
    if slots is None:
        for s in range(240):
            off = base_pool + s * 0x260
            af_flags = struct.unpack_from("<H", ctypes.string_at(off + 0x74, 2))[0]
            if not (af_flags & 1):
                continue
            bhv = struct.unpack_from("<I", ctypes.string_at(off + 0x20C, 4))[0]
            if bhv == 0x007FAC30:
                raw = ctypes.string_at(off, 0x178)
                pos = struct.unpack_from("<3f", raw, 0xA0)
                vel = struct.unpack_from("<3f", raw, 0xAC)
                fv = struct.unpack_from("<f", raw, 0xB8)[0]
                myaw = struct.unpack_from("<i", raw, 0xC8)[0] & 0xFFFF
                act = struct.unpack_from("<i", raw, 0x14C)[0]
                home = struct.unpack_from("<3f", raw, 0x164)
                js = struct.unpack_from("<i", raw, 0xF4)[0]
                af = struct.unpack_from("<h", raw, 0x40)[0]
                actives.append({
                    "slot": s, "bhv": "0x7fac30", "pos": pos, "vel": vel, "vy": vel[1],
                    "fvel": fv, "myaw": myaw, "act": act, "home": home, "js": js, "af": af,
                })
            elif bhv == 0x007FAC70:
                raw = ctypes.string_at(off, 0x178)
                pos = struct.unpack_from("<3f", raw, 0xA0)
                act = struct.unpack_from("<i", raw, 0x14C)[0]
                home = struct.unpack_from("<3f", raw, 0x164)
                hiddens.append({"slot": s, "bhv": "0x7fac70", "pos": pos, "act": act, "home": home})
        return actives, hiddens

    for s in slots:
        off = base_pool + s * 0x260
        af_flags = struct.unpack_from("<H", ctypes.string_at(off + 0x74, 2))[0]
        if not (af_flags & 1):
            continue
        bhv = struct.unpack_from("<I", ctypes.string_at(off + 0x20C, 4))[0]
        if bhv == 0x007FAC30:
            raw = ctypes.string_at(off, 0x178)
            pos = struct.unpack_from("<3f", raw, 0xA0)
            vel = struct.unpack_from("<3f", raw, 0xAC)
            fv = struct.unpack_from("<f", raw, 0xB8)[0]
            myaw = struct.unpack_from("<i", raw, 0xC8)[0] & 0xFFFF
            act = struct.unpack_from("<i", raw, 0x14C)[0]
            home = struct.unpack_from("<3f", raw, 0x164)
            js = struct.unpack_from("<i", raw, 0xF4)[0]
            af = struct.unpack_from("<h", raw, 0x40)[0]
            actives.append({
                "slot": s, "bhv": "0x7fac30", "pos": pos, "vel": vel, "vy": vel[1],
                "fvel": fv, "myaw": myaw, "act": act, "home": home, "js": js, "af": af,
            })
        elif bhv == 0x007FAC70:
            raw = ctypes.string_at(off, 0x178)
            pos = struct.unpack_from("<3f", raw, 0xA0)
            act = struct.unpack_from("<i", raw, 0x14C)[0]
            home = struct.unpack_from("<3f", raw, 0x164)
            hiddens.append({"slot": s, "bhv": "0x7fac70", "pos": pos, "act": act, "home": home})
    return actives, hiddens


def dist3(a, b):
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def count_total(g):
    a, h = get_mbs(g)
    live = [x for x in a if x["act"] in (0, 2, 3)]
    idle_h = [x for x in h if x["act"] == 0]
    return len(live) + len(idle_h), live, idle_h


def safe_steer(m, tx, tz, live_mbs, max_mag=127, rad=240.0, wt=3.5, ignore_high=True):
    tx = max(-6220.0, min(-3620.0, tx))
    tz = max(-7740.0, min(-5660.0, tz))
    dx, dz = tx - m["pos"][0], tz - m["pos"][2]
    d = math.hypot(dx, dz)
    ux, uz = (dx / d, dz / d) if d > 1e-3 else (0.0, 0.0)
    rx, rz = 0.0, 0.0
    for mb in live_mbs:
        mx, my, mz = mb["pos"]
        if my < 9000.0:
            continue
        if ignore_high and my - m["pos"][1] > 160.0:
            continue
        vx, vz = m["pos"][0] - mx, m["pos"][2] - mz
        dm = math.hypot(vx, vz)
        if dm < rad and dm > 1e-3:
            w = ((rad - dm) / rad) * wt
            rx += (vx / dm) * w
            rz += (vz / dm) * w
    fx, fz = ux + rx, uz + rz
    if math.hypot(fx, fz) < 1e-3:
        return 0, 0
    mag = (
        max_mag
        if (d > 35 or math.hypot(rx, rz) > 0.2)
        else (0 if d < 3 else min(max_mag, max(20, int(d * 3))))
    )
    return (0, 0) if mag == 0 else bs.stick_for_world_dir(m["cam_yaw"], fx, fz, mag)


def write_m64(path: Path, header: bytes, pads: list[tuple[int, int, int]]) -> None:
    assert all((b & BTN_A) == 0 for b, _, _ in pads), "A-press detected!"
    hdr = bytearray(header[:1024])
    struct.pack_into("<I", hdr, 0x18, len(pads))
    struct.pack_into("<I", hdr, 0x0C, len(pads) * 2)
    body = b"".join(struct.pack(">Hbb", b, sx, sy) for b, sx, sy in pads)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(hdr) + body)


def finish_on_ascent24(gen, g, seq):
    """Safely land/climb and settle grounded in ACT_IDLE on Ascent24 (Y=10177, 0xA, hp>=640)."""
    extra = []
    for _ in range(95):
        m = ins.read_mario_ext(g)
        if m["health"] < 640 or (m["act"] & 0x00020000) != 0:
            return None
        if m["pos"][1] < 10150.0 and m["act"] not in LEDGE_ACTS:
            return None
        if (
            m["pos"][1] >= 10176.0
            and m["floor_h"] >= 10176.0
            and -3544.0 < m["pos"][0] < -2200.0
            and -7760.0 <= m["pos"][2] <= -5640.0
            and (m["act"] & 0x00000800) == 0
            and m["act"] not in LEDGE_ACTS
        ):
            if m["pos"][0] >= -3460.0 and m["act"] == ACT_IDLE:
                return seq + extra
            if m["act"] == ACT_DIVE_SLIDE or m["pos"][0] >= -3460.0:
                g.step_game(GamePad(0, 0, 0))
                extra.append((0, 0, 0))
            else:
                tz = max(-7650.0, min(-5750.0, m["pos"][2]))
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, (tz - m["pos"][2]) * 0.01, 127)
                g.step_game(GamePad(0, sx, sy))
                extra.append((0, sx, sy))
            continue
        tz = max(-7650.0, min(-5750.0, m["pos"][2]))
        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], 1.0, (tz - m["pos"][2]) * 0.005, 127)
        g.step_game(GamePad(0, sx, sy))
        extra.append((0, sx, sy))
    m = ins.read_mario_ext(g)
    if (
        m["health"] >= 640
        and m["pos"][1] >= 10176.0
        and m["floor_h"] >= 10176.0
        and -3544.0 < m["pos"][0] < -2200.0
        and -7760.0 <= m["pos"][2] <= -5640.0
        and (m["act"] & 0x00000800) == 0
        and m["act"] not in LEDGE_ACTS
    ):
        return seq + extra
    return None


def check_rollout_triple(gen, g, snap_roll, mb_slots, m_roll_pos, aim_z: float):
    """Exact physics-feasible 3-bounce East-wall filter (44f forward check):
      - Bounce #1 on A at fa in [6..12] (vy < 0!), ya <= ROLLOUT_Y[fa] - 2
      - Bounce #2 on B at fb = fa + dt_a (dt_a in [7..14], vy < 0!), yb in [9774, ya + 186]
      - Bounce #3 on TOP at f_top = fb + dt_b (dt_b in [7..14], vy < 0!), yt in [9962, yb + 186], xt >= -3820!
    """
    jc.restore_mutable(gen, g, snap_roll)
    mb_hist = []
    for _ in range(44):
        mm = ins.read_mario_ext(g)
        sx, sy = bs.stick_for_world_dir(mm["cam_yaw"], 1.0, (aim_z - mm["pos"][2]) * 0.002, 127)
        g.step_game(GamePad(0, sx, sy))
        aa, _ = get_mbs(g, mb_slots)
        mb_hist.append([
            (x["slot"], x["pos"][0], x["pos"][1], x["pos"][2])
            for x in aa if x["act"] in (0, 2, 3) and x["pos"][1] > 9000.0
        ])

    best = None
    mx0, _, mz0 = m_roll_pos
    for f_top in range(18, 43):
        for sl_t, xt, yt, zt in mb_hist[f_top]:
            if yt < 9961.0 or xt < -3810.0 or not (-7700.0 <= zt <= -5700.0):
                continue
            for dt_b in range(7, 15):
                fb = f_top - dt_b
                if fb < 12:
                    continue
                for sl_b, xb, yb, zb in mb_hist[fb]:
                    if sl_b == sl_t or yb < 9774.0 or yt > yb + 186.0:
                        continue
                    db = math.hypot(xb - xt, zb - zt)
                    if db > dt_b * 38.0 + 100.0:
                        continue
                    for dt_a in range(7, 15):
                        fa = fb - dt_a
                        if fa < 5 or fa > 12:
                            continue
                        max_ya = ROLLOUT_Y[fa] - 2.0
                        for sl_a, xa, ya, za in mb_hist[fa]:
                            if sl_a in (sl_t, sl_b) or ya < 9588.0 or ya > max_ya or yb > ya + 186.0:
                                continue
                            da_m = math.hypot(xa - mx0, za - mz0)
                            da_b = math.hypot(xa - xb, za - zb)
                            if da_m <= fa * 44.0 + 110.0 and da_b <= dt_a * 38.0 + 100.0:
                                score = (xt, yt, -(db + da_b + da_m * 0.5))
                                cand = (score, sl_t, f_top, xt, yt, zt, sl_b, fb, xb, yb, zb, sl_a, fa, xa, ya, za)
                                if best is None or cand[0] > best[0]:
                                    best = cand
    return best


def snipe_eastwall_beam(gen, g, snap_start, mb_slots, slot_top: int, t_peak: int, aim_x: float, aim_z: float, slot_a: int = -1, slot_b: int = -1):
    """Fast East-wall staircase beam guided along slot_a -> slot_b -> slot_top -> Ascent24."""
    def steer_air(mm, tx, tz, gain=0.28):
        dx, dz = tx - mm["pos"][0], tz - mm["pos"][2]
        if math.hypot(dx, dz) < 8.0:
            return 0, 0
        dvx = max(-36.0, min(36.0, dx * gain)) - mm["vel"][0]
        dvz = max(-36.0, min(36.0, dz * gain)) - mm["vel"][2]
        if math.hypot(dvx, dvz) < 2.0:
            return bs.stick_for_world_dir(mm["cam_yaw"], dx, dz, 45)
        return bs.stick_for_world_dir(mm["cam_yaw"], dvx, dvz, 127)

    jc.restore_mutable(gen, g, snap_start)
    m0 = ins.read_mario_ext(g)
    max_frames = min(84, t_peak + 18)

    beam = [(snap_start, [], 0, m0["pos"][1], m0["vel"][1], False, frozenset(), 0)]
    best = (0, 0, 0.0, 9577.0, m0["pos"][0])
    top_max = 9577.0

    for step in range(max_frames):
        buckets = defaultdict(list)
        seen = set()

        for snap, seq, bounces, peak_y, prev_vy, hit_top, hit_slots, top_dj in beam:
            jc.restore_mutable(gen, g, snap)
            m = ins.read_mario_ext(g)
            aa, _ = get_mbs(g, mb_slots)
            live = [x for x in aa if x["act"] in (0, 2, 3) and x["pos"][1] > 9000.0]
            if not live:
                continue
            by_s = {x["slot"]: x for x in live}

            actions = []
            if m["act"] not in AIR_ALLOWED_ACTS:
                vx0, vz0 = aim_x - m["pos"][0], aim_z - m["pos"][2]
                dirs = [(vx0, vz0)]
                for ang in (-20, 20):
                    ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
                    dirs.append((vx0 * ca - vz0 * sa, vx0 * sa + vz0 * ca))
                wp_a = by_s.get(slot_a)
                if wp_a is not None:
                    dirs.append((wp_a["pos"][0] - m["pos"][0], wp_a["pos"][2] - m["pos"][2]))

                if m["act"] == ACT_DIVE_SLIDE:
                    for dx, dz in dirs[:4]:
                        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, 127)
                        actions.extend([(BTN_B, sx, sy), (0, sx, sy)])
                    actions.append((0, 0, 0))
                else:
                    for dx, dz in dirs[:4]:
                        sx, sy = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, 127)
                        actions.append((0, sx, sy))
                        if m["fvel"] > 29.5:
                            actions.append((BTN_B, sx, sy))
            else:
                rem_up = max(0.0, m["vel"][1])
                cur_arc_peak = m["pos"][1] + (rem_up * (rem_up + 4.0) / 8.0)
                if hit_top or cur_arc_peak >= 10135.0 or m["pos"][1] >= 10035.0:
                    tz_s = max(-7700.0, min(-5700.0, m["pos"][2]))
                    actions.append((0, *bs.stick_for_world_dir(m["cam_yaw"], 1.0, (tz_s - m["pos"][2]) * 0.004, 127)))
                    actions.append((0, *bs.stick_for_world_dir(m["cam_yaw"], 1.0, 0.0, 127)))
                    actions.append((0, *bs.stick_for_world_dir(m["cam_yaw"], 1.0, 0.0, 65)))

                def pred_y5(mb):
                    return max(9577.0, mb["pos"][1] + mb["vy"] * 5.0 - 37.5)

                wp_slot = slot_a if bounces == 0 else (slot_b if bounces == 1 else slot_top)
                wp_mb = by_s.get(wp_slot)
                if wp_mb is not None:
                    x_offsets = (0.0, 75.0, 120.0) if bounces >= 2 else (0.0, 35.0)
                    for xoff in x_offsets:
                        for lead in (0.0, 2.0, 4.0, 7.0, 10.0):
                            tx = wp_mb["pos"][0] + xoff + wp_mb["fvel"] * math.sin(wp_mb["myaw"] * math.pi / 32768.0) * lead
                            tz = wp_mb["pos"][2] + wp_mb["fvel"] * math.cos(wp_mb["myaw"] * math.pi / 32768.0) * lead
                            actions.append((0, *steer_air(m, tx, tz, gain=0.30)))
                            actions.append((0, *bs.stick_for_world_dir(m["cam_yaw"], tx - m["pos"][0], tz - m["pos"][2], 127)))

                reach = [
                    mb for mb in live
                    if mb["slot"] not in hit_slots
                    and not (mb["slot"] == slot_top and mb["pos"][1] < 9945.0)
                    and min(mb["pos"][1], pred_y5(mb)) <= cur_arc_peak + 85.0
                    and math.hypot(mb["pos"][0] - m["pos"][0], mb["pos"][2] - m["pos"][2]) < 680.0
                ]
                reach.sort(
                    key=lambda mb: (pred_y5(mb) - 9577.0) * 2.5 - math.hypot(mb["pos"][0] - m["pos"][0], mb["pos"][2] - m["pos"][2]),
                    reverse=True,
                )
                n_t = 3 if bounces >= 1 else 2
                leads = (0.0, 3.0, 6.0) if bounces >= 1 else (0.0, 4.0)
                for mb in reach[:n_t]:
                    for lead in leads:
                        tx = mb["pos"][0] + mb["fvel"] * math.sin(mb["myaw"] * math.pi / 32768.0) * lead
                        tz = mb["pos"][2] + mb["fvel"] * math.cos(mb["myaw"] * math.pi / 32768.0) * lead
                        actions.append((0, *steer_air(m, tx, tz)))

                for ang in (0, 45, 90, 135, 180, -135, -90, -45):
                    actions.append((0, *bs.stick_for_world_dir(m["cam_yaw"], math.cos(math.radians(ang)), math.sin(math.radians(ang)), 127)))
                actions.append((0, 0, 0))

            for btn, sx, sy in dict.fromkeys(actions):
                jc.restore_mutable(gen, g, snap)
                g.step_game(GamePad(btn, sx, sy))
                m2 = ins.read_mario_ext(g)
                if m2["health"] < 640 or (m2["act"] & 0x00020000) != 0 or m2["pos"][1] < 9560.0:
                    continue

                on_a24 = (
                    m2["floor_h"] >= 10176.0
                    and m2["pos"][0] > -3544.0
                    and -7760.0 <= m2["pos"][2] <= -5640.0
                    and (m2["pos"][1] >= 10176.0 or m2["act"] in LEDGE_ACTS)
                )
                if on_a24:
                    fin = finish_on_ascent24(gen, g, seq + [(btn, sx, sy)])
                    if fin is not None:
                        mf = ins.read_mario_ext(g)
                        print(
                            f"    >>> SOLVED TRIAL 24B!! step={step} trigger_act={m2['act']:#x} "
                            f"fin_pos=({mf['pos'][0]:.2f},{mf['pos'][1]:.2f},{mf['pos'][2]:.2f}) "
                            f"fin_act={mf['act']:#x} hp={mf['health']} bounces={bounces} peak_y={max(peak_y, m2['pos'][1]):.1f}"
                        )
                        return fin
                    continue

                if bounces > 0 and m2["act"] not in AIR_ALLOWED_ACTS:
                    continue
                if bounces == 0 and step > max(40, t_peak - 6):
                    continue

                nb = bounces
                nhit_t = hit_top
                nhit_s = hit_slots
                early = False
                aa2, _ = get_mbs(g, mb_slots)
                if m["act"] in AIR_ALLOWED_ACTS and m2["act"] in AIR_ALLOWED_ACTS and prev_vy < 14.0 and m2["vel"][1] >= 25.0:
                    nb += 1
                    for os_ in by_s:
                        nm = next((x for x in aa2 if x["slot"] == os_), None)
                        if nm is None or nm["act"] == 5:
                            nhit_s = nhit_s | {os_}
                            if os_ == slot_top:
                                if m2["pos"][1] >= 10018.0:
                                    nhit_t = True
                                else:
                                    early = True
                    if m2["pos"][1] >= 10018.0:
                        nhit_t = True
                if early:
                    continue

                live2 = [x for x in aa2 if x["act"] in (0, 2, 3) and x["pos"][1] > 9000.0]
                t2 = next((x for x in live2 if x["slot"] == slot_top), None)
                ndj = top_dj
                if t2 is not None:
                    top_max = max(top_max, t2["pos"][1])
                    if t2["pos"][1] >= 9835.0 or (t2["act"] == 2 and t2["js"] == 1 and t2["vy"] >= 35.0 and t2["pos"][1] >= 9620.0):
                        ndj = 2
                    elif ndj == 0 and t2["act"] == 2:
                        ndj = 1
                if ndj < 2 and any(x["pos"][1] >= 9835.0 for x in live2):
                    ndj = 2

                npk = max(peak_y, m2["pos"][1])
                cb = (int(nhit_t), nb, npk, top_max, m2["pos"][0])
                if cb > best:
                    best = cb

                in_r = 1 if m2["act"] == ACT_FORWARD_ROLLOUT else 0
                yt = min(8, max(0, int((npk - 9577.0) // 75)))
                key = (int(nhit_t), min(nb, 4), ndj, in_r, int(m2["pos"][0] // 22), int(m2["pos"][1] // 16), int(m2["pos"][2] // 22), int(m2["vel"][1] // 8))
                if key in seen:
                    continue
                seen.add(key)

                by2 = {x["slot"]: x for x in live2}
                wp_next = by2.get(slot_a if nb == 0 else (slot_b if nb == 1 else slot_top))
                d_wp = math.hypot(m2["pos"][0] - wp_next["pos"][0], m2["pos"][2] - wp_next["pos"][2]) if wp_next else 500.0
                rem_up2 = max(0.0, m2["vel"][1])
                arc_pk2 = m2["pos"][1] + (rem_up2 * (rem_up2 + 4.0) / 8.0)

                if nhit_t:
                    score = 120000.0 + (m2["pos"][0] + 4050.0) * 35.0 + (arc_pk2 - 9577.0) * 15.0
                elif nb == 0:
                    score = (10000.0 if ndj == 2 else (2500.0 if ndj == 1 else 0.0)) - d_wp * 10.0 + m2["fvel"] * 12.0 + (450.0 if in_r else 0.0)
                elif nb == 1:
                    score = 15000.0 + (12000.0 if ndj == 2 else (4000.0 if ndj == 1 else 0.0)) + (arc_pk2 - 9577.0) * 65.0 - d_wp * 14.0
                else:
                    score = 35000.0 + (18000.0 if ndj == 2 else 0.0) + (arc_pk2 - 9577.0) * 85.0 - d_wp * 20.0
                bkey = (int(nhit_t), min(nb, 3), 1 if ndj == 2 else 0, yt, in_r)
                buckets[bkey].append((score, snap, (btn, sx, sy), seq + [(btn, sx, sy)], nb, npk, m2["vel"][1], nhit_t, nhit_s, ndj))

        if not buckets:
            break
        # Dedicated per-stage quotas so early low bounces never evict states waiting 2f for a peak bounce!
        by_stage = {0: [], 1: [], 2: [], 3: []}
        for bk in sorted(buckets.keys(), reverse=True):
            arr = sorted(buckets[bk], key=lambda i: i[0], reverse=True)
            stage_id = 3 if (bk[0] == 1 or bk[1] >= 3) else bk[1]
            cap_bk = 28 if stage_id >= 1 else 16
            by_stage[stage_id].extend(arr[:cap_bk])
        chosen = []
        for sid, lim in ((3, 120), (2, 160), (1, 90), (0, 60)):
            arr_s = sorted(by_stage[sid], key=lambda i: i[0], reverse=True)
            chosen.extend(arr_s[:lim])
        beam = []
        for _, psnap, act_pad, nseq, nb, npk, nvy, nhit_t, nhit_s, ndj in chosen:
            jc.restore_mutable(gen, g, psnap)
            g.step_game(GamePad(*act_pad))
            beam.append((jc.dump_mutable(gen, g), nseq, nb, npk, nvy, nhit_t, nhit_s, ndj))

    return None, best


def main():
    t0 = time.time()
    raw = T24A_M64.read_bytes()
    header = raw[:1024]
    prefix_pads = list(struct.iter_unpack(">Hbb", raw[1024:]))
    gen = SM64GameGenerator(WASM_PATH.read_bytes())
    g = gen.create_game()
    for b, sx, sy in prefix_pads:
        g.step_game(GamePad(b, sx, sy))
    print(f"Loaded T24A prefix: {len(prefix_pads)}f, hp={ins.read_mario_ext(g)['health']}")

    out_pads: list[tuple[int, int, int]] = []

    def do_pad(btn, sx, sy):
        g.step_game(GamePad(btn, sx, sy))
        out_pads.append((btn, sx, sy))

    def safe_do_pad(btn, sx, sy):
        hp0 = ins.read_mario_ext(g)["health"]
        snap_chk = jc.dump_mutable(gen, g)
        g.step_game(GamePad(btn, sx, sy))
        m_chk = ins.read_mario_ext(g)
        if m_chk["health"] >= hp0 and (m_chk["act"] & 0x00020000) == 0:
            out_pads.append((btn, sx, sy))
            return
        jc.restore_mutable(gen, g, snap_chk)
        m = ins.read_mario_ext(g)
        _, live_all, _ = count_total(g)
        live = [x for x in live_all if x["pos"][1] > 9000.0]
        if live:
            nb = min(live, key=lambda x: math.hypot(x["pos"][0] - m["pos"][0], x["pos"][2] - m["pos"][2]))
            for ang in (0, 45, -45, 90, -90, 135, -135, 180):
                jc.restore_mutable(gen, g, snap_chk)
                vx, vz = m["pos"][0] - nb["pos"][0], m["pos"][2] - nb["pos"][2]
                ca, sa = math.cos(math.radians(ang)), math.sin(math.radians(ang))
                dx, dz = vx * ca - vz * sa, vx * sa + vz * ca
                sx2, sy2 = bs.stick_for_world_dir(m["cam_yaw"], dx, dz, 127)
                g.step_game(GamePad(0, sx2, sy2))
                mm2 = ins.read_mario_ext(g)
                if mm2["health"] >= hp0 and (mm2["act"] & 0x00020000) == 0:
                    out_pads.append((0, sx2, sy2))
                    return
        jc.restore_mutable(gen, g, snap_chk)
        do_pad(btn, sx, sy)

    def wake_hiddens(max_f=300):
        for _ in range(max_f):
            actives, hiddens = get_mbs(g)
            idle = [h for h in hiddens if h["act"] == 0 and h["pos"][1] > 9000.0]
            live = [x for x in actives if x["act"] in (0, 2, 3) and x["pos"][1] > 9000.0]
            m = ins.read_mario_ext(g)
            if m["health"] < 640:
                return False
            if not idle:
                if not [h for h in hiddens if h["pos"][1] > 9000.0]:
                    return True
                safe_do_pad(0, 0, 0)
                continue
            h = min(idle, key=lambda hh: dist3(m["pos"], hh["pos"]))
            sx, sy = safe_steer(m, h["pos"][0] - 250.0, h["pos"][2], live, rad=240.0, wt=4.0, ignore_high=False)
            safe_do_pad(0, sx, sy)
        return False

    def clone_one(max_f=800):
        n0, _, _ = count_total(g)
        for _ in range(max_f):
            n_cur, live_all, _ = count_total(g)
            live = [x for x in live_all if x["pos"][1] > 9000.0]
            if n_cur > n0:
                return True
            if not live:
                if not wake_hiddens():
                    return False
                continue
            m = ins.read_mario_ext(g)
            if m["health"] < 640:
                return False
            returning = [a for a in live if a["act"] == 3]
            for tgt in sorted(returning, key=lambda a: dist3(a["pos"], a["home"])):
                hx, hy, hz = tgt["home"]
                dm = dist3(m["pos"], (hx, hy, hz))
                dmb = dist3(tgt["pos"], (hx, hy, hz))
                if dmb < 140.0 and dm < 840.0:
                    snap_try = jc.dump_mutable(gen, g)
                    for btn0 in (0, BTN_B):
                        for depth in range(1, 6):
                            jc.restore_mutable(gen, g, snap_try)
                            seq = []
                            for di in range(depth):
                                mm = ins.read_mario_ext(g)
                                sx, sy = bs.stick_for_world_dir(mm["cam_yaw"], hx - mm["pos"][0], hz - mm["pos"][2], 127)
                                b = btn0 if di == 0 else 0
                                g.step_game(GamePad(b, sx, sy))
                                seq.append((b, sx, sy))
                                n1, _, _ = count_total(g)
                                if n1 > n0 and ins.read_mario_ext(g)["health"] >= 640:
                                    jc.restore_mutable(gen, g, snap_try)
                                    for bb, ssx, ssy in seq:
                                        do_pad(bb, ssx, ssy)
                                    return True
                    jc.restore_mutable(gen, g, snap_try)
            tgt = min(returning, key=lambda a: dist3(a["pos"], a["home"])) if returning else max(live, key=lambda a: a["home"][0])
            hx, hy, hz = tgt["home"]
            dm = dist3(m["pos"], (hx, hy, hz))
            if returning:
                vx, vz = m["pos"][0] - hx, m["pos"][2] - hz
                if dm < 802.0:
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], vx, vz, 30)
                elif dm > 855.0:
                    sx, sy = safe_steer(m, hx - 804.0, hz, live, 127, rad=250.0, wt=4.5, ignore_high=False)
                elif dm > 805.0 and m["fvel"] > 4.0:
                    sx, sy = 0, 0
                elif dm > 804.0:
                    sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -vx, -vz, 20)
                else:
                    sx, sy = 0, 0
            else:
                sx, sy = safe_steer(m, hx - 860.0, hz, live, 127, rad=250.0, wt=4.5, ignore_high=False)
            safe_do_pad(0, sx, sy)
        return False

    # Phase 1: Proven zero-damage clone 1 -> 11 total (6 on-deck, hp=640, 4.5s)
    assert wake_hiddens()
    for ci in range(10):
        snap_pre = jc.dump_mutable(gen, g)
        len_pre = len(out_pads)
        if not clone_one(800) or not wake_hiddens() or ins.read_mario_ext(g)["health"] < 640:
            jc.restore_mutable(gen, g, snap_pre)
            del out_pads[len_pre:]
            break
    n, live_all, _ = count_total(g)
    on_deck = sorted([x for x in live_all if x["pos"][1] > 9000.0], key=lambda x: -x["home"][0])
    mb_slots = [x["slot"] for x in on_deck]
    print(f"Phase 1: {len(on_deck)} on-deck (total={n}) at +{len(out_pads)}f, hp={ins.read_mario_ext(g)['health']} ({time.time()-t0:.1f}s)")
    for x in on_deck:
        print(f"  slot={x['slot']:3d} act={x['act']} pos=({x['pos'][0]:7.1f},{x['pos'][2]:7.1f}) home=({x['home'][0]:7.1f},{x['home'][2]:7.1f})")

    # Phase 3: Proven zero-damage hx-804 fence staging + 2-stage ultra-fast East-wall triple scanner!
    # Stage 1 checks every single step (155..272) across bf in (24, 30, 36, 42, 48) x w in 0..9.
    # Stage 2 refines fine (dz_aim, dive_f) ONLY when Stage 1 detects a zero-damage East-wall double-jump (f2 >= 18),
    # then snipes verified exact vy < 0 triples with edge-to-edge hitbox reach (+280u) using distance-guided beam!
    def can_clear_wall(xt_c: float, yt_c: float) -> bool:
        if yt_c < 9961.0 or xt_c < -4040.0:
            return False
        max_k = 0
        for k in range(4, 14):
            yk = yt_c + 60.0 + 30.0 * k - 2.0 * k * (k - 1)
            if yk >= 10147.5:
                max_k = k
        return (xt_c + 145.0 + max_k * 31.0) >= -3540.0

    def rollout_and_check_triple(snap_w, aim_z: float, dive_f: int, mb_slots):
        jc.restore_mutable(gen, g, snap_w)
        seq_r = []
        dived = False
        rolled = False
        snap_pre_roll = None
        len_pre_roll = 0
        for f in range(dive_f + 24):
            mm = ins.read_mario_ext(g)
            if mm["health"] < 640 or (mm["act"] & 0x00020000) != 0:
                return None, None, None, None, 0
            sx, sy = bs.stick_for_world_dir(mm["cam_yaw"], -3540.0 - mm["pos"][0], aim_z - mm["pos"][2], 127)
            btn = 0
            if not dived and f >= dive_f and mm["fvel"] >= 29.0 and mm["act"] not in (ACT_DIVE, ACT_DIVE_SLIDE, ACT_FORWARD_ROLLOUT):
                btn = BTN_B
                dived = True
            if not dived and f == max(0, dive_f - 3):
                snap_pre_roll = jc.dump_mutable(gen, g)
                len_pre_roll = len(seq_r)
            elif dived and not rolled and mm["act"] == ACT_DIVE_SLIDE:
                btn = BTN_B
                rolled = True
            g.step_game(GamePad(btn, sx, sy))
            seq_r.append((btn, sx, sy))
            if rolled and ins.read_mario_ext(g)["act"] == ACT_FORWARD_ROLLOUT:
                break
        if not rolled:
            return None, None, None, None, 0
        snap_roll = jc.dump_mutable(gen, g)
        mr = ins.read_mario_ext(g)
        mb_hist = []
        max_f2_dj = -1
        for f2 in range(46):
            mm = ins.read_mario_ext(g)
            if mm["health"] < 640 or (mm["act"] & 0x00020000) != 0:
                break
            sx, sy = bs.stick_for_world_dir(mm["cam_yaw"], 1.0, (aim_z - mm["pos"][2]) * 0.002, 127)
            g.step_game(GamePad(0, sx, sy))
            aa, _ = get_mbs(g, mb_slots)
            row = []
            for x in aa:
                if x["act"] in (0, 2, 3) and x["pos"][1] > 9000.0:
                    row.append((x["slot"], x["pos"][0], x["pos"][1], x["pos"][2]))
                    if can_clear_wall(x["pos"][0], x["pos"][1]) and -7700.0 <= x["pos"][2] <= -5700.0:
                        if f2 > max_f2_dj:
                            max_f2_dj = f2
            mb_hist.append(row)
        if max_f2_dj < 18:
            return None, None, None, None, max_f2_dj
        tri = None
        mx0, _, mz0 = mr["pos"]
        for f_top in range(23, min(45, len(mb_hist))):
            for sl_t, xt, yt, zt in mb_hist[f_top]:
                if not can_clear_wall(xt, yt) or not (-7700.0 <= zt <= -5700.0):
                    continue
                for dt_b in range(8, 15):
                    fb = f_top - dt_b
                    if fb < 15:
                        continue
                    for sl_b, xb, yb, zb in mb_hist[fb]:
                        if sl_b == sl_t or yb < 9774.0 or yt > yb + 186.0:
                            continue
                        db = math.hypot(xb - xt, zb - zt)
                        if db > dt_b * 34.0 + 290.0:
                            continue
                        for dt_a in range(8, 15):
                            fa = fb - dt_a
                            if fa < 7 or fa > 13:
                                continue
                            max_ya = ROLLOUT_Y[fa] - 2.0
                            for sl_a, xa, ya, za in mb_hist[fa]:
                                if sl_a in (sl_t, sl_b) or ya < 9576.0 or ya > max_ya or yb > ya + 186.0:
                                    continue
                                da_m = math.hypot(xa - mx0, za - mz0)
                                da_b = math.hypot(xa - xb, za - zb)
                                if da_m <= fa * 44.0 + 180.0 and da_b <= dt_a * 34.0 + 290.0:
                                    score = (xt, yt, -(db + da_b + da_m * 0.5))
                                    cand = (score, sl_t, f_top, xt, yt, zt, sl_b, fb, xb, yb, zb, sl_a, fa, xa, ya, za)
                                    if tri is None or cand[0] > tri[0]:
                                        tri = cand
        return tri, snap_roll, snap_pre_roll, (seq_r, len_pre_roll), max_f2_dj

    sniped = 0
    stage1_hits = 0
    branches_tried = 0
    for step in range(274):
        m = ins.read_mario_ext(g)
        if m["health"] < 640:
            print(f"  [WARN] HP dropped to {m['health']} at step={step}")
            break
        a_all, h_all = get_mbs(g)
        live = [x for x in a_all if x["act"] in (0, 2, 3) and x["pos"][1] > 9000.0]
        mb_slots = [x["slot"] for x in live]
        if len(live) < 5 and any(x["pos"][1] > 9000.0 and x["act"] == 0 for x in h_all):
            wake_hiddens(200)
            continue
        if len(live) < 3:
            print(f"  Stopped at step={step}: live={len(live)}")
            break

        east_cands = [x for x in live if x["home"][0] >= -4100.0 and -7650.0 <= x["home"][2] <= -5750.0]
        eastmost = max(east_cands, key=lambda x: x["home"][0]) if east_cands else max(live, key=lambda x: x["home"][0])
        hx, hy, hz = eastmost["home"]
        dm = dist3(m["pos"], (hx, hy, hz))

        primed_east = [
            x for x in live
            if x["act"] == 3 and x["js"] in (4, 5)
            and (x["pos"][0] >= -3940.0 or x["home"][0] >= -3940.0)
            and -7650.0 <= x["pos"][2] <= -5750.0
            and dist3(x["pos"], x["home"]) > 130.0
        ]

        if step >= 194 and primed_east and 740.0 <= dm <= 1250.0:
            branches_tried += 1
            snap_safe = jc.dump_mutable(gen, g)
            tgt_mb = max(primed_east, key=lambda x: x["pos"][0])
            for back_f in (36, 32, 38, 34, 28, 42, 48):
                for w in (5, 4, 6, 3, 7, 2, 8, 1, 9, 0):
                    jc.restore_mutable(gen, g, snap_safe)
                    pre_seq = []
                    ok = True
                    for _ in range(w):
                        g.step_game(GamePad(0, 0, 0))
                        pre_seq.append((0, 0, 0))
                        if ins.read_mario_ext(g)["health"] < 640:
                            ok = False
                            break
                    if not ok:
                        continue
                    for _ in range(back_f):
                        mm = ins.read_mario_ext(g)
                        sx, sy = bs.stick_for_world_dir(mm["cam_yaw"], -1.0, 0.0, 127)
                        g.step_game(GamePad(0, sx, sy))
                        pre_seq.append((0, sx, sy))
                        if ins.read_mario_ext(g)["health"] < 640 or (ins.read_mario_ext(g)["act"] & 0x00020000) != 0:
                            ok = False
                            break
                    if not ok:
                        continue
                    mm_u = ins.read_mario_ext(g)
                    turn_sign = 1.0 if mm_u["pos"][2] < tgt_mb["pos"][2] else -1.0
                    for uk in range(1, 11):
                        mm = ins.read_mario_ext(g)
                        ang_k = math.pi + turn_sign * (math.pi * uk / 10.0)
                        sx, sy = bs.stick_for_world_dir(mm["cam_yaw"], math.cos(ang_k), math.sin(ang_k), 127)
                        g.step_game(GamePad(0, sx, sy))
                        pre_seq.append((0, sx, sy))
                        if ins.read_mario_ext(g)["health"] < 640 or (ins.read_mario_ext(g)["act"] & 0x00020000) != 0:
                            ok = False
                            break
                    if not ok or ins.read_mario_ext(g)["fvel"] < 20.0:
                        continue
                    snap_w = jc.dump_mutable(gen, g)
                    for dz_aim in (-100.0, 0.0, -200.0, 100.0):
                        aim_z = max(-7600.0, min(-5800.0, tgt_mb["pos"][2] + dz_aim))
                        for dive_f in (12, 10, 14, 8, 16, 18):
                            tri, snap_roll, snap_pre_roll, seq_pack, max_f2 = rollout_and_check_triple(snap_w, aim_z, dive_f, mb_slots)
                            if max_f2 >= 18:
                                stage1_hits += 1
                            if tri is None:
                                continue
                            seq_r, len_pre_roll = seq_pack
                            _, sl_t, f_top, xt, yt, zt, sl_b, fb, xb, yb, zb, sl_a, fa, xa, ya, za = tri
                            sniped += 1
                            print(
                                f"[ZERO-DMG TRIPLE #{sniped}] step={step} bf={back_f} w={w} dz={dz_aim:.0f} df={dive_f} (s1={stage1_hits}, {time.time()-t0:.1f}s)\n"
                                f"    A=slot{sl_a}(+{fa}f,{xa:.0f},{ya:.0f},{za:.0f}) -> B=slot{sl_b}(+{fb}f,{xb:.0f},{yb:.0f},{zb:.0f}) -> TOP=slot{sl_t}(+{f_top}f,{xt:.0f},{yt:.1f},{zt:.0f})"
                            )
                            for mode_name, sp_snipe, base_seq_r, dt_pk in [
                                ("roll", snap_roll, seq_r, f_top),
                                ("dive", snap_pre_roll, seq_r[:len_pre_roll], f_top + (len(seq_r) - len_pre_roll)),
                            ]:
                                if sp_snipe is None:
                                    continue
                                res = snipe_eastwall_beam(gen, g, sp_snipe, mb_slots, sl_t, dt_pk, -3560.0, zt, slot_a=sl_a, slot_b=sl_b)
                                if isinstance(res, list):
                                    full_pads = prefix_pads + out_pads + pre_seq + base_seq_r + res
                                    g2 = gen.create_game()
                                    for b, sx, sy in full_pads:
                                        g2.step_game(GamePad(b, sx, sy))
                                    m_end = ins.read_mario_ext(g2)
                                    print("\n=== FRAME-0 WASM VERIFY ===")
                                    print(f"  total_frames={len(full_pads)} (+{len(full_pads)-len(prefix_pads)}f from T24A)")
                                    print(
                                        f"  end pos=({m_end['pos'][0]:.3f}, {m_end['pos'][1]:.3f}, {m_end['pos'][2]:.3f}) "
                                        f"floor={m_end['floor_h']:.1f} act={m_end['act']:#x} hp={m_end['health']}"
                                    )
                                    assert m_end["pos"][1] >= 10176.0 and m_end["floor_h"] >= 10176.0 and m_end["pos"][0] > -3544.0
                                    assert (m_end["act"] & 0x00000800) == 0 and m_end["act"] not in LEDGE_ACTS
                                    write_m64(OUT_ABC, header, full_pads)
                                    write_m64(OUT_SHARED, header, full_pads)
                                    sha = hashlib.sha256(OUT_ABC.read_bytes()).hexdigest()
                                    print(f"  Exported: {OUT_ABC}\n  Exported: {OUT_SHARED}\n  SHA-256: {sha}")
                                    return
                                else:
                                    _, bo = res
                                    print(f"      [{mode_name}] best: hit_top={bo[0]} bounces={bo[1]} peak_y={bo[2]:.1f} top_max_y={bo[3]:.1f} x={bo[4]:.1f}")
                            if sniped >= 25:
                                break
                        if sniped >= 25:
                            break
                    if sniped >= 25:
                        break
                if sniped >= 25:
                    break
            jc.restore_mutable(gen, g, snap_safe)
            if sniped >= 25:
                break

        # Proven zero-damage hx-804 fence staging!
        min_d_live = min((math.hypot(m["pos"][0] - x["pos"][0], m["pos"][2] - x["pos"][2]) for x in live), default=999.0)
        if min_d_live < 320.0:
            sx, sy = safe_steer(m, hx - 920.0, hz, live, 127, rad=340.0, wt=7.0, ignore_high=False)
        elif eastmost["act"] == 3:
            vx, vz = m["pos"][0] - hx, m["pos"][2] - hz
            norm = max(1.0, math.hypot(vx, vz))
            tx, tz = hx + (vx / norm) * 803.5, hz + (vz / norm) * 803.5
            if dm < 801.5:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], vx, vz, 30)
            elif dm > 855.0:
                sx, sy = safe_steer(m, tx, tz, live, 127, rad=320.0, wt=6.0, ignore_high=False)
            elif dm > 805.0 and m["fvel"] > 4.0:
                sx, sy = 0, 0
            elif dm > 804.0:
                sx, sy = bs.stick_for_world_dir(m["cam_yaw"], -vx, -vz, 20)
            else:
                sx, sy = 0, 0
        else:
            sx, sy = safe_steer(m, hx - 860.0, hz, live, 127, rad=320.0, wt=6.0, ignore_high=False)
        safe_do_pad(0, sx, sy)

    print(f"Finished 2-stage scan (branches={branches_tried} s1_hits={stage1_hits} sniped={sniped} hp={ins.read_mario_ext(g)['health']} in {time.time()-t0:.1f}s).")


if __name__ == "__main__":
    main()
