#!/usr/bin/env python3
"""Generate 600+ unique L5A1 RNGs AFTER DIALOG_56 (100% safe!) via 60 1..3f micro-moves at ACT_IDLE (f=6653+w)
+ minimize TOTAL (open + grab + exit) together (including ground-grab vs midair-grab Star 5 dance!) -> V002+V003 <= 3,510f!"""
import struct, sys, math
BASE = "/workspaces/sm64-combined/sm64-AI-binds/objective-rrt-v2"
sys.path.insert(0, f"{BASE}/tools/jp_port")
import jp_core as jc
from sm64_binds import SM64GameGenerator, GamePad

def make_pad(btn, sx, sy):
    p = GamePad()
    p.button = btn; p.stick_x = sx; p.stick_y = sy
    return p

def rng_next(x):
    if x == 0x560a: x = 0
    s0 = (x & 0xff) << 8; s0 ^= x
    x = ((s0 & 0xff) << 8) | ((s0 & 0xff00) >> 8)
    s0 = ((s0 & 0xff) << 1) ^ x; s1 = (s0 >> 1) ^ 0xff80
    return ((0x1ff4 if s1 == 0xaa55 else (s1 ^ 0x1ff4)) if (s0 & 1) == 0 else (s1 ^ 0x8180)) & 0xffff

_RNG_IDX = {}
_x = 0
for _i in range(65114):
    _RNG_IDX[_x] = _i; _x = rng_next(_x)
def rdist(a, b): return (_RNG_IDX[b] - _RNG_IDX[a]) % 65114

def get_cam_yaw(g):
    ptr = struct.unpack("<I", g.read_memory(jc.JP["gCamera"], 4))[0]
    return struct.unpack("<h", g.read_memory(ptr + 0x02, 2))[0] if ptr else 0

def steer_to(g, s, tx, tz, mag=127):
    dx = tx - s.pos[0]; dz = tz - s.pos[2]
    ty = int(math.atan2(dx, dz) * 32768 / math.pi)
    cy = get_cam_yaw(g)
    rel = ((ty - cy + 32768) % 65536 - 32768) * math.pi / 32768.0
    return max(-127, min(127, int(round(mag * math.sin(rel))))), max(-127, min(127, int(round(-mag * math.cos(rel)))))

def find_star5_pos(g):
    pool = jc.JP["gObjectPool"]
    cands = []
    for i in range(240):
        base = pool + i * jc.OBJECT_SIZE
        act_fl = struct.unpack("<H", g.read_memory(base + 0x74, 2))[0]
        if not (act_fl & 1): continue
        x, y, z = struct.unpack("<fff", g.read_memory(base + 0xA0, 12))
        if 2800 < x < 4100 and -4450 < y < -4200 and 4100 < z < 5400:
            cands.append((abs(y - (-4300.0)), (x, y, z)))
    if not cands: return None
    cands.sort(key=lambda t: t[0])
    return cands[0][1]

def star_exit_pads(gen, g, s, target_stars):
    """Fastest star-dance -> L6A1 exit from current star-grab frame."""
    sn = jc.dump_mutable(gen, g)
    best = None
    for mode in ("A0", "A1"):
        jc.restore_mutable(gen, g, sn)
        pads = []
        for t in range(145):
            btn = 0x8000 if (t % 2 == (0 if mode == "A0" else 1)) else 0
            p = make_pad(btn, 0, 0); pads.append(p); g.step_game(p)
            if s.stars == target_stars and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.action_timer == 1:
                if best is None or len(pads) < len(best[0]):
                    best = (pads, s.rng)
                break
    return best

