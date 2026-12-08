#!/usr/bin/env python3
"""V023 BBH:S1 SUB-ZERO SOLVER via L6A1 Courtyard-Door RNG seed (0..4f cost!) + exact bp[340..1051] + US 7310M u=30376..31158!
1. Perturb L6A1 (rel=160..315) before Courtyard door (rel=340) -> 30+ distinct legal L26A1 warp RNG seeds (df <= 4f!).
2. Replay EXACT bp[340..1035] (L26A1 Courtyard -> L4A2 -> DIALOG_098 -> DIALOG_107 #1) — 0.000u drift because L26A1 warp resets pos!
3. On ~50% of seeds, Boo #3 SKIPS DIALOG_107! Mario becomes free at rel=1051 (9f AHEAD of US 1060!) at exact [-631.4, 512.0, 102.9]!
4. Feed US 7310M u=29316+1060..31158 with dialog-sync on DIALOG_107 #2 + DIALOG_108 ->
   either DIRECT SUB-ZERO ~1,806f (-36f, SAVING 499f!!) OR fast post-DIALOG_108 @ rel~1410 (-101f -> ~1,896f, SAVING 409f!!)!
"""
import sys, random
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, bp = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_opt.m64')
_, up = C.load_m64(C.US_M64)

# Precompute US 7310M from u = 29316 + 1060 (exact frame Mario exits 0x20001306 after Boo #2 DIALOG_107!)
U_START = 29316 + 1060
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for f in range(U_START): gu.step_game(up[f])
print(f"US @ u={U_START} (rel=1060): pos={[round(x,1) for x in su.pos]} act={su.action:#x} dlg={su.dialog}", flush=True)
us_acts = []; us_dlgs = []
for f in range(U_START, 31165):
    us_acts.append(su.action); us_dlgs.append(su.dialog)
    gu.step_game(up[f])

# Harvest distinct legal L26A1 warp RNG seeds by tweaking L6A1 (rel=160..340) with df <= 4f!
gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for f in range(42375 + 160): gj.step_game(bp[f])
snap_160 = C.dump_mutable(jp_gen, gj)
base_l6 = list(bp[42375+160 : 42375+340])  # enters L26A1 at rel=340!

# Check exact warp frame
for k, p in enumerate(base_l6):
    gj.step_game(p)
    if sj.level == 26:
        print(f"Base L26A1 warp @ rel={160+k+1}: rng={sj.rng:#06x} pos={[round(x,1) for x in sj.pos]}", flush=True)
        base_l6 = base_l6[:k+1]
        break

entries = [(0, sj.rng, base_l6)]
seen_r = {sj.rng}
rng = random.Random(7310)

for t in range(1200):
    C.restore_mutable(jp_gen, gj, snap_160)
    seq = list(base_l6)
    # Tweak 2-6 frames during the L6A1 run to the Courtyard door (indices 5..140) to burn dust RNG!
    for _ in range(rng.randint(1, 5)):
        idx = rng.randint(5, 135)
        op = seq[idx]
        seq[idx] = GamePad(op.button, max(-127, min(127, op.stick_x + rng.randint(-28, 28))),
                           max(-127, min(127, op.stick_y + rng.randint(-28, 28))))
    if rng.random() < 0.35:
        idx = rng.randint(10, 110)
        seq.insert(idx, GamePad(0, rng.randint(-60, 60), rng.randint(-60, 60)))
    seq += [GamePad(0, 0, 0)] * 5
    ent = []
    for p in seq:
        gj.step_game(p); ent.append(p)
        if sj.level == 26:
            df = len(ent) - len(base_l6)
            if df <= 4 and sj.rng not in seen_r:
                seen_r.add(sj.rng)
                entries.append((df, sj.rng, ent))
            break
        if len(ent) > len(base_l6) + 4:
            break
    if len(entries) >= 50:
        break

entries.sort(key=lambda x: x[0])
print(f"Harvested {len(entries)} distinct legal L26A1 warp RNG seeds (df<=4)!", flush=True)

# Replay bp[340..1035] -> wait until act != 0x20001306 (skipping Boo #3 dlg=107!) -> dialog-synced US 7310M u=U_START..!
cy_to_d107 = list(bp[42375+len(base_l6)+160 : 42375+1035])
DLG_ACTS = (0x20001305, 0x20001306, 0x00001305)

best_win = None
best_d108 = None
skipped_b3 = 0

