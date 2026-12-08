#!/usr/bin/env python3
"""True 2D legal RNG sweep:
  (1) L6A1 painting-entry RNG burns (df1 in 0..10f)
  (2) L9A1 pre-Koopa wait at f=25253 (ACT_IDLE right after landing in BoB, BEFORE talking to Koopa!)
      -> TIME IS NOT STOPPED! Bob-ombs/butterflies/Koopa advance gRandomSeed by arbitrary steps every frame,
         Mario stays at exact (-6525.1, 0.0, 6431.1), and Koopa doesn't start racing until DIALOG_005 closes!
Total df = df1 + w <= +28f (strictly <= +30f target!).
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

    warp_f = 25098
    # Find exact frame in L9A1 right after landing when Mario finishes ACT_SPAWN_NO_SPIN_LANDING (0x1325)
    for f in range(25265):
        g.step_game(jp_pads[f])
        if 25245 <= f <= 25260:
            print(f"  L9A1 f={f}: act={sj.action:#x} rng={sj.rng:#06x} pos=({sj.pos[0]:.1f},{sj.pos[1]:.1f},{sj.pos[2]:.1f}) s=({jp_pads[f].stick_x},{jp_pads[f].stick_y})", flush=True)

    # Insert wait right at f=25259 (Mario is in ACT_IDLE 0xc400201, spawn animation + camera 100% done!)
    wait_f = 25259

    # Harvest distinct L6A1 entries (df1 <= +10f)
    g = jp_gen.create_game(); sj = jc.FastState(g, jc.JP)
    for f in range(25075): g.step_game(jp_pads[f])
    snap_25075 = jc.dump_mutable(jp_gen, g)
    base_entry = list(jp_pads[25075 : warp_f + 1])

    l6_entries = [(0, 0x80e7, base_entry)]
    seen_l6 = {0x80e7}
    py_rng = random.Random(2026)
    for t in range(5000):
        jc.restore_mutable(jp_gen, g, snap_25075)
        seq = list(base_entry[:5])
        strat = t % 4
        if strat == 0:
            jf = t % 12
            for k in range(26):
                btn = 0x8000 if k == jf else (0x4000 if (t % 24 >= 12 and k == jf + 3) else 0)
                seq.append(GamePad(btn, -45, 120))
        elif strat == 1:
            n1 = py_rng.randint(1, 10)
            for k in range(n1):
                seq.append(GamePad(py_rng.choice([0, 0x2000, 0x4000, 0x8000]), py_rng.randint(-127, 127), py_rng.randint(-127, 127)))
            for k in range(24):
                seq.append(GamePad(0x8000 if k == 2 else 0, -45, 120))
        elif strat == 2:
            nw = py_rng.randint(0, 8)
            seq = [GamePad(0, 0, 0)] * nw + list(base_entry[:5])
            for k in range(24):
                seq.append(GamePad(py_rng.choice([0, 0, 0, 0x2000, 0x8000]), py_rng.randint(-75, -20), py_rng.randint(80, 127)))
        else:
            for k in range(py_rng.randint(1, 6)):
                seq.append(GamePad(0, 50, -100))
            for k in range(24):
                seq.append(GamePad(0x2000 if k == 4 else (0x8000 if k == 5 else 0), -48, 120))
        ent = []
        for p in seq:
            g.step_game(p); ent.append(p)
            if sj.action == 0x1300:
                df1 = len(ent) - len(base_entry)
                if df1 <= 10 and sj.rng not in seen_l6:
                    seen_l6.add(sj.rng)
                    l6_entries.append((df1, sj.rng, ent))
                break
            if len(ent) > len(base_entry) + 10:
                break
    l6_entries.sort(key=lambda x: x[0])
    print(f"Harvested {len(l6_entries)} distinct L6A1 entries (df1<=10f)", flush=True)

    pre_wait_tail = list(jp_pads[warp_f + 1 : wait_f])
    post_wait_tail = list(jp_pads[wait_f:])

    best = (0, 999, None)
    seen_rng_at_wait = set()
    evals = 0
    for df1, r_w, ent in l6_entries:
        jc.restore_mutable(jp_gen, g, snap_25075)
        for p in ent: g.step_game(p)
        for p in pre_wait_tail: g.step_game(p)
        snap_w = jc.dump_mutable(jp_gen, g)

        max_w = 28 - df1
        for w in range(0, max_w + 1):
            jc.restore_mutable(jp_gen, g, snap_w)
            for _ in range(w):
                g.step_game(GamePad(0, 0, 0))
            r_post = sj.rng
            if r_post in seen_rng_at_wait:
                continue
            seen_rng_at_wait.add(r_post)
            evals += 1
            for p in post_wait_tail:
                g.step_game(p)
            ep = jc.read_i32(sj.base, sj.A["gObjectPool"] + 114 * jc.OBJECT_SIZE + 0xF4)
            df = df1 + w
            if sj.level == 9 and sj.pos[1] > 4100 and ep == 1:
                if sj.coins >= 97 or (sj.coins, -df) > (best[0], -best[1]):
                    print(f"  [eval={evals:4d}] df={df:+3d}f (l6={df1:+2d}, w={w:2d}) r_post={r_post:#06x}: coins={sj.coins:3d} ep={ep} pos=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f})", flush=True)
                if (sj.coins, -df) > (best[0], -best[1]):
                    best = (sj.coins, df, (ent, w))
                    out_pads = list(jp_pads[:25075]) + ent + pre_wait_tail + [GamePad(0, 0, 0)] * w + post_wait_tail
                    jc.save_m64(str(OUT_TOOLS / "v019_7310m_summit_best_l9.m64"), jp_hdr, out_pads)
                if sj.coins >= 99:
                    out_pads = list(jp_pads[:25075]) + ent + pre_wait_tail + [GamePad(0, 0, 0)] * w + post_wait_tail
                    out_p = OUT_TOOLS / "v019_7310m_summit_99c_LEGAL.m64"
                    jc.save_m64(str(out_p), jp_hdr, out_pads)
                    print(f"\n*** JACKPOT 99c!! SAVED {out_p.name}: coins={sj.coins} df={df:+d}f len={len(out_pads)} ***", flush=True)
                    return
            elif evals <= 5:
                print(f"  [dbg eval={evals}] df={df:+3d}f (l6={df1:+2d}, w={w:2d}): lv={sj.level} c={sj.coins} ep={ep} pos=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f})", flush=True)

    print(f"DONE (evals={evals}, distinct_rngs={len(seen_rng_at_wait)})! Best: coins={best[0]} df={best[1]:+d}f", flush=True)


if __name__ == "__main__":
    main()
