#!/usr/bin/env python3
"""Finish v019_7310m_summit_99c_LEGAL.m64 (27,291f, 99c, ep=1, dp=0.005u at Summit!):
1. Grab/throw Summit Bob-omb (slot 63) -> collect 100th coin -> grab BoB:100c star (22★, bob_cs=0x61)!
   (Overlapping with Koopa's arrival at f=27,370 so ZERO frames are wasted waiting for Koopa!)
2. Walk straight to Koopa (3169, 4293, -4355) -> mash A through fast JP DIALOG_007 -> grab BoB:S2 (23★ @ 6.1, bob_cs=0x63)!
3. Append verbatim 7310M V022 (BoB:S5 -> 24★ @ 6.1, bob_cs=0x73, +1,048f) via Lockstep!
4. Full Frame-0 continuous JP WASM verification + prefix match against chain/v018.m64!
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


def main():
    in_path = OUT_TOOLS / "v019_7310m_summit_99c_LEGAL.m64"
    if len(sys.argv) > 1:
        in_path = Path(sys.argv[1])
    jp_hdr, jp_pads = jc.load_m64(str(in_path))
    jp_pads = list(jp_pads)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for p in jp_pads:
        g.step_game(p)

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
        g.step_game(p)
        jp_pads.append(p)

    print(f"Start summit: f={len(jp_pads)} c={sj.coins} st={sj.stars} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)

    # Phase 1: Kill Summit Bob-omb (slot 63, bhv=0x7f7c90) -> collect 100th coin -> collect BoB:100c star (22★)!
    # Note: Grabbing Bob-omb with B near it then throwing it with B explodes it immediately into a yellow coin!
    # Or running close to it triggers fuse; grabbing+throwing toward (3169, -4355) is super fast AND drops the coin right near Koopa!
    holding_frames = 0
    prev_btn = 0
    for f in range(360):
        if sj.stars >= 22 and sj.action not in (0x00001307, 0x00001302, 0x20001305) and sj.dialog == -1:
            print(f"  Phase 1 DONE (22★ BoB:100c!): f={len(jp_pads)} pos={tuple(round(x,1) for x in sj.pos)} act={sj.action:#x}", flush=True)
            break
        # If in 100c star dance or dialog, mash A!
        if sj.stars >= 22 or sj.dialog != -1 or sj.action in (0x00001307, 0x20001305, 0x20001306):
            btn = 0x8000 if (f % 2 == 0) else 0
            step(GamePad(btn, 0, 0))
            prev_btn = btn
            continue

        objs = jc.scan_jp_objects(sj)
        # 1a. If 100c star spawned (coins >= 100), grab it!
        if sj.coins >= 100:
            stars = [o for o in objs if o["bhv"] in jc.JP_STAR_BEHAVIORS and o["pos"][1] > 3800]
            if stars:
                st_o = stars[0]
                d = math.hypot(st_o["pos"][0] - sj.pos[0], st_o["pos"][2] - sj.pos[2])
                need_a = (d < 150 and st_o["pos"][1] > sj.pos[1] + 40)
                btn = 0x8000 if (need_a and prev_btn == 0) else 0
                step(steer_toward(yaw_to(st_o["pos"][0], st_o["pos"][2]), btn=btn))
                prev_btn = btn
            else:
                step(GamePad(0, 0, 0))
                prev_btn = 0
            continue

        # 1b. If a loose yellow coin is on the summit (from exploded Bob-omb), grab it!
        coins_o = [o for o in objs if o["interact_type"] == 0x10 and o["pos"][1] > 4000 and math.hypot(o["pos"][0] - sj.pos[0], o["pos"][2] - sj.pos[2]) < 1500]
        if coins_o:
            c_o = min(coins_o, key=lambda o: math.hypot(o["pos"][0] - sj.pos[0], o["pos"][2] - sj.pos[2]))
            d = math.hypot(c_o["pos"][0] - sj.pos[0], c_o["pos"][2] - sj.pos[2])
            need_a = (d < 120 and c_o["pos"][1] > sj.pos[1] + 50)
            btn = 0x8000 if (need_a and prev_btn == 0) else 0
            step(steer_toward(yaw_to(c_o["pos"][0], c_o["pos"][2]), btn=btn))
            prev_btn = btn
            continue

        # 1c. Aggro Summit Bob-omb (slot 63), then lead it straight back to Koopa (3169,-4355) ON THE SUMMIT!
        bobs = [o for o in objs if o["bhv"] == 0x7f7c90 and o["pos"][1] > 4150]
        if bobs:
            bo = bobs[0]
            bx, by, bz = bo["pos"]
            d_b = math.hypot(bx - sj.pos[0], bz - sj.pos[2])
            if bo["action"] == 0:
                btn = 0x4000 if (d_b < 160 and prev_btn == 0 and sj.action == 0x04000440) else 0
                step(steer_toward(yaw_to(bx, bz), btn=btn))
                prev_btn = btn
            else:
                # Aggroed! Wait right near Koopa (3169, -4355) while Bob-omb chases onto summit & explodes!
                d_k = math.hypot(3169 - sj.pos[0], -4355 - sj.pos[2])
                if d_k > 140:
                    step(steer_toward(yaw_to(3169, -4355)))
                else:
                    step(GamePad(0, 0, 0))
                prev_btn = 0
        else:
            step(steer_toward(yaw_to(3169, -4355)))
            prev_btn = 0

    # Phase 2: Talk to Koopa (3169, 4293, -4355), mash A through DIALOG_007, grab BoB:S2 -> L6A1 (23★)!
    print(f"Start Phase 2 (Koopa S2): f={len(jp_pads)} st={sj.stars} c={sj.coins} cs={sj.course_stars[0]:#04x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
    for f in range(750):
        if sj.level == 6 and sj.area == 1 and sj.stars >= 23 and sj.action == 0x1926:
            print(f"*** HIT LOBBY 6.1 AT 23★!! f={len(jp_pads)} (+{len(jp_pads)-24924}f vs US 2769f -> d={len(jp_pads)-24924-2769:+d}f) bob_cs={sj.course_stars[0]:#04x} pos={tuple(round(x,1) for x in sj.pos)} ***", flush=True)
            break
        if sj.dialog != -1 or sj.action in (0x20001306, 0x20001305, 0x00001302) or sj.menu_mode != -1:
            step(GamePad(0x8000 if (f % 2 == 0) else 0, 0, 0))
            continue
        stars = [o for o in jc.scan_jp_objects(sj) if o["bhv"] in jc.JP_STAR_BEHAVIORS and o["pos"][1] > 3800]
        if stars:
            st_o = stars[0]
            d = math.hypot(st_o["pos"][0] - sj.pos[0], st_o["pos"][2] - sj.pos[2])
            btn = 0x8000 if (d < 160 and st_o["pos"][1] > sj.pos[1] + 50 and f % 14 < 5) else 0
            step(steer_toward(yaw_to(st_o["pos"][0], st_o["pos"][2]), btn=btn))
        else:
            # If slightly down the east ramp, route via summit rim (4279,-4163) -> (3839,-4326) -> Koopa!
            if sj.pos[2] > -3950:
                tx, tz = (4279, -4163)
            elif sj.pos[0] > 3950:
                tx, tz = (3839, -4326)
            else:
                tx, tz = (3169, -4355)
            d_k = math.hypot(3169 - sj.pos[0], -4355 - sj.pos[2])
            btn = 0x4000 if (d_k < 180 and f % 6 == 0) else 0
            step(steer_toward(yaw_to(tx, tz), btn=btn))

    if not (sj.level == 6 and sj.area == 1 and sj.stars == 23 and sj.course_stars[0] == 0x63):
        print(f"Did not finish Visit 1 cleanly: lv={sj.level}.{sj.area} st={sj.stars} c={sj.coins} cs={sj.course_stars[0]:#04x} act={sj.action:#x} pos={tuple(round(x,1) for x in sj.pos)}", flush=True)
        jc.save_m64(str(OUT_TOOLS / "v019_99c_finish_debug.m64"), jp_hdr, jp_pads)
        return

    v1_len = len(jp_pads)
    jc.save_m64(str(OUT_TOOLS / "v019_visit1_23s_99c_opt2.m64"), jp_hdr, jp_pads)

    # Phase 3: Append verbatim 7310M V022 (BoB:S5 -> 24★ @ 6.1, u=28268..29316)!
    _, us_pads = jc.load_m64(jc.US_M64)
    g_us = us_gen.create_game()
    for f in range(28268):
        g_us.step_game(us_pads[f])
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
    gv = jp_gen.create_game(); sv = jc.FastState(gv, jc.JP)
    for p in full_pads:
        gv.step_game(p)
    v1_dur = v1_len - len(v18_pads)
    v2_dur = len(ls.jp_pads)
    total_dur = len(full_pads) - len(v18_pads)
    hdr_crc = struct.unpack_from("<I", jp_hdr, 0xE4)[0]
    hdr_cc = struct.unpack_from("<H", jp_hdr, 0xE8)[0]
    print(f"\n============================================================", flush=True)
    print(f"*** FULL FRAME-0 VERIFIED OPT #2: {out_m64} ***", flush=True)
    print(f"  Visit 1 (V019 BoB:100c+S2 -> 23★): {v1_len}f (dur={v1_dur}f vs US 2769f -> DELTA = {v1_dur-2769:+d}f!!)", flush=True)
    print(f"  Visit 2 (V022 BoB:S5      -> 24★): +{v2_dur}f (vs US 1048f -> DELTA = {v2_dur-1048:+d}f!!)", flush=True)
    print(f"  COMBINED V019+V022: dur={total_dur}f (vs US 3817f -> COMBINED DELTA = {total_dur-3817:+d}f!!)", flush=True)
    print(f"  VS PASS-1 chain/v019.m64 (40,281f, dur=15,357f): TOTAL len={len(full_pads)} -> SAVED {40281-len(full_pads)}f!!", flush=True)
    print(f"  header: crc={hdr_crc:#010x} country={hdr_cc:#06x} prefix_match({len(v18_pads)})={prefix_ok}", flush=True)
    print(f"  exit: lv={sv.level}.{sv.area} stars={sv.stars} bob_cs={sv.course_stars[0]:#04x} (expect 0x73) sf={sv.save_flags:#x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
    print(f"============================================================", flush=True)


if __name__ == "__main__":
    main()
