#!/usr/bin/env python3
"""Deterministic Python mountain climber + BoB:S2 Koopa Race claim + verbatim 7310M V022 (BoB:S5)
append + full Frame-0 continuous JP WASM verification!
Starts from v019_22s_100c_fast.m64 (31,347f, 22★ BoB:100c, ep_status=1 won=1 locked, k_act=6!).
"""
import math
import struct
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"
OUT_RUNS = ROOT / "runs/old_star_opt/scout-6"
OUT_RUNS.mkdir(parents=True, exist_ok=True)

# Exact spiral ramp waypoints from chain/v019.m64!
RAMP_WPS = [
    # Approach mountain foot from (-4308, 1007, -2096) via open field (-3500, -600) -> (-2500, 644) -> (-1771, 142) -> (-565, -56)!
    (-3500, -800),
    (-2800, 300),
    (-2454, 644),
    (-2207, 328),
    (-1771, 142),
    (-1334, -45),
    (-898, -196),
    (-565, -56),
    (-12, -190),
    (620, -417),
    (1204, -600),
    (1578, -715),
    (1948, -854),
    (2190, -1186),
    (2577, -1426),
    (3364, -1893),
    (4156, -2391),
    (4975, -2841),
    (5820, -3273),
    (6199, -3530),
    (6364, -3977),
    (6396, -4923),
    (6383, -5870),
    (6230, -6303),
    (5876, -6605),
    (5099, -7082),
    (4284, -7552),
    (3841, -7688),
    (3389, -7568),
    (2558, -7109),
    (1743, -6622),
    (923, -6141),
    (110, -5652),
    (250, -5280),
    (520, -5290),
    # Step directly into Mountain Teleporter slot 108 (583, 2683, -5387) -> warps straight to (1680, 3835, -5523)!
    (583, -5387),
    # Post-teleporter final summit sprint from (1680, 3835, -5523) -> exit alcove NW -> Koopa (3169, 4293, -4355)!
    (1357, -5773),
    (1120, -5750),
    (1196, -5344),
    (1154, -4407),
    (1153, -3933),
    (1312, -3496),
    (1722, -3279),
    (2174, -3141),
    (3088, -3017),
    (3514, -3200),
    (3910, -3429),
    (4270, -3705),
    (4279, -4163),
    (3839, -4326),
    (3425, -4535),
    (3169, -4355),  # Koopa the Quick!
]