def finish_from_dialog58(gen, g, s, sn_d58):
    """Optimize TOTAL open + grab + exit (so low/late-arc Star 5 grabs that land fast beat high midair grabs!)."""
    best_open = None
    for mode in ("A0", "A1", "B0", "B1", "AB0", "AB1"):
        jc.restore_mutable(gen, g, sn_d58)
        pads = []
        saw_ts74 = False
        for t in range(240):
            if s.time_stop == 74: saw_ts74 = True
            if saw_ts74 and s.time_stop == 0: break
            btn = 0
            if not saw_ts74:
                if mode == "A0":   btn = 0x8000 if t % 2 == 0 else 0
                elif mode == "A1": btn = 0x8000 if t % 2 == 1 else 0
                elif mode == "B0": btn = 0x4000 if t % 2 == 0 else 0
                elif mode == "B1": btn = 0x4000 if t % 2 == 1 else 0
                elif mode == "AB0": btn = 0x8000 if t % 2 == 0 else 0x4000
                elif mode == "AB1": btn = 0x4000 if t % 2 == 0 else 0x8000
            p = make_pad(btn, 0, 0); pads.append(p); g.step_game(p)
        if saw_ts74 and s.time_stop == 0:
            spos = find_star5_pos(g)
            if spos is not None:
                if best_open is None or len(pads) < len(best_open[0]):
                    best_open = (pads, spos, jc.dump_mutable(gen, g), mode)
    if best_open is None:
        return None
    open_pads, spos, sn_live, dmode = best_open
    sx_t, sy_t, sz_t = spos

    # Score TOTAL (len(gpads) + len(ex_pads)) across jump delays, short-hop vs full-hop (a_hold), and stick mag!
    best_tot = None
    for j_delay in range(0, 12):
        for a_hold in (1, 3, 6, 14):
            for mag in (127, 95, 65):
                jc.restore_mutable(gen, g, sn_live)
                gpads = []
                got = False
                for t in range(34):
                    sx, sy = steer_to(g, s, sx_t, sz_t, mag)
                    btn = 0x8000 if (j_delay <= t < j_delay + a_hold) else 0
                    p = make_pad(btn, sx, sy); gpads.append(p); g.step_game(p)
                    if s.stars == 5: got = True; break
                if not got: continue
                ex = star_exit_pads(gen, g, s, 5)
                if ex is None: continue
                ex_pads, erng = ex
                tot = len(gpads) + len(ex_pads)
                if best_tot is None or tot < best_tot[0]:
                    best_tot = (tot, gpads + ex_pads, erng, len(gpads), len(ex_pads))
    if best_tot is None:
        # Fallback: double-jump / backflip
        for j_type in ("dj", "bf"):
            for j_delay in range(0, 10):
                jc.restore_mutable(gen, g, sn_live)
                gpads = []; got = False
                for t in range(40):
                    sx, sy = steer_to(g, s, sx_t, sz_t, 127)
                    if j_type == "dj":
                        btn = 0x8000 if (t in (j_delay, j_delay+1) or j_delay+13 <= t <= j_delay+25) else 0
                    else:
                        btn = 0xA000 if t == j_delay else (0x8000 if t > j_delay else 0)
                        if t == j_delay: sx, sy = 0, 0
                    p = make_pad(btn, sx, sy); gpads.append(p); g.step_game(p)
                    if s.stars == 5: got = True; break
                if not got: continue
                ex = star_exit_pads(gen, g, s, 5)
                if ex is None: continue
                ex_pads, erng = ex
                tot = len(gpads) + len(ex_pads)
                if best_tot is None or tot < best_tot[0]:
                    best_tot = (tot, gpads + ex_pads, erng, len(gpads), len(ex_pads))
    if best_tot is None: return None
    _, rest_pads, erng, ng, ne = best_tot
    return open_pads + rest_pads, erng, len(open_pads), ng, ne, dmode

