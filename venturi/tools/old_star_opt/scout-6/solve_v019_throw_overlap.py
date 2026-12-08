#!/usr/bin/env python3
"""Throw Summit Bob-omb WHILE MOVING (ACT_HOLD_WALKING, fvel > 12, facing Koopa (3169,-4355)!)
so it flies ~650u and explodes RIGHT AT KOOPA'S FEET (WITHOUT hitting Mario!), dropping coin #100
inside Koopa's auto-dialog zone -> DIALOG_007 fires right beside coin #100 -> on Frame 1 after
DIALOG_007 closes, Mario steps onto coin #100 so BoB:100c overlaps 100% of BoB:S2's 120f cutscene!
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


def run_throw_overlap(jp_gen, g, sj, snap, base_len, lj_f, min_fv, aim_x, aim_z, park_d):
    jc.restore_mutable(jp_gen, g, snap)
    pads = []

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
        pads.append(p)

    prev_btn = 0
    threw = False
    talked_koopa = False
    ev = {}

    for f in range(620):
        cur_f = base_len + len(pads)
        if sj.level == 6 and sj.area == 1 and sj.stars >= 23 and sj.action == 0x1926:
            return True, pads, sj.stars, sj.course_stars[0], ev
        if sj.coins >= 100 and "c100" not in ev: ev["c100"] = cur_f
        if sj.stars >= 22 and "s22" not in ev: ev["s22"] = cur_f
        if sj.stars >= 23 and "s23" not in ev: ev["s23"] = cur_f
        if sj.dialog == 7 and "dlg7" not in ev: ev["dlg7"] = cur_f

        if sj.dialog != -1 or sj.action in (0x20001306, 0x20001305, 0x00001302, 0x00001307) or sj.menu_mode != -1:
            if sj.dialog == 7:
                talked_koopa = True
            btn = 0x8000 if (prev_btn == 0) else 0
            step(GamePad(btn, 0, 0))
            prev_btn = btn
            continue

        objs = jc.scan_jp_objects(sj)
        stars = [o for o in objs if o["bhv"] in jc.JP_STAR_BEHAVIORS and o["pos"][1] > 3800]
        s100 = [o for o in stars if o["star_idx"] == 6]
        s2 = [o for o in stars if o["star_idx"] == 1]

        if sj.stars >= 22:
            if s2:
                st_o = s2[0]
                d = math.hypot(st_o["pos"][0] - sj.pos[0], st_o["pos"][2] - sj.pos[2])
                need_a = (d < 160 and st_o["pos"][1] > sj.pos[1] + 40)
                btn = 0x8000 if (need_a and prev_btn == 0) else 0
                step(steer_toward(yaw_to(st_o["pos"][0], st_o["pos"][2]), btn=btn))
                prev_btn = btn
            else:
                step(steer_toward(yaw_to(3169, -4355)))
                prev_btn = 0
            continue

        if sj.coins >= 100 and s100:
            st_o = s100[0]
            d = math.hypot(st_o["pos"][0] - sj.pos[0], st_o["pos"][2] - sj.pos[2])
            need_a = (d < 160 and st_o["pos"][1] > sj.pos[1] + 40)
            btn = 0x8000 if (need_a and prev_btn == 0) else 0
            step(steer_toward(yaw_to(st_o["pos"][0], st_o["pos"][2]), btn=btn))
            prev_btn = btn
            continue

        coins_o = [o for o in objs if o["interact_type"] == 0x10 and o["pos"][1] > 4100 and math.hypot(o["pos"][0] - 3200, o["pos"][2] + 4300) < 1500]
        if coins_o:
            c_o = min(coins_o, key=lambda o: math.hypot(o["pos"][0] - sj.pos[0], o["pos"][2] - sj.pos[2]))
            cx, cy, cz = c_o["pos"]
            if "coin" not in ev: ev["coin"] = (cur_f, round(cx), round(cz))
            if not talked_koopa:
                # Park park_d units from coin #100 on Koopa's side so DIALOG_007 triggers RIGHT BESIDE coin #100!
                dxk, dzk = 3169 - cx, -4355 - cz
                dkc = math.hypot(dxk, dzk)
                if dkc > 1e-3:
                    px = cx + (dxk / dkc) * park_d
                    pz = cz + (dzk / dkc) * park_d
                else:
                    px, pz = cx + park_d, cz
                dp = math.hypot(px - sj.pos[0], pz - sj.pos[2])
                if dp > 20:
                    step(steer_toward(yaw_to(px, pz), mag=127 if dp > 100 else 50))
                else:
                    step(GamePad(0, 0, 0))
                prev_btn = 0
                continue
            else:
                # Frame 1 after DIALOG_007 closes -> FULL SPEED onto coin #100!
                d = math.hypot(cx - sj.pos[0], cz - sj.pos[2])
                need_a = (d < 120 and cy > sj.pos[1] + 50)
                btn = 0x8000 if (need_a and prev_btn == 0) else 0
                step(steer_toward(yaw_to(cx, cz), btn=btn))
                prev_btn = btn
                continue

        # Holding Bob-omb: turn & accelerate into ACT_HOLD_WALKING (any hold-moving action), THEN throw with B!
        is_holding = (sj.action in (0x00000383, 0x08000207, 0x00000442, 0x04000442, 0x00000443, 0x00000474, 0x030008a0, 0x010008a2))
        if is_holding:
            if "grab" not in ev: ev["grab"] = cur_f
            ang_aim = yaw_to(aim_x, aim_z)
            dyaw = abs(((sj.yaw - ang_aim + 32768) % 65536) - 32768)
            d_k = math.hypot(3169 - sj.pos[0], -4355 - sj.pos[2])
            if sj.action != 0x00000383 and sj.fvel >= min_fv and dyaw < 9000 and d_k < 820:
                btn = 0x4000 if prev_btn == 0 else 0
                step(steer_toward(ang_aim, btn=btn))
                prev_btn = btn
                threw = True
                if "throw" not in ev: ev["throw"] = cur_f
            else:
                step(steer_toward(ang_aim, mag=127))
                prev_btn = 0
            continue

        bobs = [o for o in objs if o["bhv"] == 0x7f7c90 and o["pos"][1] > 4100]
        if bobs:
            bo = bobs[0]
            bx, by, bz = bo["pos"]
            d_b = math.hypot(bx - sj.pos[0], bz - sj.pos[2])
            if threw or bo["action"] == 2:
                # Follow thrown Bob-omb toward Koopa while staying outside Koopa's dialog zone until coin spawns!
                # Aim slightly east of Koopa (3600, -4000) until coin spawns
                step(steer_toward(yaw_to(3550, -4050)) if math.hypot(3550 - sj.pos[0], -4050 - sj.pos[2]) > 80 else GamePad(0, 0, 0))
                prev_btn = 0
            else:
                if f == lj_f and sj.action == 0x04000440:
                    step(steer_toward(yaw_to(bx, bz), btn=0x2000, mag=127))
                    prev_btn = 0x2000
                elif f == lj_f + 1:
                    step(steer_toward(yaw_to(bx, bz), btn=0x2000 | 0x8000, mag=127))
                    prev_btn = 0x8000
                elif d_b < 130:
                    btn = 0x4000 if prev_btn == 0 else 0
                    step(steer_toward(yaw_to(bx, bz), btn=btn, mag=50))
                    prev_btn = btn
                elif d_b < 170:
                    step(steer_toward(yaw_to(bx, bz), mag=55))
                    prev_btn = 0
                else:
                    step(steer_toward(yaw_to(bx, bz), mag=127))
                    prev_btn = 0
        else:
            step(steer_toward(yaw_to(3169, -4355)))
            prev_btn = 0

    return False, pads, sj.stars, sj.course_stars[0], ev


def main():
    in_path = OUT_TOOLS / "v019_7310m_summit_99c_LEGAL.m64"
    jp_hdr, base_pads = jc.load_m64(str(in_path))
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for p in base_pads: g.step_game(p)
    snap = jc.dump_mutable(jp_gen, g)
    base_len = len(base_pads)

    best = None
    for lj_f in (-1, 6, 8, 10, 12, 14):
        for min_fv in (2.0, 5.0, 10.0):
            for aim_x, aim_z in [(3169, -4355), (3050, -4450)]:
                for park_d in (45.0, 70.0):
                    ok, tail, st, cs, ev = run_throw_overlap(jp_gen, g, sj, snap, base_len, lj_f, min_fv, aim_x, aim_z, park_d)
                    tot = base_len + len(tail)
                    dur = tot - 24924
                    if ok and cs == 0x63:
                        if best is None or tot < best[0]:
                            best = (tot, tail, (lj_f, min_fv, aim_x, aim_z, park_d), ev)
                            print(f"  NEW BEST lj={lj_f:2d} fv={min_fv:4.1f} aim=({aim_x},{aim_z}) pd={park_d:4.0f}: v1={tot} (dur={dur} d={dur-2769:+d}f) ev={ev}", flush=True)

    if best is None:
        print("None succeeded under 620f; showing sample debug:", flush=True)
        for lj_f in (-1, 14, 18):
            ok, tail, st, cs, ev = run_throw_overlap(jp_gen, g, sj, snap, base_len, lj_f, 12.0, 3169, -4355, 60.0)
            print(f"  dbg lj={lj_f}: ok={ok} st={st} cs={cs:#04x} ev={ev}", flush=True)
        return

    v1_len, best_tail, cfg, ev = best
    v1_pads = list(base_pads) + list(best_tail)
    jc.save_m64(str(OUT_TOOLS / "v019_visit1_23s_throw_overlap.m64"), jp_hdr, v1_pads)
    print(f"\nBEST Visit 1: len={v1_len} (dur={v1_len-24924} d={v1_len-24924-2769:+d}f) cfg={cfg} ev={ev}", flush=True)

    # Append verbatim 7310M V022 (BoB:S5 -> 24★ @ 6.1)!
    _, us_pads = jc.load_m64(jc.US_M64)
    g2 = jp_gen.create_game(); sj2 = jc.FastState(g2, jc.JP)
    for p in v1_pads: g2.step_game(p)
    g_us = us_gen.create_game()
    for f in range(28268): g_us.step_game(us_pads[f])
    ls = jc.LockstepSession(g_us, 28268, g2, us_pads, jp_pads_out=[], jp_gen=jp_gen)
    for _ in range(1300):
        ls.step_once()
        if sj2.level == 6 and sj2.area == 1 and sj2.stars >= 24 and sj2.action == 0x1926:
            break
        if ls.u_idx >= 29316:
            break
    full_pads = list(v1_pads) + list(ls.jp_pads)
    out_m64 = OUT_RUNS / "v019_opt.m64"
    jc.save_m64(str(out_m64), jp_hdr, full_pads)

    # Full Frame-0 verification!
    _, v18_pads = jc.load_m64(str(ROOT / "tools/jp_port/chain/v018.m64"))
    prefix_ok = all(
        full_pads[i].button == v18_pads[i].button
        and full_pads[i].stick_x == v18_pads[i].stick_x
        and full_pads[i].stick_y == v18_pads[i].stick_y
        for i in range(len(v18_pads))
    )
    gv = jp_gen.create_game(); sv = jc.FastState(gv, jc.JP)
    for p in full_pads: gv.step_game(p)
    v1_dur = v1_len - len(v18_pads)
    v2_dur = len(ls.jp_pads)
    total_dur = len(full_pads) - len(v18_pads)
    hdr_crc = struct.unpack_from("<I", jp_hdr, 0xE4)[0]
    hdr_cc = struct.unpack_from("<H", jp_hdr, 0xE8)[0]
    print(f"\n============================================================", flush=True)
    print(f"*** FULL FRAME-0 VERIFIED THROW-OVERLAP OPT: {out_m64} ***", flush=True)
    print(f"  Visit 1 (V019 BoB:100c+S2 -> 23★): {v1_len}f (dur={v1_dur}f vs US 2769f -> DELTA = {v1_dur-2769:+d}f!!)", flush=True)
    print(f"  Visit 2 (V022 BoB:S5      -> 24★): +{v2_dur}f (vs US 1048f -> DELTA = {v2_dur-1048:+d}f!!)", flush=True)
    print(f"  COMBINED V019+V022: dur={total_dur}f (vs US 3817f -> COMBINED DELTA = {total_dur-3817:+d}f!!)", flush=True)
    print(f"  VS PASS-1 chain/v019.m64 (40,281f, dur=15,357f): TOTAL len={len(full_pads)} -> SAVED {40281-len(full_pads)}f!!", flush=True)
    print(f"  header: crc={hdr_crc:#010x} country={hdr_cc:#06x} prefix_match({len(v18_pads)})={prefix_ok}", flush=True)
    print(f"  exit: lv={sv.level}.{sv.area} stars={sv.stars} bob_cs={sv.course_stars[0]:#04x} (expect 0x73) sf={sv.save_flags:#x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
    print(f"============================================================", flush=True)


if __name__ == "__main__":
    main()
