#!/usr/bin/env python3
"""Test 2D legal RNG-seed grid:
  (1) L6A1 painting-entry dust burns (df1 in 0..8f)
  (2) DIALOG_005 close delay (df2 in 0..22f, ZERO Koopa race loss!)
Total extra frames df = df1 + df2 <= 28f (strictly <= +30f per #198!).
Replays v019_7310m_summit_99c.m64 verbatim to Summit (j=27,249+df) looking for coins >= 99 (or 98 + Summit Bob-omb)!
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

    # Find exact warp_f, spawn_f, and DIALOG_005 close frame!
    for f in range(25075):
        g.step_game(jp_pads[f])
    snap_25075 = jc.dump_mutable(jp_gen, g)

    warp_f = spawn_f = dlg_open_f = dlg_close_f = None
    prev_dlg = -1
    for f in range(25075, 25550):
        g.step_game(jp_pads[f])
        if warp_f is None and sj.action == 0x1300:
            warp_f = f
        if spawn_f is None and sj.level == 9 and sj.area == 1:
            spawn_f = f
        if dlg_open_f is None and sj.dialog == 5:
            dlg_open_f = f
        if prev_dlg == 5 and sj.dialog == -1 and dlg_close_f is None:
            dlg_close_f = f
        prev_dlg = sj.dialog
    print(f"warp_f={warp_f} spawn_f={spawn_f} dlg_open_f={dlg_open_f} dlg_close_f={dlg_close_f}", flush=True)

    # Find the last A/B press that closes DIALOG_005 (around dlg_close_f - 10..dlg_close_f)
    # Actually while sj.dialog == 5 and NOT yet closing (e.g. dlg_open_f + 30), inserting idle frames GamePad(0,0,0)
    # holds the dialog open for w extra frames cleanly!
    # Check what pads are around dlg_open_f..dlg_close_f
    for f in range(dlg_open_f, dlg_close_f + 3):
        if jp_pads[f].button != 0:
            print(f"  dlg btn f={f}: btn={jp_pads[f].button:#06x} s=({jp_pads[f].stick_x},{jp_pads[f].stick_y})", flush=True)

    # First collect ~20 distinct legal L6A1 entries (df1 <= +10f)
    base_entry = list(jp_pads[25075 : warp_f + 1])
    l6_entries = [(0, 0x80e7, base_entry)]
    seen_l6 = {0x80e7}
    py_rng = random.Random(99)
    for t in range(4000):
        jc.restore_mutable(jp_gen, g, snap_25075)
        seq = list(base_entry[:5])
        if t < 60:
            jf = t % 12
            for k in range(28):
                btn = 0x8000 if k == jf else (0x4000 if (t >= 24 and k == jf + 3) else 0)
                seq.append(GamePad(btn, -45, 120))
        else:
            n_pre = py_rng.randint(0, 10)
            for _ in range(n_pre):
                seq.append(GamePad(py_rng.choice([0, 0x8000, 0x4000, 0x2000]), py_rng.randint(-127, 127), py_rng.randint(-127, 127)))
            for _ in range(22):
                seq.append(GamePad(py_rng.choice([0, 0, 0, 0x2000, 0x8000]), py_rng.randint(-70, -25), py_rng.randint(90, 127)))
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
    print(f"Collected {len(l6_entries)} distinct legal L6A1 entries (df1 <= +10f): {[(d, hex(r)) for d,r,_ in l6_entries]}", flush=True)

    # Insertion point inside DIALOG_005: right before the FIRST button press that dismisses dialog page / closes dialog!
    # Find last button press before dlg_close_f!
    btn_fs = [f for f in range(dlg_open_f + 10, dlg_close_f) if jp_pads[f].button != 0]
    ins_f = btn_fs[-1] if btn_fs else (dlg_close_f - 2)
    print(f"Dialog insert point: ins_f={ins_f} (dlg_open={dlg_open_f}, dlg_close={dlg_close_f})", flush=True)

    pre_dlg_tail = list(jp_pads[warp_f + 1 : ins_f])
    post_dlg_tail = list(jp_pads[ins_f:])

    best = (0, 999, None)
    seen_post_dlg_rng = set()
    for df1, r_warp, ent in l6_entries:
        # Advance once to ins_f!
        jc.restore_mutable(jp_gen, g, snap_25075)
        for p in ent: g.step_game(p)
        for p in pre_dlg_tail: g.step_game(p)
        snap_ins = jc.dump_mutable(jp_gen, g)

        max_w = 26 - df1
        for w in range(0, max_w + 1):
            jc.restore_mutable(jp_gen, g, snap_ins)
            for _ in range(w):
                g.step_game(GamePad(0, 0, 0))
            r_ins = sj.rng
            if (r_ins, w) in seen_post_dlg_rng:
                continue
            seen_post_dlg_rng.add((r_ins, w))
            for p in post_dlg_tail:
                g.step_game(p)
            ep = jc.read_i32(sj.base, sj.A["gObjectPool"] + 114 * jc.OBJECT_SIZE + 0xF4)
            df = df1 + w
            if sj.level == 9 and sj.pos[1] > 4100 and ep == 1:
                if sj.coins >= 95 or (sj.coins, -df) > (best[0], -best[1]):
                    print(f"  df={df:+3d}f (l6={df1:+d}, dlg_w={w:2d}) r_w={r_warp:#06x} r_ins={r_ins:#06x}: coins={sj.coins:3d} ep={ep} pos=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f})", flush=True)
                if (sj.coins, -df) > (best[0], -best[1]):
                    best = (sj.coins, df, (ent, w))
                if sj.coins >= 99:
                    out_pads = list(jp_pads[:25075]) + ent + pre_dlg_tail + [GamePad(0, 0, 0)] * w + post_dlg_tail
                    out_p = OUT_TOOLS / "v019_7310m_summit_99c_LEGAL.m64"
                    jc.save_m64(str(out_p), jp_hdr, out_pads)
                    print(f"\n*** JACKPOT!! SAVED {out_p.name}: coins={sj.coins} df={df:+d}f len={len(out_pads)} ***", flush=True)
                    if df <= 15:
                        return
            elif w <= 2 and df1 == 0:
                print(f"  [dbg] df={df:+3d}f (dlg_w={w}): lv={sj.level} c={sj.coins} ep={ep} pos=({sj.pos[0]:6.1f},{sj.pos[1]:6.1f},{sj.pos[2]:6.1f})", flush=True)

    print(f"DONE! Best: coins={best[0]} df={best[1]:+d}f", flush=True)
    if best[2] is not None:
        ent, w = best[2]
        out_pads = list(jp_pads[:25075]) + ent + pre_dlg_tail + [GamePad(0, 0, 0)] * w + post_dlg_tail
        jc.save_m64(str(OUT_TOOLS / "v019_7310m_summit_best_legal.m64"), jp_hdr, out_pads)
        print(f"Saved v019_7310m_summit_best_legal.m64: coins={best[0]} df={best[1]:+d}f len={len(out_pads)}", flush=True)


if __name__ == "__main__":
    main()