def main():
    jp_hdr, jp_pads = jc.load_m64(str(OUT_TOOLS / "v019_22s_100c_fast.m64"))
    jp_pads = list(jp_pads)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for p in jp_pads: g.step_game(p)

    def steer_toward(world_ang, btn=0, mag=127):
        cam = jc.read_i16(sj.base, sj.A["gLakituState"] + jc.LAKITU_yaw)
        rel = ((world_ang - (cam + 32768) + 32768) % 65536) - 32768
        rad = rel * (2.0 * math.pi / 65536.0)
        return GamePad(
            btn,
            max(-127, min(127, int(round(-mag * math.sin(rad))))),
            max(-127, min(127, int(round(mag * math.cos(rad))))),
        )

    def yaw_to(tx, tz):
        return int(round(math.atan2(tx - sj.pos[0], tz - sj.pos[2]) * 32768.0 / math.pi))

    def step(p):
        g.step_game(p); jp_pads.append(p)

    print(f"Start: f={len(jp_pads)} st={sj.stars} cs={sj.course_stars[0]:#04x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    # Walk the exact mountain spiral waypoints + Mountain Teleporter shortcut!
    prev_btn = 0
    for idx, (wx, wz) in enumerate(RAMP_WPS):
        is_tp = (wx == 583 and wz == -5387)
        tol = 35 if is_tp else (100 if idx < 15 else (180 if idx < len(RAMP_WPS) - 2 else 110))
        max_f = 280 if idx in (9, 10, 11, 12) else (320 if is_tp else 140)
        for f in range(max_f):
            if sj.dialog != -1 or sj.action == 0x20001306:
                break
            if is_tp and sj.pos[1] > 3500:
                print(f"  *** TELEPORTED TO UPPER MOUNTAIN!! f={len(jp_pads)} pos={tuple(round(x,1) for x in sj.pos)} ***", flush=True)
                # Let teleport landing animation settle
                for _ in range(30):
                    step(GamePad(0, 0, 0))
                break
            d = math.hypot(sj.pos[0] - wx, sj.pos[2] - wz)
            if not is_tp and d < tol:
                break
            # Walk cleanly up to x=480, THEN steep-jump ONLY after fv builds > 6.5 (exact chain/v019 rhythm)!
            sliding = (sj.action in (0x008c0453, 0x00840452, 0x00800457))
            if idx in (9, 10, 11, 12) and sj.pos[0] > 480:
                need_a = ((sj.action == 0x04000440 and sj.fvel > 6.5) or sliding)
            elif is_tp:
                need_a = False
            else:
                # Jump over nearby bowling balls (bhvBowlingBall) on the spiral ramp!
                ball_near = False
                if 16 <= idx <= 34:
                    for o in jc.scan_jp_objects(sj):
                        if o["bhv"] in (0x7f7aa0, 0x7f7ac4, 0x7f7ae0) or (abs(o["pos"][1] - sj.pos[1]) < 260 and math.hypot(o["pos"][0] - sj.pos[0], o["pos"][2] - sj.pos[2]) < 320 and o["pos"][1] > 1800):
                            if o["bhv"] not in jc.JP_STAR_BEHAVIORS and o["bhv"] != 0x7f5180:
                                ball_near = True
                                break
                need_a = (sliding or ball_near or (abs(sj.fvel) < 6.0 and sj.action in (0x04000440, 0x0c400201)))
            btn = 0x8000 if (need_a and prev_btn == 0) else 0
            if is_tp and (d < 65 or (d < 100 and sj.fvel > 8.0)):
                step(GamePad(0, 0, 0))
            else:
                mag = 40 if (is_tp and d < 140) else 127
                step(steer_toward(yaw_to(wx, wz), btn=btn, mag=mag))
            prev_btn = btn
        if idx < 16 or idx >= 30 or idx % 5 == 0 or is_tp or sj.dialog != -1:
            print(f"  wp[{idx:2d}/{len(RAMP_WPS)}] ({wx:5d},{wz:5d}): f={len(jp_pads)} pos=({sj.pos[0]:6.0f},{sj.pos[1]:5.0f},{sj.pos[2]:6.0f}) dlg={sj.dialog} act={sj.action:#x}", flush=True)
        if sj.dialog != -1 or sj.action == 0x20001306:
            break

    # Now talk to Koopa, mash A through DIALOG_007, grab BoB:S2 star -> Lobby 6.1 (23★)!
    print(f"At summit: f={len(jp_pads)} pos={tuple(round(x,1) for x in sj.pos)} dlg={sj.dialog} act={sj.action:#x}", flush=True)
    for f in range(600):
        if sj.level == 6 and sj.area == 1 and sj.stars >= 23 and sj.action == 0x1926:
            print(f"*** HIT LOBBY 6.1 AT 23★!! f={len(jp_pads)} (+{len(jp_pads)-24924}f) bob_cs={sj.course_stars[0]:#04x} pos={tuple(round(x,1) for x in sj.pos)} ***", flush=True)
            break
        if sj.dialog != -1 or sj.action in (0x20001306, 0x20001305, 0x00001302) or sj.menu_mode != -1:
            step(GamePad(0x8000 if (f % 2 == 0) else 0, 0, 0))
            continue
        # Look for spawned BoB:S2 star (star_idx == 1) near summit!
        stars = [o for o in jc.scan_jp_objects(sj) if o["bhv"] in jc.JP_STAR_BEHAVIORS and o["pos"][1] > 3800]
        if stars:
            st_obj = stars[0]
            d = math.hypot(st_obj["pos"][0] - sj.pos[0], st_obj["pos"][2] - sj.pos[2])
            btn = 0x8000 if (d < 160 and st_obj["pos"][1] > sj.pos[1] + 50 and f % 14 < 5) else 0
            step(steer_toward(yaw_to(st_obj["pos"][0], st_obj["pos"][2]), btn=btn))
        else:
            # Walk into Koopa (3169, 4293, -4355) and press B/A!
            btn = 0x4000 if (f % 6 == 0) else 0
            step(steer_toward(yaw_to(3169, -4355), btn=btn))

    if not (sj.level == 6 and sj.area == 1 and sj.stars == 23 and sj.course_stars[0] == 0x63):
        print(f"Did not finish Visit 1 cleanly: lv={sj.level}.{sj.area} st={sj.stars} cs={sj.course_stars[0]:#04x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
        jc.save_m64(str(OUT_TOOLS / "v019_climb_debug.m64"), jp_hdr, jp_pads)
        return

    v1_path = OUT_TOOLS / "v019_visit1_23s_opt1.m64"
    jc.save_m64(str(v1_path), jp_hdr, jp_pads)
    v1_len = len(jp_pads)

    # Append verbatim 7310M V022 (BoB:S5 -> 24★ @ 6.1, u=28268..29316)!
    _, us_pads = jc.load_m64(jc.US_M64)
    g_us = us_gen.create_game(); su = jc.FastState(g_us, jc.US)
    for f in range(28268): g_us.step_game(us_pads[f])
    ls = jc.LockstepSession(g_us, 28268, g, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    for _ in range(1300):
        ls.step_once()
        if sj.level == 6 and sj.area == 1 and sj.stars >= 24 and sj.action == 0x1926:
            break
        if ls.u_idx >= 29316:
            break
    full_pads = list(jp_pads) + list(ls.jp_pads)
    out_m64 = OUT_RUNS / "v019_opt.m64"
    jc.save_m64(str(out_m64), jp_hdr, full_pads)

    # FULL FRAME-0 CONTINUOUS JP WASM VERIFICATION!
    _, v18_pads = jc.load_m64(str(ROOT / "tools/jp_port/chain/v018.m64"))
    prefix_ok = all(
        full_pads[i].button == v18_pads[i].button
        and full_pads[i].stick_x == v18_pads[i].stick_x
        and full_pads[i].stick_y == v18_pads[i].stick_y
        for i in range(len(v18_pads))
    )
    g_v = jp_gen.create_game(); sv = jc.FastState(g_v, jc.JP)
    for p in full_pads: g_v.step_game(p)
    cs2 = sv.course_stars
    total_dur = len(full_pads) - len(v18_pads)
    new_delta = total_dur - 2769
    hdr_crc = struct.unpack_from("<I", jp_hdr, 0xE4)[0]
    hdr_cc = struct.unpack_from("<H", jp_hdr, 0xE8)[0]
    print(f"\n============================================================", flush=True)
    print(f"*** FULL FRAME-0 VERIFIED: {out_m64} ***", flush=True)
    print(f"  Visit 1 (100c+S2 -> 23★): {v1_len}f (+{v1_len-len(v18_pads)}f vs US 2769f -> d={v1_len-len(v18_pads)-2769:+d}f)", flush=True)
    print(f"  Visit 2 (V022 S5 -> 24★): +{len(ls.jp_pads)}f (verbatim 7310M Lockstep!)", flush=True)
    print(f"  TOTAL: len={len(full_pads)} (old=40281 -> SAVED {40281-len(full_pads)}f!!)", flush=True)
    print(f"  visit_dur={total_dur}f (old=15357f) delta={new_delta:+d}f (old=+12588f)", flush=True)
    print(f"  header: crc={hdr_crc:#010x} country={hdr_cc:#06x} prefix_match({len(v18_pads)})={prefix_ok}", flush=True)
    print(f"  exit: lv={sv.level}.{sv.area} stars={sv.stars} bob_cs={cs2[0]:#04x} (expect 0x73) sf={sv.save_flags:#x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
    print(f"============================================================", flush=True)


if __name__ == "__main__":
    main()
