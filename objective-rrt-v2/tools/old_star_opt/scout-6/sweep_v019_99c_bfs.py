#!/usr/bin/env python3
"""BFS-by-df (df = 0, 1, 2, ..., 41!) legal RNG sweep across ALL reachable L6A1 entries (df1 <= 20f)
x DIALOG_005 waits (w >= 0, df1 + w == df) to find the MINIMUM-df 99/99-coin Summit seed (< 42f)!
Also tests splitting w across all 5 DIALOG_005 A-presses? No, DIALOG_005 pauses objects so total w is what matters.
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

    # Harvest as many distinct L6A1 entries as possible with df1 <= +22f (using GP/dive/skid/walk)!
    l6_entries = [(0, 0x80e7, base_entry)]
    seen_l6 = {0x80e7}
    py_rng = random.Random(777)
    for t in range(18000):
        jc.restore_mutable(jp_gen, g, snap_25075)
        seq = list(base_entry[:5])
        strat = t % 6
        if strat == 0:
            n1 = py_rng.randint(1, 18)
            sx0, sy0 = py_rng.randint(-127, 127), py_rng.randint(-127, 127)
            for k in range(n1):
                btn = py_rng.choice([0, 0, 0x2000, 0x4000, 0x8000])
                seq.append(GamePad(btn, sx0 if k < n1 // 2 else -sx0, sy0 if k < n1 // 2 else -sy0))
            for k in range(24):
                seq.append(GamePad(0x8000 if k in (2, 8) else (0x2000 if k == 5 else 0), -45, 120))
        elif strat == 1:
            # Ground pound burst (30-40 RNG calls!)
            for _ in range(py_rng.randint(0, 6)):
                seq.append(GamePad(0, py_rng.randint(-127, 127), py_rng.randint(-127, 127)))
            seq.append(GamePad(0x8000, -45, 120))
            for _ in range(py_rng.randint(1, 4)):
                seq.append(GamePad(0, -45, 120))
            seq.append(GamePad(0x2000, 0, 0))
            for _ in range(py_rng.randint(8, 13)):
                seq.append(GamePad(0, 0, 0))
            for k in range(22):
                seq.append(GamePad(0x8000 if k == 2 else (0x4000 if k == 5 else 0), -48, 122))
        elif strat == 2:
            # Rapid skid/turn-around dust!
            n1 = py_rng.randint(2, 16)
            for k in range(n1):
                s_sign = 1 if (k % 3 == 0) else -1
                seq.append(GamePad(0x2000 if (k % 4 == 2) else 0, s_sign * py_rng.randint(40, 127), s_sign * py_rng.randint(40, 127)))
            for k in range(24):
                seq.append(GamePad(0x8000 if k == 1 else (0x2000 if k == 6 else 0), -45, 120))
        elif strat == 3:
            # Crouch-slide back & forth
            for k in range(py_rng.randint(2, 14)):
                seq.append(GamePad(0x2000 if (k % 2 == 0) else 0, py_rng.randint(-127, 127), py_rng.randint(-127, 127)))
            for k in range(24):
                seq.append(GamePad(0x8000 if k == 3 else 0, -48, 122))
        elif strat == 4:
            # Dive + dive-roll dust
            seq.append(GamePad(0x4000, py_rng.randint(-127, 127), py_rng.randint(-127, 127)))
            for k in range(py_rng.randint(4, 14)):
                seq.append(GamePad(0x8000 if k == 6 else 0, -48, 122))
            for k in range(24):
                seq.append(GamePad(0x8000 if k == 2 else (0x2000 if k == 5 else 0), -48, 122))
        else:
            nw = py_rng.randint(0, 12)
            seq = [GamePad(0, 0, 0)] * nw + list(base_entry[:5])
            for k in range(26):
                seq.append(GamePad(py_rng.choice([0, 0, 0, 0x8000, 0x4000, 0x2000]), py_rng.randint(-85, -15), py_rng.randint(70, 127)))
        ent = []
        for p in seq:
            g.step_game(p); ent.append(p)
            if sj.action == 0x1300:
                df1 = len(ent) - len(base_entry)
                if df1 <= 22 and sj.rng not in seen_l6:
                    seen_l6.add(sj.rng)
                    l6_entries.append((df1, sj.rng, ent))
                break
            if len(ent) > len(base_entry) + 22:
                break
    l6_entries.sort(key=lambda x: x[0])
    print(f"Harvested {len(l6_entries)} distinct L6A1 entries (df1<=22f): {[(d, hex(r)) for d,r,_ in l6_entries[:20]]}", flush=True)

    # Precompute snapshots at ins_f for each L6A1 entry!
    snaps = []
    for df1, r_w, ent in l6_entries:
        jc.restore_mutable(jp_gen, g, snap_25075)
        for p in ent: g.step_game(p)
        for p in pre_dlg_tail: g.step_game(p)
        snaps.append((df1, r_w, ent, jc.dump_mutable(jp_gen, g)))

    # Strict BFS over total df = 0, 1, 2, ..., 41!
    evals = 0
    best = (0, 999)
    for target_df in range(0, 42):
        for df1, r_w, ent, snap_ins in snaps:
            w = target_df - df1
            if w < 0:
                continue
            jc.restore_mutable(jp_gen, g, snap_ins)
            for _ in range(w):
                g.step_game(GamePad(0, 0, 0))
            evals += 1
            for p in post_dlg_tail:
                g.step_game(p)
            ep = jc.read_i32(sj.base, sj.A["gObjectPool"] + 114 * jc.OBJECT_SIZE + 0xF4)
            if sj.level == 9 and sj.pos[1] > 4100 and ep == 1:
                if sj.coins >= 98 or (sj.coins, -target_df) > (best[0], -best[1]):
                    print(f"  [eval={evals:4d}] df={target_df:+3d}f (l6={df1:+2d}, w={w:2d}) r_w={r_w:#06x}: coins={sj.coins:3d} ep={ep}", flush=True)
                if (sj.coins, -target_df) > (best[0], -best[1]):
                    best = (sj.coins, target_df)
                if sj.coins >= 99:
                    out_pads = list(jp_pads[:25075]) + ent + pre_dlg_tail + [GamePad(0, 0, 0)] * w + post_dlg_tail
                    out_p = OUT_TOOLS / f"v019_7310m_summit_99c_df{target_df}.m64"
                    jc.save_m64(str(out_p), jp_hdr, out_pads)
                    print(f"\n*** NEW MIN-DF JACKPOT {sj.coins}c!! df={target_df:+d}f len={len(out_pads)} saved to {out_p.name} ***", flush=True)
                    return

    print(f"DONE (evals={evals}, df<42)! Best<42: coins={best[0]} df={best[1]:+d}f (keep df=+42f 99c!)", flush=True)


if __name__ == "__main__":
    main()
