#!/usr/bin/env python3
"""Sweep L6A1 entries (df1<=12f) x DIALOG_005 waits (dlg_w in 0..55, total df<=55f) to find
99/99 coins (or 98/99 coins) at Summit (ep=1, dp=0.005u) on v019_7310m_summit_99c.m64!
Stops immediately on the first 99/99 hit (or saves best 98/99 and 97/99)!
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

    # Harvest distinct L6A1 entries (df1 <= +14f)
    l6_entries = [(0, 0x80e7, base_entry)]
    seen_l6 = {0x80e7}
    py_rng = random.Random(2026)
    for t in range(12000):
        jc.restore_mutable(jp_gen, g, snap_25075)
        seq = list(base_entry[:5])
        strat = t % 5
        if strat == 0:
            n1 = py_rng.randint(1, 12)
            sx0, sy0 = py_rng.randint(-127, 127), py_rng.randint(-127, 127)
            for k in range(n1):
                btn = py_rng.choice([0, 0, 0x2000, 0x4000, 0x8000])
                seq.append(GamePad(btn, sx0 if k < n1 // 2 else -sx0, sy0 if k < n1 // 2 else -sy0))
            for k in range(24):
                seq.append(GamePad(0x8000 if k in (2, 8) else (0x2000 if k == 5 else 0), -45, 120))
        elif strat == 1:
            for _ in range(py_rng.randint(0, 5)):
                seq.append(GamePad(0, py_rng.randint(-127, 127), py_rng.randint(-127, 127)))
            seq.append(GamePad(0x8000, -45, 120))
            for _ in range(py_rng.randint(2, 5)):
                seq.append(GamePad(0, -45, 120))
            seq.append(GamePad(0x2000, 0, 0))
            for _ in range(py_rng.randint(8, 14)):
                seq.append(GamePad(0, 0, 0))
            for k in range(20):
                seq.append(GamePad(0x8000 if k == 2 else (0x4000 if k == 5 else 0), -48, 122))
        elif strat == 2:
            n1 = py_rng.randint(2, 12)
            for k in range(n1):
                s_sign = 1 if (k % 3 == 0) else -1
                seq.append(GamePad(0x2000 if (k % 4 == 2) else 0, s_sign * py_rng.randint(40, 127), s_sign * py_rng.randint(40, 127)))
            for k in range(24):
                seq.append(GamePad(0x8000 if k == 1 else (0x2000 if k == 6 else 0), -45, 120))
        elif strat == 3:
            nw = py_rng.randint(0, 8)
            seq = [GamePad(0, 0, 0)] * nw + list(base_entry[:5])
            for k in range(24):
                seq.append(GamePad(py_rng.choice([0, 0, 0, 0x8000, 0x4000, 0x2000]), py_rng.randint(-85, -15), py_rng.randint(70, 127)))
        else:
            for k in range(py_rng.randint(1, 8)):
                seq.append(GamePad(0, 50, -100))
            for k in range(24):
                seq.append(GamePad(0x2000 if k == 4 else (0x8000 if k == 5 else 0), -48, 120))
        ent = []
        for p in seq:
            g.step_game(p); ent.append(p)
            if sj.action == 0x1300:
                df1 = len(ent) - len(base_entry)
                if df1 <= 14 and sj.rng not in seen_l6:
                    seen_l6.add(sj.rng)
                    l6_entries.append((df1, sj.rng, ent))
                break
            if len(ent) > len(base_entry) + 14:
                break
    l6_entries.sort(key=lambda x: x[0])
    print(f"Harvested {len(l6_entries)} distinct L6A1 entries (df1<=14f)!", flush=True)

    best = (0, 999, None)
    evals = 0
    for df1, r_w, ent in l6_entries:
        jc.restore_mutable(jp_gen, g, snap_25075)
        for p in ent: g.step_game(p)
        for p in pre_dlg_tail: g.step_game(p)
        snap_ins = jc.dump_mutable(jp_gen, g)

        for w in range(0, 56):
            df = df1 + w
            if df > 56:
                break
            jc.restore_mutable(jp_gen, g, snap_ins)
            for _ in range(w):
                g.step_game(GamePad(0, 0, 0))
            evals += 1
            for p in post_dlg_tail:
                g.step_game(p)
            ep = jc.read_i32(sj.base, sj.A["gObjectPool"] + 114 * jc.OBJECT_SIZE + 0xF4)
            if sj.level == 9 and sj.pos[1] > 4100 and ep == 1:
                if sj.coins >= 97 or (sj.coins, -df) > (best[0], -best[1]):
                    print(f"  [eval={evals:4d}] df={df:+3d}f (l6={df1:+2d}, w={w:2d}) r_w={r_w:#06x}: coins={sj.coins:3d} ep={ep}", flush=True)
                if (sj.coins, -df) > (best[0], -best[1]):
                    best = (sj.coins, df, (ent, w))
                    out_pads = list(jp_pads[:25075]) + ent + pre_dlg_tail + [GamePad(0, 0, 0)] * w + post_dlg_tail
                    jc.save_m64(str(OUT_TOOLS / f"v019_7310m_summit_{sj.coins}c_df{df}.m64"), jp_hdr, out_pads)
                if sj.coins >= 99:
                    out_pads = list(jp_pads[:25075]) + ent + pre_dlg_tail + [GamePad(0, 0, 0)] * w + post_dlg_tail
                    jc.save_m64(str(OUT_TOOLS / "v019_7310m_summit_99c_LEGAL.m64"), jp_hdr, out_pads)
                    print(f"\n*** JACKPOT {sj.coins}c!! df={df:+d}f len={len(out_pads)} ***", flush=True)
                    return

    print(f"DONE (evals={evals})! Best: coins={best[0]} df={best[1]:+d}f", flush=True)


if __name__ == "__main__":
    main()
