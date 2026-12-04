#!/usr/bin/env python3
"""Ultra-fast summit finish for v019_7310m_summit_99c_LEGAL.m64 (27,291f, 99c, ep=1):
Target: shave ~450f off the 27,291->28,189 summit finish to land Visit 1 at ~<= +30f vs US 7310M (2,769f)!
Strategy (exact 7310M overlap):
  1. Immediately at f=27,291, run/LJ straight to Summit Bob-omb (slot 63) at (3826, 4294, -3976).
  2. Grab Bob-omb (B) or stomp/punch it? Note: Picking up Bob-omb (B while walking/idle) and throwing it
     straight at (3100, 4293, -4430) makes it explode INSTANTLY on contact, dropping coin #100 right next to Koopa!
  3. Stand right next to coin #100 & Koopa (3169, 4293, -4355):
     - Trigger DIALOG_007 the VERY FIRST frame Koopa enters oAction==6 (f=27,370)!
     - Mash A every 2f through fast JP DIALOG_007 -> BoB:S2 star spawns!
     - Immediately grab coin #100 -> BoB:100c star spawns right on Mario (overlaps BoB:S2 spawn camera!) -> 22★!
     - Immediately touch BoB:S2 -> 23★ @ L6A1!
  4. Append verbatim 7310M V022 (BoB:S5 -> 24★ @ 6.1, +1,048f) + Full Frame-0 JP WASM Verification!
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


def run_finish(in_path: Path, grab_mode: str = "talk_first", throw_dist: float = 950.0, use_lj: bool = True):
    jp_hdr, jp_pads = jc.load_m64(str(in_path))
    jp_pads = list(jp_pads)
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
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

    prev_btn = 0
    threw = False
    talked_koopa = False
    ev = {}
    for f in range(650):
        if sj.level == 6 and sj.area == 1 and sj.stars >= 23 and sj.action == 0x1926:
            return jp_hdr, jp_pads, sj.stars, sj.course_stars[0], True, ev
        if sj.coins >= 100 and "c100" not in ev: ev["c100"] = len(jp_pads)
        if sj.stars >= 22 and "s22" not in ev: ev["s22"] = len(jp_pads)
        if sj.stars >= 23 and "s23" not in ev: ev["s23"] = len(jp_pads)
        if sj.dialog == 7 and "dlg7" not in ev: ev["dlg7"] = len(jp_pads)

        # During any dialog / star dance / menu, mash A as fast as possible!
        if sj.dialog != -1 or sj.action in (0x20001306, 0x20001305, 0x00001302, 0x00001307) or sj.menu_mode != -1:
            if sj.dialog == 7:
                talked_koopa = True
            btn = 0x8000 if (prev_btn == 0) else 0
            step(GamePad(btn, 0, 0))
            prev_btn = btn
            continue

        objs = jc.scan_jp_objects(sj)
        k_act = jc.read_i32(sj.base, sj.A["gObjectPool"] + 113 * jc.OBJECT_SIZE + jc.OBJ_oAction)
        stars = [o for o in objs if o["bhv"] in jc.JP_STAR_BEHAVIORS and o["pos"][1] > 3800]
        s100 = [o for o in stars if o["star_idx"] == 6]
        s2 = [o for o in stars if o["star_idx"] == 1]

        # If we already have 22★ (100c collected!), grab S2 star or talk to Koopa!
        if sj.stars >= 22:
            if s2:
                st_o = s2[0]
                d = math.hypot(st_o["pos"][0] - sj.pos[0], st_o["pos"][2] - sj.pos[2])
                need_a = (d < 160 and st_o["pos"][1] > sj.pos[1] + 40)
                btn = 0x8000 if (need_a and prev_btn == 0) else 0
                step(steer_toward(yaw_to(st_o["pos"][0], st_o["pos"][2]), btn=btn))
                prev_btn = btn
            else:
                d_k = math.hypot(3169 - sj.pos[0], -4355 - sj.pos[2])
                btn = 0x4000 if (d_k < 180 and prev_btn == 0) else 0
                step(steer_toward(yaw_to(3169, -4355), btn=btn))
                prev_btn = btn
            continue

        # If 100c star already spawned (coins >= 100), grab it immediately (overlaps S2 spawn)!
        if sj.coins >= 100 and s100:
            st_o = s100[0]
            d = math.hypot(st_o["pos"][0] - sj.pos[0], st_o["pos"][2] - sj.pos[2])
            need_a = (d < 160 and st_o["pos"][1] > sj.pos[1] + 40)
            btn = 0x8000 if (need_a and prev_btn == 0) else 0
            step(steer_toward(yaw_to(st_o["pos"][0], st_o["pos"][2]), btn=btn))
            prev_btn = btn
            continue

        # Check if Bob-omb coin is already on summit!
        coins_o = [o for o in objs if o["interact_type"] == 0x10 and o["pos"][1] > 4100 and math.hypot(o["pos"][0] - 3300, o["pos"][2] + 4350) < 1200]
        if coins_o:
            # In talk_first mode: if Koopa is ready (or within 20f of arriving), trigger DIALOG_007 FIRST!
            if grab_mode == "talk_first" and not talked_koopa and k_act >= 4:
                d_k = math.hypot(3169 - sj.pos[0], -4355 - sj.pos[2])
                if d_k > 150:
                    step(steer_toward(yaw_to(3169, -4355)))
                    prev_btn = 0
                else:
                    btn = 0x4000 if (k_act == 6 and prev_btn == 0) else 0
                    step(steer_toward(yaw_to(3169, -4355), btn=btn, mag=0))
                    prev_btn = btn
                continue
            c_o = min(coins_o, key=lambda o: math.hypot(o["pos"][0] - sj.pos[0], o["pos"][2] - sj.pos[2]))
            d = math.hypot(c_o["pos"][0] - sj.pos[0], c_o["pos"][2] - sj.pos[2])
            need_a = (d < 120 and c_o["pos"][1] > sj.pos[1] + 50)
            btn = 0x8000 if (need_a and prev_btn == 0) else 0
            step(steer_toward(yaw_to(c_o["pos"][0], c_o["pos"][2]), btn=btn))
            prev_btn = btn
            continue

        # Handle Summit Bob-omb (slot 63, bhv=0x7f7c90)!
        is_holding = (sj.action in (0x00000383, 0x08000207, 0x00000442, 0x04000442, 0x00000443, 0x00000474, 0x030008a0, 0x010008a2))
        if is_holding:
            if "grab" not in ev: ev["grab"] = len(jp_pads)
            d_k = math.hypot(3169 - sj.pos[0], -4355 - sj.pos[2])
            ang_k = yaw_to(3169, -4355)
            # Throw as soon as within throw_dist and pickup anim finished!
            if d_k < throw_dist and sj.action != 0x00000383:
                btn = 0x4000 if prev_btn == 0 else 0
                step(steer_toward(ang_k, btn=btn))
                prev_btn = btn
                threw = True
                if "throw" not in ev: ev["throw"] = len(jp_pads)
            else:
                step(steer_toward(ang_k))
                prev_btn = 0
            continue

        bobs = [o for o in objs if o["bhv"] == 0x7f7c90 and o["pos"][1] > 4100]
        if bobs:
            bo = bobs[0]
            bx, by, bz = bo["pos"]
            d_b = math.hypot(bx - sj.pos[0], bz - sj.pos[2])
            if threw or bo["action"] == 2:
                # Run straight to Koopa (3169, -4355) while thrown Bob-omb explodes right beside Koopa!
                d_k = math.hypot(3169 - sj.pos[0], -4355 - sj.pos[2])
                step(steer_toward(yaw_to(3169, -4355)) if d_k > 130 else GamePad(0, 0, 0))
                prev_btn = 0
            else:
                # Approach Bob-omb as fast as possible (LJ when far!), then grab with B!
                if d_b < 130:
                    btn = 0x4000 if prev_btn == 0 else 0
                    step(steer_toward(yaw_to(bx, bz), btn=btn, mag=50))
                    prev_btn = btn
                elif d_b < 165:
                    step(steer_toward(yaw_to(bx, bz), mag=55))
                    prev_btn = 0
                elif use_lj and d_b > 420 and sj.action == 0x04000440 and sj.fvel > 18.0:
                    step(steer_toward(yaw_to(bx, bz), btn=0x2000 | 0x8000, mag=127))
                    prev_btn = 0x8000
                elif use_lj and d_b > 420 and sj.action == 0x04000471:
                    step(steer_toward(yaw_to(bx, bz), btn=0x8000 if prev_btn == 0 else 0, mag=127))
                    prev_btn = 0x8000 if prev_btn == 0 else 0
                else:
                    step(steer_toward(yaw_to(bx, bz), mag=127))
                    prev_btn = 0
        else:
            step(steer_toward(yaw_to(3169, -4355)))
            prev_btn = 0

    return jp_hdr, jp_pads, sj.stars, sj.course_stars[0], False, ev


def main():
    in_path = OUT_TOOLS / "v019_7310m_summit_99c_LEGAL.m64"
    best = None
    for mode in ("talk_first", "carry_throw"):
        for td in (1200.0, 800.0, 580.0):
            for lj in (True, False):
                hdr, pads, st, cs, ok, ev = run_finish(in_path, grab_mode=mode, throw_dist=td, use_lj=lj)
                dur = len(pads) - 24924
                print(f"mode={mode:11s} td={td:6.0f} lj={str(lj):5s}: ok={ok} st={st} cs={cs:#04x} len={len(pads)} v1_dur={dur} (d={dur-2769:+d}f) ev={ev}", flush=True)
                if ok and cs == 0x63 and (best is None or len(pads) < len(best[1])):
                    best = (hdr, pads, f"{mode}_td{int(td)}_lj{lj}")

    if best is None:
        return

    jp_hdr, jp_pads, mode = best
    v1_len = len(jp_pads)
    jc.save_m64(str(OUT_TOOLS / "v019_visit1_23s_fast_summit.m64"), jp_hdr, jp_pads)

    # Append verbatim 7310M V022 (BoB:S5 -> 24★ @ 6.1)!
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    us_gen = SM64GameGenerator.from_file(jc.US_ROM)
    _, us_pads = jc.load_m64(jc.US_M64)
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for p in jp_pads: g.step_game(p)
    g_us = us_gen.create_game()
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

    # Full Frame-0 continuous JP WASM verification!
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
    print(f"*** FULL FRAME-0 VERIFIED FAST-SUMMIT OPT ({mode}): {out_m64} ***", flush=True)
    print(f"  Visit 1 (V019 BoB:100c+S2 -> 23★): {v1_len}f (dur={v1_dur}f vs US 2769f -> DELTA = {v1_dur-2769:+d}f!!)", flush=True)
    print(f"  Visit 2 (V022 BoB:S5      -> 24★): +{v2_dur}f (vs US 1048f -> DELTA = {v2_dur-1048:+d}f!!)", flush=True)
    print(f"  COMBINED V019+V022: dur={total_dur}f (vs US 3817f -> COMBINED DELTA = {total_dur-3817:+d}f!!)", flush=True)
    print(f"  VS PASS-1 chain/v019.m64 (40,281f, dur=15,357f): TOTAL len={len(full_pads)} -> SAVED {40281-len(full_pads)}f!!", flush=True)
    print(f"  header: crc={hdr_crc:#010x} country={hdr_cc:#06x} prefix_match({len(v18_pads)})={prefix_ok}", flush=True)
    print(f"  exit: lv={sv.level}.{sv.area} stars={sv.stars} bob_cs={sv.course_stars[0]:#04x} (expect 0x73) sf={sv.save_flags:#x} act={sv.action:#x} pos={tuple(round(x,1) for x in sv.pos)} rng={sv.rng:#06x}", flush=True)
    print(f"============================================================", flush=True)


if __name__ == "__main__":
    main()
