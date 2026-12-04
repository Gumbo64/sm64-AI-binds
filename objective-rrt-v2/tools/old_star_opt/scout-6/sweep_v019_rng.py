#!/usr/bin/env python3
"""Sweep legal L6A1 RNG-burn sequences at f=25075..25115 (0f..+20f cost!) before entering the BoB
painting, then replay v019_7310m_summit_99c.m64[25211:] VERBATIM to find a seed that collects
99/99 coins across all 5 Wooden Posts + reaches Summit at j=27,249+k (ep=1, dp=0.005u)!!
"""
import random
import sys
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

OUT_TOOLS = ROOT / "tools/old_star_opt/scout-6"


def main():
    jp_hdr, jp_pads = jc.load_m64(str(OUT_TOOLS / "v019_7310m_summit_99c.m64"))
    jp_gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)

    # First find exact frame where L6A1 enters act=0x1300 (painting warp) and where L9A1 spawns!
    for f in range(25075):
        g.step_game(jp_pads[f])
    snap_25075 = jc.dump_mutable(jp_gen, g)

    warp_f = None
    spawn_f = None
    for f in range(25075, 25230):
        g.step_game(jp_pads[f])
        if warp_f is None and sj.action == 0x1300:
            warp_f = f
        if spawn_f is None and sj.level == 9 and sj.area == 1:
            spawn_f = f
    print(f"Baseline: warp_f={warp_f} spawn_f={spawn_f} (transition={spawn_f - warp_f}f)", flush=True)

    # Transition pads (from warp_f+1 to spawn_f) + full BoB tail (from spawn_f+1 to end)!
    trans_pads = list(jp_pads[warp_f + 1 : spawn_f + 1])
    bob_tail = list(jp_pads[spawn_f + 1 :])

    # Verify baseline replay first
    jc.restore_mutable(jp_gen, g, snap_25075)
    for p in jp_pads[25075:]:
        g.step_game(p)
    print(f"Baseline summit: len={len(jp_pads)} c={sj.coins} pos={tuple(round(x,1) for x in sj.pos)} rng={sj.rng:#06x}", flush=True)

    # Generate diverse legal L6A1 approaches from f=25075 into the BoB painting (-5171, 307, -464)
    # with extra cost df in [0..22], deduplicating by (rng_at_warp, gt_mod4)!
    rng_py = random.Random(12345)
    seen_rng = set()
    candidates = []  # (df, rng_at_warp, entry_pads)

    # First test baseline entry_pads with small stick/button tweaks (df=0) and small pre-waits/walks (df=1..22)
    base_entry = list(jp_pads[25075 : warp_f + 1])
    for trial in range(1200):
        jc.restore_mutable(jp_gen, g, snap_25075)
        entry = []
        if trial == 0:
            seq = list(base_entry)
        else:
            mode = trial % 4
            if mode == 0:
                # 0f..4f: perturb stick/button on base_entry (dust/turn RNG!)
                seq = []
                for k, p in enumerate(base_entry):
                    if k >= 3 and rng_py.random() < 0.6:
                        sx = max(-127, min(127, p.stick_x + rng_py.randint(-45, 45)))
                        sy = max(-127, min(127, p.stick_y + rng_py.randint(-45, 45)))
                        btn = p.button
                        if rng_py.random() < 0.25:
                            btn ^= rng_py.choice([0x8000, 0x4000, 0x2000])
                        seq.append(GamePad(btn, sx, sy))
                    else:
                        seq.append(p)
                seq.extend([GamePad(0x2000, -60, 120)] * 12)
            elif mode == 1:
                # Walk/spin slightly in L6A1 for 1..14 frames then dive into painting!
                n_burn = rng_py.randint(1, 14)
                seq = list(base_entry[:5])
                for _ in range(n_burn):
                    seq.append(GamePad(
                        rng_py.choice([0, 0, 0x8000, 0x4000, 0x2000]),
                        rng_py.randint(-127, 127),
                        rng_py.randint(-127, 127),
                    ))
                # Then steer straight west-ish into painting (-5171, -464)
                seq.extend([GamePad(0, -50, 120)] * 16)
            elif mode == 2:
                # Jump/ground-pound/kick in place then dive into painting
                n_burn = rng_py.randint(1, 12)
                seq = list(base_entry[:4])
                sx0, sy0 = rng_py.randint(-127, 127), rng_py.randint(-127, 127)
                for b_i in range(n_burn):
                    btn = 0x8000 if b_i == 0 else (0x2000 if b_i == 4 else (0x4000 if b_i == 2 else 0))
                    seq.append(GamePad(btn, sx0 if b_i % 2 == 0 else -sx0, sy0))
                seq.extend([GamePad(0, -50, 120)] * 18)
            else:
                # Wait 1..15f before base_entry (during act=0x1327/idle!) + tweak dive
                n_w = rng_py.randint(0, 10)
                seq = [GamePad(0, 0, 0)] * n_w + list(base_entry)
                for k in range(n_w + 3, len(seq)):
                    if rng_py.random() < 0.5:
                        seq[k] = GamePad(seq[k].button, max(-127, min(127, seq[k].stick_x + rng_py.randint(-30, 30))), max(-127, min(127, seq[k].stick_y + rng_py.randint(-30, 30))))
                seq.extend([GamePad(0, -55, 120)] * 12)

        hit_warp = False
        for p in seq:
            g.step_game(p)
            entry.append(p)
            if sj.action == 0x1300:
                hit_warp = True
                break
            if len(entry) > len(base_entry) + 20:
                break
        if not hit_warp:
            continue
        df = len(entry) - len(base_entry)
        r = sj.rng
        if r in seen_rng:
            continue
        seen_rng.add(r)
        candidates.append((df, r, entry))
        if len(candidates) >= 250:
            break

    print(f"Found {len(candidates)} distinct L6A1 warp RNG seeds (df <= +20f)! Evaluating full BoB replay...", flush=True)
    candidates.sort(key=lambda x: x[0])

    best = (0, 999, 0, None)
    for idx, (df, r_warp, entry) in enumerate(candidates):
        jc.restore_mutable(jp_gen, g, snap_25075)
        for p in entry:
            g.step_game(p)
        for p in trans_pads:
            g.step_game(p)
        if not (sj.level == 9 and sj.area == 1):
            continue
        for p in bob_tail:
            g.step_game(p)
        ep = jc.read_i32(sj.base, sj.A["gObjectPool"] + 114 * jc.OBJECT_SIZE + 0xF4)
        if sj.level == 9 and sj.pos[1] > 4100 and ep == 1:
            if sj.coins > best[0] or (sj.coins == best[0] and df < best[1]) or sj.coins >= 96:
                print(f"  [{idx:3d}] df={df:+3d}f r_warp={r_warp:#06x}: coins={sj.coins:3d} ep={ep} pos=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f})", flush=True)
            if (sj.coins, -df) > (best[0], -best[1]):
                best = (sj.coins, df, r_warp, entry)
                if sj.coins >= 99:
                    out_pads = list(jp_pads[:25075]) + entry + trans_pads + bob_tail
                    jc.save_m64(str(OUT_TOOLS / "v019_7310m_summit_99c_FOUND.m64"), jp_hdr, out_pads)
                    print(f"*** JACKPOT!! SAVED v019_7310m_summit_99c_FOUND.m64: coins={sj.coins} df={df:+d}f len={len(out_pads)} ***", flush=True)
                    if df <= 10:
                        break

    print(f"DONE! Best: coins={best[0]} df={best[1]:+d}f r_warp={best[2]:#06x}", flush=True)
    if best[3] is not None and best[0] > 90:
        out_pads = list(jp_pads[:25075]) + best[3] + trans_pads + bob_tail
        jc.save_m64(str(OUT_TOOLS / "v019_7310m_summit_best_rng.m64"), jp_hdr, out_pads)
        print(f"Saved best RNG summit to v019_7310m_summit_best_rng.m64 (coins={best[0]}, df={best[1]:+d}f)", flush=True)


if __name__ == "__main__":
    main()
