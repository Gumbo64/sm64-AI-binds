#!/usr/bin/env python3
"""1) Verify finish_from_dialog58() on w23 (w=50) to confirm exact Star 5 pos + -12..-18f V003 trim!
2) Generate 300+ unique L5A1 entry RNGs at V002 <= 2616f (fastL6_idle) and V002 <= 2624f (origL6_idle, 10/10 GT) via w=0..16 + dust/action tweaks right before Star 4 -> find mp==1 -> finish_from_dialog58 -> SAVE SUB-3500f V002+V003!"""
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
    # Scan gObjectPool for Star 5 near Mother Penguin: y in [-4450, -4200], x in [2800, 4100], z in [4100, 5400]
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

def finish_from_dialog58(gen, g, s, sn_d58):
    best_open = None
    for mp in (0, 1):
        jc.restore_mutable(gen, g, sn_d58)
        pads = []
        saw_ts74 = False
        for t in range(260):
            if s.time_stop == 74: saw_ts74 = True
            if saw_ts74 and s.time_stop == 0: break
            btn = 0x8000 if (not saw_ts74 and (t % 2 == mp)) else 0
            p = make_pad(btn, 0, 0); pads.append(p); g.step_game(p)
        if saw_ts74 and s.time_stop == 0:
            spos = find_star5_pos(g)
            if spos is not None:
                if best_open is None or len(pads) < len(best_open[0]):
                    best_open = (pads, spos, jc.dump_mutable(gen, g))
    if best_open is None:
        return None
    open_pads, spos, sn_live = best_open
    sx_t, sy_t, sz_t = spos

    best_grab = None
    for j_delay in range(0, 14):
        for j_type in ("jump", "dj", "sf", "bf"):
            for mag in (127, 90, 60):
                jc.restore_mutable(gen, g, sn_live)
                gpads = []
                got = False
                for t in range(42):
                    sx, sy = steer_to(g, s, sx_t, sz_t, mag)
                    btn = 0
                    if j_type == "jump":
                        if t >= j_delay: btn = 0x8000
                    elif j_type == "dj":
                        if t == j_delay or t == j_delay + 1 or (t >= j_delay + 14 and t <= j_delay + 28):
                            btn = 0x8000
                    elif j_type == "sf":
                        if t < j_delay: sx, sy = -sx, -sy
                        elif t >= j_delay: btn = 0x8000
                    elif j_type == "bf":
                        if t == j_delay: btn = 0xA000; sx, sy = 0, 0
                        elif t > j_delay: btn = 0x8000
                    p = make_pad(btn, sx, sy); gpads.append(p); g.step_game(p)
                    if s.stars == 5: got = True; break
                if got:
                    if best_grab is None or len(gpads) < len(best_grab[0]):
                        best_grab = (gpads, jc.dump_mutable(gen, g))
    if best_grab is None:
        return None
    gpads, sn_st5 = best_grab
    jc.restore_mutable(gen, g, sn_st5)
    ex_pads = []
    for t in range(150):
        p = make_pad(0x8000 if t % 2 == 0 else 0, 0, 0)
        ex_pads.append(p); g.step_game(p)
        if s.stars == 5 and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.action_timer == 1:
            return open_pads + gpads + ex_pads, s.rng, len(open_pads), len(gpads), spos
    return None

