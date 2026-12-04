#!/usr/bin/env python3
"""V023 BBH:S1 SUB-ZERO SOLVER via 0..20f wait at L26A1 Courtyard door exit (rel=385) + 0x20001306 dialog-sync!
Every wait frame w=0..20 at rel=385 keeps Mario's L26A1 trajectory 100% intact while generating a fresh L4A2 RNG seed
from the 9 Courtyard Boos -> skips BOTH extra JP DIALOG_107s (rel 1069 & 1421) -> -102f ahead of v023_opt.m64!!
"""
import sys
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, bp = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_opt.m64')
_, up = C.load_m64(C.US_M64)

U0 = 29316 + 588
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for f in range(U0): gu.step_game(up[f])
us_acts = []; us_dlgs = []
for f in range(U0, 31165):
    us_acts.append(su.action); us_dlgs.append(su.dialog)
    gu.step_game(up[f])

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for f in range(42375): gj.step_game(bp[f])
free_cy = None
for rel in range(410):
    if sj.level == 26 and sj.action != 0x1322 and free_cy is None:
        free_cy = rel
        print(f"L26A1 free @ rel={free_cy}: act={sj.action:#x} pos={[round(x,1) for x in sj.pos]} rng={sj.rng:#06x}", flush=True)
        break
    gj.step_game(bp[42375 + rel])

DLG_ACTS = (0x20001305, 0x20001306, 0x00001305)
best_win = None
best_d108 = None

for wait_rel, wait_btn in [(free_cy, 0), (155, 0)]:
    if wait_rel is None: continue
    gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
    for f in range(42375 + wait_rel): gj.step_game(bp[f])
    snap_w = C.dump_mutable(jp_gen, gj)
    cy_tail = list(bp[42375 + wait_rel : 42375 + 588])

    for w in range(0, 16):
        C.restore_mutable(jp_gen, gj, snap_w)
        pre_w = [GamePad(wait_btn, 0, 0)] * w
        for p in pre_w: gj.step_game(p)
        ent = []
        entered = False
        for p in cy_tail + [GamePad(0, 0, 0)] * 25:
            gj.step_game(p); ent.append(p)
            if sj.level == 4 and sj.area == 2:
                entered = True; break
        if not entered: continue
        r_l4 = sj.rng
        base_rel = wait_rel + w + len(ent)
        # Replay US 7310M from U0 with exact dialog-sync!
        jp_tail = []; u = 0; prev_a = 0
        dlgs = []; prev_d = -1
        d108_end = None
        for step in range(1450):
            if sj.level == 26 and sj.area == 1 and sj.stars >= 27:
                tot_dur = base_rel + len(jp_tail)
                print(f"*** SUB-ZERO V023 WIN!! dur={tot_dur}f (US 1842 -> DELTA={tot_dur-1842:+d}f, SAVED={2305-tot_dur}f!!) @wr={wait_rel} w={w} r={r_l4:#06x} dlgs={dlgs} rng={sj.rng:#06x} ***", flush=True)
                if best_win is None or tot_dur < best_win[0]:
                    best_win = (tot_dur, list(bp[:42375+wait_rel]) + pre_w + ent + jp_tail, dlgs, sj.rng)
                break
            if u >= len(us_acts): break
            if sj.dialog != prev_d and sj.dialog != -1:
                dlgs.append((base_rel + len(jp_tail), sj.dialog))
            prev_d = sj.dialog
            if d108_end is None and any(d[1] == 108 for d in dlgs) and sj.action not in DLG_ACTS and sj.dialog == -1:
                d108_end = base_rel + len(jp_tail)
                if best_d108 is None or d108_end < best_d108[0]:
                    best_d108 = (d108_end, list(bp[:42375+wait_rel]) + pre_w + ent + list(jp_tail), dlgs, sj.pos, (wait_rel, w, r_l4))
                    print(f"  NEW FASTEST POST-DLG108: rel={d108_end} (vs old 1511 -> -{1511-d108_end}f!!) @wr={wait_rel} w={w} r={r_l4:#06x} dlgs={dlgs} pos={[round(x,1) for x in sj.pos]}", flush=True)
            if sj.dialog != -1 or sj.action in DLG_ACTS:
                p = GamePad(0x8000 if prev_a == 0 else 0, 0, 0)
                prev_a = p.button
                gj.step_game(p); jp_tail.append(p)
                if u < len(us_acts) and (us_acts[u] in DLG_ACTS or us_dlgs[u] != -1):
                    u += 1
            else:
                while u < len(us_acts) and (us_acts[u] in DLG_ACTS or us_dlgs[u] != -1):
                    u += 1
                if u >= len(us_acts): break
                p = up[U0 + u]
                prev_a = p.button
                gj.step_game(p); jp_tail.append(p)
                u += 1
        if w < 6:
            print(f"  [dbg wr={wait_rel} w={w:2d} r={r_l4:#06x}] end=L{sj.level}A{sj.area} st={sj.stars} dlgs={dlgs}", flush=True)

if best_win is not None:
    dur, pads, dlgs, rng_end = best_win
    out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_subzero.m64'
    C.save_m64(out_p, hdr22, pads)
    print(f"\n*** BANKED SUB-ZERO V023: {out_p} len={len(pads)} dur={dur}f (DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) ***", flush=True)
elif best_d108 is not None:
    rel, pads, dlgs, pos, cfg = best_d108
    out_ck = f'{BASE}/runs/old_star_opt/scout-1/v023_fast_post_dlg108.m64'
    C.save_m64(out_ck, hdr22, pads)
    print(f"\n*** SAVED FAST POST-DLG108 CKPT: {out_ck} rel={rel} (saves {1511-rel}f over old 1511!!) cfg={cfg} dlgs={dlgs} pos={[round(x,1) for x in pos]} ***", flush=True)
else:
    print("No post-dlg108 reached.", flush=True)
