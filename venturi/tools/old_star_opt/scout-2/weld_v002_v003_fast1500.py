#!/usr/bin/env python3
"""10x-fast 1,500-RNG V002+V003 exact weld at +0..+12f cost!
1) Pre-screen Baby Penguin (obj[64]) at L5A1+104 (only 105f!) -> only run full V003 tail when held==True & roof-edge cleared!
2) Vary w=0..12 ACT_IDLE frames + 80 tiny Star-4 walk angle/dust variations (+0..+3f!) on BOTH fastL6_idle (V002~2594f) AND origL6_idle (V002~2603f, 10/10 GT)!"""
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

def main():
    hdr, v2fast = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-2/v002_fast_seed.m64")
    _, w23 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v002_to_v003_weld.m64")
    _, v3s1 = jc.load_m64(f"{BASE}/runs/old_star_opt/scout-1/v003_opt.m64")
    gen = SM64GameGenerator.from_file(jc.JP_ROM)
    g = gen.create_game(); s = jc.FastState(g, jc.JP)
    addr_h = jc.JP["gMarioStates"] + 0x7C

    base_l6 = list(w23[6824:7122])   # 298f -> enters L5A1 on frame 297!
    tails = [
        ("w23",  list(w23[7122:])),
        ("v3s1", list(v3s1[7334:])),
    ]

    # First check how many unique V002 exit RNGs we get from tiny Star-4 walk tweaks + 1f pre-Star4 tweaks!
    # Also include 1-frame tweaks during L6A1 run (k=20..120 of base_l6) that STILL reach L5A1 cleanly!
    # Let's build ~20 clean 0f-cost L6A1 variants first:
    for p in v2fast: g.step_game(p)
    sn_l6_ref = jc.dump_mutable(gen, g)
    r0 = s.rng
    l6_vars = [(0, 0, "base", base_l6)]
    seen_dr = {rdist(r0, 0)}  # dummy
    jc.restore_mutable(gen, g, sn_l6_ref)
    for p in base_l6: g.step_game(p)
    seen_dr = {rdist(r0, s.rng)}
    # Sweep k=15..155 of base_l6 for 0f-extra-cost dust/step RNG variants!
    for kt in range(15, 155, 2):
        o = base_l6[kt]
        for dsx, dsy in [(-40, 0), (40, 0), (0, -40), (0, 40), (-60, 40), (60, -40)]:
            mod = list(base_l6)
            mod[kt] = make_pad(o.button, max(-127,min(127,o.stick_x+dsx)), max(-127,min(127,o.stick_y+dsy)))
            jc.restore_mutable(gen, g, sn_l6_ref)
            ok = False; used = 0
            for idx, p in enumerate(mod):
                g.step_game(p); used = idx + 1
                if s.level == 5 and s.area == 1: ok = True; break
            if ok and used <= 299:
                dr = rdist(r0, s.rng)
                if dr not in seen_dr:
                    seen_dr.add(dr)
                    l6_vars.append((used - 298, dr, f"l6_{kt}({dsx:+d},{dsy:+d})", mod[:used]))
                    if len(l6_vars) >= 40: break
        if len(l6_vars) >= 40: break
    print(f"Found {len(l6_vars)} distinct 0..1f L6A1->L5A1 RNG variants!", flush=True)

    # Also build Star-4 walk variants (varying stick during the 7f walk into Star 4 -> changes Star-4 touch frame/angle/dust -> brand-new RNG!)
    walk_vars = [
        ("w0",  -118, 47, 0),
        ("w1",  -127, 40, 0),
        ("w2",  -127, 60, 0),
        ("w3",  -100, 50, 0),
        ("w4",  -90,  40, 0),
        ("w5",  -80,  35, 0),
        ("w6",  -118, 25, 0),
        ("w7",  -118, 70, 0),
        ("w8",  -70,  30, 0),
        ("w9",  -60,  25, 0),
        ("wA",  -118, 47, 0x8000),  # 1f jump into Star 4!
        ("wB",  -118, 47, 0x4000),  # 1f punch/dive into Star 4!
    ]

    hits = []
    seen_l5 = set()
    # Sweep BOTH fastL6_idle (V002 ~2594..2610f) AND origL6_idle (V002 ~2603..2619f, 10/10 GT)!
    for bname, pref in [
        ("fastL6_idle", list(v2fast[:4424]) + list(w23[4433:6653])),
        ("origL6_idle", list(w23[:6653])),
    ]:
        gb = gen.create_game(); sb = jc.FastState(gb, jc.JP)
        for p in pref: gb.step_game(p)
        snb = jc.dump_mutable(gen, gb)
        b_tested = 0; b_hits = 0
        for w in range(0, 15):
            for wtag, wsx, wsy, wbtn in walk_vars:
                jc.restore_mutable(gen, gb, snb)
                tail = []
                for _ in range(w): p = make_pad(0,0,0); tail.append(p); gb.step_game(p)
                for k_w in range(14):
                    p = make_pad(wbtn if k_w == 0 else 0, wsx, wsy)
                    tail.append(p); gb.step_game(p)
                    if sb.stars == 4: break
                if sb.stars != 4: continue
                for t in range(140):
                    p = make_pad(0x8000 if t%2==0 else 0, 0, 0); tail.append(p); gb.step_game(p)
                    if sb.stars==4 and sb.level==6 and sb.area==1 and sb.action==0x1926 and sb.action_timer==1: break
                if not (sb.stars==4 and sb.course_stars[3]==0x45 and sb.level==6 and sb.area==1): continue
                v2_dur = len(pref) + len(tail) - 4171
                if v2_dur > 2625: continue
                sn_l6 = jc.dump_mutable(gen, gb)

                for ex_f, dr, ldesc, lpads in l6_vars:
                    jc.restore_mutable(gen, g, sn_l6)
                    ok_l5 = False; used_l6 = 0
                    for idx, p in enumerate(lpads):
                        g.step_game(p); used_l6 = idx + 1
                        if s.level == 5 and s.area == 1: ok_l5 = True; break
                    if not ok_l5: continue
                    if s.rng in seen_l5: continue
                    seen_l5.add(s.rng); b_tested += 1
                    sn_l5 = jc.dump_mutable(gen, g)
                    l5_rng = s.rng

                    for tname, tp in tails:
                        jc.restore_mutable(gen, g, sn_l5)
                        # Fast 118-frame pre-screen: MUST be holding Baby Penguin AND off the roof (y < 3468, act == 0x00840452) at k=117!
                        for idx in range(118):
                            g.step_game(tp[idx])
                        if struct.unpack("<I", g.read_memory(addr_h, 4))[0] == 0:
                            continue
                        if s.pos[1] >= 3468.0 or s.action != 0x00840452:
                            continue
                        # Passed roof drop! Run remainder of tail!
                        clr = False; used_t = 118
                        for idx in range(118, len(tp)):
                            g.step_game(tp[idx]); used_t = idx + 1
                            if s.stars == 5 and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.action_timer == 1:
                                clr = True; break
                        if clr:
                            v3_dur = used_l6 + used_t
                            comb = v2_dur + v3_dur
                            rd = rdist(s.rng, 0x4169)
                            b_hits += 1
                            print(f"  *** JACKPOT!! [{bname} w={w:2d} {wtag} {ldesc}] [{tname}] V002={v2_dur}f ({v2_dur-2562:+d}) + V003={v3_dur}f ({v3_dur-892:+d}) = {comb}f ({comb-3454:+d} vs US, SAVED {3572-comb}f!!) l5=0x{l5_rng:04x} exit=0x{s.rng:04x} rd4169={rd} ***", flush=True)
                            hits.append((comb, rd, v2_dur, v3_dur, s.rng, f"{bname}_w{w}_{wtag}_{ldesc}_{tname}", pref + tail + lpads[:used_l6] + tp[:used_t]))
                if b_hits >= 8 and min(h[0] for h in hits if h[5].startswith(bname)) <= 3520:
                    break
            if b_hits >= 8 and min(h[0] for h in hits if h[5].startswith(bname)) <= 3520:
                break
        print(f"  [{bname}] tested {b_tested} unique L5A1 RNGs -> {b_hits} HITS!", flush=True)

    print(f"\nTOTAL unique L5A1 RNGs={len(seen_l5)} -> {len(hits)} FULL HITS!")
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
