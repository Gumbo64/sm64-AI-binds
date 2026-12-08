#!/usr/bin/env python3
"""Bank 111★ (RR:100c) + 112★ (RR:S6) directly from partial_rr_100c_99c.m64 (99c ON the Cruiser deck!)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jp_core as C
import pass1_helpers as H

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
CLEANUP = os.path.join(ROOT, "runs/jp120_cleanup")


def main():
    jp_gen = C.SM64GameGenerator.from_file(C.JP_ROM)
    seed_99c = os.path.join(CLEANUP, "partial_rr_100c_99c.m64")
    hdr, pads99 = C.load_m64(seed_99c)
    _, _, st0, lvl0, *_, miss0 = H.inspect_m64(jp_gen, seed_99c)
    print(f"START: {seed_99c} -> {st0}★ at {lvl0}, missing={miss0}", flush=True)

    # 1. Grab Coin #100 -> 111★ RR:100c (stays in 15.1 on the Cruiser deck!)
    w1 = os.path.join(CLEANUP, "rr_111_from_99c")
    os.makedirs(w1, exist_ok=True)
    atlas_rr100 = H.build_coin100_atlas(
        os.path.join(ROOT, "oss2/atlases/coin100_rr_jp.json"),
        os.path.join(w1, "atlas_rr_100c.json"),
        st0, st0 + 1, hub=(6, 2),
    )
    best_111 = H.run_atlas_v2(
        seed_99c, atlas_rr100, os.path.join(w1, "solve"),
        f"stars:{st0 + 1}", 1.5, use_gpu=True, use_geo=True,
    )
    assert best_111, "RR:100c from 99c failed!"
    # Settle star dance in-course (stays in 15.1!)
    out111, st111, lvl111 = H.settle_state(jp_gen, hdr, best_111, want_exit_course=False)
    ckpt_111 = os.path.join(CLEANUP, "ckpt_111star_rr_100c_incourse.m64")
    C.save_m64(ckpt_111, hdr, out111)
    print(f"[WIN 111★ RR:100c!] st={st111} lvl={lvl111} f={len(out111)} -> {ckpt_111}", flush=True)

    # Also save a safe exited 111★ checkpoint in 6.2 just in case!
    out111_exit, st111_e, lvl111_e = H.settle_state(jp_gen, hdr, best_111, want_exit_course=True)
    ckpt_111_hub = os.path.join(CLEANUP, "ckpt_111star_rr_100c.m64")
    C.save_m64(ckpt_111_hub, hdr, out111_exit)
    print(f"[SAFE HUB 111★] st={st111_e} lvl={lvl111_e} f={len(out111_exit)} -> {ckpt_111_hub}", flush=True)

    # 2. Bank 112★ RR:S6 RIGHT FROM THE CRUISER DECK (already next to cannon + Bob-omb Buddy!)
    w2 = os.path.join(CLEANUP, "rr_112_s6_from_cruiser")
    os.makedirs(w2, exist_ok=True)
    a_s6 = H.build_visit_atlas(
        ["Course_RR"], os.path.join(w2, "atlas_rr_s6.json"),
        st111, st111 + 1, hub=(6, 2),
        dw_extra={
            "Npc::Talk": 120.0,
            "Cannon::Enter": 140.0,
            "Cannon::Shoot": 140.0,
            "Object::Break": 110.0,
            "Mission::ReachBox": 140.0,
            "Star::Collect": 200.0,
        },
    )
    best_112 = H.run_atlas_v2(
        ckpt_111, a_s6, os.path.join(w2, "solve"),
        f"stars:{st111 + 1}", 3.0, use_gpu=True, use_geo=True,
    )
    if best_112:
        out112, st112, lvl112 = H.settle_state(jp_gen, hdr, best_112, want_exit_course=False)
        ckpt_112 = os.path.join(CLEANUP, "ckpt_112star_rr_s6.m64")
        C.save_m64(ckpt_112, hdr, out112)
        _, _, st_v, lvl_v, *_, miss_v = H.inspect_m64(jp_gen, ckpt_112)
        print(f"[WIN 112★ RR:S6 (RR 7/7!!)] st={st_v} lvl={lvl_v} f={len(out112)} missing={miss_v} -> {ckpt_112}", flush=True)
    else:
        print("[MISS RR:S6 from Cruiser deck]", flush=True)


if __name__ == "__main__":
    main()
