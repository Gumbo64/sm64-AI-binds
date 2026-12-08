#!/usr/bin/env python3
"""Take the 12+ roof_slide hits at V002 <= 2614f (fastL6) and <= 2623f (origL6 10/10 GT),
apply gentle mountain-slide PD onto w23's tp[118..280] so ALL of them reach Mother Penguin DIALOG_58 -> optimal Star 5 grab+exit!"""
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
    if best_open is None: return None
    open_pads, spos, sn_live, dmode = best_open
    sx_t, sy_t, sz_t = spos

    best_tot = None
    for j_delay in range(0, 12):
        for a_hold in (1, 3, 6, 14):
            for mag in (127, 95, 65):
                jc.restore_mutable(gen, g, sn_live)
                gpads = []; got = False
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
    base_l6 = list(w23[6824:7122])
    us_l6   = list(us[6798:6798+296])
    tp = list(w23[7122:])

    # Record exact w23 mountain slide trajectory tp[0..340] for PD tracking!
    rg = gen.create_game(); sr = jc.FastState(rg, jc.JP)
    for p in w23[:7122]: rg.step_game(p)
    ref_pos = []; ref_vel = []; ref_cy = []
    for k in range(340):
        ref_pos.append(sr.pos); ref_vel.append(sr.vel); ref_cy.append(get_cam_yaw(rg))
        rg.step_game(tp[k])

    def slide_pd_to_d58(sn118):
        """Try pure tp[118:] AND 12 gentle PD configs on k=118..310 to lock onto w23's mountain slide into Mother Penguin DIALOG_58!"""
        pd_cfgs = [
            (0.0, 0.0, 0.0),
            (0.4, 0.10, 25.0),
            (0.7, 0.15, 40.0),
            (1.0, 0.20, 55.0),
            (1.4, 0.25, 75.0),
            (2.0, 0.30, 95.0),
            (0.5, 0.05, 35.0),
            (1.2, 0.10, 65.0),
            (2.5, 0.20, 115.0),
        ]
        best_d58 = None
        for kp, kd, cap in pd_cfgs:
            jc.restore_mutable(gen, g, sn118)
            mod = []
            for k in range(118, 330):
                o = tp[k]; p = o
                if cap > 0 and s.time_stop == 0 and k < 305:
                    cy = get_cam_yaw(g)
                    d_cam = ((ref_cy[k] - cy + 0x8000) & 0xFFFF) - 0x8000
                    jp_p = jc.turned_pad(o, d_cam) if abs(d_cam) >= 16 else o
                    ex = (ref_pos[k][0] - s.pos[0]) + kd * (ref_vel[k][0] - s.vel[0])
                    ez = (ref_pos[k][2] - s.pos[2]) + kd * (ref_vel[k][2] - s.vel[2])
                    em = math.hypot(ex, ez)
                    if 0.5 < em < 600.0:
                        a = math.atan2(ex, ez) - cy * (2.0 * math.pi / 65536.0)
                        c = min(cap, kp * em)
                        nsx = max(-127, min(127, int(round(jp_p.stick_x + c * math.sin(a)))))
                        nsy = max(-127, min(127, int(round(jp_p.stick_y - c * math.cos(a)))))
                        p = make_pad(jp_p.button, nsx, nsy)
                    else:
                        p = jp_p
                mod.append(p); g.step_game(p)
                if s.pos[1] < -4400 and s.pos[0] > 2800 and (s.time_stop >= 64 or s.action in (0x20001305, 0x20001306)):
                    if best_d58 is None or len(mod) < len(best_d58[0]):
                        best_d58 = (mod, jc.dump_mutable(gen, g), (kp, cap))
                    break
        return best_d58

    dirs = [(127,0),(-127,0),(0,127),(0,-127),(90,90),(-90,90),(90,-90),(-90,-90),(60,30),(-60,30),(30,-60),(-30,60)]
    patterns = [("walk", [])]
    for i, (dx, dy) in enumerate(dirs):
        patterns.append((f"d{i}", [make_pad(0, dx, dy)]))
        patterns.append((f"d{i}_2", [make_pad(0, dx, dy), make_pad(0, dx, dy)]))
        patterns.append((f"Z{i}", [make_pad(0x2000, dx, dy)]))
        patterns.append((f"B{i}", [make_pad(0x4000, dx, dy)]))
        patterns.append((f"A{i}", [make_pad(0x8000, dx, dy)]))

    hits = []
    seen_l5 = set()
    for bname, pref, max_v2 in [
        ("fastL6", list(v2fast[:4424]) + list(w23[4433:6653]), 2616),
        ("origL6", list(w23[:6653]), 2625),
    ]:
        gb = gen.create_game(); sb = jc.FastState(gb, jc.JP)
        for p in pref: gb.step_game(p)
        snb = jc.dump_mutable(gen, gb)
        b_sl = 0; b_hits = 0
        for w in range(0, 16):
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

                for lname, lpads in [("us296", us_l6), ("w298", base_l6)]:
                    jc.restore_mutable(gen, g, sn_l6)
                    ok_l5 = False; used_l6 = 0
                    for idx, p in enumerate(lpads):
                        g.step_game(p); used_l6 = idx + 1
                        if s.level == 5 and s.area == 1: ok_l5 = True; break
                    if not ok_l5: continue
                    key = (s.rng, s.gt % 2, lname)
                    if key in seen_l5: continue
                    seen_l5.add(key)

                    for idx in range(118): g.step_game(tp[idx])
                    if struct.unpack("<I", g.read_memory(addr_h, 4))[0] == 0: continue
                    if s.pos[1] >= 3468.0 or s.action != 0x00840452: continue
                    b_sl += 1
                    sn118 = jc.dump_mutable(gen, g)

                    d58_res = slide_pd_to_d58(sn118)
                    if d58_res is None:
                        continue
                    slide_pads, sn_d58, pdcfg = d58_res
                    res = finish_from_dialog58(gen, g, s, sn_d58)
                    if res is not None:
                        fin_pads, erng, n_open, n_grab, n_ex, dmode = res
                        v3_dur = used_l6 + 118 + len(slide_pads) + len(fin_pads)
                        comb = v2_dur + v3_dur
                        rd = rdist(erng, 0x4169)
                        b_hits += 1
                        print(f"  *** JACKPOT!! [{bname} w={w:2d} {pname:4s} {lname} pd={pdcfg}] V002={v2_dur}f ({v2_dur-2562:+d}) + V003={v3_dur}f ({v3_dur-892:+d}) = {comb}f ({comb-3454:+d} vs US, SAVED {3572-comb}f!!) open={n_open}[{dmode}] grab={n_grab} ex={n_ex} exit=0x{erng:04x} rd4169={rd} ***", flush=True)
                        hits.append((comb, rd, v2_dur, v3_dur, erng, f"{bname}_w{w}_{pname}_{lname}", pref + tail + lpads[:used_l6] + tp[:118] + slide_pads + fin_pads))
            if b_hits >= 5 and min(h[0] for h in hits if h[5].startswith(bname)) <= 3508:
                break
        print(f"  [{bname}] roof_slides={b_sl} JACKPOTS={b_hits}", flush=True)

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
