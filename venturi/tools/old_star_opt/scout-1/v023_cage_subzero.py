#!/usr/bin/env python3
"""V023 BBH:S1 SUB-ZERO SOLVER via w=0..20f wait at rel=507 (ACT_IDLE right before BBH cage!)
Every single w=0..20 jumps straight into the BBH cage at rel=524+w with 0.000u drift and a fresh L4A2 RNG seed ->
skips BOTH extra JP DIALOG_107s (Boo #3 & Boo #5) -> DIRECT SUB-ZERO ~1,810f (-32f, SAVING ~495f!!) or fast post-dlg108!!
"""
import sys, math, struct
sys.path.insert(0, '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2/tools/jp_port')
import jp_core as C
from sm64_binds import SM64GameGenerator, GamePad

def yd(a, b): return (a - b + 32768) % 65536 - 32768
def cam_yaw(g):
    ptr = struct.unpack('<I', g.read_memory(C.JP['gCamera'], 4))[0]
    return struct.unpack('<h', g.read_memory(ptr + 2, 2))[0] if ptr else 0
def st_yaw(ty, cy, mag=127):
    r = yd(ty, cy) * math.pi / 32768.0
    return max(-128, min(127, int(round(mag * math.sin(r))))), max(-128, min(127, int(round(-mag * math.cos(r)))))
def yto(px, pz, tx, tz): return int(round(math.atan2(tx - px, tz - pz) * 32768.0 / math.pi))

BASE = '/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2'
jp_gen = SM64GameGenerator.from_file(C.JP_ROM)
us_gen = SM64GameGenerator.from_file(C.US_ROM)
hdr22, pads22 = C.load_m64(f'{BASE}/tools/jp_port/chain/v022.m64')
_, bp = C.load_m64(f'{BASE}/runs/old_star_opt/scout-1/v023_opt.m64')
_, up = C.load_m64(C.US_M64)

# Find exact US frame right after DIALOG_098 ends (act != 0x20001306 and dlg == -1)!
U_BASE = 29316 + 685
gu = us_gen.create_game(); su = C.FastState(gu, C.US)
for f in range(U_BASE): gu.step_game(up[f])
while su.action in (0x20001305, 0x20001306, 0x00001305) or su.dialog != -1:
    gu.step_game(up[U_BASE]); U_BASE += 1
print(f"US free after DIALOG_098 @ u={U_BASE} (rel={U_BASE-29316}): pos={[round(x,1) for x in su.pos]} act={su.action:#x}", flush=True)
us_acts = []; us_dlgs = []
for f in range(U_BASE, 31165):
    us_acts.append(su.action); us_dlgs.append(su.dialog)
    gu.step_game(up[f])

gj = jp_gen.create_game(); sj = C.FastState(gj, C.JP)
for f in range(42375 + 507): gj.step_game(bp[f])
snap_507 = C.dump_mutable(jp_gen, gj)
cage_tail = list(bp[42375+507 : 42375+588])
l4_to_d98 = list(bp[42375+588 : 42375+710])
DLG_ACTS = (0x20001305, 0x20001306, 0x00001305)

# Find exact JP length of l4_to_d98 until free after DIALOG_098!
g_tmp = jp_gen.create_game(); s_tmp = C.FastState(g_tmp, C.JP)
for f in range(42375 + 588): g_tmp.step_game(bp[f])
saw_98 = False
for idx, p in enumerate(l4_to_d98):
    g_tmp.step_game(p)
    if s_tmp.dialog == 98: saw_98 = True
    if saw_98 and s_tmp.dialog == -1 and s_tmp.action not in DLG_ACTS:
        l4_to_d98 = l4_to_d98[:idx+1]
        print(f"JP free after DIALOG_098 @ rel={588+idx+1}: pos={[round(x,1) for x in s_tmp.pos]} act={s_tmp.action:#x}", flush=True)
        break

best_win = None
best_d108 = None