for df, r_cy, ent in entries:
    C.restore_mutable(jp_gen, gj, snap_160)
    for p in ent: gj.step_game(p)
    for p in cy_to_d107: gj.step_game(p)
    # Wait up to 35 frames for Mario to exit 0x20001306 WITHOUT triggering a second dlg=107!
    wait_p = []; prev_a = 0; ok_skip = False; second_dlg = False
    for k in range(35):
        if sj.dialog == 107:
            second_dlg = True; break
        if sj.action not in DLG_ACTS and sj.dialog == -1:
            ok_skip = True; break
        p = GamePad(0x8000 if prev_a == 0 else 0, 0, 0)
        prev_a = p.button; gj.step_game(p); wait_p.append(p)
    if not ok_skip or second_dlg:
        continue
    skipped_b3 += 1
    rel_b3 = 160 + len(ent) + len(cy_to_d107) + len(wait_p)
    print(f"  [SKIPPED B3 #{skipped_b3}] df={df:+d} r={r_cy:#06x} rel_b3={rel_b3} pos={[round(x,1) for x in sj.pos]} act={sj.action:#x} rng={sj.rng:#06x}", flush=True)
    # Now Mario is at exact [-631.4, 512.0, 102.9] act=0xc400201 -> feed US 7310M u=U_START.. with dialog-sync!
    jp_tail = []; u = 0; prev_a = 0; dlgs = []; prev_d = -1; d108_done = False
    for step in range(950):
        if sj.level == 26 and sj.area == 1 and sj.stars >= 27:
            dur = rel_b3 + len(jp_tail)
            print(f"*** DIRECT SUB-ZERO V023 WIN!! dur={dur}f (US 1842 -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f!!) df={df:+d} r={r_cy:#06x} rel_b3={rel_b3} dlgs={dlgs} rng={sj.rng:#06x} ***", flush=True)
            if best_win is None or dur < best_win[0]:
                best_win = (dur, list(bp[:42375+160]) + ent + cy_to_d107 + wait_p + jp_tail, dlgs, sj.rng)
            break
        if u >= len(us_acts): break
        if sj.dialog != prev_d and sj.dialog != -1:
            dlgs.append((rel_b3 + len(jp_tail), sj.dialog))
        prev_d = sj.dialog
        if not d108_done and any(d[1] == 108 for d in dlgs) and sj.action not in DLG_ACTS and sj.dialog == -1:
            d108_done = True
            d108_rel = rel_b3 + len(jp_tail)
            if best_d108 is None or d108_rel < best_d108[0]:
                best_d108 = (d108_rel, list(bp[:42375+160]) + ent + cy_to_d107 + wait_p + list(jp_tail), dlgs, sj.pos, df, r_cy)
                print(f"  FAST POST-DLG108 @ rel={d108_rel} (vs old 1511 -> -{1511-d108_rel}f!!) df={df:+d} r={r_cy:#06x} dlgs={dlgs} pos={[round(x,1) for x in sj.pos]}", flush=True)
        if sj.dialog != -1 or sj.action in DLG_ACTS:
            p = GamePad(0x8000 if prev_a == 0 else 0, 0, 0)
            prev_a = p.button; gj.step_game(p); jp_tail.append(p)
            if u < len(us_acts) and (us_acts[u] in DLG_ACTS or us_dlgs[u] != -1): u += 1
        else:
            while u < len(us_acts) and (us_acts[u] in DLG_ACTS or us_dlgs[u] != -1): u += 1
            if u >= len(us_acts): break
            p = up[U_START + u]
            prev_a = p.button; gj.step_game(p); jp_tail.append(p)
            u += 1
    print(f"    -> end L{sj.level}A{sj.area} st={sj.stars} dlgs={dlgs} pos={[round(x,1) for x in sj.pos]} u={u}", flush=True)

print(f"Skipped Boo #3 dlg=107 on {skipped_b3}/{len(entries)} seeds!", flush=True)
if best_win is not None:
    dur, pads, dlgs, rng_end = best_win
    out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_subzero.m64'
    C.save_m64(out_p, hdr22, pads)
    print(f"\n*** BANKED SUB-ZERO V023: {out_p} len={len(pads)} dur={dur}f (DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) ***", flush=True)
elif best_d108 is not None:
    rel, pads, dlgs, pos, df, r_cy = best_d108
    out_ck = f'{BASE}/runs/old_star_opt/scout-1/v023_fast_post_dlg108.m64'
    C.save_m64(out_ck, hdr22, pads)
    print(f"\n*** SAVED FAST POST-DLG108 CKPT: {out_ck} rel={rel} (saves {1511-rel}f over old 1511!!) dlgs={dlgs} pos={[round(x,1) for x in pos]} ***", flush=True)
