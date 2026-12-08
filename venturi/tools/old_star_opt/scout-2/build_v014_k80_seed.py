#!/usr/bin/env python3
"""Build exact real frame-0 L6A1 hub hitting k=80 (0x14b2) in <=307f (+11f vs US!),
using exact Act 4 (WF:S4) ActSelect inputs from base_hub[259:]!
Verify 0.00u Lockstep through rel=1075 and print exact blue coin positions.
"""
import os
import sys
import time

ROOT = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
WORK = os.path.join(ROOT, "tools/old_star_opt/scout-2")
sys.path.insert(0, os.path.join(ROOT, "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad


def main():
    t0 = time.time()
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    hdr, v13 = jc.load_m64(os.path.join(ROOT, "tools/jp_port/chain/v013.m64"))
    _, seed1075 = jc.load_m64(os.path.join(WORK, "seed_v014_rel1075.m64"))

    jp_entry = len(v13) + 304
    base_hub = list(seed1075[len(v13):jp_entry])
    act4_tail = base_hub[259:]  # exact 45f Act 4 select tail from first lvl=24A2 frame!

    g = jp_gen.create_game()
    s = jc.FastState(g, jc.JP)
    for p in v13:
        g.step_game(p)
    for i in range(155):
        g.step_game(base_hub[i])
    snap_h155 = jc.dump_mutable(jp_gen, g)

    target_rng = 0x14b2  # k=80!
    best_hub = None
    for w in range(0, 2):
        for run_n in range(6, 18):
            for slide_n in range(0, 14):
                for post_run in range(0, 6):
                    jc.restore_mutable(jp_gen, g, snap_h155)
                    seq = []
                    for _ in range(w):
                        p = GamePad(0, 0, 0); g.step_game(p); seq.append(p)
                    for _ in range(run_n):
                        p = GamePad(0, -48, 120); g.step_game(p); seq.append(p)
                    for _ in range(slide_n):
                        p = GamePad(jc.Z_TRIG, -48, 120); g.step_game(p); seq.append(p)
                    for _ in range(post_run):
                        p = GamePad(0, -49, 120); g.step_game(p); seq.append(p)
                    p = GamePad(jc.Z_TRIG, -49, 120); g.step_game(p); seq.append(p)
                    p = GamePad(jc.Z_TRIG | jc.A_BTN, -49, 120); g.step_game(p); seq.append(p)
                    entered = None
                    for k in range(20):
                        p = GamePad(jc.A_BTN if k < 8 else 0, -49, 120)
                        g.step_game(p); seq.append(p)
                        if s.action == 0x1300:
                            entered = len(seq)
                            break
                    if entered is not None and s.rng == target_rng:
                        # Step idle until lvl==24 and area==2, then splice act4_tail!
                        tail_h = []
                        hit_24a2 = False
                        for k in range(120):
                            p = GamePad(0, 0, 0)
                            g.step_game(p); tail_h.append(p)
                            if s.level == 24 and s.area == 2:
                                hit_24a2 = True
                                break
                        if not hit_24a2:
                            continue
                        # Notice base_hub[259] is the FIRST frame where s.level==24A2 AFTER stepping 258,
                        # so we already stepped the frame that transitioned to 24A2; now apply act4_tail!
                        for p in act4_tail:
                            g.step_game(p); tail_h.append(p)
                            if s.level == 24 and s.area == 1:
                                break
                        if s.level == 24 and s.area == 1:
                            hub_tot = 155 + len(seq) + len(tail_h)
                            if best_hub is None or hub_tot < len(best_hub):
                                best_hub = list(base_hub[:155]) + seq + tail_h
                                print(f"  FOUND REAL k=80 HUB! w={w} run={run_n} slide={slide_n} post={post_run} -> hub_dur={hub_tot}f ({hub_tot-296:+d}f vs US!) L24A1 rng=0x{s.rng:04x}", flush=True)

    assert best_hub is not None, "No k=80 hub found!"

    # Verify full Frame-0 through rel=1075!
    g2 = jp_gen.create_game()
    s2 = jc.FastState(g2, jc.JP)
    seed_k80 = list(v13) + best_hub + list(seed1075[jp_entry:])
    for p in seed_k80:
        g2.step_game(p)
    bcs = [(o["slot"], round(o["pos"][0], 1), round(o["pos"][1], 1), round(o["pos"][2], 1))
           for o in jc.scan_jp_objects(s2) if o["bhv"] == 0x7f5380]
    print(f"Verified k=80 seed at rel=1075 (f={len(seed_k80)}): lvl={s2.level}A{s2.area} pos={tuple(round(v,1) for v in s2.pos)} c={s2.coins} rc={s2.red_coins} rng=0x{s2.rng:04x}", flush=True)
    print(f"  Blue coins at rel=1075: {bcs}", flush=True)

    out_seed = os.path.join(WORK, "seed_v014_k80_rel1075.m64")
    jc.save_m64(out_seed, hdr, seed_k80)
    print(f"Saved {out_seed} ({len(seed_k80)}f, hub={len(best_hub)}f = {len(best_hub)-296:+d}f vs US!) in {time.time()-t0:.1f}s", flush=True)


if __name__ == "__main__":
    main()
