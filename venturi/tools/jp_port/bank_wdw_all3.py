#!/usr/bin/env python3
"""Bank ALL 3 remaining WDW stars (112★ WDW:100c + 113★ WDW:S5 + 114★ WDW:S3 -> WDW 7/7!!)
from partial_wdw_95c.m64 (95 coins already in 11.2 Downtown!)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jp_core as C
import castle_nav as CN
import pass1_helpers as H
from splice_pass1_109_to_120 import extract_donor_course_slice, try_splice_on_entry, make_gp_pads

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CLEANUP = os.path.join(ROOT, "runs/jp120_cleanup")


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    seed_95 = os.path.join(CLEANUP, "partial_wdw_95c.m64")
    hdr, _ = C.load_m64(seed_95)
    _, _, st0, lvl0, *_, miss0 = H.inspect_m64(jp_gen, seed_95)
    print(f"START WDW CLOSER: {seed_95} -> {st0}★ at {lvl0}, missing={miss0}", flush=True)

    # 1. Grab 5 more coins from 95c -> 112★ WDW:100c (stays in 11.2 Downtown!)
    w1 = os.path.join(CLEANUP, "wdw_112_from_95c")
    os.makedirs(w1, exist_ok=True)
    a_w100 = H.build_coin100_atlas(
        os.path.join(ROOT, "oss2/atlases/coin100_wdw_jp.json"),
        os.path.join(w1, "atlas_wdw_100c.json"),
        st0, st0 + 1, hub=(6, 2),
    )
    best_112 = H.run_atlas_v2(seed_95, a_w100, os.path.join(w1, "solve"), f"stars:{st0 + 1}", 2.0, use_gpu=True, use_geo=True)
    assert best_112, "WDW:100c from 95c failed!"
    out112, st112, lvl112 = H.settle_state(jp_gen, hdr, best_112, want_exit_course=False)
    ckpt_112_in = os.path.join(CLEANUP, "ckpt_112star_wdw_100c_incourse.m64")
    C.save_m64(ckpt_112_in, hdr, out112)
    print(f"[WIN 112★ WDW:100c!] st={st112} lvl={lvl112} f={len(out112)} -> {ckpt_112_in}", flush=True)

    # Also save safe exited 112★ checkpoint
    out112_e, st112_e, lvl112_e = H.settle_state(jp_gen, hdr, best_112, want_exit_course=True)
    ckpt_112_hub = os.path.join(CLEANUP, "ckpt_112star_wdw_100c.m64")
    C.save_m64(ckpt_112_hub, hdr, out112_e)
    print(f"[SAFE HUB 112★] st={st112_e} lvl={lvl112_e} f={len(out112_e)} -> {ckpt_112_hub}", flush=True)

    # 2. Still inside 11.2 Downtown! Bank 113★ WDW:S5 (Downtown Red Coins) right away!
    cur = ckpt_112_hub
    st = st112
    _, _, st_chk, lvl_chk, *_, miss_chk = H.inspect_m64(jp_gen, ckpt_112_in)
    if "S5" in miss_chk.get("WDW", []) and lvl_chk[0] == 11:
        w2 = os.path.join(CLEANUP, "wdw_113_s5_from_town")
        os.makedirs(w2, exist_ok=True)
        a_s5 = H.build_visit_atlas(
            ["Course_WDW", "Course_WDW_Town"], os.path.join(w2, "atlas_wdw_s5.json"),
            st_chk, st_chk + 1, hub=(6, 2),
            dw_extra={"RedCoin::Collect": 120.0, "Star::Collect": 160.0},
        )
        best_113 = H.run_atlas_v2(ckpt_112_in, a_s5, os.path.join(w2, "solve"), f"stars:{st_chk + 1}", 3.5, use_gpu=True, use_geo=True)
        if best_113:
            out113, st113, lvl113 = H.settle_state(jp_gen, hdr, best_113, want_exit_course=False)
            cur = os.path.join(CLEANUP, f"ckpt_{st113}star_wdw_s5.m64")
            C.save_m64(cur, hdr, out113)
            st = st113
            print(f"[WIN {st113}★ WDW:S5!] lvl={lvl113} f={len(out113)} -> {cur}", flush=True)

    # 3. Bank WDW:S3 (WDW 7/7!!) right from 6.2 WDW exit! Try direct splice WITH pre_r_trig=(True, False) + explore fallback!
    _, _, st_c, lvl_c, *_, miss_c = H.inspect_m64(jp_gen, cur)
    if "S3" in miss_c.get("WDW", []) and lvl_c == (6, 2):
        print("\n=== STEP 3: WDW:S3 (WDW 7/7!! pre_r_trig splice -> explore!) ===", flush=True)
        w3 = os.path.join(CLEANUP, "wdw_114_s3")
        os.makedirs(w3, exist_ok=True)
        _, pads_c = C.load_m64(cur)
        g = jp_gen.create_game(); sj = C.FastState(g, C.JP)
        for p in pads_c: g.step_game(p)
        tr0 = list(pads_c)
        CN.steer_to_point(g, sj, tr0, -656.0, 1203.0, 100.0, tol=30.0, max_frames=140, jump_if_high=False)
        for _ in range(30):
            if sj.action == C.ACT_IDLE: break
            g.step_game(C.NEUTRAL_PAD); tr0.append(C.NEUTRAL_PAD)

        donor = os.path.join(ROOT, "runs/old_star_opt/scout-3/v087_wdw_s3_opt.m64")
        meta3, dslice3 = extract_donor_course_slice(jp_gen, donor, 11, target_bit_mask=0x04)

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
            ep_m64 = os.path.join(w3, "wdw_s3_entry.m64")
            C.save_m64(ep_m64, hdr, ep0)
            ready_m64 = H.ready_for_atlas(jp_gen, hdr, ep_m64, os.path.join(w3, "seed_ready.m64"))
            a_s3 = H.build_visit_atlas(
                ["Course_WDW"], os.path.join(w3, "atlas_wdw_s3.json"),
                st_c, st_c + 1, hub=(6, 2),
                dw_extra={"SecretTrigger::Touch": 120.0, "Secrets::Tour": 140.0, "Star::Collect": 160.0},
            )
            best_s3 = H.run_atlas_v2(ready_m64, a_s3, os.path.join(w3, "solve_exp"), f"stars:{st_c + 1}", 3.0, use_gpu=True, use_geo=True)
            if best_s3:
                out_p, st_p, lvl_p = H.settle_state(jp_gen, hdr, best_s3, want_exit_course=False)
                out_s3 = os.path.join(CLEANUP, f"ckpt_{st_p}star_wdw_s3.m64")
                C.save_m64(out_s3, hdr, out_p)
                print(f"[WIN {st_p}★ WDW:S3 (WDW 7/7!!)] lvl={lvl_p} -> {out_s3}", flush=True)


if __name__ == "__main__":
    main()