for w in range(0, 35):
    C.restore_mutable(jp_gen, gj, snap_507)
    pre_w = [GamePad(0, 0, 0)] * w
    for p in pre_w: gj.step_game(p)
    ent = []; entered = False; in_spin = False; spin_k = 0
    for k in range(220):
        if sj.level == 4: entered = True; break
        if sj.action == 0x1535:
            if not in_spin: in_spin = True; spin_k = 0
            spin_k += 1
            p = GamePad(0xa000 if (24 <= spin_k <= 32) else (0x8000 if (spin_k > 40 and spin_k % 4 == 0) else 0), -77 if spin_k <= 32 else 0, 0)
        elif k < len(cage_tail):
            p = cage_tail[k]
        else:
            p = GamePad(0, 0, 0)
        gj.step_game(p); ent.append(p)
    if not entered: continue
    r_l4 = sj.rng
    for p in l4_to_d98: gj.step_game(p)
    rel_d98 = 507 + w + len(ent) + len(l4_to_d98)
    # Feed dialog-synced US 7310M from U_BASE (right after DIALOG_098)!
    jp_tail = []; u = 0; prev_a = 0; dlgs = []; prev_d = -1; d108_done = False; d108_rel = None
    for step in range(1300):
        if sj.level == 26 and sj.area == 1 and sj.stars >= 27:
            dur = rel_d98 + len(jp_tail)
            print(f"*** DIRECT SUB-ZERO V023 WIN!! w={w:2d} dur={dur}f (US 1842 -> DELTA={dur-1842:+d}f, SAVED={2305-dur}f!!) r={r_l4:#06x} dlgs={dlgs} rng={sj.rng:#06x} ***", flush=True)
            if best_win is None or dur < best_win[0]:
                best_win = (dur, list(bp[:42375+507]) + pre_w + ent + l4_to_d98 + jp_tail, dlgs, sj.rng)
            break
        if u >= len(us_acts): break
        if sj.dialog != prev_d and sj.dialog != -1:
            dlgs.append((rel_d98 + len(jp_tail), sj.dialog))
        prev_d = sj.dialog
        if not d108_done and any(d[1] == 108 for d in dlgs) and sj.action not in DLG_ACTS and sj.dialog == -1:
            d108_done = True; d108_rel = rel_d98 + len(jp_tail)
            if best_d108 is None or d108_rel < best_d108[0]:
                best_d108 = (d108_rel, list(bp[:42375+507]) + pre_w + ent + l4_to_d98 + list(jp_tail), dlgs, sj.pos, w, r_l4)
                print(f"  *** FAST POST-DLG108 @ rel={d108_rel} (-{1511-d108_rel}f vs old 1511!!) w={w:2d} r={r_l4:#06x} dlgs={dlgs} pos={[round(x,1) for x in sj.pos]} ***", flush=True)
        if sj.dialog != -1 or sj.action in DLG_ACTS:
            p = GamePad(0x8000 if prev_a == 0 else 0, 0, 0)
            prev_a = p.button; gj.step_game(p); jp_tail.append(p)
            if u < len(us_acts) and (us_acts[u] in DLG_ACTS or us_dlgs[u] != -1): u += 1
        else:
            while u < len(us_acts) and (us_acts[u] in DLG_ACTS or us_dlgs[u] != -1): u += 1
            if u >= len(us_acts): break
            p = up[U_BASE + u]
            prev_a = p.button; gj.step_game(p); jp_tail.append(p)
            u += 1
    if not (sj.level == 26 and sj.stars >= 27) and (d108_rel is not None or w < 10):
        print(f"w={w:2d}: r_l4={r_l4:#06x} d108={d108_rel} dlgs={dlgs} end=L{sj.level}A{sj.area} st={sj.stars} pos={[round(x,0) for x in sj.pos]}", flush=True)

if best_win is not None:
    dur, pads, dlgs, rng_end = best_win
    out_p = f'{BASE}/runs/old_star_opt/scout-1/v023_opt_subzero.m64'
    C.save_m64(out_p, hdr22, pads)
    print(f"\n*** BANKED SUB-ZERO V023: {out_p} len={len(pads)} dur={dur}f (DELTA={dur-1842:+d}f, SAVED={2305-dur}f vs OPT3!!) ***", flush=True)
elif best_d108 is not None:
    rel, pads, dlgs, pos, w, r_l4 = best_d108
    out_ck = f'{BASE}/runs/old_star_opt/scout-1/v023_fast_post_dlg108.m64'
    C.save_m64(out_ck, hdr22, pads)
    print(f"\n*** SAVED FAST POST-DLG108 CKPT: {out_ck} rel={rel} (SAVES {1511-rel}f over old 1511!!) w={w} dlgs={dlgs} pos={[round(x,1) for x in pos]} ***", flush=True)
