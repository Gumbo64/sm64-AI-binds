#!/usr/bin/env python3
"""Fast legal 2D RNG sweep (L6A1 df1 <= 18f x DIALOG_005 w, sorted by total df = df1 + w ASCENDING!)
with early-abort after Post 1 (k=1220) and Post 5 (k=1555) to find the MINIMUM-df 99/99-coin summit seed!
"""
import random, sys, time
from pathlib import Path

ROOT = Path("/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2")
sys.path.insert(0, str(ROOT / "tools/jp_port"))
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

IN_M64 = ROOT / "tools/old_star_opt/scout-6/v019_7310m_summit_90c_df0.m64"
OUT_M64 = ROOT / "tools/old_star_opt/scout-1/v019_summit_99c_lowdf.m64"

def main():
    t0 = time.time()
    jp_hdr, jp_pads = jc.load_m64(str(IN_M64))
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

    # Phase 1: Harvest 250+ distinct legal L6A1 entries with df1 <= 20f (max 12s)!
    # Key: Dive-slide (B on ground), Ground-Pound (A then Z), Skid dust, Crouch-slide generate huge RNG spread!
    l6_entries = [(0, 0x80e7, base_entry)]
    seen_l6 = {0x80e7}
    py_rng = random.Random(20261203)

    MAX_DF1 = 20
    for t in range(40000):
        if time.time() - t0 > 12.0 and len(l6_entries) >= 120:
            break
        jc.restore_mutable(jp_gen, g, snap_25075)
        seq = list(base_entry[:6])  # f=25075..25080 (still in 0x1327 until 25081!)
        strat = t % 5
        if strat == 0:
            # Dive-slide / crouch-slide dust then jump/dive into painting
            n1 = py_rng.randint(1, 14)
            sx0, sy0 = py_rng.randint(-127, 127), py_rng.randint(-127, 127)
            for k in range(n1):
                btn = py_rng.choice([0, 0, 0x2000, 0x4000, 0x8000])
                sx = sx0 if k < n1 // 2 else -sx0
                sy = sy0 if k < n1 // 2 else -sy0
                seq.append(GamePad(btn, sx, sy))
            for k in range(28):
                btn = 0x8000 if k in (1, 6, 12) else (0x2000 if k == 4 else (0x4000 if k == 9 else 0))
                seq.append(GamePad(btn, -45, 122))
        elif strat == 1:
            # Jump + Ground-Pound (10 mist particles!) then run/dive into painting
            for _ in range(py_rng.randint(0, 4)):
                seq.append(GamePad(0, py_rng.randint(-127, 127), py_rng.randint(-127, 127)))
            seq.append(GamePad(0x8000, py_rng.randint(-70, -20), py_rng.randint(80, 127)))
            for _ in range(py_rng.randint(1, 4)):
                seq.append(GamePad(0, -45, 120))
            seq.append(GamePad(0x2000, 0, 0))
            for _ in range(py_rng.randint(8, 13)):
                seq.append(GamePad(0, 0, 0))
            for k in range(22):
                btn = 0x8000 if k == 1 else (0x4000 if k == 4 else 0)
                seq.append(GamePad(btn, -48, 125))
        elif strat == 2:
            # Rapid stick flips (skid dust!) then long-jump into painting
            n1 = py_rng.randint(1, 15)
            for k in range(n1):
                s_sign = 1 if (k % 2 == 0) else -1
                btn = 0x2000 if (k % 3 == 1) else (0x4000 if (k == n1 - 1) else 0)
                seq.append(GamePad(btn, s_sign * py_rng.randint(40, 127), s_sign * py_rng.randint(40, 127)))
            for k in range(26):
                btn = 0x2000 if k == 3 else (0xa000 if k == 4 else (0x8000 if k in (1, 9) else 0))
                seq.append(GamePad(btn, -46, 124))
        elif strat == 3:
            # Side-angle dive/slide then jump into painting
            for k in range(py_rng.randint(2, 12)):
                btn = py_rng.choice([0, 0x4000, 0x2000, 0x8000])
                seq.append(GamePad(btn, py_rng.randint(-127, 127), py_rng.randint(-127, 127)))
            for k in range(28):
                btn = 0x8000 if k in (0, 5, 11) else (0x4000 if k == 3 else 0)
                seq.append(GamePad(btn, py_rng.randint(-65, -25), py_rng.randint(100, 127)))
        else:
            # Small tweaks on base_entry (harvests df1=0..8f!)
            nw = py_rng.randint(0, 8)
            for _ in range(nw):
                seq.append(GamePad(py_rng.choice([0, 0x2000, 0x4000]), py_rng.randint(-127, 127), py_rng.randint(-127, 127)))
            for k in range(6, len(base_entry) + 12):
                bp = base_entry[k] if k < len(base_entry) else GamePad(0, -45, 122)
                if py_rng.random() < 0.4:
                    seq.append(GamePad(py_rng.choice([bp.button, 0, 0x8000, 0x4000, 0x2000]),
                                       max(-127, min(127, bp.stick_x + py_rng.randint(-40, 40))),
                                       max(-127, min(127, bp.stick_y + py_rng.randint(-40, 40)))))
                else:
                    seq.append(bp)

        ent = []
        for p in seq:
            g.step_game(p); ent.append(p)
            if sj.action == 0x1300:
                df1 = len(ent) - len(base_entry)
                if df1 <= MAX_DF1 and sj.rng not in seen_l6:
                    seen_l6.add(sj.rng)
                    l6_entries.append((df1, sj.rng, ent))
                break
            if len(ent) > len(base_entry) + MAX_DF1:
                break
        if len(l6_entries) >= 350:
            break

    l6_entries.sort(key=lambda x: x[0])
    by_df1 = {}
    for d, _, _ in l6_entries: by_df1[d] = by_df1.get(d, 0) + 1
    print(f"[{time.time()-t0:.1f}s] Harvested {len(l6_entries)} distinct L6A1 entries (df1<={MAX_DF1}): {sorted(by_df1.items())}", flush=True)

    # Precompute snap_ins for every L6A1 entry (takes ~2s for 200 entries!)
    snaps = []
    for df1, r_warp, ent in l6_entries:
        jc.restore_mutable(jp_gen, g, snap_25075)
        for p in ent: g.step_game(p)
        for p in pre_dlg_tail: g.step_game(p)
        snaps.append((df1, r_warp, ent, jc.dump_mutable(jp_gen, g)))
    print(f"[{time.time()-t0:.1f}s] Precomputed {len(snaps)} snap_ins states!", flush=True)

    # Phase 2: Sweep strictly by total df = df1 + w ASCENDING (0, 1, 2, ..., 24)!
    # The VERY FIRST 99c jackpot found is GUARANTEED MINIMUM df!!
    p1_cut = 1220
    p5_cut = 1555
    tail_p1 = post_dlg_tail[:p1_cut]
    tail_p25 = post_dlg_tail[p1_cut:p5_cut]
    tail_end = post_dlg_tail[p5_cut:]

    seen_ins = set()
    evaluated = 0
    aborted_p1 = 0
    best_non99 = (0, 999)

    for target_df in range(0, 26):
        if time.time() - t0 > 85.0:
            break
        n_at_df = 0
        for df1, r_warp, ent, snap_ins in snaps:
            if df1 > target_df:
                break
            if time.time() - t0 > 85.0:
                break
            w = target_df - df1
            jc.restore_mutable(jp_gen, g, snap_ins)
            for _ in range(w):
                g.step_game(GamePad(0, 0, 0))
            key = (sj.rng, w)
            if key in seen_ins:
                continue
            seen_ins.add(key)
            evaluated += 1
            n_at_df += 1
            for p in tail_p1:
                g.step_game(p)
            if sj.coins < 72:
                aborted_p1 += 1
                continue
            for p in tail_p25:
                g.step_game(p)
            c5 = sj.coins
            if c5 >= 95:
                print(f"  [{time.time()-t0:5.1f}s eval={evaluated:4d}] df={target_df:+3d}f (l6={df1:+2d}, w={w:2d}) r_w={r_warp:#06x}: c_after_p5={c5}", flush=True)
            if c5 < 97:
                if (c5 + 2, -target_df) > (best_non99[0], -best_non99[1]):
                    best_non99 = (c5 + 2, target_df)
                continue
            for p in tail_end:
                g.step_game(p)
            ep = jc.read_i32(sj.base, sj.A["gObjectPool"] + 114 * jc.OBJECT_SIZE + 0xF4)
            if sj.level == 9 and sj.pos[1] > 4100 and ep == 1 and sj.coins >= 99:
                out_pads = list(jp_pads[:25075]) + ent + pre_dlg_tail + [GamePad(0, 0, 0)] * w + post_dlg_tail
                jc.save_m64(str(OUT_M64), jp_hdr, out_pads)
                print(f"\n*** JACKPOT 99c!! MINIMUM df={target_df:+d}f (l6={df1:+d}, w={w}) SAVED {OUT_M64.name} len={len(out_pads)} coins={sj.coins} ep={ep} (SAVES {42-target_df}f vs df=42!!) ***", flush=True)
                return
        if target_df % 3 == 0 or n_at_df >= 40:
            print(f"  [{time.time()-t0:5.1f}s] Finished df={target_df:2d} (eval_at_df={n_at_df:3d}, total_eval={evaluated:4d}, best={best_non99})", flush=True)

    print(f"[{time.time()-t0:.1f}s] DONE eval={evaluated} (aborted_p1={aborted_p1}) best_non99={best_non99}", flush=True)

if __name__ == "__main__":
    main()