def main():
    _, us = jc.load_m64(jc.US_M64)
    hdr, v2fast = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-2/v002_fast_seed.m64")
    _, w23 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v002_to_v003_weld.m64")
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    addr_h = jc.JP["gMarioStates"] + 0x7C
    base_l6 = list(w23[6824:7122])   # 298f
    us_l6   = list(us[6798:6798+296]) # 296f (-2f!)
    tp = list(w23[7122:])

    # Self-test on w23 to verify total (open + grab + exit)!
    for p in w23[:7122]: g.step_game(p)
    for idx in range(340):
        g.step_game(tp[idx])
        if s.pos[1] < -4400 and s.pos[0] > 2800 and (s.time_stop >= 64 or s.action in (0x20001305, 0x20001306)):
            d58_i = idx + 1; break
    res0 = finish_from_dialog58(gen, g, s, jc.dump_mutable(gen, g))
    print(f"SELF-TEST w23: V003={298+d58_i+len(res0[0])}f (open={res0[2]}[{res0[5]}] grab={res0[3]} ex={res0[4]})", flush=True)

    # Rich 65-pattern bank of 0..4f micro-moves right at ACT_IDLE (after DIALOG_56 -> 100% safe!)
    # Combines different directions/magnitudes/buttons to spawn unique L5A2 snow+dust RNG ticks!
    dirs = [(127,0),(-127,0),(0,127),(0,-127),(90,90),(-90,90),(90,-90),(-90,-90),(60,30),(-60,30),(30,-60),(-30,60)]
    patterns = [("walk", [])]
    for i, (dx, dy) in enumerate(dirs):
        patterns.append((f"d{i}", [make_pad(0, dx, dy)]))
        patterns.append((f"d{i}_2", [make_pad(0, dx, dy), make_pad(0, dx, dy)]))
        patterns.append((f"Z{i}", [make_pad(0x2000, dx, dy)]))
        patterns.append((f"B{i}", [make_pad(0x4000, dx, dy)]))
        patterns.append((f"A{i}", [make_pad(0x8000, dx, dy)]))
    for i in range(6):
        patterns.append((f"p2_{i}", [make_pad(0, dirs[i][0], dirs[i][1]), make_pad(0x4000, dirs[(i+3)%12][0], dirs[(i+3)%12][1])]))
        patterns.append((f"z2_{i}", [make_pad(0x2000, 0, 0), make_pad(0, dirs[i][0], dirs[i][1])]))

    hits = []
    seen_l5 = set()
    for bname, pref, max_v2 in [
        ("fastL6", list(v2fast[:4424]) + list(w23[4433:6653]), 2612),
        ("origL6", list(w23[:6653]), 2621),
    ]:
        gb = gen.create_game(); sb = jc.FastState(gb, jc.JP)
        for p in pref: gb.step_game(p)
        snb = jc.dump_mutable(gen, gb)
        b_uniq = 0; b_sl = 0; b_hits = 0
        for w in range(0, 15):
            for pname, ppads in patterns:
                jc.restore_mutable(gen, gb, snb)
                tail = []
                for _ in range(w): p = make_pad(0,0,0); tail.append(p); gb.step_game(p)
                for p in ppads:
                    tail.append(p); gb.step_game(p)
                    if sb.stars == 4: break
                if sb.stars != 4:
                    for _ in range(18):
                        sx, sy = steer_to(gb, sb, -7289.0, -6850.0, 127)
                        p = make_pad(0, sx, sy); tail.append(p); gb.step_game(p)
                        if sb.stars == 4: break
                if sb.stars != 4: continue
                ex4 = star_exit_pads(gen, gb, sb, 4)
                if ex4 is None: continue
                tail += ex4[0]
                if not (sb.stars==4 and sb.course_stars[3]==0x45 and sb.level==6 and sb.area==1): continue
                v2_dur = len(pref) + len(tail) - 4171
                if v2_dur > max_v2: continue
                sn_l6 = jc.dump_mutable(gen, gb)

                # Test BOTH us_l6 (296f, -2f!) and base_l6 (298f)!
                for lname, lpads in [("us296", us_l6), ("w298", base_l6)]:
                    jc.restore_mutable(gen, g, sn_l6)
                    ok_l5 = False; used_l6 = 0
                    for idx, p in enumerate(lpads):
                        g.step_game(p); used_l6 = idx + 1
                        if s.level == 5 and s.area == 1: ok_l5 = True; break
                    if not ok_l5: continue
                    key = (s.rng, s.gt % 2, lname)
                    if key in seen_l5: continue
                    seen_l5.add(key); b_uniq += 1

                    # Fast 118-frame roof-slide check!
                    for idx in range(118): g.step_game(tp[idx])
                    if struct.unpack("<I", g.read_memory(addr_h, 4))[0] == 0: continue
                    if s.pos[1] >= 3468.0 or s.action != 0x00840452: continue
                    b_sl += 1

                    d58_idx = None
                    for idx in range(118, 340):
                        g.step_game(tp[idx])
                        if s.pos[1] < -4400 and s.pos[0] > 2800 and (s.time_stop >= 64 or s.action in (0x20001305, 0x20001306)):
                            d58_idx = idx + 1; break
                    if d58_idx is None: continue
                    res = finish_from_dialog58(gen, g, s, jc.dump_mutable(gen, g))
                    if res is not None:
                        fin_pads, erng, n_open, n_grab, n_ex, dmode = res
                        v3_dur = used_l6 + d58_idx + len(fin_pads)
                        comb = v2_dur + v3_dur
                        rd = rdist(erng, 0x4169)
                        b_hits += 1
                        print(f"  *** JACKPOT!! [{bname} w={w:2d} {pname:5s} {lname}] V002={v2_dur}f ({v2_dur-2562:+d}) + V003={v3_dur}f ({v3_dur-892:+d}) = {comb}f ({comb-3454:+d} vs US, SAVED {3572-comb}f!!) open={n_open}[{dmode}] grab={n_grab} ex={n_ex} exit=0x{erng:04x} rd4169={rd} ***", flush=True)
                        hits.append((comb, rd, v2_dur, v3_dur, erng, f"{bname}_w{w}_{pname}_{lname}", pref + tail + lpads[:used_l6] + tp[:d58_idx] + fin_pads))
            if b_hits >= 5 and min(h[0] for h in hits if h[5].startswith(bname)) <= 3512:
                break
        print(f"  [{bname}] unique L5A1={b_uniq} roof_slides={b_sl} JACKPOTS={b_hits}", flush=True)

    print(f"\n=== ALL JACKPOTS: {len(hits)} ===")
    if hits:
        hits.sort(key=lambda x: x[0])
        for h in hits[:15]:
            print(f"  TOP: comb={h[0]}f ({h[0]-3454:+d}f vs US, SAVED {3572-h[0]}f!) V002={h[2]} V003={h[3]} exit=0x{h[4]:04x} rd4169={h[1]} [{h[5]}]")
        out_p = f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_fast.m64"
        jc.save_m64(out_p, hdr, hits[0][6])
        print(f"SAVED FASTEST: {out_p} len={len(hits[0][6])} comb={hits[0][0]}f")
        gt_hits = [h for h in hits if h[5].startswith("origL6")]
        if gt_hits:
            gt_hits.sort(key=lambda x: x[0])
            out_gt = f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_gt10.m64"
            jc.save_m64(out_gt, hdr, gt_hits[0][6])
            print(f"SAVED GT10: {out_gt} len={len(gt_hits[0][6])} comb={gt_hits[0][0]}f")

if __name__ == "__main__":
    main()
