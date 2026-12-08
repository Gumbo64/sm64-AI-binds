#!/usr/bin/env python3
"""Ultra-fast V002+V003 exact-RNG weld:
Generate 500+ unique L5A1 RNGs at +0..+16f cost via:
  1) Base V002s: v2fast_2590 (+0f!), fastL6_idle w=0..16 (2594..2610f), origL6_idle w=0..16 (2603..2619f, 10/10 GT!)
  2) Inside V003 L6A1 run (before painting jump!): 0..+2f micro-dust/skid tweaks (skid/turn/A-tap) that reach L5A1 with IDENTICAL Mario spawn (0.0u!) and BRAND-NEW L5A1 RNG!
Test EVERY unique L5A1 RNG against BOTH v3s1[7334:] (620f) AND w23[7122:] (621f)!!"""
import struct, sys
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

    # First build a small bank of 0..+6f L6A1->L5A1 entry variants starting from V002 exit (L6A1 act=0x1926 at=1)!
    # Base entry = w23[6824:7122] (298f -> enters L5A1 on frame 297!).
    # Wait: also check how many unique RNG deltas we get by inserting 0..6 frames of neutral / B-punch / A-hop / stick-skid at the start of L6A1 (f=0..30) before w23[6824:7122]!
    for p in v2fast: g.step_game(p)
    sn_l6_ref = jc.dump_mutable(gen, g)
    ref_rng0 = s.rng
    base_l6 = list(w23[6824:7122])

    # Discover clean L6A1 entry variants that enter L5A1 cleanly and produce DISTINCT RNG deltas!
    l6_variants = []  # (extra_f, delta_rng, desc, pads)
    seen_dr = set()
    # Try:
    # 0) base_l6 verbatim
    # 1) 1..8 frames of neutral / Z / A / B / stick-turn prepended right after L6A1 landing (around base_l6[k] where Mario is walking/idle!)
    # First find when Mario finishes star-exit landing in base_l6:
    jc.restore_mutable(gen, g, sn_l6_ref)
    land_k = None
    for k, p in enumerate(base_l6):
        g.step_game(p)
        if land_k is None and s.action in (0x0c400201, 0x04000440):
            land_k = k
        if s.level == 5 and s.area == 1:
            break
    print(f"base_l6: land_k={land_k}, reaches L5A1 at k={k}, dr={rdist(ref_rng0, s.rng)}")

    cand_l6 = [("base", base_l6)]
    # Pre-wait or tiny dust-generating flicks right at land_k (costs 1..8f) OR 1-frame stick tweaks during base_l6[land_k:land_k+80] (costs 0f!!)!
    for k_t in range(land_k, land_k + 85, 2):
        for dsx, dsy in [(-20, 0), (20, 0), (0, -20), (0, 20), (-35, 20), (35, -20)]:
            mod = list(base_l6)
            o = mod[k_t]
            mod[k_t] = make_pad(o.button, max(-127,min(127,o.stick_x+dsx)), max(-127,min(127,o.stick_y+dsy)))
            cand_l6.append((f"t{k_t}({dsx:+d},{dsy:+d})", mod))
    # Also try 1..6 frames of B-punch / stick-flick / Z-crouch inserted right at land_k!
    for w_in in range(1, 7):
        for tag, pad_in in [("B", make_pad(0x4000,0,0)), ("Z", make_pad(0x2000,0,0)), ("S1", make_pad(0,127,0)), ("S2", make_pad(0,-127,0)), ("A", make_pad(0x8000,0,0))]:
            mod = list(base_l6[:land_k]) + [pad_in if j == 0 else make_pad(0,0,0) for j in range(w_in)] + list(base_l6[land_k:])
            cand_l6.append((f"ins{w_in}{tag}", mod))

    for desc, lp in cand_l6:
        jc.restore_mutable(gen, g, sn_l6_ref)
        ok_l5 = False; used = 0
        for idx, p in enumerate(lp):
            g.step_game(p); used = idx + 1
            if s.level == 5 and s.area == 1: ok_l5 = True; break
        if not ok_l5:
            # Try up to 8 extra A-mash frames in case act-select shifted 1..4f
            extra = []
            for t_ex in range(10):
                p = make_pad(0x8000 if t_ex % 2 == 0 else 0, 0, 0)
                extra.append(p); g.step_game(p); used += 1
                if s.level == 5 and s.area == 1: ok_l5 = True; break
            if ok_l5: lp = lp + extra
        if not ok_l5: continue
        dr = rdist(ref_rng0, s.rng)
        if dr not in seen_dr:
            seen_dr.add(dr)
            l6_variants.append((used - 298, dr, desc, lp[:used]))
    l6_variants.sort(key=lambda x: x[0])
    print(f"Found {len(l6_variants)} DISTINCT-RNG L6A1->L5A1 entries! (0f extra: {sum(1 for x in l6_variants if x[0]<=0)}, <=3f: {sum(1 for x in l6_variants if x[0]<=3)})", flush=True)

    # Now build fast V002 bases:
    # 1) v2fast_2590 (2590f!)
    # 2) fastL6_idle w=0..18 (2594..2612f)
    # 3) origL6_idle w=0..18 (2603..2621f, 10/10 GT!)
    bases = [("v2fast_2590", list(v2fast))]
    for bname, pref in [("fastL6_idle", list(v2fast[:4424]) + list(w23[4433:6653])), ("origL6_idle", list(w23[:6653]))]:
        gb = gen.create_game(); sb = jc.FastState(gb, jc.JP)
        for p in pref: gb.step_game(p)
        snb = jc.dump_mutable(gen, gb)
        for w in range(0, 19):
            jc.restore_mutable(gen, gb, snb)
            tail = []
            for _ in range(w): p = make_pad(0,0,0); tail.append(p); gb.step_game(p)
            for _ in range(12):
                p = make_pad(0,-118,47); tail.append(p); gb.step_game(p)
                if sb.stars == 4: break
            for t in range(140):
                p = make_pad(0x8000 if t%2==0 else 0, 0, 0); tail.append(p); gb.step_game(p)
                if sb.stars==4 and sb.level==6 and sb.area==1 and sb.action==0x1926 and sb.action_timer==1: break
            if sb.stars==4 and sb.level==6 and sb.area==1:
                bases.append((f"{bname}_w{w}", pref + tail))

    tails = [("w23", list(w23[7122:])), ("v3s1", list(v3s1[7334:]))]
    seen_l5 = set()
    hits = []
    # Also test varying walk_pads stick by ±15 during the 7f walk into Star 4 on v2fast/fastL6/origL6? Already have bases * l6_variants!
    print(f"Sweeping {len(bases)} V002 bases x {min(len(l6_variants), 25)} L6 variants...", flush=True)
    for bname, v2pads in bases:
        v2_dur = len(v2pads) - 4171
        g = gen.create_game(); s = jc.FastState(g, jc.JP)
        for p in v2pads: g.step_game(p)
        sn_l6 = jc.dump_mutable(gen, g)
        for ex_f, dr, ldesc, lpads in l6_variants[:25]:
            jc.restore_mutable(gen, g, sn_l6)
            ok_l5 = False; used_l6 = 0
            for idx, p in enumerate(lpads):
                g.step_game(p); used_l6 = idx + 1
                if s.level == 5 and s.area == 1: ok_l5 = True; break
            if not ok_l5: continue
            if s.rng in seen_l5: continue
            seen_l5.add(s.rng)
            sn_l5 = jc.dump_mutable(gen, g)
            l5_rng = s.rng
            for tname, tp in tails:
                jc.restore_mutable(gen, g, sn_l5)
                clr = False; used_t = 0
                for idx, p in enumerate(tp):
                    g.step_game(p); used_t = idx + 1
                    if s.stars == 5 and s.level == 6 and s.area == 1 and s.action == 0x1926 and s.action_timer == 1:
                        clr = True; break
                if clr:
                    v3_dur = used_l6 + used_t
                    comb = v2_dur + v3_dur
                    rd = rdist(s.rng, 0x4169)
                    print(f"  *** JACKPOT!! [{bname:15s} + {ldesc:14s}] [{tname}] V002={v2_dur}f ({v2_dur-2562:+d}) + V003={v3_dur}f ({v3_dur-892:+d}) = {comb}f ({comb-3454:+d} vs US, SAVED {3572-comb}f!!) l5=0x{l5_rng:04x} exit=0x{s.rng:04x} rd4169={rd} ***", flush=True)
                    hits.append((comb, rd, v2_dur, v3_dur, s.rng, f"{bname}+{ldesc}+{tname}", v2pads + lpads[:used_l6] + tp[:used_t]))

    print(f"\nTested {len(seen_l5)} unique L5A1 RNGs -> {len(hits)} FULL HITS!")
    if hits:
        hits.sort(key=lambda x: x[0])
        for h in hits[:15]:
            print(f"  TOP: comb={h[0]}f ({h[0]-3454:+d}f vs US, SAVED {3572-h[0]}f!) V002={h[2]} V003={h[3]} exit=0x{h[4]:04x} rd4169={h[1]} [{h[5]}]")
        out_p = f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_fast.m64"
        jc.save_m64(out_p, hdr, hits[0][6])
        print(f"SAVED FASTEST: {out_p} len={len(hits[0][6])} comb={hits[0][0]}f")
        gt_hits = [h for h in hits if h[5].startswith("origL6")]
        if gt_hits:
            out_gt = f"{BASE}/runs/old_star_opt/scout-2/v002_v003_welded_gt10.m64"
            jc.save_m64(out_gt, hdr, gt_hits[0][6])
            print(f"SAVED GT10: {out_gt} len={len(gt_hits[0][6])} comb={gt_hits[0][0]}f")

if __name__ == "__main__":
    main()