def main():
    hdr, v2fast = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-2/v002_fast_seed.m64")
    _, w23 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v002_to_v003_weld.m64")
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    addr_h = jc.JP["gMarioStates"] + 0x7C
    base_l6 = list(w23[6824:7122])
    tp = list(w23[7122:])

    # 1) Quick self-test of finish_from_dialog58 on w23 itself!
    for p in w23[:7122]: g.step_game(p)
    d58_i = None
    for idx in range(340):
        g.step_game(tp[idx])
        if s.pos[1] < -4400 and s.pos[0] > 2800 and (s.time_stop >= 64 or s.action in (0x20001305, 0x20001306)):
            d58_i = idx + 1; break
    res0 = finish_from_dialog58(gen, g, s, jc.dump_mutable(gen, g))
    print(f"SELF-TEST on w23: d58@{d58_i} -> res={'OK v3=' + str(298+d58_i+len(res0[0])) + 'f (open=' + str(res0[2]) + ', grab=' + str(res0[3]) + ', spos=' + str(tuple(round(v,1) for v in res0[4])) + ')' if res0 else 'FAIL'}", flush=True)

    # 2) Generate 400+ distinct L5A1 entry RNGs at V002 <= 2624f!
    # Action/dust patterns right before walking into Star 4 (at f=6653+w in ACT_IDLE):
    # Each pattern spawns different dust/snow/sparkle RNG ticks in L5A2 at +0..+8f cost!
    patterns = [
        ("walk",   []),
        ("s1",     [make_pad(0, 60, 0)]),
        ("s2",     [make_pad(0, -60, 0)]),
        ("s3",     [make_pad(0, 0, 60)]),
        ("s4",     [make_pad(0, 0, -60)]),
        ("s5",     [make_pad(0, 127, 0), make_pad(0, -127, 0)]),
        ("s6",     [make_pad(0, 0, 127), make_pad(0, 0, -127)]),
        ("s7",     [make_pad(0, 90, 90), make_pad(0, 0, 0)]),
        ("s8",     [make_pad(0, -90, -90), make_pad(0, 0, 0)]),
        ("B1",     [make_pad(0x4000, 0, 0)]),
        ("B2",     [make_pad(0x4000, 127, 0), make_pad(0, 0, 0)]),
        ("B3",     [make_pad(0x4000, 0, 127), make_pad(0, 0, 0)]),
        ("Z1",     [make_pad(0x2000, 0, 0)]),
        ("Z2",     [make_pad(0x2000, 0, 0), make_pad(0x2000, 0, 0)]),
        ("Z3",     [make_pad(0x2000, 60, 0), make_pad(0x2000, 0, 0)]),
        ("A1",     [make_pad(0x8000, 0, 0)]),
        ("A2",     [make_pad(0x8000, -118, 47)]),
        ("A3",     [make_pad(0x8000, 47, 118)]),
        ("A4",     [make_pad(0x8000, -47, -118)]),
        ("B4",     [make_pad(0x4000, -118, 47)]),
    ]

    hits = []
    seen_l5 = set()
    for bname, pref, max_v2 in [
        ("fastL6_idle", list(v2fast[:4424]) + list(w23[4433:6653]), 2616),
        ("origL6_idle", list(w23[:6653]), 2625),
    ]:
        gb = gen.create_game(); sb = jc.FastState(gb, jc.JP)
        for p in pref: gb.step_game(p)
        snb = jc.dump_mutable(gen, gb)
        b_uniq = 0; b_sl = 0; b_hits = 0
        for w in range(0, 18):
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
                for t in range(140):
                    p = make_pad(0x8000 if t%2==0 else 0, 0, 0); tail.append(p); gb.step_game(p)
                    if sb.stars==4 and sb.level==6 and sb.area==1 and sb.action==0x1926 and sb.action_timer==1: break
                if not (sb.stars==4 and sb.course_stars[3]==0x45 and sb.level==6 and sb.area==1): continue
                v2_dur = len(pref) + len(tail) - 4171
                if v2_dur > max_v2: continue

                # Enter L5A1 via base_l6
                for p in base_l6: gb.step_game(p)
                if not (sb.level == 5 and sb.area == 1): continue
                key = (sb.rng, sb.gt % 2)
                if key in seen_l5: continue
                seen_l5.add(key); b_uniq += 1
                l5_rng = sb.rng
                sn_l5 = jc.dump_mutable(gen, gb)

                # Fast 118-frame roof-slide check!
                jc.restore_mutable(gen, g, sn_l5)
                for idx in range(118): g.step_game(tp[idx])
                if struct.unpack("<I", g.read_memory(addr_h, 4))[0] == 0: continue
                if s.pos[1] >= 3468.0 or s.action != 0x00840452: continue
                b_sl += 1

                # Slide down to Mother Penguin!
                d58_idx = None
                for idx in range(118, 340):
                    g.step_game(tp[idx])
                    if s.pos[1] < -4400 and s.pos[0] > 2800 and (s.time_stop >= 64 or s.action in (0x20001305, 0x20001306)):
                        d58_idx = idx + 1; break
                if d58_idx is None: continue
                res = finish_from_dialog58(gen, g, s, jc.dump_mutable(gen, g))
                if res is not None:
                    fin_pads, erng, n_open, n_grab, spos = res
                    v3_dur = len(base_l6) + d58_idx + len(fin_pads)
                    comb = v2_dur + v3_dur
                    rd = rdist(erng, 0x4169)
                    b_hits += 1
                    print(f"  *** JACKPOT!! [{bname:11s} w={w:2d} {pname:4s}] V002={v2_dur}f ({v2_dur-2562:+d}) + V003={v3_dur}f ({v3_dur-892:+d}) = {comb}f ({comb-3454:+d} vs US, SAVED {3572-comb}f!!) open={n_open} grab={n_grab} exit=0x{erng:04x} rd4169={rd} ***", flush=True)
                    hits.append((comb, rd, v2_dur, v3_dur, erng, f"{bname}_w{w}_{pname}", pref + tail + base_l6 + tp[:d58_idx] + fin_pads))
            if b_hits >= 5 and min(h[0] for h in hits if h[5].startswith(bname)) <= 3505:
                break
        print(f"  [{bname}] unique L5A1={b_uniq} roof_slides={b_sl} JACKPOTS={b_hits}", flush=True)

    print(f"\nTOTAL JACKPOTS: {len(hits)}")
    if hits:
        hits.sort(key=lambda x: x[0])
        for h in hits[:12]:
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
