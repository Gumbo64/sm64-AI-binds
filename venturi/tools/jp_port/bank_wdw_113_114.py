#!/usr/bin/env python3
"""Bank 113★ WDW:S5 (already at 5/8 red coins in 11.2 Downtown!) + 114★ WDW:S3 (WDW 7/7!!)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jp_core as C
import castle_nav as CN
import pass1_helpers as H
from clear_upstairs_2f import ensure_upstairs_2f
from splice_pass1_109_to_120 import extract_donor_course_slice, try_splice_on_entry, make_gp_pads

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CLEANUP = os.path.join(ROOT, "runs/jp120_cleanup")


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    seed_in = os.path.join(CLEANUP, "ckpt_112star_wdw_100c_incourse.m64")
    hdr, _ = C.load_m64(seed_in)
    _, _, st0, lvl0, *_, miss0 = H.inspect_m64(jp_gen, seed_in)
    print(f"START WDW 113+114: {seed_in} -> {st0}★ at {lvl0}, missing={miss0}", flush=True)

    # 1. Grab last 3 red coins in 11.2 Downtown -> 113★ WDW:S5!
    # Zero out PurpleSwitch::Press distraction, boost WdwRed::Break & RedCoin::Next, and guide by JP coin100_wdw_jp_v8!
    w1 = os.path.join(CLEANUP, "wdw_113_s5_guided")
    os.makedirs(w1, exist_ok=True)
    donor_v8 = os.path.join(ROOT, "runs/coin100_wdw_jp_v8/best.m64")
    a_s5 = H.build_visit_atlas(
        ["Course_WDW_Town"], os.path.join(w1, "atlas_wdw_town_s5.json"),
        st0, st0 + 1, hub=(6, 2),
        dw_extra={
            "PurpleSwitch::Press": 0.0,
            "WaterDiamond::Touch": 0.0,
            "WdwWater::Raise": 0.0,
            "WdwRed::Break": 220.0,
            "RedCoin::Next": 220.0,
            "RedCoin::Chain2": 180.0,
            "Object::Break": 120.0,
            "Star::Collect": 200.0,
        },
    )
    best_113 = H.run_atlas_guided(
        seed_in, a_s5, os.path.join(w1, "solve_guided"),
        f"stars:{st0 + 1}", 2.5,
        guide_m64=donor_v8, guide_rom=C.JP_ROM,
        guide_from=147000, guide_to=150360,
    )
    if not best_113:
        best_113 = H.run_atlas_v2(
            seed_in, a_s5, os.path.join(w1, "solve_exp"),
            f"stars:{st0 + 1}", 3.0, use_gpu=True, use_geo=True,
        )

    if best_113:
        out113, st113, lvl113 = H.settle_state(jp_gen, hdr, best_113, want_exit_course=False)
        cur = os.path.join(CLEANUP, f"ckpt_{st113}star_wdw_s5.m64")
        C.save_m64(cur, hdr, out113)
        print(f"[WIN {st113}★ WDW:S5!] lvl={lvl113} f={len(out113)} -> {cur}", flush=True)
    else:
        print("[MISS WDW:S5] falling back to 112★ hub", flush=True)
        cur = os.path.join(CLEANUP, "ckpt_112star_wdw_100c.m64")

    # 2. Ensure on 6.2 2F and bank WDW:S3 (WDW 7/7!!)!
    cur = ensure_upstairs_2f(jp_gen, hdr, cur)
    _, _, st_c, lvl_c, *_, miss_c = H.inspect_m64(jp_gen, cur)
    print(f"AT STEP 2 (WDW:S3): {cur} -> {st_c}★ at {lvl_c}, missing={miss_c}", flush=True)
    if "S3" in miss_c.get("WDW", []) and lvl_c == (6, 2):
        w2 = os.path.join(CLEANUP, "wdw_114_s3")
        os.makedirs(w2, exist_ok=True)
        _, pads_c = C.load_m64(cur)
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in pads_c: g.step_game(p)
        tr0 = list(pads_c)
        # If exited from WDW S5, already near (-659, 1203, -350..100)! If from stairs, walk up to WDW via bridge once!
        if sj.pos[1] < 1150:
            ep_h, ep_h_m64 = H.enter_course_hub_bridge(
                jp_gen, hdr, cur, "Upstairs_74to118", "Course_WDW", 11, 3,
                os.path.join(w2, "hub_to_wdw"), minutes=1.0,
            )
            if ep_h_m64:
                # Cut right on 2F floor before entering WDW painting
                _, hp = C.load_m64(os.path.join(w2, "hub_to_wdw/enter/best.m64"))
                gh = jp_gen.create_game(); sh = C.FastState(gh, C.JP)
                cut = None
                for i, p in enumerate(hp):
                    gh.step_game(p)
                    if i >= len(pads_c) and sh.level == 6 and sh.area == 2 and 1190 <= sh.pos[1] <= 1220 and sh.pos[2] < 1600:
                        cut = i + 1
                        if sh.pos[2] < 800: break
                if cut:
                    tr0 = list(hp[:cut])
                    g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
                    for p in tr0: g.step_game(p)
        # Stage at (-656, 1203, +100) facing -Z into WDW painting!
        CN.steer_to_point(g, sj, tr0, -656.0, 1203.0, 100.0, tol=35.0, max_frames=160, jump_if_high=False)
        for _ in range(30):
            if sj.action == C.ACT_IDLE: break
            g.step_game(C.NEUTRAL_PAD); tr0.append(C.NEUTRAL_PAD)
        print(f"  WDW STAGED: pos={tuple(round(x,1) for x in sj.pos)} f={len(tr0)}", flush=True)

        donor3 = os.path.join(ROOT, "runs/old_star_opt/scout-3/v087_wdw_s3_opt.m64")
        meta3, dslice3 = extract_donor_course_slice(jp_gen, donor3, 11, target_bit_mask=0x04)

        def enter_wdw_low(pre_r=False, gp=0):
            tr = list(tr0) + make_gp_pads(gp)
            g2 = jp_gen.create_game(); s2 = C.FastState(g2, C.JP)
            for p in tr: g2.step_game(p)
            if pre_r:
                p = C.GamePad(0x0010, 0, 0); g2.step_game(p); tr.append(p)
                for _ in range(6): g2.step_game(C.NEUTRAL_PAD); tr.append(C.NEUTRAL_PAD)
            jumped = False
            for i in range(120):
                if s2.level == 11 or s2.act_select: break
                sx, sy = CN.steer_stick(s2, -656.0, -250.0)
                btn = C.A_BTN if (s2.pos[2] < -40.0 and not jumped) else 0
                if btn: jumped = True
                p = C.GamePad(btn, sx, sy); g2.step_game(p); tr.append(p)
            if not (s2.level == 11 or s2.act_select):
                return None
            ok = CN.finish_act_select_in_place(g2, s2, tr, 11, 3, goal_area=1, jp_gen=jp_gen)
            return tr if ok else None

        won_s3 = False
        ep0 = None
        for pre_r in (True, False):
            for gp in range(0, 6):
                ep = enter_wdw_low(pre_r=pre_r, gp=gp)
                if not ep: continue
                if ep0 is None: ep0 = ep
                won, res, info = try_splice_on_entry(jp_gen, ep, 11, dslice3, 0x04, try_waits=(0, 1, 2, 3, 4, 6, 8, 12), try_r_trig=(False,))
                print(f"  WDW:S3 pre_r={pre_r} gp={gp} won={won} info={info}", flush=True)
                if won:
                    out_s3 = os.path.join(CLEANUP, f"ckpt_{st_c + 1}star_wdw_s3.m64")
                    C.save_m64(out_s3, hdr, res)
                    print(f"[WIN {st_c + 1}★ WDW:S3 (WDW 7/7!!)] -> {out_s3}", flush=True)
                    won_s3 = True
                    break
            if won_s3: break

        if not won_s3 and ep0 is not None:
            ep_m64 = os.path.join(w2, "wdw_s3_entry.m64")
            C.save_m64(ep_m64, hdr, ep0)
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w2, "seed_ready.m64"))
            a_s3 = H.build_visit_atlas(
                ["Course_WDW"], os.path.join(w2, "atlas_wdw_s3.json"),
                st_c, st_c + 1, hub=(6, 2),
                dw_extra={"SecretTrigger::Touch": 140.0, "Secrets::Tour": 180.0, "Star::Collect": 200.0},
            )
            best_s3 = H.run_atlas_v2(ready_m64, a_s3, os.path.join(w2, "solve_exp"), f"stars:{st_c + 1}", 3.0, use_gpu=True, use_geo=True)
            if best_s3:
                out_p, st_p, lvl_p = H.settle_state(jp_gen, hdr, best_s3, want_exit_course=False)
                out_s3 = os.path.join(CLEANUP, f"ckpt_{st_p}star_wdw_s3.m64")
                C.save_m64(out_s3, hdr, out_p)
                print(f"[WIN {st_p}★ WDW:S3 (WDW 7/7!!)] lvl={lvl_p} -> {out_s3}", flush=True)


if __name__ == "__main__":
    main()
