#!/usr/bin/env python3
"""Deep legal 2D RNG sweep (L6A1 entry df1<=18f x DIALOG_005 wait df2<=28f, total df<=30f!)
on v019_7310m_summit_99c.m64 to hit >=99/99 coins at Summit (ep=1, dp=0.005u)!
Uses fast pre-screening up to Post 5 (1750f) and full check to Summit whenever coins_after_post5 >= 96!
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
    ins_f = 25397
    for f in range(25075):
        g.step_game(jp_pads[f])
    snap_25075 = jc.dump_mutable(jp_gen, g)

    base_entry = list(jp_pads[25075 : warp_f + 1])
    pre_dlg_tail = list(jp_pads[warp_f + 1 : ins_f])
    post_dlg_tail = list(jp_pads[ins_f:])

    # Harvest as many distinct L6A1 warp RNG seeds as possible with df1 <= +16f!
    # In L6A1: walking, turning/skidding, diving (B), crouch-sliding (Z), ground-pounding (A then Z) burn 0..100+ RNG calls!
    l6_entries = [(0, 0x80e7, base_entry)]
    seen_l6 = {0x80e7}
    py_rng = random.Random(2026)

    for t in range(15000):
        jc.restore_mutable(jp_gen, g, snap_25075)
        seq = list(base_entry[:5])
        strat = t % 5
        if strat == 0:
            # Dive-slide / crouch-slide in place then run/jump into painting
            n1 = py_rng.randint(1, 14)
            sx0, sy0 = py_rng.randint(-127, 127), py_rng.randint(-127, 127)
            for k in range(n1):
                btn = py_rng.choice([0, 0, 0x2000, 0x4000, 0x8000])
                sx = sx0 if k < n1 // 2 else -sx0
                sy = sy0 if k < n1 // 2 else -sy0
                seq.append(GamePad(btn, sx, sy))
            for k in range(24):
                btn = 0x8000 if k in (2, 8) else (0x2000 if k == 5 else 0)
                seq.append(GamePad(btn, -45, 120))
        elif strat == 1:
            # Jump + Ground-pound + jump into painting (ground pound spawns 10 mist particles = huge RNG spread!)
            n_pre = py_rng.randint(0, 6)
            for _ in range(n_pre):
                seq.append(GamePad(0, py_rng.randint(-127, 127), py_rng.randint(-127, 127)))
            seq.append(GamePad(0x8000, -45, 120))
            for _ in range(py_rng.randint(2, 6)):
                seq.append(GamePad(0, -45, 120))
            seq.append(GamePad(0x2000, 0, 0))  # ground pound!
            for _ in range(py_rng.randint(8, 16)):
                seq.append(GamePad(0, 0, 0))
            for k in range(20):
                btn = 0x8000 if k == 2 else (0x4000 if k == 5 else 0)
                seq.append(GamePad(btn, -48, 122))
        elif strat == 2:
            # Rapidly flip stick direction (skid/turn-around dust!) then dive into painting
            n1 = py_rng.randint(2, 14)
            for k in range(n1):
                s_sign = 1 if (k % 3 == 0) else -1
                btn = 0x2000 if (k % 4 == 2) else (0x4000 if (k == n1 - 1) else 0)
                seq.append(GamePad(btn, s_sign * py_rng.randint(40, 127), s_sign * py_rng.randint(40, 127)))
            for k in range(24):
                btn = 0x8000 if k == 1 else (0x2000 if k == 6 else 0)
                seq.append(GamePad(btn, -45, 120))
        elif strat == 3:
            # Small tweaks on base_entry + random wait 0..10
            nw = py_rng.randint(0, 10)
            seq = [GamePad(0, 0, 0)] * nw + list(base_entry[:5])
            for k in range(26):
                btn = py_rng.choice([0, 0, 0, 0x8000, 0x4000, 0x2000])
                seq.append(GamePad(btn, py_rng.randint(-85, -15), py_rng.randint(70, 127)))
        else:
            # Walk back & forth then long jump into painting
            n1 = py_rng.randint(1, 10)
            for k in range(n1):
                seq.append(GamePad(0, 50, -100))
            for k in range(26):
                btn = 0x2000 if k == 4 else (0x8000 if k == 5 else 0)
                seq.append(GamePad(btn, -48, 120))

        ent = []
        for p in seq:
            g.step_game(p); ent.append(p)
            if sj.action == 0x1300:
                df1 = len(ent) - len(base_entry)
                if df1 <= 16 and sj.rng not in seen_l6:
                    seen_l6.add(sj.rng)
                    l6_entries.append((df1, sj.rng, ent))
                break
            if len(ent) > len(base_entry) + 16:
                break
        if len(l6_entries) >= 80:
            break

    l6_entries.sort(key=lambda x: x[0])
    print(f"Harvested {len(l6_entries)} distinct legal L6A1 entries (df1 <= +16f)!", flush=True)

    best = (0, 999, None)
    seen_ins = set()
    evaluated = 0
    for df1, r_warp, ent in l6_entries:
        jc.restore_mutable(jp_gen, g, snap_25075)
        for p in ent: g.step_game(p)
        for p in pre_dlg_tail: g.step_game(p)
        snap_ins = jc.dump_mutable(jp_gen, g)

        max_w = 28 - df1
        for w in range(0, max_w + 1):
            jc.restore_mutable(jp_gen, g, snap_ins)
            for _ in range(w):
                g.step_game(GamePad(0, 0, 0))
            key = (sj.rng, w)
            if key in seen_ins:
                continue
            seen_ins.add(key)
            evaluated += 1
            # Full replay to summit!
            for p in post_dlg_tail:
                g.step_game(p)
            ep = jc.read_i32(sj.base, sj.A["gObjectPool"] + 114 * jc.OBJECT_SIZE + 0xF4)
            df = df1 + w
            if sj.level == 9 and sj.pos[1] > 4100 and ep == 1:
                if sj.coins >= 97 or (sj.coins, -df) > (best[0], -best[1]):
                    print(f"  [eval={evaluated:4d}] df={df:+3d}f (l6={df1:+2d}, dlg_w={w:2d}) r_w={r_warp:#06x}: coins={sj.coins:3d} ep={ep} pos=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f})", flush=True)
                if (sj.coins, -df) > (best[0], -best[1]):
                    best = (sj.coins, df, (ent, w))
                    out_pads = list(jp_pads[:25075]) + ent + pre_dlg_tail + [GamePad(0, 0, 0)] * w + post_dlg_tail
                    jc.save_m64(str(OUT_TOOLS / "v019_7310m_summit_best_legal.m64"), jp_hdr, out_pads)
                if sj.coins >= 99:
                    out_pads = list(jp_pads[:25075]) + ent + pre_dlg_tail + [GamePad(0, 0, 0)] * w + post_dlg_tail
                    out_p = OUT_TOOLS / "v019_7310m_summit_99c_LEGAL.m64"
                    jc.save_m64(str(out_p), jp_hdr, out_pads)
                    print(f"\n*** JACKPOT 99c!! SAVED {out_p.name}: coins={sj.coins} df={df:+d}f len={len(out_pads)} ***", flush=True)
                    return

    print(f"DONE (evaluated={evaluated})! Best: coins={best[0]} df={best[1]:+d}f", flush=True)


if __name__ == "__main__":
    main()
